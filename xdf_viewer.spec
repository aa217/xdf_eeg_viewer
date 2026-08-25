# PyInstaller spec for XDF Viewer.  Build with:  pyinstaller xdf_viewer.spec --noconfirm
# Set XDF_VIEWER_ONEFILE=1 to produce a single dist\XDF Viewer.exe instead of a folder.
import os

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None
ONEFILE = os.environ.get("XDF_VIEWER_ONEFILE") == "1"

# Excluding any PyQt6 submodule here makes PyInstaller drop the whole package, so list none.
EXCLUDES = [
    "PyQt5",
    "PySide2",
    "PySide6",
    "matplotlib",
    "scipy",
    "pandas",
    "IPython",
    "tkinter",
]

a = Analysis(
    ["xdf_viewer.py"],
    pathex=[],
    binaries=[],
    datas=[],
    # pyqtgraph.Qt resolves its binding at runtime, so PyQt6 has to be named explicitly.
    # It imports sip + uic unconditionally and probes QtSvg/QtOpenGLWidgets/QtTest.
    hiddenimports=collect_submodules("pyxdf")
    + [
        "PyQt6",
        "PyQt6.sip",
        "PyQt6.uic",
        "PyQt6.QtCore",
        "PyQt6.QtGui",
        "PyQt6.QtWidgets",
        "PyQt6.QtSvg",
        "PyQt6.QtOpenGLWidgets",
        "PyQt6.QtTest",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    *([a.binaries, a.zipfiles, a.datas] if ONEFILE else [[]]),
    exclude_binaries=not ONEFILE,
    name="XDF Viewer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

if not ONEFILE:
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="XDF Viewer",
    )
