// Trend sleeve: long-or-flat daily trend rule, ONE instance per symbol (BTCUSD, ETHUSD, XAUUSD ...).
// Research: fund/research/second_sleeve.py, docs/SECOND_SLEEVE.md (rule declared before testing).
// Second strategy next to IndexPullbackBot: weekly correlation with the pullback sleeve was
// +0.11 (crypto) and +0.02 (gold), so it adds return without stacking the same risk.
//
// Rule (checked once per day, when the broker's daily bar opens, on the bar that just closed)
//   * Entry : close > SMA(`SMA Period`) of daily closes -> buy at market (slippage capped).
//             Tested: crypto SMA 100, gold SMA 200.
//   * Exit  : close <= SMA -> close the position at market. This is the tested exit, and it acts as
//             the trailing exit: the SMA rises behind a trend.
//   * Hard stop : server-side stop `Disaster Stop (x ATR)` (5) x ATR(20) below the fill, set with the
//             order. In the research a 5 x ATR stop was never reached before the SMA exit, so it costs
//             nothing in the test and protects against gaps, flash crashes and a dead bot.
//   * Optional trailing stop (`Trail Disaster Stop`, off): moves the hard stop up daily to
//             close - k x ATR. NOT part of the tested rule.
//   * After a hard-stop exit there is no re-entry until a daily close at or below the SMA (the
//     trend must reset). Rebuilt from History after a restart.
//
// Sizing (all parameters)
//   * Notional = equity x `Allocation %` (crypto tested at 15-35 %, gold 50-100 %; unleveraged).
//   * Capped so the loss at the hard stop is <= `Max Risk % at Stop` of equity (high volatility ->
//     smaller position).
//   * Below the broker's minimum volume: the minimum is used only if it stays within both caps;
//     otherwise the signal is skipped and the log says what equity is needed.
//
// Safety: quote validation, connection and market-open checks, spread filter (% of price), slippage
// cap (% of price), naked-position guard, exit retries on every tick until flat, persisted equity
// peak with a drawdown breaker, optional delay after the daily open (news rule).
using System;
using System.Globalization;
using System.Linq;
using cAlgo.API;
using cAlgo.API.Internals;

namespace cAlgo.Robots
{
    [Robot(AccessRights = AccessRights.None, AddIndicators = false)]
    public class TrendSleeveBot : Robot
    {
        private const string CodeVersion = "2026-12-16 (first release)";

        // ---------- Rule ----------
        [Parameter("SMA Period (daily closes)", DefaultValue = 100, MinValue = 10, Group = "Rule")]
        public int SmaPeriod { get; set; }

        [Parameter("ATR Period (daily)", DefaultValue = 20, MinValue = 5, Group = "Rule")]
        public int AtrPeriod { get; set; }

        [Parameter("Disaster Stop (x ATR)", DefaultValue = 5.0, MinValue = 1.0, Group = "Rule")]
        public double StopAtr { get; set; }

        [Parameter("Trail Disaster Stop (untested)", DefaultValue = false, Group = "Rule")]
        public bool TrailStop { get; set; }

        // ---------- Risk ----------
        [Parameter("Allocation % (notional of equity)", DefaultValue = 20.0, MinValue = 1.0, MaxValue = 300.0, Group = "Risk")]
        public double AllocationPercent { get; set; }

        [Parameter("Max Allocation % if Min Lot Forced", DefaultValue = 40.0, MinValue = 1.0, Group = "Risk")]
        public double MaxAllocationPercent { get; set; }

        [Parameter("Max Risk % at Stop", DefaultValue = 4.0, MinValue = 0.1, Group = "Risk")]
        public double MaxRiskPercent { get; set; }

        [Parameter("Max Drawdown % (no new entries)", DefaultValue = 30.0, MinValue = 0.0, Group = "Risk")]
        public double MaxDrawdownPercent { get; set; }

        // ---------- Execution ----------
        [Parameter("Max Spread (% of price)", DefaultValue = 0.5, MinValue = 0.0, Group = "Execution")]
        public double MaxSpreadPct { get; set; }

        [Parameter("Max Slippage (% of price)", DefaultValue = 0.3, MinValue = 0.0, Group = "Execution")]
        public double MaxSlippagePct { get; set; }

        [Parameter("Delay After Daily Open (min)", DefaultValue = 0, MinValue = 0, Group = "Execution")]
        public int DelayMinutes { get; set; }

