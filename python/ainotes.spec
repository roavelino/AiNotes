# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for the AiNotes CLI sidecar.
Output: dist/ainotes_cli.exe  (single-file executable)

Build with:
    cd python
    pyinstaller ainotes.spec
"""
import sys
import os
from PyInstaller.utils.hooks import collect_all, collect_data_files

block_cipher = None

# Collect faster-whisper and its model files
faster_whisper_datas, faster_whisper_binaries, faster_whisper_hiddenimports = collect_all("faster_whisper")
ctranslate2_datas, ctranslate2_binaries, ctranslate2_hiddenimports = collect_all("ctranslate2")
soundcard_datas, soundcard_binaries, soundcard_hiddenimports = collect_all("soundcard")

all_datas = faster_whisper_datas + ctranslate2_datas + soundcard_datas
all_binaries = faster_whisper_binaries + ctranslate2_binaries + soundcard_binaries
all_hidden = (
    faster_whisper_hiddenimports
    + ctranslate2_hiddenimports
    + soundcard_hiddenimports
    + [
        "ainotes.cli",
        "ainotes.db",
        "ainotes.recorder",
        "ainotes.transcriber",
        "ainotes.call_detector",
        "click",
        "numpy",
        "wave",
        "sqlite3",
        "soundcard",
        "pycaw",
        "pycaw.pycaw",
        "comtypes",
        "psutil",
    ]
)

a = Analysis(
    ["ainotes_entry.py"],
    pathex=[os.path.abspath(".")],
    binaries=all_binaries,
    datas=all_datas,
    hiddenimports=all_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PIL", "IPython"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="ainotes_cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,   # CLI tool — needs console for JSON output
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
