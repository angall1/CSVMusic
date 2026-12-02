# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import sys
import platform
from PyInstaller.utils.hooks import collect_all

ROOT = Path.cwd()
WINDOWS_FFMPEG = ROOT / 'resources' / 'ffmpeg' / 'windows' / 'ffmpeg.exe'
APP_ICON = ROOT / 'resources' / 'app.ico'
MAC_ICON = ROOT / 'resources' / 'app.icns'

datas = [('resources', 'resources'), ('licenses', 'licenses')]
binaries = []
if WINDOWS_FFMPEG.exists():
    binaries.append((str(WINDOWS_FFMPEG), 'ffmpeg/windows'))
deno_platform = 'windows' if sys.platform.startswith('win') else 'darwin' if sys.platform.startswith('darwin') else 'linux'
deno_name = 'deno.exe' if deno_platform == 'windows' else 'deno'
DENO = ROOT / 'resources' / 'deno' / deno_platform / deno_name
if DENO.exists():
    binaries.append((str(DENO), f'deno/{deno_platform}'))
hiddenimports = []
# PyInstaller's Qt hooks follow the PySide6 modules imported by MonoMusic.
# Collecting all of PySide6 also bundles unused 3D, Bluetooth, PDF, Charts,
# QML, and designer components, adding hundreds of megabytes to the release.
tmp_ret = collect_all('yt_dlp')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('yt_dlp_ejs')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('ytmusicapi')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('mutagen')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    [str(ROOT / 'csvmusic' / 'app.py')],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', '_tkinter', 'Tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    name='MonoMusic',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=platform.machine() if sys.platform == 'darwin' else None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(APP_ICON)] if APP_ICON.exists() else None,
    exclude_binaries=True,
)

bundle = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='MonoMusic',
)

if sys.platform.startswith('darwin'):
    app = BUNDLE(
        bundle,
        name='MonoMusic.app',
        icon=str(MAC_ICON) if MAC_ICON.exists() else None,
        bundle_identifier='com.aaingu.monomusic',
        info_plist={'LSMinimumSystemVersion': '12.0'},
    )
