import { useState } from "react";
import { api, usePoll } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import QueueTable from "../components/QueueTable.jsx";
import { HatchSwatch, ReviewDash, SolidLine } from "../components/Marks.jsx";

const TH = "border-b-2 border-ink pr-3 pb-1.5 text-left text-[15px] font-normal text-quiet";
const TD = "border-b border-frost py-1.5 pr-3";

function StatusMark({ s }) {
  if (s === "live" || s === "ok") return <SolidLine />;
  if (s === "stale" || s === "estimated" || s === "degraded") return <HatchSwatch />;
  return <ReviewDash />;
}

export default function AnalystView({ queue, onChanged }) {
  const { t, hm, dmaName } = useI18n();
  const status = usePoll(api.status, 10000, [queue.snapshot_id]);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const s = status.data;
  const run = async (label, fn) => {
    setBusy(label); setError(null);
    try { await fn(); await onChanged(); await status.reload(); } catch (e) { setError(e.message); } finally { setBusy(null); }
  };
  const names = Object.fromEntries((queue.items || []).map((i) => [i.dma_id, i.dma_name]));
  const feeds = (s?.feeds || []).filter((f) => f.feed === "pressure");
  return (
    <main className="grid flex-1 grid-cols-[minmax(0,1fr)_520px] gap-0 max-xl:grid-cols-1">
      <section className="flex min-w-0 flex-col gap-6 px-6 py-7 lg:px-10">
        <h1 className="m-0 text-[44px] leading-none font-extrabold [font-stretch:120%]">{t("systemStatus")}</h1>
        <div className="grid grid-cols-2 items-start gap-8 max-lg:grid-cols-1">
          <table className="w-full border-collapse text-lg">
            <caption className="mb-2 text-left text-2xl font-bold">{t("feeds")}</caption>
            <thead><tr><th scope="col" className={TH}>{t("area")}</th><th scope="col" className={TH}>{t("sensor")}</th><th scope="col" className={TH}>{t("status")}</th><th scope="col" className={TH}>{t("lastLive")}</th></tr></thead>
            <tbody>
              {feeds.map((f) => (
                <tr key={`${f.dma_id}-${f.sensor}`} className={f.status === "live" ? "" : "bg-ochre-wash font-semibold"}>
                  <td className={TD}>{dmaName(f.dma_id, names[f.dma_id])}</td>
                  <td className={`${TD} num text-base`}>{f.sensor}</td>
                  <td className={TD}><span className="flex items-center gap-2"><StatusMark s={f.status} />{t(`st_${f.status}`)}</span></td>
                  <td className={`${TD} num`}>{f.last_live_at ? hm(f.last_live_at) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex flex-col gap-6">
            <table className="w-full border-collapse text-lg">
              <caption className="mb-2 text-left text-2xl font-bold">{t("roles")}</caption>
              <tbody>
                {Object.entries(s?.roles || {}).map(([r, v]) => (
                  <tr key={r}><th scope="row" className={`${TD} text-left font-semibold`}>{t(`r_${r}`)}</th>
                    <td className={TD}><span className="flex items-center gap-2"><StatusMark s={v.status} />{t(`st_${v.status}`)}</span></td></tr>
                ))}
              </tbody>
            </table>
            <table className="w-full border-collapse text-base">
              <caption className="mb-2 text-left text-2xl font-bold">{t("versions")}</caption>
              <tbody className="num">
                {[["API", s?.api_version], ["Policy", s?.policy_version], ["Roles", s?.model_version],
                  ["Ranker", `${queue.ranker_version} (${queue.ranker_mode})`]].map(([k, v]) => (
                  <tr key={k}><th scope="row" className={`${TD} text-left font-normal text-quiet`}>{k}</th><td className={TD}>{v || "–"}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <QueueTable items={queue.items || []} queue={queue} collapseQuietAfter={99} />
      </section>
      <aside className="flex flex-col gap-4 border-l-2 border-ink bg-sheet px-8 py-7 max-xl:border-t-2 max-xl:border-l-0">
        <h2 className="m-0 text-2xl font-bold">{t("demo")}</h2>
        <p className="m-0 text-lg leading-snug text-quiet">{t("demoNote")}</p>
        <div className="grid grid-cols-5 gap-2">
          {["A", "B", "C", "D", "E"].map((x) => (
            <button key={x} type="button" disabled={!!busy} onClick={() => run(x, () => api.replay(x))}
              className="min-h-12 rounded border-2 border-ink bg-sheet text-lg font-semibold hover:bg-frost">
              {busy === x ? "…" : x}
            </button>
          ))}
        </div>
        <button type="button" disabled={!!busy} onClick={() => run("reset", api.reset)}
          className="min-h-12 rounded bg-ink px-4 text-lg font-semibold text-paper hover:bg-tide">
          {busy === "reset" ? t("working") : t("reset")}
        </button>
        {error && <p role="alert" className="m-0 text-base text-signal">{error}</p>}
        {(s?.problems || []).length > 0 && (
          <ul className="m-0 list-disc border-l-4 border-ochre bg-ochre-wash py-2 pr-3 pl-8 text-base">
            {s.problems.map((p) => <li key={p}>{p}</li>)}
          </ul>
        )}
      </aside>
    </main>
  );
}
