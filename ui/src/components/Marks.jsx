// The drafting marks that carry meaning everywhere: solid = confident, dashed ochre = needs review,
// hatched = data delayed / rank frozen, hollow = nothing unusual, red box = act on this now.
export function ConfidenceLine({ value, review, width = 44, light = false }) {
  const stroke = review ? (light ? "#F3C77A" : "#B7791F") : light ? "#F3F7F9" : "#0E3A5B";
  const w = value >= 0.8 ? 6 : value >= 0.5 ? 4 : 3;
  return (
    <svg width={width} height="8" aria-hidden="true" className="shrink-0">
      <line x1="0" y1="4" x2={width} y2="4" stroke={stroke} strokeWidth={review ? Math.min(w, 4) : w}
        strokeDasharray={review ? "7 5" : undefined} />
    </svg>
  );
}

export function ReviewDash({ width = 28, light = false }) {
  return (
    <svg width={width} height="6" aria-hidden="true" className="shrink-0">
      <line x1="0" y1="3" x2={width} y2="3" stroke={light ? "#F3C77A" : "#B7791F"} strokeWidth="4" strokeDasharray="6 4" />
    </svg>
  );
}

export function SolidLine({ width = 24, light = false }) {
  return (
    <svg width={width} height="6" aria-hidden="true" className="shrink-0">
      <line x1="0" y1="3" x2={width} y2="3" stroke={light ? "#F3F7F9" : "#0E3A5B"} strokeWidth="4" />
    </svg>
  );
}

export function HatchSwatch({ className = "w-6 h-3" }) {
  return <span aria-hidden="true" className={`hatch block shrink-0 border-2 border-current ${className}`} />;
}

export function HollowDot({ light = false }) {
  return (
    <svg width="40" height="14" aria-hidden="true" className="shrink-0">
      <circle cx="20" cy="7" r="6" fill="none" stroke={light ? "#F3F7F9" : "#0E3A5B"} strokeWidth="1.5" />
    </svg>
  );
}

export function RedBox({ light = false }) {
  return (
    <svg width="40" height="14" aria-hidden="true" className="shrink-0">
      <rect x="2" y="2" width="36" height="10" fill="none" stroke={light ? "#F0705F" : "#C0362C"} strokeWidth="3" />
    </svg>
  );
}

export function Logo({ size = 40 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <circle cx="20" cy="20" r="17" fill="none" stroke="#0E3A5B" strokeWidth="2.5" />
      <path d="M3 20h34M20 3v34" stroke="#0E3A5B" strokeWidth="1" />
      <path d="M12 24c3-4 5-4 8 0s5 4 8 0" fill="none" stroke="#1F6E99" strokeWidth="2.5" strokeLinecap="round" />
    </svg>
  );
}

// Map marks for places (Phase 15 follow-up). The same SVG is drawn on the map (as a Leaflet divIcon) and in the
// key, so the key always matches. Cross = clinic or hospital, triangle = school; ring with a number = citizen
// reports at one place, the number being separate complaints (not raw reports).
export const SITE_SVG = {
  clinic: '<svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><rect x="1" y="1" width="16" height="16" fill="#F3F7F9" stroke="#0E3A5B" stroke-width="1.5"/><path d="M9 4v10M4 9h10" stroke="#0E3A5B" stroke-width="3"/></svg>',
  school: '<svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><path d="M9 1.5 17 16.5H1Z" fill="#F3F7F9" stroke="#0E3A5B" stroke-width="1.5"/></svg>',
};
SITE_SVG.hospital = SITE_SVG.clinic;

export function reportSvg(n, size = 30) {
  const r = size / 2 - 2;
  return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" aria-hidden="true"><circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="#0E3A5B" stroke="#B9D7E7" stroke-width="3" stroke-dasharray="4 3"/><text x="50%" y="50%" dy=".35em" text-anchor="middle" font-size="${size * 0.45}" font-weight="700" fill="#F3F7F9" font-family="inherit">${n}</text></svg>`;
}

export function SvgMark({ svg }) {
  return <span className="inline-block align-middle leading-none" dangerouslySetInnerHTML={{ __html: svg }} />;
}
