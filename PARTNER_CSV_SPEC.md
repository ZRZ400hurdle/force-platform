# 双板测力台（跃力维度）标准化 CSV 接口规范与字段说明

本文档对应工作台仓库 `sample_data/template_empty.csv`（空表头模板）与 `sample_data/sample_valid.csv`（含 7 大标准测试项目的完整有效力-时间流样例），供硬件平板端导出联调与字段核对使用。

## 组测文件与比值

桌面版可直接选择一个组测 ZIP，也可同时选择多份互补 CSV。接口为 `POST /api/v1/ingest/group`，JSON 请求提供 `files` 数组（每项有 `name` 和 `text`）或 `archive`（ZIP 的 Base64 文本），默认保存并去重。`save_to_db=false` 仅校验。请求和 ZIP 解压出的 CSV 总大小各限 96 MiB，最多 24 个 CSV 文件。单文件仍走 `/api/v1/ingest/csv`。

- 标准与扩展波形按队员和日期合并后对齐。索引按 `athlete_id`、`日期`、`test_type`、`trial_index`、`腿侧` 匹配。若提供文件名、开始时间、波形行数或左右板点数，会逐项核对。只有索引时需要同日参考体重。只导入波形时沿用本地质控。
- `原组测状态` 为「已采用」的 `原合格成绩` 用于主分析。合格备选与未计分试次留在明细。配有索引时，现场合格与本地波形判定分别记录，若静蹲跳判定不同会提示。未计分文件不能单独导入正式成绩。
- `diagnosis.csv_results.trials` 保留试次来源、原单位、原成绩、统一复算值、未计分原因和本地指标。`diagnosis.ratios` 给出各项比值的分子、分母和结果。仅按同一人、同一天的有效成对数值计算，缺少分母或分母非正时不计算。
- 主 EUR 取同协议、同测高方法（同为冲量法 `impulse` 或同为腾空法 `ft`）的双脚叉腰 CMJ / SJ。若 CMJ 与 SJ 测高方法不一致（`HEIGHT_METHOD_MISMATCH`）、任一未注明测高方法（`HEIGHT_METHOD_UNSPECIFIED`），或设备采用的 SJ 被本地波形检出起跳前预下沉冲突（`SJ_LOCAL_WAVEFORM_PREDIP_CONFLICT`），**正式 `eur` 自动置空挂起**，不跨方法强行配对；同口径波形统一复算值 `uniform_eur` / `eur_legacy_ref` 与设备原报告值 `eur_device_raw_ref` 独立单列供核对。
- 场次标识与同日多场隔离：支持传入 `source_org`（来源机构）、`external_session_id`（外部测评场次 ID）、`batch_id`（组测批次 ID）与 `session_time` / `test_time`（`HH:MM:SS`）。同一机构同一外部场次同内容重导保持幂等，同 ID 内容变更返回冲突提醒；无显式场次 ID 但同日早晚采集时间间隔 `≥ 180 分钟` 时自动拆分为独立场次并标记现场复核。
- 双侧制动冲量口径分离：总冲量侧差（`cmj_asym_ecc_gross_pct`，不扣除 `0.5 BW`，反映双板实际总受力分担）与净冲量侧差（`cmj_asym_ecc_net_pct`，各板扣除各自静站基线力）分开命名输出；不同口径不混填。
- 发力率口径分离：整段制动平均减速 RFD（`cmj_edrfd_n_s_kg`）与固定 `0–100 ms` 时间窗发力率（`cmj_ecc_rfd_100_n_s` / `cmj_ecc_rfd_100_kg`、`cmj_con_rfd_100_n_s` / `cmj_con_rfd_100_kg`、`imtp_rfd_100..250`）严格分列。固定时间窗仅在阶段实际持续时长达到完整窗口（如 `≥ 100 ms`）且无采样断流缺口时通过精确端点插值计算，绝不拿整段斜率或短窗外推代填。
- `SL_SJ` 为单腿静蹲跳，`SJA` 为双脚摆臂静蹲跳。`ASH_I_L`、`ASH_I_R` 表示人体侧别，允许两侧都使用同一块力板。原肩等长评分时间从该条波形首点起算，本地计算使用该原点之后的支撑力与峰力。30 cm 落地稳定时间统一转为毫秒。
- `POGO_FREE` 是自由次数直腿跳。剥离启动跳，按 `直腿跳现场选中序号` 选择完整反弹。现场 RSR、按 20 N 识别的逐跳腾空时间 / 触地时间均值、逐跳跳高（米）/ 触地时间（秒）均值分别记录。选中跳未全部匹配时只保留原评分，不代替跌落跳。
- 汇总表另支持 `sja_h_cm`、`sl_sj_l_h_cm`、`sl_sj_r_h_cm`、`ash_i_l_n`、`ash_i_r_n`、`pogo_free_rsr`。

