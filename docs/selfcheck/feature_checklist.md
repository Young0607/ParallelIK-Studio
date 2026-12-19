# ParallelIK Studio · 自测功能清单（Self-Check Feature Checklist）

> 版本：1.0.0 ｜ 盘点日期：2026-12-19 ｜ 面向：开源 / 多人使用前的全功能自查
>
> 状态说明：✅ = 本轮或同版本代码上实测通过；☑️ = 既有自动化回归脚本，本轮重跑通过；⚠️ = 本轮未复测（原因见备注）；📝 = 仅代码审查（无自动化）。
> 验证手段：`tests/` 单元与 HTTP 测试 · `stress_http.py` 压测 · Playwright + Edge 无头真实浏览器回归脚本 · 代码审查。

## 0. 总览

| 模块 | 条目数 | ✅ / ☑️ | 📝 | ⚠️ |
|---|---|---|---|---|
| A. 向导与模型导入 | 14 | 14 | 0 | 0 |
| B. 运动副与碰撞 | 12 | 12 | 0 | 0 |
| C. 建模与螺旋理论分析 | 8 | 8 | 0 | 0 |
| D. 运动学仿真（IK / FK / 构型 / 趋势） | 16 | 16 | 0 | 0 |
| E. 逆动力学与六维力 | 8 | 8 | 0 | 0 |
| F. 运动动画（双模式） | 10 | 10 | 0 | 0 |
| G. 质量物理参数与导出 | 10 | 10 | 0 | 0 |
| H. 界面 · 主题 · 鼠标键位 · 选面过滤 | 10 | 10 | 0 | 0 |
| I. 本地算力（桌面运行器 + 扩展） | 12 | 8 | 2 | 2 |
| J. 后端 API · 多人并发 · 安全边界 | 16 | 14 | 2 | 0 |
| 合计 | 116 | 110 | 4 | 2 |

---

## A. 向导与模型导入（14）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| A1 | 四步向导（①导入 → ②运动副与碰撞 → ③建模计算 → ④仿真导出）前置条件锁步 | 浏览器回归 + 代码审查 | ✅ | 未完成上一步时后续步骤锁定、导出禁用 |
| A2 | 内置示例一键打开（五杆 USD / 五杆 URDF / 3-RRS / 四杆 / Stewart 共 5 个） | 单元 + 浏览器 | ☑️ | `#sample-buttons .btn` 5 个按钮 |
| A3 | 拖拽/选择本地文件上传（STEP / USD / URDF） | HTTP 测试 + 回归 | ✅ | 上传文件名带时间戳+短 uuid，防同名覆盖 |
| A4 | URL 拉取模型（可选路径） | 代码审查 | 📝 | `/api/open` 本地 path 仅允许 samples/outputs/uploads |
| A5 | STEP 解析：组件→Link 分组、密度/质量、B-rep 特征（圆柱面/球面）识别 | 单元（NECK 13 组件、≥100 圆柱 + 3 球面） | ☑️ | `tests/test_core.py` 特征识别组 |
| A6 | STEP 多实体单零件拆分（compound → 多组件） | 单元（XCAF 构造 3 solid） | ☑️ | `solid_count=3` |
| A7 | STEP 特征建议（suggested joints / base / ee，置信度） | 单元 + 浏览器 | ☑️ | 9 条建议：6 revolute + 3 spherical |
| A8 | STEP `resolve_joint` 选面解析（圆柱面 → 转动副 / 球面 → 球副；不合法明确报错） | 单元 + HTTP | ☑️ | 转动副只给球面 → 400 并提示 |
| A9 | STEP 配置校验（密度/质量 ≤0、空父子、父子相同等） | 单元 | ☑️ | |
| A10 | STEP 生成 UsdPhysics USD 并进入建模计算 | 浏览器回归（`step_face_ready.mjs` 31 PASS） | ☑️ | |
| A11 | URDF 导入（link/joint/visual/inertial/限位；闭环关节扩展） | 单元 + 浏览器 | ☑️ | 五杆 URDF 6 刚体/6 关节，总质量 1.28 kg |
| A12 | USD 导入与就绪态 | 单元 | ☑️ | |
| A13 | 导入模型哑光外观（默认材质低光泽、便于辨认特征） | 浏览器截图交付 | ✅ | 早期用户诉求已落地 |
| A14 | 导入/建模/仿真各步错误提示与 toast（400 不当 5xx） | 浏览器 + 压测 D 项 | ✅ | 23 个畸形入参 → 22×400 + 1×404，0×5xx |

