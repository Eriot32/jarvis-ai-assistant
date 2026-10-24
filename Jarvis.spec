# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [
    ('config.py', '.'),
    ('memory.py', '.'),
    ('tools.py', '.'),
    ('voice.py', '.'),
    ('agent.py', '.'),
    ('jarvis_ui.py', '.'),
    ('translation.py', '.'),
    ('vtuber-assets/while-silent.mp4', 'vtuber-assets'),
    ('vtuber-assets/while-talking-or-answering.mp4', 'vtuber-assets'),
]
binaries = []
hiddenimports = [
    'jarvis_ui', 'agent', 'voice', 'tools', 'memory', 'config', 'translation',
    'PIL', 'pyperclip', 'sounddevice', 'pyttsx3', 'pyttsx3.drivers',
    'pyttsx3.drivers.sapi5', 'pythoncom', 'win32com', 'win32crypt',
    'win32gui', 'win32con', 'win32api', 'win32process', 'psutil',
]
tmp_ret = collect_all('customtkinter')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('imageio_ffmpeg')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

# Strip unused Pocketsphinx offline models and non-Windows FLAC binaries (~52 MB bloat)
_unused_tokens = ('pocketsphinx-data', 'flac-linux', 'flac-mac')
a.datas = [d for d in a.datas if not any(tok in d[0].replace('\\', '/') for tok in _unused_tokens)]
a.binaries = [b for b in a.binaries if not any(tok in b[0].replace('\\', '/') for tok in _unused_tokens)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Jarvis',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Jarvis',
)
