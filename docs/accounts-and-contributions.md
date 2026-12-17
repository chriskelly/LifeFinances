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

The simulation does not apply these access rules; it treats the portfolio as
one balance. The table is the reference for the drawdown rules.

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

`basis` may exceed `balance` for taxable and Roth accounts after market
losses; the model does not clamp it.

An underwater taxable account realizes no loss: a withdrawal is a return of
basis with no tax benefit, and loss harvesting is not modelled.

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

Rows have no IDs and are addressed by list position. Payroll rows are processed
before savings rows. Among savings rows, traditional IRA rows are funded first
from the surplus, then Roth and taxable rows; each group follows list order.
There is no job ID or per-job association; payroll rows aggregate by owner.

### Funding and destination rules

- Payroll rows require a person owner and an employer destination —
  `traditional_401k`, `traditional_403b`, `traditional_457b`, `roth_401k`,
  `roth_403b`, or `roth_457b`. IRA and taxable destinations are rejected.
- Savings rows must use `traditional_ira`, `roth_ira`, or `taxable`; employer
  destinations are rejected. `traditional_ira` and `roth_ira` require a person
  owner, and only `taxable` may be jointly owned.
- A savings-funded traditional row is a deductible IRA contribution funded
  first from the surplus, clamped; the tax benefit raises the surplus available
  to later rows. Savings-funded Roth and taxable rows are after-tax, funded from
  the remaining surplus after the traditional rows, in list order, clamped, with
  excess going to taxable.
- Every row's `(destination_type, owner)` must match at least one account in
  `Portfolio.accounts`, including rows whose `annual_amount` is zero. Multiple
  accounts of the same type and owner are allowed; the engine allocates pro rata
  across them. Destination is by account type and owner, never by account
  instance.
- The model does not cap payroll rows by job income or timing. A payroll row may
  exceed a job's income; clamping to actual monthly pay is a simulation concern.
- Like accounts, a contribution does not check its owner against the household;
  `person2` and `joint` are accepted even when the plan has no `person2`.

Not modelled: contribution limits, employer match, vesting, fees, per-account
destinations, per-job association, stable IDs, non-deductible basis, and
account-to-account transfers.

## Legacy tax-deferred migration

`Job.annual_tax_deferred` remains the simulation source for tax-deferred job
income; `Portfolio.contributions` is stored but not read by the simulation or
editors.

A pure helper, `migrate_legacy_deferrals(plan)`, maps the legacy field to
contribution rows without applying the result:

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
- Applying the migration requires zeroing `Job.annual_tax_deferred` in the same
  step. Once the legacy fields are zero, re-running the helper adds nothing, so
  reloading does not duplicate rows. The helper itself does not zero or
  deduplicate.

## Legacy balance and current source of truth

`Portfolio.current_savings_balance` is required. The simulation reads it as the
portfolio's starting balance, and the portfolio editor reads and writes it.

`Portfolio.accounts` and `Portfolio.contributions` are stored in the plan but
are not read by the simulation or the editors. `current_savings_balance` is
therefore the only source for every result and every edit, whether `accounts`
is empty or populated.
