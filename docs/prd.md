# PRD — county-campaign-builder

> 🇺🇸 EN | 🇧🇷 [PT-BR](prd.pt-BR.md) · Version 2.0 · 2026-11-28 · Replaces version 1.0 of 2026-11-19 (see [ADR 009](decisions/009-county-creative-brief.md))

## 1. Problem

A pay-per-lead business sells each roof replacement lead for a fixed amount. Whoever buys the traffic has to decide where to buy clicks, what to say there and how to qualify the lead. A chat model asked to "write a campaign for this county" produces generic copy, claims nobody checked and no account of whether the campaign pays off.

## 2. Objective

Compare counties with the advertiser's own numbers and public data, and turn what stands out into testable ads, without making up what is not known.

- **Type:** portfolio proof of concept. Not a client product, not validated with traffic.
- **User:** whoever runs paid traffic for a pay-per-lead roofing business.
- **Language:** page in English and Portuguese; ads in English, for the U.S.

## 3. Flow

1. **Does it pay off?** The account of up to three counties with the user's numbers.
2. **What happens there?** Historical and recent storm signals.
3. **What to say and how to qualify?** Ads per angle, a control, a landing page headline and questions.

How much a lead really converts is answered only by real traffic, and the page says so.

## 4. Requirements

### Account and comparison (code only)

| ID | Requirement |
|---|---|
| R-01 | Inputs: lead value, average conversion, variation around it (20% filled in as an example), accepted share (optional) and, per county, minimum and maximum click cost |
| R-02 | Three scenarios (below, average, above), highest click cost covered in each, break-even conversion and result |
| R-03 | Up to three counties side by side, without a model call, ranking, score or recommendation |
| R-04 | Next to the click cost fields, instruct to copy Keyword Planner's top of page bid for the county, and say it is an estimate. No Google Ads API |
| R-05 | A red county gets no ads or questions. The server recalculates and refuses; the page shows the conversion needed |
| R-06 | Example values are marked as examples |

### Signals (code only)

| ID | Requirement |
|---|---|
| R-07 | Compare with counties of the same size: under 10,000 households, 10,000 to 100,000, 100,000 or more |
| R-08 | A storm kind stands out above 90% of the group, at most three per county; zero never counts |
| R-09 | History in days with an event, 2020–2024, from NOAA Storm Events |
| R-10 | Recent layer: last 12 months of preliminary Local Storm Reports, shown apart, with days, last date and the preliminary notice |
| R-11 | Implausible magnitudes are discarded and counted; the free-text remark is never read |
| R-12 | When the report service fails, show history only and say so |

### Copy and checks

| ID | Requirement |
|---|---|
| R-13 | Per angle: 3 headlines (30 characters) and 1 description (90), written from one fact produced by code |
| R-14 | The control receives only the county and the vertical |
| R-15 | One landing page headline and one question per required topic: owner, roof age, damage, replacement or repair, insurance claim |
| R-16 | Ads ask or invite and never assert damage; no free roof, coverage, claim or deductible promises; no frequency or weather resistance claims |
| R-17 | An ad speaks of a recent storm only with a report of that kind in the last 90 days |
| R-18 | Refused text is rewritten once; what still fails stays marked as rejected and listed for review |
| R-19 | Hypothesis, caveat, "never claim" list and test plan of each angle are curated, versioned text |
| R-20 | A headline repeated between counties is flagged |

## 5. Division of labor

| Actor | Responsibility |
|---|---|
| Code | The account, the signals, the facts, the wording rules, the refusals and the review list |
| Model | Wording of ads, headline and questions, from what code hands over |
| Person | Their own numbers, review of every text, and the test with real traffic |

## 6. Non-functional requirements

- **Public page:** static, with saved examples labelled with origin and date.
- **Live copy:** access code, per-IP limit and daily quota; one county per request.
- **Provider cap:** monthly spend limit set in the provider console.
- **Quality:** 100% coverage, no Ruff or mypy problems, no suppressions; deterministic evals in CI.
- **Privacy:** no personal data; logs without secrets or addresses.

## 7. Success criteria

| ID | Criterion |
|---|---|
| S-01 | The comparison reproduces the worked example of the README; a red county's request is refused by the server |
| S-02 | The three reference counties show different sets of angles |
| S-03 | Every standout and recent event shows period and source |
| S-04 | No angle headline repeats between the reference counties that get ads |
| S-05 | No ad asserts damage, promises insurance or suggests a recent storm without a report |

S-04 and S-05 depend on the model's wording: they are measured in live runs, not guaranteed by the offline tests.

## 8. Out of scope

Other verticals (home selling is a possible second phase); Google Ads integration; claiming a period is above normal; a single score or automatic recommendation; performance measurement; audience targeting; publishing ads; accounts or a database.

## 9. Roadmap

Open live copy without an access code, with a one-day cache per county, a daily quota, a per-visitor limit, a dedicated provider key with a spend cap and an "unreviewed" label. Planned, not built.

## 10. Assumptions and risks

| Item | Assumption | Risk |
|---|---|---|
| Roofing market | Rules and topics are reasonable for a first test | The author has no first-hand experience in this U.S. market |
| One conversion rate | The same average applies to every county | Differences between counties come only from click cost |
| County level | Storm records guide the message | They do not describe a street or a roof |
| Wording rules | Patterns catch the known failures | New phrasings will pass until a rule is added |
| Recent reports | The public service stays available | The recent layer disappears when it fails |
