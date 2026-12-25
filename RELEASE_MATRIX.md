# 发布支持矩阵、迁移回退手册与合成演示剧本（Release Matrix）

- **版本** `v4.4.0`，参见[全流程验收记录](PRODUCT_AUDIT.md)。数据库结构和雷达分界版本未变。
- **规则注册表版本** `fp-rules-2026.12.24-v09`。旧版 `fp-rules-2026.12.21-v08` 的历史快照保留原分界，新生成的快照与雷达图共用项目线。
- **指标契约版本**：`fp-mc-2026.12.21-v1`
- **SQLite Schema 版本**：`4`（支持 `v1–v3` 自动备份无损升级）
- **证据截止日期** `2026-12-21`，雷达公开样本核验更新至 `2026-12-24`，本地合成产品验收更新至 `2026-12-25`

> [!IMPORTANT]
> 本文件所有外部声明严格区分四类验证状态：
> 1. **代码回归**：已由本机合成测试覆盖。
> 2. **真实设备一致性**：**待验证**（需授权脱敏 ForceDecks Hub 导出 + Windows 原始力曲线配对对账）。
> 3. **科学预测/临床效度**：**待验证**（未验证伤病预测、负荷保证或临床复出许可）。
> 4. **真实试点成效**：**待验证**（20–30 人 × 两轮现场试点尚未开展）。

---

## 1. 受支持设备、协议与指标契约矩阵

| 维度 | 当前受支持范围（本地/合成契约） | 真实设备验证状态 |
| --- | --- | --- |
| **输入入口** | ① 汇总 CSV / JSON（通道 A） ② 双板 1000 Hz 原始波形 CSV（通道 B） ③ 组测 ZIP / 索引 ④ `fd_style_long_csv_v1` 合成导出模板 ⑤ `vald_external_forcedecks_api` 模拟服务端契约 | ⑤ 未连接生产 API；④ 仅合成模板，待真实 Hub + Windows 导出对齐 |
| **首轮对齐协议** | 双脚叉腰无负重 CMJ（静立 ≥0.8 s，双板总力，冲量法与腾空法严格分列） | 代码回归通过；真实设备偏倚/Bland–Altman 一致性限待实测 |
| **扩展测试协议** | SJ（含预下沉质控）、30/45 cm DJ（FT/CT 与 JH/CT 分列）、IMTP（总力/净力显式声明 + 预拉校验）、10/5 连续跳、30 cm 单腿落地稳定 TTS、单腿 CMJ、等长髋/踝/肩 | 合成边界测试覆盖；各协议真实设备对照分批验证 |
| **冻结指标契约** | `cmj_h_imp_cm`、`cmj_h_ft_cm`、`cmj_rsi_mod_imp`、`cmj_rsi_mod_ft`、`cmj_ecc_range_stiffness_n_m`（原项目刚度）、`cmj_vald_stiffness_n_m`（VALD v2.0 定义）、50/100/150/200/250 ms 固定窗 RFD、净/毛冲量、带符号双侧侧差与 LSI | 见 `app/backend/metric_contracts.py`；数值一致性仅覆盖同输入确定性复算 |
| **不可比挂起键** | 测高方法、手位/协议、外负荷、质量口径、力口径（总/净）、箱高、设备型号、算法版本；未知协议与明确协议禁止混比 | 代码回归通过 |

---

## 2. SQLite Schema 迁移与回退方案

### 自动迁移（`v1 / v2 / v3 → v4`）
- 启动 `WorkbenchDB` 时若检测到旧库存在且低于 `SCHEMA_VERSION = 4`（或缺少 `pilot_review_records` / `pilot_enrollments` 等表），自动调用 `create_consistent_backup(tag="v<old>")` 生成页一致性 SQLite 备份文件（位于同目录 `<db>.bak-v<old>-<timestamp>`），再在 `BEGIN IMMEDIATE` 事务中执行增量 `CREATE TABLE IF NOT EXISTS` 与 `ALTER TABLE ADD COLUMN`。
- 兼容既有 `athletes`、`test_sessions`、`override_feedback` 记录；历史无快照记录自动标记 `has_snapshot=False`，不伪装成冻结快照。

