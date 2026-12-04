// Plain sentences for "what each signal saw", built only from evidence fields. Missing fields are left out.
export function roleSentence(role, ev = {}, i18n) {
  const { lang, digits, hm, day, dur } = i18n;
  const bn = lang === "bn";
  const n1 = (x) => digits(Number(x).toFixed(1));
  const parts = [];
  if (role === "temporal") {
    if (ev.night_flow_kl_h != null && ev.baseline_night_flow_kl_h != null)
      parts.push(bn ? `রাতের প্রবাহ ${n1(ev.night_flow_kl_h)} কিলোলিটার/ঘণ্টা, স্বাভাবিক ${n1(ev.baseline_night_flow_kl_h)}।`
        : `${n1(ev.night_flow_kl_h)} kL/h against a usual ${n1(ev.baseline_night_flow_kl_h)}.`);
    if (ev.drift_since) parts.push(bn ? `${day(ev.drift_since + "T00:00:00Z")} থেকে বাড়ছে।` : `Rising since ${day(ev.drift_since + "T00:00:00Z")}.`);
  } else if (role === "hydraulic") {
    const feed = (ev.sensor_feed || [])[0];
    if (feed && feed.status !== "live")
      parts.push(bn ? `সেন্সর ${feed.sensor_id} ${hm(feed.last_live_at)} থেকে নীরব (${dur(feed.minutes_since_live)})।`
        : `Sensor ${feed.sensor_id} silent since ${hm(feed.last_live_at)} (${dur(feed.minutes_since_live)}).`);
    if (ev.last_known_pressure_kpa != null && ev.active_low_pressure_events)
      parts.push(bn ? `${hm(ev.last_known_pressure_at)} থেকে কম চাপ, ${digits(ev.last_known_pressure_kpa.toFixed(0))} kPa।`
        : `Low pressure, ${ev.last_known_pressure_kpa.toFixed(0)} kPa since ${hm(ev.last_known_pressure_at)}.`);
    const wo = (ev.open_work_orders || [])[0];
    if (wo) parts.push(bn ? `লিকেজের কাজের আদেশ ${wo.wo_id} এখনো খোলা।` : `Work order ${wo.wo_id} still open.`);
    if (!parts.length) parts.push(bn ? "চাপ স্বাভাবিক।" : "Pressure looks normal.");
  } else if (role === "reports") {
    if (ev.raw_reports_window) {
      const langs = Object.keys(ev.languages || {});
      parts.push(bn
        ? `${digits(ev.raw_reports_window)}টি অভিযোগ, ${digits(ev.unique_clusters)}টি আলাদা${langs.length > 1 ? ", বাংলা ও ইংরেজিতে" : ""}।`
        : `${ev.raw_reports_window} reports${ev.burst_span_minutes ? ` in ${ev.burst_span_minutes} minutes` : ""}, ${ev.unique_clusters} separate complaints${langs.length > 1 ? ", Bangla and English" : ""}.`);
    } else parts.push(bn ? "কোনো অভিযোগ নেই।" : "No reports.");
  } else if (role === "impact") {
    if (ev.population_est) parts.push(bn ? `${digits(ev.population_est.toLocaleString("en-US"))} মানুষ।` : `${ev.population_est.toLocaleString("en-US")} people.`);
    const sites = ev.critical_sites || [];
    if (sites.length) parts.push(sites.map((s) => (bn ? `${s.type === "clinic" ? "ক্লিনিক" : s.type === "school" ? "স্কুল" : "হাসপাতাল"} ${digits(s.distance_m)} মি` : `${s.type} ${s.distance_m} m`)).join(bn ? ", " : " and ").replace(/^./, (c) => c.toUpperCase()) + (bn ? " দূরে।" : " away."));
    const wo = (ev.open_work_orders || [])[0];
    if (wo?.sla_hours_remaining != null) parts.push(bn ? `কাজের সময়সীমা ${digits(wo.sla_hours_remaining.toFixed(0))} ঘণ্টা।` : `Work order due in ${wo.sla_hours_remaining.toFixed(0)} h.`);
  }
  return parts.join(" ");
}
