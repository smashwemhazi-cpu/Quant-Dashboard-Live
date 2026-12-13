# DONNA change log

Every change Claude makes to DONNA, newest first: what was done, why, what you'll notice, and recommendations.
SH gave Claude autonomy to make and ship changes without asking on 2026-10-23. Standing limits that autonomy
does not cover: DONNA never trades or moves money, never messages clients, Claude never handles your passwords
or keys, and nothing paid is signed up for without your OK.

## 2026-12-11 · !decide: post items show their full text and the right date

**What was done**
- A post on the Decide list now shows the whole post, not only its first 110 characters, because you approve the exact
  words. Before, the end of the post was cut off.
- The line "message: !leads draft N" no longer appears under posts and sent-item approvals. It is only for leads (for a
  post it pointed at the wrong thing).
- A content-calendar post now says the real day ("planned for Wed 9 Dec"), and "(that day has passed)" when it has,
  instead of the week's Monday next to a weekday name.

**Why:** SH's screenshot of `!decide` showed three posts cut off mid-sentence, a lead command under each, and a date
that didn't match the weekday.

## 2026-12-09 · !version: see whether a change has reached the server

`!version` (or "did it update yet?" in the console) shows which version DONNA is running and the last five updates the
server installed, with times. Changes arrive within about 30 minutes of being merged, once their tests pass, so a
screenshot taken before that still shows the old behaviour.

## 2026-12-09 · Decide on the phone with buttons; plain fix for the Google bridge error

**What was done**
- `!decide` (or /decide) in the DONNA Telegram bot now sends one message per item: the topic, the details, the exact
  text of anything that would go out, and buttons under it: Yes / No / Later. A tap decides it and the buttons change to
  what you chose. Before, it was one long wall of text with no buttons.
- The Google bridge error ("answered with a web page (خطأ)") now says what Google's page said and how to fix it:
  open the script, Run, allow permissions, then Deploy > Manage deployments > New version > Deploy.
- The content calendar plans the week on any weekday if it wasn't planned yet (days already past are skipped), so the
  first week starts without waiting for Monday.

**Why:** SH found !decide on the phone unusable (no topics, no buttons) and the bridge error unreadable.

## 2026-12-08 · Instagram copy instead of Facebook

