"""Help-tooltip copy for the plan editor.

Spending-summary copy lives in ``spending_summary.py`` because the explain
payload shares it.
"""

# Household
MAX_AGE_HELP = (
    "When the simulation ends. The simulation runs until the later of you or "
    "your partner's Max age."
)
INCLUDE_PARTNER_HELP = (
    "Adds a partner to the household so you can enter their birth date, jobs, "
    "Social Security, and earnings. Turning this off removes their jobs and "
    "Social Security earnings when saved."
)
RESIDENCE_STATE_HELP = (
    "State income tax is modeled only for the states offered in this menu."
)
SS_TAXABLE_FRACTION_HELP = (
    "Share of Social Security benefits included in federal ordinary income "
    "and therefore subject to taxation (85% is the max). Read more here: "
)
SSA_SS_TAXATION_URL = "https://www.ssa.gov/faqs/en/questions/KA-02471.html"
SS_TAXABLE_FRACTION_STATE_NOTE = (
    ". State tax excludes Social Security in both modeled states."
)
SS_TRUST_FACTOR_HELP = (
    "How much you trust social security (100% = full projected benefits). "
    "Scales each person's payments by this amount."
)

# Jobs
JOB_ANNUAL_INCOME_HELP = (
    "Gross annual pay in today's dollars before tax-deferred contributions "
    "and taxes. It grows by the annual raise while the job is active."
)
JOB_ANNUAL_TAX_DEFERRED_HELP = (
    "Annual pre-tax deferral from this job, such as trad 401(k) or 403(b) "
    "contributions. Lowers taxable job income and cannot exceed annual income."
)
JOB_ANNUAL_RAISE_HELP = (
    "Expected annual raise above inflation while this job is active. Enter "
    "0% for flat real pay."
)
JOB_SS_ELIGIBLE_HELP = (
    "Whether this job's earnings count toward Social Security benefits and "
    "the Social Security wage base. Uncheck for work not covered by Social "
    "Security."
)
PENSION_SELECT_HELP = (
    "Optional pension formula for this job. CalSTRS 2% at 62 uses "
    "California's statutory age factors; other pension types are not editable "
    "yet."
)
PENSION_SERVICE_START_HELP = (
    "Date pension service credit begins. Credit runs from this date to the "
    "job's end, minus unpaid sabbatical time."
)
PENSION_CLAIM_HELP = (
    "Age or date when the pension benefit starts. The age at claim selects "
    "the age factor for defined-benefit formulas."
)
PENSION_AVERAGING_MONTHS_HELP = (
    "Number of months of final salary averaged to set final compensation for "
    "the pension formula. CalSTRS uses 36 months."
)
PENSION_TRUST_FACTOR_HELP = (
    "How much you trust the pension (100% = full calculated benefit). Scales "
    "your benefit by this amount. Lower it to stress-test pension funding "
    "risk."
)
PENSION_REAL_GROWTH_HELP = (
    "Annual increase above inflation in the pension benefit after payments "
    "start. Enter 0% for a benefit that only increases by inflation."
)
SABBATICAL_REMAINING_FRACTION_HELP = (
    "Share of the job's pay that continues during the sabbatical (100% = "
    "fully paid leave, 0% = unpaid leave). It also reduces pension service "
    "credit by the unpaid share."
)

# Manual income and spending streams
STREAM_MONTHLY_AMOUNT_HELP = (
    "Monthly amount across the selected date window. Enter in today's dollars "
    "unless Nominal is checked."
)
STREAM_NOMINAL_HELP = (
    "Check to enter a fixed future (nominal) dollar amount that does not grow "
    "with inflation. Leave unchecked to enter today's dollars; the growth rate "
    "is real when unchecked and nominal when checked."
)
STREAM_ANNUAL_GROWTH_HELP = (
    "Expected annual growth of this amount. It is a real (above-inflation) "
    "rate unless Nominal is checked, in which case it is a nominal rate."
)
LEGACY_TARGET_HELP = (
    "How much to target leaving at the end of the plan, in today's dollars. "
    "It is reserved after essential and discretionary spending and uses its "
    "own legacy risk tolerance."
)

# Social Security
CLAIM_AGE_YEARS_HELP = (
    "Age you start Social Security benefits (62 to 70). Starting before full "
    "retirement age (67) reduces the monthly benefit; delaying past 67 "
    "increases it up to age 70."
)
SS_STATEMENT_UPLOAD_HELP = (
    "Import your SSA Statement of Earnings XML to fill historical FICA "
    "earnings. The statement is parsed locally and replaces the stored "
    "earnings record for this person."
)

# Portfolio
CURRENT_SAVINGS_BALANCE_HELP = (
    "Current portfolio balance in today's dollars. For more accurate results, "
    "use post-tax value of accounts and exclude home equity and real estate."
)

