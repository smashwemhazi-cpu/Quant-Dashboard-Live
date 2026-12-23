# Archived: the brokerage work

This folder holds the work this repository once did for a broker's client book. The fund doesn't need it, so it no
longer runs. Every agent was moved here with `git mv`, so its full history is still in git.

## What is here

| Path | What it was |
|---|---|
| `agents/compliance.py`, `screening.py`, `complaints.py`, `str_pack.py` | Client compliance: AML/KYC rules on back-office exports, the case register and KRIs, sanctions and PEP screening, the complaints register, suspicious-transaction evidence packs. |
| `agents/ib.py`, `pack.py`, `backoffice.py` | IB commission checks, the Monday management pack, reading the broker's back-office reports. |
| `agents/growth.py`, `copilot.py`, `leadfinder.py`, `leadchase.py`, `radar.py`, `campaigns.py`, `contentcal.py`, `attribution.py`, `clients.py`, `pipeline.py`, `channel.py` | Growth: lead finding and follow-ups, partner radar, country campaigns, the content calendar and Telegram channel, attribution, client retention, the deal pipeline. |
| `agents/dealing.py` | A broker's dealing desk: LP slippage, trader toxicity, the A/B book. |
| `lead_monitor.py`, `vertex1-leads.service` | The Telegram user session that searched public groups for leads, and its systemd unit. |
| `tests/` | Their whole test files. The brokerage tests that were cut out of the live test files, and the DONNA manual sections for these agents, are not kept here: commit 1a7cc00 has them (`archive/brokerage/tests/*_brokerage.py`, `archive/brokerage/DONNA-brokerage.md`). |

`pytest.ini` keeps this folder out of the test run, and DONNA only loads agents from `jarvis/agents/`, so none of
this is imported or scheduled.

## What the fund kept

- `jarvis/agents/uploads.py`: reading a cTrader statement or a cBot log you send DONNA (it came from `backoffice.py`).
- `jarvis/agents/owndata.py`: fill quality on the fund's own trades, and an alert when a stop fills past its level.
- Trade and stop risk: `jarvis/agents/guard.py`, the `ctrader_positions` job and the cBots' own hard stops.

## On the server

The update replaces a running `vertex1-leads` service with an idle unit, so the updater's restart check still
passes. To remove it for good, run once:

    sudo systemctl disable --now vertex1-leads

## Restoring a piece

Move the files back (`git mv archive/brokerage/agents/<name>.py jarvis/agents/`), move their tests back to
`tests/`, put the job back in `jarvis/scheduler.py` and give it a duty in `jarvis/agents/hq.py`. The code that
called these agents from the live system was removed in the same commit; `git show` on that commit shows each
call site.
