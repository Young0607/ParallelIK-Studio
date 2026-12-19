<#
.SYNOPSIS
  ParallelIK Studio 内测版 → 发布版 同步（Promote）脚本。

.DESCRIPTION
  参考主流软件「Beta 内测通道 → Stable 发布通道」工作流：
    1) 读取内测版版本 BETA_VERSION（如 2.3.0-beta.1），目标发布版本取其基准版 2.3.0（可用 -Version 覆盖）
    2) 运行自动化测试（unittest；-SkipTests 跳过）
    3) 用 Channel=stable 编译发布版 exe（端口 8760，独立配置/日志/Profile/版本库）
    4) 打包发布包 zip + SHA-256，并把 CHANGELOG [Unreleased] 折叠为 [目标版本] - 日期
    5) 在临时目录组装完整冻结发布运行时快照（源码快照 + web/par_ik/... + .venv 目录联接 + 发布版 exe + releases 清单），
       停止正在运行的发布版 → 旧目录改名备份 → 新目录原子改名落位 → 失败自动回滚 → 清理旧目录（保留 outputs 数据）
    6) 更新内测工作区 VERSION / CHANGELOG / releases 发布源 / 快捷方式（发布版 + 内测版）与发布版 config.txt 的 studioDir
    7) 若同步前发布版正在运行则自动重启发布版并等待 8760 就绪
  内测版本身保持原来的 BETA_VERSION（下次运行 scripts\beta.ps1 时会自动进入下一个 minor 的 beta.1）。

  其他动作：-Status（双通道状态）/ -DryRun（只编译打包校验，不改动任何现有文件）

.EXAMPLE
  pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\promote.ps1
  pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\promote.ps1 -DryRun
  pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\promote.ps1 -Status
#>
[CmdletBinding()]
param(
  [string]$Version = '',
  [string]$StableDir = '',
  [switch]$Status,
  [switch]$DryRun,
  [switch]$SkipTests,
  [switch]$NoRestartStable,
  [switch]$Force
)

. (Join-Path $PSScriptRoot 'channel-lib.ps1')

if ($Status) {
  Show-ChannelStatus
  exit 0
}

if (-not $StableDir) { $StableDir = $StableDirDefault }
$StableDir = [IO.Path]::GetFullPath($StableDir)

$betaFile = Join-Path $Root 'BETA_VERSION'
$betaVer = (Read-Utf8 $betaFile).Trim()
if (-not (Test-Beta-SemVer $betaVer)) { throw "BETA_VERSION 格式非法或缺失：'$betaVer'（需要 X.Y.Z-beta.N）" }
$baseVer = ($betaVer -replace '-beta\.\d+$', '')
$target = if ($Version) { Normalize-Ver $Version } else { $baseVer }
if (-not (Test-Stable-SemVer $target)) { throw "目标发布版本号格式非法：$target（需要 X.Y.Z）" }

$stableCur = (Read-Utf8 (Join-Path $Root 'VERSION')).Trim()
if ((Compare-ChannelVersion $target $stableCur) -le 0 -and -not $Force) {
  throw "目标发布版 v$target 不高于当前发布版 v$stableCur。请先构建更高基准版本的内测版（scripts\beta.ps1），或用 -Version 指定更高版本号（-Force 可强制覆盖同版本）。"
}

Write-Output ('[promote] 内测版 v' + $betaVer + ' -> 发布版 v' + $target + '（当前发布版 v' + $stableCur + '）')
Write-Output ('[promote] 发布版快照目录：' + $StableDir)
if ($DryRun) { Write-Output '[promote] DRY-RUN：只做测试/编译/打包/校验，不修改任何现有文件' }

if (-not $SkipTests) { Invoke-ChannelTests }

$date = Get-Date
$dateStr = $date.ToString('yyyy-MM-dd')
$nextDate = $date.AddDays(14).ToString('yyyy-MM-dd')
$changelogPath = Join-Path $Root 'CHANGELOG.md'
$notes = Get-ChangelogUnreleased $changelogPath
if (-not $notes) { $notes = '- 内测版 v' + $betaVer + ' 同步为发布版 v' + $target + '。' }
$foldedChangelog = Get-FoldedChangelog $changelogPath $target $dateStr $notes

$uniq = [Guid]::NewGuid().ToString('N').Substring(0, 8)
$tmpRoot = Join-Path ([IO.Path]::GetTempPath()) ('parik_promote_' + $uniq)
New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null

$stage = $StableDir + '.stage_' + $uniq
$old = $StableDir + '.old_' + $uniq
$swapped = $false
$movedOldOutputs = $false
$oldOutPath = Join-Path $StableDir 'outputs'
$stageOutPath = Join-Path $stage 'outputs'