Vertex 1 uses a LinkedIn page, Instagram and the Telegram channel (no Facebook). The second ready-to-paste copy is now
for Instagram: same approved words, "Link in bio" (Instagram captions don't make links clickable), hashtags and the risk
warning.

## 2026-12-08 · Ready-to-paste LinkedIn and Facebook copies of every approved post

**What was done**
- "Post it" on a channel post now also makes a LinkedIn and a Facebook version: the same approved words, a tracked link
  to the website, a few hashtags and the risk warning. No new claims are added.
- The copies are sent to your DONNA channel (Discord / phone), shown in the console reply, and kept under `!social`.
  After you post one: `!social pasted <copy number>`.
- Without the Telegram channel set up, "Post it" still makes the copies (the post is marked approved, nothing goes to
  Telegram).
- `!outbox` lists each copy: ready for you to paste, or pasted by you, with your approval.

**Why:** SH wants the content on LinkedIn and Facebook too, picked up from DONNA. DONNA can't log in to those platforms,
so SH pastes; the record stays complete.

## 2026-12-08 · Weekly content calendar: a post every weekday, each with your yes

**What was done**
- Every Monday (job `content`, 04:00 UTC, after the weekly goals) DONNA plans five channel posts, one theme per day:
  start the week with a plan, know your risk, using the platform, partners (or the basics, following the growth goal),
  trader habits. They come from a pre-written library of plain educational pieces, so no Claude credit is needed.
- Each post passes the red-flag check and carries the risk warning. It shows on the Decide list only on its own day;
  "Post it" publishes it to the Vertex 1 channel, "Don't post" drops it. Unanswered posts expire the next Monday.
- The library rotates and never repeats a text already used. Every published post is in `!outbox` with your approval.
- `!content` shows the week; `!content plan` builds it now.

**Why:** the marketing part of the AI company plan (show up every day), with nothing going live without SH's yes.

**What you'll notice:** one "Post to the Vertex 1 channel?" item a day on the Decide list.

**Recommendations:** the channel needs `vertex1-connect channel` on the server once if it isn't set. Video, voice and
paid ads stay off until SH decides (paid). Have the library read once by marketing compliance and adjust wording.

## 2026-12-08 · Lead follow-up: day 3 and day 7, only with your yes

**What was done**
- A partner (IB) lead you contacted who hasn't replied gets a short follow-up draft on day 3, and a last one on day 7.
  Each one waits on the Decide list with its exact text. Yes on a Telegram lead (first message sent by DONNA): the lead
  monitor sends it within about 5 minutes. Yes on any other route: approved for you to copy and send yourself.
  No: DONNA stops following up that lead.
- A reply, STOP or any other step stops the chase at once, even a follow-up already queued.
- Traders are never chased: their first message only asked for consent, and no answer means no consent.
- Follow-ups count toward the same daily send cap, and every one is in `!outbox` with who approved it and when.
- `!leads chase` shows what is due and what went out.

**Why:** SH asked that no lead goes cold (the AI CRO idea), with nothing going out without approval.

**What you'll notice:** "Follow up lead #N, day 3?" items on the Decide list and the morning page.

**Recommendations:** next is the weekly content calendar (marketing) from the growth lead's goal.

## 2026-12-08 · The CEO desk: one page, one approval list, weekly goals per team lead

**What was done**
- `!page` (also the top of the morning message, replacing the old DECIDE block): CAME IN in the last 24 hours (emails and
  how many need you, new leads, lead replies, complaints, back-office reports, closed trades), WENT OUT (every message
  that left the firm, each with who approved it), NEEDS YOUR YES (the Decide list), THIS WEEK'S GOALS.
- One approval list: messages staged with Approve / Reject buttons (meeting invitations, replies, outreach) now also sit
  on the Decide list with their exact text. Yes sends, No rejects; the record says "SH (Decide list)" and when.
- `!outbox [days]`: the record of everything DONNA sent out (channel posts, first messages to leads, invitations,
  replies): when, to where, who approved it, and the text. This is the evidence a regulator asks for on financial
  promotions and client communications.
- `!ceo`: every Monday (job `ceo`, 03:00 UTC) last week's goals are scored on their KPI (met = green), then each team
  lead gets one goal from its worst KPI, red before amber. Leads with everything green get none. `!ceo plan`, `!ceo drop G3`.
- Console understands "what came in", "what went out", "this week's goals".

**Why:** SH wants the agents to run the business (marketing, sales, support, invoices, numbers) with nothing going live
until SH approves it, an AI CEO setting weekly goals, and one morning page.

**What you'll notice:** the morning message starts with the one page; Monday mornings name one goal per team lead.

**Recommendations:** next free builds: lead follow-up drafts on day 3 and 7 (on the Decide list), a weekly content
calendar driven by the goals, firm cash watch once the back office emails a daily bank export. Paid (SH decides):
video (Higgsfield), voice (ElevenLabs), ad spend, Claude credit.

## 2026-12-01 · Audit, part 1: honest reports, less noise, the 1.618 check

**What was done**
- Daily wrap: the prediction track record now names a market only when its record beats a coin flip by more than luck
  (20+ calls, a proper luck test). Tonight none did (best BTCUSD 65% of 26, which a coin does about 8% of the time), so it
  is one line. The morning dispatch only makes a call where the model has proven skill.
- News: a headline needs a real market term (Fed, CPI, jobs, oil, gold, BTC, yields...) to get in; wage disputes,
  "analysts say" and small-cap stories count against it. With nothing qualifying the report says "nothing market-moving".
- The empty "Business (back office)" box is gone (a layout bug); its missing reports stay in the "Not connected yet" line.
- Updates no longer post one message each in #track-b-personal: the morning digest's SYSTEM line lists them in one line.
  Failed or rolled-back updates still ping straight away. DONNA_UPDATE_PINGS=1 brings back the old way.
- `!edge` has a new "THE 1.618 CHECK": win size vs loss size, money won vs lost, worst loss vs average loss, each against
  1.618, and only counted after 30+ trades. Shown, not enforced.

**Why:** SH asked for a full map of the system and to trim what doesn't give value back; then for DONNA to run on the
law of averages and a 1.618 ratio. Audit doc: https://claude.ai/artifact/3e9upYU63pV2zeH6shNwCo

**What you'll notice:** shorter, honest wraps; quieter #track-b-personal.

**Recommendations:** the trim list in the audit doc (11 items) waits for SH's approval. The golden ratio is used as a
design target for wins vs losses, never as a price forecast.

## 2026-12-01 · The situation room: DONNA as first lieutenant, eyes on every front

**What was done:** DONNA now keeps a situation room. Every 30 minutes she looks at seven fronts: money & risk,
discipline, work, compliance, growth, systems and the house. Each has a named team lead and a state (green, amber, red, or
dark when a feed isn't connected). Each team lead has **standing orders**, and she checks them as carried out or missed.
When a front gets worse or an order is missed, she escalates it to you.
**What you'll notice:** `!sitrep` (or "where are we?" in the console), a *Situation room* panel at the top left of the console,
the seven fronts in one line in the morning message, and `drift` alerts when something slips. In chat she now speaks
as your first lieutenant and right hand.
**Recommendations:** the money front stays dark until the live account feed sends positions. Connect it to give that front
eyes.

## 2026-12-01 · The House: DONNA helps build the firm's rules, habits, plan and systems

**What was done:** DONNA now runs an operating system for Vertex 1 (`!house`), not only the admin. It has five parts: a
**rulebook** of house rules she proposes and you adopt, which she then checks daily and audits; **habits** with
streaks (she ticks the ones she can see); **the plan**, with growth and investment goals in five areas and their pace; a
**decision log** that asks you on the check date whether a decision worked; and a **systems register** with owners and
KPIs. From these she builds an **institution score** over eight pillars.
**What you'll notice:** one proposal at a time on the Decide list ("New house rule?" / "New habit?"), a HOUSE line in
the morning message, unticked habits in the evening, a Friday review of the house, monthly and quarterly reviews, and
a *The house* panel in the console with ✓ for habits.
**Recommendations:** first give the firm systems owners (`!systems`, then `!system onboarding owner <name>`). Then set
one goal for each area (`!goals`) and answer DONNA's proposals as they come. In the quarterly review, drop any rule or
habit that doesn't earn its place.

## 2026-12-01 · The Vertex 1 Telegram channel (you approve every post)

**What was done:** DONNA can post to the firm's Telegram channel through her bot, but only after you approve each post.
- Posts come from campaigns: their post pieces queue up by themselves once a channel is set. You can also suggest one with `!channel post <text>`.
- Every post is checked for red-flag wording (guarantees, risk-free, signals). It always carries the firm name and the risk warning.
- Each post waits on the Decide list with its exact text. **Post it** publishes it and **Don't post** drops it. Nothing goes out on a timer.
- Set-up on the server: `vertex1-connect channel`. Checks: `!channel check`. What's waiting and what was posted: `!channel`.

## 2026-12-01 · DONNA can message channel admins, and Growth proposes its own campaigns

**What was done:**
- **Channel admins:** many Telegram channels name their admin in the description ("Contact admin: @name"). DONNA now picks that handle up, and bots are skipped. For those leads, `!leads send N` shows the exact message, and the lead-finder account only sends it after you confirm with `!leads confirm N`. The other limits still apply: one message per person, 10 a day, and spaced minutes apart.
- **Campaign proposals:** the Growth team now proposes a campaign on the Decide list by itself. It picks the cleared country where the lead finder found the most new prospects in 14 days. **Build it** makes the 2-week plan, outreach message, follow-up and posts as drafts, with nothing posted or sent. **Not now** stops it asking about that country for 3 weeks.

## 2026-12-01 · Read the lead message before you approve

**What was done:** each lead on the Decide list now has **Show message**. It opens the exact first message DONNA would use, how to reach that lead, and a **Copy message** button. `!leads messages` (or `!leads today messages`) shows today's three leads with their messages, and `!decide` points to it. Reading a message changes nothing: the lead stays "new", and nothing is sent.

## 2026-12-01 · Idle agents work on your own data, a firmer guard, private-repo ready

**What was done:**
- **No more idle "waiting" agents.** Five jobs that read firm reports now work on what DONNA already has until those reports arrive. They show as **partial data** (blue) on the agent map, in `!agents` and `!hq`. They switch back to full by themselves once the firm data comes in. `!owndata` shows all of it in one view.
  - **retention:** regular inbox contacts (clients, LPs, payments) who have gone quiet for 21+ days, plus lead-finder partners whose step stalled.
  - **pipeline:** the lead-finder pipeline (approved, contacted, replied, meeting), with stalled prospects and the next step for each. It also counts your Decide taps.
  - **execution:** your own cTrader fills, meaning stop-outs and how far past your stop they filled. Requested-vs-filled price and spread still need the firm's report.
  - **lp_slippage:** a stop that filled 3+ pips past its level triggers one alert per trade.
  - **desk_report:** the biggest market moves and your own last 24 hours.
- **Firmer discipline guard** (read-only, it never touches a trade):
  - It taps you if a trade is opened inside a cool-off BIGGER than the loss before it (revenge size).
  - A second cool-off broken on the same day gets a firm "stop for today".
  - Every trade past the 10-a-day PAD limit gets its own tap, as a breach to note.
  - A day down 2% of the balance gets a "stop for today".
- **Decide nudge:** one gentle midday line when 3+ decisions are waiting and you haven't touched the list that day.
- **Private repository:** `vertex1-connect update` asks for a read-only GitHub token, tests it, and only then says it is SAFE to make the repo private. Hands-off updates can now read test results through the Actions permission too.

## 2026-12-01 · Safer server, backup watch, and DONNA's own weekly review

**What was done:**
- **`vertex1-harden`** is a new command on the server that you run yourself, when you choose. Step 1 turns on fail2ban, which blocks an address after 6 wrong logins in 10 minutes, for 30 minutes. It also turns on automatic security updates. Your password login stays the same. Step 2 (`--keys-only`) is optional and switches off password logins. It refuses to run unless your PC already has its own full login key, so you can't lock yourself out. `--passwords-on` undoes step 2.
- **Backup watch:** self-care now says in the morning message if the nightly backup hasn't run for 2 days. It also says if backups stay only on the server, meaning the encrypted Google Drive copy isn't switched on (`vertex1-connect backup`).
- **DONNA's own week:** the Friday message (and `!selfcare week`) now ends with her own review. It covers what she fixed, how many pings she sent and how many she held, what you decided on the Decide list, any new rules, what's still failing on her side, backups, the server door, and what she'll change next week.
- **Console without the server password:** the newest `DONNA-Console.bat` sets up a key for each PC on its first run, after which it never asks for the password again. If yours still asks every time, it's the old file.

## 2026-12-01 · The Decide list, and DONNA learning from your choices

**What was done:** everything only you can decide now sits in one list, with three buttons on each item. It shows in the console's new **Decide** panel, as a line in the morning message, and with `!decide`.
- Complaint DONNA logged from email: **Real** (acknowledge it) / **Not a complaint** / Later
- Email waiting on you: **Needs me** (makes it a task) / **Dealt with** / Later
- Overdue task: **Done** / **Drop it** / Later (moves it to tomorrow)
- One of today's leads: **Contact** (approves it and shows the message) / **Not a fit** / Later
- A habit DONNA noticed: **Yes, from now on** / **No**

**Learning:** every choice is remembered.
- If you say an email sender didn't need you 3 times, she suggests treating its mail as FYI. If you dismiss a sender's "complaints" twice, she suggests no longer logging its mail as complaints. Each suggestion is a Decide item, so nothing changes until you tap Yes. `!decide rules` lists the rules and `!decide forget <rule>` switches one off.
- The leads you approve teach her which sources and countries to put first in tomorrow's three. This only changes the order, so she doesn't ask.

## 2026-12-01 · Self-care: DONNA checks and fixes her own work every night

**What was done:** a new nightly job, `selfcare` (03:00 UTC, before the morning message). Every step is safe, logged and undoable. Nothing trades, moves money, messages anyone or costs money.
- **Tidy:** one task per email conversation. It also closes tasks whose email you'd already dealt with: answered, ticked, dismissed, or mail you were only copied on. `!undo N` brings one back.
- **Retune:** an "important" alert type that pinged you more than 6 times a day over the week moves to the morning or evening message for 14 days, then it's tried again. Alerts that protect you (trading risk, regulator, DONNA down, discipline, approvals, deadlines) are never quietened. `!selfcare undo <kind>` reverses a retune.
- **Heal:** a read-only job (email, reports, sanctions lists, execution checks, cTrader read) that has been failing for over 2 hours gets one fresh try. If it works, it's back to normal.
- **Her own KPIs:** pings sent this week, held for the digest, and repairs she made. Plus one list of only the things she can't fix herself.

**What you'll notice:** a SELF-CARE block in the morning message, shown only when she fixed something or needs you. You can also type `!selfcare`. She appears as an agent under "Keep herself honest and running".

## 2026-12-01 · From watching to acting: three leads a day, the rules mirror, honest KPIs

**What was done:**
- **Three leads to contact, every morning.** 140 leads sat at "new" because nothing ever put one in front of you. The morning message has a new GROW section: the three best leads (the ones that pass the quality bar come first, red flags never), each with its link, how to reach it and `!leads draft N` for the message. The Charts > Leads tab starts with the same three and a **Copy message** button. Also `!leads today`. DONNA still sends nothing: you paste and send, then type `!leads N contacted`.
- **The rules mirror.** The guard already taps you during trading (cool-off after a loss, trade count, losing run). Now the evening message also says whether the rules held this week: cool-offs kept out of losses, what the trades opened inside a cool-off made, days over the 10-trade limit and days you kept trading after 3 losses in a row. Also `!guard week` and `!guard month`.
- **On-time KPI tells the truth.** It showed 0% because tasks closed automatically (when their email conversation closed, or as duplicates) counted as "finished late". Now only tasks you tick yourself count, and the day is your local day.
- **Fewer false complaints.** Emails you're only copied on, conversations you already closed, letters from a regulator and the bare word "regulator" no longer open a complaint for you to confirm.

**What you'll notice:** a GROW block in the morning message, a rules line in the evening TRADING block, and the on-time KPI showing "no data yet" until you tick tasks.

**Recommendations:** clear the 3 complaints DONNA logged from email: `!complaints`, then `!complaint N ack` for a real one or `!complaint N notcomplaint <why>` for a false one. Contact one lead a day for two weeks and the funnel KPIs start to mean something.

## 2026-12-01 · One item, one state: done is done everywhere; !brief and !recall

**What was done:**
- **Ticking a task clears its email everywhere.** Before, the task list and the Inbox panel were two separate lists: a task marked done left its email sitting in the Inbox as "urgent", and its alert could keep repeating. Now each email has one state. When you tick its task, reply to it (from anywhere), press the new ✓ next to it in the Inbox panel, or type `!handled 14`, its whole conversation leaves the Inbox panel, replies owed, `!waiting` and the reminders, and its alert stops. `!undo` puts it back.
- **Read is no longer "urgent".** The Inbox panel's "urgent" now means urgent and not yet opened. Once you've opened it (here, on your phone, anywhere), it moves to "reply" if it still asks you something, or disappears.
- **One line per conversation.** Five replies in one thread show as one line, not five.
- **Closed conversations stay closed.** If you finished a thread in the last week, a new reply in it only becomes a task if it asks you by name.
- **Clean-up on install.** Emails whose tasks you already ticked are cleared the first time the new version runs.
- **`!brief exante`** (or say "prepare me for the Exante call" to the Console): one view before a call. The next matching meeting, open tasks, emails still needing you, what was said lately, any lead, and the next steps.
- **`!recall kene zimbabwe`** (or "what did Kene say about Zimbabwe"): everything DONNA has seen that mentions those words, newest first, with what was handled. No Claude credit needed for either.

**Why:** SH ticked task 46 and the email stayed in the Inbox as urgent; emails already read kept coming back as outstanding.

## 2026-12-01 · Every agent has its own record; leads are visible; Macro headlines back

**What was done:**
- **Agent records.** `!agents` now lists every agent (35 of them) under its duty with its state (working / waiting on setup / needs a fix / on demand), how many things it did this week, its last piece of work and what it needs next. `!agent <name>` (for example `!agent leadfinder`) shows one agent's full record. In the Console's Agent map, click an agent's name under a duty to open its record; the Charts page > Agents tab shows the same. The old job-timing view is `!agents jobs`. At the bottom, "What would unlock more agents" lists each missing item and the agents it would switch on.
- **Leads tab.** Charts page > **Leads**: every open lead with its link, score, whether it meets the quality bar, its step, and **how to reach it** (Telegram handle DONNA can message after your confirm, YouTube "View email address", website Contact page, or LinkedIn yourself). The top line says which search sources are off.
- **"Leads: none" explained and fixed.** The morning dispatch was reading an old CRM table that only filled from the website form, not the Lead Finder. It now shows the Lead Finder: open leads by step, found this week, and which search sources are off.
- **Macro headlines.** CNBC's old feed address started refusing the server ("search.cnbc.com HTTPError"). DONNA now reads five free feeds (CNBC, MarketWatch, FXStreet, BBC Business, Federal Reserve), so one blocked source no longer empties the section.

**What "Not connected yet: Book, Trading Activity, Price Streams" means:** these are three broker-level reports from cTrader for Brokers (the End of day book, Active Accounts, Price Streams). They are firm-wide back-office data, not your own account. They arrive only if the back office emails them to your mailbox daily (or you drop them in Discord). Until then the dealing and execution agents have nothing to read. Nothing is broken.

**Recommendations:** (1) Ask back office to schedule those three reports to your email daily. (2) Turn on the Brave web search (`vertex1-connect leads`, free $5 monthly credit, needs a card: your call) and the free YouTube key (`vertex1-connect radar`) so the Lead Finder has more than Telegram.

## 2026-12-01 · Emails where you are only in copy are FYI, not critical tasks

**What was done:** Before turning an email into a task, DONNA now checks who it is written to: the To and Cc lines, the greeting ("Dear Jessica", "Hello Kene") and whether the email asks *you* something by name.
- Written to you: sorted as before.
- You are in copy (or it greets someone else) and your name is asked something: one low-priority task called "Refine: ..." and no ping. You decide if it is really yours.
- You are in copy and nothing is asked of you: FYI only. No task, no "reply owed", no ping.
- A CRITICAL email ping now needs the email to come **from** a regulator's address. Before, the word "FSC" anywhere in the body ("receipt of the FSC payment") made it critical.
- Replies in the same thread no longer each create a new task and a new ping: one open task per thread, one ping per thread a day.
- New command `!tasks tidy` closes duplicate email tasks (keeps the newest per thread). `!undo <n>` puts one back.

**Why:** SH was getting repeated CRITICAL reminders for the Vertex1 file review, Exante and Suryakumar threads, where SH was only copied.

**What you'll notice:** far fewer red pings. FYI emails show "[FYI, you're in copy]" in `!email`.

**One step for you (5 minutes, optional but recommended):** paste the new Google bridge **v8** (in the project files as `donna/google-bridge-v8.gs`, same steps as before: replace the code, Deploy > Manage deployments > pencil > New version > Deploy). v8 adds the To and Cc lines. Without it DONNA still works from the greeting, which catches most cases.

**Recommendations:** type `!tasks tidy` once to clear the duplicates already on your list.

## 2026-11-10 · Inbox for the Market Toolkit (edgescore)

**What was done:** DONNA now has an address that receives messages from your Market Toolkit (`edgescore\donna.py` on your PC): `POST http://localhost:8765/api/edgescore` with the header `X-Donna-Token: <token>` and a JSON object (or a list of objects, up to 256 KB) as the body. DONNA keeps every message (newest 5,000), notes the symbol, score, bias and regime when it finds them, and writes an audit line. `GET /api/edgescore/latest` shows the last ones.

**Why:** SH asked for DONNA's receiving address and whether it needs a password. Before this, DONNA had service endpoints but none for the Toolkit.

**What you'll notice:** nothing until you make the token. On the server run `vertex1-connect edgescore`; it makes the token, shows it once, and prints the address. Copy it into edgescore's `donna.py` on your PC.

**Limits:** it only stores. It never trades, sends or broadcasts anything. It is not on the public internet: like the Console it answers only through your private SSH link, so it works while the DONNA Console is open. Without the token every request is refused.

**Recommendations:** (1) Send Claude the comment at the top of `edgescore\donna.py` (the JSON format, no keys) so the Toolkit's fields can be shown on the Charts page and in the morning report. (2) If the Toolkit has to post while the Console is closed, ask Claude to keep the SSH link running in the background instead of opening DONNA to the internet.

## 2026-11-09 · Day by day as a picture; startup always hidden

**What was done:** Market vs me › Day by day is now one line a day: the market's move, a buys/sells bar, your net as a bar on one shared scale coloured with/against the market, and a one-line verdict ("Right side, still lost: entries, exits or size"). Tap a day for the full story and a button to its rules check. Filters show only days with / against the market, and "Table" brings back every number. The console file also switches any older "start with Windows" shortcut to the hidden one each time it runs.

**Why:** SH asked whether the long day-by-day text would read better as a graph.

## 2026-11-09 · Market hours, Syntellicore off, cTrader API for trade history, console with no window at all

**What was done:**
- **Market-hours aware checks** (`jarvis/core/markets.py`). FX, metals, indices and stocks follow the 5-day week (Sunday 21:00 to Friday 22:00 UTC, closed 25 Dec and 1 Jan); crypto trades 7/7. While the market is closed a failing cTrader connection (server closed or in weekend maintenance) sends no alert and shows as **RESTING** on `!agents`, `!hq`, the console and the charts Agents tab, not FAILING; it only counts as a problem if it is still failing an hour after the market reopens. `!feeds` judges the cTrader account on market hours and says when markets are closed. Back-office report ages are counted in working days, so Friday's report is still current on Sunday.
- **Syntellicore switched off** (no access). CRM KPIs, CRM leads, customer documents / KYC and IB commissions now show as "not used" in `!feeds`; they are left out of the daily report, the KRIs, the KPI scorecard (listed as NOT USED), the "needs you" nags, the weekly page and the growth review. Turn it back on with `JARVIS_SYNTELLICORE=on` in /etc/vertex1/vertex1.env.
- **Trade history from the cTrader API.** The API is the source of truth; a statement (emailed or uploaded) is optional backup and only fills in trades older than the API's history, so nothing is ever counted twice. DONNA no longer mentions statement uploads.
- **DONNA icon:** the console file now puts a DONNA icon on the Desktop that opens her with no black window at all (a plain shortcut through Windows' `conhost.exe --headless`), and "start with Windows" uses it too. The first try, a DONNA.vbs launcher, was blocked by Microsoft Defender (script launchers that download and run a file look like malware), so it was removed the same evening.

**Why:** SH asked (8 Nov) that weekends and closed markets stop producing failures, that Syntellicore stays off for now, that trade history comes from the API they already granted, and for a console with no cmd window.

**Recommendations:** open DONNA with the Desktop icon from now on; keep DONNA-Console.bat where it is (the icon runs it). Leave Microsoft Defender on. When Syntellicore access arrives, set `JARVIS_SYNTELLICORE=on` and ask back office to email the exports.

## 2026-11-09 · !feeds: trade history no longer red over a weekend

**What was done:** "Your trade history" in `!feeds` now follows the live cTrader feed. Closed trades arrive by themselves from your account, so an old date only means no trade closed since (a weekend or a day off), not a missing upload. It shows green with the date of the last closed trade.

**Why:** SH saw it red on Sunday with "last update 2026-11-06 (statements you upload)", which suggested a statement upload was needed. It isn't.

## 2026-11-09 · Console without a black window, and a live discipline guard on your phone

**What was done:**
- **No more cmd window for the console.** DONNA-Console.bat now sets each PC up once (server password once, then optional "start with Windows"). After that the private link runs hidden, reconnects by itself after sleep or a Wi-Fi drop, and double-clicking just opens her window. The PC's key is locked down on the server to DONNA's console link only (no shell, no files); the normal password login is unchanged. If the key stops working, the file offers to set up again or use the password once. `DONNA-Console.bat stop` switches the background link off.
- **Discipline guard** (`!guard`): live taps on your phone and in Discord while you trade, from your own rules and history: a 15-minute cool-off after a loss, "too soon" if you trade inside it, a single loss over 1% of the balance, 8 and 10 trades a day (PAD s.6.2), 3 losses in a row, and every new PAD flag the moment it is seen (until now PAD flags were only in the reports). Read-only, once per event, any hour you are trading, silenced by `!quiet`.
- New alert kind "discipline" in the alert policy.

**Why:** SH asked whether the cmd window must stay open (it did: it carried the link) and asked for DONNA to work in their favour like a real Jarvis. The scorecard's worst KPI is re-entries within 5 minutes of a loss (83 in 30 days, -$258 over the period), and the rule replay shows a 15-minute wait and a 1% hard stop would both have made money. A tap at the moment it happens beats a report the next day.

**What you'll notice:** download the new DONNA-Console.bat once (same link as before) and double-click it; type the server password one last time. Your phone starts getting cool-off taps after losing trades.

**Recommendation:** keep the guard on for two weeks, then look at `!discipline` and the PAD & KPIs tab: clean days and "Re-entries within 5 min of a loss" should move. Top up Claude credit when ready (paid, SH's call): that turns on her full conversation, drafting and the spoken briefing in her own words.

## 2026-11-08 · DONNA as your PA: definition of done, alert policy, meetings, wake word, weekly analysis

**What was done:**
- **Definition of done** (`!desk`). The goal is now written down: DONNA knows where everything is, is your PA and coordinates everything. It is measured by eight outcomes over the last 7 days, compared with the 7 days before, each with a target: every email sorted within 30 min, no reply owed over 2 working days, replies within 24h, overdue tasks 3 or fewer, closed ≥ added, 5h of focus time, meetings 40% of the week or less, nothing waiting for your OK over a day. The "Run your day" duty is now "Be your PA".
- **Your workflow, defined.** Fixed period, fixed numbers and a week-on-week comparison. Each Friday's numbers are saved, so the next week shows the trend.
- **Weekly analysis** (`!analysis`, and page 2 of the Friday PDF):
  - your trades: net, win rate, profit factor, worst run, best and worst symbol, oversized losses, overtrading days
  - your work flow
  - every agent and job: running, failing, waiting, most frequent failures, alerts raised
  - KPIs: which slipped and which recovered
  - the PA standard
- **Alert policy** (`!alerts`, `!alerts policy`, `!ack`, `!quiet 2h`). One place decides what deserves a ping, on four levels:
  - Critical pings any hour and repeats until `!ack`.
  - Important pings during 07:00–21:00, at most 4 an hour.
  - Notice waits for your next morning or evening message.
  - Log is never sent.

  The same alert goes out once a day at most. Job failures no longer ping you, unless DONNA's email or heartbeat has been down for 6 hours. Email you already opened never pings.
- **Mail you opened or archived on your phone** is now noticed. DONNA reads read and unread mail, in the inbox or archived (bridge v7), over the last 3 days. Opened mail still gets its tasks and stays owed until you answer. Your reply times are recorded.
- **Meetings** (`!meet`). DONNA picks a free slot or uses your time, holds it in your calendar and prepares the invitation. It goes out only when you tap Approve (Discord or phone). Reject removes the hold. Works from an email (`!meet E14 | ...`) after triage.
- **Wake word** in the console: switch on 👂 and say "Donna, what's on today?".
- Google bridge **version 7**: archived and read mail, meeting invitations after Approve, removing DONNA's own holds.

**Why:** SH set out what was missing: a written goal, email read on the phone, a diary DONNA can write to (with checks), a defined workflow analysis, an alert policy, the wake word, and a weekly analysis of trades, work flow, agents and KPIs.

**Recommendation:** paste bridge v7 (one paste covers v6 too), then watch `!desk` for two weeks before changing any target.

## 2026-11-08 · cTrader's EOD email read by itself, and phone pairing that explains itself

**What was done:**
- **cTrader's daily "Accounts EOD report" email** (trade@alerts.ctrader.com, `EOD_Report_USD.html.zip`) is now read automatically. DONNA opens the zip in memory and reads the account table: login, balance, equity, margin and net unrealised P&L for the A-book and B-book. The report date is taken from the date printed inside the report. The data feeds the book summary, the margin and concentration KRIs, the KPIs and `!feeds`. Account numbers only, no names.
- Google bridge **version 6**: it also picks up `.zip` and `.html` report attachments. cTrader's own sender is always accepted.
- **Phone pairing:** SH tapped Start and got no answer. The bot only replies after pairing has finished, and pairing gave no feedback while it waited. Pairing now accepts Start or any message such as "hi", waits 10 minutes instead of 3, and prints "still waiting…" every minute. It shows any error Telegram sends. If it times out, it says why: wrong bot, another program reading the bot, or a group message instead of a private chat. `vertex1-connect phone` stops the phone service before pairing so the two don't fight over messages, and it says Enter keeps a saved token.

**Why:** SH sent the cTrader EOD email and asked DONNA to pick it up, and reported that @Donnaconnect_bot didn't respond to Start.

**Recommendation:** update the Google bridge to version 6 (a two-minute paste) so the EOD email flows in daily. Send a Match-Prime weekly summary sample when you have one.

## 2026-11-08 · Phone, policy search, data freshness and the weekly page

**What was done:**
- **DONNA on your phone (Telegram):** new service `vertex1-phone`, set up with `vertex1-connect phone`. It answers the same commands as Discord with / or !, shows ✓ buttons under task lists, and has Approve/Reject buttons on anything waiting for your OK. The morning brief, alerts and the Friday page also go to the phone. Only your Telegram account is answered.
- **Ask your policies:** `!policy add` with files attached, then `!policy <question>` gives the passage with the document and page (full-text search on the server, no Claude needed). The console answers spoken "what does our policy say about…" questions too.
- **Data freshness:** `!feeds` lists every report and connection, how old each is, what goes stale without it, and how to put reports on autopilot by email. `vertex1-connect email` now asks for the report sender address.
- **Your week on one page:** a one-page PDF with four big numbers, a daily bar chart, what slipped, what's due, account, compliance, KPIs, data freshness and the first three moves for next week. It comes automatically on Fridays, or any time with `!weekly`.

**Why:** SH asked to build all five recommendations and to make reporting visible and doable.

**Recommendation:** top up Claude credit (SH's call, paid). Then DONNA's sorting, drafts and chat run at full strength instead of on rules.

## 2026-11-08 · See what a task or email is about, and the next step

**What was done:**
- `!task 4` and `!email 14` show where the item came from, the start of the email itself (numbers and addresses masked), a link to open it in Gmail, the task made from it, and one plain NEXT STEP. For example: "Check the payment in the back office first, then reply. Type !draft 4 and I'll write the reply", or "It's a promotion, no answer needed".
- Console: click a task's title or an email in the Inbox panel and the same view appears. Gmail links are clickable and aren't read out loud.
- Console Inbox panel: promotions and newsletters are left out, the same as `!waiting`.

**Why:** SH asked how to see what a task or email refers to, so they know the next action.

## 2026-11-08 · Tick tasks off with a click, undo, and change a task

**What was done:**
- Discord: every `!tasks` list (and the reply to `!done`, `!add`, `!undo`, `!edit`) has a ✓ button per open task. One click marks it done, the button turns green, and DONNA confirms. The buttons keep working after DONNA restarts. The console already had a ✓ next to each task.
- `!undo 12` puts a task ticked by mistake back on the list.
- `!edit 12 due friday` / `due tomorrow` / `due 2026-11-12` / `due none`, `!edit 12 urgent` / `normal` / `low`, `!edit 12 title <new words>` change a task in place.
- DONNA.md: three steps to use the console on another Windows PC.

**Why:** SH asked to be able to tick or update a task without typing, and to have the console on a second PC.

## 2026-11-07 · Tasks and "My day" in plain words

**What was done:** `!tasks` now groups your tasks into Overdue, Due today, Coming up and No date set, and writes each one as "Task 13: Reply to FinPrime - urgent, due Mon 09 Nov" instead of codes like "#13 H 2026-11-09". It ends with what you can type (`!done 13`, `!draft 13`). `!add` and `!done` answer the same way. In `!today`, the inbox lines say "URGENT" and "Waiting for your reply: ... from finprime.com" and point to `!waiting`.

**Why:** SH found the letters and numbers in DONNA's reports hard to read.

## 2026-11-08 · !waiting is easier to read

**What was done:** each email in `!waiting` is now a numbered block in plain words: the subject, who it's from, how long it has waited ("waiting 2 days", "arrived today", "OVER 5 DAYS"), how many emails are in the thread, and the exact command to use: "write the reply: !draft 13" or "already handled: !waiting done E14". "Others owe you" now says "sent 5 days ago".

**Why:** SH asked what the letters and numbers meant (E14, 2d, x6, task #13).

## 2026-11-07 · Private charts dashboard

**What was done:** a new Charts page next to the DONNA Console, with four tabs:
- **My account:** equity over the last 14 days with today's daily-loss stop drawn on it, drawdown from the peak, open risk at stops against your 3% limit, room left before the daily-loss stop, and your open positions (a position with no stop is shown in red).
- **Closed trades:** cumulative net P&L, P&L per day and per symbol, win rate, profit factor, expectancy and max drawdown for the last 90 days.
- **Markets:** daily charts of the report watchlist (gold, silver, oil, US30, NAS100, GER40, BTC, EUR/USD, GBP/USD) with 20- and 50-day averages, 1/5/20-day moves, volatility and trend. If you hold a position in one of them, its entry and stop are drawn on the chart.
- **PAD & KPIs:** PAD flags in the last 30 days and your trading KPIs with their red/amber/green status.
Red banners at the top warn when open risk is over the limit, a position has no stop, or the daily-loss stop is hit.

**Why:** SH approved the "private charts dashboard" planned for DONNA.

**What you'll notice:** a "📈 Charts" link at the top of the Console. It opens at http://localhost:8765/charts while the DONNA-Console window is open.

**Limits:** it only reads. It never places, changes or closes a trade. It is not on the public internet: it answers only through your private SSH link, the same as the Console. It needs no Claude credit. Market prices come from TradingView exports when you have them, otherwise Yahoo, fetched at most once an hour. Your Market Toolkit (edgescore) stays on your PC and is not duplicated: trade ideas, bias and signals stay there.

**Recommendations:** (1) If you want the Toolkit's trade ideas and volatility regime on this page too, send Claude the edgescore folder and they can be added as a fifth tab. (2) Add any symbol you trade often to the watchlist so its chart shows your entry and stop.

## 2026-11-07 · Send preview checks the protect KPIs

**What was done:** `!leads send 12` now warns at the top of the preview when any protect KPI is red, for example open high-severity cases, so you see it before you confirm a growth message. If `DONNA_KPI_BRAKE=block` is set, it refuses to queue the message until those KPIs are fixed.

**Why:** SH wants the system to grow the business while protecting itself.

## 2026-11-07 · KPIs for every agent, the lead quality bar and trader KPIs

**What was done:**
- New `!kpi` scorecard: 30 KPIs for the agents (lead finder, marketing, growth/CRM, compliance, admin desk, desk/daily wrap, DONNA herself), 10 for your own trading (lots, largest loss, stops, open risk, daily-loss hits, drawdown, profit factor, revenge trades, overtrading) and 6 for the client book (lots, active accounts, stop-outs, concentration, turnover, money in and out). Each is grow or protect, and scored green, amber, red or no data.
- Lead quality bar: a lead from any source (web, Telegram, YouTube, LinkedIn) only counts if it passes seven gates. `!leads` tags each lead, `!leads stats` adds a Qualified column and the lead KPIs against target, `!kpi lead 12` shows one lead's check.
- Targets can be changed in chat with `!kpi set <name> <target> [amber]` and are kept on the server.
- `!hq` shows the KPI counts and the reds; the Monday management pack has a KPI section; a "growth brake" warning appears when a protect KPI that matters for outreach is red.
- No Claude credit is needed: everything is worked out from DONNA's own records.

**Why:** SH asked for KPIs that a head of business development would sign off on, for every agent by department and for traders, so we know the agents are working and the business grows while protecting itself.

**What you need to do:** read the doc "DONNA KPI Scorecard: agents, leads and traders" and change any target you disagree with. Many KPIs show NO DATA until the back-office exports arrive by email and web search is switched on.

**Next:** SH approved these scorecards as they stand on 2026-11-07. Claude reviews the first results on 21 November 2026 and lists what is missing. **Recommendations:** after 4 weeks of data, raise or lower the lead and client-book targets to what the firm actually achieves; once web search and YouTube are on, raise qualified leads to 25 a week.

## 2026-11-07 · PAD: no Board or MLRO, self-review only

**What was done:** the PAD checks now treat the monthly PDF as your own self-review record, not a pack for the MLRO. All MLRO and Board wording is gone from DONNA's PAD messages, the PDF and the policy document (section 8A and the MLRO review in 4.3 removed).

**Why:** SH waived Board and MLRO involvement: the policy monitors SH's own personal trades.

**What you need to do:** nothing. The checks themselves are unchanged. If you don't want the monthly PDF at all, set `DONNA_PAD_PACK_DAY=0` in the settings file and it stops.

## 2026-11-07 · PAD guardrails on your own trades

**What was done:**
- DONNA now checks your own cTrader trades against the PAD Policy v0.2 you approved today. She flags: trades on the Restricted List, crypto, single-name share or Watch List trades with no clearance logged first, positions closed in profit before 48 hours (14 working days for shares), leverage above the client cap for the instrument, no stop-loss or more than 2% of equity at risk, more than 10 trades in a day, and long and short in the same symbol at once.
- New commands: `!pad` (status), `!pad clear BTCUSD buy 0.05 <why>` (log your own clearance before you trade), `!pad restrict` / `!pad watch` / `!pad unlist` / `!pad list` (the two lists), `!pad class` (fix how a symbol is classed), `!pad flags`, `!pad rules`, `!pad pack 2026-11` (PDF).
- New flags show in the morning message under NEEDS YOU.
- On the 1st of each month DONNA sends you a PAD pack PDF for the previous month: every trade, every clearance, every flag, the lists, and a sign-off box for the MLRO's post-trade review. You forward it to the MLRO; DONNA does not send it anywhere else.

**Why:** the PAD policy (Vertex 1's "staff dealing rules", T&Cs s.16.4) needs evidence that it is followed, and the MLRO's post-trade review needs a record to work from.

**What you need to do:** nothing to switch it on. Only trades opened from 7 November 2026 are checked. If DONNA mis-classes a symbol (anything it doesn't recognise is treated as a single-name share, the strictest class), fix it with `!pad class <symbol> <forex|metal|index|commodity|crypto|share>`.

**Limits:** DONNA only reads the cTrader account she is connected to, and never places, changes or closes a trade. She cannot see other accounts, other staff or client flow, so the MLRO's review still has to look for collusion in Fynxt and cTrader.

**Recommendations:** (1) Ask the Board to note the self-approval arrangement and the 1:200 staff leverage in the minutes (PAD Policy s.8A). (2) Start the Restricted List with any listed LP, payment or tech vendor you are negotiating with.

## 2026-11-07 · Wake-up briefing, agent map, bridge v5 reviewed

**What was done:**
- **Wake-up briefing:** when the console opens, DONNA says it aloud. It covers systems, your day, inbox and replies owed, tasks, trading flags, the agents and the first thing to do. `!wake`, `!briefing` and "brief me" give it on demand. After the server was down for more than 30 minutes, she posts it to your personal channel when she's back. Ordinary update restarts stay silent.
- **Agent map** in the console: DONNA at the centre with her seven duties around her. Each duty's agents are its moons, and colour shows its state. Click a duty for its details.
- **Bridge v5 review, with four gaps closed before you paste it:**
  - A reply DONNA drafted (`!draft`) no longer counts as "answered" until you actually send it. Before, it could take the email off your list.
  - The person who invited you now counts as a meeting guest, not only the people on the guest list.
  - Meetings you declined are left out of your day, the reminders and your free slots.
  - Notes you sent only to yourself don't show up as "waiting for an answer".
- No Claude credit is needed for any of this.

**Why:** SH asked for a fully reviewed v5, a start-up briefing, and agent reporting shown visually.

**What you need to do:** paste bridge v5 when convenient (same steps as v4: Manage deployments → pencil → New version → Deploy).

## 2026-11-07 · Follow-ups (`!waiting`) and meeting prep

**What was done:**
- `!waiting` lists the emails you owe a reply on, oldest first. Each shows its task number for `!draft`, and anything over 5 days is flagged. When you reply from your phone, the email drops off the list by itself. `!waiting done E12` clears one you dealt with another way.
- The same command lists emails you sent that nobody has answered after 3 working days. This part needs bridge version 5.
- The 15-minute meeting reminder now brings a short brief: who the meeting is with, your last 3 related emails and open tasks that mention them.
- You can also ask the console "what am I waiting on?".
- Bridge script version 5 adds two read-only things: unanswered sent mail (subjects and recipients only) and meeting guest lists. No new permissions are needed.

**Why:** these are steps 1 and 2 of the admin desk build plan. They need no Claude credit.

**What you need to do:** nothing for the replies you owe or the meeting brief from emails and tasks. For "others owe you" and the meeting guest names, update the bridge to version 5 when convenient: paste it, then Manage deployments → pencil → New version → Deploy.

## 2026-11-07 · Email sorting uses the cheapest Claude model

**What was done:** sorting your inbox and drafting replies now uses Claude's smallest model (Haiku) instead of the largest one. Conversation and analysis stay on the larger model.

**Why:** SH asked whether the smart features can run without credit. They can't fully, so the routine work should cost as little as possible once credit is topped up. Email sorting is the biggest user of credit.

**What you need to do:** nothing. To change it back, set `JARVIS_TRIAGE_MODEL` in the settings file.

## 2026-11-07 · Quieter console window during updates

**What was done:**
- When the console installs an update, it no longer prints the first-time setup list ("Next: 1. Fill in ... 5. Test ..."). Those steps were for the original install and need nothing from you.
- It now says "DONNA restarts for about half a minute while it installs - that is normal."
- The console file on your PC now hides the "channel 3: open failed: Connection refused" lines. They came from the console checking whether DONNA was back while she restarted after the update, and they were harmless.

**Why:** SH's console window showed both after the #45 update, which looked like errors.

**What you need to do:** nothing. The first two changes reach the server by themselves. To also hide the "channel" lines, download the new DONNA-Console.bat and replace the old one on your desktop. This is optional.

## 2026-11-07 · Desktop console shows your agents

**What was done:**
- The DONNA Console (DONNA-Console.bat on your PC) has a new **Your agents** panel under Inbox. It shows the seven duties from her mandate, each with a light: green (running), amber (waiting on setup), red (needs a fix) or grey (on demand). The first problem is named under the duty.
- Click a duty to get the `!hq` view in the conversation. Click **details** for `!agents`, which lists every agent and when it last ran.
- Ask her out loud or type "what can you do?" and she answers with her mandate. "How are the agents?" gives the `!hq` view. Both work without Claude credit.

**Why:** SH asked how the mandate and the agents show up on the desktop.

**What you need to do:** nothing. Open the console as usual once the update lands.

## 2026-11-07 · DONNA's mandate, and one place to coordinate every agent

**What was done:**
- **DONNA's mandate is written down**, in DONNA.md (the manual) and in `jarvis/agents/hq.py`: her purpose, seven duties (run your day, keep the firm compliant, watch the desk and markets, protect your own trading, grow the business, think with you, keep herself honest and running), the agents behind each duty, the commands, how you can tell each one is being done, and what she never does.
- **`!mandate`** gives that answer in Discord. Her chat persona carries the same mandate, so "what can you do for me?" gets the full answer in plain chat too.
- **`!hq`** gives one view across all agents: what needs you first, then each duty in one line ("running", "partly waiting on setup", "needs a fix").
- **`!agents`** lists every agent job under its duty, showing OK, waiting for setup, failing (since when and why) or not run yet, plus when it last ran.
- **`!run <job>`** runs any agent now, for example `!run daily_wrap`. A failure is recorded the same way the scheduler records it.
- A test fails if a new scheduled job has no duty, or if the manual stops matching the mandate.

**Why:** SH asked what DONNA's mandate should be, so the question in the manual is answered fully, and for DONNA to coordinate the agents from one place.

**What you need to do:** nothing. Try `!mandate`, `!hq` and `!agents` in #donna once the update lands.

## 2026-11-07 · Admin desk: quieter alerts, inbox without Claude credit, !workflow, !diary

**What was done:**
- **The repeating "job failed" messages.** Every 5 minutes DONNA checks cTrader. Before, the first failed check sent an alert, and each new wording of the error ("unreachable", "CANT_ROUTE_REQUEST", "rate limited") counted as a new alert. Now short blips (network, timeouts, a busy or closed broker server, rate limits) say nothing unless the job has failed for an hour (`JARVIS_FAIL_GRACE_MINUTES`) with no success in between. After that you get one alert a day at most. cTrader, execution and LP checks stay silent while the FX market is closed (Friday 22:00 to Sunday 21:00 UTC), when broker servers are often down for maintenance. Real faults, like a missing setting, a refused login or a broken report, still alert on the first failure.
- **Email keeps working without Claude credit.** If the credit runs out or the key is missing, new emails are now sorted by plain rules (regulator, KYC/compliance, payments, LP, client, newsletter, sales). Urgent mail still reaches you, and "Reply: <subject>" tasks are still made. Rule-sorted emails show "[rules]" in their summary. Before, triage quietly did nothing.
- **Inbox problems speak up.** If the mailbox refuses DONNA, or every new email fails, the triage job now raises it (once a day, or "waiting for setup") instead of staying silent.
- **`!workflow [days]`** shows where your week went: email by type and sender, replies owed, tasks in vs done, overdue, how long tasks take, and meeting hours. It ends with "Streamline" suggestions taken from those numbers: filters for bulk mail, report senders to auto-load, repeating tasks to make recurring, and focus time. It doesn't need Claude.
- **`!diary [days]`** shows the week ahead: meetings, tasks due, regulatory deadlines and free slots in work hours (`JARVIS_WORK_HOURS`, default 08:00-17:00). **`!diary add <title> | YYYY-MM-DD HH:MM | 45m`** puts an event in your own calendar, and **`!diary block 12 90m`** books focus time for task 12 in the next free slot. Events have no guests, so no invitations go out, and DONNA never changes or deletes existing events.
- **Mail you already opened still counts.** Before, DONNA only looked at *unread* inbox mail, so anything you read on your phone first was never seen. With bridge version 4 she sees all new inbox mail. Mail you have opened or already answered is counted for `!workflow` but doesn't make tasks or urgent pings, and mail you replied to isn't counted as a reply owed.
- Google bridge script is now **version 4** (calendar-write action, read mail, "already answered" flag).

**Why:** SH asked how the admin side is handled (email access, workflow analysis, diary upkeep, streamlining) and why the "screenshot" alerts keep coming back. The 07 Nov screenshot showed two weekend cTrader alerts (10:04 and 10:25 local) that resolved by themselves.

**What you need to do:** for `!diary add`, `!diary block` and read mail, paste the new `google-bridge.gs` (version 4), deploy a new version, then Run **setup** once and click Allow. Steps are in DONNA.md under "Updating the bridge script". Everything else works on its own.

**Recommendation:** top up the Claude credit. Rule sorting keeps the inbox flowing, but summaries, task wording and `!draft` replies are much better with Claude.

## 2026-11-06 · cTrader "rate limited" fix

**What was done:**
- The first read of 90 days of closed trades sent 13 requests in a row. cTrader only allows a few history requests per second, so it answered "You are being rate limited" and the whole cTrader check failed.
- DONNA now sends at most 4 history requests per check (`DONNA_CTRADER_HISTORY_REQUESTS`), one second apart (`DONNA_CTRADER_HISTORY_GAP`). The 90-day backfill finishes over about four checks (20 minutes), and each check picks up where the last one stopped.
- If cTrader still says "rate limited", DONNA keeps the open positions and equity it already read, saves how far the history got, and carries on next time. No failure alert is sent for a rate limit.

**Why:** SH got a "ctrader_positions job failed: BLOCKED_PAYLOAD_TYPE" alert right after the journal update went live.

**Recommendation:** nothing to do. `!journal` fills within about 30 minutes of this update.

## 2026-11-06 · Trading journal fills itself from cTrader

**What was done:**
- The read-only cTrader connection now also reads your closed trades, not just open positions. The first run reaches back 90 days (`DONNA_CTRADER_HISTORY_DAYS`). After that, every 5-minute check picks up anything closed since the last run.
- Each closed trade goes into the same journal that statements fill: time, symbol, buy/sell, entry, exit, size, net result after swap and commission, and balance. `!journal`, the big-loss warnings, the session and symbol breakdowns and the evening personal report all use it straight away.
- It still only sends read requests (the deal list is a read). The trading-permission refusal is unchanged.

**Why:** SH asked whether statements still need uploading now that cTrader is connected. They no longer do for this account. Statements and cBot logs can still be sent in #donna, for example for another account, and a trade already read from the feed is not counted twice.

**Recommendation:** none. Type `!journal` about 30 minutes after this goes live.

## 2026-11-06 · Daily wrap and morning markets in plain words

**What was done:**
- The daily wrap's markets block is one short row per market (Price, Today, 5 days) that fits a phone without wrapping. The morning dispatch uses the same table.
- "range 0.9x ATR" is gone. Markets that swung far more than on a normal day are named in their own line, "Unusually big swings today" (the test is still today's high-low over 1.5x the 14-day average range).
- Headings are now plain: Markets at the close, Biggest moves, News (last 24 hours), Prediction track record ("58% right out of 12 calls, a coin flip gets 50%").
- The Discord title reads "Vertex 1 daily wrap" instead of "daily_wrap".

**Why:** SH's screenshot of the Fri 06 Nov wrap still showed the old single code block. That wrap was sent at 17:01 UTC, three hours before the new layout went live (20:46 UTC), so the next wrap is the first one in the new layout. This change finishes the job by replacing the remaining jargon.

**Recommendation:** none. If you prefer the old look, set `DONNA_DISCORD_STYLE=mono` on the server.
## 2026-11-06 · Send to a lead after you confirm it

**What was done:** SH chose "draft, then ask me before sending".
- `!leads send 12` shows exactly what DONNA would send, and to whom. Nothing is sent yet.
- `!leads confirm 12`, within 10 minutes, sends it from the lead-finder Telegram account within about 5 minutes and marks the lead contacted.
- Safeguards:
  - Approved leads only.
  - One first message per person, ever.
  - At most 10 a day (`DONNA_LEAD_DAILY_CAP`), spaced 1.5 to 4 minutes apart.
  - The do-not-contact list is checked before every send.
  - Trader messages are a consent request only.
- Replies come back to your private channel. A reply marks the lead "replied". STOP marks it lost and puts it on do-not-contact for good.
- Public channels and groups can't take direct messages. For those, `!leads draft 12` gives you the text to send yourself.

**Recommendation:** answer replies yourself in Telegram, and keep `!leads stats` in the weekly review.

## 2026-11-06 · Lead Finder shows what the Telegram search is doing

**What was done:** `!leads` now has a Telegram line. It says whether a search is queued, running (results in about 10 minutes) or finished, and how many channels and groups it found. If the lead monitor doesn't pick a search up, the line gives the one command that fixes it. Countries with prospects hidden for red flags now say how many, so an empty country no longer looks broken. See them with `!leads flagged`.

**Why:** SH's `!leads` showed "Nothing found yet" everywhere with no way to tell whether the search had run.

## 2026-11-06 · Lead pipeline, conversion and quality; Telegram search on demand

**What was done:**
- Each lead now moves through steps you log from Discord: `!leads 12 approve`, then `contacted`, `replied`, `meeting`, and `partner` (IB signed) or `funded` (trader deposited). `reject <why>` and `lost <why>` close it. Every step is time-stamped, and DONNA tells you the next step after each one.
- `!leads stats` (or `!leads stats 30`) shows the funnel by source (Telegram, YouTube, web, LinkedIn, your own adds): found, approved, contacted, replied, meeting, won, reply rate, win rate and average score. **Lead quality** shows how many of the prospects you reviewed were worth approving, and the average score of the ones that converted.
- `!leads run` now starts a Telegram search straight away, with results in about 10 minutes. Before this, the first search only ran once a day. The lead monitor checks with DONNA every 5 minutes, so a search also starts within 5 minutes of clearing countries.
- `!leads sources` shows when Telegram last searched.

**Why:** SH asked how to see the leads and how to track conversion and lead quality. Telegram was connected before the countries were set, so the daily search found nothing to do.

## 2026-11-06 · Countries by name; !radar runs the Lead Finder

**What was done:**
- `!radar countries` now takes names as well as codes, for example `South Africa, Zimbabwe, Nigeria, Ghana, UAE, Kenya`. Cities like Dubai also work. Anything it doesn't recognise is listed back, and nothing is wiped by a typo.
- `!radar run` and `!radar` now run and show the Lead Finder, the same as `!leads run` and `!leads`. They no longer stop at "YouTube key missing".
- With no search source switched on, the reply lists the one command for each source, Telegram (free) first.

**Why:** SH's `!radar countries South Africa, ...` was saved as "none", and `!radar run` asked for a YouTube key.

## 2026-11-06 · Lead Finder: Telegram, web and LinkedIn, one list

**What was done:**
- `!leads` is now the **Lead Finder**: one list of possible IBs and partners per cleared country, plus traders who ask for a broker in Telegram groups you're in. Each entry shows a 0-100 score, the source (YT, TG, WEB, LI), followers, last activity and the link. The old CRM backlog moved to `!crm` (`!leads crm` also works).
- **Telegram:** once a day the lead monitor uses Telegram's own search to find public trading channels and groups in your cleared countries. It reads their public name, description and member count. It doesn't join anything or message anyone.
- **Web:** a weekly open-web search (Brave Search API) finds academies, trading communities, IB websites, public t.me channels and LinkedIn **company** pages. It drops personal LinkedIn profiles, news, reference sites and regulators.
- **LinkedIn:** LinkedIn's terms forbid automated collection, so DONNA never visits it. `!leads linkedin` gives ready-made LinkedIn search links per country. You browse yourself and log anyone useful with `!leads add <link> KE <note>`.
- **YouTube:** the Partner Radar channels feed into the same list.
- **Draft-only outreach:** nothing is sent automatically any more. `!leads draft 12` writes the first message for you to check with `!review` and send yourself. For an IB it's a partnership note with the risk warning. For a trader it's a consent request only: no pitch, and STOP is honoured. The old approve-then-auto-send route is off unless `DONNA_LEAD_AUTOSEND=1` is set.
- Red-flag marketing (promised returns, trading for clients, paid signals, prop-challenge passing) is flagged and kept off the shortlist (`!leads flagged`).
- Data protection: business information only, snippets capped at 280 characters, only countries you cleared, and the do-not-contact list is respected. Never-actioned prospects are deleted after 180 days and rejected ones after 90.

**Why:** SH said the lead generator wasn't working the right way. `!leads` only showed the CRM export, which said NO DATA, and the radar searched YouTube only.

**Needs from you:**
- Clear your marketing countries if you haven't: `!radar countries ZA,MU,KE`.
- Telegram (free): get api_id and api_hash at my.telegram.org, then run `vertex1-connect telegram` and type the login code Telegram sends you.
- Web search: `vertex1-connect leads` with a Brave Search API key. Brave asks for a card but gives $5 of free credit a month, which covers this use (about 25 searches a week per country). Optional; Claude did not sign up for it.
- YouTube (free): `vertex1-connect radar`, if not done yet.

**Recommendation:** use a dedicated work Telegram number for the lead monitor, not your personal one. Record the lead finder in your marketing / data-protection register: B2B partner prospecting under legitimate interest, with the retention above.
## 2026-11-06 · cTrader Client ID paste no longer rejected

**What was done:** `vertex1-connect` now cleans pasted IDs and tokens before checking them. It removes:
- the invisible "bracketed paste" codes some terminals add on a right-click paste
- stray spaces
- a "Client ID:" label copied along with the value

If a value is still refused, the message says how many characters it got, how the Client ID starts, and which characters were unexpected.

**Why:** SH's Client ID was refused as "not an Open API Client ID", so the old ID stayed saved and cTrader kept saying the ID and Secret don't match.

## 2026-11-06 · Cleaner reports in Discord; send DONNA files, including PDFs

**What was done**
- **Reports are laid out as sections.** Every report DONNA posts (daily wrap, morning, evening, compliance and the rest) now shows each part under its own heading:
  - Tables stay lined up.
  - News and notes wrap as normal text with bullets.
  - Green, amber and red statuses show as coloured dots.
  - "!!" items get a ⚠️.
  - All the "NO DATA" lines fold into one **Not connected yet** line at the bottom, instead of filling the report.
  - To go back to the old single block, set `DONNA_DISCORD_STYLE=mono`.
- **The daily-wrap price table is compact.** It's one short row per market (close, day, 5 days, range), so it no longer wraps onto two lines. ⚠ marks a day whose range is over 1.5x normal.
- **Send DONNA files in Discord.** Drag a file into #donna, or any channel she answers in. She reads it straight away and tells you what it was:
  - cTrader trade statements (Excel **or PDF**)
  - back-office exports (Excel/CSV)
  - cBot logs
- **PDF reading.** DONNA finds the trade table in a PDF, even across pages. A PDF without a real table (a scan or a photo) gets a plain reply asking for the Excel export.
- **New `!journal` command.** Your trading analysis from the statements: net, win rate, average win vs loss, profit factor, drawdown, big losses, best and worst session and symbol, re-entries after a loss, and overtrading days.

**Why:** SH asked for reports that read better, and for a way to upload PDFs for trade analysis. The analysis existed, but files could only arrive through the server inbox or email.

**Why the wrap still shows "Not connected yet" for CRM, book and trading activity:** no Syntellicore KPI export or cTrader end-of-day/active-accounts report has reached DONNA yet. Drop those files into #donna, or schedule them to email daily, and those sections fill in by themselves.

## 2026-10-29 · Tick tasks off in the Console

**What was done:** each task in the Console now has a ✓ button. One click marks it done, the same as typing `!done 12`, and the list refreshes.

**Why:** SH couldn't see how to complete a task from the Console.

## 2026-10-28 · Uptime alerts and off-site backups

**What was done:**
- The server checks in with the Google bridge every 10 minutes. If it goes quiet for 30 minutes, you get an email from your own Google account, and another when it is back. This works even when the server is completely down.
- The nightly database backup is now also sent, encrypted, to Google Drive / DONNA backups, keeping the newest 14. The key is made on the server with `vertex1-connect backup` and kept by you.
- Bridge script **version 3** adds both. Paste it once, then run **setup**.

**Needs from you:**
- Paste bridge version 3 and run setup.
- Run `vertex1-connect backup` and save the key.
- Optionally, turn on DigitalOcean weekly backups (about 20% of the droplet price).

## 2026-10-28 · Sanctions and PEP screening

**What was done**
- The UN Consolidated List and the OFAC SDN list (with aliases) are downloaded nightly. Any extra list can be added as a CSV.
- Every client export with names (the customer list and the KYC documents) is screened with fuzzy name matching and a date-of-birth check. Strong and possible matches, and CRM-declared PEPs, open compliance cases.
- A new red risk indicator shows while matches are open.
- `!screen` checks one name before onboarding.
- Client names are never stored.
- A failed list download keeps the previous copy. If no list is loaded, the failure is flagged rather than silently screening against nothing.

**Needs from you:**
- Schedule the CRM customer list (number, names, date of birth, PEP) to your email daily.
- Decide on a PEP data source (a paid OpenSanctions licence or a vendor).

## 2026-10-28 · Marketing attribution

**What was done:**
- `!attribution` follows each lead from its source to a funded account and its deposits and revenue, by channel or by country.
- Campaign tags and IB/partner sources are grouped automatically.
- `!spend` records marketing cost, so you see cost per funded client and ROI per channel.
- There is an IB section showing revenue against rebates.
- The leads export's trading-account column, when present, is now kept so a lead can be linked to its account.

**Needs from you:**
- Add the trading-account column to the scheduled Syntellicore leads export.
- Record spend with `!spend`.

## 2026-10-28 · Regional campaign engine

**What was done:**
- `!campaign <country> ib|clients|retention` builds a full campaign for a cleared country: messages, posts, landing copy, email and a two-week plan.
- The wording is fitted to each market. Every piece carries the risk warning and firm disclosure and passes a red-flag check.
- Each campaign has a tracking tag, and `!campaign 3` counts its leads and funded clients from the CRM leads export.
- Countries that aren't cleared are refused.

**Needs from you:**
- Set `DONNA_FIRM_DISCLOSURE` to include your licence number.
- Make sure the CRM keeps the `utm_campaign` tag in the lead source, so campaigns can be measured.

## 2026-10-28 · Partner Radar

**What was done:**
- A weekly shortlist of potential IBs (trading educators, academies and communities) from YouTube, scored on audience, views, recent activity and education focus.
- Channels with red flags (promised returns, account management, signals, prop-challenge passing) are left off the shortlist and listed separately.
- The radar searches only the countries you clear with `!radar countries`.
- You approve, reject (with a reason), or mark contacted or partner. `!radar draft 12` writes a first message that includes the risk warning. DONNA never contacts anyone.

**Needs from you:** clear your countries, and add a free YouTube Data API key (`vertex1-connect radar`).

## 2026-10-28 · IB control

**What was done:**
- The CRM's IB / partner commission report is now recognised and joined to account activity.
- `!ib` shows each IB's clients, deposits, lots, rebates paid and the broker's estimated earnings from them.
- Six abuse checks become compliance cases automatically: paid more than earned, rate mismatch, rebate farming, self-referral, in-and-out with no trading, and identical deposits.
- A new risk indicator counts IBs paid more than their clients earned.
- The daily compliance report has an IB section.

**Needs from you:**
- Schedule the IB commission report to your email.
- Set each IB's agreed rate with `!ib rate IB123 6.5` so payments can be checked against it.
- Send me the report's column names, not its contents, if DONNA doesn't recognise it.

## 2026-10-28 · STR evidence pack and a better Console

**What was done**
- **STR evidence pack:** `!str 12` assembles the case, grounds for suspicion, account activity, balances, KYC, related cases and complaints, the 15-business-day deadline, the goAML checklist and the tipping-off warning, as text and PDF. The filed or not-filed decision is recorded with the FIU reference or the reason.
- **Console improvements, from your screenshots:**
  - It fits one screen: the bottom bar is always visible, and the panels and conversation scroll inside themselves. The window opens maximised.
  - A "Needs you" strip at the top lists what is switched off and why (e.g. Claude credit, the bridge script update).
  - Overdue tasks are marked in red.
  - The inbox says "sorting paused" when Claude credit is out, instead of "nothing urgent".
  - The risk panel shows only real alerts, with one line for indicators still waiting for data.
  - **Everyday questions work without Claude credit:** "what are my tasks", "how's my day", "any complaints", "how is risk", "status".
  - **Better listening:** pick the English she listens for (UK, South Africa, Kenya, Nigeria, US). If she isn't sure she heard right, she puts the words in the box for you to check instead of acting on them.
- The "bridge script needs updating" message is now treated as "waiting for you" instead of a failure, so it no longer sends repeated job-failed alerts.

## 2026-10-28 · Complaints register

**What was done:**
- A full complaints register: number, client (account number only), category and summary for each complaint.
- An acknowledgement deadline (2 days) and a final-answer deadline (42 days), both adjustable.
- Each complaint goes through acknowledge, investigate, resolve and close. Resolving requires an outcome (upheld, partly upheld or not upheld) and a root cause, and can record any redress paid.
- The complete history of each complaint is kept for the ombud or regulator file.
- Emails that read like complaints are logged automatically for you to confirm or dismiss with a reason.
- The register feeds the morning "needs you" list, two new risk indicators, reminders, the daily compliance report and `!complaint mi`.
- It works in Discord and in the DONNA Console.

**Why:** a complaints register is a FAIS-type requirement, and it was the most important missing control in the review.

## 2026-10-28 · Reports by email, the DONNA Console, and draft replies

**What was done**
- **Reports read straight from your email.** Every 30 minutes DONNA picks up cTrader and Syntellicore report attachments, loads the ones she recognises, and runs the compliance checks straight away. Anything else is deleted at once. The back-office numbers stop going STALE once the reports are scheduled to your inbox.
- **DONNA Console.** Double-click `DONNA-Console.bat` to open her animated orb, which breathes while idle, ripples while listening, swirls while thinking and pulses while speaking.
  - You can talk to her (hold the button or the space bar), and she answers out loud.
  - Live panels show today's calendar, urgent emails, open tasks and the risk indicators.
  - It is reachable only through your private SSH link to the server, never from the internet.
- **Draft replies.** `!draft 12 <note>` writes a reply to the email behind task 12 and saves it in your Gmail Drafts. DONNA never sends anything.
- **Bridge script version 2** adds both of these. Paste it once more (DONNA.md, "Updating the bridge script"). The setup check warns you while the old copy is still in place.

**Needs from you:** paste the new bridge script, schedule the reports to your email, and add Claude API credit (for talking, triage and drafts).

## 2026-10-28 · Email and calendar with no password: the Google bridge

**What was done**
- The setup proved two things: the mail is at Google (Workspace), and the right address is used. Google still refused a correctly saved app password. On company Google accounts this happens when the admin settings don't allow app passwords.
- So DONNA no longer depends on a password. A small read-only script runs inside your own Google account (`deploy/google-bridge.gs`) and hands DONNA new unread emails and calendar events.
  - DONNA holds only the link and a random key.
  - When the bridge is set up, the inbox triage, the calendar in "My day" and `!status` all use it.
  - The setup asks for it at questions 6a and 6b.
- When Google refuses an app password, the setup now points to the bridge.

**What you'll notice:** after the 5-minute set-up in DONNA.md, the connection check shows "EMAIL OK via Google bridge" and "My day" shows your calendar.

## 2026-10-28 · Email: find out who really holds the inbox; repair after old update files

**What was done**
- **The setup now checks where your work mail really lives.** A Google login can exist for simba@vertex1brokers.com even when the company's mail is hosted somewhere else, such as Microsoft 365, the web host, Zoho or GoDaddy. In that case Google's mail server refuses every password, however correct, and that matches what kept happening. `vertex1-connect` now:
  - looks up the company's mail records and prints "Mail for vertex1brokers.com is handled by …";
  - points DONNA at the right inbox server by itself;
  - stops insisting on a 16-letter Google password when the mailbox isn't Google.
- **The check shows which address it signs in as.** It prints "signing in as <address> at <server>". If question 5 was skipped and an old or wrong address was saved, you can see it straight away.
- **The server repairs itself after an old update file.** Running an old `vertex1-update8.sh` copies 23 October code over the current version, and the auto-updater could not tell. It now fingerprints the installed code, notices the change within 30 minutes, puts the current version back and tells you in Discord.

**Why:** the right Google app password was saved ("Saved: JARVIS_IMAP_PASSWORD") and was still refused, and the installer that was run was the 23 October package (8 questions, not 12).

**Recommendation:** delete every `vertex1-update*.sh` file on your PC. Updates arrive by themselves now.

## 2026-10-28 · Why Google kept refusing the email password, and stale risk numbers

**What was done**
- **The email password fix.** When Google's 16-letter app password is copied from the browser, the gaps between the four groups are often special invisible spaces (non-breaking or thin spaces), not normal ones. The setup check treated a correctly pasted password as "not an app password", skipped it, and kept the old, wrong one. DONNA then kept reporting "Google refused the app password". Now:
  - Every kind of space and invisible character is removed, and capitals are accepted, before the check.
  - A real rejection says why, without showing the password: how many characters it had, and whether it looked like a normal Google password.
  - If Google still refuses, the setup prints the three causes in order: the app password was made under a different Google account (for example a personal Gmail instead of the work address); an old DONNA entry was reused; or the normal password was changed, which cancels every app password.
- **Stale risk numbers are labelled.** Risk indicators computed from an export older than 3 days (`JARVIS_DATA_STALE_DAYS`) now show **STALE**, with the export date, instead of RED or GREEN. The morning list now says "Back-office exports are N days old – upload fresh ones". Before this, "Oldest pending KYC = 39 days" kept growing every day from the 22 October export, even if those documents had since been processed.

**Why:** SH reported Google still refusing the right password, and the morning message showed a red KRI built on a 6-day-old export.

## 2026-10-28 · What leaves the private channel, and cleaner messages

**What was done**
- **The team channel no longer carries client-level compliance detail.** The morning dispatch and daily wrap in #track-a-brokerage now show totals and counts only:
  - Not shown there anymore: account numbers, customer numbers, AML flags ("deposited and withdrew – AML review"), turnover flags, bonus-heavy accounts and the KYC re-request lists.
  - Instead, the team sees one line: "N client-level flags are with compliance".
  - The full detail stays in your private channel and in `!compliance`, `!cases` and `!leads`.
- **Empty sections collapse.** Calendar, live positions, trading journal or compliance with nothing connected yet no longer each print a NO DATA block with technical text like "POST /api/positions". The message ends with one line, "NOT SET UP YET: …", pointing to `!status`.
- **Market moves say "today so far" when the day is still open.** A move at 20:00 your time is not a close.
- **The evening message has a compliance block:** open cases, high, overdue, new today, and any red KRIs.

**Why:** SH asked what data leaves the system and how it's presented. Account-level AML suspicions in a team channel go against need-to-know and carry a tipping-off risk. Empty, technical sections made the messages look broken when they weren't.

**What you'll notice:** shorter messages with a clear "not set up yet" line, a compliance line every evening, and no client numbers in #track-a-brokerage.

## 2026-10-27 · Head-of-quant review: three accuracy fixes

**What was done**
- **Compliance cases are no longer duplicated.** While a case is open, the same rule doesn't open a second case for the same account or customer, however many days or weeks the finding repeats. Cumulative AML findings (deposit-withdraw with no trading, turnover, large deposits, rejected deals) are logged once per data month. Before this, an unresolved stop-out or KYC finding could open a fresh case every week, which inflated the case count and the MI pack.
- **The predictor only uses finished days.** It now ignores today's still-forming price bar, both when it predicts and when it scores its track record. Since the daily wrap moved to 21:00 your time, while US markets are still open, it had been scoring some predictions against part-day prices. The track record now measures what it claims to.
- **Position risk no longer mixes currencies.** If the cTrader feed can't find a conversion rate for a position (for example a yen or pound cross), that position's risk and P&L are shown in its own currency, marked "(quote currency)", and left out of the dollar totals and the open-risk %. Before this, 3,000 yen at the stop could be counted as $3,000.

**Why:** SH asked for a head-of-quant review of everything in place, with the fixes applied before finalising.

**What you'll notice:** fewer, cleaner compliance cases; predictor scores that update a day later than before (they wait for the day to close); a clear note under position risk if a pair can't be converted.

## 2026-10-24 · Weekly management pack (PDF)

**What was done**
- New `!pack` command. DONNA replies with a PDF covering the last 7 days, or `!pack 30` for 30 days. It contains: key risk indicators, compliance cases (opened, closed, time to close), open cases, the regulatory calendar for the next 30 days, business growth numbers, and the audit-trail check.
- The same pack arrives by itself every Monday morning (`DONNA_PACK_WEEKDAY`, `JARVIS_PACK_UTC_HOUR`) in your private Discord channel.
- Case subjects and client details are left out, so the pack is safe to forward to the directors.
- It doesn't use Claude, so it works without API credit.
- New free library: fpdf2. The updater installs it automatically.

**Why:** SH asked what reports DONNA can produce. A forwardable weekly pack was the top recommendation.

**Recommendation:** add your regulatory deadlines with `!oblig add` and drop the back-office exports in. Sections without data say so plainly.

## 2026-10-24 · Plain "out of credit" reply; health check in the morning digest

**What was done**
- When Claude credit runs out, DONNA no longer pastes the raw API error into chat. She says in one line that credit is used up, where to top it up, and that every `!` command still works.
- The morning digest ends with a **SYSTEM** line. It says "all connections OK", or lists exactly what's waiting on you (Claude credit, email password, cTrader). A gap can't go unnoticed for days.
- A job that fails because credit is used up now pauses like the other "waiting for setup" jobs.

**Why:** SH asked to remove the errors and blind spots. The only reply SH had seen in #donna was a raw credit error.

**Recommendation:** top up Claude credit. Most of DONNA's thinking (chat, `!ask`, drafts, reviews) depends on it.

## 2026-10-24 · Connections waiting for setup pause quietly

**What was done**
- When a connection refuses DONNA's login (email password refused, cTrader app not approved yet, cTrader token with trading permission, expired token), or there's nothing to read yet, the job now **pauses** instead of retrying every 5 to 15 minutes. One audit line, and at most one Discord message a day. It still tries every 6 hours (`JARVIS_WAIT_RETRY_HOURS`), and straight away after any `vertex1-connect` run.
- `!audit` and `!status` now list these under "Waiting for setup (paused, not broken)" instead of counting them as errors.

**Why:** SH's `!audit` showed 39 errors in under two hours, all from cTrader waiting for the new app's approval. That looked alarming and hid any real problem.

**What you'll notice:** the error count stops growing. Today's earlier entries stay, because the audit trail can't be edited. Tomorrow's count will be clean.

## 2026-10-24 · `!status`: see the running version and what's broken

**What was done**
- New Discord command `!status`. It shows which version is running, tests the Claude key with one tiny real request (so an empty credit balance shows up), and lists every job that failed in the last 24 hours with its last error.
- Typing `#help` (or `#` with any other command) now works like `!help`, instead of being sent to Claude as chat.

**Why:** SH couldn't tell whether updates had landed. The only reply in #donna was an old "credit balance too low" error, from a `#help` sent to Claude as chat.

**What you'll notice:** type `!status` in #donna any time. It works even with no Claude credit.

**Recommendation:** top up Claude credit (console.anthropic.com > Plans & Billing). `!status` will say OK once it's done.

## 2026-10-24 · New cTrader tokens always take effect

**What was done:** when you paste new cTrader tokens into `vertex1-connect`, DONNA now uses them, even if she had refreshed an older pair and saved it in her database. Before, an old refreshed pair could quietly win.

**Why:** found while helping SH reconnect cTrader. A fresh token pair has to replace whatever was there.

## 2026-10-24 · Fewer "job failed" messages; clearer cTrader hint

**What was done**
- A failing job now alerts you at most once a day for the same error, and that holds across restarts. Before, every `vertex1-connect` run restarted DONNA, and she repeated every failure.
- Jobs for things you haven't set up yet (no executions file, calendar not connected, and similar) no longer send alerts. They're still recorded in the audit log (`!audit`).
- When cTrader says "wrong clientSecret", `vertex1-connect` now shows the first characters of the saved Client ID and the lengths of both values, so you can compare them with the Credentials page without showing the Secret.

**Why:** SH was getting a flood of red messages for problems that were already known or simply not set up.

**Recommendations**
- Re-enter the cTrader Client ID **and** Secret together (`vertex1-connect ctrader`, questions 9 and 10).

## 2026-10-24 · Security, audit trail and nightly backups (roadmap step 6, start of step 7)

**What was done**
- Client names, emails, phone numbers, addresses, dates of birth and ID or bank numbers are masked before tool results go to Claude. Client ids and figures still pass, so answers stay useful.
- The audit log is now tamper-evident. Each entry is chained to the previous one with a SHA-256 fingerprint, so an edited or deleted entry shows up.
- New `!audit` command: today's activity, the last error, and "AUDIT TRAIL: INTACT" or where it broke.
- Nightly backups of all databases at 01:30 UTC, with 14 days kept on the server.

**Why:** as a compliance officer you need to show what the assistant did, prove the record wasn't changed, and keep client data away from outside services. Before this, a lost server meant lost data.

**What you'll notice:** nothing day to day. Try `!audit`.

**Recommendations**
- Backups currently live on the same server. For real safety, turn on DigitalOcean's droplet backups (paid, about 20% of the droplet price) or tell me where an off-site copy can go. I won't sign up for anything paid without your OK.
- Make the GitHub repository private (still recommended).
- Step 5 (trading guardrails and the personal-account-dealing check) needs your firm's PAD policy: the restricted list, the holding period and the pre-clearance rule. Paste or upload the policy when you have it.

## 2026-10-24 · Daytime heads-ups (roadmap step 4)

**What was done**
- Every 15 minutes DONNA checks for things that shouldn't wait for the evening, and tells you once in your private channel:
  - a big market move (range 1.5x a normal day);
  - a regulatory obligation due within 2 days, or a compliance case due today or tomorrow;
  - new leads still unassigned after 2 hours;
  - a crashed or silent cBot;
  - a live position without a stop, or the daily-loss limit hit.
- Each one is sent once, even across restarts. One broken data source can't silence the others.

**Why:** roadmap step 4. DONNA should speak up when it matters, not only at 8am and 8pm.

**What you'll notice:** occasional "heads-up" messages during the day. If they're too frequent, raise `DONNA_MOVE_ATR` (for example to 2) in the settings file.

**Recommendations**
- Load your regulatory calendar so the deadline warnings have something to watch: `!oblig add FSCA quarterly return | 2026-10-31 | quarterly`, one line per obligation.
- Position heads-ups start working once the cTrader Secret is fixed.

## 2026-10-24 · Growth co-pilot (roadmap step 3)

**What was done**
- A weekly growth review every Monday at 05:00 UTC (09:00 your time) in your private channel, and on demand with `!growth`. It covers leads, conversion, sources and IBs, and the daily KPI trend, from the Syntellicore exports.
- Each review proposes one experiment, with a target on a number DONNA measures herself. `!exp start <n>` starts it and records the baseline. When it ends, DONNA marks it won or lost from the newest export.
- New commands: `!growth`, `!exp`, `!exp start <n>`, `!exp stop <n>`.

**Why:** roadmap step 3. Growth ideas get judged on numbers instead of memory, one at a time.

**What you'll notice:** a "GROWTH REVIEW" message on Mondays. Until a leads export is uploaded it says NO DATA, and it costs nothing because Claude isn't called.

**Recommendations**
- Upload the Syntellicore leads/customers export at least weekly (daily is better). Every number here comes from it.
- Start at most one experiment at a time, so you know what caused a change.
- Client names and ids never go to Claude from this feature, only counts and source names.

## 2026-10-23 · Hands-off updates and shorter setup

**What was done**
- The server now updates itself: every 30 minutes it installs the newest version, but only after the automatic tests have passed on GitHub. If a service doesn't come back up it returns to the previous version by itself.
- DONNA posts one line in your private channel after each update, or explains why one wasn't installed.
- Automatic tests now run on GitHub for every change (they gate the updates above).
- `vertex1-connect` can ask about one thing only: `vertex1-connect ctrader`, `email`, `calendar` or `discord`.
- `vertex1-connect` removes lines in the settings file that aren't settings (like the stray Discord ID from earlier), which stopped the file loading cleanly.

**Why:** so you never have to copy files to the server again, and fixing one setting doesn't mean pressing Enter through twelve questions.

**What you'll notice:** "Updated to ..." messages in `#track-b-personal`. Nothing else changes.

**Needs you, once:** paste one command on the server (Claude will give it to you) to switch on hands-off updates.

**Recommendations**
- Make the GitHub repository private. For a brokerage, the code (strategy logic, compliance checks) shouldn't be public. Updates keep working with a read-only token; see DONNA.md, "Hands-off updates".
- cTrader: the check said "wrong clientSecret". Run `vertex1-connect ctrader`, press Enter at every question except 10, and paste the Secret from the Vertex Acc Monitor app's Credentials page.
- Email: the saved Google app password is rejected. Make a new one at myaccount.google.com/apppasswords while signed in as your work address, check IMAP is on, then run `vertex1-connect email`.
- The Anthropic key you pasted in chat on 2026-10-23 should be deleted at console.anthropic.com → API Keys, if you haven't already.
