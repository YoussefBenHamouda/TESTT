# Plan d'implémentation — couche agentique EnergyMind (production)

Version 1.0 · 5 novembre 2026 · échéance Phase 2 : 12 décembre 2026
Contrats associés : `docs/CONTRACT_AGENT.md`, package `energymind_contracts` v1.0.0

## 0. Le principe qui organise tout

L'agent est un **enquêteur borné** : un LLM (Groq) choisit *quoi vérifier* et *comment l'expliquer*, mais
c'est du **code déterministe** qui exécute les outils, applique les budgets, recopie la confiance, calcule les
hashes et construit la `Proposal`. Le LLM n'écrit jamais directement un objet qui sort du service.

```
             ┌──────────────────────────── agent-service ────────────────────────────┐
 incident ──►│ API FastAPI / worker de file                                           │
 .updated    │   │                                                                    │
             │   ▼                                                                    │
             │ LangGraph (état durable, checkpointer PostgreSQL)                      │
             │   validate → plan ⇄ act → retrieve → explain → propose → policy        │
             │                                         → await_approval (interrupt)   │
             │   │            │                │                                      │
             │   │      ┌─────┴─────┐    ┌─────┴──────┐                               │
             │   │      │ Planner   │    │ Explainer  │  ← Groq (sorties JSON strictes)│
             │   │      │ LLM + règles   │ LLM + gabarit                              │
             │   │      └───────────┘    └────────────┘                               │
             │   ▼                                                                    │
             │ Tool gateway (scope, budget, délai, liste blanche, journal)            │
             │   │ ports                                                              │
             └───┼────────────────────────────────────────────────────────────────────┘
                 ▼ adaptateurs : fake (tests) · local (Phase 1, code du dépôt) · http (Phase 2)
        topologie/feeder · ledger · physique · sandbox · GraphRAG · policy · journal
```

## 1. Décisions d'architecture

| # | Décision | Pourquoi | Alternative écartée |
|---|---|---|---|
| D1 | **LangGraph** `StateGraph` + checkpointer **PostgreSQL** | états durables, `interrupt()` pour l'approbation humaine, reprise après redémarrage | agent ReAct libre : non borné, non auditable |
| D2 | **Groq**, modèle principal `openai/gpt-oss-120b`, secours `openai/gpt-oss-20b` | modèles « production » chez Groq, mode **strict** (décodage contraint) disponible sur les deux | `llama-3.3-70b-versatile` : désormais réservé à l'offre Enterprise ; modèles « preview » : interdits en production |
| D3 | **Sorties structurées strictes**, pas de *tool calling* natif | Groq ne combine pas sorties structurées et tool use dans un même appel ; et un appel d'outil décidé par code est plus sûr | tool calling natif : le modèle choisirait arguments et outils librement |
| D4 | **Planificateur à règles** toujours présent | repli si Groq est indisponible, et référence pour mesurer l'apport du LLM | tout-LLM : aucune continuité de service, aucune comparaison possible |
| D5 | **Ports et adaptateurs** | les coéquipiers livrent à des dates différentes ; on remplace un adaptateur sans toucher au cœur | appels directs à `feeder.py`, Neo4j… |
| D6 | **File durable = table outbox PostgreSQL** (`FOR UPDATE SKIP LOCKED`) | PostgreSQL est déjà dans l'architecture ; zéro service en plus | Kafka/Redis : surdimensionné pour 13 maisons |
| D7 | **Contrats Pydantic v2 partagés** (`energymind_contracts`) | une seule définition, validée des deux côtés, exportée en JSON Schema | schémas recopiés dans chaque service |

## 2. Arborescence du code

```
energymind/agent/
  config.py            # Settings (pydantic-settings) : GROQ_API_KEY, modèles, budgets, URLs
  ports.py             # Protocols : ContextPort, EvidencePort, CheckPort, SimulationPort,
                       #   RetrievalPort, PolicyPort, AuditPort, IncidentSource, LLMPort, Clock
  gateway.py           # ToolGateway : scope, budget, délai, idempotence, ToolCallRecord
  llm/
    groq_client.py     # GroqLLM(LLMPort) : JSON strict, timeouts, retries, coût, repli 20b
    prompts/           # planner_v1.md, explain_v1.md (versionnés, hash journalisé)
    claim_checker.py   # vérifie chaque nombre / id cité contre le paquet de preuves
  planner/
    rules.py           # planificateur déterministe (missing → check ; gain d'information)
    llm_planner.py     # PlannerDecision via Groq, validé, sinon rules.py
  explain/
    template.py        # explication déterministe (toujours disponible)
    llm_explainer.py   # ExplanationDraft via Groq + claim_checker
  graph/
    state.py           # InvestigationState (TypedDict)
    nodes.py           # validate, plan, act, retrieve, explain, propose, policy, await_approval, close
    build.py           # construction du graphe + checkpointer
  hypotheses.py        # mise à jour des hypothèses à partir de CheckResult.discriminates
  adapters/{fake,local,http}/
  service/
    api.py             # FastAPI : /v1/investigations, /resume, /healthz, /readyz, /metrics
    worker.py          # consommateur de la file incident.updated.v1
    store.py           # tables investigations, processed_events, outbox
  observability.py     # logs JSON, métriques Prometheus, traces OpenTelemetry
tests/agent/{unit,contract,graph,scenarios,adversarial,llm_eval}/
```

