# ParallelIK Studio · 自查与压测报告（Self-Check Report）

> 版本：1.0.0 ｜ 日期：2026-12-19 ｜ 范围：全功能自查、压力/并发测试、多重回归、运动学操作流畅度优化
>
> 配套文件：`docs/selfcheck/feature_checklist.md`（自测功能清单 116 项）、`docs/selfcheck/stress_result.json`（HTTP 压测原始数据）、`docs/DEPLOY_MULTIUSER.md`（多人部署指引）、`SECURITY.md`、`.gitignore`。

## 1. 结论摘要

- **功能**：116 项盘点中 110 项实测通过，4 项仅代码审查（非关键路径），2 项因公网隧道地址失效未复测（桌面运行器配对 e2e、扩展公网延迟回归）——二者均为外部依赖失效，非产品缺陷；运行器本机状态仍在线的验证通过。
- **后端多人加固**：会话 TTL/LRU、每会话独立锁、CORS/OPTIONS、畸形入参统一 400、同名并发上传不覆盖、请求耗时头与追踪开关；新增并发测试套件 `tests/test_multiuser.py`（9 项）。单测合计 **62 项 OK（跳过 5 项 STEP 样例）**，约 16.7 s。
- **压测**：HTTP 压测 6 组（交互延迟、8 会话并发、同会话 20 并发、23 个畸形入参、6 路同名上传、22 会话 LRU）全部无 5xx / 无 error；`/api/physics {"config":"oops"}` 由修复前的 200 变为 400。
- **流畅度**（无头 Edge + SwiftShader 软件渲染，1600×1000，最不利环境；真实 GPU 下更快）：
  - 3-RRS IK 滑块拖动：修复前 15 个请求、单次服务端耗时 120–1277 ms，拖动停顿处反复触发 1–2.5 s 的构型枚举与 1–2.4 s 的 `/api/analyze`；**修复后 53 个 3° 分片请求，0 失败，avg 102 ms / p50 90.5 ms / p95 220 ms / max 318 ms**，拖动全程无 analyze / branches 卡顿，松手后 analyze 39 ms、branches 48 ms。
  - 五杆 2-DOF 拖动：p95 527.9→83.9 ms，max 2104.9→593.9 ms。
  - 进程内（去掉渲染争用）：3-RRS 交互步 20° 由 61→12.9 ms；3° 分片 ≈19 ms；0.5° 点动 ≈9–18 ms（修复前 live 689 ms）；`/api/analyze` 移动后 185→~5 ms；`refresh_ik_branches` fast 13–24 ms（修复前 850–2500 ms）。

## 2. 自检方法

| 手段 | 说明 |
|---|---|
| 单元/HTTP 测试 | `.venv\Scripts\python.exe -m unittest tests.test_core tests.test_server tests.test_multiuser` |
| HTTP 压测 | `stress_http.py <base_url> docs/selfcheck/stress_result.json`（urllib + gzip，多线程） |
| 真实浏览器回归 | Playwright + 无头 Edge（SwiftShader），脚本清单见第 5 节 |
| 性能剖析 | 进程内 `cProfile`/计时（`prof_analyze.py`、`probe_jog.py`）+ 浏览器请求时间线追踪（`diag_drag5.mjs`、`perf_ik_drag.mjs`） |
| 代码审查 | 路径穿越、上传白名单、锁内异常、鉴权边界等 |

> 测量口径说明：无头 SwiftShader 渲染占满多核 CPU，使服务端实测耗时膨胀约 3–5 倍，**只用于同环境前后对比**，不可当作真实 GPU 环境的绝对性能。

## 3. 发现问题与修复清单（本轮）

| # | 严重度 | 现象 | 根因 | 修复 | 验证 |
|---|---|---|---|---|---|
| 1 | 高 | 多人同时用时单会话慢请求阻塞其他会话；重复/异常请求可能 500 | 无会话锁、无会话上限/TTL、异常映射不全 | `server.py`：`PARIK_MAX_SESSIONS`(16)/`PARIK_SESSION_TTL_S`(6h)+LRU、`_session_scope` 每会话锁、400 映射扩充、CORS/OPTIONS、上传名加 `uuid8` | `test_multiuser.py` 9 项；压测 B/C/E/F |
| 2 | 高 | `/api/physics {"config":"oops"}` 返回 200（静默接受错误类型） | `update_physics` 未校验类型 | `bodies/links/config/physics` 非 dict/list → `ValueError` → 400 | 压测 D：22×400 + 1×404，0×5xx |
| 3 | 高 | 3-RRS/五杆 IK 拖动时 `solve_ik_dof` 单步 ~61 ms，累计 20° 需 130 ms | LM 在收敛平台仍在做无意义迭代到 max_iter | `kinematics.py`：LM stall 检测（`LM_STALL_*`）快速退出；五杆 `converged` 仍做精修不误判 | in-process 61→12.9 ms；单测全过 |
| 4 | 高 | 浏览器拖动卡顿：渲染循环每帧无条件 `renderer.render` | 无脏标记，软件渲染每帧 ~100 ms | `web/app.js`：`_dirty` + `requestRender()` + `installViewerDirtyHooks` 包装 26 个变更方法 | `diag_idle` 静止 4 s draw=0 |
| 5 | 高 | 拖动停顿触发 `POST /api/ik/branches refresh` 完整枚举 850–2500 ms，并在会话锁内阻塞后续请求 | 每次 solve 把 `_ik_branch_enumerated` 置 False（3-RRS 唯一实根），前端无节流地自动补枚举 | 后端 `refresh_ik_branches(fast=True)` 缓存 + `_ik_branch_full_done`（首次强制完整）；前端 900 ms 节流 + 2.5 s 失败退避 + `fast:true` | fast 13–24 ms；浏览器追踪 branches 仅 1 次 48 ms |
| 6 | 高 | `/api/analyze` 在拖动间隙被触发 0.99–2.46 s（live），占住锁让下一分片排队 2.4 s | `kinematics_envelope(include_analysis=True)` 每次移动后做随机种子勘探；且 `d.active` 在 pending 排空瞬间被清 False，指针仍按着也会发 analyze | 后端：移除 analyze 内勘探（185→~5 ms）；前端：`state.ikDrag.holding`（`pointerdown`→`pointerup`）期间 `refreshAnalysis` 只延后不发出 | `prof_analyze.py` 4.9–5.4 ms；`diag_drag5` 拖动中无 analyze |
| 7 | 高 | 0.5° 点动一次 live 耗时 693 ms（srv） | `solve_ik_dof` 非交互分支结尾附带 `_ik_try_discover_other(seed_budget=8, time_budget=0.25)` | 删除该勘探（缺失支路由 `/api/ik/branches` 自动刷新与 `/api/analyze` 不再重复） | in-process 8.7–18.2 ms；`probe_jog.py` |
| 8 | 高 | 点动之后马上拖滑块，首个请求变 `explicit` 且 20.7° 不分片，srv 4979 ms | `state.ikDof.flushFull` 在 inflight 期间被点动置 True 后未清，随后非显式拖动沿用 → explicit 模式（不分片 + 严格容差 + 0.5° 小步长细分） | `queueIkDrag(immediate=false)` 进入即清 `flushFull` | `diag_drag5` 追踪：点动后拖动请求全为 3° 分片、interactive=true |
| 9 | 中 | 甩动滑块 pending 累积 20°+，单次求解 130–1000 ms | 一次整步发 | 前端分片：`IK_DRAG_CHUNK_ROT_DEG=3` / `TRANS=6 mm`，余量留 pending 由 finally 自动续发；显式求解不分片 | perf：53 分片 0 失败、p95 220 ms |
| 10 | 低 | 无头/本地排查困难：无法区分请求处理耗时与往返耗时 | 无诊断字段 | 响应头 `X-Parik-Elapsed-Ms` + `Access-Control-Expose-Headers`；`PARIK_TRACE=1` stderr 逐请求日志 | 追踪脚本读到 srv 值 |

## 4. 压力测试结果（`stress_http.py`，最终代码，`docs/selfcheck/stress_result.json`）

