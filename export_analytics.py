import json
import time
from datetime import date, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from google.auth.transport.requests import AuthorizedSession
from analytics import get_credentials

OUTPUT_FILE = Path(__file__).resolve().parent / "data" / "analytics.json"
CACHE_FILE = OUTPUT_FILE.with_name("analytics-cache.json")


def year_start(end):
    try:
        previous = end.replace(year=end.year - 1)
    except ValueError:  # 29 февраля
        previous = end.replace(year=end.year - 1, day=28)
    return previous + timedelta(days=1)


def summarize(daily):
    if not daily:
        raise ValueError("YouTube не вернул данные")
    end = date.fromisoformat(daily[-1]["date"])
    start = year_start(end).isoformat()
    recent_start = (end - timedelta(days=29)).isoformat()
    daily = [item for item in daily if item["date"] >= start]
    recent = [item for item in daily if item["date"] >= recent_start]
    return {
        "period_start": daily[0]["date"],
        "period_end": end.isoformat(),
        "last_data_date": end.isoformat(),
        "views_30": sum(item["views"] for item in recent),
        "watch_hours_30": round(sum(item["minutes"] for item in recent) / 60, 1),
        "subscribers_gained_30": sum(item["subscribers_gained"] for item in recent),
        "subscribers_lost_30": sum(item["subscribers_lost"] for item in recent),
        "subscribers_net_30": sum(item["subscribers_net"] for item in recent),
        "daily": daily,
    }


def fetch_analytics(*, interactive=False):
    credentials = get_credentials(interactive=interactive)
    end = date.today() - timedelta(days=1)
    # Запас на задержку публикации последних дней в YouTube Analytics.
    start = year_start(end) - timedelta(days=14)
    with AuthorizedSession(credentials, refresh_timeout=10) as session:
        response = session.get(
            "https://youtubeanalytics.googleapis.com/v2/reports",
            params={
                "ids": "channel==MINE",
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "metrics": "views,estimatedMinutesWatched,subscribersGained,subscribersLost",
                "dimensions": "day",
                "sort": "day",
            },
            timeout=15,
        )
        response.raise_for_status()
        rows = response.json().get("rows", [])

    daily = []
    for day, views, minutes, gained, lost in rows:
        daily.append({
            "date": day,
            "views": int(views),
            "minutes": float(minutes),
            "subscribers_gained": int(gained),
            "subscribers_lost": int(lost),
            "subscribers_net": int(gained) - int(lost),
        })
    return summarize(daily)


def save_report(result, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as file:
        json.dump({**result, "updated_at": time.time()}, file, ensure_ascii=False, indent=2)
    Path(file.name).replace(path)


def export_analytics():
    result = fetch_analytics(interactive=True)
    save_report(result, OUTPUT_FILE)
    print("Последний день:", result["last_data_date"])
    print("Просмотры за 30 дней:", result["views_30"])


if __name__ == "__main__":
    export_analytics()
