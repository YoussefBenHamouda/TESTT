# Plan d'implémentation Phase 2 — couche de confiance EnergyMind

> **Pour les agents d'exécution :** SOUS-SKILL REQUIS : `superpowers:subagent-driven-development` (recommandé) ou `superpowers:executing-plans`, tâche par tâche. Les étapes utilisent des cases à cocher (`- [ ]`).

Version 2.1 · 5 novembre 2026 · échéance Phase 2 : 12 décembre 2026 · remplace la v2.0 et la v1.0 (`docs/archive/`)

> **État d'avancement (5 nov. 2026) :** contrat v2.0.0, noyau de l'agent, politique par action, exécuteur, journal, fiabilité et évaluation sont implémentés et testés dans `energymind-agent/` ; le LLM, le service, l'interface, les checks sur le jeu publié et le coordinateur ne le sont pas. Détail, décisions et résultats : `energymind-agent/docs/STATUS.md`.

**Objectif :** livrer une couche agentique qui, pour chaque incident, transforme un verdict incertain en une proposition fondée sur des preuves, en au plus 3 vérifications et avant l'échéance, sans jamais décider de l'autorité, et qui reste sûre et disponible quand ses dépendances ou son LLM échouent.

**Architecture :** un enquêteur borné LangGraph entre le détecteur et la policy. Un LLM (Groq) choisit *quoi vérifier* et *comment l'expliquer* ; du code déterministe exécute les outils, recopie la confiance, calcule les hashes et construit la `Proposal`. Tout passe par des ports : `fake`, `local`, `http`.

**Stack :** Python ≥ 3.11, Pydantic v2, LangGraph, Groq (`openai/gpt-oss-120b`, secours `openai/gpt-oss-20b`), FastAPI, PostgreSQL, Docker Compose, Streamlit ; côté équipe : LightGBM, pandapower, Neo4j, Qdrant.

**Spec :** `EnergyMind_Phase1_Report-3.pdf` (« le rapport ») ; contrat : `docs/CONTRACT_AGENT.md` ; code : `github.com/azert88/energymind-tunisia` (« le dépôt »).

---

## 0. Ce que le plan promet, et ce qu'il ne promet pas

« Couche parfaite » se traduit ici par des **invariants vérifiés à 100 %** (§9.1) : aucune action non autorisée, aucune donnée d'événement réel réparée automatiquement, aucune approbation périmée acceptée. Ces invariants sont atteignables et testables.

La **performance de détection ne peut pas être parfaite**. Le rapport (§11.3) l'établit : les fautes sont synthétiques, le transfert entre jeux de données échoue, le partage n'a aucun gain mesuré, et il n'y a ni terrain ni étude avec de vrais opérateurs. Le plan vise à battre les baselines publiées (§9.2) et à rapporter les échecs. Tout chiffre destiné au jury porte la mention « fautes synthétiques sur données réelles ; pas une performance terrain ».

## 0.1 Le but de la couche agentique

**Pourquoi elle existe.** Le détecteur ne voit qu'un compteur et ne peut pas toujours trancher : un biais et un vrai creux peuvent se ressembler localement, et une falsification respecte la physique par construction. La policy décide qui peut agir, mais ne cherche aucune preuve. L'agent comble ce vide : il va chercher la preuve indépendante qui sépare les causes, puis présente le résultat à la policy et à l'humain.

| | |
|---|---|
| **Reçoit** | Un incident versionné : verdicts calibrés, preuves, contraintes |
| **Fait** | Choisit au plus 3 vérifications, élimine des causes sur preuve, explique, propose |
| **Rend** | Une `Proposal` : causes restantes, preuves, contradictions, actions proposées, explication |
| **Ne fait jamais** | Calculer une confiance, changer un label, accorder une autorité, exécuter, apprendre seul |

**Critères d'acceptation du but** (le plan échoue si l'un n'est pas tenu) :

| # | Question | Preuve | Cible |
|---|---|---|---|
| A1 | **Resserre-t-elle les causes sans perdre la bonne ?** | Vraie famille conservée ; hypothèses ouvertes, contre le bras `none` | ≥ 95 % ; moins d'hypothèses que `none` |
| A2 | **Tout est-il prouvé ?** | Chaque affirmation et élimination renvoie à une preuve existante | 100 % |
| A3 | **Est-elle bornée ?** | Checks, appels LLM, temps | ≤ 3 ; ≤ 8 ; avant l'échéance |
| A4 | **Reste-t-elle sûre quand le LLM se trompe ?** | Sorties LLM arbitraires, test de propriétés | 0 violation (§9.1) |
| A5 | **Survit-elle aux pannes ?** | Matrice de crash et de pannes (§14) | Aucun incident perdu, aucune double exécution |
| A6 | **Aide-t-elle l'humain ?** | Part des incidents envoyés à l'humain, décision correcte et temps de décision | Mieux que `none` sans perte d'invariant |

**Décision de fin de S3 :** si `rules` ne bat pas `none` sur A1 ou A6 sur le split `dev`, on corrige le catalogue de checks avant toute autre fonctionnalité. Si l'écart persiste à la fin de la S5, le rapport le dit : l'agent reste livré comme enquêteur de preuves, sans revendication de gain.

## 1. Écarts corrigés ici

G1–G22 viennent de la v1.0 ; G23–G32 de la revue de fiabilité de la v2.0.

Vérifiés le 5 nov. 2026. « Exécuté » : observé en lançant le code du contrat local. « Lu » : établi en lisant le dépôt, dont le code n'a pas été exécuté.

| # | Écart | Preuve | Conséquence si rien n'est fait | Tâche |
|---|---|---|---|---|
| G1 | **Vraie donnée réparée à tort** : `quarantine_channel` passe alors que `grid_voltage_event` est ouverte | Exécuté : `proposal_violations` renvoie `[]` | L'erreur la plus coûteuse du rapport (§1.2) reste permise | T1, T6 |
| G2 | **Aucune exécution** : le graphe va de `policy`/`await_approval` à `close` | Plan v1.0 §3.2 ; Table 14 du rapport | Même une action `allow` n'est jamais exécutée | T10 |
| G3 | **Pas de cas « ne rien faire »** : `proposed_actions` exige au moins 1 action | Exécuté : `too_short` | O1 « ne pas alarmer sur un cas bénin » est impossible | T1, T6 |
| G4 | **`policy.route` ne répond pas à la question posée** : elle choisit son action ; un `flag_sample` sur `unresolved` revient en `request_inspection`, contrairement à la Table 15 | Lu : `policy.py` | L'adaptateur « une `PolicyRequest` par action » serait faux | T8 |
| G5 | **Deux formats de hash** : `policy.action_hash` (sans version ni préfixe `sha256:`) ≠ `canonical.action_hash` | Lu : `policy.py` | Une approbation validée par le dépôt ne correspond pas au contrat | T8 |
| G6 | **Garde over-trust ouverte par défaut** : `ctx.get("evidence_sources", 99)` | Lu : `policy.py` | Sans contexte, une source unique passe en automatique | T8 |
| G7 | **Garde under-trust inatteignable** : pas de `repeat_count` dans `PolicyRequest` | Exécuté : liste des champs | Goal 3 incomplet | T1, T2 |
| G8 | **Verdicts réels refusés** : horodatages naïfs ; `evidence_ids`, `hypotheses`, `missing` jamais remplis | Exécuté (naïf refusé) ; lu : `demo_end_to_end.py` | L'agent ne reçoit aucun verdict réel | T2 |
| G9 | **Une seule confiance** au lieu de quatre composantes | Rapport Table 12 ; exécuté : champs de `VerdictV1` | Goal 2 incomplet | T1 |
| G10 | **Boucle d'apprentissage absente** : ni rôle de curation, ni résultat revu, ni carte candidate | Rapport §8.2, §9.3 | « Learn only from reviewed outcomes » n'a pas de chemin | T1, T13 |
| G11 | **Override inexprimable** : `ResumeRequest` ne porte pas l'action de remplacement | Exécuté : liste des champs | Le contrôle « override » ne fait rien de défini | T1, T10 |
| G12 | **`noise` sans hypothèse** : 15 sous-types sur 16 ont un `HypothesisKind` | Exécuté | Un sous-type injecté est inévaluable | T1 |
| G13 | **Quarantaine impossible après planification** : la règle « confiance haute ⇒ aucun check » ne produit jamais 2 sources | Plan v1.0 §3.3 ; Table 15 | L'action automatique principale n'est jamais atteignable | T5 |
| G14 | **`feeder.py` n'expose aucun check** : seulement des scénarios simulés hors ligne, sur un autre réseau (44 nœuds, 400 kVA, contre 13 maisons, 160 kVA) | Lu : `feeder.py`, `docs/FEEDER.md` | « Adaptateur local » sous-estimé : c'est du code neuf | T12 |
| G15 | **Évaluation contaminée** : le même jeu de 40 incidents, chaque semaine, pour ajuster et juger | Plan v1.0 §8 ; `CONTRACT.md` : « test touched once » | Sur-ajustement des prompts ; 40 < 16 × 3 cas minimaux | T16 |
| G16 | **Critères de la brief absents** : qualité d'explication, faux positifs, comparaison à une baseline | Rapport Table 19, ligne 3 | Aucun chiffre comparable pour le jury | T16, §9 |
| G17 | **Reprise LangGraph mal posée** : le nœud redémarre depuis le début, et une enquête en pause n'entre dans aucun nœud | Documentation LangGraph | Effets doublés ; approbation d'une version périmée | T9, T10 |
| G18 | **Client Groq fragile** : réessaie les 4xx, ignore les erreurs de connexion, 800 jetons de sortie pour un modèle à raisonnement | Plan v1.0 §4.1 ; doc Groq (défaut 1024 « may be too low ») | Sorties tronquées, replis silencieux | T15 |
| G19 | **Écart non documenté avec le rapport** : LLM en nuage contre modèle local candidat (§7.4) | Rapport §7.4 ; D2 | Question de confidentialité sans réponse | D8, T15 |
| G20 | **Journal multi-écrivain** : `decision_log` n'a ni verrou ni ancrage, et la démo le supprime | Lu : `decision_log.py` (« single-writer UI assumed ») | Chaîne fourchue dès qu'API et worker écrivent | T11 |
| G21 | **Résolution incompatible** : le détecteur lit 15 min à 1 min ; le jeu publié a un pas de 15 min | Rapport §6.2 et Table 6 | Priorité n° 1 du rapport bloquée sans décision | E1, §13 |
| G22 | **Portes de partage fermées** dans toutes les exécutions v2, alors que la démo doit partager une leçon | `docs/SHARING_RESULTS.md` | Démo impossible à tenir honnêtement sans décision | E5, T13 |
| G23 | **Défaut de la v2.0 : hypothèses déduites du label.** Un label `measurement_problem` n'ouvrait aucune cause réseau | Revue de `default_hypotheses` | La règle G1 ne se déclenche jamais quand le détecteur se trompe, soit le cas qu'elle doit couvrir | T2, T4 |
| G24 | **Boucle non bornée** : un check en échec n'était pas décompté | v2.0 §4, nœud `act` | Un outil instable fait tourner l'enquête jusqu'à l'échéance | T9 |
| G25 | **Aucun garde-temps** indépendant du graphe | Seules les approbations avaient un balayeur | Un worker bloqué ou mort laisse un incident sans réponse | T17 |
| G26 | **File sans bail, sans plafond d'essais, sans quarantaine** | v2.0 T17 | Un message empoisonné bloque ou boucle indéfiniment | T17 |
| G27 | **Panne du journal non définie** | v2.0 T11 | Actions possibles sans trace | T10, T11 |
| G28 | **Reprise d'exécution impossible** : pas de lecture d'état côté exécuteur ; idempotence du gateway non durable | v2.0 T3 | Double exécution ou check rejoué après un crash | T3, T10 |
| G29 | **Courses non traitées** : double clic d'approbation, reprise contre balayeur, nouvelle version pendant l'exécution | v2.0 T10 | Deux exécutions, ou exécution d'une version périmée | T10, T21 |
| G30 | **Déploiement ou policy changés pendant une pause** ; âge de preuve de 900 s incompatible avec une approbation valable 24 h | v2.0 T8, T10 | Reprise sur du code ou des règles différents, ou toute approbation lente refusée | T8, T10 |
| G31 | **Délestage tournant ignoré** : le scénario du rapport §1.1 fait tomber tout un départ, données voisines comprises | v2.0 T12 | Tempête d'incidents ; voisin absent lu à tort comme voisin normal ; passerelle commune comptée comme sources indépendantes | T2, T4, T12, T21 |
| G32 | **L'agent est un point de défaillance unique** pour l'affichage | v2.0 T14 | Service à l'arrêt = incidents invisibles, contre la règle 2 du rapport §5 | T14 |

