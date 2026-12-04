import { api, usePoll } from "../lib/api.js";
import { plainFusion, plainHeadline, useI18n } from "../lib/i18n.jsx";
import { roleSentence } from "../lib/evidence.js";
import { confWord, isActionable, ROLES } from "../lib/queue.js";
import NightFlowChart from "../components/NightFlowChart.jsx";
import CasePanel from "../components/CasePanel.jsx";
import { ContributionBar } from "../components/LeadCard.jsx";
import { ConfidenceLine } from "../components/Marks.jsx";
import { ErrorPanel } from "../components/Banners.jsx";

const TH = "border-b-2 border-ink pr-3.5 pb-2 text-left text-[15px] font-normal text-quiet";
const TD = "border-b border-frost py-2.5 pr-3.5 align-top";

function Bar({ v, review }) {
  const { num } = useI18n();
  return (
    <span className="flex items-center gap-2">
      <span className="block h-2.5 w-[70px] bg-mist"><span className="block h-2.5" style={{ width: `${Math.round(v * 100)}%`, background: review ? "#B7791F" : "#0E3A5B" }} /></span>
      <span className="num">{num(v)}</span>
    </span>
  );
}

// Roles that say whether something is wrong (impact only says how much is at stake, so it is left out).
const EVIDENCE_ROLES = ["temporal", "hydraulic", "reports"];
const PROBLEM_SCORE = 0.3;

// Shown when the evidence does not all point one way: roles split, fusion recorded a conflict, or it lists other
// explanations. A person should see the case against the headline before committing a crew.
function Disagreement({ d }) {
  const { t, num, lang } = useI18n();
  const roles = EVIDENCE_ROLES.filter((r) => d.roles?.[r]?.status === "ok");
  const yes = roles.filter((r) => d.roles[r].score >= PROBLEM_SCORE);
  const no = roles.filter((r) => d.roles[r].score < PROBLEM_SCORE);
  const split = yes.length > 0 && no.length > 0;
  const conflicts = d.conflicts || [];
  const alternatives = d.alternatives || [];
  if (!split && !conflicts.length && !alternatives.length) return null;
  const roleList = (rs) => rs.map((r) => (
    <li key={r} className="flex items-baseline gap-2"><span className="font-semibold">{t(`r_${r}`)}</span><span className="num text-quiet">{num(d.roles[r].score)}</span></li>
  ));
  return (
    <section aria-labelledby="disagree" className="max-w-[80ch] border-l-4 border-ochre bg-ochre-wash py-3 pr-5 pl-5">
      <h2 id="disagree" className="m-0 mb-2 text-[22px] font-bold">{t("disagreeTitle")}</h2>
      {split && (
        <div className="mb-3 grid grid-cols-2 gap-6 text-[19px] max-md:grid-cols-1">
          <div><h3 className="m-0 mb-1 text-[17px] font-normal text-quiet">{t("pointsToProblem")}</h3><ul className="m-0 list-none p-0">{roleList(yes)}</ul></div>
          <div><h3 className="m-0 mb-1 text-[17px] font-normal text-quiet">{t("seesNothing")}</h3><ul className="m-0 list-none p-0">{roleList(no)}</ul></div>
        </div>
      )}
      {conflicts.length > 0 && (
        <><h3 className="m-0 mb-1 text-[17px] font-normal text-quiet">{t("conflictsTitle")}</h3>
          <ul className="m-0 mb-3 list-disc pl-5 text-[19px] leading-snug">{conflicts.map((c) => <li key={c}>{plainFusion(c, lang)}</li>)}</ul></>
      )}
      {alternatives.length > 0 && (
        <><h3 className="m-0 mb-1 text-[17px] font-normal text-quiet">{t("alternativesTitle")}</h3>
          <ul className="m-0 mb-2 list-disc pl-5 text-[19px] leading-snug">{alternatives.map((a) => <li key={a}>{plainFusion(a, lang)}</li>)}</ul></>
      )}
      <p className="m-0 text-[15px] text-quiet">{t("disagreeNote")}</p>
    </section>
  );
}