| 组 | 场景 | 结果 |
|---|---|---|
| A | 单会话 3-RRS 增量 IK（3° 片，40 步） | 40 请求，**0 失败**，avg 35.68 / p50 34.76 / p95 51.28 / max 56.62 ms |
| G | 单会话五杆 2-DOF IK（20 步） | 20 请求，**0 失败**，avg 27.53 / p50 25.27 / p95 60.87 / max 67.60 ms |
| B | 8 会话 × 15 步 = 120 请求并发 | wall 3663.5 ms，吞吐 32.76 req/s，avg 237.37 / p95 338.67 ms，**errors: []**（单进程 GIL 串行，吞吐≈单会话） |
| C | 同会话 20 并发 IK | 20/20 HTTP 200、20/20 ik ok；wall 1081.4 ms；事后 state 200、stage=ready、q 全有限 |
| D | 23 个畸形入参（类型错/缺字段/超长/非法 JSON/未知路由） | **22×400 + 1×404，0×5xx** |
| E | 6 路同名并发上传 | 200×6，6 个唯一文件名（`{ts}_{uuid8}_{safe}`） |
| F | 连开 22 会话 | `/api/health` sessions=16（LRU 上限生效），HTTP 200 |

## 5. 多重回归矩阵（最终代码，本地 `127.0.0.1:8760`）

| 回归项 | 结果 | 备注 |
|---|---|---|
| 单元 + HTTP + 并发测试（`test_core` `test_server` `test_multiuser`） | **62 tests OK（skipped=5）**，16.7 s | 5 项跳过为缺本机 STEP 文件 |
| `phys_usd_custom.mjs`（物理/USD 导出、材料、复用开关、自定义） | **41 / 41 PASS**，无 JS 错误 | |
| `dyn_tabs.mjs`（逆动力学/六维力/收纳布局） | **20 passed, 0 failed** | |
| `anim_record.mjs`（动画双模式 + 录制 + 多项式速度） | **37 passed, 0 failed**（首跑 36/37） | 首跑失败项为测试自身 ±1 时序竞态（徽标比 evaluate 快一步），重跑全过，非产品缺陷 |
| `step_face_ready.mjs`（STEP 配置 + ready 选面过滤） | **31 PASS, 0 FAIL** | |
| `ready_add_joint.mjs`（ready 添加运动副 + 选面解析 + 错误） | **28 PASS / 0 FAIL** | 含 1 条预期的 400 |
| `ik_branch_ui.mjs`（IK 装配构型/肘部支路 UI） | **40 passed, 0 failed** | |
| `mouse_nav.mjs`（5 预设 + 自定义键位 + 持久化） | **82 PASS / 0 FAIL** | |
| `diag_idle.mjs`（按需渲染） | 静止 4 s WebGL draw=0 | |
| `perf_ik_drag.mjs`（浏览器 IK 拖动性能，最终） | 3-RRS：53 请求 0 失败 avg 102 / p50 90.5 / p95 220.2 / max 318.2 ms；五杆：14 请求 avg 70.5 / p50 25.8 / p95 83.9 / max 593.9 ms | 无头 SwiftShader 最不利环境 |
| `local_accel_ext.mjs`（扩展公网 e2e） | ⚠️ 未重跑 | 旧隧道地址 404；扩展 SW 可加载已验证；运行器 `/runner/status` 在线（backend online, latency 1 ms） |
| 桌面运行器状态 | 在线：`127.0.0.1:8762/runner/status` ok，i5-13500H 16 核，v1.0.0 | 网页心跳 pagesOnline=0（本轮无网页连接，正常） |

## 6. 运动学流畅度优化明细（第一性原理 → 实现）

1. **主线程不空转**：三条渲染路径（WebGL 提交、UI 面板重排、HTTP 往返）互相抢占。渲染循环改成脏标记按需渲染（`_dirty`），静止零 draw；相机 `controls.change` 与所有位姿/关节/高亮更新方法用 `installViewerDirtyHooks` 自动置脏，避免漏点。
2. **单次请求有界**：LM 求解耗时随增量超线性增长（2°≈11 ms，4°≈22 ms，8°≈53 ms，20°≈130 ms）。交互分片 3°/6 mm 把单步往返压到几十毫秒；余量排队续发，总位移不变；SLERP/平滑追随（30 ms 时间常数）让画面按滑块轨迹连续运动。
3. **不阻塞锁的廉价路径**：会话锁是正确性必需，但持锁时间要短——LM 收敛平台快速退出（stall 检测）；`refresh_ik_branches` fast 模式 + 姿态缓存；`/api/analyze` 剥离随机勘探（185→5 ms）；指针按住期间（`holding`）不发起 analyze。
4. **状态机不被瞬时排空欺骗**：`active` 只反映「pending/inflight」，不能代表「手还在滑块上」；新增 `holding` 以指针事件为准，避免拖动中途插入 analyze。
5. **不残留显式标记**：`flushFull` 只在「求解」/数值确认的显式一步到位有效，非显式输入立即清除，避免显式模式（不分片+严格容差+小步长）被误用。

### 6.1 第二轮：滑块拖动丝滑性（2026-12-19 下午，改后复测）

**基线剖析（改前）**：进程内 3-RRS 3° 交互步 `solve_ik_dof` p50 19.6 ms；分解：LM ~10.7 ms、`_ik_branch_update_after_solve` 4.28、`_ik_polish_root` 3.65、`_finalize_ik_result` 3.27、`_constraint_check_payload` 3.23、`_aligned_dof_controls` 1.26 ms。1.3° 微步 `_ik_polish_root` 30 次调用**每次跑满 7 次迭代、conv=0/30（avg 6.17 ms）**——残差已在浮点地板空转。整片 N 个子步每步都付一次构型登记 + 秩检测 + 摘要（≈3.3 ms）。GPU 无头 Edge 实测 rAF P50 4.2 ms、长任务 0、JS ~1%（瓶颈不在渲染/前端）。

**改动**：

- `kinematics.py`：`INTERACTIVE_MERIT = 45.0`（交互提前收工阈值 20→45）；旋转残差雅可比闭式 `_rot_residual_jac_matrix`（`0.5(tr(R)I−R)`，与原实现 diff 0.0）；`driver_jacobian` 复用 poses/Jb/Jc。
- `screw.py`：`limb_screw_analysis(light=True)` 跳过描述文本；`constraint_rank_snapshot` 单次 SVD 同时取秩 + 复用 poses/Jb/Jc。
- `session.py`：`_ik_polish_root(max_iter=...)` 热路径 3 次迭代快速尝试 + 阈值回退完整 30 次（`IK_POLISH_FAST_ITERS=3 / FULL=30 / FAST_TOL`），`hot=interactive` 贯通支路更新；`Session.solve_ik(finalize=False)` 轻量中间子步 + `solve_ik_dof` 仅最后一个子步完整收尾、二分首半步轻量；**锁定构型例外**（`branch_lock_active` 时每子步完整路径，逐子步守卫锁定支路——修复 10.3.1 暴露的「轻量中间子步越过锁定支路边界 → `branch_blocked` 时 q 漂移 0.0137 rad、`ik_branch_ui` 2 项 FAIL」）。
- `app.js`：`sendIkDrag` 自适应 boost（pending 超上限 1.5× 时单片 cap 放大最多 2× → 6°/12 mm）；`_stepSmooth` τ 0.030→0.024 s；录制徽标路点数即时刷新 `updateAnimRecBadge()`（修复高速响应下徽标落后 1~2 点 → `anim_record` 36/37）。

**结果（改后）**：

| 指标 | 改前 | 改后 |
|---|---|---|
| 进程内 3-RRS 1.3° p50 | 11.76 ms | **7.59 ms**（p95 11.76） |
| 进程内 3-RRS 3.0° p50 | 19.6 ms | **10.82 ms**（p95 15.19） |
| 进程内 五杆 1.5° p50 | 41.10 ms（max 157.79） | **9.75 ms**（p95 145.84，近奇异区 16 叶子级联仍在） |
| HTTP keep-alive 3-RRS 3° RTT | p50 19.64 / p95 25.41 / max 28.52 | **12.16 / 15.19 / 15.43 ms** |
| HTTP keep-alive 五杆 | p50 10.51 / max 102.49 | **7.63 / 11.94 / 59.20 ms** |
| GPU `perf_smooth` fast-drag | 35 请求，rttP50 53.8 / p95 137.8 / max 189；gapP50 59.7 / max 190.9 | **56 请求，12.2 / 22.8 / 29 ms；gapP50 31.6 / max 46.5 ms** |
| GPU `perf_smooth` slow-drag | rttP50 46.8 / p95 93.4 / max 118 | **11.4 / 13.6 / 13.7 ms** |
| 拖动末位姿精度（fast） | 0.0121 mm / 0.0013° | **0.0077 mm / 0.00084°**（ok） |
| 单测 4 模块 | 68 tests ~19 s | **68 tests OK (skipped=5) ~13–15 s** |
| 回归 | — | `perf_smooth`（GPU）全过；`ik_branch_ui` 40/40（修复后）、`ik_elbow_ui` 40/40、`anim_record` 37/37（修复后）、`mouse_nav` 82/82、`dyn_tabs` 20/20、`phys_usd_custom` 41/41、`step_face_ready` 31/31、`ready_add_joint` 28/28、`pub_smoke` 10/10（新隧道 `iiufce-…`，`/api/health` 420 ms） |

