# -*- mode: python ; coding: utf-8 -*-
"""
vibeedit.spec — 챕터 19: PyInstaller 빌드 설정
빌드:  pyinstaller --clean --noconfirm vibeedit.spec
산출물: dist/VibeEdit/VibeEdit.exe  (onedir 모드)

onedir 로 선택한 이유:
  · FFmpeg(200MB+) 를 onefile 에 넣으면 매 실행마다 _MEIPASS 에 압축해제 → 시작 5~15초 지연
  · onedir 는 exe 옆에 폴더로 동봉되어 즉시 실행 + FFmpeg 업데이트 교체도 간단
"""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(".").resolve()

# ── 번들링할 리소스/데이터 ──
datas = [
    # FFmpeg 바이너리 (RESOURCE_DIR/ffmpeg/ 로 언팩)
    (str(ROOT / "ffmpeg" / "ffmpeg.exe"), "ffmpeg"),
    (str(ROOT / "ffmpeg" / "README.txt"), "ffmpeg"),
]

# 선택 번들: fonts 폴더 (자막용, 없으면 skip)
if (ROOT / "fonts").exists():
    datas.append((str(ROOT / "fonts"), "fonts"))

# 선택 번들: 샘플 설정 (exe 옆에는 없어도 실행되지만 트리거 기본값 편의상 동봉)
if (ROOT / "triggers.json").exists():
    datas.append((str(ROOT / "triggers.json"), "."))

# customtkinter 리소스 (테마 JSON, 폰트 등)
datas += collect_data_files("customtkinter")
# tkinterdnd2 리소스
datas += collect_data_files("tkinterdnd2")

hiddenimports = []
# tkinterdnd2 는 동적 임포트라 submodule 수집 필요
hiddenimports += collect_submodules("tkinterdnd2")
hiddenimports += collect_submodules("ffpyplayer")
hiddenimports += collect_submodules("providers")

block_cipher = None

a = Analysis(
    ["app_ui.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest", "matplotlib", "numpy.tests",
        "pandas", "scipy", "IPython",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VibeEdit",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,              # FFmpeg 에 UPX 적용하면 깨질 수 있어 비활성
    console=False,           # GUI 앱이라 콘솔 숨김
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "icon.ico") if (ROOT / "icon.ico").exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=["ffmpeg.exe"],
    name="VibeEdit",
)
