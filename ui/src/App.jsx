import { useEffect, useState } from "react";

// Phase 0 shell: proves UI -> nginx -> API wiring against the frozen contract.
// The real queue, map and case views are built in Phase 8.
export default function App() {
  const [health, setHealth] = useState(null);
  const [queue, setQueue] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetch("/health").then((r) => r.json()).then(setHealth).catch((e) => setError(String(e)));
    fetch("/api/queue").then((r) => r.json()).then(setQueue).catch((e) => setError(String(e)));
  }, []);

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", padding: 16, maxWidth: 1100, margin: "0 auto" }}>
      <h1 style={{ fontSize: 20 }}>NRW / Leak Prioritization Command</h1>
      <p>
        API: <b>{health ? health.status : error ? "unreachable" : "…"}</b>
        {queue && (
          <>
            {" · "}policy {queue.policy_version} · ranker {queue.ranker_mode}
            {queue.mock && <b style={{ color: "#b45309" }}> · MOCK DATA</b>}
          </>
        )}
      </p>
      {queue && (
        <div style={{ overflowX: "auto" }}>
          <table style={{ borderCollapse: "collapse", width: "100%" }}>
            <thead>
              <tr>
                {["#", "DMA", "Pattern", "Priority", "Confidence", "Review", "Next step"].map((h) => (
                  <th key={h} style={{ textAlign: "left", borderBottom: "1px solid #ccc", padding: 6 }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {queue.items.map((it) => (
                <tr key={it.dma_id}>
                  <td style={{ padding: 6 }}>{it.rank}</td>
                  <td style={{ padding: 6 }}>{it.dma_id}</td>
                  <td style={{ padding: 6 }}>{it.pattern}</td>
                  <td style={{ padding: 6 }}>{it.priority.toFixed(2)}</td>
                  <td style={{ padding: 6 }}>{it.confidence.toFixed(2)}</td>
                  <td style={{ padding: 6 }}>{it.review_required ? "needs review" : ""}</td>
                  <td style={{ padding: 6 }}>{it.next_step}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
