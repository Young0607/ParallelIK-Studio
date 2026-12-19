# ParallelIK Studio 开源发布指南（本地软件管理 · 双周发布生态 · 双通道工作流）

> **v2.3.0（2026-12-19）起：双通道工作流（内测版 Beta → 发布版 Stable）**
> - 所有后续改动只在内测版工作区 `D:\ParallelIK` 进行（Beta：`ParallelIK-Studio-Beta.exe`，端口 8761，版本 `BETA_VERSION`，更新源 `releases-beta\`）。
> - 自测通过后运行 `scripts\promote.ps1`（或内测版主面板「同步到发布版…」按钮）同步到冻结发布运行区 `D:\ParallelIK\Release`（Stable：`ParallelIK-Studio.exe`，端口 8760，版本 `VERSION`，更新源 `releases\`）。两通道可同时运行、端口/配置/Profile/版本库/快捷键完全隔离。
> - 日常命令：内测构建 `scripts\beta.ps1 -Restart`；同步发布 `scripts\promote.ps1`；只校验 `scripts\promote.ps1 -DryRun`；双通道状态 `scripts\beta.ps1 -Status`。`scripts\release.ps1` 保留为兼容包装（转发到 `promote.ps1`）。详见 §12。
>
> 目标：让 ParallelIK Studio 桌面端像成熟开源桌面软件一样**可持续分发**——默认**每 14 天（双周）发布一个稳定版**，
> 一条命令完成「测试 → 编译 → 打包 → SHA-256 → 更新清单 → 计算下次发布日期」；用户端在桌面软件里
> 「检查更新 → 下载并安装更新（校验 SHA-256）→ 切换并重启」，并可在本地版本库里**任意切换 / 回滚**已安装版本。
>
> **v2.2.0（2026-12-19）起重要变化**：已**删除网页/公网模式**（tunnelmole 隧道、8762 桥接配对、`local_compute.js`、连接计算电脑、浏览器扩展 `extension/`、v1 `ComputeRunner.exe` 等全部移除）。桌面端只守护 `127.0.0.1:8760` 本机计算服务，并用 Edge/Chrome `--app` 独立窗口打开本地工作台。安装更新强制校验大小与 SHA-256、同卷临时目录组装后原子落位、失败自动回滚，切换时等旧进程完全退出再启动新 exe。下文 §6–§8 中涉及隧道/8762/公网分享的验收描述仅适用于 v2.1.x 历史版本；最新验证记录见 §11。

---

## 1. 双周发布节奏

| 概念 | 约定 |
|---|---|
| 发布节奏 | 默认 **每 14 天** 一个稳定版（`releases/manifest.json` 的 `cadence_days=14`；`release.ps1 -CadenceDays N` 可改） |
| 下次发布日期 | 脚本自动计算并写入 `next_release_date` = **发布日期 + cadence_days**（例如 v2.1.0 发布于 2026-12-19 → 下次 **2027-01-02**） |
| 固定星期几 | 脚本不强制；只要每次都在同一个星期几发版（如周六），`+14 天` 自然仍落在同一星期几 |
| 版本号 | 语义化版本 `MAJOR.MINOR.PATCH`（`VERSION` 为源真值）：`minor` = 新功能（常规双周版本，默认）；`patch` = 缺陷修复；`major` = 不兼容变更 |
| 发布内容 | 所有源码改动（`par_ik/`、`web/`、`runner/`、`scripts/`…）随仓库走；桌面端安装包 = `ParallelIK-Studio.exe`（单文件，约 102 KB）打包的 zip |

**节奏工作流（Recommended）**

1. **平时开发**（Day 0–13）：改动直接做；每完成一项功能/修复，把用户可见的变化写进 `CHANGELOG.md` 的 `## [Unreleased]` 段（脚本发布时会自动折叠成正式版本段落）。
2. **随时自查**：
   ```powershell
   pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Status   # 当前版本 / 最新版本 / 下次发布还剩几天 / Unreleased 草稿条数 / 运行中的程序 / 版本库
   pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -DryRun   # 只打印本次发布计划，不写任何文件
   ```
3. **发布日（每 14 天）**：一条命令发版（见 §3）。
4. **发完验一遍**：`-Verify` 校验所有安装包完整性与 SHA-256；桌面端自动（启动时 + 每 30 分钟）或手动点「检查更新」即可发现新版本。

---

## 2. 文件与目录约定

