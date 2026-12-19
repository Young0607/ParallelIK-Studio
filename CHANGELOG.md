# 更新日志（CHANGELOG）

ParallelIK Studio 桌面端采用**双通道工作流（参考主流软件 Beta / Stable 模式）+ 双周发布节奏**：
- **内测版（Beta）**：在开发工作区 `D:\ParallelIK` 修改代码，`scripts\beta.ps1` 自动递增 `BETA_VERSION`（`X.Y.Z-beta.N`）→ 跑测试 → 编译 `ParallelIK-Studio-Beta.exe`（端口 8761）→ 打包 `releases-beta\`。
- **发布版（Stable）**：内测自测通过后运行 `scripts\promote.ps1`（或内测版面板「同步到发布版…」），自动测试 → 编译 `ParallelIK-Studio.exe`（端口 8760）→ 打包 + SHA-256 → 原子更新冻结运行区 `D:\ParallelIK\Release` 与 `releases\` 清单（`VERSION` 为当前稳定版）；下次双周计划日期 = 发布日期 + 14 天。
- 发布版版本号遵循语义化版本 `MAJOR.MINOR.PATCH`；内测版使用 `X.Y.Z-beta.N` 预发布号（低于同号正式版）。
- 旧的 `scripts\release.ps1` 保留为兼容入口，等价于 `promote.ps1`（不再直接从源码发版）。

> **发布流程**：下一次版本的更新说明写在下面「未发布（Unreleased）」小节里（内测期间持续追加）；执行
> `scripts\promote.ps1` 同步发布时，脚本会自动把它折叠为 `## [新版本号] - 日期`，并把内测版基准版作为目标稳定版号。

## [Unreleased]

（下一次双周发布的更新说明写在这里；内测版构建 `scripts\beta.ps1` 不折叠，同步发布 `scripts\promote.ps1` 时自动折叠到新版本号下。）

## [2.3.0] - 2026-12-19

