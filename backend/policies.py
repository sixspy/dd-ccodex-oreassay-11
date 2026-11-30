"""业务写路径策略 — 封样、品位证、扣湿、交割、发运。"""
from __future__ import annotations

import sqlite3

from fastapi import HTTPException

from locks import single_cert_key, try_acquire

def require_lot_open(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM ore_lots WHERE id=?", (lot_id,)).fetchone()
    if not row:
        raise HTTPException(404, "矿批不存在")
    if row["status"] not in ("open", "assaying", "settling"):
        raise HTTPException(409, f"矿批状态为 {row['status']}，不可继续取样封样")
    return row


def require_sample_sealed(conn: sqlite3.Connection, sample_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM sample_seals WHERE id=?", (sample_id,)).fetchone()
    if not row:
        raise HTTPException(404, "矿样不存在")
    if row["status"] != "sealed":
        raise HTTPException(409, "须先封样冻结方可出具正式品位证")
    return row


def count_official_certs(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) c FROM grade_certs WHERE cert_kind='official' AND status='active'"
    ).fetchone()["c"]


def count_official_for_sample(conn: sqlite3.Connection, sample_id: int) -> int:
    """oreassay-11 证册单行口径：该封样名下有效正式证行数（影子/废证不计）。"""
    return conn.execute(
        "SELECT COUNT(*) c FROM grade_certs "
        "WHERE sample_id=? AND cert_kind='official' AND status='active'",
        (sample_id,),
    ).fetchone()["c"]


def find_dual_official_samples(conn: sqlite3.Connection) -> list[dict]:
    """跨表联检：列出同封样挂两行及以上有效正式证的违例封样（地址级）。"""
    return [
        dict(r)
        for r in conn.execute(
            """
            SELECT g.sample_id, s.code sample_code, COUNT(*) official_rows
            FROM grade_certs g
            JOIN sample_seals s ON s.id = g.sample_id
            WHERE g.cert_kind='official' AND g.status='active'
            GROUP BY g.sample_id HAVING official_rows > 1
            ORDER BY g.sample_id
            """
        ).fetchall()
    ]


class SingleCertMutexBusy(Exception):
    """单证互斥争用信号：调用方 rollback 后在锁册持久化 contend 痕。"""

    def __init__(self, resource_key: str, reason: str):
        super().__init__(reason)
        self.resource_key = resource_key
        self.reason = reason


def guard_single_cert_mutex(conn: sqlite3.Connection, sample_id: int, holder: str) -> None:
    """oreassay-11 单证互斥：同封样正式证写路径占位。

    争用输方不写正式占；此处抛信号，由 grades_svc 回滚主事务后
    以独立短事务写 contend 痕（痕不被回滚带走，正式区零增）。
    """
    key = single_cert_key(sample_id)
    if not try_acquire(conn, key, holder, "单证互斥·正式品位证"):
        raise SingleCertMutexBusy(key, "同封样第二正式证争用拒写")


def require_moisture_locked(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM moisture_cuts WHERE lot_id=? AND status='locked' ORDER BY id DESC LIMIT 1",
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须先锁定扣湿系数方可回写交割吨位")
    return row


def require_official_grade(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT gc.* FROM grade_certs gc
        JOIN sample_seals ss ON ss.id = gc.sample_id
        WHERE ss.lot_id=? AND gc.cert_kind='official' AND gc.status='active'
        ORDER BY gc.id DESC LIMIT 1
        """,
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须有有效正式品位证方可交割")
    return row


def require_settle_posted(conn: sqlite3.Connection, lot_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM settle_tonnes WHERE lot_id=? AND status='posted' ORDER BY id DESC LIMIT 1",
        (lot_id,),
    ).fetchone()
    if not row:
        raise HTTPException(409, "须先回写交割吨位方可发运放行")
    return row


def guard_write_path(
    conn: sqlite3.Connection,
    resource_key: str,
    holder: str,
    *,
    mandatory: bool = True,
) -> None:
    """争用关键写路径时尝试持有化验台锁。"""
    if not try_acquire(conn, resource_key, holder, "写路径守卫"):
        if mandatory:
            raise HTTPException(409, f"写路径资源被占用：{resource_key}")