import json
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import feed_freshness as feed

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
REPO = "owner/data"


def stamp(**ago):
    return (NOW - timedelta(**ago)).isoformat().replace("+00:00", "Z")


class Problem(unittest.TestCase):
    def test_normal_and_restart_gaps_pass(self):
        for minutes in (0, 10, 60, 106, 120):
            self.assertIsNone(feed.problem(stamp(minutes=minutes), NOW), minutes)

    def test_outages_fail(self):
        for ago in ({"minutes": 121}, {"hours": 4}, {"hours": 28}):
            self.assertIn("hours ago", feed.problem(stamp(**ago), NOW))

    def test_unusable_timestamps_fail(self):
        for value in (None, "", "yesterday", 5, "2026-12-18T12:00:00"):
            self.assertIn("unreadable", feed.problem(value, NOW))
        self.assertIn("future", feed.problem(stamp(hours=-1), NOW))


class Outage(unittest.TestCase):
    """Follow one outage through a stand-in for the gh command."""

    def setUp(self):
        self.issues, self.calls = [], []
        patcher = mock.patch.object(feed, "gh", self.gh)
        patcher.start()
        self.addCleanup(patcher.stop)

    def gh(self, *args):
        self.calls.append(args[:2])
        if args[0] == "api":
            return json.dumps(self.issues)
        if args[:2] == ("issue", "create"):
            self.issues.append({"number": 7, "user": {"login": feed.BOT}})
        if args[:2] == ("issue", "close"):
            self.issues = [item for item in self.issues if str(item["number"]) != args[2]]
        return ""

    def check(self, trouble):
        self.calls.clear()
        return feed.report(REPO, trouble, "now", "run")

    def test_one_failure_per_outage_then_recovery(self):
        self.assertEqual(self.check(None), 0)
        self.assertEqual(self.check("old"), 1)
        self.assertIn(("issue", "create"), self.calls)
        self.assertEqual(self.check("old"), 0)
        self.assertNotIn(("issue", "create"), self.calls)
        self.assertEqual(self.check(None), 0)
        self.assertIn(("issue", "close"), self.calls)
        self.assertEqual(self.issues, [])
        self.assertEqual(self.check("old"), 1)

    def test_issues_from_other_people_do_not_silence_the_check(self):
        self.issues = [{"number": 3, "user": {"login": "stranger"}}]
        self.assertEqual(self.check("old"), 1)


class Fetch(unittest.TestCase):
    def test_retries_then_raises(self):
        error = subprocess.CalledProcessError(1, "gh")
        with mock.patch.object(feed, "gh", side_effect=[error, "{}"]):
            self.assertEqual(feed.fetch_manifest(REPO, wait=0), "{}")
        with mock.patch.object(feed, "gh", side_effect=error), self.assertRaises(subprocess.CalledProcessError):
            feed.fetch_manifest(REPO, attempts=2, wait=0)


if __name__ == "__main__":
    unittest.main()
