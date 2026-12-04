"""Phase 0 smoke tests: health and contract-shaped mock endpoints."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

REQUIRED_ITEM_FIELDS = {
    "rank", "dma_id", "priority", "confidence", "review_required", "pattern",
    "next_step", "factors", "roles", "caveats", "conflicts", "frozen_at",
}


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_queue_matches_contract():
    body = client.get("/api/queue").json()
    for key in ("data_as_of", "policy_version", "model_version", "ranker_mode", "items"):
        assert key in body
    for item in body["items"]:
        assert REQUIRED_ITEM_FIELDS <= item.keys()
        assert 0 <= item["confidence"] <= 1
        assert set(item["roles"]) == {"temporal", "hydraulic", "reports", "impact"}


def test_low_confidence_items_require_review():
    """Contract rule F8: confidence below threshold => review_required."""
    for item in client.get("/api/queue").json()["items"]:
        if item["confidence"] < 0.6:
            assert item["review_required"]


def test_unknown_dma_returns_404():
    assert client.get("/api/dma/DMA-NOPE-000").status_code == 404