# Risk
RISK_TOLERANCE_HELP = (
    "How much investment risk you are willing to take at age 20. Moving lower "
    "(toward Conservative) shifts the portfolio toward bonds and steadier "
    "spending; moving higher (toward Aggressive) shifts toward stocks and "
    "larger swings."
)
ADDITIONAL_ANNUAL_SPENDING_TILT_HELP = (
    "Extra annual growth added to planned general spending. Positive values "
    "shift spending toward later years; negative values shift it toward "
    "earlier years."
)
DELTA_AT_MAX_AGE_HELP = (
    "How much risk tolerance decreases between age 20 and the plan's max age. "
    "Higher values shift the portfolio toward bonds faster as you age; 0 "
    "keeps risk tolerance flat."
)
LEGACY_DELTA_FROM_AT_20_HELP = (
    "Adjusts risk tolerance for the legacy target (money left at the end) "
    "relative to age 20. Higher values take more stock risk for the legacy "
    "goal; lower values take less. It does not change ordinary spending."
)
PREFERENCE_FOR_THE_FUTURE_HELP = (
    "Higher values shift spending toward later years (more future-oriented); "
    "lower or negative values favor spending sooner. The underlying time "
    "preference rate is the negative of this value."
)

# Market assumptions
INFLATION_MODE_HELP = (
    "How annual inflation is projected. Suggested uses the latest 10-year "
    "breakeven inflation rate (T10YIE); Manual uses the annual rate you enter."
)
MANUAL_INFLATION_RATE_HELP = (
    "Annual inflation rate used when Inflation is set to Manual, entered as a "
    "percent (for example 2.5%). Applied as one fixed rate for the whole "
    "projection."
)
PLANNING_PRESET_HELP = (
    "How expected stock and bond returns are set for the whole projection. "
    "Presets use current market data or historical averages; Custom and Fixed "
    "let you enter returns directly."
)
FIXED_EQUITY_PREMIUM_HELP = (
    "Extra annual return stocks are assumed to earn over the 20-year TIPS "
    "yield. Bonds use the 20-year TIPS yield."
)
CUSTOM_STOCKS_BASE_HELP = (
    "Starting stock-return estimate before the stocks delta: regression "
    "prediction, conservative estimate (average of the four lowest estimates), "
    "1/CAPE, or historical average."
)
CUSTOM_STOCKS_DELTA_HELP = (
    "Percentage points added to the selected stocks base return. Positive "
    "values raise expected stock returns; negative values lower them."
)
CUSTOM_BONDS_BASE_HELP = (
    "Starting bond-return estimate before the bonds delta: the 20-year TIPS "
    "yield or the historical average bond return."
)
CUSTOM_BONDS_DELTA_HELP = (
    "Percentage points added to the selected bonds base return. Positive "
    "values raise expected bond returns; negative values lower them."
)
EXPECTED_STOCKS_RETURN_HELP = (
    "Fixed expected annual stock return used when Planning returns is set to "
    "Fixed. It drives the stock allocation and the expected-run baseline."
)
EXPECTED_BONDS_RETURN_HELP = (
    "Fixed expected annual bond return used when Planning returns is set to "
    "Fixed. It also serves as the risk-free rate for discounting and the "
    "Merton spending tilt."
)
STOCK_VOLATILITY_SCALE_HELP = (
    "Scales historical stock volatility. Values above 100% widen the range of "
    "outcomes and reduce the optimal stock allocation; values below 100% "
    "narrow it."
)

# Simulation details
BLOCK_SIZE_MONTHS_HELP = (
    "Length in months of each historical-return block sampled for a run "
    "(default 60). Larger blocks preserve longer market stretches; smaller "
    "blocks mix history more finely."
)
NUM_RUNS_HELP = (
    "Number of Monte Carlo simulation runs. More runs make percentiles and "
    "odds steadier but run slower; fewer runs are faster and noisier."
)
STAGGER_RUN_STARTS_HELP = (
    "Offsets each run's block phase so runs sample different parts of the "
    "historical blocks. Uncheck to align every run to the start of its blocks."
)
SAMPLING_SEED_HELP = (
    "Random seed for the simulation. The same seed and inputs reproduce the "
    "same results; change it to test sensitivity to sampling."
)
PERCENTILES_WEALTH_MAPPING_HELP = (
    "Comma-separated percentiles (0–100) reported in charts and results, for "
    "example 5, 50, 95. Wealth composition Low, Middle, and High use the "
    "first, middle, and last configured percentiles."
)

# Settings
FRED_API_KEY_HELP = (
    "Optional FRED API key used to refresh suggested inflation (T10YIE). "
    "Without one, you're using the older cached values. The key is available "
    "for free here: "
)
FRED_API_KEY_URL = "https://fred.stlouisfed.org/docs/api/api_key.html"
EOD_API_KEY_HELP = (
    "Optional EOD Historical Data API key used to refresh the S&P 500 close "
    "for CAPE-based planning returns. Without one, you're using the older "
    "cached values. The key is available for free here: "
)
EOD_API_KEY_URL = "https://eodhd.com/"