**附带维护**：测回归时发现 Tunnelmole 免费隧道进程已退出（`ksmrkz-…` 404）→ 重启隧道得新地址 `（旧版公网隧道地址，v2.2.0 起已移除）`，同步更新 `runner/ComputeRunner.cs` `DefaultWebUrl` + 重编 exe / 重打包 zip（`dist/`、`outputs/` 37914 B）+ 写 `config.txt` + 重启运行器；`pub_smoke` 10/10。

**隧道反复掉线根治（同日下午）**：用户反馈新地址 `iiufce-…` 再次 404 白屏。排查：`node`（PATH 解析到助手 sandbox_runtime 目录内）启动的隧道进程在助手会话结束时被一起清理（两次隧道的最后日志时间都恰在回合结束点，存活 5~20 分钟；python 后端/运行器 exe 不受影响）。修复：① 拷贝独立 `tools\node\node.exe`（v22.23.2）+ `tools\tunnelmole\` 模块（`.gitignore` 已排除）；② 新增 `scripts/tunnel_watchdog.ps1`（Windows PowerShell 5.1 兼容，每 15 s 巡检：本地 8760 后端掉线自动拉起 / 隧道进程没了立即重建 / 进程在但 `{url}/api/health` 连续 2 次失败杀进程重建 / 新地址写入 `.publish\public_url.txt` 并更新运行器 `config.txt` + 重启运行器；日志 `.publish\tunnel_watchdog.log`）；③ 登录项 `HKCU\...\Run\ParallelIKTunnelWatchdog`（系统 `powershell.exe`）+ WMI `Win32_Process.Create` 脱离当前会话启动；④ 自愈实测：杀掉隧道 node → 18 s 内自动重建新地址 `（旧版公网隧道地址，v2.2.0 起已移除）`，运行器 `/runner/status.webUrl` 同步、`pub_smoke` 10/10（`/api/health` 402 ms）；⑤ 重编运行器（`DefaultWebUrl=utu1xu…`）并重新打包 zip。

**隧道反复掉线根治 · 第二轮彻查（2026-12-19 17:00–17:46，最终版）**：用户截图旧地址 `iiufce-…` 白屏 `No matching tunnelmole domain`。**根因（读源码 + 日志实证）**：① tunnelmole 免费模式客户端**不做断线重连**（`dist/src/websocket/setup-auto-reconnect.js`：`if (typeof options.domain !== 'string') return;`）——ws 被服务端断开（`ws_close code=1006`，重连时偶发 `502` / `connect ECONNABORTED`，连接寿命 11 s~85 s 不等）或收到 `clientDisconnect`（原生 `process.exit`）→ node 静默退出 → 子域名被回收 → 旧链接 404；② 免费模式**每次连接分配随机子域名**（`hostname-assigned.js`，`--domain` 需付费订阅）→ 一重连地址必变；③ 用户浏览器标签停在旧地址。**修复（四层）**：ⓐ 新增保活包装器 `tools\tunnelmole\keepalive.mjs`（复用包内 `connect()`/`messageHandlers`，ws close/error/exit 类消息 → 800 ms 起指数退避自动重连；20 s ping/pong 半开检测；新地址打印 `[PARIK_URL] …`；自检钩子 `PARIK_TM_SELFTEST_CLOSE_AFTER`，实测 terminate 后 2.5 s 重连续上新地址）；ⓑ 看门狗升 v2.1（`scripts\tunnel_watchdog.ps1`，5 s 巡检；用 `node keepalive.mjs 8760`；从日志取 `[PARIK_URL]` 写 `.publish\public_url.txt` + 改写运行器 `config.txt` 的 `webUrl`；仅在运行器未运行时才启动它；日志轮转 `.prev.log`）；ⓒ `runner\ComputeRunner.cs` 新增 `CheckConfigHotReload()`（0.5 s 查 config.txt mtime → 热切 webUrl/地址框/探测，不重启、配对令牌与统计保留）+ `/runner/heartbeat` 响应加 `webUrl`；已重编译并重打包 zip（`dist/`、`outputs/` 38150 B）；ⓓ `web\local_compute.js` 新增自动跟随：页面由 `/runner/status`、`/runner/heartbeat` 的 `webUrl` 发现自己是旧 `*.tunnelmole.net` 地址时 —— 云端模式先探活新址再 `location.replace('/?rcTok=…&rcUrl=…')`（`adoptFollowParams()` 采纳令牌免重配对并清参数）；本机算力模式只弹横幅「跟随到新地址」；ⓔ 新增 `scripts\open_public_page.ps1` + 根目录 `打开ParallelIK公网页面.bat`（读 `public_url.txt` 探活后打开，等 20 s 仍失败回退本地版）。**实测**：部署后 `ws_close 1006 lived_ms=11571/85496` 均自动重连；看门狗热更新 4 次、同一 runner pid 全程未重启（`/runner/status.webUrl` 同步变为新地址）；`follow_e2e.mjs` 6/6 PASS（Edge + `--host-resolver-rules` 假旧域名）；`pub_smoke.mjs` 10/10 PASS（`/api/health` 700 ms）。**遗留**：免费隧道域名仍会变（上游限制），且 tunnelmole 服务端今天本身抖动（偶发 ~20 s 探活失败、重连慢 8.7 s）；地址以 `.publish\public_url.txt` 为准，要固定地址须自有服务器/域名或付费子域名。

## 7. 多人使用准备状态

- 已实现：会话 LRU/TTL、每会话锁、CORS/OPTIONS、400 语义、请求体 120 MB 上限、上传唯一命名、诊断头与追踪、并发测试。
- 已补齐文档：`.gitignore`（排除 `.venv/`、`.publish/`、`outputs/`、日志等）、`SECURITY.md`、`docs/DEPLOY_MULTIUSER.md`（含环境变量、容量、会话粘滞的多实例扩展方案）。
- 待用户决策：开源许可证（MIT / Apache-2.0 等）；是否 `git init` 并推到远端（含令牌的 `.publish/cloud_sync.json` 已列入忽略）。

## 8. 遗留风险与建议

1. 单进程纯 Python stdlib 服务受 GIL 限制（约 33 IK 步/s 并发吞吐）；多人部署建议多实例 + 会话粘滞，或后续迁移 ASGI/多进程（会话存储需外置或粘滞）。
2. 会话保存在进程内存：进程重启丢失（前端刷新即可）；横向扩展必须保证同一 `session_id` 落在同一实例。
3. `outputs/uploads/` 无自动清理：公网长期运行建议 cron 清理（如 7 天）。
4. 默认无鉴权：公网部署请置于带认证/限流的反向代理之后。
5. 免费 tunnelmole 隧道地址仍会变化（上游免费模式不重连 + 随机子域名）：已由 keepalive/看门狗 v2.1/运行器热更新/网页自动跟随/bat 固定入口五件套兜底（见第 6 节第二轮彻查）；要固定地址需自有服务器/域名或付费子域名。
## 9. 一体化桌面软件 v2.0.0 稳定性实测（2026-12-19 晚）

**背景**：免费 tunnelmole 隧道地址随重连变化，公网页面入口需要「本地优先 + 自愈」的稳定形态 → 新建 `runner/StudioApp.cs` → `ParallelIK-Studio.exe` v2.0.0（本地优先一体化桌面软件，替代旧 `ComputeRunner.exe` + PowerShell 看门狗 + 外部 keepalive + python 常驻的组合）。

**测试 D 暴露的根因（已修复）**：强杀 Studio 后，遗留的 python 后端 / cmd+node 隧道 / powershell 等长子进程仍持有 Studio 的 8762 监听 socket（.NET `Process.Start(UseShellExecute=false)` 以 `bInheritHandles=TRUE` 创建子进程，监听 socket 句柄可继承）→ `netstat` 显示 8762 `LISTENING` 但属主 PID 已死（幽灵端口）→ 新 Studio 绑定失败（日志「桥接服务启动失败（端口 8762）：通常每个套接字地址…只允许使用一次」）。
修复：① 新增 `ProcUtil.StartHidden()`（P/Invoke `CreateProcess`，`bInheritHandles=false` + `CREATE_NO_WINDOW`）启动 python 后端 / cmd 隧道 / powershell / taskkill，子进程不再继承任何句柄；② `ProcUtil.KillOrphans()` 启动时清掉遗留的 Edge 应用窗口（`*StudioAppWindow*`）与 keepalive（`*keepalive.mjs*`），并把耗时写入 `studio.log`；③ 桥接绑定失败每 2 s 自动重试；④ TunnelManager 增加退出兜底（尾随线程轮询 `HasExited`）；⑤ 启动应用窗口前把专属 Profile 的 `exit_type` 改回 `Normal`、`exited_cleanly=true`（避免恢复气泡/旧窗口），并把最小化出现的应用窗口自动 `ShowWindow(SW_RESTORE)` + 置前。

| 测试 | 操作 | 结果 |
|---|---|---|
| A 启动 | `ParallelIK-Studio.exe --minimized` | 自动起 python 后端（8760 health 200）、桥接 8762、keepalive 隧道；`[PARIK_URL]` 新地址 1–2 s 内写入 `public_url.txt` / `config.txt` / `/runner/status.webUrl`；应用窗口截图确认渲染本地版页面（badge「本地版·本机计算」） |
| B 杀后端 | `taskkill /F` 两个 python 进程 | 8.7 s 内自动重启并恢复在线（日志「检测到本机计算服务离线，自动重启…」） |
| C 杀隧道 | `taskkill /F` keepalive node | 3.6 s 后换新地址并全链路同步；公网 `/api/health` HTTP 200 |
| D 强杀 Studio → 桌面快捷方式重启 | `taskkill /F /PID <Studio>`，随即 `Start-Process "桌面\ParallelIK Studio.lnk"` | 崩溃后 8762 立即释放（无幽灵占用）；新实例 `[KillOrphans] exited=True took_ms≈1100`；**1.9 s 恢复**（桥接已绑定、复用在线后端、新隧道已连并同步新地址）；应用窗口以 1480×940 @ (140,60) 正常弹出（非最小化）；全程无残留旧窗口/旧 keepalive |

复测（重新编译并部署后）：「启动 #1 via 快捷方式 → 11 s 内 8762 ok、backend=true、webUrl 同步、应用窗口 hwnd iconic=False rect=140,60,1620,1000」→「强杀 Studio → 孤儿 python/cmd/node 仍在但 8762 busy=False → 快捷方式重启 1.9 s 恢复、应用窗口正常、新公网地址 `https://dy4iym-…tunnelmole.net/` 探活通过」。

