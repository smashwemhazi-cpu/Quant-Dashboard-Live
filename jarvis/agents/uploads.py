"""Files you send DONNA: your cTrader account statements and cBot logs, read into the trading journal.

Send a file in Discord (or drop it in JARVIS_INBOX_DIR). `ingest()` reads each waiting file by its columns, not its
name: a cTrader account statement (Excel, CSV, PDF, HTML or zipped) goes to the personal journal (!journal), a
cTrader Automate .log export to the cBot monitor. A file it can't read stays in the inbox and is named in the reply.
"""
from __future__ import annotations

import os
import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from jarvis.core import audit
from jarvis.core.config import settings

UPLOAD_TYPES = (".csv", ".xlsx", ".xls", ".log", ".txt", ".pdf", ".html", ".htm", ".zip")
ZIP_MAX_BYTES = 30 * 2**20            # a zipped file is unpacked in memory, never past this size


def inbox() -> Path:
    return Path(os.getenv("JARVIS_INBOX_DIR", str(Path(settings.data_dir).parent / "inbox")))


# ------------------------------------------------------------------ reading
def _header_like(cells: list[str]) -> bool:
    filled = [c for c in cells if c]
    return len(filled) >= 3 and not any(re.fullmatch(r"[-+()\d.,$%\s:/]+", c) for c in filled)


def _read_pdf(path: Path) -> pd.DataFrame:
    """The biggest table in a PDF report (a trade statement wins over any other table), stitched across pages.
    Works for PDFs with real text tables; a scanned image has no text and raises."""
    import pdfplumber

    tables: list[list[list[str]]] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for t in page.extract_tables():
                rows = [[(c or "").replace("\n", " ").strip() for c in r] for r in t]
                rows = [r for r in rows if any(r)]
                if rows:
                    tables.append(rows)
    best: list[str] | None = None
    score = -1
    for t in tables:
        h = next((r for r in t if _header_like(r)), None)
        if not h:
            continue
        low = {c.lower() for c in h}
        sc = (10000 if {"symbol", "closing time"} <= low else 0) + sum(len(x) for x in tables if len(x[0]) == len(h))
        if sc > score:
            best, score = h, sc
    if best is None:
        raise ValueError("no readable table in this PDF - export the report as Excel or CSV instead")
    body = [r for t in tables if len(t[0]) == len(best) for r in t if r != best and not _header_like(r)]
    return pd.DataFrame(body, columns=[c or f"col{i}" for i, c in enumerate(best)])


class _Tables:
    """Every <table> in an HTML page as rows of cell text (standard library only, no extra packages)."""

    def __init__(self, page: str) -> None:
        from html.parser import HTMLParser

        self.tables: list[list[list[str]]] = []
        self.text: list[str] = []
        outer = self

        class P(HTMLParser):
            def __init__(self) -> None:
                super().__init__(convert_charrefs=True)
                self.stack: list[list[list[str]]] = []
                self.cell: list[str] | None = None
                self.skip = 0

            def handle_starttag(self, tag: str, attrs: Any) -> None:
                if tag in ("style", "script"):
                    self.skip += 1
                elif tag == "table":
                    self.stack.append([])
                elif tag == "tr" and self.stack:
                    self.stack[-1].append([])
                elif tag in ("td", "th") and self.stack:
                    if not self.stack[-1]:
                        self.stack[-1].append([])
                    self.cell = []

            def handle_endtag(self, tag: str) -> None:
                if tag in ("style", "script"):
                    self.skip = max(0, self.skip - 1)
                elif tag in ("td", "th") and self.cell is not None and self.stack:
                    self.stack[-1][-1].append(re.sub(r"\s+", " ", "".join(self.cell)).strip())
                    self.cell = None
                elif tag == "table" and self.stack:
                    outer.tables.append([r for r in self.stack.pop() if any(r)])

            def handle_data(self, data: str) -> None:
                if self.skip:
                    return
                if self.cell is not None:
                    self.cell.append(data)
                outer.text.append(data)

        P().feed(page)