## 1. 文件编码、分隔符与元数据容错规则

1. **字符编码**：原生支持 `UTF-8`、`UTF-8-BOM`（Windows / Excel 常见导出）、`GBK / GB18030` 及 `UTF-16`，无需人工转码。
2. **分隔符**：默认英文逗号 `,`（同时自动兼容制表符 `\t` 与英文分号 `;`）。
3. **注释与元数据头（可选）**：
   - 支持以 `# key: value` 或表头前 `key,value` 形式写入文件级元数据（如 `# athlete_id: ATH_01`、`# athlete_name: 张三`、`# is_prefiltered: true`）。
   - 支持**单文件单次试跳**（元数据写在文件名或头部注释中，数据区仅含时间与左右板垂直力列）与**单文件多试跳合并流**（每行携带 `athlete_id`、`test_type`、`trial_index` 等列，按试跳分组独立计时）。
   - 若文件内未显式提供元数据列，解析器自动从文件名兜底提取 `athlete_id/name`、`test_type`、`leg`、`trial_index` 与 `test_date`（例如 `ATH01_张三_单腿CMJ_右腿_02_20261216.csv`）。

## 2. 标准表头字段定义（对应 `template_empty.csv`）

| 字段名 | 兼容中英文别名示例 | 必填性 | 单位 / 枚举值 | 字段说明与硬件导出约定 |
| :--- | :--- | :--- | :--- | :--- |
| `athlete_id` | `编号`, `测试者编号`, `受试者编号`, `id` | 推荐必填 | 字符串 | 受试者唯一标识（若缺失则以 `athlete_name` 或文件名自动填充） |
| `athlete_name` | `测试者`, `受试者`, `姓名`, `name` | 推荐必填 | 字符串 | 受试者姓名（用于教练端看板展示） |
| `test_date` | `测试日期`, `日期`, `date` | 推荐必填 | `YYYY-MM-DD` | 测试日期（同日多试次共享参考体质量回填与体质量漂移质控） |
| `test_time` | `测试时间`, `time_of_day` | 可选 | `HH:MM:SS` | 单次试跳采集时刻（用于试次时间线回溯） |
| `test_type` | `项目`, `测试项目`, `动作类型` | 必填（列或文件名） | 枚举见第 3 节 | 标准项目代号或中文项目名（支持 `SJ`、`CMJ`、`CMJA`、`SL_CMJ`、`POGO`、`TTS`、`DJ` 及下文的等长项目） |
| `trial_index` | `项目内次序`, `次序`, `序号`, `试次` | 推荐必填 | 正整数 `1, 2, ...` | 同一受试者同项目内的试跳序号；若单文件内时间轴归零重置，解析器亦会自动切分新试次 |
| `leg` | `腿侧`, `测试腿`, `落地脚`, `side` | 单腿项目必填 | `L` / `R`（或 `左腿` / `右腿`） | 单腿测试对应的**人体解剖腿侧**（严禁由物理左右板写死推断，详见第 4 节） |
| `hand_position` | `手位`, `姿势`, `protocol` | 可选 | `叉腰` / `摆臂` (`akimbo` / `arms`) | 区分叉腰 `CMJ` 与自由摆臂 `CMJA` 的辅助字段 |
| `drop_cm` | `箱高`, `箱高(cm)`, `box_height_cm` | DJ / TTS 推荐 | 数值（默认 `30`） | 落台反跳（DJ）或单腿落地稳定性（TTS）的跳箱高度（单位 `cm`） |
| `bw_kg` | `参考体重`, `体质量(kg)`, `mass_kg` | 可选覆写 | 数值（`kg`） | 留空时由同日有效 `CMJ/SJ` 静站段自动标定并回填给 `DJ/TTS`；填写时作为显式参考体重覆写 |
| `is_prefiltered` | `已滤波`, `prefiltered` | 推荐（默认 `true`） | `true` / `false` | 平板端已完成“6点中值 + 一阶滤波”时保持 `true`，后端自动关闭强低通二次滤波以保护 RFD 与冲击峰值 |
| `time_left_s` | `左板时间(s)`, `t_left_s`（或共用 `time_s`） | 必填 | 秒 (`s`) | **物理左板独立采样时间轴**（每次试跳从 `0.0000` 起独立单调递增；亦兼容 `time_left_ms` 毫秒列） |
| `fz_left_n` | `左板垂直力(N)`, `左板力(N)`, `fz_l` | 必填 | 牛顿 (`N`) | **物理左板垂直地面反作用力**（向上受压为正，空载接近 `0 N`） |
| `time_right_s` | `右板时间(s)`, `t_right_s`（或共用 `time_s`） | 必填 | 秒 (`s`) | **物理右板独立采样时间轴**（若双板共用同一采样时钟，可只传一列 `time_s`） |
| `fz_right_n` | `右板垂直力(N)`, `右板力(N)`, `fz_r` | 必填 | 牛顿 (`N`) | **物理右板垂直地面反作用力**（向上受压为正，空载接近 `0 N`） |