```
ParallelIKStudio\
├─ VERSION                          # 源真值：当前版本号（如 2.1.0；release.ps1 自动维护）
├─ CHANGELOG.md                     # 更新日志：顶部 [Unreleased] 草稿 → 发布时折叠为 [x.y.z] - 日期
├─ scripts\release.ps1              # 一键发布脚本（测试/编译/打包/SHA-256/清单/CHANGELOG/下次日期）
├─ runner\
│  ├─ StudioApp.cs                  # 桌面端源码（AppConfig.Version 由 release.ps1 自动替换；ReleaseManager 版本管理）
│  ├─ 使用说明模板.txt              # 占位符 {{VERSION}} / {{DATE}} → 打包进 zip 的 使用说明.txt
│  ├─ build_studio.bat              # 本地开发编译（不更新清单；正式发版用 release.ps1）
│  └─ pack_studio.ps1               # 开发打包（读 VERSION + 模板；可被 build_studio.bat 调用）
├─ releases\                        # ★ 本地发布目录（更新源）
│  ├─ manifest.json                 # 完整发布清单（最新 + 全部历史版本 + 发布节奏 + 下次日期）
│  ├─ latest.json                   # 轻量更新源（适合挂到静态托管/对象存储；含最新版本条目 + 历史摘要）
│  ├─ v2.0.0\
│  │  ├─ ParallelIK-Studio-v2.0.0-win-x64.zip
│  │  ├─ release-notes.md
│  │  └─ sha256.txt
│  └─ v2.1.0\ (同上)
├─ dist\   ParallelIK-Studio-v<ver>-win-x64.zip      # 同步副本（历史分发位置）
└─ outputs\ ParallelIK-Studio-v<ver>-win-x64.zip     # 同步副本（网页 /files/ 下载位置）
```

**用户端本地版本库（不在仓库内）**：`%LOCALAPPDATA%\ParallelIK\versions\v<ver>\ParallelIK-Studio.exe`
（每个版本一个子目录，含 `使用说明.txt` 与 `installed.json`；安装新版本**不改动**当前正在运行的 exe，切换/回滚即选目录启动。）

---

## 3. 发布日一条命令

```powershell
cd D:\ParallelIK
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Bump minor
```

脚本按顺序执行（`[1/6]`–`[6/6]`）：

| 步骤 | 动作 | 失败时行为 |
|---|---|---|
| 1 | **自动化测试**：`.venv\Scripts\python.exe -m unittest tests.test_elbow_modes tests.test_multiuser tests.test_server tests.test_core -q`（约 68 个用例，~15–25 s） | 打印失败输出并中止，**不改动任何文件** |
| 2 | **改版本号 + 编译**：`runner\StudioApp.cs` 中 `AppConfig.Version = "x.y.z"`（以及文件头注释）替换为目标版本 → `csc.exe /target:winexe /optimize+ /platform:x64` 编译 `runner\ParallelIK-Studio.exe`（新增引用 `System.IO.Compression.dll` / `System.IO.Compression.FileSystem.dll` 用于解压更新包） | csc 失败自动恢复 `StudioApp.cs` 原内容并中止 |
| 3 | **打包 zip**：用 `runner\使用说明模板.txt` 生成 `使用说明.txt`（替换 `{{VERSION}}` / `{{DATE}}`），与 exe 一起压成 `releases\v<ver>\ParallelIK-Studio-v<ver>-win-x64.zip` | — |
| 4 | **校验与说明**：计算 zip 的 `size` 与 `SHA-256`，写 `release-notes.md`、`sha256.txt` | — |
| 5 | **更新源数据**：`releases\manifest.json`（最新版本置顶 + 保留全部历史）、`releases\latest.json`；把 `CHANGELOG.md` 的 `[Unreleased]` 折叠为 `## [<ver>] - <日期>` 并重开空的 `[Unreleased]`；写回 `VERSION` | — |
| 6 | **同步副本**：复制 zip 到 `dist\` 与 `outputs\`；尝试覆盖根目录 `ParallelIK-Studio.exe`（正在运行的桌面端会锁住该文件 → 自动跳过并提示，不影响发布） | — |
| — | **打印摘要**：安装包路径 / 大小 / SHA-256 / 下次计划发布日期（+14 天）与剩余天数 | — |

**发布后验证**

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Verify   # 校验每个版本：zip 存在、大小、SHA-256、sha256.txt、release-notes.md、latest 与 VERSION 一致性
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -List     # 版本列表（版本/日期/大小/SHA 前 12 位/文件/✓）
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Status   # 状态总览（含下次发布倒计时、Unreleased 草稿、运行中程序、本地版本库）
```

