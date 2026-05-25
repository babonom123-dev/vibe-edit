"""
test_subtitle.py - 텍스트 자막 오버레이 테스트 (챕터 5-A)

add_subtitle()을 다양한 시나리오로 검증.
sample.mp4에 한글/영문 자막을 서로 다른 구간·위치·스타일로 표시.

미리보기 서버(preview_server.py)를 켠 상태에서 실행하면
시나리오마다 새로고침으로 결과 확인 가능 (--auto 모드는 8초 대기).

사용법:
  python test_subtitle.py             # 대화형 (Enter 대기)
  python test_subtitle.py --auto      # 비대화형 (전부 연속 실행)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_engine import add_subtitle, BASE_DIR, OUTPUT_DIR, _find_default_font


# ─────────────────────────────────────────────
# 테스트 자산
# ─────────────────────────────────────────────
TEST_ASSETS  = BASE_DIR / "test_assets"
SAMPLE_VIDEO = TEST_ASSETS / "sample.mp4"


# ─────────────────────────────────────────────
# 시나리오 정의
# ─────────────────────────────────────────────
def build_scenarios():
    sv = str(SAMPLE_VIDEO)

    return [
        (
            "시나리오 1: 단일 한글 자막 (하단)",
            "0~8초 동안 '안녕하세요 바이브편집입니다' 하단 표시",
            {
                "input_video": sv,
                "output_name": "subtitle_01_한글_단일_하단",
                "text":      "안녕하세요 바이브편집입니다",
                "start_sec": 0,
                "end_sec":   8,
                "position":  "bottom",
                "font_size": 56,
                "color":     "white",
            },
        ),
        (
            "시나리오 2: 다중 자막 (3개 연속, 위치 각기 다름)",
            "상단 → 중앙 → 하단 순서로 서로 다른 메시지",
            {
                "input_video": sv,
                "output_name": "subtitle_02_3구간_상중하",
                "subtitles": [
                    {"text": "첫 번째 장면: 오프닝",
                     "start_sec": 0,  "end_sec": 5,
                     "position": "top",    "font_size": 48, "color": "yellow"},
                    {"text": "두 번째 장면: 본문",
                     "start_sec": 6,  "end_sec": 12,
                     "position": "center", "font_size": 60, "color": "white"},
                    {"text": "세 번째 장면: 마무리",
                     "start_sec": 13, "end_sec": 20,
                     "position": "bottom", "font_size": 48, "color": "cyan"},
                ],
            },
        ),
        (
            "시나리오 3: 한영 혼합 + 특수문자",
            "한글, English, 숫자, 기호가 섞인 자막",
            {
                "input_video": sv,
                "output_name": "subtitle_03_한영혼합_특수문자",
                "text":      "Vibe Edit v1.0 - 챕터 5-A 완료! (2026)",
                "start_sec": 3,
                "end_sec":   15,
                "position":  "bottom",
                "font_size": 52,
                "color":     "white",
            },
        ),
        (
            "시나리오 4: 동시 표시 자막 (상단+하단 동시)",
            "같은 구간에 상단과 하단 자막 동시 노출",
            {
                "input_video": sv,
                "output_name": "subtitle_04_동시_상하단",
                "subtitles": [
                    {"text": "▲ 상단 제목",
                     "start_sec": 5, "end_sec": 15,
                     "position": "top",    "font_size": 52, "color": "yellow"},
                    {"text": "▼ 하단 설명",
                     "start_sec": 5, "end_sec": 15,
                     "position": "bottom", "font_size": 44, "color": "white"},
                ],
            },
        ),
    ]


# ─────────────────────────────────────────────
# 사전 점검
# ─────────────────────────────────────────────
def check_prerequisites() -> bool:
    print("\n[사전 확인]")
    ok = True

    if SAMPLE_VIDEO.exists():
        size_mb = SAMPLE_VIDEO.stat().st_size / (1024 * 1024)
        print(f"  영상   : OK  {SAMPLE_VIDEO.name} ({size_mb:.1f} MB)")
    else:
        print(f"  영상   : MISS {SAMPLE_VIDEO}")
        ok = False

    font = _find_default_font()
    if font:
        print(f"  폰트   : OK  {Path(font).name}")
    else:
        print(f"  폰트   : WARN 한글 지원 폰트 미탐지 — FFmpeg 내장 폰트 사용 (한글 깨질 수 있음)")

    return ok


def wait_for_user(scenario_idx: int, total: int, interactive: bool):
    if scenario_idx >= total - 1:
        return
    if interactive:
        print(f"\n  >> 미리보기 새로고침 후 Enter로 다음 시나리오 진행 <<")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            print("\n  [중단] 사용자가 종료를 요청했습니다.")
            sys.exit(0)
    else:
        print(f"\n  >> 미리보기에서 [↻ 새로고침]으로 결과 확인 (8초 후 다음) <<")
        time.sleep(8)


# ─────────────────────────────────────────────
# 메인 실행
# ─────────────────────────────────────────────
def run_all(interactive: bool = True):
    print("\n" + "★" * 55)
    print("  바이브편집 - 자막 오버레이 테스트 (챕터 5-A)")
    print("★" * 55)

    if not check_prerequisites():
        print("\n[중단] test_assets/sample.mp4를 확인하세요.")
        sys.exit(1)

    scenarios = build_scenarios()
    total     = len(scenarios)
    results   = []

    if interactive:
        print("\n[안내]")
        print("  - 미리보기 서버(preview_server.py)를 미리 켜두면 즉시 확인 가능.")
        print("    → http://127.0.0.1:8765/ 접속 후 시나리오마다 [↻ 새로고침]")
        print("  - 시나리오 사이 Enter 키로 진행, Ctrl+C로 중단.")
    print()

    for idx, (title, desc, config) in enumerate(scenarios):
        print("\n" + "─" * 55)
        print(f"  [{idx + 1}/{total}] {title}")
        print(f"  설명: {desc}")
        print("─" * 55)

        try:
            output_path = add_subtitle(config)
            output      = Path(output_path)
            size_mb     = output.stat().st_size / (1024 * 1024) if output.exists() else 0
            print(f"  [OK] {output.name} ({size_mb:.2f} MB)")
            results.append((title, True, output.name))
        except Exception as e:
            print(f"  [FAIL] {e}")
            results.append((title, False, str(e)[:100]))

        wait_for_user(idx, total, interactive)

    # ── 최종 요약 ────────────────────────────────
    print("\n" + "=" * 55)
    print("  최종 결과 요약")
    print("=" * 55)
    passed = sum(1 for _, ok, _ in results if ok)
    for title, ok, info in results:
        mark = "OK  " if ok else "FAIL"
        print(f"  [{mark}] {title}")
        print(f"         {info}")
    print(f"\n  통과: {passed}/{total}")

    sub_files = sorted(OUTPUT_DIR.glob("subtitle_*.mp4"))
    if sub_files:
        print(f"\n  [output/] 자막 결과 파일 ({len(sub_files)}개):")
        for f in sub_files:
            size_mb = f.stat().st_size / (1024 * 1024)
            print(f"    - {f.name} ({size_mb:.2f} MB)")
    print()

    return 0 if passed == total else 1


if __name__ == "__main__":
    interactive = "--auto" not in sys.argv
    sys.exit(run_all(interactive=interactive))
