# Lumen trailer render on Windows (GPU). ASCII only (PowerShell 5.1 safe).
# Usage (from the repo root, in a terminal where dotnet is on PATH):
#   powershell -ExecutionPolicy Bypass -File game\Scripts\Trailer\render_trailer.ps1 -Godot "C:\...\Godot_v4.7.2-stable_mono_win64_console.exe"
# Optional: -Stills "3,24,50"  renders only those still frames (seconds) to $env:TEMP\lumen_trailer_stills
param(
    [Parameter(Mandatory = $true)][string]$Godot,
    [string]$Stills = "",
    [int]$Frames = 1800
)
$ErrorActionPreference = "Stop"
$Game = (Resolve-Path "$PSScriptRoot\..\..").Path
$Root = (Resolve-Path "$Game\..").Path
$Out = Join-Path $Root "trailer\render"
$Work = Join-Path $env:TEMP "lumen_trailer_project"

Push-Location $Game; dotnet build -nologo -v q; if ($LASTEXITCODE -ne 0) { throw "dotnet build failed" }; Pop-Location

# Movie Maker records at the project's viewport size, so render from a copy with a portrait override.
if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }
Copy-Item -Recurse $Game $Work
Set-Content -Encoding ascii -Path (Join-Path $Work "override.cfg") -Value "[display]`r`n`r`nwindow/size/viewport_width=1080`r`nwindow/size/viewport_height=1920`r`n"

$common = @("--path", $Work, "--resolution", "1080x1920", "--fixed-fps", "30")
if ($Stills -ne "") {
    $so = Join-Path $env:TEMP "lumen_trailer_stills"
    & $Godot @common -- --trailer "--trailer-out=$so" "--trailer-stills=$Stills"
    Write-Host "stills: $so"
    exit 0
}

$Raw = Join-Path $Out "raw"
if (Test-Path $Raw) { Remove-Item -Recurse -Force $Raw }
New-Item -ItemType Directory -Force -Path $Raw | Out-Null
$sw = [Diagnostics.Stopwatch]::StartNew()
& $Godot @common --write-movie (Join-Path $Raw "m.png") -- --trailer "--trailer-out=$Out" "--trailer-frames=$Frames"
Write-Host ("render: {0:N0} s" -f $sw.Elapsed.TotalSeconds)

$FramesDir = Join-Path $Out "frames"
if (Test-Path $FramesDir) { Remove-Item -Recurse -Force $FramesDir }
New-Item -ItemType Directory -Force -Path $FramesDir | Out-Null
for ($i = 0; $i -lt $Frames; $i++) {
    $src = Join-Path $Raw ("m{0:D8}.png" -f $i)
    if (-not (Test-Path $src)) { throw "missing $src" }
    Move-Item $src (Join-Path $FramesDir ("{0:D5}.png" -f $i))
}
Remove-Item -Recurse -Force $Raw
Write-Host "frames: $((Get-ChildItem $FramesDir).Count)  events: $(Join-Path $Out 'events.json')"