**重发同版本（`-Force`）**：发布完发现小问题需要重打同一版本时：

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Version 2.1.0 -Force -SkipTests
```

`-Force` 会覆盖 `releases\v<ver>\` 的 zip / sha256 / notes 与清单条目；若 `-Notes` / `-NotesFile` 均未给且 `[Unreleased]` 为空，会**沿用清单里该版本的既有说明**（不会把 CHANGELOG 里的版本说明覆盖成占位文字）。

---

## 4. `scripts\release.ps1` 参数表

| 参数 | 说明 |
|---|---|
| （无参数） | 默认发布：`-Bump minor` |
| `-Bump patch\|minor\|major\|none` | 相对当前 `VERSION` 递增（默认 `minor`） |
| `-Version x.y.z` | 显式指定目标版本（必须高于当前 `VERSION`，除非同时 `-Force`） |
| `-Title "…"` | 清单里的版本标题（默认 `ParallelIK Studio v<ver>`） |
| `-Notes "…"` / `-NotesFile 文件` | 直接提供发布说明（markdown 文本 / 文件）；都不给则取 `CHANGELOG.md [Unreleased]` 全文；仍为空则用占位句 |
| `-CadenceDays N` | 发布节奏天数（默认沿用清单里的 `cadence_days`，初始 14；`0` = 沿用） |
| `-DryRun` | 只打印发布计划（目标版本、日期、下次日期、测试/编译/产出文件），不写任何文件 |
| `-SkipTests` / `-SkipBuild` | 跳过自动化测试 / 跳过编译（使用现有 `runner\ParallelIK-Studio.exe`；快速重打包用） |
| `-Force` | 允许重发已存在的版本（`-Version` 可等于当前版本） |
| `-Status` / `-List` / `-Verify` | 只读动作：状态总览 / 版本列表 / 全量校验（互斥于发布动作，先判断先执行） |
| `-Help` | 简要用法 |

示例：

```powershell
# 常规双周功能版
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Bump minor
# 双周之间的紧急修复版
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Bump patch -Notes "### 修复`n- 修复 xxx"
# 指定日期前预演
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Bump minor -DryRun
```

> 脚本退出码：成功 `0`；失败 `1`（错误信息以 `[ERR]` 打印在末尾）。

---

## 5. 更新清单格式（`releases\manifest.json` / `latest.json`）

`manifest.json`（完整清单，本地更新源默认读取它）：

```json
{
  "schema": 1,
  "name": "ParallelIK Studio",
  "description": "ParallelIK Studio 桌面端本地软件管理清单（双周发布节奏）",
  "channel": "stable",
  "cadence_days": 14,
  "latest": "2.1.0",
  "updated_at": "2026-12-19T19:06:20+08:00",
  "next_release_date": "2027-01-02",
  "releases": [
    {
      "version": "2.1.0",
      "date": "2026-12-19",
      "title": "ParallelIK Studio v2.1.0",
      "file": "v2.1.0/ParallelIK-Studio-v2.1.0-win-x64.zip",
      "url": "v2.1.0/ParallelIK-Studio-v2.1.0-win-x64.zip",
      "size": 56239,
      "sha256": "6a73c84195bf62c32c4aff34d601a6eb66bd2de3b8881cdeb121c85ef04583cd",
      "cadence_days": 14,
      "notes": "### 新增\n- …"
    },
    { "version": "2.0.0", "…": "…" }
  ]
}
```

`latest.json`（轻量指针，适合挂到静态托管）：`release` 字段 = 最新版本的完整条目；`releases` = 历史版本摘要（`version/date/file/sha256/size`）。桌面端两种文件都能解析（本地目录优先读 `manifest.json`，没有就读 `latest.json`；HTTP 更新源按你给的 `feedUrl` 文件名读取）。

| 字段 | 用途（桌面端 `ReleaseManager`） |
|---|---|
| `latest` | 最新版本号；与 `AppConfig.Version` 做语义化比较决定是否提示更新 |
| `cadence_days` / `next_release_date` | 面板显示「发布节奏：每 N 天 · 下次计划 yyyy-MM-dd（剩 N 天 / 已超期 N 天）」 |
| `releases[].file` / `url` | 相对路径（相对发布目录 / `feedUrl` 所在目录）或 `http(s)://` 绝对地址 |
| `releases[].size` / `sha256` | 安装前**双重校验**：字节数一致 + SHA-256 一致，全部通过才解压进版本库 |
| `releases[].notes` | 面板「最新说明」一行摘要 + 安装完成提示 |

---

## 6. 更新源托管（三种模式）

桌面端 `ReleaseManager` 按以下优先级取更新源：

1. `config.txt` 里显式设置了 `releaseDir=` → **只用该本地目录**（目录为空/不存在会直接报错，避免悄悄读到别的清单）；
2. 否则若设置了 `feedUrl=` → 先 HTTP GET 该地址；失败再回退本地发布目录（报错会带「访问更新源失败：…」）；
3. 否则自动探测本地发布目录：`<studioDir>\releases` → exe 所在目录向上 4 级中的 `releases` → `%LOCALAPPDATA%\ParallelIK\releases`。

| 模式 | 配置 | 适用 |
|---|---|---|
| **A. 本地发布目录（默认，零配置）** | 不配置；自动探测 `D:\ParallelIK\releases`（或把 `releases\` 整个目录放到 U 盘/共享盘后设 `releaseDir=`） | 单机自用、团队共享盘分发、离线内网 |
| **B. 静态 HTTP(S) 更新源** | `%APPDATA%\ParallelIK\ComputeRunner\config.txt` 增加 `feedUrl=https://你的域名/parallelik/latest.json`；把整个 `releases\` 目录原样上传到任意静态托管（对象存储/静态站点/GitHub Pages/自有 Nginx） | 开源后公开分发，所有人「检查更新」即拉取最新版 |
| **C. GitHub Releases（后续可选）** | 手动把 `releases\v<ver>\ParallelIK-Studio-v<ver>-win-x64.zip` 与 `latest.json` 作为 Release 资产上传，`feedUrl` 填 `latest.json` 的资产直链 | 借助 GitHub 的文件托管与下载统计；如需全自动上传，可在 `release.ps1` 末尾追加 `gh release create` 步骤（本轮未内置） |

