import { useState } from "react";
import { api, usePoll } from "../lib/api.js";
import { plainHeadline, useI18n } from "../lib/i18n.jsx";
import { CaseActions } from "../components/CasePanel.jsx";

const cap = (x) => x.replace(/^./, (c) => c.toUpperCase());

function Row({ k, v }) {
  return (
    <div className="grid grid-cols-[110px_1fr] gap-2.5 border-t border-frost py-2">
      <span className="text-quiet">{k}</span><span>{v}</span>
    </div>
  );
}

function ConfirmedJob({ item, onChanged }) {
  const i18n = useI18n();
  const { t, digits, hm, dmaName } = i18n;
  const detail = usePoll(() => api.dma(item.dma_id), 15000, [item.dma_id, item.case_status]);
  const d = detail.data;
  const reports = d?.reports?.items || [];
  const sites = d?.critical_sites || [];
  const times = reports.map((r) => r.ts).sort();
  const wo = d?.work_orders?.find((w) => w.status === "open");
  const refresh = async () => { await onChanged(); await detail.reload(); };
  return (
    <article className="rounded border-[3px] border-signal bg-sheet p-4">
      <div className="flex items-baseline gap-2.5">
        <span className="num text-[34px] leading-none font-extrabold text-signal">{digits(item.rank)}</span>
        <h2 className="m-0 text-2xl leading-tight font-bold">{dmaName(item.dma_id, item.dma_name)}</h2>
      </div>
      <p className="mt-2.5 mb-3 text-[19px] leading-snug"><b>{t(`ns_${item.next_step}`)}.</b> {plainHeadline(item.headline, i18n)}</p>
      {item.case_id && <Row k={t("caseShort")} v={`${digits(item.case_id.replace("CASE-", ""))}, ${t(`s_${item.case_status}`)}`} />}
      {reports.length > 0 && (
        <Row k={t("reportsShort")} v={`${cap([...new Set(reports.map((r) => t(`cat_${r.category}`).toLowerCase()))].join(", "))}, ${hm(times[0])}–${hm(times[times.length - 1])}`} />
      )}
      {sites.length > 0 && <Row k={t("nearby")} v={cap(sites.map((s) => `${t(s.type)} ${digits(s.distance_m)} m`).join(", "))} />}
      {wo?.sla_hours_remaining != null && <Row k={t("deadline")} v={t("woDue", { wo: wo.wo_id, h: digits(wo.sla_hours_remaining.toFixed(0)) })} />}
      <div className="mt-3">
        {d?.case && <CaseActions item={d} kase={d.case} role="crew" onChanged={refresh} compact />}
      </div>
    </article>
  );
}

export default function CrewView({ queue, onChanged }) {
  const { t, digits, dmaName } = useI18n();
  const crews = (queue.crews || []).filter((c) => c.on_shift);
  const [crewId, setCrewId] = useState(() => (crews.find((c) => c.available) || crews[0])?.crew_id);
  const crew = crews.find((c) => c.crew_id === crewId) || crews[0];
  const items = queue.items || [];
  const confirmed = crew ? items.filter((i) => i.case_assigned_to === crew.crew_id && !["RESOLVED", "CLOSED_FALSE_POSITIVE"].includes(i.case_status)) : [];
  const pending = crew ? items.filter((i) => i.crew_suggestion?.crew_id === crew.crew_id && i.crew_suggestion.status === "suggested") : [];
  return (
    <main className="mx-auto flex w-full max-w-[480px] flex-1 flex-col gap-4 px-4 py-5 text-[17px]">
      <div className="flex items-baseline justify-between gap-3">
        <h1 className="m-0 text-[30px] leading-none font-extrabold [font-stretch:120%]">{t("yourJobs")}</h1>
        {crews.length > 1 && (
          <label className="flex items-center gap-2 text-base text-quiet">
            {t("pickCrew")}
            <select value={crew?.crew_id} onChange={(e) => setCrewId(e.target.value)} className="min-h-11 rounded border-2 border-ink bg-sheet px-2 text-ink">
              {crews.map((c) => <option key={c.crew_id} value={c.crew_id}>{c.crew_id}</option>)}
            </select>
          </label>
        )}
      </div>
      {crew && <div className="-mt-2 text-base text-quiet">{t("crewOf", { crew: crew.crew_id, type: t(`ct_${crew.crew_type}`) })}</div>}
      {confirmed.map((it) => <ConfirmedJob key={it.dma_id} item={it} onChanged={onChanged} />)}
      {pending.map((it) => (
        <article key={it.dma_id} className="rounded border-2 border-dashed border-ochre bg-ochre-wash px-4 py-3.5">
          <div className="flex items-baseline gap-2.5">
            <span className="num text-[26px] leading-none font-extrabold">{digits(it.rank)}</span>
            <h2 className="m-0 text-[21px] leading-tight font-bold">{dmaName(it.dma_id, it.dma_name)}</h2>
          </div>
          <p className="mt-2 mb-0 text-[17px] leading-snug">{t("suggestedWait")}</p>
        </article>
      ))}
      {!confirmed.length && !pending.length && <p className="text-lg text-quiet">{t("noJobs")}</p>}
      <p className="mt-auto text-[15px] leading-relaxed text-quiet">{t("crewDecides")}</p>
    </main>
  );
}
