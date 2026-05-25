"""
test_transition.py - 전환 효과 테스트 (챕터 9)

apply_transition() 검증.
sample.mp4 에서 trim_video 로 몇 개 클립을 먼저 만들고,
다양한 xfade 전환 효과로 이어붙여 결과가 정상인지 확인.

사용법:
  python test_transition.py             # 대화형 (Enter 대기)
  python test_transition.py --auto      # 비대화형 (전부 연속 실행)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_engine import apply_transition, trim_video, BASE_DIR, OUTPUT_DIR


# 테스트 자산
TEST_ASSETS  = BASE_DIR / "test_assets"
SAMPLE_VIDEO = TEST_ASSETS / "sample.mp4"

# 챕터 7 test_concat.py 에서 쓰던 클립 디렉토리를 그대로 재사용
CLIP_DIR     = BASE_DIR / "test_assets" / "_concat_clips"


# ─────────────────────────────────────────────
# 합치기 대상 클립 준비
# ─────────────────────────────────────────────
def prepare_clips() -> list[Path]:
    """sample.mp4 에서 3개 구간을 잘라 전환 효과 테스트용 클립 생성."""
    CLIP_DIR.mkdir(parents=True, exist_ok=True)

    clip_specs = [
        ("clip_a_0_10.mp4",   0,  10),
        ("clip_b_30_40.mp4", 30,  40),
        ("clip_c_70_85.mp4", 70,  85),
    ]

    clips: list[Path] = []
    for name, start, end in clip_specs:
        target = CLIP_DIR / name
        if not target.exists():
            out = trim_video({
                "input_video": str(SAMPLE_VIDEO),
                "start_sec":   start,
                "end_sec":     end,
                "precise":     True,
                "output_name": f"_tmp_{name}",
            })
            Path(out).rename(target)
        clips.append(target)

    return clips


# ─────────────────────────────────────────────
# 시나리오 정의
# ─────────────────────────────────────────────
def build_scenarios(clips: list[Path]):
    a, b, c = [str(p) for p in clips]

    return [
        (
            "시나리오 1: 페이드 전환 (2클립, fade 1초)",
            "A → B 사이에 1초 페이드 인/아웃 — 가장 기본적인 전환",
            {
                "input_videos": [a, b],
                "transition":   "fade",
                "duration":     1.0,
                "output_name":  "transition_01_fade_2clips",
            },
        ),
        (
            "시나리오 2: 왼쪽으로 와이프 (3클립, wipeleft 0.8초)",
            "A → B → C 를 왼쪽으로 밀어내는 와이프 전환으로 연결",
            {
                "input_videos": [a, b, c],
                "transition":   "wipeleft",
                "duration":     0.8,
                "output_name":  "transition_02_wipeleft_3clips",
            },
        ),
        (
            "시나리오 3: 원형 오픈 (3클립, circleopen 1.2초)",
            "원이 중앙에서 퍼지며 다음 영상이 드러나는 전환",
            {
                "input_videos": [a, b, c],
                "transition":   "circleopen",
                "duration":     1.2,
                "output_name":  "transition_03_circleopen_3clips",
            },
        ),
        (
            "시나리오 4: 디졸브 긴 전환 (2클립, dissolve 2초)",
            "2초간 서서히 섞이는 디졸브 — 감성적인 연결",
            {
                "input_videos": [a, c],
                "transition":   "dissolve",
                "duration":     2.0,
                "output_name":  "transition_04_dissolve_long",
            },
        ),
        (
            "시나리오 5: 아래로 슬라이드 (3클립, slidedown 0.6초)",
            "빠른 슬라이드 다운 전환 — 짧은 duration 처리 검증",
            {
                "input_videos": [a, b, c],
                "transition":   "slidedown",
                "duration":     0.6,
                "output_name":  "transition_05_slidedown_3clips",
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
        print(f"  원본 영상 : OK  {SAMPLE_VIDEO.name} ({size_mb:.1f} MB)")
        return True
    print(f"  원본 영상 : MISS {SAMPLE_VIDEO}")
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
    print("  바이브편집 - 전환 효과 테스트 (챕터 9)")
    print("★" * 55)

    if not check_prerequisites():
        print("\n[중단] test_assets/sample.mp4 를 확인하세요.")
        sys.exit(1)

    print("\n[클립 준비] sample.mp4 에서 3개 구간 잘라 전환 테스트 대상 생성...")
    clips = prepare_clips()
    for clip in clips:
        size_mb = clip.stat().st_size / (1024 * 1024)
        print(f"  - {clip.name} ({size_mb:.2f} MB)")

    scenarios = build_scenarios(clips)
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
            output_path = apply_transition(config)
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

    trans_files = sorted(OUTPUT_DIR.glob("transition_*.mp4"))
    if trans_files:
        print(f"\n  [output/] 전환 효과 결과 파일 ({len(trans_files)}개):")
        for f in trans_files:
            size_mb = f.stat().st_size / (1024 * 1024)
            print(f"    - {f.name} ({size_mb:.2f} MB)")
    print()

    return 0 if passed == total else 1


if __name__ == "__main__":
    interactive = "--auto" not in sys.argv
    sys.exit(run_all(interactive=interactive))