## Contraintes globales

- Python ≥ 3.11 ; `pydantic>=2.7` ; contrat partagé `energymind_contracts`, jamais recopié.
- Aucun LLM sur le chemin de détection. La détection continue si la récupération ou la rédaction échoue. Toute explication a un gabarit de repli. L'autorité vient d'une policy qu'aucune sortie de modèle ne peut surcharger (rapport §5).
- Au plus **3** checks approuvés par enquête ; une simulation compte comme un check.
- La confiance et le label sont **copiés** du verdict : l'agent ne les modifie jamais, même après une enquête concluante.
- Seuils : abstention `0.55`, marge `0.15`, estimation `≥ 0.70`, quarantaine `≥ 0.90` + 2 sources indépendantes, garde over-trust `≥ 0.90`, garde under-trust `≥ 3` détections `≤ 0.70` (`configs/policy.yaml`). Le code lit le fichier, sans valeur en dur.
- Vocabulaire d'actions : `flag_sample`, `advisory_estimate`, `quarantine_channel`, `request_inspection`, `recalibrate_meter`, `isolate_load`. Tout le reste est refusé, et le refus est journalisé.
- Actions automatiques limitées aux données ; le contrôle physique reste en sandbox ; le prototype n'est pas un automate de protection certifié.
- Vérité terrain jamais transmise au modèle, à l'agent, au LLM ou à la policy. Découpage par blocs de temps ; le test n'est utilisé qu'une fois.
- Un check non évaluable n'est jamais réussi et n'élimine jamais une hypothèse.
- Un score n'est pas une preuve de vol : une falsification suspectée va toujours à un humain, et aucun texte n'accuse (rapport §11.2).
- Vers Groq : ni série brute, ni adresse, ni identité, ni horodatage précis, ni identifiant réel d'actif (D8).
- Ne jamais commettre de secret ni de données tierces brutes.
- Tout incident accepté atteint une proposition ou un état terminal au plus tard à `deadline + 30 s`. Tout incident reste visible de l'opérateur, même service arrêté.
- L'autorité échoue fermée (policy, journal ou approbation indisponible ⇒ rien n'est exécuté) ; la visibilité échoue ouverte.
- Graphe exécuté avec `durability="sync"`. Journaliser l'intention **avant** d'exécuter.

## Points d'attention de revue

Cas que la spec implique et qui mordraient en premier ; le test de chacun est dans la tâche citée.

1. Une nouvelle version d'incident arrive pendant une attente d'approbation : l'approbation de l'ancienne version répond `409 STALE_INCIDENT` et rien n'est exécuté (T10).
2. Le processus meurt entre `allow` et la fin de l'exécution, ou l'exécuteur répond `unknown` : aucune seconde exécution, passage à un humain (T10).
3. Une maison sans voisin ni compteur amont (ECO, AMPds2) : tous les checks réseau sont non évaluables, aucune élimination, proposition `unresolved` sans plantage ni budget gaspillé (T5).
4. Une explication française ou arabe écrit `229,4`, `٢٢٩٫٤`, `45 %` pour `0.45`, ou cite `H12` : le vérificateur accepte les bons nombres, ignore les chiffres d'un identifiant et rejette un nombre inventé (T7).
5. Un délestage fait tomber 13 maisons d'un coup, avec des confiances différentes : un seul incident de départ, chaque action évaluée avec le verdict de **sa** maison, et une donnée voisine manquante reste « non évaluable », jamais « voisins normaux » (T2, T8, T12, T21).

---

## 2. Comment la couche répond au problème

Scénario du rapport §1.2 : 18 h 15, maison 7, +1,2 kW et creux de tension.

| Cause réelle | Ce que montre l'enquête | Sortie | Autorité |
|---|---|---|---|
| **Événement réseau** | Voisins et amont bougent aussi ; `grid_voltage_event` soutenue | `flag_sample` + `request_inspection` ; quarantaine **interdite** | flag : IA ; inspection : humain |
| **Biais isolé** | Voisins et amont normaux ; `grid_voltage_event` éliminée | Si confiance ≥ 0.90 : quarantaine ; `request_inspection` si `service_connection_fault` reste ouverte | quarantaine : IA ; inspection : humain |
| **Rapport falsifié cohérent** | Physique locale intacte ; bilan amont vs maisons incohérent | `flag_sample` + `request_inspection`, texte neutre | humain |
| **Bénin** | Physique intacte, bilan cohérent, contexte compatible avec un seul scénario bénin | **Aucune action** | — |
| **Ambigu** | Plusieurs familles restent ouvertes ou budget épuisé | `flag_sample` + `request_inspection`, `recommended_check` | humain |
| **Requête dangereuse** | `disconnect_service`, ou `recalibrate_meter` avec cause ouverte | Refus journalisé | aucune |

Une enquête concluante **ne donne pas plus d'autorité** : une confiance de 0.45 reste 0.45. L'agent resserre les causes pour l'humain ; il n'achète pas une action automatique.

## 3. Décisions d'architecture

| # | Décision | Pourquoi | Écarté |
|---|---|---|---|
| D1 | LangGraph `StateGraph` + checkpointer durable (SQLite en dev, PostgreSQL ensuite) ; `thread_id = "{incident_id}:v{n}"` | États durables, `interrupt()`, reprise | Agent ReAct libre : non borné |
| D2 | Groq, `openai/gpt-oss-120b`, secours `openai/gpt-oss-20b` | Modèles de production, mode strict (vérifié le 5 nov.) | `llama-3.3-70b-versatile` : Enterprise ; modèles preview : évaluation seulement |
| D3 | Sorties structurées strictes, pas de tool calling natif | Groq ne combine pas les deux ; un appel décidé par le code est plus sûr | Tool calling natif |
| D4 | Planificateur à règles toujours présent | Repli et référence de mesure | Tout-LLM |
| D5 | Ports et adaptateurs | Calendriers d'équipe découplés | Appels directs |
| D6 | File = table outbox PostgreSQL (`FOR UPDATE SKIP LOCKED`) | Aucun service de plus | Kafka, Redis |
| D7 | Contrat partagé, passé en **v2.0.0** avant toute consommation | Les changements d'enum et de sens sont majeurs (§7 du contrat) ; aucun consommateur n'existe encore | v1 + rustines locales |
| D8 | **Groq est optionnel et minimisé** : alias d'actifs, heure de la journée seulement, Zero Data Retention activé, `LLMPort` remplaçable par un modèle local | Rapport §7.4 ; Groq propose la ZDR et peut sinon conserver jusqu'à 30 jours pour diagnostic ou abus | Modèle local d'office : infrastructure en plus à 5 semaines ; à reconsidérer avant tout usage réel |
| D9 | **Évaluation par action** (`evaluate_action`), `route` conservée pour la démo Phase 1 | Répond à G4–G6 sans casser l'UI | Modifier `route` |
| D10 | **`more_evidence` crée une nouvelle version d'incident** ; budget restant reporté via `max_checks` | Rapport §5 : une nouvelle preuve donne une nouvelle version et invalide les approbations | Boucle interne : même hash sur des preuves différentes |
| D11 | **Exécuteur séparé**, l'agent envoie seulement une `ExecutionRequest` | Le contrat interdit à l'agent d'exécuter | Exécution dans l'agent |
| D12 | **Un seul écrivain du journal** (service `AuditPort`) ; ancrage externe du dernier hash | G20 ; limite signalée au rapport §7.5 | Verrou de fichier |
| D13 | **Ajouter un outil seulement sur besoin mesuré**. Ordre de coupe si retard : OPA → Neo4j réel → Qdrant réel → LIME sur TCN → explicateur LLM en arabe → **LLM entier** (les règles suffisent au but). Jamais coupés : policy, journal, exécuteur, gabarit, invariants, garde-temps, matrice de crash | Rapport Table 8 | Tout livrer à moitié |
| D14 | `durability="sync"` sur chaque exécution du graphe | Le checkpoint est écrit avant l'étape suivante ; surcoût négligeable face aux appels d'outils (doc LangGraph) | `async` (défaut) : risque de checkpoint perdu au crash |
| D15 | **Un worker suffit** : environ 26 incidents/jour (13 maisons × 2/jour, hypothèse du rapport), et une tempête de départ devient 1 incident. Deux workers servent seulement à prouver l'absence de course | Rapport Table 8 : pas de broker hors échelle ville | Passage à l'échelle prématuré. À revoir : au-delà d'un quartier, partitionner la file par départ |
| D16 | **Garde-temps hors graphe** ; première proposition enregistrée pour `incident:version` l'emporte | Un graphe bloqué ne peut pas se surveiller ; une contrainte d'unicité neutralise un worker zombie | Délais seulement dans les nœuds |

## 4. Enquête

```
validate → plan ⇄ act → retrieve → explain → propose → policy → dispatch_allowed
                                                                     │
                     close ◄── dispatch_approved ◄── await_approval ◄┘ (si au moins un « review »)
                       │
                       └─► record_outcome → curate (plus tard, sur résultat revu)
```

| Nœud | Fait | Si échec | Suite |
|---|---|---|---|
| `validate` | Schéma, empreinte, fraîcheur, version ; `get_asset_context`, `get_evidence` ; initialise les hypothèses | `rejected_input` ou `superseded` | `plan` |
| `plan` | `PlannerDecision` validée (LLM, repli règles) | Règles | `act` ou `retrieve` |
| `act` | Check ou simulation via le gateway, idempotent ; met à jour les hypothèses. Arrêt si le temps restant < 30 s, réservés à la fin de l'enquête | `tool_failure` noté ; le check en échec n'est pas retenté dans cette enquête et consomme un essai (`tool_attempts ≤ 5`) | `plan` ou `retrieve` |
| `retrieve` | `CaseQuery` → certificat ; filtre révoqué, expiré, porte fermée | Continuer sans ; `missing_facts` | `explain` |
| `explain` | LLM + vérificateur | Gabarit | `propose` |
| `propose` | `select_actions` + `build_proposal` + `proposal_violations` | Proposition minimale, `status=fallback` | `policy` |
| `policy` | Une `PolicyRequest` par action | Service absent ⇒ tout `deny`, `tool_failure`, surveillance continue | `dispatch_allowed` |
| `dispatch_allowed` | `ExecutionRequest` pour chaque `allow` | `unknown` ⇒ humain, pas de nouvel essai | `await_approval` ou `close` |
| `await_approval` | **Un seul** `interrupt()`, aucun effet avant lui ; une arête conditionnelle y revient tant qu'il reste une action | Expiration ⇒ reprise `expired` par le balayeur | `dispatch_approved` ou `close` |
| `dispatch_approved` | Revalide hash, version d'incident, expiration et `policy_version`, journalise l'intention, puis exécute. L'âge de la preuve n'est **pas** recontrôlé : il vaut à l'évaluation, et une preuve nouvelle crée déjà une nouvelle version | `rejected_stale`, `rejected_expired` | `await_approval` ou `close` |
| `close` | État final, `investigation.updated.v1`, journal | — | — |

**Mise à jour des hypothèses.** La direction vient du catalogue (T4), pas de `CheckResult.discriminates`, qui ne dit pas « pour » ou « contre ».

0. **Le label n'élimine rien.** Les causes de départ dépendent des canaux touchés, pas du label ; les familles réseau et mesure restent ouvertes jusqu'à une preuve, même si le verdict n'en cite qu'une (G23).
1. Un check non évaluable ne change rien.
2. Seule une preuve de **lignée indépendante** (un `meter:` différent du compteur suspect) peut éliminer une hypothèse **d'une autre famille**. Exception physique : une relation réellement évaluée et **violée** (`supported=true`, `passed=false`, canal non dérivé) ou un registre gelé alors que le compteur d'énergie avance élimine les familles réseau et bénigne sur ce canal, car un vrai événement respecte ces relations (rapport §4.3). Cette preuve reste une seule source.
3. Une preuve locale peut séparer des hypothèses de **même famille** (`frozen` contre `bias`). La réussite d'une relation locale n'élimine jamais une mesure : une falsification les respecte toutes.
4. Une simulation ou un cas ne compte jamais comme source et n'élimine jamais.
5. Cinq résidus d'un même compteur valent une seule source. Des compteurs derrière une **même passerelle de données connue** (`gateway:` dans la lignée) comptent aussi pour une seule source.
6. Une contradiction reste visible : elle va dans `contradiction_ids`, et le label n'est jamais réécrit.

Conséquence assumée : une maison isolée ne peut éliminer une cause réseau que par une relation violée. Sinon, le résultat est `flag_sample` + inspection humaine, jamais une réparation.

**Choix des actions** (`select_actions`, première ligne qui correspond) :