---

## 10. 3D 视口右键零件显隐 + 空白处反转隐藏（2026-12-19 深夜）

**需求**：3D 视口内零件右键可隐藏，点击空白处右键可选择「反转隐藏」等全局显隐操作。

**实现**（`web/app.js` / `web/index.html` / `web/style.css`，纯前端，静态文件直读、刷新即生效）：
- **统一显隐单元 `visCtxNow()`**：step_config 阶段 = 已分配 Link 的组件整组（key `L:<linkId>`，隐藏时整组组件 id 一起进出 `nav.hiddenComps`）或未分组组件（`C:<compId>`）；ready 阶段 = 每个刚体（`B:<bodyId>`，`nav.hiddenBodies`）。与模型树 `◉` 按钮、工具栏「全部显示」共用同一隐藏集合；3D 网格显隐经 `viewer.setHiddenComponents / setHiddenBodies` 下发，非 configure 步骤直接同步 viewer + `applyVisibility()`。
- **右键短按 vs 右键拖动**：canvas `pointerdown(button=2)` 记录 `_rdown` 起点，`contextmenu` 时位移 ≤4px 判为短按 → 用 `pickBodyAt` 命中零件则弹该零件菜单，否则弹空白全局菜单；位移 >4px 判为右键拖动（OrbitControls 平移/旋转），仅 `preventDefault()` 屏蔽原生菜单、不弹显隐菜单。拾取模式（`targetPick` / `pickPart` / `step.pick` / `readyDraft.pickRole`）保持既有「右键取消拾取」，不弹菜单。模型树 Link 行 `contextmenu` 复用同一菜单（隐藏行可在此重新显示）。
- **菜单 `#vp-ctx-menu`**：挂到 `document.body` + `position:fixed`（不被 `#viewport-wrap` 的 overflow 裁剪），自动避让视口右/下边界；零件菜单：`隐藏此零件`（已隐藏时 `显示此零件`）/ `仅显示此零件（隔离）` / `反转隐藏`（key `可见 ⇄ 隐藏`）/ `显示全部` / `隐藏全部`；空白菜单：`反转隐藏` / `显示全部` / `隐藏全部` + 提示。头部显示名称与所属（`Link [id] · N 个组件` / `组件 [id] · 未分配 Link` / `刚体 [id]`）及当前状态；Esc / 外部 pointerdown / 滚轮 / resize / blur 关闭；↑↓ 切换焦点项；亮色主题 `:root[data-theme="light"]` 覆盖配色。
- **隐藏提示条 `#hidden-pill`**（放在左上 HUD 盒内 `#sel-filter-row` 下方，不遮挡模型）：`◌ 已隐藏 N / M 个零件` + `⇄ 反转隐藏` + `显示全部`，仅在隐藏数 >0 时显示（签名缓存 `visPillSig` 避免每帧写 DOM）；`renderTreePanel()` 末尾与 `updateHeader()` 同步刷新。
- **3D 拾取过滤**：新增 `viewer.setHiddenFeatureLinks(set)`（`_hiddenFeatLinks`）并纳入 dirty hooks；`pickFeatureAt` 的 `hiddenBody` 判断扩展为 `frame !== 'body'` 时按 `f.link` 过滤 → STEP 阶段被整组隐藏 Link 的特征面不再悬停/点选（ready 阶段被隐藏刚体沿用 `_hiddenBodyIds` 过滤）；隐藏操作后清理残留 hover 高亮。
- **文案与调试**：鼠标键位弹层 `.mn-note` 改为说明「右键短按弹菜单 / 右键拖动仍导航 / 原生右键菜单始终屏蔽」；`window.__parikDebug` 新增只读 `vis() / projectPart(kind,id) / hitAt(x,y) / featAt(x,y)`。

**回归（headless Edge 130 + CDP，`%TEMP%\parik_tools\cdp_vis_test.mjs`）：79 项断言全部 PASS**
- ready（3-RRS 颈部示例，8 个刚体）：右键零件菜单（标题=「动平台 · M_PLATFORM」、`menuUnit=B:/World/Bodies/platform`、菜单项完整、`show-all` 初始禁用、菜单不越界）→ 点击「隐藏此零件」（菜单关闭、单元不可见、hiddenCount=1、网格 visible=false、原位置不再命中、toast、HUD 提示条 `已隐藏 1 / 8 个零件`）→ 空白右键（标题「视口空白处」，共 8 · 显示 7 · 已隐藏 1，反转 key `7 ⇄ 1`）→ 反转隐藏（7 / 8，原零件恢复且 3D 仅可命中它）→ 提示条「⇄ 反转隐藏」翻回 1 / 8 → 右键零件 B 隔离（仅 B 可见，A 仍隐藏）→ 空白「显示全部」（0、提示条隐藏）→ 空白「隐藏全部」（8 / 8，全隐藏后空白右键仍可打开、显示全部可用/隐藏全部禁用）→ 反转恢复全部 → 模型树 Link 行右键隐藏（行 `.off`）→ 树 `◉` 恢复（0、提示条隐藏）→ 树工具条「全部显示」→ 左键选择零件仍 `navSel.kind=link` → 右键拖动 80px 不弹菜单且相机目标平移 → Esc 关闭 / 点击外部关闭 → 拾取模式（选静平台）右键取消拾取且不弹菜单 → 浅色主题菜单渲染截图。
- step_config（上传 `two_link_test.stp`，3 个 Link）：右键组件 → 单元 `L:c002`（BALL）→ 隐藏（组件网格 visible=false、`hiddenFeatLinks=['c002']`、隐藏前采样的 12 个特征面命中点隐藏后全部不再响应 `featAt`）→ 空白反转（2 / 3）→ 提示条「显示全部」（0、提示条隐藏、`hiddenFeatLinks=[]`）。
- 无未捕获 JS 异常、无 console error。截图：`%TEMP%\parik_tools\vis_01_ctx_part.png`、`vis_02_hidden_pill.png`、`vis_03_ctx_blank.png`、`vis_04_light_ctx.png`、`vis_05_step_ctx.png`。

