# ParallelIK Studio · 双通道（内测版 Beta / 发布版 Stable）公共脚本库
# 由 scripts\beta.ps1 / scripts\promote.ps1 点源引用；兼容 Windows PowerShell 5.1 与 PowerShell 7。
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

if (-not $script:ChannelLibLoaded) {
  $script:ChannelLibLoaded = $true
  $script:Here = $PSScriptRoot
  $script:Root = Split-Path -Parent $script:Here
  $script:StableDirDefault = Join-Path (Split-Path -Parent $script:Root) 'ParallelIKStudio-Release'
  $script:Csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
  $script:Py = Join-Path $script:Root '.venv\Scripts\python.exe'
  $script:TestModules = @('tests.test_elbow_modes', 'tests.test_multiuser', 'tests.test_server', 'tests.test_core')
  $script:Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
  $script:StableConfigPath = Join-Path $env:APPDATA 'ParallelIK\ComputeRunner\config.txt'
  $script:BetaConfigPath = Join-Path $env:APPDATA 'ParallelIK\Beta\ComputeRunner\config.txt'
}

# ------------------------------------------------------------------ 基础 IO
function Write-Utf8([string]$Path, [string]$Text) {
  $dir = Split-Path -Parent $Path
  if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
  [IO.File]::WriteAllText($Path, $Text, $script:Utf8NoBom)
}
function Read-Utf8([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return '' }
  return [IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8)
}
function Get-Sha256([string]$Path) {
  return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}
