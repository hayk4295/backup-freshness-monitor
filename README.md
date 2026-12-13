# Backup Freshness Monitor

Check whether every job produced a recent, nonempty local backup file. The Python CLI scans configured directories, selects each job's newest matching regular file, and prints a JSON report suitable for a scheduler or monitoring wrapper.

Python 3.10+; no third-party dependencies.

## Run a local drill

From a fresh checkout, create two genuine test ZIPs using only the standard library:

```text
python -c "from pathlib import Path; from zipfile import ZipFile; base=Path('example-backups'); (base/'db').mkdir(parents=True); (base/'files').mkdir(); z=ZipFile(base/'db'/'dump.zip','x'); z.writestr('sample.sql','SELECT 1;'); z.close(); z=ZipFile(base/'files'/'copy.zip','x'); z.writestr('sample.txt','demo'); z.close()"
python monitor.py --root example-backups --config jobs.json
```

To see a failing check, move one of the test ZIPs outside its job directory and rerun. A zero-length file will not qualify as a backup. Set a per-job minimum size if you know the expected lower bound.

## Config and exits

Each job specifies a unique name, a directory below the chosen root, a case-sensitive filename glob, a maximum age in hours, and optional minimum bytes. Set directory to a dot for the root itself. The scan is not recursive.

- **0:** Every job is fresh.
- **1:** A job is stale, missing, more than five minutes in the future, or unreadable.
- **2:** The monitor could not run because its config or root was invalid.

Use local directories under your control. This checks timestamps and file size, **not** archive integrity or restore readiness. Ensure your backup process only renames a finished file into its final matching name and use a restore drill separately.

```text
python -m unittest discover -v
```