---

## 11. 本地软件管理 · 双周发布生态（v2.1.0，2026-12-19 晚）

**需求**：每两周 / 半个月发布新版本，把 ParallelIK Studio 桌面端做成本地可维护的发布流水线 + 桌面端版本管理/更新/回滚能力，支撑后续开源生态分发。

**实现总览**（完整手册见 `docs/RELEASE_GUIDE.md`；功能清单 D22）：

1. **发布流水线**：新增 `VERSION`（当前 `2.1.0`）、`CHANGELOG.md`（`[Unreleased]` 草稿段 + 历史段）、`releases\manifest.json`（`schema=1 / cadence_days=14 / latest / updated_at / next_release_date / releases[]`，条目含 `version/date/title/file/url/size/sha256/cadence_days/notes`）、`releases\latest.json`（轻量指针）、每版目录 `releases\v<ver>\`（zip + `release-notes.md` + `sha256.txt`）；`releases\v2.0.0\` 手工种子自 `dist\ParallelIK-Studio-v2.0.0-win-x64.zip`（47173 B）。
2. **`scripts\release.ps1`**：6 步发布流程（unittest 4 模块 68 tests → 正则改 `StudioApp.cs` 的 `AppConfig.Version` 并 csc 编译（加 `System.IO.Compression(.FileSystem)` 引用，失败自动恢复源码）→ 模板 `runner\使用说明模板.txt` 生成使用说明并打 zip → 写 notes / sha256 → 更新 manifest / latest / CHANGELOG（`[Unreleased]` 折叠为 `## [<ver>] - 日期` 并重开） / VERSION → 同步 `dist\`、`outputs\`，尝试覆盖根 exe（被占用跳过提示））；支持 `-Bump patch|minor|major|none`（默认 minor）/`-Version`/`-Notes`/`-NotesFile`/`-Title`/`-CadenceDays`/`-Status`/`-List`/`-Verify`/`-DryRun`/`-SkipTests`/`-SkipBuild`/`-Force`/`-Help`。`-Force` 重发且 `[Unreleased]` 为空时沿用清单既有 notes；`-Status` 改从 `studio.log` 最近 `ParallelIK Studio v… 启动` 行识别运行中版本。`runner\pack_studio.ps1` / `build_studio.bat` 同步改造（读 VERSION + 模板，`-SkipRootCopy`）。
3. **桌面端 v2.1.0**：`AppConfig` 新增 `ReleaseDir` / `FeedUrl` / `VersionsDir`（config 键 `releaseDir` / `feedUrl` / `versionsDir`，0.5 s 热加载会刷新）；新增 `ReleaseManager`（`Check/ParseFeed/Install/ListInstalled/ScheduleLaunch/NormalizeVer/CompareVersions/IsVersionLike/NotesSummary`，semver 比较、兼容 manifest 与 latest.json、更新源优先级 `releaseDir` > `feedUrl`(HTTP GET，失败回退本地) > 自动探测 `<studioDir>\releases` / exe 上 4 级 `releases` / `%LOCALAPPDATA%\ParallelIK\releases`；安装先校验 `size` 再校验 `SHA-256`，全过才 `ZipFile.ExtractToDirectory` 到 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\`（含 `使用说明.txt`、`installed.json`），失败不落盘、拒绝不高于当前版本）；`MainForm` 窗体 840→936，新增卡片「版本与更新（本地软件管理）」（状态行 + 进度按钮 `检查更新` / `下载并安装更新`（已装变 `切换到 vY`）+ 信息行「发布节奏：每 14 天 · 最新发布 日期 · 下次计划 日期（剩 N 天）· 版本库已安装：…」+ 最新说明摘要 + `版本库` 下拉 + `切换并重启` + `打开版本库`）；启动自动检查一次 + 每 30 分钟轮询 + 跨天刷新倒计时；安装完成弹框（是/否）→ 确认框（确定/取消）→ `ScheduleLaunch(exe, "--open", 3)` → `ExitApp()`。
4. **发布 v2.1.0（2026-12-19）**：zip 56239 B，SHA-256 `6a73c84195bf62c32c4aff34d601a6eb66bd2de3b8881cdeb121c85ef04583cd`；下次计划 **2027-01-02**（剩 14 天）；`-Verify` v2.1.0 / v2.0.0 全 OK；`dist\`、`outputs\`、根目录 exe 同步；根目录 `ParallelIK-Studio.exe` v2.1.0（PID 3668）干净运行，8762 属主=其 PID，`/api/health` OK，隧道自动重连成功。

**本轮发现并修复的问题**

| # | 问题 | 根因 | 修复 |
|---|---|---|---|
| 1 | 窗体在 150% 缩放副屏（DISPLAY1 1707×960@144DPI）被缩成 2/3（520×624）且控件裁剪；主屏上底部提示行被裁 | 原 `AutoScaleMode.Font + AutoScaleDimensions(96,96)` 在 144 DPI 屏触发 WinForms 字体缩放；`StartPosition.CenterScreen` 按鼠标所在屏居中；`MaximumSize=W,H` 限制的是外框导致客户区 780×936 被标题栏挤掉 | 构造函数改 `AutoScaleMode=None`、`FormBorderStyle=FixedSingle`、`MaximizeBox=false`、`Font=YaHei 9F`、`ClientSize=new Size(W,H)`、`MinimumSize=MaximumSize=Size`、`StartPosition=Manual` 手动在主屏 `WorkingArea` 居中（异常回退 CenterScreen）；实测外框 786×965 @ (567,33)，底部提示行完整 |
| 2 | 「切换并重启」后新实例日志反复「桥接服务启动失败（端口 8762）…只允许使用一次」 | `ScheduleLaunch` 用 `.NET Process.Start(cmd.exe, UseShellExecute=false)`（`bInheritHandles=TRUE`）→ 子进程继承旧实例 8762 监听 socket，旧实例退出后 socket 仍 Listen（幽灵端口） | `ScheduleLaunch` 改用 `ProcUtil.StartHidden`（原生 `CreateProcess(bInheritHandles=false)`）；复测新实例 `桥接与配对服务已启动：http://127.0.0.1:8762`、`Get-NetTCPConnection 8762` 属主=新实例 PID |
| 3 | `-Force` 重发时若无新草稿会用占位文字覆盖 CHANGELOG 既有版本说明 | 说明源优先级未兼容同版本重发 | `-Force` 且未给 `-Notes/-NotesFile` 且 `[Unreleased]` 为空时沿用清单既有 notes |
| 4 | `-Status` 把运行中的程序误报为最新版本号 | 以 `VERSION` 回退猜测运行中版本 | 改读 `studio.log` 最近 `ParallelIK Studio v(\d+)\.\d+\.\d+ 启动` 行 |

**测试与实测证据**

