"""审计日志只读。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from auth import current_user
from db import connect, rows_to_list
from locks import SINGLE_CERT_MUTEX_PREFIX
from policies import find_dual_official_samples

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(
    user=Depends(current_user),
    action: str | None = Query(None),
    limit: int = Query(200, le=500),
):
    with connect() as conn:
        q = "SELECT * FROM audit_logs WHERE 1=1"
        args: list = []
        if action:
            q += " AND action LIKE ?"
            args.append(f"%{action}%")
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/single-cert-guard")
def single_cert_guard(user=Depends(current_user)):
    """oreassay-11 审计专席：只核证册单行拒双证。

    四项直查，不借任何旁路口径：
    1) 同封样双有效正式证违例行（须恒为空）；
    2) 第二正式证拒写审计痕 grade.official.deny；
    3) 单证互斥锁册争用痕（resource_key 前缀「单证互斥」）；
    4) 证册地址级唯一索引是否在册。
    """
    with connect() as conn:
        violations = find_dual_official_samples(conn)
        denies = rows_to_list(
            conn.execute(
                "SELECT * FROM audit_logs WHERE action='grade.official.deny' ORDER BY id DESC LIMIT 200"
            ).fetchall()
        )
        mutex_traces = rows_to_list(
            conn.execute(
                "SELECT * FROM lock_events WHERE resource_key LIKE ? ORDER BY id DESC LIMIT 200",
                (f"{SINGLE_CERT_MUTEX_PREFIX}:%",),
            ).fetchall()
        )
        index_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_grade_certs_single_official'"
        ).fetchone()
        return {
            "rule": "同封样禁止两行正式品位证",
            "mutex_key_prefix": SINGLE_CERT_MUTEX_PREFIX,
            "violations": violations,
            "violation_count": len(violations),
            "deny_audit_logs": denies,
            "mutex_lock_traces": mutex_traces,
            "unique_index_present": index_row is not None,
            "integrity_ok": not violations and index_row is not None,
        }