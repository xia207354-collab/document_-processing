# -*- mode: python ; coding: utf-8 -*-

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules


SPEC_PATH = Path(globals().get("SPEC", Path.cwd() / "document_processing.spec")).resolve()
PROJECT_ROOT = SPEC_PATH.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Application code is spread across regular imports, import_module(), and
# runtime-loaded helper scripts under services/media.
project_hiddenimports = collect_submodules("app.multi_source_data_handler")

# These packages are required by runtime-loaded helper scripts or plugin-style
# imports and therefore are easy for static analysis to miss.
runtime_hiddenimports = [
    "av",
    "ctranslate2",
    "faster_whisper",
    "huggingface_hub",
    "multipart",
    "onnxruntime",
    "opencc",
    "tokenizers",
]

hiddenimports = sorted(
    set(
        project_hiddenimports
        + runtime_hiddenimports
        + [
            "core.conf",
            "core.path_conf",
        ]
    )
)


a = Analysis(
    ["main.py"],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=[
        ("app", "app"),
        ("core", "core"),
        ("static", "static"),
    ],
    hiddenimports=hiddenimports,
    hookspath=["./hooks"],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="document_processing",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
