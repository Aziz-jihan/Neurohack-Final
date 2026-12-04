import { useI18n, plainHeadline } from "../lib/i18n.jsx";
import { isActionable } from "../lib/queue.js";
import { ConfidenceLine, ReviewDash } from "./Marks.jsx";

function crewCell(it, t) {
  const cs = it.crew_suggestion || {};
  if (it.case_assigned_to) return t("crewAssigned", { crew: it.case_assigned_to });
  if (cs.status === "suggested") return cs.needs_human_confirmation ? t("crewConfirmAfter", { crew: cs.crew_id }) : t("crewSuggested", { crew: cs.crew_id });
  if (cs.status === "no_crew_available") return t("noCrew");
  return it.review_required ? t("reviewOnly") : t("noneNeeded");
}

const COLS = "grid grid-cols-[56px_minmax(0,1.5fr)_minmax(0,1.6fr)_200px_150px_minmax(0,1.2fr)] gap-5 max-xl:grid-cols-[48px_minmax(0,1.4fr)_minmax(0,1.4fr)_150px_120px]";

export default function QueueTable({ items, queue, collapseQuietAfter = 4 }) {
  const i18n = useI18n();
  const { t, num, digits, dmaName } = i18n;
  // Keep the projector screen to one page: quiet areas past the cut-off collapse into one line.
  const quietTail = items.filter((it, idx) => idx >= collapseQuietAfter && !isActionable(it) && !it.review_required && !it.degraded);
  const shown = items.filter((it) => !quietTail.includes(it));
  const fallback = queue.ranker_mode === "fallback";
  return (
    <div role="table" aria-label={t("checkFirst")} className="flex flex-col">
      <div role="row" className={`${COLS} border-b-2 border-ink px-2 pb-2 text-base text-quiet`}>
        <span role="columnheader">{t("rank")}</span><span role="columnheader">{t("area")}</span>
        <span role="columnheader">{t("whatWeSee")}</span><span role="columnheader">{t("priority")}</span>
        <span role="columnheader">{t("confidence")}</span><span role="columnheader" className="max-xl:hidden">{t("crew")}</span>
      </div>
      {shown.map((it) => {
        const act = isActionable(it);
        const ink = act || it.review_required ? "text-ink" : "text-quiet";
        return (
          <a key={it.dma_id} role="row" href={`#/dma/${it.dma_id}`}
            className={`${COLS} items-center border-b border-frost px-2 py-2 text-xl text-ink no-underline hover:bg-sheet ${act ? "shadow-[inset_6px_0_0_#C0362C]" : ""}`}>
            <span role="cell" className={`num pl-2 text-[30px] font-bold [font-stretch:120%] ${act ? "text-signal" : ""}`}>{digits(it.rank)}</span>
            <span role="cell" className="min-w-0">
              <span className={`block font-semibold ${ink}`}>{dmaName(it.dma_id, it.dma_name)}</span>
              <span className="block text-[15px] leading-tight text-quiet">{it.dma_id}</span>
            </span>
            <span role="cell" className={`text-[19px] leading-snug ${ink}`}>
              {plainHeadline(it.headline, i18n)}
              {(it.rank_frozen || it.degraded) && <span className="mt-0.5 block text-base font-semibold text-ink">{t("rankFrozen")}</span>}
            </span>
            <span role="cell" className="flex items-center gap-2.5">
              <span className="block h-3.5 w-[120px] bg-mist max-xl:w-[80px]">
                <span className="block h-3.5" style={{ width: `${Math.round(it.priority * 100)}%`, background: act ? "#C0362C" : "#8FC3DC" }} />
              </span>
              <span className="num text-lg">{num(it.priority)}</span>
            </span>
            <span role="cell" className="flex items-center gap-2.5">
              <ConfidenceLine value={it.confidence} review={it.review_required} />
              <span className="num text-lg">{num(it.confidence)}</span>
            </span>
            <span role="cell" className="flex items-center gap-2.5 text-lg max-xl:hidden">
              {(fallback || it.review_required) && <ReviewDash />}
              {crewCell(it, t)}
            </span>
          </a>
        );
      })}
      {quietTail.length > 0 && (
        <div role="row" className="border-b border-frost py-2.5 pl-[84px] text-lg text-quiet">
          {t("moreQuiet", { n: digits(quietTail.length), a: digits(quietTail[0].rank), b: digits(quietTail[quietTail.length - 1].rank) })}
        </div>
      )}
    </div>
  );
}
