"""Open the detector runtime a config declares: (plugin, feature source) for the StreamDriver. `plugin.kind`:
`table` (a hand-over folder scored over a precomputed feature table, kept for the old LightGBM fixture) or
`raw_stream` (the v3 detector scored from raw readings)."""
from __future__ import annotations

import os
from pathlib import Path

from ...settings import ROOT


def bundle_folder(manifest: dict) -> Path:
    d = Path(os.environ.get("EMS_DETECTOR_DIR") or manifest["dir"])
    return (d if d.is_absolute() else ROOT / d).resolve()


def runtime_config() -> dict:
    """configs/detector_runtime.yaml, or the file EMS_DETECTOR_RUNTIME names (e.g. the LightGBM fixture)."""
    from ...settings import load_yaml
    return load_yaml(os.environ.get("EMS_DETECTOR_RUNTIME") or "detector_runtime.yaml")


def open_runtime(rt: dict, dcfg: dict):
    manifest = rt["plugin"]
    kind = manifest.get("kind", "table")
    if kind == "raw_stream":
        from .raw_stream import open_raw_stream
        return open_raw_stream(manifest, dcfg, bundle_folder(manifest))
    if kind == "table":
        from .feature_sources import open_feature_source
        from .plugin import DetectorPlugin
        plugin = DetectorPlugin.load(manifest, dcfg["grid"]["timezone"])
        return plugin, open_feature_source(rt, plugin, dcfg)
    raise ValueError(f"plugin.kind {kind!r} is not table or raw_stream")


__all__ = ["bundle_folder", "open_runtime", "runtime_config"]
