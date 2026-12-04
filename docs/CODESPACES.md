# Run it in GitHub Codespaces

A codespace is a cloud machine with Docker, opened from the GitHub repo. The repo's
[`.devcontainer/`](../.devcontainer/) config starts the whole stack (all 7 containers) and loads the baseline,
so there is nothing to install. Useful for a demo from any laptop, or as a backup if the demo machine fails.

## Start it

1. On https://github.com/Aziz-jihan/Neurohack-Final: **Code** → **Codespaces** → **Create codespace on main**.
   (Or from a terminal: `gh codespace create -R Aziz-jihan/Neurohack-Final -b main`, then pick the 2-core machine.)
2. Wait. The first start builds the images: a few minutes. The terminal shows the start script; it ends with
   `Ready. Open the Ports tab`. Later starts take well under a minute.
3. The operator UI opens in a browser tab by itself (port 8080). If it does not: **Ports** tab → 8080 → globe
   icon.
4. In the codespace terminal, before presenting:

   ```bash
   make demo-check      # must end "READY for the demo"
   ```

Every `make` command in the README works in the codespace terminal.

## The ports

| Port | What | URL shape |
|---|---|---|
| 8080 | Operator UI | `https://<codespace-name>-8080.app.github.dev` |
| 3000 | Grafana | `https://<codespace-name>-3000.app.github.dev` |
| 9090 | Prometheus | `…-9090.app.github.dev` |
| 8000 | API, docs at `/docs` | `…-8000.app.github.dev` |

Forwarded ports are **private** by default: only you, signed in to GitHub, can open them.

## Share it with judges

**Ports** tab → right-click **8080** → **Port Visibility** → **Public**. Then copy its address and share it.
(From a terminal: `gh codespace ports visibility 8080:public -c <codespace-name>`.)

Make **only 8080** public. The UI reaches the API through its own `/api` proxy, so the other ports can stay
private. Anyone with a public link can use everything the UI offers, including Reset and case changes (there is no
login), so share it only with the people who need it and set it back to **Private** afterwards.

## Keep it running for the demo

- A codespace **stops after 30 minutes without activity** by default. Before a demo, raise the idle timeout
  (GitHub → Settings → Codespaces → Default idle timeout, up to 4 hours), and keep the codespace tab open.
- When it stops, the data stays. Reopening it runs the start script again: the stack comes back on the same
  data.
- A stopped codespace is deleted after a period of inactivity (30 days by default; set in the same settings page).
  The repo is not affected.

## What it costs

Personal GitHub accounts get a monthly free allowance of Codespaces compute and storage. The 2-core machine
this config asks for (8 GB memory, enough for the stack) uses the allowance at the slowest rate. Check the
current allowance on GitHub's billing page (Settings → Billing and plans). Stop the codespace when you are done:
**Codespaces** page → **⋯** → **Stop codespace**, or `gh codespace stop`.

A 4-core machine builds faster but uses the allowance twice as fast; choose it at creation (**⋯** → **New with
options**) only if the 2-core one feels slow.

## If something goes wrong

| Problem | Do |
|---|---|
| The start script stopped with an error | In the terminal: `bash .devcontainer/start.sh` |
| `pip install` times out (`Read timed out` from pypi.org) during the build | Docker's inner network inside a codespace stalls large downloads, and Compose there refuses host-network builds. So in a codespace `make up` builds the images with `.devcontainer/build-images.sh` (plain `docker build --network host`) and starts them with `docker compose up -d --no-build`. Always use `make up` or the start script there, not `docker compose up --build` |
| "Docker did not start" | Command palette → **Codespaces: Rebuild Container** |
| UI loads but shows no data | `make reset` |
| A judge's link shows a GitHub sign-in page | Port 8080 is still private: make it public (above) |
| Map tiles missing | The map uses OpenStreetMap tiles loaded by the viewer's browser; check their network |
| Slow after a long idle | It was stopped: the first request wakes it; wait for the start script to finish |
