"""
test_speed.py - 속도 조절 테스트 (챕터 8)

change_speed()를 다양한 배속으로 검증.
sample.mp4에 대해 2배속, 4배속(atempo 체인), 0.5배 슬로모션,
0.25배 초저속(atempo 체인), 오디오 제거 모드를 모두 확인.

사용법:
  python test_speed.py             # 대화형 (Enter 대기)
  python test_speed.py --auto      # 비대화형 (전부 연속 실행)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_engine import change_speed, BASE_DIR, OUTPUT_DIR


# 테스트 자산
TEST_ASSETS  = BASE_DIR / "test_assets"
SAMPLE_VIDEO = TEST_ASSETS / "sample.mp4"


# ─────────────────────────────────────────────
# 시나리오 정의
# ─────────────────────────────────────────────
def build_scenarios():
    sv = str(SAMPLE_VIDEO)

    return [
        (
            "시나리오 1: 2배속 (빠른 재생, 피치 보존)",
            "비디오 setpts=PTS/2 + 오디오 atempo=2.0 — 길이 1/2로 단축",
            {
                "input_video": sv,
                "speed":       2.0,
                "keep_audio":  True,
                "output_name": "speed_01_2x_배속",
            },
        ),
        (
            "시나리오 2: 4배속 (atempo 체인 — 2.0 × 2.0)",
            "atempo 최대 2.0 제한 때문에 내부적으로 체인 합성 동작 확인",
            {
                "input_video": sv,
                "speed":       4.0,
                "keep_audio":  True,
                "output_name": "speed_02_4x_체인",
            },
        ),
        (
            "시나리오 3: 0.5배 슬로모션 (절반 속도)",
            "비디오 setpts=PTS/0.5 + 오디오 atempo=0.5 — 길이 2배로 늘어남",
            {
                "input_video": sv,
                "speed":       0.5,
                "keep_audio":  True,
                "output_name": "speed_03_0_5x_슬로모션",
            },
        ),
        (
            "시나리오 4: 0.25배 초저속 (atempo 체인 — 0.5 × 0.5)",
            "극단적 슬로모션 — atempo 최소 0.5 제한을 체인으로 돌파",
            {
                "input_video": sv,
                "speed":       0.25,
                "keep_audio":  True,
                "output_name": "speed_04_0_25x_초저속",
            },
        ),
        (
            "시나리오 5: 3배속 + 오디오 제거 (무음 속성 영상)",
            "keep_audio=False — 비디오만 처리, 타임랩스/무음 클립 용도",
            {
                "input_video": sv,
                "speed":       3.0,
                "keep_audio":  False,
                "output_name": "speed_05_3x_무음",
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
    print("  바이브편집 - 속도 조절 테스트 (챕터 8)")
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
        print("\n" + "-" * 55)
        print(f"  [{idx + 1}/{total}] {title}")
        print(f"  설명: {desc}")
        print("-" * 55)

        try:
            output_path = change_speed(config)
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

    speed_files = sorted(OUTPUT_DIR.glob("speed_*.mp4"))
    if speed_files:
        print(f"\n  [output/] 속도 조절 결과 파일 ({len(speed_files)}개):")
        for f in speed_files:
            size_mb = f.stat().st_size / (1024 * 1024)
            print(f"    - {f.name} ({size_mb:.2f} MB)")
    print()

    return 0 if passed == total else 1


if __name__ == "__main__":
    interactive = "--auto" not in sys.argv
    sys.exit(run_all(interactive=interactive))
