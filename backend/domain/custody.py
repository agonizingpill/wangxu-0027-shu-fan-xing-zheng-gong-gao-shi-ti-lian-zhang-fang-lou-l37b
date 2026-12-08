"""Stamp custody handover ledger and per-die custodian tenure history.

Two handover routes are supported and both leave a traceable custody record:

* ``transfer`` — the same registered die changes its current custodian;
* ``replace``  — the old same-chapter die is retired and a spare same-chapter
  die is registered under the successor (a serial-number change / 换号).

Every handover carries a client-supplied ``handover_ref``.  Retrying the same
handover replays the original result instead of inserting another ledger row,
tenure row or registered die.
"""
from typing import Literal

from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.impressions import die
from domain.terms import Reference


class HandoverInput(BaseModel):
    handover_ref: Reference
    custodian: str = Field(min_length=1, max_length=40)
    mode: Literal["transfer", "replace"] = "transfer"
    new_serial: Reference | None = None
    reason: str | None = Field(default=None, max_length=200)


def active_officer(conn, username: str):
    row = conn.execute(
        "SELECT username, role FROM users WHERE username=%s AND active",
        (username,),
    ).fetchone()
    if row is None or row["role"] not in {"operator", "admin"}:
        raise DomainError(409, "A stamp custodian must be an active filing officer")
    return row


def tenure_rows(conn, serial: str):
    return conn.execute(
        "SELECT id, serial, custodian, tenure_kind, handover_ref, actor, note, "
        "started_at, ended_at FROM stamp_die_custody "
        "WHERE serial=%s ORDER BY started_at, id",
        (serial,),
    ).fetchall()


def custody_history(conn, serial: str) -> list[dict]:
    return [
        {
            "custodian": item["custodian"],
            "tenure_kind": item["tenure_kind"],
            "handover_ref": item["handover_ref"],
            "actor": item["actor"],
            "note": item["note"],
            "started_at": item["started_at"],
            "ended_at": item["ended_at"],
        }
        for item in tenure_rows(conn, serial)
    ]


def die_readback(conn, serial: str) -> dict:
    """Read a registered die together with every custodian it has had."""
    row = die(conn, serial)
    history = custody_history(conn, serial)
    return {
        **row,
        "current_custodian": row["custodian"],
        "custodians": [item["custodian"] for item in history],
        "custody_history": history,
    }


def list_dies(conn) -> list[dict]:
    rows = conn.execute("SELECT serial FROM stamp_dies ORDER BY chapter, serial").fetchall()
    return [die_readback(conn, row["serial"]) for row in rows]


def close_open_tenure(conn, serial: str) -> None:
    conn.execute(
        "UPDATE stamp_die_custody SET ended_at=now() "
        "WHERE serial=%s AND ended_at IS NULL",
        (serial,),
    )


def open_tenure(conn, serial: str, custodian: str, kind: str, ref: str, actor: str, note: str | None) -> None:
    conn.execute(
        "INSERT INTO stamp_die_custody "
        "(serial, custodian, tenure_kind, handover_ref, actor, note) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (serial, custodian, kind, ref, actor, note),
    )


def get_handover(conn, ref: str):
    return conn.execute(
        "SELECT * FROM stamp_custody_handovers WHERE handover_ref=%s", (ref,),
    ).fetchone()


def handover(conn, serial: str, body: HandoverInput, actor: str) -> tuple[dict, bool]:
    """Apply a custody handover. Returns (payload, created).

    A repeated request carrying the same ``handover_ref`` is replayed without
    creating any new die, ledger or tenure record.
    """
    prior = get_handover(conn, body.handover_ref)
    if prior is not None:
        if (
            prior["mode"] != body.mode
            or prior["from_serial"] != serial
            or prior["to_custodian"] != body.custodian
            or prior["to_serial"] != (body.new_serial if body.mode == "replace" else serial)
        ):
            raise DomainError(409, "handover_ref was already used by a different handover request")
        payload = {
            "handover": prior,
            "mode": prior["mode"],
            "replayed": True,
            "die": die_readback(conn, prior["to_serial"]),
        }
        if prior["mode"] == "replace":
            payload["from_die"] = die_readback(conn, prior["from_serial"])
        return payload, False

    active_officer(conn, body.custodian)
    source = die(conn, serial, lock=True)
    if source["retired_at"] is not None:
        raise DomainError(409, "Cannot hand over a retired physical stamp die")

    if body.mode == "replace":
        if not body.new_serial:
            raise DomainError(422, "new_serial is required when mode is 'replace'")
        if body.new_serial == serial:
            raise DomainError(409, "Replacement serial must differ from the current die serial")
        if conn.execute("SELECT 1 FROM stamp_dies WHERE serial=%s", (body.new_serial,)).fetchone():
            raise DomainError(409, "Replacement stamp serial is already registered")

        # Retire the old same-chapter die first: the partial unique index permits
        # exactly one active die per chapter, so the spare can then be registered.
        conn.execute(
            "UPDATE stamp_dies SET retired_at=now() "
            "WHERE serial=%s AND retired_at IS NULL",
            (serial,),
        )
        new_die = conn.execute(
            "INSERT INTO stamp_dies (serial, chapter, custodian) VALUES (%s, %s, %s) RETURNING *",
            (body.new_serial, source["chapter"], body.custodian),
        ).fetchone()
        ledger = conn.execute(
            "INSERT INTO stamp_custody_handovers "
            "(handover_ref, mode, chapter, from_serial, to_serial, "
            " from_custodian, to_custodian, reason, actor) "
            "VALUES (%s, 'replace', %s, %s, %s, %s, %s, %s, %s) RETURNING *",
            (body.handover_ref, source["chapter"], serial, body.new_serial,
             source["custodian"], body.custodian, body.reason, actor),
        ).fetchone()
        close_open_tenure(conn, serial)
        open_tenure(
            conn, body.new_serial, body.custodian, "replacement",
            body.handover_ref, actor, body.reason or "备用同科章模换号启用",
        )
        return {
            "handover": ledger,
            "mode": "replace",
            "replayed": False,
            "from_die": die_readback(conn, serial),
            "die": die_readback(conn, body.new_serial),
            "registered_die": new_die,
        }, True

    # transfer: the same die, a single new current custodian
    if source["custodian"] == body.custodian:
        raise DomainError(409, "The requested successor is already the current custodian")
    ledger = conn.execute(
        "INSERT INTO stamp_custody_handovers "
        "(handover_ref, mode, chapter, from_serial, to_serial, "
        " from_custodian, to_custodian, reason, actor) "
        "VALUES (%s, 'transfer', %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (body.handover_ref, source["chapter"], serial, serial,
         source["custodian"], body.custodian, body.reason, actor),
    ).fetchone()
    close_open_tenure(conn, serial)
    conn.execute("UPDATE stamp_dies SET custodian=%s WHERE serial=%s", (body.custodian, serial))
    open_tenure(
        conn, serial, body.custodian, "handover",
        body.handover_ref, actor, body.reason,
    )
    return {
        "handover": ledger,
        "mode": "transfer",
        "replayed": False,
        "die": die_readback(conn, serial),
    }, True
