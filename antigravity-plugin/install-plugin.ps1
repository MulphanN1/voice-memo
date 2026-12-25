$ErrorActionPreference = "Stop"

$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$dest = Join-Path $env:USERPROFILE ".gemini\config\plugins\voice-memo"

$pyCandidates = @(Get-Command python -All -ErrorAction SilentlyContinue | Where-Object { $_.CommandType -eq "Application" })
$py = ($pyCandidates | Where-Object { $_.Source -notmatch '\\WindowsApps\\' } | Select-Object -First 1).Source
if (-not $py -and $pyCandidates.Count -gt 0) {
  $py = $pyCandidates[0].Source
}
if (-not $py) {
  throw "Python executable not found in PATH"
}

New-Item -ItemType Directory -Force -Path $dest | Out-Null

Get-ChildItem -Path $src -Recurse -File | ForEach-Object {
  $rel = $_.FullName.Substring($src.Length).TrimStart('\', '/')
  $parts = $rel -split '[\\/]'
  if ($parts -contains "__pycache__") { return }
  if ($_.Extension -in ".pyc", ".pyo") { return }
  if ($rel -ieq "install-plugin.ps1") { return }
  $target = Join-Path $dest $rel
  $targetDir = Split-Path -Parent $target
  if (-not (Test-Path -LiteralPath $targetDir)) {
    New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
  }
  Copy-Item -LiteralPath $_.FullName -Destination $target -Force
}

$stalePycache = Join-Path $dest "server\__pycache__"
if (Test-Path -LiteralPath $stalePycache) {
  Remove-Item -LiteralPath $stalePycache -Recurse -Force -ErrorAction SilentlyContinue
}
$staleInstaller = Join-Path $dest "install-plugin.ps1"
if (Test-Path -LiteralPath $staleInstaller) {
  Remove-Item -LiteralPath $staleInstaller -Force -ErrorAction SilentlyContinue
}

$mcpCfg = @{
  mcpServers = @{
    voice = @{
      command = $py
      args = @("-u", '${PLUGIN_ROOT}/server/voice_server.py')
    }
  }
} | ConvertTo-Json -Depth 4

$cfgPath = Join-Path $dest "mcp_config.json"
[System.IO.File]::WriteAllText($cfgPath, $mcpCfg + "`n", [System.Text.UTF8Encoding]::new($false))
Write-Host "Installed Voice Memo plugin to: $dest (Python: $py)"
Write-Host "Make sure Python has packages: pip install mcp soundfile"
