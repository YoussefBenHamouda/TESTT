"""The agent's LLM: Groq chat completions with tool calling, paced by a shared RateLimiter fed with Groq's headers.

Failure policy: a 429 waits for Groq's retry-after (or reset) while the deadline allows; a connection error or a 5xx
is retried a few times with backoff; a request Groq rejects (4xx, e.g. a malformed tool call) moves to the fallback
model once. Anything else raises LLMUnavailable: the caller ends the investigation as `agent_unavailable`, it never
substitutes a scripted answer.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Callable

from pydantic import BaseModel

from ..llm.client import LLMUnavailable
from .ratelimit import RateLimiter, parse_duration


class ToolCallReq(BaseModel):
    id: str
    name: str
    arguments: str          # raw JSON text as the model wrote it: the registry validates it


class LLMTurn(BaseModel):
    content: str | None = None
    reasoning: str | None = None
    tool_calls: list[ToolCallReq] = []
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""
    latency_ms: int = 0


@dataclass
class RawReply:
    headers: dict
    data: dict


@dataclass
class RateLimited(Exception):
    retry_after_s: float
    headers: dict = field(default_factory=dict)


class TransientError(Exception):
    """Connection error, timeout or 5xx: worth retrying."""


class RejectedRequest(Exception):
    """Groq refused the request (4xx other than 429): another model may do better."""


def _retry_after(headers: dict) -> float:
    h = {k.lower(): v for k, v in headers.items()}
    if h.get("retry-after"):
        try:
            return float(h["retry-after"])
        except ValueError:
            pass
    for key in ("x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        if h.get(key):
            try:
                return parse_duration(h[key])
            except ValueError:
                pass
    return 5.0


def groq_transport(api_key: str, timeout_s: float) -> Callable[..., RawReply]:
    """The real HTTP call through the groq SDK, with headers kept (with_raw_response)."""
    import groq
    client = groq.Groq(api_key=api_key, max_retries=0, timeout=timeout_s)

    def call(**kw) -> RawReply:
        try:
            raw = client.chat.completions.with_raw_response.create(**kw)
        except groq.RateLimitError as exc:
            headers = dict(exc.response.headers)
            raise RateLimited(retry_after_s=_retry_after(headers), headers=headers) from exc
        except (groq.APIConnectionError, groq.APITimeoutError, groq.InternalServerError) as exc:
            raise TransientError(type(exc).__name__) from exc
        except groq.APIStatusError as exc:
            raise RejectedRequest(f"{exc.status_code}: {str(exc)[:300]}") from exc
        return RawReply(headers=dict(raw.headers), data=raw.parse().model_dump())

    return call


class GroqLLM:
    def __init__(self, cfg: dict, *, api_key: str, limiter: RateLimiter, transport: Callable[..., RawReply] | None = None,
                 now: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.cfg, self.limiter, self._now, self._sleep = cfg, limiter, now, sleep
        self.models = [m for m in (cfg["model"], cfg.get("fallback_model")) if m]
        self._transport = transport or groq_transport(api_key, float(cfg["timeout_s"]))

    def __repr__(self) -> str:      # never the key
        return f"GroqLLM(models={self.models}, limiter={self.limiter!r})"

    def _estimate(self, messages: list[dict], tools: list[dict]) -> int:
        return len(json.dumps(messages, default=str)) // 4 + len(json.dumps(tools)) // 4 + \
            int(self.cfg["max_completion_tokens"])

    def complete(self, messages: list[dict], tools: list[dict], *, tool_choice: str | dict = "auto", priority: int = 1,
                 deadline: float) -> LLMTurn:
        est = self._estimate(messages, tools)
        last = "no attempt"
        for model in self.models:
            transient = 0
            while True:
                self.limiter.acquire(est, priority, deadline)
                kw = {"model": model, "messages": messages, "temperature": self.cfg["temperature"],
                      "max_completion_tokens": int(self.cfg["max_completion_tokens"])}
                if tools:
                    kw["tools"], kw["tool_choice"] = tools, tool_choice
                if model.startswith("openai/gpt-oss") and self.cfg.get("reasoning_effort"):
                    kw["reasoning_effort"] = self.cfg["reasoning_effort"]
                t0 = self._now()
                try:
                    raw = self._transport(**kw)
                except RateLimited as rl:
                    self.limiter.observe(rl.headers, used_tokens=0)
                    if self._now() + rl.retry_after_s > deadline:
                        raise LLMUnavailable(f"rate limited; Groq allows the next call in {rl.retry_after_s:.0f}s, "
                                             f"after the deadline") from None
                    self._sleep(rl.retry_after_s)
                    continue
                except TransientError as exc:
                    transient += 1
                    last = str(exc)
                    if transient > int(self.cfg["transient_retries"]) or self._now() + 2 ** transient > deadline:
                        break
                    self._sleep(2 ** transient)
                    continue
                except RejectedRequest as exc:
                    last = str(exc)
                    break
                return self._turn(raw, model, int((self._now() - t0) * 1000))
        raise LLMUnavailable(f"no usable LLM answer: {last}")

    def _turn(self, raw: RawReply, model: str, latency_ms: int) -> LLMTurn:
        usage = raw.data.get("usage") or {}
        self.limiter.observe(raw.headers, used_tokens=int(usage.get("total_tokens") or 0))
        msg = (raw.data.get("choices") or [{}])[0].get("message") or {}
        calls = [ToolCallReq(id=tc.get("id") or f"call-{i}", name=tc["function"]["name"],
                             arguments=tc["function"].get("arguments") or "{}")
                 for i, tc in enumerate(msg.get("tool_calls") or [])]
        return LLMTurn(content=msg.get("content"), reasoning=msg.get("reasoning"), tool_calls=calls,
                       prompt_tokens=int(usage.get("prompt_tokens") or 0),
                       completion_tokens=int(usage.get("completion_tokens") or 0),
                       model=raw.data.get("model") or model, latency_ms=latency_ms)