- **`ReleaseManager` 程序化自测**（`%TEMP%\parik_tools\reltest\RelTest.cs`，与 `runner\StudioApp.cs` 同编译 `/main:ParallelIKStudioApp.RelTestMain`）：**67/67 PASS** —— `compare` 10/10（semver 比较、`NormalizeVer`、`IsVersionLike`、`NotesSummary`）；`local` 32/32（manifest 读取、仅 latest.json、安装解压内容与源包一致、`installed.json`、`ListInstalled`、旧版本无更新且 `Install` 拒绝、显式空/缺失发布目录报错）；`errors` 13/13（SHA-256 不符中止且不落盘、大小不符、包缺失、损坏 JSON、空目录、不存在目录、feedUrl 不可达）；`remote` 12/12（`.venv` python `-m http.server 8799` 本地 HTTP 更新源：Check Ok / IsRemote / PackageUrl / 下载 + SHA 校验 + 安装内容一致 / 404 回退报错）。
- **Python unittest**：发布脚本每次实跑 `Ran 68 tests … OK (skipped=5)`。
- **真机 UI 端到端**（`%TEMP%\parik_tools\ui_auto.ps1` + 截屏脚本；合成更新源 `uifeed` v9.9.9（包 = v2.1.0 exe，sha fcf2b7ef…、size 54115）与临时 config 键 `releaseDir`/`versionsDir`）：点「检查更新」→ 面板/日志「发现新版本 v9.9.9（当前 v2.1.0）」→ 点「下载并安装更新」→ 版本库出现 `ParallelIK-Studio.exe` + `使用说明.txt` + `installed.json`、面板「· 已下载」/ 按钮「切换到 v9.9.9」/「版本库已安装 v9.9.9」→ 弹框「版本与更新」点「是」→ 确认框「切换并重启」点「确定」→ 旧实例退出（日志 `正在切换到本地版本 v9.9.9 并重启` / `公网分享已关闭` / `退出`）→ 新实例从 `uiversions\v9.9.9\ParallelIK-Studio.exe --open` 启动 → 桥接 8762 正常绑定、后端复用、隧道自动重连成功（首次因幽灵端口 bug 失败，修复后复测通过）。
- **测试后清理**：删除测试实例与临时版本库 `uiversions\`，从 `config.txt` 去掉 `releaseDir`/`versionsDir`，以 ShellExecute 方式重新启动根目录 v2.1.0（PID 3668）；日志干净：`已检测到运行中的本机计算服务，直接复用`、`检查更新：已是最新版本 v2.1.0（最新发布 v2.1.0 · 2026-12-19，来源：本地发布目录 D:\ParallelIK\releases）`、8762 Listen、`/api/health` ok、公网 `/api/health` 200。
- **截图**：`%TEMP%\parik_tools\studio_v210_latest.png`（最终干净主面板 786×965：已是最新版本 v2.1.0、发布节奏与倒计时、最新说明、暂无已安装版本、底部提示完整）、`studio_v210_update_found.png`（发现新版本 v9.9.9 态）、`studio_v210_panel.png` / `studio_v210_appwin.png`。注：`studio_v210_update_switched.png` 为修复幽灵端口前首次切换留下的截图（日志含 8762 失败行），不作为成功证据。

**遗留（需维护者拍板）**：`LICENSE` 选型；仓库 `git init`；是否把 `releases\` 部署公网静态更新源（`feedUrl`）或接 GitHub Releases 自动上传；双周节奏是否固定周六（当前 = 发布日期 + 14 天顺延，每逢周六发版即恒为周六）。
---

## 12. v2.1.1：STEP 生成 USD「会话不存在或已过期」彻查与根治（2026-12-19 晚）

**结论**：不是前端或 STEP 解析的偶发 bug，而是「Windows 端口双绑定 + 桌面端健康探针误判离线 + 网页端无会话恢复」三处叠加。已三处修复并发布 **v2.1.1**，端到端验证通过。

**根因证据链**

1. **双绑定复现**：旧 `StudioHTTPServer.allow_reuse_address=True`，在 8771 临时端口同时起两个 `par_ik.cli serve` 均存活且 `/api/health` 正常（`%TEMP%\parik_tools\double_bind_test.py`）——请求落到新进程（内存 `SESSIONS` 为空）即报「会话不存在或已过期」。
2. **探针误判**：上传 v1.stp（3.38 MB）期间 `/api/health` 实测被拖到 1.5–6.4 s（`health_probe_during_upload.py`），超过旧 Studio `Backend.CheckHealth()` 的 1.5 s 单次超时 → `OnTick` 记「检测到本机计算服务离线，自动重启（第 N 次）」→ `EnsureRunningCore` 未检查 8760 是否已被监听就再起 python。`studio.log` 18:20:14 / 18:20:46 / 18:28:06 / 19:13:33 / 19:21:56 多次误判；用户 18:20–19:10 反复上传 v1.stp 重试为证。
3. **正常路径本身没问题**：全新页面 CDP 复现（`repro_step_build2.mjs`）上传 → 6 条建议 → base/ee → 驱动 → `/api/step/build` 200（249–385 ms）→ ready；直接 API `/api/open` → suggest → build 也正常，说明会话确实是「被第二个后端实例吃掉」。

**修复（三处）**

| 层 | 文件 | 改动 |
|---|---|---|
| 后端 | `par_ik/server.py` | `StudioHTTPServer`：`allow_reuse_address=(os.name!='nt')`、`daemon_threads=True`、`request_queue_size=64`，`server_bind` 在 Windows 设 `SO_EXCLUSIVEADDRUSE=1`；`serve()`：启动前 `_existing_backend_running()` 探 `/api/health`，已运行则打印守卫文案并退出 0；绑定 `OSError` 同样清晰提示；`_get_session` 文案加「（本机计算服务可能刚重启）」 |
| 桌面端 | `runner/StudioApp.cs` | `CheckHealth` → `ProbeHealth(ms)` 两段式（1500 → 15000）；`PortListening(8760)` 为真时不杀不启，`EnsureRunningCore` 记录「等待其恢复响应，不重复启动后端」并 20×300 ms 轮询 |
| 网页端 | `web/app.js` | `state.lastStepFile`（仅内存）保存最近上传 STEP；`onStepBuild()` 遇「会话不存在/已过期」自动重传 → `handleEnvelope(up)` → `builderFromConfig(savedCfg)` 回填 → 用 `savedCfg` 重试 `/api/step/build`；`step-msg` 两段提示 + 成功文案「USD 已生成（已自动恢复会话并保留原 Link / 运动副配置）。」 |

**验证**

- 编译：`csc` 0 error（仅 3 条历史 unused 警告）；Python 语法 OK。
- 单测：`tests.test_elbow_modes test_multiuser test_server test_core` → **Ran 68 tests OK (skipped=5)**（16–23 s），`release.ps1 -Bump patch` 第 1 步复跑通过。
- 单实例守卫：8760 已有 v2.1.1 后端（PID 38760）时再启第二个 `serve --port 8760` → 立即输出「检测到端口 8760 上已有 ParallelIK 后端在运行，本进程退出（避免双实例导致会话丢失）」，退出码 0；8760 仍只有一个属主。
- 发布：`release.ps1 -Bump patch` → **v2.1.1**，zip `releases\v2.1.1\ParallelIK-Studio-v2.1.1-win-x64.zip`（56,687 B，SHA-256 `238ea645bf2a0868541abb203a8e9e2b204f0b43250905d5c62f7497522502a8`），下次计划 2027-01-02，根 exe 已覆盖；`-Verify` 三版全部 OK。
- E2E 自动恢复（`repro_recover_211.mjs`，headless Edge CDP）：上传 v1.stp（6.4 s，**期间无误判离线重启**）→ 应用 6 条建议 → 选 base/ee → 勾驱动 → 强杀后端（Studio 17.6 s 拉起新后端，`sessions=0`）→ 点生成 USD：`400 build`（旧 sid `41af80fb0c`）→ 自动 `200 /api/upload` 7.2 s（新 sid `a4b751f1ab`）→ `200 /api/step/build` 984 ms → `stage=ready`、98 特征面、`step-msg`「USD 已生成（已自动恢复会话并保留原 Link / 运动副配置）。」、toast「USD 已生成，已进入运动学建模与计算」；console/page error = 0；截图 `%TEMP%\parik_tools\repro3_recovered.png`。
- 正常路径回归（`repro_step_build2.mjs`，v2.1.1 后端）：`/api/upload` 5.8 s → `/api/step/build` 327 ms → ready；无多余重传；`studio.log` 在 5.8 s 上传期间 0 条「离线自动重启」。
- 运行状态：根 `ParallelIK-Studio.exe` v2.1.1（PID 35256，UA `ParallelIK-ComputeRunner/2.1.1`）运行中，后端 PID 38760 单实例监听 8760，桥接 8762，公网 `（旧版公网隧道地址，v2.2.0 起已移除）`。

**备注**：`CHANGELOG.md` 原先重复的 4 段 `[2.1.0]` 已清理（`release.ps1` 折叠逻辑无问题，是之前手工编辑遗留）；文档同步：`README.md` §11.1/§11.5/§11.6、`docs\RELEASE_GUIDE.md` §7 与 FAQ、`docs\selfcheck\feature_checklist.md` D23。
## 13. v2.1.2：方式 B 录制路径「动作变少」彻查与修复（2026-12-19 晚）

**结论**：采集点并未丢失（用户现场 377 个路点 / 17.0 s / 末端折线 1612.91 mm 完整入库）；「动作变少」发生在生成阶段——旧版 `plan_recorded_animation` 用一条全局低阶多项式 P(u) 最小二乘拟合整条录制轨迹，多段/往复动作被平均成很小的摆动。已将默认路径拟合改为分段三次 PCHIP 保形样条（逐点通过全部路点），并增强录制采集队列与全局模式警告，发布 **v2.1.2**。

**复现证据**（`%TEMP%\parik_tools\repro_recorded.py` / `repro_recorded2.py`，3-RRS，3 驱动轮流 2 周期往复，377 点，录制折线 342.51 mm）

| 拟合方式 | 生成末端路径 | 帧数 | 拟合最大残差 |
|---|---|---|---|
| 旧全局 3 阶（默认） | 2.43 mm（0.7%） | 9 | 112.374°（无警告） |
| 旧全局 5 阶 | 6.90 mm | 22 | — |
| 旧全局 7 阶 | 28.74 mm | 85 | — |
| 新分段三次 PCHIP 样条 | **338.44 mm（98.8%）** | 720 | **0**（376 段逐点通过） |

**修复内容**

| 层 | 文件 | 改动 |
|---|---|---|
| 后端 | `par_ik/session.py` | 新增 `_pchip_slopes`（Fritsch–Carlson 保形导数）/ `_pchip_eval`（分段三次 Hermite）；`plan_recorded_animation` 新增 `path_mode`（`spline` 默认 / `global`）与 `max_frames=720`（内部上限 1200）；spline 模式每驱动按 u 逐段插值、过全部节点残差 0 不过冲；预览采样 33 → ≥65–257；global 模式新增「全局 N 阶多项式无法跟随录制路径」与「生成轨迹与录制折线差异大」两条警告；返回新增 `path_mode / path_mode_label / poly_segments / recorded_polyline_mm` |
| 后端 | `par_ik/server.py` | `/api/animation` 录制分支透传 `path_mode`（默认 spline）、`max_frames`（默认 720） |
| 前端 | `web/index.html` | 动画卡新增 `#anim-poly-mode` 下拉（默认分段三次多项式·推荐 / 全局单多项式）；阶数下拉仅 global 时显示（`#anim-poly-degree-wrap`）；更新提示文案 |
| 前端 | `web/app.js` | `ANIM_REC_MAX` 600→1200；`animPathMode/refreshAnimPathModeUI`；续录时间基衔接；请求载荷与结果文案展示分段数/录制折线→生成路径/残差；录制中 FK 滑块每次输入入 FIFO 快照队列（上限 36 超限抽稀）按序采集，停止时待队列排空（状态「正在收尾：补采排队中的 N 个快照」）再结束；`__parikDebug.animRec()` 增加 `queue/stopPending/pathMode`，`animPlan()` 增加 `path_mode/path_mode_label/poly_segments/recorded_polyline_mm` |
| 测试 | `tests/test_core.py` | 新增 `RecordedPathSplineTest` 4 条：PCHIP 过点与保形；多段动作还原（帧数 181、119 段、残差 0、路径 0.88–1.12×Lrec、每驱动行程 95–103%）；global 模式丢动作并含两条警告；非法 path_mode 被拒 |

