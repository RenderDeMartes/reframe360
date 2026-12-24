# One folder with two programs in it: "360 Reframer.exe" is the app in its window, "reframe360.exe" is for the command line and for Claude.
import os
import re
import shutil

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
from PyInstaller.utils.win32.versioninfo import FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo

root = os.path.dirname(SPECPATH)
icon = os.path.join(root, "reframe360", "web", "icon.ico")
name, version = (re.search(rf'^{word} = "([^"]+)"', open(os.path.join(root, "reframe360", "__init__.py"), encoding="utf-8").read(), re.M)[1] for word in ("NAME", "__version__"))
ffmpeg = os.environ.get("REFRAME360_FFMPEG") or shutil.which("ffmpeg")
if not ffmpeg:
    raise SystemExit("ffmpeg was not found. Install it with: winget install Gyan.FFmpeg")
ffmpeg = os.path.realpath(ffmpeg)
papers = [os.path.join(os.path.dirname(os.path.dirname(ffmpeg)), n) for n in ("LICENSE", "README.txt")]          # its licence has to travel with it


def about(program, text):
    numbers = tuple(int(x) for x in version.split(".")) + (0,)
    words = dict(CompanyName="Render de Martes", FileDescription=text, FileVersion=version, InternalName=program, OriginalFilename=program + ".exe",
                 LegalCopyright="MIT licence", ProductName=name, ProductVersion=version)
    return VSVersionInfo(ffi=FixedFileInfo(filevers=numbers, prodvers=numbers), kids=[
        StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in words.items()])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])])


a = Analysis(
    [os.path.join(SPECPATH, "start.py")],
    pathex=[root],
    binaries=[(ffmpeg, "ffmpeg")],
    datas=[(os.path.join(root, "reframe360", "web"), "reframe360/web"), (os.path.join(root, "reframe360", "models"), "reframe360/models"),
           (os.path.join(root, "LICENSE"), "."), (os.path.join(root, "THIRD-PARTY.md"), "."), *((p, "ffmpeg") for p in papers if os.path.isfile(p)),
           *collect_data_files("faster_whisper"), *copy_metadata("mcp")],
    hiddenimports=[*collect_submodules("mcp.server"), *collect_submodules("glcontext"), "webview.platforms.winforms", "webview.platforms.edgechromium"],
    excludes=["onnx", "sympy", "mpmath", "matplotlib", "pandas", "torch", "IPython", "pytest", "setuptools", "pip", "PyQt5", "PyQt6", "PySide6", "gi", "cefpython3"],
)
pyz = PYZ(a.pure)
window = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=False, icon=icon, version=about(name, name))
words = EXE(pyz, a.scripts, [], exclude_binaries=True, name="reframe360", console=True, icon=icon, version=about("reframe360", f"{name}, command line"))
COLLECT(window, words, a.binaries, a.datas, name=name)
