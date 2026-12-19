<#
.SYNOPSIS
  ParallelIK Studio 内测版（Beta 通道）构建脚本。

.DESCRIPTION
  所有开发改动都在内测版工作区（D:\Design_center\ParallelIKStudio）进行；本脚本负责：
    1) 递增 BETA_VERSION（默认 beta.1 -> beta.2；若基准版本已不高于发布版 VERSION，自动进入下一个 minor 的 beta.1）
    2) 运行自动化测试（unittest；-SkipTests 跳过）
    3) 用 Channel=beta 编译 ParallelIK-Studio-Beta.exe（端口 8761，独立配置/日志/Profile/版本库）
    4) 打包内测更新源 releases-beta\（zip + manifest.json / latest.json + sha256.txt + release-notes.md）
    5) 更新源码 AppConfig.Version 常量与 BETA_VERSION，可选 -Restart 重启内测版并等待 8761 就绪
  发布版（ParallelIKStudio-Release，端口 8760）完全不受影响；测试通过后用 scripts\promote.ps1 同步到发布版。

.EXAMPLE
  pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\beta.ps1 -Restart
  pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\beta.ps1 -Bump none -SkipTests
  pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\beta.ps1 -Status
#>
[CmdletBinding()]
param(
  [string]$Version = '',
  [ValidateSet('beta', 'none')][string]$Bump = 'beta',
  [switch]$Status,
  [switch]$Restart,
  [switch]$SkipTests,
  [switch]$SkipPackage
)

. (Join-Path $PSScriptRoot 'channel-lib.ps1')

if ($Status) { Show-ChannelStatus; exit 0 }

$betaFile = Join-Path $Root 'BETA_VERSION'
$cur = (Read-Utf8 $betaFile).Trim()
if ($cur.Length -eq 0) { $cur = '2.3.0-beta.1' }

$newVer = ''
if ($Version) {
  $newVer = Normalize-Ver $Version
  if (-not (Test-Beta-SemVer $newVer)) { throw "内测版版本号格式非法：$newVer（需要 X.Y.Z-beta.N，例如 2.3.0-beta.1）" }
} elseif ($Bump -eq 'none') {
  $newVer = $cur
  if (-not (Test-Beta-SemVer $newVer)) { throw "BETA_VERSION 格式非法：$newVer（需要 X.Y.Z-beta.N）" }
} else {
  $newVer = Get-NextBetaVersion $cur
}

Write-Output ('[beta] 内测版构建：v' + $cur + ' -> v' + $newVer)
Write-Output ('[beta] 内测版通道：工作区 ' + $Root + ' · 端口 8761 · 发布版 VERSION=v' + (Read-Utf8 (Join-Path $Root 'VERSION')).Trim())

if (-not $SkipTests) { Invoke-ChannelTests }

$running = @(Get-Process -Name 'ParallelIK-Studio-Beta' -ErrorAction SilentlyContinue)
if ($running.Count -gt 0) {
  if (-not $Restart) {
    $ids = ($running | ForEach-Object { $_.Id }) -join ','
    throw "内测版正在运行（pid=$ids）。请先退出内测版，或使用 -Restart 自动停止旧内测版、构建并重启。"
  }
  Write-Output '[beta] 正在停止旧内测版（含 8761 后端）…'
  Stop-ChannelProcess 'ParallelIK-Studio-Beta' 8761
}

# 源码默认常量同步为当前内测版版本（发布版编译时由 Build-StudioExe 在临时副本中替换 Channel/Version，不改源码）
$srcPath = Join-Path $Root 'runner\StudioApp.cs'
$src = Read-Utf8 $srcPath
$newSrc = [regex]::Replace($src, 'public const string Version = "[^"]*";', 'public const string Version = "' + $newVer + '";')
if ($newSrc -ne $src) { Write-Utf8 $srcPath $newSrc }
Write-Utf8 $betaFile ($newVer + "`n")

$tmpOut = Join-Path $Root 'runner\ParallelIK-Studio-Beta.build.exe'
if (Test-Path -LiteralPath $tmpOut) { Remove-Item -LiteralPath $tmpOut -Force }
Build-StudioExe 'beta' $newVer $tmpOut

$rootExe = Join-Path $Root 'ParallelIK-Studio-Beta.exe'
$runnerExe = Join-Path $Root 'runner\ParallelIK-Studio-Beta.exe'
Copy-Item -LiteralPath $tmpOut -Destination $rootExe -Force
Copy-Item -LiteralPath $tmpOut -Destination $runnerExe -Force
Remove-Item -LiteralPath $tmpOut -Force -ErrorAction SilentlyContinue
$shaExe = Get-Sha256 $rootExe
$sizeExe = (Get-Item -LiteralPath $rootExe).Length
Write-Output ("[beta] 编译完成：$rootExe  size=$sizeExe sha256=$shaExe")

$dateStr = (Get-Date).ToString('yyyy-MM-dd')
$notes = Get-ChangelogUnreleased (Join-Path $Root 'CHANGELOG.md')
if (-not $notes) { $notes = '- 内测版构建（跟随开发工作区改动）。' }

if (-not $SkipPackage) {
  $feedDir = Join-Path $Root 'releases-beta'
  $vdir = Join-Path $feedDir ('v' + $newVer)
  New-Item -ItemType Directory -Force -Path $vdir | Out-Null
  $zipName = 'ParallelIK-Studio-Beta-v' + $newVer + '-win-x64.zip'
  $zipPath = Join-Path $vdir $zipName
  New-ReleasePackage $rootExe 'ParallelIK-Studio-Beta.exe' $newVer $dateStr $zipPath
  $shaZip = Get-Sha256 $zipPath
  $sizeZip = (Get-Item -LiteralPath $zipPath).Length
  Write-Utf8 (Join-Path $vdir 'sha256.txt') ($shaZip + '  ' + $zipName + "`n")
  Write-Utf8 (Join-Path $vdir 'release-notes.md') ('# 内测版 v' + $newVer + '（' + $dateStr + "）`n`n" + $notes + "`n")
  Update-Feed $feedDir $newVer $dateStr ('内测版 v' + $newVer) $notes ('v' + $newVer + '/' + $zipName) $shaZip $sizeZip 14 'beta' ''
  Write-Output ("[beta] 内测更新源已更新：$feedDir  zip_size=$sizeZip sha256=$shaZip")
}

Update-ChannelShortcuts $StableDirDefault

if ($Restart) {
  Write-Output '[beta] 启动内测版…'
  Start-Process -FilePath $rootExe -ArgumentList '--open' -WorkingDirectory $Root
  $ok = $false
  $t0 = Get-Date
  while (((Get-Date) - $t0).TotalSeconds -lt 35) {
    try {
      $h = Invoke-RestMethod 'http://127.0.0.1:8761/api/health' -TimeoutSec 2
      if ($h.ok) { $ok = $true; break }
    } catch { }
    Start-Sleep -Milliseconds 500
  }
  Write-Output ('[beta] 内测服务 8761 health=' + $ok + ' after=' + [Math]::Round(((Get-Date) - $t0).TotalSeconds, 1) + 's')
  if (-not $ok) { throw '内测版启动后 8761 健康检查未就绪' }
}

Write-Output ("BETA_OK version=$newVer exe=$rootExe sha256=$shaExe")