        [Parameter("Entry Window (hours after daily open)", DefaultValue = 12, MinValue = 1, Group = "Execution")]
        public int EntryWindowHours { get; set; }

        [Parameter("Label", DefaultValue = "TrendSleeve", Group = "Execution")]
        public string BotLabel { get; set; }

        private Bars _daily;
        private DateTime _decidedFor = DateTime.MinValue;   // OpenTime of the daily bar already decided on
        private DateTime _lastBar = DateTime.MinValue;
        private bool _entryPending, _exitPending;
        private int _attempts;                               // entry attempts on the current daily bar
        private DateTime _spreadNotedFor = DateTime.MinValue;
        private double _peak, _savedPeak;

        protected override void OnStart()
        {
            Print("TrendSleeveBot code version {0}", CodeVersion);
            _daily = MarketData.GetBars(TimeFrame.Daily, SymbolName);
            int need = Math.Max(SmaPeriod, AtrPeriod) + 5;
            int guard = 0;
            while (_daily.Count < need && guard++ < 20)
                if (_daily.LoadMoreHistory() <= 0) break;
            if (_daily.Count < need)
                Print("WARNING: only {0} daily bars, {1} needed; no signals until enough history.", _daily.Count, need);

            _peak = Math.Max(ReadPeak(), Account.Equity);
            Server.Connected += () => Print("Reconnected.");
            Server.Disconnected += () => Print("Disconnected: no orders until the connection is back.");
            Positions.Closed += a =>
            {
                if (a.Position.Label == BotLabel && a.Position.SymbolName == SymbolName)
                    Print("CLOSED {0} {1}: {2} net {3:F2} {4}", SymbolName, a.Position.Id, a.Reason, a.Position.NetProfit, Account.Asset.Name);
            };
            PrintSizing();
            Print("Position now: {0}", Own() == null ? "flat" : "long " + Own().VolumeInUnits + " units");
        }

        protected override void OnTick()
        {
            double eq = Account.Equity;
            if (eq > _peak) { _peak = eq; SavePeak(eq); }

            var pos = Own();
            if (_exitPending && pos != null) { TryClose(pos, "retry"); return; }
            if (_exitPending && pos == null) _exitPending = false;

            if (_daily.Count < Math.Max(SmaPeriod, AtrPeriod) + 2) return;
            DateTime barOpen = _daily.OpenTimes.LastValue;
            if (barOpen == _decidedFor) return;
            if (Server.Time < barOpen.AddMinutes(DelayMinutes)) return;
            if (!Ready()) return;

            if (barOpen != _lastBar) { _lastBar = barOpen; _attempts = 0; }
            _decidedFor = barOpen;
            Decide(pos, barOpen);
        }

        private void Decide(Position pos, DateTime barOpen)
        {
            int i = _daily.Count - 2;                       // last CLOSED daily bar
            double close = _daily.ClosePrices[i];
            double sma = Sma(i);
            double atr = Atr(i);
            string ind = string.Format(CultureInfo.InvariantCulture, "{0} {1:yyyy-MM-dd} close {2} SMA{3} {4:F5} ATR{5} {6:F5}",
                SymbolName, _daily.OpenTimes[i], close, SmaPeriod, sma, AtrPeriod, atr);

            if (pos != null)
            {
                if (close <= sma)
                {
                    Print("{0} -> EXIT (close <= SMA)", ind);
                    TryClose(pos, "signal");
                }
                else
                {
                    if (TrailStop) Trail(pos, close - StopAtr * atr);
                    Print("{0} -> HOLD", ind);
                }
                return;
            }

            if (close <= sma) { Print("{0} -> flat", ind); return; }
            if (Server.Time > barOpen.AddHours(EntryWindowHours)) { Print("{0} -> entry window passed, wait for next bar", ind); return; }
            if (!Armed(i)) { Print("{0} -> no re-entry: stopped out, waiting for a close at/below the SMA", ind); return; }
            if (MaxDrawdownPercent > 0 && Account.Equity < _peak * (1 - MaxDrawdownPercent / 100.0))
            {
                Print("{0} -> skipped: equity {1:F2} is more than {2}% below peak {3:F2}", ind, Account.Equity, MaxDrawdownPercent, _peak);
                return;
            }
            if (MaxSpreadPct > 0 && Symbol.Ask - Symbol.Bid > MaxSpreadPct / 100.0 * Symbol.Ask)
            {
                if (_spreadNotedFor != barOpen)
                    Print("{0} -> waiting: spread {1} above {2}% of price; retrying on later ticks", ind, Symbol.Ask - Symbol.Bid, MaxSpreadPct);
                _spreadNotedFor = barOpen;
                _decidedFor = DateTime.MinValue;            // try again on a later tick in the window
                return;
            }
            if (_entryPending) return;
            if (_attempts >= 3) { Print("{0} -> no entry: 3 failed attempts on this bar", ind); return; }
            _attempts++;

            double stopDist = StopAtr * atr;
            string why;
            double volume = Size(stopDist, out why);
            if (volume <= 0) { Print("{0} -> BUY skipped: {1}", ind, why); return; }

            double stopPips = stopDist / Symbol.PipSize;
            double slipPips = Math.Max(1, MaxSlippagePct / 100.0 * Symbol.Ask / Symbol.PipSize);
            double refPrice = Symbol.Ask;
            Print("{0} -> BUY {1} units ({2}), stop {3:F1} pips", ind, volume, why, stopPips);
            _entryPending = true;
            ExecuteMarketRangeOrderAsync(TradeType.Buy, SymbolName, volume, slipPips, refPrice, BotLabel, stopPips, null,
                "TrendSleeve SMA" + SmaPeriod, r => OnEntry(r, stopDist, refPrice));
        }

