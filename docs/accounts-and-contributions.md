# Accounts and contributions

Scope: the portfolio account and contribution model — account types, treatment,
ownership, basis, access rules, contribution rows and funding rules, and the
legacy single balance.

## Account types

A plan's portfolio holds a list of accounts. Each account has one of nine
types. The type determines how withdrawals are taxed and when the account is
accessible.

| Account type | Treatment | Access before 59½ | RMD |
| --- | --- | --- | --- |
| `traditional_401k` | traditional | No in-service access. After separation in or after the year the owner turns 55, penalty-free (rule of 55) | Yes |
| `traditional_403b` | traditional | Same as a traditional 401(k) | Yes |
| `traditional_457b` | traditional | After separation, penalty-free, no age requirement | Yes |
| `traditional_ira` | traditional | Anytime, with a 10% penalty before 59½ (exceptions not modelled) | Yes |
| `roth_401k` | roth | Contributions after separation (plan permitting), not in service; earnings before 59½ are taxable and penalized | No |
| `roth_403b` | roth | Same as a Roth 401(k) | No |
| `roth_457b` | roth | Contributions after separation; earnings before 59½ are taxable and penalized | No |
| `roth_ira` | roth | Contributions anytime; earnings before 59½ are taxable and penalized | No |
| `taxable` | taxable | Always | No |

The 401(k), 403(b), and 457(b) variants are employer plans. Traditional IRA,
Roth IRA, and taxable accounts are not.

All accounts share the plan's stock/bond allocation; asset location is not
modelled.

The simulation does not apply these access and RMD rules. The expected run
tracks per-account buckets and their balances and bases; the Monte Carlo loop
still uses one aggregate balance. The table is the reference for the drawdown
rules.

- Traditional 457(b) is treated as a governmental plan; non-governmental
  457(b) rules are not modelled.
- An employer plan uses the owner's last job end as its separation date.
- A sabbatical is not a separation, so employer plans stay locked during the
  sabbatical.
- With no job there is no separation date, so employer plans stay locked.
- RMDs aggregate across a person's traditional accounts.

Not modelled: per-account separation dates, the public-safety age-50
exception, 72(t)/SEPP, the Roth 5-year rule, plan-specific in-service
distributions, HSA accounts, and inherited accounts.

## Treatment

Treatment is derived from the account type and is not stored: `traditional_*`
is traditional, `roth_*` is Roth, and `taxable` is taxable. Changing the
stored type changes the treatment.

## Ownership

An account's owner is `person1` or `person2` from the plan's household. A
taxable account may also be owned jointly. Traditional and Roth accounts
always belong to one person.

The account model does not check the owner against the household; it accepts
`person2` or `joint` even when the plan has no second person.

## Balance and basis

`balance` and `basis` are real today's dollars and must be non-negative.

- Taxable: `basis` is cost basis. The account's total unrealized gain is
  `max(0, balance - basis)`. For `0 <= withdrawal <= balance`, a withdrawal
  realizes gain pro rata: `withdrawal x max(0, (balance - basis) / balance)`,
  and basis falls by the non-gain portion. A zero-balance account realizes no
  gain.
- Roth: `basis` is contribution basis, used for access before 59½.
- Traditional: after-tax basis is not modelled and must be zero.

In the expected run, contributions add to basis for taxable and Roth accounts
and leave traditional basis at zero. A taxable withdrawal realizes gain pro
rata and reduces basis by the non-gain portion; a Roth withdrawal consumes
contribution basis first; a traditional withdrawal leaves basis at zero.
Leftover cashflow deposited into a taxable account increases both its balance
and basis. Market growth changes balances only, not basis.

`basis` may exceed `balance` for taxable and Roth accounts after market
losses. A partial withdrawal reduces basis by the non-gain portion, leaving any
excess basis in the account; a withdrawal that empties an account clears its
remaining basis to zero. An underwater taxable account realizes no loss: a
withdrawal is a return of basis with no tax benefit, and loss harvesting is not
modelled.

## Accounts in a plan

`Portfolio.accounts` defaults to an empty list. Accounts are addressed by
their list index; there are no stable account IDs. Multiple accounts of the
same type and owner are allowed.

`label` is optional display text. `account_type`, `owner`, `balance`, and
`basis` are required.

## Contributions in a plan

`Portfolio.contributions` is a list of contribution rows, defaulting to an
empty list. Each row is one annual amount in today's dollars:

- `label` — optional display text;
- `annual_amount` — non-negative `Decimal` in today's dollars;
- `destination_type` — one of the nine account types;
- `owner` — `person1`, `person2`, or `joint`;
- `funding` — `payroll` or `savings` (default `savings`).

Rows have no IDs and are addressed by list position. There is no job ID or
per-job association; payroll rows aggregate by owner.

### Funding and destination rules

