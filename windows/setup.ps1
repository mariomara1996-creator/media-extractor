# Fetches yt-dlp, deno and ffmpeg into MX_HOME\bin, verifying checksums.
param([switch]$Update, [switch]$Web)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Bin = Join-Path $env:MX_HOME 'bin'
$Tmp = Join-Path $env:TEMP ('mx-' + [guid]::NewGuid())
New-Item -ItemType Directory -Force $Bin, $Tmp | Out-Null

function Get-File($Url, $Name) {
  $Path = Join-Path $Tmp $Name
  & curl.exe -fsSL --proto '=https' --retry 3 -o $Path $Url
  if ($LASTEXITCODE -ne 0) { throw "download: $Name" }
  return $Path
}
function Get-Sum($File, $Name) {
  foreach ($Line in Get-Content $File) {
    $P = $Line.Trim() -split '\s+'
    if ($P.Count -ge 2 -and $P[1].TrimStart('*') -eq $Name) { return $P[0] }
  }
}
function Test-Sum($Path, $Expected) {
  if (-not $Expected -or (Get-FileHash -Algorithm SHA256 $Path).Hash -ne $Expected) { throw "checksum: $Path" }
}
function Test-Need($Name) { return -not (Test-Path (Join-Path $Bin "$Name.exe")) }

try {
  if ($Web) {
    Write-Output 'cloudflared (56 MB)'
    $Rel = Get-Content -Raw (Get-File 'https://api.github.com/repos/cloudflare/cloudflared/releases/latest' 'rel.json') | ConvertFrom-Json
    $A = $Rel.assets | Where-Object { $_.name -eq 'cloudflared-windows-amd64.exe' }
    $F = Get-File $A.browser_download_url 'cloudflared.exe'
    Test-Sum $F ($A.digest -replace '^sha256:', '')
    Move-Item -Force $F $Bin
    exit 0
  }
  if ($Update -or (Test-Need 'yt-dlp')) {
    Write-Output 'yt-dlp (24 MB)'
    $B = 'https://github.com/yt-dlp/yt-dlp/releases/latest/download'
    $F = Get-File "$B/yt-dlp.exe" 'yt-dlp.exe'
    Test-Sum $F (Get-Sum (Get-File "$B/SHA2-256SUMS" 'sums') 'yt-dlp.exe')
    Move-Item -Force $F $Bin
  }
  if ($Update -or (Test-Need 'deno')) {
    Write-Output 'deno (44 MB)'
    $Z = 'deno-x86_64-pc-windows-msvc.zip'
    $B = 'https://github.com/denoland/deno/releases/latest/download'
    $F = Get-File "$B/$Z" 'deno.zip'
    $Text = Get-Content -Raw (Get-File "$B/$Z.sha256sum" 'deno.sum')
    Test-Sum $F ([regex]::Match($Text, '\b[0-9a-fA-F]{64}\b').Value)
    Expand-Archive $F (Join-Path $Tmp 'deno')
    Move-Item -Force (Join-Path $Tmp 'deno\deno.exe') $Bin
  }
  if ((Test-Need 'ffmpeg') -or (Test-Need 'ffprobe')) {
    Write-Output 'ffmpeg (208 MB)'
    $Z = 'ffmpeg-master-latest-win64-gpl.zip'
    $B = 'https://github.com/yt-dlp/FFmpeg-Builds/releases/latest/download'
    $F = Get-File "$B/$Z" 'ffmpeg.zip'
    Test-Sum $F (Get-Sum (Get-File "$B/checksums.sha256" 'ffmpeg.sum') $Z)
    Expand-Archive $F (Join-Path $Tmp 'ffmpeg')
    foreach ($T in 'ffmpeg.exe', 'ffprobe.exe') {
      Get-ChildItem -Recurse -Filter $T (Join-Path $Tmp 'ffmpeg') | Select-Object -First 1 | Move-Item -Force -Destination $Bin
    }
  }
} catch {
  Write-Output $_.Exception.Message
  exit 1
} finally {
  Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}
