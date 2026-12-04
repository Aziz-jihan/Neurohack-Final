"""Turn Locust's per-run CSVs into the markdown table used in docs/LOADTEST.md."""

import csv
import sys
from pathlib import Path


def main(folder: str, *users: str) -> None:
    out = ["| Users | Endpoint | Requests | RPS | p50 ms | p95 ms | p99 ms | max ms | Errors |",
           "|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
    for u in users:
        f = Path(folder) / f"u{u}_stats.csv"
        if not f.exists():
            continue
        for r in csv.DictReader(f.open()):
            n, fails = int(r["Request Count"]), int(r["Failure Count"])
            name = "**all**" if r["Name"] == "Aggregated" else f"`{r['Name']}`"
            err = f"{fails} ({100 * fails / n:.2f} %)" if n else "0"
            out.append(f"| {u} | {name} | {n} | {float(r['Requests/s']):.1f} | {r['50%']} | {r['95%']} | {r['99%']} | "
                       f"{float(r['Max Response Time']):.0f} | {err} |")
    table = "\n".join(out)
    (Path(folder) / "summary.md").write_text(table + "\n")
    print(table)


if __name__ == "__main__":
    main(*sys.argv[1:])
