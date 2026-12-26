from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator

from core.accounts import Account
from core.contributions import Contribution
from core.job import Job
from core.social_security import PersonSocialSecurityConfig
from core.streams import TimedStream
from core.timeline import boundary_to_year_month

FilingStatus = Literal["married_filing_jointly", "single"]

DEFAULT_BLOCK_SIZE_MONTHS = 60  # tpaw blockSize.inMonths = 12 * 5
DEFAULT_NUM_RUNS = 500  # tpaw numOfSimulationForMonteCarloSampling
DEFAULT_STAGGER_RUN_STARTS = True  # tpaw staggerRunStarts
DEFAULT_SAMPLING_SEED = 1_234_567  # LifeFinances default for reproducibility
# Upper bound of the vendored tpaw stock-log-variance-by-block table. `core`
# cannot import `simulation`, so the value is duplicated here and pinned by
# `simulation/tests/test_presets.py` against the table itself.
MAX_BLOCK_SIZE_MONTHS = 1_440
DEFAULT_PERCENTILES = [5, 50, 95]

DEFAULT_RISK_TOLERANCE_AT_20 = Decimal(12)  # tpaw default test plan "Moderate"
# Decrease subtracted from tolerance between age 20 and max age.
# TPAW stores the negation of this displayed decrease (deltaAtMaxAge -2) and adds it.
DEFAULT_DELTA_AT_MAX_AGE = Decimal(2)
# TPAW's DEFAULT_RISK_TPAW.riskTolerance.forLegacyAsDeltaFromAt20 is 2. Unlike
# deltaAtMaxAge, this delta is not negated.
DEFAULT_LEGACY_DELTA_FROM_AT_20 = Decimal(2)
DEFAULT_TIME_PREFERENCE = Decimal(0)
DEFAULT_ADDITIONAL_ANNUAL_SPENDING_TILT = Decimal(0)

# Pinned tpaw risk-tolerance -> RRA scale constants. Not user-editable.
RISK_TOLERANCE_NUM_VALUES = 25
RISK_TOLERANCE_START_RRA = 16.0
RISK_TOLERANCE_END_RRA = 0.5

DEFAULT_EXPECTED_ANNUAL_RETURN_STOCKS = Decimal("0.05")
DEFAULT_EXPECTED_ANNUAL_RETURN_BONDS = Decimal("0.02")
DEFAULT_PLANNING_PRESET = "regression_prediction"

StockPresetBase = Literal[
    "regression_prediction", "conservative_estimate", "one_over_cape", "historical"
]
BondPresetBase = Literal["twenty_year_tips_yield", "historical"]
PlanningPreset = Literal[
    "regression_prediction",
    "conservative_estimate",
    "one_over_cape",
    "historical",
    "fixed_equity_premium",
    "custom",
    "fixed",
]


