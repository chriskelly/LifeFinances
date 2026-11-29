# Accounts and contributions

Scope: the portfolio account model — account types, treatment, ownership,
basis, access rules, and the legacy single balance.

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

## Legacy balance and current source of truth

`Portfolio.current_savings_balance` is required. The simulation reads it as the
portfolio's starting balance, and the portfolio editor reads and writes it.

`Portfolio.accounts` is stored in the plan but is not read by the simulation
or the editor. `current_savings_balance` is therefore the only source for
every result and every edit, whether `accounts` is empty or populated.
