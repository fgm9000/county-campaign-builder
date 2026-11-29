"""The playbook stays in step with the code: text, and spreadsheet formulas against economics."""

from __future__ import annotations

import ast
import importlib.util
import operator
import re
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import openpyxl
import pytest
from openpyxl.worksheet.worksheet import Worksheet

from county_campaign_builder.county_data import load_county_table
from county_campaign_builder.economics import evaluate_county_account
from county_campaign_builder.models import AccountRequest

REPO_ROOT = Path(__file__).resolve().parents[1]
PLAYBOOK = REPO_ROOT / "playbook"
TABLE = load_county_table(REPO_ROOT / "data" / "counties.parquet")
BINARY: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
Value = float | str | bool


def _builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_playbook_script", REPO_ROOT / "scripts" / "build_playbook.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sheet(path: Path) -> Worksheet:
    sheet = openpyxl.load_workbook(path)["Account"]
    assert isinstance(sheet, Worksheet)
    return sheet


class _Calculator:
    """Evaluates the few spreadsheet functions the workbook uses."""

    def __init__(self, sheet: Worksheet) -> None:
        self.sheet = sheet

    def cell(self, reference: str) -> Value:
        value = self.sheet[reference].value
        if isinstance(value, str) and value.startswith("="):
            expression = value[1:].replace("$", "")
            return self._node(ast.parse(expression, mode="eval").body)
        assert isinstance(value, int | float | str)
        return value

    def _number(self, node: ast.expr) -> float:
        value = self._node(node)
        assert isinstance(value, float | int)
        return float(value)

    def _node(self, node: ast.expr) -> Value:
        if isinstance(node, ast.Constant):
            assert isinstance(node.value, int | float | str)
            return node.value
        if isinstance(node, ast.Name):
            return self.cell(node.id)
        if isinstance(node, ast.BinOp):
            return BINARY[type(node.op)](self._number(node.left), self._number(node.right))
        if isinstance(node, ast.Compare):
            assert isinstance(node.ops[0], ast.LtE)
            return self._number(node.left) <= self._number(node.comparators[0])
        assert isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        if node.func.id == "IF":
            chosen = node.args[1] if self._node(node.args[0]) else node.args[2]
            return self._node(chosen)
        numbers = [self._number(argument) for argument in node.args]
        if node.func.id == "MIN":
            return min(numbers)
        assert node.func.id == "ROUND"
        return round(numbers[0], int(numbers[1]))


def test_committed_files_match_the_generator(tmp_path: Path) -> None:
    _builder().main(tmp_path)

    generated = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert (PLAYBOOK / "README.md").read_text(encoding="utf-8") == generated
    committed, fresh = (
        _sheet(PLAYBOOK / "auction-math.xlsx"),
        _sheet(tmp_path / "auction-math.xlsx"),
    )
    assert [[c.value for c in row] for row in committed.iter_rows()] == [
        [c.value for c in row] for row in fresh.iter_rows()
    ]


@pytest.mark.parametrize(
    ("lead", "conversion", "margin", "acceptance"),
    [(125.0, 0.06, 0.2, 1.0), (125.0, 0.06, 0.2, 0.7), (60.0, 0.9, 0.5, 1.0)],
)
def test_spreadsheet_formulas_agree_with_the_application(
    tmp_path: Path, lead: float, conversion: float, margin: float, acceptance: float
) -> None:
    module = _builder()
    path = tmp_path / "auction-math.xlsx"
    module.build_workbook(path, TABLE)
    sheet = _sheet(path)
    sheet["B4"], sheet["B5"], sheet["B6"], sheet["B7"] = lead, conversion, margin, acceptance
    calculator = _Calculator(sheet)
    costs = module.EXAMPLE_REQUEST.counties
    request = AccountRequest(
        lead_value_usd=lead,
        conversion_rate=conversion,
        conversion_margin=margin,
        acceptance_rate=acceptance,
        counties=costs,
    )

    for row, cost in enumerate(costs, start=12):
        account = evaluate_county_account(request, cost, TABLE[cost.county_fips])
        shown = [calculator.cell(f"{column}{row}") for column in "DFH"]
        assert shown == [s.max_cpc_usd for s in account.scenarios]
        verdicts = [calculator.cell(f"{column}{row}") for column in "EGIJ"]
        expected = [*(s.verdict for s in account.scenarios), account.verdict]
        assert verdicts == [word.upper() for word in expected]
        assert calculator.cell(f"K{row}") == pytest.approx(account.break_even_cvr.min)
        assert calculator.cell(f"L{row}") == pytest.approx(account.break_even_cvr.max)


def test_playbook_text_carries_the_rules_and_prompts() -> None:
    text = _builder().build_readme()

    for fragment in (
        "Top of page bid (low range)",
        "**RED**",
        "last 90 days",
        "You write Google Responsive Search Ad copy",
        "You prepare the lead form",
        "What the data does not say",
    ):
        assert fragment in text
    assert not re.search(r"motivated seller|SMS|cash offer", text, re.IGNORECASE)


def test_sheet_uses_only_the_example_counties() -> None:
    sheet = _sheet(PLAYBOOK / "auction-math.xlsx")
    names = [sheet[f"A{row}"].value for row in range(12, 15)]

    assert names == [
        "Dallas County, Texas",
        "Pinellas County, Florida",
        "Cook County, Illinois",
    ]
    assert (sheet["B12"].value, sheet["C12"].value) == (2, 4)
