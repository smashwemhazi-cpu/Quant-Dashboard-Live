# DONNA's brokerage sections (archived)

These sections of DONNA.md described the brokerage agents that now live in `archive/brokerage/agents/`. They are kept
word for word so the work can be restored; none of it runs on the fund. See `archive/brokerage/README.md`.

## Step 3: growth co-pilot

Every Monday (`DONNA_GROWTH_WEEKDAY`, at `JARVIS_GROWTH_UTC_HOUR`) and whenever you type `!growth`, DONNA writes a growth review from the Syntellicore exports you already upload: a headline, up to three wins and three worries, each tied to a number, and **one experiment** for next week.

An experiment is a concrete action (for example "round-robin new leads to sales every hour"), with a target on a number DONNA measures herself from the next exports:
- new leads in the last 7 days
- conversion (leads that funded, %)
- stale leads (untouched for 3+ days)
- leads with no owner
- funded accounts

`!exp start 3` records today's value as the baseline. When the end date passes, the next review marks the experiment **won** or **lost** against its target. `!exp` lists them all, and `!exp stop 3` drops one. Proposals stay within what a regulated broker may do: no bonuses or trading incentives, no pressure selling, no profit claims.

Only counts and source or IB names are sent to Claude, never client names, account numbers or customer ids. With no leads export uploaded, the review says NO DATA and doesn't call Claude.

## Reports by email (no more uploading)

Schedule the cTrader and Syntellicore reports to be emailed to simba@vertex1brokers.com. Every 30 minutes DONNA looks for new spreadsheet attachments (.csv, .xlsx, .xls) from the last 3 days.
- Files she recognises by their columns (end-of-day, account activity, price streams, KPIs, documents, leads, statements) are loaded. The compliance checks then run straight away, and you get a "Picked up from your email" message.
- Every other spreadsheet is deleted from the server at once, so a client's file never stays there.
- To accept reports only from certain senders, run `vertex1-connect email` and answer the "report senders" question (for example `ctrader.com,syntellicore.com`).
- `!feeds` (or ask the console "how fresh is my data?") lists every report and connection with a green, red or white dot. It says how old each one is, what goes stale without it, and the three steps to put it on autopilot. The weekly page shows the same in one line.

## cTrader's daily EOD report by email

cTrader already emails you the "Accounts EOD report" every evening, from trade@alerts.ctrader.com, with `EOD_Report_USD.html.zip` attached. DONNA reads it by herself: balance, equity, margin and floating P&L per account (account numbers only, no names). It feeds the client-risk and margin KRIs, the KPIs and `!feeds`. It needs the Google bridge version 6 or newer. Paste the new `deploy/google-bridge.gs` at script.google.com, save, then Deploy > Manage deployments > pencil > Version: New version > Deploy. The link and key stay the same. cTrader's sender is always accepted, even when you have set your own report senders. You can also drop the zip into Discord as an upload.

## Complaints register

Every client complaint gets a number, deadlines and an evidence trail: received, acknowledged, decided and why, and the root cause. That is what an ombud or regulator asks for.

**Getting complaints in:**
- Log one yourself with `!complaint add CU142 | withdrawal | what the client says`. Use the account or customer number only, never the name; leave it blank if you don't know it.
- Emails that read like complaints ("complaint", "ombud", "refund", "still not received", "legal action"…) are logged automatically as **new – from email**. Confirm with `!complaint 3 ack`, or `!complaint 3 notcomplaint <why>`; the reason is kept.

**Working a complaint:**
- `!complaint 3 ack <note>`, then `!complaint 3 investigate <note>`.
- `!complaint 3 resolve upheld | <root cause> | <what was done> | <redress>`. Use `partly` or `rejected` instead of `upheld` as needed. An outcome and a root cause are required.
- `!complaint 3 close`. Use `!complaint 3 escalate <note>` if the client goes to the ombud.

**Deadlines:** acknowledge within 2 days and give the final answer within 42 days (six weeks). Change them to match your complaints policy with `JARVIS_COMPLAINT_ACK_DAYS` and `JARVIS_COMPLAINT_RESOLVE_DAYS`.
- Overdue items go to the top of the morning list and appear as risk indicators.
- You get a reminder on the day an acknowledgement is due, and in the last week before an answer is due.

