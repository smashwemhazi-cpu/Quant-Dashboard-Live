# What the AI reviewer checks on every pull request

The workflow `.github/workflows/claude-review.yml` gives this file to Claude on every PR. Edit it to change what
the review looks for. Changes take effect on the next PR push.

Review only the lines this PR changes, plus the code those lines call or are called by. Read the surrounding
file before you flag anything. Report a problem only when you can point at the line and name a concrete input,
state or sequence that goes wrong. Do not report style, naming or formatting.

## 1. Security
- Secrets: API keys, tokens, passwords, webhook URLs or chat IDs written into code, config, tests or docs.
  Kraken keys must never need the Withdraw Funds permission.
- Injection: SQL built with f-strings or `+`, `subprocess` with `shell=True` or unchecked input, `eval`/`exec`,
  `pickle` or `yaml.load` on data from outside, path traversal from user or file input.
- Web and bots: FastAPI/Streamlit endpoints without auth that read or change data, Discord/Telegram commands
  that anyone (not only the owner) can run, webhooks that skip their secret check.
- GitHub Actions: `${{ github.event.* }}` text used inside `run:` (script injection), `pull_request_target` that
  checks out PR code, permissions wider than the job needs.
- Logging or alert messages that print secrets or full account data.

## 2. Performance
- Work inside the JARVIS scheduler loop (`jarvis/scheduler.py`) that can block for minutes: network calls
  without a timeout, unbounded retries, `time.sleep` in a job.
- pandas: row loops (`iterrows`, `apply` with Python code) on long price histories where a vector operation works;
  re-downloading or re-reading the same data inside a loop.
- Database: a query per row (N+1), missing `LIMIT` on tables that only grow, connections not closed.
- cBots (C#): heavy work in `OnTick` that only needs to run once per bar, `History`/`Positions` scans per tick,
  `GetBars` called on every tick.

## 3. Logic errors (this is a trading codebase: weigh these most)
- Look-ahead bias in research/backtests: using a bar's close, high or low before that bar has closed; `shift`
  in the wrong direction; signals and fills on the same bar when the rule says next bar.
- Risk management: an entry without a hard stop; position size not from equity x risk % / stop distance;
  volume not rounded to the symbol's step or below its minimum; a trailing stop that can move away from price;
  slippage or spread guard missing or bypassed; a drawdown/kill switch that can be reset by a restart.
- Units: pips vs points vs price, lots vs units, EUR vs USD, percent vs fraction, minutes vs seconds.
- Time: naive vs UTC datetimes, DST changes, weekend and holiday gaps, a market's session in the wrong time zone,
  bars indexed by open time vs close time.
- Order handling: a failed or partly filled order treated as filled; retries that can double an order;
  exceptions swallowed so a failure looks like success; state saved before the action it records succeeded.
- Off-by-one, wrong comparison (`<` vs `<=`), sign errors on short trades, division by zero on flat prices.
- Tests that pass without testing the change (asserting on mocks only, or skipped).

## 4. Output
Post at most 10 inline comments, most serious first. Each one: what goes wrong, the concrete case, and the fix.
Then write the summary file exactly as the workflow prompt describes. Its first line must be one of:

- `VERDICT: BLOCK` for a security hole, a missing stop or sizing error that can lose real money, or look-ahead
  bias in a result someone will trade on. The check turns red.
- `VERDICT: COMMENT` for anything else worth fixing.
- `VERDICT: PASS` when you found nothing that meets the bar above. Say so plainly; do not invent findings.
