# 国内在线部署（魔搭 ModelScope 创空间）

魔搭创空间由阿里云在国内托管，免费，国内网络无需翻墙即可访问。本仓库已包含 `Dockerfile`，README 顶部已声明 `sdk: docker`、`app_port: 7860`。

## 一次性准备

1. 打开 https://www.modelscope.cn 注册并完成实名认证（创空间对外发布需要）。
2. 右上角头像 → **访问令牌 (Access Token)**，复制 SDK 令牌。
3. 进入 **创空间 → 创建创空间**：
   - 空间名称：例如 `force-platform`
   - SDK / 部署方式：**Docker**
   - 可见性：**公开**（任何人都能打开网址）或 **非公开**（仅自己）
   - 配置：免费 CPU 基础版即可

## 上传代码（在项目根目录 PowerShell 执行）

把 `<用户名>`、`<令牌>` 换成你自己的：

```powershell
git remote add modelscope https://oauth2:<令牌>@www.modelscope.cn/studios/<用户名>/force-platform.git
git push modelscope main --force
```

推送后在创空间页面查看「日志」，构建约 2–5 分钟，状态变为「运行中」即可通过页面上的网址访问。以后更新代码：`git push origin main` 推 GitHub，`git push modelscope main` 推线上。

## 运行方式与安全边界说明

| 环境变量 | 镜像默认值 | 含义 |
| --- | --- | --- |
| `FP_HOST` / `FP_PORT` | `0.0.0.0` / `7860` | 容器内部监听地址与端口（创空间要求 7860） |
| `FP_MODE` | `public_demo` | 默认仅启动**无状态公开演示模式**，不挂载真实团队档案、不开放写入/删除/审计接口 |
| `FP_RESEARCH` | `0` | 默认关闭团队科研档案库对外暴露 |
| `FP_ORIGIN` | 留空（按同源 Host 校验） | 对外反向代理时须配置明确的 HTTPS 域名源（禁止在开启档案库时使用 `*`） |
| `FP_ACCESS_TOKEN` | 留空（仅 `public_demo` 允许） | 若在非回环地址开启 `local_research` 或 `production_readonly`，必须配置 `≥16` 位访问令牌 |

> [!WARNING]
> - 公开镜像默认运行 `FP_MODE=public_demo`（无配额、仅无状态计算与内置虚构演示曲线），**严禁把真实队员数据库 `workbench.db`、访问密钥或真实队测 CSV 打入公开镜像**。
> - 若在自有服务器非回环地址（如 `0.0.0.0`）尝试开启 `local_research` 或 `production_readonly` 且未配置明确的 `FP_ORIGIN`（非 `*`）和 `≥16` 位 `FP_ACCESS_TOKEN`，服务启动校验将直接拒绝运行。
> - 若构建时拉取 `python:3.11-slim` 失败，可将 Dockerfile 第一行改为 `FROM docker.m.daocloud.io/library/python:3.11-slim` 后重新推送。