## 3. 支持的 7 类标准测试项目枚举对照表

| 标准代号 (`test_type`) | 兼容中文 / 平板导出名称示例 | 默认手位 / 箱高 | 核心质控（QC）与动力学计分规则 |
| :--- | :--- | :--- | :--- |
| `SJ` | `叉腰静蹲跳`, `静蹲跳`, `Squat Jump` | 叉腰 | 离地前需连续 **≥ 0.8 s** 稳定静蹲基线（建议 1.2–1.5 s；低于 0.8 s 标记`静止起点不足`）；按预下沉位移与下行速度严格三档分级：`标准`（`VALID`，计入冲量法最佳与标准 EUR）、`轻微预下沉·仅参考`（`REFERENCE_ONLY`）、`明显预下沉`（`INVALID_FOR_SCORING`，冲量法跳高与标准 EUR 置空，仅保留原始曲线与腾空法供回看） |
| `CMJ` | `双腿CMJ`, `叉腰反向纵跳`, `反向纵跳` | 叉腰 | 自动分板归零并标定静站体重；输出冲量法（主口径）与腾空法（辅助口径 + 空中屈膝收腿检测）双跳高、与主跳高一致的 `RSI-mod`、分段 RFD（0-50/100/150ms）、静立重心分布及统一口径（`|L-R|/max(L,R)×100%`，与 `LSI` 严格互补）双侧不对称度（制动总冲量、制动独立峰力、蹬伸独立峰功率、推进总冲量） |
| `CMJA` | `摆臂CMJA`, `摆臂反向纵跳`, `CMJ-A` | 自由摆臂 | 同 `CMJ` 动力学口径；与同日最佳有效 `CMJ` 联算**摆臂增益** `CMJA - CMJ (cm)` 及 `(CMJA - CMJ) / CMJ × 100%` |
| `SL_CMJ` | `单腿CMJ`, `左腿CMJ`, `右腿CMJ` | 叉腰 + 必填 `leg` | 自动识别物理受力活跃板（允许左右腿均在**物理左板**完成测试），结合 `leg` 标签绑定左/右腿成绩，计算高度对称指数 `LSI` 与双侧不对称度；仅在有效起跳-落地动作窗内检测非测试板误触借力（放过上板准备与下板离场），动作中误触降级为 `REFERENCE_ONLY` |
| `POGO` | `连续5跳`, `连续五跳`, `Pogo`, `连续10跳` | 叉腰 | 自动**剥离第 1 次启动跳**不计入反弹次数；拦截 `< 40 ms` 伪腾空低力段；拦截腾空 `> 1000 ms` 或高度异常偏离组内中位数的失真跳不计入最佳值；输出 `RSI_JH`、`FT/GCT` 与触地总冲量双侧不对称度 |
| `TTS` | `单腿落地稳定性`, `单腿落地稳定`, `TTS` | 叉腰 + `30 cm` + `leg` | 自动回填同日有效 `CMJ/SJ` 静站参考体重 $BW_{\text{ref}}$；采用抗毛刺包络，以测试脚活跃板连续 **`0.50 s`** 保持在 $BW_{\text{ref}} \pm 5\%$ 区间判定稳定时间；判稳前再次离板（`< 20 N`）严格拦截为`判稳前再次离板，未取得稳定时间`；站稳确认后双脚下板不误判 |
| `DJ` | `30cm落台反跳`, `落台反跳`, `跳深`, `DJ30` | 叉腰 + `30 cm` | 主跳高与 `RSI` 一律采用**腾空时间法**（规避下箱跨步/提前屈膝导致的实际下落高度偏差）；自动回填同日静站参考体重并输出理论箱高冲量估算与偏差提醒、`FT/GCT` 及触地总冲量双侧不对称度；识别到额外跳跃或离台返回自动拦截为未计分 |

