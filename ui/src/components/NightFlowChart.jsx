import { useI18n } from "../lib/i18n.jsx";

// Lowest flow each night against the usual range. Real meter readings are solid; rebuilt (generated) history
// is dashed so it never passes for measured data. Delayed / stale points are hollow.
export default function NightFlowChart({ series, driftSince }) {
  const { t, num, day } = useI18n();
  const nf = series?.night_flow || [];
  const b = series?.baseline;
  if (nf.length < 2) return null;
  const W = 1040, H = 250, L = 56, R = 24, T = 22, B = 38;
  const vals = nf.map((p) => p.value).filter((v) => v != null);
  const lo = Math.floor(Math.min(...vals, b?.low ?? Infinity) - 0.5);
  const hi = Math.ceil(Math.max(...vals, b?.high ?? -Infinity) + 0.5);
  const X = (i) => L + ((W - L - R) * i) / (nf.length - 1);
  const Y = (v) => T + ((H - T - B) * (hi - v)) / (hi - lo);
  const step = Math.max(1, Math.round((hi - lo) / 6));
  const ticks = [];
  for (let v = lo; v <= hi; v += step) ticks.push(v);
  const gen = nf.map((p, i) => ({ ...p, i })).filter((p) => p.origin === "generated" && p.value != null);
  const real = nf.map((p, i) => ({ ...p, i })).filter((p) => p.origin !== "generated" && p.value != null);
  const pts = (a) => a.map((p) => `${X(p.i).toFixed(1)},${Y(p.value).toFixed(1)}`).join(" ");
  const joined = gen.length && real.length ? [gen[gen.length - 1], ...real] : real;
  const last = real[real.length - 1] || gen[gen.length - 1];
  const kd = driftSince ? nf.findIndex((p) => p.t.slice(0, 10) === driftSince) : -1;
  const pct = b?.median ? Math.round(((last.value - b.median) / b.median) * 100) : null;
  const labelDays = nf.map((p, i) => ({ p, i })).filter(({ p, i }) => i === 0 || ["01", "15"].includes(p.t.slice(8, 10)));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" className="h-auto w-full"
      aria-label={`${t("nightFlowTitle")}: ${num(last.value, 1)} ${t("perHour")}${pct != null ? `, ${pct > 0 ? "+" : ""}${pct}%` : ""}`}>
      {ticks.map((v) => (
        <g key={v}>
          <line x1={L} y1={Y(v)} x2={W - R} y2={Y(v)} stroke="#DCE9F0" />
          <text x={L - 10} y={Y(v) + 5} textAnchor="end" fontSize="15" fill="#2C5878">{num(v, 0)}</text>
        </g>
      ))}
      {b && (
        <g>
          <rect x={L} y={Y(b.high)} width={W - L - R} height={Math.max(2, Y(b.low) - Y(b.high))} fill="#8FC3DC" fillOpacity="0.35" />
          <line x1={L} y1={Y(b.median)} x2={W - R} y2={Y(b.median)} stroke="#1F6E99" strokeWidth="1.5" strokeDasharray="6 4" />
          <text x={L + 8} y={Y(b.high) - 8} fontSize="15" fill="#1F6E99">{t("usualRange", { lo: num(b.low, 1), hi: num(b.high, 1) })}</text>
        </g>
      )}
      {gen.length > 1 && <polyline points={pts(gen)} fill="none" stroke="#5E9DBF" strokeWidth="2" strokeDasharray="4 4" />}
      {joined.length > 1 && <polyline points={pts(joined)} fill="none" stroke="#0E3A5B" strokeWidth="4" />}
      {real.map((p) => {
        const stale = (p.flags || []).some((f) => f !== "ok");
        return <circle key={p.t} cx={X(p.i)} cy={Y(p.value)} r="5.5" fill={stale ? "#F3F7F9" : "#0E3A5B"} stroke="#0E3A5B" strokeWidth="2" />;
      })}
      {kd > 0 && (
        <g>
          <line x1={X(kd)} y1={T} x2={X(kd)} y2={H - B} stroke="#C0362C" strokeWidth="2" />
          <text x={X(kd) - 8} y={H - B - 10} textAnchor="end" fontSize="15" fontWeight="600" fill="#C0362C">{t("driftStarts", { d: day(`${driftSince}T00:00:00Z`) })}</text>
        </g>
      )}
      <text x={X(last.i) - 14} y={Math.max(T + 16, Y(last.value) + 6)} textAnchor="end" fontSize="20" fontWeight="700" fill="#0E3A5B">
        {num(last.value, 1)}{pct != null && Math.abs(pct) >= 3 ? `, ${pct > 0 ? "+" : ""}${num(pct, 0)}%` : ""}
      </text>
      {labelDays.map(({ p, i }) => (
        <text key={p.t} x={X(i)} y={H - 10} textAnchor="middle" fontSize="15" fill="#2C5878">{day(p.t)}</text>
      ))}
    </svg>
  );
}
