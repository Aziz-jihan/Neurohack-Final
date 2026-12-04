from fastapi.testclient import TestClient

from ranker import WEIGHTS, app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["model_version"].startswith("ranker-")


def test_rank_orders_and_breaks_down():
    r = client.post("/rank", json={"items": [
        {"dma_id": "A", "factors": {"loss_risk": 0.1, "impact": 0.1, "sla_urgency": 0, "report_signal": 0}},
        {"dma_id": "B", "factors": {"loss_risk": 0.9, "impact": 0.5, "sla_urgency": 0.2, "report_signal": 0.5}},
    ]}).json()
    assert [i["dma_id"] for i in r["items"]] == ["B", "A"]
    b = r["items"][0]
    assert abs(sum(b["contributions"].values()) - b["priority"]) < 1e-3
    assert b["contributions"]["loss_risk"] == round(WEIGHTS["loss_risk"] * 0.9, 4)


def test_missing_factors_count_as_zero_and_are_clipped():
    r = client.post("/rank", json={"items": [{"dma_id": "X", "factors": {"loss_risk": 7}}]}).json()
    assert r["items"][0]["priority"] == round(WEIGHTS["loss_risk"], 3)


def test_bad_input_is_422():
    assert client.post("/rank", json={"items": [{"factors": {}}]}).status_code == 422