def _read_html(data: bytes) -> pd.DataFrame:
    """The biggest table of an HTML report, with its header row; the report date (if printed) in .attrs['asof']."""
    page = data.decode("utf-8", "ignore")
    t = _Tables(page)
    best: list[list[str]] = []
    for rows in t.tables:
        h = next((i for i, r in enumerate(rows) if _header_like(r)), None)
        if h is not None and len(rows) - h > len(best):
            best = rows[h:]
    if not best:
        raise ValueError("no table in this HTML report")
    head = [c or f"col{i}" for i, c in enumerate(best[0])]
    body = [r[:len(head)] + [""] * (len(head) - len(r)) for r in best[1:] if not _header_like(r)]
    d = pd.DataFrame(body, columns=head, dtype=str)
    # "Report generated at: 04-11-2026 20:55:00:008 UTC" (day-month-year)
    m = re.search(r"generated at:?\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", " ".join(t.text), re.I)
    if m:
        try:
            d.attrs["asof"] = date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            pass
    return d


def _unzip(path: Path) -> tuple[str, bytes]:
    """The one report inside a zip (cTrader emails EOD_Report_USD.html.zip). Read in memory, size-capped."""
    import zipfile

    with zipfile.ZipFile(path) as z:
        members = [i for i in z.infolist() if not i.is_dir() and Path(i.filename).suffix.lower() in
                   (".html", ".htm", ".csv", ".xlsx", ".xls")]
        if not members:
            raise ValueError("no report inside this zip")
        m = max(members, key=lambda i: i.file_size)
        if m.file_size > ZIP_MAX_BYTES:
            raise ValueError("the report inside this zip is too big")
        return Path(m.filename).name, z.read(m)


def _read(path: Path) -> pd.DataFrame:
    import io

    if path.suffix.lower() == ".zip":
        name, data = _unzip(path)
        ext = Path(name).suffix.lower()
        if ext in (".html", ".htm"):
            return _read_html(data)
        if ext in (".xlsx", ".xls"):
            d = pd.read_excel(io.BytesIO(data))
        else:
            d = pd.read_csv(io.BytesIO(data), dtype=str, encoding="utf-8-sig")
        d.columns = [str(c).strip() for c in d.columns]
        return d
    if path.suffix.lower() in (".html", ".htm"):
        return _read_html(path.read_bytes())
    if path.suffix.lower() == ".pdf":
        d = _read_pdf(path)
    elif path.suffix.lower() in (".xlsx", ".xls"):
        d = pd.read_excel(path)
    else:
        for enc in ("utf-8-sig", "cp1252"):  # some exports are Windows-1252
            try:
                d = pd.read_csv(path, dtype=str, encoding=enc)
                break
            except UnicodeDecodeError:
                continue
    # some exports wrap headers as *|name|*
    d.columns = [re.sub(r"^\*\|(.*)\|\*$", r"\1", str(c).strip()).strip() for c in d.columns]
    return d


# ------------------------------------------------------------------ storing
def ingest_file(path: Path) -> dict[str, Any]:
    """Store one file: a cBot log or an account statement. Anything else is UNRECOGNISED and left alone."""
    from jarvis.agents import personal

    if personal.is_bot_log(path):
        who, n = personal.store_bot_log(path)
        return {"file": path.name, "status": "STORED", "kind": "botlog", "bot": who, "rows": n}
    d = _read(path)
    if personal.is_statement(d):
        acc, n = personal.store_statement(d, path)
        return {"file": path.name, "status": "STORED", "kind": "statement", "account": acc, "rows": n}
    return {"file": path.name, "status": "UNRECOGNISED", "columns": list(d.columns)[:12]}


def ingest() -> dict[str, Any]:
    """Read every file waiting in the inbox; stored ones move to inbox/processed/."""
    box = inbox()
    if not box.exists():
        return {"error": f"inbox {box} does not exist"}
    done = box / "processed"
    done.mkdir(exist_ok=True)
    results = []
    for p in sorted(x for x in box.iterdir() if x.suffix.lower() in UPLOAD_TYPES):
        try:
            r = ingest_file(p)
        except Exception as e:  # noqa: BLE001 - one bad file must not block the others
            r = {"file": p.name, "status": "ERROR", "error": f"{type(e).__name__}: {e}"}
        if r["status"] == "STORED":
            shutil.move(str(p), done / p.name)
        results.append(r)
    if results:
        audit.log("uploads", "ingest", {"results": results})
    return {"files": results}
