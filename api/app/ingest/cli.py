"""Ingest CLI (same code path as the API).

    python -m app.ingest.cli seed
    python -m app.ingest.cli replay B
    python -m app.ingest.cli reset
    python -m app.ingest.cli file dma_metrics /data/Data_Pack/samples/invalid_ingest.csv [--origin manual]
    python -m app.ingest.cli rejections [--limit 20]
"""

import argparse
import sys
from pathlib import Path

from app import db
from app.ingest import pipeline


def _print(results) -> int:
    rejected = 0
    for r in results:
        print(f"[run {r.run_id}] {r.source:<20} {r.file_name:<34} accepted={r.accepted:<3} rejected={r.rejected}")
        for rej in r.rejections:
            print(f"    REJECTED row {rej['row_no']}: {rej['reason']}")
        for wmsg in r.warnings:
            print(f"    warning  {wmsg}")
        rejected += r.rejected
    print(f"total: accepted={sum(r.accepted for r in results)} rejected={rejected}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ingest")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed", help="load the Data_Pack baseline (idempotent)")
    sub.add_parser("reset", help="clear all data and reload the baseline")
    rp = sub.add_parser("replay", help="replay scenario A-E on top of the current data")
    rp.add_argument("scenario")
    fp = sub.add_parser("file", help="ingest one file as a given source")
    fp.add_argument("source", choices=sorted(pipeline.SOURCES))
    fp.add_argument("path", type=Path)
    fp.add_argument("--origin", default="manual")
    rj = sub.add_parser("rejections", help="show the latest rejections")
    rj.add_argument("--limit", type=int, default=20)
    a = p.parse_args(argv)

    db.init_schema()
    if a.cmd == "seed":
        return _print(pipeline.seed())
    if a.cmd == "reset":
        return _print(pipeline.reset())
    if a.cmd == "replay":
        return _print(pipeline.replay(a.scenario))
    if a.cmd == "file":
        return _print([pipeline.ingest_path(a.source, a.path, a.origin)])
    with db.connect() as conn:
        for r in conn.execute("SELECT * FROM ingest_rejections ORDER BY id DESC LIMIT %s", (a.limit,)):
            print(f"{r['rejected_at']:%Y-%m-%d %H:%M:%S} run {r['run_id']} {r['file_name']} row {r['row_no']}: {r['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
