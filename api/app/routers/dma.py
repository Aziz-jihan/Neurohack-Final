"""DMA detail, explanation stub and system status (Phase 7)."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Query

from app.views import dma as dma_view
from app.views import status as status_view

router = APIRouter(prefix="/api", tags=["dma"])
DMA_ID = Path(pattern=r"^[A-Za-z0-9-]{3,40}$")


def _detail(dma_id: str) -> dict:
    try:
        return dma_view.build(dma_id)
    except KeyError:
        raise HTTPException(404, {"error": "not_found", "message": f"unknown DMA {dma_id}"})
    except LookupError as exc:
        raise HTTPException(409, {"error": "no_data", "message": str(exc)})


@router.get("/dma/{dma_id}")
def dma_detail(dma_id: str = DMA_ID):
    return _detail(dma_id)


@router.get("/dma/{dma_id}/explain")
def explain(dma_id: str = DMA_ID, lang: Literal["en", "bn"] = Query("en")):
    return dma_view.explain_stub(_detail(dma_id), lang)


@router.get("/map")
def map_layer():
    return dma_view.map_layer()


@router.get("/status")
def status():
    return status_view.build()
