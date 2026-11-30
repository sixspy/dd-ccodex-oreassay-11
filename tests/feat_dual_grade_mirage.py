"""oreassay-11 单证双行闸案 · 乙路径测光：第二证意图只落影子草案，原子升正。

正式证区零改待裁决：升正事务必须原子切换 shadow→official，
同封样已有 active 正式证时升正须拒写，绝不允许双正式证并存。
本篇与甲路径分栏，断言口径只认正式证区，不借影子行凑齐套。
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

dbmod.DB_PATH = ROOT / "data" / "test_dual_grade_mirage.db"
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
    stamp = int(time.time() * 1000)
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-DM-{tag}-{stamp}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 760},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-DM-{tag}-{stamp}", "lot_id": lot["id"], "weight_kg": 2.0},
    ).json()
    assert client.post(f"/api/samples/{sample['id']}/seal", headers=h).status_code == 200
    assay = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-DM-{tag}-{stamp}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    assert client.post(
        f"/api/assays/{assay['id']}/complete",
        headers=h,
        json={"cu_pct": 22.8, "fe_pct": 16.2},
    ).status_code == 200
    return sample["id"], assay["id"]


def _rows(client, h, sample_id: int) -> list[dict]:
    return [g for g in client.get("/api/grades", headers=h).json() if g["sample_id"] == sample_id]


def _official(client, h, sample_id: int) -> list[dict]:
    return [g for g in _rows(client, h, sample_id) if g["cert_kind"] == "official" and g["status"] == "active"]


def test_second_intent_lands_as_shadow_with_zero_official_change(client):
    """第二证意图只落影子证草案：正式证区零改。"""
    h = auth(client)
    sample_id, assay_id = _make_sealed_pair(client, h, "a")

    official_code = f"GC-DMO-{int(time.time() * 1000)}"
    r1 = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": official_code, "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert r1.status_code == 200, r1.text

    shadow_code = f"GC-DMS-{int(time.time() * 1000)}"
    r2 = client.post(
        "/api/grades/shadow",
        headers=h,
        json={"code": shadow_code, "sample_id": sample_id, "assay_run_id": assay_id, "cu_grade": 20.9},
    )
    assert r2.status_code == 200, r2.text
    shadow = r2.json()
    assert shadow["cert_kind"] == "shadow"

    rows = _rows(client, h, sample_id)
    assert len(_official(client, h, sample_id)) == 1  # 正式区零增
    assert [g for g in rows if g["cert_kind"] == "shadow" and g["id"] == shadow["id"]]


def test_promote_shadow_blocked_while_official_exists(client):
    """已有正式证时影子升正须拒写：正式证区零改，影子保持草案。"""
    h = auth(client)
    sample_id, assay_id = _make_sealed_pair(client, h, "b")

    off = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-DMB-O-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert off.status_code == 200, off.text
    sh = client.post(
        "/api/grades/shadow",
        headers=h,
        json={"code": f"GC-DMB-S-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    ).json()

    r = client.post(f"/api/grades/shadow/{sh['id']}/promote", headers=h)
    # 失败测乙：若无升正闸，影子可能升正造成同封样双正式
    assert r.status_code == 409, r.text
    official = _official(client, h, sample_id)
    assert len(official) == 1
    kept = client.get(f"/api/grades/{sh['id']}", headers=h).json()
    assert kept["cert_kind"] == "shadow" and kept["status"] == "active"


def test_promote_shadow_atomic_after_official_voided(client):
    """裁决后原子升正：正式证作废后影子单行升正，全程无双正式并存窗口。"""
    h = auth(client)
    sample_id, assay_id = _make_sealed_pair(client, h, "c")

    off = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-DMC-O-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    assert off.status_code == 200, off.text
    sh = client.post(
        "/api/grades/shadow",
        headers=h,
        json={"code": f"GC-DMC-S-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    ).json()

    # 同事务作废正式证（退样复检链），样品转 rejected 后先以库内核验模拟裁决回封
    rj = client.post(
        "/api/rejects",
        headers=h,
        json={"code": f"RJ-DM-{int(time.time() * 1000)}", "sample_id": sample_id, "reason": "仲裁换发"},
    )
    assert rj.status_code == 200, rj.text
    assert _official(client, h, sample_id) == []
    # 退样后样品为 rejected；裁决回封由库内状态回摆后再走原子升正
    with dbmod.connect() as conn:
        conn.execute("UPDATE sample_seals SET status='sealed' WHERE id=?", (sample_id,))
        conn.commit()

    r = client.post(f"/api/grades/shadow/{sh['id']}/promote", headers=h)
    assert r.status_code == 200, r.text
    promoted = r.json()
    assert promoted["id"] == sh["id"]  # 原子：同一行改 kind，不新增证册行
    assert promoted["cert_kind"] == "official" and promoted["status"] == "active"
    rows = _rows(client, h, sample_id)
    official = [g for g in rows if g["cert_kind"] == "official" and g["status"] == "active"]
    assert len(official) == 1 and official[0]["id"] == sh["id"]
    assert not [g for g in rows if g["id"] == sh["id"] and g["cert_kind"] == "shadow"]

    # 升正后任何其它影子再升正依旧被闸，单行铁律不松
    sh2 = client.post(
        "/api/grades/shadow",
        headers=h,
        json={"code": f"GC-DMC-S2-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    ).json()
    r2 = client.post(f"/api/grades/shadow/{sh2['id']}/promote", headers=h)
    assert r2.status_code == 409, r2.text
    assert len(_official(client, h, sample_id)) == 1


def test_dashboard_does_not_count_shadow_as_official_green(client):
    """总览防假绿：影子草案单列，双正式违例显式报红，不把双证当齐套有效。"""
    h = auth(client)
    sample_id, assay_id = _make_sealed_pair(client, h, "d")
    dash0 = client.get("/api/dashboard", headers=h).json()
    assert dash0["single_cert_integrity_ok"] is True
    assert dash0["single_cert_violations"] == 0

    client.post(
        "/api/grades/shadow",
        headers=h,
        json={"code": f"GC-DMD-S-{int(time.time() * 1000)}", "sample_id": sample_id, "assay_run_id": assay_id},
    )
    dash1 = client.get("/api/dashboard", headers=h).json()
    # 影子不进正式口径
    assert dash1["shadow_grade_drafts"] >= dash0.get("shadow_grade_drafts", 0) + 1
    assert dash1["official_grade_certs"] == dash0["official_grade_certs"]
    assert dash1["single_cert_integrity_ok"] is True

    # 样品读模型带单行口径，供封样/矿批页显红或显绿
    sample = client.get(f"/api/samples/{sample_id}", headers=h).json()
    assert sample["official_cert_count"] == 0
    assert sample["shadow_cert_count"] >= 1
    assert sample["single_cert_violation"] is False
