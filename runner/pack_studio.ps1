# 打包 ParallelIK-Studio-v<ver>-win-x64.zip → dist\ 与 outputs\；并把 exe 复制到工程根目录
# 版本号来源：工程根目录 VERSION 文件（缺省回退 2.0.0）；使用说明模板：runner\使用说明模板.txt
# 发布请优先使用 scripts\release.ps1（会额外更新 releases\ 清单、CHANGELOG 与下一次发布日期）
param([switch]$SkipRootCopy)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$verFile = Join-Path $root 'VERSION'
$ver = ''
if (Test-Path $verFile) { $ver = (Get-Content -Raw -Encoding UTF8 $verFile).Trim() }
if (-not $ver) { $ver = '2.0.0' }
$ver = $ver -replace '^v', ''
$today = Get-Date -Format 'yyyy-MM-dd'
$stage = Join-Path $env:TEMP ("parik_studio_pack_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$inner = Join-Path $stage 'ParallelIK-Studio'
New-Item -ItemType Directory -Force -Path $inner | Out-Null
Copy-Item (Join-Path $here 'ParallelIK-Studio.exe') $inner
$tpl = Join-Path $here '使用说明模板.txt'
if (Test-Path $tpl) {
  $readme = (Get-Content -Raw -Encoding UTF8 $tpl).Replace('{{VERSION}}', $ver).Replace('{{DATE}}', $today)
  [IO.File]::WriteAllText((Join-Path $inner '使用说明.txt'), $readme, (New-Object System.Text.UTF8Encoding($false)))
} else {
  @"
ParallelIK Studio 桌面端 v$ver（Windows x64）
==============================================
一个软件搞定全部：本机计算服务 + 应用窗口 + 桥接配对 + 公网分享（可选）
"@ | Set-Content -Path (Join-Path $inner '使用说明.txt') -Encoding UTF8
}
$zip = Join-Path $root ("dist\ParallelIK-Studio-v{0}-win-x64.zip" -f $ver)
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $zip) | Out-Null
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $stage 'ParallelIK-Studio') -DestinationPath $zip -CompressionLevel Optimal
Copy-Item $zip (Join-Path $root 'outputs') -Force
if (-not $SkipRootCopy) {
  try { Copy-Item (Join-Path $here 'ParallelIK-Studio.exe') (Join-Path $root 'ParallelIK-Studio.exe') -Force }
  catch { Write-Warning ("根目录 ParallelIK-Studio.exe 正在运行被占用，已跳过覆盖（新包位于 {0}）" -f $zip) }
}
Remove-Item $stage -Recurse -Force
$item = Get-Item $zip
Write-Output ("[OK] {0}  ({1} bytes)" -f $item.FullName, $item.Length)