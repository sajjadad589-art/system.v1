#!/usr/bin/env python3
"""Offline audit of a password-free RB1100 roster, before any migration writes."""
import argparse
from collections import Counter
from datetime import date
from pathlib import Path
import re
import sys

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
PATTERNS = {
    "ymd": re.compile(r"(?<!\d)(\d{4})([-/])(\d{1,2})\2(\d{1,2})(?!\d)"),
    "dmy": re.compile(r"(?<!\d)(\d{1,2})([-/])(\d{1,2})\2(\d{4})(?!\d)"),
}
PREFIX = "ISP_ROSTER|"
# Historical RB1100 convention, not proof that this record has a usable expiry.
DAY_PREFIX = re.compile(r"^\s*(0[1-9]|[12][0-9]|3[01])(?=\s|$)")

def find_expiry(comment, fmt):
    comment = comment.translate(DIGITS)
    all_matches = [(kind, m) for kind, regex in PATTERNS.items() for m in regex.finditer(comment)]
    possible_day = DAY_PREFIX.match(comment)
    if not all_matches:
        return None, "possible_legacy_day" if possible_day else "missing_full_date"
    if possible_day:
        return None, "full_date_with_legacy_prefix"
    if len(all_matches) != 1:
        return None, "multiple_dates"
    kind, m = all_matches[0]
    if kind != fmt:
        return None, "unexpected_date_order"
    first, _, mid, last = m.groups()
    year, month, day = (first, mid, last) if kind == "ymd" else (last, mid, first)
    try:
        return date(int(year), int(month), int(day)), "valid"
    except ValueError:
        return None, "invalid_calendar_date"

def audit(raw, fmt, expected):
    counts = Counter()
    seen = set()
    records = 0
    inside = False
    ended = False
    for line in raw.splitlines():
        if line == "ISP_ROSTER_BEGIN" and not inside and not ended:
            inside = True
        elif line == "ISP_ROSTER_END" and inside:
            inside, ended = False, True
        elif inside:
            if not line.startswith(PREFIX):
                raise ValueError("Unexpected line inside roster")
            records += 1
            parts = line[len(PREFIX):].split("|", 3)
            if len(parts) != 4:
                raise ValueError("Invalid roster record")
            username, profile, disabled, comment = parts
            if (not username or not profile or len(username) > 128 or len(profile) > 128
                    or len(comment) > 1000 or username in seen
                    or disabled not in ("true", "false", "yes", "no")):
                raise ValueError("Invalid or repeated roster record")
            seen.add(username)
            counts["router_disabled" if disabled in ("true", "yes") else "router_enabled"] += 1
            _, outcome = find_expiry(comment, fmt)
            counts[outcome] += 1
    if not ended or inside or records != expected:
        raise ValueError("Roster count or capture boundaries do not match")
    return counts

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("--date-order", choices=PATTERNS, required=True)
    cli.add_argument("--expected", type=int, required=True)
    a = cli.parse_args()
    try:
        if not 1 <= a.expected <= 10000:
            raise ValueError("Expected count outside audit limits")
        with a.snapshot.open("rb") as inp:
            raw = inp.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Snapshot too large")
        counts = audit(raw.decode("utf-8-sig"), a.date_order, a.expected)
    except (OSError, ValueError):
        print("ISP_ROSTER_AUDIT_FAILED: file, format, or count mismatch", file=sys.stderr)
        sys.exit(1)
    missing = a.expected - counts["valid"]
    for key in sorted(counts):
        print(f"{key}={counts[key]}")
    print("ISP_ROSTER_DATES_REVIEW" if missing else "ISP_ROSTER_DATES_VALIDATED")
    if missing:
        sys.exit(2)

if __name__ == "__main__":
    main()