### 数据库回退步骤
1. 停止工作台服务进程。
2. 定位迁移前生成的 `<db>.bak-v<old>-<timestamp>` 备份文件。
3. 使用 `WorkbenchDB.verify_backup_and_restore_roundtrip(backup_path, restore_target)` 校验备份完整性。
4. 将当前库移至安全备份路径，并将已校验的备份文件恢复为原路径后重启旧版程序。

### 代码版本回退
- 本地分支 `codex/vald-pilot-readiness` 按 P0 / P1 / P2 分批独立提交，可按提交哈希使用 `git revert <commit>` 或 `git checkout <baseline_commit>` 精确回退，不改写既有 Git 历史。

---

## 3. 第三方依赖与许可证清单

| 依赖 | 约束范围（`requirements-lock.txt`） | 本机验证版本（2026-12-21） | 许可证 |
| --- | --- | --- | --- |
| Python | 3.11 (Docker) / 3.12 / 3.14 | 3.14.7 | PSF License 2.0 |
| `numpy` | `>=1.26.4,<3.0.0` | 2.5.3 | BSD-3-Clause |
| `scipy` | `>=1.11.4,<2.0.0` | 1.18.0 | BSD-3-Clause |
| `Pillow` | `>=10.4.0,<13.0.0` | 12.3.0 | MIT-CMU / HPND |
| Node.js（仅前端/UI 测试） | `>=20` | v26.14.0 | MIT |
| PyInstaller（仅 Windows 打包机） | 可选构建依赖 | 未在本机执行 EXE 构建 | GPL-2.0 with Bootloader Exception |

---

## 4. 10 分钟合成数据技术演示剧本（面向 VALD / 机构对接）

> **演示声明**：全程使用**明确标注为虚构/合成**的样本与本机隔离演示库，不包含任何真实队员资料，不宣称已接入生产 VALD API 或已完成真实设备一致性验证。

1. **0:00–1:30 导入与预检**：在隔离测试库使用 `POST /api/v1/ingest/vendor_export`（先 `save_to_db=false` 预检再 `save_to_db=true` 导入）加载合成长表与 1000 Hz 波形，展示多试次显式选择（`selected_rep`）、跨租户歧义波形自动隔离（`WAVEFORM_BINDING_AMBIGUOUS`）及坏频率波形拒绝入库（`WAVEFORM_RATE_MISMATCH`）。
2. **1:30–3:30 选人/场次与断轴雷达**：打开「运动员整体分析」，查看合成队员的断轴比例雷达图（缺测不按 0 绘图、独立「未测项」标记、5 层参考线来源标识），切换历史场次验证「冻结快照 vs 当前规则重算」标识分离。
3. **3:30–6:00 核查异常试次**：切换至「状态波动与动作复核雷达」与「负荷与短板决策参谋 → 现场复核清单」，展示按“确认数据 / 复测试次 / 观察变化”三类优先级归类的待复核项，以及“硬件/质控原因”与“可能训练原因”分列展示和波形窗追溯。
4. **6:00–8:00 复测确认与撤销闭环**：对单条建议执行具名人工采纳、撤销（保留审计历史并回退待确认态），并录入独立「实际完成训练量」事件，强调 RTP 仅作恢复辅助而非临床复出许可。
5. **8:00–10:00 报告与去标识试点导出**：导出可打印 HTML / LaTeX 报告及只读离线网页，展示去标识化试点导出（仅含审核枚举代码、零自由文本/PII、含 Wilson/Kappa 95% CI 与入组总分母），明确列出下一步向 VALD 申请真实授权样本与 API 联调的清单。

---

## 5. 维护与权责边界

- **本地研究与试点部署**：推荐采用机构受控本机工作台或受控只读模式；对外公网仅允许 `FP_MODE=public_demo`（无真实队员库）。
- **项目维护与商务授权对接**：由项目负责人统一对接 VALD API License Agreement、区域路由、数据使用授权及品牌许可审批；任何生产凭据仅由授权运维人员通过环境变量或密钥库配置，禁止写入代码仓库。
