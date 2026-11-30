# 矿样化验封批台（oreassay）

## 领域

- **所属领域**：其它垂类行业
- **子方向**：矿业资源化验交割
- **产品名**：矿样化验封批台

## 业务骨架（一句话）

矿批取样后须先封样冻结，才能出具正式品位证并回写交割吨位；未封样则正式品位证与交割吨位零增；扣湿锁定后才能发运放行。

## H3 写路径备择（出题用）

1. **封样→品位证**：未封样整笔拒写正式证 vs 只落影子品位草案待封样后原子升正  
2. **扣湿→交割吨**：缺扣湿锁整笔拒写交割吨 vs 影子吨位草案  
3. **退样复检**：同事务作废正式证并开复检 vs 影子作废草案  

## 技术栈

FastAPI + Vue3 CDN SPA + SQLite，单服务 Docker 交付。

## 本地开发

```powershell
cd projects/21-oreassay
pip install -r requirements.txt
$env:PYTHONPATH="backend"
python -m uvicorn app:app --app-dir backend --reload --port 8000
```

浏览器打开 `http://127.0.0.1:12221/`。

## 测试

```powershell
cd projects/21-oreassay
$env:PYTHONPATH="backend"
python -m pytest
```

## Docker 一键起

```powershell
cd projects/21-oreassay
docker compose up -d --build
```

- 服务名：`oreassay`
- 端口：`12240:8000`
- 健康检查：`GET /api/health`

## 登录账号

| 用户 | 密码 | 角色 |
|------|------|------|
| admin | admin123 | 主任 |
| assayer | assay123 | 化验员 |
| viewer | viewer123 | 只读 |

## 后端模块

`auth`, `db`, `models`, `locks`, `policies`, `mine_svc`, `lots_svc`, `samples_svc`, `assays_svc`, `grades_svc`, `moisture_svc`, `settle_svc`, `rejects_svc`, `ship_svc`, `labs_svc`, `dashboard_svc`, `history_svc`, `audit_svc`, `stubs_svc`

## 前端视图

总览、矿山、矿批、封样、化验、品位证、扣湿、交割吨、退样复检、发运、化验台、沿革、空桩

## 主表

mines, ore_lots, sample_seals, assay_runs, grade_certs, moisture_cuts, settle_tonnes, reject_reasays, ship_releases, lab_benches, audit_logs, lock_events, change_history

## 空桩（501）

- `satellite_grade_bridge` 卫星快检品位桥
- `customs_manifest_bridge` 海关舱单桥

## 行数自检

```powershell
python scripts/count_loc.py
```

业务源码（py+js+html+css，不含 scripts/vendor）须 ≥3000 行。

## oreassay-11 单证双行闸案（主链路：同封样禁止两行正式品位证）

- **编号**：oreassay-11 · 案签「单证双行闸案」 · 子方向：铁精扣湿交割
- **铁律**：一启封样仅一正式品位证；化验主管禁止双行入库，第二行须拒写并审计。
- **甲路径（整笔拒写）**：同封样第二张正式证请求整笔拒写，证册正式行零增回滚，落 `grade.official.deny` 审计痕。
- **乙路径（影子草案→原子升正）**：第二证意图只落影子草案（`POST /api/grades/shadow`），正式证区零改；裁决后 `POST /api/grades/shadow/{id}/promote` 原子升正（同一行 shadow→official，不增证册行），已有有效正式证时升正拒写。
- **并发争用**：占位键前缀「单证互斥」（`单证互斥:sample:{sample_id}`），争用输方不写正式占，痕在锁册 `lock_events`（acquire/release/contend）。
- **地址级兜底**：部分唯一索引 `idx_grade_certs_single_official ON grade_certs(sample_id) WHERE cert_kind='official' AND status='active'`，影子与作废证不占名额；建库前联检存量双正式行。
- **审计专席**：`GET /api/audit/single-cert-guard` 只核证册单行拒双证（违例、拒写痕、锁册痕、索引在册）。
- **总览防假绿**：影子草案单列 `shadow_grade_drafts`，双正式违例经 `single_cert_violations` / `single_cert_integrity_ok` 显式报红，不把双证当齐套。
- **三轨测光**：`tests/feat_dual_grade_write.py`（甲）、`tests/feat_dual_grade_mirage.py`（乙）、`tests/feat_dual_grade_race.py`（并发+索引）；双会话压测脚本 `scripts/race_dual_grade_seal.py`（`python -I scripts/race_dual_grade_seal.py`）。
- **收工五页**：品位证页、封样页、化验页、总览页、矿批页均显单证闸状态；登录账号与会话机制不变。