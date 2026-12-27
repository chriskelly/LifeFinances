# Domain models and streams

Scope: the timed-stream primitive, real/nominal basis, single-person
households, and the contribution cashflow/tax pipeline. Read before adding an
income or spending source.

The finance logic here produces unified timed income/spending streams and
tax-adjusted cashflows; the pre-rebuild implementation is preserved at tag
`legacy/v1-final`.

## Stream primitive

Income and spending sources are built from `core.streams.TimedStream` and
projected with `core.timeline.project_stream`.

- **Real vs nominal:** `is_nominal=False` => today's dollars, consumed as-is by
  the simulation layer (no inflation conversion), growth is a real raise.
  `is_nominal=True` => fixed nominal dollars, deflated to today's dollars by the
  simulation layer, growth is a nominal raise.
- **No third basis mode exists**; add one only when a consumer needs it.
- **Composition:** features that modify income over a sub-window
  (e.g. planned sabbaticals — break or % reduction) are expressed by composing
  multiple `TimedStream` segments, honoring the growth re-anchoring rule on
  each segment boundary.

## Single-person households

`Household.person2` is optional (`None` = single-person plan). `Household.people`
yields present members; `Household.resolved_filing_status` derives `single` vs
`married_filing_jointly` from household size unless `filing_status` is set
explicitly. Job income, Social Security (spousal skipped when absent), pension,
taxes, and `build_monthly_cashflows` all operate over present members only.

## Contribution cashflow and taxes

`Portfolio.contributions` is the single source for new contributions. Each row
is represented by a `domain.contributions.ContributionSeries` carrying its plan
`row_index`, `owner`, `funding`, `destination_type`, and horizon-length
`requested` and `actual` Decimal series in today's dollars. Every plan row has
one series in plan order; payroll rows for an absent owner or zero-income owner
stay zero.

- **Payroll projection (`project_job_income`):** reads only payroll rows; it
  never reads `Job.annual_tax_deferred`. For each owner and month, each row
  requests `annual_amount / owner_earning_annual_income × owner_gross`, rounded
  half-up to cents. `owner_earning_annual_income` sums `annual_income` only for
  the owner's jobs with positive projected gross that month (ended, future, and
  full-sabbatical jobs excluded; partial sabbatical included). Requests are
  clamped in plan list order to the remaining owner gross; later rows take the
  remainder. Requested/actual totals and pre-tax payroll actual are exposed on
  `JobIncomeProjection`.
- **Tax treatment:** payroll rows with a traditional employer destination are
  pre-tax; payroll Roth rows are after-tax. Both reduce cash, but only pre-tax
  payroll reduces taxable ordinary income. FICA/Medicare remain on full job
  gross. `compute_taxes` accepts an optional `pre_tax_contributions` series
  containing actual traditional payroll plus actual funded traditional savings;
  annual ordinary income is floored at taxable Social Security and monthly tax
  allocation weights floor non-SS ordinary after deductions at zero. See
  `taxes.md`.
- **Savings funding:** savings rows request `annual_amount / 12` every horizon
  month, including retirement months. Monthly surplus is
  `total_gross + taxes − total_payroll_actual`. Traditional IRA rows are funded
  first in plan list order, each clamped to `max(0, surplus)`; the funded amount
  is deductible and its tax saving is added to surplus for later rows only (no
  self-funding). Savings Roth and taxable rows follow in plan list order,
  clamped to the remaining surplus. Negative surplus funds no savings row.
- **Monthly totals (`MonthlyCashflows`):** in addition to the existing gross
  income series, taxes, and `net_cashflow`, it carries `contributions`,
  `total_payroll_requested`, `total_payroll_actual`, and `total_contributions`.
  `net_cashflow = total_gross + taxes.stored_total − total_contributions` and
  satisfies the conservation identity
  `net_cashflow + total_contributions = total_gross + taxes.stored_total`.
  Leftover surplus stays in `net_cashflow`; there is no synthetic taxable
  excess row.
- **Spending invariance:** contributions allocate pre-spending surplus and do
  not lower the spending plan. The simulation adds contributions to wealth and
  to the balance before withdrawals; if contributions plus spending exceed
  income, portfolio withdrawals cover the shortfall. No post-spending clamp is
  applied.
- **Legacy migration:** `Job.annual_tax_deferred` is deprecated and ignored by
  the domain. `PlanRepository.load_plan` applies the pure migration helper and
  zeroes the field on the loaded plan; saving persists the migration and
  reloading does not duplicate rows.
