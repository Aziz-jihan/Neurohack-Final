"""Phase 0 smoke tests: health and the contract-shaped mocks the UI is built against.
(The real /api/queue is tested in test_ranking.py on an isolated schema.)"""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

MOCK_QUEUE = json.loads((Path(__file__).parents[1] / "app" / "mocks" / "queue.json").read_text(encoding="utf-8"))

client = TestClient(app)

REQUIRED_ITEM_FIELDS = {
    "rank", "dma_id", "priority", "confidence", "review_required", "pattern",
    "next_step", "factors", "roles", "caveats", "conflicts", "frozen_at",
}


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_queue_mock_matches_contract():
    body = MOCK_QUEUE
    for key in ("data_as_of", "policy_version", "model_version", "ranker_mode", "items"):
        assert key in body
    for item in body["items"]:
        assert REQUIRED_ITEM_FIELDS <= item.keys()
        assert 0 <= item["confidence"] <= 1
        assert set(item["roles"]) == {"temporal", "hydraulic", "reports", "impact"}


def test_low_confidence_items_require_review():
    """Contract rule F8: confidence below threshold => review_required (items with something to act on)."""
    for item in MOCK_QUEUE["items"]:
        if item["confidence"] < 0.6 and item["next_step"] != "monitor":
            assert item["review_required"]


def test_mocks_are_real_output_not_mock():
    assert "mock" not in MOCK_QUEUE and MOCK_QUEUE["_sample"].startswith("Sample generated from real API output")
