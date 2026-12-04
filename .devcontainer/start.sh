#!/usr/bin/env bash
# Codespaces start hook: start the stack and load the baseline. Runs on every codespace start; safe to repeat
# (make up rebuilds only what changed, make seed is idempotent and opens the demo case only once).
set -euo pipefail
cd "$(dirname "$0")/.."
# Same as containerEnv in devcontainer.json; set here too so a codespace created before it still gets it.
export COMPOSE_FILE="docker-compose.yml:.devcontainer/compose.codespaces.yml"

echo "Waiting for Docker..."
for _ in $(seq 60); do docker info >/dev/null 2>&1 && break; sleep 1; done
docker info >/dev/null 2>&1 || { echo "Docker did not start. Rebuild the codespace."; exit 1; }

command -v make >/dev/null || { sudo apt-get update -qq && sudo apt-get install -y -qq make; }

make up

echo "Waiting for the API..."
for _ in $(seq 90); do
  docker compose exec -T api python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/ready')" \
    >/dev/null 2>&1 && break
  sleep 2
done

make seed >/dev/null
make health

cat <<'EOF'

Ready. Open the Ports tab:
  8080  Operator UI     (to share with judges: right-click > Port Visibility > Public)
  3000  Grafana
  9090  Prometheus
  8000  API, docs at /docs
Before a demo: make demo-check
EOF
