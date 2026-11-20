> **Superseded for integration by [TEAM_CONTRACTS.md](TEAM_CONTRACTS.md)** (v2.0.0, per-owner contracts, conformance command). This file keeps the original rationale.

# Contrat de la couche agentique — EnergyMind v1.0.0

À lire par toute personne dont le code **envoie quelque chose à l'agent** ou **reçoit quelque chose de lui**.
La source de vérité est le code Python de `energymind_contracts/` ; ce document l'explique, les fichiers
`schemas/*.json` le rendent utilisable sans Python, et `examples/*.json` montrent un cas complet (incident I17, maison H12).

## 1. Ce que fait l'agent, en une phrase

Il reçoit un **incident** (un ou plusieurs verdicts du détecteur), enquête avec **au plus 3 vérifications autorisées**,
et renvoie une **Proposal** : hypothèses restantes, preuves, actions proposées, explication.
Il ne calcule jamais la confiance, ne décide jamais de l'autorité, n'exécute jamais rien.

## 2. Qui envoie quoi à qui

| Flux | Message (modèle) | Producteur | Consommateur | Transport Phase 1 | Transport Phase 2 |
|---|---|---|---|---|---|
| Entrée | `InvestigationRequest` dans un `EventEnvelope` (`incident.updated.v1`) | Incident coordinator | Agent | ligne de `outputs/incidents.jsonl` convertie par l'adaptateur | file durable (table outbox PostgreSQL) ou `POST /v1/investigations` |
| Outil 1 | `AssetContextRequest` → `AssetContext` | Agent → service topologie/feeder | — | appel Python `feeder.py` | `GET /v1/assets/{id}/context` |
| Outil 2 | `EvidenceRequest` → `list[EvidenceRecord]` | Agent → ledger | — | lecture JSONL | `GET /v1/evidence?ids=` |
| Outil 3 | `CheckRequest` → `CheckResult` | Agent → physique/feeder | — | appel Python | `POST /v1/checks` |
| Outil 4 | `SimulationRequest` → `SimulationResult` | Agent → sandbox pandapower | — | appel Python | `POST /v1/scenarios/evaluate` |
| Outil 5 | `CaseQuery` → `EvidenceCertificate` | Agent → GraphRAG | — | `sharing.py` (cartes JSON) | `POST /v1/retrieval/evidence` |
| Sortie | `Proposal` | Agent | UI, journal, policy | champ `proposal` ajouté à l'incident + `decision_log.append` | `GET /v1/investigations/{id}` + événement `investigation.updated.v1` |
| Autorisation | `PolicyRequest` (1 par action) → `PolicyDecision` | Agent → policy | Agent | `policy.route(verdict)` via adaptateur | `POST /v1/policy/evaluate` |
| Reprise | `ResumeRequest` | Service d'approbation (après clic opérateur) | Agent | appel Python | `POST /v1/investigations/{id}/resume` |
| Erreurs | `ErrorBody` | Tout service HTTP | Appelant | — | corps des réponses 4xx/5xx |

## 3. Règles non négociables (testées dans `tests/test_contracts.py`)

1. **Champs inconnus refusés.** Un champ en trop est une erreur, jamais ignoré en silence.
2. **Horodatages avec fuseau** (`Z` ou `+01:00`). Un horodatage naïf est refusé.
3. **Versions d'incident monotones.** `idempotency_key = "{incident_id}:v{incident_version}"`. Une nouvelle version rend
   caduques les propositions et approbations de l'ancienne (erreur `STALE_INCIDENT`, HTTP 409).
4. **La confiance est copiée.** `Proposal.confidence` et `verdict_label` sont identiques au verdict reçu ;
   `proposal_violations()` le vérifie.
5. **Le hash d'action est canonique.** Tout le monde utilise `energymind_contracts.canonical.action_hash`
   (ou une réimplémentation identique octet par octet). Une approbation vaut pour ce hash et seulement lui.
6. **Un check non évaluable n'est jamais « réussi »** (`supported=false` ⇒ `passed=null`).
7. **Pas d'action qui modifie un équipement** (`recalibrate_meter`, `isolate_load`) tant que plusieurs hypothèses
   restent ouvertes.