- Payroll rows require a person owner and an employer destination —
  `traditional_401k`, `traditional_403b`, `traditional_457b`, `roth_401k`,
  `roth_403b`, or `roth_457b`. IRA and taxable destinations are rejected.
- Savings rows must use `traditional_ira`, `roth_ira`, or `taxable`; employer
  destinations are rejected. `traditional_ira` and `roth_ira` require a person
  owner, and only `taxable` may be jointly owned.
- Every row's `(destination_type, owner)` must match at least one account in
  `Portfolio.accounts`, including rows whose `annual_amount` is zero. Multiple
  accounts of the same type and owner are allowed. Destination is by account
  type and owner, never by account instance.
- The model does not cap payroll rows by job income or timing. A payroll row may
  exceed a job's income; monthly clamping is a simulation concern.
- Like accounts, a contribution does not check its owner against the household;
  `person2` and `joint` are accepted even when the plan has no `person2`.

Not modelled: contribution limits, employer match, vesting, fees, per-account
destinations, per-job association, stable IDs, non-deductible basis, and
account-to-account transfers.

## Contribution cashflow and source of truth

`Portfolio.contributions` drives domain cashflow, payroll income, taxes, and
simulation inflows. `Job.annual_tax_deferred` is a deprecated stored-plan field
that is migrated and zeroed on load; the engine never reads it.

### Payroll rows

