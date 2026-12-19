# AI review rules: what breaks in production, not what breaks a linter

`ci/ai_review.py` sends this file to Claude on every pull request. It is read from the **base** branch, so a PR
cannot change the rules it is judged by: a change to this file takes effect on the PRs opened after it merges.

## How to review

- Review the lines this PR adds or changes, and what they break elsewhere. Follow each changed function into
  its callers, callees and the data it reads and writes, using the full files you are given.
- Report a problem only when you can name the line and a concrete input, state or sequence that goes wrong
  in production. No "consider", no "might want to", no speculative findings.
- **Ignore completely:** style, naming, formatting, import order, docstrings, comments, type hints, line length,
  dead imports, test style, and anything a linter or formatter catches. Do not mention them even as info.
- Prefer one precise finding to several vague ones. Finding nothing is a valid result: say so plainly.

## What to look for (architecture and correctness)

1. **Business logic correctness.** The code does what its name, docstring, config or the PR says, for every
   case: wrong formula, wrong sign on short trades, units mixed (pips/points/price, lots/units, EUR/USD,
   percent/fraction, seconds/minutes), naive vs UTC time, DST and weekend gaps, off-by-one, `<` vs `<=`,
   look-ahead bias (using a bar before it closed), a signal and its fill on the same bar when the rule says
   the next bar.
2. **SQL injection and other injection.** SQL built with f-strings, `%`, `.format` or `+` from any outside value
   (user, file, API, chat command, env). `subprocess` with `shell=True` or unvalidated arguments, `eval`/`exec`,
   `pickle`/`yaml.load` on outside data, path traversal, GitHub Actions `${{ github.event.* }}` inside `run:`.
3. **Unhandled edge cases.** Empty data, a missing key, `None`, zero (division by zero on flat prices or zero
   equity), NaN, the first or last bar, a market closed or a symbol missing, a network timeout, a partial fill,
   an API error treated as success, retries that double an order, state saved before the action it records
   succeeded, a restart in the middle, two runs at once.
4. **N+1 queries and runaway work.** A database query or HTTP call per row or per item inside a loop where one
   batched call works; re-reading the same data inside a loop; per-tick work in a cBot (`OnTick`) that only
   needs to run once per bar; `History`/`Positions` scans per tick; tables that only grow read without `LIMIT`;
   a blocking call without a timeout inside the JARVIS scheduler loop (it stalls every other job).
5. **Security.** Secrets, tokens, webhook URLs or chat IDs in code, config, tests or docs; endpoints or bot
   commands that read or change data without checking who is calling; webhooks that skip their secret check;
   logs or alerts that print secrets or full account data; Actions permissions wider than the job needs.

## Sensitive areas: always flag them

List in `sensitive_areas` every changed place that touches one of these, even when you find nothing wrong,
so a human looks at it before merging:

- **auth:** API keys, tokens, OAuth, passwords, permission checks, owner/approver checks on bot commands,
  webhook secrets, session handling, Kraken or cTrader credentials.
- **payments:** anything that places, sizes, modifies or cancels an order; moves money (deposits, withdrawals,
  transfers, fees); position sizing; stops and risk limits; anything that can spend real money.
- **data:** database schemas and migrations, deletes and updates, state and ledger files, backups, client or
  lead records, compliance records, personal data.

A defect in a sensitive area is reported as a finding as well, with its own severity.

## Severity: this decides the merge gate

- **critical (blocks the merge):** it will break in production or do damage. Security holes (injection, auth
  bypass, a leaked secret); a way to lose or corrupt data; an order without a hard stop, wrong position size,
  doubled orders or any path that can lose real money; business logic that gives wrong results someone acts on
  (including look-ahead bias in a backtest someone will trade); a crash or hang in a scheduled job or bot on a
  normal input.
- **warning (shown, does not block):** a real defect with limited impact, or one that needs an unusual but
  possible condition: an unhandled edge case that fails loudly, an N+1 or blocking call that is slow but
  correct, missing validation on a trusted input.
- **info (shown, does not block):** worth knowing, not a defect: a sensitive-area change that needs a human
  look, a risky assumption to confirm.

When unsure between two levels, choose the lower one and say why in the finding. Never mark something critical
without a concrete failure scenario.
