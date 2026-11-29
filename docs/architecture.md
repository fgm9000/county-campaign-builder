# Architecture — county-campaign-builder

> 🇺🇸 EN | 🇧🇷 [PT-BR](architecture.pt-BR.md) · Based on ADRs [001](decisions/001-stack-and-tooling.md), [003](decisions/003-cloud-run-security.md) to [007](decisions/007-reuse-from-briefing-scout.md) and [009](decisions/009-county-creative-brief.md)

## 1. Overview

```mermaid
flowchart TB
    subgraph Browser
        P[Static page<br/>GitHub Pages · web/examples.json]
    end
    subgraph CloudRun[Cloud Run · 512 MB · min 0 / max 1 · timeout 120s]
        API[api.py<br/>access code · rate limits · county check · account gate]
        ACC[economics.py<br/>account]
        SIG[signals.py · recent.py<br/>two layers]
        G[copy_graph.py<br/>LangGraph · one county]
        CD[(data/counties.parquet<br/>3,222 counties)]
        CFG[config/<br/>verticals · angles · compliance]
    end
    subgraph External
        LLM[Anthropic<br/>Sonnet 4.5 · Haiku 4.5<br/>or the offline stand-in]
        IEM[Iowa Environmental Mesonet<br/>Local Storm Reports]
        SM[Secret Manager]
    end
    P -- "compare and signals, no code" --> API
    P -- "POST /v1/counties/ads<br/>X-Access-Code" --> API
    API --> ACC --> CD
    API --> SIG --> CD
    SIG --> IEM
    API --> G --> CFG
    G --> LLM
    SM -. "secrets as env" .-> API
```

The page opens with saved examples (`web/examples.json`), which cost nothing and are labelled with origin and date. Comparing counties calls the API without a model. Writing copy live calls the model and needs the access code.

## 2. Routes

| Route | What it does | Model | Guard |
|---|---|---|---|
| `GET /health` | Liveness | no | — |
| `POST /v1/counties/compare` | Account of 1 to 3 counties, in the order sent | no | per-IP limit |
| `GET /v1/counties/{fips}/signals` | Historical standouts and recent activity | no | per-IP limit |
| `POST /v1/counties/ads` | Copy package of exactly one county | yes | access code, per-IP and daily limits, county and account checks |

## 3. Writing a county

```mermaid
sequenceDiagram
    participant U as User
    participant A as API
    participant E as economics
    participant S as signals + recent
    participant G as copy graph
    participant M as Model

    U->>A: numbers + one county + X-Access-Code
    A->>A: access code, rate limit, county exists
    A->>E: evaluate_county_account
    E-->>A: red → HTTP 422, no model call
    A->>S: standouts + last 12 months
    A->>G: CountySignals
    par one branch per angle, plus control
        G->>M: write_ads (Sonnet)
    and
        G->>M: write_intake (Haiku)
    end
    G->>G: check every text, count repeats and county name
    opt something was refused
        G->>M: rewrite once (Sonnet)
        G->>G: check again, keep failures as rejected
    end
    G-->>A: CountyPackage with review list
    A-->>U: JSON
```

`compile_copy_graph` fans out with `Send`: `write_ads` once per angle brief and once for the control (brief `None`), plus `write_intake`. All branches meet in `review`, which works on the whole county, so a headline repeated between two ad sets is caught. A model failure propagates and the API answers 502 without internal details.

## 4. Modules

