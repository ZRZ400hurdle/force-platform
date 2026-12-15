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

## 运行方式说明

| 环境变量 | 镜像默认值 | 含义 |
| --- | --- | --- |
| `FP_HOST` / `FP_PORT` | `0.0.0.0` / `7860` | 监听地址与端口（创空间要求 7860） |
| `FP_RESEARCH` | `1` | 开启完整科研工作台（含示例队员档案） |
| `FP_ORIGIN` | `*` | 关闭仅限本机的 Host 校验，以便经平台代理访问 |

> [!WARNING]
> - 公开空间里**任何拿到网址的人都能查看、录入和修改数据**。请只放演示/脱敏数据，不要上传真实队员信息。
> - 创空间容器重启或重新构建后 `data/` 会被清空，恢复为内置示例数据。需要长期保存数据请改用自有云服务器并挂载持久磁盘。
> - 若构建时拉取 `python:3.11-slim` 失败，可将 Dockerfile 第一行改为 `FROM docker.m.daocloud.io/library/python:3.11-slim` 后重新推送。