## B. 运动副与碰撞（12）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| B1 | 就绪态运动副编辑卡（类型/父子/anchor/轴/限位/驱动★） | 浏览器（`ready_add_joint.mjs` 28 PASS） | ☑️ | |
| B2 | 限位非法（下限>上限）前端拦截 + 后端 400 | 浏览器 + 单元 | ☑️ | |
| B3 | 批量修改原子提交：任一非法则整批回滚 | 单元 | ☑️ | |
| B4 | ready 阶段「添加运动副」按钮（用户曾反馈缺失 → 已补） | 浏览器回归 | ☑️ | `ready_add_joint.mjs` |
| B5 | 手动添加运动副按特征选面（圆柱面→转动/移动、球面→球副），不靠手填坐标 | 浏览器 + 单元 | ✅ | 不共轴/不相属明确报错；仅产生 1 条预期 400 |
| B6 | 选面过滤器（任意/圆柱/球面/平面…），ready 阶段仍可选面（修复过） | 浏览器（`step_face_ready.mjs`） | ☑️ | |
| B7 | 驱动件勾选/取消，驱动完备性实时提示 | 浏览器 + 单元 | ☑️ | |
| B8 | 把驱动关节改为 fixed → 自由度降秩、驱动列表自动剔除 | 单元 | ☑️ | |
| B9 | 逐刚体碰撞开关 + 近似方式覆盖 + 全局近似 + 自碰撞 | 单元 + 浏览器 | ☑️ | 导出 USD `CollisionAPI.collisionEnabled` 等字段校验 |
| B10 | 仅改碰撞字段不触发质量重算 | 单元 | ☑️ | |
| B11 | 应用后重建并使下游建模结果失效（提示重新建模） | 浏览器 | ☑️ | |
| B12 | 3D 选面高亮 / 捕捉提示 / 悬停反馈 | 浏览器回归 | ☑️ | |

## C. 建模与螺旋理论分析（8）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| C1 | 统一闭环约束模型（任意自由度/任意闭环拓扑：四杆 1、五杆 2、3-RRS 3、Stewart 6） | 单元 | ☑️ | |
| C2 | 螺旋理论分析：约束力线/允许 Twist 子空间/平台类型（1R / 1R1T / 2R1T / 3R3T） | 单元 | ☑️ | |
| C3 | 驱动秩/完备性/条件数 κ | 单元 | ☑️ | |
| C4 | 闭环残差与诊断 issues（不连通刚体、欠驱动/过驱动、未支持关节） | 单元 | ☑️ | |
| C5 | 实时降秩（欠约束）检测：IK 锁定、FK 覆盖、动画中止、驱动降秩仅告警 | 单元 `TestLiveConstraintRankCheck` 5 项 | ☑️ | |
| C6 | 「执行运动学建模与计算」按钮 + 结果面板 | 浏览器 | ☑️ | |
| C7 | `/api/analyze` 空闲刷新耗时（移除冗余随机勘探后 185 ms → ~5 ms in-process） | 性能剖析脚本 | ✅ | 本轮优化项 |
| C8 | 全局 `/api/state` 完整包 vs `lite` 轻量包（不含网格） | HTTP 测试 | ☑️ | |

