@echo off
REM ─────────────────────────────────────────
REM 챕터 19 — VibeEdit.exe 빌드 스크립트
REM 산출물: dist\VibeEdit\VibeEdit.exe
REM ─────────────────────────────────────────
cd /d %~dp0

echo [빌드] 기존 build/ dist/ 정리...
if exist build rmdir /s /q build
if exist dist  rmdir /s /q dist

echo [빌드] PyInstaller 실행...
pyinstaller --clean --noconfirm vibeedit.spec
if errorlevel 1 (
    echo [실패] 빌드 오류 발생
    exit /b 1
)

echo.
echo [성공] dist\VibeEdit\VibeEdit.exe
echo        폴더 전체를 배포하거나 zip 으로 묶어 공유하세요.
