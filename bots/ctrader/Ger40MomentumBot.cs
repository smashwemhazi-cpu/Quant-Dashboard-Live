// GER40-MOMO: session-open breakout bot. Attach to GER40 / DE40, H1, in its own account.
// GENERATED from SessionOpenBreakoutBot.cs by make_presets.py: edit the engine, not this file.
// Defaults below are this bot's preset (bots/ctrader/ORB_README.md). Set Round-turn Cost and
// Max Slippage in your broker's pips for this symbol (see the start-up log line).
//
// Session-open breakout (ORB) engine. One cBot, configured per session by parameters; run one
// instance per bot in the roster, each in its OWN account (see fund/bots.py and
// docs/FUND_ARCHITECTURE.md). Attach to an M5 chart.
//
// Strategy (defaults = the setup the research found; docs/ORB_STUDY.md)
//   * Opening range = high/low of the first `Opening Range (min)` after `Session Open`, in the
//     exchange's own time zone (DST-safe: set `Session Time Zone`, e.g. Europe/Berlin).
//   * Signal = first M5 bar that CLOSES outside the range before `Last Entry`; entry at market on
//     the next bar's open, with a slippage cap. One trade a day by default.
//   * Stop = `Stop (x range)` x range width (0.5 by default), bounded by ATR multiples.
//   * Exit = held to `Flat At` (session close) unless the stop is hit. `Target (R)` > 0 adds a
//     fixed target; research says fixed targets cut off the trend days that pay, so it is off.
//
// Risk (every limit has a parameter)
//   * Size from equity x risk % x firm multiplier, with costs inside the stop; never above the
//     cap even when the broker minimum lot is forced.
//   * Daily / weekly loss limits in R, max drawdown from a persisted equity peak, naked-stop guard.
//   * Spread filter, slippage cap, quote validation, disconnect pause, feed watchdog.
//
// Firm controls (live only; backtests use the manual blackout list)
//   * Firm state file written by `python -m fund.firm_state`: VIX regime, the risk multiplier for
//     this bot's archetype, and news blackout windows (15 min before to 120 min after each
//     high-impact release, chained). Missing or stale file => NO new entries (fail-safe).
//   * Reading that file needs AccessRights.FullAccess (cTrader on .NET 6+ has no file-only right;
//     cTrader asks you to approve it). The bot only reads `Firm State File`; it writes nothing and
//     makes no network calls. Set `Use Firm State` = false to run with manual blackouts only.
//
// Logging: RLOG2 lines (same format as SilverScalperBot) plus an ORBF line per trade with the
// entry features, for `python -m fund.research.run --log <log>`.

using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using cAlgo.API;
using cAlgo.API.Indicators;
using cAlgo.API.Internals;