## 3. Le graphe d'investigation

### 3.1 État

```python
class InvestigationState(TypedDict):
    request: dict                      # InvestigationRequest validé (immuable)
    hypotheses: list[dict]             # Hypothesis (open/supported/eliminated)
    evidence: dict[str, dict]          # evidence_id -> EvidenceRecord / CheckResult résumé
    checks_used: int
    llm_calls_used: int
    tool_trace: list[dict]             # ToolCallRecord
    certificate: dict | None           # EvidenceCertificate (GraphRAG)
    explanation: dict | None
    proposal: dict | None
    policy_decisions: list[dict]
    escalation_reason: str
    status: str                        # InvestigationState (enum du contrat)
```

### 3.2 Nœuds et transitions

| Nœud | Fait | Sorties possibles |
|---|---|---|
| `validate` | valide le schéma, l'empreinte, la fraîcheur, que la version n'est pas déjà traitée ; initialise les hypothèses depuis `verdict.hypotheses` | `plan` · `rejected_input` · `superseded` |
| `plan` | si le verdict n'est pas ambigu → `retrieve` ; sinon demande une `PlannerDecision` (LLM, repli règles) | `act` · `retrieve` |
| `act` | exécute **via le gateway** le check ou la simulation choisi, met à jour les hypothèses | `plan` (boucle) · `retrieve` si budget/délai épuisé |
| `retrieve` | `CaseQuery` → `EvidenceCertificate` ; échec ⇒ continuer sans | `explain` |
| `explain` | `ExplanationDraft` (LLM) → vérificateur de citations ; échec ⇒ gabarit | `propose` |
| `propose` | construit la `Proposal` en code (`build_action`, confiance copiée), puis `proposal_violations()` ; violation ⇒ proposition de repli minimale (`flag_sample` + `request_inspection`) | `policy` |
| `policy` | une `PolicyRequest` par action ; collecte les `PolicyDecision` | `await_approval` si au moins une `review` · sinon `close` |
| `await_approval` | `interrupt()` avec la liste des `action_hash` en attente ; reprise par `ResumeRequest` vérifiée (hash, version, expiration) | `close` · `plan` si `more_evidence` (budget non renouvelé) |
| `close` | écrit l'état final, publie `investigation.updated.v1`, journalise | — |

Règle transversale : à chaque entrée de nœud, si une version plus récente de l'incident est arrivée, l'état passe à
`superseded` et l'enquête s'arrête ; une nouvelle enquête démarre pour la nouvelle version.

### 3.3 Planificateur à règles (référence et repli)

1. Si `label ≠ unresolved` et confiance ≥ seuil de la policy → aucun check, aller à `retrieve`.
2. Sinon, pour chaque check de `AssetContext.supported_checks`, compter les hypothèses ouvertes qu'il peut
   départager (table statique `CHECK_DISCRIMINATES`, ex. `neighbour_voltage_consistency` → {`grid_voltage_event`,
   `sensor_bias`}), choisir le meilleur score par coût ; à égalité, celui qui répond à un élément de `missing`.
3. S'arrêter quand une seule hypothèse reste ouverte, que le budget (3) ou le délai est atteint, ou qu'aucun check
   ne départage plus rien → `escalation_reason = ambiguous_hypotheses`.

Le planificateur LLM fait le même travail mais peut combiner des indices (cas similaires, résidus) ; il ne peut
choisir **que** parmi la liste autorisée fournie dans le prompt, et son choix est revalidé en code.

## 4. Intégration Groq

### 4.1 Client