> 安全说明：SHA-256 用于**完整性校验**（防传输损坏 / 清单与包不匹配），不是数字签名；开源公开分发若需防篡改，后续可加代码签名（Authenticode）或 `minisign` 签名校验。`feedUrl` 仅支持公开可读 URL（未实现鉴权头）。

---

## 7. 桌面端「版本与更新（本地软件管理）」面板（v2.1.0）

主面板在「公网分享」卡片与「运行日志」卡片之间新增一张卡片：

- **第 1 行**：`● 已是最新版本 · vX` / `● 发现新版本 vY（当前 vX）` / `● 发现新版本 vY（当前 vX）· 已下载` / `● 未找到发布清单`；按钮 **`检查更新`**、**`下载并安装更新`**（已下载过则变为 **`切换到 vY`**）。
- **第 2 行**：`发布节奏：每 14 天 · 最新发布 2026-12-19 · 下次计划 2027-01-02（剩 14 天） · 版本库已安装：v2.1.0、v2.0.0`（跨天自动刷新倒计时；无已安装版本时显示「暂无」）。
- **第 3 行**：`最新说明：<发布说明第一条要点>`；`版本库` 下拉框（列出 `%LOCALAPPDATA%\ParallelIK\versions\v*` 中已安装版本，默认选中当前运行版本或最新已安装版本）；按钮 **`切换并重启`**、**`打开版本库`**。

**行为细节**

- **自动检查**：启动时（`OnShown`）自动检查一次；之后每 **30 分钟**后台检查一次（写日志 `检查更新：发现新版本 …` / `已是最新版本 …`）；手动点「检查更新」成功且无更新时弹气泡提示。
- **下载并安装更新**（后台线程，不卡界面）：本地源直接读 zip / HTTP 源 `HttpWebRequest` 下载到临时目录 → 校验 `size` + `SHA-256`（任一不符即中止且**不落盘**到版本库）→ 解压到临时目录 → 找到 `ParallelIK-Studio\ParallelIK-Studio.exe` → 复制到 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\`（连同 `使用说明.txt`、写 `installed.json`）。
- **安装完成弹框**：「是否立即切换并重启到 vY？」——`是` 进入切换流程，`否` 留在当前版本（之后按钮变为「切换到 vY」，下拉框里也会出现 vY）。
- **切换并重启**：确认框 → `ReleaseManager.ScheduleLaunch(exe, "--open", 3)` 用 `ProcUtil.StartHidden`（原生 `CreateProcess(bInheritHandles=false)`）启动隐藏 `cmd`：`ping` 延迟约 3 秒后 `start "" "<版本库 exe>" --open` → 当前实例 `ExitApp()` 正常退出（关闭隧道保活、停止自己启动的后端、`==== ParallelIK Studio 退出 ====`）→ 3 秒后新版本进程启动（`--open` 直接弹出应用窗口）→ 重新守护 / 复用本机后端 8760、重连公网隧道、绑定桥接 8762。
- **回滚**：在「版本库」下拉框里选任意已安装旧版本 → `切换并重启`（说明：当前运行的 exe 不会被覆盖；`%LOCALAPPDATA%\ParallelIK\versions\` 内每个版本独立目录）。
- **桌面端配置**（`%APPDATA%\ParallelIK\ComputeRunner\config.txt`，支持运行中热读取，0.5 s 内生效）：
  ```ini
  releaseDir=                      # 本地发布目录（留空=自动探测）；显式设置后以它为准
  feedUrl=                         # 公网更新源 URL（latest.json / manifest.json）；留空=只读本地发布目录
  versionsDir=                     # 本地版本库目录（留空=%LOCALAPPDATA%\ParallelIK\versions）
  ```
- **失败排查**：
  - `未找到发布清单`：确认 `releaseDir` 内有 `manifest.json` / `latest.json`，或 `feedUrl` 可访问；
  - `SHA-256 校验失败` / `大小校验失败`：安装包与清单不匹配（传输损坏或清单过期），重新发布或重新上传即可；
  - `目标版本正在运行或被占用`：试图覆盖版本库里正在运行的同一版本目录（正常流程不会触发；换版本号或退出该进程再装）。

**v2.1.0 同时修复的桌面端稳定性问题（实测发现）**

1. **多显示器 / 高 DPI 显示被裁切**：原 `AutoScaleMode.Font + AutoScaleDimensions(96,96) + StartPosition.CenterScreen` 在 150% 缩放副屏上被 WinForms 按字体缩成 2/3（如 780×936 → 520×624）且控件被裁切；现改 `AutoScaleMode.None`（固定像素布局，不再二次缩放）+ `MinimumSize = MaximumSize = Size`（客户区精确等于设计尺寸 W×H，底部说明行不再被标题栏挤掉）+ 手动在主屏工作区居中（不再跟随鼠标所在屏幕乱跑）。
2. **「切换并重启」幽灵端口 8762**：首版 `ScheduleLaunch` 用 `.NET Process.Start(cmd.exe, UseShellExecute=false)`（`bInheritHandles=TRUE`）→ cmd 与新版本 Studio 继承了旧实例的 8762 监听 socket，旧实例退出后端口仍 `LISTEN`（属主 PID 已死），新实例桥接服务永远绑定失败（日志反复 `桥接服务启动失败（端口 8762）`）。现改用 `ProcUtil.StartHidden`（`CreateProcess(bInheritHandles=false)`，与后端/keepalive 同一安全原语）→ 实测切换后桥接立即绑定成功、8762 属主 = 新实例 PID。
3. **面板文案**：`最新说明` 摘要跳过 `### 新增` 这类标题，取第一条要点并去掉 markdown 粗体/反引号；空版本库下拉框显示灰态「（暂无已安装版本）」并禁用「切换并重启」。

