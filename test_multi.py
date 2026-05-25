"""
test_multi.py - 다중 오버레이 기능 테스트 (챕터 4)

apply_multiple_overlays()를 다양한 시나리오로 검증.
sample.mp4에 logo.png를 서로 다른 구간 / 서로 다른 위치에
2개 이상 동시에 올리는 것을 확인.

미리보기 서버(preview_server.py)를 켠 상태에서 이 스크립트를 실행하면
각 시나리오가 끝날 때마다 사용자가 새로고침으로 결과를 확인할 수 있도록
시나리오 사이에 잠깐 멈춤(Enter 입력 대기)이 들어 있음.

사용법:
  python test_multi.py             # 대화형 (시나리오 사이 Enter 대기)
  python test_multi.py --auto      # 비대화형 (전부 연속 실행)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_engine import apply_multiple_overlays, BASE_DIR, OUTPUT_DIR


# ─────────────────────────────────────────────
# 테스트 자산
# ─────────────────────────────────────────────
TEST_ASSETS  = BASE_DIR / "test_assets"
SAMPLE_VIDEO = TEST_ASSETS / "sample.mp4"
SAMPLE_IMAGE = TEST_ASSETS / "logo.png"


# ─────────────────────────────────────────────
# 시나리오 정의
# 각 시나리오는 (제목, 설명, config dict)
# 출력 파일명을 명시해 미리보기에서 어떤 시나리오인지 식별 가능하도록 함
# ─────────────────────────────────────────────
def build_scenarios():
    """SAMPLE_VIDEO와 SAMPLE_IMAGE 경로를 사용한 시나리오 목록"""
    sv = str(SAMPLE_VIDEO)
    si = str(SAMPLE_IMAGE)

    return [
        (
            "시나리오 1: 2개 오버레이 (서로 다른 구간 + 서로 다른 위치)",
            "0~10초 좌상단 + 15~25초 우하단",
            {
                "input_video": sv,
                "output_name": "multi_01_좌상단_우하단_2개",
                "overlays": [
                    {"image_path": si, "start_sec": 0,  "end_sec": 10,
                     "position": "top_left",     "scale": 60},
                    {"image_path": si, "start_sec": 15, "end_sec": 25,
                     "position": "bottom_right", "scale": 60},
                ],
            },
        ),
        (
            "시나리오 2: 3개 오버레이 (구간 겹침 없음, 위치 모두 다름)",
            "0~5초 좌하단 + 8~13초 중앙 + 16~21초 우상단",
            {
                "input_video": sv,
                "output_name": "multi_02_3구간_연속_3개",
                "overlays": [
                    {"image_path": si, "start_sec": 0,  "end_sec": 5,
                     "position": "bottom_left",  "scale": 50},
                    {"image_path": si, "start_sec": 8,  "end_sec": 13,
                     "position": "center",       "scale": 80},
                    {"image_path": si, "start_sec": 16, "end_sec": 21,
                     "position": "top_right",    "scale": 50},
                ],
            },
        ),
        (
            "시나리오 3: 2개 오버레이 (같은 구간 + 다른 위치) — 동시 표시",
            "5~15초 동안 좌상단과 우상단에 동시에 표시",
            {
                "input_video": sv,
                "output_name": "multi_03_동시표시_좌상단_우상단",
                "overlays": [
                    {"image_path": si, "start_sec": 5, "end_sec": 15,
                     "position": "top_left",  "scale": 50},
                    {"image_path": si, "start_sec": 5, "end_sec": 15,
                     "position": "top_right", "scale": 50},
                ],
            },
        ),
        (
            "시나리오 4: 4개 오버레이 (네 모서리 동시 표시)",
            "10~20초 동안 네 모서리 모두에 동시 표시",
            {
                "input_video": sv,
                "output_name": "multi_04_네모서리_동시",
                "overlays": [
                    {"image_path": si, "start_sec": 10, "end_sec": 20,
                     "position": "top_left",     "scale": 40},
                    {"image_path": si, "start_sec": 10, "end_sec": 20,
                     "position": "top_right",    "scale": 40},
                    {"image_path": si, "start_sec": 10, "end_sec": 20,
                     "position": "bottom_left",  "scale": 40},
                    {"image_path": si, "start_sec": 10, "end_sec": 20,
                     "position": "bottom_right", "scale": 40},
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

    if SAMPLE_IMAGE.exists():
        print(f"  이미지 : OK  {SAMPLE_IMAGE.name}")
    else:
        print(f"  이미지 : MISS {SAMPLE_IMAGE}")
        ok = False

    return ok


def wait_for_user(scenario_idx: int, total: int, interactive: bool):
    """
    대화형 모드에서 사용자 새로고침 대기.
    비대화형 모드에서는 잠깐 sleep 후 다음으로.
    """
    if scenario_idx >= total - 1:
        return  # 마지막 시나리오 후엔 대기 불필요
    if interactive:
        print(f"\n  >> 미리보기 새로고침 후 결과 확인하고 Enter 키를 눌러 다음 시나리오 진행 <<")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            print("\n  [중단] 사용자가 종료를 요청했습니다.")
            sys.exit(0)
    else:
        # 자동 모드: 미리보기에서 새로고침할 시간 확보 (8초)
        print(f"\n  >> 미리보기에서 [↻ 새로고침]으로 결과 확인 (8초 후 다음 시나리오) <<")
        time.sleep(8)


# ─────────────────────────────────────────────
# 메인 실행
# ─────────────────────────────────────────────
def run_all(interactive: bool = True):
    print("\n" + "★" * 55)
    print("  바이브편집 - 다중 오버레이 테스트 (챕터 4)")
    print("★" * 55)

    if not check_prerequisites():
        print("\n[중단] test_assets/ 폴더의 sample.mp4와 logo.png를 확인하세요.")
        sys.exit(1)

    scenarios = build_scenarios()
    total     = len(scenarios)
    results   = []

    if interactive:
        print("\n[안내]")
        print("  - 미리보기 서버(preview_server.py)를 미리 켜두면 결과를 즉시 볼 수 있습니다.")
        print("    → http://127.0.0.1:8765/ 접속 후 시나리오마다 [↻ 새로고침] 클릭")
        print("  - 시나리오 사이 Enter 키로 진행, Ctrl+C로 중단.")
    print()

    for idx, (title, desc, config) in enumerate(scenarios):
        print("\n" + "─" * 55)
        print(f"  [{idx + 1}/{total}] {title}")
        print(f"  설명: {desc}")
        print("─" * 55)

        try:
            output_path = apply_multiple_overlays(config)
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

    # output/ 폴더 현재 상태
    multi_files = sorted(OUTPUT_DIR.glob("multi_*.mp4"))
    if multi_files:
        print(f"\n  [output/] 다중 오버레이 결과 파일 ({len(multi_files)}개):")
        for f in multi_files:
            size_mb = f.stat().st_size / (1024 * 1024)
            print(f"    - {f.name} ({size_mb:.2f} MB)")
    print()


if __name__ == "__main__":
    interactive = "--auto" not in sys.argv
    run_all(interactive=interactive)
