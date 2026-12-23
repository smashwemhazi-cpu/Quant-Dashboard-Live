// Index pullback sleeve: daily mean reversion on MANY index CFDs from ONE cBot instance.
// Research: fund/research/mr_lab.py, docs/INDEX_PULLBACK.md (rule declared before testing; not optimised).
//
// Why one instance, many markets: the edge per trade is small (about +0.04 R after costs in the
// 2001-2026 test), so the sleeve earns from breadth: ~14 indices x ~8 trades a year each. One
// instance sees every open position, so the portfolio limits below (max open, total open risk)
// are enforced across markets. Attach it to any chart; it loads each market's data itself.
//
// Rule (evaluated once per market at that market's CASH close, on a session bar rebuilt from
// M15 bars between the cash open and close in the exchange's own time zone - DST-safe)
//   * Setup   : RSI(2) of session closes < `RSI Entry Below` (10).
//   * Regime  : session close > broker daily close `Momentum Sessions` (252) bars ago (sign of the
//               12-month return; no moving average). 0 = off.
//   * Entry   : market order at the cash close, slippage capped.
//   * Stop    : hard server-side stop `Stop (x ATR)` (3) x ATR(10) of session bars, set with the order.
//   * Exit    : at a later cash close, when the close is above the previous session's high
//               (`Exit` = PrevHigh), or after `Max Hold (sessions)` (10).
//   * One position per market; no re-entry on the session it exited.
//
// Risk (all parameters)
//   * Size = equity x Risk % x firm multiplier / (stop + spread), rounded DOWN to the volume step.
//     If that is below the broker's minimum, the minimum is used only when it risks <= `Max Risk %
//     if Min Lot Forced`; otherwise the signal is skipped and the log says what equity it needs.
//   * Portfolio: `Max Open Positions` and `Max Open Risk %` (sum of stop risk of open positions):
//     index sell-offs are correlated, these caps are the real risk control.
//   * Drawdown breaker from a persisted equity peak; optional weekly loss limit in R.
//   * Optional trailing stop after `Trail Start (R)` (off by default: the research exit is the
//     signal; a trail was not part of the tested rule).
//   * Spread filter and slippage cap as % of ATR (symbol-independent), quote validation,
//     connection check, stale-data check, naked-position guard, exit retries.
//
// Firm controls (live only): firm state file (VIX regime multiplier for archetype index_reversion,
// news blackouts 15 min before to 120 min after high-impact releases). Missing/stale => no NEW
// entries (exits are never blocked). Needs AccessRights.FullAccess to read the file.
//
// Logging: EVAL line per market per session (why it did or did not trade), a sizing table at
// start, and a PBLOG line per closed trade (R multiple, sessions held, exit reason).

using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using cAlgo.API;
using cAlgo.API.Internals;

