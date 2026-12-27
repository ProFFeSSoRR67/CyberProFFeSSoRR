"""Daily aggregates from the two public TwitchMetrics charts, in UTC."""
import json
import time
from collections import Counter, defaultdict
from datetime import date
from threading import Lock

import requests

from export_analytics import OUTPUT_FILE, save_report, year_start

SOURCE = "https://www.twitchmetrics.net/c/126240385-cyberproffessorr"
SNAPSHOT = OUTPUT_FILE.with_name("twitch.json")
CACHE = OUTPUT_FILE.with_name("twitch-cache.json")
_lock = Lock()
_report = None
_retry = 0


def aggregate(growth, history):
    days = defaultdict(dict)
    viewers = defaultdict(list)
    games = defaultdict(Counter)
    for stamp, _, followers in sorted(growth["channel_snaps"]):
        days[stamp[:10]]["followers"] = int(followers)
    for stamp, count in growth["stream_snaps"]:
        viewers[stamp[:10]].append(int(count))
    for day, samples in viewers.items():
        days[day].update(peak=max(samples), samples=len(samples), viewer_sum=sum(samples))
    for stamp, game, seconds in history:
        if seconds > 0:
            games[stamp[:10]][game or "Без категории"] += int(seconds)
    for day, categories in games.items():
        days[day]["games"] = dict(categories)
    if not days:
        raise ValueError("Empty Twitch report")
    return [{"date": day, **days[day]} for day in sorted(days)]


def merge(previous, daily):
    combined = {row["date"]: row for row in previous}
    for row in daily:
        day = row["date"]
        combined[day] = {**combined.get(day, {}), **row}
    start = year_start(date.fromisoformat(max(combined))).isoformat()
    return [combined[day] for day in sorted(combined) if day >= start]


def fetch_daily():
    with requests.Session() as session:
        def chart(name):
            response = session.get(f"{SOURCE}/{name}", timeout=6)
            response.raise_for_status()
            return response.json()
        return aggregate(chart("stream_growth_values"), chart("stream_history_values"))


def get_twitch():
    global _report, _retry
    with _lock:
        if _report is None:
            for path in (CACHE, SNAPSHOT):
                try:
                    report = json.loads(path.read_text(encoding="utf-8"))
                    if report["daily"] and (not _report or report["updated_at"] > _report["updated_at"]):
                        _report = report
                except (ValueError, KeyError, OSError):
                    continue
        now = time.time()
        if _report and now - _report["updated_at"] < 3600:
            return {**_report, "stale": False}
        if now >= _retry:
            try:
                daily = fetch_daily()
                old = _report["daily"] if _report else []
                if old and daily[-1]["date"] < old[-1]["date"]:
                    raise ValueError("Older Twitch report")
                _report = {"daily": merge(old, daily), "updated_at": now}
                save_report(_report, CACHE)
                return {**_report, "stale": False}
            except (requests.RequestException, ValueError, KeyError, TypeError, OSError):
                _retry = now + 600
        return {**_report, "stale": True} if _report else None


if __name__ == "__main__":
    result = get_twitch()
    if not result or result["stale"]:
        raise SystemExit("TwitchMetrics unavailable")
    save_report(result, SNAPSHOT)
