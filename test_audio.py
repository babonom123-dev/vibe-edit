"""
test_audio.py - 배경 오디오 테스트 (챕터 5-B)

add_background_audio()를 다양한 시나리오로 검증.
sample.mp4(원본 오디오 있음) + bgm_test.mp3(30초 톤 믹스) 조합으로
볼륨 밸런스·페이드·구간 제한·반복 재생을 확인.

사용법:
  python test_audio.py             # 대화형 (Enter 대기)
  python test_audio.py --auto      # 비대화형 (전부 연속 실행)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_engine import add_background_audio, BASE_DIR, OUTPUT_DIR


# ─────────────────────────────────────────────
# 테스트 자산
# ─────────────────────────────────────────────
TEST_ASSETS  = BASE_DIR / "test_assets"
SAMPLE_VIDEO = TEST_ASSETS / "sample.mp4"
SAMPLE_BGM   = TEST_ASSETS / "bgm_test.mp3"


# ─────────────────────────────────────────────
# 시나리오 정의
# ─────────────────────────────────────────────
def build_scenarios():
    sv = str(SAMPLE_VIDEO)
    sb = str(SAMPLE_BGM)

    return [
        (
            "시나리오 1: 기본 배경음 삽입 (반복 재생)",
            "원본 1.0x + 배경음 0.3x, 영상 끝까지 배경음 반복",
            {
                "input_video": sv,
                "audio_path":  sb,
                "output_name": "bgm_01_기본_반복",
                "bgm_volume":   0.3,
                "video_volume": 1.0,
                "loop":         True,
            },
        ),
        (
            "시나리오 2: 페이드 인/아웃 (구간 제한 20초)",
            "0~20초 구간에만 배경음, 시작 3초 페이드인·끝 3초 페이드아웃",
            {
                "input_video": sv,
                "audio_path":  sb,
                "output_name": "bgm_02_페이드_20초",
                "bgm_volume":   0.5,
                "video_volume": 1.0,
                "start_sec":    0,
                "end_sec":      20,
                "fade_in":      3,
                "fade_out":     3,
                "loop":         False,
            },
        ),
        (
            "시나리오 3: 배경음 강조 (원본 작게, 배경음 크게)",
            "원본 0.2x + 배경음 0.8x — 배경음이 메인, 원본이 ASMR처럼",
            {
                "input_video": sv,
                "audio_path":  sb,
                "output_name": "bgm_03_배경음_강조",
                "bgm_volume":   0.8,
                "video_volume": 0.2,
                "loop":         True,
            },
        ),
        (
            "시나리오 4: 특정 구간(10~30초)에만 배경음",
            "10초~30초 구간에만 배경음, 그 외는 원본 오디오만",
            {
                "input_video": sv,
                "audio_path":  sb,
                "output_name": "bgm_04_구간_10_30초",
                "bgm_volume":   0.6,
                "video_volume": 1.0,
                "start_sec":    10,
                "end_sec":      30,
                "fade_in":      1,
                "fade_out":     1,
                "loop":         False,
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
        print(f"  영상    : OK  {SAMPLE_VIDEO.name} ({size_mb:.1f} MB)")
    else:
        print(f"  영상    : MISS {SAMPLE_VIDEO}")
        ok = False

    if SAMPLE_BGM.exists():
        size_kb = SAMPLE_BGM.stat().st_size / 1024
        print(f"  배경음  : OK  {SAMPLE_BGM.name} ({size_kb:.1f} KB)")
    else:
        print(f"  배경음  : MISS {SAMPLE_BGM}")
        print("           → ffmpeg로 생성하려면:")
        print("           ffmpeg -f lavfi -i \"sine=frequency=440:duration=30\" \\")
        print("                  -f lavfi -i \"sine=frequency=660:duration=30\" \\")
        print("                  -filter_complex \"[0][1]amix=inputs=2,volume=0.5\" \\")
        print("                  test_assets/bgm_test.mp3")
        ok = False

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
        print(f"\n  >> 미리보기에서 결과 확인 (8초 후 다음) <<")
        time.sleep(8)


# ─────────────────────────────────────────────
# 메인 실행
# ─────────────────────────────────────────────
def run_all(interactive: bool = True):
    print("\n" + "★" * 55)
    print("  바이브편집 - 배경 오디오 테스트 (챕터 5-B)")
    print("★" * 55)

    if not check_prerequisites():
        print("\n[중단] test_assets/ 폴더의 sample.mp4와 bgm_test.mp3를 확인하세요.")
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
            output_path = add_background_audio(config)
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

    bgm_files = sorted(OUTPUT_DIR.glob("bgm_*.mp4"))
    if bgm_files:
        print(f"\n  [output/] 배경음 결과 파일 ({len(bgm_files)}개):")
        for f in bgm_files:
            size_mb = f.stat().st_size / (1024 * 1024)
            print(f"    - {f.name} ({size_mb:.2f} MB)")
    print()

    return 0 if passed == total else 1


if __name__ == "__main__":
    interactive = "--auto" not in sys.argv
    sys.exit(run_all(interactive=interactive))
