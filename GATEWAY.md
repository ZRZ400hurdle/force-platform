# 力台联合诊断 3.0 使用与交付

## 教练操作

1. 双击「力台数据解读工作台.lnk」进入客户页。首次打开只显示演示曲线，点击「诊断本次」使用 1 次额度。顶部下拉选择案例会直接诊断。没有真实队员数据参与演示。
2. 点「新建场次」，填写队员编号和这一次的场次编号。点空槽导入 CSV 或 JSON。每个动作一个槽，左右单腿分开。相同动作替换需要确认。打开演示会替换当前槽位，刷新页面会丢弃暂存曲线，请保留原始文件。
3. 空槽导入、移除后仍有记录、拖动结束或还原标记，会按当前所有槽位重算。手动连续调整合并到停止约 450 毫秒后提交。**每次成功提交扣 1 次，不按槽位数收费。** 仅点已测槽位、切换左右曲线、点标签定位和查余额均免费。提交期间的新修改在本次请求完成后再算，旧报告不会覆盖新状态。
4. 需要调整特征点时，拖动曲线上的竖线，或选择特征点后输入相对文件开头的毫秒数并按回车。标记聚集时可以使用方向键微调一个采样点，Shift 加方向键移动十个点。点击动作观察标签会切换到对应动作，标红时间区间。再次点击同一标签可收起。
5. 绿、黄、红指当前已测项的训练筛查。灰色代表缺少依据。四个强弱条是定性档位，不代表百分位或伤病概率。红色时请先核对站位、力板归零、动作标准和重复测试，再由专业人员评估。单块总力曲线不会凭空分解成左右腿。
6. 余额不超过 5 次时显示橙色。最后一次诊断成功后余额归零，卡片立即锁定，后续诊断和查额度返回 402。曲线和标记仍可操作。通过管理授权或卡片内输入框更换授权码，留空则查原码。刷新不自动消费新额度。
7. 原有队员档案、旧图表、参数沙盘、手动录入和离线导出保留在「科研工作台.lnk」。客户页不接入历史档案。已下载的静态报告和先前运行的旧进程不能被新网关追溯撤销，不要将其作为商业客户端分发。

## 运行边界

- 默认在本机启动，在项目根目录的 PowerShell 可执行以下命令。端口可按需调整。快捷方式会优先查找相同版本、相同模式的本机服务，找不到时避开已被占用的端口。
```powershell
$env:PYTHONPATH = "app"
python -m backend.server 18768
```
- 内部科研站另行使用 `python -m backend.server 18769 --research`。只在内部电脑使用此参数。正式客户服务不启用它。科研站原有独立科研分析、统计和档案功能不属于客户授权产品。两个站的付费诊断路由共享同一个授权库。
- 交付客户的静态资源仅为 `app/client/index.html`、`quick.css`、`quick.js` 和图标 `app/frontend/coach.ico`。服务器使用明确的静态资源允许列表。不要直接发布项目根目录、app/frontend、原版离线 HTML、数据库、脚本、快捷方式或 Python 源码。
- 本机联调能验证前后端分离、扣次和锁定。能控制主机和数据库的人也能修改本机服务。正式商业使用时把 Python 服务和授权库留在自有服务器，浏览器只访问 HTTPS 域名。不要把服务端交给终端。当前版本没有向外网发布数据。
- 建议单台主机、单个持久化 SQLite 文件。正式运行时使用独立运行账号，确保 data 可写且持久。多台主机不能各存一份额度，应接入统一的事务数据库。内置 HTTP 服务放在受控反向代理后，仅监听回环地址。配置 TLS、速率限制、请求大小上限和超时，保留原 Host，同源转发页面与 /api/v1。仅管理网络可访问 /api/v1/admin/，不要在代理日志中记录密钥、训练数据或上传正文。请求体最大 32 MiB。
- 服务启动前设置 `FP_ORIGIN` 为对外 HTTPS 源（例如 https://force.example.org），设置 `FP_DEMO=0` 禁止无密钥与体验码访问。通过服务端密钥管理配置长随机 `FP_ADMIN_TOKEN`。未设置时充值接口禁用。正式授权码也使用长随机值。不要把后台令牌放入客户前端。客户端的授权码仅在当前标签页 sessionStorage 中保存。
- 联合诊断只处理本次请求中的曲线，服务不会把客户的原始波形写入队员库。授权库为 data/licenses.db，保存密钥摘要、套餐、到期时间和剩余次数。默认 FP-DEMO 首次建库 20 次、有效 365 天，重启不会重置。运营人员可把某个授权额度调整为 25 或其他数值。

## API 合约

客户请求使用 `X-License-Key` 或 `LicenseKey` 请求头。体验模式省略请求头使用 FP-DEMO。以下路径均相对于同一服务。

| 方法与路径 | 输入及返回 | 扣次 |
| --- | --- | --- |
| GET /api/v1/health | 返回版本、实例模式、引擎版本 | 免费 |
| GET /api/v1/biomech/quota | planName、remainingQuota、expiresAt、expired、locked | 免费 |
| GET /api/v1/biomech/demos/1 | 1、2、3 三组原始曲线，可原样提交诊断 | 免费 |
| POST /api/v1/biomech/prepare | 单条记录或 csv_text，返回牛顿曲线、特征点与名称，不返回诊断或高亮 | 免费 |
| POST /api/v1/biomech/diagnose | 单条记录或包含 records 的联合会话，返回一次联合结果与 quota | 每次成功 1 次 |
| POST /api/v1/diagnose | 客户站兼容路径，同一额度。内部科研站保留原摘要输入 | 每次成功 1 次 |
| POST /api/v1/admin/licenses | 仅后台 Bearer 令牌可创建、设置、续期或增加额度 | 管理操作 |

