"""Expose stamp custody, handover history and edition impression slips."""
from fastapi import APIRouter, Depends, Response

from core.access import allow
from core.db import transaction
from domain.custody import HandoverInput, die_readback, handover, list_dies
from domain.editions import exact_edition
from domain.impressions import DieInput, StampInput, impress, register_die, retire

router = APIRouter(tags=["Physical impressions"])


@router.post("/dies", status_code=201)
def add_die(body: DieInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return register_die(conn, body, actor["username"])


@router.get("/dies")
def roster(_actor=Depends(allow())):
    with transaction() as conn:
        return {"dies": list_dies(conn)}


@router.get("/dies/{serial}")
def lookup(serial: str, _actor=Depends(allow())):
    with transaction() as conn:
        return die_readback(conn, serial)


@router.post("/dies/{serial}/handover")
def handover_die(
    serial: str,
    body: HandoverInput,
    response: Response,
    actor=Depends(allow("admin")),
):
    with transaction() as conn:
        payload, created = handover(conn, serial, body, actor["username"])
    response.status_code = 201 if created else 200
    return payload


@router.post("/dies/{serial}/retire")
def retire_die(serial: str, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return retire(conn, serial)


@router.post("/notices/{code}/editions/{edition}/impressions", status_code=201)
def apply_impression(code: str, edition: int, body: StampInput, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return impress(conn, code, edition, body, actor["username"])


@router.get("/notices/{code}/editions/{edition}/impressions")
def slips(code: str, edition: int, _actor=Depends(allow())):
    with transaction() as conn:
        exact_edition(conn, code, edition)
        return {"impressions": conn.execute(
            "SELECT * FROM stamp_impressions WHERE notice_code=%s AND edition=%s ORDER BY chapter", (code, edition),
        ).fetchall()}
