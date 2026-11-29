"""The page scripts: syntax, translations in step with the server and the cross-county check."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

from county_campaign_builder.copy_checks import headline_key
from county_campaign_builder.domain import load_compliance_config
from county_campaign_builder.signals import PEER_BANDS

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"


def _runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "eval_web_script", REPO_ROOT / "scripts" / "eval_web.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _i18n(expression: str) -> object:
    return _runner().evaluate("i18n.js", f"() => ({expression})", [[]])[0]


@pytest.mark.parametrize("module", sorted(path.name for path in WEB_DIR.glob("*.js")))
def test_page_scripts_parse(module: str) -> None:
    _runner().check_syntax(module)


def test_both_languages_have_the_same_keys() -> None:
    english = cast("list[str]", _i18n("Object.keys(I18N.en)"))
    portuguese = cast("list[str]", _i18n("Object.keys(I18N.pt)"))

    assert sorted(english) == sorted(portuguese)


def test_every_text_the_page_asks_for_exists() -> None:
    english = set(cast("list[str]", _i18n("Object.keys(I18N.en)")))
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    script = (WEB_DIR / "app.js").read_text(encoding="utf-8")

    used = set(re.findall(r'data-i18n="(\w+)"', html))
    used |= set(re.findall(r'\bt\("(\w+)"', script))
    used |= set(re.findall(r'\["(row\w+)",', script))

    assert used - english == set()


def test_review_reasons_and_peer_groups_are_translated() -> None:
    rules = load_compliance_config()
    listed = {rule.rule_id for rule in rules.human_review_patterns.rules}
    listed |= {rule.rule_id for rule in rules.roofing_copy.review}
    listed |= {
        "headline-without-county-name",
        "missing-qualification-topic",
        "asset-missing",
        "asset-rejected",
    }

    assert listed <= set(cast("list[str]", _i18n("Object.keys(REVIEW_REASONS_PT)")))
    groups = set(cast("list[str]", _i18n("Object.keys(PEER_GROUPS_PT)")))
    assert groups == {label for _, _, label in PEER_BANDS}


def test_page_and_server_compare_headlines_the_same_way() -> None:
    texts = ["Storm-Ready Roof?", "  storm ready ROOF ", "St. Louis: Hail & Wind!", ""]

    found = _runner().evaluate("copy_flags.js", "headlineKey", [[text] for text in texts])

    assert found == [headline_key(text) for text in texts]


def test_page_reports_angle_headlines_repeated_across_counties() -> None:
    def pack(county: str, *headlines: str) -> dict[str, object]:
        ads = {"headlines": [{"text": text} for text in headlines]}
        return {"county_name": county, "angles": [{"ads": ads}]}

    first = pack("Cook County", "Tornado Season?", "Cook Hail Check")
    second = pack("Pinellas County", "tornado season", "Pinellas Hurricane Prep")

    found = _runner().evaluate("copy_flags.js", "repeatedHeadlines", [[[first, second]], [[first]]])

    assert found == [
        [{"text": "Tornado Season?", "counties": ["Cook County", "Pinellas County"]}],
        [],
    ]


def test_runner_reports_node_errors() -> None:
    with pytest.raises(RuntimeError, match="node failed"):
        _runner().evaluate("copy_flags.js", "missingFunction", [[]])


def test_runner_reports_missing_node(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda _name: None)

    with pytest.raises(RuntimeError, match="Node.js is required"):
        _runner().check_syntax("copy_flags.js")
