# D.O.N.N.A: the plan

DONNA is the voice and personality on top of JARVIS, and the fund's management system. JARVIS is the engine: the agents that read the markets, the fund's desks and bots, email, calendar and your own trading. DONNA is who you talk to. She remembers you, helps you think, keeps your day in order and tells you what matters.

Nothing is rewritten. Every new piece is one more agent file in `jarvis/agents/`, so it is picked up by the chat, the Discord bot and the scheduler automatically.

## DONNA's mandate: what she does to make your life better

**Her purpose:** Run the fund with SH: the desks report every day, the bots trade only within the rules, nothing important slips, and every decision about the fund is made with the facts in front of SH.

She has six duties. Each one is carried out by agents she coordinates, and each has a test you can check yourself.

| Duty | What she does | Commands | How you can tell |
|---|---|---|---|
| **Be your PA** | Knows where everything is and coordinates it: sorts every email (read or not), keeps your task list true and your diary, books meetings for your Approve, reminds you before meetings, opens and closes each day with one message, and analyses your week every Friday. | !desk !today !tasks !task !add !done !draft !waiting !diary !meet !workflow !analysis !weekly !alerts !policy !feeds | !desk: the eight PA outcomes are green (every email sorted within 30 minutes, no reply owed over 2 working days, overdue tasks 3 or fewer, focus time booked, nothing waiting for your OK over a day). |
| **Run the analyst desk** | Each weekday morning sends the analyst desk's scan: which futures, metals, energy, grains, indices, currencies and crypto markets are coiled or breaking out, with the breakout levels, a 2-ATR stop and how to trade each one at the fund's size. Writes the morning dispatch and the daily wrap, and watches big moves. | !mi; on the server: python -m desks analyst scan|check, python -m desks stocks scan, python -m desks patterns price | The scan arrives each weekday by 08:00 Mauritius time (04:00 UTC); a failed download is reported, never sent as an empty list. |
| **Keep the trading desk within the rules** | Reads the fund's cTrader accounts (read-only), watches open risk, stops, loss limits and bot failures, runs krakenbot's daily paper run, sends the Sunday news line and the monthly fund review against each bot's pass marks, and checks SH's own trades against the PAD policy. | !risk !journal !pad !edge !discipline | A position without a stop or a hit daily-loss limit is flagged within 15 minutes. |
| **Think with you** | Talks ideas through with you, sorts a messy head into a plan, stress-tests ideas against the real numbers, remembers your goals and rules, and runs the weekly review. | chat in #donna, !dump !think !idea !ideas !remember !memory !week | Every decision you make in chat becomes a task; every idea lands on the board. |
| **Build the institution with you** | Runs the firm's operating system with you: proposes house rules (SOPs) one at a time from your own data, checks the ones you adopt every day, tracks your habits and the growth & investment plan, keeps the decision log and the register of every system with its owner and KPI, scores the eight pillars of the institution and reviews it all with you weekly, monthly and quarterly. As your first lieutenant she keeps a situation room on seven fronts every 30 minutes, holds each team lead to its standing orders and escalates anything that gets worse. As the CEO desk she gives each team lead one goal a week from its worst KPI, and every morning one page: what came in, what went out (only what you approved) and what needs your yes. | !page !outbox !ceo !sitrep !house !rules !rule !habits !habit !goals !goal !decided !systems !system !house review | !sitrep always answers where we are and what we're up to; a front that gets worse reaches you within 30 minutes; a review every Friday, monthly and quarterly; the institution score rises. |
| **Keep herself honest and running** | Keeps a tamper-evident log of everything she does, checks in every 10 minutes so you are emailed if she goes offline, backs herself up nightly, and tells you plainly what is waiting on you. | !status !audit !agents !hq !selfcare | !status is green, or names exactly what is waiting on you. |

