"""Multilingual text utilities for citizen reports: Bangla, English and Banglish
(Bangla written in Latin script). CPU-only, no downloads.

  detect_language  - Bangla Unicode block ratio + a Banglish keyword list
  canonical_terms  - maps Bangla / Banglish / English keywords to English concepts
  normalize        - lowercase, Bangla digits -> ASCII, punctuation stripped, + canonical terms
  CategoryModel    - TF-IDF char n-grams (2-5) + logistic regression, trained on a small
                     hand-written seed corpus plus weak (keyword-rule) labels of the reports
"""

from __future__ import annotations

import re

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
BANGLA = re.compile(r"[ঀ-৿]")
LATIN = re.compile(r"[A-Za-z]")
PUNCT = re.compile(r"[^\wঀ-৿\s]")

# keyword -> canonical English concept (substring match on normalized text)
LEXICON: dict[str, str] = {
    # Bangla
    "পানি": "water", "জল": "water", "চাপ": "pressure", "কম": "low", "নেই": "none", "নাই": "none",
    "আসে না": "not_coming", "আসছে না": "not_coming", "ফেটে": "burst", "ফাটা": "burst", "লিক": "leak",
    "চুইয়ে": "leak", "পড়ছে": "leaking", "ময়লা": "dirty", "গন্ধ": "smell", "ঘোলা": "dirty",
    "পাইপ": "pipe", "রাস্তা": "road", "রাতে": "night", "জলাবদ্ধতা": "waterlogging",
    # Banglish
    "pani": "water", "chap": "pressure", "kom": "low", "nai": "none", "nei": "none", "ashe na": "not_coming",
    "ase na": "not_coming", "fete": "burst", "fata": "burst", "lik": "leak", "porche": "leaking",
    "moyla": "dirty", "gondho": "smell", "ghola": "dirty", "rasta": "road", "beriye": "leaking", "shukna": "dry",
    "trickle": "low",
    # English
    "water": "water", "pressure": "pressure", "low": "low", "no water": "none", "dry": "dry",
    "leak": "leak", "burst": "burst", "pipe": "pipe", "dirty": "dirty", "smell": "smell", "flood": "waterlogging",
}
BANGLISH_MARKERS = {"pani", "chap", "kom", "nai", "nei", "ashe", "ase", "fete", "moyla", "gondho", "rasta", "e", "theke",
                    "jacche", "beriye", "matro", "porche", "shukna"}


def to_ascii_digits(text: str) -> str:
    return text.translate(BN_DIGITS)


def detect_language(text: str) -> str:
    """bn | en | banglish | mixed. Supplied labels are often wrong, so we detect our own."""
    bn = len(BANGLA.findall(text))
    lat = len(LATIN.findall(text))
    if bn and lat:
        return "mixed"
    if bn:
        return "bn"
    words = set(re.findall(r"[a-z]+", text.lower()))
    hits = len(words & BANGLISH_MARKERS - {"e"}) + (1 if "e" in words else 0)
    return "banglish" if hits >= 2 else "en"


def canonical_terms(text: str) -> list[str]:
    t = " " + to_ascii_digits(text.lower()) + " "
    out = set()
    for kw, concept in LEXICON.items():
        hit = (kw in t) if BANGLA.search(kw) else re.search(rf"\b{re.escape(kw)}\b", t)
        if hit:
            out.add(concept)
    return sorted(out)


def normalize(text: str) -> str:
    t = PUNCT.sub(" ", to_ascii_digits(text.lower()))
    t = re.sub(r"\s+", " ", t).strip()
    return (t + " " + " ".join(canonical_terms(text))).strip()


# ---------- complaint category ----------

CATEGORIES = ("no_water", "low_pressure", "visible_leak", "burst", "quality", "other")

SEED = [  # hand-written seed corpus (bn / en / banglish) - documented in VALIDATION.md
    ("no_water", "পানি নেই"), ("no_water", "সকাল থেকে পানি আসে না"), ("no_water", "no water since morning"),
    ("no_water", "tap is dry"), ("no_water", "pani nai"), ("no_water", "pani ashe na sara din"),
    ("no_water", "line dry no supply"), ("no_water", "এলাকায় পানি নেই"),
    ("low_pressure", "পানির চাপ খুব কম"), ("low_pressure", "চাপ একদম কম"), ("low_pressure", "low pressure"),
    ("low_pressure", "very weak flow only trickle"), ("low_pressure", "pani kom ashe"),
    ("low_pressure", "chap kom"), ("low_pressure", "shower e pani kom"), ("low_pressure", "রাতে পানির চাপ কম"),
    ("visible_leak", "রাস্তায় পানি পড়ছে"), ("visible_leak", "পাইপ লিক করছে"), ("visible_leak", "water leaking on road"),
    ("visible_leak", "leak near the pipe line"), ("visible_leak", "pipe theke pani porche"),
    ("visible_leak", "rasta te pani beriye jacche"), ("visible_leak", "water seeping from footpath"),
    ("burst", "পাইপ ফেটে গেছে"), ("burst", "pipe burst water everywhere"), ("burst", "main line burst"),
    ("burst", "pipe fete geche"), ("burst", "বড় পাইপ ফেটে রাস্তা ভেসে গেছে"), ("burst", "huge burst flooding road"),
    ("quality", "পানিতে ময়লা"), ("quality", "পানিতে গন্ধ"), ("quality", "dirty water smell"),
    ("quality", "brown muddy water"), ("quality", "pani moyla"), ("quality", "pani te gondho"),
    ("other", "help"), ("other", "please call me back"), ("other", "meter reading wrong bill"),
    ("other", "জলাবদ্ধতা রাস্তায়"), ("other", "billing problem"), ("other", "thanks"),
]

RULES = [  # (concepts that must all be present, category) - first match wins (weak labels)
    ({"burst"}, "burst"), ({"dirty"}, "quality"), ({"smell"}, "quality"), ({"leak"}, "visible_leak"),
    ({"leaking"}, "visible_leak"), ({"pressure", "low"}, "low_pressure"), ({"water", "low"}, "low_pressure"),
    ({"none"}, "no_water"), ({"not_coming"}, "no_water"), ({"dry"}, "no_water"),
]


def rule_label(text: str) -> str | None:
    c = set(canonical_terms(text))
    for need, cat in RULES:
        if need <= c:
            return cat
    return None


class CategoryModel:
    VERSION = "category-tfidf-lr-1.0.0"

    def __init__(self, extra_texts: list[str] = ()):
        texts = [t for _, t in SEED]
        labels = [c for c, _ in SEED]
        for t in extra_texts:  # weak labels: only where the keyword rules are confident
            lab = rule_label(t)
            if lab:
                texts.append(t)
                labels.append(lab)
        self.pipe = make_pipeline(
            TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), preprocessor=normalize, sublinear_tf=True),
            LogisticRegression(max_iter=2000, C=4.0, random_state=0),
        ).fit(texts, labels)
        self.weak_labelled = len(texts) - len(SEED)

    def predict(self, texts: list[str]) -> list[tuple[str, float]]:
        if not texts:
            return []
        probs = self.pipe.predict_proba(texts)
        classes = self.pipe.classes_
        out = []
        for p in probs:
            i = int(p.argmax())
            out.append((classes[i] if p[i] >= 0.30 else "other", round(float(p[i]), 2)))
        return out