**Management information:** `!complaint mi 90` shows volumes by category, the upheld rate, average days to answer, top root causes and redress paid. The daily compliance report has a complaints section.

## STR evidence pack (suspicious transaction reports)

`!str 12` turns compliance case 12 into everything you need to decide on, and file, a suspicious transaction report. In Discord it comes as text plus a PDF for the file; in the Console, open `localhost:8765/console/str/12.pdf`. It contains:
- the case and why it may be suspicious, in plain words;
- the account's deposits, withdrawals, deals and volume from the reports on file, and its balances;
- KYC documents on file, plus other cases and complaints on the same account;
- the **reporting deadline**: 15 business days after the suspicion was formed, the FIC Act regulation 24(3) period. Change it with `JARVIS_STR_DEADLINE_DAYS` if your FIU's rule differs;
- the goAML checklist of what the report needs (identity details come from the CRM, never from DONNA);
- the tipping-off warning.

**Record the decision either way.** "Why we did not report" is evidence too.
- `!str 12 filed <FIC reference>` marks the case escalated.
- `!str 12 nofile <why it is not reportable>`.

Both are kept with the case history. The pack is built from DONNA's own records, so it works without Claude credit.

## IB control

Schedule your CRM's **IB / partner commission report** to your email, or upload it. DONNA recognises it by its columns: an IB or partner id, the client account, and the commission or rebate paid, plus lots when present. She joins it to the cTrader account-activity report.

`!ib` shows, per IB:
- clients and funded clients;
- deposits and withdrawals;
- lots and rebates paid;
- what the broker earned from those clients (an estimate: commission + swaps + client losses);
- rebates as a % of those earnings.

Each of these becomes a compliance case (category IB) automatically:

| Flag | What it means |
|---|---|
| Paid more than earned | Rebates exceed what the IB's clients brought in |
| Rate mismatch | Paid ≠ agreed rate × lots. Set the agreed rate with `!ib rate IB123 6.5` |
| Rebate farming | A client trades heavily (100+ deals) for almost no profit or loss while the IB earns the rebate |
| Self-referral | The IB trades as a client under its own code |
| In and out, no trading | Several of the IB's clients deposit and withdraw without trading |
| Identical deposits | Several clients made exactly the same deposit (possible multi-accounting) |

`!ib IB123` shows one IB with the accounts behind each flag. The thresholds are settings (`JARVIS_IB_FARM_MIN_DEALS`, `JARVIS_IB_RATE_TOLERANCE_PCT`, `JARVIS_IB_SAME_DEPOSIT_MIN`, `JARVIS_IB_IN_OUT_MIN`). The revenue figure is an estimate, so check it with the dealing desk before acting on one IB.

## Partner Radar (finding IBs)

Every Monday DONNA searches YouTube for trading educators, academies and communities in the countries you have cleared for marketing. She scores each one and posts a shortlist to your private channel. She **never contacts anyone**.

**Set up, once:**
1. **Clear your countries:** `!radar countries ZA,MU,KE`. List only countries where Vertex 1 may market; the radar searches nothing else. Codes: ZA, MU, KE, NG, GH, AE, SA, QA, KW, BH, OM, BW, ZM, NA, ZW.
2. **Get a free YouTube key:**
   - At **console.cloud.google.com**, create a project called "DONNA radar".
   - Under **APIs & Services → Library**, search **YouTube Data API v3** and click **Enable**.
   - Under **Credentials → Create credentials → API key**, copy the key. Restricting it to "YouTube Data API v3" is recommended.
3. On the server, run `vertex1-connect radar` and paste the key. It should say `RADAR OK`.

**Using it:**
- `!radar run` searches now; `!radar` shows the shortlist.
- Each prospect shows a fit score: audience, views per video, posting in the last 60 days, and trading-education focus.
- Channels that promise returns, offer to trade for clients, sell signals or pass prop challenges are kept **off** the shortlist. `!radar flagged` shows them.
- Work the list with `!radar 12 approve`, `!radar 12 reject <why>`, `!radar 12 contacted`, `!radar 12 partner`.
- `!radar draft 12` writes a first message with the risk warning. Check it with `!review`, then send it yourself.

