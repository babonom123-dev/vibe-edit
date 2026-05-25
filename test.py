"""
test.py - 바이브편집 editor_engine 테스트 스크립트

테스트 전 준비:
  1. ffmpeg/ 폴더에 FFmpeg 바이너리 배치 (ffmpeg.exe)
  2. test_assets/ 폴더에 sample.mp4, logo.png 배치
"""

import json
import sys
from pathlib import Path

# editor_engine 임포트
sys.path.insert(0, str(Path(__file__).parent))
from editor_engine import run_from_json, BASE_DIR, OUTPUT_DIR, FFMPEG_DIR

# ─────────────────────────────────────────────
# 테스트용 파일 경로
# ─────────────────────────────────────────────
SAMPLE_VIDEO = BASE_DIR / "test_assets" / "sample.mp4"
SAMPLE_IMAGE = BASE_DIR / "test_assets" / "logo.png"


def check_prerequisites() -> bool:
    """테스트 사전 조건 확인"""
    print("\n[사전 확인]")
    ok = True

    # FFmpeg 확인
    ffmpeg_bin = FFMPEG_DIR / "ffmpeg.exe"
    if ffmpeg_bin.exists():
        print(f"  FFmpeg  : ✓ {ffmpeg_bin}")
    else:
        print(f"  FFmpeg  : ✗ 없음 → {ffmpeg_bin}")
        print("           다운로드: https://www.gyan.dev/ffmpeg/builds/")
        ok = False

    # 테스트 영상 확인
    if SAMPLE_VIDEO.exists():
        size_mb = SAMPLE_VIDEO.stat().st_size / (1024 * 1024)
        print(f"  영상    : ✓ {SAMPLE_VIDEO.name} ({size_mb:.1f} MB)")
    else:
        print(f"  영상    : ✗ 없음 → {SAMPLE_VIDEO}")
        ok = False

    # 테스트 이미지 확인
    if SAMPLE_IMAGE.exists():
        print(f"  이미지  : ✓ {SAMPLE_IMAGE.name}")
    else:
        print(f"  이미지  : ✗ 없음 → {SAMPLE_IMAGE}")
        ok = False

    return ok


# ─────────────────────────────────────────────
# 테스트 1: 기본 오버레이 (bottom_left, scale=80)
# ─────────────────────────────────────────────
def test_basic_overlay():
    print("\n" + "="*50)
    print("[테스트 1] 기본 오버레이 - bottom_left, scale=80")
    print("="*50)

    config = {
        "input_video": str(SAMPLE_VIDEO),
        "start_sec":   0,
        "end_sec":     5,
        "image_path":  str(SAMPLE_IMAGE),
        "position":    "bottom_left",
        "scale":       80,
    }

    try:
        output = run_from_json(config)
        print(f"  결과: 성공 → {Path(output).name}")
        return True
    except Exception as e:
        print(f"  결과: 실패 → {e}")
        return False


# ─────────────────────────────────────────────
# 테스트 2: 모든 위치 옵션 순차 테스트
# ─────────────────────────────────────────────
def test_all_positions():
    print("\n" + "="*50)
    print("[테스트 2] 모든 위치 옵션 테스트")
    print("="*50)

    positions = ["bottom_left", "bottom_right", "top_left", "top_right", "center"]
    results = {}

    for pos in positions:
        config = {
            "input_video": str(SAMPLE_VIDEO),
            "start_sec":   0,
            "end_sec":     3,
            "image_path":  str(SAMPLE_IMAGE),
            "position":    pos,
            "scale":       50,
        }
        try:
            output = run_from_json(config)
            print(f"  [{pos:14s}] 성공 → {Path(output).name}")
            results[pos] = "성공"
        except Exception as e:
            print(f"  [{pos:14s}] 실패 → {e}")
            results[pos] = f"실패: {e}"

    return results


