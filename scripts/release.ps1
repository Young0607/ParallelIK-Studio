# ParallelIK Studio · 旧发布入口（双通道工作流兼容包装）
# v2.3.0 起采用「内测版 Beta → 发布版 Stable」双通道：
#   1) 所有改动先在内测版工作区（D:\Design_center\ParallelIKStudio）进行，构建内测版：
#        pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\beta.ps1 -Restart
#   2) 自测通过后，把内测版同步为发布版（测试→编译→打包→冻结快照→快捷方式）：
#        pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\promote.ps1
#   本文件保留旧命令名 release.ps1，等价于 promote.ps1（不再直接从源码发版）。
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
Write-Output '[release] 提示：v2.3.0 起发布版由内测版同步生成；正在调用 scripts\promote.ps1（发布版构建请先跑 scripts\beta.ps1）。'
$promote = Join-Path $PSScriptRoot 'promote.ps1'
& $promote @PSBoundParameters
exit $LASTEXITCODE