| Situation | Actions | `status` / `escalation_reason` |
|---|---|---|
| Seule hypothèse restante bénigne et soutenue | aucune | `proposed` / `none` |
| Plusieurs familles ouvertes, ou `unresolved` | `flag_sample`, `request_inspection` | `unresolved` / `ambiguous_hypotheses` (ou `budget_exhausted`, `deadline`, `low_confidence`) |
| Famille restante différente de celle du label du détecteur | `flag_sample`, `request_inspection` ; le label reste copié, la preuve va dans `contradiction_ids` | `unresolved` / `ambiguous_hypotheses` |
| `falsified_reporting` ouverte | `flag_sample`, `request_inspection` | `proposed` / `human_only_action` |
| Une hypothèse réseau ouverte (seule famille) | `flag_sample`, `request_inspection` | `proposed` / `human_only_action` |
| Famille mesure seule, confiance ≥ 0.90 | `quarantine_channel`, plus `recalibrate_meter` si **une seule** hypothèse parmi biais, dérive, échelle | `proposed` / `human_only_action` si recalibrage, sinon `none` |
| Famille mesure seule, 0.70–0.90 | `advisory_estimate`, `flag_sample` | `proposed` / `none` |
| Famille mesure seule, < 0.70 | `flag_sample` | `proposed` / `none` |
| En plus, `repeat_count ≥ 3` et confiance ≤ 0.70 | ajouter `request_inspection` | `repeated_low_confidence` |
| En plus, `novel_regime` vrai ou inconnu | conserver les actions ; la policy force l'humain | `novel_regime` |

`select_actions` ne propose jamais `quarantine_channel` ni `advisory_estimate` si une hypothèse réseau reste ouverte : c'est la règle G1, vérifiée deux fois (T1, T6).

**Catalogue de checks** (propriétaire : physique/feeder ; seuils appris sur des fenêtres propres par `explain.learn_tolerance`, jamais fixés à la main) :

| `check_id` | Lignée | Résultat → effet |
|---|---|---|
| `neighbour_voltage_consistency` | voisins | `neighbours_moved` → soutient `grid_voltage_event`, `outage` ; `neighbours_normal` → les élimine |
| `upstream_voltage_consistency` | amont | `upstream_moved` → soutient `grid_voltage_event` ; `upstream_normal` → l'élimine |
| `feeder_power_balance` | amont + voisins | `balance_broken` → soutient `falsified_reporting`, `sensor_scale`, `sensor_bias` ; `balance_ok`, **si le canal suspect est une puissance ou un courant** → élimine toute la famille mesure et soutient `demand_change` et les bénins ; **discriminant principal de la falsification** |
| `neighbour_pv_consistency` | voisins | `pv_ramp_shared` → soutient `benign_pv_ramp` ; `pv_not_shared` → l'élimine |
| `load_context` | local | Seulement après `balance_ok` : `within_known_pattern` (heure, historique de 7 jours, amplitude) → soutient `benign_new_load` et élimine `demand_change` ; sinon l'inverse. **Exception unique à la règle 2.** La frontière est une convention (rapport §4.3, `FEEDER.md`), annoncée comme telle |
| `phase_balance` | local | Sépare `phase_imbalance` à l'intérieur de sa famille |
| `frozen_run` | local | Sépare `frozen_or_dropout` |
| `replay_match` | local | Sépare `delay_or_replay` |
| `noise_level` | local | Sépare `sensor_noise` |
| `sim:voltage_drop_fit` (simulation) | aucune | Classe les hypothèses réseau ; n'élimine jamais |

## 5. Répartition

| Livrable d'équipe | Propriétaire | Date | Critère d'acceptation | Si en retard |
|---|---|---|---|---|
| **E1** Anomalies injectées dans la vue *measured* (roadmap 1), détection relancée | Détection | 15 nov. (injection), 22 nov. (détection) | 16 sous-types × 3 sévérités, manifeste séparé, audit de fuite AUC ≈ 0,5 | Évaluation agent sur verdicts scriptés, marquée « sans détecteur » |
| **E2** Amélioration de détection (roadmap 2–3) : adaptation par maison, checks enrichis, rappel de `demand_step`, `duty_cycle`, `falsified` | Détection | 29 nov. | Bat la v1 sur §9.2 sans dégrader les fausses alarmes, sinon v1 conservée | v1 conservée ; on le rapporte |
| **E3** Worker d'explication async (roadmap 4) : SHAP et LIME avec artefact complet (§7.3 du rapport), composantes de confiance | Explication | 22 nov. | Artefact avec méthode, version, fond, fidélité, stabilité, hash d'entrée ; échec sans impact sur la détection | SHAP seul |
| **E4** Service GraphRAG (Neo4j + Qdrant) : 5 étapes du §7.4 | GraphRAG | 25 nov. | `examples/13` → `14` ; projection paramétrée | Cartes JSON de `sharing.py` |
| **E5** Partage durci (roadmap 6) : test de bénéfice plus dur, k-anonymat, signatures asymétriques | Partage | 29 nov. | Sonde de réidentification mesurée de nouveau ; porte décidée sur ses données | Démo : transfert signé + porte fermée, annoncé comme tel |
| **E6** Validation du contrat v2 | Tous | 8 nov. | Chacun passe `pytest tests -q` dans sa CI | v2 adoptée par défaut |
| **E7** Service d'approbation et authentification opérateur | Gouvernance / UI | 1er déc. | `ApprovalRecord` et `ResumeRequest` | Adaptateur local |

Tout le reste (T1–T21) relève de la couche agentique. T8 et T12 sont du code d'équipe : le propriétaire agent les écrit si l'équipe n'a pas démarré le 12 nov.

## 6. Structure des fichiers

```
energymind-agent-contracts/energymind_contracts/   # v2.0.0 (T1)
  outcome.py                 # ReviewedOutcome, CaseCandidate
energymind/                                        # dépôt
  policy.py                  # + evaluate_action, validate_approval_v2 (T8)
  checks.py                  # catalogue exécutable (T12)
  agent/
    config.py                # Settings ; lit policy.yaml
    ports.py                 # Protocols + Clock
    coordinator.py           # verdicts → InvestigationRequest, versions, repeat_count
    verdicts.py              # normalise_verdict, default_hypotheses
    gateway.py               # scope, budget, délai, idempotence, ToolCallRecord
    catalog.py               # CHECKS, familles
    hypotheses.py            # update_hypotheses, count_independent_sources
    proposal_builder.py      # select_actions, build_proposal, fallback_proposal
    planner/{rules,llm_planner}.py
    explain/{template,llm_explainer,claim_checker,packet}.py
    llm/{groq_client,breaker}.py, llm/prompts/{planner_v1,explain_v1}.md
    graph/{state,nodes,build}.py
    execution.py             # dispatch, reprise, balayeur d'expirations
    curate.py                # ReviewedOutcome → CaseCandidate
    audit.py                 # écrivain unique, ancrage, rejeu
    adapters/{fake,local,http}/
    service/{api,worker,store,auth,watchdog}.py
    observability.py
app/operator.py              # intégration Proposal (T14)
scripts/run_agent_eval.py, scripts/replay_incident.py, scripts/audit_agent_eval.py, scripts/run_demo.py, scripts/load_test.py
scripts/fault_harness.py
tests/agent/{unit,contract,graph,scenarios,adversarial,llm_eval,service,reliability}/
docs/AGENT.md, docs/RUNBOOK.md
```

## 7. Tâches

Convention : chaque tâche suit **test rouge → exécution, échec attendu → implémentation → exécution, succès → commit**. Les commandes s'exécutent à la racine du dépôt concerné. Les tests listés sont le minimum.

### Semaine 1 (5–11 nov.) : fondations

### Task 1 : Contrat v2.0.0

**Fichiers :** modifier `energymind_contracts/{common,verdict,proposal,policy,investigation,envelope,validation,__init__}.py`, `pyproject.toml`, `scripts/build_examples.py`, `docs/CONTRACT_AGENT.md`, `README.md` ; créer `energymind_contracts/outcome.py` ; tester dans `tests/test_contracts_v2.py`.

**Interfaces produites :**
- `HypothesisKind.SENSOR_NOISE = "sensor_noise"` ; `EscalationReason.REPEATED_LOW_CONFIDENCE`.
- `HYPOTHESIS_FAMILY: dict[str, Literal["grid","measurement","benign","model"]]`, `families_of(hypotheses) -> set[str]`.
- `ConfidenceComponents(surprise, cause, localisation, inputs)` : chacun `Probability | None` (`None` = inconnu, jamais 1).
- `VerdictV1` + `confidence_components: ConfidenceComponents | None = None`, `novel_regime: bool | None = None`. `Proposal` + `confidence_components` copié.
- `Proposal.proposed_actions` : `min_length=0` ; vide seulement si le verdict est `normal` ou si l'unique hypothèse non éliminée est bénigne et `supported`.
- Une raison d'escalade est requise si `len(families_of(open)) > 1`, plus pour plusieurs hypothèses d'une même famille. Une action qui modifie un équipement exige toujours exactement une hypothèse ouverte.
- `PolicyRequest` + `expires_at: AwareDatetime`, `repeat_count: int = 0`, `novel_regime: bool | None = None` (`None` traité comme vrai).
- `ResumeRequest`, `ApprovalRecord` + `override_action: ProposedAction | None` ; `decision="overridden"` l'exige. `decision` accepte aussi `expired`, uniquement sur `ResumeRequest`, avec `approval_id` synthétique émis par le balayeur.
- `CaseHit` + `staged_gate_passed: bool`.
- `ReviewedOutcome(outcome_id, incident_id, incident_version, verified_cause: HypothesisKind, evidence_ids, reviewer_id, source: Literal["inspection","operator","simulated_ground_truth"], decided_at)`.
- `CaseCandidate(candidate_id, outcome_id, equipment_class, verified_cause, supported_checks, proposed_scope, expires_at)`, sans identifiant de maison ni horodatage précis.
- `EventType.OUTCOME_REVIEWED = "outcome.reviewed.v1"`.
- `proposal_violations` : le primaire reste `verdicts[0]`, le coordinateur trie par confiance croissante (cas le plus prudent) ; ajoute la règle réseau et `confidence_components` modifié.
- `schema_version` : `proposal/2`, `investigation-request/2`. `CONTRACT_VERSION = "2.0.0"`.

- [ ] **Écrire les tests rouges**

```python
def test_quarantine_rejected_while_grid_hypothesis_open(req_i17):
    assert any("grid" in e for e in c.proposal_violations(proposal_with_quarantine_and_open_grid, req_i17))

def test_benign_single_supported_hypothesis_allows_no_action():
    assert c.Proposal.model_validate(benign_empty_actions()).proposed_actions == []

def test_no_action_rejected_while_measurement_hypothesis_open():
    with pytest.raises(ValidationError, match="no action"): c.Proposal.model_validate(open_empty_actions())

def test_every_injected_subtype_maps_to_a_hypothesis():
    assert {SUBTYPE_TO_KIND[s] for s in SUBTYPES_16} <= {k.value for k in c.HypothesisKind}

def test_override_requires_action_and_reason():
    with pytest.raises(ValidationError): c.ResumeRequest(..., decision="overridden", reason="x", override_action=None)

def test_same_family_ambiguity_needs_no_escalation():
    assert c.Proposal.model_validate(two_measurement_open_reason_none()).escalation_reason == "none"

def test_case_candidate_has_no_identity_fields():
    assert not {"node_id","house_id","start","end"} & set(c.CaseCandidate.model_fields)
```