        private void OnEntry(TradeResult r, double stopDist, double refPrice)
        {
            _entryPending = false;
            if (r == null || !r.IsSuccessful || r.Position == null)
            {
                Print("ENTRY FAILED {0} (attempt {1}/3): {2}", SymbolName, _attempts, r == null ? "no result" : r.Error.ToString());
                _decidedFor = DateTime.MinValue;
                return;
            }
            var p = r.Position;
            Print("FILLED {0} {1} units @ {2} (slippage {3:F1} pips), stop {4}", SymbolName, p.VolumeInUnits, p.EntryPrice,
                (p.EntryPrice - refPrice) / Symbol.PipSize, p.StopLoss.HasValue ? p.StopLoss.Value.ToString(CultureInfo.InvariantCulture) : "MISSING");
            if (!p.StopLoss.HasValue)
            {
                var res = p.ModifyStopLossPrice(p.EntryPrice - stopDist);
                if (!res.IsSuccessful)
                {
                    Print("CRITICAL {0}: position {1} has no stop and it could not be set ({2}) - closing.", SymbolName, p.Id, res.Error);
                    TryClose(p, "no stop");
                }
            }
        }

        // ---------- sizing ----------
        // Account-currency value of a 1.0 price move for 1 unit.
        private double ValuePerPricePerUnit() { return Symbol.PipValue / Symbol.PipSize; }

        private double Size(double stopDist, out string why)
        {
            double eq = Account.Equity;
            double perUnit = ValuePerPricePerUnit();
            double price = Symbol.Ask;
            if (perUnit <= 0 || price <= 0 || stopDist <= 0) { why = "invalid symbol data"; return 0; }

            double raw = eq * AllocationPercent / 100.0 / (price * perUnit);
            double riskCapUnits = eq * MaxRiskPercent / 100.0 / (stopDist * perUnit);
            string capNote = "";
            if (raw > riskCapUnits) { raw = riskCapUnits; capNote = ", cut to the risk cap"; }

            double vol = Symbol.NormalizeVolumeInUnits(raw, RoundingMode.Down);
            if (vol < Symbol.VolumeInUnitsMin)
            {
                double minUnits = Symbol.VolumeInUnitsMin;
                double alloc = minUnits * price * perUnit / eq * 100;
                double risk = minUnits * stopDist * perUnit / eq * 100;
                if (alloc <= MaxAllocationPercent && risk <= MaxRiskPercent)
                {
                    vol = minUnits;
                    capNote += ", broker minimum used";
                }
                else
                {
                    double needEq = minUnits * Math.Max(price * perUnit / (AllocationPercent / 100.0), stopDist * perUnit / (MaxRiskPercent / 100.0));
                    why = string.Format(CultureInfo.InvariantCulture,
                        "minimum volume {0} = {1:F0}% of equity, {2:F1}% risk at stop (caps {3}% / {4}%); needs equity ~{5:F0} {6}",
                        minUnits, alloc, risk, MaxAllocationPercent, MaxRiskPercent, needEq, Account.Asset.Name);
                    return 0;
                }
            }
            if (vol > Symbol.VolumeInUnitsMax) vol = Symbol.NormalizeVolumeInUnits(Symbol.VolumeInUnitsMax, RoundingMode.Down);
            why = string.Format(CultureInfo.InvariantCulture, "{0:F1}% of equity, {1:F2}% risk at stop{2}",
                vol * price * perUnit / eq * 100, vol * stopDist * perUnit / eq * 100, capNote);
            return vol;
        }

