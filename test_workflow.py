"""
test_workflow.py - 워크플로우 체이닝 테스트 (챕터 11)

자연어 복합 명령(여러 편집을 순차) → parse_workflow → run_pipeline
한 번의 명령어로 여러 단계 편집이 순차 적용되는지 검증.

사용법:
  python test_workflow.py             # 대화형 (Enter 대기)
  python test_workflow.py --auto      # 비대화형 (전부 연속 실행)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ai_parser    import parse_workflow
from editor_engine import run_pipeline, BASE_DIR, OUTPUT_DIR

from test_full import _resolve_paths  # 경로 보정 재사용


TEST_ASSETS  = BASE_DIR / "test_assets"
SAMPLE_VIDEO = TEST_ASSETS / "sample.mp4"


# ─────────────────────────────────────────────
# 시나리오 (자연어 명령어 — 로컬 폴백이 처리할 수 있는 조합)
# ─────────────────────────────────────────────
def build_scenarios():
    sv = str(SAMPLE_VIDEO)
    # prefix 로 sample.mp4 를 명시해 input_video 가 없는 경우의 보정 이슈를 회피
    return [
        (
            "시나리오 1: 자르기 + 배속",
            "30초부터 1분까지 자르고 2배속으로",
            2,  # 기대 단계 수
        ),
        (
            "시나리오 2: 배속 + 자르기",
            f"{sv} 슬로모션으로 그리고 10초부터 20초까지 잘라",
            2,
        ),
        (
            "시나리오 3: 3단계 — 자르기 + 배속 + 다시 자르기",
            "0초부터 1분까지 잘라 그리고 2배속으로 다음에 5초부터 15초까지 잘라",
            3,
        ),
        (
            "시나리오 4: 단일 명령어 → steps 1개 워크플로우로 승격",
            "20초부터 40초까지 잘라줘",
            1,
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


def wait_for_user(idx: int, total: int, interactive: bool):
    if idx >= total - 1:
        return
    if interactive:
        print(f"\n  >> 미리보기 새로고침 후 Enter 로 다음 시나리오 <<")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            print("\n  [중단]")
            sys.exit(0)
    else:
        print(f"\n  >> 미리보기 확인 (8초 후 다음) <<")
        time.sleep(8)


# ─────────────────────────────────────────────
# 메인
# ─────────────────────────────────────────────
def run_all(interactive: bool = True):
    print("\n" + "★" * 55)
    print("  바이브편집 - 워크플로우 체이닝 테스트 (챕터 11)")
    print("★" * 55)

    if not check_prerequisites():
        print("\n[중단] test_assets/sample.mp4 확인 필요.")
        sys.exit(1)

    scenarios = build_scenarios()
    total     = len(scenarios)
    results   = []

    for idx, (title, command, expected_steps) in enumerate(scenarios):
        print("\n" + "-" * 55)
        print(f"  [{idx+1}/{total}] {title}")
        print(f"  명령어: {command}")
        print("-" * 55)

        parsed = parse_workflow(command, verbose=True)
        if parsed is None:
            print("  [FAIL] 파싱 결과 없음")
            results.append((title, False, "파싱 실패"))
            wait_for_user(idx, total, interactive)
            continue

        if parsed.get("intent") != "workflow":
            print(f"  [FAIL] intent != workflow (실제: {parsed.get('intent')})")
            results.append((title, False, "워크플로우 아님"))
            wait_for_user(idx, total, interactive)
            continue

        steps = parsed.get("steps", [])
        if len(steps) != expected_steps:
            print(f"  [FAIL] steps 개수 불일치 — 기대 {expected_steps}, 실제 {len(steps)}")
            print(f"         steps: {steps}")
            results.append((title, False, f"steps {len(steps)}개"))
            wait_for_user(idx, total, interactive)
            continue

        # 경로 보정 후 엔진 실행
        resolved = [_resolve_paths(s) for s in steps]

        try:
            output_path = run_pipeline(resolved)
            out    = Path(output_path)
            sz_mb  = out.stat().st_size / (1024 * 1024) if out.exists() else 0
            print(f"  [OK] 최종 산출물: {out.name} ({sz_mb:.2f} MB, {len(steps)}단계)")
            results.append((title, True, f"{out.name} · {len(steps)}단계"))
        except Exception as e:
            print(f"  [FAIL] 엔진 실행 오류: {e}")
            results.append((title, False, str(e)[:120]))

        wait_for_user(idx, total, interactive)

    # ── 요약 ──
    print("\n" + "=" * 55)
    print("  최종 결과 요약")
    print("=" * 55)
    passed = sum(1 for _, ok, _ in results if ok)
    for title, ok, info in results:
        mark = "OK  " if ok else "FAIL"
        print(f"  [{mark}] {title}")
        print(f"         {info}")
    print(f"\n  통과: {passed}/{total}\n")

    return 0 if passed == total else 1


if __name__ == "__main__":
    interactive = "--auto" not in sys.argv
    sys.exit(run_all(interactive=interactive))
