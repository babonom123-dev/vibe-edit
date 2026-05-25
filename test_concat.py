"""
test_concat.py - 영상 합치기 테스트 (챕터 7)

concat_videos()를 다양한 시나리오로 검증.
sample.mp4 단일 원본에서 trim_video()로 여러 클립을 먼저 만들고,
그것들을 합치는 방식으로 concat 기능을 검증.

사용법:
  python test_concat.py             # 대화형 (Enter 대기)
  python test_concat.py --auto      # 비대화형 (전부 연속 실행)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_engine import concat_videos, trim_video, BASE_DIR, OUTPUT_DIR, TEMP_DIR


# 테스트 자산
TEST_ASSETS  = BASE_DIR / "test_assets"
SAMPLE_VIDEO = TEST_ASSETS / "sample.mp4"

# concat 테스트용 임시 클립 저장 위치 (output 이 아닌 temp 계열로 별도 관리)
CLIP_DIR     = BASE_DIR / "test_assets" / "_concat_clips"


# ─────────────────────────────────────────────
# 합치기 대상 클립 준비 (sample.mp4 → 여러 구간)
# ─────────────────────────────────────────────
def prepare_clips() -> list[Path]:
    """sample.mp4 에서 3개 구간을 잘라 concat 테스트용 클립 생성."""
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
            # precise=True 로 잘라 모든 클립이 동일 인코딩을 가지게 함 → -c copy concat 가능
            out = trim_video({
                "input_video": str(SAMPLE_VIDEO),
                "start_sec":   start,
                "end_sec":     end,
                "precise":     True,
                "output_name": f"_tmp_{name}",  # 일단 output/ 로 떨어짐
            })
            # output/ 에 생성된 파일을 클립 디렉토리로 이동
            src = Path(out)
            src.rename(target)
        clips.append(target)

    return clips


# ─────────────────────────────────────────────
# 시나리오 정의
# ─────────────────────────────────────────────
def build_scenarios(clips: list[Path]):
    a, b, c = [str(p) for p in clips]

    return [
        (
            "시나리오 1: 2개 클립 고속 합치기 (-c copy)",
            "A + B (0~10초, 30~40초) 를 스트림 복사로 빠르게 합침",
            {
                "input_videos": [a, b],
                "precise":      False,
                "output_name":  "concat_01_2clips_고속",
            },
        ),
        (
            "시나리오 2: 3개 클립 고속 합치기 (-c copy)",
            "A + B + C 순서대로 스트림 복사 합침",
            {
                "input_videos": [a, b, c],
                "precise":      False,
                "output_name":  "concat_02_3clips_고속",
            },
        ),
        (
            "시나리오 3: 순서 변경 합치기 (C + A + B)",
            "순서를 바꿔서 합침 — concat이 리스트 순서를 그대로 따르는지 검증",
            {
                "input_videos": [c, a, b],
                "precise":      False,
                "output_name":  "concat_03_순서변경_CAB",
            },
        ),
        (
            "시나리오 4: 재인코딩 합치기 (filter_complex)",
            "concat filter로 정규화·재인코딩 — 해상도·코덱 차이가 있어도 안전",
            {
                "input_videos": [a, b, c],
                "precise":      True,
                "output_name":  "concat_04_3clips_재인코딩",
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
    print("  바이브편집 - 영상 합치기 테스트 (챕터 7)")
    print("★" * 55)

    if not check_prerequisites():
        print("\n[중단] test_assets/sample.mp4 를 확인하세요.")
        sys.exit(1)

    print("\n[클립 준비] sample.mp4 에서 3개 구간 잘라 합치기 대상 생성...")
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
            output_path = concat_videos(config)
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

    concat_files = sorted(OUTPUT_DIR.glob("concat_*.mp4"))
    if concat_files:
        print(f"\n  [output/] 합치기 결과 파일 ({len(concat_files)}개):")
        for f in concat_files:
            size_mb = f.stat().st_size / (1024 * 1024)
            print(f"    - {f.name} ({size_mb:.2f} MB)")
    print()

    return 0 if passed == total else 1


if __name__ == "__main__":
    interactive = "--auto" not in sys.argv
    sys.exit(run_all(interactive=interactive))
