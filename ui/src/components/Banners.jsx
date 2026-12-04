import { useI18n } from "../lib/i18n.jsx";

export default function Banners({ queue }) {
  const { t, digits, list, dmaName } = useI18n();
  const banners = [...(queue?.read_only ? [{ code: "read_only" }] : []), ...(queue?.banners || [])];
  if (!banners.length) return null;
  const names = Object.fromEntries((queue.items || []).map((i) => [i.dma_id, i.dma_name]));
  return banners.map((b) => {
    if (b.code === "read_only") {
      return (
        <div key={b.code} role="alert" className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b-4 border-signal bg-sheet px-6 py-3.5 text-xl leading-snug lg:px-10">
          <span className="font-bold whitespace-nowrap text-signal">{t("b_read_only_t")}</span>
          <span className="flex-1 min-w-[30ch]">{t("b_read_only")}</span>
          <span className="whitespace-nowrap text-quiet">{t("b_retry_auto")}</span>
        </div>
      );
    }
    if (b.code === "stale_data") {
      const areas = list((b.dmas || []).map((d) => dmaName(d, names[d])));
      return (
        <div key={b.code} role="status" className="hatch-warm flex flex-wrap items-center gap-x-5 gap-y-1 border-b-2 border-ochre px-6 py-3.5 text-xl leading-snug lg:px-10">
          <span className="font-bold whitespace-nowrap">{t("b_stale_data_t", { n: digits(b.dmas?.length || 0) })}</span>
          <span className="flex-1 min-w-[30ch]">{t("b_stale_data", { areas })}</span>
        </div>
      );
    }
    if (b.code === "ranker_fallback") {
      return (
        <div key={b.code} role="status" className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b-2 border-dashed border-ochre bg-[#FBF1DE] px-6 py-3.5 text-xl leading-snug lg:px-10">
          <span className="font-bold whitespace-nowrap">{t("b_ranker_fallback_t")}</span>
          <span className="flex-1 min-w-[30ch]">{t("b_ranker_fallback")}</span>
          <span className="num whitespace-nowrap text-quiet">{t("b_retry")}</span>
        </div>
      );
    }
    return (
      <div key={b.code} role="status" className="flex flex-wrap items-center gap-x-5 border-b-2 border-dashed border-ochre bg-ochre-wash px-6 py-3.5 text-xl leading-snug lg:px-10">
        <span className="font-bold">{t(`b_${b.code}_t`)}</span>
        <span className="flex-1">{t(`b_${b.code}`)}</span>
      </div>
    );
  });
}

export function ErrorPanel({ error, onRetry }) {
  const { t } = useI18n();
  const msg = error?.code === "no_data" ? t("noData") : error?.message || t("unknownError");
  return (
    <div role="alert" className="m-10 max-w-2xl border-2 border-signal bg-sheet p-6">
      <h2 className="m-0 text-2xl font-bold">{t("errorTitle")}</h2>
      <p className="mt-2 text-lg">{msg}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mt-3 min-h-12 rounded border-2 border-ink px-5 text-lg font-semibold">
          {t("retry")}
        </button>
      )}
    </div>
  );
}
