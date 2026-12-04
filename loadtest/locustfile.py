"""Phase 12 load test: what the operator UI does, many times over.

Mix (per PLAN.md): 80 % GET /api/queue, 20 % area detail and cases. Each simulated user waits 1 s between
requests. The real UI polls the queue every 10 s, so one simulated user is roughly ten open screens.
Read-only: nothing here changes data.
"""

import random

from locust import HttpUser, between, task

DMAS = ["DMA-GUL-014", "DMA-MDP-007", "DMA-JTR-002", "DMA-DHN-003",
        "DMA-MDP-019", "DMA-BRD-005", "DMA-UTT-011", "DMA-MOT-012"]


class Operator(HttpUser):
    wait_time = between(0.8, 1.2)

    @task(80)
    def queue(self):
        self.client.get("/api/queue", name="/api/queue")

    @task(10)
    def dma_detail(self):
        self.client.get(f"/api/dma/{random.choice(DMAS)}", name="/api/dma/{dma_id}")

    @task(5)
    def explain(self):
        lang = random.choice(["en", "bn"])
        self.client.get(f"/api/dma/{random.choice(DMAS)}/explain?lang={lang}", name="/api/dma/{dma_id}/explain")

    @task(5)
    def cases(self):
        self.client.get("/api/cases", name="/api/cases")
