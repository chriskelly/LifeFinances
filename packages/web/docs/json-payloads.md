# Explain JSON payloads

Scope: field names and meanings returned by the `/api/*` explain routes. Read
before quoting a field or adding one; HTTP and error semantics are in
`packages/web/docs/json-api.md`. Mechanism (essential / discretionary / general /
legacy spending, Merton allocation) is in `packages/simulation/README.md` — this
file does not restate those equations.

## Series

Real monthly dollars, except `savings_stock_allocation`, which is a fraction of
savings. Month 0 is the summary `start_month`. `balance_start`, the three
withdrawal series, and `savings_stock_allocation` are Monte Carlo
percentile-major: omit `percentile` to get every configured percentile in one
response. The `wealth_*` and contribution-total series have no percentile axis.

The envelope is `plan_id`, `name`, `series`, `month`, an optional
`month_from`/`month_to` pair, `labels`, and `rows`. `month_from` and `month_to`
are absent when no range is used, never `null`. Each row is
`{percentile, values}`; fixed-path horizon series return one row with
`percentile: null`. `labels` holds one ISO `YYYY-MM` calendar month per returned
month, aligned with every row's `values`, so `labels[i]` names `values[i]`; it is
derived from `start_month` and sliced with the requested months. `month=<int>` is
a zero-based horizon index and returns that month as a one-element `values` list.
`month` is always present and stays `null` when it is not used.

`month_from` and `month_to` are inclusive zero-based horizon indices. Either may
be omitted: `month_from` alone runs to the last month, `month_to` alone starts at
month 0. Derive an index with
`(year - start_month.year) * 12 + (month - start_month.month)`; negative indexes
are rejected. They cannot be combined with `month` — that is 400
`invalid_query` — and `month_from` greater than `month_to` is 400
`invalid_range`. Both checks are horizon-independent and run before the
simulation. A supplied bound outside the horizon is 400 `month_out_of_range`,
with the parameter named in the message and `min`/`max` set to the horizon
bounds; when both bounds are out of range, `month_from` is reported first. A
zero-month horizon answers `series has no months` without naming the parameter or
setting `min`/`max`. When a range is used, the envelope echoes the effective
`month_from` and `month_to`, and `month` stays `null`. Omitting all three month
parameters leaves the payload unchanged apart from `labels`.

| Name | Meaning |
| --- | --- |
| `balance_start` | Savings at the start of the month, before that month's income, withdrawals, and returns. Month 0 is the plan's current savings. Monte Carlo percentiles. |
| `withdrawals_essential` | Amount withdrawn that month for essential spending. |
| `withdrawals_discretionary` | Amount withdrawn that month for discretionary spending. |
| `withdrawals_general` | Amount withdrawn that month for general spending. |
| `withdrawals_total` | Sum of the three withdrawal series. |
| `savings_stock_allocation` | Fraction of savings in stocks after that month's withdrawal. Monte Carlo percentiles. |
| `wealth_job` | Remaining present value of tax-prorated real job income, including the current month, discounted at the planning bond rate. One path, shared by every run. |
| `wealth_social_security` | Same present-value definition, for Social Security. |
| `wealth_pension` | Same present-value definition, for pension income. |
| `wealth_manual` | Same present-value definition, for manual income streams. |
| `total_contributions` | Actual contributions (payroll plus savings) added to the balance that month, in real dollars. One fixed path shared by every run. |
| `total_payroll_requested` | Total payroll contribution amounts requested that month before the per-owner gross clamp. One fixed path shared by every run. |
| `total_payroll_actual` | Total payroll contribution amounts actually funded that month after the per-owner gross clamp. One fixed path shared by every run. |

## Summary

Scalars for the cached run. No month arrays. `plan_id` and `name` are on every
explain route and are omitted here.

| Name | Meaning |
| --- | --- |
| `ran_at` | ISO timestamp of the cached run. |
| `horizon_months` | Number of simulated months. |
| `num_runs` | Monte Carlo run count. |
| `percentiles` | Configured percentile values, ascending. |
| `start_month` | `[year, month]` of month 0. |
| `num_runs_insufficient` | How many runs had a month where requested withdrawals exceeded savings plus that month's income and actual contributions, and withdrawals were clamped to what was available. |
| `resolved_assumptions.annual_inflation` | Annual inflation rate used for the whole horizon. |
| `resolved_assumptions.annual_stock_return` | Expected annual stock return used for planning. |
| `resolved_assumptions.annual_bond_return` | Expected annual bond return used for planning. |
| `resolved_assumptions.annual_stock_log_variance` | Annual variance of stock log returns used by Merton allocation. |
| `resolved_assumptions.planning_preset` | Preset that produced the planning returns. |
| `resolved_assumptions.inflation_source` | `manual`, or a market-data source: `live`, `cache`, or `vendored`. |
| `resolved_assumptions.inflation_observation_date` | Date of the inflation observation. Null when the rate is manual. |
| `resolved_assumptions.sp500_source` | Source of the S&P close used for CAPE presets. Null when the preset does not use one. |
| `resolved_assumptions.sp500_observation_date` | Date of that S&P close. Null when unused. |
| `resolved_assumptions.treasury_source` | Source of the Treasury real yield. Null when the preset does not use one. |
| `resolved_assumptions.treasury_observation_date` | Date of that yield. Null when unused. |
| `spending.initial` | Total withdrawals at month 0. Null when the horizon has no months. |
| `spending.lowest_percentile_year` | The configured lowest percentile, across runs, of each run's worst full 12-month average. Partial windows are ignored. Null when the horizon has fewer than 12 months. |
| `spending.median_final_year` | Median across runs of the final full 12-month average. Null when the horizon has fewer than 12 months. |
| `spending.threshold` | The plan's `summary_spending_threshold`, or null when unset. |
| `spending.bad_year_share` | Fraction of runs whose worst full 12-month average is below the threshold. Null when no threshold is set or the horizon has fewer than 12 months. |
| `spending.bad_month_share` | Fraction of all simulated run-months below the threshold. Null when no threshold is set or the horizon has no months. |

