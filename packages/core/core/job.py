from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from core.streams import Boundary


class SabbaticalWindow(BaseModel):
    start: Boundary
    end: Boundary
    remaining_fraction: Decimal = Field(ge=0, le=1)


class AgeFactor(BaseModel):
    """Defined-benefit age factor at a given age."""

    age_months: int = Field(ge=0)
    factor: Decimal = Field(ge=0)


class FormulaPension(BaseModel):
    """Defined-benefit pension formula attached to a job.

    Benefit = service_credit_years x age_factor x final_compensation.
    All dollar amounts are real today's dollars; the simulation consumes the
    projected benefit stream as-is (no inflation conversion), and
    `benefit_real_growth_rate` is a real growth rate.
    """

    service_start: Boundary
    claim: Boundary
    age_factor_table: list[AgeFactor]
    final_comp_averaging_months: int = Field(default=36, ge=1)
    trust_factor: Decimal = Field(default=Decimal(1), ge=0, le=1)
    benefit_real_growth_rate: Decimal = Decimal(0)


class Job(BaseModel):
    label: str | None = None
    annual_income: Decimal = Field(ge=0)
    # Deprecated stored-plan input; migrated to payroll contributions on load.
    annual_tax_deferred: Decimal = Field(default=Decimal(0), ge=0)
    annual_raise: Decimal = Decimal(0)
    start: Boundary
    end: Boundary | None = None
    social_security_eligible: bool = True
    sabbaticals: list[SabbaticalWindow] = Field(default_factory=list)
    pension: FormulaPension | None = None

    @model_validator(mode="after")
    def _tax_deferred_within_income(self) -> Job:
        if self.annual_tax_deferred > self.annual_income:
            raise ValueError("annual_tax_deferred must not exceed annual_income")
        return self

    @model_validator(mode="after")
    def _pension_requires_end(self) -> Job:
        # Service credit and final compensation are both measured to the job's
        # end, so an open-ended pensioned job has no computable benefit.
        if self.pension is not None and self.end is None:
            raise ValueError("a job with a pension must have an end boundary")
        return self