        private void PrintSizing()
        {
            if (_daily.Count < AtrPeriod + 2 || Symbol.Ask <= 0) return;
            double stopDist = StopAtr * Atr(_daily.Count - 2);
            string why;
            double v = Size(stopDist, out why);
            Print("Sizing check {0}: equity {1:F2} {2}, min volume {3}, step {4} -> {5}",
                SymbolName, Account.Equity, Account.Asset.Name, Symbol.VolumeInUnitsMin, Symbol.VolumeInUnitsStep,
                v > 0 ? v + " units (" + why + ")" : "CANNOT TRADE: " + why);
        }

        // ---------- indicators on closed bars ----------
        private double Sma(int i)
        {
            double s = 0;
            for (int k = i - SmaPeriod + 1; k <= i; k++) s += _daily.ClosePrices[k];
            return s / SmaPeriod;
        }

        private double Atr(int i)
        {
            double s = 0;
            for (int k = i - AtrPeriod + 1; k <= i; k++)
            {
                double pc = _daily.ClosePrices[k - 1];
                s += Math.Max(_daily.HighPrices[k], pc) - Math.Min(_daily.LowPrices[k], pc);
            }
            return s / AtrPeriod;
        }

        // ---------- state ----------
        private Position Own()
        {
            return Positions.FirstOrDefault(p => p.Label == BotLabel && p.SymbolName == SymbolName);
        }

        // Re-entry is allowed unless the last exit was followed by no close at or below the SMA.
        private bool Armed(int lastClosed)
        {
            var last = History.Where(t => t.Label == BotLabel && t.SymbolName == SymbolName)
                              .OrderByDescending(t => t.ClosingTime).FirstOrDefault();
            if (last == null) return true;
            for (int i = lastClosed; i > SmaPeriod; i--)
            {
                DateTime barClose = _daily.OpenTimes[i + 1];
                if (barClose < last.ClosingTime.AddHours(-1)) break;
                if (_daily.ClosePrices[i] <= Sma(i)) return true;
            }
            return false;
        }

        private bool Ready()
        {
            if (!Server.IsConnected) return false;
            if (Symbol.Bid <= 0 || Symbol.Ask <= 0 || Symbol.Ask < Symbol.Bid || double.IsNaN(Symbol.Bid)) return false;
            if (!IsBacktesting && !Symbol.MarketHours.IsOpened()) return false;
            return true;
        }

        private void Trail(Position p, double level)
        {
            level = Math.Round(level, Symbol.Digits);
            if (p.StopLoss.HasValue && level <= p.StopLoss.Value) return;
            if (level >= Symbol.Bid) return;
            var res = p.ModifyStopLossPrice(level);
            Print(res.IsSuccessful ? "Stop trailed to {0}" : "Trail failed ({1})", level, res.Error);
        }

        private void TryClose(Position p, string why)
        {
            _exitPending = true;
            var res = ClosePosition(p);
            if (res.IsSuccessful) { _exitPending = false; return; }
            Print("EXIT FAILED ({0}) {1} {2}: {3}. Retrying on the next tick.", why, SymbolName, p.Id, res.Error);
        }

        protected override void OnError(Error error)
        {
            Print("Trade operation error: {0}", error.Code);
        }

        // ---------- persisted equity peak ----------
        private double ReadPeak()
        {
            if (IsBacktesting) return 0;
            try
            {
                double v;
                var s = LocalStorage.GetString(PeakKey());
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
            if (IsBacktesting || v <= _savedPeak * 1.001) return;
            _savedPeak = v;
            try { LocalStorage.SetString(PeakKey(), v.ToString("R", CultureInfo.InvariantCulture)); }
            catch (Exception) { /* non-fatal: the breaker still works in-session */ }
        }

        private string PeakKey()
        {
            var raw = BotLabel + " " + SymbolName + " " + Account.Number + " peak";
            var key = new string(raw.Select(ch => (ch < 128 && char.IsLetterOrDigit(ch)) ? ch : ' ').ToArray());
            return string.Join(" ", key.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries));
        }
    }
}
