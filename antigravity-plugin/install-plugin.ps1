$ErrorActionPreference = "Stop"

$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$dest = Join-Path $env:USERPROFILE ".gemini\config\plugins\voice-memo"
$py = (Get-Command python -ErrorAction Stop).Source

New-Item -ItemType Directory -Force -Path $dest | Out-Null
Copy-Item -Path (Join-Path $src "*") -Destination $dest -Recurse -Force

$mcpCfg = @{
  mcpServers = @{
    voice = @{
      command = $py
      args = @("-u", '${PLUGIN_ROOT}/server/voice_server.py', "--data-dir", '${PLUGIN_DATA}')
    }
  }
} | ConvertTo-Json -Depth 4

Set-Content -Path (Join-Path $dest "mcp_config.json") -Value $mcpCfg -Encoding UTF8
Write-Host "Installed Voice Memo plugin to: $dest"
Write-Host "Make sure Python has packages: pip install mcp soundfile"
