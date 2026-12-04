import { useRef } from "react";
import { api, usePoll } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import LeadCard from "../components/LeadCard.jsx";
import QueueTable from "../components/QueueTable.jsx";
import MapSheet from "../components/MapSheet.jsx";
import { CrewsTable, KeyTable } from "../components/SideTables.jsx";

// Report clusters change with every replay, so reload with each new queue snapshot; keep the last copy while
// loading so the map does not blank out.
export function useMapData(snapshot) {
  const last = useRef(null);
  const { data } = usePoll(api.map, 0, [snapshot]);
  if (data) last.current = data;
  return last.current;
}

export default function QueueView({ queue }) {
  const { t, digits } = useI18n();
  const mapData = useMapData(`${queue.snapshot_id}-${queue.computed_at}`);
  const items = queue.items || [];
  const [lead, ...rest] = items;
  const pop = Object.fromEntries((mapData?.dmas || []).map((d) => [d.dma_id, d.population_est]));
  const surveyed = (mapData?.dmas || []).filter((d) => d.geometry).length;
  return (
    <main className="flex flex-1 flex-wrap">
      <section className="flex min-w-0 flex-[999_1_900px] flex-col gap-5 px-6 pt-7 pb-8 lg:px-10">
        <div className="flex flex-wrap items-baseline justify-between gap-6">
          <h1 className="m-0 text-[56px] leading-none font-extrabold tracking-tight [font-stretch:125%] max-md:text-[40px]">{t("checkFirst")}</h1>
          <p className="m-0 max-w-[46ch] text-[19px] leading-snug text-quiet">{t("checkFirstSub")}</p>
        </div>
        {lead && <LeadCard item={lead} queue={queue} population={pop[lead.dma_id]} />}
        <QueueTable items={rest} queue={queue} collapseQuietAfter={queue.banners?.length ? 2 : 3} />
      </section>
      <aside aria-label={t("where")} className="flex min-w-0 flex-[1_1_560px] flex-col gap-4 bg-ink px-9 py-6 text-paper">
        <div className="flex items-baseline justify-between gap-4">
          <h2 className="m-0 text-[30px] font-bold [font-stretch:115%]">{t("where")}</h2>
          <span className="text-base text-foam">{t("areasSurveyed", { n: digits(items.length), m: digits(surveyed) })}</span>
        </div>
        <MapSheet mapData={mapData} items={items} height={340} />
        <KeyTable items={items} mapData={mapData} />
        <div className="border-t border-deep pt-4"><CrewsTable crews={queue.crews || []} items={items} /></div>
      </aside>
    </main>
  );
}
