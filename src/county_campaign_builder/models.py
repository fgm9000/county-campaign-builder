"""Pydantic v2 data contracts for the county-level campaign builder."""

from __future__ import annotations

import unicodedata
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

TrafficLight = Literal["green", "yellow", "red"]
Vertical = Literal["motivated_seller", "roofing"]
AssetStatus = Literal["approved", "rejected", "regenerated", "needs_human_review", "missing"]
FactStatus = Literal["verified", "corrected", "unverified"]
CampaignStatus = Literal["success", "failed"]

FIPS_PATTERN = r"^\d{5}$"
MAX_COUNTIES_PER_COMPARISON = 10


def normalize_nfc(value: str) -> str:
    """Normalize text to Unicode NFC and strip surrounding whitespace."""
    return unicodedata.normalize("NFC", value).strip()


CleanText = Annotated[str, AfterValidator(normalize_nfc)]
CountyFips = Annotated[str, Field(min_length=5, max_length=5, pattern=FIPS_PATTERN)]


class Contract(BaseModel):
    """Base contract for all county-campaign-builder models: immutable once constructed."""

    model_config = ConfigDict(frozen=True)


StormEventKind = Literal["hail", "wind", "tornado", "tropical"]
RecentEventKind = Literal["hail", "wind", "wind_damage", "tornado", "tropical"]
MAX_ACCOUNT_COUNTIES = 3
# Example variation around the advertiser's average conversion rate.
DEFAULT_CONVERSION_MARGIN = 0.2


class NumericRange(Contract):
    """Closed non-negative numeric interval with ``min <= max``."""

    min: float = Field(ge=0)
    max: float = Field(ge=0)

    @model_validator(mode="after")
    def _validate_bounds(self) -> Self:
        if self.min > self.max:
            raise ValueError("min must be less than or equal to max")
        return self


class _CampaignInputBase(Contract):
    """Shared economic and vertical inputs for single- and multi-county requests."""

    vertical: Vertical
    bid_per_lead_usd: float = Field(gt=0)
    cpc_usd: NumericRange
    landing_cvr: NumericRange

    @model_validator(mode="after")
    def _validate_landing_cvr(self) -> Self:
        if self.landing_cvr.max > 1.0:
            raise ValueError("landing_cvr values must be between 0 and 1 (max <= 1.0)")
        return self


class CampaignInput(_CampaignInputBase):
    """Input parameters for building a single-county lead-generation campaign."""

    county_fips: CountyFips


class MultiCountyInput(_CampaignInputBase):
    """Input parameters for comparing campaigns across up to 10 counties."""

    county_fips_list: list[CountyFips] = Field(min_length=1, max_length=MAX_COUNTIES_PER_COMPARISON)

    @model_validator(mode="after")
    def _reject_duplicate_fips(self) -> Self:
        if len(set(self.county_fips_list)) != len(self.county_fips_list):
            raise ValueError("county_fips_list must not contain duplicate FIPS codes")
        return self


class NumericFact(Contract):
    """Grounded numeric claim backed by county Census or NOAA source data."""

    claim: CleanText
    field: CleanText
    value: float | int
    source: CleanText
    status: FactStatus = "unverified"


class NumericCorrection(Contract):
    """Record of an LLM-produced numeric value reconciled against authoritative county data."""

    field: CleanText
    llm_value: float | int
    source_value: float | int | None
    reason: CleanText


class UnitEconomics(Contract):
    """Deterministic unit-economics calculation and traffic-light verdict for a campaign."""

    bid_per_lead_usd: float
    cpl_best_usd: float
    cpl_worst_usd: float
    max_cpc_usd: float
    verdict: TrafficLight
    explanation: CleanText


class _AssetContract(Contract):
    """Shared moderation status fields for generated campaign assets."""

    status: AssetStatus = "approved"
    rejection_reason: CleanText | None = None


class _AdTextAsset(_AssetContract):
    """Shared text payload for short-form Google Ads copy assets."""

    text: CleanText


class AdHeadline(_AdTextAsset):
    """Single responsive search ad headline."""


class AdDescription(_AdTextAsset):
    """Single responsive search ad description."""


class AdCopy(Contract):
    """Collection of headlines and descriptions for a search ad."""

    headlines: list[AdHeadline] = Field(default_factory=list)
    descriptions: list[AdDescription] = Field(default_factory=list)


class LandingPageTop(_AssetContract):
    """Above-the-fold landing page copy and lead-capture consent disclosure."""

    headline: CleanText
    subheadline: CleanText
    cta_text: CleanText
    bullet_points: list[CleanText] = Field(default_factory=list)
    consent_disclosure: CleanText


class SMSMessage(_AssetContract):
    """Single follow-up SMS message with tracked character count."""

    message_index: int
    text: CleanText
    char_count: int


class EmailFollowup(_AssetContract):
    """Single follow-up email asset."""

    email_index: int
    subject: CleanText
    body: CleanText


class QualificationQuestion(_AssetContract):
    """Lead-qualification question used during intake."""

    question_index: int
    question: CleanText
    topic: CleanText | None = None
    why: CleanText | None = None


