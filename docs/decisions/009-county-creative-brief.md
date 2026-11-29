# ADR 009 — Your numbers, storm signals and testable angles

> 🇺🇸 EN | 🇧🇷 [PT-BR](009-county-creative-brief.pt-BR.md) · Status: Accepted · Date: 2026-11-28 · Supersedes [ADR 002](002-core-architecture-and-guardrails.md) and [ADR 008](008-playbook-and-spreadsheet.md)

## Context

The first version generated a campaign pack for home sellers (triggers, questions, ads, SMS, e-mails) and decided with click cost and conversion values that had no origin. Three problems showed up:

1. The verdict depended on invented inputs. Public estimates of click cost and conversion vary too much to support a decision.
2. With the real model, part of the copy came out the same in different counties, because the model received nothing about what was unusual in each one.
3. The checked facts covered values, not the conclusions in the model's free text.

## Decision

- **Vertical:** roof replacement, where weather data connects directly to the ad. Home selling leaves the product.
- **Account:** the advertiser types their own numbers, including the click cost copied from Keyword Planner. Three conversion scenarios per county; a county that does not close even in the best case gets no copy, enforced by the server. No ranking, no recommendation.
- **Signals:** a storm kind is an angle only when the county has more days of it than 90% of counties of similar size. Recent preliminary reports are a separate layer, never summed or compared with the history.
- **Copy:** one model call per angle, with one fact written by code; a control that knows only county and vertical; a headline and qualification questions. Code refuses by wording rules, asks for one rewrite and lists the rest for a person.
- **Honesty:** hypothesis, caveat, "never claim" and test plan are curated text, not model output. The page says which angle wins only traffic can tell.
- **Removed:** SMS, e-mails and their TCPA rules; triggers interpreted by the model and the numeric verifier of its facts (facts are now written by code only); campaign comparison and streaming routes.

## Rejected alternatives

| Alternative | Why not |
|---|---|
| Keep estimating click cost and conversion | No reliable source; the verdict would look more certain than it is |
| Fetch click cost from the Google Ads API in the public demo | Offering API data through a public proxy has unclear policy terms; copying from Keyword Planner is enough |
| Let the model choose the angle | The choice is a comparison of counts, which code does exactly |
| Score or rank counties | A single number would mix account, history and recent reports |
| Judge copy with a second model before publishing | Cost and delay per request; deterministic rules plus human review are inspectable |

## Consequences

- Positive: every number on the page comes from the user or from a named source; counties get different angles.
- Negative: the user has to bring numbers; wording rules are pattern-based and need upkeep; angles are a hypothesis until tested with traffic.
- The numeric correction of model facts, which the first version showed, no longer exists because the model states no facts.
