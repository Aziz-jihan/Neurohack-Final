import { useI18n, plainHeadline } from "../lib/i18n.jsx";
import { confWord, FACTORS, isActionable } from "../lib/queue.js";
import { ConfidenceLine } from "./Marks.jsx";

const FACTOR_FILL = { loss_risk: "#0E3A5B", impact: "#1F6E99", report_signal: "#5E9DBF", sla_urgency: "#8FC3DC" };

export function ContributionBar({ item }) {
  const { t, num } = useI18n();
  const c = item.contributions || {};
  const rest = Math.max(0, 1 - FACTORS.reduce((s, f) => s + (c[f] || 0), 0));
  return (
    <div>
      <div className="flex h-[22px] gap-[3px]" aria-hidden="true">
        {FACTORS.map((f) => <div key={f} style={{ flex: c[f] || 0, background: FACTOR_FILL[f] }} />)}
        <div style={{ flex: rest }} className="border-2 border-dashed border-[#C7DAE5]" />
      </div>
      <div className="num mt-2.5 flex flex-wrap gap-x-7 gap-y-1 text-[17px]">
        {FACTORS.map((f) => <span key={f}><b>{num(c[f])}</b> {t(`f_${f}`)}</span>)}
      </div>
    </div>
  );
}

export function caseText(item, t, num, digits) {
  if (!item.case_id) return null;
  return t("caseLine", { id: digits(item.case_id.replace("CASE-", "")), status: t(`s_${item.case_status}`) });
}

export default function LeadCard({ item, queue, population }) {
  const i18n = useI18n();
  const { t, num, digits, hm, dmaName, int, dur } = i18n;
  const act = isActionable(item);
  const review = item.review_required;
  const frozen = item.rank_frozen || item.degraded;
  const fallback = queue.ranker_mode === "fallback";
  const sites = (item.roles?.impact?.tags || []).filter((x) => x.endsWith("_nearby"));
  const step = t(`ns_${item.next_step}`);
  const cs = item.crew_suggestion;
  const crewLine = item.case_assigned_to
    ? t("crewAssigned", { crew: item.case_assigned_to })
    : cs?.crew_id ? (cs.needs_human_confirmation ? t("crewConfirmAfter", { crew: cs.crew_id }) : t("crewSuggested", { crew: cs.crew_id })) : null;
  const caveat = (item.caveats || []).find((c) => c.startsWith("Data delayed"));
  const sensorM = caveat?.match(/sensor (\S+) (?:stale|offline) since (\S+) \((\d+) min\).*last pressure ([\d.]+) kPa at ([^)]+)\)/);
  return (
    <article className={`grid grid-cols-[120px_minmax(0,1fr)_300px] gap-8 rounded bg-sheet px-8 py-7 ${act ? "border-4 border-signal" : "border-[3px] border-ink"} max-xl:grid-cols-[90px_minmax(0,1fr)] max-xl:[&>*:last-child]:col-span-2`}>
      <div className="flex flex-col items-start gap-3.5">
        <div className={`num wide text-[120px] font-extrabold leading-[0.8] max-xl:text-[90px] ${act ? "text-signal" : ""}`}>{digits(item.rank)}</div>
        {frozen && (
          <div className="border-2 border-ink bg-[repeating-linear-gradient(45deg,#fff_0_5px,#E3EDF3_5px_7px)] px-2 py-1 text-[15px] leading-tight">
            {t("rankFrozen")}<br /><span className="num font-bold">{t("atTime", { t: hm(item.frozen_from?.data_as_of || item.frozen_at) })}</span>
          </div>
        )}
        {fallback && !frozen && (
          <div className="border-2 border-dashed border-ochre bg-ochre-wash px-2 py-1 text-[15px] leading-tight">{t("backupFormula")}</div>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-4">
        <div>
          <h2 className="m-0 text-[40px] font-bold leading-[1.05] [font-stretch:110%]">{dmaName(item.dma_id, item.dma_name)}</h2>
          <div className="text-lg text-tide [font-stretch:90%]">
            {item.dma_id}
            {population ? `, ${t("people", { n: int(population) })}` : ""}
            {sites.length ? `, ${t("sitesInside", { sites: sites.map((s) => { const k = s.replace("_nearby", ""); return t(k === "health_site" ? "clinic" : k); }).join(` ${t("and")} `) })}` : ""}
          </div>
        </div>
        <p className="m-0 max-w-[62ch] text-[22px] leading-snug">{plainHeadline(item.headline, i18n)}</p>
        {sensorM && (
          <div className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 border-l-4 border-ochre bg-ochre-wash px-4 py-3 text-lg leading-snug">
            <span className="text-quiet">{t("pressureSensor")}</span>
            <span className="num">{t("sensorSilent", { sensor: sensorM[1], t: hm(sensorM[2]), dur: dur(Number(sensorM[3])) })}</span>
            <span className="text-quiet">{t("lastReadingLabel")}</span>
            <span className="num">{t("lastReading", { kpa: digits(Number(sensorM[4]).toFixed(0)), t: hm(sensorM[5]) })}</span>
          </div>
        )}
        <div>
          <div className="mb-2 text-[17px] text-quiet">{t(item.rank === 1 ? "whyFirst" : "whyHere", { p: num(item.priority) })}</div>
          <ContributionBar item={item} />
        </div>
      </div>
      <div className="flex flex-col gap-4 border-l-2 border-frost pl-7 max-xl:border-l-0 max-xl:pl-0">
        <div>
          <div className="text-base text-quiet">{t("confidence")}</div>
          <div className="flex items-center gap-3">
            <ConfidenceLine value={item.confidence} review={review} width={80} />
            <span className="num text-[26px] font-bold">{t(confWord(item.confidence))}, {num(item.confidence)}</span>
          </div>
          <div className="text-base text-quiet">
            {frozen ? t("confWas") : item.confidence_parts?.agreement >= 0.99 ? t("allAgree") : t("mostAgree")}
          </div>
        </div>
        <div>
          <div className="text-base text-quiet">{t("nextStep")}</div>
          <div className="text-2xl font-semibold">{review ? t("reviewThen", { step: step.toLowerCase() }) : step}</div>
        </div>
        <div>
          <div className="text-base text-quiet">{caseText(item, t, num, digits) || t("noCase")}</div>
          {crewLine && <div className="text-[19px]">{crewLine}</div>}
        </div>
        <a href={`#/dma/${item.dma_id}`} className="flex min-h-[52px] items-center justify-center rounded bg-ink text-xl font-semibold text-paper no-underline hover:bg-tide">
          {review ? t("reviewEvidence") : t("openEvidence")}
        </a>
      </div>
    </article>
  );
}
