"""oreassay-11 双会话双路压测：race_dual_grade_seal。

同封样（same seal）双路并发抢出正式品位证（formal grade row），
钉死主链路「同封样禁止两行正式品位证」：
  - 恰好一路 200 持正式占，另一路 409 零正式；
  - 锁册留「单证互斥」占位/争用痕；
  - 证册部分唯一索引兜底，跨表正式零增。

独立临时库运行，不碰 data/app.db；以 python -I 调用，隔离环境路径。
退出码：0 合规；1 出现无锁双成或双正式行（事故，禁止合入）。
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402
from app import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

MUTEX_KEY_PREFIX = "单证互斥"
ROUNDS = int(os.environ.get("RACE_ROUNDS", "5"))


def _login(client: TestClient, username: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _seal_with_assay(client: TestClient, h: dict, tag: str) -> tuple[int, int]:
    stamp = int(time.time() * 1000)
    lot = client.post(
        "/api/lots",
        headers=h,
        json={"code": f"LOT-RACE-{tag}-{stamp}", "mine_id": 1, "ore_kind": "铜精矿", "gross_tonnes": 650},
    ).json()
    sample = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-RACE-{tag}-{stamp}", "lot_id": lot["id"], "weight_kg": 2.7},
    ).json()
    assert client.post(f"/api/samples/{sample['id']}/seal", headers=h).status_code == 200
    assay = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-RACE-{tag}-{stamp}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    assert client.post(
        f"/api/assays/{assay['id']}/complete",
        headers=h,
        json={"cu_pct": 23.9, "fe_pct": 16.6},
    ).status_code == 200
    return sample["id"], assay["id"]


def run_round(round_no: int) -> None:
    client = TestClient(app)
    h_a = _login(client, "assayer", "assay123")
    h_b = _login(client, "admin", "admin123")
    sample_id, assay_id = _seal_with_assay(client, h_a, f"r{round_no}")
    stamp = int(time.time() * 1000)

    barrier = threading.Barrier(2)
    results: list[dict] = []

    def worker(headers: dict, code: str, holder: str) -> None:
        local = TestClient(app)
        barrier.wait()
        r = local.post(
            "/api/grades/official",
            headers=headers,
            json={"code": code, "sample_id": sample_id, "assay_run_id": assay_id},
        )
        results.append({"holder": holder, "status": r.status_code})

    t1 = threading.Thread(target=worker, args=(h_a, f"GC-RACE-A-{stamp}", "assayer"))
    t2 = threading.Thread(target=worker, args=(h_b, f"GC-RACE-B-{stamp}", "admin"))
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)

    statuses = sorted(x["status"] for x in results)
    if statuses != [200, 409]:
        raise AssertionError(f"第 {round_no} 轮无锁双成事故：{results}")

    with dbmod.connect() as conn:
        official = conn.execute(
            "SELECT COUNT(*) c FROM grade_certs "
            "WHERE sample_id=? AND cert_kind='official' AND status='active'",
            (sample_id,),
        ).fetchone()["c"]
        if official != 1:
            raise AssertionError(f"第 {round_no} 轮正式行数异常：{official}")
        key = f"{MUTEX_KEY_PREFIX}:sample:{sample_id}"
        trace_actions = [
            r["action"]
            for r in conn.execute(
                "SELECT action FROM lock_events WHERE resource_key=? ORDER BY id", (key,)
            ).fetchall()
        ]
        if "acquire" not in trace_actions:
            raise AssertionError(f"第 {round_no} 轮锁册缺单证互斥占位：{trace_actions}")
        has_contend = "contend" in trace_actions
        has_deny = conn.execute(
            "SELECT 1 FROM audit_logs WHERE action='grade.official.deny' AND target=?",
            (f"GC-RACE-B-{stamp}",),
        ).fetchone()
        if not (has_contend or has_deny):
            raise AssertionError(f"第 {round_no} 轮输方无锁册/审计痕")
    print(f"round {round_no}: ok 一成一拒，正式行=1，锁册痕={trace_actions}")


def main() -> int:
    tmp_dir = tempfile.mkdtemp(prefix="race_dual_grade_")
    db_path = Path(tmp_dir) / "race_dual_grade_seal.db"
    dbmod.DB_PATH = db_path
    dbmod.init_db()
    print(f"race_dual_grade_seal 启动 · 库 {db_path} · {ROUNDS} 轮双会话压测")
    try:
        for i in range(1, ROUNDS + 1):
            run_round(i)
    except AssertionError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    # 收尾联检：全库不得有任何同封样双正式行，唯一索引在册
    with dbmod.connect() as conn:
        dup = conn.execute(
            "SELECT sample_id, COUNT(*) c FROM grade_certs "
            "WHERE cert_kind='official' AND status='active' "
            "GROUP BY sample_id HAVING c>1"
        ).fetchall()
        idx = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='idx_grade_certs_single_official'"
        ).fetchone()
    if dup or not idx:
        print(f"[FAIL] 收尾联检失败 dup={dup} index={bool(idx)}", file=sys.stderr)
        return 1
    print(f"[PASS] {ROUNDS} 轮压测全合规 · 同封样单行正式 · 唯一索引在册 · 败方零正式")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