# ─────────────────────────────────────────────
# 테스트 3: JSON 문자열 입력 방식
# ─────────────────────────────────────────────
def test_json_string_input():
    print("\n" + "="*50)
    print("[테스트 3] JSON 문자열 입력 방식")
    print("="*50)

    json_str = json.dumps({
        "input_video": str(SAMPLE_VIDEO),
        "start_sec":   2,
        "end_sec":     5,
        "image_path":  str(SAMPLE_IMAGE),
        "position":    "center",
        "scale":       100,
    })

    try:
        output = run_from_json(json_str)
        print(f"  결과: 성공 → {Path(output).name}")
        return True
    except Exception as e:
        print(f"  결과: 실패 → {e}")
        return False


# ─────────────────────────────────────────────
# 테스트 4: 입력값 오류 처리 검증
# ─────────────────────────────────────────────
def test_error_handling():
    print("\n" + "="*50)
    print("[테스트 4] 오류 처리 검증")
    print("="*50)

    cases = [
        # (설명, config, 예상 예외 타입)
        (
            "존재하지 않는 영상 파일",
            {
                "input_video": "없는파일.mp4",
                "start_sec": 0, "end_sec": 5,
                "image_path": str(SAMPLE_IMAGE),
                "position": "center", "scale": 100,
            },
            FileNotFoundError,
        ),
        (
            "잘못된 position 값",
            {
                "input_video": str(SAMPLE_VIDEO),
                "start_sec": 0, "end_sec": 5,
                "image_path": str(SAMPLE_IMAGE),
                "position": "invalid_pos", "scale": 100,
            },
            ValueError,
        ),
        (
            "start_sec >= end_sec",
            {
                "input_video": str(SAMPLE_VIDEO),
                "start_sec": 10, "end_sec": 5,
                "image_path": str(SAMPLE_IMAGE),
                "position": "center", "scale": 100,
            },
            ValueError,
        ),
        (
            "지원하지 않는 파일 포맷 (.avi)",
            {
                "input_video": "test.avi",
                "start_sec": 0, "end_sec": 5,
                "image_path": str(SAMPLE_IMAGE),
                "position": "center", "scale": 100,
            },
            ValueError,
        ),
    ]

    all_passed = True
    for desc, config, expected_exc in cases:
        try:
            run_from_json(config)
            print(f"  [{desc}] 실패 → 예외가 발생하지 않음 (예상: {expected_exc.__name__})")
            all_passed = False
        except expected_exc as e:
            print(f"  [{desc}] 성공 → {expected_exc.__name__} 정상 발생")
        except Exception as e:
            print(f"  [{desc}] 경고 → 예상 외 예외 {type(e).__name__}: {e}")

    return all_passed


# ─────────────────────────────────────────────
# 전체 테스트 실행
# ─────────────────────────────────────────────
def run_all_tests():
    print("\n" + "★"*50)
    print("  바이브편집 - editor_engine 전체 테스트")
    print("★"*50)

    # 사전 조건 확인
    if not check_prerequisites():
        print("\n[중단] 사전 조건 미충족 - 위의 파일들을 준비 후 재실행하세요.")
        sys.exit(1)

    # 테스트 실행
    results = {
        "기본 오버레이":        test_basic_overlay(),
        "모든 위치 옵션":       bool(test_all_positions()),
        "JSON 문자열 입력":     test_json_string_input(),
        "오류 처리 검증":       test_error_handling(),
    }

    # 최종 결과 요약
    print("\n" + "="*50)
    print("  최종 테스트 결과 요약")
    print("="*50)
    total  = len(results)
    passed = sum(1 for v in results.values() if v)
    for name, ok in results.items():
        mark = "✓" if ok else "✗"
        print(f"  {mark} {name}")
    print(f"\n  통과: {passed}/{total}")

    # output/ 폴더에 생성된 파일 목록
    output_files = list(OUTPUT_DIR.glob("*.mp4"))
    if output_files:
        print(f"\n  생성된 출력 파일 ({len(output_files)}개):")
        for f in sorted(output_files):
            size_mb = f.stat().st_size / (1024 * 1024)
            print(f"    - {f.name} ({size_mb:.1f} MB)")

    print()


if __name__ == "__main__":
    run_all_tests()