## Regional campaigns

`!campaign kenya ib` builds a complete, ready-to-review campaign for a country you have cleared (`!radar countries`). Each campaign is built from templates, so it works without Claude credit, and nothing is ever posted or sent.

The three types:
- **ib** (partner recruitment): who to approach, the first message, the follow-up, a partner one-pager and a two-week plan.
- **clients:** three posts, landing-page copy, an email to new leads and a two-week plan.
- **retention:** a win-back email, a WhatsApp follow-up for opted-in clients, a post and a plan.

**What every piece includes:**
- The angle that works in that market: mobile money in Kenya, Ghana and Nigeria; swap-free accounts and Arabic support in the GCC; rand funding and fast EFT withdrawals in South Africa.
- The firm disclosure and the CFD risk warning. Set `DONNA_FIRM_DISCLOSURE` to include your licence number, e.g. "Vertex 1 Brokers, FSP 12345".
- A red-flag check for wording like guarantees, risk-free or signals.

**Tracking:**
- Each campaign gets a tracking tag such as `ke-ib-2026w44`, built into its links.
- `!campaign 3` counts the leads and funded clients whose CRM lead source contains the tag.
- `!campaigns` lists them all; `!campaign 3 live|done|stopped` sets the status.
- Run each piece through `!review` before you publish it yourself.

## Marketing attribution

`!attribution` shows where your funded clients come from, for leads created in the last 90 days (`!attribution 30` for 30 days). For each source it gives:
- leads, funded clients and conversion %;
- net deposits;
- estimated revenue: commission + swaps + client losses, for comparing channels, not for the accounts;
- cost per funded client and ROI.

Sources are grouped: your `!campaign` tags (ke-clients-2026w44), IBs and partners, and the CRM's own sources such as facebook and google. `!attribution country` shows the same figures by country. When an IB report is on file, an IB section shows each IB's funded clients, deposits, revenue, rebates and the net.

**For the value columns**, the Syntellicore leads export needs the client's **trading account** column alongside the customer number. Without it you still get leads, funded clients and conversion.

**For cost:**
- Record what you spend with `!spend facebook 1200 Oct ads` or `!spend ke-clients-2026w44 250`. The source name must match the CRM source, or the campaign tag.
- `!spend` on its own lists what has been recorded.

## Sanctions and PEP screening

**Lists.** Every night DONNA downloads the official lists:
- the **UN Security Council Consolidated List**, which the FIC's targeted financial sanctions follow;
- the **US OFAC SDN** list, with its aliases.

Add others, such as the UK or EU consolidated lists or a licensed PEP list, as a CSV (columns: name, dob, list, ref) with `JARVIS_SANCTIONS_EXTRA_CSV`. If a download fails she keeps yesterday's copy. If none have ever loaded, `!status` says that screening is not running.

**Clients.** Schedule the Syntellicore **customer list** to your email daily, with customer number, first and last name, date of birth and the PEP field. The KYC documents export is screened too. Each client is compared against the lists:
- **Strong match:** the name matches at 92% or more and the date of birth agrees, or the list gives none.
- **Possible match:** the name matches at 85% or more (`JARVIS_SCREEN_THRESHOLD`).
- A near-identical name with a different birth year is dropped. An identical name with a different birth year is still reported as possible.
- **PEP:** the CRM marks the client as a PEP, which calls for enhanced due diligence.

Each one opens a compliance case and turns the "Open sanctions / PEP matches" indicator red. Clear a false positive with the reason, for example `!close 12 false positive - different date of birth and nationality`; the decision stays on file.

**Names are never stored.** They are compared in memory and discarded. DONNA keeps only the customer number, the list entry and the score, so screening repeats with each daily customer export.

**Commands:**
- `!screening` shows the lists loaded, the last screening and the open matches.
- `!screen <full name> [YYYY-MM-DD]` checks one person before onboarding. The name you type stays in Discord's history, so use the Console for this if you prefer.

**PEP lists:** there is no free official PEP list. OpenSanctions has one, but its free licence is non-commercial, so a broker needs their paid licence or another vendor.
