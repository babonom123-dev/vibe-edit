"""
test_trim.py - 영상 구간 자르기 테스트 (챕터 6)

trim_video()를 다양한 시나리오로 검증.
sample.mp4에서 특정 구간을 잘라 새 파일로 저장.
precise 모드(정확/재인코딩)와 fast 모드(스트림 복사)를 모두 확인.

사용법:
  python test_trim.py             # 대화형 (Enter 대기)
  python test_trim.py --auto      # 비대화형 (전부 연속 실행)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_engine import trim_video, BASE_DIR, OUTPUT_DIR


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
            "시나리오 1: 정확한 컷 (30~60초, 재인코딩)",
            "프레임 정확도 우선 — 30초에서 정확히 시작해 30초간 추출",
            {
                "input_video": sv,
                "start_sec":   30,
                "end_sec":     60,
                "precise":     True,
                "output_name": "trim_01_정확_30s_60s",
            },
        ),
        (
            "시나리오 2: 고속 컷 (0~10초, 스트림 복사)",
            "-c copy 로 초고속 추출 — 키프레임 기준으로 잘라냄",
            {
                "input_video": sv,
                "start_sec":   0,
                "end_sec":     10,
                "precise":     False,
                "output_name": "trim_02_고속_0s_10s",
            },
        ),
        (
            "시나리오 3: 긴 구간 (60~120초, 정확한 컷)",
            "1분~2분 구간을 정확하게 잘라 1분짜리 클립 생성",
            {
                "input_video": sv,
                "start_sec":   60,
                "end_sec":     120,
                "precise":     True,
                "output_name": "trim_03_긴구간_60s_120s",
            },
        ),
        (
            "시나리오 4: 짧은 하이라이트 (100~105초)",
            "5초 짜리 짧은 하이라이트, 정확한 컷",
            {
                "input_video": sv,
                "start_sec":   100,
                "end_sec":     105,
                "precise":     True,
                "output_name": "trim_04_하이라이트_100s_105s",
            },
        ),
    ]


# ─────────────────────────────────────────────
# 사전 점검
# ─────────────────────────────────────────────
def check_prerequisites() -> bool:
    print("\n[사전 확인]")
    if SAMPLE_VIDEO.exists():
        size_mb = SAMPLE_VIDEO.stat().st_size / (1024 * 1024)
        print(f"  영상    : OK  {SAMPLE_VIDEO.name} ({size_mb:.1f} MB)")
        return True
    print(f"  영상    : MISS {SAMPLE_VIDEO}")
    return False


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
        print(f"\n  >> 미리보기에서 결과 확인 (8초 후 다음) <<")
        time.sleep(8)


# ─────────────────────────────────────────────
# 메인 실행
# ─────────────────────────────────────────────
def run_all(interactive: bool = True):
    print("\n" + "★" * 55)
    print("  바이브편집 - 영상 구간 자르기 테스트 (챕터 6)")
    print("★" * 55)

    if not check_prerequisites():
        print("\n[중단] test_assets/sample.mp4 를 확인하세요.")
        sys.exit(1)

    scenarios = build_scenarios()
    total     = len(scenarios)
    results   = []

    if interactive:
        print("\n[안내]")
        print("  - 미리보기 서버(preview_server.py)를 미리 켜두면 즉시 확인 가능.")
        print("    → http://127.0.0.1:8765/ 접속 후 시나리오마다 새로고침")
        print("  - 시나리오 사이 Enter 키로 진행, Ctrl+C로 중단.")
    print()

    for idx, (title, desc, config) in enumerate(scenarios):
        print("\n" + "─" * 55)
        print(f"  [{idx + 1}/{total}] {title}")
        print(f"  설명: {desc}")
        print("─" * 55)

        try:
            output_path = trim_video(config)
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

    trim_files = sorted(OUTPUT_DIR.glob("trim_*.mp4"))
    if trim_files:
        print(f"\n  [output/] 자르기 결과 파일 ({len(trim_files)}개):")
        for f in trim_files:
            size_mb = f.stat().st_size / (1024 * 1024)
            print(f"    - {f.name} ({size_mb:.2f} MB)")
    print()

    return 0 if passed == total else 1


if __name__ == "__main__":
    interactive = "--auto" not in sys.argv
    sys.exit(run_all(interactive=interactive))
