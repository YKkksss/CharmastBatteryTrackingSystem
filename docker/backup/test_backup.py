import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

if sys.platform == "win32":
    sys.modules.setdefault("fcntl", Mock())

import backup


class BackupTest(unittest.TestCase):
    def test_tiers(self):
        yesterday = [{"start": "2026-12-31T03:00:00+08:00", "verified": ["3h", "daily", "monthly", "yearly"]}]
        for stamp, expected in [
            ("2027-01-01T00:00", ["3h"]),
            ("2027-01-01T03:00", ["3h", "daily", "monthly", "yearly"]),
            ("2026-12-31T12:00", ["3h"]),
            ("2027-01-01T09:00", ["3h", "daily", "monthly", "yearly"]),
            ("2026-12-31T01:00", ["3h"]),
        ]:
            self.assertEqual(backup.tiers(datetime.fromisoformat(stamp), yesterday), expected)

    def test_failed_tier_only(self):
        history = [{"start": "2026-12-16T03:00", "verified": ["3h", "daily", "monthly"]}]
        self.assertEqual(backup.tiers(datetime(2026, 12, 16, 6), history), ["3h", "yearly"])

    @patch("backup.time.sleep")
    @patch("backup.cloud")
    def test_no_marker_on_failure(self, cloud, sleep):
        cloud.side_effect = subprocess.TimeoutExpired("upload", 1)
        record = dict(id="test", point="time", size=1, sha256="x", tiers=["3h"], verified=[])
        with self.assertRaises(subprocess.TimeoutExpired):
            backup.upload({}, record, Path(__file__))
        self.assertFalse(record["verified"])
        self.assertEqual(cloud.call_count, 4)
        self.assertEqual(sleep.call_count, 3)
        self.assertTrue(all(call.args[2].endswith(".age") for call in cloud.call_args_list))

    @patch("backup.cloud")
    def test_verify_before_marker(self, cloud):
        record = dict(id="test", point="time", size=1, sha256="x", tiers=["3h"], verified=[])
        backup.upload({}, record, Path(__file__))
        self.assertEqual(record["verified"], ["3h"])
        self.assertTrue(cloud.call_args_list[-1].args[2].endswith(".complete.json"))
