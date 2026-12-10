[CmdletBinding()]
param(
    [switch]$UpdateReferences
)

$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$python = if ($env:PYTHON) { $env:PYTHON }
          elseif (Get-Command python -ErrorAction SilentlyContinue) { "python" }
          else { "python3" }
$programName = if ($IsWindows -or $env:OS -eq "Windows_NT") { "program.exe" } else { "program" }
$exe = [IO.Path]::GetFullPath((Join-Path $root (Join-Path ".pio/build/native" $programName)))
$referenceDir = Join-Path $root "qa_screenshots"
$scratchRoot = Join-Path ([IO.Path]::GetTempPath()) (
    "m5stack-stopwatch-casio-qa-" + [guid]::NewGuid().ToString("N")
)
$runA = Join-Path $scratchRoot "run-a"
$runB = Join-Path $scratchRoot "run-b"
$expectedNames = @(
    "01_connected.png",
    "02_forecast_3h.png",
    "03_stopwatch_el.png",
    "04_timer.png",
    "05_system_diag.png",
    "06_aod_dim.png",
    "07_offline.png",
    "08_alarm.png"
)

$pyHelper = @'
import hashlib, json, sys
from pathlib import Path
from PIL import Image

mode = sys.argv[1]
if mode == "convert":
    for bmp in sorted(Path(sys.argv[2]).glob("*.bmp")):
        png = bmp.with_suffix(".png")
        with Image.open(bmp) as im:
            im.convert("RGBA").save(png)
        bmp.unlink()
elif mode == "compare":
    run_a, run_b, ref_dir = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    names = json.loads(sys.argv[5])
    update = sys.argv[6] == "1"
    issues = []
    def rgba_hash(p: Path) -> bytes:
        with Image.open(p) as im:
            rgba = im.convert("RGBA")
            return hashlib.sha256(f"{rgba.width}x{rgba.height}".encode() + rgba.tobytes()).digest()
    for name in names:
        pa, pb = run_a / name, run_b / name
        if not pa.is_file() or not pb.is_file():
            issues.append(f"FAIL: Missing deterministic screenshot {name}.")
            continue
        if rgba_hash(pa) != rgba_hash(pb):
            issues.append(f"FAIL: Replayed screenshot differs: {name}.")
            continue
        if not update:
            pr = ref_dir / name
            if not pr.is_file():
                issues.append(f"FAIL: Missing visual reference {pr}.")
            elif rgba_hash(pa) != rgba_hash(pr):
                issues.append(f"FAIL: Screenshot pixel mismatch vs reference: {name}.")
    for line in issues:
        print(line)
    sys.exit(1 if issues else 0)
'@

try {
    Push-Location $root
    try {
        & pio run -e native
        if ($LASTEXITCODE -ne 0) { throw "Native simulator build failed." }
        if (-not (Test-Path -LiteralPath $exe)) { throw "Missing native binary: $exe" }
        & $exe --qa-tests
        if ($LASTEXITCODE -ne 0) { throw "Watch feature tests failed." }

        New-Item -ItemType Directory -Force -Path $runA, $runB | Out-Null
        & $exe --qa-shots $runA
        if ($LASTEXITCODE -ne 0) { throw "First screenshot replay failed." }
        & $exe --qa-shots $runB
        if ($LASTEXITCODE -ne 0) { throw "Second screenshot replay failed." }
    }
    finally {
        Pop-Location
    }

    & $python -c $pyHelper convert $runA
    if ($LASTEXITCODE -ne 0) { throw "BMP conversion failed for $runA." }
    & $python -c $pyHelper convert $runB
    if ($LASTEXITCODE -ne 0) { throw "BMP conversion failed for $runB." }

    $namesJson = ConvertTo-Json -Compress -InputObject $expectedNames
    $updateFlag = if ($UpdateReferences) { "1" } else { "0" }
    & $python -c $pyHelper compare $runA $runB $referenceDir $namesJson $updateFlag
    if ($LASTEXITCODE -ne 0) { throw "Native visual QA failed." }

    if ($UpdateReferences) {
        New-Item -ItemType Directory -Force -Path $referenceDir | Out-Null
        foreach ($name in $expectedNames) {
            Copy-Item -LiteralPath (Join-Path $runA $name) -Destination (Join-Path $referenceDir $name) -Force
        }
        Write-Output "Updated visual references in $referenceDir."
    }
    Write-Output "Feature tests and deterministic screenshot checks passed."
}
finally {
    if (Test-Path -LiteralPath $scratchRoot) {
        Remove-Item -LiteralPath $scratchRoot -Recurse -Force
    }
}
