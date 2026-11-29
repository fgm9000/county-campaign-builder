"""Unit tests for Pydantic v2 data contracts in county_campaign_builder.models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from county_campaign_builder.models import (
    AdDescription,
    AdHeadline,
    AdSet,
    HumanReviewItem,
    NumericRange,
    QualificationQuestion,
    normalize_nfc,
)


def test_normalize_nfc_strips_whitespace_and_composes_unicode() -> None:
    assert normalize_nfc("plain text") == "plain text"
    assert normalize_nfc("  padded text \t\n ") == "padded text"
    decomposed = "  Café  "
    assert normalize_nfc(decomposed) == "Café"


def test_numeric_range_valid_bounds_and_immutability() -> None:
    zero_range = NumericRange(min=0.0, max=0.0)
    assert zero_range.min == 0.0
    assert zero_range.max == 0.0

    valid_range = NumericRange(min=1.5, max=4.25)
    assert valid_range.min == 1.5
    assert valid_range.max == 4.25

    with pytest.raises(ValidationError):
        valid_range.min = 2.0


def test_numeric_range_rejects_inverted_and_negative_bounds() -> None:
    with pytest.raises(ValidationError, match="min must be less than or equal to max"):
        NumericRange(min=5.0, max=4.0)

    with pytest.raises(ValidationError):
        NumericRange(min=-0.1, max=1.0)

    with pytest.raises(ValidationError):
        NumericRange(min=0.0, max=-1.0)


def test_asset_models_defaults_and_trimmed_text() -> None:
    headline = AdHeadline(text=" Dallas Hail Roof Check ")
    assert headline.status == "approved"
    assert headline.rejection_reason is None
    assert headline.text == "Dallas Hail Roof Check"

    rejected = AdDescription(
        text="Free roof for you.", status="rejected", rejection_reason=" Promise "
    )
    assert rejected.status == "rejected"
    assert rejected.rejection_reason == "Promise"

    empty = AdSet()
    assert empty.headlines == []
    assert empty.description is None
    assert AdSet(headlines=[headline], description=rejected).description is rejected

    minimal = QualificationQuestion(question_index=1, question=" How old is the roof? ")
    assert minimal.question == "How old is the roof?"
    assert minimal.topic is None
    assert minimal.why is None


def test_human_review_item_is_trimmed_and_immutable() -> None:
    item = HumanReviewItem(
        item=" hail.headline_1 ",
        reason=" Unverifiable claim ",
        rule_id=" review-offer-terms ",
    )
    assert (item.item, item.rule_id) == ("hail.headline_1", "review-offer-terms")
    with pytest.raises(ValidationError):
        item.reason = "changed"
