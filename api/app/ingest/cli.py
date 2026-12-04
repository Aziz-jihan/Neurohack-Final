"""Ingest CLI (same code path as the API).

    python -m app.ingest.cli seed
    python -m app.ingest.cli replay B
    python -m app.ingest.cli reset
    python -m app.ingest.cli file dma_metrics /data/Data_Pack/samples/invalid_ingest.csv [--origin manual]
    python -m app.ingest.cli rejections [--limit 20]
    python -m app.ingest.cli history            # (re)generate missing baseline history
    python -m app.ingest.cli export-validation [--out /data/generated/validation]
"""

import argparse
import sys
from pathlib import Path

from app import db
from app.config import settings
from app.analysis import engine
from app.history import generator, validation_set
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


def _print_history(h: dict) -> int:
    print(f"[run {h['run_id']}] history_generator    {h['generator_version']:<34} inserted={h['inserted']} "
          f"({h['days']} days/DMA, seed {h['seed']}; existing rows untouched)")
    return 0


def _print_analysis(run) -> int:
    print(f"[roles run {run.run_id}] as_of {run.as_of:%Y-%m-%d %H:%M}Z  status: "
          + ", ".join(f"{r}={s}" for r, s in run.status.items()))
    dmas = sorted({d for o in run.outputs.values() for d in o})
    print(f"{'DMA':<12} " + " ".join(f"{r:>24}" for r in run.outputs))
    for d in dmas:
        cells = []
        for r, outs in run.outputs.items():
            o = outs[d]
            cells.append(f"{o.score:.2f}/{o.confidence:.2f}/{o.freshness:.2f} {','.join(o.pattern_tags)[:9]:<9}")
        print(f"{d:<12} " + " ".join(f"{c:>24}" for c in cells))
    print("(score/confidence/freshness tags)")
    print()
    print(f"{'DMA':<12} {'prio':>5} {'conf':>5} {'review':<6} {'rules':<12} {'pattern':<38} next_step")
    for f in sorted(run.fusion.values(), key=lambda f: f.priority, reverse=True):
        print(f"{f.dma_id:<12} {f.priority:>5.2f} {f.confidence:>5.2f} {str(f.review_required):<6} "
              f"{','.join(f.rules_fired):<12} {f.pattern:<38} {f.next_step}"
              + (f"  [frozen_at {f.frozen_at}]" if f.frozen_at else ""))
        print(f"{'':<12} {f.headline}")
    for u in run.unresolved_reports:
        print(f"    unresolved report {u['report_id']}: {u['method']} - {u['note']}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ingest")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, hlp in [("seed", "load the Data_Pack baseline + generated history (idempotent)"),
                      ("reset", "clear all data and reload the baseline + generated history")]:
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("--no-history", action="store_true", help="skip the generated history")
    sub.add_parser("history", help="generate missing baseline history (never touches real rows)")
    ev = sub.add_parser("export-validation", help="write the validation-only injected dataset to CSV")
    ev.add_argument("--out", type=Path, default=Path(settings.generated_dir) / "validation")
    rp = sub.add_parser("replay", help="replay scenario A-E on top of the current data")
    rp.add_argument("scenario")
    fp = sub.add_parser("file", help="ingest one file as a given source")
    fp.add_argument("source", choices=sorted(pipeline.SOURCES))
    fp.add_argument("path", type=Path)
    fp.add_argument("--origin", default="manual")
    sub.add_parser("analyze", help="run the four intelligence roles at the data clock")
    sub.add_parser("validate", help="offline validation of the roles (writes generated/validation/report.json)")
    rj = sub.add_parser("rejections", help="show the latest rejections")
    rj.add_argument("--limit", type=int, default=20)
    a = p.parse_args(argv)

    db.init_schema()
    if a.cmd in ("seed", "reset"):
        fn = pipeline.seed if a.cmd == "seed" else pipeline.reset
        _print(fn(with_history=False))
        if not a.no_history:
            _print_history(generator.generate_history())
        return 0
    if a.cmd == "history":
        return _print_history(generator.generate_history())
    if a.cmd == "export-validation":
        m = validation_set.export(a.out)
        print(f"validation set {m['version']} (seed {m['seed']}) written to {a.out}")
        for inj in m["injections"]:
            print(f"    {inj['dma_id']}  {inj['pattern']:<24} onset={inj['onset']}")
        return 0
    if a.cmd == "validate":
        import json
        from app.validation.evaluate import evaluate_all
        with db.connect() as conn:
            rep = evaluate_all(conn)
        out = Path(settings.generated_dir) / "validation"
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.json").write_text(json.dumps(rep, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(rep, indent=2, default=str, ensure_ascii=False))
        return 0
    if a.cmd == "analyze":
        return _print_analysis(engine.analyze())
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
