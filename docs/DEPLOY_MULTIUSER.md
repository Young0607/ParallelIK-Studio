# 多人使用 / 开源部署指引（Multi-User Deployment）

> 适用于 ParallelIK Studio v1.0.0 · 后端起服务：`python -m par_ik.cli serve --host 127.0.0.1 --port 8760`

## 1. 后端环境变量（`par_ik/server.py`）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `PARIK_MAX_SESSIONS` | `16` | 进程内同时保留的会话上限；超出按 LRU（最久未用）淘汰 |
| `PARIK_SESSION_TTL_S` | `21600`（6 h） | 会话空闲超时（秒），超时自动清理 |
| `PARIK_CORS_ORIGIN` | `*` | `Access-Control-Allow-Origin` 值；生产建议写成具体站点（如 `https://ik.example.com`） |
| `PARIK_TRACE` | 未设置 | 设为 `1` 时每个请求向 stderr 打印 `[trace HH:MM:SS] METHOD path -> status xx.x ms`，用于排查 |

## 2. 运行时特性（面向多用户）

- **会话隔离**：每个 `session_id` 独立锁（`threading.RLock`）；某会话的慢请求只排队该会话自己的后续请求，不会阻塞其他会话。
- **同名上传**：上传文件名带 `{时间戳}_{uuid8}_` 前缀，同名并发上传互不覆盖（统一落在 `outputs/uploads/`）。
- **错误语义**：畸形 JSON / 类型错误 / 越界下标 / 除零等统一映射为 HTTP 400（不会再以 500 形式出现）。
- **并发上限参考**：HTTP 压测（8 会话×15 步，32.3 步/s、0 error；单会话交互 3° 分片 avg ~35 ms / p95 ~51 ms）。纯 Python 标准库服务 + GIL，**吞吐≈单会话**，CPU 核心只影响请求排队，不提升总吞吐。
- **诊断头**：所有响应带 `X-Parik-Elapsed-Ms`（服务端处理耗时，毫秒），并已通过 `Access-Control-Expose-Headers` 暴露给浏览器端。

## 3. 容量估算

| 场景 | 建议 |
|---|---|
| 1–5 人小团队 / 演示 | 单实例即可（`PARIK_MAX_SESSIONS=16` 足够） |
| 5–20 人同时在线 | 将 `PARIK_MAX_SESSIONS` 提到 `32–64`（每会话内存约几 MB 级：网格 + 求解缓存） |
| >20 人 / 公开服务 | 多实例（见第 4 节）+ 前置反向代理 + 认证限流；定期清理 `outputs/uploads/` |

## 4. 横向扩展（多实例）方案

会话数据（`Session` 对象、上传的临时 STEP/URDF）保存在**进程内存**，因此：

1. 启动多个独立实例（不同端口）：
   ```powershell
   .\.venv\Scripts\python.exe -m par_ik.cli serve --host 127.0.0.1 --port 8760 --no-browser --quiet
   .\.venv\Scripts\python.exe -m par_ik.cli serve --host 127.0.0.1 --port 8761 --no-browser --quiet
   ```
2. 用 Nginx / Caddy 做反向代理，并按**会话粘滞**路由（同一浏览器固定到同一实例）：
   - 简单做法：基于客户端 IP 的 hash（`hash $remote_addr`），或
   - 更稳的做法：按 `/api/*` 的 JSON body 中 `session_id` 做 hash —— 需在网关层解析而非纯 Nginx 原生指令；最省事是「每个用户/浏览器分一条上游」。
3. 所有实例共享同一 `outputs/`（同机部署时天然共享；跨机则挂载共享卷，或接受上传文件不跨实例）。
4. 会话无粘滞时会出现 `404 session not found`（`/api/*` 找不到会话）→ 前端提示刷新/重新打开即可（会新建会话）。

> 更彻底的多进程方案（ASGI + 外部会话存储）目前不在 v1.0.0 范围，若需要可立项改造。

## 5. 公网入口建议

- **HTTPS**：反向代理终结 TLS（证书：Let's Encrypt / 云厂商）。
- **认证**：HTTP Basic Auth（轻量）、OAuth2 Proxy / 企业 SSO。
- **限流**：限制 `/api/upload`、`/api/open` 等重操作的频率；请求体上限 120 MB（`MAX_BODY_BYTES`，不可通过环境变量调整，如需调改源码常量）。
- **静态与上传安全**：`GET /files/*` 已拒绝 `/`、`\`、`.` 开头的名字；`/api/open` 的 `path` 仅限 `samples/`、`outputs/`、`outputs/uploads/`。生产环境请在网关层屏蔽 `/files/` 对非必要文件的访问或定期清理。
- **定时清理上传**：`outputs/uploads/` 无自动清理，建议每日/每周清理超过 7 天的文件（按 `时间戳_` 前缀可判定）。

## 6. 运行器 / 本地算力说明（多用户场景）

- 桌面运行器（`runner/ParallelIK-ComputeRunner.exe`）与浏览器扩展都是**每个客户端各连自己的本机后端**，与服务器端多人部署互不干扰。
- 客户端使用「连接计算电脑」时，所有 `/api/*` 走用户本机 `127.0.0.1:8760`，公网服务器只负责下发静态页面与 `/files/*`。

## 7. 健康检查与观测

```powershell
# 健康检查：{"ok": true, "name": "ParallelIK Studio", "version": "1.0.0", "sessions": N}
curl http://127.0.0.1:8760/api/health
```
- 诊断压测脚本：`stress_http.py`（本机工具，不在仓库内），输出结构与示例见 `docs/selfcheck/stress_result.json`。
- 推荐用 `X-Parik-Elapsed-Ms` 在浏览器 DevTools / 网关日志里追踪单次请求的服务端处理耗时。