## 4. 硬件-算法关键对接契约

1. **双板时间轴左板基准对齐与丢包精确积分**：
   - 当左右板采样点数不等或存在微秒/毫秒级时钟偏移时，系统严格以**物理左板时间轴 `time_left_s` 为主基准**，将右板线性插值对齐至左板采样时刻，并**仅在左右板均有有效数值的交集时间窗 `[max(t_L0, t_R0), min(t_L_end, t_R_end)]` 内计算合力** `F_total = F_left + F_right`（中间若有无线丢包断流亦自动剔除交集外点，绝不外推补零，并全程基于真实时间戳 `t_s` 做精确计时与梯形积分）。
2. **分板独立自动归零与禁止二次强低通滤波**：
   - 动态跳跃/落地试次在腾空或空板稳态段自动检测并**分板独立扣除小零偏与反号零偏**（`±1.5 N ~ ±65 N`），保障平价应变片双板的体质量与左右对称精度；等长试次保留真实支撑起始力不做空载归零。
   - 平板端导出经“6点中值 + 一阶滤波”处理的数据时，`is_prefiltered` 默认开启（`true`），工作台不再叠加巴特沃斯低通二次滤波，避免时间轴相位偏移及削平 0-50/100/150ms RFD 与落地冲击峰值。
3. **统一不对称公式与物理通道解耦**：
   - 全系统统一采用最大值分母口径：`差异率 = |L - R| / max(L, R) × 100%`，`对称率 LSI = min(L, R) / max(L, R) × 100%`，严格满足 `LSI + 差异率 = 100%`；双板制动与推进不对称度均基于各板总冲量（不硬减 `0.5 BW`）。
   - 现场实测中，`SL_CMJ` / `SL_SJ` 常出现受试者左右腿均站在**物理左板**起跳，而 `TTS` 为左脚落左板、右脚落右板。因此平板端导出单腿项目时，请在 `leg` 列（或项目名如 `单腿CMJ-右腿`）明确写入测试腿侧 `L` / `R`；算法端会自动检测实际承载受力的活跃板，绝不硬编码“右腿 = 右板”。
4. **缺失与未计分严格置空（Null 契约）**：
   - 所有被 QC 拦截的试次或因阶段时长不足（如推进阶段 `< 150 ms` 时的 `0-150ms RFD`）、缺测项目（如 `SJ` 全部明显预下沉时的标准 `EUR`）均严格输出 `null`（前端展示为 `—`），绝不补 `0`，也不会触发 `NaN` 崩溃或误判为“弹性利用率极低”。

## 运动员整体分析接口