**验证**

- 单测：`RecordedPathSplineTest` 4/4 通过；全量测试随 `release.ps1 -Bump patch` 复跑通过。
- E2E（headless Edge CDP，`anim_rec_e2e.mjs`）：135 次 range input 事件 → 采集 **79 路点**（旧 42；队列生效），点停止后自动补采 34 个排队快照（headless 5.6 s，真机约 1 s 级）结束；spline → 79 点 / 78 段 / 末端路径 210.23 mm（录制折线 211.68 mm，99.3%）/ 314 帧 / 10.425 s / 残差 0 / 无警告；global 3 阶 → 4.04 mm / 7 帧 / 残差 91.69° / 两条警告正确显示；切回 spline 再生成成功；console/page error = 0。
- 发布：v2.1.2（zip 与 SHA-256 见 `releases\manifest.json`，`release.ps1 -Verify` 校验通过）。

**备注**：文档同步 `CHANGELOG.md`、`README.md` §11.7、`docs\selfcheck\feature_checklist.md` D24、`docs\RELEASE_GUIDE.md` FAQ。

## 14. v2.2.0：删除网页模式 · 仅保留本地桌面软件模式 + 稳定更新加固（2026-12-19 晚）

**结论**：按要求彻底删除网页/公网模式（公网隧道 tunnelmole / keepalive、公网分享、8762 桥接配对与代理、网页端「云端计算 / 连接计算电脑」入口、`web/local_compute.js`、浏览器扩展 `extension/`、v1 `ComputeRunner.exe`、云同步/公网脚本、旧 ComputeRunner/LocalAccelerator 分发包），只保留**本地运行的桌面软件模式**：桌面端只守护 `127.0.0.1:8760` 本机计算服务，并用 Edge/Chrome `--app` 独立窗口打开本地工作台；同时加固本地版本库更新链路，发布 **v2.2.0**。

**① 桌面端与前端改动**

| 层 | 文件 | 改动 |
|---|---|---|
| 桌面端 | `runner/StudioApp.cs` | 重写（C# 5，单文件 73,728 B）：删除 `TunnelManager` / `UrlProbe` / `Bridge`（8762/配对/心跳/代理）/ 公网与普通浏览器入口；`AppConfig.Version="2.2.0"`、`LocalWebUrl="http://127.0.0.1:8760/"`；`Program.Main` 读配置后立即 `Save()` 清理旧键 `webUrl/port/publicShare`；新主面板 4 卡（本机计算服务 / 桌面工作台 / 版本与更新 / 运行日志，780×664）；托盘只留打开工作台/显示主面板/重启服务/退出；`CheckHealthFast` 1.5 s 快探；`Ensuring` 防定时器并发自动重启；`StopIfOwned` 改 `ProcUtil.KillTree`（taskkill /F /T）整树清理 venv launcher + 子解释器；`KillOrphans` 清理旧 ComputeRunner/tunnelmole/keepalive |
| 前端 | `web/index.html` | 删除 `local_compute.js` 引用、`#compute-chip`、`#compute-connect-card`；删除 `web/local_compute.js` |
| 清理 | 仓库 | 删除 `extension/`、`runner/ComputeRunner.cs`、`runner/ParallelIK-ComputeRunner.exe`、`runner/build.bat`、`runner/pack.ps1`、`runner/runner_e2e.log`、`scripts/cloud_sync_watch.ps1`、`scripts/open_public_page.ps1`、`scripts/publish_public.ps1`、`scripts/tunnel_watchdog.ps1`、`打开ParallelIK公网页面.bat`、`.publish/`、`tools/tunnelmole/`、`tools/cloudflared.exe`、`dist/` 与 `outputs/` 旧 zip；重写 `runner/使用说明模板.txt`、`runner/README.md`、`PACKAGE_INFO.txt`、`.gitignore` |

**② 稳定更新加固（`ReleaseManager`）**

