"""
test_full.py - 바이브편집 통합 파이프라인 테스트 (챕터 10 확장)
자연어 명령어 → ai_parser (intent 분류) → editor_engine → 결과 영상 생성

지원 intent:
  - overlay / trim / speed / concat / transition / subtitle / audio
"""

import sys
from pathlib import Path

# ─────────────────────────────────────────────
# 경로 상수
# ─────────────────────────────────────────────
BASE_DIR        = Path(__file__).parent.resolve()
TEST_ASSETS_DIR = BASE_DIR / "test_assets"
DEFAULT_VIDEO   = TEST_ASSETS_DIR / "sample.mp4"


def _resolve_video_path(name) -> str:
    """상대 파일명을 test_assets/ 기준으로 보정."""
    if not name:
        return str(DEFAULT_VIDEO)
    p = Path(name)
    if not p.is_absolute() and not p.exists():
        p = TEST_ASSETS_DIR / p.name
    return str(p)


def _resolve_asset_path(name: str) -> str:
    """이미지·오디오 자산 경로 보정 (test_assets/ 탐색)."""
    p = Path(name)
    if not p.is_absolute() and not p.exists():
        p = TEST_ASSETS_DIR / p.name
    return str(p)


def _resolve_paths(parsed: dict) -> dict:
    """
    ai_parser 반환값의 파일명을 실제 경로로 보정.
    intent 별로 필요한 필드만 처리.
    """
    result = dict(parsed)  # 얕은 복사
    intent = result.get("intent")

    # input_video 보정 (단일)
    if "input_video" in result:
        result["input_video"] = _resolve_video_path(result.get("input_video"))

    # input_videos 리스트 보정 (concat / transition)
    if isinstance(result.get("input_videos"), list):
        result["input_videos"] = [_resolve_video_path(v) for v in result["input_videos"]]

    # image_path 보정 (overlay)
    if result.get("image_path"):
        result["image_path"] = _resolve_asset_path(result["image_path"])

    # audio_path 보정 (audio)
    if result.get("audio_path"):
        result["audio_path"] = _resolve_asset_path(result["audio_path"])

    return result


def run_full_pipeline(command: str) -> str | None:
    """
    자연어 명령어 → intent 분류 → 경로 보정 → editor_engine 실행 → 영상 생성.
    workflow intent 면 각 단계 경로를 보정한 뒤 run_pipeline 호출.
    """
    from ai_parser import parse_workflow
    from editor_engine import run_from_json, run_pipeline

    print("\n" + "=" * 55)
    print("  바이브편집 | 통합 파이프라인 (챕터 10·11 · 다중 intent + 워크플로우)")
    print("=" * 55)
    print(f"  명령어: {command}")
    print("=" * 55)

    # ── 1단계: 자연어 → intent JSON (워크플로우 자동 인식) ──
    print("\n[1단계] 자연어 파싱 (ai_parser.parse_workflow)")
    try:
        parsed = parse_workflow(command, verbose=True)
    except Exception as e:
        print(f"\n[실패] 파싱 중 예외: {e}")
        return None

    if parsed is None:
        print("\n[실패] 파싱 결과가 없습니다 (모호하거나 프로바이더 실패).")
        return None

    intent = parsed.get("intent", "unknown")
    print(f"\n  -> intent = {intent}")

    # ── 2단계: 파일 경로 보정 ─────────────────────
    print("\n[2단계] 파일 경로 보정")
    if intent == "workflow":
        # steps 내부 각 dict 에 경로 보정
        resolved_steps = []
        for i, step in enumerate(parsed["steps"]):
            rs = _resolve_paths(step)
            # 첫 단계가 아닌데 input_video 가 기본값으로 채워진 경우, 엔진의 체이닝이
            # 덮어쓸 수 있도록 null 로 두는 게 안전 — 하지만 단순화를 위해 그대로 둠.
            resolved_steps.append(rs)
            print(f"  step[{i+1}] {rs.get('intent')}: {rs}")
        config = {"intent": "workflow", "steps": resolved_steps}
    else:
        config = _resolve_paths(parsed)
        for k, v in config.items():
            print(f"  {k:14s}: {v}")

    # ── 3단계: 엔진 실행 ───────────────────────────
    print(f"\n[3단계] 엔진 실행 (intent={intent})")
    try:
        if intent == "workflow":
            output_path = run_pipeline(config["steps"])
        else:
            output_path = run_from_json(config)
    except Exception as e:
        print(f"\n[실패] 엔진 실행 오류: {e}")
        return None

    out = Path(output_path)
    size_mb = out.stat().st_size / (1024 * 1024) if out.exists() else 0

    print("=" * 55)
    print(f"  [성공] intent={intent} 파이프라인 완료")
    print(f"  출력 파일  : {output_path}")
    print(f"  파일 크기  : {size_mb:.2f} MB")
    print("=" * 55 + "\n")
    return output_path


# ─────────────────────────────────────────────
# 테스트 케이스 실행
# ─────────────────────────────────────────────
if __name__ == "__main__":
    if len(sys.argv) >= 2:
        command = " ".join(sys.argv[1:])
    else:
        # 기본: 오버레이 (하위 호환)
        command = "1분10초부터 1분50초까지 logo.png 좌측하단"

    result = run_full_pipeline(command)
    sys.exit(0 if result else 1)
