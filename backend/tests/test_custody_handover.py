"""Scenario rules for the accessibility seal custody handover.

Covers:
* handover history readback lists every successive custodian;
* transfer keeps one current custodian and rejects the departed account's stamp;
* replace retires the old same-chapter die and registers the spare with history;
* retrying the same handover ref creates no second die/ledger/tenure;
* already recorded impressions count and cannot be re-stamped;
* the envelope manifest lists every required chapter's die serial and stamper.
"""
import psycopg
import pytest
from psycopg.types.json import Jsonb

from core.db import transaction
from core.errors import DomainError
from core.passwords import encode_password
from domain.custody import HandoverInput, die_readback, handover, list_dies
from domain.dispatch import DispatchInput, read_dispatch, seal
from domain.editions import append
from domain.impressions import DieInput, StampInput, impress, register_die, retire
from domain.terms import Chapter, Topic

pytestmark = pytest.mark.usefixtures("clean_db")

NOTICE = "SW-NOTICE-07"


class EditionDraft:
    def __init__(self, *, actor="operator", mandatory=(Chapter.ACCESSIBILITY,),
                 topics=(Topic.PREMISES, Topic.PEDESTRIAN, Topic.ACCESS)):
        self.expected_previous = 0
        self.summary = "南埠集市临时通道公告：施工期间保障行人通行与无障碍使用，落实联章。"
        self.topics = set(topics)
        self.mandatory_chapters = set(mandatory)
        self.actor = actor


def make_user(username: str, role: str = "operator", password: str = "handover-pw") -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO users(username,password,role,active) VALUES (%s,%s,%s,true) "
            "ON CONFLICT (username) DO UPDATE SET active=true",
            (username, encode_password(password), role),
        )


def file_notice(code: str = NOTICE, draft: EditionDraft | None = None):
    draft = draft or EditionDraft()
    with transaction() as conn:
        conn.execute(
            "INSERT INTO notice_files(code,caption,created_by) VALUES (%s,%s,%s) "
            "ON CONFLICT (code) DO NOTHING",
            (code, "南埠集市临时通道公告", draft.actor),
        )
        return append(conn, code, draft, draft.actor)


def add_plan(conn, code: str = NOTICE, edition: int = 1, required=("registry", "operations", "accessibility")):
    return conn.execute(
        "INSERT INTO chapter_plans (notice_code,edition,required,neighbors,training_digest,scores) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (code, edition, list(required), Jsonb([]), "a" * 64, Jsonb({})),
    ).fetchone()


def stamp(conn, chapter: Chapter, serial: str, slip: str, actor: str, code=NOTICE, edition=1):
    return impress(
        conn, code, edition,
        StampInput(chapter=chapter, serial=serial, slip_ref=slip), actor,
    )


def counts(conn):
    return {
        "accessibility_dies": conn.execute(
            "SELECT count(*) AS n FROM stamp_dies WHERE chapter='accessibility'",
        ).fetchone()["n"],
        "handovers": conn.execute(
            "SELECT count(*) AS n FROM stamp_custody_handovers",
        ).fetchone()["n"],
        "a2_tenures": conn.execute(
            "SELECT count(*) AS n FROM stamp_die_custody WHERE serial='DIE-SW-A2'",
        ).fetchone()["n"],
        "open_tenures_a": conn.execute(
            "SELECT count(*) AS n FROM stamp_die_custody "
            "WHERE serial='DIE-SW-A' AND ended_at IS NULL",
        ).fetchone()["n"],
    }


def test_seed_readback_lists_initial_custodian():
    with transaction() as conn:
        view = die_readback(conn, "DIE-SW-A")
        roster = list_dies(conn)
    assert view["serial"] == "DIE-SW-A"
    assert view["chapter"] == "accessibility"
    assert view["custodian"] == "admin"
    assert view["custodians"] == ["admin"]
    assert view["custody_history"][0]["tenure_kind"] == "registered"
    assert {die["serial"] for die in roster} == {
        "DIE-SW-R", "DIE-SW-A", "DIE-SW-O", "DIE-SW-X", "DIE-SW-F",
    }


