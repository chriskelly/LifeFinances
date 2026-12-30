# Taxes

Scope: the annual tax kernel, the taxable income base, the 2026 statutory
tables, the annual review procedure, the float mirror, and the model's tax
limitations. Read before changing tax rules or adding a state.

## Annual kernel

`annual_tax` lives in `packages/domain/domain/taxes/kernel.py` and is exported
from `domain.taxes` with `AnnualTaxBreakdown`:

```python
def annual_tax(
    *,
    filing_status: FilingStatus,
    state: str | None,
    ordinary_income: Decimal,
    social_security_income: Decimal,
    capital_gains: Decimal,
    early_withdrawal_penalty_base: Decimal,
    year: int,
) -> AnnualTaxBreakdown
```

- `ordinary_income` is total federal ordinary income, including
  `social_security_income`: job income after pre-tax deferrals, taxable Social
  Security, pension income, manual income, and (for the drawdown layer)
  traditional withdrawals and RMDs.
- `social_security_income` is the taxable-for-federal Social Security amount
  after the flat fraction. It is excluded from the state tax base and does not
  change federal tax.
- `capital_gains` is realized long-term gain from taxable-account withdrawals.
- `early_withdrawal_penalty_base` is the dollar amount subject to the 10%
  penalty, computed by the drawdown layer from account type, owner age, and the
  457(b) exception.
- `state` is `"California"`, `"New York"`, or `None`. `None` applies no state
  tax.
- `year` is the income year. Tables are 2026 real dollars with full indexing, so
  `year` does not change today's arithmetic; it is reserved for future table
  generations and is not validated.

`annual_tax` is pure: no I/O, no `Plan`, no timeline. It rejects invalid input
with `ValueError`: non-finite or negative numeric values,
`social_security_income > ordinary_income`, an invalid `filing_status`
(valid: `single`, `married_filing_jointly`), or an unrecognized `state`.

`AnnualTaxBreakdown` is a Pydantic `BaseModel` with five positive liabilities,
each quantized to cents with `ROUND_HALF_UP`:

| Field | Meaning |
| --- | --- |
| `federal_ordinary` | Federal tax on ordinary taxable income |
| `federal_capital_gains` | Federal long-term capital-gains tax stacked on ordinary taxable income |
| `state` | California or New York tax on non-Social-Security ordinary income plus gains |
| `early_withdrawal_penalty` | 10% additional tax on `early_withdrawal_penalty_base` |
| `total` | Sum of the four rounded lines |

The penalty is additional tax: it is not deductible and is not part of the
federal or state taxable income base.

## Income base

- `Household.ss_taxable_fraction` is the flat fraction of Social Security
  included in federal ordinary income. Its default is `0.85`.
- The load-time alias `ss_pension_taxable_fraction` is accepted; new saves write
  only `ss_taxable_fraction`. If both keys are present, the new key wins.
  Existing plans keep their stored fraction (a stored `0.80` stays `0.80`).
- Social Security contributes `social_security.total × ss_taxable_fraction` to
  federal ordinary income. Pension formula income, manual pension income, and
  `Plan.manual_income_streams` are 100% ordinary; the fraction does not apply
  to them.
- Job income after actual pre-tax contributions is 100% ordinary. Pre-tax
  contributions are actual traditional payroll deferrals plus actual funded
  savings traditional IRA contributions; payroll Roth and Roth/taxable savings
  are after-tax.
- Annual ordinary income is reduced by pre-tax contributions only up to annual
  non-Social-Security ordinary income, preserving
  `ordinary_income >= social_security_income` for the kernel.
