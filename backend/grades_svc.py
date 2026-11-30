"""品位证出具。

oreassay-11 单证双行闸案（主链路：同封样禁止两行正式品位证）：
- 甲路径：同封样第二张正式证整笔拒写，证册正式行零增回滚并审计；
- 乙路径：第二证意图只落影子草案（/shadow），裁决后经 /shadow/{id}/promote
  原子升正；已有有效正式证时升正拒写，正式证区零改。
两条路径口径不混用；证册单行由部分唯一索引 + 单证互斥锁双保险。
"""
from __future__ import annotations

import os
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, record_change, row_to_dict
from locks import persist_contention, release, single_cert_key
from policies import (
    SingleCertMutexBusy,
    count_official_certs,
    count_official_for_sample,
    guard_single_cert_mutex,
)

router = APIRouter(prefix="/api/grades", tags=["grades"])


class GradeBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    sample_id: int
    assay_run_id: int
    cu_grade: float = 0
    fe_grade: float = 0
    au_grade: float = 0
    note: str = ""


class _SingleCertDeny(Exception):
    """证册单行拒写信号：携带审计要素，rollback 后由统一出口持久化审计痕。"""

    def __init__(self, target: str, sample_id: int, reason: str, status_msg: str):
        super().__init__(status_msg)
        self.target = target
        self.sample_id = sample_id
        self.reason = reason
        self.status_msg = status_msg


def _deny(target: str, sample_id: int, reason: str, status_msg: str) -> "_SingleCertDeny":
    return _SingleCertDeny(target, sample_id, reason, status_msg)


def _persist_deny(exc: "_SingleCertDeny", actor: str) -> None:
    """主事务已回滚，独立短事务落拒写审计痕 + 锁册 contend 痕（正式区零改，痕不丢）。"""
    with connect() as trace:
        audit(
            trace,
            actor,
            "grade.official.deny",
            exc.target,
            f"sample {exc.sample_id} {exc.reason}",
        )
        # 痕在锁册：单行铁律拒写同样按「单证互斥」键登记争用输方
        trace.execute(
            "INSERT INTO lock_events(code,resource_key,holder,action,reason,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (
                f"LKC-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(2).hex()}",
                single_cert_key(exc.sample_id),
                actor,
                "contend",
                exc.reason,
                time.time(),
            ),
        )
        trace.commit()


