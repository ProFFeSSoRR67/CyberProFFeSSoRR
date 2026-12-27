"""Only aggregated percentages are stored in the public audience report."""
import json
import time
from datetime import date, timedelta
from threading import Lock

import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession

from analytics import get_credentials
from export_analytics import OUTPUT_FILE, save_report, year_start

PUBLIC_FILE = OUTPUT_FILE.with_name("audience.json")
CACHE_FILE = OUTPUT_FILE.with_name("audience-cache.json")
_lock = Lock()
_cached = None
_retry = 0


def country_shares(rows, total):
    if not rows or not total:
        return {}
    known = sorted(((key, int(count)) for key, count in rows if key != "ZZ" and count),
                   key=lambda item: -item[1])
    counts = dict(known[:5])
    other = sum(count for _, count in known[5:])
    if other:
        counts["other"] = other
    # YouTube может скрыть данные для стран с малым числом просмотров.
    missing = total - sum(counts.values())
    if missing > 0:
        counts["unknown"] = missing
    denominator = sum(counts.values())
    return {key: round(100 * count / denominator, 2) for key, count in counts.items()}


def fetch_audience(report):
    end = date.fromisoformat(report["last_data_date"])
    result = {"end": end.isoformat()}
    with AuthorizedSession(get_credentials(interactive=False), refresh_timeout=8) as session:
        for period, start in (("30", end - timedelta(days=29)), ("year", year_start(end))):
            groups = {}
            for dimension in ("ageGroup", "gender", "country"):
                response = session.get(
                    "https://youtubeanalytics.googleapis.com/v2/reports",
                    params={"ids": "channel==MINE", "startDate": start.isoformat(),
                            "endDate": end.isoformat(), "dimensions": dimension,
                            "metrics": "views" if dimension == "country" else "viewerPercentage"},
                    timeout=6,
                )
                response.raise_for_status()
                rows = response.json().get("rows", [])
                if dimension == "country":
                    total = sum(d["views"] for d in report["daily"] if d["date"] >= start.isoformat())
                    groups[dimension] = country_shares(rows, total)
                else:
                    groups[dimension] = {key: float(value) for key, value in rows if value}
            result[period] = groups
    return result


def get_audience(report):
    global _cached, _retry
    with _lock:
        if _cached is None:
            for path in (PUBLIC_FILE, CACHE_FILE):
                try:
                    saved = json.loads(path.read_text(encoding="utf-8"))
                    if not _cached or saved["end"] > _cached["end"]:
                        _cached = saved
                except (OSError, ValueError, KeyError):
                    continue
        if _cached and _cached["end"] >= report["last_data_date"]:
            return _cached
        if time.monotonic() >= _retry:
            try:
                _cached = fetch_audience(report)
                save_report(_cached, CACHE_FILE)
            except (GoogleAuthError, requests.RequestException, OSError, RuntimeError, ValueError):
                _retry = time.monotonic() + 600
        return _cached


if __name__ == "__main__":
    report = json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
    save_report(fetch_audience(report), PUBLIC_FILE)
