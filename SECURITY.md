# Security Policy · 安全说明

ParallelIK Studio 是**本地/内网优先**的工程计算工具（默认监听 `127.0.0.1:8760`，无内置账号体系）。在公网或多用户环境部署前，请阅读以下边界与建议。

## 默认安全边界（v1.0.0）

| 项 | 现状 |
|---|---|
| 认证/鉴权 | **无内置登录**。任何能访问端口的客户端都可调用全部 `/api/*` |
| 监听地址 | 默认 `127.0.0.1`（仅本机）。`--host 0.0.0.0` 会暴露给局域网/公网 |
| CORS | `PARIK_CORS_ORIGIN` 默认 `*`（便于本地版 + 公网页面组合）；生产建议设为具体站点来源 |
| 请求体上限 | 120 MB（超出返回 413） |
| 本地文件读取 | `/api/open` 的本地 `path` 仅允许 `samples/`、`outputs/`、`outputs/uploads/`；`GET /files/*` 拒绝 `/`、`\` 及 `.` 开头的名字 |
| 上传文件 | 写入 `outputs/uploads/`，文件名加 `{时间戳}_{uuid8}_` 前缀防覆盖；**不会自动清理** |
| 会话数据 | 仅保存在进程内存（上限 `PARIK_MAX_SESSIONS`=16，TTL 6 h） |
| 运行器桥接 | 桌面运行器只监听 `127.0.0.1:8762`；配对码 6 位、2 分钟窗口；`/api/*` 代理需 `X-Parik-Token` |
| 部署令牌 | `.publish/cloud_sync.json` 含云端部署 token，**已列入 `.gitignore`，切勿提交或公开** |

## 公网部署检查清单

1. 前置反向代理（Nginx / Caddy）做 HTTPS + 身份认证（Basic Auth / OAuth2 Proxy / SSO）+ 速率限制。
2. 设置 `PARIK_CORS_ORIGIN=https://your-domain`（不要留 `*`）。
3. 不要将 `.publish/`、`outputs/uploads/`、任何日志或包含 token 的配置纳入版本库。
4. 定期清理 `outputs/uploads/`（建议 7 天）。
5. 如需横向扩展多个实例，确保同一 `session_id` 的请求落到同一实例（会话粘滞），见 `docs/DEPLOY_MULTIUSER.md`。

## 漏洞反馈

发现安全问题请勿公开提交 Issue，请通过仓库维护者公布的联系方式私下报告，并附复现步骤与影响范围。