服务先核对授权，计算成功后以 BEGIN IMMEDIATE 事务重新核对授权和余额再扣减。并发争抢最后一次额度时只有一条成功结果。无效授权 401，后台无权限 403，耗尽或过期 402，曲线不合格 422，错误不扣次数。已成功受理但网络中断时请先查额度，不要自动重试。402 响应仅含错误和授权状态，不含诊断。

### 单条记录

- slot 可取 DL-CMJ、SL-CMJ-L、SL-CMJ-R、SJ、DJ、10-HOP、IMTP、LANDING。左右单腿分别表示实际支撑腿。前三种反向跳与 SJ 比较需使用相同叉腰条件。
- fs 单位 Hz，默认 1000，支持 100 到 5000。曲线为 Fz，或 Fz_left 和 Fz_right，单位 N，正值向上。兼容 fz_l / fz_r、Fz_L / Fz_R、left_n / right_n。左右长度必须相同。提供总力时核对两侧之和。支持 CSV 的 time_s、time_ms 或 t_ms 列自动推断采样率。文件为 UTF-8，至少 0.2 秒，单通道最多 120000 点。
- massKg 为真实体重，可由跳跃和等长拉前的静站段估计。DJ、十跳、落地测试建议显式输入或保留完整末段静站。dropCm 是跌落高度，落地稳定默认 30 厘米。不要把扣除体重的净力或体重倍数直接当牛顿导入。
- markers 为相对曲线第一点的绝对毫秒数，可省略以自动识别。DL-CMJ、SL-CMJ 使用 startMs、brakeMs、pushMs、takeoffMs、landingMs、endMs。SJ 跳过制动和转换标记。DJ 为 contactMs、takeoffMs、landingMs。连续跳共用前次落地和下次触地，后续 takeoffMs2、landingMs2 等。IMTP 使用 startMs、endMs。落地使用 contactMs、endMs。所有点严格递增。
- 联合会话含 athleteId、sessionId 和 records。每个元素重复同样的两个编号且槽位唯一。文件没有身份字段时由教练确认归属。演示 GET 返回可运行的输入样本。下例最后一行会实际扣一次。
```powershell
$base = 'http://127.0.0.1:18768/api/v1'
$sample = Invoke-RestMethod "$base/biomech/demos/1"
$body = $sample | ConvertTo-Json -Depth 12 -Compress
Invoke-RestMethod "$base/biomech/diagnose" -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

### 结果与后台操作

headline、evidence、direction 是教练总评、证据和方向。dimensions 的 grade 取 0、1、2 或 null。risks 给出方向和风险灯。highlights 中每项含 slot、code、label、startMs、endMs。metrics、cross、measured、findings、notes 用于复核。输出不含周期课表。

后台通过 `Authorization: Bearer <服务器管理令牌>` 提交 JSON。新建时 action=reset，包含 licenseKey、planName、amount 和带时区的 expiresAt。已有授权使用 topup 增加次数，reset 覆盖余额。可同时传入新 expiresAt 续期，只充值不改变原到期时间。

```json
{"action":"reset","licenseKey":"<新生成的客户授权码>","planName":"企业联调包","amount":25,"expiresAt":"2027-12-31T23:59:59+08:00"}
```

## 研发复核依据（内部）

- 高度统一由腾空时长估计，要求起跳和落地姿势可比。改变腾空边界会改变跳高、单腿比和 EUR。SJ 预蹲时暂不输出 EUR。CMJ 的起跳用时不替代 DJ 触地时间。反弹指数采用腾空时间除以触地时间，同时显示高度除以触地时间。连续跳按完整反弹均值，侧差按最大幅值。
- 制动段左右比较用各自扣除静站基线的净冲量，推进用总冲量，侧差按（左减右）除以两者中较大值。正数代表左侧较大。IMTP 使用含体重的总力口径，250 毫秒读数与同次峰值力比较。DSI 只用双腿 CMJ 推进峰值和同场实测 IMTP。30 厘米落地稳定取首次进入体重上下 5% 且持续 500 毫秒的时点。
- A 至 D 主要边界按本次业务规则。未指定的反弹指数低值取原图的 1.5，极低跳高暂用 12 厘米，强蹬伸暂用 2.5 倍体重。制动力增长率 80 N/s/kg、CMJ 刚度 6094 N/m 与闭链快速跳刚度 25000 N/m 来自原参考框架，跨项目为探索性应用。CMJ 用最低点受力和下蹲位移估算，DJ 用已知跌落高度估算压缩，连续跳用弹簧质量近似。整体下肢刚度不能单独测出踝关节刚度。
- 双峰、缓慢宽制动、落地早期冲击和分侧错位为形状筛查，具体阈值及优先级见后端 metrics.py、cross_inference.py。未用本队数据验证的规则属于训练假设。左右差和波形不能确诊损伤、定位具体患处或作出复出许可。
- 研究与方法可参考 [反向跳分段](https://pubmed.ncbi.nlm.nih.gov/31688643/)、[EUR 与项目差异](https://pubmed.ncbi.nlm.nih.gov/17194252/)、[连续跳刚度估计](https://pubmed.ncbi.nlm.nih.gov/15088239/)、[落地稳定时间方法差异](https://pubmed.ncbi.nlm.nih.gov/25242295/)、[双侧差与损伤关联的系统综述](https://pmc.ncbi.nlm.nih.gov/articles/PMC8779786/) 和 [OWASP REST 接口安全](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html)。

## 测试

从项目根目录运行 `python -m unittest discover -s tests` 和 `node --test tests/test_offline.js`。新测试使用临时数据库，不消耗客户授权。
