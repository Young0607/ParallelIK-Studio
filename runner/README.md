# ParallelIK Studio · 桌面端（Windows x64）

> **v2.2.0 本地桌面软件模式（2026-12-19）**：**删除网页模式，只保留本地运行的桌面软件模式，并加固稳定更新**。
> - 删除：公网隧道（tunnelmole / keepalive / 看门狗 / 公网页面 bat / `.publish`）、公网分享开关、8762 桥接与配对服务、普通浏览器打开入口、`web/local_compute.js` 与「连接计算电脑 / 云端计算」UI、浏览器扩展 `extension/`、v1 运行器 `ComputeRunner`、`tools/cloudflared.exe` 等全部网页模式文件。
> - 保留：本机计算服务守护（`127.0.0.1:8760`，两段式健康探测 + 单实例独占端口）、桌面工作台（Edge/Chrome `--app` 独立窗口直连本机，`--disable-background-timer-throttling` 等防降频参数）、托盘常驻、单实例唤醒、`--minimized` / `--open`。
> - 主面板重做为 4 张卡片：本机计算服务（含「本地软件模式」声明与 CPU/内存/延迟）、桌面工作台（打开 / 置前）、版本与更新（本地软件管理）、运行日志。
> - 稳定更新：`ReleaseManager.Install` 强制校验文件大小与 SHA-256 → 在版本库同卷临时目录解压组装 → 目录改名原子落位到 `%LOCALAPPDATA%\ParallelIK\versions\vX.Y.Z\`（失败回滚旧目录，不留半安装目录）；HTTP 检查/下载 3 次重试；`ScheduleLaunch` 改为隐藏 PowerShell 等待旧进程完全退出（单实例 Mutex 释放）后再启动新 exe，根除「切换后没有进程」竞态；版本切换仍可回滚任意已安装版本。
> - 源码 `StudioApp.cs`（`AppConfig.Version` 由 `scripts\release.ps1` 自动维护）。正式发版：`pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Bump minor`（测试 → 改版本号 → csc 编译 → 打包 → SHA-256 → 更新 releases 清单）。`build_studio.bat` / `pack_studio.ps1` 仅用于本地开发编译打包。

## 构建

```powershell
# 本地开发编译 + 打包（不更新 releases 清单/CHANGELOG）
runner\build_studio.bat
# 正式发布（推荐）
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\release.ps1 -Bump minor
```

## 运行机制

1. **本机计算服务**：自动寻找 `ParallelIKStudio` 目录（含 `.venv\Scripts\python.exe` 与 `par_ik\`），以不继承句柄的方式启动
   `.venv\Scripts\python.exe -m par_ik.cli serve --host 127.0.0.1 --port 8760 --no-browser --quiet`；
   每 1.2 s 后台健康探测（1.5 s 快探 + 15 s 复探两段式），离线自动重启（前 3 次间隔 8 s，之后 30 s）。
2. **桌面工作台**：`msedge.exe` / `chrome.exe --app=http://127.0.0.1:8760/ --user-data-dir=%LOCALAPPDATA%\ParallelIK\StudioAppWindow ...`，
   无地址栏/标签页，独立 Profile；启动前把 Profile 的 `exit_type` 修回 `Normal` 避免「恢复页面」弹窗。
3. **本地软件管理与更新**：本地发布目录 `releases\`（或 `config.txt` 的 `feedUrl`）→ 检查更新 → 下载/校验/原子安装 → 切换并重启。
   配置 `%APPDATA%\ParallelIK\ComputeRunner\config.txt` 仅保留 `studioDir / releaseDir / feedUrl / versionsDir`；旧版 `webUrl / publicShare / port` 键读取时忽略、保存时移除。
4. **日志**：`%APPDATA%\ParallelIK\ComputeRunner\studio.log`（>2 MB 自动轮转 `.1`）。