class CampaignAssets(Contract):
    """Complete bundle of generated assets for one county campaign."""

    questions: list[QualificationQuestion] = Field(default_factory=list)
    ad_copy: AdCopy = Field(default_factory=AdCopy)
    landing_page: LandingPageTop | None = None
    sms_messages: list[SMSMessage] = Field(default_factory=list)
    email_followups: list[EmailFollowup] = Field(default_factory=list)


class HumanReviewItem(Contract):
    """Flagged asset or claim requiring human sign-off under a compliance rule."""

    item: CleanText
    reason: CleanText
    rule_id: CleanText


class CountyCampaign(Contract):
    """Full output package for a single county campaign."""

    county_fips: CleanText
    county_name: CleanText
    vertical: Vertical
    status: CampaignStatus = "success"
    error_message: CleanText | None = None
    facts: list[NumericFact] = Field(default_factory=list)
    corrections: list[NumericCorrection] = Field(default_factory=list)
    unit_economics: UnitEconomics
    assets: CampaignAssets = Field(default_factory=CampaignAssets)
    needs_human_review: list[HumanReviewItem] = Field(default_factory=list)


class CampaignComparison(Contract):
    """Campaign packages for several counties, without ranking or recommendation."""

    campaigns: list[CountyCampaign] = Field(default_factory=list)


class CountyCpc(Contract):
    """Cost-per-click range the advertiser copied from Keyword Planner for one county."""

    county_fips: CountyFips
    cpc_usd: NumericRange


class AccountRequest(Contract):
    """The advertiser's own numbers, applied to up to three counties."""

    lead_value_usd: float = Field(gt=0)
    conversion_rate: float = Field(gt=0, le=1)
    conversion_margin: float = Field(default=DEFAULT_CONVERSION_MARGIN, ge=0, lt=1)
    acceptance_rate: float | None = Field(default=None, gt=0, le=1)
    counties: list[CountyCpc] = Field(min_length=1, max_length=MAX_ACCOUNT_COUNTIES)

    @model_validator(mode="after")
    def _reject_duplicate_counties(self) -> Self:
        codes = [county.county_fips for county in self.counties]
        if len(set(codes)) != len(codes):
            raise ValueError("each county can appear only once")
        return self


class ConversionScenario(Contract):
    """Auction math for one conversion rate: below, at or above the advertiser's average."""

    conversion_rate: float
    verdict: TrafficLight
    cpl_best_usd: float
    cpl_worst_usd: float
    max_cpc_usd: float


class CountyAccount(Contract):
    """Whether one county pays off with the advertiser's numbers."""

    county_fips: CountyFips
    county_name: CleanText
    owner_occupied: int | None
    cpc_usd: NumericRange
    scenarios: list[ConversionScenario]
    verdict: TrafficLight
    break_even_cvr: NumericRange
    best_max_cpc_usd: float
    blocked: bool


class AccountComparison(Contract):
    """Counties side by side; no ranking and no recommendation."""

    acceptance_rate: float
    acceptance_assumed: bool
    counties: list[CountyAccount]


class Standout(Contract):
    """A storm kind on which the county is above 90% of counties of similar size."""

    event: StormEventKind
    days: int
    share_below: float
    peer_group: CleanText
    peer_counties: int
    period: CleanText
    source: CleanText


class RecentEvent(Contract):
    """Days with one kind of preliminary storm report in the last 12 months."""

    event: RecentEventKind
    days: int
    last_date: date
    days_in_last_90: int


class RecentActivity(Contract):
    """The recent layer for one county; ``available`` is false when the service failed."""

    available: bool
    source: CleanText
    window_start: date
    window_end: date
    queried_at: datetime | None = None
    events: list[RecentEvent] = Field(default_factory=list)
    discarded_reports: int = 0


class CountySignals(Contract):
    """Historical standouts and recent activity, kept as two separate layers."""

    county_fips: CountyFips
    county_name: CleanText
    owner_occupied: int | None
    standouts: list[Standout]
    recent: RecentActivity


CopySource = Literal["simulated", "live"]


class LocalizedText(Contract):
    """Curated text shown in English or Portuguese."""

    en: CleanText
    pt: CleanText


class AngleBrief(Contract):
    """One weather angle: the fact written by code and the curated guidance around it."""

    angle: StormEventKind
    label: LocalizedText
    standout: Standout
    fact: CleanText
    recent_note: CleanText
    mentions_recent: bool
    hypothesis: LocalizedText
    caveat: LocalizedText
    do_not_claim: list[LocalizedText]


class AdSet(Contract):
    """The ads of one angle, or of the control."""

    headlines: list[AdHeadline] = Field(default_factory=list)
    description: AdDescription | None = None


class AnglePackage(Contract):
    brief: AngleBrief
    ads: AdSet


class LandingHeadline(_AdTextAsset):
    """Single landing page headline."""


class CountyPackage(Contract):
    """Everything written for one county: angles, control, intake and what a person must check."""

    county_fips: CountyFips
    county_name: CleanText
    source: CopySource
    signals: CountySignals
    angles: list[AnglePackage]
    control: AdSet
    landing_headline: LandingHeadline | None = None
    questions: list[QualificationQuestion] = Field(default_factory=list)
    caveats: list[LocalizedText]
    test_plan: LocalizedText
    needs_human_review: list[HumanReviewItem] = Field(default_factory=list)