export default function EvidenceView({ id, queue, role, onChanged }) {
  const i18n = useI18n();
  const { t, num, digits, hm, dmaName } = i18n;
  // Refresh with the queue so a new snapshot (replay, case change) shows here too.
  const detail = usePoll(() => api.dma(id), 15000, [id, queue.snapshot_id, queue.computed_at]);
  const explain = usePoll(() => api.explain(id, i18n.lang), 15000, [id, i18n.lang, queue.snapshot_id, queue.computed_at]);
  if (detail.error && !detail.data) return <ErrorPanel error={detail.error} onRetry={detail.reload} />;
  const d = detail.data;
  if (!d) return <p className="p-10 text-xl text-quiet">{t("loading")}</p>;
  const act = isActionable(d);
  const refresh = async () => { await onChanged?.(); await detail.reload(); };
  const reports = d.reports?.items || [];
  return (
    <main className="grid flex-1 grid-cols-[minmax(0,1fr)_520px] max-xl:grid-cols-1">
      <section className="flex min-w-0 flex-col gap-5 px-6 pt-6 pb-7 lg:px-10">
        <div className="flex flex-wrap items-center gap-6">
          <a href="#/" className="flex min-h-12 items-center rounded border-2 border-ink px-4 text-lg font-semibold text-ink no-underline hover:bg-frost">{t("backToQueue")}</a>
          <div className={`flex items-baseline gap-4 rounded bg-sheet px-4 py-1.5 ${act ? "border-4 border-signal" : "border-2 border-ink"}`}>
            <span className={`num text-[44px] leading-none font-extrabold [font-stretch:125%] ${act ? "text-signal" : ""}`}>{digits(d.rank)}</span>
            <h1 className="m-0 text-[44px] leading-tight font-extrabold [font-stretch:118%] max-md:text-[32px]">{dmaName(d.dma_id, d.dma_name)}</h1>
          </div>
          <div className="text-lg leading-snug text-quiet">
            {d.dma_id}<br />
            {t("priority")} <b className="num text-ink">{num(d.priority)}</b>, {t("confidence").toLowerCase()} <b className="num text-ink">{t(confWord(d.confidence)).toLowerCase()}, {num(d.confidence)}</b>
          </div>
        </div>
        <p className="m-0 max-w-[70ch] text-[22px] leading-snug">{plainHeadline(d.headline, i18n)}</p>
        {explain.data?.sentences?.length > 0 && (
          <section aria-labelledby="plain-words" className="max-w-[80ch] border-l-4 border-ink pl-5">
            <h2 id="plain-words" className="m-0 mb-1.5 text-[22px] font-bold">{t("plainWords")}</h2>
            <p className="m-0 text-[19px] leading-relaxed">
              {explain.data.sentences.map((s) => (
                <span key={s.id} title={s.fields.join("\n")} className="decoration-frost decoration-2 underline-offset-4 hover:underline">{s.text} </span>
              ))}
            </p>
            <p className="m-0 mt-1.5 text-[15px] text-quiet">{t("plainWordsNote")}</p>
          </section>
        )}
        <Disagreement d={d} />
        <div className="rounded border-2 border-ink bg-sheet px-5 pt-4 pb-2">
          <div className="flex flex-wrap items-baseline justify-between gap-4">
            <h2 className="m-0 text-[26px] font-bold">{t("nightFlowTitle")}</h2>
            <span className="flex flex-wrap items-center gap-4 text-base text-quiet">
              <span className="flex items-center gap-1.5"><svg width="28" height="6" aria-hidden="true"><line x1="0" y1="3" x2="28" y2="3" stroke="#0E3A5B" strokeWidth="4" /></svg>{t("meterReadings")}</span>
              <span className="flex items-center gap-1.5"><svg width="28" height="6" aria-hidden="true"><line x1="0" y1="3" x2="28" y2="3" stroke="#5E9DBF" strokeWidth="2" strokeDasharray="4 4" /></svg>{t("rebuiltHistory")}</span>
              <span>{t("perHour")}</span>
            </span>
          </div>
          <NightFlowChart series={d.series} driftSince={d.roles?.temporal?.evidence?.drift_since} />
        </div>
        <div>
          <div className="mb-2 text-[17px] text-quiet">{t(d.rank === 1 ? "whyFirst" : "whyHere", { p: num(d.priority) })}</div>
          <ContributionBar item={d} />
        </div>
        <table className="w-full border-collapse text-[19px]">
          <caption className="mb-2 text-left text-[26px] font-bold">{t("signalsTitle")}</caption>
          <thead><tr><th scope="col" className={TH}>{t("signal")}</th><th scope="col" className={TH}>{t("score")}</th>
            <th scope="col" className={TH}>{t("confidence")}</th><th scope="col" className={TH}>{t("whatItSaw")}</th></tr></thead>
          <tbody>
            {ROLES.map((r) => {
              const ro = d.roles?.[r];
              if (!ro) return null;
              const weak = ro.freshness < 1 || ro.status !== "ok";
              return (
                <tr key={r} className={weak ? "bg-ochre-wash" : ""}>
                  <th scope="row" className={`${TD} text-left font-semibold whitespace-nowrap`}>{t(`r_${r}`)}</th>
                  <td className={`${TD} num text-[22px] font-bold`}>{num(ro.score)}</td>
                  <td className={TD}><Bar v={ro.confidence} review={weak} /></td>
                  <td className={`${TD} leading-snug`}>{roleSentence(r, ro.evidence, i18n)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
      <aside aria-label={t("reportsTitle")} className="flex flex-col gap-6 border-l-2 border-ink bg-sheet px-8 py-6 max-xl:border-t-2 max-xl:border-l-0">
        <table className="w-full border-collapse text-lg">
          <caption className="mb-1.5 text-left text-2xl font-bold">{t("reportsTitle")}</caption>
          {reports.length ? (
            <>
              <thead><tr><th scope="col" className={TH}>{t("time")}</th><th scope="col" className={TH}>{t("from")}</th><th scope="col" className={TH}>{t("whatTheySaid")}</th></tr></thead>
              <tbody>
                {reports.slice(0, 8).map((r) => {
                  const dupOf = r.duplicate_of && reports.find((x) => x.report_id === r.duplicate_of);
                  return (
                    <tr key={r.report_id}>
                      <td className={`${TD} num font-semibold`}>{hm(r.ts)}</td>
                      <td className={TD}>{t(`ch_${r.channel}`)}</td>
                      <td className={`${TD} text-xl leading-snug`} lang={r.lang_detected === "bn" ? "bn" : "en"}>
                        {r.text}
                        <span className="block text-[15px] text-quiet" lang={i18n.lang}>
                          {r.category ? t(`cat_${r.category}`) : ""}{dupOf ? `, ${t("sameAs", { t: hm(dupOf.ts) })}` : ""}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </>
          ) : (
            <tbody><tr><td className="py-2 text-lg text-quiet">{t("noReports", { h: digits(d.reports?.window_hours ?? 6) })}</td></tr></tbody>
          )}
        </table>
        <CasePanel item={d} kase={d.case} role={role} onChanged={refresh} />
        <div className="border-t-2 border-frost pt-3.5 text-[17px] leading-relaxed text-quiet">
          <b className="text-ink">{t("personDecides")}</b> {t("personDecidesText")}
        </div>
        {d.review_required && (
          <div className="flex items-center gap-3 text-lg"><ConfidenceLine value={d.confidence} review />{t("mustReview")}</div>
        )}
      </aside>
    </main>
  );
}