namespace cAlgo.Robots
{
    public enum PullbackExit { PrevHigh, UpClose, Rsi70 }

    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.FullAccess)]
    public class IndexPullbackBot : Robot
    {
        // Printed as the first log line, so a log always shows which version of this file was built and run.
        private const string CodeVersion = "2026-12-21 (news: per-currency manual list, retry after blackout)";

        // Each market: symbol aliases (first one the broker has is used) | time zone | cash open-close [| news currencies]
        private const string DefaultMarkets =
            "US500/US 500/SPX500/US500.cash|America/New_York|09:30-16:00|USD;" +
            "USTEC/NAS100/US TECH 100/US100/NAS100.cash|America/New_York|09:30-16:00|USD;" +
            "US30/US 30/DJ30/US30.cash|America/New_York|09:30-16:00|USD;" +
            "US2000/RUSSELL 2000/US2000.cash|America/New_York|09:30-16:00|USD;" +
            "GER40/DE40/GERMANY 40/DAX40/GER40.cash|Europe/Berlin|09:00-17:30|EUR;" +
            "UK100/UK 100/FTSE100/UK100.cash|Europe/London|08:00-16:30|GBP;" +
            "STOXX50/EU50/EU STOCKS 50/EUSTX50|Europe/Berlin|09:00-17:30|EUR;" +
            "F40/FRA40/FRANCE 40|Europe/Paris|09:00-17:30|EUR;" +
            "ES35/ESP35/SPAIN 35|Europe/Madrid|09:00-17:30|EUR;" +
            "NETH25/NL25/NETHERLANDS 25|Europe/Amsterdam|09:00-17:30|EUR;" +
            "CH20/SWI20/SWITZERLAND 20/SMI20|Europe/Zurich|09:00-17:30|CHF;" +
            "JP225/JPN225/JAPAN 225|Asia/Tokyo|09:00-15:30|JPY;" +
            "HK50/HONG KONG 50|Asia/Hong_Kong|09:30-16:00|HKD;" +
            "AUS200/AUSTRALIA 200|Australia/Sydney|10:00-16:00|AUD";

        // ---------- Markets ----------
        [Parameter("Markets (aliases|tz|open-close|ccy;...)", DefaultValue = DefaultMarkets, Group = "Markets")]
        public string MarketsSpec { get; set; }

        [Parameter("Evaluation Window (min after close)", DefaultValue = 120, MinValue = 5, Group = "Markets")]
        public int EvalWindowMinutes { get; set; }

        [Parameter("Session History (days)", DefaultValue = 90, MinValue = 30, Group = "Markets")]
        public int HistoryDays { get; set; }

        // ---------- Rule (declared before testing: changing these re-opens selection risk) ----------
        [Parameter("RSI Period", DefaultValue = 2, MinValue = 2, MaxValue = 14, Group = "Rule")]
        public int RsiPeriod { get; set; }

        [Parameter("RSI Entry Below", DefaultValue = 10, MinValue = 1, MaxValue = 50, Group = "Rule")]
        public double RsiEntryBelow { get; set; }

        [Parameter("Momentum Sessions (0 = off)", DefaultValue = 252, MinValue = 0, Group = "Rule")]
        public int MomentumSessions { get; set; }

        [Parameter("Exit", DefaultValue = PullbackExit.PrevHigh, Group = "Rule")]
        public PullbackExit ExitMode { get; set; }

        [Parameter("Max Hold (sessions)", DefaultValue = 10, MinValue = 1, Group = "Rule")]
        public int MaxHoldSessions { get; set; }

        [Parameter("ATR Period (sessions)", DefaultValue = 10, MinValue = 2, Group = "Rule")]
        public int AtrPeriod { get; set; }

        [Parameter("Stop (x ATR)", DefaultValue = 3.0, MinValue = 0.5, Group = "Rule")]
        public double StopAtr { get; set; }

        // ---------- Risk ----------
        [Parameter("Risk % per Trade", DefaultValue = 0.5, MinValue = 0.01, MaxValue = 5, Group = "Risk")]
        public double RiskPercent { get; set; }

        [Parameter("Max Risk % if Min Lot Forced", DefaultValue = 1.0, MinValue = 0.01, MaxValue = 5, Group = "Risk")]
        public double MaxRiskPercent { get; set; }

        [Parameter("Max Open Positions", DefaultValue = 6, MinValue = 1, Group = "Risk")]
        public int MaxOpenPositions { get; set; }

        [Parameter("Max Open Risk %", DefaultValue = 3.0, MinValue = 0.1, Group = "Risk")]
        public double MaxOpenRiskPercent { get; set; }

        [Parameter("Max Drawdown from Peak % (0 = off)", DefaultValue = 25, MinValue = 0, MaxValue = 90, Group = "Risk")]
        public double MaxDrawdownPct { get; set; }

        [Parameter("Reset Drawdown Peak On Start", DefaultValue = false, Group = "Risk")]
        public bool ResetPeakOnStart { get; set; }

        [Parameter("Weekly Loss Limit (R, 0 = off)", DefaultValue = 0, MinValue = 0, Group = "Risk")]
        public double WeeklyLossLimitR { get; set; }

        [Parameter("Trail Start (R, 0 = off)", DefaultValue = 0, MinValue = 0, Group = "Risk")]
        public double TrailStartR { get; set; }

        [Parameter("Trail Distance (x ATR)", DefaultValue = 2.0, MinValue = 0.2, Group = "Risk")]
        public double TrailAtr { get; set; }

        // ---------- Execution ----------
        [Parameter("Max Spread (% of ATR)", DefaultValue = 10, MinValue = 0, Group = "Execution")]
        public double MaxSpreadAtrPct { get; set; }

        [Parameter("Max Slippage (% of ATR)", DefaultValue = 5, MinValue = 0.1, Group = "Execution")]
        public double MaxSlippageAtrPct { get; set; }

        [Parameter("Shadow Trades Too Small To Size", DefaultValue = true, Group = "Execution")]
        public bool ShadowSkipped { get; set; }

        [Parameter("Preload Execution Data (backtest)", DefaultValue = true, Group = "Execution")]
        public bool PreloadExecutionData { get; set; }

        [Parameter("Label", DefaultValue = "PULLBACK-IDX", Group = "Execution")]
        public string BotLabel { get; set; }

        // ---------- Firm controls / news ----------
        [Parameter("Use Firm State (live)", DefaultValue = false, Group = "Firm")]
        public bool UseFirmState { get; set; }

        [Parameter("Firm State File", DefaultValue = "C:\\Fund\\firm_state.json", Group = "Firm")]
        public string FirmStateFile { get; set; }

        [Parameter("Max Firm State Age (h)", DefaultValue = 30, MinValue = 1, Group = "Firm")]
        public int MaxFirmStateAgeHours { get; set; }

        [Parameter("Global News Currencies", DefaultValue = "USD", Group = "Firm")]
        public string GlobalNewsCurrencies { get; set; }

        // The fund's rule: no entry from 15 min before to 2 hours after a high-impact release. Live, an entry
        // is refused unless a news source is active: Use Firm State, or at least one Manual Blackout that has
        // not yet passed (so a forgotten, out-of-date list does not count). Backtests are not affected.
        [Parameter("Require News Source (live)", DefaultValue = true, Group = "Firm")]
        public bool RequireNewsSource { get; set; }

        // Each entry is "yyyy-MM-dd HH:mm" (blocks every market) or "yyyy-MM-dd HH:mm USD" / "... EUR,GBP" (blocks the
        // markets whose ccy is listed, plus Global News Currencies). `python -m fund.econ_calendar --paste` prints it,
        // and DONNA sends it on Sundays.
        [Parameter("Manual Blackouts UTC (yyyy-MM-dd HH:mm [CCY];...)", DefaultValue = "", Group = "Firm")]
        public string ManualBlackoutsUtc { get; set; }

        // The manual list keeps counting as a news source this long after its last release's blackout ends, so the
        // list pasted on Sunday still covers Friday's closes and the weekend. Only applies without Use Firm State.
        [Parameter("Manual List Grace (h)", DefaultValue = 72, MinValue = 0, Group = "Firm")]
        public int ManualListGraceHours { get; set; }

        // A setup blocked by a news blackout is retried on each 15-minute bar until the blackout ends, within the
        // Evaluation Window. Off: the session's setup is skipped, as before.
        [Parameter("Retry After News Blackout", DefaultValue = true, Group = "Firm")]
        public bool RetryAfterNews { get; set; }

        [Parameter("Blackout Before (min)", DefaultValue = 15, MinValue = 0, Group = "Firm")]
        public int BlackoutBeforeMinutes { get; set; }

        [Parameter("Blackout After (min)", DefaultValue = 120, MinValue = 0, Group = "Firm")]
        public int BlackoutAfterMinutes { get; set; }

        private const string CommentPrefix = "PB";
        private const string Archetype = "index_reversion";

        private sealed class SessionBar
        {
            public DateTime Date;
            public double O, H, L, C;
        }

        private sealed class Market
        {
            public string Name, SymbolName;
            public Symbol Sym;
            public TimeZoneInfo Tz;
            public TimeSpan Open, Close;
            public HashSet<string> NewsCcy;
            public Bars M15, Daily;
            public int Processed = -1;                      // last M15 index aggregated
            public DateTime CurDate = DateTime.MinValue;
            public SessionBar Cur;
            public bool CurPushed;
            public readonly List<SessionBar> Sessions = new List<SessionBar>();
            public DateTime LastEvaluated = DateTime.MinValue; // session date already handled
            public bool EntryPending, ExitPending;
            public bool NewsRetry;                          // last session's setup waits for a news blackout to end
        }

        private class Blackout { public DateTime StartUtc, EndUtc; public string[] Currencies; public string[] Symbols; public string Title; }

        private class FirmState
        {
            public DateTime AsOfUtc;
            public string Regime;
            public Dictionary<string, double> Multipliers = new Dictionary<string, double>();
            public List<Blackout> Blackouts = new List<Blackout>();
        }

        private readonly List<Market> _markets = new List<Market>();
        private HashSet<string> _available;                 // every symbol name the broker lists
        private readonly Dictionary<string, int> _stats = new Dictionary<string, int>();

        // Shadow trades: setups the account is too small to size are followed on paper, in R, with
        // the same entry, stop and exit rules (stop checked on session bars: an approximation that
        // ignores overnight CFD moves). They never touch the account and do not count toward caps.
        private sealed class Shadow { public DateTime EntryDate; public double Entry, Stop, R, CostR; }
        private readonly Dictionary<string, Shadow> _shadow = new Dictionary<string, Shadow>();
        private readonly List<double> _shadowR = new List<double>();
        private sealed class ManualEvent
        {
            public DateTime Time;
            public HashSet<string> Ccy;                     // null: blocks every market
        }

        private List<ManualEvent> _manualEvents = new List<ManualEvent>();
        private HashSet<string> _globalCcy;
        private FirmState _firm;
        private DateTime _firmLoadedAt = DateTime.MinValue, _lastFirmWarn = DateTime.MinValue;
        private double _peakEquity, _savedPeak = double.MinValue;
        private bool _breakerTripped;

        // ======================================================================================
        protected override void OnStart()
        {
            Print("IndexPullbackBot code version {0}", CodeVersion);
            _manualEvents = ParseEvents(ManualBlackoutsUtc);
            _globalCcy = new HashSet<string>(SplitList(GlobalNewsCurrencies).Select(x => x.ToUpperInvariant()));
            // Read the broker's symbol list once: probing names with GetSymbol logs an error per miss.
            _available = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 0; i < Symbols.Count; i++)
                _available.Add(Symbols[i]);
            foreach (var spec in (MarketsSpec ?? "").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                var m = ParseMarket(spec.Trim());
                if (m != null)
                    _markets.Add(m);
            }
            if (_markets.Count == 0)
            {
                Print("FATAL: none of the configured markets exists on this broker. Check the symbol names in Markets.");
                Stop();
                return;
            }
            if (IsBacktesting && PreloadExecutionData)
                PreloadForExecution();
            foreach (var m in _markets)
                LoadHistory(m);

            _peakEquity = ResetPeakOnStart ? Account.Equity : Math.Max(Account.Equity, ReadPeak());
            SavePeak(_peakEquity);
            Positions.Closed += OnPositionClosed;
            Server.Disconnected += () => Print("Disconnected - no new orders until reconnected.");
            Server.Connected += () => Print("Reconnected.");

            Print("IndexPullbackBot | {0} markets | RSI({1}) < {2} | momentum {3} | exit {4} | max hold {5} | stop {6} x ATR({7}) | " +
                  "risk {8}% (cap {9}% if min lot forced) | max open {10} / {11}% | firm state {12}",
                _markets.Count, RsiPeriod, RsiEntryBelow, MomentumSessions, ExitMode, MaxHoldSessions, StopAtr, AtrPeriod,
                RiskPercent, MaxRiskPercent, MaxOpenPositions, MaxOpenRiskPercent, UseFirmState && !IsBacktesting ? FirmStateFile : "off");
            PrintSizingTable();
            if (!IsBacktesting && _manualEvents.Count > 0)
                Print("NEWS: {0} manual blackouts, last {1:yyyy-MM-dd HH:mm} UTC; the list counts until {2:yyyy-MM-dd HH:mm} UTC.",
                    _manualEvents.Count, _manualEvents.Max(e => e.Time),
                    _manualEvents.Max(e => e.Time) + TimeSpan.FromMinutes(BlackoutAfterMinutes) + TimeSpan.FromHours(ManualListGraceHours));
            if (!IsBacktesting && !HasNewsSource(Server.Time))
                Print(RequireNewsSource
                    ? "NEWS: no news source is active, so live entries are refused until you add this week's high-impact release times to Manual Blackouts UTC or turn on Use Firm State."
                    : "WARNING: no news source and Require News Source is off: the 2-hours-after-release rule is NOT enforced.");
            // Each market is evaluated on ITS OWN 15-minute bar event (the bar that opens at the cash close
            // completes the session), and orders are sent from that event. No timer: a market order sent
            // from a timer handler was aborted by timeout in a cTrader 5.10 multi-symbol backtest.
            foreach (var m in _markets)
            {
                var mk = m;
                mk.M15.BarOpened += args => Evaluate(mk);
                mk.Sym.Tick += args => { if (TrailStartR > 0) TrailPositions(mk); };
            }
        }


        protected override void OnError(Error error)
        {
            Print("Trade operation error: {0}", error.Code);
        }

        protected override void OnStop()
        {
            Print("Stats: {0}", string.Join(", ", _stats.OrderBy(k => k.Key).Select(k => k.Key + "=" + k.Value)));
            var real = History.Where(t => t.Label == BotLabel).GroupBy(t => t.PositionId).Select(g => g.Sum(t => t.NetProfit)).ToList();
            Print("REAL trades: {0} | net {1:F2} | winners {2}", real.Count, real.Sum(), real.Count(x => x > 0));
            if (_shadowR.Count > 0)
                Print(string.Format(CultureInfo.InvariantCulture,
                    "SHADOW trades (too small to size at this equity, followed on paper): {0} | mean R {1:+0.000;-0.000} | win {2:P0} | sum R {3:+0.0;-0.0} | still open {4}",
                    _shadowR.Count, _shadowR.Average(), _shadowR.Count(x => x > 0) / (double)_shadowR.Count, _shadowR.Sum(), _shadow.Count));
            else if (ShadowSkipped)
                Print("SHADOW trades: none closed.");
        }

        // ======================================================================================
        // Backtest data. cTrader loads a symbol's 1-minute execution data, and the currency pair that
        // converts its P&L into the account currency, the first time an order needs them. Done inside
        // the first order on a non-chart symbol, that download can exceed the cBot timeout ("aborted by
        // timeout" at the first JAPAN 225 order, EUR account). Requesting them here, at start, makes the
        // backtester load them in its loading phase instead.
        private void PreloadForExecution()
        {
            var acc = Account.Asset != null ? Account.Asset.Name : null;
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var m in _markets)
            {
                names.Add(m.SymbolName);
                var q = m.Sym.QuoteAsset != null ? m.Sym.QuoteAsset.Name : null;
                if (string.IsNullOrEmpty(acc) || string.IsNullOrEmpty(q) || string.Equals(q, acc, StringComparison.OrdinalIgnoreCase))
                    continue;
                string direct = FirstAvailable(acc + q, q + acc);
                if (direct != null) { names.Add(direct); continue; }
                foreach (var leg in new[] { FirstAvailable(q + "USD", "USD" + q), FirstAvailable(acc + "USD", "USD" + acc) })
                    if (leg != null) names.Add(leg);
            }
            foreach (var n in names)
            {
                try
                {
                    var s = Symbols.GetSymbol(n);
                    var b = MarketData.GetBars(TimeFrame.Minute, n);
                    Print("Preloaded {0}: {1} one-minute bars, quote {2}.", n, b.Count, s != null && s.QuoteAsset != null ? s.QuoteAsset.Name : "?");
                }
                catch (Exception e) { Print("Preload of {0} failed ({1}); if the first order on it times out, run the backtest again.", n, e.Message); }
            }
        }

        private string FirstAvailable(params string[] candidates)
        {
            return candidates.FirstOrDefault(c => _available.Contains(c));
        }

        // ======================================================================================
        // Session bars
        private void LoadHistory(Market m)
        {
            var need = Server.Time.AddDays(-HistoryDays);
            for (int i = 0; i < 60 && m.M15.Count > 0 && m.M15.OpenTimes[0] > need; i++)
                if (m.M15.LoadMoreHistory() <= 0)
                    break;
            for (int i = 0; i < 40 && m.Daily.Count < MomentumSessions + 5; i++)
                if (m.Daily.LoadMoreHistory() <= 0)
                    break;
            UpdateSessions(m);
            if (m.Sessions.Count < Math.Max(AtrPeriod + 1, 20))
                Print("WARNING {0}: only {1} completed sessions in history; it waits until there are enough.", m.Name, m.Sessions.Count);
        }

        private void UpdateSessions(Market m)
        {
            var bars = m.M15;
            int lastClosed = bars.Count - 2;                // the last bar is still forming
            for (int i = m.Processed + 1; i <= lastClosed; i++)
            {
                var local = ToLocal(bars.OpenTimes[i], m.Tz);
                var tod = local.TimeOfDay;
                if (m.Cur != null && !m.CurPushed && (local.Date > m.CurDate || tod >= m.Close))
                    PushSession(m);
                if (local.DayOfWeek == DayOfWeek.Saturday || local.DayOfWeek == DayOfWeek.Sunday)
                    continue;
                if (tod < m.Open || tod >= m.Close)
                    continue;
                if (m.Cur == null || local.Date != m.CurDate)
                {
                    m.Cur = new SessionBar { Date = local.Date, O = bars.OpenPrices[i], H = bars.HighPrices[i], L = bars.LowPrices[i], C = bars.ClosePrices[i] };
                    m.CurDate = local.Date;
                    m.CurPushed = false;
                }
                else
                {
                    m.Cur.H = Math.Max(m.Cur.H, bars.HighPrices[i]);
                    m.Cur.L = Math.Min(m.Cur.L, bars.LowPrices[i]);
                    m.Cur.C = bars.ClosePrices[i];
                }
            }
            m.Processed = Math.Max(m.Processed, lastClosed);
            // The forming bar opening at/after the close proves the last in-session bar is complete.
            if (m.Cur != null && !m.CurPushed && bars.Count > 0)
            {
                var lastLocal = ToLocal(bars.OpenTimes.LastValue, m.Tz);
                if (lastLocal.Date > m.CurDate || (lastLocal.Date == m.CurDate && lastLocal.TimeOfDay >= m.Close))
                    PushSession(m);
            }
        }

        private static void PushSession(Market m)
        {
            m.Sessions.Add(m.Cur);
            m.CurPushed = true;
            if (m.Sessions.Count > 400)
                m.Sessions.RemoveRange(0, m.Sessions.Count - 400);
        }

        // ======================================================================================
        // Evaluation at each market's cash close
        private void Evaluate(Market m)
        {
            UpdatePeak();
            try { EvaluateMarket(m); }
            catch (Exception e) { Print("ERROR {0}: {1}", m.Name, e.Message); }
        }

        private void EvaluateMarket(Market m)
        {
            UpdateSessions(m);
            if (m.Sessions.Count == 0)
                return;
            var s = m.Sessions[m.Sessions.Count - 1];
            if (s.Date <= m.LastEvaluated && !m.ExitPending && !m.NewsRetry)
                return;
            var nowLocal = ToLocal(Server.Time, m.Tz);
            var closeLocal = s.Date + m.Close;
            if (nowLocal < closeLocal)
                return;
            if ((nowLocal - closeLocal).TotalMinutes > EvalWindowMinutes)
            {
                if (s.Date > m.LastEvaluated)
                {
                    m.LastEvaluated = s.Date;
                    Note(m, s, "late (session completed outside the evaluation window: no action)");
                }
                else if (m.NewsRetry)
                {
                    Note(m, s, "SETUP skipped: the news blackout lasted past the evaluation window");
                    Count("skip_newsLate");
                }
                m.ExitPending = false;
                m.NewsRetry = false;
                return;
            }

            int n = m.Sessions.Count;
            if (n < Math.Max(AtrPeriod + 1, 20))
            {
                m.LastEvaluated = s.Date;
                Note(m, s, "warming up (" + n + " sessions)");
                return;
            }
            double atr = Atr(m.Sessions, AtrPeriod);
            double rsi = Rsi(m.Sessions, RsiPeriod);
            var prev = m.Sessions[n - 2];

            // ---- 1. Exits on open positions of this market (never blocked by filters)
            var open = Positions.FindAll(BotLabel, m.SymbolName);
            bool exitedNow = false;
            foreach (var p in open)
            {
                int held = m.Sessions.Count(x => x.Date > ToLocal(p.EntryTime, m.Tz).Date);
                bool signal = ExitMode == PullbackExit.PrevHigh ? s.C > prev.H
                    : ExitMode == PullbackExit.UpClose ? s.C > prev.C
                    : rsi > 70;
                if (signal || held >= MaxHoldSessions)
                {
                    exitedNow = true;
                    m.ExitPending = true;
                    string why = signal ? "exit signal" : "max hold";
                    var pos = p;
                    ClosePositionAsync(pos, r =>
                    {
                        if (r != null && r.IsSuccessful)
                        {
                            m.ExitPending = false;
                            Print("EXIT {0} {1}: {2} after {3} sessions.", m.Name, pos.Id, why, held);
                        }
                        else
                            Print("CRITICAL {0}: close of {1} failed ({2}); retrying on the next 15-minute bar until the window ends.",
                                m.Name, pos.Id, r == null ? "no result" : r.Error.ToString());
                    });
                }
            }
            if (open.Length == 0)
                m.ExitPending = false;
            bool retry = m.NewsRetry && s.Date <= m.LastEvaluated;   // same session: re-check a news-blocked setup
            m.NewsRetry = false;
            if (s.Date <= m.LastEvaluated && !retry)
                return;                                     // only the exit retry was pending
            m.LastEvaluated = s.Date;
            bool shadowExited = !retry && UpdateShadow(m, s, prev, rsi);

            // ---- 2. Entry
            if (open.Length > 0) { Note(m, s, string.Format(CultureInfo.InvariantCulture, "holding (close {0}, prev high {1}, RSI {2:F1})", s.C, prev.H, rsi)); return; }
            if (exitedNow || shadowExited || ClosedOnSession(m, s.Date)) { Note(m, s, "exited this session: no re-entry"); return; }
            if (_shadow.ContainsKey(m.Name)) { Note(m, s, "shadow position open"); return; }

            bool setup = rsi < RsiEntryBelow;
            double mom = Momentum(m, s.C);
            bool regime = MomentumSessions == 0 || (!double.IsNaN(mom) && mom > 0);
            string ind = string.Format(CultureInfo.InvariantCulture, "close {0} RSI {1:F1} mom {2} ATR {3}", s.C, rsi,
                double.IsNaN(mom) ? "n/a" : (mom * 100).ToString("F1", CultureInfo.InvariantCulture) + "%", atr.ToString("G6", CultureInfo.InvariantCulture));
            if (!setup) { Note(m, s, ind + " -> no setup"); Count("eval_noSetup"); return; }
            if (!regime && double.IsNaN(mom))
            {
                Note(m, s, ind + " -> setup, but only " + m.Daily.Count + " daily bars loaded (momentum needs " + (MomentumSessions + 1) + "): waiting for history");
                Count("skip_noHistory");
                return;
            }
            if (!regime) { Note(m, s, ind + " -> setup but momentum filter is off-side"); Count("skip_regime"); return; }

            string block = EntryBlock(m, atr);
            if (block != null)
            {
                if (RetryAfterNews && block.StartsWith("news "))
                {
                    m.NewsRetry = true;                     // same setup, re-checked on the next 15-minute bar
                    if (!retry)
                    {
                        Note(m, s, ind + " -> SETUP waiting: " + block + " (retried each 15 min within the evaluation window)");
                        Count("wait_news");
                    }
                    return;
                }
                Note(m, s, ind + " -> SETUP blocked: " + block);
                Count("skip_" + block.Split(' ')[0]);
                return;
            }
            if (retry)
                Note(m, s, "news blackout over: entering the waiting setup at the current price");

            double stopDist = StopAtr * atr;
            double stopPips = stopDist / m.Sym.PipSize;
            double spreadPips = (m.Sym.Ask - m.Sym.Bid) / m.Sym.PipSize;
            double mult = FirmMultiplier();
            double volume = Size(m, stopPips + spreadPips, mult, out string sizeWhy);
            if (volume <= 0)
            {
                Count("skip_size");
                if (ShadowSkipped && m.Sym.Ask > 0)
                {
                    _shadow[m.Name] = new Shadow { EntryDate = s.Date, Entry = m.Sym.Ask, Stop = m.Sym.Ask - stopDist, R = stopDist,
                        CostR = (m.Sym.Ask - m.Sym.Bid) / stopDist };
                    Note(m, s, ind + " -> SHADOW BUY @ " + m.Sym.Ask.ToString(CultureInfo.InvariantCulture) + " (" + sizeWhy + ")");
                }
                else
                    Note(m, s, ind + " -> SETUP skipped: " + sizeWhy);
                return;
            }

            double newRisk = volume * (stopPips + spreadPips) * m.Sym.PipValue;
            double openRisk = OpenRiskMoney();
            if (openRisk + newRisk > Account.Equity * MaxOpenRiskPercent / 100.0)
            {
                Note(m, s, string.Format(CultureInfo.InvariantCulture, "{0} -> SETUP skipped: open risk {1:F2} + {2:F2} > {3}% of equity", ind, openRisk, newRisk, MaxOpenRiskPercent));
                Count("skip_openRisk");
                return;
            }

            double slipPips = Math.Max(1, MaxSlippageAtrPct / 100.0 * atr / m.Sym.PipSize);
            string comment = string.Format(CultureInfo.InvariantCulture, "{0}|R={1:F8}|V={2:F2}", CommentPrefix, stopDist, volume);
            double refPrice = m.Sym.Ask;
            m.EntryPending = true;
            Note(m, s, string.Format(CultureInfo.InvariantCulture, "{0} -> BUY {1} units, stop {2:F1} pips, risk {3:F2} ({4:F2}%)",
                ind, volume, stopPips, newRisk, newRisk / Account.Equity * 100));
            ExecuteMarketRangeOrderAsync(TradeType.Buy, m.SymbolName, volume, slipPips, refPrice, BotLabel, stopPips, null, comment,
                r => OnEntry(m, r, stopDist, refPrice));
        }

        private void OnEntry(Market m, TradeResult r, double stopDist, double refPrice)
        {
            m.EntryPending = false;
            if (r == null || !r.IsSuccessful || r.Position == null)
            {
                Count("entryFailed");
                Print("ENTRY FAILED {0}: {1}", m.Name, r == null ? "no result" : r.Error.ToString());
                return;
            }
            Count("taken");
            var p = r.Position;
            Print("FILLED {0} {1} units @ {2} (slippage {3:F1} pips), stop {4}.", m.Name, p.VolumeInUnits, p.EntryPrice,
                (p.EntryPrice - refPrice) / m.Sym.PipSize, p.StopLoss.HasValue ? p.StopLoss.Value.ToString(CultureInfo.InvariantCulture) : "MISSING");
            if (!p.StopLoss.HasValue)
            {
                var res = p.ModifyStopLossPrice(p.EntryPrice - stopDist);
                if (!res.IsSuccessful)
                {
                    Print("CRITICAL {0}: position {1} has no stop and it could not be set ({2}) - closing.", m.Name, p.Id, res.Error);
                    ClosePositionAsync(p);
                }
            }
        }

        // Follows a shadow trade through one completed session. Returns true if it closed on it.
        private bool UpdateShadow(Market m, SessionBar s, SessionBar prev, double rsi)
        {
            Shadow sh;
            if (!_shadow.TryGetValue(m.Name, out sh) || s.Date <= sh.EntryDate)
                return false;
            double exit = double.NaN;
            string why = null;
            if (s.O <= sh.Stop) { exit = s.O; why = "gap-stop"; }
            else if (s.L <= sh.Stop) { exit = sh.Stop; why = "stop"; }
            else
            {
                bool signal = ExitMode == PullbackExit.PrevHigh ? s.C > prev.H : ExitMode == PullbackExit.UpClose ? s.C > prev.C : rsi > 70;
                int held = m.Sessions.Count(x => x.Date > sh.EntryDate);
                if (signal) { exit = s.C; why = "signal"; }
                else if (held >= MaxHoldSessions) { exit = s.C; why = "max hold"; }
            }
            if (why == null)
                return false;
            double r = (exit - sh.Entry) / sh.R - sh.CostR;
            _shadowR.Add(r);
            _shadow.Remove(m.Name);
            Print(string.Format(CultureInfo.InvariantCulture, "SHADOWLOG,{0},{1:yyyy-MM-dd},{2:yyyy-MM-dd},{3},{4:F3}", m.Name, sh.EntryDate, s.Date, why, r));
            return true;
        }

        // Returns a reason string when new entries are not allowed, else null.
        private string EntryBlock(Market m, double atr)
        {
            if (m.EntryPending) return "pending entry";
            if (!Server.IsConnected) return "disconnected";
            if (double.IsNaN(m.Sym.Bid) || double.IsNaN(m.Sym.Ask) || m.Sym.Bid <= 0 || m.Sym.Ask < m.Sym.Bid) return "invalid quotes";
            if (double.IsNaN(atr) || atr <= 0) return "no ATR";
            if (MaxSpreadAtrPct > 0 && m.Sym.Ask - m.Sym.Bid > MaxSpreadAtrPct / 100.0 * atr) return "spread too wide";
            if (BreakerCheck() != null) return "drawdown breaker";
            if (WeeklyLossLimitR > 0 && WeekR() <= -WeeklyLossLimitR) return "weekly loss limit";
            if (MyOpenCount() >= MaxOpenPositions) return "max open positions";
            var bo = BlackoutReason(Server.Time, m);
            if (bo != null) return "news " + bo;
            if (RequireNewsSource && !IsBacktesting && !HasNewsSource(Server.Time))
                return "nonews (no news source: add this week's high-impact release times to Manual Blackouts UTC, or turn on Use Firm State)";
            if (UseFirmState && !IsBacktesting)
            {
                LoadFirmState(Server.Time);
                if (_firm == null) return "firm state missing";
                if ((Server.Time - _firm.AsOfUtc).TotalHours > MaxFirmStateAgeHours) return "firm state stale";
            }
            return null;
        }

        // ======================================================================================
        // Indicators (session bars; no moving averages of price)
        private static double Atr(List<SessionBar> s, int n)
        {
            int k = s.Count;
            if (k < n + 1) return double.NaN;
            double sum = 0;
            for (int i = k - n; i < k; i++)
            {
                double pc = s[i - 1].C;
                sum += Math.Max(s[i].H - s[i].L, Math.Max(Math.Abs(s[i].H - pc), Math.Abs(s[i].L - pc)));
            }
            return sum / n;
        }

        // Wilder RSI over all stored sessions (same recursion as fund/research/strategies.rsi).
        private static double Rsi(List<SessionBar> s, int n)
        {
            if (s.Count < n + 2) return double.NaN;
            double a = 1.0 / n, up = double.NaN, dn = double.NaN;
            for (int i = 1; i < s.Count; i++)
            {
                double d = s[i].C - s[i - 1].C;
                double u = Math.Max(d, 0), l = Math.Max(-d, 0);
                up = double.IsNaN(up) ? u : (1 - a) * up + a * u;
                dn = double.IsNaN(dn) ? l : (1 - a) * dn + a * l;
            }
            if (dn <= 0) return 100;
            return 100 - 100 / (1 + up / dn);
        }

        // Session close vs the broker's daily close MomentumSessions bars ago (sign of the 12-month return).
        private double Momentum(Market m, double close)
        {
            if (MomentumSessions == 0) return 0;
            int last = m.Daily.Count - 2;                   // last completed daily bar
            int k = last - MomentumSessions + 1;
            if (k < 0) return double.NaN;
            double past = m.Daily.ClosePrices[k];
            return past > 0 ? close / past - 1 : double.NaN;
        }

        // ======================================================================================
        // Risk
        private double Size(Market m, double riskPips, double mult, out string why)
        {
            why = null;
            var sym = m.Sym;
            double perUnit = riskPips * sym.PipValue;
            if (perUnit <= 0 || double.IsNaN(perUnit)) { why = "pip value unavailable"; return 0; }
            double riskPct = RiskPercent * Math.Min(mult, 1.0);
            if (riskPct <= 0) { why = "firm multiplier is 0"; return 0; }
            double raw = Account.Equity * riskPct / 100.0 / perUnit;
            double volume;
            if (raw >= sym.VolumeInUnitsMin)
                volume = sym.NormalizeVolumeInUnits(raw, RoundingMode.Down);
            else if (sym.VolumeInUnitsMin * perUnit <= Account.Equity * MaxRiskPercent / 100.0)
                volume = sym.VolumeInUnitsMin;
            else
            {
                double minRisk = sym.VolumeInUnitsMin * perUnit;
                why = string.Format(CultureInfo.InvariantCulture,
                    "minimum volume {0} risks {1:F2} = {2:F2}% of equity (cap {3}%); needs equity >= {4:F0}",
                    sym.VolumeInUnitsMin, minRisk, minRisk / Account.Equity * 100, MaxRiskPercent, minRisk / (MaxRiskPercent / 100.0));
                return 0;
            }
            volume = Math.Min(volume, sym.VolumeInUnitsMax);
            if (volume * perUnit > Account.Equity * Math.Max(riskPct, MaxRiskPercent) / 100.0 * 1.0001)
            {
                why = "rounded volume exceeds the risk cap";
                return 0;
            }
            return volume;
        }

        private double OpenRiskMoney()
        {
            double sum = 0;
            foreach (var p in Positions.FindAll(BotLabel))
            {
                var m = _markets.FirstOrDefault(x => x.SymbolName == p.SymbolName);
                if (m == null || !p.StopLoss.HasValue) continue;
                double dist = Math.Max(0, (p.EntryPrice - p.StopLoss.Value) * (p.TradeType == TradeType.Buy ? 1 : -1));
                sum += dist / m.Sym.PipSize * m.Sym.PipValue * p.VolumeInUnits;
            }
            return sum;
        }

        private int MyOpenCount()
        {
            return Positions.FindAll(BotLabel).Length + _markets.Count(x => x.EntryPending);
        }

        private bool ClosedOnSession(Market m, DateTime sessionDate)
        {
            return History.Any(t => t.Label == BotLabel && t.SymbolName == m.SymbolName && ToLocal(t.ClosingTime, m.Tz).Date == sessionDate);
        }

        private double WeekR()
        {
            var today = Server.Time.Date;
            var monday = today.AddDays(-(((int)today.DayOfWeek + 6) % 7));
            double total = 0;
            foreach (var g in History.Where(t => t.Label == BotLabel && t.ClosingTime >= monday).GroupBy(t => t.PositionId))
            {
                var first = g.First();
                var m = _markets.FirstOrDefault(x => x.SymbolName == first.SymbolName);
                double r, vol;
                if (m == null || !ParseComment(first.Comment, out r, out vol)) continue;
                double riskMoney = r / m.Sym.PipSize * m.Sym.PipValue * vol;
                if (riskMoney > 0) total += g.Sum(t => t.NetProfit) / riskMoney;
            }
            return total;
        }

        private void UpdatePeak()
        {
            if (Account.Equity > _peakEquity)
            {
                _peakEquity = Account.Equity;
                SavePeak(_peakEquity);
            }
        }

        private string BreakerCheck()
        {
            if (_breakerTripped) return "breaker";
            if (MaxDrawdownPct > 0 && _peakEquity > 0 && (_peakEquity - Account.Equity) / _peakEquity * 100 >= MaxDrawdownPct)
            {
                _breakerTripped = true;
                Print("BREAKER: equity {0:F2} is {1:F1}% below peak {2:F2}. No new entries (open trades keep their stops and exits). " +
                      "Review, then restart with Reset Drawdown Peak On Start.", Account.Equity, (_peakEquity - Account.Equity) / _peakEquity * 100, _peakEquity);
                return "breaker";
            }
            return null;
        }

        private void TrailPositions(Market m)
        {
            foreach (var p in Positions.FindAll(BotLabel, m.SymbolName))
            {
                double r, vol;
                if (!p.StopLoss.HasValue || !ParseComment(p.Comment, out r, out vol)) continue;
                double atr = Atr(m.Sessions, AtrPeriod);
                if (double.IsNaN(atr)) continue;
                if (m.Sym.Bid - p.EntryPrice < TrailStartR * r) continue;
                double candidate = m.Sym.Bid - TrailAtr * atr;
                if (candidate <= p.StopLoss.Value + m.Sym.PipSize) continue;
                var res = p.ModifyStopLossPrice(candidate);
                if (!res.IsSuccessful)
                    Print("Trail modify failed on {0}: {1}", p.Id, res.Error);
            }
        }

        private void OnPositionClosed(PositionClosedEventArgs args)
        {
            var p = args.Position;
            if (p.Label != BotLabel) return;
            var m = _markets.FirstOrDefault(x => x.SymbolName == p.SymbolName);
            double r, vol;
            if (m == null || !ParseComment(p.Comment, out r, out vol)) return;
            double riskMoney = r / m.Sym.PipSize * m.Sym.PipValue * vol;
            var deals = History.Where(t => t.PositionId == p.Id).ToList();
            double net = deals.Count > 0 ? deals.Sum(t => t.NetProfit) : p.NetProfit;
            int held = m.Sessions.Count(x => x.Date > ToLocal(p.EntryTime, m.Tz).Date);
            Print(string.Format(CultureInfo.InvariantCulture, "PBLOG,{0},{1},{2:yyyy-MM-dd HH:mm},{3:yyyy-MM-dd HH:mm},{4},{5:F3},{6:F2},{7}",
                m.Name, p.Id, p.EntryTime, Server.Time, held, riskMoney > 0 ? net / riskMoney : 0, net, args.Reason));
        }

        // ======================================================================================
        // Firm state and blackouts (same file format as SessionOpenBreakoutBot)
        private string BlackoutReason(DateTime nowUtc, Market m)
        {
            var before = TimeSpan.FromMinutes(BlackoutBeforeMinutes);
            var after = TimeSpan.FromMinutes(BlackoutAfterMinutes);
            foreach (var e in _manualEvents)
                if (nowUtc >= e.Time - before && nowUtc < e.Time + after
                    && (e.Ccy == null || e.Ccy.Overlaps(m.NewsCcy) || e.Ccy.Overlaps(_globalCcy)))
                    return string.Format("manual blackout {0:yyyy-MM-dd HH:mm} UTC{1}", e.Time,
                        e.Ccy == null ? "" : " " + string.Join(",", e.Ccy));
            if (!UseFirmState || IsBacktesting) return null;
            LoadFirmState(nowUtc);
            if (_firm == null) return null;                // handled by EntryBlock
            foreach (var b in _firm.Blackouts)
            {
                if (nowUtc < b.StartUtc || nowUtc >= b.EndUtc) continue;
                bool ccy = b.Currencies != null && b.Currencies.Any(c => m.NewsCcy.Contains(c.ToUpperInvariant()) || _globalCcy.Contains(c.ToUpperInvariant()));
                bool sym = b.Symbols != null && b.Symbols.Any(x => string.Equals(x, m.SymbolName, StringComparison.OrdinalIgnoreCase));
                if (ccy || sym)
                    return string.Format("{0} until {1:HH:mm} UTC", b.Title, b.EndUtc);
            }
            return null;
        }

        // A news source is active when the firm state is on, or when the manual list's last blackout ended less
        // than Manual List Grace hours ago (so a list left from weeks ago does not count).
        private bool HasNewsSource(DateTime nowUtc)
        {
            if (UseFirmState) return true;
            var keep = TimeSpan.FromMinutes(BlackoutAfterMinutes) + TimeSpan.FromHours(ManualListGraceHours);
            return _manualEvents.Any(e => e.Time + keep > nowUtc);
        }

        private double FirmMultiplier()
        {
            if (!UseFirmState || IsBacktesting) return 1.0;
            LoadFirmState(Server.Time);
            double v;
            return _firm != null && _firm.Multipliers.TryGetValue(Archetype, out v) ? Math.Max(0, Math.Min(1, v)) : 1.0;
        }

        private void LoadFirmState(DateTime nowUtc)
        {
            if ((nowUtc - _firmLoadedAt).TotalMinutes < 5 && _firm != null) return;
            _firmLoadedAt = nowUtc;
            try
            {
                if (!System.IO.File.Exists(FirmStateFile))
                {
                    _firm = null;
                    WarnFirm(nowUtc, "Firm state file not found: " + FirmStateFile);
                    return;
                }
                using (var doc = JsonDocument.Parse(System.IO.File.ReadAllText(FirmStateFile)))
                {
                    var root = doc.RootElement;
                    var fs = new FirmState
                    {
                        AsOfUtc = DateTime.Parse(root.GetProperty("asof_utc").GetString(), CultureInfo.InvariantCulture,
                            DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal),
                        Regime = root.TryGetProperty("regime", out var rg) ? rg.GetString() : "unknown",
                    };
                    if (root.TryGetProperty("multipliers", out var mm))
                        foreach (var kv in mm.EnumerateObject())
                            fs.Multipliers[kv.Name] = kv.Value.GetDouble();
                    if (root.TryGetProperty("blackouts", out var bl))
                        foreach (var b in bl.EnumerateArray())
                            fs.Blackouts.Add(new Blackout
                            {
                                StartUtc = DateTime.Parse(b.GetProperty("start_utc").GetString(), CultureInfo.InvariantCulture,
                                    DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal),
                                EndUtc = DateTime.Parse(b.GetProperty("end_utc").GetString(), CultureInfo.InvariantCulture,
                                    DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal),
                                Title = b.TryGetProperty("title", out var t) ? t.GetString() : "event",
                                Currencies = b.TryGetProperty("currencies", out var c) ? c.EnumerateArray().Select(x => x.GetString()).ToArray() : new string[0],
                                Symbols = b.TryGetProperty("symbols", out var sy) ? sy.EnumerateArray().Select(x => x.GetString()).ToArray() : new string[0],
                            });
                    _firm = fs;
                }
            }
            catch (Exception e)
            {
                _firm = null;
                WarnFirm(nowUtc, "Firm state unreadable: " + e.Message);
            }
        }

        private void WarnFirm(DateTime nowUtc, string msg)
        {
            if ((nowUtc - _lastFirmWarn).TotalHours < 1) return;
            _lastFirmWarn = nowUtc;
            Print(msg);
        }

        // ======================================================================================
        // Set-up helpers
        private Market ParseMarket(string spec)
        {
            var parts = spec.Split('|');
            if (parts.Length < 3)
            {
                Print("Ignoring market '{0}': expected aliases|timezone|HH:mm-HH:mm[|currencies].", spec);
                return null;
            }
            var hours = parts[2].Split('-');
            var open = hours.Length == 2 ? ParseTime(hours[0]) : null;
            var close = hours.Length == 2 ? ParseTime(hours[1]) : null;
            var tz = FindTimeZone(parts[1].Trim());
            if (open == null || close == null || close <= open || tz == null)
            {
                Print("Ignoring market '{0}': bad hours or unknown time zone '{1}'.", spec, parts[1]);
                return null;
            }
            foreach (var alias in parts[0].Split('/'))
            {
                var name = alias.Trim();
                if (name.Length == 0) continue;
                Symbol sym = null;
                if (!_available.Contains(name)) continue;
                try { sym = Symbols.GetSymbol(name); }
                catch (Exception) { sym = null; }
                if (sym == null) continue;
                Bars m15, daily;
                try
                {
                    m15 = MarketData.GetBars(TimeFrame.Minute15, name);
                    daily = MarketData.GetBars(TimeFrame.Daily, name);
                }
                catch (Exception e)
                {
                    Print("Market {0}: bars unavailable ({1}); skipped.", name, e.Message);
                    return null;
                }
                var ccy = parts.Length > 3 ? SplitList(parts[3]) : new string[0];
                return new Market
                {
                    Name = name, SymbolName = name, Sym = sym, Tz = tz, Open = open.Value, Close = close.Value,
                    NewsCcy = new HashSet<string>(ccy.Select(x => x.ToUpperInvariant())), M15 = m15, Daily = daily,
                };
            }
            Print("Market '{0}': no alias found on this broker; skipped.", parts[0]);
            return null;
        }

        private void PrintSizingTable()
        {
            Print("Sizing check at equity {0:F2} (risk {1}% per trade, stop {2} x ATR, min-lot cap {3}%):", Account.Equity, RiskPercent, StopAtr, MaxRiskPercent);
            foreach (var m in _markets)
            {
                double atr = Atr(m.Sessions, AtrPeriod);
                if (double.IsNaN(atr)) { Print("  {0}: not enough sessions yet for ATR.", m.Name); continue; }
                double stopPips = StopAtr * atr / m.Sym.PipSize;
                double minRisk = m.Sym.VolumeInUnitsMin * stopPips * m.Sym.PipValue;
                double needEq = minRisk / (MaxRiskPercent / 100.0);
                Print("  {0}: ATR {1:G6} | stop {2:F0} pips | min volume {3} (step {4}) risks {5:F2} = {6:F2}% | equity needed {7:F0} -> {8}",
                    m.Name, atr, stopPips, m.Sym.VolumeInUnitsMin, m.Sym.VolumeInUnitsStep, minRisk, minRisk / Account.Equity * 100, needEq,
                    needEq <= Account.Equity ? "TRADEABLE" : "TOO SMALL AN ACCOUNT for this symbol (signals will be skipped)");
            }
        }

        private void Note(Market m, SessionBar s, string msg)
        {
            Print("EVAL {0} {1:yyyy-MM-dd}: {2}", m.Name, s.Date, msg);
        }

        private void Count(string key)
        {
            int n;
            _stats.TryGetValue(key, out n);
            _stats[key] = n + 1;
        }

        private static DateTime ToLocal(DateTime utc, TimeZoneInfo tz)
        {
            return TimeZoneInfo.ConvertTimeFromUtc(DateTime.SpecifyKind(utc, DateTimeKind.Utc), tz);
        }

        private static readonly Dictionary<string, string> IanaToWindows = new Dictionary<string, string>
        {
            { "America/New_York", "Eastern Standard Time" }, { "America/Chicago", "Central Standard Time" },
            { "Europe/London", "GMT Standard Time" }, { "Europe/Berlin", "W. Europe Standard Time" },
            { "Europe/Amsterdam", "W. Europe Standard Time" }, { "Europe/Zurich", "W. Europe Standard Time" },
            { "Europe/Paris", "Romance Standard Time" }, { "Europe/Madrid", "Romance Standard Time" },
            { "Asia/Tokyo", "Tokyo Standard Time" }, { "Asia/Hong_Kong", "China Standard Time" },
            { "Australia/Sydney", "AUS Eastern Standard Time" },
        };

        private static TimeZoneInfo FindTimeZone(string id)
        {
            foreach (var cand in new[] { id, IanaToWindows.TryGetValue(id ?? "", out var w) ? w : null })
            {
                if (string.IsNullOrWhiteSpace(cand)) continue;
                try { return TimeZoneInfo.FindSystemTimeZoneById(cand); }
                catch (TimeZoneNotFoundException) { }
                catch (InvalidTimeZoneException) { }
            }
            return null;
        }

        private static TimeSpan? ParseTime(string s)
        {
            TimeSpan t;
            if (string.IsNullOrWhiteSpace(s)) return null;
            return TimeSpan.TryParseExact(s.Trim(), "hh\\:mm", CultureInfo.InvariantCulture, out t) ? t : (TimeSpan?)null;
        }

        private static string[] SplitList(string s)
        {
            return (s ?? "").Split(new[] { ';', ',' }, StringSplitOptions.RemoveEmptyEntries).Select(x => x.Trim()).Where(x => x.Length > 0).ToArray();
        }

        private static bool ParseComment(string comment, out double r, out double vol)
        {
            r = 0;
            vol = 0;
            if (string.IsNullOrEmpty(comment) || !comment.StartsWith(CommentPrefix + "|")) return false;
            foreach (var part in comment.Split('|'))
            {
                if (part.StartsWith("R="))
                    double.TryParse(part.Substring(2), NumberStyles.Float, CultureInfo.InvariantCulture, out r);
                else if (part.StartsWith("V="))
                    double.TryParse(part.Substring(2), NumberStyles.Float, CultureInfo.InvariantCulture, out vol);
            }
            return r > 0;
        }

        // "yyyy-MM-dd HH:mm" or "yyyy-MM-dd HH:mm CCY[,CCY]", separated by ';'.
        private List<ManualEvent> ParseEvents(string list)
        {
            var events = new List<ManualEvent>();
            foreach (var s in (list ?? "").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                var parts = s.Trim().Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
                DateTime t;
                if (parts.Length >= 2 && parts.Length <= 3
                    && DateTime.TryParseExact(parts[0] + " " + parts[1], "yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture,
                        DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out t))
                {
                    var ccy = parts.Length == 3 ? SplitList(parts[2]).Select(x => x.ToUpperInvariant()).ToArray() : new string[0];
                    events.Add(new ManualEvent { Time = t, Ccy = ccy.Length > 0 ? new HashSet<string>(ccy) : null });
                }
                else
                    Print("Ignoring invalid blackout time '{0}'.", s);
            }
            return events;
        }

        private double ReadPeak()
        {
            if (IsBacktesting) return 0;
            try
            {
                double v;
                var s = LocalStorage.GetString(PeakStorageKey());
                return double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out v) ? v : 0;
            }
            catch (Exception e)
            {
                Print("LocalStorage read failed ({0}); drawdown peak starts at current equity.", e.Message);
                return 0;
            }
        }

        private void SavePeak(double v)
        {
            if (IsBacktesting || v <= _savedPeak) return;
            _savedPeak = v;
            try { LocalStorage.SetString(PeakStorageKey(), v.ToString("R", CultureInfo.InvariantCulture)); }
            catch (Exception) { /* non-fatal: the breaker still works in-session */ }
        }

        private string PeakStorageKey()
        {
            var raw = BotLabel + " " + Account.Number + " peakEquity";
            var key = new string(raw.Select(ch => (ch < 128 && char.IsLetterOrDigit(ch)) ? ch : ' ').ToArray());
            return string.Join(" ", key.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries));
        }
    }
}
