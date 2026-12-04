"""Common output of every intelligence role (the contract the fusion layer consumes)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

ROLE_NAMES = ("temporal", "hydraulic", "reports", "impact")


@dataclass
class RoleOutput:
    role: str
    dma_id: str
    score: float          # 0..1: how strongly this role points at a problem worth attention
    confidence: float     # 0..1: how much the role trusts its own score
    freshness: float      # 0..1: 1 = inputs are current, 0 = inputs are offline/unknown
    pattern_tags: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    model_version: str = ""

    def __post_init__(self):
        for f in ("score", "confidence", "freshness"):
            setattr(self, f, round(min(1.0, max(0.0, float(getattr(self, f)))), 3))

    def to_dict(self) -> dict:
        return asdict(self)


def clip01(x: float) -> float:
    return min(1.0, max(0.0, x))