**v2.1.1 稳定性修复（2026-12-19）：STEP 生成 USD 报「会话不存在或已过期」**

- **根因**：① Windows 上 `SO_REUSEADDR` 允许 8760 端口双绑定，两个后端同时监听、请求随机落到内存会话表为空的新实例；② 旧桌面端 `CheckHealth` 仅 1.5 s 单次探测，STEP 大文件上传（3–6 s）期间 `/api/health` 超时被误判「离线自动重启」，于是又在 8760 上拉起第二个 python；③ 网页端没有会话恢复路径，旧 sid 失效只能重新导入。
- **改动**：
  - `par_ik/server.py`：Windows 下 `StudioHTTPServer` 设 `SO_EXCLUSIVEADDRUSE` 独占绑定；`serve()` 启动前先探 `/api/health`，已有 ParallelIK 后端则打印「检测到端口 … 上已有 ParallelIK 后端在运行，本进程退出（避免双实例导致会话丢失）」退出 0；绑定失败同样清晰提示。
  - `runner/StudioApp.cs`：`CheckHealth()` 两段式（1.5 s 快探失败 → 15 s 长超时复探）；`EnsureRunningCore` 发现 8760 已在监听时只等待恢复响应（20×300 ms 轮询），不重复起 python。
  - `web/app.js`：`state.lastStepFile` 保留最近上传的 STEP（仅内存）；`onStepBuild()` 遇「会话不存在 / 已过期」自动重新上传同一文件 → `builderFromConfig(savedCfg)` 恢复 Link / 运动副配置 → 以原配置重试 `/api/step/build`，成功提示「USD 已生成（已自动恢复会话并保留原 Link / 运动副配置）。」
- **排查（升级到 v2.1.1 后）**：日志 `studio.log` 在 v1.stp 上传 6 s 内不应再出现「检测到本机计算服务离线」；`Get-NetTCPConnection -State Listen | ? LocalPort -eq 8760` 只有一个监听者；即使用户手动重启了后端，网页端点生成 USD 会显示两段提示（检测失效 → 已自动恢复）并成功进入第三步。设计说明与完整验证数据见 `README.md` §11.6。

---

## 8. 自测与回归记录（2026-12-19）

**A. `ReleaseManager` 程序化自测（`%TEMP%\parik_tools\reltest\RelTest.cs`，与 `runner\StudioApp.cs` 同编译、`/main:ParallelIKStudioApp.RelTestMain` 独立入口）：67 项断言全部 PASS**

| 模式 | 覆盖 | 结果 |
|---|---|---|
| `compare` | 语义化版本比较（2.10.0>2.9.9、2.9.9<2.10.0、`v` 前缀、预发布后缀）、`NormalizeVer`、`IsVersionLike`、`NotesSummary` | 10/10 PASS |
| `local` | 本地发布目录 `Check()`（manifest.json；仅 latest.json；旧版本清单不提示更新）；`Install()` 路径 / 内容 / 使用说明 / `installed.json` / `IsInstalled` / `ListInstalled`；非更新版本拒绝安装 | 32/32 PASS |
| `errors` | SHA-256 不符中止且不落盘；大小不符中止且不落盘；安装包缺失；损坏 JSON；空目录 / 不存在目录；不可达 feedUrl | 13/13 PASS |
| `remote` | 本机 `http.server` 作 HTTP 更新源：`Check()` 远程判定与 `PackageUrl` 解析 → 下载 + SHA-256 校验 + 安装 → 404 时清晰报错并回退本地 | 12/12 PASS |

**B. 真实桌面端端到端更新切换（UI 自动化点击 Windows 控件 + 读取标签文本验证）**

