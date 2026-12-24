# Builds the app into dist: the folder "360 Reframer", which runs as it is, and the installer 360-Reframer-<version>-setup.exe (needs Inno Setup 6.7 or newer).
param([switch]$NoInstaller, [switch]$NoTests)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$tmp = Join-Path $env:TEMP "reframe360-build"
$py = "$tmp\venv\Scripts\python.exe"
# Windows clears files out of the temp folder that nobody opened for a week. The rest would still build, but the program would lack parts. So the environment has to be whole.
$whole = (Test-Path $py) -and $(& $py -c "import csv, glob, os, sys; s = os.path.join(sys.prefix, 'Lib', 'site-packages'); sys.exit(not all(os.path.exists(os.path.join(s, row[0])) for r in glob.glob(os.path.join(s, '*.dist-info', 'RECORD')) for row in csv.reader(open(r, encoding='utf-8', newline='')) if not row[0].endswith('.pyc')))"; -not $LASTEXITCODE)
if (-not $whole) { python -m venv --clear "$tmp\venv" }
& $py -m pip install -q -r "$root\requirements.txt" pyinstaller pytest
if ($LASTEXITCODE) { throw "pip failed" }

# faster-whisper brings the plain onnxruntime along. Both use the same folder, and the one for the graphics card has to win.
& $py -c "import sys, onnxruntime; sys.exit('DmlExecutionProvider' not in onnxruntime.get_available_providers())"
if ($LASTEXITCODE) {
    & $py -m pip uninstall -q -y onnxruntime
    & $py -m pip install -q --force-reinstall --no-deps onnxruntime-directml
    if ($LASTEXITCODE) { throw "pip failed" }
}
if (-not $NoTests) {
    & $py -m pytest -q "$root\tests"
    if ($LASTEXITCODE) { throw "The tests failed" }
}

$name, $version = foreach ($word in "NAME", "__version__") { (Select-String -Path "$root\reframe360\__init__.py" -Pattern "^$word = `"([^`"]+)`"").Matches[0].Groups[1].Value }
& $py -m PyInstaller --noconfirm --clean --log-level WARN --distpath "$tmp\dist" --workpath "$tmp\work" "$root\packaging\360-reframer.spec"
if ($LASTEXITCODE) { throw "PyInstaller failed" }
$built = "$tmp\dist\$name"
$out = "$root\dist\$name"
if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force "$root\dist" | Out-Null
Copy-Item -Recurse $built $out
Write-Host "Built $out\$name.exe"

if (-not $NoInstaller) {
    $iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { Write-Host "No installer was made: Inno Setup 6 is missing. Install it with: winget install JRSoftware.InnoSetup"; exit 0 }
    & $iscc /Qp "/DName=$name" "/DVersion=$version" "/DSource=$built" "$root\packaging\installer.iss"
    if ($LASTEXITCODE) { throw "Inno Setup failed" }
    Write-Host "Built $root\dist\360-Reframer-$version-setup.exe"
}
