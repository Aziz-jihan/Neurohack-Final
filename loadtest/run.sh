#!/usr/bin/env bash
# Phase 12: run the Locust scenario at 10, 25 and 50 users (2 min each, by default) against the API on the
# Compose network. Results: loadtest/results/u<N>_{stats,stats_history,failures}.csv and u<N>.html.
# Usage: loadtest/run.sh [duration] [users...]     e.g. loadtest/run.sh 30s 10
set -euo pipefail
cd "$(dirname "$0")/.."
DURATION=${1:-2m}; shift || true
USERS=("${@:-10 25 50}"); USERS=(${USERS[@]})
IMAGE=${LOCUST_IMAGE:-locustio/locust:2.43.1}
NET=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}' "$(docker compose ps -q api)")
mkdir -p loadtest/results
curl -sf -X POST localhost:8000/api/reset >/dev/null      # same baseline for every run
for u in "${USERS[@]}"; do
  echo "== $u users for $DURATION"
  date -u +%Y-%m-%dT%H:%M:%SZ > "loadtest/results/u${u}_started_at.txt"
  docker run --rm --network "$NET" --user "$(id -u):$(id -g)" -v "$PWD/loadtest:/mnt/locust" -w /mnt/locust "$IMAGE" \
    -f locustfile.py --headless --host http://api:8000 -u "$u" -r "$u" -t "$DURATION" --only-summary \
    --csv "results/u${u}" --html "results/u${u}.html" 2>&1 | tail -n 25
  sleep 10   # let the API settle between runs
done
python3 loadtest/summarize.py loadtest/results "${USERS[@]}"