namespace cAlgo.Robots
{
    public enum OrbEntryMode { CloseBeyond, StopBreak, MomentumBar }
    public enum OrbStopMode { RangeMultiple, RangeMid, RangeOpposite, SignalBar }
    public enum OrbDailyBias { None, Trend, MeanReversion }
    public enum OrbTrailMode { DailyAtr, BarExtreme }

    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.FullAccess)]
    public class Ger40MomentumBot : Robot
    {
        // ---------- General ----------
        [Parameter("Label", DefaultValue = "GER40-MOMO", Group = "General")]
        public string BotLabel { get; set; }

        [Parameter("Archetype (firm multiplier key)", DefaultValue = "breakout", Group = "General")]
        public string Archetype { get; set; }

        [Parameter("Allow Longs", DefaultValue = true, Group = "General")]
        public bool AllowLongs { get; set; }

        [Parameter("Allow Shorts", DefaultValue = true, Group = "General")]
        public bool AllowShorts { get; set; }

        // ---------- Session ----------
        [Parameter("Session Time Zone (IANA)", DefaultValue = "Europe/Berlin", Group = "Session")]
        public string SessionTimeZone { get; set; }

        [Parameter("Session Open (HH:mm local)", DefaultValue = "09:00", Group = "Session")]
        public string SessionOpen { get; set; }

        [Parameter("Opening Range (min)", DefaultValue = 60, MinValue = 5, MaxValue = 240, Group = "Session")]
        public int OpeningRangeMinutes { get; set; }

        [Parameter("Last Entry (HH:mm local)", DefaultValue = "15:00", Group = "Session")]
        public string LastEntry { get; set; }

        [Parameter("Flat At (HH:mm local)", DefaultValue = "17:25", Group = "Session")]
        public string FlatAt { get; set; }

        [Parameter("Max Trades Per Day", DefaultValue = 1, MinValue = 1, MaxValue = 5, Group = "Session")]
        public int MaxTradesPerDay { get; set; }

        // ---------- Entry ----------
        [Parameter("Entry Mode", DefaultValue = OrbEntryMode.MomentumBar, Group = "Entry")]
        public OrbEntryMode EntryMode { get; set; }

        [Parameter("Break Buffer (x range, StopBreak)", DefaultValue = 0, MinValue = 0, Step = 0.05, Group = "Entry")]
        public double BreakBuffer { get; set; }

        [Parameter("Max Range vs 20d Median (0 = off)", DefaultValue = 1.0, MinValue = 0, Step = 0.05, Group = "Entry")]
        public double MaxRangeVsMedian { get; set; }

        [Parameter("Daily Bias", DefaultValue = OrbDailyBias.None, Group = "Entry")]
        public OrbDailyBias DailyBias { get; set; }

        [Parameter("Trend Days (bias Trend)", DefaultValue = 20, MinValue = 2, MaxValue = 250, Group = "Entry")]
        public int TrendDays { get; set; }

        [Parameter("MR Days (bias MeanReversion)", DefaultValue = 5, MinValue = 2, MaxValue = 60, Group = "Entry")]
        public int MrDays { get; set; }

        [Parameter("MR Longs Below (0-1)", DefaultValue = 0.3, MinValue = 0, MaxValue = 1, Step = 0.05, Group = "Entry")]
        public double MrLongBelow { get; set; }

        [Parameter("MR Shorts Above (0-1)", DefaultValue = 0.7, MinValue = 0, MaxValue = 1, Step = 0.05, Group = "Entry")]
        public double MrShortAbove { get; set; }

        // ---------- Exits ----------
        [Parameter("Stop Mode", DefaultValue = OrbStopMode.RangeMid, Group = "Exits")]
        public OrbStopMode StopMode { get; set; }

        [Parameter("Stop (x range, RangeMultiple)", DefaultValue = 0.5, MinValue = 0.1, Step = 0.05, Group = "Exits")]
        public double StopRangeMult { get; set; }

        [Parameter("Min Stop (x daily ATR)", DefaultValue = 0.05, MinValue = 0, Step = 0.01, Group = "Exits")]
        public double MinStopAtr { get; set; }

        [Parameter("Max Stop (x daily ATR, 0 = off)", DefaultValue = 0.6, MinValue = 0, Step = 0.05, Group = "Exits")]
        public double MaxStopAtr { get; set; }

        [Parameter("Target (R, 0 = hold to Flat At)", DefaultValue = 0, MinValue = 0, Step = 0.25, Group = "Exits")]
        public double TargetR { get; set; }

        [Parameter("Breakeven At (R, 0 = off)", DefaultValue = 1, MinValue = 0, Step = 0.25, Group = "Exits")]
        public double BreakEvenAtR { get; set; }

        [Parameter("Partial Close At (R, 0 = off)", DefaultValue = 0, MinValue = 0, Step = 0.25, Group = "Exits")]
        public double PartialAtR { get; set; }

        [Parameter("Partial Fraction", DefaultValue = 0.5, MinValue = 0.1, MaxValue = 0.9, Step = 0.1, Group = "Exits")]
        public double PartialFraction { get; set; }

        [Parameter("Trail Start (R, 0 = off)", DefaultValue = 0, MinValue = 0, Step = 0.25, Group = "Exits")]
        public double TrailStartR { get; set; }

        [Parameter("Trail Mode", DefaultValue = OrbTrailMode.DailyAtr, Group = "Exits")]
        public OrbTrailMode TrailMode { get; set; }

        [Parameter("Trail Distance (x daily ATR, DailyAtr)", DefaultValue = 0.25, MinValue = 0.05, Step = 0.05, Group = "Exits")]
        public double TrailAtr { get; set; }

        [Parameter("Trail Bars (BarExtreme)", DefaultValue = 3, MinValue = 1, MaxValue = 50, Group = "Exits")]
        public int TrailBars { get; set; }

        [Parameter("Time Stop (min, 0 = off)", DefaultValue = 0, MinValue = 0, Step = 5, Group = "Exits")]
        public int TimeStopMinutes { get; set; }

        [Parameter("Time Stop Needs (R)", DefaultValue = 0.5, MinValue = 0, Step = 0.25, Group = "Exits")]
        public double TimeStopMinR { get; set; }

        // ---------- Filters ----------
        [Parameter("Max Spread (pips, 0 = off)", DefaultValue = 0, MinValue = 0, Step = 0.1, Group = "Filters")]
        public double MaxSpreadPips { get; set; }

        [Parameter("Min Range (x daily ATR, 0 = off)", DefaultValue = 0, MinValue = 0, Step = 0.05, Group = "Filters")]
        public double MinRangeAtr { get; set; }

        [Parameter("Max Range (x daily ATR, 0 = off)", DefaultValue = 0, MinValue = 0, Step = 0.05, Group = "Filters")]
        public double MaxRangeAtr { get; set; }

        [Parameter("Daily ATR Period", DefaultValue = 14, MinValue = 2, Group = "Filters")]
        public int AtrPeriod { get; set; }

        // ---------- Risk ----------
        [Parameter("Risk % per Trade", DefaultValue = 0.25, MinValue = 0.05, MaxValue = 3, Step = 0.05, Group = "Risk")]
        public double RiskPercent { get; set; }

        [Parameter("Max Risk % if Min Lot Forced", DefaultValue = 1.0, MinValue = 0.05, MaxValue = 5, Step = 0.05, Group = "Risk")]
        public double MaxRiskPercent { get; set; }

        [Parameter("Round-turn Cost (pips)", DefaultValue = 2.5, MinValue = 0, Step = 0.1, Group = "Risk")]
        public double RoundTurnCostPips { get; set; }

        [Parameter("Max Slippage (pips)", DefaultValue = 3, MinValue = 0, Step = 0.5, Group = "Risk")]
        public double MaxSlippagePips { get; set; }

        [Parameter("Daily Loss Limit (R)", DefaultValue = 2, MinValue = 0.5, Step = 0.5, Group = "Risk")]
        public double DailyLossLimitR { get; set; }

        [Parameter("Weekly Loss Limit (R, 0 = off)", DefaultValue = 5, MinValue = 0, Step = 0.5, Group = "Risk")]
        public double WeeklyLossLimitR { get; set; }

        [Parameter("Max Drawdown from Peak % (0 = off)", DefaultValue = 15, MinValue = 0, MaxValue = 90, Group = "Risk")]
        public double MaxDrawdownPct { get; set; }

        [Parameter("Reset Drawdown Peak On Start", DefaultValue = false, Group = "Risk")]
        public bool ResetPeakOnStart { get; set; }

        // ---------- Firm controls / news ----------
        [Parameter("Use Firm State (live)", DefaultValue = true, Group = "Firm")]
        public bool UseFirmState { get; set; }

        [Parameter("Firm State File", DefaultValue = "C:\\Fund\\firm_state.json", Group = "Firm")]
        public string FirmStateFile { get; set; }

        [Parameter("Max Firm State Age (h)", DefaultValue = 30, MinValue = 1, Group = "Firm")]
        public int MaxFirmStateAgeHours { get; set; }

        [Parameter("News Currencies", DefaultValue = "EUR;USD", Group = "Firm")]
        public string NewsCurrencies { get; set; }

        [Parameter("Manual Blackouts UTC (yyyy-MM-dd HH:mm;...)", DefaultValue = "", Group = "Firm")]
        public string ManualBlackoutsUtc { get; set; }

        [Parameter("Blackout Before (min)", DefaultValue = 15, MinValue = 0, Group = "Firm")]
        public int BlackoutBeforeMinutes { get; set; }

        [Parameter("Blackout After (min)", DefaultValue = 120, MinValue = 0, Group = "Firm")]
        public int BlackoutAfterMinutes { get; set; }

        [Parameter("Flatten In Blackout", DefaultValue = false, Group = "Firm")]
        public bool FlattenInBlackout { get; set; }

        [Parameter("Feed Watchdog (s, 0 = off)", DefaultValue = 120, MinValue = 0, Group = "Firm")]
        public int FeedWatchdogSeconds { get; set; }

        // ---------- State ----------
        private const string CommentPrefix = "ORB";
        private TimeZoneInfo _tz;
        private TimeSpan _open, _lastEntry, _flatAt;
        private Bars _daily;
        private AverageTrueRange _dailyAtr;
        private DateTime _day = DateTime.MinValue;
        private double _rangeHigh, _rangeLow, _sessionOpenPrice, _prevSessionClose = double.NaN, _lastCloseBeforeFlat = double.NaN;
        private bool _rangeDone;
        private int _tradesToday;
        private readonly Queue<double> _recentRanges = new Queue<double>();
        private List<DateTime> _manualEvents = new List<DateTime>();
        private HashSet<string> _newsCcy;
        private double _peakEquity, _savedPeak = double.MinValue;
        private bool _entryPending;
        private string _dayNote = "no signal";
        private bool _breakerTripped, _feedWarned;
        private DateTime _lastTick = DateTime.MinValue, _lastFirmWarn = DateTime.MinValue;
        private FirmState _firm;
        private DateTime _firmLoadedAt = DateTime.MinValue;
        private readonly Dictionary<int, double[]> _excursion = new Dictionary<int, double[]>();
        private readonly Dictionary<int, EntryInfo> _entryInfo = new Dictionary<int, EntryInfo>();
        private readonly HashSet<int> _breakevenDone = new HashSet<int>();
        private readonly HashSet<int> _partialDone = new HashSet<int>();
        private readonly Dictionary<string, int> _stats = new Dictionary<string, int>();

        private class EntryInfo
        {
            public double SpreadPips, SlipPips, StopPips, RangeAtr, RangeVs20, GapAtr, MinutesAfter, Mult;
            public int Hour;
            public string Regime;
        }

        private class Blackout { public DateTime StartUtc, EndUtc; public string[] Currencies; public string[] Symbols; public string Title; }

        private class FirmState
        {
            public DateTime AsOfUtc;
            public string Regime = "unknown";
            public Dictionary<string, double> Multipliers = new Dictionary<string, double>();
            public List<Blackout> Blackouts = new List<Blackout>();
        }

        protected override void OnStart()
        {
            if (EntryMode == OrbEntryMode.CloseBeyond && TimeFrame != TimeFrame.Minute5)
                Print("NOTE: CloseBeyond entries were researched on M5; running on {0} delays entries.", TimeFrame);
            _tz = FindTimeZone(SessionTimeZone);
            if (_tz == null)
            {
                Print("FATAL: time zone '{0}' not found. Use an IANA id such as Europe/Berlin or America/New_York.", SessionTimeZone);
                Stop();
                return;
            }
            TimeSpan? o = ParseTime(SessionOpen), le = ParseTime(LastEntry), fa = ParseTime(FlatAt);
            if (!o.HasValue || !le.HasValue || !fa.HasValue || le.Value <= o.Value.Add(TimeSpan.FromMinutes(OpeningRangeMinutes)) || fa.Value <= le.Value)
            {
                Print("FATAL: session times must be HH:mm with Open + range < Last Entry < Flat At.");
                Stop();
                return;
            }
            _open = o.Value;
            _lastEntry = le.Value;
            _flatAt = fa.Value;
            _newsCcy = new HashSet<string>((NewsCurrencies ?? "").Split(new[] { ';', ',' }, StringSplitOptions.RemoveEmptyEntries)
                .Select(s => s.Trim().ToUpperInvariant()));
            _manualEvents = ParseEvents(ManualBlackoutsUtc);

            _daily = MarketData.GetBars(TimeFrame.Daily);
            for (int i = 0; _daily.Count < Math.Max(AtrPeriod, Math.Max(TrendDays, MrDays)) + 5 && i < 10; i++)
                if (_daily.LoadMoreHistory() <= 0) break;
            _dailyAtr = Indicators.AverageTrueRange(_daily, AtrPeriod, MovingAverageType.WilderSmoothing);

            SeedRanges();
            _peakEquity = ResetPeakOnStart ? Account.Equity : Math.Max(Account.Equity, ReadPeak());
            SavePeak(_peakEquity);
            Positions.Closed += OnPositionClosed;
            Server.Disconnected += () => Print("Disconnected - entries paused.");
            Server.Connected += () => { Print("Reconnected."); _feedWarned = false; };

            Print("Started {0} on {1} {2}: open {3} {4}, range {5} min, last entry {6}, flat {7}; entry {8}, narrow-range {9}, bias {18}; " +
                  "stop {10}; breakeven {11}; partial {12}; trail {13}; time stop {14}; target {15}; risk {16}% (firm state {17}).",
                  BotLabel, SymbolName, TimeFrame, SessionOpen, SessionTimeZone, OpeningRangeMinutes, LastEntry, FlatAt,
                  EntryMode, MaxRangeVsMedian > 0 ? "<= " + MaxRangeVsMedian + "x median" : "off",
                  StopMode == OrbStopMode.RangeMultiple ? StopRangeMult + "x range" : StopMode.ToString(),
                  BreakEvenAtR > 0 ? BreakEvenAtR + "R" : "off", PartialAtR > 0 ? PartialFraction + " at " + PartialAtR + "R" : "off",
                  TrailStartR > 0 ? TrailMode + " from " + TrailStartR + "R" : "off",
                  TimeStopMinutes > 0 ? TimeStopMinutes + " min" : "off", TargetR > 0 ? TargetR + "R" : "hold to close",
                  RiskPercent, UseFirmState && !IsBacktesting ? FirmStateFile : "off",
                  DailyBias == OrbDailyBias.None ? "none" : DailyBias == OrbDailyBias.Trend ? "Trend " + TrendDays + "d" : "MeanReversion " + MrDays + "d");
            double maxStopAtMinLot = Account.Equity * MaxRiskPercent / 100.0 / Math.Max(1e-12, Symbol.VolumeInUnitsMin * Symbol.PipValue) - RoundTurnCostPips;
            Print("Sizing check: equity {0:F2}, min volume {1} units, step {2}, pip size {3}, pip value per unit {4}. " +
                  "Largest stop tradeable at the minimum volume within {5}% risk: {6:F1} pips.", Account.Equity, Symbol.VolumeInUnitsMin,
                  Symbol.VolumeInUnitsStep, Symbol.PipSize, Symbol.PipValue, MaxRiskPercent, maxStopAtMinLot);
            if (maxStopAtMinLot < 30)
                Print("WARNING: typical stops for this bot are wider than {0:F1} pips, so most signals will be skipped for size. " +
                      "Use a larger account or a symbol with a smaller minimum volume.", Math.Max(0, maxStopAtMinLot));
            Print("RLOG2,id,side,entryUtc,exitUtc,hours,R,mfeR,maeR,exit,hour,stopPips,spreadPips,slipPips,costPips,net");
            Print("ORBF,id,rangeAtr,rangeVs20d,gapAtr,minutesAfter,regime,mult");
        }

        protected override void OnStop()
        {
            Print("Summary: " + (_stats.Count == 0 ? "no signals"
                : string.Join(", ", _stats.OrderBy(kv => kv.Key).Select(kv => kv.Key + "=" + kv.Value))));
        }

        protected override void OnTick()
        {
            _lastTick = Server.Time;
            if (!QuotesValid())
                return;
            if (Account.Equity > _peakEquity)
            {
                _peakEquity = Account.Equity;
                SavePeak(_peakEquity);
            }
            foreach (var p in MyPositions())
            {
                double r;
                if (!ReadR(p, out r))
                    continue;
                if (!p.StopLoss.HasValue)
                {
                    GuardNakedPosition(p, r);
                    continue;
                }
                bool sell = p.TradeType == TradeType.Sell;
                double fav = sell ? p.EntryPrice - Symbol.Ask : Symbol.Bid - p.EntryPrice;
                double[] ex;
                if (!_excursion.TryGetValue(p.Id, out ex))
                    _excursion[p.Id] = ex = new double[2];
                ex[0] = Math.Max(ex[0], fav / r);
                ex[1] = Math.Max(ex[1], -fav / r);
                if (PartialAtR > 0 && fav >= PartialAtR * r && !_partialDone.Contains(p.Id))
                    TakePartial(p);
                if (BreakEvenAtR > 0 && fav >= BreakEvenAtR * r && !_breakevenDone.Contains(p.Id))
                    MoveToBreakeven(p);
                if (TrailStartR > 0 && TrailMode == OrbTrailMode.DailyAtr && fav >= TrailStartR * r)
                    Trail(p, sell);
            }
            if (EntryMode == OrbEntryMode.StopBreak)
                CheckStopBreak();
        }

        // StopBreak entry: enter the moment price trades through the range (+ buffer), on ticks.
        private void CheckStopBreak()
        {
            if (!_rangeDone || _entryPending || _tradesToday >= MaxTradesPerDay || double.IsNaN(_rangeHigh))
                return;
            var nowUtc = Server.Time;
            var local = ToLocal(nowUtc);
            var rangeEnd = local.Date + _open + TimeSpan.FromMinutes(OpeningRangeMinutes);
            if (local.Date != _day || local < rangeEnd || local.TimeOfDay > _lastEntry || MyPositions().Length > 0)
                return;
            double buf = BreakBuffer * (_rangeHigh - _rangeLow);
            int dir = Symbol.Ask >= _rangeHigh + buf && SideAllowed(1) ? 1 : Symbol.Bid <= _rangeLow - buf && SideAllowed(-1) ? -1 : 0;
            if (dir == 0)
                return;
            TryEnter(dir, nowUtc, local, rangeEnd, BlackoutReason(nowUtc), dir > 0 ? Symbol.Ask : Symbol.Bid);
        }

        // Opening ranges of past sessions from chart history, so the narrow-range filter works from
        // the first day instead of waiting 10+ sessions after every restart.
        private void SeedRanges()
        {
            // Use the coarsest bars that still resolve the opening range: fewer bars to load, so
            // 25+ past sessions are available even where the chart history is short (backtests).
            var tf = OpeningRangeMinutes % 30 == 0 ? TimeFrame.Minute30
                : OpeningRangeMinutes % 15 == 0 ? TimeFrame.Minute15 : TimeFrame.Minute5;
            Bars src;
            try { src = MarketData.GetBars(tf); }
            catch (Exception e) { Print("Range seeding: cannot load {0} bars ({1}).", tf, e.Message); src = Bars; }
            var today = ToLocal(Server.Time).Date;
            for (int i = 0; i < 20 && src.Count > 0 && (today - ToLocal(src.OpenTimes[0]).Date).TotalDays < 40; i++)
                if (src.LoadMoreHistory() <= 0) break;
            var byDay = new SortedDictionary<DateTime, double[]>();
            for (int i = 0; i < src.Count; i++)
            {
                var lt = ToLocal(src.OpenTimes[i]);
                if (lt.Date >= today) continue;
                var start = lt.Date + _open;
                if (lt < start || lt >= start.AddMinutes(OpeningRangeMinutes)) continue;
                double[] hl;
                if (!byDay.TryGetValue(lt.Date, out hl)) byDay[lt.Date] = hl = new[] { double.MinValue, double.MaxValue };
                hl[0] = Math.Max(hl[0], src.HighPrices[i]);
                hl[1] = Math.Min(hl[1], src.LowPrices[i]);
            }
            foreach (var hl in byDay.Values.Skip(Math.Max(0, byDay.Count - 20)))
                _recentRanges.Enqueue(hl[0] - hl[1]);
            Print("Seeded {0} past opening ranges from {1} bars for the narrow-range filter{2}.", _recentRanges.Count, tf,
                MaxRangeVsMedian > 0 && _recentRanges.Count < 11 ? " (filter warms up: no entries until 11 sessions are known)" : "");
        }

        private void TakePartial(Position p)
        {
            _partialDone.Add(p.Id);
            double part = Symbol.NormalizeVolumeInUnits(p.VolumeInUnits * PartialFraction, RoundingMode.Down);
            if (part >= Symbol.VolumeInUnitsMin && p.VolumeInUnits - part >= Symbol.VolumeInUnitsMin)
            {
                var res = ClosePosition(p, part);
                Print("Partial {0}: closed {1} of {2} units: {3}", p.Id, part, p.VolumeInUnits + part,
                    res.IsSuccessful ? "ok" : res.Error.ToString());
                Count(res.IsSuccessful ? "partial" : "partialFailed");
            }
            else
            {
                Count("partialTooSmall");
                Print("Partial {0}: {1} units cannot be split at min lot {2}; stop to breakeven only.", p.Id, p.VolumeInUnits, Symbol.VolumeInUnitsMin);
            }
            if (!_breakevenDone.Contains(p.Id))
                MoveToBreakeven(p);
        }

        private void MoveToBreakeven(Position p)
        {
            bool sell = p.TradeType == TradeType.Sell;
            if (p.StopLoss.HasValue && (sell ? p.StopLoss.Value <= p.EntryPrice : p.StopLoss.Value >= p.EntryPrice))
            {
                _breakevenDone.Add(p.Id);
                return;
            }
            var res = p.ModifyStopLossPrice(p.EntryPrice);
            if (res.IsSuccessful) _breakevenDone.Add(p.Id);
            else Print("Breakeven modify failed on {0}: {1}", p.Id, res.Error);
        }

        // Bar-close management: time stop and bar-structure trail (price action only).
        private void ManageOnBar()
        {
            foreach (var p in MyPositions())
            {
                double r;
                if (!ReadR(p, out r) || !p.StopLoss.HasValue)
                    continue;
                double[] ex;
                double mfe = _excursion.TryGetValue(p.Id, out ex) ? ex[0] : 0;
                if (TimeStopMinutes > 0 && (Server.Time - p.EntryTime).TotalMinutes >= TimeStopMinutes && mfe < TimeStopMinR)
                {
                    var res = ClosePosition(p);
                    Count("timeStop");
                    Print("Time stop on {0}: best {1:F2}R after {2} min: {3}", p.Id, mfe, TimeStopMinutes, res.IsSuccessful ? "closed" : res.Error.ToString());
                    continue;
                }
                if (TrailStartR > 0 && TrailMode == OrbTrailMode.BarExtreme && mfe >= TrailStartR && Bars.Count > TrailBars + 1)
                {
                    bool sell = p.TradeType == TradeType.Sell;
                    double lvl = sell ? double.MinValue : double.MaxValue;
                    for (int k = 1; k <= TrailBars; k++)
                        lvl = sell ? Math.Max(lvl, Bars.HighPrices.Last(k)) : Math.Min(lvl, Bars.LowPrices.Last(k));
                    double cur = p.StopLoss.Value;
                    bool better = sell ? lvl < cur - Symbol.PipSize && lvl > Symbol.Ask : lvl > cur + Symbol.PipSize && lvl < Symbol.Bid;
                    if (better)
                    {
                        var res = p.ModifyStopLossPrice(lvl);
                        if (!res.IsSuccessful) Print("Bar trail modify failed on {0}: {1}", p.Id, res.Error);
                    }
                }
            }
        }

        protected override void OnBar()
        {
            var nowUtc = Server.Time;
            var local = ToLocal(nowUtc);                        // = open time of the bar now forming
            RollDay(local);

            // 1. Flat at the session close (and optionally during blackouts).
            string blackout = BlackoutReason(nowUtc);
            foreach (var p in MyPositions())
            {
                string why = null;
                if (local.TimeOfDay >= _flatAt) why = "flat-at-close";
                else if (FlattenInBlackout && blackout != null) why = "blackout";
                if (why == null)
                    continue;
                var res = ClosePosition(p);
                Print("{0} close on {1}: {2}", why, p.Id, res.IsSuccessful ? "closed" : res.Error.ToString());
            }

            ManageOnBar();

            // 2. Build the opening range from completed bars inside [open, open + range).
            var lastOpenLocal = ToLocal(Bars.OpenTimes.Last(1));
            var rangeStart = local.Date + _open;
            var rangeEnd = rangeStart.AddMinutes(OpeningRangeMinutes);
            if (lastOpenLocal.Date == local.Date && lastOpenLocal >= rangeStart && local <= rangeEnd)
            {
                if (double.IsNaN(_sessionOpenPrice))
                    _sessionOpenPrice = Bars.OpenPrices.Last(1);
                _rangeHigh = double.IsNaN(_rangeHigh) ? Bars.HighPrices.Last(1) : Math.Max(_rangeHigh, Bars.HighPrices.Last(1));
                _rangeLow = double.IsNaN(_rangeLow) ? Bars.LowPrices.Last(1) : Math.Min(_rangeLow, Bars.LowPrices.Last(1));
            }
            if (!_rangeDone && local >= rangeEnd && !double.IsNaN(_rangeHigh))
            {
                _rangeDone = true;
                _recentRanges.Enqueue(_rangeHigh - _rangeLow);
                while (_recentRanges.Count > 21) _recentRanges.Dequeue();
            }
            if (lastOpenLocal.Date == local.Date && lastOpenLocal.TimeOfDay < _flatAt)
                _lastCloseBeforeFlat = Bars.ClosePrices.Last(1);

            // 3. Feed watchdog during the session.
            if (FeedWatchdogSeconds > 0 && _lastTick != DateTime.MinValue && !_feedWarned
                && (nowUtc - _lastTick).TotalSeconds > FeedWatchdogSeconds && local.TimeOfDay >= _open && local.TimeOfDay < _flatAt)
            {
                _feedWarned = true;
                Print("WARNING: no ticks for {0:F0}s - check connection/feed.", (nowUtc - _lastTick).TotalSeconds);
            }

            // 4. Entry on the first close outside the range.
            // Signal bar = the bar that just closed; it must START by Last Entry (as in the research).
            if (_rangeDone && lastOpenLocal.Date == local.Date && lastOpenLocal >= rangeEnd
                && lastOpenLocal.TimeOfDay <= _lastEntry && _tradesToday < MaxTradesPerDay && MyPositions().Length == 0 && !_entryPending)
            {
                if (EntryMode == OrbEntryMode.CloseBeyond)
                    CheckEntry(nowUtc, lastOpenLocal, rangeEnd, blackout);
                else if (EntryMode == OrbEntryMode.MomentumBar)
                    CheckMomentumBar(nowUtc, lastOpenLocal, rangeEnd, blackout);
            }
        }

        protected override void OnError(Error error)
        {
            Print("Trade operation error: {0}", error.Code);
        }

        private void CheckEntry(DateTime nowUtc, DateTime signalBarLocal, DateTime rangeEnd, string blackout)
        {
            double close = Bars.ClosePrices.Last(1);
            int dir = close > _rangeHigh && SideAllowed(1) ? 1 : close < _rangeLow && SideAllowed(-1) ? -1 : 0;
            if (dir == 0)
                return;
            TryEnter(dir, nowUtc, signalBarLocal, rangeEnd, blackout, close);
        }

        // MomentumBar: the bar that just closed broke the previous bar's high (low) with a bullish
        // (bearish) body AND closed beyond the opening range. Entry at market on the next bar.
        private void CheckMomentumBar(DateTime nowUtc, DateTime signalBarLocal, DateTime rangeEnd, string blackout)
        {
            if (Bars.Count < 3)
                return;
            double c1 = Bars.ClosePrices.Last(1), o1 = Bars.OpenPrices.Last(1);
            double h2 = Bars.HighPrices.Last(2), l2 = Bars.LowPrices.Last(2);
            int raw = c1 > h2 && c1 > o1 && c1 > _rangeHigh ? 1 : c1 < l2 && c1 < o1 && c1 < _rangeLow ? -1 : 0;
            if (raw == 0)
                return;
            if (!SideAllowed(raw))
            {
                if (_dayNote == "no signal") _dayNote = (raw > 0 ? "long" : "short") + " signal blocked by Daily Bias / Allow";
                return;
            }
            int dir = raw;
            TryEnter(dir, nowUtc, signalBarLocal, rangeEnd, blackout, c1);
        }

        // Daily bias from completed daily bars only (no moving averages):
        //   Trend          - long only if the last close is above the close TrendDays earlier, short only if below
        //   MeanReversion  - long only if the last close sits in the bottom MrLongBelow of the last MrDays' range,
        //                    short only if it sits in the top (1 - MrShortAbove)
        private bool SideAllowed(int dir)
        {
            if (dir > 0 ? !AllowLongs : !AllowShorts)
                return false;
            if (DailyBias == OrbDailyBias.None)
                return true;
            int k = _daily.OpenTimes.GetIndexByTime(Server.Time) - 1;        // last COMPLETED daily bar
            if (DailyBias == OrbDailyBias.Trend)
            {
                if (k - TrendDays < 0) { Count("skip_biasWarmup"); return false; }
                double diff = _daily.ClosePrices[k] - _daily.ClosePrices[k - TrendDays];
                return dir > 0 ? diff > 0 : diff < 0;
            }
            if (k - MrDays + 1 < 0) { Count("skip_biasWarmup"); return false; }
            double hi = double.MinValue, lo = double.MaxValue;
            for (int j = k - MrDays + 1; j <= k; j++)
            {
                hi = Math.Max(hi, _daily.HighPrices[j]);
                lo = Math.Min(lo, _daily.LowPrices[j]);
            }
            if (hi <= lo)
                return false;
            double pos = (_daily.ClosePrices[k] - lo) / (hi - lo);
            return dir > 0 ? pos <= MrLongBelow : pos >= MrShortAbove;
        }

        private void TryEnter(int dir, DateTime nowUtc, DateTime signalBarLocal, DateTime rangeEnd, string blackout, double signalPrice)
        {
            // The day's one signal is used up by the first close outside the range, taken or not,
            // exactly as in the research (otherwise a blocked signal would be replaced by a later one).
            _tradesToday++;

            if (!Server.IsConnected || !QuotesValid()) { Count("skip_noQuotes"); return; }
            if (blackout != null) { Count("skip_blackout"); Print("Signal skipped: {0}", blackout); return; }
            string guard = BreakerCheck() ?? DayGuard();
            if (guard != null) { Count("skip_" + guard); return; }

            double mult = 1.0;
            string regime = "n/a";
            if (UseFirmState && !IsBacktesting)
            {
                string why;
                if (!FirmStateOk(nowUtc, out why))
                {
                    Count("skip_firmState");
                    Print("Signal skipped: {0}", why);
                    return;
                }
                regime = _firm.Regime;
                double m;
                if (_firm.Multipliers.TryGetValue(Archetype, out m)) mult = m;
                if (mult <= 0) { Count("skip_regime"); Print("Signal skipped: regime {0} multiplier 0.", regime); return; }
            }

            double atr = DailyAtr();
            double width = _rangeHigh - _rangeLow;
            if (double.IsNaN(atr) || atr <= 0 || width <= 0) { Count("skip_noAtr"); return; }
            if (MinRangeAtr > 0 && width < MinRangeAtr * atr) { Count("skip_rangeSmall"); return; }
            if (MaxRangeAtr > 0 && width > MaxRangeAtr * atr) { Count("skip_rangeLarge"); return; }
            if (MaxRangeVsMedian > 0)
            {
                double med20 = _recentRanges.Count > 10 ? Median(_recentRanges.Take(_recentRanges.Count - 1)) : double.NaN;
                if (double.IsNaN(med20)) { Count("skip_nrWarmup"); return; }
                if (width > MaxRangeVsMedian * med20) { Count("skip_notNarrow"); return; }
            }

            double spread = (Symbol.Ask - Symbol.Bid) / Symbol.PipSize;
            if (MaxSpreadPips > 0 && spread > MaxSpreadPips) { Count("skip_spread"); return; }

            double entryRef = dir > 0 ? Symbol.Ask : Symbol.Bid;
            double structural = StopMode == OrbStopMode.RangeMultiple ? width * StopRangeMult
                : StopMode == OrbStopMode.RangeMid ? (entryRef - (_rangeHigh + _rangeLow) / 2) * dir
                : StopMode == OrbStopMode.SignalBar ? (entryRef - (dir > 0 ? SignalBarLow() : SignalBarHigh())) * dir
                : (entryRef - (dir > 0 ? _rangeLow : _rangeHigh)) * dir;
            if (structural <= 0) { Count("skip_beyondStop"); return; }
            double stopDist = Math.Max(structural, MinStopAtr * atr);
            if (MaxStopAtr > 0 && stopDist > MaxStopAtr * atr) { Count("skip_stopTooWide"); return; }
            double stopPips = stopDist / Symbol.PipSize;
            double volume = SizePosition(stopPips, mult);
            if (volume <= 0)
            {
                double oneLot = Symbol.VolumeInUnitsMin * (stopPips + RoundTurnCostPips) * Symbol.PipValue;
                Print("Signal skipped (size): stop {0:F1} pips -> the minimum {1} units would risk {2:F2} = {3:F2}% of equity {4:F2}; " +
                      "limit {5}% (Max Risk % if Min Lot Forced). Needs equity >= {6:F0}.", stopPips, Symbol.VolumeInUnitsMin, oneLot,
                      oneLot / Account.Equity * 100, Account.Equity, MaxRiskPercent, oneLot / (MaxRiskPercent / 100.0));
                Count("skip_minVolumeRisk");
                return;
            }

            var side = dir > 0 ? TradeType.Buy : TradeType.Sell;
            double refPrice = dir > 0 ? Symbol.Ask : Symbol.Bid;
            double? tpPips = TargetR > 0 ? stopPips * TargetR : (double?)null;
            string comment = string.Format(CultureInfo.InvariantCulture, "{0}|R={1:F8}|V={2:F2}", CommentPrefix, stopDist, volume);
            double med = _recentRanges.Count > 5 ? Median(_recentRanges.Take(_recentRanges.Count - 1)) : double.NaN;
            var info = new EntryInfo
            {
                SpreadPips = spread, StopPips = stopPips, Hour = nowUtc.Hour,
                RangeAtr = width / atr, RangeVs20 = med > 0 ? width / med : double.NaN,
                GapAtr = double.IsNaN(_prevSessionClose) ? double.NaN : (_sessionOpenPrice - _prevSessionClose) / atr,
                MinutesAfter = (signalBarLocal - rangeEnd).TotalMinutes, Mult = mult, Regime = regime,
            };
            double rangeLow = _rangeLow, rangeHigh = _rangeHigh;
            Print("Signal {0} ({1}): {2} outside range {3}-{4}; sending {5} units, stop {6:F1} pips.",
                side, EntryMode, signalPrice, _rangeLow, _rangeHigh, volume, stopPips);
            _entryPending = true;
            // Asynchronous: the fill is handled in the callback, so the cBot thread is never blocked
            // waiting for the server (a blocked handler is what cTrader aborts "by timeout").
            ExecuteMarketRangeOrderAsync(side, SymbolName, volume, MaxSlippagePips, refPrice, BotLabel, stopPips, tpPips, comment,
                result => OnEntryResult(result, side, dir, volume, refPrice, stopDist, info, rangeLow, rangeHigh));
        }

        private void OnEntryResult(TradeResult result, TradeType side, int dir, double volume, double refPrice,
            double stopDist, EntryInfo info, double rangeLow, double rangeHigh)
        {
            _entryPending = false;
            if (result == null || !result.IsSuccessful || result.Position == null)
            {
                Count("entryFailed");
                Print("Entry failed: {0}", result == null ? "no result" : result.Error.ToString());
                return;
            }
            Count("taken");
            var pos = result.Position;
            info.SlipPips = (pos.EntryPrice - refPrice) * dir / Symbol.PipSize;
            _entryInfo[pos.Id] = info;
            double risk = volume * (info.StopPips + RoundTurnCostPips) * Symbol.PipValue;
            Print("{0} {1} units @ {2} | range {3}-{4} | stop {5:F1} pips | risk {6:F2} ({7:F2}%) x{8} | spread {9:F1} slip {10:F1}",
                side, volume, pos.EntryPrice, rangeLow, rangeHigh, info.StopPips, risk, risk / Account.Equity * 100, info.Mult,
                info.SpreadPips, info.SlipPips);
            if (!pos.StopLoss.HasValue)
                GuardNakedPosition(pos, stopDist);
        }

        // ---------- Day roll ----------
        private void RollDay(DateTime local)
        {
            if (local.Date == _day)
                return;
            if (_day != DateTime.MinValue && _day.DayOfWeek != DayOfWeek.Saturday && _day.DayOfWeek != DayOfWeek.Sunday)
            {
                // One line per session: why it did or did not trade. Read these before changing parameters.
                double w = _rangeHigh - _rangeLow;
                double med = _recentRanges.Count > 1 ? Median(_recentRanges.Take(_recentRanges.Count - 1)) : double.NaN;
                Print("DAY {0:yyyy-MM-dd}: range {1} ({2} x median) -> {3}", _day,
                    double.IsNaN(w) ? "n/a" : w.ToString("F1", CultureInfo.InvariantCulture),
                    double.IsNaN(w) || double.IsNaN(med) || med <= 0 ? "n/a" : (w / med).ToString("F2", CultureInfo.InvariantCulture),
                    _dayNote);
                Count(_dayNote == "TRADED" ? "day_traded" : "day_" + _dayNote.Replace(' ', '_'));
            }
            _dayNote = "no signal";
            if (_day != DateTime.MinValue && !double.IsNaN(_lastCloseBeforeFlat))
                _prevSessionClose = _lastCloseBeforeFlat;
            _day = local.Date;
            _rangeHigh = _rangeLow = _sessionOpenPrice = double.NaN;
            _rangeDone = false;
            _tradesToday = 0;
            _lastCloseBeforeFlat = double.NaN;
        }

        // ---------- Firm state and blackouts ----------
        private string BlackoutReason(DateTime nowUtc)
        {
            var before = TimeSpan.FromMinutes(BlackoutBeforeMinutes);
            var after = TimeSpan.FromMinutes(BlackoutAfterMinutes);
            foreach (var e in _manualEvents)
                if (nowUtc >= e - before && nowUtc < e + after)
                    return string.Format("manual blackout around {0:yyyy-MM-dd HH:mm} UTC", e);
            if (!UseFirmState || IsBacktesting)
                return null;
            LoadFirmState(nowUtc);
            if (_firm == null)
                return null;                                   // handled as a firm-state failure at entry
            foreach (var b in _firm.Blackouts)
            {
                if (nowUtc < b.StartUtc || nowUtc >= b.EndUtc)
                    continue;
                bool ccy = b.Currencies != null && b.Currencies.Any(c => _newsCcy.Contains(c.ToUpperInvariant()));
                bool sym = b.Symbols != null && b.Symbols.Any(s => string.Equals(s, SymbolName, StringComparison.OrdinalIgnoreCase));
                if (ccy || sym)
                    return string.Format("news blackout: {0} until {1:HH:mm} UTC", b.Title, b.EndUtc);
            }
            return null;
        }

        private bool FirmStateOk(DateTime nowUtc, out string why)
        {
            LoadFirmState(nowUtc);
            if (_firm == null)
            {
                why = "firm state file missing or unreadable: no new entries";
                return false;
            }
            if ((nowUtc - _firm.AsOfUtc).TotalHours > MaxFirmStateAgeHours)
            {
                why = string.Format("firm state is {0:F0} h old (max {1}): no new entries", (nowUtc - _firm.AsOfUtc).TotalHours, MaxFirmStateAgeHours);
                return false;
            }
            why = null;
            return true;
        }

        private void LoadFirmState(DateTime nowUtc)
        {
            if ((nowUtc - _firmLoadedAt).TotalMinutes < 5 && _firm != null)
                return;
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
                                Symbols = b.TryGetProperty("symbols", out var s) ? s.EnumerateArray().Select(x => x.GetString()).ToArray() : new string[0],
                            });
                    _firm = fs;
                }
            }
            catch (Exception e)
            {
                _firm = null;                                   // unreadable = no new entries
                WarnFirm(nowUtc, "Firm state unreadable: " + e.Message);
            }
        }

        private void WarnFirm(DateTime nowUtc, string msg)
        {
            if ((nowUtc - _lastFirmWarn).TotalHours < 1)
                return;
            _lastFirmWarn = nowUtc;
            Print(msg);
        }

        // ---------- Risk ----------
        private double SizePosition(double stopPips, double mult)
        {
            double perUnit = (stopPips + RoundTurnCostPips) * Symbol.PipValue;
            if (perUnit <= 0 || double.IsNaN(perUnit))
                return 0;
            double riskPct = RiskPercent * Math.Min(mult, 1.0);
            double raw = Account.Equity * riskPct / 100.0 / perUnit;
            double volume;
            if (raw >= Symbol.VolumeInUnitsMin)
                volume = Symbol.NormalizeVolumeInUnits(raw, RoundingMode.Down);
            else if (Symbol.VolumeInUnitsMin * perUnit <= Account.Equity * MaxRiskPercent / 100.0)
                volume = Symbol.VolumeInUnitsMin;
            else
                return 0;
            volume = Math.Min(volume, Symbol.VolumeInUnitsMax);
            double cap = Account.Equity * Math.Max(riskPct, MaxRiskPercent) / 100.0;
            return volume * perUnit > cap * 1.0001 ? 0 : volume;
        }

        private List<(DateTime Closed, double R)> ClosedR(DateTime sinceUtc)
        {
            return History.Where(t => t.Label == BotLabel && t.SymbolName == SymbolName && t.EntryTime >= sinceUtc)
                .GroupBy(t => t.PositionId)
                .Select(g =>
                {
                    double r, vol;
                    ParseComment(g.First().Comment, out r, out vol);
                    double riskMoney = r > 0 && vol > 0 ? (r / Symbol.PipSize + RoundTurnCostPips) * Symbol.PipValue * vol : 0;
                    double net = g.Sum(t => t.NetProfit);
                    return (Closed: g.Max(t => t.ClosingTime), R: riskMoney > 0 ? net / riskMoney : (net < 0 ? -1.0 : 0.0));
                })
                .OrderByDescending(x => x.Closed).ToList();
        }

        private string DayGuard()
        {
            var dayStartUtc = TimeZoneInfo.ConvertTimeToUtc(_day, _tz);
            return ClosedR(dayStartUtc).Sum(x => x.R) <= -DailyLossLimitR ? "dailyLoss" : null;
        }

        private string BreakerCheck()
        {
            if (_breakerTripped)
                return "breaker";
            if (MaxDrawdownPct > 0 && _peakEquity > 0 && (_peakEquity - Account.Equity) / _peakEquity * 100 >= MaxDrawdownPct)
            {
                _breakerTripped = true;
                Print("BREAKER: equity {0:F2} is {1:F1}% below peak {2:F2}. No new entries; review, then restart with Reset Drawdown Peak On Start.",
                    Account.Equity, (_peakEquity - Account.Equity) / _peakEquity * 100, _peakEquity);
                return "breaker";
            }
            if (WeeklyLossLimitR > 0)
            {
                var today = Server.Time.Date;
                var monday = today.AddDays(-(((int)today.DayOfWeek + 6) % 7));
                if (ClosedR(monday).Sum(x => x.R) <= -WeeklyLossLimitR)
                    return "weeklyLoss";
            }
            return null;
        }

        private void Trail(Position p, bool sell)
        {
            double atr = DailyAtr();
            if (double.IsNaN(atr) || atr <= 0)
                return;
            double dist = TrailAtr * atr;
            double candidate = sell ? Symbol.Ask + dist : Symbol.Bid - dist;
            double cur = p.StopLoss.Value;
            bool better = sell ? candidate < cur - Symbol.PipSize : candidate > cur + Symbol.PipSize;
            if (!better)
                return;
            var res = p.ModifyStopLossPrice(candidate);
            if (!res.IsSuccessful)
                Print("Trail modify failed on {0}: {1}", p.Id, res.Error);
        }

        private void GuardNakedPosition(Position p, double r)
        {
            double sl = p.TradeType == TradeType.Buy ? p.EntryPrice - r : p.EntryPrice + r;
            var res = p.ModifyStopLossPrice(sl);
            if (res.IsSuccessful)
            {
                Print("Re-applied missing stop on {0} at {1}.", p.Id, sl);
                return;
            }
            Print("CRITICAL: position {0} has no stop and SL could not be set ({1}) - closing.", p.Id, res.Error);
            ClosePosition(p);
        }

        private void OnPositionClosed(PositionClosedEventArgs args)
        {
            var p = args.Position;
            if (p.Label != BotLabel || p.SymbolName != SymbolName)
                return;
            double r, vol;
            if (!ParseComment(p.Comment, out r, out vol))
                return;
            double riskMoney = (r / Symbol.PipSize + RoundTurnCostPips) * Symbol.PipValue * vol;
            var deals = History.Where(t => t.PositionId == p.Id).ToList();
            double net = deals.Count > 0 ? deals.Sum(t => t.NetProfit) : p.NetProfit;
            double[] ex;
            _excursion.TryGetValue(p.Id, out ex);
            EntryInfo ei;
            _entryInfo.TryGetValue(p.Id, out ei);
            _excursion.Remove(p.Id);
            _entryInfo.Remove(p.Id);
            _breakevenDone.Remove(p.Id);
            _partialDone.Remove(p.Id);
            double rr = riskMoney > 0 ? net / riskMoney : 0;
            var ci = CultureInfo.InvariantCulture;
            Print(string.Format(ci, "RLOG2,{0},{1},{2:yyyy-MM-dd HH:mm},{3:yyyy-MM-dd HH:mm},{4:F2},{5:F2},{6:F2},{7:F2},{8},{9},{10:F1},{11:F1},{12:F1},{13:F1},{14:F2}",
                p.Id, p.TradeType, p.EntryTime, Server.Time, (Server.Time - p.EntryTime).TotalHours, rr,
                ex != null ? ex[0] : 0, ex != null ? ex[1] : 0, args.Reason,
                ei != null ? ei.Hour : p.EntryTime.Hour, ei != null ? ei.StopPips : r / Symbol.PipSize,
                ei != null ? ei.SpreadPips : double.NaN, ei != null ? ei.SlipPips : double.NaN, RoundTurnCostPips, net));
            if (ei != null)
                Print(string.Format(ci, "ORBF,{0},{1:F4},{2:F4},{3:F4},{4:F0},{5},{6:F2}",
                    p.Id, ei.RangeAtr, ei.RangeVs20, ei.GapAtr, ei.MinutesAfter, ei.Regime, ei.Mult));
        }

        // ---------- Helpers ----------
        // Signal bar for the SignalBar stop: the bar that just closed (CloseBeyond / MomentumBar) or the
        // bar forming now (StopBreak, which enters on ticks).
        private double SignalBarLow() { return EntryMode == OrbEntryMode.StopBreak ? Bars.LowPrices.LastValue : Bars.LowPrices.Last(1); }
        private double SignalBarHigh() { return EntryMode == OrbEntryMode.StopBreak ? Bars.HighPrices.LastValue : Bars.HighPrices.Last(1); }

        private double DailyAtr()
        {
            int k = _daily.OpenTimes.GetIndexByTime(Server.Time) - 1;    // last COMPLETED daily bar
            return k >= AtrPeriod ? _dailyAtr.Result[k] : double.NaN;
        }

        private DateTime ToLocal(DateTime utc)
        {
            return TimeZoneInfo.ConvertTimeFromUtc(DateTime.SpecifyKind(utc, DateTimeKind.Utc), _tz);
        }

        private static readonly Dictionary<string, string> IanaToWindows = new Dictionary<string, string>
        {
            { "America/New_York", "Eastern Standard Time" }, { "America/Chicago", "Central Standard Time" },
            { "Europe/London", "GMT Standard Time" }, { "Europe/Berlin", "W. Europe Standard Time" },
            { "Europe/Frankfurt", "W. Europe Standard Time" }, { "Asia/Tokyo", "Tokyo Standard Time" },
            { "Asia/Hong_Kong", "China Standard Time" }, { "Australia/Sydney", "AUS Eastern Standard Time" },
        };

        private static TimeZoneInfo FindTimeZone(string id)
        {
            foreach (var cand in new[] { id, IanaToWindows.TryGetValue(id ?? "", out var w) ? w : null })
            {
                if (string.IsNullOrWhiteSpace(cand))
                    continue;
                try { return TimeZoneInfo.FindSystemTimeZoneById(cand); }
                catch (TimeZoneNotFoundException) { }
                catch (InvalidTimeZoneException) { }
            }
            return null;
        }

        private static double Median(IEnumerable<double> xs)
        {
            var a = xs.OrderBy(x => x).ToArray();
            if (a.Length == 0) return double.NaN;
            return a.Length % 2 == 1 ? a[a.Length / 2] : (a[a.Length / 2 - 1] + a[a.Length / 2]) / 2;
        }

        private static bool ParseComment(string comment, out double r, out double vol)
        {
            r = 0;
            vol = 0;
            if (string.IsNullOrEmpty(comment) || !comment.StartsWith(CommentPrefix))
                return false;
            foreach (var part in comment.Split('|'))
            {
                if (part.StartsWith("R="))
                    double.TryParse(part.Substring(2), NumberStyles.Float, CultureInfo.InvariantCulture, out r);
                else if (part.StartsWith("V="))
                    double.TryParse(part.Substring(2), NumberStyles.Float, CultureInfo.InvariantCulture, out vol);
            }
            return r > 0;
        }

        private static bool ReadR(Position p, out double r)
        {
            double vol;
            return ParseComment(p.Comment, out r, out vol);
        }

        private Position[] MyPositions()
        {
            return Positions.FindAll(BotLabel, SymbolName);
        }

        private bool QuotesValid()
        {
            return !double.IsNaN(Symbol.Bid) && !double.IsNaN(Symbol.Ask) && Symbol.Bid > 0 && Symbol.Ask >= Symbol.Bid;
        }

        private void Count(string key)
        {
            int n;
            _stats.TryGetValue(key, out n);
            _stats[key] = n + 1;
            if (key.StartsWith("skip_") || key == "taken" || key == "entryFailed")
                _dayNote = key == "taken" ? "TRADED" : key;
        }

        private double ReadPeak()
        {
            if (IsBacktesting)
                return 0;                                       // each backtest starts from its own equity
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
            if (IsBacktesting || v <= _savedPeak)
                return;
            _savedPeak = v;
            try { LocalStorage.SetString(PeakStorageKey(), v.ToString("R", CultureInfo.InvariantCulture)); }
            catch (Exception) { /* non-fatal: the breaker still works in-session */ }
        }

        private string PeakStorageKey()
        {
            // cTrader keys: Latin letters, digits and inner spaces only.
            var raw = BotLabel + " " + Account.Number + " peakEquity";
            var key = new string(raw.Select(ch => (ch < 128 && char.IsLetterOrDigit(ch)) ? ch : ' ').ToArray());
            return string.Join(" ", key.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries));
        }

        private static TimeSpan? ParseTime(string s)
        {
            TimeSpan t;
            if (string.IsNullOrWhiteSpace(s))
                return null;
            return TimeSpan.TryParseExact(s.Trim(), "hh\\:mm", CultureInfo.InvariantCulture, out t) ? t : (TimeSpan?)null;
        }

        private List<DateTime> ParseEvents(string list)
        {
            var events = new List<DateTime>();
            foreach (var s in (list ?? "").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                DateTime t;
                if (DateTime.TryParseExact(s.Trim(), "yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture,
                        DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out t))
                    events.Add(t);
                else
                    Print("Ignoring invalid blackout time '{0}'.", s);
            }
            return events;
        }
    }
}
