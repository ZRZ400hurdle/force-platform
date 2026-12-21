# 力台实时联合诊断 3.0 使用与交付

## 教练操作

1. 打开客户页后自动加载演示曲线并实时完成首次诊断。顶部下拉切换典型案例会直接重算，无任何次数限制，不接入外部大模型，全部基于确定性生物力学物理公式毫秒级解算。
2. 点「新建场次」，填写队员编号和本次场次编号。点空槽导入 CSV 或 JSON（原生兼容 UTF-8、UTF-16 与中文 Windows GBK/GB18030）。每个动作一个槽，左右单腿分开。相同动作替换需要确认。
3. 空槽导入、移除曲线、拖动竖线结束、方向键微调或还原标记，均按当前所有已测槽位**实时免费重算**。
4. 调整特征点时，拖动曲线上的竖线，或选择特征点后输入相对文件开头的毫秒数并按回车。标记聚集时可以使用方向键微调 1 个采样点，Shift 加方向键移动 10 个采样点。点击动作观察标签会切换到对应动作并标红时间区间，再次点击同一标签收起。
5. 绿、黄、红指当前已测项的训练筛查，灰色代表缺少依据。四个强弱条是定性档位，不代表百分位或伤病概率。红色时请先核对站位、力板归零、动作标准和重复测试，再由专业人员评估。单块总力曲线不会凭空分解成左右腿。
6. 多周期队员档案、17 张深度图表、参数沙盘、批量汇总导入和离线导出保留在科研工作台模式（`--research`）。

## 运行边界

- 本机独立客户页模式：
```powershell
$env:PYTHONPATH = "app"
python -m backend.server 18768
```
- 完整科研工作台与数据可视化模式（仅限本机回环）：`python -m backend.server 18769 --research`（正式新库默认空白；如需虚构演示样本附加 `--demo`）。Docker 镜像默认启动隔离的无状态公开演示模式 `FP_MODE=public_demo`。
- 独立客户页公开静态资源仅包含 `app/client/index.html`、`quick.css`、`quick.js` 和图标 `app/frontend/coach.ico`。服务器采用显式静态资源白名单，外部无法通过客户页或公开演示模式读取服务端源码或内部队员库。
- 对外公网反向代理部署 `public_demo` / `gateway` 时，建议将 `FP_ORIGIN` 设为明确 HTTPS 域名源；若在非回环地址运行 `local_research` 或 `production_readonly`，服务端强制校验非通配符 `FP_ORIGIN` 与 `≥16` 位 `FP_ACCESS_TOKEN`（通过 `Authorization: Bearer <token>` 或 `X-FP-Access-Token` 传递）。单次 JSON 请求体最大 32 MiB，组测归档解压上限 96 MiB。

## API 合约

所有接口均为本地/自有服务器确定性实时计算，**永久免费、不扣次数、无配额锁**：

| 方法与路径 | 输入及返回 |
| --- | --- |
| GET /api/v1/health | 返回版本、实例模式、引擎版本 |
| GET /api/v1/biomech/demos/1 | 1、2、3 三组原始曲线，可原样提交诊断 |
| POST /api/v1/biomech/prepare | 单条记录、`{"csv_text": "..."}` 或原生 `Content-Type: text/csv`，返回牛顿曲线与自动识别的特征点 |
| POST /api/v1/biomech/diagnose | 单条记录、包含 `records` 的联合会话或原生 `Content-Type: text/csv`，返回实时联合诊断结果 |
| POST /api/v1/diagnose | 客户页兼容路径；科研工作台模式下同时支持汇总标量无状态诊断 |

### 单条记录规范

- `slot` 可取 `DL-CMJ`、`SL-CMJ-L`、`SL-CMJ-R`、`SJ`、`DJ`、`10-HOP`、`IMTP`、`LANDING`（兼容 `CMJ`、`DJ30`、`10HOP`、`TTS-30` 等别名）。
- `fs` 单位 Hz，默认 1000，支持 100 到 5000。曲线为 `Fz`，或 `Fz_left` 和 `Fz_right`（兼容 `Fz_L / Fz_R`、`fz_l / fz_r`、`left_n / right_n`），单位 N，含体重总力、正值向上。支持 CSV 的 `time_s`、`time_ms`、`t_ms`、`t_s` 列自动推断采样率。
- `massKg`（兼容 CSV 内 `bw_kg`）为真实体重，可由起跳前或末段静站段自动估计；`dropCm`（兼容 CSV 内 `drop_cm`）为跌落高度，落地稳定默认 30 厘米。
- `markers` 为相对曲线第一点的绝对毫秒数，省略时自动识别，支持前端实时交互微调重算。

## 测试

从项目根目录运行 `python -m unittest discover -s tests -v` 和 `node --test tests/test_offline.js tests/test_views.js`。
