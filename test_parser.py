"""
test_parser.py - ai_parser 통합 테스트 (챕터 3: 멀티 프로바이더)

활성화된 첫 번째 AI 프로바이더(또는 모두 실패 시 로컬 규칙 파서)를 사용해
자연어 → JSON 파싱이 정확히 되는지 검증.

테스트 전 준비:
  config.json의 providers 중 최소 하나의 api_key가 채워져 있으면 됨.
  아무 키도 없어도 로컬 규칙 파서가 기본 케이스는 통과시킴.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ai_parser import (
    parse_command,
    parse_command_with_video,
    list_active_providers,
    CONFIG_PATH,
)


# ─────────────────────────────────────────────
# 테스트 케이스
# (설명, 명령어, 예상 결과 또는 None)
# ─────────────────────────────────────────────
PARSE_CASES = [
    (
        "기본 예시 (분+초, 좌측하단)",
        "1분10초부터 1분50초까지 logo.png 좌측하단",
        {
            "input_video": None,
            "start_sec": 70.0,
            "end_sec": 110.0,
            "image_path": "logo.png",
            "position": "bottom_left",
            "scale": 80.0,
        },
    ),
    (
        "콜론 시간 표기 + 우측상단",
        "1:30부터 2:00까지 watermark.png 우측상단 크기 50%",
        {
            "input_video": None,
            "start_sec": 90.0,
            "end_sec": 120.0,
            "image_path": "watermark.png",
            "position": "top_right",
            "scale": 50.0,
        },
    ),
    (
        "영상 파일 명시 + 중앙 위치",
        "video.mp4에서 1분30초부터 2분까지 logo.png 중앙 크기 50%",
        {
            "input_video": "video.mp4",
            "start_sec": 90.0,
            "end_sec": 120.0,
            "image_path": "logo.png",
            "position": "center",
            "scale": 50.0,
        },
    ),
    (
        "초 단위 표기",
        "90초부터 120초까지 icon.png 우측하단",
        {
            "input_video": None,
            "start_sec": 90.0,
            "end_sec": 120.0,
            "image_path": "icon.png",
            "position": "bottom_right",
            "scale": 80.0,
        },
    ),
    (
        "처음부터 시작",
        "처음부터 30초까지 logo.png 좌측상단",
        {
            "input_video": None,
            "start_sec": 0.0,
            "end_sec": 30.0,
            "image_path": "logo.png",
            "position": "top_left",
            "scale": 80.0,
        },
    ),
    # ── 챕터 10 확장: 다중 intent ──
    (
        "자르기 intent (이미지 없음 + 자르기 키워드)",
        "30초부터 1분까지 잘라줘",
        {
            "intent":      "trim",
            "input_video": None,
            "start_sec":   30.0,
            "end_sec":     60.0,
            "precise":     True,
        },
    ),
    (
        "자르기 intent — 영상 파일 명시",
        "video.mp4 2분부터 3분까지 잘라",
        {
            "intent":      "trim",
            "input_video": "video.mp4",
            "start_sec":   120.0,
            "end_sec":     180.0,
        },
    ),
    (
        "속도 intent — 2배속",
        "2배속으로",
        {
            "intent":     "speed",
            "speed":      2.0,
            "keep_audio": True,
        },
    ),
    (
        "속도 intent — 슬로모션",
        "video.mp4 슬로모션으로",
        {
            "intent":      "speed",
            "input_video": "video.mp4",
            "speed":       0.5,
        },
    ),
    (
        "속도 intent — 0.25배",
        "0.25배속",
        {
            "intent": "speed",
            "speed":  0.25,
        },
    ),
    (
        "합치기 intent — 2개 영상",
        "a.mp4랑 b.mp4 이어붙여줘",
        {
            "intent":       "concat",
            "input_videos": ["a.mp4", "b.mp4"],
        },
    ),
    (
        "합치기 intent — 3개 영상",
        "intro.mp4 main.mp4 outro.mp4 합쳐",
        {
            "intent":       "concat",
            "input_videos": ["intro.mp4", "main.mp4", "outro.mp4"],
        },
    ),
    # 모호한 케이스
    ("시간 없음 → 모호",    "logo.png 붙여줘",          None),
    ("이미지 없음 → 모호",  "3분부터 4분까지 가운데",   None),
    ("빈 명령어 → 모호",    "",                         None),
]


def check_prerequisites() -> bool:
    """테스트 사전 조건 확인 — 최소 하나의 프로바이더가 있어야 함"""
    print("\n[사전 확인]")

    if not CONFIG_PATH.exists():
        print(f"  config.json : ✗ 파일 없음 → {CONFIG_PATH}")
        return False

    active = list_active_providers(verbose=False)
    if not active:
        print("  활성 프로바이더 : ✗ 없음")
        print("  → config.json의 providers.{gemini|openai|grok|mistral}.api_key 중")
        print("    최소 하나를 실제 키로 채워주세요. (로컬 파서는 기본 케이스만 처리 가능)")
        return False

    print(f"  활성 프로바이더 : ✓ {' → '.join(active)}")
    return True


def _check_result(desc: str, result, expected) -> bool:
    """파싱 결과 비교"""
    if expected is None:
        if result is None:
            print(f"  [성공] {desc} → None (모호) ✓")
            return True
        print(f"  [실패] {desc} → None 예상, 실제: {result}")
        return False

    if result is None:
        print(f"  [실패] {desc} → 결과 없음, 예상: {expected}")
        return False

    mismatches = []
    for key, exp_val in expected.items():
        got_val = result.get(key)
        if isinstance(exp_val, float) and isinstance(got_val, (int, float)):
            if abs(float(got_val) - exp_val) > 0.01:
                mismatches.append(f"{key}: 예상={exp_val}, 실제={got_val}")
        else:
            if got_val != exp_val:
                mismatches.append(f"{key}: 예상={exp_val!r}, 실제={got_val!r}")

    if mismatches:
        print(f"  [실패] {desc}")
        for m in mismatches:
            print(f"         {m}")
        return False

    print(f"  [성공] {desc} ✓")
    return True


def test_parse_cases() -> int:
    """PARSE_CASES 전체 실행"""
    print("\n" + "=" * 55)
    print("  [테스트 1] 자연어 → JSON 파싱 검증")
    print("=" * 55)

    passed = 0
    for desc, command, expected in PARSE_CASES:
        print(f"\n  명령어: \"{command}\"")
        result = parse_command(command, verbose=True)
        if _check_result(desc, result, expected):
            passed += 1
    return passed


def test_with_video() -> bool:
    """parse_command_with_video 검증"""
    print("\n" + "=" * 55)
    print("  [테스트 2] parse_command_with_video 검증")
    print("=" * 55)

    command    = "30초부터 1분까지 logo.png 좌측하단"
    video_path = "test_assets/sample.mp4"

    print(f"\n  명령어  : \"{command}\"")
    print(f"  영상 경로: {video_path}")

    result = parse_command_with_video(command, video_path, verbose=True)

    if result is None:
        print("  [실패] 결과가 None")
        return False

    if result.get("input_video") != video_path:
        print(f"  [실패] input_video 불일치 → 예상: {video_path}, 실제: {result.get('input_video')}")
        return False

    print(f"  [성공] input_video 정상 주입 → {result['input_video']} ✓")
    return True


def run_all_tests():
    print("\n" + "★" * 55)
    print("  바이브편집 - ai_parser 전체 테스트 (멀티 프로바이더)")
    print("★" * 55)

    if not check_prerequisites():
        print("\n[중단] 프로바이더 설정 후 재실행하세요.")
        sys.exit(1)

    total        = len(PARSE_CASES)
    passed_cases = test_parse_cases()
    with_video   = test_with_video()

    print("\n" + "=" * 55)
    print("  최종 결과 요약")
    print("=" * 55)
    mark1 = "✓" if passed_cases == total else "✗"
    mark2 = "✓" if with_video else "✗"
    print(f"  {mark1} 파싱 검증       : {passed_cases}/{total} 통과")
    print(f"  {mark2} with_video 검증 : {'통과' if with_video else '실패'}")

    done = (1 if passed_cases == total else 0) + (1 if with_video else 0)
    print(f"\n  전체: {done}/2\n")


if __name__ == "__main__":
    run_all_tests()