**Archived:** this repository once also carried brokerage work for a client book (client compliance, IB and lead growth, a broker's dealing desk). The fund doesn't need it, so those duties (`hq.ARCHIVED_DUTIES`) are off DONNA's schedule. Their agents stay in the code until they are moved to `archive/`; `DONNA_BROKERAGE=1` turns them back on and `!run <job>` still runs one by hand. The plan: docs/FUND_BLUEPRINT.md.

**What she never does:**
- Never places, changes or closes a trade, and never moves money.
- Never places, sizes or changes the bots' trades: only the trading desk's bots trade, within their rules.
- Never sends email for you: replies go to your Gmail Drafts for you to check and send.
- Never sends a meeting invitation until you tap Approve on that exact invitation; never changes or deletes your calendar events (only her own [HOLD] placeholders).
- Passwords and keys only go into vertex1-connect on the server, never into chat.
- Anything that costs money waits for your yes.

**She coordinates the agents from one place:**
- `!mandate` gives this answer in Discord. Ask her in chat ("what can you do for me?") and she answers from the same mandate.
- `!hq` gives one view across all agents: what needs you first, then each duty in one line.
- `!agents` lists every agent job under its duty: OK, waiting for setup, failing (since when and why) or not run yet, and when it last ran.
- `!run <job>` runs one agent now, for example `!run daily_wrap` or `!run analyst_desk`.

The mandate lives in `jarvis/agents/hq.py`. A test fails if a new agent job isn't given a duty, so this section can't fall out of date.

## The situation room: DONNA as first lieutenant

The House always knows where we are and what we're up to. Every 30 minutes (job `sitroom`) DONNA looks at seven
fronts. Each front has the team lead who answers for it, and one of four states: 🟢 in order, 🟠 slipping, 🔴 act now, or
⚫ no eyes on it yet (that feed isn't connected).

| Front | What she watches | Answers for it |
|---|---|---|
| Money & risk | equity, today's P&L, open risk at stops, any position without a stop, the daily-loss limit | Trading coach |
| Discipline | house rules broken or slipping today | First lieutenant |
| Work | overdue tasks, replies owed, decisions waiting on you | PA lead |
| Compliance | late complaints, overdue cases, regulatory deadlines in the next 2 days | Compliance lead |
| Growth | today's leads, channel posts waiting for your OK, the lead pipeline | Growth lead |
| Systems | DONNA's jobs failing or waiting on setup | Systems lead |
| The House | institution score, goals behind, proposals waiting | First lieutenant |

**Chain of command.** Each team lead has standing orders, for example "sort every email within 30 minutes", "read the
trading account every few minutes while markets are open", "send the daily wrap" and "heartbeat every 10 minutes".
She checks that each order was carried out on time, and she names the lead that didn't carry one out.

**Escalation.** When a front gets worse (green to amber or red, or amber to red) or an order is missed, it reaches you
as a `drift` alert. These alerts respect your alert hours and come at most once a day for each front and state. Recoveries show in the
next sitrep.

`!sitrep` (or `!eyes`) shows the whole picture: the fronts, the orders, what each team did in the last 24 hours and the
changes. `!sitrep orders` lists the standing orders and `!sitrep log` lists every change in 24 hours. The console's
*Situation room* panel keeps the seven fronts on screen, and the morning message opens with them in one line. Saying
"where are we" or "what are we up to" to the console works too. It is read-only: it watches and escalates, and never acts on
trading, clients, money or email.

## The House: DONNA builds the firm's order with you

DONNA doesn't only follow rules any more. She helps you write them, keeps them and reviews them with you, so Vertex 1
runs as an institution and not only on your memory. It works as one loop:
**she proposes → you say yes → she checks it every day → the Friday review → her next proposal.**

| Part | What it is | Commands |
|---|---|---|
| Rulebook | House rules (SOPs) by pillar, each with an owner, a version and a check. A KPI check runs daily; for the others, you confirm in the review. DONNA proposes one rule at a time on the Decide list. She picks the rule your data says you need most (a KPI that is red right now), or one for your weakest pillar. A rule is only in force after your **Adopt it**. A rule you type yourself is in force at once. | `!rules` `!rule N` `!rule add <text>` `!rule N edit <text>` `!rule N retire` `!rule N kept/broken` |
| Habits | Daily or weekly habits with streaks. DONNA ticks the ones she can see herself: a clean trading day, the Decide list answered, a task you closed, an idea captured. You tick the rest from the console's ✓ or with `!habit done N`. | `!habits` `!habit add <name> [daily/weekly] [N]` `!habit done N [yesterday]` `!habit N drop` |
| The plan | Growth & investment goals in five areas: the firm, clients, money (investing), your trading and you. Each has a target, a date and a measure (a KPI, or a number you update), and DONNA tracks whether it is on track or behind by pace. | `!goals` `!goal add money Build a cash reserve target 20000 by end of year` `!goal N at <n>` `!goal N done/drop` |
| Decision log | Each big decision with its reason and a date to check it (90 days by default). On that date it comes back on the Decide list as "Did it work?". Rules adopted, changed or retired are logged by themselves. | `!decided <what> because <why> [review 30d]` `!decided` `!decided N worked/failed/mixed` |
| Systems register | Every system DONNA runs (live state from her mandate) and every firm system that exists or should exist: onboarding, the IB programme, complaints, treasury, own investing, people, continuity and the board. Each has a pillar, an owner, a KPI and a status. | `!systems` `!system add <name> [pillar p]` `!system <key> owner/kpi/status <value>` |

**Institution score.** DONNA scores eight pillars from 0 to 4: governance, compliance, risk, operations, growth, capital,
people and technology. **Exists** means a running system, **Owned** means every one of those systems has an owner and a KPI,
**Ruled** means a house rule is in force, and **Proven** means 7 days with its rules kept and none broken. She always
names the next step for the weakest pillar. `!house` shows it all, and so does the console's *The house* panel.

**Cadence** (job `house`, daily at `DONNA_HOUSE_UTC_HOUR`, default 14 UTC): it records the rule audit and proposes the next
rule or habit when nothing is waiting (at most one every `DONNA_HOUSE_PROPOSE_DAYS`, default 2). It sends the **weekly
review** on `DONNA_HOUSE_WEEKDAY` (default 4 = Friday), the **monthly review** on the 1st, and the **quarterly review** with
the planning questions on 1 Jan/Apr/Jul/Oct. You can run any of them by hand: `!house review week|month|quarter`. In chat,
"help me set rules/habits/goals" goes to the First lieutenant team lead. It can propose rules (never adopt them), log
decisions and add goals you state.

## KPIs: how DONNA scores every agent and your trading

Every agent and every trader has KPIs with a target, scored GREEN, AMBER, RED or NO DATA (the source isn't connected yet, so it is never shown as green). Each KPI is either **grow** (the business gets bigger) or **protect** (it stays safe while it grows). The full list with the starter targets is in the doc "DONNA KPI Scorecard: agents, leads and traders".

- `!kpi` the whole scorecard. `!kpi leads`, `!kpi marketing`, `!kpi growth`, `!kpi compliance`, `!kpi admin`, `!kpi desk`, `!kpi self`, `!kpi trading`, `!kpi book` one department.
- `!kpi targets` every target. `!kpi set leads_qualified_week 20 10` changes one (target 20, amber at 10). `!kpi reset leads_qualified_week` puts it back.
- `!kpi lead 12` runs the lead quality bar on one lead. A lead only counts if it is in a cleared country, has no red flags, has a public link (never a personal LinkedIn profile), was active recently (60 days for IBs, 14 for traders), is about trading, has 1,000+ followers when shown (IBs) and scores 60+ (IBs) or 50+ (traders). `!leads` tags each lead QUALIFIED or says why it doesn't count, and `!leads stats` shows the qualified count per source and the lead KPIs against target.
- `!hq` shows the KPI counts and the worst reds. The Monday management pack has a KPI section.
- **Growth brake:** if red-flag leads were contacted, a sanctions match is open, a complaint or regulatory deadline is late, a lead was messaged without your confirm, or the audit trail breaks, `!kpi` and `!hq` say "growth brake" and name what to fix first.
- Trader KPIs only read the cTrader feed and back-office exports. DONNA never places, changes or closes a trade.

## What she does for you

| You want | DONNA does | Where |
|---|---|---|
| Bounce ideas | Talks with you in a private Discord channel and remembers the conversation. Pushes back when the data says so. | Just type in `#donna` |
| Untangle a busy head | `!dump` anything messy. She returns your top 3, adds the tasks to your list, puts ideas on the board, gives one next step per worry, and parks the rest. | `!dump` |
| Test an idea before spending on it | `!think` gives the best case, the weakest assumptions, the real numbers from the agents, a 7-day test with a pass/fail number, the compliance angle, and a verdict. | `!think <idea>` or `!think #3` |
| Keep ideas from getting lost | An ideas board with statuses: new, exploring, doing, parked, dropped. | `!idea`, `!ideas`, `!doing #3`, `!park #3` |
| Know you | She remembers your goals, preferences and rules. You can see and delete everything she keeps. | `!remember`, `!memory`, `!forget` |
| Start the day focused | The my-day brief now opens with your focus from the last `!dump` and the ideas in play. | Morning, automatic |
| Not miss things | A reminder 15 minutes before each meeting, and one midday nudge if high-priority work due today is still open. Each is sent once, even after a restart. | Automatic |
| Close the day | Evening shutdown: what got done, what's still open, ideas captured today, tomorrow's top 3. | Evening, automatic, or `!shutdown` |
| Step back weekly | Wins, what slipped, one trading habit to keep and one to stop (from the journal), and next week's three outcomes. | `!week` |
| Daily market and business analysis | Already built: morning dispatch, daily wrap, desk report, back office. Important alerts now reach Discord instead of only the log. | Automatic |

## Phase 1 (this PR): her mind

Memory, conversation, brain dump, ideas board, `!think`, shutdown, `!week`, alerts to Discord, and the trade-plan sizing fix for pairs not quoted in USD (USDJPY was sized about 150 times too small; crosses like EURGBP now ask for the conversion rate instead of guessing).

Also in phase 1, after a second review:
- Free chat in `#donna` only answers the Discord user IDs you list. A private channel alone isn't enough, because chat can reach every agent.
- The scheduler remembers when each job last ran, so a restart doesn't send the daily reports twice. A failed job now tells you in Discord instead of failing silently.
- "Today" in the shutdown is your local day, not the UTC day.
- An outage reply ("rate limited", "can't reach Claude") is no longer saved into the conversation.

## Roadmap, ranked

Ranked by how much each step moves DONNA toward "runs my day, thinks with me, grows the business", against the effort. Each step is its own PR, and nothing is merged without your go-ahead.

| # | Step | Why it's ranked here | What it needs from you |
|---|---|---|---|
| 1 | **Connect your calendar and email** | Already built (read-only email triage into tasks, Google Calendar in the my-day brief and the meeting reminders). Switching it on is what makes her run your day rather than only your task list. | About 10 minutes with `vertex1-connect`: a Google app password and your calendar's private iCal link. No cost. |
| 2 | ✅ **One morning and one evening message, with live position risk** (step 2 PR) | Up to five reports a day is noise. One morning message and one evening message, ranked by what needs you. The morning one includes your open trades, risk at stop and distance to the daily-loss limit. | Nothing. |
| 3 | ✅ **Growth co-pilot** | Uses the growth and compliance agents from PR #2 (now merged). A weekly growth review covering leads, funnel, IB performance and retention, plus one experiment to run next, and DONNA tracks whether it worked. | Nothing beyond the Syntellicore exports you already upload. |
| 4 | ✅ **Proactive nudges, round 2** | Meeting reminders and the midday check are done. Next is to speak up when it matters: a watchlist move beyond its normal range, a compliance case or obligation about to go overdue, a hot lead left untouched, a bot that stopped. | Nothing. |
| 5 | **Trading guardrails and the personal-account-dealing check** | Weekly and monthly drawdown limits, a daily trade cap, a cool-off after a loss streak, and a news blackout. Before any trade plan she checks your restricted list and holding period, and logs the pre-clearance. | Your firm's PAD policy: restricted list, holding period, pre-clearance rule. |
| 6 | ✅ **Security and audit hardening** | You'd expect this as a compliance officer. Client names and numbers are masked in tool results before they reach Claude. The audit log becomes tamper-evident (each entry chained to the last), and `!audit` shows what DONNA did today. | Nothing. |
| 7 | **Reliable hosting** | Services already restart on a crash, and as of this PR the scheduler survives a restart without repeating reports and tells you when a job fails. Still to add: nightly database backups, and an outside health check that messages you if a service is down. | Possibly a free uptime monitor account. I'll ask before adding anything. |
| 8 | **Voice** | Talking to her on your phone like Tony and Jarvis. Telegram voice notes go to speech-to-text, she answers as text and optionally voice. Ranked last because it needs a paid speech service and steps 1–4 deliver more day-to-day value. | Your OK on a speech service and its cost (I'll price the options first). |

## Step 2: one morning, one evening

With `DONNA_DIGEST=1` (the default) your private channel gets two scheduled messages a day instead of five or six:

- **Morning** (at `JARVIS_MYDAY_UTC_HOUR`):
  - **Needs you:** a ranked list of overdue or due-today high-priority tasks, urgent emails, red compliance KRIs, overdue cases and due regulatory obligations, positions without a stop, the daily-loss limit if hit, and stopped bots.
  - Your focus, today's calendar, position risk, and the three biggest market moves.
- **Evening** (at `JARVIS_SHUTDOWN_UTC_HOUR`): the shutdown, your trading day, position risk, and markets at the close.
- **Replaced:** the separate my-day brief, compliance report, marketing drafts, shutdown and the paid AI morning brief. Each is still one command away (`!today`, `!compliance`, `!drafts`, `!shutdown`, or just ask), and `!morning`, `!evening` and `!risk` show the digests on demand.
- **Unchanged:** urgent emails, meeting reminders, the midday check and alerts still arrive straight away. The team's morning dispatch and daily wrap still go to the team channel.

**Position risk** needs a live feed of your open positions. DONNA accepts them at `POST /api/positions`, with equity, start-of-day equity, and for each position the symbol, side, units, entry, stop and current price. From that she works out:
- the risk at stop for each position, with the yen and other quote currencies converted;
- total open risk against your limit;
- how much room is left before the daily-loss stop;
- any position without a hard stop.

Until a feed is connected, the section says NO DATA.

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

## Step 4: daytime heads-ups

Every 15 minutes DONNA checks for things that shouldn't wait for the evening message, and tells you **once** in your private channel:
- **Market:** a watchlist instrument whose range today is 1.5 times its normal day or more (`DONNA_MOVE_ATR`).
- **Compliance:** a regulatory obligation due within 2 days (`DONNA_OBLIGATION_WARN_DAYS`), or a case due today or tomorrow, before it becomes overdue.
- **Leads:** new leads still without an owner 2 hours after DONNA first saw the export (`DONNA_LEAD_HOT_HOURS`).
- **Bots:** a cBot that crashed or went quiet.
- **Positions:** a live position without a stop, or the daily-loss limit hit.

Each heads-up is remembered, so a restart never repeats it. If one source is down, the others still run.

## Step 6: security and audit

- **Client data masked before Claude sees it.** When DONNA uses a tool in chat, client names in the result become initials, emails become `j***@domain`, and phone numbers, addresses, dates of birth and ID or bank numbers become `***`. Client ids, account numbers and figures pass through, so answers still point at the right record. Turn it off with `DONNA_MASK_PII=0` (not recommended).
- **Tamper-evident audit trail.** Every audit entry carries a fingerprint (SHA-256) of itself and of the entry before it. Changing or deleting an entry breaks the chain from that point. Entries written before this release stay as they were, and the chain starts after them.
- **`!audit`** in Discord shows what DONNA did today, the last error, and whether the trail is intact.
- **Nightly backups** (step 7, started here): at 01:30 UTC every database is copied to `/var/lib/vertex1/backups/<date>/`, and 14 days are kept (`VERTEX1_BACKUP_DAYS`). The restore steps are at the top of `deploy/vertex1-backup`.

## Email and calendar without a password (the Google bridge)

Company Google accounts can have app passwords switched off by the admin, so Google refuses them however carefully they are pasted. The bridge avoids passwords altogether: a small script runs inside your own Google account and hands DONNA your new unread emails and your calendar.
- It only reads. It never sends, deletes, labels or marks anything as read.
- DONNA holds only the bridge link and a random key. You can switch it off at any time from script.google.com.
- The script is `deploy/google-bridge.gs` in this repository.

Set it up once, in the browser, signed in as **simba@vertex1brokers.com**:
1. Open https://script.google.com and click **New project**. Name it "DONNA bridge".
2. Delete what is in the editor. Paste the whole of `google-bridge.gs`, then click the **Save** icon.
3. Pick **setup** in the function box at the top, then click **Run**.
   - Click **Review permissions**, choose your work account, then **Allow**.
   - If Google shows "Google hasn't verified this app", click **Advanced**, then **Go to DONNA bridge**. It is your own script.
   - The log at the bottom shows `DONNA bridge key - ...`. Copy the 64-character key.
4. Click **Deploy**, then **New deployment**. Click the cog, then **Web app**.
   - **Execute as:** Me.
   - **Who has access:** Anyone. Pick the plain "Anyone", not "Anyone with Google account" or "Anyone within Vertex 1 Brokers": those make Google answer with a sign-in page.
   - Click **Deploy** and copy the **Web app URL**, which ends in `/exec`.
5. Double-click **Vertex1-Update-Now.bat**.
   - Press Enter at 5 and 6.
   - Paste the URL at **6a** and the key at **6b**.
   - It should say `EMAIL OK via Google bridge`.

The calendar comes through the same bridge, so question 7 can be skipped.

If step 4 offers only "Anyone within Vertex 1 Brokers", the company admin has blocked public web apps. Send Claude a screenshot.

### Updating the bridge script (when Claude ships a new version)
The link and key stay the same, so no setup questions are asked again.
1. Open script.google.com, then **DONNA bridge**.
2. Select everything in the editor and delete it. Paste the new `google-bridge.gs`, then click **Save**.
3. Click **Deploy**, then **Manage deployments**, then the ✏️ pencil. Set **Version** to **New version** and click **Deploy**.
4. If Google asks for permission again (new abilities need it), click **Allow**.

Version 2 adds two things:
- **Reports from email:** cTrader and Syntellicore reports that arrive as attachments are loaded automatically.
- **Draft replies:** `!draft 12` writes a reply to task 12's email and saves it in your Gmail **Drafts**. It is never sent; you review it and press send yourself.

Version 4 also reads **all new inbox mail, not just unread**, so mail you opened on your phone first still counts. Mail you've opened or answered is counted for `!workflow` but isn't chased. Version 4 adds **your diary** too: `!diary add <title> | YYYY-MM-DD HH:MM | 45m` and `!diary block 12` put events in your own Google Calendar. They are created with no guests, so nobody is invited, and DONNA never changes or deletes an event that is already there. After pasting version 4, choose **setup** in the function list and click **Run** once, then **Allow**: Google needs your OK for DONNA to add calendar events. `!diary` (reading) and `!workflow` work without this update.

Version 5 (optional) adds two read-only things. It lists **sent emails nobody has answered**, by subject and recipient only, for the second half of `!waiting`. It also shows **who a meeting is with**, so the 15-minute reminder can show your recent emails with them. No new permissions are needed, so you don't have to run setup again. Paste it, then go to **Manage deployments → ✏️ pencil → New version → Deploy**. Don't use "New deployment", because that makes a new link DONNA doesn't know.

## Follow-ups and meeting prep

- `!waiting` lists the emails that asked you something and that you haven't answered yet, oldest first. Each one shows its task number, so `!draft 12` writes the reply. Anything over 5 days old is marked. A reply you send from your phone takes the email off the list by itself. If you dealt with one another way, use `!waiting done E12`. That clears the whole conversation.
- Promos, newsletters and cold sales pitches are left out. The list says how many were left out, and `!waiting all` shows everything. A conversation that repeats (Re:, Re:, Re:) shows once with a count, such as `x3`. To stop a sender showing up at all, use `!waiting mute example.com`, and undo it with `!waiting unmute example.com`.
- The second half of `!waiting` lists emails you sent that nobody has answered after 3 working days. This part needs bridge version 5. You can change the number of days with `JARVIS_CHASE_DAYS`.
- The meeting reminder 15 minutes before a meeting now adds who it's with (bridge version 5), your last 3 emails that match the people or the meeting title, and open tasks that mention them. All of this works without Claude credit.

## Reports by email (no more uploading)

Schedule the cTrader and Syntellicore reports to be emailed to simba@vertex1brokers.com. Every 30 minutes DONNA looks for new spreadsheet attachments (.csv, .xlsx, .xls) from the last 3 days.
- Files she recognises by their columns (end-of-day, account activity, price streams, KPIs, documents, leads, statements) are loaded. The compliance checks then run straight away, and you get a "Picked up from your email" message.
- Every other spreadsheet is deleted from the server at once, so a client's file never stays there.
- To accept reports only from certain senders, run `vertex1-connect email` and answer the "report senders" question (for example `ctrader.com,syntellicore.com`).
- `!feeds` (or ask the console "how fresh is my data?") lists every report and connection with a green, red or white dot. It says how old each one is, what goes stale without it, and the three steps to put it on autopilot. The weekly page shows the same in one line.

## Your PA: what "done" means

The goal, in your words: **DONNA knows where everything is, is your PA and coordinates everything.** Done means these eight outcomes hold. Each is measured over the **last 7 days, today included**, and compared with the 7 days before. Type `!desk` to see them green, amber or red.

| # | Outcome | Measured as | Done (green) | Slipping (amber) |
|---|---|---|---|---|
| 1 | Every email has a home | emails sorted within 30 min of arriving | 95% or more | 80% or more |
| 2 | Nothing owed is forgotten | replies owed for over 2 working days | 0 | up to 2 |
| 3 | Replies go out in time | median hours from email to your reply | 24h or less | 48h or less |
| 4 | The task list is true | overdue tasks | 3 or fewer | up to 6 |
| 5 | Work gets finished | tasks closed for every 100 added | 100 or more | 80 or more |
| 6 | The diary protects your time | focus hours booked ("Focus:" events, `!diary block`) | 5h or more | 2h or more |
| 7 | Meetings don't eat the week | share of work hours in meetings | 40% or less | 60% or less |
| 8 | Coordination doesn't stall | things waiting for your OK for over 24h | 0 | 1 |

A red line comes with the first thing to do about it. Promotions and newsletters are left out of the email numbers.

**Your workflow, defined.** `!workflow` and `!analysis` use the same 7-day window and the same numbers:
- **Email:** emails in (by type and sender), urgent ones, and how many asked you something.
- **Tasks:** tasks in and tasks done, each compared with last week; overdue tasks, tasks open for over a week, and how long a task takes to close.
- **Diary:** meetings and hours, focus hours, back-to-back meetings.
- **Suggestions:** streamlining ideas, each tied to one of those numbers.

**Weekly analysis, every Friday** (`!analysis`, also page 2 of the Friday PDF):
- **Your trades:** count, net, win rate, profit factor, worst run, best and worst symbol, oversized losses and overtrading days.
- **Your work flow:** the numbers above.
- **Your agents:** how many of DONNA's jobs ran fine, which are failing or waiting on you, the most frequent failures, each duty's state, and the alerts raised.
- **Your KPIs:** green, amber and red counts, which slipped or recovered since last week, and which are red now.
- **The PA standard:** the eight outcomes.

Each Friday's numbers are saved, so the next week can say what changed.

## Alerts: what deserves a ping

One alert policy decides for every part of DONNA. Type `!alerts policy` to see it in full.

| Level | What happens | Covers |
|---|---|---|
| 🔴 Critical | Pings Discord and your phone now, at any hour. Repeats every 30 min (twice at most) until you type `!ack`. | Trading risk (daily-loss limit, no stop, near stop-out), an email from a regulator, DONNA down for over 6 hours |
| 🟠 Important | Pings now during your alert hours (07:00 to 21:00 your time, `JARVIS_ALERT_HOURS`), at most 4 an hour. Outside those hours it waits for the morning message. | Urgent emails you haven't opened, meetings starting soon, deadlines within 2 days, things waiting for your OK, desk slippage, a stopped cBot |
| 🔵 Notice | No ping. Listed once under "SINCE LAST TIME" in your next morning or evening message. | A DONNA job failing for over an hour, a connection to redo, new leads, big market moves, reports loaded |
| ⚪ Log | No ping. Shown only in `!alerts` and the audit trail. | Everything else |

The same alert goes out once per 24 hours at most. An email you already opened never pings you. `!quiet 2h` lets only critical alerts through for 2 hours, and `!quiet off` ends it early. `!alerts` shows what pinged you and what was held back.

## Meetings: DONNA books, you approve

`!meet jo@ib-partner.com | tomorrow | Intro call | 45m | About the IB plan`
- **Who:** an email address, or `E14` for the sender of email 14 (from triage).
- **When:** `YYYY-MM-DD HH:MM` in your time, or `today`, `tomorrow`, a weekday or `next`, which mean the first free slot in your work hours.

DONNA puts a "[HOLD - awaiting your OK]" placeholder in your calendar so nothing else takes the slot. She then shows you the invitation with **Approve** and **Reject** buttons, in Discord and on your phone.
- **Approve:** Google Calendar sends the invitation and the hold becomes the real meeting.
- **Reject:** nothing is sent and the hold is removed.

`!meet` on its own lists the invitations waiting for you. Nothing goes to anyone without your Approve on that exact invitation. This needs Google bridge version 7.

## Mail you opened or archived on your phone

DONNA reads every email from the last 3 days (`JARVIS_MAIL_LOOKBACK_DAYS`), read or unread, in the inbox or archived. Archived mail needs bridge version 7.
- An email you opened on your phone still gets its tasks and stays on `!waiting` until you answer it.
- Opening an email only stops the ping, because you've seen it.
- When you answer, DONNA records the time. That is what the "replies go out in time" number uses.

## Wake word

In the console, click **👂 Wake word** (Edge or Chrome) and allow the microphone. Then just say **"Donna, what's on today?"** If you say only "Donna", she answers "Yes?" and listens until you pause. She ignores her own voice. The browser listens only for her name and sends nothing until it hears it. Click the button again to switch it off. The choice is remembered on that PC.

## DONNA on your phone (Telegram)

The same DONNA in your pocket: commands, ✓ buttons, Approve/Reject buttons, the morning brief, urgent alerts and the Friday page as a PDF. It needs no public web address.
1. In Telegram, open **@BotFather**, send `/newbot`, give it a name (DONNA) and a username ending in `bot`. Copy the token it gives you.
2. On the server: `vertex1-connect phone`, paste the token (nothing shows while you paste).
3. When it says so, open your new bot in Telegram and tap **Start** (or just send it `hi`). You have 10 minutes. DONNA saves your account, so only you are answered. Strangers who find the bot get nothing.

If the bot doesn't answer: run `vertex1-connect phone` again and press Enter at the token question to keep the saved token. Then message the bot while it says "I'll wait 10 minutes". The bot only answers once the server shows `PHONE     OK - paired` and then `PHONE     active`. If pairing fails, the last line says why, for example the wrong bot or another program reading its messages.
Then type the same commands with `/` or `!`: `/tasks` (with ✓ buttons), `/today`, `/waiting`, `/task 4`, `/policy gifts`, `/weekly`. You can also just ask "what's on today?".

## cTrader's daily EOD report by email

cTrader already emails you the "Accounts EOD report" every evening, from trade@alerts.ctrader.com, with `EOD_Report_USD.html.zip` attached. DONNA reads it by herself: balance, equity, margin and floating P&L per account (account numbers only, no names). It feeds the client-risk and margin KRIs, the KPIs and `!feeds`. It needs the Google bridge version 6 or newer. Paste the new `deploy/google-bridge.gs` at script.google.com, save, then Deploy > Manage deployments > pencil > Version: New version > Deploy. The link and key stay the same. cTrader's sender is always accepted, even when you have set your own report senders. You can also drop the zip into Discord as an upload.

## Ask your policies

Attach your policy PDFs, Word files or text files in Discord to a message that says `!policy add`. Then ask: `!policy what does our AML policy say about PEPs?`, or ask the console out loud. You get the three passages that answer it, each with the document and page. These are the words themselves, not a summary, and the search runs on the server with no Claude credit. `!policy list` shows what she has read; `!policy remove <name>` forgets one. A scanned PDF has no text to search, so export it as a text PDF or Word file.

## Discipline guard (live, on your phone)

DONNA watches your own trades as they happen (read-only, every 5 minutes) and taps you on your phone and in Discord the moment one of your rules is at risk. She never places, changes or closes a trade.
- **Cool-off:** a losing trade just closed, so no new trade for 15 minutes. Your own history (`!edge`) shows trades opened within 5 minutes of a loss lose money while the rest make money.
- **Too soon:** you opened a trade inside that cool-off (one tap per cool-off, however many trades follow).
- **Big loss:** a single loss bigger than 1% of the balance: put the hard stop in before the next entry.
- **Trade count:** a heads-up at 8 of 10 trades today, and a stop at 10 (PAD s.6.2).
- **Losing run:** 3 losses in a row today: stop for the day.
- **PAD flags:** any new PAD policy flag (no stop, risk over 2%, restricted symbol, no pre-clearance...) as soon as it is seen.

Each tap goes out once, only for trades from the last 30 minutes, at any hour you are trading; `!quiet 2h` still silences them. `!guard` shows today's state. Settings: `DONNA_COOLOFF_MIN` (15), `DONNA_GUARD_LOSS_PCT` (1), `DONNA_GUARD_STREAK` (3), `DONNA_GUARD=0` to switch off.

## Your week on one page

Every Friday afternoon (`DONNA_WEEKLY_WEEKDAY`, `JARVIS_WEEKLY_UTC_HOUR`) DONNA sends a one-page PDF to your personal channel and phone. It has four big numbers (tasks closed, replies you owe, emails sorted, KPIs in red) and a bar chart of each day. It also shows what slipped, what's due next week, your account, the compliance indicators, the KPI scorecard, how fresh the data is, and "Start next week with": the three things to do first. Any time: `!weekly` in Discord (PDF attached), `/weekly` on the phone, or in the console open http://localhost:8765/console/weekly.pdf.

## DONNA Console (her face and voice)

**The no-window way: the DONNA icon.** The first time DONNA-Console.bat connects, it puts a **DONNA** icon on your Desktop. Open her with that icon from then on: nothing black shows at all. It is a plain Windows shortcut (no script) that runs the same file through Windows' own `conhost.exe --headless`. Only a brand-new PC shows a window once, for the server password. "Start with Windows" uses the same trick, so nothing flashes at sign-in either. (An earlier DONNA.vbs launcher was dropped: Microsoft Defender flags script launchers that download and run files, which is the right call, so leave Defender on.)

Double-click **DONNA-Console.bat** on your PC (the same thing, but its window shows for a moment). **The first time only** it sets this PC up: type your server password once, and press Y if you want DONNA to connect by herself whenever Windows starts. After that there is **no black window to keep open**: the private link runs hidden in the background, reconnects by itself after sleep, a Wi-Fi drop or a server restart, and double-clicking the file just opens her window (instantly if the link is already up). Closing her window does not disconnect anything.

The PC gets its own key for this. On the server the key is locked down: it can only open the link to DONNA's console, with no shell and no files, so your normal password login is unchanged (`deploy/vertex1-console-key`). To stop the background link and stop it starting with Windows, press Win+R, type `cmd`, and run `"%USERPROFILE%\OneDrive\Desktop\DONNA-Console.bat" stop` (use the path where your file is). If the key ever stops working (for example the server was rebuilt), the file says so and offers to set the PC up again, or to use your password just that once.

A window opens with:
- her animated orb;
- your calendar, inbox highlights, tasks and risk panels, refreshed every minute;
- **Your agents**: the seven duties from her mandate, each with a light (green running, amber waiting on setup, red needs a fix). Click a duty for the `!hq` view, or **details** for every agent. Ask "what can you do?" for her mandate.
- **Her wake-up briefing** when the console opens: a systems check (email and calendar, Claude, cTrader), your meetings and the next one, urgent email and replies owed, tasks due and overdue, any trading flag, how many duties are fully running, and the first thing to do. She reads it out. Browsers only allow speech after a click, so if she stays quiet, click anywhere and she'll say it. Ask "brief me" or type `!wake` any time. If the server was off for more than 30 minutes, she posts the same briefing to your personal channel when she's back.
- **◎ Agent map** (top right, or click a duty under Your agents): DONNA in the middle with her seven duties around her. Each duty's agents are its small moons, and colour shows its state. A number badge counts jobs that need attention, and a red duty pulses. Click a duty for what it promises, how you can tell, each agent job, when it last ran and what's wrong.

How to use it:
- **Hold the button or the space bar** to talk, and let go when you are done. She answers on screen and out loud.
- Type commands exactly as in Discord, e.g. `!tasks`, `!done 12`, `!draft 12`, `!kri`.
- **Click a task or an email** in the panels to see what it's about: where it came from, the start of the email itself (numbers and addresses masked), a link to open it in Gmail, and the next step. In Discord: `!task 4` or `!email 14`.
- **Tick a task off** with the ✓ button next to it in the Tasks panel. In Discord, every `!tasks` list has a ✓ button for each task under it. Ticked one by mistake? `!undo 12`. To change a task: `!edit 12 due friday` (or `due tomorrow`, `due none`), `!edit 12 urgent`, `!edit 12 normal`, `!edit 12 title Call FinPrime back`.
- The 🔊 button mutes her. The menu next to it picks her voice; the choice is remembered.

**On another Windows PC** (Windows 10 or 11, nothing to install):
1. Download the file: open https://raw.githubusercontent.com/smashwemhazi-cpu/Quant-Dashboard-Live/main/deploy/windows/DONNA-Console.bat, press Ctrl+S, and save it to the Desktop as `DONNA-Console.bat` (choose "All files" as the type if Windows offers ".txt"). Or copy the file from your first PC on a USB stick or by email to yourself.
2. Double-click it. The first time only, Windows asks "Are you sure you want to continue connecting (yes/no)?". Type `yes` and press Enter. That is the PC meeting your server for the first time.
3. Type your server password once (nothing shows while you type) and press Enter, then Y or N for starting with Windows. The console opens by itself, and from then on that PC connects without a password or a window.
If Windows shows "Windows protected your PC", click **More info → Run anyway**: the file is a plain text script you can open in Notepad to read.

Privacy and limits:
- The console is not on the internet. It travels inside a private SSH link to your server, which only your PC can open.
- Speech recognition in Edge and Chrome sends your voice to Microsoft or Google to turn into text. If that is not acceptable for a conversation, type instead.
- She needs Claude API credit to talk. Commands like `!tasks` work without it.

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

## Uptime alerts and backups

**Uptime alert (free).**
- Every 10 minutes DONNA's server checks in with your Google bridge.
- If it stays silent for 30 minutes, the bridge emails **you**, from and to your own address: "DONNA is offline". That covers the server being off, the network being down, or DONNA having stopped.
- When it checks in again you get "DONNA is back online".
- This needs bridge script **version 3**. After pasting it, choose **setup** and click **Run** once: that switches on the 15-minute watchdog and asks permission for Drive and to email you.

**Off-site backup (free).**
- The server already backs up every database nightly and keeps 14 days on the server.
- An **encrypted** copy of each backup now also goes to **Google Drive → DONNA backups**, keeping the newest 14.
- One-time set-up: run `vertex1-connect backup` on the server. It makes the encryption key and shows it once. **Save it in your password manager**: without it nobody can open the Drive copies, including Claude.
- To open a copy on any computer: `openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in donna-backup-<day>.tgz.enc -out backup.tgz`. It asks for the key.

**Whole-server snapshots (DigitalOcean, about 20% of the droplet price per month).**
- These protect everything, including the operating system and settings.
- In the DigitalOcean dashboard: **Droplets → your droplet → Backups → Enable backups**.
- They are weekly and kept for four weeks, and you restore with one click.

## Connecting your live cTrader account (read-only)

DONNA reads your balance, open positions, stops and current prices every 5 minutes through cTrader's Open API. **She can't trade, close or change anything.** The feed only sends read requests, and it refuses to start if the token it was given has trading permission.

**On the cTrader side (about 10 minutes, then a wait for approval):**
1. Go to **openapi.ctrader.com** and sign in with the cTrader ID you trade with.
2. Open **Applications**, choose **Add new app**, name it `DONNA`, and describe it as "Personal read-only risk view". Submit it.
3. Wait for the status to change to **Active**. Spotware reviews new apps, which can take a day or two.
4. Open the app's **Credentials** and keep the **Client ID** and **Secret** ready (don't copy them anywhere else).
5. Open the app's **Playground** and generate a token:
   - Choose the **Account info** scope (read-only), **not Trading**.
   - Sign in, and tick only your personal account when cTrader asks which accounts to grant.
   - You'll get an **Access token** and a **Refresh token**.

I couldn't open the portal from here, so the exact button names may differ slightly.

**On your server:**
6. Run `sudo vertex1-connect ctrader` (only the cTrader questions; plain `vertex1-connect` asks everything). Questions 9–12 ask for the four values, and your typing stays hidden. Question 8 is your account number, if it isn't saved yet. The script then checks the connection and prints `CTRADER OK - read-only, N open position(s)`.
7. In Discord, `!risk` shows the live view, and the morning and evening messages include it.

**Never paste these four values into chat, Discord, email or a document.** They only go into the server's env file through `vertex1-connect`. If one ever leaks, delete the token in the Open API portal (or the whole app) and issue a new one.

**What happens over time:**
- Tokens last about a month. DONNA refreshes them herself and keeps the new pair in her database on the server.
- If the connection fails, you get one Discord message, not one every 5 minutes. The risk view then marks the last snapshot as old.

**Compliance:** this is your personal account at a brokerage you work for, so your personal-account-dealing policy applies to the data flow as well as the trading. DONNA keeps the data on your server. Position details are only sent to Claude when you ask her about them in chat.

## Switching phase 1 on

1. In Discord, create a private channel called `donna`.
2. In the server's `/etc/vertex1/vertex1.env`, add:
   ```
   DONNA_DISCORD_CHAT_CHANNELS=donna
   DONNA_DISCORD_ALLOWED_USERS=<your Discord user ID>
   DONNA_OWNER_NAME=SH
   JARVIS_ALERT_TARGETS=discord:personal
   ```
   To find your user ID, go to Discord → Settings → Advanced → turn on Developer Mode, then right-click your name and choose Copy User ID.
   For meeting reminders and email triage, the calendar link and mailbox must be connected too (`vertex1-connect` asks for them).
3. Restart: `sudo systemctl restart vertex1-discord vertex1-scheduler`.
4. In `#donna`, say hello. Then try `!dump` with whatever is on your mind.

The DONNA Discord bot you already have is reused, so there's no new account, key or cost beyond the Claude API usage per message.

## Hands-off updates

From this release the server updates itself. Every 30 minutes `vertex1-update.timer` checks GitHub for a newer commit on `main`, and installs it only if:
- the automatic tests (`.github/workflows/tests.yml`) passed on GitHub for that exact commit, and
- the code contains nothing that looks like a password or key.

After installing it restarts whichever services were running, waits, and checks they are all up (and that `/health` answers). If anything is down it goes back to the previous version by itself. Either way DONNA posts one line in your private channel: "Updated to abc1234: ..." or what went wrong. Your settings and databases are never touched.

- What's installed and what's waiting: `sudo vertex1-update --status`
- Update now instead of waiting: `sudo vertex1-update`
- Pause updates: `sudo systemctl disable --now vertex1-update.timer` (resume with `enable --now`)
- If the GitHub repository is made private, add a read-only token as `VERTEX1_UPDATE_TOKEN` in the env file (a fine-grained token for this one repository with Contents: read).

**One-time setup on a server that predates this:**
```
bash <(curl -fsSL https://raw.githubusercontent.com/smashwemhazi-cpu/Quant-Dashboard-Live/main/deploy/vertex1-update)
```

What changed and why is logged in [CHANGELOG-DONNA.md](CHANGELOG-DONNA.md).

## Guardrails

- DONNA never trades, moves money or messages clients. In chat she can add tasks, ideas and memories, and nothing else.
- What you type, and what she remembers about you, is sent to the Claude API to answer you. Keep client names and account numbers out of chat; use the desk tools for client work.
- Everything she keeps is in the JARVIS database on your server. `!memory` shows it, `!forget` removes it, and `!reset` clears a conversation.
