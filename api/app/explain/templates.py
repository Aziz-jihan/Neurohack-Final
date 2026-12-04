"""Phase 9: plain explanations in English and Bangla, built only from evidence fields.

Every sentence carries the evidence fields it was built from (`fields`), so each one can be traced back.
A sentence whose fields are missing is left out, never filled with a guess. Times are Dhaka time (UTC+6),
labelled; Bangla text uses Bangla digits. No model or free text generation is involved.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

GENERATOR = "template-1.0.0"
DHAKA = timezone(timedelta(hours=6))
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS_BN = ["জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর",
             "নভেম্বর", "ডিসেম্বর"]
NEXT_STEP = {
    "en": {"verify_on_site": "check on site", "acoustic_survey": "acoustic survey", "dma_data_review": "data review",
           "pressure_check": "pressure check", "monitor": "keep watching"},
    "bn": {"verify_on_site": "সরেজমিনে যাচাই", "acoustic_survey": "অ্যাকোস্টিক জরিপ", "dma_data_review": "ডেটা যাচাই",
           "pressure_check": "চাপ পরীক্ষা", "monitor": "নজর রাখা"},
}
SITE = {"en": {"clinic": "a clinic", "school": "a school", "hospital": "a hospital"},
        "bn": {"clinic": "একটি ক্লিনিক", "school": "একটি স্কুল", "hospital": "একটি হাসপাতাল"}}
CONF_WORD = {"en": ("high", "medium", "low"), "bn": ("উচ্চ", "মাঝারি", "কম")}
TIME_LABEL = {"en": "Dhaka time, UTC+6", "bn": "ঢাকার সময়, UTC+6"}


class _Fmt:
    def __init__(self, lang: str):
        self.lang = lang

    def d(self, x) -> str:
        s = str(x)
        return s.translate(BN_DIGITS) if self.lang == "bn" else s

    def n(self, x, dp: int = 0) -> str:
        return self.d(f"{x:,.{dp}f}")

    def _dt(self, ts) -> datetime:
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts.replace("Z", "+00:00")) if "T" in ts else \
                datetime.fromisoformat(ts + "T00:00:00+00:00")
        return ts.astimezone(DHAKA)

    def time(self, ts) -> str:
        t = self._dt(ts)
        return self.d(f"{t.hour:02d}:{t.minute:02d}")

    def day(self, ts) -> str:
        t = self._dt(ts)
        months = MONTHS_BN if self.lang == "bn" else MONTHS_EN
        return f"{self.d(t.day)} {months[t.month - 1]}"

    def stamp(self, ts) -> str:
        t = self._dt(ts)
        return f"{self.time(ts)}, {self.day(ts)} {self.d(t.year)}"

    def dur(self, minutes) -> str:
        h, m = divmod(int(round(minutes)), 60)
        return self.d(f"{h} ঘণ্টা {m} মিনিট") if self.lang == "bn" else f"{h} h {m} min"

    def join(self, xs: list[str]) -> str:
        if len(xs) <= 1:
            return "".join(xs)
        return ", ".join(xs[:-1]) + (" ও " if self.lang == "bn" else " and ") + xs[-1]


def _ev(detail: dict, role: str) -> dict:
    return ((detail.get("roles") or {}).get(role) or {}).get("evidence") or {}


def _has(d: dict, *keys) -> bool:
    return all(d.get(k) is not None for k in keys)


def build(detail: dict, lang: str = "en") -> dict:
    """Explanation for one DMA detail payload (the `/api/dma/{id}` body)."""
    lang = "bn" if lang == "bn" else "en"
    f = _Fmt(lang)
    bn = lang == "bn"
    out: list[dict] = []

    def say(sid: str, fields: list[str], en: str, bn_text: str):
        out.append({"id": sid, "text": bn_text if bn else en, "fields": fields})

    pattern = detail.get("pattern") or ""
    te, he, re_, ie = _ev(detail, "temporal"), _ev(detail, "hydraulic"), _ev(detail, "reports"), _ev(detail, "impact")
    T, H, R, I = "roles.temporal.evidence.", "roles.hydraulic.evidence.", "roles.reports.evidence.", "roles.impact.evidence."
    loss = pattern.startswith("night_flow_uplift") or pattern.startswith("apparent_loss_widening")
    actionable = detail.get("next_step") not in (None, "monitor")

    # 1. What the pattern is.
    if loss:
        if _has(te, "night_flow_uplift_pct", "night_flow_kl_h", "baseline_night_flow_kl_h"):
            pct, cur, base = te["night_flow_uplift_pct"], te["night_flow_kl_h"], te["baseline_night_flow_kl_h"]
            say("night_flow", [T + "night_flow_uplift_pct", T + "night_flow_kl_h", T + "baseline_night_flow_kl_h"],
                f"Suspected physical loss: the lowest night flow is {pct:.0f}% above its usual level "
                f"({cur:.1f} kL/h against {base:.1f} kL/h).",
                f"সম্ভাব্য পাইপ লিকেজ: রাতের সর্বনিম্ন প্রবাহ স্বাভাবিকের চেয়ে {f.n(pct)}% বেশি "
                f"({f.n(cur, 1)} কিলোলিটার/ঘণ্টা, স্বাভাবিক {f.n(base, 1)})।")
        if te.get("drift_since"):
            say("drift", [T + "drift_since"], f"It has been rising since {f.day(te['drift_since'])}.",
                f"{f.day(te['drift_since'])} থেকে এটি বাড়ছে।")
        band = te.get("estimated_nrw_band_kl_day")
        if band and len(band) == 2:
            say("loss_band", [T + "estimated_nrw_band_kl_day"],
                f"Estimated loss: {band[0]:.0f} to {band[1]:.0f} kL a day.",
                f"আনুমানিক অপচয়: দিনে {f.n(band[0])} থেকে {f.n(band[1])} কিলোলিটার।")
        if "demand_surge" in pattern and _has(te, "consumption_change_pct", "inflow_change_pct"):
            c, i = te["consumption_change_pct"], te["inflow_change_pct"]
            say("demand_surge", [T + "consumption_change_pct", T + "inflow_change_pct"],
                f"Demand is up at the same time: billed consumption {c:+.0f}%, inflow {i:+.0f}%, as in a heat wave. "
                "Night flow is the better leak signal, because demand is low at night.",
                f"একই সময়ে চাহিদাও বেড়েছে: বিল করা ব্যবহার {f.d(f'{c:+.0f}')}%, সরবরাহ {f.d(f'{i:+.0f}')}%, যেমন গরমের সময় হয়। "
                "লিকেজ বোঝার জন্য রাতের প্রবাহ বেশি নির্ভরযোগ্য, কারণ রাতে চাহিদা কম থাকে।")
    elif pattern == "report_driven":
        if _has(re_, "raw_reports_window", "unique_clusters", "window_hours"):
            say("reports_only", [R + "raw_reports_window", R + "unique_clusters", R + "window_hours"],
                f"{re_['raw_reports_window']} citizen reports in the last {re_['window_hours']} hours, "
                f"{re_['unique_clusters']} separate complaints, but meters and pressure look normal.",
                f"গত {f.d(re_['window_hours'])} ঘণ্টায় {f.d(re_['raw_reports_window'])}টি নাগরিক অভিযোগ, "
                f"{f.d(re_['unique_clusters'])}টি আলাদা; কিন্তু মিটার ও চাপ স্বাভাবিক।")
        if _has(re_, "social_share", "burst_span_minutes") and re_["social_share"] >= 0.5:
            say("social_burst", [R + "social_share", R + "burst_span_minutes"],
                f"{re_['social_share'] * 100:.0f}% came from social media within {re_['burst_span_minutes']} minutes, "
                "which can be a repost wave.",
                f"{f.n(re_['social_share'] * 100)}% এসেছে সামাজিক মাধ্যম থেকে, {f.d(re_['burst_span_minutes'])} মিনিটের "
                "মধ্যে; এটি একই খবরের পুনঃপ্রচার হতে পারে।")
    elif pattern == "metering_artifact_suspected":
        if _has(te, "consumption_change_pct", "inflow_change_pct"):
            c, i = te["consumption_change_pct"], te["inflow_change_pct"]
            say("metering", [T + "consumption_change_pct", T + "inflow_change_pct"],
                f"Billed consumption changed {c:+.0f}% while inflow changed {i:+.0f}%: more likely a meter or "
                "billing problem than a leak.",
                f"বিল করা ব্যবহার {f.d(f'{c:+.0f}')}% বদলেছে, অথচ সরবরাহ বদলেছে {f.d(f'{i:+.0f}')}%: "
                "লিকেজের চেয়ে মিটার বা বিলের সমস্যার সম্ভাবনা বেশি।")
    elif pattern.startswith("pressure_stress"):
        if _has(he, "low_pressure_events_24h", "last_known_pressure_kpa", "last_known_pressure_at"):
            say("pressure_stress", [H + "low_pressure_events_24h", H + "last_known_pressure_kpa", H + "last_known_pressure_at"],
                f"{he['low_pressure_events_24h']} low-pressure event{'' if he['low_pressure_events_24h'] == 1 else 's'} "
                f"in 24 hours; the last reading was "
                f"{he['last_known_pressure_kpa']:.0f} kPa at {f.time(he['last_known_pressure_at'])}.",
                f"২৪ ঘণ্টায় {f.d(he['low_pressure_events_24h'])}টি কম চাপের ঘটনা; শেষ রিডিং "
                f"{f.time(he['last_known_pressure_at'])}-এ {f.n(he['last_known_pressure_kpa'])} kPa।")
    else:
        say("normal", ["pattern"], "Night flow, pressure and citizen reports show nothing unusual.",
            "রাতের প্রবাহ, চাপ ও নাগরিক অভিযোগে অস্বাভাবিক কিছু নেই।")

    # 2. Supporting signals for a suspected loss.
    if loss and he.get("active_low_pressure_events") and _has(he, "last_known_pressure_kpa", "last_known_pressure_at"):
        say("pressure", [H + "active_low_pressure_events", H + "last_known_pressure_kpa", H + "last_known_pressure_at"],
            f"Pressure is low: the last reading was {he['last_known_pressure_kpa']:.0f} kPa at "
            f"{f.time(he['last_known_pressure_at'])}.",
            f"চাপ কম: শেষ রিডিং {f.time(he['last_known_pressure_at'])}-এ {f.n(he['last_known_pressure_kpa'])} kPa।")
    if loss and re_.get("raw_reports_window") and re_.get("unique_clusters") is not None:
        say("reports", [R + "raw_reports_window", R + "unique_clusters"],
            f"{re_['raw_reports_window']} citizen reports nearby, {re_['unique_clusters']} separate complaints.",
            f"কাছাকাছি {f.d(re_['raw_reports_window'])}টি নাগরিক অভিযোগ, {f.d(re_['unique_clusters'])}টি আলাদা।")

    # 3. Stale or offline sensors: say so, with the original time.
    for feed in he.get("sensor_feed") or []:
        if feed.get("status") in ("stale", "offline") and _has(feed, "sensor_id", "last_live_at"):
            mins = feed.get("minutes_since_live")
            dur_en = f" ({f.dur(mins)})" if mins is not None else ""
            dur_bn = f" ({f.dur(mins)})" if mins is not None else ""
            say("sensor_silent", [H + "sensor_feed"],
                f"Sensor {feed['sensor_id']} has been silent since {f.time(feed['last_live_at'])}{dur_en}; "
                "its last value is shown with its own time.",
                f"সেন্সর {feed['sensor_id']} {f.time(feed['last_live_at'])} থেকে নীরব{dur_bn}; "
                "এর শেষ মান নিজের সময়সহ দেখানো হচ্ছে।")

    # 4. Who is affected, and the deadline (only when there is something to act on).
    if actionable:
        sites = [s for s in ie.get("critical_sites") or [] if s.get("type") in SITE["en"] and s.get("distance_m") is not None]
        if ie.get("population_est"):
            pop = ie["population_est"]
            en = f"About {pop:,} people live in the area"
            bn_t = f"এলাকায় প্রায় {f.n(pop)} মানুষের বাস"
            if sites:
                en += ", with " + f.join([f"{SITE['en'][s['type']]} {s['distance_m']} m away" for s in sites])
                bn_t += "; " + f.join([f"{SITE['bn'][s['type']]} {f.d(s['distance_m'])} মিটার দূরে" for s in sites])
            say("impact", [I + "population_est"] + ([I + "critical_sites"] if sites else []), en + ".", bn_t + "।")
        wo = (ie.get("open_work_orders") or [None])[0]
        if wo and _has(wo, "wo_id", "sla_hours_remaining"):
            say("work_order", [I + "open_work_orders"],
                f"Work order {wo['wo_id']} is open and due in {wo['sla_hours_remaining']:.0f} hours.",
                f"কাজের আদেশ {wo['wo_id']} খোলা, সময়সীমা আর {f.n(wo['sla_hours_remaining'])} ঘণ্টা।")

    # 5. How sure the system is, and what a person should do.
    conf = detail.get("confidence")
    if conf is not None:
        word = CONF_WORD[lang][0 if conf >= 0.8 else 1 if conf >= 0.5 else 2]
        why_en = why_bn = ""
        parts = detail.get("confidence_parts") or {}
        if detail.get("degraded") or (parts.get("freshness_factor") or 1) < 1:
            why_en, why_bn = ", because some data is delayed", ", কারণ কিছু ডেটা দেরিতে এসেছে"
        elif (parts.get("agreement") or 1) < 0.8:
            why_en, why_bn = ", because the signals disagree", ", কারণ সংকেতগুলো একমত নয়"
        say("confidence", ["confidence", "confidence_parts"],
            f"Confidence is {word} ({conf:.2f}){why_en}.", f"আস্থা {word} ({f.n(conf, 2)}){why_bn}।")
    frozen = detail.get("frozen_from") or {}
    if detail.get("rank_frozen") and frozen.get("data_as_of"):
        say("rank_frozen", ["rank_frozen", "frozen_from.data_as_of"],
            f"Its rank is held where it was at {f.time(frozen['data_as_of'])} until the data recovers.",
            f"ডেটা ঠিক না হওয়া পর্যন্ত এর ক্রম {f.time(frozen['data_as_of'])}-এর অবস্থানে রাখা হয়েছে।")
    if detail.get("ranker_mode") == "fallback":
        say("ranker_fallback", ["ranker_mode"],
            "The ranking service is not answering, so this rank comes from the backup formula.",
            "র‍্যাঙ্কিং সার্ভিস সাড়া দিচ্ছে না, তাই এই ক্রম বিকল্প সূত্র থেকে।")
    step = detail.get("next_step")
    if step in NEXT_STEP[lang]:
        if step == "monitor":
            say("next_step", ["next_step"], "No field action is suggested; keep watching.",
                "মাঠে কোনো কাজের পরামর্শ নেই; নজর রাখুন।")
        elif detail.get("review_required"):
            say("next_step", ["next_step", "review_required"],
                f"A person should review this first; the suggested next step is {NEXT_STEP['en'][step]}.",
                f"আগে একজন মানুষ যাচাই করবেন; পরামর্শিত পরের ধাপ {NEXT_STEP['bn'][step]}।")
        else:
            say("next_step", ["next_step"], f"Suggested next step: {NEXT_STEP['en'][step]}. A person decides.",
                f"পরামর্শিত পরের ধাপ: {NEXT_STEP['bn'][step]}। সিদ্ধান্ত নেবেন একজন মানুষ।")

    # 6. When the data is from, labelled.
    if detail.get("data_as_of"):
        say("data_time", ["data_as_of"],
            f"Data as of {f.stamp(detail['data_as_of'])} ({TIME_LABEL['en']}).",
            f"ডেটার সময় {f.stamp(detail['data_as_of'])} ({TIME_LABEL['bn']})।")

    fields = list(dict.fromkeys(fl for s in out for fl in s["fields"]))
    return {"lang": lang, "requested_lang": lang, "dma_id": detail.get("dma_id"), "text": " ".join(s["text"] for s in out),
            "sentences": out, "fields_used": fields, "generator": GENERATOR, "time_label": TIME_LABEL[lang],
            "data_as_of": detail.get("data_as_of"), "note": None}
