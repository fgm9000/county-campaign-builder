"""Generate the non-code playbook: playbook/README.md and playbook/auction-math.xlsx.

The numbers, storm facts, prompts and rules come from ``county_campaign_builder``, so the manual
workflow stays in step with the application.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
for folder in (REPO_ROOT / "src", REPO_ROOT / "scripts"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import openpyxl
from build_examples import EXAMPLE_REQUEST
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from county_campaign_builder.angles import (
    AnglesConfig,
    build_briefs,
    load_angles_config,
)
from county_campaign_builder.copy_prompt import (
    build_angle_prompt,
    build_control_prompt,
    build_intake_prompt,
)
from county_campaign_builder.county_data import (
    DALLAS_FIPS,
    CountyRecord,
    load_county_table,
)
from county_campaign_builder.domain import (
    ComplianceConfig,
    VerticalConfig,
    load_compliance_config,
    load_verticals_config,
)
from county_campaign_builder.economics import evaluate_county_account
from county_campaign_builder.models import CountySignals, RecentActivity
from county_campaign_builder.recent import RECENT_SOURCE
from county_campaign_builder.signals import standouts

PLAYBOOK_DIR = REPO_ROOT / "playbook"
WORKBOOK_NAME = "auction-math.xlsx"
README_NAME = "README.md"
SHEET_TITLE = "Account"

INPUT_FILL = PatternFill(fill_type="solid", start_color="FFF2CC", end_color="FFF2CC")
HEADER_FILL = PatternFill(fill_type="solid", start_color="1F3864", end_color="1F3864")
HEADER_FONT = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)
MUTED = Font(italic=True, color="404040")
VERDICT_FILLS = (("GREEN", "C6EFCE"), ("YELLOW", "FFEB9C"), ("RED", "FFC7CE"))

MONEY = "$#,##0.00"
PERCENT = "0.0%"

# Fixed cells of the sheet; the formulas below point at them.
INPUT_ROWS = (
    (4, "Lead value (US$)", MONEY),
    (5, "Average landing page conversion", PERCENT),
    (6, "Variation around the average", PERCENT),
    (7, "Share of leads accepted by the buyer", PERCENT),
)
SCENARIO_HEADER_ROW = 8
SCENARIO_ROW = 9
TABLE_HEADER_ROW = 11
FIRST_COUNTY_ROW = 12
TABLE_HEADERS = (
    "County",
    "CPC low ($)",
    "CPC high ($)",
    "Below: max CPC ($)",
    "Below",
    "Average: max CPC ($)",
    "Average",
    "Above: max CPC ($)",
    "Above",
    "Overall",
    "Break-even conversion from",
    "to",
)
VERDICT_COLUMNS = ("E", "G", "I", "J")
KEYWORD_PLANNER_HELP = "https://support.google.com/google-ads/answer/3022575"
STORM_REPORTS_PAGE = "https://mesonet.agron.iastate.edu/request/gis/lsrs.phtml"


def _verdict_formula(best: str, worst: str) -> str:
    """GREEN when the worst cost per lead fits the lead value, YELLOW when only the best does."""
    return f'=IF({worst}<=$B$4,"GREEN",IF({best}<=$B$4,"YELLOW","RED"))'


def _county_formulas(row: int) -> list[str]:
    """Formulas from column D to column L of one county row."""
    cells: list[str] = []
    for column in ("B", "C", "D"):
        rate = f"{column}${SCENARIO_ROW}"
        cells.append(f"=ROUND($B$4*{rate}*$B$7,2)")
        cells.append(
            _verdict_formula(f"ROUND($B{row}/({rate}*$B$7),2)", f"ROUND($C{row}/({rate}*$B$7),2)")
        )
    cells.append(
        _verdict_formula(
            f"ROUND($B{row}/($D${SCENARIO_ROW}*$B$7),2)",
            f"ROUND($C{row}/($B${SCENARIO_ROW}*$B$7),2)",
        )
    )
    cells += [f"=B{row}/($B$4*$B$7)", f"=C{row}/($B$4*$B$7)"]
    return cells


def _write_inputs(sheet: Worksheet) -> None:
    sheet["A1"] = "Does each county pay off with your numbers?"
    sheet["A1"].font = Font(size=13, bold=True)
    sheet["A2"] = (
        "Yellow cells are yours. The values filled in are examples, not Keyword Planner data."
    )
    sheet["A2"].font = MUTED
    values = (
        EXAMPLE_REQUEST.lead_value_usd,
        EXAMPLE_REQUEST.conversion_rate,
        EXAMPLE_REQUEST.conversion_margin,
        EXAMPLE_REQUEST.acceptance_rate or 1.0,
    )
    for (row, label, number_format), value in zip(INPUT_ROWS, values, strict=True):
        sheet.cell(row=row, column=1, value=label).font = BOLD
        cell = sheet.cell(row=row, column=2, value=value)
        cell.number_format = number_format
        cell.fill = INPUT_FILL
    scenarios = (
        ("Below", "=ROUND($B$5*(1-$B$6),6)"),
        ("Average", "=$B$5"),
        ("Above", "=MIN(ROUND($B$5*(1+$B$6),6),1)"),
    )
    sheet.cell(row=SCENARIO_ROW, column=1, value="Conversion in each scenario").font = BOLD
    for column, (label, formula) in enumerate(scenarios, start=2):
        sheet.cell(row=SCENARIO_HEADER_ROW, column=column, value=label).font = BOLD
        sheet.cell(row=SCENARIO_ROW, column=column, value=formula).number_format = PERCENT


def _write_counties(sheet: Worksheet, table: dict[str, CountyRecord]) -> None:
    for column, header in enumerate(TABLE_HEADERS, start=1):
        cell = sheet.cell(row=TABLE_HEADER_ROW, column=column, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for row, cost in enumerate(EXAMPLE_REQUEST.counties, start=FIRST_COUNTY_ROW):
        sheet.cell(row=row, column=1, value=table[cost.county_fips].county_name).fill = INPUT_FILL
        for column, value in enumerate((cost.cpc_usd.min, cost.cpc_usd.max), start=2):
            cell = sheet.cell(row=row, column=column, value=value)
            cell.number_format = MONEY
            cell.fill = INPUT_FILL
        for column, formula in enumerate(_county_formulas(row), start=4):
            cell = sheet.cell(row=row, column=column, value=formula)
            if column >= 11:
                cell.number_format = PERCENT
            elif column in (4, 6, 8):
                cell.number_format = MONEY


def _style_sheet(sheet: Worksheet) -> None:
    last = FIRST_COUNTY_ROW + len(EXAMPLE_REQUEST.counties) - 1
    for column in VERDICT_COLUMNS:
        for word, color in VERDICT_FILLS:
            fill = PatternFill(fill_type="solid", start_color=color, end_color=color)
            sheet.conditional_formatting.add(
                f"{column}{FIRST_COUNTY_ROW}:{column}{last}",
                CellIsRule(operator="equal", formula=[f'"{word}"'], fill=fill),
            )
    sheet.cell(
        row=last + 2,
        column=1,
        value=(
            "GREEN: even the dearest click pays off. YELLOW: only the cheaper clicks do. "
            "RED: not even the cheapest; write no ads for that county."
        ),
    ).font = MUTED
    sheet.column_dimensions["A"].width = 36
    for column in "BCDEFGHIJKL":
        sheet.column_dimensions[column].width = 14


def build_workbook(output_path: Path, table: dict[str, CountyRecord]) -> None:
    """Create the one-sheet account workbook with live formulas."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    if not isinstance(sheet, Worksheet):
        raise TypeError("a new workbook must start with a worksheet")
    sheet.title = SHEET_TITLE
    _write_inputs(sheet)
    _write_counties(sheet, table)
    _style_sheet(sheet)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)


