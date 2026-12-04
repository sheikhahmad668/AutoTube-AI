# Downloads a portable FFmpeg build into <ELEX>\tools\ffmpeg\bin (no admin rights, nothing installed system-wide).
# Sources: gyan.dev "release essentials" build (linked from ffmpeg.org); fallback: BtbN GitHub build.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = Split-Path -Parent $PSScriptRoot
$destBin = Join-Path $root "tools\ffmpeg\bin"
$zip = Join-Path $env:TEMP "elex-ffmpeg.zip"
$tmp = Join-Path $env:TEMP "elex-ffmpeg-extract"
$urls = @(
  "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
  "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
)
$ok = $false
foreach ($u in $urls) {
  try {
    Write-Output "Downloading FFmpeg from $u"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Invoke-WebRequest -Uri $u -OutFile $zip -UseBasicParsing
    if ((Get-Item $zip).Length -gt 20MB) { $ok = $true; break }
    Write-Output "Download too small, trying next source"
  } catch { Write-Output "Download failed: $($_.Exception.Message)" }
}
if (-not $ok) { Write-Output "FFMPEG_DOWNLOAD_FAILED"; exit 1 }
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
Write-Output "Extracting..."
Expand-Archive -Path $zip -DestinationPath $tmp -Force
$exe = Get-ChildItem -Path $tmp -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
if (-not $exe) { Write-Output "FFMPEG_EXTRACT_FAILED"; exit 1 }
New-Item -ItemType Directory -Force -Path $destBin | Out-Null
Copy-Item -Path (Join-Path $exe.DirectoryName "*") -Destination $destBin -Recurse -Force
Remove-Item $zip -Force -ErrorAction SilentlyContinue
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
& (Join-Path $destBin "ffmpeg.exe") -hide_banner -version | Select-Object -First 1
Write-Output "FFMPEG_OK"