try {
  # ---------- 1) 编译发布版 exe + 打包 + 校验 ----------
  $stableExeTmp = Join-Path $tmpRoot 'ParallelIK-Studio.exe'
  Build-StudioExe 'stable' $target $stableExeTmp
  $zipName = 'ParallelIK-Studio-v' + $target + '-win-x64.zip'
  $zipTmp = Join-Path $tmpRoot $zipName
  New-ReleasePackage $stableExeTmp 'ParallelIK-Studio.exe' $target $dateStr $zipTmp
  $shaZip = Get-Sha256 $zipTmp
  $sizeZip = (Get-Item -LiteralPath $zipTmp).Length
  $shaExe = Get-Sha256 $stableExeTmp
  $sizeExe = (Get-Item -LiteralPath $stableExeTmp).Length
  Write-Output ("[promote] 编译+打包完成：exe=$sizeExe B  zip=$sizeZip B  sha256=$shaZip")

  if ($DryRun) {
    Write-Output ("DRY_RUN_OK target=$target beta=$betaVer exe_size=$sizeExe zip_size=$sizeZip sha256=$shaZip next_release_date=$nextDate")
    exit 0
  }

  # ---------- 2) 检查并停止发布版（不影响内测版） ----------
  $wasStableRunning = $false
  Get-Process -Name 'ParallelIK-Studio' -ErrorAction SilentlyContinue | ForEach-Object {
    try {
      $p = $_.Path
      if ($p -and $p.StartsWith($StableDir, [StringComparison]::OrdinalIgnoreCase)) { $wasStableRunning = $true }
    } catch { }
  }
  try {
    $ls = @(Get-NetTCPConnection -LocalPort 8760 -State Listen -ErrorAction SilentlyContinue)
    if ($ls.Count -gt 0) { $wasStableRunning = $true }
  } catch { }
  if ($wasStableRunning) { Write-Output '[promote] 发布版正在运行：先停止发布版（8760 后端与桌面端）…' }
  Stop-ChannelProcess 'ParallelIK-Studio' 8760

  # ---------- 3) 组装冻结发布快照 ----------
  New-Item -ItemType Directory -Force -Path $stage | Out-Null
  foreach ($d in 'par_ik', 'web', 'samples', 'tests', 'runner', 'scripts', 'docs') {
    Copy-Item -LiteralPath (Join-Path $Root $d) -Destination (Join-Path $stage $d) -Recurse -Force
  }
  foreach ($f in 'README.md', 'PACKAGE_INFO.txt', 'SECURITY.md', 'requirements.txt', 'run_server.bat', '.gitignore') {
    $src = Join-Path $Root $f
    if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination (Join-Path $stage $f) -Force }
  }
  # runner 清理内测产物与构建临时目录，放入发布版 exe
  $runnerStage = Join-Path $stage 'runner'
  foreach ($junk in '.build', 'ParallelIK-Studio-Beta.exe', 'ParallelIK-Studio-Beta.build.exe') {
    $jp = Join-Path $runnerStage $junk
    if (Test-Path -LiteralPath $jp) { Remove-TreeWithJunctions $jp }
  }
  Copy-Item -LiteralPath $stableExeTmp -Destination (Join-Path $stage 'ParallelIK-Studio.exe') -Force
  Copy-Item -LiteralPath $stableExeTmp -Destination (Join-Path $runnerStage 'ParallelIK-Studio.exe') -Force
  Write-Utf8 (Join-Path $stage 'VERSION') ($target + "`n")
  Write-Utf8 (Join-Path $stage 'CHANGELOG.md') $foldedChangelog
  Write-Utf8 (Join-Path $stage 'BETA_VERSION') ($betaVer + "`n")

  # 版本库与发布源（复制现有发布源并按新版本更新）
  Copy-Item -LiteralPath (Join-Path $Root 'releases') -Destination (Join-Path $stage 'releases') -Recurse -Force
  $relVerDir = Join-Path $stage ('releases\v' + $target)
  New-Item -ItemType Directory -Force -Path $relVerDir | Out-Null
  Copy-Item -LiteralPath $zipTmp -Destination (Join-Path $relVerDir $zipName) -Force
  Write-Utf8 (Join-Path $relVerDir 'sha256.txt') ($shaZip + '  ' + $zipName + "`n")
  Write-Utf8 (Join-Path $relVerDir 'release-notes.md') ('# ParallelIK Studio v' + $target + ' 发布说明（' + $dateStr + "）`n`n" + $notes + "`n")
  Update-Feed (Join-Path $stage 'releases') $target $dateStr ('ParallelIK Studio v' + $target) $notes ('v' + $target + '/' + $zipName) $shaZip $sizeZip 14 'stable' $nextDate

  # .venv 目录联接（依赖环境与内测工作区共用，避免复制数百 MB；发布代码本体独立冻结）
  New-Item -ItemType Junction -Path (Join-Path $stage '.venv') -Target (Join-Path $Root '.venv') | Out-Null

  # 保留旧发布版 outputs 数据
  if (Test-Path -LiteralPath $stageOutPath) { Remove-TreeWithJunctions $stageOutPath }
  if (Test-Path -LiteralPath $oldOutPath) {
    [IO.Directory]::Move($oldOutPath, $stageOutPath)
    $movedOldOutputs = $true
  } else {
    New-Item -ItemType Directory -Force -Path $stageOutPath | Out-Null
  }

  # ---------- 4) 原子切换发布快照目录 ----------
  $hadOld = Test-Path -LiteralPath $StableDir
  if ($hadOld) {
    try { [IO.Directory]::Move($StableDir, $old) }
    catch {
      if ($movedOldOutputs -and (Test-Path -LiteralPath $stageOutPath)) { [IO.Directory]::Move($stageOutPath, $oldOutPath); $movedOldOutputs = $false }
      throw "无法替换发布版目录（可能仍有进程占用）：$StableDir（$($_.Exception.Message)）"
    }
  }
  try {
    [IO.Directory]::Move($stage, $StableDir)
    $swapped = $true
  } catch {
    if ($hadOld -and (Test-Path -LiteralPath $old) -and -not (Test-Path -LiteralPath $StableDir)) {
      try { [IO.Directory]::Move($old, $StableDir) } catch { }
    }
    if ($movedOldOutputs -and (Test-Path -LiteralPath $stageOutPath) -and -not (Test-Path -LiteralPath $oldOutPath)) {
      try { [IO.Directory]::Move($stageOutPath, $oldOutPath) } catch { }
    }
    throw "新发布快照落位失败（已尝试回滚旧目录）：$($_.Exception.Message)"
  }
  if ($hadOld -and (Test-Path -LiteralPath $old)) { Remove-TreeWithJunctions $old }

  # ---------- 5) 回写内测工作区元数据 + 发布源 ----------
  Write-Utf8 (Join-Path $Root 'VERSION') ($target + "`n")
  Write-Utf8 $changelogPath $foldedChangelog
  $rootRelVer = Join-Path $Root ('releases\v' + $target)
  if (Test-Path -LiteralPath $rootRelVer) { Remove-TreeWithJunctions $rootRelVer }
  Copy-Item -LiteralPath (Join-Path $StableDir ('releases\v' + $target)) -Destination $rootRelVer -Recurse -Force
  Copy-Item -LiteralPath (Join-Path $StableDir 'releases\manifest.json') -Destination (Join-Path $Root 'releases\manifest.json') -Force
  Copy-Item -LiteralPath (Join-Path $StableDir 'releases\latest.json') -Destination (Join-Path $Root 'releases\latest.json') -Force
  $distDir = Join-Path $Root 'dist'
  New-Item -ItemType Directory -Force -Path $distDir | Out-Null
  Copy-Item -LiteralPath $zipTmp -Destination (Join-Path $distDir $zipName) -Force

  # ---------- 6) 发布版配置 / 快捷方式 ----------
  if (Test-Path -LiteralPath $StableConfigPath) {
    Copy-Item -LiteralPath $StableConfigPath -Destination ($StableConfigPath + '.prepromote.bak') -Force
  }
  Set-StudioDirConfig $StableConfigPath $StableDir '# ParallelIK Studio 桌面端配置（发布版 · 稳定通道）'
  if (-not (Test-Path -LiteralPath $BetaConfigPath)) {
    Set-StudioDirConfig $BetaConfigPath $Root '# ParallelIK Studio 桌面端配置（内测版 Beta · 开发工作区）'
  }
  Update-ChannelShortcuts $StableDir

  # ---------- 7) 若发布版原先在运行则自动重启并验证 ----------
  $stableExeFinal = Join-Path $StableDir 'ParallelIK-Studio.exe'
  if ($wasStableRunning -and -not $NoRestartStable) {
    Write-Output '[promote] 重启发布版…'
    Start-Process -FilePath $stableExeFinal -ArgumentList '--open' -WorkingDirectory $StableDir
    $ok = $false
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt 35) {
      try {
        $h = Invoke-RestMethod 'http://127.0.0.1:8760/api/health' -TimeoutSec 2
        if ($h.ok) { $ok = $true; break }
      } catch { }
      Start-Sleep -Milliseconds 500
    }
    Write-Output ('[promote] 发布版服务 8760 health=' + $ok + ' after=' + [Math]::Round(((Get-Date) - $t0).TotalSeconds, 1) + 's')
    if (-not $ok) { throw '发布版已同步但重启后 8760 健康检查未就绪，请检查发布版日志' }
  }

  Write-Output ("PROMOTE_OK stable=$target beta=$betaVer stableDir=$StableDir exe=$stableExeFinal zip=$StableDir\releases\v$target\$zipName sha256=$shaZip next_release_date=$nextDate")
  Write-Output ('[promote] 内测版保持 v' + $betaVer + '；下次运行 scripts\beta.ps1 会自动进入下一 minor beta.1。')
} finally {
  if (Test-Path -LiteralPath $stage) { Remove-TreeWithJunctions $stage }
  if (Test-Path -LiteralPath $tmpRoot) { Remove-Item -LiteralPath $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue }
}