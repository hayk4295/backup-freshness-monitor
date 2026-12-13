import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from monitor import evaluate, parse_rules

APP = Path(__file__).resolve().parent / "monitor.py"
NOW = 1800000000


def job(directory="db", hours=24, minimum=3):
    return {"name": "database", "directory": directory, "pattern": "*.zip",
            "max_age_hours": hours, "min_bytes": minimum}


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "db").mkdir()

    def file(self, name, age_hours, payload=b"test"):
        path = self.root / "db" / name
        path.write_bytes(payload)
        when = NOW - int(age_hours * 3600)
        os.utime(path, (when, when))
        return path

    def check(self, item=None):
        return evaluate(self.root, parse_rules({"jobs":[item or job()]}), NOW)["jobs"][0]

    def test_selects_latest_qualifying_artifact(self):
        self.file("older.zip", 12)
        self.file("newest.zip", 1)
        self.file("tiny.zip", 0, b"")
        self.file("wrong-extension.txt", 0)
        result = self.check()
        self.assertEqual((result["file"], result["status"], result["undersized"]),
                         ("db/newest.zip", "fresh", 1))

    def test_distinguishes_stale_missing_and_future(self):
        self.assertEqual(self.check()["status"], "missing")
        self.assertEqual(self.check(job("other"))["status"], "missing")
        self.file("stale.zip", 25)
        self.assertEqual(self.check()["status"], "stale")
        self.file("future.zip", -1)
        self.assertEqual(self.check()["status"], "future")

    def test_age_equal_to_threshold_is_fresh(self):
        self.file("boundary.zip", 24)
        self.assertEqual(self.check()["status"], "fresh")

    def test_does_not_follow_symbolic_links(self):
        current = self.file("real.txt", 0)
        try:
            (self.root / "db" / "current.zip").symlink_to(current)
            (self.root / "alias").symlink_to(self.root / "db", target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertEqual(self.check()["status"], "missing")
        self.assertEqual(self.check(job("alias"))["status"], "error")

    def test_rejects_invalid_rules(self):
        for config in [{"jobs":[job("../elsewhere")]}, {"jobs":[job(hours=True)]},
                       {"jobs":[job(),job()]}, {"jobs":[job(minimum=0)]}]:
            with self.subTest(config=config), self.assertRaises(ValueError):
                parse_rules(config)

    def test_cli_exit_levels(self):
        config = self.root / "jobs.json"
        config.write_text(json.dumps({"jobs":[job(minimum=1)]}))
        args = [sys.executable, str(APP), "--root", str(self.root), "--config", str(config)]
        result = subprocess.run(args, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["jobs"][0]["status"], "missing")
        (self.root / "db" / "fresh.zip").write_bytes(b"fresh")
        result = subprocess.run(args, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["healthy"])
        config.write_text("{}")
        result = subprocess.run(args, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
