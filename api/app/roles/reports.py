"""R3 Citizen reports role.

Question it answers: "How many DISTINCT complaints point at this DMA right now, and how
much should we trust them?"

Per report:
  * language detected (the supplied label is often wrong)
  * DMA resolved: dma_id_hint -> point in DMA polygon -> gazetteer alias in landmark/text
    (longest exact match) -> gazetteer fuzzy (whole-name ratio >= threshold) -> nearest
    centroid within 1 km -> unresolved. Ambiguous matches (e.g. "Mirpur" alone, which fits
    Mirpur-10 and Mirpur-12) stay UNRESOLVED and are flagged for review, never guessed.
  * duplicate cluster: duplicate_of links + TF-IDF char-n-gram cosine >= threshold within the
    same DMA and time window (union-find)
  * complaint category (TF-IDF + logistic regression, see roles/text.py)
Per DMA signal is based on UNIQUE clusters, not raw counts; a viral burst (many reports,
mostly social media, mostly duplicates, short time span) is down-weighted and capped in
confidence: a flood of reposts is a reason to verify, not to dispatch.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import timedelta

from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.analysis.snapshot import Snapshot
from app.config import settings
from app.roles.base import RoleOutput, clip01
from app.roles.text import CategoryModel, detect_language, normalize, to_ascii_digits

ROLE = "reports"
VERSION = "reports-1.0.0"
STRONG_METHODS = {"dma_id_hint", "polygon", "gazetteer_exact"}
NEAREST_CENTROID_M = 1000


# ---------- geometry (no external GIS dependency) ----------

def haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _in_ring(lon, lat, ring) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def point_in_geometry(lat, lon, geom: dict | None) -> bool:
    if not geom:
        return False
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    return any(_in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, h) for h in poly[1:]) for poly in polys)


# ---------- DMA resolution ----------

def _norm_place(s: str) -> str:
    return " ".join(to_ascii_digits(s.lower()).replace("-", " ").split())


def resolve_dma(rep: dict, snapshot: Snapshot) -> tuple[str | None, str, str | None]:
    """Return (dma_id, method, note)."""
    if rep.get("dma_id_hint") and rep["dma_id_hint"] in snapshot.dmas:
        return rep["dma_id_hint"], "dma_id_hint", None
    lat, lon = rep.get("lat"), rep.get("lon")
    if lat is not None and lon is not None:
        for d, m in snapshot.dmas.items():
            if point_in_geometry(lat, lon, m.get("geometry")):
                return d, "polygon", None
    # gazetteer: exact alias inside landmark or text (longest alias wins; ties across DMAs = ambiguous)
    hay = " " + _norm_place((rep.get("landmark") or "") + " | " + (rep.get("text") or "")) + " "
    best: dict[str, int] = {}
    for lm in snapshot.landmarks:
        for alias in lm["aliases"]:
            a = _norm_place(alias)
            if a and (f" {a} " in hay or (not a.isascii() and a in hay)):
                best[lm["dma_id"]] = max(best.get(lm["dma_id"], 0), len(a))
    if best:
        top = max(best.values())
        winners = [d for d, n in best.items() if n == top]
        if len(winners) == 1:
            return winners[0], "gazetteer_exact", None
        return None, "ambiguous", f"place text matches several DMAs: {sorted(winners)}"
    # fuzzy: compare the landmark field against whole alias names (not partial: 'Mirpur' must not match 'Mirpur 10')
    if rep.get("landmark"):
        lmk = _norm_place(rep["landmark"])
        scores: dict[str, float] = {}
        for lm in snapshot.landmarks:
            for alias in lm["aliases"]:
                s = fuzz.ratio(lmk, _norm_place(alias))
                scores[lm["dma_id"]] = max(scores.get(lm["dma_id"], 0), s)
        good = {d: s for d, s in scores.items() if s >= settings.gazetteer_fuzzy_threshold}
        if len(good) == 1:
            return next(iter(good)), "gazetteer_fuzzy", None
        if len(good) > 1:
            return None, "ambiguous", f"landmark fuzzy-matches several DMAs: {sorted(good)}"
        # A partial place name shared by several DMAs (e.g. "Mirpur") is ambiguous: flag, never guess.
        partial = {lm["dma_id"] for lm in snapshot.landmarks for alias in lm["aliases"]
                   if len(lmk) >= 4 and _norm_place(alias).startswith(lmk)}
        if len(partial) > 1:
            return None, "ambiguous", f"'{rep['landmark']}' could be any of {sorted(partial)}"
    if lat is not None and lon is not None:
        dists = sorted((haversine_m(lat, lon, m["centroid_lat"], m["centroid_lon"]), d) for d, m in snapshot.dmas.items())
        if dists and dists[0][0] <= NEAREST_CENTROID_M:
            return dists[0][1], "nearest_centroid", f"{round(dists[0][0])} m from centroid"
    return None, "unresolved", "no hint, location or landmark match"


# ---------- clustering ----------

class _UF:
    def __init__(self, items):
        self.p = {i: i for i in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # keep the earliest report as the cluster root
            self.p[max(ra, rb)] = min(ra, rb)


def annotate(snapshot: Snapshot) -> list[dict]:
    """Per-report enrichment for ALL reports in the snapshot (written back to the DB)."""
    reps = sorted(snapshot.reports, key=lambda r: (r["ts"], r["report_id"]))
    if not reps:
        return []
    out = []
    for r in reps:
        dma, method, note = resolve_dma(r, snapshot)
        out.append({"report_id": r["report_id"], "ts": r["ts"], "text": r["text"], "channel": r["channel"],
                    "lang_label": r.get("lang_label") or r.get("language"), "lang_detected": detect_language(r["text"]),
                    "landmark": r.get("landmark"), "lat": r.get("lat"), "lon": r.get("lon"),
                    "dma_resolved": dma, "resolution_method": method, "resolution_note": note,
                    "duplicate_of": r.get("duplicate_of")})
    order = {a["report_id"]: i for i, a in enumerate(out)}
    uf = _UF(range(len(out)))
    for i, a in enumerate(out):
        if a["duplicate_of"] in order:
            uf.union(i, order[a["duplicate_of"]])
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), preprocessor=normalize).fit([a["text"] for a in out])
    sims = cosine_similarity(vec.transform([a["text"] for a in out]))
    window = timedelta(hours=settings.dedup_time_window_hours)
    for i in range(len(out)):
        for j in range(i + 1, len(out)):
            a, b = out[i], out[j]
            if (a["dma_resolved"] and a["dma_resolved"] == b["dma_resolved"]
                    and abs(b["ts"] - a["ts"]) <= window and sims[i, j] >= settings.dedup_cosine_threshold):
                uf.union(i, j)
    model = CategoryModel([a["text"] for a in out])
    cats = model.predict([a["text"] for a in out])
    for i, a in enumerate(out):
        a["cluster_id"] = "CL-" + out[uf.find(i)]["report_id"]
        a["category"], a["category_p"] = cats[i]
    return out


def assess(dma_id: str, recent: list[dict], older_count: int) -> RoleOutput:
    if not recent:
        return RoleOutput(ROLE, dma_id, 0, 0.6, 1.0, [], {"raw_reports_window": 0, "unique_clusters": 0,
                                                          "older_reports_72h": older_count}, VERSION)
    raw = len(recent)
    clusters = Counter(a["cluster_id"] for a in recent)
    unique = len(clusters)
    channels = Counter(a["channel"] for a in recent)
    social_share = channels.get("social", 0) / raw
    span_min = (max(a["ts"] for a in recent) - min(a["ts"] for a in recent)).total_seconds() / 60
    locations = {(round(a["lat"], 3), round(a["lon"], 3)) if a["lat"] is not None else (a["landmark"] or "?")
                 for a in recent}
    dup_ratio = 1 - unique / raw
    viral = raw >= settings.viral_min_reports and (dup_ratio >= 0.4 or social_share >= 0.7) and span_min <= 120
    strong = sum(a["resolution_method"] in STRONG_METHODS for a in recent) / raw
    non_social = 1 - social_share

    s = clip01(unique / 4)
    if len(set(channels) - {"social"}) >= 2:
        s = clip01(s + 0.1)
    if viral:
        s *= 0.6
    confidence = 0.3 + 0.3 * strong + 0.2 * non_social + 0.2 * clip01((len(locations) - 1) / 2)
    if viral:
        confidence = min(confidence, 0.45)
    tags = []
    if unique >= 2:
        tags.append("report_cluster")
    if viral:
        tags.append("viral_flood")
    if social_share >= 0.7:
        tags.append("mostly_unverified_social")
    cats = Counter(a["category"] for a in recent)
    evidence = {
        "raw_reports_window": raw, "window_hours": settings.report_window_hours,
        "unique_clusters": unique, "duplicate_ratio": round(dup_ratio, 2),
        "clusters": [{"cluster_id": c, "reports": n,
                      "sample": next(a["text"] for a in recent if a["cluster_id"] == c),
                      "category": next(a["category"] for a in recent if a["cluster_id"] == c)}
                     for c, n in clusters.most_common()],
        "channels": dict(channels), "social_share": round(social_share, 2),
        "unique_locations": len(locations), "burst_span_minutes": round(span_min),
        "categories": dict(cats), "languages": dict(Counter(a["lang_detected"] for a in recent)),
        "language_label_mismatches": sum(1 for a in recent if _lang_mismatch(a)),
        "resolution_methods": dict(Counter(a["resolution_method"] for a in recent)),
        "older_reports_72h": older_count,
    }
    return RoleOutput(ROLE, dma_id, s, confidence, 1.0, tags, evidence, VERSION)


def _lang_mismatch(a: dict) -> bool:
    lab, det = a["lang_label"], a["lang_detected"]
    return not (lab == det or (lab == "mixed" and det in ("mixed", "banglish")))


def run(snapshot: Snapshot) -> tuple[dict[str, RoleOutput], list[dict]]:
    annotated = annotate(snapshot)
    start = snapshot.as_of - timedelta(hours=settings.report_window_hours)
    older_start = snapshot.as_of - timedelta(hours=72)
    recent, older = defaultdict(list), Counter()
    for a in annotated:
        if not a["dma_resolved"]:
            continue
        if a["ts"] > start:
            recent[a["dma_resolved"]].append(a)
        elif a["ts"] > older_start:
            older[a["dma_resolved"]] += 1
    return {d: assess(d, recent.get(d, []), older.get(d, 0)) for d in snapshot.dmas}, annotated