## Diagnostics

The expected path only, one value per month (except `legacy_stock_allocation`,
which is a single scalar). Real dollars, except fractions and risk aversion.
`plan_id` and `name` are omitted from the table below; the payload always
includes them.

`month=<int>` is a zero-based index into the horizon; month 0 is the Summary's
`start_month`. It slices every array to that month as a one-element list and
adds `month` to the envelope. `fields` selects named arrays: `?fields=a,b`,
`?fields=a&fields=b`, or both. Tokens are trimmed, empty tokens are ignored, and
duplicates are dropped. Valid tokens are only the array names in the table below
— `plan_id`, `name`, and `legacy_stock_allocation` are always returned and
cannot be selected. Output order follows the table. An unknown field is a 400
`unknown_field` with `allowed`. Blank `fields` (including `?fields=`) selects
every array. An out-of-range `month` returns 400 `month_out_of_range` with `min`
and `max`; a zero-month horizon omits them. Omitted together, the parameters
leave the payload unchanged.

`net_income_*` are per-month income **flows**; `income_npv` and the `wealth_*`
series are present **values** of future inflows. `net_income_total` is
`income_real + total_contributions` (total post-tax inflow before contribution
routing); the four `net_income_<source>` fields sum to it in months with
positive gross income, and in a month with no gross income the split is zero
and any residual tax is not attributed to a source.

| Name | Meaning |
| --- | --- |
| `legacy_stock_allocation` | Merton stock weight for the legacy goal. One value for the whole horizon. Always returned; not a `fields` token. |
| `rra_by_month` | Relative risk aversion. Infinity is stored as `1e300`. |
| `stock_allocation_total_portfolio` | Merton stock weight of total wealth. |
| `scheduled_wealth` | Expected-path wealth that discretionary and legacy spending are scaled against. Savings, plus the present value of future spendable income and contributions, plus the current month's income and actual contributions, before this month's withdrawals. |
| `elasticity_discretionary` | Coefficient in the discretionary spending scale `max(0, (wealth / scheduled_wealth - 1) * elasticity + 1)`. On the expected path, wealth equals scheduled wealth, so the scale is 1. The coefficient itself varies by month. |
| `elasticity_legacy` | Same coefficient for the legacy goal. |
| `savings_balance` | Post-withdrawal savings on the expected path, floored away from zero for allocation math. Month 0 differs from series `balance_start`, which is the balance before that month's income and withdrawals. |
| `income_npv` | Present value of future spendable income plus future contributions, excluding the current month. Public diagnostics keep this combined future-inflow total. |
| `wealth_base` | `savings_balance` plus `income_npv`. |
| `essential_reserve` | Present value set aside for remaining essential spending, excluding the current month. |
| `discretionary_reserve` | Present value set aside for remaining discretionary spending, excluding the current month. |
| `legacy_reserve` | Present value set aside for the legacy goal. |
| `discretionary_pool` | Wealth left for discretionary spending after earlier reserves are carved out. |
| `legacy_pool` | Wealth left for the legacy goal after earlier reserves are carved out. |
| `general_pool` | Wealth left for general spending after essential, discretionary, and legacy reserves are carved out. |
| `stocks_target` | Dollar amount of stocks implied by the discretionary, legacy, and general pools. |
| `expected_savings_stock_fraction` | `stocks_target / savings_balance`, clamped to the range 0 through 1. |
| `net_income_total` | Post-tax inflow for the month, in real dollars: `income_real + total_contributions`. A **monthly flow**, not a present value. |
| `net_income_job` | Job portion of `net_income_total` for the month. |
| `net_income_social_security` | Social Security portion of `net_income_total` for the month. |
| `net_income_pension` | Pension portion of `net_income_total` for the month. |
| `net_income_manual` | Manual-income portion of `net_income_total` for the month, including the manual streams' own real/nominal basis. |