### 新增 / 变更（双通道工作流：内测版 Beta → 发布版 Stable）
- **双通道运行环境（参考主流软件 Beta / Stable 通道）**：
  - **内测版（Beta）**：`D:\ParallelIK` 为唯一开发工作区（后续所有改动都在这里），版本号 `BETA_VERSION`（当前 `2.3.0-beta.1`），exe 为 `ParallelIK-Studio-Beta.exe`，端口 `127.0.0.1:8761`，配置/日志 `%APPDATA%\ParallelIK\Beta\ComputeRunner`，版本库 `%LOCALAPPDATA%\ParallelIK\Beta\versions`，应用窗口 Profile `%LOCALAPPDATA%\ParallelIK\Beta\StudioAppWindow`，更新源 `releases-beta\`，标题栏/工作台标题显示「内测版」。
  - **发布版（Stable）**：`D:\ParallelIK\Release` 为冻结发布运行区（由内测版测试通过后同步生成，日常不手改），版本号 `VERSION`（本次同步前 `2.2.0`，同步后 `2.3.0`），exe 为 `ParallelIK-Studio.exe`，端口 `127.0.0.1:8760`，配置/日志 `%APPDATA%\ParallelIK\ComputeRunner`，版本库 `%LOCALAPPDATA%\ParallelIK\versions`，应用窗口 Profile `%LOCALAPPDATA%\ParallelIK\StudioAppWindow`，更新源同目录 `releases\`。
  - 两通道**可同时运行**：后端端口、单实例互斥体、唤醒事件、配置、日志、应用窗口 Profile、本地版本库、KillOrphans 清理范围、置前窗口标题匹配全部隔离，互不干扰。
- **脚本化工作流**：
  - `scripts\beta.ps1`：内测构建一条命令 —— 自动递增 `BETA_VERSION`（若基准版本已不高于发布版则自动进入下一 minor 的 `beta.1`）→ unittest → 以 `Channel=beta` 编译 `ParallelIK-Studio-Beta.exe` → 打包 `releases-beta\`（zip + manifest/latest + sha256 + notes）→ 可选 `-Restart` 重启内测版并等待 8761 就绪；`-Bump none` 重编同版本，`-Version` 指定版本，`-Status` 看双通道状态。
  - `scripts\promote.ps1`：内测→发布同步 —— unittest → 以 `Channel=stable` 编译发布版（目标版本取内测版基准版，可用 `-Version` 覆盖）→ 打包 zip + SHA-256 → 折叠 CHANGELOG `[Unreleased]` 为新版本条目 → 在临时目录组装冻结快照（源码 + web/par_ik/... + `.venv` 目录联接 + 发布版 exe + releases 清单）→ 停发布版 → 旧目录改名备份 → 新目录原子改名落位（失败回滚）→ 清理旧目录并保留 `outputs` 数据 → 更新内测工作区 `VERSION/CHANGELOG/releases/dist`、发布版 `config.txt`、桌面快捷方式 → 如发布版原在运行则自动重启并验证 8760；`-DryRun` 只做编译/打包校验，`-Status` 查看双通道状态。
  - `scripts\release.ps1` 保留为兼容入口（转发到 `promote.ps1`），防止旧命令绕过通道直接从源码发版。
- **桌面端适配双通道**：`AppConfig.Channel/Version/ChannelLabel/ExeName/Port` 由构建脚本在临时源码副本替换（源码默认 Beta，不污染工作区）；`CompareVersions` 支持 `-beta.N` 预发布语义（`2.3.0-beta.2 < 2.3.0-beta.10 < 2.3.0`），版本库识别预发布版本与内测 exe 名；内测版主面板日志卡右上新增「同步到发布版…」按钮（确认后调用 `promote.ps1`，日志实时回显，成功后可直接启动发布版）；工作台 `?channel=beta` 时标题追加「（内测版）」并显示「内测版 BETA」徽标。
- 初始基线：内测版 `2.3.0-beta.1`（工作区当前源码），发布版冻结快照 `v2.2.0`（`D:\ParallelIK\Release`）；下一次运行 `scripts\beta.ps1` 自动进入 `2.3.0-beta.2`。

## [2.2.0] - 2026-12-19

### 变更（桌面软件模式 · 移除网页模式）
- **彻底删除网页/云端协作模式，只保留本地运行的桌面软件模式**：移除公网隧道（tunnelmole / keepalive）、公网分享开关、8762 桥接配对与代理、网页端「云端计算 / 连接计算电脑」入口与浏览器本地算力扩展；删除 `extension/`、`runner/ComputeRunner.cs`、`runner/ParallelIK-ComputeRunner.exe`、`web/local_compute.js`、`scripts/open_public_page.ps1`、`scripts/publish_public.ps1`、`scripts/tunnel_watchdog.ps1`、`scripts/cloud_sync_watch.ps1`、`打开ParallelIK公网页面.bat`、`tools/tunnelmole/`、`tools/cloudflared.exe` 及旧版 ComputeRunner / LocalAccelerator 分发包。桌面端现在只做两件事：守护 `127.0.0.1:8760` 本机计算服务 + 用 Edge/Chrome `--app` 独立窗口打开桌面工作台（无地址栏/标签页、独立 Profile，不再回退普通浏览器）。
- **桌面端 v2.2.0 主面板重做（4 张卡片）**：① 本机计算服务（在线状态/延迟/目录/更改目录/重启 + CPU·内存·仅监听 127.0.0.1:8760 声明）；② 桌面工作台（一键打开独立应用窗口、置前/还原已有窗口）；③ 版本与更新（检查更新 / 下载并安装更新 / 最新说明 / 版本库下拉 + 切换并重启 / 打开版本库）；④ 运行日志。托盘仅保留打开工作台/显示主面板/重启服务/退出。启动配置迁移：`Program.Main` 读取配置后立即清理旧键 `webUrl` / `port` / `publicShare`，只保留 `studioDir` / `releaseDir` / `feedUrl` / `versionsDir`。
- 桌面端可用性加固：启动健康快探 1.5 s；`Ensuring` 标志防止健康定时器重复自动重启；`StopIfOwned` 用 `taskkill /F /T` 结束整棵进程树，解决 Windows venv 启动器 + 子解释器导致的后端残留；`KillOrphans` 扩展清理旧版 ComputeRunner、tunnelmole、keepalive。

### 修复 / 稳定更新
- **本地版本库更新链路全面加固**（`runner/StudioApp.cs` ReleaseManager）：
  - `Check`：支持本地 `releases\` 或 `feedUrl` 静态更新源，HTTP 3 次重试。
  - `Install`：**强制校验安装包大小与 64 位 SHA-256**，缺失或不符立即中止且当前版本不受影响；在版本库同卷 `.stage_v<ver>_<guid>` 临时目录解压组装 → `.old_` 备份 → 目录改名原子落位到 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\`，失败自动回滚旧目录；写入 `installed.json`（含 exe SHA-256）。
  - `IsInstalled`：切换前重新校验 `installed.json` 的 SHA-256 与当前 exe 一致，防止半安装版本被启动。
  - `ScheduleLaunchForPid`：切换时隐藏等待旧进程完全退出（超时则停掉旧进程）再启动新 exe，避免单实例 Mutex 抢占竞态；新版本自动拉起本机计算服务并打开桌面工作台。
- 移除网页端与公网分享相关的 CORS/桥接依赖（保留后端本地 CORS 以兼容测试与本地工具）。

## [2.1.2] - 2026-12-19

### 修复
- **运动动画方式 B（录制路径 · 多项式速度）「明明做了很多动作，生成出来动作很少」**：根因不是采集丢点，而是旧版用「一条全局低阶多项式」拟合整条录制轨迹——多段/往复/折返动作被单一低阶多项式平均成很小的平滑摆动（377 个路点 / 1612.91 mm 录制折线，全局 3 阶只剩约 50 mm；复现 342.51 mm → 3 阶 2.43 mm、残差 112° 且无任何提示）。
  - **默认路径拟合改为「分段三次保形多项式（PCHIP / Fritsch–Carlson 保形 Hermite 样条）」**（`par_ik/session.py`）：对每个驱动按末端弧长参数 u 逐段插值，逐点严格通过全部录制路点（残差 0），节点处速度连续、极值处导数为 0 不过冲；新增 `path_mode` 参数（`spline` 默认 / `global` 保留旧行为），返回 `path_mode_label / poly_segments / recorded_polyline_mm`；路径预览采样由 33 点提升为 ≥65–257 点，避免多段折线长度被低估导致时长过短；单次录制帧数上限 360 → **720**（内部上限 1200），前端采集上限 600 → **1200**。
  - **全局单多项式模式保留但加保护**：前端新增「路径拟合方式」下拉（默认分段三次多项式；选全局才显示「全局多项式阶数」）；全局模式拟合偏差超限时给出明确警告（含各驱动最大偏差与建议切换分段样条），且生成轨迹与录制折线长度差异大时再给出一条警告，不再静默丢动作。
  - **录制采集完整性增强**（`web/app.js`）：录制中每一次 FK 滑块输入都入 FIFO 快照队列（上限 36，超限对半抽稀），由 `sendFkDrag` 按顺序逐个求解采集，不再因「单请求在途只发最新值」丢掉中间动作；点「停止录制」时若仍有排队快照，先显示「正在收尾：补采排队中的 N 个快照」并在队列排空后自动结束；续录（继续录制）沿用上次时间基，采集用时不再从 0 重算。
  - 生成结果文案与调试句柄补充路径拟合方式、分段数、录制折线长度与拟合残差说明。

## [2.1.1] - 2026-12-19

### 修复
- **根治 STEP 导入「生成 USD 与进入建模计算」反复报「会话不存在或已过期」**（v1.stp 上传后重试必现）。根因是 Windows 上 `SO_REUSEADDR` 允许同一 8760 端口被两个后端同时监听：STEP 上传期间 `/api/health` 可能超过桌面端 1.5 s 探针超时，桌面端误判「本机计算服务离线」并再次拉起一个新的 python 后端；新后端内存会话表为空，请求一旦落到它就会报会话失效。
  - **后端独占端口 + 单实例预检**（`par_ik/server.py`）：Windows 下 `StudioHTTPServer` 以 `SO_EXCLUSIVEADDRUSE` 独占绑定 8760，杜绝同端口双绑定；`serve()` 启动前先探测 `/api/health`，若已有 ParallelIK 后端在运行则打印提示并直接退出（退出码 0），不再产生「并存的第二个后端」。
  - **桌面端健康探测防误判**（`runner/StudioApp.cs`）：两段式 `CheckHealth()`（1.5 s 快探失败后以 15 s 长超时复探，重计算/大文件上传期间不再被误判离线）；端口 8760 仍被监听时只等待其恢复响应，绝不重复启动 python。
  - **网页端 STEP 会话失效自动恢复**（`web/app.js`）：保存最近上传的 STEP 文件与已填好的 Link / 运动副 / 碰撞配置；`/api/step/build` 若返回会话失效，自动重新上传同一文件 → 恢复原配置 → 重试生成，并提示「已自动恢复会话并保留原配置」，用户无需重新选文件、重配运动副。
  - 会话失效错误文案补充提示「本机计算服务可能刚重启」；CHANGELOG 去除重复的 v2.1.0 段落。

## [2.1.0] - 2026-12-19

### 新增
- **3D 视口右键零件显隐**：3D 视口中右键短按零件弹出显隐菜单（`隐藏此零件` / `仅显示此零件（隔离）` / `反转隐藏` / `显示全部` / `隐藏全部`）；右键短按空白处弹出全局菜单（`反转隐藏（可见 ⇄ 隐藏）` / `显示全部` / `隐藏全部`）；模型树 Link 行右键共用同一菜单。
- 隐藏后左上角 HUD 出现「已隐藏 N / M 个零件」提示条，可一键「⇄ 反转隐藏」「显示全部」；隐藏集合与模型树 `◉` 按钮、工具栏「全部显示」共用。
- 右键拖动仍为平移/旋转导航（不弹菜单）；拾取模式下右键仍取消拾取；STEP 阶段整组隐藏的 Link 特征面同步退出 3D 拾取与悬停；亮/暗主题配色适配；Esc / 点击外部 / 滚轮 / 失焦关闭菜单。
- **本地版本管理与双周发布**：新增 `VERSION`、`CHANGELOG.md`、`releases/manifest.json`、`releases/latest.json` 与一键发布脚本 `scripts/release.ps1`（自动化测试 → csc 编译 → 打包 → SHA-256 → 更新清单 → 计算下次发布日期；支持 `-Status` / `-List` / `-Verify` / `-DryRun`）。
- 桌面端主面板新增「**版本与更新（本地软件管理）**」卡片：当前/最新版本、双周节奏与下次计划发布日期、`检查更新`、`下载并安装更新`（SHA-256 校验后解压到 `%LOCALAPPDATA%\ParallelIK\versions\vX.Y.Z\`）、已安装版本下拉 + `切换并重启`（可回滚）、`打开版本库`。
- 新增 `docs/RELEASE_GUIDE.md` 开源发布指南（版本规范、双周节奏、发布步骤、更新源托管、本地版本管理与回滚、开源前清单）。

## [2.0.0] - 2026-12-19

### 新增
- 一体化桌面软件 `ParallelIK-Studio.exe` v2.0.0：本地优先（Edge/Chrome `--app` 应用窗口直连 `127.0.0.1:8760`）、本机计算服务守护（离线自动重启）、内置公网隧道保活（keepalive.mjs，热更新公网地址）、公网分享开关、桥接与配对服务（8762）、托盘常驻、单实例唤醒（`--minimized` / `--open`）。
- 崩溃恢复：原生 `CreateProcess(bInheritHandles=false)` 启动子进程（根除强杀后 8762 幽灵端口）、启动清理孤儿（旧应用窗口 / keepalive）、应用窗口 Profile 复位与最小化自动还原置前。

## 更早版本

- 1.x 阶段（网页端 + v1 桌面运行器 `ComputeRunner.cs` / 浏览器扩展本地算力加速 / 运动学与螺旋理论 / STEP·URDF·USD / 运动动画 / 逆动力学 / USD 物理导出等）见仓库历史、`README.md` 与 `docs/selfcheck/selfcheck_report.md`。