| Module | Responsibility |
|---|---|
| `models.py` | Immutable Pydantic v2 contracts: account, signals, brief, package; Unicode NFC and FIPS pattern |
| `county_data.py` | Polars aggregation of NOAA Storm Events, NWS zone map and Census ACS; table loader |
| `economics.py` | Cost per lead, covered click cost, traffic light, three scenarios |
| `signals.py` | Standout rule: storm days above 90% of counties of similar size |
| `recent.py` | Recent reports per state: 30 s timeout, cache for the day, implausible magnitudes discarded, remarks never read |
| `angles.py` | Curated angle config, fact sentences written by code, 90-day permission to speak of a recent storm |
| `domain.py` | Config contracts, Fair Housing, placeholders, review patterns, qualification topics |
| `copy_checks.py` | Roofing wording rules, character limits, angle weather, repeated headlines |
| `copy_review.py` | One rewrite of refused texts, rejection and review notes |
| `copy_prompt.py` | Prompt builders, shared with the playbook |
| `copy_client.py` | `CopyClient` protocol, Anthropic client, offline stand-in |
| `copy_graph.py` | LangGraph workflow and package assembly |
| `llm.py` | Structured Anthropic calls: JSON schema, validation, one retry, wrapped errors |
| `limits.py` | Sliding per-IP window and daily quota; last `X-Forwarded-For` hop |
| `settings.py` | Typed settings; live mode requires both secrets; validation errors never echo values |
| `api.py` | Routes, guard, CORS and logs |

The model enters through the `CopyClient` protocol, injected with `CopyDependencies`, so the whole flow and the evals run offline.

## 5. Data

- **Historical layer (ADR 006):** `scripts/build_county_table.py` reads NOAA Storm Events 2020–2024 (hail of 1 inch or larger, thunderstorm wind of 50 knots or more, tornadoes, tropical events; zone records spread over their counties) and Census ACS 5-year 2020–2024, and writes `data/counties.parquet`: 3,222 counties, 21 columns, 130,709 bytes. Events are counted as records and as distinct days. The Census key is used only by this script; `--reuse-census` recomputes storm columns without it. Some Census columns of the first version remain in the table and are not used by the page.
- **Recent layer:** Iowa Environmental Mesonet, preliminary reports of the last 12 months, filtered to the county by UGC code. Hail from 1 to 8 inches, gusts from 58 to 250 mph, tornado, tropical cyclone; wind damage listed apart. A failure returns the layer as unavailable and is not cached.
- The two layers have separate fields in `CountySignals` and are never added.

## 6. Guardrails

| Risk | Protection |
|---|---|
| Spending in a county that does not pay | Server recalculates the account and refuses before any model call |
| Invented facts | The model states none: fact sentences are written by code; the prompt forbids quoting numbers |
| Damage assertions, coverage promises, frequency or resistance claims | `config/compliance.json` → `roofing_copy`, one rewrite, then `rejected` |
| Storm presented as recent | Allowed only with a report of that kind in the last 90 days |
| Angles mixing weather or generic | Each angle's headlines and description name its own weather and no other |
| Claims only the lead buyer can confirm | Review list: free services, expert or licensed wording, seasons, guarantees |
| Discriminatory housing language | Fair Housing patterns on every text |
| Third-party text in prompts | The report remark field is never read |

## 7. Security and operation (ADR 003)

| Layer | Detail |
|---|---|
| No database, no personal data | Read-only county table; one JSON log line with event, status, mode, latency, county code and review count |
| Access code | Constant-time comparison; failed codes limited per IP (5/min) apart from the main quota |
| Rate limits | Copy: 5/min per IP and 50/day. Comparison and signals: 30/min per IP, 5,000/day. 429 with `Retry-After` |
| Outbound calls | Model API and one fixed report service URL, with parameters built from the server clock and a validated county |
| Frontend | Strict Content Security Policy, text inserted with `textContent` only, access code kept in memory |
| Deploy | GitHub Actions with Workload Identity Federation; runtime account reads only two secrets; non-root container |

## 8. Evaluation (ADR 004)

- **In CI, offline (`evals/`):** `FactGroundingMetric`, `CopyRulesMetric`, `CompletenessMetric`, `QualificationCoverageMetric` and `ReviewHonestyMetric` over the three reference counties and a county without angles; adversarial stand-in drafts that insist on forbidden text; injected faults that each metric must detect.
- **On demand (`LIVE_EVAL=1`):** real models and real reports for the three counties, the same metrics, a G-Eval judge (`claude-opus-5-5`, threshold 0.7) and the check that no angle headline repeats between counties.
- **Drift:** `tests/test_drift.py` keeps the saved examples in step with the code; `tests/test_playbook.py` does the same for the playbook and checks the spreadsheet formulas against `economics.py`.
