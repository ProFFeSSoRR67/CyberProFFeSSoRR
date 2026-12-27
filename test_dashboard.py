import unittest
from datetime import date, timedelta
from unittest.mock import patch

from google.auth.exceptions import RefreshError

import app
from export_analytics import summarize


class DashboardTests(unittest.TestCase):
    def test_periods_end_on_last_reported_day(self):
        end = date(2024, 2, 29)
        report = summarize([
            dict(date=(end - timedelta(days=i)).isoformat(), views=1, minutes=30,
                 subscribers_gained=3, subscribers_lost=1, subscribers_net=2)
            for i in range(380, -1, -1)
        ])
        self.assertEqual(report["period_start"], "2023-03-01")
        self.assertEqual(len(report["daily"]), 366)
        self.assertEqual(report["views_30"], 30)
        self.assertEqual(report["watch_hours_30"], 15)
        self.assertEqual(report["subscribers_net_30"], 60)

    @patch.multiple(app, _report=None, _token_version=object(), _retry_after=0)
    @patch("app.save_report")
    @patch("app.fetch_analytics")
    @patch("app.read_report", return_value=None)
    @patch("app.time")
    def test_refresh_failure_and_recovery(self, clock, read, fetch, save):
        clock.time.return_value = 10000
        fetch.side_effect = [
            {"last_data_date": "2026-11-01"},
            RefreshError("invalid_grant"),
            {"last_data_date": "2026-11-02"},
        ]
        client = app.app.test_client()
        def report():
            return client.get("/api/analytics").get_json()

        self.assertFalse(report()["stale"])
        clock.time.return_value += 3599
        self.assertFalse(report()["stale"])
        clock.time.return_value += 1
        self.assertTrue(report()["stale"])
        self.assertEqual(report()["last_data_date"], "2026-11-01")
        self.assertEqual(fetch.call_count, 2)
        clock.time.return_value += 600
        self.assertEqual(report()["last_data_date"], "2026-11-02")
        self.assertFalse(report()["stale"])
        self.assertEqual(save.call_count, 2)


class AudienceTests(unittest.TestCase):
    def test_country_percentages_include_unreported_views(self):
        from audience import country_shares
        rows = [("RU", 40), ("DE", 12), ("US", 10), ("FR", 8), ("NL", 6),
                ("GB", 4), ("ZZ", 3)]
        shares = country_shares(rows, 100)
        self.assertEqual(shares["RU"], 40)
        self.assertEqual(shares["unknown"], 20)
        self.assertEqual(shares["other"], 4)
        self.assertEqual(sum(shares.values()), 100)
        self.assertEqual(country_shares([], 0), {})

    @patch("app.get_analytics", return_value={"last_data_date": "2026-12-24"})
    def test_audience_periods(self, analytics):
        report = app.app.test_client().get("/api/audience").get_json()
        for period in ("30", "year"):
            for group in ("gender", "ageGroup", "country"):
                self.assertAlmostEqual(sum(report[period][group].values()), 100, delta=0.5)


class TwitchTests(unittest.TestCase):
    def test_daily_aggregation_and_history(self):
        from twitch_stats import aggregate, merge
        data = aggregate({
            "channel_snaps": [["2026-12-02T13:00Z", 0, 11], ["2026-12-02T12:00Z", 0, 10]],
            "stream_snaps": [["2026-12-02T12:00Z", 5], ["2026-12-02T13:00Z", 9]],
        }, [["2026-12-02T12:00Z", "Game", 600], ["2026-12-02T13:00Z", "Game", 300]])
        self.assertEqual(data, [dict(date="2026-12-02", followers=11, samples=2,
                                    viewer_sum=14, peak=9, games={"Game": 900})])
        previous = [{"date": "2025-12-02"}, {"date": "2026-01-01"}] + data
        self.assertEqual(merge(previous, data), previous[1:])

    def test_platforms_are_separate(self):
        client = app.app.test_client()
        youtube = client.get("/").get_data(as_text=True)
        twitch = client.get("/twitch").get_data(as_text=True)
        self.assertIn('id="viewsChart"', youtube)
        self.assertNotIn('id="twitch-chart"', youtube)
        self.assertIn('id="twitch-chart"', twitch)
        self.assertNotIn('id="viewsChart"', twitch)
        self.assertIn("https://www.twitch.tv/cyberproffessorr", twitch)