@router.get("")
def list_grades(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute(
            "SELECT g.*, s.code sample_code FROM grade_certs g "
            "JOIN sample_seals s ON s.id=g.sample_id ORDER BY g.id DESC"
        ).fetchall()
        out = []
        for r in rows:
            d = row_to_dict(r)
            d["official_active_count"] = count_official_for_sample(conn, d["sample_id"])
            out.append(d)
        return out


@router.get("/{cert_id}")
def get_grade(cert_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM grade_certs WHERE id=?", (cert_id,)).fetchone()
        if not row:
            raise HTTPException(404, "品位证不存在")
        return row_to_dict(row)


@router.post("/official")
def issue_grade_cert(body: GradeBody, user=Depends(require_roles("assayer", "admin"))):
    """甲路径：一启封样仅一正式证，第二正式证整笔拒写、正式行零增回滚。"""
    actor = user["username"]
    conn = connect()
    try:
        # IMMEDIATE 让同库并发写在入口串行，争用双抢不会同时进入判定区
        conn.execute("BEGIN IMMEDIATE")
        sample = conn.execute("SELECT * FROM sample_seals WHERE id=?", (body.sample_id,)).fetchone()
        if not sample:
            raise HTTPException(404, "矿样不存在")
        before = count_official_certs(conn)
        if sample["status"] != "sealed":
            if count_official_certs(conn) != before:
                raise HTTPException(500, "正式证计数异常")
            raise HTTPException(409, "须先封样冻结方可出具正式品位证")
        assay = conn.execute("SELECT * FROM assay_runs WHERE id=?", (body.assay_run_id,)).fetchone()
        if not assay or assay["sample_id"] != body.sample_id:
            raise HTTPException(404, "化验单与样品不匹配")
        if assay["status"] != "completed":
            raise HTTPException(409, "化验未完成")
        if conn.execute("SELECT id FROM grade_certs WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "证号重复")

        # 证册单行铁律先判：同封样已有有效正式证 → 整笔拒写，审计痕 rollback 后补落
        if count_official_for_sample(conn, body.sample_id) > 0:
            raise _deny(
                body.code,
                body.sample_id,
                "同封样禁止两行正式品位证",
                "同封样禁止两行正式品位证，证册当班只容一行正式",
            )

        # 单证互斥占位只兜并发双抢：同持者重入放行，输方锁册留 contend 痕不持正式占
        guard_single_cert_mutex(conn, body.sample_id, actor)

        cu = body.cu_grade if body.cu_grade else (assay["cu_pct"] or 0)
        fe = body.fe_grade if body.fe_grade else (assay["fe_pct"] or 0)
        au = body.au_grade if body.au_grade else (assay["au_gpt"] or 0)
        try:
            cur = conn.execute(
                "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,fe_grade,au_grade,"
                "issued_at,issued_by,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    body.code,
                    body.sample_id,
                    body.assay_run_id,
                    "official",
                    "active",
                    cu,
                    fe,
                    au,
                    time.time(),
                    actor,
                    body.note,
                ),
            )
        except sqlite3.IntegrityError:
            # 地址级唯一索引兜底：双正式行在库层被拒
            raise _deny(
                body.code,
                body.sample_id,
                "唯一索引拦截双正式行",
                "同封样禁止两行正式品位证（证册唯一索引拦截）",
            )
        cid = cur.lastrowid
        after = count_official_certs(conn)
        if after != before + 1:
            raise HTTPException(500, "正式证写入失败")
        audit(conn, actor, "grade.official", body.code, f"Cu {cu}%")
        record_change(conn, "grade_certs", cid, "cert_kind", "", "official", actor)
        # 短临界区：正式证落定即释放单证互斥，单行事实由部分唯一索引长期兜底
        release(conn, single_cert_key(body.sample_id), actor)
        conn.commit()
        return get_grade(cid, user)
    except _SingleCertDeny as exc:
        conn.rollback()
        _persist_deny(exc, actor)
        raise HTTPException(409, exc.status_msg)
    except SingleCertMutexBusy as exc:
        conn.rollback()
        persist_contention(exc.resource_key, actor, exc.reason)
        raise HTTPException(409, "同封样禁止两行正式品位证，单证互斥占位中")
    except HTTPException:
        conn.rollback()
        raise
    except sqlite3.OperationalError as exc:
        conn.rollback()
        if "locked" in str(exc).lower():
            # 串行化争用输方：主事务已回滚，独立短事务在锁册留痕，未写任何正式占
            persist_contention(
                single_cert_key(body.sample_id), actor, "单证互斥·写事务排队超时拒写"
            )
            raise HTTPException(409, "单证互斥争用繁忙，请重试（正式证区零改）")
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@router.post("/shadow")
def draft_shadow_grade(body: GradeBody, user=Depends(require_roles("assayer", "admin"))):
    """乙路径：影子草案允许未封样录入，不占正式名额、不计正式交割口径。"""
    with connect() as conn:
        if conn.execute("SELECT id FROM grade_certs WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "证号重复")
        cur = conn.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,cu_grade,fe_grade,au_grade,"
            "issued_at,issued_by,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                body.code,
                body.sample_id,
                body.assay_run_id,
                "shadow",
                "active",
                body.cu_grade,
                body.fe_grade,
                body.au_grade,
                time.time(),
                user["username"],
                body.note,
            ),
        )
        conn.commit()
        return get_grade(cur.lastrowid, user)


@router.post("/shadow/{cert_id}/promote")
def promote_shadow_grade(cert_id: int, user=Depends(require_roles("assayer", "admin"))):
    """乙路径原子升正：同一行 shadow→official，正式证区零增行；已有正式证则拒写。"""
    actor = user["username"]
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cert = conn.execute("SELECT * FROM grade_certs WHERE id=?", (cert_id,)).fetchone()
        if not cert:
            raise HTTPException(404, "影子品位草案不存在")
        if cert["cert_kind"] != "shadow" or cert["status"] != "active":
            raise HTTPException(409, "仅活动影子草案可原子升正")
        sample = conn.execute("SELECT * FROM sample_seals WHERE id=?", (cert["sample_id"],)).fetchone()
        if not sample:
            raise HTTPException(404, "矿样不存在")
        if sample["status"] != "sealed":
            raise HTTPException(409, "须先封样冻结方可升正正式品位证")

        # 单行铁律先判：已有有效正式证则影子升正拒写，正式证区零改
        if count_official_for_sample(conn, cert["sample_id"]) > 0:
            raise _deny(
                cert["code"],
                cert["sample_id"],
                "影子升正被单行铁律拒写",
                "同封样已有正式品位证，影子草案升正拒写，正式证区零改",
            )

        # 互斥只兜并发：同持者重入放行，争用输方锁册留痕
        guard_single_cert_mutex(conn, cert["sample_id"], actor)

        try:
            conn.execute(
                "UPDATE grade_certs SET cert_kind='official', issued_at=?, issued_by=? WHERE id=?",
                (time.time(), actor, cert_id),
            )
        except sqlite3.IntegrityError:
            raise _deny(
                cert["code"],
                cert["sample_id"],
                "升正撞唯一索引",
                "同封样禁止两行正式品位证（证册唯一索引拦截）",
            )
        audit(conn, actor, "grade.shadow.promote", cert["code"], f"sample {cert['sample_id']} 原子升正")
        record_change(conn, "grade_certs", cert_id, "cert_kind", "shadow", "official", actor)
        release(conn, single_cert_key(cert["sample_id"]), actor)
        conn.commit()
        return get_grade(cert_id, user)
    except _SingleCertDeny as exc:
        conn.rollback()
        _persist_deny(exc, actor)
        raise HTTPException(409, exc.status_msg)
    except SingleCertMutexBusy as exc:
        conn.rollback()
        persist_contention(exc.resource_key, actor, exc.reason)
        raise HTTPException(409, "同封样禁止两行正式品位证，单证互斥占位中")
    except HTTPException:
        conn.rollback()
        raise
    except sqlite3.OperationalError as exc:
        conn.rollback()
        if "locked" in str(exc).lower():
            # 升正争用输方锁册留痕；cert 未及读出时仅按占位键留痕
            trace_sample = locals().get("cert", {"sample_id": 0})["sample_id"]
            persist_contention(
                single_cert_key(trace_sample), actor, "单证互斥·影子升正排队超时拒写"
            )
            raise HTTPException(409, "单证互斥争用繁忙，请重试（正式证区零改）")
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
