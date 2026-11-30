"""oreassay-11 单证双行闸案 · 并发争用测光：同封样双路抢正式证。

争用占位键钉死「单证互斥」：双会话同时对同一启封样发正式证，
只许一路写入正式占，争用输方不得写正式行，痕在锁册（lock_events）。
另有双写对照：绕开应用锁直插时，证册地址级唯一索引须兜底拦第二行。
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod  # noqa: E402

dbmod.DB_PATH = ROOT / "data" / "test_dual_grade_race.db"
if dbmod.DB_PATH.exists():
    dbmod.DB_PATH.unlink()

from app import app  # noqa: E402

MUTEX_KEY_PREFIX = "单证互斥"


@pytest.fixture(scope="module")
def client():
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def auth(client, user: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _sealed_with_assay(client, h, tag: str) -> tuple[int, int]:
    stamp = int(time.time() * 1000)
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-DR-{tag}-{stamp}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 900},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-DR-{tag}-{stamp}", "lot_id": lot["id"], "weight_kg": 2.6},
    ).json()
    assert client.post(f"/api/samples/{sample['id']}/seal", headers=h).status_code == 200
    assay = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-DR-{tag}-{stamp}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    assert client.post(
        f"/api/assays/{assay['id']}/complete",
        headers=h,
        json={"cu_pct": 23.5, "fe_pct": 17.0},
    ).status_code == 200
    return sample["id"], assay["id"]


def test_concurrent_dual_issue_only_one_wins(client):
    """双会话双路压测：同封样并发两正式证，恰好一成一拒，输方留痕锁册。"""
    h_a = auth(client, "assayer", "assay123")
    h_b = auth(client, "admin", "admin123")
    sample_id, assay_id = _sealed_with_assay(client, h_a, "race")

    barrier = threading.Barrier(2)
    results: list[dict] = []
    stamp = int(time.time() * 1000)

    def worker(headers: dict, code: str, holder: str) -> None:
        local = TestClient(app)
        barrier.wait()
        r = local.post(
            "/api/grades/official",
            headers=headers,
            json={"code": code, "sample_id": sample_id, "assay_run_id": assay_id},
        )
        results.append({"holder": holder, "status": r.status_code, "body": r.text})

    t1 = threading.Thread(target=worker, args=(h_a, f"GC-DR-A-{stamp}", "assayer"))
    t2 = threading.Thread(target=worker, args=(h_b, f"GC-DR-B-{stamp}", "admin"))
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)

    statuses = sorted(x["status"] for x in results)
    # 无锁双成是事故：必须恰好一个 200、一个 409（升序即 [200, 409]）
    # 409 可能来自锁占位（contend）或 IMMEDIATE 串行 busy 拒写，两者输方均零正式
    assert statuses == [200, 409], results
    loser = next(x for x in results if x["status"] == 409)
    assert "同封样" in loser["body"] or "单证互斥" in loser["body"], loser["body"]

    with dbmod.connect() as conn:
        official = conn.execute(
            "SELECT COUNT(*) c FROM grade_certs "
            "WHERE sample_id=? AND cert_kind='official' AND status='active'",
            (sample_id,),
        ).fetchone()["c"]
        assert official == 1  # 输方不写正式占

        key = f"{MUTEX_KEY_PREFIX}:sample:{sample_id}"
        traces = conn.execute(
            "SELECT * FROM lock_events WHERE resource_key=? ORDER BY id", (key,)
        ).fetchall()
        actions = [r["action"] for r in traces]
        # 痕在锁册：占位键「单证互斥」须有占位记录
        assert "acquire" in actions, actions
        # 败者合规败因二选一：互斥闸 contend 痕，或单行铁律 deny 审计痕；两者均零正式
        contended = [r for r in traces if r["action"] == "contend"]
        denied = conn.execute(
            "SELECT 1 FROM audit_logs WHERE action='grade.official.deny' AND target=?",
            (f"GC-DR-B-{stamp}",),
        ).fetchall()
        assert contended or denied, "争用输方须在锁册 contend 或经单行铁律留 deny 审计痕"
        winners = {x["holder"] for x in results if x["status"] == 200}
        assert all(r["holder"] not in winners for r in contended)


def test_unique_index_blocks_bypass_double_formal_rows(client):
    """地址级唯一兜底：绕过应用直插同封样第二正式行，唯一索引必须拒绝。"""
    h = auth(client, "assayer", "assay123")
    sample_id, assay_id = _sealed_with_assay(client, h, "idx")
    ok = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-DI-1-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert ok.status_code == 200, ok.text

    raw = sqlite3.connect(dbmod.DB_PATH)
    raw.execute("PRAGMA busy_timeout=5000")
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,fe_grade,au_grade,"
            "issued_at,issued_by,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"GC-DI-BYPASS-{int(time.time() * 1000)}",
                sample_id,
                assay_id,
                "official",
                "active",
                1.0,
                2.0,
                0.0,
                time.time(),
                "bypass",
                "绕过应用直插",
            ),
        )
    raw.rollback()
    raw.close()

    with dbmod.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) c FROM grade_certs "
            "WHERE sample_id=? AND cert_kind='official' AND status='active'",
            (sample_id,),
        ).fetchone()["c"]
        assert n == 1
        idx = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='grade_certs'"
        ).fetchall()
        assert any("single_official" in r["name"] for r in idx), "证册唯一索引须落库联检"


def test_voided_row_allows_fresh_single_official_under_index(client):
    """作废后同封样可再发一行正式证：索引只压 active 正式行，全流程仍无双正式。"""
    h = auth(client, "assayer", "assay123")
    sample_id, assay_id = _sealed_with_assay(client, h, "void")
    r1 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-DV-1-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert r1.status_code == 200, r1.text
    rj = client.post(
        "/api/rejects",
        headers=h,
        json={"code": f"RJ-DR-{int(time.time() * 1000)}", "sample_id": sample_id, "reason": "复检换发"},
    )
    assert rj.status_code == 200, rj.text
    with dbmod.connect() as conn:
        conn.execute("UPDATE sample_seals SET status='sealed' WHERE id=?", (sample_id,))
        conn.commit()
    r2 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-DV-2-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert r2.status_code == 200, r2.text
    with dbmod.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) c FROM grade_certs "
            "WHERE sample_id=? AND cert_kind='official' AND status='active'",
            (sample_id,),
        ).fetchone()["c"]
        assert n == 1