function Remove-TreeWithJunctions([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return }
  try {
    Get-ChildItem -LiteralPath $Path -Force -Directory -ErrorAction SilentlyContinue | ForEach-Object {
      if (($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        & cmd.exe /c rmdir "`"$($_.FullName)`"" 2>$null | Out-Null
      }
    }
  } catch { }
  if (Test-Path -LiteralPath $Path) {
    try { Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue } catch { }
  }
}
function Remove-EmptyOrTempDir([string]$Path) {
  if ($Path -and (Test-Path -LiteralPath $Path)) { Remove-TreeWithJunctions $Path }
}

# ------------------------------------------------------------------ 版本号（支持 -beta.N 预发布）
function Normalize-Ver([string]$V) {
  if ($null -eq $V) { return '' }
  return (([string]$V).Trim() -replace '^[vV]', '').Trim()
}
function Test-Stable-SemVer([string]$V) {
  return ($V -match '^\d+\.\d+\.\d+$')
}
function Test-Beta-SemVer([string]$V) {
  return ($V -match '^\d+\.\d+\.\d+-beta\.\d+$')
}
function Get-VerParts([string]$V) {
  $s = Normalize-Ver $V
  $pre = @()
  $cut = $s.IndexOf('-')
  if ($cut -ge 0) {
    $preStr = $s.Substring($cut + 1)
    $plus = $preStr.IndexOf('+')
    if ($plus -ge 0) { $preStr = $preStr.Substring(0, $plus) }
    if ($preStr.Length -gt 0) { $pre = @($preStr.Split('.')) }
    $s = $s.Substring(0, $cut)
  }
  $nums = @(0, 0, 0)
  $p = $s.Split('.')
  for ($i = 0; $i -lt 3 -and $i -lt $p.Count; $i++) {
    $n = 0
    [void][int]::TryParse($p[$i], [ref]$n)
    $nums[$i] = $n
  }
  return @{ Main = $nums; Pre = $pre }
}
function Compare-ChannelVersion([string]$A, [string]$B) {
  $pa = Get-VerParts $A
  $pb = Get-VerParts $B
  for ($i = 0; $i -lt 3; $i++) {
    if ($pa.Main[$i] -lt $pb.Main[$i]) { return -1 }
    if ($pa.Main[$i] -gt $pb.Main[$i]) { return 1 }
  }
  $xa = @($pa.Pre); $xb = @($pb.Pre)
  if ($xa.Count -eq 0 -and $xb.Count -eq 0) { return 0 }
  if ($xa.Count -eq 0) { return 1 }
  if ($xb.Count -eq 0) { return -1 }
  $n = [Math]::Max($xa.Count, $xb.Count)
  for ($i = 0; $i -lt $n; $i++) {
    if ($i -ge $xa.Count) { return -1 }
    if ($i -ge $xb.Count) { return 1 }
    [long]$na = 0; [long]$nb = 0
    $ia = [long]::TryParse([string]$xa[$i], [ref]$na)
    $ib = [long]::TryParse([string]$xb[$i], [ref]$nb)
    if ($ia -and $ib) {
      if ($na -ne $nb) { if ($na -lt $nb) { return -1 } else { return 1 } }
    } elseif ($ia) { return -1 }
    elseif ($ib) { return 1 }
    else {
      $c = [string]::CompareOrdinal([string]$xa[$i], [string]$xb[$i])
      if ($c -ne 0) { if ($c -lt 0) { return -1 } else { return 1 } }
    }
  }
  return 0
}
function Get-NextBetaVersion([string]$Current) {
  if ($Current -notmatch '^(\d+\.\d+\.\d+)-beta\.(\d+)$') { throw "BETA_VERSION 格式非法：$Current（需要 X.Y.Z-beta.N）" }
  $base = $Matches[1]
  $num = [int]$Matches[2]
  $stable = Normalize-Ver (Read-Utf8 (Join-Path $script:Root 'VERSION')).Trim()
  if ($stable.Length -gt 0 -and (Compare-ChannelVersion $base $stable) -le 0) {
    $p = $base.Split('.')
    $major = [int]$p[0]
    $minor = [int]$p[1] + 1
    return ("{0}.{1}.0-beta.1" -f $major, $minor)
  }
  return ("{0}-beta.{1}" -f $base, ($num + 1))
}

# ------------------------------------------------------------------ CHANGELOG
function Get-ChangelogUnreleased([string]$ChangelogPath) {
  $t = Read-Utf8 $ChangelogPath
  if ($t.Length -eq 0) { return '' }
  $m = [regex]::Match($t, '(?s)## \[Unreleased\]\s*\r?\n(.*?)(?=\r?\n## \[)')
  if (-not $m.Success) { return '' }
  $body = $m.Groups[1].Value.Trim()
  if ($body.Length -eq 0) { return '' }
  if ($body -match '^（下一次') { return '' }
  return $body
}
function Get-FoldedChangelog([string]$ChangelogPath, [string]$Version, [string]$Date, [string]$Notes) {
  $t = Read-Utf8 $ChangelogPath
  $placeholder = '（下一次双周发布的更新说明写在这里；内测版构建 `scripts\beta.ps1` 不折叠，同步发布 `scripts\promote.ps1` 时自动折叠到新版本号下。）'
  if ($t.Length -eq 0) {
    return ("# 更新日志（CHANGELOG）`r`n`r`n## [Unreleased]`r`n`r`n" + $placeholder + "`r`n`r`n## [" + $Version + "] - " + $Date + "`r`n`r`n" + $Notes + "`r`n")
  }
  $idx = $t.IndexOf('## [Unreleased]')
  if ($idx -lt 0) {
    return ($t.TrimEnd() + "`r`n`r`n## [Unreleased]`r`n`r`n" + $placeholder + "`r`n`r`n## [" + $Version + "] - " + $Date + "`r`n`r`n" + $Notes + "`r`n")
  }
  $prefix = $t.Substring(0, $idx)
  $after = $t.Substring($idx)
  $nextIdx = $after.IndexOf("`n## [")
  if ($nextIdx -lt 0) { $rest = '' } else { $rest = $after.Substring($nextIdx + 1) }
  $body = if ($Notes) { $Notes.Trim() } else { '（本次发布说明为空）' }
  $newText = $prefix + "## [Unreleased]`r`n`r`n" + $placeholder + "`r`n`r`n## [" + $Version + "] - " + $Date + "`r`n`r`n" + $body + "`r`n"
  if ($rest.Length -gt 0) { $newText += "`r`n" + $rest.TrimStart() }
  if (-not $newText.EndsWith("`n")) { $newText += "`r`n" }
  return $newText
}

# ------------------------------------------------------------------ 编译 / 打包
function Build-StudioExe([string]$Channel, [string]$Version, [string]$OutExe) {
  $outDir = Split-Path -Parent $OutExe
  if (-not (Test-Path -LiteralPath $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
  $src = Read-Utf8 (Join-Path $script:Root 'runner\StudioApp.cs')
  $src = [regex]::Replace($src, 'public const string Channel = "[^"]*";', 'public const string Channel = "' + $Channel + '";')
  $src = [regex]::Replace($src, 'public const string Version = "[^"]*";', 'public const string Version = "' + $Version + '";')
  $tmpDir = Join-Path $script:Root ('runner\.build\' + $Channel + '_' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
  New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null
  $tmpSrc = Join-Path $tmpDir 'StudioApp.cs'
  Write-Utf8 $tmpSrc $src
  try {
    Push-Location (Join-Path $script:Root 'runner')
    try {
      $cscArgs = @(
        '/nologo', '/target:winexe', '/optimize+', '/platform:x64', '/codepage:65001',
        ('/out:' + $OutExe),
        '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll', '/r:System.Web.Extensions.dll',
        '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll',
        '/win32icon:runner.ico', '/win32manifest:app.manifest', $tmpSrc
      )
      $out = & $script:Csc @cscArgs 2>&1
      $code = $LASTEXITCODE
      if ($out) { $out | ForEach-Object { Write-Output ("[csc] " + [string]$_) } }
      if ($code -ne 0) { throw "csc 编译失败（exit=$code）" }
    } finally { Pop-Location }
  } finally {
    Remove-Item -LiteralPath $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
  }
  if (-not (Test-Path -LiteralPath $OutExe)) { throw "编译产物不存在：$OutExe" }
}

function New-UsageText([string]$Version, [string]$Date, [string]$Channel) {
  $tplPath = Join-Path $script:Root 'runner\使用说明模板.txt'
  $tpl = Read-Utf8 $tplPath
  if ($tpl.Length -eq 0) { $tpl = "ParallelIK Studio v{{VERSION}}（{{DATE}} · {{CHANNEL_LABEL}}）`r`n" }
  $isBeta = ($Channel -eq 'beta')
  $map = @{
    '{{VERSION}}' = $Version
    '{{DATE}}' = $Date
    '{{CHANNEL_LABEL}}' = $(if ($isBeta) { '内测版 Beta' } else { '发布版 Stable' })
    '{{PORT}}' = $(if ($isBeta) { '8761' } else { '8760' })
    '{{CHANNEL_SHORTCUT}}' = $(if ($isBeta) { 'ParallelIK Studio 内测版' } else { 'ParallelIK Studio' })
    '{{CHANNEL_RUNTIME_DIR}}' = $(if ($isBeta) { $script:Root } else { $script:StableDirDefault })
    '{{CHANNEL_EXE}}' = $(if ($isBeta) { 'ParallelIK-Studio-Beta.exe' } else { 'ParallelIK-Studio.exe' })
  }
  $out = $tpl
  foreach ($k in $map.Keys) { $out = $out.Replace($k, [string]$map[$k]) }
  return $out
}

function New-ReleasePackage([string]$ExePath, [string]$ExeName, [string]$Version, [string]$Date, [string]$OutZip) {
  Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction SilentlyContinue
  $parent = Split-Path -Parent $OutZip
  if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
  if (Test-Path -LiteralPath $OutZip) { Remove-Item -LiteralPath $OutZip -Force }
  $packRoot = Join-Path ([IO.Path]::GetTempPath()) ('parik_pack_' + [Guid]::NewGuid().ToString('N').Substring(0, 10))
  $appDir = Join-Path $packRoot 'ParallelIK-Studio'
  New-Item -ItemType Directory -Force -Path $appDir | Out-Null
  try {
    Copy-Item -LiteralPath $ExePath -Destination (Join-Path $appDir $ExeName) -Force
    $channel = $(if ($ExeName -match 'Beta') { 'beta' } else { 'stable' })
    Write-Utf8 (Join-Path $appDir '使用说明.txt') (New-UsageText $Version $Date $channel)
    [IO.Compression.ZipFile]::CreateFromDirectory($packRoot, $OutZip)
  } finally {
    Remove-Item -LiteralPath $packRoot -Recurse -Force -ErrorAction SilentlyContinue
  }
  if (-not (Test-Path -LiteralPath $OutZip)) { throw "打包失败：$OutZip" }
}

# ------------------------------------------------------------------ 更新清单
function Update-Feed([string]$FeedDir, [string]$Version, [string]$Date, [string]$Title, [string]$Notes, [string]$FileRel, [string]$Sha256, [long]$Size, [int]$CadenceDays, [string]$Channel, [string]$NextReleaseDate) {
  $manifestPath = Join-Path $FeedDir 'manifest.json'
  $oldList = @()
  if (Test-Path -LiteralPath $manifestPath) {
    try {
      $old = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
      if ($old.PSObject.Properties.Name -contains 'releases' -and $old.releases) {
        $oldList = @($old.releases | Where-Object { $_.version -ne $Version })
      }
    } catch { $oldList = @() }
  }
  $entry = [ordered]@{
    version = $Version
    date = $Date
    title = $Title
    notes = $Notes
    file = $FileRel
    url = ''
    sha256 = $Sha256
    size = $Size
  }
  $all = @($entry) + $oldList
  $manifest = [ordered]@{
    latest = $Version
    channel = $Channel
    cadence_days = $CadenceDays
    next_release_date = $NextReleaseDate
    updated_at = (Get-Date).ToString('yyyy-MM-ddTHH:mm:sszzz')
    release = $entry
    releases = $all
  }
  $json = $manifest | ConvertTo-Json -Depth 8
  Write-Utf8 $manifestPath $json
  Write-Utf8 (Join-Path $FeedDir 'latest.json') $json
}

# ------------------------------------------------------------------ 配置 / 快捷方式
function Set-StudioDirConfig([string]$ConfigPath, [string]$StudioDir, [string]$Header) {
  $lines = @()
  if (Test-Path -LiteralPath $ConfigPath) { $lines = @(Get-Content -LiteralPath $ConfigPath -Encoding UTF8) }
  $out = @(); $found = $false
  foreach ($l in $lines) {
    if ($l -match '^\s*studioDir\s*=') { $out += ('studioDir=' + $StudioDir); $found = $true }
    else { $out += $l }
  }
  if (-not $found) {
    if ($out.Count -eq 0) { $out = @($Header, ('studioDir=' + $StudioDir)) }
    else { $out = @(('studioDir=' + $StudioDir)) + $out }
  }
  Write-Utf8 $ConfigPath (($out -join "`r`n") + "`r`n")
}
function Update-DesktopShortcut([string]$LnkPath, [string]$TargetExe, [string]$Arguments, [string]$WorkDir, [string]$Description) {
  if (-not (Test-Path -LiteralPath $TargetExe)) { return }
  $sh = New-Object -ComObject WScript.Shell
  $sc = $sh.CreateShortcut($LnkPath)
  $sc.TargetPath = $TargetExe
  $sc.Arguments = $Arguments
  $sc.WorkingDirectory = $WorkDir
  $sc.IconLocation = ($TargetExe + ',0')
  $sc.Description = $Description
  $sc.Save()
}
function Update-ChannelShortcuts([string]$StableDir) {
  $desktop = [Environment]::GetFolderPath('Desktop')
  $stableExe = Join-Path $StableDir 'ParallelIK-Studio.exe'
  if (Test-Path -LiteralPath $stableExe) {
    Update-DesktopShortcut (Join-Path $desktop 'ParallelIK Studio.lnk') $stableExe '--open' $StableDir 'ParallelIK Studio（发布版）'
  }
  $betaExe = Join-Path $script:Root 'ParallelIK-Studio-Beta.exe'
  if (Test-Path -LiteralPath $betaExe) {
    Update-DesktopShortcut (Join-Path $desktop 'ParallelIK Studio 内测版.lnk') $betaExe '--open' $script:Root 'ParallelIK Studio（内测版 Beta）'
  }
}

# ------------------------------------------------------------------ 进程 / 测试
function Stop-ChannelProcess([string]$ProcName, [int]$Port) {
  Get-Process -Name $ProcName -ErrorAction SilentlyContinue | ForEach-Object {
    try { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue } catch { }
  }
  Start-Sleep -Milliseconds 600
  if ($Port -gt 0) {
    try {
      $conns = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
      foreach ($c in $conns) { & taskkill.exe /PID $c.OwningProcess /F /T 2>$null | Out-Null }
    } catch { }
  }
  Start-Sleep -Milliseconds 400
}
function Invoke-ChannelTests {
  $testArgs = @('-m', 'unittest') + $script:TestModules
  Write-Output ('[test] ' + $script:Py + ' -m unittest ' + ($script:TestModules -join ' '))
  Push-Location $script:Root
  try { & $script:Py @testArgs; $code = $LASTEXITCODE } finally { Pop-Location }
  if ($code -ne 0) { throw "自动化测试失败（exit=$code），已中止" }
  Write-Output '[test] PASS'
}
function Show-ChannelStatus {
  $betaVer = (Read-Utf8 (Join-Path $script:Root 'BETA_VERSION')).Trim()
  $stableVer = (Read-Utf8 (Join-Path $script:Root 'VERSION')).Trim()
  $stableDir = $script:StableDirDefault
  Write-Output '==== ParallelIK Studio 双通道状态 ===='
  Write-Output ('内测版工作区 : ' + $script:Root)
  Write-Output ('内测版版本   : v' + $betaVer + '  (通道端口 8761，exe ParallelIK-Studio-Beta.exe)')
  Write-Output ('内测版 exe   : ' + (Test-Path (Join-Path $script:Root 'ParallelIK-Studio-Beta.exe')) + '  ' + (Join-Path $script:Root 'ParallelIK-Studio-Beta.exe'))
  Write-Output ('内测版更新源 : ' + (Join-Path $script:Root 'releases-beta'))
  Write-Output ('发布版版本   : v' + $stableVer + '  (通道端口 8760，exe ParallelIK-Studio.exe)')
  Write-Output ('发布版快照区 : ' + $stableDir + '  exists=' + (Test-Path $stableDir))
  Write-Output ('发布版 exe   : ' + (Test-Path (Join-Path $stableDir 'ParallelIK-Studio.exe')) + '  ' + (Join-Path $stableDir 'ParallelIK-Studio.exe'))
  Write-Output ('发布版更新源 : ' + (Join-Path $stableDir 'releases'))
  Write-Output ('发布版配置   : ' + $script:StableConfigPath)
  Write-Output ('内测版配置   : ' + $script:BetaConfigPath)
  foreach ($pn in 'ParallelIK-Studio-Beta', 'ParallelIK-Studio') {
    $ps = @(Get-Process -Name $pn -ErrorAction SilentlyContinue)
    if ($ps.Count -eq 0) { Write-Output ('进程 ' + $pn + ' : 未运行') }
    else { foreach ($p in $ps) { Write-Output ('进程 ' + $pn + ' : pid=' + $p.Id + ' path=' + $p.Path) } }
  }
  foreach ($port in 8760, 8761) {
    try {
      $ls = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
      if ($ls.Count -eq 0) { Write-Output ('端口 ' + $port + ' : 无监听') }
      else { foreach ($l in $ls) { Write-Output ('端口 ' + $port + ' : ' + $l.LocalAddress + ' pid=' + $l.OwningProcess) } }
    } catch { Write-Output ('端口 ' + $port + ' : 查询失败') }
  }
  foreach ($f in (Join-Path $script:Root 'releases-beta\manifest.json'), (Join-Path $stableDir 'releases\manifest.json')) {
    if (Test-Path -LiteralPath $f) {
      try {
        $m = Get-Content -LiteralPath $f -Raw -Encoding UTF8 | ConvertFrom-Json
        Write-Output ('清单 ' + $f + ' -> latest=' + $m.latest + ' channel=' + $m.channel + ' next=' + $m.next_release_date)
      } catch { Write-Output ('清单 ' + $f + ' 解析失败') }
    } else { Write-Output ('清单不存在 : ' + $f) }
  }
}