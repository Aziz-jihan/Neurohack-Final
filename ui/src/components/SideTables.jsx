import { useI18n } from "../lib/i18n.jsx";
import { crewLoad, keyCounts } from "../lib/queue.js";
import { HollowDot, RedBox, SITE_SVG, SvgMark, reportSvg } from "./Marks.jsx";

const TH = "border-b-[1.5px] border-shallow pb-1.5 pr-3 text-left text-[15px] font-normal text-foam";
const TD = "py-1.5 pr-3";

export function KeyTable({ items, mapData }) {
  const { t, digits } = useI18n();
  const k = keyCounts(items);
  const row = (n) => (n ? "font-semibold" : "text-foam");
  return (
    <table className="w-full border-collapse border-t border-deep text-[17px]">
      <caption className="mb-1.5 pt-3.5 text-left text-[22px] font-bold">{t("key")}</caption>
      <thead><tr><th scope="col" className={`${TH} w-[130px]`}>{t("tellsYou")}</th><th scope="col" className={`${TH} w-14`}>{t("mark")}</th>
        <th scope="col" className={TH}>{t("meaning")}</th><th scope="col" className={`${TH} pr-0 text-right`}>{t("areasNow")}</th></tr></thead>
      <tbody className="border-b-[1.5px] border-shallow">
        <tr className={row(k.act)}><th scope="rowgroup" rowSpan={2} className={`${TD} align-top font-semibold text-paper text-left`}>{t("urgency")}</th>
          <td className={TD}><RedBox light /></td><td className={TD}>{t("actNow")}</td><td className="num py-1.5 text-right font-bold">{digits(k.act)}</td></tr>
        <tr className={row(k.quiet)}><td className={TD}><HollowDot light /></td><td className={TD}>{t("nothingUnusual")}</td><td className="num py-1.5 text-right">{digits(k.quiet)}</td></tr>
      </tbody>
      <tbody>
        <tr className={row(k.live)}><th scope="rowgroup" rowSpan={3} className={`${TD} align-top font-semibold text-paper text-left`}>{t("trust")}</th>
          <td className={TD}><svg width="40" height="8" aria-hidden="true"><line x1="0" y1="4" x2="40" y2="4" stroke="#F3F7F9" strokeWidth="6" /></svg></td>
          <td className={TD}>{t("confidentLive")}</td><td className="num py-1.5 text-right">{digits(k.live)}</td></tr>
        <tr className={row(k.review)}><td className={TD}><svg width="40" height="8" aria-hidden="true"><line x1="0" y1="4" x2="40" y2="4" stroke="#F3C77A" strokeWidth="4" strokeDasharray="7 5" /></svg></td>
          <td className={TD}>{t("mustReview")}</td><td className="num py-1.5 text-right">{digits(k.review)}</td></tr>
        <tr className={row(k.frozen)}><td className={TD}><span className="hatch block h-3 w-9 border-2 border-paper text-paper" /></td>
          <td className={TD}>{t("delayedFrozen")}</td><td className="num py-1.5 text-right">{digits(k.frozen)}</td></tr>
      </tbody>
      <tbody className="border-t-[1.5px] border-shallow">
        <tr><th scope="rowgroup" rowSpan={2} className={`${TD} align-top font-semibold text-paper text-left`}>{t("places")}</th>
          <td className={TD}><span className="flex gap-1"><SvgMark svg={SITE_SVG.clinic} /><SvgMark svg={SITE_SVG.school} /></span></td>
          <td className={TD}>{t("sitesMeaning")}</td><td className="num py-1.5 text-right">{digits(mapData?.critical_sites?.length || 0)}</td></tr>
        <tr className={row(mapData?.report_clusters?.length)}><td className={TD}><SvgMark svg={reportSvg(digits(6), 28)} /></td>
          <td className={TD}>{t("reportsMeaning")}</td><td className="num py-1.5 text-right">{digits(mapData?.report_clusters?.length || 0)}</td></tr>
      </tbody>
    </table>
  );
}

export function CrewsTable({ crews, items }) {
  const { t, digits } = useI18n();
  const onShift = crews.filter((c) => c.on_shift);
  const off = crews.filter((c) => !c.on_shift);
  const short = (id) => id.replace("CREW-", "");
  return (
    <table className="w-full border-collapse text-lg">
      <caption className="mb-2 text-left text-[22px] font-bold">{t("crews")}</caption>
      <thead><tr><th scope="col" className={TH}>{t("crew")}</th><th scope="col" className={TH}>{t("skill")}</th>
        <th scope="col" className={TH}>{t("base")}</th><th scope="col" className={`${TH} pr-0 text-right`}>{t("tonight")}</th></tr></thead>
      <tbody>
        {onShift.map((c) => {
          const load = crewLoad(c, items);
          const status = c.status === "busy" ? t("busy") : load.total ? t("jobsOf", { a: digits(load.total), b: digits(c.max_jobs_per_shift) }) : t("free");
          return (
            <tr key={c.crew_id} className={c.available ? "" : "text-foam"}>
              <th scope="row" className="num border-b border-deep py-1.5 pr-3 text-left font-semibold">{short(c.crew_id)}</th>
              <td className="border-b border-deep py-1.5 pr-3">{t(`ct_${c.crew_type}`)}</td>
              <td className="border-b border-deep py-1.5 pr-3">{c.base_zone_code}</td>
              <td className={`num border-b border-deep py-1.5 text-right whitespace-nowrap ${c.available ? "font-semibold" : ""}`}>{status}</td>
            </tr>
          );
        })}
        {off.length > 0 && (
          <tr className="text-foam">
            <th scope="row" className="num py-1.5 pr-3 text-left font-semibold">{off.map((c) => short(c.crew_id)).join(", ")}</th>
            <td className="py-1.5 pr-3">{[...new Set(off.map((c) => t(`ct_${c.crew_type}`)))].join(", ")}</td>
            <td className="py-1.5 pr-3">{[...new Set(off.map((c) => c.base_zone_code))].join(", ")}</td>
            <td className="py-1.5 text-right">{t("offShift")}</td>
          </tr>
        )}
      </tbody>
    </table>
  );
}
