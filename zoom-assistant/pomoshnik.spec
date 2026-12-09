# -*- mode: python ; coding: utf-8 -*-
# Сборка приложения:  pyinstaller --noconfirm pomoshnik.spec
import sys
from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = collect_all("soundcard")

a = Analysis(["assistant.py"], datas=datas, binaries=binaries, hiddenimports=hiddenimports)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Pomoshnik", console=False)
    coll = COLLECT(exe, a.binaries, a.datas, name="Pomoshnik")
    app = BUNDLE(
        coll,
        name="Pomoshnik.app",
        bundle_identifier="local.pomoshnik.uroke",
        info_plist={
            "CFBundleDisplayName": "Помощник на уроке",
            "CFBundleName": "Помощник на уроке",
            "NSMicrophoneUsageDescription": "Программа слушает звук урока, чтобы делать конспект.",
            "NSHighResolutionCapable": True,
        },
    )
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Pomoshnik", console=False)