1. 发布 `v2.1.0`（`release.ps1 -Bump minor`：68 tests OK/skipped 5、csc 编译成功、zip 56239 B、SHA-256 `6a73c841…`、manifest/latest/CHANGELOG/VERSION 同步、下次计划 `2027-01-02` 剩 14 天）；`-Verify` 通过（v2.1.0 与 v2.0.0 两个包完整、SHA 一致）。
2. 用 `-Force` 三次重发以合入界面/DPI/幽灵端口修复（`根目录 exe 被占用时跳过` → 停止实例后可「已覆盖」）。
3. 主面板截图：`已是最新版本 · v2.1.0`、`发布节奏：每 14 天 · 最新发布 2026-12-19 · 下次计划 2027-01-02（剩 14 天） · 版本库已安装：暂无`、`最新说明：3D 视口右键零件显隐：3D 视口中右键短按零件弹…`、灰态 `（暂无已安装版本）`。
4. 端到端更新流程（临时 `releaseDir` 指向测试源 `v9.9.9`，包内容 = v2.1.0 exe；临时 `versionsDir` 指向测试目录）：点「检查更新」→ 状态 `发现新版本 v9.9.9（当前 v2.1.0）` → 点「下载并安装更新」→ 状态变 `· 已下载`、按钮变 `切换到 v9.9.9`、`版本库已安装：v9.9.9`、版本库目录出现 `ParallelIK-Studio.exe` + `使用说明.txt` + `installed.json` → 弹框「新版本 v9.9.9 已通过 SHA-256 校验并解压到本地版本库…」点「是」→ 确认框点「确定」→ 旧进程退出、约 5 秒内新进程从版本库路径启动（`uiversions\v9.9.9\ParallelIK-Studio.exe --open`）、日志 `桥接与配对服务已启动：http://127.0.0.1:8762` 无报错、`8762` 属主 = 新实例 PID、本机后端 `127.0.0.1:8760` 复用、隧道自动重连拿到新地址。
5. 清理测试源与临时版本库、恢复 `config.txt` 后重新以根目录 v2.1.0 启动：`8762 Listen/pid=<Studio>`、`/api/health` 200、公网 `/api/health` 经隧道 200；面板截图 `latest` 状态正常。

**C. 发布脚本自身的只读动作**：`-Status` / `-List` / `-Verify` / `-DryRun` 均在 v2.0.0 基线与 v2.1.0 发布后实测通过（退出码 0）；`-Status` 的运行中版本改为优先从 `studio.log` 最近启动行解析（能识别被占用无法覆盖的根目录 exe 实际版本）。

**D. 自动化测试套件**（Python unittest，发布脚本第 1 步）：`tests.test_elbow_modes` + `tests.test_multiuser` + `tests.test_server` + `tests.test_core` = **Ran 68 tests, OK (skipped=5)**，耗时约 14–21 s。

---

## 9. 开源前检查清单

- [ ] **确定 `LICENSE`**（MIT / Apache-2.0 / GPL-3.0 …需维护者拍板；本轮未擅自添加，见 `docs/selfcheck/feature_checklist.md` K 节）。
- [ ] `git init` 并确认 `.gitignore`：`.venv/`、`outputs/`、`.publish/`（含部署令牌）、`tools/node/`、`dist/*.zip` 不入库；`releases/`（清单 + 安装包）**需要入库**才能随仓库分发；若不想把 zip 放进 git，可改为随 GitHub Release 上传并在文档写明 `feedUrl`。
- [ ] 把 `releases/` 目录部署到静态托管（模式 B），在 `使用说明.txt` / README 写明 `feedUrl` 配置示例。
- [ ] 在 CI（如 GitHub Actions `windows-latest`）里执行：`python -m unittest …` + `pwsh -File scripts\release.ps1 -DryRun` + `-Verify`。
- [ ] 可选增强：桌面端代码签名（Authenticode）/ `minisign` 清单签名；`release.ps1` 追加 `gh release create` 自动上传；发布分支 tag 与 `VERSION` 一致性检查。
- [ ] 参考 `docs/selfcheck/feature_checklist.md` K 节与 `docs/selfcheck/selfcheck_report.md` §10.5 的其余遗留项（`outputs/uploads` 清理策略、公网默认鉴权边界等）。

---

## 10. FAQ