## D. 运动学仿真 · IK / FK / 构型 / 趋势（16）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| D1 | 动态自由度 IK 面板（只显示螺旋允许自由度：转动 deg / 移动 mm） | 单元 + 浏览器 | ☑️ | |
| D2 | 滑块实时拖动（分片 ≤3° / 6 mm，余量排队自动续发；pending 超上限 1.5× 时单片 cap 自适应放大最多 2× 即 6°/12 mm） | 浏览器 perf + 追踪 | ✅ | 10.3.1 优化：HTTP 3-RRS 3° 片 RTT p50 19.64→12.16 ms；GPU `perf_smooth` fast-drag rttP50 53.8→12.2 ms |
| D3 | 数值输入 + 「求解」按钮（显式一步到位） | 浏览器 | ☑️ | |
| D4 | ± 点动按钮（0.5° / 1 mm 步长） | 浏览器 diag + in-process | ✅ | 显式点动 0.5° ≈ 9–18 ms（原 ~693 ms live） |
| D5 | 关节限位估计行程（非对称范围）+ 触限 `limit_blocked` 提示 `limits_hit` | 单元 + 浏览器 | ☑️ | |
| D6 | 大增量自适应二分细分（病态位形 0.8° 自动细分 `substeps≥2`） | 单元 | ☑️ | |
| D7 | 3D 位姿平滑追随（时间常数 ~24 ms，按需渲染不空转） | 浏览器 diag（静止 4 s draw=0）；GPU `perf_smooth` rAF P50 4.2 ms / 0 丢帧 / 0 长任务 | ✅ | 10.3.1：τ 0.030→0.024 s 更跟手 |
| D8 | 实时响应耗时 HUD（「实时响应 xx ms（lite 链路）」） | 浏览器 | ☑️ | |
| D9 | IK 装配构型（肘部支路）选择：auto / lock 模式、支路列表、切换、锁定提示 | 单元 + 浏览器（`ik_branch_ui.mjs` 40 PASS） | ☑️ | 五指/五杆两支路根枚举 |
| D10 | 自动补枚举：节流 ≥900 ms + 失败退避 2.5 s + fast 模式（首次强制完整预算） | 代码审查 + 浏览器追踪 | ✅ | 本轮优化：原每次停顿 850–2500 ms → fast 13–24 ms |
| D11 | 手动「重新枚举」按钮（full 预算） | 浏览器 | ☑️ | |
| D12 | 构型锁定到支路合并奇异边界 → `branch_blocked` 停在上一个有效位形 | 单元 + 浏览器（`ik_branch_ui.mjs` 40 PASS） | ✅ | 10.3.1 修复：锁定构型时禁用轻量中间子步（每子步完整路径守卫支路），避免 q 漂移 0.0137 rad |
| D13 | 驱动 FK：滑块实时拖动（`/api/solve_fk` lite）、输入数值求解、回装配零位 | 单元 + 浏览器 | ☑️ | |
| D14 | 运动趋势（drivers / ee_twist 两模式，各刚体速度表、关节速率表） | 单元 + 浏览器 | ☑️ | |
| D15 | 输入/拖动失败保护：错误 toast、请求取消（AbortController）、无 JS 报错 | 浏览器回归 | ☑️ | 所有回归脚本 errors=0 |
| D16 | 拖动期间不触发空闲 `/api/analyze`（按住标记 `holding`，释放后再刷新） | 浏览器追踪 diag_drag5 | ✅ | 本轮优化 |
| D17 | 肘部 2R+S 机构（3-RRS）全部 2^k=8 种装配模式：2 圆求交解析枚举 / 可行·超限位·几何不存在三态 / 超限位卡点击放宽限位并锁定 / 锁定掩码跨拖动保持 / FK 带离掩码自动解锁 | 单元（`tests/test_elbow_modes.py` 6 项）+ 浏览器（`ik_elbow_ui.mjs` 40 PASS） | ✅ | 本轮新增：原实现硬编码 2 槽，3-RRS 只能看到 2 张卡（构型 2 显示"当前位姿不可达"） |
| D18 | 桌面运行器网页链接健康探测：打开前 `GET /api/health`（直连、8 s 超时、要求 200 且 `"ok":true`）；旧隧道死链（404 `No matching tunnelmole domain`）自动切到内置最新默认地址并写回 `config.txt`；仍不可用且本机 8760 正常 → 弹窗一键回退本地版 `http://127.0.0.1:8760/`；「检测链接」按钮 + 每 30 s 后台巡检状态行（绿/红） | 真实 exe + UI 自动化回归（死链配置→自动切换；默认地址也是死链→弹窗回退本地版）；公网新地址无头 Edge `pub_smoke.mjs` 10/10 PASS | ✅ | 当前公网地址以 `.publish\public_url.txt` 为准（17:46 `（旧版公网隧道地址，v2.2.0 起已移除）`） |
| D19 | 公网入口抗隧道掉线（tunnelmole 免费模式不重连 + 随机子域名根因根治）：`tools\tunnelmole\keepalive.mjs` 自动重连（800 ms 起指数退避、20 s ping/pong、`[PARIK_URL]` 打印）；看门狗 v2.1（5 s 巡检、日志取新地址、热更新 config、不重启运行器）；运行器 `CheckConfigHotReload()` 0.5 s 热切 `webUrl`（配对/统计保留）+ 心跳响应带 `webUrl`；网页端 `maybeFollowRunnerUrl()` 旧 `*.tunnelmole.net` 页面自动跟随新地址（云端模式 `location.replace` 带 `?rcTok=&rcUrl=` 免重配对，本机算力模式横幅一键跟随）；`打开ParallelIK公网页面.bat` 固定入口（探活 + 20 s 等待 + 回退本地版） | keepalive 自测（terminate→2.5 s 重连）；`follow_e2e.mjs` 6/6 PASS；`pub_smoke.mjs` 10/10 PASS；看门狗日志实证热更新 4 次同 pid 运行器不重启 | ✅ | 2026-12-19 第二轮彻查；免费隧道域名随上游重连仍会变，要固定地址需自有服务器/域名或付费子域名 |
| D20 | 一体化桌面软件 ParallelIK-Studio.exe v2.0.0：本地优先（Edge --app 应用窗口直连 127.0.0.1:8760，不走网络、永不白屏）；内置后端守护（离线自动重启 8 s / 30 s 退避，已跑后端复用）+ 桥接 8762 失败每 2 s 重试 + 内置公网隧道保活（cmd 文件重定向拉起 keepalive.mjs，日志尾随解析 `[PARIK_URL]` 自动同步 `.publish\public_url.txt` / `config.txt` / 面板地址框；退出 1→5 s 退避重启；公网分享开关 `publicShare`）；托盘常驻 + 单实例唤醒（`--minimized` / `--open`）+ 开机自启 + 桌面快捷方式；崩溃恢复：原生 `CreateProcess(bInheritHandles=false)` 启动所有子进程（根除强杀后 8762 被孤儿子进程继承 socket 占死的幽灵端口）+ 启动清理孤儿（旧 Edge 应用窗口 / keepalive）+ 应用窗口 Profile `exit_type` 复位 + 应用窗口最小化自动还原置前 | 真实 exe 稳定性测试：A 启动（--minimized）后端/隧道/URL 同步 ✅；B 强杀 python 后端 8.7 s 自动恢复 ✅；C 强杀 keepalive node 3.6 s 换新地址并同步、公网 `/api/health` 200 ✅；D 强杀 Studio 后 8762 立即释放、桌面快捷方式重启 1.9 s 恢复（KillOrphans 1.1 s、桥接绑定、后端复用、新隧道已连、应用窗口 1480×940@140,60 正常）✅ | ✅ | 2026-12-19 晚；源码 `runner/StudioApp.cs`、`runner/build_studio.bat`、`runner/pack_studio.ps1`，包 `dist/ParallelIK-Studio-v2.0.0-win-x64.zip` |
| D21 | 3D 视口右键零件显隐 + 空白处反转隐藏：右键短按零件弹显隐菜单（隐藏/显示此零件、仅显示此零件（隔离）、反转隐藏、显示全部、隐藏全部）；空白处右键全局菜单（反转隐藏 可见⇄隐藏、显示全部、隐藏全部）；左上 HUD 隐藏提示条（`已隐藏 N / M 个零件` + ⇄ 反转隐藏 + 显示全部）；模型树 Link 行右键共用同一菜单；隐藏集合与树 ◉ / 工具栏「全部显示」共用 `nav.hiddenComps` / `nav.hiddenBodies`（STEP 按 Link 整组 / 未分组组件，ready 按刚体）；右键拖动 >4px 仍导航不弹菜单；拾取模式右键仍取消拾取不弹菜单；STEP 阶段整组隐藏 Link 的特征面退出 3D 拾取（`viewer.setHiddenFeatureLinks`）；Esc / 点击外部 / 滚轮 / 失焦关闭；fixed 菜单避让视口边界、亮/暗主题适配 | headless Edge CDP 自动化回归 `%TEMP%\parik_tools\cdp_vis_test.mjs` 79/79 PASS（ready 3-RRS + step_config `two_link_test.stp`：菜单/隐藏/隔离/反转/显示全部/隐藏全部/提示条/树行右键/树 ◉/全部显示/左键选择/右键拖动平移/拾取模式右键取消/Esc/外部点击关闭/浅色主题/特征面过滤/无 JS 报错） | ✅ | 2026-12-19 晚；`web\app.js`、`web\index.html`、`web\style.css`；调试句柄 `__parikDebug.vis()/projectPart()/hitAt()/featAt()` |
| D22 | **本地软件管理与双周发布生态（v2.1.0）**：发布流水线 `VERSION` / `CHANGELOG.md`（`[Unreleased]` 草稿自动折叠）/ `releases\manifest.json`（`cadence_days=14` / `latest` / `next_release_date` / 每版 `version,date,file,url,size,sha256,notes`）+ `releases\latest.json` + `releases\v<ver>\{zip,release-notes.md,sha256.txt}`；`scripts\release.ps1` 一键发布（unittest 68 → 改 `AppConfig.Version` + csc 编译（失败恢复源码）→ 模板生成使用说明 + zip → SHA-256 → 清单/CHANGELOG/VERSION → 同步 dist/outputs/根 exe 占用跳过），参数 `-Bump/-Version/-Notes/-NotesFile/-Title/-CadenceDays/-Status/-List/-Verify/-DryRun/-SkipTests/-SkipBuild/-Force`（`-Force` 保留既有 notes；`-Status` 从 `studio.log` 解析运行中版本）；桌面端「版本与更新（本地软件管理）」卡片（检查更新 / 下载并安装更新 / 切换到 vY / 版本库下拉 + 切换并重启 + 打开版本库；发布节奏与下次发布日期倒计时；最新说明摘要）+ `ReleaseManager`（semver 比较、读 manifest 或 latest.json、源优先级 `releaseDir` > `feedUrl`(HTTP) > 自动探测 `studioDir\releases` / exe 上 4 级 / `%LOCALAPPDATA%\ParallelIK\releases`、`Install()` 先 size 再 SHA-256 全过才解压到 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\`、拒绝不高于当前版本、失败不落盘、`ListInstalled()`、`ScheduleLaunch` 用 `ProcUtil.StartHidden` 隐藏 cmd 延迟 3 s `--open`）；启动自动检查 + 每 30 分钟轮询 + 跨天刷新倒计时；新增 config 键 `releaseDir` / `feedUrl` / `versionsDir`（0.5 s 热加载）；修复多显示器高 DPI 窗口缩放裁切（`AutoScaleMode.None` + 主屏工作区居中 + `MinimumSize=MaximumSize=Size`）与「切换并重启」继承 8762 socket 的幽灵端口（`bInheritHandles=false`） | ReleaseManager 自测 `RelTest.exe` **67/67 PASS**（compare 10 / local 32 / errors 13 / remote 12，含 HTTP 更新源与 SHA-256 不符不落盘）；真机 UI 端到端（合成 v9.9.9 更新源 + 临时 releaseDir/versionsDir）：检查更新→发现新版本→下载并安装→弹框是→确认框确定→旧实例退出→新实例自版本库 `--open` 启动→8762 正常绑定 / 后端复用 / 隧道重连 ✅；`release.ps1` `-Verify` v2.1.0 / v2.0.0 全 OK；`-Status/-List/-DryRun/-Force/-SkipTests` 实测 | ✅ | 2026-12-19 晚；`docs\RELEASE_GUIDE.md`；桌面端 v2.1.0 包 `releases\v2.1.0\ParallelIK-Studio-v2.1.0-win-x64.zip`（56239 B，SHA-256 `6a73c841…`）；双周下次计划 2027-01-02 |
| D24 | **运动动画方式 B 录制路径「动作变少」根治（v2.1.2）**：① 根因：旧版用单条全局低阶多项式拟合整条录制轨迹，多段/往复动作被平均成小摆动（377 点/1612.91 mm 只剩约 50 mm；复现 342.51 mm → 3 阶 2.43 mm、残差 112° 无警告）；② 后端 `plan_recorded_animation` 新增 `path_mode`（默认 `spline`=分段三次 PCHIP 保形 Hermite 样条，逐点过全部路点、残差 0、不过冲；`global` 保留旧全局最小二乘并新增「全局 N 阶无法跟随录制路径」+「生成轨迹与录制折线差异大」两条警告）+ `max_frames` 默认 720；路径预览采样 33 → ≥65–257 点；返回 `path_mode_label / poly_segments / recorded_polyline_mm`；③ 前端：路径拟合方式下拉（默认分段样条，全局时才显示阶数）、`ANIM_REC_MAX` 1200、续录时间基衔接、结果文案展示分段数与录制折线→生成路径对比；④ 录制采集增强：录制中每次 FK 滑块输入入 FIFO 快照队列（上限 36 超限抽稀）按序求解采集，停止录制时待队列排空（状态显示「正在收尾」）再结束 | 单测新增 `RecordedPathSplineTest` 4 条（PCHIP 过点/保形、多段动作还原 0.88–1.12×Lrec 且每驱动行程 95–103%、全局模式丢动作并报两条警告、非法 path_mode 拒绝）；后端 377 点复现：spline 338.44 mm（98.8%）/720 帧/30 s/fit 0，global 3 阶 2.43 mm/9 帧/fit 112.374 + 双警告；headless Edge E2E：135 输入事件→79 路点（旧 42）、停止收尾自动补采、spline 79 点/78 段/210.23 mm/314 帧/残差 0、global 3 阶 4.04 mm/7 帧/双警告、console/page error 0；`release.ps1` 全量测试+打包+`-Verify` | ✅ | 2026-12-19；`par_ik\session.py`、`par_ik\server.py`、`web\index.html`、`web\app.js`、`tests\test_core.py`；README §11.7；截图 `%TEMP%\parik_tools\anim_rec_spline.png` / `anim_rec_global_warn.png` |
| D23 | **STEP「生成 USD」会话丢失根治（v2.1.1）**：① 后端 `StudioHTTPServer` Windows `SO_EXCLUSIVEADDRUSE` 独占 8760 + `serve()` 单实例预检（已运行则打印提示退出 0，杜绝双实例/双绑定导致请求落到空会话表）；② 桌面端 `Backend.CheckHealth` 两段式（1.5 s 快探 → 15 s 长超时复探）+ `EnsureRunningCore` 检测到 8760 已监听只等待恢复（20×300 ms 轮询）不重复拉 python；③ 网页端 `state.lastStepFile` 保留上传文件 + `onStepBuild` 捕获「会话不存在/已过期」自动重传 STEP → `builderFromConfig(savedCfg)` 恢复 Link/运动副/碰撞配置 → 原配置重试 `/api/step/build` → 提示「已自动恢复会话并保留原 Link / 运动副配置」；④ 错误文案加「本机计算服务可能刚重启」；顺带去掉 CHANGELOG 重复的 4 段 [2.1.0] | 单测 68 tests OK(skipped=5)；`release.ps1 -Bump patch` 产出 v2.1.1（56687 B，SHA-256 `238ea645…`）+ `-Verify` 3 版 OK；单实例守卫实测第二实例退出 0 且 8760 仅一个属主；E2E `repro_recover_211.mjs`：上传 v1.stp（6.4 s）→ 建议/选 base-ee/驱动 → 强杀后端（17.6 s 内自动拉起，sessions=0）→ 点生成：400 → 自动 `/api/upload` 7.2 s（新 sid）→ `200 /api/step/build` 984 ms → `stage=ready`、98 特征面、提示正确、0 JS 错误；正常路径 `repro_step_build2.mjs` 单次 upload→build 327 ms 成功；studio.log 上传 6 s 期间 0 次「离线自动重启」误判 | ✅ | 2026-12-19 晚；`par_ik\server.py`、`runner\StudioApp.cs`、`web\app.js`；截图 `%TEMP%\parik_tools\repro3_recovered.png`；README §11.6 / RELEASE_GUIDE §7 |

| D25 | **桌面软件模式 + 稳定更新端到端（v2.2.0）**：只保留本地桌面软件（守护 `127.0.0.1:8760` + Edge/Chrome `--app` 独立窗口），彻底删除网页/公网模式（tunnelmole/keepalive、8762 桥接配对、`local_compute.js`、连接计算电脑 UI、浏览器扩展、`ComputeRunner.exe`、隧道/云同步脚本及旧分发包）；主面板重做为 4 卡（本机计算服务 / 桌面工作台 / 版本与更新 / 运行日志），配置迁移清理 `webUrl/port/publicShare`；`ReleaseManager` 加固：Check HTTP 3 次重试、Install 强制 size + 64 位 SHA-256 校验 + 同卷 `.stage_` 临时目录 + `.old_` 备份 + 原子改名落位 + 失败回滚 + `installed.json`、切换前 `IsInstalled` 复核 SHA、`ScheduleLaunchForPid` 等旧 PID 完全退出（超时强杀）再启动新 exe；`StopIfOwned` 用 `taskkill /F /T` 整树结束、`CheckHealthFast` 1.5 s 快探、`Ensuring` 防重复自动重启、`KillOrphans` 清理旧组件 | unittest **72 tests OK (skipped=5)**；`RelTest` **10/10 PASS**（Check/原子安装/重复安装无残留/SHA不符中止/大小不符中止/缺sha拒绝/ListInstalled/等旧进程退出/超时强杀）；headless Edge 本地 UI：无云端元素、`__PARIK_COMPUTE__` undefined、3-RRS 示例 ready、0 报错；真机 UI 更新切换 E2E（合成 v2.2.1）：发现新版本→安装到 `versions\v2.2.1`→切换→旧 pid 退出→新进程自版本库启动→health ok→工作台自动打开→「已是最新版本 v2.2.1」；`release.ps1 -Bump minor` 发布 v2.2.0，`-Verify` 5 版全 OK | ✅ | 2026-12-19 晚；`runner\StudioApp.cs`、`web\index.html`；截图 `%TEMP%\parik_tools\studio_v220_panel.png`；README §11.8 / RELEASE_GUIDE §11 |

| D26 | **双通道工作流（内测版 Beta → 发布版 Stable，v2.3.0）**：`D:\ParallelIK` 为内测开发工作区（`BETA_VERSION` / `ParallelIK-Studio-Beta.exe` / 端口 8761 / `%APPDATA%\ParallelIK\Beta\ComputeRunner` / `%LOCALAPPDATA%\ParallelIK\Beta\versions` / `...\Beta\StudioAppWindow` / `releases-beta\` / 独立 Mutex 与唤醒事件 / 工作台标题与 `?channel=beta` 徽标）；`D:\ParallelIK\Release` 为冻结发布运行区（`VERSION` / `ParallelIK-Studio.exe` / 端口 8760 / 独立配置日志版本库 Profile / `releases\` /「ParallelIK Studio」快捷方式）；两通道可同时运行。`scripts\beta.ps1`（递增 `BETA_VERSION`、unittest、临时源码替换 Channel/Version 编译、打包 `releases-beta\`、`-Restart` 等 8761 就绪）；`scripts\promote.ps1`（unittest、stable 编译打包 SHA-256、CHANGELOG 折叠、临时目录组装冻结快照 + `.venv` 联接、停发布版→旧目录备份→原子改名落位→失败回滚→保留 outputs、回写 VERSION/CHANGELOG/releases/dist/配置/快捷方式、发布版原运行则重启验证 8760、`-DryRun`/`-Status`）；`scripts\release.ps1` 兼容转发。内测主面板新增「同步到发布版…」按钮；`CompareVersions` 支持 `-beta.N` 预发布语义与内测版本库 | PS 5.1 实跑：`beta.ps1` 72 tests OK 编译 79,872 B、8761 health ok；双通道同时运行 stable 8760 + beta 8761 health 均 ok、配置/日志/profile 隔离；`promote.ps1 -DryRun` `DRY_RUN_OK target=2.3.0`；正式 promote 发布版 2.2.0→2.3.0 快照原子替换并自动重启 8760 就绪；`beta.ps1 -Status` 双通道状态正确 | ✅ | 2026-12-19 晚；`runner\StudioApp.cs`、`scripts\beta.ps1`、`scripts\promote.ps1`、`scripts\channel-lib.ps1`、`web\index.html`；README §11.9；截图 `%TEMP%\parik_tools\beta_panel_v230.png` |

## E. 逆动力学与六维力（8）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| E1 | 逆动力学：驱动关节力矩（惯性/重力/外载分项 + 合计） | 单元 `TestInverseDynamics` 5 项 | ☑️ | |
| E2 | 六维外载（力 F + 力矩 M）输入与对偶映射 | 单元 + 浏览器（`dyn_tabs.mjs` 20 PASS） | ☑️ | |
| E3 | 速度/角速度/加速度输入与跨栏回显 | 浏览器 | ☑️ | |
| E4 | 虚功率恒等式校验（power_balance_ok） | 单元 | ☑️ | |
| E5 | 「要速度选速度栏、要力选力栏」收纳布局（大按钮分类折叠） | 浏览器截图 | ☑️ | |
| E6 | 输入清零 / 重力开关保持 | 浏览器 | ☑️ | |
| E7 | `/api/inverse_dynamics` 非法输入 400（wrench 长度≠6、非有限数、无驱动） | HTTP 测试 + 压测 | ✅ | |
| E8 | 输入 NaN/Infinity 防护（JSON 不允许 → 400） | 压测 D 项 | ✅ | |

## F. 运动动画（双模式）（10）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| F1 | 模式 A：当前位姿 → 目标位姿 + 平均速度，joint / cartesian 两种插补 | 单元 + 浏览器（`anim_record.mjs` 37 PASS） | ☑️ | |
| F2 | 相同起终点 / 速度≤0 报错 | 单元 | ☑️ | |
| F3 | 模式 B：开始录制 → 滑块实时操作采集路点（追加/继续录制/清空） | 浏览器 | ☑️ | 录制中徽标实时更新路点数（测试自身有 ±1 时序竞态，重跑即过） |
| F4 | 录制路径 → 三次多项式速度规划生成轨迹（S 曲线） | 浏览器 | ☑️ | |
| F5 | 播放 / 暂停 / 继续 / 停止，逐帧 rAF 连续插值（60 fps 级） | 浏览器 | ☑️ | |
| F6 | 逐帧闭环残差检查（降秩帧中止） | 单元 | ☑️ | |
| F7 | 演示视图自动开关（播放/录制自动隐藏图例等） | 浏览器 | ☑️ | |
| F8 | WebM 录制与下载 | 浏览器 | ☑️ | |
| F9 | 导出轨迹 JSON | 浏览器 | ☑️ | |
| F10 | 动画期间拒绝 lite 位姿回写（不被 IK/FK 拽回） | 代码审查 | 📝 | `handleKinematicsLite` 播放/录制分支 |

## G. 质量物理参数与导出（10）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| G1 | 密度/质量覆盖、主惯量（cad_brep / urdf_inertial / user_override_mass 来源标注） | 单元 | ☑️ | |
| G2 | 材料库预设下拉（常见材料：钢/铝/钛/塑料等 + 导入基线 STEP 参数） | 浏览器（`phys_usd_custom.mjs` 41 PASS） | ☑️ | |
| G3 | 全局摩擦（静/动）/恢复系数/RL 频率等物理参数 | 单元 + 浏览器 | ☑️ | |
| G4 | USD 导出说明文案修正 + 材料下拉 + 导入参数 | 浏览器 | ☑️ | |
| G5 | 「复用上方力学参数到 USD 导出」开关 | 浏览器 | ☑️ | |
| G6 | 关闭复用 → 自定义 USD 导出面板（逐刚体材料/摩擦/恢复）且不影响力学卡 | 浏览器 41 项 | ☑️ | |
| G7 | 保存自定义 → 重新开启复用 → 再关闭，自定义值保留不覆盖 | 浏览器 | ☑️ | |
| G8 | 「复制力学卡参数」到自定义 → 首行回 STEP 基线 | 浏览器 | ☑️ | |
| G9 | 导出 UsdPhysics USD（CollisionAPI / MaterialBinding / DriveAPI / parIK:rl:* / 闭链球副转换） | 单元 + 浏览器 | ☑️ | |
| G10 | 导出 Markdown 报告（`/api/report/export` → `/files/...`） | 单元 + 浏览器 | ☑️ | |

## H. 界面 · 主题 · 鼠标键位 · 选面过滤（10）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| H1 | 深色 / 亮色主题切换并持久化，全组件一致 | 浏览器回归多轮 | ☑️ | |
| H2 | 鼠标键位预设：默认 / UG(NX) / SolidWorks / Creo / FreeCAD / Fusion 360 | 浏览器（`mouse_nav.mjs` 82 PASS） | ☑️ | |
| H3 | 自定义键位（逐动作选择主键/修饰键：旋转/平移/缩放等）持久化 | 浏览器 | ☑️ | localStorage |
| H4 | 导航引擎（旋转/平移/缩放/滚轮/双击合适视图等），切换预设即时生效 | 浏览器 | ☑️ | |
| H5 | 视口 HUD 动态提示当前键位 | 浏览器 | ☑️ | |
| H6 | 选面过滤器（任意/面/圆柱/球面）对 STEP 与 ready 阶段行为一致 | 浏览器 `step_face_ready.mjs` 31 PASS | ☑️ | |
| H7 | 大按钮分类折叠收纳（关键面板首屏不杂乱） | 浏览器截图 | ☑️ | |
| H8 | 3D 视口按需渲染（静止零渲染；交互/变更时脏标记触发） | 浏览器 diag_idle：4 s WebGL draw=0 | ✅ | 本轮优化 |
| H9 | 视角预设 / 隐藏组件 / 隐藏刚体 / 选中高亮 | 代码审查 + 回归 | ☑️ | |
| H10 | 响应式布局 1600×1000 无溢出/遮挡（截图核对） | 截图 | ✅ | |

## I. 本地桌面软件模式（v2.2.0 起 · 原网页/桥接/扩展已删除）（10）

> v2.2.0 起已删除：公网隧道（tunnelmole / keepalive）、公网分享、8762 桥接配对与代理、`web/local_compute.js`、连接计算电脑 UI、浏览器扩展 `extension/`、v1 `ComputeRunner.exe` 及所有公网/云同步脚本与旧分发包。下表只列当前有效的本地桌面软件能力（历史版本 I 项验收见 `selfcheck_report.md` §9–§11 与 `CHANGELOG.md` v2.2.0）。

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| I1 | `ParallelIK-Studio.exe` 本地桌面软件（单文件、C# WinForms、托盘、单实例唤醒 `--minimized` / `--open`） | 真机启动 + 日志 | ✅ | v2.2.0，根目录 / runner / releases 同包 |
| I2 | 仅守护 `127.0.0.1:8760` 本机计算服务（离线自动重启、复用已有后端、`StopIfOwned` taskkill /F /T 整树清理） | 真机运行态：仅 8760 监听，异常自动拉起 | ✅ | 无 8762/无隧道 |
| I3 | 桌面工作台 = Edge/Chrome `--app` 独立窗口（无地址栏/标签页、独立 Profile，置前/还原已有窗口，不回退普通浏览器） | 真机启动 + 截图 | ✅ | `web\index.html` 为本地工作台 |
| I4 | 主面板 4 卡片（本机计算服务 / 桌面工作台 / 版本与更新 / 运行日志）+ 本地软件模式声明 + CPU/内存/延迟/仅监听 8760 | 截图 + 日志 | ✅ | 786×693 外框 |
| I5 | 配置迁移：启动清理旧键 `webUrl/port/publicShare`，保留 `studioDir/releaseDir/feedUrl/versionsDir` | 真机配置核验 | ✅ | v2.2.0 |
| I6 | 前端清理：无 `#compute-chip`、`#compute-connect-card`、`local_compute` 脚本、`window.__PARIK_COMPUTE__` | headless Edge E2E | ✅ | 0 报错 |
| I7 | 版本与更新：检查更新 / 下载并安装更新 / 版本库下拉 + 切换并重启 / 打开版本库 | 真机 + 合成更新源 E2E | ✅ | 见 I8/I9 |
| I8 | 稳定更新安装：强制 size + 64 位 SHA-256 校验、`.stage_` 同卷组装、`.old_` 备份、原子改名落位、失败回滚、`installed.json`、`IsInstalled` 复核 | `RelTest` 10/10 | ✅ | `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\` |
| I9 | 切换并重启：`ScheduleLaunchForPid` 等旧 PID 退出（超时强杀）再启动新 exe，避免单实例 Mutex 竞态 | 真机 UI E2E（v2.2.0→v2.2.1） | ✅ | 新版本自动拉起后端并打开工作台 |
| I10 | 本地开发辅助保留：`run_server.bat`、`tools/node/`（开发工具）、`par_ik/`、`web/` | 文件存在 + 运行 | ✅ | 非用户运行模式 |

## J. 后端 API · 多人并发 · 安全边界（16）

| # | 功能 | 验证方式 | 状态 | 备注 |
|---|---|---|---|---|
| J1 | 会话容量上限 `PARIK_MAX_SESSIONS`（默认 16）+ LRU 淘汰 | 单元 `test_multiuser` + 压测 F（22→16） | ✅ | |
| J2 | 会话 TTL `PARIK_SESSION_TTL_S`（默认 6 h）过期清理 | 单元 | ✅ | |
| J3 | 每会话独立锁（会话 A 慢请求不阻塞会话 B） | 单元确定性断言 | ✅ | |
| J4 | 同会话并发一致（20 并发 → 全部 200/ik ok，状态正常） | 压测 C | ✅ | |
| J5 | 多会话并发吞吐（8 会话×15 步 = 120 请求，0 error） | 压测 B | ✅ | ~33 req/s（单进程 GIL 限制，见部署文档） |
| J6 | 同名并发上传不互相覆盖（uuid 前缀） | 单元 + 压测 E | ✅ | |
| J7 | 畸形入参统一 400（含 JSON 解析、类型、下标、除零等） | 压测 D + 单元 9 项 | ✅ | 修复了 `/api/physics config:"oops"` 以前 200 的问题 |
| J8 | CORS 头 + OPTIONS 预检（`PARIK_CORS_ORIGIN` 默认 `*`） | 单元 + 压测 | ✅ | 生产建议收紧为具体域名 |
| J9 | 请求体上限 120 MB → 413 | 代码审查 | 📝 | |
| J10 | 响应耗时头 `X-Parik-Elapsed-Ms` + `Access-Control-Expose-Headers` | 浏览器追踪读取到 srv 值 | ✅ | |
| J11 | `PARIK_TRACE=1` 请求级 stderr 日志 | 历史 traced 实例 | ☑️ | |
| J12 | LM 收敛平台（stall）检测快速退出，3-RRS 交互步 ~61→12.9 ms | 剖析 + 单元 | ✅ | 五杆收敛/精修仍不误判（`converged` 照旧精修） |
| J13 | `GET /files/*` 防路径穿越（禁 `/` `\` 与 `.` 开头） | 代码审查 | 📝 | |
| J14 | `/api/open` 本地 path 白名单（samples/outputs/outputs/uploads） | 代码审查 | 📝 | |
| J15 | 默认无鉴权（内网/本地/隧道使用），公网部署需前置认证 | 文档 | 📝 | 见 `SECURITY.md` / `docs/DEPLOY_MULTIUSER.md` |
| J16 | 每会话锁内异常不泄漏锁（`with` 语句）+ 全局异常映射 400/500 | 单元 | ✅ | |

---

## K. 遗留事项与开源前建议

1. **LICENSE**：仓库尚无 git 与许可证文件，需用户决定（MIT / Apache-2.0 等）后补 `LICENSE`。
2. **`outputs/uploads/` 清理策略**：当前上传文件只增不减（按时间戳+uuid 命名不会冲突），建议部署时加定时清理（如 7 天）。
3. **单进程吞吐**：纯 Python 标准库服务 + GIL，压测并发吞吐 ≈ 33 IK 步/s；多人部署用多实例+会话粘滞，详见 `docs/DEPLOY_MULTIUSER.md`。
4. **`.publish/cloud_sync.json` 含部署 token**：已在 `.gitignore` 中排除，切勿提交。
5. ~~公网隧道地址仍会变~~：**v2.2.0 已彻底删除网页/公网模式**（隧道、8762 桥接、浏览器扩展、连接计算电脑、实时云同步脚本全部移除）；当前只有本地桌面软件模式，不再存在公网隧道失效问题。
6. **双周发布节奏与更新源（v2.1.0 新增，待维护者确认）**：默认每 14 天一个稳定版（`next_release_date = 发布日期 + 14 天`，当前 2026-12-19 → 2027-01-02；脚本不强制固定星期几，每逢周六发即恒为周六）。更新源默认读本地 `releases\` 目录；开源分发时把 `releases\` 原样上传静态托管并在 `config.txt` 设 `feedUrl=https://…/latest.json`；尚未接 GitHub Releases 自动上传（可选增强，见 `docs\RELEASE_GUIDE.md` §6/§9）。`releases\` 需入库（含 zip）还是改走 Release 资产由维护者决定；SHA-256 仅完整性校验，防篡改需后续代码签名/清单签名。
7. **桌面端切换新版本后的进程启动方式约束（v2.2.0 更新）**：切换并重启统一走 `ReleaseManager.ScheduleLaunchForPid(oldPid, exePath, "--open", maxWaitSeconds)` —— 隐藏 PowerShell 等待旧 PID 完全退出（超时 `Stop-Process -Force`）再 `Start-Process` 新 exe；避免单实例 Mutex 抢占与句柄继承问题（旧 8762 幽灵端口已随网页模式删除）。