- State tax excludes taxable Social Security: `state_ordinary =
  ordinary_income − social_security_income`, and the state base is
  `state_ordinary + capital_gains`. California and New York both fully exempt
  Social Security benefits. There is no state Social Security editor field;
  adding a state that taxes Social Security needs a state-specific rule or
  input (tracked on issue #200).
- FICA and Medicare stay on full job gross income (pre-tax contributions do not
  reduce them) and are computed outside the kernel (`compute_taxes`); the kernel
  handles income tax and the penalty.

## Calculation order

For one year:

1. **Standard deduction → ordinary first.** `ordinary_taxable = max(0,
   ordinary_income − standard_deduction)`; `unused_deduction =
   max(0, standard_deduction − ordinary_income)`; `gains_taxable =
   max(0, capital_gains − unused_deduction)`.
2. **Federal ordinary:** progressive tax on `ordinary_taxable`.
3. **Federal long-term capital gains:** stack gains on `ordinary_taxable`.
   `long_term_capital_gains_tax` in `domain/taxes/brackets.py` computes
   progressive tax on `ordinary_taxable + gains_taxable` minus progressive tax
   on `ordinary_taxable`, using `FEDERAL_LTCG_BRACKETS` (0%, 15%, 20%).
4. **State:** progressive state tax on `state_ordinary + capital_gains` after
   the state standard deduction. The state deduction offsets combined
   non-Social-Security income, so it offsets ordinary first and gains next.
5. **Penalty:** `EARLY_WITHDRAWAL_PENALTY_RATE × early_withdrawal_penalty_base`,
   quantized half-up to cents.
6. **Total:** sum of the four rounded lines.

Hand examples (single filer, 2026):

- Ordinary `$60,000`, gains `$10,000`: deduction `$16,100` gives ordinary
  taxable `$43,900`, gains taxable `$10,000`, total taxable `$53,900`.
  Federal ordinary = `$1,240 + 12% × $31,500 = $5,020.00`. Federal LTCG =
  `15% × ($53,900 − $49,450) = $667.50` (the first `$49,450` is at 0%). A
  `$1,000` penalty base adds `$100.00`.
- Ordinary `$94,000` including `$34,000` taxable Social Security, no gains:
  New York state base is `$60,000`; after the `$8,000` deduction, `$52,000`
  taxable, New York tax is `$2,643.00`. California taxes the same `$60,000`
  base after its `$5,900` deduction: `$1,731.08`. Federal ordinary tax on
  `$94,000` is `$11,850.00` in both cases.

## 2026 statutory tables

All tables live in `packages/domain/domain/statutory/taxes.py`, next to
`LAST_REVIEWED_YEAR = 2026`, `STALENESS_GRACE_YEARS = 2`, `SOURCE_NOTES`,
`Bracket`, and `is_tax_data_stale`. Each bracket is
`(rate, highest_dollar_at_rate, cumulative_prior_tax_in_dollars)`; the
cumulative-prior column is derived from the rate and cap columns and pinned by
tests.

### Federal ordinary

Standard deduction: single `$16,100`; married filing jointly `$32,200`.

| Rate | Single cap | MFJ cap |
| --- | --- | --- |
| 10% | 12,400 | 24,800 |
| 12% | 50,400 | 100,800 |
| 22% | 105,700 | 211,400 |
| 24% | 201,775 | 403,550 |
| 32% | 256,225 | 512,450 |
| 35% | 640,600 | 768,700 |
| 37% | infinity | infinity |

### Federal long-term capital gains

| Rate | Single cap | MFJ cap |
| --- | --- | --- |
| 0% | 49,450 | 98,900 |
| 15% | 545,500 | 613,700 |
| 20% | infinity | infinity |

### California

Standard deduction: single `$5,900`; MFJ `$11,800`.

| Rate | Single cap | MFJ cap |
| --- | --- | --- |
| 1% | 11,456 | 22,912 |
| 2% | 27,157 | 54,314 |
| 4% | 42,861 | 85,722 |
| 6% | 59,498 | 118,996 |
| 8% | 75,197 | 150,394 |
| 9.3% | 384,109 | 768,218 |
| 10.3% | 460,927 | 921,854 |
| 11.3% | 768,213 | 1,536,426 |
| 12.3% | infinity | infinity |

### New York

Standard deduction: single `$8,000`; MFJ `$16,050`. Thresholds are unchanged
from 2025. Caps are the official inclusive bracket tops.

| Rate | Single cap | MFJ cap |
| --- | --- | --- |
| 3.9% | 8,500 | 17,150 |
| 4.4% | 11,700 | 23,600 |
| 5.15% | 13,900 | 27,900 |
| 5.4% | 80,650 | 161,550 |
| 5.9% | 215,400 | 323,200 |
| 6.85% | 1,077,550 | 2,155,350 |
| 9.65% | 5,000,000 | 5,000,000 |
| 10.3% | 25,000,000 | 25,000,000 |
| 10.9% | infinity | infinity |

### Penalty rate and sources

`EARLY_WITHDRAWAL_PENALTY_RATE = Decimal("0.10")`.

Sources recorded in `SOURCE_NOTES`:

- Federal: IRS Rev. Proc. 2025-32 (ordinary brackets, standard deduction,
  long-term capital-gains thresholds):
  https://www.irs.gov/pub/irs-drop/rp-25-32.pdf
- California: FTB 2026 tax rate schedules and standard deduction:
  https://www.ftb.ca.gov/forms/2026/2026-540-tax-rate-schedules.pdf and the
  October 2026 indexing announcement:
  https://www.ftb.ca.gov/about-ftb/newsroom/tax-news/2026/10.html
- New York: DTF 2026 tax tables and IT-2105-I rate schedule/standard deduction:
  https://www.tax.ny.gov/pit/file/tax-tables/
- FICA: SSA/IRS rates: https://www.ssa.gov/oact/progdata/taxRates.html

### Annual review and real-dollar indexing

Once a year, verify every value against its source URL, update changed rates,
caps, and deductions, recompute cumulative-prior columns, and bump
`LAST_REVIEWED_YEAR`. The table test enforces that cumulative-prior values
match the rate and cap columns, and the staleness test reminds reviewers within
the grace window (`STALENESS_GRACE_YEARS`).

All amounts are 2026 real dollars with full indexing: brackets and deductions
are assumed to grow with inflation, so the same real table applies to every
projection year. The kernel's `year` parameter does not change the arithmetic;
per-year table selection, full table snapshots, and recording the review year
in result payloads are followup work.

## Float tables and scalar float mirror

`packages/domain/domain/taxes/float_tables.py` provides the simulation-side
float version generated from the Decimal tables:

- `FloatTaxTables` and `float_tax_tables()` hold float copies of the federal
  ordinary, federal LTCG, federal deduction, state bracket, state deduction,
  and penalty-rate tables. `FloatBracket = tuple[float, float, float]` mirrors
  `Bracket`. The tables are plain Python floats in tuples and dicts, built once
  at import and treated as read-only (callers must not mutate them); there are
  no hand-typed float table values. `domain` adds no numpy dependency.
- `annual_tax_float` is the scalar float mirror with the same validation and
  calculation as `annual_tax`. It returns raw unrounded floats in
  `FloatAnnualTaxBreakdown`; `total` is the sum of the unrounded lines.
- Decimal/float equivalence is tested at every federal ordinary, LTCG, and
  state bracket edge, standard-deduction edges, zero, penalty, and
  Social-Security-exclusion cases. Each line agrees within `$0.01` and `total`
  within `$0.03`: Decimal rounds each line to cents and its gains line is a
  difference of two rounded progressive taxes, so the sum of four rounded lines
  can differ from the unrounded float total by up to `$0.025` (exact cent
  equality is not required; at half-cent values binary float can land just
  below the half-cent).

The simulation boundary converts the generated tables to arrays when its
vectorized tax kernel lands; the Decimal kernel remains the source of truth for
the tables and the reference.

## Integration with `compute_taxes`

`compute_taxes` keeps the `TaxBreakdown` fields and FICA behavior and adds an
optional keyword `pre_tax_contributions` (default: an all-zero horizon series):

- `pre_tax_contributions` carries actual traditional payroll contributions plus
  actual funded savings traditional IRA contributions. Callers omitting it keep
  the zero-deduction behavior.
- Each month's non-Social-Security ordinary income before deductions is job
  gross plus `pension.stored_total` (formula + manual income). Taxable Social
  Security is `social_security.total × ss_taxable_fraction`.
- For each calendar year, `allowed_deduction = min(sum(pre_tax_contributions),
  sum(non-SS ordinary))`, so `ordinary_income = taxable Social Security +
  non-SS ordinary − allowed_deduction >= taxable Social Security`.
  `compute_taxes` calls `annual_tax` with that ordinary income and taxable
  Social Security, zero capital gains, and a zero penalty base.
- Monthly allocation weights are `taxable Social Security[m] + max(0,
  non-SS ordinary[m] − pre_tax_contributions[m])`. The annual federal
  (`federal_ordinary + federal_capital_gains`) and state amounts are distributed
  to months in proportion to those weights, quantized half-up to cents. A month
  whose deductions exceed its non-SS ordinary contributes only its taxable
  Social Security weight, so no monthly tax line becomes positive. The annual
  state tax is computed on the Social Security-excluded base, but the monthly
  state line uses the same total-ordinary share as the federal line.
- FICA/Medicare remain unchanged: Medicare is a flat rate on gross job pay;
  Social Security is capped at the annual wage base; all monthly lines remain
  negative. `stored_total` is the sum of the monthly components.

Monthly tax lines are a timing approximation: annual totals are exact (up to
per-month cent rounding), while deductions affect the monthly weights. In a
year where Social Security and other income fall in different months (for
example Social Security starts mid-year), monthly state tax timing is also
approximate because it follows the weighted ordinary share; the annual state
total is exact.

## Limitations

- **States:** California and New York only (`state=None` applies no state tax;
  an unrecognized state raises `ValueError`). Only single and married filing
  jointly filing statuses are modeled. Residence state is fixed for the
  projection; state moves are not modeled.
- **Social Security:** both modeled states exclude Social Security from state
  tax; adding a state that taxes Social Security requires a state-specific rule
  or input (issue #200). The federal fraction is flat: no IRC §86 provisional
  income phase-in, so traditional withdrawals do not change the taxable share
  of Social Security. NIIT and IRMAA are not modeled.
- **Federal deductions:** base standard deduction only; the age-65 additional
  standard deduction and the temporary OBBBA senior deduction are not modeled.
  AMT, credits, and itemized deductions are not modeled.
- **State rules:** state-specific pension exclusions (for example New York's
  `$20,000` age-59½ pension/IRA exclusion and government-pension subtraction),
  state credits, itemized deductions, New York local income tax and tax-benefit
  recapture, and California's 1% surtax over `$1M` are not modeled.
- **Capital gains:** long-term gains only, all realized gains are long-term;
  no short-term gains or lot selection, no annual dividend tax (returns are
  unrealized price appreciation until sale), no loss harvesting, and no tax
  benefit for underwater taxable withdrawals (they are return of basis). There
  is no step-up at death in this model.
- **Withdrawals and contributions:** the kernel takes the penalty base and
  capital gains as inputs; RMDs, penalty eligibility (age, rule of 55, 457(b)),
  traditional withdrawals, and contribution routing belong to the drawdown and
  cashflow layers. No per-year table selection; full table snapshots are
  followup.