**Q：发布时根目录 `ParallelIK-Studio.exe` 正在运行，脚本提示「跳过」怎么办？**
A：不影响发布（新包已在 `releases\v<ver>\`、`dist\`、`outputs\`）。退出桌面端后再跑 `release.ps1 -Version <同版本> -Force -SkipTests` 即可覆盖根 exe；或直接在运行中的桌面端点「检查更新 → 下载并安装更新 → 切换并重启」。

**Q：下一次发布日怎么算？可以改成每周吗？**
A：`next_release_date = 发布日期 + cadence_days`；`-CadenceDays 7` 即每周，`-CadenceDays 30` 即每月。发布后用 `-Status` 看剩余天数。

**Q：用户端没有网络也能检查更新吗？**
A：默认走本地发布目录（模式 A），完全离线可用；设置 `feedUrl` 后才需要网络（失败会自动回退本地目录并给出明确报错）。

**Q：更新包会不会破坏正在用的版本？**
A：不会。安装只写 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\`，不触碰正在运行的 exe（根目录 / 当前版本目录）；切换与回滚都通过版本库下拉选择。

**Q：运动动画方式 B（录制路径）明明拖了很多动作，生成的动画动作却很少？**
A：v2.1.1 及以前是生成时用「一条全局低阶多项式」拟合整条录制轨迹，多段/往复动作被平均成小摆动（并非采集丢点）。v2.1.2 起默认改用「分段三次多项式（PCHIP 保形样条）」，逐段通过全部录制路点、残差 0；「路径拟合方式」下拉仍可手动选「全局单多项式」（仅适合单次平滑动作），此时若拟合偏差过大结果区会给出明确警告；录制中 FK 滑块输入也改为队列逐个采集并在停止时「正在收尾」补采完剩余快照。

**Q：STEP 导入点了「生成 USD 并进入建模计算 →」提示「会话不存在或已过期」？**
A：v2.1.0 及以前是 8760 端口双实例 + 桌面端探针误判离线导致的（见 §7 v2.1.1 修复）。升级到 v2.1.1 后：桌面端不会再在大文件上传期间误重启后端，后端也会拒绝第二个实例占用 8760；即使会话真的因重启失效，网页端会自动重传 STEP、恢复原 Link / 运动副配置并重试生成，不需要重新导入。若仍失败，检查 `studio.log` 是否有「端口 8760 已被占用」以外的异常，并确认只有一个 `par_ik.cli serve --port 8760` 进程。

**Q：v2.2.0 之后网页/公网链接（tunnelmole）、浏览器扩展、「连接计算电脑」还能用吗？**
A：不能，相关代码与脚本已彻底删除。v2.2.0 起只有本地桌面软件模式：双击 `ParallelIK-Studio.exe` 或桌面快捷方式，桌面端守护本机 `127.0.0.1:8760` 并打开独立应用窗口；不再监听 8762，也不再有公网隧道。旧 public URL / 扩展安装包全部失效，请删除旧书签与旧扩展。

**Q：v2.2.0 的更新安装如何保证稳定？**
A：`ReleaseManager.Install` 强制校验安装包大小与 64 位 SHA-256（缺失或不符立即中止，当前版本不受影响）；在版本库同卷 `.stage_v<ver>_<guid>` 临时目录解压组装 → `.old_` 备份 → 原子改名落位到 `%LOCALAPPDATA%\ParallelIK\versions\v<ver>\`，失败自动回滚；写 `installed.json` 记录 exe SHA-256。切换前 `IsInstalled` 再复核一次；`ScheduleLaunchForPid` 等待旧进程完全退出（超时强杀）后再启动新 exe，新版本自动拉起本机服务并打开工作台。实测 `RelTest` 10/10 PASS 与真实 UI 更新切换 v2.2.0→v2.2.1 端到端通过（见 §11）。

---

## 11. v2.2.0 稳定更新与桌面软件模式验证记录（2026-12-19）

- **删除网页模式**：桌面端移除 `TunnelManager` / `UrlProbe` / `Bridge`（8762）/ 公网与普通浏览器入口；配置迁移启动即清理旧键 `webUrl / port / publicShare`；前端移除 `local_compute.js`、`#compute-chip`、`#compute-connect-card`；仓库删除 `extension/`、`ComputeRunner.cs/.exe`、隧道/云同步/公网脚本、`.publish/`、`tools/tunnelmole/`、`tools/cloudflared.exe` 及旧分发包。运行态仅 `127.0.0.1:8760` 监听，无 8762。
- **主面板 4 卡**：本机计算服务（状态/延迟/目录/重启 + CPU·内存 + 仅监听 8760 声明）｜桌面工作台（打开 `--app` 独立窗口 / 置前还原）｜版本与更新（检查更新 / 下载并安装更新 / 最新说明 / 版本库下拉 + 切换并重启 / 打开版本库 / 来源）｜运行日志。
- **`ReleaseManager` 自测 10/10 PASS**（`%TEMP%\parik_tools\reltest_v220\RelTest.cs`）：Check 本地源、原子安装落位+meta sha、无 `.stage_` 残留、重复安装原子替换无 `.old_` 残留、SHA 不符中止且不留目录、大小不符中止、缺 sha 拒绝、`ListInstalled` 只含完整版本、等旧进程退出后启动（sleep 2500 → 5262 ms）、旧进程超时强杀并继续（maxWaitSeconds=2 → 4869 ms）。
- **headless Edge 本地 UI 回归**：无云端元素与 `window.__PARIK_COMPUTE__`，`/api/health` ok，3-RRS 示例加载到 ready，bad requests / consoleErrors / pageErrors 全 0（截图 `%TEMP%\parik_tools\local_ui_ready.png`）。
- **真机 UI 更新切换 E2E**（合成源提供 v2.2.1，临时 `releaseDir`）：发现新版本 v2.2.1 → 下载并安装（校验/组装/原子落位 `versions\v2.2.1`，含 `installed.json`）→ 切换并重启 → 旧 pid 30120 退出 → 新 pid 22464 自 `versions\v2.2.1\ParallelIK-Studio.exe --open` 启动 → 后端 8760 恢复（health ok）→ 自动打开桌面工作台 → 「已是最新版本 v2.2.1」。测试后已恢复真实配置、删除合成版本。
- **正式发布 v2.2.0**：`release.ps1 -Bump minor`：unittest `Ran 72 tests OK (skipped=5)` → csc 编译 73,728 B → zip 44,281 B，SHA-256 `38f1ddb75e90c646034a008efb3a316df7b83b1d793cabc2e42ec3d4c08198a9`；`-Verify` 五个发布包（v2.2.0 / v2.1.2 / v2.1.1 / v2.1.0 / v2.0.0）全部 OK；下次计划 `2027-01-02`。根目录 exe 已覆盖并运行，面板显示「桌面软件模式 v2.2.0」「已是最新版本 v2.2.0」（截图 `%TEMP%\parik_tools\studio_v220_panel.png`）。