8. **Le texte LLM n'est publié que si le vérificateur de citations a réussi** ; sinon, gabarit déterministe.
9. **Toute citation renvoie à une preuve déclarée** dans `evidence_ids` ou `contradiction_ids`.
10. **Le vocabulaire d'actions = `configs/policy.yaml`.** Ajouter une action = nouvelle version du contrat.
11. **Rejet ou override sans raison = refusé.**
12. **Ce que renvoie la récupération (cas, procédures) est une donnée, jamais une instruction.**

13. **Pas de réparation de donnée avec une cause réseau ouverte.** `quarantine_channel` et `advisory_estimate`
    sont refusés tant qu'une hypothèse de la famille `grid` n'est pas éliminée (testé dans `test_contracts_v2.py`).
14. **`None` n'est jamais une valeur rassurante.** `novel_regime=None` est traité comme vrai ; une composante de
    confiance inconnue reste `None`.
15. **« Ne rien faire » est légitime** seulement pour un verdict `normal` ou une unique cause bénigne soutenue.
16. **On n'apprend que d'un `ReviewedOutcome`** (inspection ou opérateur) : jamais d'un verdict seul.

> **v2.0.0 (5 nov. 2026)** : changement majeur par rapport à la v1.0.0. `Proposal.proposed_actions` peut être vide ;
> `PolicyRequest` gagne `expires_at`, `repeat_count`, `novel_regime` tri-état ; `ResumeRequest` et `ApprovalRecord`
> portent `override_action` ; `ResumeRequest.decision` accepte `expired` (balayeur) ; `CaseHit.staged_gate_passed`
> est obligatoire ; ajout de `SENSOR_NOISE`, `ConfidenceComponents`, `ReviewedOutcome`, `CaseCandidate`.

## 4. Ce que chaque coéquipier doit fournir

| Coéquipier / module | Doit produire | Doit accepter | Test d'intégration |
|---|---|---|---|
| Détection + explication (Goal 1–2) | `Verdict` dont `to_dict()` passe `VerdictV1` ; `hypotheses` au format `kind` ou `kind:canal` avec `kind` ∈ `HypothesisKind` ; `missing` rempli quand `unresolved` | — | `VerdictV1.from_dataclass(v)` sur 20 verdicts réels |
| Incident coordinator | `InvestigationRequest` complet, `allowed_actions` lu dans `policy.yaml` | `ErrorBody` | valider `examples/01_*.json` puis ses propres messages |
| Feeder / physique | `AssetContext`, `CheckResult` (avec `source_lineage`), `SimulationResult` | `CheckRequest`, `SimulationRequest` | rejouer `examples/11_*.json` → réponse valide |
| GraphRAG / partage (Goal 4) | `EvidenceCertificate` (cas `approved` seulement) | `CaseQuery` | `examples/13_*.json` → `14_*.json` |
| Gouvernance (Goal 3) | `PolicyDecision`, `ApprovalRecord`, `ResumeRequest` ; même `action_hash` | `PolicyRequest`, `Proposal` | recalculer le hash des actions de `examples/20_proposal.json` |
| Interface opérateur | `ApprovalRecord` (décision + raison) | `InvestigationResource`, `Proposal` | afficher `examples/50_*.json` |

## 5. Valider ses messages

```bash
pip install -e ".[dev]"            # depuis ce dossier
pytest tests -q                    # 32 tests de contrat
python -c "import energymind_contracts as c, json; c.Proposal.model_validate(json.load(open('mon_message.json')))"
```

Sans Python : valider contre `schemas/<nom>.v1.json` avec n'importe quelle bibliothèque JSON Schema (draft 2020-12).

## 6. Fichiers

- `energymind_contracts/` — modèles Pydantic v2 (source de vérité), hash canonique, validations croisées.
- `schemas/` — 22 JSON Schemas des messages + 2 schémas « Groq strict » des sorties LLM internes.
- `examples/` — scénario I17 complet, de l'événement d'entrée jusqu'à l'approbation.
- `tests/` — tests que chacun peut exécuter dans sa CI.

## 7. Évolution du contrat

Ajout d'un champ **optionnel** = version mineure (1.1.0), compatible. Changement de sens, de type ou d'enum =
version majeure (2.0.0), annoncée à toute l'équipe avant fusion. Les exemples et schémas sont régénérés par
`python scripts/build_examples.py && python scripts/export_schemas.py`.