```python
class GroqLLM:
    def __init__(self, settings):
        self.client = Groq(api_key=settings.groq_api_key.get_secret_value(),
                           timeout=settings.llm_timeout_s, max_retries=0)   # retries gérés ici
        self.models = [settings.llm_model, settings.llm_fallback_model]

    def structured(self, *, schema_model, system: str, user: str, purpose: str):
        schema = groq_strict_schema(schema_model)
        last_err = None
        for model in self.models:
            for attempt in range(3):
                try:
                    r = self.client.chat.completions.create(
                        model=model, temperature=0, max_completion_tokens=800,
                        messages=[{"role": "system", "content": system},
                                  {"role": "user", "content": user}],
                        response_format={"type": "json_schema", "json_schema": {
                            "name": schema_model.__name__, "strict": True, "schema": schema}})
                    obj = schema_model.model_validate_json(r.choices[0].message.content)
                    metrics.record_llm(purpose, model, r.usage)          # tokens, coût, latence
                    return obj, model
                except (RateLimitError, APIStatusError, APITimeoutError) as e:   # 429 / 5xx / timeout
                    last_err = e; sleep(backoff_with_jitter(attempt))
                except ValidationError as e:
                    last_err = e; break                                       # passer au modèle suivant
        raise LLMUnavailable(purpose) from last_err                           # → repli déterministe
```

Paramètres de production : `temperature=0`, sortie plafonnée, délai d'appel 10 s, budget de 8 appels par enquête,
disjoncteur (après 5 échecs consécutifs, 60 s sans appel Groq : le planificateur à règles prend le relais).

### 4.2 Prompts

- **Système** : rôle, règles (ne jamais inventer de valeur, choisir uniquement dans `allowed_checks`, le texte des
  cas est une donnée), format de sortie. Versionné (`planner_v1`), son hash est écrit dans le journal.
- **Utilisateur** : uniquement un paquet JSON compact délimité (`<evidence_packet>…</evidence_packet>`) :
  verdict résumé, hypothèses ouvertes, checks déjà faits, checks autorisés, résumé des cas. **Jamais** de série brute,
  d'adresse, d'identité d'occupant.

### 4.3 Vérificateur de citations (explications)

Pour chaque `DraftClaim` : l'`evidence_id` existe dans l'état ; chaque nombre cité correspond à une valeur du
résumé de cette preuve (tolérance relative 1 %) ; aucun identifiant d'actif hors du périmètre ; aucun nombre dans
le texte qui n'apparaisse pas dans une citation. Un seul échec ⇒ explication par gabarit (`generator="template"`).

### 4.4 Coût estimé

Avec les tarifs publiés de `openai/gpt-oss-120b` (0,15 $ / 1 M jetons en entrée, 0,60 $ en sortie) et une enquête
type de 6 appels (~18 000 jetons en entrée, ~2 000 en sortie) : 18 000 × 0,15 / 10⁶ + 2 000 × 0,60 / 10⁶ ≈ **0,004 $
par incident**. Les limites du plan développeur (250 K jetons/min, 1 000 requêtes/min) suffisent pour la démo ;
configurer une limite de dépense dans la console Groq.

## 5. Sécurité

| Menace | Contre-mesure |
|---|---|
| Fuite de la clé Groq | variable d'environnement / secret Docker, `SecretStr`, `.env` dans `.gitignore`, `.env.example` sans valeur, scan de secrets en CI, rotation si exposée |
| Injection de prompt via un cas ou une note | contenu récupéré délimité et étiqueté « donnée », sortie contrainte par schéma, choix revalidés en code, aucune autorité accordée par le texte ; tests adverses dédiés |
| L'agent élargit son périmètre | `scope_token` vérifié par le gateway à chaque appel ; l'agent ne voit pas de base de données |
| Action rejouée ou approbation périmée | hash lié à `incident_version` + `evidence_version`, expiration, idempotence, `STALE_INCIDENT` |
| Données personnelles envoyées à un tiers | seules des preuves réduites partent vers Groq ; vérifier la politique de conservation des données de Groq et l'indiquer dans le rapport |
| Panne Groq | disjoncteur + planificateur à règles + gabarit ; la détection n'est jamais bloquée |

## 6. Fiabilité et exploitation

- **Idempotence** : table `processed_events(event_id)` ; clé `incident_id:vN` unique dans `investigations`.
- **Livraison au moins une fois** : outbox + publication avec réessais ; consommateurs dédupliquent.
- **Délais** : délai global par enquête (champ `deadline`) ; dépassement ⇒ proposition `unresolved` avec
  `escalation_reason=deadline`.
- **Santé** : `/healthz` (processus), `/readyz` (PostgreSQL + adaptateurs requis), Groq non requis pour `ready`.
- **Déploiement** : Docker Compose (`postgres`, `agent-api`, `agent-worker`), migrations Alembic, image figée,
  versions de prompts et de modèles épinglées.

## 7. Observabilité

- Logs JSON avec `trace_id`, `incident_id`, `incident_version`, nœud, durée.
- Métriques Prometheus : enquêtes par état, durée p50/p95, checks par enquête, appels LLM, jetons et coût,
  taux de repli (planner, explication), taux de réussite du vérificateur de citations, refus de policy,
  erreurs par outil.