---

## 12. v2.3.0 双通道工作流（内测版 Beta → 发布版 Stable）

**目录与通道对照**

| 项 | 内测版 Beta（开发工作区） | 发布版 Stable（冻结发布运行区） |
|---|---|---|
| 目录 | `D:\ParallelIK` | `D:\ParallelIK\Release` |
| exe | `ParallelIK-Studio-Beta.exe` | `ParallelIK-Studio.exe` |
| 版本 | `BETA_VERSION`（`2.3.0-beta.1`） | `VERSION`（`2.3.0`） |
| 端口 | 127.0.0.1:8761 | 127.0.0.1:8760 |
| 配置/日志 | `%APPDATA%\ParallelIK\Beta\ComputeRunner\` | `%APPDATA%\ParallelIK\ComputeRunner\` |
| 版本库 | `%LOCALAPPDATA%\ParallelIK\Beta\versions` | `%LOCALAPPDATA%\ParallelIK\versions` |
| 应用窗口 Profile | `%LOCALAPPDATA%\ParallelIK\Beta\StudioAppWindow` | `%LOCALAPPDATA%\ParallelIK\StudioAppWindow` |
| 更新源 | `<工作区>\releases-beta\` | `<发布区>\releases\` |
| 桌面快捷方式 | `ParallelIK Studio 内测版` | `ParallelIK Studio` |

**日常命令**
- 构建/重启内测版：`powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\beta.ps1 -Restart`
  - 自动递增 beta.N（基准版已不高于发布版时自动切到下一 minor 的 `beta.1`），跑 unittest，编译内测 exe，打包 `releases-beta\`，重启并等待 8761 就绪。
  - 重编同版本：`-Bump none`；指定版本：`-Version 2.4.0-beta.1`；只查看状态：`-Status`。
- 同步到发布版：`powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\promote.ps1`
  - 跑 unittest，以 `Channel=stable` 编译发布版并打包 zip/SHA-256，折叠 `CHANGELOG [Unreleased]` 为 `[目标版本] - 日期`，在临时目录组装完整冻结快照（源码 + `par_ik/web/...` + `.venv` 目录联接 + 发布版 exe + `releases` 清单），停发布版 → 旧目录改名备份 → 新目录原子改名落位（失败自动回滚）→ 清理旧目录并保留 `outputs` 数据 → 回写工作区 `VERSION/CHANGELOG/releases/dist`、发布版 config、快捷方式 → 发布版原在运行则自动重启并验证 8760。
  - 只校验不改文件：`-DryRun`；指定目标版本：`-Version 2.4.0`；不回滚重启：`-NoRestartStable`；目录：`-StableDir`；状态：`-Status`。
  - 也可在内测版主面板日志卡右上角点「同步到发布版…」执行同一脚本，日志实时回显，成功后可直接启动发布版。
- 旧入口 `scripts\release.ps1` 保留为兼容包装，直接转发 `promote.ps1`。

**验证记录**：见 `docs\selfcheck\selfcheck_report.md` §15。要点：PS 5.1 实跑 `beta.ps1` 72 tests OK / 8761 health ok；双通道同时运行（8760 + 8761 均 ok，配置日志 Profile 隔离）；`promote.ps1 -DryRun` 通过；正式 `promote.ps1` 将发布版从 2.2.0 同步到 2.3.0：发布版快照原子替换、自动重启 8760 就绪、工作区 VERSION/CHANGELOG/releases/dist 与快捷方式同步。旧版 v2.2.0 安装包仍保留在 `releases\v2.2.0\`，可在发布版版本库中回滚。