"""Generate one standalone cBot file per session-open bot from SessionOpenBreakoutBot.cs.

Each output is the same engine with that bot's preset baked in as the parameter defaults and its
own class name, so it can be pasted into cTrader as a separate cBot. Edit the engine, then run:

    python bots/ctrader/make_presets.py          # rewrite the preset files
    python bots/ctrader/make_presets.py --check  # fail if they are out of date (used by tests)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "SessionOpenBreakoutBot.cs"

# Parameter display name -> default literal (as C# source). Matches ORB_README.md "Presets".
PRESETS: dict[str, dict] = {
    "FraOrbDaxBot": {
        "bot": "FRA-ORB-DAX",
        "chart": "GER40 / DE40, M5",
        "params": {
            "Label": '"FRA-ORB-DAX"',
            "Session Time Zone (IANA)": '"Europe/Berlin"',
            "Session Open (HH:mm local)": '"09:00"',
            "Opening Range (min)": "30",
            "Last Entry (HH:mm local)": '"12:00"',
            "Flat At (HH:mm local)": '"17:25"',
            # Candidate after backtest 1 (docs/ORB_DAX_BACKTEST_1.md): tick break of the range, stop
            # at the far side, narrow-range days only, breakeven at +1R, rest held to the close.
            "Entry Mode": "OrbEntryMode.StopBreak",
            "Max Range vs 20d Median (0 = off)": "0.8",
            "Stop Mode": "OrbStopMode.RangeOpposite",
            "Breakeven At (R, 0 = off)": "1",
            "Stop (x range, RangeMultiple)": "0.5",
            "Target (R, 0 = hold to Flat At)": "0",
            "Max Stop (x daily ATR, 0 = off)": "0.6",
            "Risk % per Trade": "0.5",
            "Round-turn Cost (pips)": "1.5",
            "Max Slippage (pips)": "3",
            "News Currencies": '"EUR;USD"',
        },
    },
    "Ger40MomentumBot": {
        # The Ger40 bar-break bot rebuilt on this engine (docs/MOMENTUM_REBUILD.md): the bar-break trigger
        # fires only beyond the opening range, on days whose range is at or below the 20-day median;
        # stop at the range midpoint, breakeven at +1R, rest held to the close. Tested on H1 bars.
        "bot": "GER40-MOMO",
        "chart": "GER40 / DE40, H1",
        "params": {
            "Label": '"GER40-MOMO"',
            "Session Time Zone (IANA)": '"Europe/Berlin"',
            "Session Open (HH:mm local)": '"09:00"',
            "Opening Range (min)": "60",
            "Last Entry (HH:mm local)": '"15:00"',
            "Flat At (HH:mm local)": '"17:25"',
            "Entry Mode": "OrbEntryMode.MomentumBar",
            # Review after the first GER40-MOMO run: 0.8 + trend bias left ~41 signals a year with no
            # measurable benefit from the bias on DAX. At or below the median, no bias: ~110 a year.
            "Max Range vs 20d Median (0 = off)": "1.0",
            "Daily Bias": "OrbDailyBias.None",
            "Stop Mode": "OrbStopMode.RangeMid",
            "Breakeven At (R, 0 = off)": "1",
            "Target (R, 0 = hold to Flat At)": "0",
            "Max Stop (x daily ATR, 0 = off)": "0.6",
            "Risk % per Trade": "0.25",
            "Round-turn Cost (pips)": "2.5",
            "Max Slippage (pips)": "3",
            "News Currencies": '"EUR;USD"',
        },
    },
    "NyOrbNasBot": {
        "bot": "NY-ORB-NAS",
        "chart": "NAS100 / USTEC, M5",
        "params": {
            "Label": '"NY-ORB-NAS"',
            "Session Time Zone (IANA)": '"America/New_York"',
            "Session Open (HH:mm local)": '"09:30"',
            "Opening Range (min)": "30",
            "Last Entry (HH:mm local)": '"11:30"',
            "Flat At (HH:mm local)": '"15:55"',
            "Stop (x range, RangeMultiple)": "0.5",
            "Target (R, 0 = hold to Flat At)": "0",
            "Max Stop (x daily ATR, 0 = off)": "0.6",
            "Risk % per Trade": "0.25",
            "Round-turn Cost (pips)": "2.0",
            "Max Slippage (pips)": "4",
            "News Currencies": '"USD"',
        },
    },
}


def render(class_name: str, preset: dict, src: str) -> str:
    out = src
    for name, value in preset["params"].items():
        pat = re.compile(r'(\[Parameter\("' + re.escape(name) + r'", DefaultValue = )("[^"]*"|[-0-9.]+|[A-Za-z_][\w.]*)')
        out, n = pat.subn(lambda m: m.group(1) + value, out)
        if n != 1:
            raise SystemExit(f"{class_name}: parameter {name!r} matched {n} times")
    out, n = re.subn(r"public class SessionOpenBreakoutBot : Robot",
                     f"public class {class_name} : Robot", out)
    if n != 1:
        raise SystemExit(f"{class_name}: class declaration not found")
    header = (
        f"// {preset['bot']}: session-open breakout bot. Attach to {preset['chart']}, in its own account.\n"
        f"// GENERATED from SessionOpenBreakoutBot.cs by make_presets.py: edit the engine, not this file.\n"
        f"// Defaults below are this bot's preset (bots/ctrader/ORB_README.md). Set Round-turn Cost and\n"
        f"// Max Slippage in your broker's pips for this symbol (see the start-up log line).\n//\n"
    )
    return header + out


CBOTSETS = {
    # file name -> (preset class, parameter overrides by property name)
    "FRA-ORB-DAX_candidate.cbotset": ("FraOrbDaxBot", {}),
    "GER40-MOMO.cbotset": ("Ger40MomentumBot", {}),
    "FRA-ORB-DAX_baseline.cbotset": ("FraOrbDaxBot", {"EntryMode": "CloseBeyond", "StopMode": "RangeMultiple",
                                                      "MaxRangeVsMedian": "0", "BreakEvenAtR": "0"}),
}


def cbotset(cs_text: str, symbol: str, period: str, overrides: dict) -> str:
    """cTrader parameter file (the format cTrader exports): enums as their integer value."""
    import json
    enums = {}
    for name, body in re.findall(r"public enum (\w+) \{([^}]*)\}", cs_text):
        enums[name] = {v.strip(): str(i) for i, v in enumerate(body.split(","))}
    params = {}
    for default, prop in re.findall(r'\[Parameter\("[^"]*", DefaultValue = ("[^"]*"|[^,\]]+)[^\]]*\]\s*public \w+ (\w+) \{', cs_text):
        v = default.strip()
        if v.startswith('"'):
            v = v[1:-1].replace("\\\\", "\\")
        elif v in ("true", "false"):
            v = v.capitalize()
        elif "." in v and v.split(".")[0] in enums:
            v = enums[v.split(".")[0]][v.split(".")[1]]
        params[prop] = v
    for k, v in overrides.items():
        enum_val = next((m[v] for m in enums.values() if v in m), None)
        params[k] = enum_val if enum_val is not None else v
    return json.dumps({"Chart": {"Symbol": symbol, "Period": period}, "Parameters": params}, indent=2) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    src = ENGINE.read_text(encoding="utf-8")
    stale = []
    for cls, preset in PRESETS.items():
        path = HERE / f"{cls}.cs"
        text = render(cls, preset, src)
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(path.name)
        else:
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(HERE.parent.parent)}")
    for fname, (cls, over) in CBOTSETS.items():
        path = HERE / "presets" / fname
        text = cbotset(render(cls, PRESETS[cls], src), "GERMANY 40", "h1" if cls == "Ger40MomentumBot" else "m15", over)
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(path.name)
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(HERE.parent.parent)}")
    if stale:
        print("out of date (run python bots/ctrader/make_presets.py): " + ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