- A payroll row's monthly request is `annual_amount / owner_earning_annual_income
  × owner_gross`, rounded to cents. The denominator is the sum of
  `annual_income` for the owner's jobs with positive projected gross that month:
  ended jobs, future jobs before their start, and full-sabbatical months are
  excluded; a partial-sabbatical month stays in at full `annual_income`.
  Raises grow owner gross, so contributions grow with pay; jobs that are not
  earning do not dilute or inflate the request.
- Payroll rows are processed in plan list order per owner. Each actual
  contribution is `min(request, remaining owner gross)`; later rows receive less
  (or zero) when the owner's total payroll requests exceed gross. There is no
  pro-rata clamp. Requested and actual series are both reported.
- Every payroll row keeps one `ContributionSeries` in plan order, including
  rows for an absent `person2` or an owner with no jobs; those rows have zero
  requested and actual series.
- Payroll rows whose destination treatment is `traditional` are pre-tax: they
  reduce taxable ordinary income, but FICA and Medicare remain on full job gross.
  Payroll Roth rows are after-tax: they do not reduce taxable income but still
  reduce spendable cash. Both reduce `net_cashflow`.
- The payroll clamp caps at gross job income, not take-home pay. Because
  FICA/Medicare remains on full gross, actual contributions at or near gross can
  leave monthly `net_cashflow` negative; the engine then draws from the
  portfolio.

### Savings rows and surplus

- Savings rows request `annual_amount / 12` every horizon month, including
  retirement months; there is no accumulation cutoff. Rows are funded only when
  monthly surplus exists and are clamped to it.
- Monthly surplus is `total gross income + taxes − actual payroll contributions`.
  Savings rows are funded from that pre-spending surplus:
  1. Savings-funded traditional IRA rows are funded first, in plan list order,
     each clamped to `max(0, surplus)`. A funded traditional row is deductible
     and reduces taxes; its tax saving is added to surplus for **later rows
     only**. A row never uses its own tax benefit to fund itself. Only the
     actually funded amount is deducted.
  2. Savings-funded Roth IRA and taxable rows are then funded in plan list
     order, each clamped to the remaining surplus, with no tax change.
- A negative surplus funds no savings row and leaves `net_cashflow` negative.
  Leftover surplus not requested by any savings row remains in spendable
  `net_cashflow`; there is no synthetic taxable contribution row or excess
  series. In the expected run, leftover spendable cash after spending is
  deposited into taxable accounts and increases their basis; contributions are
  routed by destination. The Monte Carlo loop still uses one aggregate balance.
- `net_cashflow = total gross + taxes − total actual contributions` and obeys
  `net_cashflow + total_contributions = total_gross + taxes`. Actual
  contributions cover both payroll and savings rows.

### Spending plan and portfolio-funded contributions

Contribution rows allocate the pre-spending post-tax/payroll surplus; they do
not choose or reduce the TPAW spending plan. The engine includes contributions
in total wealth and adds them to account buckets before withdrawals, so
spending targets stay at the original plan's targets. If planned contributions
plus spending exceed current income, the shortfall is naturally funded by
portfolio withdrawals (the full planned contribution still happens). There is
no post-spending cap on contribution rows; portfolio-funded contributions are
allowed, and conversion schedules are not modelled.

In the expected run, each contribution row's actual amount is allocated to
accounts matching its `(destination_type, owner)` pro rata by current balance;
if all matching balances are zero, it splits equally. Expected-run spending
targets are paid from spendable income first; any remaining shortfall is
withdrawn pro rata across all account balances, which is also pro-rata within
each type/owner group, and is clamped so balances never go negative. Positive
income left after spending is deposited into taxable accounts pro rata by
balance (equally when all taxable balances are zero), increasing their basis.
Account balances grow by the plan's stock/bond allocation and returns; basis is
unchanged by returns. Tax-aware withdrawal ordering is not applied. The
Monte Carlo loop remains one aggregate balance.

### Legacy tax-deferred migration

`Job.annual_tax_deferred` remains as a deprecated model field on `Job` so old
stored JSON still parses and its `deferred <= annual_income` validator remains,
but the jobs editor no longer exposes it and the engine never reads it.

A pure helper, `migrate_legacy_deferrals(plan)`, maps the legacy field to
contribution rows without applying or zeroing:

- Each job with a positive `annual_tax_deferred` becomes one payroll row:
  `label` is the job's label (`None` when unnamed), `annual_amount` is the
  deferral, the owner is the job's person, and the destination is
  `traditional_401k`. Zero deferrals produce no row.
- New rows append after any existing contributions, in household order and then
  job order.
- If the owner already has a `traditional_401k` account, the rows use it.
  Otherwise the helper appends one unlabeled, zero-balance, zero-basis
  `traditional_401k` account for that owner. An owner with no migrated rows gets
  no new account.
- The helper never changes `annual_tax_deferred`, existing accounts, or
  existing contributions. It returns a new validated plan when it adds rows or
  accounts, and the input unchanged when there is nothing to migrate.

`PlanRepository.load_plan` applies the helper inside its validation `try` block
and then zeros every job's `annual_tax_deferred` on the returned plan. Loading
is read-only: the stored root JSON is unchanged until a normal save, and a
reload of an untouched legacy row repeats the same deterministic migration
without duplicating rows. Saving a loaded plan persists the migrated rows,
synthesized accounts, and zeroed legacy fields; later loads add nothing. A
migration or validation `ValidationError` returns `UnloadablePlan` exactly like
other invalid stored rows. The jobs editor hides `annual_tax_deferred` and
leaves existing contribution rows untouched when jobs are patched.

Legacy multi-job caveat: because migrated rows carry no job ID and aggregate by
owner, an old plan with multiple jobs having different schedules or raise paths
can differ from the old per-job formula. Single-job legacy plans preserve the
old economics exactly.

### Legacy balance and engine source

`Portfolio.current_savings_balance` is required and remains readable for older
plans and the portfolio editor. On repository load, when the repository creates
a plan, and in preprocessing, accounts are normalized:

- **Legacy balance synthesis.** When no account has a positive balance and
  `current_savings_balance > 0`, the legacy balance becomes a `taxable` joint
  account with basis 0 (conservative; all withdrawals are treated as taxable
  gains until basis is entered). If an existing zero-balance, zero-basis
  `taxable` joint account is present, its balance is set to the legacy balance
  and its label is left as-is instead of appending another account; otherwise
  one unlabeled `taxable` joint account is appended. Other zero-balance
  accounts are preserved. If any account has a positive balance, accounts are
  the source and the legacy field is ignored. The legacy field is unchanged.
  If all account balances are later zeroed while the legacy field remains
  positive, a reload restores the legacy balance in an existing zero-balance,
  zero-basis taxable joint account (or appends one if none), without adding
  duplicate accounts.
- **Guaranteed taxable account.** When no `taxable` account exists, append one
  zero-balance, zero-basis `taxable` joint account so after-tax surplus has a
  destination. This is separate from legacy-balance synthesis and does not by
  itself trigger the legacy banner.

Both normalizations are idempotent. Loading is read-only; saving a loaded plan
persists normalized accounts, and later loads do not duplicate accounts or
double-count balances. The expected run uses normalized accounts as its bucket
source, including per-account type, owner, balance, and basis; its aggregate
starting balance is the sum of account balances. The Monte Carlo loop still
uses that aggregate as one balance. The portfolio editor currently edits only
`current_savings_balance`; once a saved plan has positive accounts, accounts are
the source and later legacy-field edits do not override them.

### Limitations

- Contribution limits, employer match, vesting, fees, per-job association,
  non-deductible traditional basis, account transfers, and a contribution
  optimizer are not modelled.
- The earned-income deductibility test is not enforced; traditional IRA rows are
  always deductible when funded.
- Legacy multi-job plans can differ from old per-job deferral economics as noted
  above; inactive jobs are excluded from the monthly earning-job denominator but
  no per-job association is recreated.
- Savings rows continue to request their flat monthly amount through retirement
  when surplus is available; there is no retirement/accumulation cutoff.
- Payroll gross clamping plus full-gross FICA/Medicare can make `net_cashflow`
  negative at high deferral; portfolio drawdown covers it.