def _account_rows(table: dict[str, CountyRecord]) -> list[str]:
    rows: list[str] = []
    for cost in EXAMPLE_REQUEST.counties:
        account = evaluate_county_account(EXAMPLE_REQUEST, cost, table[cost.county_fips])
        covered = " / ".join(f"${s.max_cpc_usd:.2f}" for s in account.scenarios)
        rows.append(
            f"| {account.county_name} | ${cost.cpc_usd.min:.2f}–${cost.cpc_usd.max:.2f} "
            f"| {covered} | **{account.verdict.upper()}** |"
        )
    return rows


def _example_signals(table: dict[str, CountyRecord], fips: str) -> CountySignals:
    """Signals with an empty recent window: the cautious default of the prompts."""
    county = table[fips]
    return CountySignals(
        county_fips=county.fips,
        county_name=county.county_name,
        owner_occupied=county.owner_occupied,
        standouts=standouts(county, table),
        recent=RecentActivity(
            available=True,
            source=RECENT_SOURCE,
            window_start=date(2026, 1, 1),
            window_end=date(2026, 12, 31),
        ),
    )


def _account_section(table: dict[str, CountyRecord]) -> list[str]:
    margin = EXAMPLE_REQUEST.conversion_margin
    return [
        "## 1. Does it pay off?",
        "",
        f"Open [{WORKBOOK_NAME}]({WORKBOOK_NAME}) and replace the yellow cells with your own "
        "numbers: what a buyer pays per lead, your average landing page conversion, how much it "
        "varies, the share of leads accepted, and the click cost of each county.",
        "",
        "To get the click cost, open Keyword Planner, set the location to the county, and copy "
        '"Top of page bid (low range)" and "Top of page bid (high range)" for your keywords '
        f"([Google Ads Help]({KEYWORD_PLANNER_HELP})). They are estimates, not what you will pay.",
        "",
        f"Example: lead at ${EXAMPLE_REQUEST.lead_value_usd:.0f}, conversion "
        f"{EXAMPLE_REQUEST.conversion_rate:.0%} ± {margin:.0%}, every lead accepted.",
        "",
        "| County | Click cost | Max click cost covered (below / average / above) | Result |",
        "|---|---|---|---|",
        *_account_rows(table),
        "",
        "A **RED** county gets no ads: change the numbers or pick another county. The sheet does "
        "not rank counties.",
        "",
    ]