def test_transfer_history_and_departed_custodian_rejection():
    make_user("zhang-a")
    make_user("li-a")
    file_notice()

    with transaction() as conn:
        setup, created = handover(
            conn, "DIE-SW-A",
            HandoverInput(handover_ref="HO-SETUP-A", custodian="zhang-a",
                          reason="开场前原保管人到岗登记"),
            "admin",
        )
        assert created is True and setup["replayed"] is False
        scene, created = handover(
            conn, "DIE-SW-A",
            HandoverInput(handover_ref="HO-SCENE-A-TRANSFER", custodian="li-a",
                          reason="无障碍章保管人临时离岗，接手人转交"),
            "admin",
        )
        assert created is True
        view = scene["die"]
        assert view["custodian"] == "li-a"
        assert view["custodians"] == ["admin", "zhang-a", "li-a"]
        assert [h["tenure_kind"] for h in view["custody_history"]] == [
            "registered", "handover", "handover",
        ]
        assert counts(conn)["open_tenures_a"] == 1

        plan = add_plan(conn)
        stamp(conn, Chapter.REGISTRY, "DIE-SW-R", "SLIP-SW07-R", "operator")
        stamp(conn, Chapter.OPERATIONS, "DIE-SW-O", "SLIP-SW07-O", "operator")

        # The departed custodian's account no longer holds the die: stamping is
        # rejected as an unauthorized action (403), not recorded.
        with pytest.raises(DomainError) as exc:
            stamp(conn, Chapter.ACCESSIBILITY, "DIE-SW-A", "SLIP-SW07-OLDTRY", "zhang-a")
        assert exc.value.status == 403

        # The successor completes the remaining seal through the impression entry.
        slip = stamp(conn, Chapter.ACCESSIBILITY, "DIE-SW-A", "SLIP-SW07-A", "li-a")
        assert slip["impressed_by"] == "li-a"

        # Already recorded chapter seal cannot be re-applied. Use a savepoint so
        # the UniqueViolation only rolls back the failed statement; the shared
        # test transaction keeps its earlier handover/impression writes.
        with pytest.raises(psycopg.errors.UniqueViolation):
            with conn.transaction():
                stamp(conn, Chapter.ACCESSIBILITY, "DIE-SW-A", "SLIP-SW07-A-DUP", "li-a")

        # A viewer-role account cannot become a stamp custodian.
        make_user("viewer-x", role="viewer")
        with pytest.raises(DomainError) as exc2:
            handover(
                conn, "DIE-SW-A",
                HandoverInput(handover_ref="HO-BAD-ROLE", custodian="viewer-x"),
                "admin",
            )
        assert exc2.value.status == 409

        # A fresh handover to the already-current custodian is a conflict.
        with pytest.raises(DomainError) as exc3:
            handover(
                conn, "DIE-SW-A",
                HandoverInput(handover_ref="HO-SAME", custodian="li-a"),
                "admin",
            )
        assert exc3.value.status == 409

        # The envelope manifest carries serial + stamper per required chapter.
        envelope = seal(
            conn, NOTICE,
            DispatchInput(edition=1, plan_id=plan["id"], envelope_ref="SW-ENVELOPE-07"),
            "admin",
        )
        manifest = {item["chapter"]: item for item in envelope["stamp_manifest"]}
        assert set(manifest) == {"registry", "operations", "accessibility"}
        assert manifest["registry"]["serial"] == "DIE-SW-R"
        assert manifest["registry"]["impressed_by"] == "operator"
        assert manifest["operations"]["serial"] == "DIE-SW-O"
        assert manifest["operations"]["impressed_by"] == "operator"
        assert manifest["accessibility"]["serial"] == "DIE-SW-A"
        assert manifest["accessibility"]["impressed_by"] == "li-a"

        # Attesting the same notice again is refused once the envelope exists.
        with pytest.raises(DomainError) as exc4:
            seal(
                conn, NOTICE,
                DispatchInput(edition=1, plan_id=plan["id"], envelope_ref="SW-ENVELOPE-07-2"),
                "admin",
            )
        assert exc4.value.status == 409

    with transaction() as conn:
        fetched = read_dispatch(conn, NOTICE)
        assert fetched["envelope_ref"] == "SW-ENVELOPE-07"
        assert fetched["attested_by"] == "admin"


