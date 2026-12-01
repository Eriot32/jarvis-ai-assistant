# -*- mode: python ; coding: utf-8 -*-
import os
import re
from PyInstaller.utils.hooks import collect_all

# Single source of truth: version.py. The generated VSVersionInfo script
# gives S1LF1.exe real Properties -> Details metadata, matching both
# installer.iss (fed via build_release.ps1 /DAppVersion) and main.py logs.
_match = re.search(r"__version__\s*=\s*'([^']+)'", open(os.path.join(SPECPATH, 'version.py'), encoding='utf-8').read())
APP_VERSION = _match.group(1) if _match else '0.0.0'
_vt = tuple(int(p) for p in APP_VERSION.split('.'))
while len(_vt) < 4:
    _vt += (0,)
_ver_tuple = _vt[:4]
VERSION_FILE = os.path.join(SPECPATH, 'build_app_version.txt')
with open(VERSION_FILE, 'w', encoding='utf-8') as _vf:
    _vf.write(
        "# UTF-8\n"
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers=({_ver_tuple[0]}, {_ver_tuple[1]}, {_ver_tuple[2]}, {_ver_tuple[3]}),\n"
        f"    prodvers=({_ver_tuple[0]}, {_ver_tuple[1]}, {_ver_tuple[2]}, {_ver_tuple[3]}),\n"
        "    mask=0x3f,\n"
        "    flags=0x0,\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "      StringFileInfo([\n"
        "        StringTable('040904B0', [\n"
        "          StringStruct('CompanyName', 'S1LF1 Project'),\n"
        "          StringStruct('FileDescription', 'S1LF1 AI Desktop Assistant'),\n"
        f"          StringStruct('FileVersion', '{APP_VERSION}'),\n"
        "          StringStruct('InternalName', 'S1LF1'),\n"
        "          StringStruct('LegalCopyright', ''),\n"
        "          StringStruct('OriginalFilename', 'S1LF1.exe'),\n"
        "          StringStruct('ProductName', 'S1LF1'),\n"
        f"          StringStruct('ProductVersion', '{APP_VERSION}'),\n"
        "        ])\n"
        "      ]),\n"
        "      VarFileInfo([VarStruct('Translation', [1033, 1200])])\n"
        "    ]\n"
        ")\n"
    )

datas = [
    ('vtuber-assets/while-silent.webm', 'vtuber-assets'),
    ('vtuber-assets/while-talking-or-answering.webm', 'vtuber-assets'),
    ('vtuber-assets/while-silent.mp4', 'vtuber-assets'),
    ('vtuber-assets/while-talking-or-answering.mp4', 'vtuber-assets'),
]
binaries = []
hiddenimports = [
    's1lf1.ui.webview_app', 's1lf1.ui.native_window', 's1lf1.audio_visualizer', 's1lf1.agent', 's1lf1.voice', 's1lf1.tools', 's1lf1.app_index', 's1lf1.memory', 's1lf1.config', 's1lf1.translation', 's1lf1.tts',
    's1lf1.security', 's1lf1.security.policy', 's1lf1.security.paths', 's1lf1.security.approval', 's1lf1.security.audit',
    's1lf1.llm', 's1lf1.llm.base', 's1lf1.llm.manager', 's1lf1.llm.credentials', 's1lf1.llm.capabilities',
    's1lf1.llm.providers.openai', 's1lf1.llm.providers.groq', 's1lf1.llm.providers.openrouter',
    's1lf1.llm.providers.gemini',
    'PIL', 'pyperclip', 'sounddevice', 'pyttsx3', 'pyttsx3.drivers',
    'pyttsx3.drivers.sapi5', 'pythoncom', 'win32com', 'win32crypt', 'win32cred',
    'keyring', 'keyring.backends.Windows',
    'win32gui', 'win32con', 'win32api', 'win32process', 'psutil',
    's1lf1.tools.audio', 's1lf1.tools.ui_automation', 's1lf1.tools.browser',
    's1lf1.reminders', 's1lf1.tools.reminders', 's1lf1.workflow', 's1lf1.tools.workflow',
    'playwright', 'playwright.sync_api',
]
tmp_ret = collect_all('imageio_ffmpeg')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('edge_tts')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
# Readable page text for search_web result enrichment and fetch_page.
for _pkg in ('trafilatura', 'lxml', 'lxml_html_clean'):
    tmp_ret = collect_all(_pkg)
    datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

# PyWebView UI: WebView2 loader DLLs + bundled JS (webview), .NET bridge
# (pythonnet/clr_loader). The compiled frontend (npm run build in frontend/)
# ships as static files; Node is never needed on the user's machine.
for _pkg in ('webview', 'clr_loader', 'pythonnet'):
    tmp_ret = collect_all(_pkg)
    datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
hiddenimports += ['clr', 'webview.platforms.winforms', 'webview.platforms.edgechromium']
_FRONTEND_DIST = os.path.join(SPECPATH, 'frontend', 'dist')
if os.path.isfile(os.path.join(_FRONTEND_DIST, 'index.html')):
    datas.append((_FRONTEND_DIST, os.path.join('frontend', 'dist')))
else:
    print('WARNING: frontend/dist missing - run "npm ci && npm run build" in frontend/ first.')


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
    name='S1LF1',
    icon='app-icon.ico',
    debug=False,
    bootloader_ignore_signals=False,
    # UPX disabled: antivirus products flag UPX-compressed PyInstaller exes at
    # an elevated rate, which is fatal for a distribute-and-run experience.
    strip=False,
    upx=False,
    version=VERSION_FILE,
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
    upx=False,
    upx_exclude=[],
    name='S1LF1',
)