class AppSettings(BaseModel):
    fred_api_key: str | None = None
    eod_api_key: str | None = None
    default_plan_id: int | None = None

    @field_validator("fred_api_key", "eod_api_key", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value


def normalize_percentiles(value: list[int]) -> list[int]:
    if not value:
        raise ValueError("percentiles must be non-empty")
    if len(set(value)) != len(value):
        raise ValueError("percentiles must not contain duplicates")
    if any(p < 0 or p > 100 for p in value):
        raise ValueError("each percentile must be in 0..100")
    return sorted(value)


class AdvancedConfig(BaseModel):
    percentiles: list[int] = Field(default_factory=lambda: list(DEFAULT_PERCENTILES))

    @field_validator("percentiles")
    @classmethod
    def _normalize_percentiles(cls, value: list[int]) -> list[int]:
        return normalize_percentiles(value)


class SamplingConfig(BaseModel):
    block_size_months: int = Field(
        default=DEFAULT_BLOCK_SIZE_MONTHS, ge=1, le=MAX_BLOCK_SIZE_MONTHS
    )
    num_runs: int = Field(default=DEFAULT_NUM_RUNS, ge=1)
    stagger_run_starts: bool = DEFAULT_STAGGER_RUN_STARTS
    # numpy's default_rng rejects negative seeds, so an unbounded int here would
    # persist a plan that fails on every subsequent simulation run.
    seed: int = Field(default=DEFAULT_SAMPLING_SEED, ge=0)


class InflationConfig(BaseModel):
    mode: Literal["suggested", "manual"] = "suggested"
    manual_annual_rate: Decimal | None = None

    @model_validator(mode="after")
    def _require_manual_rate(self) -> InflationConfig:
        if self.mode == "manual" and self.manual_annual_rate is None:
            raise ValueError("manual_annual_rate is required when mode == 'manual'")
        return self


class RiskConfig(BaseModel):
    risk_tolerance_at_20: Decimal = Field(default=DEFAULT_RISK_TOLERANCE_AT_20, ge=0)
    # Decrease from age 20 to max age. The engine subtracts this; legacy_delta_from_at_20 is added.
    delta_at_max_age: Decimal = DEFAULT_DELTA_AT_MAX_AGE
    legacy_delta_from_at_20: Decimal = DEFAULT_LEGACY_DELTA_FROM_AT_20
    time_preference: Decimal = DEFAULT_TIME_PREFERENCE
    additional_annual_spending_tilt: Decimal = DEFAULT_ADDITIONAL_ANNUAL_SPENDING_TILT


class PlanningReturnsConfig(BaseModel):
    preset: PlanningPreset = DEFAULT_PLANNING_PRESET

    fixed_equity_premium: Decimal | None = None
    custom_stocks_base: StockPresetBase | None = None
    custom_bonds_base: BondPresetBase | None = None
    custom_stocks_delta: Decimal = Decimal(0)
    custom_bonds_delta: Decimal = Decimal(0)

    expected_annual_return_stocks: Decimal = DEFAULT_EXPECTED_ANNUAL_RETURN_STOCKS
    expected_annual_return_bonds: Decimal = DEFAULT_EXPECTED_ANNUAL_RETURN_BONDS

    stock_volatility_scale: Decimal = Field(default=Decimal(1), gt=0)

    @model_validator(mode="after")
    def _require_mode_fields(self) -> PlanningReturnsConfig:
        if self.preset == "fixed_equity_premium" and self.fixed_equity_premium is None:
            raise ValueError(
                "fixed_equity_premium is required when preset == 'fixed_equity_premium'"
            )
        if self.preset == "custom" and (
            self.custom_stocks_base is None or self.custom_bonds_base is None
        ):
            raise ValueError(
                "custom preset requires custom_stocks_base and custom_bonds_base"
            )
        return self


def _validate_job_windows(job: Job, household: Household) -> None:
    def absolute(boundary) -> int:
        year, month = boundary_to_year_month(boundary, household)
        return year * 12 + month

    low = absolute(job.start)
    high = absolute(job.end) if job.end is not None else None

    previous_end: int | None = None
    for window in job.sabbaticals:
        start = absolute(window.start)
        end = absolute(window.end)
        if start > end:
            raise ValueError("sabbatical window start must not be after its end")
        if start < low:
            raise ValueError("sabbatical window starts before the job's start")
        if high is not None and end > high:
            raise ValueError("sabbatical window ends after the job's end")
        if previous_end is not None and start <= previous_end:
            raise ValueError("sabbatical windows must be ordered and non-overlapping")
        previous_end = end


class PersonHousehold(BaseModel):
    birth_month: int = Field(ge=1, le=12)
    birth_year: int
    max_age_years: int = Field(default=100, ge=1)
    jobs: list[Job] = Field(default_factory=list)
    social_security: PersonSocialSecurityConfig = Field(
        default_factory=PersonSocialSecurityConfig
    )


class Household(BaseModel):
    person1: PersonHousehold
    person2: PersonHousehold | None = None
    social_security_trust_factor: Decimal = Field(default=Decimal(1), ge=0, le=1)
    filing_status: FilingStatus | None = None
    residence_state: str | None = None
    ss_taxable_fraction: Decimal = Field(
        default=Decimal("0.85"),
        ge=0,
        le=1,
        validation_alias=AliasChoices(
            "ss_taxable_fraction", "ss_pension_taxable_fraction"
        ),
    )

    @property
    def people(self) -> tuple[PersonHousehold, ...]:
        if self.person2 is None:
            return (self.person1,)
        return (self.person1, self.person2)

    @property
    def resolved_filing_status(self) -> FilingStatus:
        if self.filing_status is not None:
            return self.filing_status
        return "single" if self.person2 is None else "married_filing_jointly"

    @model_validator(mode="after")
    def _validate_sabbatical_windows(self) -> Household:
        for person in self.people:
            for job in person.jobs:
                _validate_job_windows(job, self)
        return self


class Portfolio(BaseModel):
    current_savings_balance: Decimal = Field(ge=0)
    accounts: list[Account] = Field(default_factory=list)
    contributions: list[Contribution] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_contribution_destinations(self) -> Portfolio:
        if not self.contributions:
            return self
        destinations = {
            (account.account_type, account.owner) for account in self.accounts
        }
        for contribution in self.contributions:
            if (contribution.destination_type, contribution.owner) not in destinations:
                raise ValueError(
                    f"no {contribution.destination_type} account "
                    f"owned by {contribution.owner}"
                )
        return self


class Plan(BaseModel):
    name: str
    household: Household
    portfolio: Portfolio
    manual_income_streams: list[TimedStream] = Field(default_factory=list)
    sampling: SamplingConfig = Field(default_factory=SamplingConfig)
    inflation: InflationConfig = Field(default_factory=InflationConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    planning_returns: PlanningReturnsConfig = Field(
        default_factory=PlanningReturnsConfig
    )
    advanced: AdvancedConfig = Field(default_factory=AdvancedConfig)
    extra_essential_spending: list[TimedStream] = Field(default_factory=list)
    extra_discretionary_spending: list[TimedStream] = Field(default_factory=list)
    # Interpreted as already-real (today's dollars) by the simulation engine —
    # unlike every other spending/income stream on this model, it is NOT
    # inflation-adjusted before being discounted.
    legacy_target: Decimal = Field(default=Decimal(0), ge=0)
    # Reporting-only floor for the results summary odds. The simulation engine
    # never reads it. The upper bound keeps a pasted exponent or an oversized
    # number from being stored where dollar formatting would later fail.
    summary_spending_threshold: Decimal | None = Field(
        default=None, ge=0, le=Decimal("1e18")
    )