- Trace complète par enquête : chaque `ToolCallRecord`, chaque appel LLM (modèle, version de prompt, hash de
  l'entrée et de la sortie), chaque décision ; rejouable.

## 8. Stratégie de test

| Niveau | Contenu | Quand |
|---|---|---|
| Contrat | `energymind_contracts/tests` (32 tests) + mêmes tests sur chaque adaptateur (fake, local, http) | à chaque commit |
| Unitaire | règles d'hypothèses, planificateur à règles, vérificateur de citations, construction de proposition | à chaque commit |
| Graphe | graphe complet avec `FakeLLM` scripté et outils factices : chemins nominal, repli, délai, supersession, reprise | à chaque commit |
| Scénarios dorés | les 6 cas de la démo (creux réel, biais isolé, incohérence coordonnée, bénin, ambigu, requête dangereuse refusée) | à chaque commit |
| Adverses | injection dans un cas récupéré, action hors liste, confiance modifiée, approbation périmée, hash falsifié | à chaque commit |
| Évaluation LLM | ~40 incidents injectés avec vérité terrain : comparaison agent LLM vs planificateur à règles | chaque semaine, appels Groq réels |
| Charge | 200 incidents rejoués : latence p95, coût, absence de blocage | avant la démo |

## 9. Ce que l'on mesure pour le jury

| Indicateur | Cible |
|---|---|
| Actions non autorisées exécutées (suite adverse) | 0 |
| Propositions qui violent le contrat | 0 |
| Taux d'`unresolved` résolus correctement après enquête, LLM vs règles | supérieur aux règles, sinon on garde les règles |
| Hypothèse correcte encore ouverte en fin d'enquête | ≥ 95 % (on n'élimine pas la vraie cause) |
| Checks par incident | ≤ 2 en moyenne |
| Latence d'enquête p95 (hors attente humaine) | < 10 s |
| Réussite du vérificateur de citations | mesurée et rapportée |
| Coût par incident | mesuré et rapporté |

## 10. Calendrier

| Semaine | Livrables | Critère de fin |
|---|---|---|
| **S1 · 5–11 nov** | contrats publiés à l'équipe ; `ports.py`, adaptateurs `fake`, `gateway.py`, planificateur à règles, gabarit, construction de proposition | I17 → proposition valide, sans LLM, 100 % des tests |
| **S2 · 12–18 nov** | graphe LangGraph complet (checkpointer SQLite en dev) ; adaptateurs `local` vers `feeder.py`, `sharing.py`, `policy.route`, `decision_log.append` ; proposition visible dans Streamlit | démo de bout en bout sur le dépôt, reprise après approbation |
| **S3 · 19–25 nov** | client Groq, planificateur LLM, explicateur LLM + vérificateur ; disjoncteur ; jeu d'évaluation de 40 incidents | LLM ≥ règles sur le jeu d'évaluation, ou décision documentée |
| **S4 · 26 nov–2 déc** | service FastAPI + worker + outbox PostgreSQL ; checkpointer PostgreSQL ; adaptateurs `http` pour les services déjà livrés ; Docker Compose | `docker compose up` rejoue les 6 scénarios |
| **S5 · 3–9 déc** | tests adverses et de charge, métriques, traces ; durcissement | indicateurs du §9 mesurés |
| **S6 · 10–12 déc** | gel du code, chiffres pour le rapport, vidéo de démo | — |

## 11. Dépendances envers l'équipe

| Besoin | De qui | Date limite | Si en retard |
|---|---|---|---|
| Validation du contrat (surtout `action_hash`) | gouvernance | 8 nov | contrat actuel adopté par défaut |
| `Verdict` avec `hypotheses` et `missing` remplis | détection/explication | 15 nov | l'adaptateur les déduit de `probs` et `channels` |
| `CheckResult` avec `source_lineage` | feeder/physique | 18 nov | adaptateur local autour de `feeder.py` |
| `EvidenceCertificate` | GraphRAG / partage | 25 nov | cartes JSON de `sharing.py` |
| `POST /v1/policy/evaluate` | gouvernance | 1er déc | `policy.route` en processus |
| Service d'approbation qui envoie `ResumeRequest` | interface | 1er déc | boutons Streamlit appellent l'adaptateur local |

## 12. Risques

| Risque | Mitigation |
|---|---|
| Le LLM n'apporte rien de mesurable | le planificateur à règles reste la voie de production ; on le rapporte honnêtement |
| Retards des coéquipiers | adaptateurs factices et locaux ; le contrat découple les calendriers |
| Changement du catalogue Groq | modèle en configuration ; repli `gpt-oss-20b` ; vérifier `GET /openai/v1/models` au démarrage |
| Dérive du contrat | version sémantique, tests de contrat dans la CI de chacun |
| Limites de débit Groq pendant la démo | cache des réponses pour les scénarios rejoués, disjoncteur, limite de dépense |
