import json
import os
import time
from threading import Lock

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template
from google.auth.exceptions import GoogleAuthError

from analytics import TOKEN_FILE
from audience import get_audience
from twitch_stats import get_twitch
from export_analytics import CACHE_FILE, OUTPUT_FILE, fetch_analytics, save_report, summarize

load_dotenv()
app = Flask(__name__)

CHANNEL_ID = "UCP60ZnjF8PQDYMjMgOU3x7g"

_cache = {
    "data": None,
    "expires": 0
}


def get_youtube_stats():
    api_key = os.getenv("YOUTUBE_API_KEY")

    if not api_key:
        raise RuntimeError("YOUTUBE_API_KEY не настроен")

    # Обновляем данные не чаще одного раза в 10 минут
    if _cache["data"] and time.time() < _cache["expires"]:
        return _cache["data"]

    response = requests.get(
        "https://www.googleapis.com/youtube/v3/channels",
        params={
            "part": "snippet,statistics",
            "id": CHANNEL_ID,
            "key": api_key
        },
        timeout=15
    )

    response.raise_for_status()

    channels = response.json().get("items", [])

    if not channels:
        raise RuntimeError("YouTube-канал не найден")

    channel = channels[0]
    stats = channel["statistics"]

    data = {
        "channel": channel["snippet"]["title"],
        "subscribers": (
            None if stats.get("hiddenSubscriberCount")
            else int(stats.get("subscriberCount", 0))
        ),
        "videos": int(stats.get("videoCount", 0)),
        "total_views": int(stats.get("viewCount", 0))
    }

    _cache["data"] = data
    _cache["expires"] = time.time() + 600

    return data


@app.route("/")
def home():
    return render_template("index.html", twitch=False)


@app.route("/twitch")
def twitch_page():
    return render_template("index.html", twitch=True)


@app.route("/api/twitch")
def api_twitch():
    report = get_twitch()
    if not report:
        return jsonify(error="Статистика Twitch временно недоступна"), 503
    return jsonify(report)


@app.route("/api/stats")
def api_stats():
    try:
        return jsonify(get_youtube_stats())
    except (requests.RequestException, RuntimeError, ValueError):
        app.logger.warning("Ошибка получения статистики")
        return jsonify({
            "error": "Статистика временно недоступна"
        }), 503

_report_lock = Lock()
_report = None
_retry_after = 0
_token_version = object()


def read_report():
    reports = []
    for path in (CACHE_FILE, OUTPUT_FILE):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            reports.append({
                **summarize(data["daily"]),
                "updated_at": float(data.get("updated_at", 0)),
            })
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            continue
    return max(reports, key=lambda r: (r["last_data_date"], r["updated_at"]), default=None)


def get_analytics():
    global _report, _retry_after, _token_version
    with _report_lock:
        now = time.time()
        version = TOKEN_FILE.stat().st_mtime_ns if TOKEN_FILE.exists() else None
        if version != _token_version:
            _token_version = version
            _retry_after = 0
            _report = read_report()

        if _report and 0 <= now - _report["updated_at"] < 3600:
            return {**_report, "stale": False}

        if now >= _retry_after:
            try:
                result = fetch_analytics()
                if _report and result["last_data_date"] < _report["last_data_date"]:
                    raise ValueError("Неполный отчёт")
            except (GoogleAuthError, requests.RequestException, RuntimeError,
                    OSError, ValueError, TypeError, KeyError) as error:
                app.logger.warning("Ошибка YouTube Analytics (%s)", type(error).__name__)
                _retry_after = now + 600
            else:
                _report = {**result, "updated_at": now}
                try:
                    save_report(result, CACHE_FILE)
                except OSError:
                    app.logger.warning("Не удалось сохранить отчёт на диск")
                return {**_report, "stale": False}

        return {**_report, "stale": True} if _report else None


@app.route("/api/analytics")
def api_analytics():
    report = get_analytics()
    if not report:
        return jsonify(error="Аналитика временно недоступна"), 503
    return jsonify(report)


@app.route("/api/audience")
def api_audience():
    report = get_analytics()
    audience = get_audience(report) if report else None
    if not audience:
        return jsonify(error="Аудитория временно недоступна"), 503
    return jsonify(audience)


if __name__ == "__main__":
    app.run()
