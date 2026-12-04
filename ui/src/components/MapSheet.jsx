import L from "leaflet";
import { CircleMarker, GeoJSON, MapContainer, Marker, TileLayer, Tooltip } from "react-leaflet";
import { useI18n } from "../lib/i18n.jsx";
import { isActionable } from "../lib/queue.js";
import { SITE_SVG, reportSvg } from "./Marks.jsx";

const icon = (html, size) => L.divIcon({ html, className: "map-mark", iconSize: [size, size], iconAnchor: [size / 2, size / 2] });

const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

// OpenStreetMap street tiles (no key needed; keep the attribution), inverted and tinted to a blueprint sheet. Tiles need internet; offline, the grid background still shows and
// every mark below is drawn from the data pack's own coordinates, so the sheet still works.
export default function MapSheet({ mapData, items, height = 560 }) {
  const { t, digits, hm, dmaName } = useI18n();
  const dmas = mapData?.dmas || [];
  if (!dmas.length) return <div className="cyan-map" style={{ height }} aria-hidden="true" />;
  const byId = Object.fromEntries(items.map((i) => [i.dma_id, i]));
  const bounds = dmas.map((d) => [d.centroid_lat, d.centroid_lon]);
  const go = (id) => () => { window.location.hash = `#/dma/${id}`; };
  const leadIds = items.filter(isActionable).map((i) => i.dma_id);
  return (
    <div className="cyan-map relative outline-[1.5px] outline-shallow" style={{ height }}
      role="img" aria-label={items.filter(isActionable).map((i) => `${i.rank} ${dmaName(i.dma_id, i.dma_name)}`).join(", ")}>
      <MapContainer bounds={bounds} boundsOptions={{ padding: [40, 40] }} scrollWheelZoom={false} zoomControl
        attributionControl style={{ height: "100%", width: "100%", background: "transparent" }}>
        <TileLayer url={TILES} attribution={ATTRIBUTION} maxZoom={19} />
        {dmas.filter((d) => d.geometry).map((d) => {
          const it = byId[d.dma_id];
          const act = isActionable(it);
          return (
            <GeoJSON key={`g-${d.dma_id}-${it?.degraded}`} data={d.geometry} eventHandlers={{ click: go(d.dma_id) }}
              style={{ color: "#F3F7F9", weight: 2.5, fillColor: act ? "#F3F7F9" : "#8FC3DC", fillOpacity: it?.degraded ? 0.15 : 0.6,
                dashArray: it?.degraded ? "4 4" : undefined }} />
          );
        })}
        {dmas.map((d) => {
          const it = byId[d.dma_id];
          const act = isActionable(it);
          const lead = leadIds.indexOf(d.dma_id) === 0;
          const review = it?.review_required;
          return (
            <CircleMarker key={`c-${d.dma_id}-${act}-${review}-${it?.rank}`} center={[d.centroid_lat, d.centroid_lon]}
              radius={act ? (lead ? 24 : 20) : 7} eventHandlers={{ click: go(d.dma_id) }}
              pathOptions={act
                ? { color: "#F0705F", weight: lead ? 4 : 3, fill: false, dashArray: review ? "10 6" : undefined }
                : { color: "#F3F7F9", weight: 2, fillColor: "#0E3A5B", fillOpacity: 1 }}>
              <Tooltip permanent direction="right" offset={[act ? 22 : 8, 0]} className={`area-label ${lead ? "lead" : ""}`}>
                {act && it ? `${digits(it.rank)} ` : ""}{dmaName(d.dma_id, d.name)}
              </Tooltip>
            </CircleMarker>
          );
        })}
        {(mapData.critical_sites || []).map((s) => (
          <Marker key={s.site_id} position={[s.lat, s.lon]} icon={icon(SITE_SVG[s.type] || SITE_SVG.clinic, 18)}
            keyboard={false} zIndexOffset={-100}>
            <Tooltip direction="top" offset={[0, -10]}>{s.name}, {t(s.type)}</Tooltip>
          </Marker>
        ))}
        {(mapData.report_clusters || []).map((c) => (
          <Marker key={`r-${c.dma_id}-${c.place}`} position={[c.lat, c.lon]} keyboard={false} zIndexOffset={200}
            icon={icon(reportSvg(digits(c.distinct_complaints), c.distinct_complaints >= 5 ? 34 : 28), c.distinct_complaints >= 5 ? 34 : 28)}
            eventHandlers={{ click: go(c.dma_id) }}>
            <Tooltip direction="top" offset={[0, -16]}>
              {t("reportsAt", { place: c.place || dmaName(c.dma_id), raw: digits(c.raw), n: digits(c.distinct_complaints),
                from: hm(c.first_at), to: hm(c.last_at) })}
            </Tooltip>
          </Marker>
        ))}
      </MapContainer>
      <span className="pointer-events-none absolute top-3 right-4 z-[500] text-base font-semibold text-paper">↑ {t("north")}</span>
    </div>
  );
}
