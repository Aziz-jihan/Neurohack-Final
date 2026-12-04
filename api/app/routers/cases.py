"""Case workflow endpoints (Phase 6). Every write needs a named actor and is audited."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app import db, lastgood
from app.cases import workflow as wf
from app.ranking import queue as rq

router = APIRouter(prefix="/api/cases", tags=["cases"])


class CaseCreate(BaseModel):
    dma_id: str = Field(min_length=1, max_length=40)
    owner: str = Field(min_length=1, max_length=80)
    actor: str | None = Field(None, max_length=80)
    actor_role: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=1000)
    linked_wo: str | None = Field(None, max_length=40)


class Transition(BaseModel):
    action: Literal["assign", "acknowledge", "start", "escalate", "resolve", "close_false_positive", "reopen"]
    actor: str = Field(min_length=1, max_length=80)
    actor_role: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=1000)
    assignee: str | None = Field(None, max_length=80)      # assign: omitted = confirm the suggested crew
    reason: str | None = Field(None, max_length=1000)       # required for close_false_positive
    resolution_code: str | None = Field(None, max_length=80)


def _err(exc: wf.CaseError):
    raise HTTPException(exc.status, {"error": exc.code, "message": exc.message})


def _csv(body: str, name: str) -> Response:
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("")
def list_cases(status: str | None = Query(None, description="comma-separated"), dma_id: str | None = None):
    def fn():
        with db.connect() as conn:
            return {"items": wf.list_cases(conn, status, dma_id)}
    return lastgood.read(f"cases:{status}:{dma_id}", fn)


@router.post("", status_code=201)
def create(body: CaseCreate):
    try:
        with db.connect() as conn:
            case = wf.create(conn, body.dma_id, body.owner, body.actor, body.note, body.linked_wo, body.actor_role)
    except wf.CaseError as exc:
        _err(exc)
    return {**case, "queue": rq.refresh_safe()}


# Declared before /{case_id} so "audit.csv" is not taken as a case id.
@router.get("/audit.csv")
def all_audit_csv():
    with db.connect() as conn:
        return _csv(wf.audit_csv(wf.audit(conn)), "case_audit.csv")


@router.get("/{case_id}")
def get(case_id: str):
    def fn():
        with db.connect() as conn:
            return wf.get(conn, case_id)
    try:
        return lastgood.read(f"case:{case_id}", fn)
    except wf.CaseError as exc:
        _err(exc)


@router.post("/{case_id}/transition")
def transition(case_id: str, body: Transition):
    try:
        with db.connect() as conn:
            case = wf.transition(conn, case_id, body.action, body.actor, body.note, body.assignee, body.reason,
                                 body.actor_role, body.resolution_code)
    except wf.CaseError as exc:
        _err(exc)
    return {**case, "queue": rq.refresh_safe()}


@router.get("/{case_id}/audit")
def case_audit(case_id: str):
    try:
        with db.connect() as conn:
            wf.get(conn, case_id, with_audit=False)
            return {"items": wf.audit(conn, case_id)}
    except wf.CaseError as exc:
        _err(exc)


@router.get("/{case_id}/audit.csv")
def case_audit_csv(case_id: str):
    try:
        with db.connect() as conn:
            wf.get(conn, case_id, with_audit=False)
            return _csv(wf.audit_csv(wf.audit(conn, case_id)), f"{case_id}_audit.csv")
    except wf.CaseError as exc:
        _err(exc)