[汇总 CSV 模板](sample_data/athlete_overview.csv) 可直接试用。手工录入、`POST /api/v1/ingest/summary`、汇总 CSV 和 `POST /api/v1/diagnose` 使用相同字段。`GET /api/v1/meta` 的 `overview_fields` 说明扩展输入。详情及试算中的 `diagnosis.overview.ability` 固定八项，`warning` 固定四项，包含成绩、单位、来源、计算说明和默认参考线。`extra_ability`、`extra_warning` 分别提供 13、3 个可选轴。适用轴的 `comparisons` 提供具名样本及双界值。缺测在 API 中保留为空，绘图断轴。有效的零值按实测定位。详见[雷达分界与测法](STANDARDS.md#运动员整体分析雷达图)。

| 输入字段 | 使用约定 |
| --- | --- |
| `imtp_pf_bw` 或 `imtp_pf_n` | 双腿等长拉力，BW 或 N。沿用原净力转换开关 |
| `dj30_rsi_jh` | 30 cm 跌落跳的跳高 / 触地时间，单位 m/s。可从跳高、腾空与触地数据计算。只有时间比时使用 `dj30_rsi_ft` |
| `cmj_h_cm`、`sj_h_cm`、`reported_eur` | 按两种跳高自行计算。单传 reported_eur 仅保留设备值，不生成主 EUR |
| `hip_ext_iso_bw` 或 `hip_ext_iso_n`、`hip_system_weight_n` | 桥式髋伸峰值和起始支撑力，起始支撑力单位 N |
| `ankle_ext_iso_bw` 或 `ankle_ext_iso_n` | 跑姿踝伸峰值。髋、踝以所报 BW 或 N 优先，历史复出数据按 N/kg 除以 9.81 换算。两侧都有时取低侧 |
| `prone_press_peak_n` | 俯卧单臂 I 位手压，单位 N，填已扣除手臂静置重量的净峰值 |
| `sl_cmj_l_h_cm`、`sl_cmj_r_h_cm` | 分别为左、右单腿 CMJ 跳高。计算单脚 / 双脚比和单腿左右对称率。仅有报告时用 `sl_dl_cmj_pct`、`sl_cmj_lsi_pct` |
| `tts_l_ms`、`tts_r_ms` | 单腿 30 cm 落地稳定时间。可传汇总 `tts_30_ms`。保留有效侧，双侧取较慢值 |
| `sl_imtp_l_n`、`sl_imtp_r_n` | 左右腿分别测试的总峰值力，也可填同名 `_bw` 后缀或对称率 `sl_imtp_lsi_pct` |
| `cmj_pf_l_n`、`cmj_pf_r_n` | 同次双脚 CMJ 向心阶段各板独立峰值，也可填同名 `_bw` 后缀或对称率 `cmj_pf_lsi_pct`。有原始波形时自动提取。历史曲线估算会单独注明 |

三个对称率均为较低值除以较高值，再乘 100。填 92 表示 92%。两侧原值优先，不能用向心冲量差、功率差或制动峰值代填。BW 表示力除以运动员体重力，N 与 BW 同时出现时检查一致性。

### 双板等长波形

`POST /api/v1/ingest/partner_csv` 与批量 CSV 支持以下 `test_type`。同一运动员、同一日期可在一个文件中提交多个项目。`leg` 用 L/R 标记实际测试侧。同类有效重复取最高峰，单腿 IMTP 左右分开取。若同日没有可用静站体重，必须提供 `bw_kg`。力台事先归零，至少保留 0.4 秒安静起始段再发力。持续至少 40 ms 且超过起始力加上 15 N 或五倍噪声标准差中较大值的信号段才用于取峰。此处为工作台的信号筛选规则。

| 代号 | 结果 |
| --- | --- |
| `IMTP` | 双腿总峰值力 |
| `SL_IMTP` | 单腿测试峰值。明确标注腿侧，未注明时尝试用活跃板判断。误触或无法辨别时剔除 |
| `HIP_ISO` | 髋伸总峰值力及起始桥式支撑力 |
| `ANKLE_ISO` | 踝伸总峰值力 |
| `ASH_I` | 俯卧单臂手压净峰值力，扣除静置段中位力 |

单次数字波形也可经 `POST /api/v1/ingest/waveform` 发送 JSON。提供 `test_type`、`fz_l`、`fz_r`、`fs` 和 `bw_kg`，单腿测试附 `leg`。默认预览，`waveform.extracted_metrics` 返回计算结果。保存至已有运动员时传 `athlete_id` 和 `save_to_session=true`，保存为独立汇总场次，不覆盖历史。需要将两个单腿试次合并计算比值时，请使用同日双板 CSV 或在一行汇总记录中传入两侧成绩。

## 第三方长表导出适配（P2-12）

> 状态：**未用真实导出验证（仅本地合成样本）**。`validation_status=synthetic_only_not_validated_with_real_export`，`production_api_status=not_connected`。真实租户授权、厂商 API 联调与生产部署另列，未在本仓库实施。

- 接口：`POST /api/v1/ingest/vendor_export`，JSON `{"files": [{"name", "text"}], "save_to_db": true, "default_tz": "+08:00"}`。`save_to_db=false` 只做解析与脏数据校验，不写库。公开演示模式返回 404，只读模式拒绝写入（403）。
- 模块：`app/backend/vendor_export_adapter.py`（`parse_export`、`field_catalog`、`deidentified_records`）；合成样例 `sample_data/synthetic_vendor_export_fd_style.csv`。
- 单一模板 `fd_style_long_csv_v1`：每行一个（测试、试次、重复、侧别、指标）。必需列 `tenant_id, profile_id, test_id, test_type, recorded_utc, metric_id, value, unit`；可选列 `source_system, group_name, profile_name, sex, session_id, trial_id, repetition, result_limb, action_limb, plate_side, recorded_tz, scale, force_caliber, modified_utc`。
- 三层输入：`trial_id` 为空的测试级汇总、带 `trial_id` 的试次结果、以 `# fp_waveform_v1` 开头的原始波形文件。只有声明 `sample_rate_hz` 与通道定义的波形才启用波形质控；只有概要指标时返回 `NO_RAW_WAVEFORM`，不生成任何“实测”曲线。多个试次且无测试级汇总时不自动取均值或最佳值（`TRIAL_SELECTION_REQUIRED`）。
- 身份：`athlete_id = source_system:tenant_id:profile_id`，`source_org = source_system:tenant_id`，外部场次编号在来源机构范围内幂等；同名不同编号的队员分开建档，不用姓名或日期替代外部唯一标识。多个动作测试归入同一场次：优先 `session_id`，缺失时按本地日期合并，同日间隔超过 3 小时拆分并标记 `SAME_DAY_AMBIGUOUS_SESSIONS`。
- 单位与缩放：先乘 `scale`，再按单位族换算一次（cm/m/mm/in、ms/s、kg/lb、N/kN/lbf、%），输出到带单位后缀的标准字段（如 `cmj_h_imp_cm`、`cmj_ttt_ms`、`imtp_pf_n`），下游不会再次按量级猜测。
- 力值口径：`force_caliber=net` 按同场次体重 ×9.81 加回一次（80 kg、净力 2000 N → 2784.8 N）；`total/gross` 不再加体重；空白或其他值不进入计算并提示 `FORCE_CALIBER_UNKNOWN`，不按品牌或来源系统猜测。输出负载固定 `imtp_is_net_force=false`，避免二次加体重。分侧 CMJ 峰值力只接受明确的总力。
- 侧别：`result_limb`（结果侧）、`action_limb`（单腿动作执行腿，决定 `sl_cmj_l/r_h_cm`）、`plate_side`（物理板侧，仅记录）分别保存。左右侧与每个重复序号的原始行全部保留。
- 缺测与零值：空白为缺测（`VALUE_MISSING`），`0` 保留为零值；只允许正数的指标遇 0 时原值保留、不进入计算（`ZERO_INVALID_FOR_METRIC`）；厂商侧差 0.0% 为有效值，并标注 `VENDOR_ASYM_METHOD_UNVERIFIED`（与本地波形复算侧差不可互换）。
- 测高方法：冲量法、腾空法分别进入 `cmj_h_imp_cm` / `cmj_h_ft_cm`，SJ 带 `sj_height_method`。混合方法由既有 EUR 配对规则挂起正式比值。
- 时区：`recorded_utc` + `recorded_tz`（`+08:00` 或 IANA 名）换算本地日期；缺失时按 UTC 并提示 `TIMEZONE_UNKNOWN`，或按调用方 `default_tz` 换算并提示 `TIMEZONE_ASSUMED`。
- 重复与更新：同一导入内完全重复的行跳过；同一结果键更新标识更新时保留最新版本并列出旧版本；更新标识相同但内容不同时整项不采用。入库层同一外部场次再次导入相同内容为幂等重复，内容变化返回 `revision_conflict`，原记录不被覆盖。
- 未映射指标：原始键与数值保留，提示 `UNKNOWN_METRIC_RETAINED`，不进入标准化计算。
- 脱敏：`deidentified_records(parsed, salt)` 以 HMAC 假名替换机构、队员、测试、试次编号，不含姓名、联系方式、性别与波形。

## 试点评估导出（P2-13）

- `POST /api/v1/pilot/review`：记录 `pilot_id, athlete_id, session_id, arm(baseline_workflow|assisted_workflow), reviewer_role(coach_a|coach_b|adjudicator), sample_frame(alerted|full_sample|spot_check_unalerted), review_started_at, review_ended_at, needs_review, conclusion_code, reason_codes, retest_performed, retest_linked_trial_index`。校验场次归属，结束时间不得早于开始时间。数据库 schema v3 新增 `pilot_review_records`，增量迁移前自动做 SQLite 一致性备份。
- `POST /api/v1/pilot/export`：`{"pilot_id", "salt"}`，本地生成去标识化评估包（`app/backend/pilot_eval.py`）。不自动上传，不含姓名、号码、队名、联系方式、原始负载与波形；自由文本理由会替换本人姓名、编号、号码、队名及电话/邮箱。
- 指标：每 20 人复核耗时、报警场次与条目、真阳性、误报、漏报（仅在复核了未报警样本时计算，否则 `not_estimable`；部分抽查标记 `spot_check_sample_only`）、PPV、整体判断正确率、灵敏度、教练采纳率与已处理率（与正确率分开）、两位教练一致率与 Cohen κ、缺失计数及全部分母。
- “复核时间下降 30%”只作可选观察目标（`is_claim=false`），20–30 人两轮试点仅为可行性评估（`evidence_level=feasibility_only`）。