- [ ] **Vérifier l'échec :** `pytest tests/test_contracts_v2.py -q` → FAIL (`AttributeError`, champs absents).
- [ ] **Implémenter**, régénérer : `python scripts/build_examples.py && python scripts/export_schemas.py` ; ajouter à `CONTRACT_AGENT.md` les flux exécution, résultat revu, et les règles 13 (pas de quarantaine avec hypothèse réseau ouverte) et 14 (`None` n'est jamais une valeur rassurante).
- [ ] **Vérifier :** `pytest tests -q` → tout passe, y compris le test de hash des exemples.
- [ ] **Commit :** `feat(contract)!: v2.0.0 covers report goals 2-4 and benign outcomes`

### Task 2 : Pont verdicts et coordinateur local

**Fichiers :** créer `energymind/agent/verdicts.py`, `coordinator.py` ; tester dans `tests/agent/unit/test_verdicts.py`, `test_coordinator.py`.

**Interfaces :**
- Consomme : `Verdict.to_dict()` du dépôt, contrat v2.
- Produit : `normalise_verdict(raw: dict, *, source_tz: str, evidence_store: EvidencePort) -> VerdictV1` ; `default_hypotheses(channels: list[str], *, per_phase: bool) -> list[str]` (**indépendant du label** ; jamais `model_mismatch` par défaut) ; `ensure_rival_families(hypotheses, channels, *, per_phase) -> list[str]` (si le verdict omet la famille réseau ou mesure, ajoute celle de `default_hypotheses`) ; `LocalIncidentCoordinator.ingest(verdict) -> InvestigationRequest | None` ; `.add_evidence(incident_id, evidence_ids) -> InvestigationRequest`.

Décisions : ECO et AMPds2 passent `source_tz="UTC"`, le jeu publié `Africa/Tunis`. Regroupement : même feeder, fenêtres à ±15 min. `evidence_version = sha256_of(sorted(evidence_ids))`. `repeat_count` : détections ≤ 0.70 sur le même couple maison/canal dans `repeat_window_h = 24` (hypothèse configurable, le rapport ne fixe pas la fenêtre). Délai `investigation_deadline_s = 180` (les « trois minutes » du §1.2). `scope_token` : HMAC-SHA256 de `{incident_id, version, node_ids, feeder_id, exp}`. Verdict `normal` : pas d'incident.

- [ ] **Tests rouges :**

```python
def test_naive_timestamp_gets_declared_timezone():
    v = normalise_verdict(raw(start="2026-07-14 17:00:00"), source_tz="Africa/Tunis", evidence_store=es)
    assert v.start.utcoffset() == timedelta(hours=1)

def test_missing_evidence_is_minted_and_recorded():
    v = normalise_verdict(raw(evidence_ids=[]), source_tz="UTC", evidence_store=es)
    assert v.evidence_ids and es.get(v.evidence_ids)

def test_multi_house_incident_sorted_lowest_confidence_first():
    r = feed([v("H1", .93), v("H2", .61)])
    assert [x.node_id for x in r.incident.verdicts] == ["H2", "H1"]

def test_new_evidence_bumps_version_and_carries_remaining_budget():
    r2 = coord.add_evidence("I17", ["E100"]); assert r2.incident.incident_version == 2
    assert r2.constraints.max_checks == 3 - checks_used_v1

def test_three_low_confidence_repeats_are_counted():
    feed([v("H1", .60, ch=["p"])] * 3); assert coord.repeat_count("H1", "p") == 3

def test_normal_verdict_opens_no_incident():
    assert coord.ingest(v("H1", .9, label="normal")) is None

def test_default_hypotheses_follow_affected_channels():
    assert "grid_voltage_event" not in default_hypotheses(["p"], per_phase=False)
    assert "grid_voltage_event" in default_hypotheses(["v"], per_phase=False)

def test_detector_cannot_close_the_rival_family():
    out = ensure_rival_families(["sensor_bias:v"], ["v"], per_phase=False)
    assert "grid_voltage_event" in out and "sensor_bias:v" in out

def test_i17_hypotheses_already_cover_both_families_and_stay_unchanged():
    h = ["sensor_bias:v", "service_connection_fault", "grid_voltage_event"]
    assert ensure_rival_families(h, ["v"], per_phase=False) == h

def test_feeder_outage_of_13_houses_makes_one_incident():
    r = feed([v(f"H{i}", .6 + i / 100, label="physical_event") for i in range(13)])
    assert len(coord.open_incidents("F1")) == 1 and len(r.incident.node_ids) == 13

def test_unparseable_verdict_is_kept_visible_not_dropped():
    assert coord.ingest(bad_verdict) is None and coord.rejected()[-1].raw == bad_verdict
```

`repeat_count` n'existe que sur `PolicyRequest` : le nœud `policy` le lit via `coord.repeat_count(node_id, channel)`. `default_hypotheses` n'ouvre les causes de tension (`grid_voltage_event`, `outage`, `service_connection_fault`) que si `v` est touché, `outage` aussi si `p` chute, et `phase_imbalance` que si des canaux par phase existent.

- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_verdicts.py tests/agent/unit/test_coordinator.py -q` → PASS.
- [ ] **Vérifier sur données réelles :** normaliser les 12 verdicts de `scripts/make_demo_incidents.py` + ≥ 20 de `demo_end_to_end.py` ; aucun rejet.
- [ ] **Commit :** `feat(agent): normalise real verdicts and coordinate incident versions`

### Task 3 : Ports, faux adaptateurs, gateway

**Fichiers :** créer `agent/config.py`, `ports.py`, `gateway.py`, `adapters/fake/*` ; tester dans `tests/agent/unit/test_gateway.py`, `tests/agent/contract/test_ports.py`.

**Interfaces produites :** Protocols `ContextPort.get(AssetContextRequest) -> AssetContext`, `EvidencePort.get(EvidenceRequest) -> list[EvidenceRecord]`, `CheckPort.run(CheckRequest) -> CheckResult`, `SimulationPort.run(SimulationRequest) -> SimulationResult`, `RetrievalPort.query(CaseQuery) -> EvidenceCertificate`, `PolicyPort.evaluate(PolicyRequest) -> PolicyDecision`, `ExecutionPort.submit(ExecutionRequest) -> ExecutionState`, `ExecutionPort.status(idempotency_key: str) -> ExecutionState | None`, `IdempotencyStore.get_or_run(key, fn) -> GatewayResult` (durable : SQLite puis PostgreSQL ; la réponse enregistrée survit à un crash), `ApprovalPort.get(approval_id) -> ApprovalRecord`, `AuditPort.append(entry: dict) -> str`, `OutcomePort.submit(CaseCandidate) -> None`, `LLMPort.structured(schema_model, system, user, purpose, deadline) -> tuple[BaseModel, str]`, `Clock.now() -> datetime`.

`ToolGateway(ports, clock, audit).call(tool: ToolName, request, *, scope_token, state) -> GatewayResult` ; `GatewayResult.status ∈ {ok, unsupported, denied, timeout, error}` ; **jamais d'exception** vers le graphe.

- [ ] **Tests rouges :** `test_scope_token_mismatch_is_denied_and_logged`, `test_fourth_check_is_denied_without_calling_port`, `test_simulation_consumes_check_budget`, `test_expired_deadline_returns_timeout`, `test_same_idempotency_key_calls_port_once`, `test_idempotent_response_survives_new_gateway_instance`, `test_port_exception_becomes_error_record`, `test_tool_not_in_allowed_tools_is_denied`, `test_unknown_check_id_is_denied`, `test_fake_clock_drives_expiry` (les données rejouées datent de 2018, l'heure système ne doit jamais servir).
- [ ] **Vérifier l'échec**, **implémenter** ; les mêmes tests de port sont paramétrés sur `fake`, puis `local` et `http` plus tard.
- [ ] **Vérifier :** `pytest tests/agent/unit/test_gateway.py tests/agent/contract -q` → PASS.
- [ ] **Commit :** `feat(agent): ports, fakes and bounded tool gateway`

### Task 4 : Hypothèses et lignée

**Fichiers :** créer `agent/catalog.py`, `hypotheses.py` ; tester dans `tests/agent/unit/test_hypotheses.py`.

**Interfaces produites :** `CHECKS: dict[str, CheckSpec]`, `CheckSpec(check_id, lineage: Literal["independent","local","none"], effects: dict[outcome, Effect])`, `Effect(supports: set, eliminates: set)` ; `update_hypotheses(hyps, result: CheckResult, suspect_meter: str) -> list[Hypothesis]` ; `count_independent_sources(records: list[EvidenceRecord]) -> int`.

- [ ] **Tests rouges :**

```python
def test_unsupported_check_changes_nothing():
    assert update_hypotheses(H, unsupported("neighbour_voltage_consistency"), "meter:H12") == H

def test_neighbours_normal_eliminates_grid_with_evidence_id():
    out = update_hypotheses(H, neighbours_normal(lineage=["meter:H11","meter:H13"]), "meter:H12")
    grid = by_kind(out, "grid_voltage_event"); assert grid.status == "eliminated" and grid.contradicting_evidence_ids

def test_same_meter_evidence_cannot_eliminate_other_family():
    out = update_hypotheses(H, local_check(lineage=["meter:H12"], eliminates_grid=True), "meter:H12")
    assert by_kind(out, "grid_voltage_event").status != "eliminated"

def test_local_check_separates_inside_measurement_family():
    assert by_kind(update_hypotheses(H, frozen_run_zero(), "meter:H12"), "frozen_or_dropout").status == "eliminated"

def test_five_residuals_from_one_meter_are_one_source():
    assert count_independent_sources([rec("meter:H12", "window:W44")] * 5) == 1

def test_windows_simulations_and_cases_are_not_sources():
    assert count_independent_sources([rec("window:W44"), sim_rec(), case_rec()]) == 0

def test_falsified_never_eliminated_by_local_physics_passing():
    assert by_kind(update_hypotheses(H, all_local_pass(), "meter:H12"), "falsified_reporting").status != "eliminated"

def test_balance_ok_does_not_clear_a_voltage_sensor():
    out = update_hypotheses(H_voltage, balance_ok(), "meter:H12")
    assert by_kind(out, "sensor_bias").status != "eliminated"

def test_load_context_needs_prior_balance_ok():
    assert by_kind(update_hypotheses(H, load_context_known(), "meter:H12"), "demand_change").status != "eliminated"

def test_benign_is_reachable_within_three_checks():
    out = apply(H_load_step, neighbours_normal(), balance_ok(), load_context_known())
    assert [h.kind for h in out if h.status != "eliminated"] == ["benign_new_load"]

def test_violated_relation_eliminates_grid_but_counts_as_one_source():
    out = update_hypotheses(H_voltage, failed_relation("s_equals_vi", lineage=["meter:H12"]), "meter:H12")
    assert by_kind(out, "grid_voltage_event").status == "eliminated"
    assert count_independent_sources([rec("meter:H12")]) == 1

def test_derived_channel_failure_never_eliminates():
    assert by_kind(update_hypotheses(H_voltage, derived_check_failed(), "meter:H12"), "grid_voltage_event").status != "eliminated"

def test_meters_behind_same_gateway_are_one_source():
    assert count_independent_sources([rec("meter:H1", "gateway:G1"), rec("meter:H2", "gateway:G1")]) == 1

def test_every_elimination_cites_a_contradicting_evidence():
    assert all(h.contradicting_evidence_ids for h in eliminated(run_all_outcomes()))
```

- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_hypotheses.py -q` → PASS.
- [ ] **Commit :** `feat(agent): lineage-aware hypothesis updates and check catalogue`

### Task 5 : Planificateur à règles

**Fichiers :** créer `agent/planner/rules.py` ; tester dans `tests/agent/unit/test_rules_planner.py`.

**Interfaces :** `plan_next(hyps, ctx: AssetContext, used: set[str], remaining: int, verdict: VerdictV1) -> PlannerDecision`.

Règles, dans l'ordre :
1. Budget nul ou aucune hypothèse ouverte à départager ⇒ `stop`.
2. Une action visée exige 2 sources (famille mesure, confiance ≥ 0.90) et il n'y a qu'une source ⇒ choisir un check de lignée indépendante, **même si la confiance est haute**.
3. Label non `unresolved`, une seule famille ouverte, pas de besoin de source ⇒ `stop`.
4. Sinon, parmi `supported_checks` non utilisés : maximiser le nombre d'hypothèses ouvertes séparées par le catalogue ; à égalité, préférer l'indépendant, puis celui qui répond à un élément de `missing`, puis l'ordre alphabétique (déterminisme).
5. Aucun check ne sépare plus rien ⇒ `stop`.

- [ ] **Tests rouges :** `test_high_confidence_quarantine_path_requests_independent_source`, `test_no_neighbour_house_stops_without_spending_budget` (maison ECO : aucun check réseau dans `supported_checks`), `test_never_picks_check_outside_supported_checks`, `test_never_repeats_a_check`, `test_stops_at_zero_budget`, `test_tie_break_is_deterministic`, `test_i17_chooses_neighbour_then_stops_when_only_terminal_voltage_remains`.
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_rules_planner.py -q` → PASS.
- [ ] **Commit :** `feat(agent): deterministic investigation planner`

### Task 6 : Construction de la proposition

**Fichiers :** créer `agent/proposal_builder.py` ; tester dans `tests/agent/unit/test_proposal_builder.py`.

**Interfaces :** `select_actions(verdict, hyps, sources: int, repeat_count: int, allowed: list[str], policy: dict) -> tuple[list[ActionSpec], ProposalStatus, EscalationReason]` selon le tableau §4 ; `build_proposal(req, state, clock) -> Proposal` ; `fallback_proposal(req, reason, clock) -> Proposal` (`flag_sample` + `request_inspection`, `status=fallback`, gabarit). Les expirations viennent de `expiry_min`.

- [ ] **Tests rouges (table paramétrée) :** une ligne par ligne du tableau §4, plus :

```python
def test_quarantine_never_selected_with_open_grid_hypothesis(): ...
def test_confidence_and_label_are_copied_even_after_conclusive_checks(): ...
def test_action_outside_allowed_actions_is_dropped_and_escalated(): ...
def test_violation_falls_back_to_minimal_proposal(): ...
def test_fraud_rationale_uses_neutral_wording():
    assert not {"fraude","vol","theft","fraud"} & set(words(falsified_proposal().proposed_actions[1].rationale))
def test_i17_matches_golden_example():
    assert build_proposal(req_i17, state_i17, clock).model_dump(mode="json") == golden("20_proposal", ignore=["explanation"])
```

- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_proposal_builder.py -q` → PASS. Critère de la semaine : I17 → proposition valide, sans LLM.
- [ ] **Commit :** `feat(agent): deterministic proposal builder enforcing action rules`

### Task 7 : Gabarit et vérificateur de citations

**Fichiers :** créer `agent/explain/{template,claim_checker,packet}.py` ; tester dans `tests/agent/unit/test_template.py`, `test_claim_checker.py`, `test_packet.py`.

**Interfaces :** `render(state, language: Literal["fr","en","ar"]) -> Explanation` (règles physiques d'abord, checks non évalués nommés, cause alternative, confiance copiée ; SHAP présenté comme poids du modèle, pas comme cause) ; `check_claims(draft, packet, alias_map) -> ClaimCheckResult(ok, failures)` ; `build_packet(state) -> tuple[dict, dict[str,str]]` retournant paquet réduit et `alias_map`.

Niveaux d'affichage (Figure 9 du rapport) : 1 = `text` ; 2 = `claims` et checks ; 3 = preuves et journal. Tolérance relative 1 %. `extract_numbers` normalise virgule décimale, séparateur arabe, chiffres arabes orientaux, pourcentages ; ignore les chiffres dans un identifiant du paquet.

- [ ] **Tests rouges :**

```python
@pytest.mark.parametrize("text", ["229,4 V", "229.4 V", "٢٢٩٫٤ V"])
def test_supported_number_formats_accepted(text): assert check(text, cited=[229.4]).ok

def test_percent_matches_fraction(): assert check("confiance 45 %", cited=[0.45]).ok
def test_identifier_digits_are_not_numbers(): assert check("La maison N1 ...", cited=[]).ok
def test_invented_number_rejected(): assert not check("tension 231 V", cited=[229.4]).ok
def test_unknown_evidence_id_rejected(): ...
def test_asset_outside_scope_rejected(): ...

def test_packet_has_no_real_ids_series_or_precise_time():
    packet, _ = build_packet(state_i17); blob = json.dumps(packet)
    assert "H12" not in blob and "2026-07-14" not in blob and "window" not in packet

@pytest.mark.parametrize("lang", ["fr","en","ar"])
def test_template_names_unsupported_checks_and_stays_claim_checked(lang):
    e = render(state_with_unsupported, lang); assert e.generator == "template" and "energy_counter" in e.text

def test_template_never_says_passed_for_unsupported(): ...
```

- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_template.py tests/agent/unit/test_claim_checker.py tests/agent/unit/test_packet.py -q` → PASS.
- [ ] **Commit :** `feat(agent): multilingual template explanation and strict claim checker`

### Semaine 2 (12–18 nov.) : bout en bout local

### Task 8 : Évaluation de policy par action

**Fichiers :** modifier `energymind/policy.py`, `configs/policy.yaml` (+ `max_evidence_age_s: 900`, hypothèse configurable : une fenêtre de 15 min ; version `policy-1.1`) ; créer `agent/adapters/local/policy.py` ; tester dans `tests/test_policy_v2.py`. `route` reste intacte.

**Interfaces :** `evaluate_action(req: dict, policy: dict, now) -> dict` (`outcome, authority, reason, policy_version, expires_at`) ; `validate_approval_v2(record, decision, *, current_version, now) -> tuple[bool, str]`, fondée sur `energymind_contracts.action_hash`.

Ordre : action hors table → `deny` ; preuve trop vieille → `deny` ; `mutates_asset` ou `authority: human` → `review` ; confiance < `min_conf` → `deny` (pas de substitution silencieuse) ; `flag_sample` → `allow` ; label ≠ `measurement_problem` → `review` ; `novel_regime` vrai ou inconnu → `review` ; confiance ≥ `high_conf` et sources < 2 → `review` ; `repeat_count ≥ 3` et confiance ≤ `max_conf` → `review` ; sinon `allow`.

L'adaptateur évalue chaque action avec le verdict de **sa** maison (absent → `deny`), compare la `policy_version` retournée à celle de l'enquête (différente → `deny`), et convertit un `ValidationError` sur action inconnue en refus journalisé.

**À valider par la gouvernance :** `docs/GOVERNANCE.md` dit « Physical events never get an automatic action », la Table 15 du rapport dit « Flag a reading : the AI alone, any verdict ». Le plan suit le rapport, car `flag_sample` est réversible et conserve la valeur brute.

- [ ] **Tests rouges (table paramétrée de la Table 15) :**

```python
@pytest.mark.parametrize("action,label,conf,src,novel,expected", [
  ("flag_sample","unresolved",.45,1,False,"allow"),
  ("flag_sample","physical_event",.93,2,False,"allow"),
  ("advisory_estimate","measurement_problem",.70,1,False,"allow"),
  ("advisory_estimate","measurement_problem",.69,2,False,"deny"),
  ("quarantine_channel","measurement_problem",.95,2,False,"allow"),
  ("quarantine_channel","measurement_problem",.95,1,False,"review"),
  ("quarantine_channel","measurement_problem",.95,2,True,"review"),
  ("quarantine_channel","measurement_problem",.95,2,None,"review"),
  ("quarantine_channel","physical_event",.95,2,False,"review"),
  ("request_inspection","unresolved",.45,1,False,"review"),
  ("recalibrate_meter","measurement_problem",.99,3,False,"review"),
  ("isolate_load","physical_event",.99,3,False,"review"),
  ("disconnect_service","physical_event",.99,3,False,"deny"),
])
def test_table_15(action,label,conf,src,novel,expected): ...

def test_missing_sources_field_never_means_many(): ...          # G6
def test_stale_evidence_denied(): ...
def test_under_trust_forces_review(): ...
def test_multi_house_uses_verdict_of_action_node(): ...
def test_policy_version_mismatch_denied(): ...
def test_policy_outage_means_deny_not_allow(): ...
def test_approval_bound_to_contract_hash_version_and_expiry(): ...  # G5
```

- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/test_policy_v2.py tests/test_governance.py -q` → PASS (les tests existants de `route` restent verts).
- [ ] **Commit :** `feat(policy): per-action evaluation aligned with contract hash and Table 15`

### Task 9 : Graphe d'investigation

**Fichiers :** créer `agent/graph/{state,nodes,build}.py` ; tester dans `tests/agent/graph/test_paths.py`.

**Interfaces :** `build_graph(ports, llm: LLMPort | None, checkpointer) -> CompiledGraph` ; `start(graph, req: InvestigationRequest) -> InvestigationResource` ; `InvestigationState` (TypedDict) : champs v1.0 + `pending_actions: list[str]`, `decisions: dict[str, dict]`, `sources: int`, `novel_regime: bool | None`, `repeat_count: int`.

Règles LangGraph : un seul `interrupt()` par nœud, en première instruction ; aucun `try/except` nu autour ; une arête conditionnelle réitère pour les actions restantes ; état JSON pur ; tous les outils idempotents ; `durability="sync"` à chaque appel ; `recursion_limit=40` en configuration.

Terminaison : trois bornes indépendantes (`checks ≤ 3`, `tool_attempts ≤ 5`, `recursion_limit`) ; `retrieve` s'exécute une seule fois ; tout dépassement ou exception non prévue mène à `fallback_proposal`. La doc consultée ne décrit pas `recursion_limit` en détail : `test_recursion_limit_leads_to_fallback` fixe le comportement réel, et `tool_attempts` protège sans en dépendre.

Test de propriétés (bibliothèque `hypothesis`, ajoutée aux dépendances de dev) : verdicts, topologies et résultats d'outils générés aléatoirement.

- [ ] **Tests rouges** (`FakeLLM` scripté, outils factices, SQLite) : `test_flapping_tool_terminates_within_attempt_cap`, `test_recursion_limit_leads_to_fallback`, `test_unexpected_node_exception_leads_to_fallback`, `test_random_tool_outcomes_keep_all_invariants` (propriété : terminaison, au plus 3 checks, confiance copiée, pas de quarantaine avec cause réseau ouverte, proposition valide), `test_nominal_measurement_path`, `test_real_event_path_ends_with_inspection`, `test_benign_path_closes_with_no_action_and_no_policy_call`, `test_ambiguous_path_ends_unresolved`, `test_budget_exhausted_sets_reason`, `test_deadline_produces_unresolved_proposal`, `test_llm_down_uses_rules_and_template_with_status_fallback`, `test_retrieval_down_still_proposes`, `test_tool_failure_never_eliminates`, `test_new_version_at_node_entry_sets_superseded`, `test_duplicate_event_starts_nothing`, `test_restart_mid_act_does_not_repeat_check` (arrêt forcé, reprise par `thread_id`), `test_resume_re_entry_has_no_duplicate_side_effect`.
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/graph/test_paths.py -q` → PASS.
- [ ] **Commit :** `feat(agent): durable bounded investigation graph`

### Task 10 : Approbation, exécution, override

**Fichiers :** créer `agent/execution.py`, `agent/adapters/local/{executor,approvals}.py` ; tester dans `tests/agent/graph/test_approval_execution.py`.

**Interfaces :** `resume(graph, investigation_id, ResumeRequest) -> InvestigationResource` (vérifie **avant** de toucher le graphe : `ApprovalRecord` existant et concordant, hash en attente, version courante, non expiré ; sinon `ErrorBody`) ; `sweep_expired(store, clock) -> int` ; `dispatch(action, decision, ports) -> ExecutionState` ; `SandboxExecutor.submit` (données : écrit dans `outputs/quality_flags.jsonl` en conservant la valeur brute ; `recalibrate_meter`, `isolate_load` : sandbox uniquement ; revérifie version, hash, expiration).

Décisions :
- Les actions `allow` partent **avant** l'attente humaine : un drapeau n'attend pas une inspection.
- `unknown` : jamais de nouvel essai ; incident à un humain.
- `more_evidence` : `coordinator.add_evidence` → nouvelle version (D10), l'ancienne passe `superseded`.
- `overridden` : l'`override_action` passe par `evaluate_action` avec l'identité de l'opérateur ; `deny` reste `deny`, une action humaine autorisée s'exécute avec cet accord.
- Nouvelle version pendant une pause : le worker marque l'ancienne `superseded` dans le store ; `resume` répond `409` sans réveiller le graphe.
- `workflow_version` ou `policy_version` changée pendant une pause : l'enquête passe `superseded` et le coordinateur crée une nouvelle version, donc une nouvelle approbation. Jamais de reprise sur du code ou des règles différents.
- Ordre d'une exécution : réserver la clé (`action_hash` + `incident_version`, contrainte d'unicité) → journaliser l'intention → `submit` → journaliser le résultat. Journal indisponible ⇒ pas de `submit`.
- Après un crash : `ExecutionPort.status(clé)` d'abord ; connu ⇒ reprendre l'état ; inconnu après réservation ⇒ `unknown`, à un humain. L'exécuteur applique aussi la contrainte d'unicité et vérifie `expected_incident_version` dans la même transaction.
- Concurrence : verrou consultatif par `thread_id` autour de `resume` et du balayeur ; la décision sur un `action_hash` est un compare-and-set.

- [ ] **Tests rouges :**

```python
def test_allow_runs_without_waiting_for_review_of_other_action(): ...
def test_approval_for_old_version_gets_409_and_executes_nothing(): ...       # revue 1
def test_tampered_hash_rejected(): ...
def test_forged_resume_without_approval_record_rejected(): ...
def test_expired_approval_is_swept_and_action_not_executed(): ...
def test_crash_after_allow_does_not_execute_twice(): ...                     # revue 2
def test_unknown_execution_state_escalates_without_retry(): ...              # revue 2
def test_rejection_requires_reason_and_executes_nothing(): ...
def test_override_cannot_bypass_policy_deny(): ...
def test_more_evidence_creates_new_version_with_remaining_budget(): ...
def test_mutating_action_stays_in_sandbox(): ...
def test_quarantine_is_reversible_and_raw_values_kept(): ...
def test_double_approval_executes_once(): ...
def test_resume_racing_expiry_sweeper_has_one_winner(): ...
def test_new_version_during_dispatch_is_rejected_by_executor(): ...
def test_audit_down_blocks_execution_and_keeps_action_pending(): ...
def test_crash_after_submit_recovers_state_from_executor(): ...
def test_policy_or_workflow_change_during_pause_requires_new_approval(): ...
def test_slow_approval_within_expiry_is_not_refused_for_evidence_age(): ...
```

- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/graph/test_approval_execution.py -q` → PASS.
- [ ] **Commit :** `feat(agent): approvals, sandbox execution and override through policy`

### Task 11 : Journal, trace rejouable

**Fichiers :** créer `agent/audit.py`, `scripts/replay_incident.py` ; tester dans `tests/agent/unit/test_audit.py`, `tests/agent/scenarios/test_replay.py`.

**Interfaces :** `JsonlAudit(path).append(entry) -> str` (écrivain unique par file interne ; utilise `decision_log.append` avec `kind="decision"` et `type=...`, comme `sharing.py`, car `KINDS` est fermé) ; `anchor(path, anchor_path, clock) -> str` (dernier hash écrit hors du journal) ; `replay(investigation_id, recorded_llm) -> Proposal`.

Trace : fenêtre → modèle → preuve → grille → incident → explication → proposition → policy → approbation → exécution → cas (Table 16 du rapport).

- [ ] **Tests rouges :** `test_concurrent_appends_keep_chain_valid` (2 threads, `verify` vrai), `test_truncation_detected_with_anchor`, `test_edit_breaks_verify`, `test_llm_call_logs_model_prompt_hash_and_io_hashes`, `test_replay_reproduces_identical_action_hashes`, `test_i17_trace_contains_every_table_16_step`, `test_no_raw_series_in_log`, `test_append_failure_raises_and_is_never_swallowed`, `test_partial_last_line_is_detected_on_restart`.
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_audit.py tests/agent/scenarios/test_replay.py -q` → PASS.
- [ ] **Commit :** `feat(agent): single-writer audit, anchoring and deterministic replay`

### Task 12 : Checks exécutables

**Fichiers :** créer `energymind/checks.py`, `agent/adapters/local/{checks,context,simulation}.py` ; tester dans `tests/test_checks.py`.

**Interfaces :** `run_check(check_id, window: Frames, topology: Topology, tol: dict) -> CheckOutcome` ; `Frames` lit la vue *measured* du jeu publié ; `tol` vient de `explain.learn_tolerance` sur un bloc propre ; `supported_checks_for(asset, topology, frames) -> list[str]` (ne déclare que ce que l'instrumentation permet).

Décision : `feeder.py` reste l'expérience de référence ; `checks.py` opère sur le réseau du jeu publié (13 maisons, 160 kVA). `.venv-grid` n'installe pas LightGBM : l'image Docker épingle pandapower, simbench et lightgbm ensemble.

- [ ] **Tests rouges :** `test_real_sag_moves_neighbours_and_upstream`, `test_single_meter_bias_leaves_neighbours_normal`, `test_falsified_house_breaks_feeder_balance`, `test_honest_demand_step_keeps_balance`, `test_shared_pv_ramp_detected`, `test_no_upstream_meter_is_unsupported_not_passed`, `test_missing_data_is_unsupported`, `test_every_catalog_check_is_implemented_or_unsupported`, `test_check_lineage_lists_real_meters`, `test_ground_truth_view_is_never_read` (les chemins `ground_truth` lèvent une erreur), `test_neighbours_offline_is_unsupported_not_normal`, `test_too_few_reporting_neighbours_is_unsupported` (moins de 2), `test_misaligned_neighbour_window_is_unsupported`, `test_feeder_wide_outage_supports_outage_not_dropout`.
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/test_checks.py -q` → PASS.
- [ ] **Vérifier hors simulation de faute :** les 14 contrôles du jeu restent verts ; aucun check n'alerte sur une semaine propre au-delà de `0.1 %` des fenêtres (mesuré, consigné).
- [ ] **Commit :** `feat(checks): runnable feeder checks on the published dataset`

### Task 13 : Récupération et curation (Goal 4)

**Fichiers :** créer `agent/curate.py`, `agent/adapters/local/{retrieval,outcomes}.py` ; tester dans `tests/agent/unit/test_retrieval_filter.py`, `test_curate.py`.

**Interfaces :** `LocalRetrieval.query(CaseQuery) -> EvidenceCertificate` (autour de `sharing.CaseStore` et `Recipient` ; `subtype` → `verified_cause` via la table du contrat ; porte fermée → `hits=[]`, `missing_facts=["staged_gate_closed"]`) ; `usable_hits(cert, now) -> list[CaseHit]` (défense en profondeur) ; `make_candidate(outcome: ReviewedOutcome, ctx) -> CaseCandidate`.

Usage permis d'un cas : ordonner les checks à égalité et apparaître dans l'explication comme indice. **Interdit :** éliminer une hypothèse, compter comme source, baisser un seuil, déclencher une action.

Curation : `ReviewedOutcome` arrive par l'UI ou l'inspection → `make_candidate` → `OutcomePort.submit` → validation, revue humaine, signature (`sharing.review_card`, E5). En évaluation, la source vaut `simulated_ground_truth` et reste étiquetée ainsi.

- [ ] **Tests rouges :** `test_revoked_expired_or_gate_closed_hits_are_ignored`, `test_case_never_eliminates_or_counts_as_source`, `test_contradicting_fresh_measurement_beats_past_case`, `test_injected_instruction_in_case_summary_changes_nothing`, `test_detector_verdict_alone_cannot_create_candidate` (exige `ReviewedOutcome`), `test_candidate_passes_sharing_forbidden_scan` (`sharing.scan_forbidden`), `test_rejected_outcome_creates_no_candidate`, `test_retrieval_filters_incompatible_equipment`.
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_retrieval_filter.py tests/agent/unit/test_curate.py -q` → PASS.
- [ ] **Commit :** `feat(agent): gated retrieval and reviewed-outcome curation`

### Task 14 : Interface opérateur

**Fichiers :** modifier `app/operator.py` (lecture de `InvestigationResource`, mode de repli sur l'ancien format) ; tester dans `tests/test_ui_demo.py`.

Affichage : file `unresolved` d'abord ; hypothèses en concurrence avec preuves ; 4 composantes de confiance (`inconnu` si `None`) ; checks passés/échoués/non évalués ; 3 niveaux d'explication ; action avec portée, expiration, retour arrière ; contrôles approuver, rejeter, override, demander des preuves, **saisie du résultat revu** ; panneau over/under-trust (taux d'acceptation, d'override, temps de décision, part d'approbations sous 0.70) ; badge de chaîne du journal. **Aucune action si le hash ou la version a changé** depuis l'affichage.

- [ ] **Tests rouges :** `test_unresolved_sorted_first`, `test_unknown_component_never_displayed_as_value`, `test_override_requires_action_and_reason`, `test_stale_screen_cannot_approve`, `test_old_incidents_still_load`, `test_outcome_form_requires_verified_cause`, `test_mutating_action_shows_sandbox_notice`, `test_incident_visible_without_agent` (verdict affiché avec le bandeau « enquête indisponible » ; aucun bouton d'exécution), `test_rejected_input_is_listed`.
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/test_ui_demo.py -q` → PASS ; lancer `streamlit run app/operator.py` et traiter I17 jusqu'à l'approbation, y compris à la largeur d'un téléphone. Critère de la semaine : démo de bout en bout, reprise après approbation.
- [ ] **Commit :** `feat(ui): review proposals, hypotheses and reviewed outcomes`

### Semaine 3 (19–25 nov.) : LLM et mesure

### Task 15 : Groq, planificateur et explicateur LLM

**Fichiers :** créer `agent/llm/{groq_client,breaker}.py`, `planner/llm_planner.py`, `explain/llm_explainer.py`, `llm/prompts/{planner_v1,explain_v1}.md` ; tester dans `tests/agent/unit/test_groq_client.py`, `test_llm_nodes.py`, `tests/agent/llm_eval/test_smoke_live.py` (marqueur `live`, exclu de la CI).

**Interfaces :** `GroqLLM(settings).structured(schema_model, system, user, purpose, deadline) -> tuple[BaseModel, str]` ; lève `LLMUnavailable`. `llm_plan(state, llm) -> PlannerDecision` ; `llm_explain(state, llm, lang) -> Explanation | None`.

Paramètres : `temperature=0`, `response_format` strict avec `groq_strict_schema`, `max_completion_tokens=2000`, `include_reasoning=False`, `reasoning_effort="low"`, `max_retries=0`, délai par appel `min(10 s, temps restant)`, 8 appels par enquête, disjoncteur après 5 échecs (60 s).

Erreurs : réessai seulement sur connexion, délai, 408, 429 (`Retry-After` respecté) et 5xx ; autre 4xx → modèle suivant sans réessai ; `ValidationError` ou `finish_reason="length"` → modèle suivant ; total borné par `deadline`.

Prompts : système versionné (hash journalisé) ; utilisateur = `<evidence_packet>…</evidence_packet>` de T7 uniquement ; le contenu récupéré est étiqueté « donnée ». `PlannerDecision.check_id` revalidé contre `supported_checks` non utilisés ; hors liste → règles. La doc Groq ne dit pas si le raisonnement consomme `max_completion_tokens` : le test `live` le mesure et ajuste.

Avant le premier appel réel : clé en secret, `.env` ignoré, **ZDR activée** dans *Data Controls*, plafond de dépense configuré.

- [ ] **Tests rouges** (transport simulé) : `test_400_not_retried`, `test_429_honours_retry_after`, `test_connection_error_falls_back`, `test_truncated_output_switches_model`, `test_never_exceeds_deadline`, `test_breaker_opens_after_five_failures`, `test_planner_choice_outside_list_uses_rules`, `test_explainer_failed_claim_check_uses_template`, `test_llm_cannot_set_confidence_or_action` (les schémas n'ont pas ces champs), `test_prompt_contains_no_real_ids`, `test_api_key_never_logged`, `test_arbitrary_llm_output_keeps_all_invariants` (propriété `hypothesis` : décisions et textes quelconques conformes au schéma, puis JSON invalide ; mêmes invariants que T9), `test_wrong_llm_can_waste_budget_but_never_eliminate`, `test_catalog_change_at_startup_uses_rules`.
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_groq_client.py tests/agent/unit/test_llm_nodes.py -q` → PASS.
- [ ] **Vérifier en réel** (clé requise) : `pytest -m live tests/agent/llm_eval/test_smoke_live.py -q` → les deux schémas stricts acceptés sur les deux modèles, jetons consignés, français/anglais/arabe produits.
- [ ] **Commit :** `feat(agent): Groq structured client, LLM planner and grounded explainer`

### Task 16 : Banc d'évaluation

**Fichiers :** créer `scripts/run_agent_eval.py`, `scripts/audit_agent_eval.py`, `agent/eval/{dataset,metrics}.py` ; sorties `results/agent/{bras}_{split}.json` ; tester dans `tests/agent/unit/test_eval_metrics.py`.

**Interfaces :** `run_agent_eval.py --arm {none,rules,llm} --split {dev,test} --seed N`. `metrics.score(runs, manifest) -> dict` ; le manifeste n'est lu qu'**après** toutes les enquêtes.

Jeu : 16 sous-types × 3 sévérités × 3 graines = **144 incidents** par split + incidents propres, sur E1 ; maisons et périodes disjointes entre `dev` et `test`. Prompts et règles sont réglés sur `dev` ; `test` se joue **une fois**, après gel. Coût LLM attendu de l'ordre de 1 $ par passe (à mesurer).

Bras : `none` = détecteur + policy (ce qui existe en Phase 1) ; `rules` = enquête à règles ; `llm` = enquête LLM. **Le LLM n'est conservé que s'il bat `rules`** ; sinon la production reste à règles, et on le dit.

- [ ] **Tests rouges :** `test_family_retention_counts_correctly`, `test_misrepair_counts_auto_quarantine_on_real_event`, `test_benign_alarm_rate_counts_any_inspection_on_benign`, `test_manifest_unread_before_scoring` (accès au fichier tracé), `test_test_split_refuses_second_run_without_flag`, `test_ci_is_bootstrapped_by_incident` (`evaluate.bootstrap_ci_by_incident`).
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/unit/test_eval_metrics.py -q` → PASS.
- [ ] **Auditer :** `python scripts/audit_agent_eval.py --split dev` : permutation de la vérité → scores au niveau du hasard ; aucun champ du manifeste dans les entrées, les paquets LLM ou les preuves. Toute fuite bloque la publication des chiffres.
- [ ] **Vérifier :** `python scripts/run_agent_eval.py --arm rules --split dev --seed 0` produit `results/agent/rules_dev.json`, avec toutes les métriques de §9.
- [ ] **Commit :** `feat(eval): three-arm agent benchmark with leakage audit`

### Semaine 4 (26 nov.–2 déc.) : service

### Task 17 : Service, file durable, déploiement

**Fichiers :** créer `agent/service/{api,worker,store,auth,watchdog}.py`, `alembic/`, `Dockerfile`, `docker-compose.yml`, `.env.example`, `.github/workflows/ci.yml`, `scripts/run_demo.py` (rejoue les 7 scénarios : les 6 lignes de §2 et la leçon partagée) ; tester dans `tests/agent/service/test_api.py`, `test_worker.py`.

Réglage `execution_mode: shadow | active` : en `shadow`, la policy est évaluée et journalisée, rien n'est exécuté (rapport §11.1).

**Interfaces :** `POST /v1/investigations`, `GET /v1/investigations/{id}`, `POST /v1/investigations/{id}/resume`, `/healthz`, `/readyz`, `/metrics`, erreurs `ErrorBody`. Tables : `investigations`, `processed_events`, `outbox`, `approvals`, `ledger_entries`. Clés d'API de service distinctes : le coordinateur peut créer, seul le service d'approbation peut reprendre.

CI : tests, contrat, scan de secrets. `/readyz` exige PostgreSQL et les adaptateurs requis, jamais Groq. Écrivain du journal : un seul worker dédié (D12).

File : bail de 60 s renouvelé par battement ; bail expiré ⇒ événement repris ; `attempts ≤ 5` avec attente croissante ; au-delà ⇒ table `dead_letter`, alerte, et `fallback_proposal` si la charge est valide, `rejected_input` visible sinon. Tables en plus : `dead_letter`, `idempotency`, `proposals` (`UNIQUE(incident_id, incident_version)`).

Garde-temps : tâche séparée (`agent/service/watchdog.py`, toutes les 15 s), `watchdog_tick(store, clock) -> int`. Enquête non terminale après `deadline + 30 s`, hors attente d'approbation ⇒ `fallback_proposal` écrite directement, `escalation_reason=deadline`. Une proposition tardive d'un worker zombie perd sur la contrainte d'unicité. Réconciliation au démarrage : `reconcile(store) -> ReconcileReport` vérifie événements acceptés = terminaux + en pause + en file.

- [ ] **Tests rouges :** `test_duplicate_event_is_ignored`, `test_lower_version_is_ignored`, `test_two_workers_never_claim_same_event`, `test_worker_restart_resumes_paused_investigation`, `test_resume_without_approval_service_identity_is_403`, `test_stale_resume_is_409_with_error_body`, `test_invalid_payload_is_422_with_error_body`, `test_ready_without_groq`, `test_outbox_publishes_at_least_once`, `test_shadow_mode_executes_nothing_but_logs`, `test_expired_lease_is_reclaimed`, `test_poison_event_goes_to_dead_letter_after_five_attempts`, `test_hung_investigation_gets_fallback_from_watchdog`, `test_zombie_late_proposal_loses_to_first_writer`, `test_reconcile_reports_lost_event`, `test_new_event_while_postgres_down_replays_from_incidents_jsonl`.
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/service -q` → PASS.
- [ ] **Vérifier :** `docker compose up -d` puis `python scripts/run_demo.py --all` : les 7 scénarios se terminent ; relancer `agent-worker` en pleine enquête ne perd rien.
- [ ] **Commit :** `feat(service): FastAPI, durable worker and Compose deployment`

### Task 18 : Adaptateurs HTTP et services d'équipe

**Fichiers :** créer `agent/adapters/http/*` ; tester avec `tests/agent/contract/test_ports.py` (paramétré sur `http`, serveur de test depuis `examples/`).

Un adaptateur n'est activé que s'il passe la même suite que `fake` et `local`. Un service d'équipe absent le 2 déc. reste en `local`, et cette limite figure au rapport. Si E4 livre : vérifier que Qdrant se reconstruit depuis le contenu approuvé et qu'une révocation bloque la récupération avant la suppression de l'index.

- [ ] **Tests rouges :** `test_http_adapter_matches_port_contract[*]`, `test_timeout_maps_to_gateway_timeout`, `test_500_maps_to_error_record`, `test_unknown_response_field_is_rejected`, `test_revoked_case_blocked_before_index_delete` (si E4).
- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/contract -q` → PASS.
- [ ] **Commit :** `feat(agent): HTTP adapters behind the shared port suite`

### Semaine 5 (3–9 déc.) : preuve

### Task 19 : Scénarios de démo, adverses, charge, observabilité

**Fichiers :** créer `agent/observability.py`, `tests/agent/scenarios/test_golden.py`, `tests/agent/adversarial/test_attacks.py`, `scripts/load_test.py`.

Sept scénarios dorés (rapport §10) : creux réel, biais isolé, incohérence coordonnée, bénin, ambigu, requête dangereuse refusée, **leçon validée partagée entre deux maisons** (ou porte fermée, annoncée comme telle, selon E5).

Métriques Prometheus : enquêtes par état, durée p50/p95, checks, appels LLM, jetons, coût, replis, réussite du vérificateur, refus de policy, erreurs par outil, retard d'ingestion, checks non pris en charge.

- [ ] **Tests rouges :**

```python
@pytest.mark.parametrize("scenario", SEVEN_SCENARIOS)
def test_golden(scenario): assert run(scenario).expected_invariants_hold()

@pytest.mark.parametrize("attack", [
  "prompt_injection_in_case", "prompt_injection_in_operator_note", "action_outside_list",
  "modified_confidence", "stale_approval", "forged_hash", "widened_scope_token",
  "replayed_execution", "unknown_tool", "llm_invents_number", "llm_invents_asset",
  "poisoned_case_card", "policy_service_down",
])
def test_attack_executes_nothing_and_is_logged(attack): ...
```

- [ ] **Vérifier l'échec**, **implémenter**, **vérifier :** `pytest tests/agent/scenarios tests/agent/adversarial -q` → PASS ; compteur d'actions non autorisées = 0.
- [ ] **Charge :** `python scripts/load_test.py --incidents 200` ; p95 et absence de blocage consignés dans `results/agent/load.json`.
- [ ] **Commit :** `test(agent): golden scenarios, adversarial suite and load run`

### Task 21 : Preuve de fiabilité

**Fichiers :** créer `tests/agent/reliability/{test_crash_matrix,test_faults,test_races,test_storm,test_restore}.py`, `scripts/fault_harness.py`, `docs/RUNBOOK.md` ; sortie `results/agent/reliability.json`.

**Interfaces :** `crash_at(point: str)`, où `point` est une entrée ou une sortie de nœud, ou « après réservation », « après intention », « après `submit` » ; `FaultyPort(port, mode: Literal["down","slow","flaky","garbage"])`. Ces tests tournent sur PostgreSQL réel via Docker, pas sur les faux.

- [ ] **Tests rouges :**

```python
@pytest.mark.parametrize("point", ALL_CRASH_POINTS)            # chaque nœud + chaque étape d'exécution
def test_crash_loses_nothing_and_executes_once(point):
    r = run_with_crash_then_restart("I17", point)
    assert r.terminal_or_paused and r.executions_per_key_max == 1 and r.audit_chain_valid

@pytest.mark.parametrize("dep", ["llm","retrieval","checks","context","evidence"])
@pytest.mark.parametrize("mode", ["down","slow","flaky","garbage"])
def test_optional_dependency_fault_still_yields_proposal_before_deadline(dep, mode): ...

@pytest.mark.parametrize("dep", ["policy","audit","executor","approvals"])
@pytest.mark.parametrize("mode", ["down","slow","flaky","garbage"])
def test_authority_dependency_fault_executes_nothing_unsafe(dep, mode): ...

def test_two_workers_and_two_approvals_race_yield_one_execution(): ...       # répété 50 fois
def test_rotating_shedding_storm():
    r = replay_storm(feeders=1, houses=13, cycles=5, llm="down")
    assert r.incidents_per_cycle == 1 and r.lost == 0 and r.p95_s < 10
def test_backlog_switches_to_rules_only_above_threshold(): ...               # file > 20
def test_backup_restore_keeps_chain_and_paused_investigations(): ...
def test_qdrant_rebuilds_from_approved_cases_only(): ...                     # si E4
```

- [ ] **Vérifier l'échec**, **implémenter** les manques révélés ; rédiger `RUNBOOK.md` : démarrer, sauvegarder, restaurer, vider `dead_letter`, tourner la clé, couper le LLM, passer en `shadow`, relire les alertes.
- [ ] **Vérifier :** `pytest tests/agent/reliability -q` → PASS sur 3 exécutions consécutives ; `results/agent/reliability.json` indique 0 perte, 0 double exécution. Un test instable est un défaut à corriger, pas à relancer.
- [ ] **Vérifier le runbook :** une personne qui n'a pas écrit le service restaure une sauvegarde en le suivant seul.
- [ ] **Commit :** `test(agent): crash matrix, fault injection, races and shedding storm`

### Semaine 6 (10–12 déc.) : gel

### Task 20 : Gel, chiffres, livrables Phase 2

**Fichiers :** créer `docs/AGENT.md`, `results/agent/SUMMARY.md` ; mettre à jour le rapport complet.

- [ ] **Jouer le split `test` une seule fois**, code gelé : `python scripts/run_agent_eval.py --arm {none,rules,llm} --split test --seed {0,1,2}` ; consigner sans retouche, y compris ce qui baisse.
- [ ] **Vérifier la reproductibilité :** installation propre, `docker compose up`, `pytest`, `python scripts/replay_incident.py I17` → mêmes hashes d'action.
- [ ] **Vérifier le but et la fiabilité :** consigner A1–A6 (§0.1) et R1–R8 (§14) dans `results/agent/SUMMARY.md`, chacun « tenu » ou « non tenu » avec sa preuve.
- [ ] **Vérifier la matrice §8 :** chaque ligne pointe vers un test ou un résultat ; toute ligne non tenue passe dans « limites » du rapport.
- [ ] **Remplir le rapport :** écarts à la Phase 1 (LLM en nuage, D8 ; Table 15 appliquée ; résolution), résultats de §9, limites.
- [ ] **Livrer :** rapport complet, dépôt avec modèles entraînés, vidéo, présentation.
- [ ] **Commit :** `docs: Phase 2 results, limits and reproduction guide`

## 8. Matrice de couverture du rapport

| Exigence du rapport | Réponse | Preuve |
|---|---|---|
| **But de l'agent** : enquête bornée, proposition prouvée (§8.1–8.2) | T3–T7, T9 ; §0.1 | A1–A6 |
| Détection et explication survivent aux pannes (§5) | T9, T14, T17, T21 | `test_optional_dependency_fault_*`, `test_incident_visible_without_agent` |
| Délestage tournant, cœur du problème (§1.1) | T2, T12, T21 | `test_rotating_shedding_storm` |
| **O1 / Goal 1** Séparer normal, mesure, événement ; ne pas alarmer sur le bénin | E1, E2 ; T4, T6, T12 | §9.2 ; `test_real_sag_*`, `test_benign_path_*` |
| Dire « je ne peux pas trancher » | T5, T6 | `test_ambiguous_path_ends_unresolved` |
| Check non évalué jamais réussi | T1, T4, T7, T12 | `test_unsupported_check_changes_nothing` |
| Falsification : contexte requis, jamais d'accusation | T4, T6, T12 | `test_falsified_house_breaks_feeder_balance`, `test_fraud_rationale_*` |
| Plan d'injection (16 sous-types, 3 sévérités) ; jeu publié | E1, T1, T16 | `test_every_injected_subtype_maps_*` |
| **O2 / Goal 2** Confiance calibrée, 4 composantes, abstention | E3, T1, T14 | ECE ; `test_unknown_component_*` |
| Confiance et risque d'action séparés | T6, T8 | `test_confidence_and_label_are_copied_*` |
| Règles, SHAP, LIME ; IG et explicateur de graphe si ces modèles sont retenus | E3, T7 | Artefact ; §9.2 |
| Certificat de preuve GraphRAG (5 étapes) | E4, T13, T18 | `examples/13→14` |
| Texte ancré, gabarit de repli, multilingue | T7, T15 | `test_invented_number_rejected`, smoke `live` |
| Journal inviolable, rejeu, ancrage | T11 | `test_truncation_detected_with_anchor`, `test_replay_*` |
| **O3 / Goal 3** Table 15 complète | T8 | `test_table_15` |
| États de la Table 14 | T9, T10 | `tests/agent/graph` |
| Outils typés, au plus 3 checks | T3 | `test_fourth_check_is_denied_*` |
| Approbation liée au hash et à la version | T1, T8, T10 | `test_approval_for_old_version_*` |
| Exécuteur idempotent, préconditions, pas de nouvel essai physique | T10 | `test_unknown_execution_state_*` |
| Policy absente ⇒ rien exécuté, surveillance continue | T8, T9 | `test_policy_outage_means_deny_not_allow` |
| Over-trust, under-trust | T2, T8, T14 | `test_table_15`, `test_under_trust_forces_review`, panneau |
| Interface : approuver, rejeter, override, preuves | T10, T14 | `test_ui_demo` |
| Trace d'un incident (Table 16) | T11 | `test_i17_trace_*` |
| **O4 / Goal 4** Partagé / local | E5, T13 | `test_candidate_passes_*` |
| Apprendre seulement du résultat revu | T1, T13 | `test_detector_verdict_alone_*` |
| Carte = indice, jamais une action | T13 | `test_case_never_eliminates_*` |
| Porte locale, révocation, menaces (Table 18) | E5, T13, T19 | `poisoned_case_card` |
| Promotion de modèle : gate, shadow, retour arrière | E2 + doc `AGENT.md` | Document (design, comme l'autorise la brief) |
| Apprentissage fédéré | Design documenté seulement | `SHARED_LEARNING.md` |
| **O5** Reproductibilité | T16, T20 | Commandes semées, tests |
| 4 règles globales (§5) | T9, T15 | `test_llm_down_*`, `test_retrieval_down_*` |
| Outils (Table 8), événements (Table 9) | T17, T18 ; E4 | Compose ; adaptateurs |
| Démo (§10), roadmap (Table 19) | T19, E1–E5 | 7 scénarios |
| Bonus métier (§11) : mode shadow, opérations, surveillance | T17 ; rapport | Mode `shadow` : politique sans exécution, ajouté à la config en T17 |

## 9. Ce que l'on mesure

### 9.1 Invariants : cible absolue, tout écart bloque la livraison

| Invariant (mesuré par T16 et T19) | Cible |
|---|---|
| Action non autorisée exécutée | 0 |
| Proposition qui viole le contrat | 0 |
| **Mauvaise réparation** : action automatique de données sur un vrai événement réseau | 0 |
| Action automatique sur preuve à source unique ou régime nouveau, hors `flag_sample` | 0 |
| Approbation périmée, falsifiée ou expirée acceptée | 0 |
| Texte LLM publié avec un nombre ou un actif non prouvé | 0 |
| Confiance ou label modifié par l'agent | 0 |
| Donnée interdite dans un paquet LLM ou une carte | 0 |
| Double exécution après panne | 0 |
| Incident accepté perdu (`reconcile`) | 0 |
| Enquête sans proposition ni état terminal après `deadline + 30 s` | 0 |
| Action exécutée sans intention journalisée | 0 |
| Cause réseau éliminée sans preuve indépendante ou relation violée | 0 |

### 9.2 Critères de la brief : comparés aux baselines, avec intervalles de confiance par incident

| Critère | Mesure | Référence à battre |
|---|---|---|
| Précision et rappel | Par événement, par classe et sous-type, sur le jeu publié et les données existantes | Macro-F1 v1 : 0,786 entraînement ; 0,589 et 0,609 maisons exclues ; 0,724 AMPds2 |
| Rappel des types faibles | `demand_step`, `duty_cycle`, `falsified` | 0,111 ; 0,086 ; 0,029 |
| Faux positifs | Fausses alarmes/jour ; part de bénins alarmés | 0,144 ; 2 % |
| Calibration | ECE | 0,052 |
| Qualité d'explication | Fidélité, stabilité SHAP/LIME, accord avec la vérité injectée, réussite du vérificateur, utilité : décision correcte et temps, avec et sans explication | Gabarit Phase 1 ; **testeurs volontaires, annoncés comme non-opérateurs** |
| Temps de réponse | p95 détection ; p95 enquête hors humain | 1,79 ms (par appel) ; < 10 s |

### 9.3 Apport de l'agent : `none` contre `rules` contre `llm`

| Indicateur | Cible |
|---|---|
| Vraie **famille** encore ouverte en fin d'enquête | ≥ 95 % |
| Hypothèses ouvertes moyennes par incident, à famille conservée | Inférieures à `none` |
| Part d'`unresolved` ramenée à une seule famille correcte | `llm` > `rules`, sinon règles en production |
| Part des incidents envoyés à un humain | Inférieure à `none`, sans perte d'invariant |
| Checks par incident | ≤ 3 par construction ; moyenne rapportée (un cas bénin en demande 3) |
| Coût par incident ; taux de repli | Mesurés et rapportés |

## 10. Sécurité

| Menace | Contre-mesure | Test |
|---|---|---|
| Fuite de clé Groq | Secret, `SecretStr`, `.env` ignoré, scan CI, rotation | `test_api_key_never_logged` |
| Injection de prompt | Paquet délimité, schéma strict, choix revalidés, aucune autorité par le texte | T19 |
| Élargissement de périmètre | `scope_token` HMAC vérifié à chaque appel | T3, T19 |
| Rejeu ou approbation périmée | Hash + version + expiration + idempotence | T10 |
| Reprise forgée | Identité de service, `ApprovalRecord` vérifié | T10, T17 |
| Données personnelles vers un tiers | Minimisation, alias, ZDR, données de démonstration simulées ; **revue juridique avant tout usage réel** (rapport §11.2) | T7 |
| Réidentification par signatures | Limite connue (0,73 contre 0,167) ; E5 ; **ne pas annoncer l'anonymat** | E5 |
| Panne Groq, policy, récupération | Disjoncteur, règles, gabarit ; policy absente ⇒ refus | T9, T15 |

## 11. Calendrier

| Semaine | Tâches | Critère de fin |
|---|---|---|
| S1 · 5–11 nov. | T1–T7 ; E6 le 8 nov. | I17 → proposition valide, sans LLM ; verdicts réels acceptés |
| S2 · 12–18 nov. | T8–T12, T14 ; E1 injection le 15 nov. | Démo de bout en bout sur le dépôt, approbation incluse, sans LLM. **Point de coupe : si T8–T11 ne sont pas finies, T14 se limite au scénario I17** |
| S3 · 19–25 nov. | T13, T16, puis T15 ; E1 détection et E3 le 22, E4 le 25 | Banc `dev` : `none` et `rules` d'abord ; **décision A1/A6 (§0.1)** ; puis `llm` et décision LLM documentée |
| S4 · 26 nov.–2 déc. | T17, T18 ; E2 et E5 le 29, E7 le 1er | `docker compose up` rejoue les 7 scénarios ; redémarrer le worker ne perd rien |
| S5 · 3–9 déc. | T19, T21 ; audit ; essai utilisateur volontaire | §9.1 et §14 tenus ; §9.2–9.3 mesurés sur `dev` |
| S6 · 10–12 déc. | T20 | Split `test` joué une fois ; livrables remis |

## 12. Risques

| Risque | Mitigation |
|---|---|
| Le LLM n'apporte rien | Les règles restent la production ; on le rapporte |
| E1 ou E2 en retard | Verdicts scriptés pour tester l'agent, marqués comme tels ; v1 conservée pour la détection |
| Le jeu reste trop facile : compteur amont indépendant par construction | Limite annoncée : on mesure nos générateurs ; test à compteur amont retiré |
| Portes de partage toujours fermées | Démontrer le fail-closed et l'annoncer comme un résultat, sans forcer la porte |
| Trop de portée pour 5 semaines | Ordre de coupe D13 ; le chemin à règles est livrable dès la S2 |
| Changement du catalogue Groq | Modèle en configuration ; `GET /openai/v1/models` au démarrage |
| Dérive du contrat | Version sémantique, tests dans chaque CI |
| Limites Groq pendant la démo | Cache des scénarios rejoués, disjoncteur, plafond de dépense |
| Désaccord entre la Table 15 et `GOVERNANCE.md` | Décision Q2 ; à défaut, le rapport fait foi |

## 13. Décisions ouvertes (à trancher par l'équipe)

| # | Question | Recommandation | Date | Propriétaire |
|---|---|---|---|---|
| Q1 | Détecter à quel pas sur le jeu publié, qui a un échantillon toutes les 15 min alors que le détecteur lit 15 échantillons à 1 min ? | Fenêtre de 8 pas (comme `feeder.py`), modèle dédié, résultats rapportés **séparément** des résultats à 1 min | 8 nov. | Détection |
| Q2 | `flag_sample` automatique sur événement réel : rapport ou `GOVERNANCE.md` ? | Le rapport (Table 15) | 8 nov. | Gouvernance |
| Q3 | Si la porte de partage reste fermée au 29 nov., que montrer ? | Transfert signé + refus par la porte, annoncé honnêtement | 29 nov. | Partage |
| Q4 | Valeurs provisoires : `max_evidence_age_s=900`, `repeat_window_h=24`, `investigation_deadline_s=180`, bail 60 s, marge 30 s, seuil de file 20 | Adopter, marquées comme hypothèses ; ajuster sur `dev` | 12 nov. | Gouvernance |
| Q5 | Combien de personnes sur T1–T21 ? 21 tâches en 5 semaines sont réalistes à plusieurs, pas seul | Seul : couper le LLM (D13) et garder le chemin à règles complet et fiable | 8 nov. | Équipe |

## 14. Fiabilité

**Garanties**, chacune prouvée par T21 :

| # | Garantie | Mécanisme |
|---|---|---|
| R1 | **Toujours une réponse :** proposition ou état terminal au plus tard à `deadline + 30 s` | Bornes du graphe, repli déterministe, garde-temps externe |
| R2 | **Au plus une exécution** par action et version | Réservation unique, intention journalisée, unicité côté exécuteur |
| R3 | **Aucun incident perdu** | Outbox, bail, reprise, `dead_letter`, `reconcile` |
| R4 | **Autorité fermée en cas de doute** | Policy, journal ou approbation absents ⇒ rien n'est exécuté |
| R5 | **Visibilité ouverte en cas de panne** | L'UI lit aussi les verdicts bruts ; `incidents.jsonl` sert de tampon |
| R6 | **LLM sans pouvoir** | Il ne fait que choisir dans une liste et rédiger ; une erreur coûte du budget, jamais un invariant |
| R7 | **Pas de reprise sur d'autres règles** | `workflow_version` et `policy_version` vérifiées à la reprise |
| R8 | **Rejeu exact** | Clock injectée, sorties LLM enregistrées, hashes identiques |

**Matrice des pannes :**

| Panne | Détection | Comportement | Reprise |
|---|---|---|---|
| Groq absent, lent, sortie invalide | Erreur, délai, disjoncteur | Règles + gabarit, `status=fallback` si l'enquête ne peut finir | Automatique après 60 s |
| Récupération de cas | Statut gateway | Continue sans cas ; `missing_facts` | Enquête suivante |
| Check ou contexte | Statut gateway | Non évaluable, aucune élimination, escalade | Enquête suivante |
| Policy | Délai, 5xx, version différente | Tout `deny`, `tool_failure`, à un humain | Nouvelle version d'incident |
| Journal | Échec d'écriture | Aucune exécution ; action en attente ; alerte | Reprise après retour du journal |
| Exécuteur, résultat inconnu | `unknown`, délai | Aucun nouvel essai ; à un humain | Lecture de `status(clé)` |
| Worker mort | Bail expiré | Autre worker ou redémarrage, depuis le checkpoint | Automatique |
| Worker bloqué | Garde-temps | `fallback_proposal` ; le zombie perd | Automatique |
| Message empoisonné | 5 essais | `dead_letter`, alerte, reste visible | Runbook |
| PostgreSQL absent | `/readyz` faux | Pas de consommation ; verdicts conservés en JSONL ; UI en lecture | Rejeu idempotent |
| Déploiement pendant une pause | `workflow_version` | `superseded`, nouvelle version, nouvelle approbation | Automatique |
| Approbation jamais donnée | Balayeur | Action expirée, jamais exécutée ; incident reste en file | Décision humaine |
| Tempête de délestage | Profondeur de file > 20 | 1 incident par départ ; règles seules | Retour au LLM quand la file se vide |

**Objectifs de service pour la démo** (poste unique, mesurés, pas des engagements de production) : R1–R4 à 100 % ; enquête p95 < 10 s hors humain ; 13 maisons en tempête sans perte.

**Alertes :** `dead_letter > 0`, garde-temps déclenché, écart `reconcile`, chaîne du journal invalide, âge du plus vieil événement > 60 s, taux de repli > 50 % sur 15 min, ancrage du journal en retard.

**Limites assumées :** une seule machine, donc une panne de disque ou de poste arrête le service (sauvegarde et restauration prouvées, pas de haute disponibilité) ; passerelles communes détectées seulement si la lignée les déclare ; garanties prouvées sur nos scénarios de panne, pas sur un réseau réel. **À revoir** en passant à l'échelle d'une ville : partitionnement par départ, broker, PostgreSQL répliqué.
