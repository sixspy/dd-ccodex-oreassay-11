"""oreassay-11 单证双行闸案 · 甲路径测光：同封样第二张正式品位证整笔拒写。

主链路钉死「同 seal 双 formal grade rows」：
一启封样仅允许一行正式证；第二个正式证意图必须整笔拒写，
证册正式行零增、回滚并留审计。影子草案与已作废证不得计入正式口径。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod  # noqa: E402

dbmod.DB_PATH = ROOT / "data" / "test_dual_grade_write.db"
if dbmod.DB_PATH.exists():
    dbmod.DB_PATH.unlink()

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def auth(client, user="assayer", password="assay123"):
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _make_sealed_pair(client, h, tag: str) -> tuple[int, int]:
    """开矿批→取样→封样→开化验→化验完成，返回 (sample_id, assay_run_id)。"""
    stamp = int(time.time() * 1000)
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-DW-{tag}-{stamp}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 800},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-DW-{tag}-{stamp}", "lot_id": lot["id"], "weight_kg": 2.3},
    ).json()
    seal = client.post(f"/api/samples/{sample['id']}/seal", headers=h)
    assert seal.status_code == 200, seal.text
    assay = client.post(
        "/api/assays",
        headers=h,
        json={
            "code": f"ASY-DW-{tag}-{stamp}",
            "sample_id": sample["id"],
            "bench_id": 1,
        },
    ).json()
    done = client.post(
        f"/api/assays/{assay['id']}/complete",
        headers=h,
        json={"cu_pct": 24.1, "fe_pct": 15.4, "au_gpt": 0.2},
    )
    assert done.status_code == 200, done.text
    return sample["id"], assay["id"]


def _official_rows(client, h, sample_id: int) -> list[dict]:
    rows = client.get("/api/grades", headers=h).json()
    return [
        g
        for g in rows
        if g["sample_id"] == sample_id and g["cert_kind"] == "official" and g["status"] == "active"
    ]


def test_second_official_cert_for_same_seal_is_rejected(client):
    """甲路径：同封样第二 formal 证整笔拒写，证册正式行零增并回滚。"""
    h = auth(client)
    sample_id, assay_id = _make_sealed_pair(client, h, "a")

    first_code = f"GC-DW1-{int(time.time() * 1000)}"
    r1 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": first_code, "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert r1.status_code == 200, r1.text
    assert len(_official_rows(client, h, sample_id)) == 1

    before = _official_rows(client, h, sample_id)
    second_code = f"GC-DW2-{int(time.time() * 1000)}"
    r2 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": second_code, "sample_id": sample_id, "assay_run_id": assay_id},
    )
    # 失败测甲盯：同封样第二 formal 证仍写入 —— 当前实现 200，先红
    assert r2.status_code == 409, r2.text
    after = _official_rows(client, h, sample_id)
    # 证册当班只容一行正式：正式行零增回滚
    assert len(after) == len(before) == 1
    assert after[0]["code"] == first_code
    # 被拒证号不得在证册任何形态残留
    all_codes = {g["code"] for g in client.get("/api/grades", headers=h).json()}
    assert second_code not in all_codes


def test_rejected_second_cert_leaves_audit_trace(client):
    """第二行须拒写并审计：拒写留痕，正式区零改。"""
    h = auth(client)
    sample_id, assay_id = _make_sealed_pair(client, h, "b")
    base = f"GC-DWB-{int(time.time() * 1000)}"
    r1 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"{base}-1", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert r1.status_code == 200, r1.text

    r2 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"{base}-2", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert r2.status_code == 409, r2.text

    logs = client.get("/api/audit?limit=500", headers=h).json()
    # 审计接口按 id DESC 截断，直接全表捞本次拒写目标的痕
    with dbmod.connect() as conn:
        row = conn.execute(
            "SELECT * FROM audit_logs WHERE action='grade.official.deny' AND target=? ORDER BY id DESC LIMIT 1",
            (f"{base}-2",),
        ).fetchone()
    assert row is not None, "同封样双正式证拒写须有审计痕"
    assert str(sample_id) in row["detail"]
    assert len(_official_rows(client, h, sample_id)) == 1


def test_shadow_and_voided_rows_do_not_count_as_second_formal(client):
    """影子草案不占正式名额；作废证不计正式，正式口径始终单行。"""
    h = auth(client)
    sample_id, assay_id = _make_sealed_pair(client, h, "c")

    # 影子草案可与正式证并存，但永远不升正为第二张正式证
    sh = client.post(
        "/api/grades/shadow",
        headers=h,
        json={
            "code": f"GC-DWS-{int(time.time() * 1000)}",
            "sample_id": sample_id,
            "assay_run_id": assay_id,
            "cu_grade": 21.0,
        },
    )
    assert sh.status_code == 200, sh.text

    r1 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-DWO-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert r1.status_code == 200, r1.text

    # 影子存在时第二张正式证依旧被闸
    r2 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-DWD-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert r2.status_code == 409, r2.text
    assert len(_official_rows(client, h, sample_id)) == 1

    # 退样作废后正式口径归零，仍不得留下双正式行
    rj = client.post(
        "/api/rejects",
        headers=h,
        json={"code": f"RJ-DW-{int(time.time() * 1000)}", "sample_id": sample_id, "reason": "封签复检"},
    )
    assert rj.status_code == 200, rj.text
    assert _official_rows(client, h, sample_id) == []


def test_audit_single_cert_guard_reads_only_ledger_rule(client):
    """专席卷宗·审计员：只核证册单行拒双证，违例为空且索引在册即 integrity_ok。"""
    h = auth(client)
    guard = client.get("/api/audit/single-cert-guard", headers=h)
    assert guard.status_code == 200, guard.text
    body = guard.json()
    assert body["rule"] == "同封样禁止两行正式品位证"
    assert body["mutex_key_prefix"] == "单证互斥"
    assert body["unique_index_present"] is True
    assert body["violation_count"] == 0
    assert body["violations"] == []
    assert body["integrity_ok"] is True
    # 拒写审计痕与锁册争用痕可在专席视图联查
    assert isinstance(body["deny_audit_logs"], list)
    assert all(t["resource_key"].startswith("单证互斥:sample:") for t in body["mutex_lock_traces"])
