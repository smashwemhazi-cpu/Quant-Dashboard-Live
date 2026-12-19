// Bar exporter: writes the chart's bars to a CSV file so the research lab
// (python -m fund.research.orb_lab) can test entries and exits on your broker's own prices.
//
// Use: attach to the symbol and timeframe you want (e.g. GERMANY 40, m1), run a BACKTEST over
// the period you want (data: "m1 bars from server" or tick data), then upload the CSV.
// Columns: time_utc,open,high,low,close,tick_volume,spread_pips
//   spread_pips = Ask - Bid in pips at the first tick after the bar closed (a spread sample).
// It writes one file and nothing else; it places no orders.

using System;
using System.Globalization;
using System.IO;
using cAlgo.API;

namespace cAlgo.Robots
{
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.FullAccess)]
    public class BarExporter : Robot
    {
        [Parameter("Output Folder", DefaultValue = "C:\\Fund\\export")]
        public string OutputFolder { get; set; }

        private StreamWriter _w;
        private string _path;
        private long _rows;

        protected override void OnStart()
        {
            try
            {
                Directory.CreateDirectory(OutputFolder);
                string safe = string.Concat(SymbolName.Split(Path.GetInvalidFileNameChars())).Replace(" ", "");
                _path = Path.Combine(OutputFolder, string.Format("{0}_{1}.csv", safe, TimeFrame));
                _w = new StreamWriter(_path, false);
                _w.WriteLine("time_utc,open,high,low,close,tick_volume,spread_pips");
                Print("Writing {0} (pip size {1}).", _path, Symbol.PipSize);
            }
            catch (Exception e)
            {
                Print("FATAL: cannot open output file: {0}", e.Message);
                Stop();
            }
        }

        protected override void OnBar()
        {
            if (_w == null || Bars.Count < 2)
                return;
            var ci = CultureInfo.InvariantCulture;
            double spread = Symbol.Ask > 0 && Symbol.Bid > 0 ? (Symbol.Ask - Symbol.Bid) / Symbol.PipSize : double.NaN;
            _w.WriteLine(string.Format(ci, "{0:yyyy-MM-dd HH:mm:ss},{1},{2},{3},{4},{5},{6:F2}",
                Bars.OpenTimes.Last(1), Bars.OpenPrices.Last(1), Bars.HighPrices.Last(1), Bars.LowPrices.Last(1),
                Bars.ClosePrices.Last(1), Bars.TickVolumes.Last(1), spread));
            if (++_rows % 50000 == 0)
            {
                _w.Flush();
                Print("{0} bars written.", _rows);
            }
        }

        protected override void OnStop()
        {
            if (_w == null)
                return;
            _w.Flush();
            _w.Dispose();
            Print("Done: {0} bars in {1}.", _rows, _path);
        }
    }
}