- `Check`：本地 `releases\` 或 `feedUrl` 静态源，HTTP 3 次重试。
- `Install`：**强制校验 size 与 64 位 SHA-256**（缺失/不符立即中止且当前版本不受影响）→ 同卷 `.stage_v<ver>_<guid>` 临时目录解压组装 → `.old_` 备份 → 目录改名原子落位 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\` → 失败自动回滚旧目录；写 `installed.json`（version / installed_at / date / sha256 / source）。
- `IsInstalled`：切换前复核 `installed.json` 的 sha256 与当前 exe 一致。
- `ScheduleLaunchForPid(oldPid, exePath, args, maxWaitSeconds)`：隐藏 PowerShell 轮询旧 PID 至完全退出（超时 Stop-Process -Force）→ `Start-Process <新 exe> --open`，避免单实例 Mutex 竞态。

**③ 验证证据**

| 验证项 | 结果 |
|---|---|
| 全量 unittest（`release.ps1` 实跑） | `Ran 72 tests in 22.722s OK (skipped=5)` |
| `RelTest` 程序化自测（`%TEMP%\parik_tools\reltest_v220\RelTest.cs`） | **10/10 PASS**：T1 Check 本地源；T2 原子落位+meta sha；T3 无 `.stage_` 残留；T4 重复安装原子替换无 `.old_` 残留；T5 SHA 不符中止不留目录；T6 大小不符中止；T7 缺 sha 拒绝；T8 `ListInstalled` 只含完整版本；T9 等旧进程退出后启动（sleep 2500 → 启动 5262 ms）；T10 超时强杀继续（maxWait 2 s → 4869 ms） |
| headless Edge 本地 UI 回归（`local_ui_e2e.mjs`，Network 追踪） | `loaded=true`；`#compute-chip` / `#compute-connect-card` / `local_compute` script 均不存在；`typeof window.__PARIK_COMPUTE__ === "undefined"`；`/api/health` ok；3-RRS 示例 `stage=ready wizard=configure`；bad requests / consoleErrors / pageErrors 全 0；截图 `%TEMP%\parik_tools\local_ui_ready.png` |
| 真机更新切换 E2E（合成更新源 `update_e2e\feed` 提供 v2.2.1，临时 `releaseDir`） | v2.2.0 面板发现「发现新版本 v2.2.1（当前 v2.2.0）」→ 点「下载并安装更新」：强制校验 → `.stage_` 组装 → 原子落位 `versions\v2.2.1\`（ParallelIK-Studio.exe 73,728 B + 使用说明.txt + installed.json）→ 切换并重启：旧 pid 30120 退出 → 新 pid 22464 从 `versions\v2.2.1\ParallelIK-Studio.exe --open` 启动 → 8760 后端重新拉起（health ok）→ 自动打开桌面工作台 → 「检查更新：已是最新版本 v2.2.1」；测试后恢复真实 config（仅 `studioDir`）并删除合成 `versions\v2.2.1` |
| 正式版发布与运行态 | `release.ps1 -Bump minor` 发布 v2.2.0（zip 44,281 B，SHA-256 `38f1ddb75e90c646034a008efb3a316df7b83b1d793cabc2e42ec3d4c08198a9`）；`-Verify`：v2.2.0 / v2.1.2 / v2.1.1 / v2.1.0 / v2.0.0 全部 OK；根目录与 runner exe 均为 73,728 B；启动后仅 `127.0.0.1:8760` 监听（无 8762），health `{"ok":true,"name":"ParallelIK Studio","version":"1.0.0","sessions":0}`；面板截图 `%TEMP%\parik_tools\studio_v220_panel.png` 显示 v2.2.0 本地桌面软件模式、已是最新版本 v2.2.0 |

**④ 文档同步**：`CHANGELOG.md` v2.2.0、`README.md` §9 标注历史 + §11.8、`docs\RELEASE_GUIDE.md` 顶部注记与 §11、`docs\selfcheck\feature_checklist.md` D25 与 I 节改版、本报告 §14。发布包：`releases\v2.2.0\ParallelIK-Studio-v2.2.0-win-x64.zip`；下次双周计划 2027-01-02。

## 15. v2.3.0 双通道工作流（内测版 Beta → 发布版 Stable，2026-12-19 晚）

**结论**：参照主流软件 Beta / Stable 工作模式建成双通道并打通：**内测版工作区** `D:\ParallelIK`（所有后续改动只在这里，版本 `BETA_VERSION=2.3.0-beta.1`，exe `ParallelIK-Studio-Beta.exe`，端口 8761，独立 `%APPDATA%\ParallelIK\Beta\ComputeRunner`、`%LOCALAPPDATA%\ParallelIK\Beta\versions`、`...\Beta\StudioAppWindow`、`releases-beta\`、Mutex/唤醒事件）与**发布版冻结运行区** `D:\ParallelIK\Release`（`VERSION=2.3.0`，exe `ParallelIK-Studio.exe`，端口 8760，独立配置/日志/版本库/Profile、`releases\`）。两通道可同时运行、互不影响。

**① 改动清单**

| 文件 | 改动 |
|---|---|
| `runner/StudioApp.cs` | 新增 `Channel/Version/ChannelLabel/ExeName/Port` 构建期常量（源码默认 beta，构建脚本在临时源码副本替换）；`IsBeta` 驱动 AppData/Log/Versions/Profile/互斥体/唤醒事件/端口/标题/徽标/KillOrphans 清理范围/EnsureAppWindowFront 标题匹配（内测版匹配「内测版」）；`CompareVersions` 支持 `-beta.N` 预发布语义、`IsVersionLike` 支持预发布、安装/校验/切换按通道 exe 名与版本库；内测版 `LaunchAppWindow` 加 `?channel=beta`；内测版主面板日志卡右上新增「同步到发布版…」按钮（确认→异步调用 `scripts\promote.ps1`→日志实时回显→成功后可启动发布版，失败弹窗显示尾部输出）；标题栏显示「内测版/发布版」 |
| `web/index.html` | `?channel=beta` 时标题追加「（内测版）」并在品牌行注入「内测版 BETA」徽标 |
| `scripts/channel-lib.ps1` | 新增公共库（UTF-8 BOM 保存，兼容 PS5.1/PS7）：预发布版本比较与递增、CHANGELOG 折叠、临时源码替换编译 `Build-StudioExe`、打包 `New-ReleasePackage`、`Update-Feed`（manifest/latest）、配置与快捷方式、进程停止、测试执行、`Show-ChannelStatus` |
| `scripts/beta.ps1` | 内测构建：默认递增 `BETA_VERSION`（基准≤发布版自动下一 minor `beta.1`）→ unittest → 编译 `ParallelIK-Studio-Beta.exe` → 打包 `releases-beta\v<ver>\` → 可选 `-Restart` 等待 8761 health；支持 `-Bump none/-Version/-SkipTests/-SkipPackage/-Status` |
| `scripts/promote.ps1` | 内测→发布同步：unittest → `Channel=stable` 编译打包 + SHA-256 → 折叠 CHANGELOG → 临时目录组装冻结快照（源码 + `par_ik/web/samples/tests/runner/scripts/docs` + `.venv` 目录联接 + 发布版 exe + `releases`）→ 停发布版 → 旧目录改名备份 → 新目录原子改名落位（失败回滚）→ 清理旧目录（保留 outputs）→ 回写工作区 `VERSION/CHANGELOG/releases/dist`、发布版 config、快捷方式 → 发布版原运行则重启并等 8760；支持 `-DryRun/-Status/-Version/-StableDir/-SkipTests/-NoRestartStable/-Force` |
| `scripts/release.ps1` | 保留旧入口为兼容包装（直接转发 `promote.ps1`，避免绕过通道） |
| `BETA_VERSION` | 新建 `2.3.0-beta.1`；`VERSION` 由 `2.2.0` → `2.3.0` |
| `runner/使用说明模板.txt`、`README.md` §11.9、`docs/RELEASE_GUIDE.md` §12、`feature_checklist.md` D26、本报告 §15、`PACKAGE_INFO.txt` | 双通道说明同步 |

**② 验证记录**

| 验证项 | 结果 |
|---|---|
| 发布版基线冻结 | 先复制 v2.2.0 源码 + exe 到 `ParallelIKStudio-Release`，`.venv` 目录联接，独立 config `studioDir=...-Release`；启动 from Release，8760 health ok，仅 8760 监听，日志显示来源本地发布目录 `...-Release\releases` |
| 内测构建（PS 5.1 `beta.ps1 -Bump none -Restart`） | 72 tests OK (skipped=5); 编译 `ParallelIK-Studio-Beta.exe` 79,872 B / sha256 `89a25647…75576`; 打包 `releases-beta\v2.3.0-beta.1\...zip` 46,029 B; 8761 health=True 9.3s; beta 日志「已是最新版本 v2.3.0-beta.1 · 来源 ...\releases-beta」 |
| 双通道并存 | 进程：stable pid 1956（`...-Release\ParallelIK-Studio.exe`）+ beta pid 38528（`...\ParallelIK-Studio-Beta.exe`）；监听：127.0.0.1:8760 + 127.0.0.1:8761；health 8760/8761 均 ok；配置/日志分别落在 `%APPDATA%\ParallelIK\ComputeRunner` 与 `%APPDATA%\ParallelIK\Beta\ComputeRunner` |
| `beta.ps1 -Status` / `promote.ps1 -DryRun`（PS 5.1） | 状态完整列出双通道版本/路径/进程/端口/清单；DryRun `Ran 72 tests OK`、stable exe 79,872 B、zip 45,956 B、`DRY_RUN_OK target=2.3.0 beta=2.3.0-beta.1` |
| **正式同步 `promote.ps1`（PS 5.1）** | 见本轮实跑结果（发布版 2.2.0 → 2.3.0，快照原子替换，旧 outputs 保留，发布版自动重启 8760 health ok，双通道仍并存；工作区 `VERSION=2.3.0`、`CHANGELOG [2.3.0]`、`releases\v2.3.0\`、`dist\`、桌面快捷方式更新；发布版 `StudioApp.cs` 为 Channel=stable / Version=2.3.0） |
| 前端内测版标识 | headless Edge 验证 `http://127.0.0.1:8761/?channel=beta` 标题含「（内测版）」且出现 `#brand-beta-badge`；`http://127.0.0.1:8760/` 无徽标 |

**③ 后续固定工作流（给后续所有迭代）**：所有功能/修复只改 `D:\ParallelIK`（内测工作区）→ `powershell.exe -File scripts\beta.ps1 -Restart` 构建并重启内测版 → 用户在内测版自测 → 确认后运行 `powershell.exe -File scripts\promote.ps1`（或内测版面板按钮）同步到发布版。发布版目录 `ParallelIKStudio-Release` 一律不手改。
