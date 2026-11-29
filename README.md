# county-campaign-builder

> 🇺🇸 EN | 🇧🇷 [PT-BR](README.pt-BR.md)

[![CI](https://github.com/fgm9000/county-campaign-builder/actions/workflows/ci.yml/badge.svg)](https://github.com/fgm9000/county-campaign-builder/actions/workflows/ci.yml)
[![CodeQL](https://github.com/fgm9000/county-campaign-builder/actions/workflows/codeql.yml/badge.svg)](https://github.com/fgm9000/county-campaign-builder/actions/workflows/codeql.yml)
[![Pages](https://github.com/fgm9000/county-campaign-builder/actions/workflows/pages.yml/badge.svg)](https://fgm9000.github.io/county-campaign-builder/)
[![Coverage](https://img.shields.io/badge/coverage-100.0%25-brightgreen)](quality-baseline.json)
[![Tests](https://img.shields.io/badge/tests-260%20passing-brightgreen)](quality-baseline.json)
[![License: PolyForm Noncommercial](https://img.shields.io/badge/license-PolyForm%20Noncommercial-blue)](LICENSE)

**Where to buy roofing leads, what to say there and how to qualify them, without making up what the data does not say.**

In a pay-per-lead business, the buyer pays a fixed amount per roof replacement lead. Buying clicks in a county where each lead costs more than that loses money. This demo compares up to three U.S. counties with **your own numbers**, shows what is unusual about storms in each one, and turns that into **ad angles to test against a control**.

> Portfolio proof of concept, not a client product. It has not been validated with real traffic, and the author has no first-hand experience in the U.S. roofing market. The page labels every saved example with its origin (`simulated` stand-in text or `live` model output) and date. A person reviews every text before use.

**Try it:** [fgm9000.github.io/county-campaign-builder](https://fgm9000.github.io/county-campaign-builder/)

---

## The flow

### 1. Does it pay off? (code only)

You enter what a buyer pays per lead, your average landing page conversion and how much it varies, the share of leads accepted, and the click cost of each county, copied from Keyword Planner ("Top of page bid", low and high range). Nothing is fetched from Google Ads.

- Effective conversion = conversion × accepted share, at three points: below, at and above your average.
- Cost per lead = click cost ÷ effective conversion. Highest click cost covered = lead value × effective conversion.
- **Green:** even the worst case fits the lead value. **Yellow:** only the best case does. **Red:** none does.

Example with the values the page fills in (lead at $125, 6% ± 20%, every lead accepted):

| County | Click cost | Max click cost covered (4.8% / 6% / 7.2%) | Result |
|---|---:|---:|---|
| Dallas County, TX (`48113`) | $2.00–$4.00 | $6.00 / $7.50 / $9.00 | 🟢 Green |
| Pinellas County, FL (`12103`) | $4.50–$9.00 | $6.00 / $7.50 / $9.00 | 🟡 Yellow |
| Cook County, IL (`17031`) | $11.00–$15.00 | $6.00 / $7.50 / $9.00 | 🔴 Red |

The click costs above are illustrative, not market data. A **red county gets no ads**: the server refuses the request, and says the conversion that would be needed. Counties sit side by side, with no ranking and no recommendation.

### 2. What happens there? (code only)

Two layers that are never added or compared with each other:

| Layer | Source | Answers | Period |
|---|---|---|---|
| History | NOAA Storm Events, with Census ACS for county size | What is unusual here? | 2020–2024 |
| Recent | Iowa Environmental Mesonet, preliminary NWS Local Storm Reports | What happened lately, and when? | Last 12 months |

A storm kind (hail, severe wind, tornado, tropical) stands out when the county had **more days of it than 90% of counties of similar size**, at most three per county. Dallas stands out for hail (34 days, above 98.2% of the 282 counties with 100,000 households or more); Pinellas for tropical events and tornadoes; Cook for wind, hail and tornadoes.

### 3. What to say, and how to qualify (model writes, code checks)

For a county that closes, the model writes:

- **one ad set per angle** (3 headlines, 1 description), receiving one fact written by code;
- **a control** that knows only the county and the vertical, so each angle has something to be tested against;
- a **landing page headline** and **qualification questions** (owner, roof age, damage, replacement or repair, insurance claim).

Code then refuses text that breaks a rule and asks for **one rewrite**. What still fails stays marked `rejected` and goes to the review list.

| The code refuses | The code sends to a person |
|---|---|
| Statements that the reader's roof is damaged, old or failing (ads ask or invite) | Free inspection or estimate offers |
| Free roof, insurance coverage, claim or deductible promises | "Expert", "licensed", "trusted", "no obligation" and similar |
| Insurance topics in ads; claims that storms are frequent | Mentions of a season |
| Roofs that "withstand" or are "proof" against weather | Guarantees, prices and closing terms |
| A recent storm, without a report of that kind in the last 90 days | Uncovered qualification topics, repeated headlines |
| Angle text that does not name its weather, or names another; placeholders, Fair Housing wording, length limits | |

The rules are in [`config/compliance.json`](config/compliance.json); the curated hypothesis, caveat, "never claim" list and test plan of each angle are in [`config/angles.json`](config/angles.json). They are **pattern-based**: live tests found phrasings that slipped through and led to new rules, and others will exist. Automated checks are not legal advice.

What the data does not say is printed on the page: a storm report is not roof damage, counts favor populous counties, an old house does not mean an old roof, and county data does not describe the person reading the ad.

---

## How it works

```mermaid
flowchart LR
    A[Your numbers] --> B[economics.py<br/>three scenarios]
    B -->|red| X[refused]
    B -->|green or yellow| C[signals.py + recent.py<br/>facts written by code]
    C --> G
    subgraph G ["LangGraph, one county"]
        direction LR
        D[write_ads per angle<br/>+ control · Sonnet]
        E[write_intake · Haiku]
        F[review: rules,<br/>one rewrite · Sonnet]
        D --> F
        E --> F
    end
    G --> H[County package<br/>+ review list]
```

| Route | Model | Protection |
|---|---|---|
| `POST /v1/counties/compare` | none | 30 requests/min per IP |
| `GET /v1/counties/{fips}/signals` | none | 30 requests/min per IP (shared with compare) |
| `POST /v1/counties/ads` | yes | access code, 5/min per IP, 50/day, one county per request |

Details in [`docs/architecture.md`](docs/architecture.md).

### Live-mode protections

1. **Access code** (`X-Access-Code`) compared in constant time; wrong codes have their own per-IP limiter (5/min), so guessing cannot exhaust the daily quota.
2. **Server-side refusals** before any model call: unknown county, more than one county, county that does not close.
3. **No free-form URLs**: the only outbound calls are the model API and the storm report service. The report's free-text remarks are never read.
4. **Logs without secrets or personal data**: one JSON line with event, status, latency, county code and number of review items.

---

## Playbook without code

For whoever wants the same method in a spreadsheet and a chat window:

- [`playbook/README.md`](playbook/README.md): the steps, the prompts the application uses and the review checklist.
- [`playbook/auction-math.xlsx`](playbook/auction-math.xlsx): the account with live formulas.

Both are generated by `scripts/build_playbook.py`; a test compares them with the code and checks the spreadsheet formulas against `economics.py`.

---

## Stack, quality and decisions

| Layer | Choice | ADR |
|---|---|---|
| Language and tooling | Python 3.12, `uv`, Ruff, mypy `--strict`, Pytest, Pydantic v2 | [001](docs/decisions/001-stack-and-tooling.md) |
| Orchestration | LangGraph (`StateGraph` with parallel `Send` branches) | [001](docs/decisions/001-stack-and-tooling.md) |
| LLM | `claude-sonnet-4-5` (ads and rewrite), `claude-haiku-4-5` (headline and questions) | [009](docs/decisions/009-county-creative-brief.md) |
| Objective and guardrails | Your numbers, code-written facts, angles against a control | [009](docs/decisions/009-county-creative-brief.md) |
| Hosting and security | Cloud Run, keyless deploy (WIF), Secret Manager, access code, rate limits | [003](docs/decisions/003-cloud-run-security.md) |
| Evaluation | DeepEval: 5 deterministic metrics and adversarial drafts in CI; G-Eval judge on demand | [004](docs/decisions/004-llm-evaluation-strategy.md) |
| Frontend | Static bilingual page (EN/PT), strict CSP, no bundler | [005](docs/decisions/005-static-web-playground.md) |
| County data | Polars ETL over NOAA Storm Events, NWS zone map and Census ACS | [006](docs/decisions/006-county-data-pipeline.md) |

- **Quality baseline** ([`quality-baseline.json`](quality-baseline.json)): `260` tests passing (`0` skipped), `100.0%` coverage, `0` Ruff issues, `0` mypy `--strict` errors, `0` suppressions.
- **Data:** `data/counties.parquet` holds 3,222 counties; the application needs no Census key and downloads nothing from NOAA at runtime.
- **Further reading:** [PRD](docs/prd.md) · [Architecture](docs/architecture.md) · [Deployment runbook](docs/deployment-runbook.md)

---

## Developer quickstart

### Offline, with stand-in copy (no keys, no cost)

```bash
git clone https://github.com/fgm9000/county-campaign-builder.git
cd county-campaign-builder
uv sync

uv run pytest
uv run python scripts/quality_check.py
DEEPEVAL_TELEMETRY_OPT_OUT=1 uv run pytest evals/ -q

# API on port 8077, accepting the local page
FAKE_MODEL=1 CORS_ORIGINS=http://localhost:8090 \
  uv run uvicorn county_campaign_builder.api:create_app_from_env --factory --port 8077

# Page, in a second terminal. To use the local API, set apiUrl in web/config.json
# to http://localhost:8077 (do not commit that change).
uv run python -m http.server 8090 --directory web
```

The storm signals query the public report service even in this mode.

### With the real models

Live mode requires `ANTHROPIC_API_KEY` and `LIVE_ACCESS_CODE`; without them the server does not start and names the missing variables.

```bash
FAKE_MODEL=0 uv run uvicorn county_campaign_builder.api:create_app_from_env --factory --port 8077

uv run python scripts/build_examples.py --live       # saved examples of the page (billed)
uv run python scripts/review_copy.py --live          # copy and review list of three counties (billed)
LIVE_EVAL=1 uv run pytest evals/test_copy_live.py -q # judged evals (billed)

uv run python scripts/build_examples.py              # offline examples
uv run python scripts/build_playbook.py
```

---

## Structure

```text
src/county_campaign_builder/
  models.py        immutable Pydantic v2 contracts
  county_data.py   NOAA Storm Events + NWS zone map + Census ACS aggregation and loader
  economics.py     cost per lead, covered click cost and traffic light
  signals.py       historical standouts against counties of similar size
  recent.py        recent storm reports from IEM (cache, timeout)
  angles.py        curated angles, code-written facts and the 90-day rule
  copy_graph.py    LangGraph workflow of one county
  copy_prompt.py   prompts, also used by the playbook
  copy_client.py   Anthropic client and offline stand-in
  copy_checks.py   wording rules and repeated headlines
  copy_review.py   one rewrite, then rejection and the review list
  domain.py        config contracts, Fair Housing, placeholders, qualification topics
  llm.py           structured Anthropic calls
  api.py           FastAPI routes, access code, limits, JSON logs
  limits.py        per-IP rate limiter and daily quota
  settings.py      typed settings that never echo secrets
config/            vertical, angles and wording rules
data/              counties.parquet and the raw NOAA/NWS sources
evals/             deterministic and judged DeepEval suites
playbook/          the method without code
scripts/           county table, examples, playbook, copy review, quality ratchet, smoke test
tests/             260 unit, integration, drift and page script tests
web/               static page (EN/PT)
docs/              PRD, ADRs 001–009, architecture, runbook
```

---

## Limitations and next steps

- **No real traffic.** Which angle wins, and what a lead actually converts, only a test with traffic answers. The page proposes that test; it does not run it.
- **Your numbers drive the result.** Click costs are Keyword Planner estimates typed by you, and one average conversion applies to every county. There is no Google Ads integration.
- **County level only.** A county record does not say which street was hit or how old a roof is.
- **Recent reports are preliminary** and depend on an external service; when it fails, the page says so and shows history only.
- **Pattern-based wording rules** will miss phrasings. A person reads every text.
- **Live copy needs an access code.** Open access with cache and quotas is planned, not built.
- **One vertical.** Roof replacement only.

---

## License

[PolyForm Noncommercial 1.0.0](LICENSE) © 2026 Fabio Moura.