def test_replace_with_spare_and_same_handover_retry_creates_no_second_die():
    make_user("zhang-a")
    make_user("li-a")

    with transaction() as conn:
        handover(
            conn, "DIE-SW-A",
            HandoverInput(handover_ref="HO-SETUP-R", custodian="zhang-a"),
            "admin",
        )
        body = HandoverInput(
            handover_ref="HO-SCENE-A-REPLACE",
            custodian="li-a",
            mode="replace",
            new_serial="DIE-SW-A2",
            reason="原保管人临时离岗，启用柜内备用同科章模换号",
        )
        first, created = handover(conn, "DIE-SW-A", body, "admin")
        assert created is True
        assert first["mode"] == "replace"
        assert first["die"]["serial"] == "DIE-SW-A2"
        assert first["die"]["custodian"] == "li-a"
        assert first["from_die"]["serial"] == "DIE-SW-A"
        assert first["from_die"]["retired_at"] is not None

        before = counts(conn)
        assert before == {
            "accessibility_dies": 2,
            "handovers": 2,  # setup transfer + replace
            "a2_tenures": 1,
            "open_tenures_a": 0,
        }

        # The exact same handover retry replays and must not add a second die.
        retry, created_retry = handover(conn, "DIE-SW-A", body, "admin")
        assert created_retry is False
        assert retry["replayed"] is True
        assert retry["die"]["serial"] == "DIE-SW-A2"
        assert counts(conn) == before

        # Same ref with conflicting parameters is rejected.
        with pytest.raises(DomainError) as exc:
            handover(
                conn, "DIE-SW-A",
                HandoverInput(handover_ref="HO-SCENE-A-REPLACE", custodian="li-a",
                               mode="transfer"),
                "admin",
            )
        assert exc.value.status == 409

        # Reusing the spare serial for another registration conflicts.
        with pytest.raises(DomainError) as exc2:
            handover(
                conn, "DIE-SW-A",
                HandoverInput(handover_ref="HO-DUP-SPARE", custodian="li-a",
                               mode="replace", new_serial="DIE-SW-A2"),
                "admin",
            )
        assert exc2.value.status == 409

        # Readback of both molds lists the traceable custodian history.
        old_view = die_readback(conn, "DIE-SW-A")
        new_view = die_readback(conn, "DIE-SW-A2")
        assert old_view["custodians"] == ["admin", "zhang-a"]
        assert new_view["custodians"] == ["li-a"]
        assert new_view["custody_history"][0]["tenure_kind"] == "replacement"
        assert new_view["custody_history"][0]["handover_ref"] == "HO-SCENE-A-REPLACE"

        # The departed custodian cannot stamp with the active spare either:
        # custody authorization belongs to li-a.
        file_notice(code="SW-NOTICE-08")
        plan8 = add_plan(conn, code="SW-NOTICE-08")
        with pytest.raises(DomainError) as exc3:
            stamp(conn, Chapter.ACCESSIBILITY, "DIE-SW-A2", "SLIP-08-OLD", "zhang-a",
                  code="SW-NOTICE-08")
        assert exc3.value.status == 403

        # The successor completes the remaining seal on the replaced mold.
        slip = stamp(conn, Chapter.ACCESSIBILITY, "DIE-SW-A2", "SLIP-08-A2", "li-a",
                     code="SW-NOTICE-08")
        assert slip["serial"] == "DIE-SW-A2"
        assert slip["impressed_by"] == "li-a"

        # A second replacement chain A2 -> A3 is possible once A2 is retired.
        chained, created_chain = handover(
            conn, "DIE-SW-A2",
            HandoverInput(handover_ref="HO-CHAIN-A3", custodian="li-a",
                          mode="replace", new_serial="DIE-SW-A3"),
            "admin",
        )
        assert created_chain is True
        assert chained["die"]["serial"] == "DIE-SW-A3"
        assert counts(conn)["accessibility_dies"] == 3
        assert die_readback(conn, "DIE-SW-A2")["retired_at"] is not None


def test_register_die_opens_registered_tenure_after_retiring_same_chapter():
    make_user("li-a")
    with transaction() as conn:
        retire(conn, "DIE-SW-X")
        row = register_die(
            conn,
            DieInput(serial="DIE-SW-X2", chapter=Chapter.ARCHIVE, custodian="li-a"),
            "admin",
        )
        assert row["serial"] == "DIE-SW-X2"
        view = die_readback(conn, "DIE-SW-X2")
        assert view["custodians"] == ["li-a"]
        assert view["custody_history"][0]["tenure_kind"] == "registered"

        # A second active die for the same chapter is blocked by the partial index.
        with pytest.raises(psycopg.errors.UniqueViolation):
            register_die(
                conn,
                DieInput(serial="DIE-SW-X3", chapter=Chapter.ARCHIVE, custodian="admin"),
                "admin",
            )
