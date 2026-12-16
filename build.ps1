# Builds reframe360.exe (plus its _internal folder) into this folder.
$ErrorActionPreference = "Stop"
$tmp = Join-Path $env:TEMP "reframe360-build"
if (-not (Test-Path "$tmp\venv")) { python -m venv "$tmp\venv" }
& "$tmp\venv\Scripts\python.exe" -m pip install -q -r "$PSScriptRoot\requirements.txt" pyinstaller
if ($LASTEXITCODE) { throw "pip failed" }
Set-Content -Encoding ascii "$tmp\start.py" "from reframe360.__main__ import main`nmain()"
& "$tmp\venv\Scripts\pyinstaller.exe" --noconfirm --clean --onedir --console --name reframe360 --log-level WARN `
  --paths $PSScriptRoot --add-data "$PSScriptRoot\reframe360\app.html;reframe360" `
  --collect-data faster_whisper --collect-all ctranslate2 --collect-submodules mcp.server --collect-submodules glcontext --copy-metadata mcp `
  --distpath "$tmp\dist" --workpath "$tmp\work" --specpath $tmp "$tmp\start.py"
if ($LASTEXITCODE) { throw "pyinstaller failed" }
if (Test-Path "$PSScriptRoot\_internal") { Remove-Item -Recurse -Force "$PSScriptRoot\_internal" }
Copy-Item -Recurse -Force "$tmp\dist\reframe360\*" $PSScriptRoot
Write-Host "Built $PSScriptRoot\reframe360.exe"
