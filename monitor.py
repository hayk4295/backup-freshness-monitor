"""Check how recently each backup job produced a usable local artifact."""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import math
from pathlib import Path, PurePosixPath
import stat
import sys
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    name: str
    directory: str
    pattern: str
    max_age_hours: float
    min_bytes: int


def timestamp(seconds: float) -> str:
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat()


def parse_rules(data) -> list[Rule]:
    if not isinstance(data, dict) or set(data) != {"jobs"}:
        raise ValueError("Expected an object with a jobs list")
    jobs = data["jobs"]
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= 200:
        raise ValueError("Expected 1–200 jobs")
    names = set()
    rules = []
    for entry in jobs:
        if not isinstance(entry, dict) or not {"name", "directory", "pattern", "max_age_hours"} <= entry.keys() or set(entry) - {"name", "directory", "pattern", "max_age_hours", "min_bytes"}:
            raise ValueError("Each job needs name, directory, pattern and max_age_hours")
        name, directory, pattern = (entry[k] for k in ("name", "directory", "pattern"))
        age, size = entry["max_age_hours"], entry.get("min_bytes", 1)
        if not isinstance(name, str) or not name.strip() or len(name) > 80 or name in names:
            raise ValueError("Job names must be unique and nonempty")
        if (not isinstance(directory, str) or len(directory) > 300 or any(ord(c) < 32 for c in directory)
                or "\\" in directory or ":" in directory
                or (directory != "." and any(part in {"", "..", "."} for part in directory.split("/")))):
            raise ValueError(f"{name}: directory must be a dot or a relative path without traversal")
        if not isinstance(pattern, str) or not 1 <= len(pattern) <= 200 or any(c in pattern for c in ("/", "\\", "\0")):
            raise ValueError(f"{name}: pattern must match filenames only")
        if type(age) not in {int, float} or not 0 < age <= 24 * 3650 or not math.isfinite(age):
            raise ValueError(f"{name}: max_age_hours must be positive and at most 3650 days")
        if type(size) is not int or size < 1:
            raise ValueError(f"{name}: min_bytes must be a positive integer")
        names.add(name)
        rules.append(Rule(name, directory, pattern, age, size))
    return rules


def check_one(root: Path, rule: Rule, now: float) -> dict:
    path = root
    result = {"job": rule.name, "max_age_hours": rule.max_age_hours,
              "min_bytes": rule.min_bytes, "undersized": 0}
    try:
        for part in PurePosixPath(rule.directory).parts:
            path = path / part
            if stat.S_ISLNK(path.lstat().st_mode):
                return dict(result, status="error", detail="Job directory is a symbolic link")
        newest: tuple[float, str, int] | None = None
        for file in path.iterdir():
            if not fnmatch.fnmatchcase(file.name, rule.pattern):
                continue
            try:
                info = file.lstat()
            except FileNotFoundError:
                continue  # A racing writer removed this candidate; try the rest.
            if not stat.S_ISREG(info.st_mode):
                continue
            if info.st_size < rule.min_bytes:
                result["undersized"] += 1
                continue
            candidate = (info.st_mtime, file.name, info.st_size)
            if newest is None or candidate > newest:
                newest = candidate
    except FileNotFoundError:
        return dict(result, status="missing", detail="Job directory not found")
    except OSError as exc:
        return dict(result, status="error", detail=exc.strerror or str(exc))
    if newest is None:
        return dict(result, status="missing", detail="No qualifying backup files")
    modified, name, size = newest
    age = (now - modified) / 3600
    if age < -5 / 60:
        status = "future"
    elif age > rule.max_age_hours:
        status = "stale"
    else:
        status = "fresh"
    try:
        updated = timestamp(modified)
    except (ValueError, OverflowError, OSError):
        return dict(result, status="error", detail="Backup timestamp out of range")
    return dict(result, status=status, file=(PurePosixPath(rule.directory) / name).as_posix(),
                size_bytes=size, modified_utc=updated, age_hours=round(age, 4))


def evaluate(root: Path, rules: list[Rule], now: float | None = None) -> dict:
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Backup root must be a directory")
    current = time.time() if now is None else now
    results = [check_one(root, rule, current) for rule in rules]
    return {"checked_at_utc": timestamp(current), "healthy": all(r["status"] == "fresh" for r in results), "jobs": results}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.config.stat().st_size > 1024 * 1024:
            raise ValueError("Config exceeds 1 MiB")
        data = json.loads(args.config.read_text(encoding="utf-8"))
        report = evaluate(args.root, parse_rules(data))
    except (ValueError, OSError, RecursionError) as exc:
        print(f"backup-freshness: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0 if report["healthy"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
