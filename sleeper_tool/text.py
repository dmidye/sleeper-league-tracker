"""Plain-ASCII output helpers. Output gets pasted into other apps, so no Unicode."""
from __future__ import annotations

import unicodedata
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None


def ascii_safe(s):
    s = "" if s is None else str(s)
    try:
        s.encode("ascii")
        return s
    except UnicodeEncodeError:
        return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")


def fmt_pts(x, signed=False):
    if x is None:
        return "-"
    return f"{x:+.2f}" if signed else f"{x:.2f}"


def fmt_pct(p):
    """Percent for a simulated chance. Never 0% or 100%: a sample cannot prove either."""
    if p < 0.01:
        return "<1%"
    if p > 0.99:
        return ">99%"
    return f"{100 * p:.0f}%"


def table(headers, rows, align=None, indent=2):
    """Fixed-width table. align: one 'l' or 'r' per column."""
    cells = [[ascii_safe(h) for h in headers]] + [[ascii_safe(c) for c in r] for r in rows]
    ncol = len(headers)
    align = align or "l" * ncol
    widths = [max(len(r[i]) for r in cells) for i in range(ncol)]
    out = []
    for k, r in enumerate(cells):
        parts = [r[i].rjust(widths[i]) if align[i] == "r" else r[i].ljust(widths[i])
                 for i in range(ncol)]
        out.append(" " * indent + "  ".join(parts).rstrip())
        if k == 0:
            out.append(" " * indent + "  ".join("-" * w for w in widths))
    return "\n".join(out)


def local_now(tz_name):
    now = datetime.now(timezone.utc)
    if ZoneInfo is not None:
        try:
            return now.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
    return now


def fmt_local(dt):
    return dt.strftime("%a %b %d %Y %I:%M %p %Z").replace(" 0", " ")


def wrap(text, width=96, indent=2):
    import textwrap
    return textwrap.fill(ascii_safe(text), width=width, initial_indent=" " * indent,
                         subsequent_indent=" " * indent)
