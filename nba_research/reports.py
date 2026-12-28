"""NBA report layout and Eastern publication slots."""
import io
from datetime import date, datetime, timedelta
from bisect import bisect_right
from zoneinfo import ZoneInfo

import pdfplumber

ET = ZoneInfo("America/New_York")
STATUSES = {"Out", "Doubtful", "Questionable", "Probable", "Available"}
BASE = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_"


def urls(t):
    t = t.astimezone(ET)
    if t.date() >= date(2025, 12, 15):
        yield BASE + t.strftime("%Y-%m-%d_%I_%M%p.pdf")
    if t.date() <= date(2025, 12, 22) and t.minute == 0:
        yield BASE + t.strftime("%Y-%m-%d_%I%p.pdf")


def recent(now):
    slot = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    for i in range(13):
        t = slot - timedelta(minutes=15*i)
        if now - t <= timedelta(hours=3):
            yield from urls(t)


def parse(body):
    with pdfplumber.open(io.BytesIO(body)) as doc:
        title = doc.pages[0].extract_text_lines()[0]["text"]
        stamp = datetime.strptime(title.split(":", 1)[1].strip(), "%m/%d/%y %I:%M %p").replace(tzinfo=ET)
        return stamp, parse_pages([p.extract_words(x_tolerance=1) for p in doc.pages])


def parse_pages(pages):
    starts = None
    context = [""] * 4
    rows, reasons = [], []
    offset = 0
    for page, words in enumerate(pages, 1):
        lines = []
        for word in sorted(words, key=lambda w: w["top"]):
            if not lines or word["top"] - lines[-1][0]["top"] > 2:
                lines.append([])
            lines[-1].append(word)
        first = None
        for line in lines:
            line.sort(key=lambda w: w["x0"])
            text = "".join(w["text"] for w in line).replace(" ", "")
            if text.startswith(("Page", "InjuryReport:")):
                continue
            if text.startswith("GameDate"):
                starts = [w["x0"]-2 for w in line if w["text"].replace(" ", "") in
                          ("Game", "GameDate", "GameTime", "Matchup", "Team", "Player",
                           "PlayerName", "Current", "CurrentStatus", "Reason")]
                if len(starts) != 7:
                    raise ValueError("unknown report header")
                continue
            top = line[0]["top"]
            if first is None:
                first = top
            y = offset + top - first
            cells = [[] for _ in starts]
            for w in line:
                cells[max(0, bisect_right(starts, w["x0"])-1)].append(w["text"])
            fields = [" ".join(c) for c in cells]
            for i, value in enumerate(fields[:4]):
                if value:
                    context[i] = value
            name, status, reason = fields[4:]
            pending = "NOTYETSUBMITTED" in text
            if name or status or pending:
                rows.append(dict(zip(("date", "time", "matchup", "team"), context),
                                 name=None if pending else name, status=status, reason="",
                                 page=page, y=y, top=top, parts=[]))
            if reason and not pending:
                reasons.append((y, page, top, reason))
        if first is not None:
            offset = y + 14
    # Wrapped lines are vertically centred on the player. Preserve leading
    # continuations at a page break even when the next row is nearby.
    if not rows:
        return []
    for y, page, top, reason in reasons:
        row = min(rows, key=lambda r: abs(r["y"]-y))
        if row["name"]:
            row["reason"] = (row["reason"] + " " + reason).strip()
            row["parts"].append((page, top))
    return rows