def _signals_section(table: dict[str, CountyRecord], angles: AnglesConfig) -> list[str]:
    lines = [
        "## 2. What happens there?",
        "",
        "Two layers, never added or compared with each other.",
        "",
        "**History (official record).** A storm kind is an angle when the county had more days "
        "of it than 90% of counties of similar size. For the example counties:",
        "",
    ]
    for cost in EXAMPLE_REQUEST.counties:
        signals = _example_signals(table, cost.county_fips)
        lines += [f"- {brief.fact}" for brief in build_briefs(signals, angles)]
    lines += [
        "",
        f"**Recent (preliminary reports).** Query the [{RECENT_SOURCE}]"
        f"({STORM_REPORTS_PAGE}) for the last 12 months. An ad may speak of a recent storm only "
        "with a report of that kind in the last 90 days.",
        "",
    ]
    return lines


def _prompt_section(
    table: dict[str, CountyRecord], angles: AnglesConfig, vertical: VerticalConfig
) -> list[str]:
    signals = _example_signals(table, DALLAS_FIPS)
    name = signals.county_name
    brief = build_briefs(signals, angles)[0]
    topic = angles.angles[brief.angle].topic
    blocks = (
        ("One angle at a time", build_angle_prompt(name, brief, topic)),
        ("The control, which knows only the county", build_control_prompt(name)),
        (
            "Landing page headline and questions",
            build_intake_prompt(name, vertical.required_question_topics),
        ),
    )
    lines = [
        "## 3. What to say",
        "",
        "Paste into ChatGPT or Claude, one prompt per conversation. The examples are for "
        f"{name}. For another county, change the name, the topic and the official record. With "
        'a report in the last 90 days, put its date in "Recent reports" and drop the rule '
        "about recent storms.",
        "",
    ]
    for title, prompt in blocks:
        lines += [f"### {title}", "", "```text", prompt, "```", ""]
    return lines


def _checklist_section(compliance: ComplianceConfig) -> list[str]:
    rules = compliance.roofing_copy
    refuse = [*rules.promises, *rules.assertions, *rules.ad_only, *rules.current_event]
    limits = compliance.character_limits
    return [
        "## 4. Check before using",
        "",
        "Rewrite or drop any text that fails one of these:",
        "",
        f"- [ ] Headlines up to {limits.headline} characters, descriptions up to "
        f"{limits.description}.",
        *(f"- [ ] {rule.description}" for rule in refuse),
        *(f"- [ ] {rule.description}" for rule in compliance.fair_housing.rules),
        "- [ ] No bracketed blanks left, such as [phone].",
        "",
        "Confirm with whoever buys the lead:",
        "",
        *(f"- [ ] {rule.reason}" for rule in compliance.human_review_patterns.rules),
        *(f"- [ ] {rule.description}" for rule in rules.review),
        "",
        compliance.disclaimer,
        "",
    ]


def _test_section(angles: AnglesConfig) -> list[str]:
    lines = ["## 5. Test it", "", angles.test_plan.en, ""]
    for text in angles.angles.values():
        never = " ".join(item.en for item in text.do_not_claim)
        lines += [
            f"### {text.label.en}",
            "",
            f"- Hypothesis: {text.hypothesis.en}",
            f"- Caveat: {text.caveat.en}",
            f"- Never claim: {never}",
            "",
        ]
    lines += ["## What the data does not say", ""]
    lines += [f"- {item.en}" for item in angles.caveats]
    return lines


def build_readme() -> str:
    """The whole playbook text."""
    table = load_county_table(REPO_ROOT / "data" / "counties.parquet")
    angles = load_angles_config()
    vertical = load_verticals_config().verticals[angles.vertical]
    lines = [
        "# County Campaign Builder: playbook without code",
        "",
        "For whoever buys traffic for a pay-per-lead roof replacement campaign and wants the "
        "same method in a spreadsheet and a chat window. Generated by "
        "`scripts/build_playbook.py`; edit the generator, not this file.",
        "",
        "This is a proof of method on public data. It has not been validated with real traffic.",
        "",
        *_account_section(table),
        *_signals_section(table, angles),
        *_prompt_section(table, angles, vertical),
        *_checklist_section(load_compliance_config()),
        *_test_section(angles),
    ]
    return "\n".join(lines) + "\n"


def main(output_dir: Path = PLAYBOOK_DIR) -> None:
    """Write both playbook files."""
    table = load_county_table(REPO_ROOT / "data" / "counties.parquet")
    build_workbook(output_dir / WORKBOOK_NAME, table)
    readme = output_dir / README_NAME
    readme.write_text(build_readme(), encoding="utf-8")
    print(f"wrote {readme} and {output_dir / WORKBOOK_NAME}")


if __name__ == "__main__":
    main()
