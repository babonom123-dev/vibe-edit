"""
HARNESS.py - 테스트 자동화 도구 (멀티에이전트 개발 지원)

프로젝트 내 test_*.py 파일들을 전부 순차 실행하고,
에러 발생 시 어떤 파일 / 몇 번째 줄 / 어떤 에러 인지 요약 리포트를 출력.

사용법:
    python HARNESS.py               # 전체 테스트 실행
    python HARNESS.py test_parser   # 특정 테스트만 실행 (부분 일치)
"""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).parent

# ─────────────────────────────────────────────
# 각 테스트별 실행 인수/타임아웃 설정
# 새 테스트 추가 시 여기만 등록하면 자동 포함됨
# ─────────────────────────────────────────────
TEST_CONFIGS = {
    "test.py":            {"args": [],         "timeout": 180},
    "test_parser.py":     {"args": [],         "timeout": 180},
    "test_providers.py":  {"args": [],         "timeout": 180},
    "test_full.py":       {"args": [],         "timeout": 300},
    "test_multi.py":      {"args": ["--auto"], "timeout": 600},
    "test_subtitle.py":   {"args": ["--auto"], "timeout": 600},
    "test_audio.py":      {"args": ["--auto"], "timeout": 600},
    "test_trim.py":       {"args": ["--auto"], "timeout": 600},
    "test_concat.py":     {"args": ["--auto"], "timeout": 900},
    "test_speed.py":      {"args": ["--auto"], "timeout": 900},
    "test_transition.py": {"args": ["--auto"], "timeout": 1200},
    "test_workflow.py":   {"args": ["--auto"], "timeout": 1200},
}

# ─────────────────────────────────────────────
# 트레이스백 파싱 (마지막 프레임 + 에러 타입/메시지)
# ─────────────────────────────────────────────
_FRAME_RE = re.compile(r'File "([^"]+)", line (\d+), in (\S+)')
# 에러 줄: "ExceptionType: message" 형태 (마지막 비어있지 않은 줄)
_ERROR_LINE_RE = re.compile(r'^([A-Za-z_][\w\.]*(?:Error|Exception|Warning|Exit|Interrupt|Timeout)):\s*(.*)$')


def parse_error(stderr: str, stdout: str) -> dict | None:
    """stderr/stdout에서 마지막 트레이스백과 에러 메시지 추출."""
    text = (stderr or "") + "\n" + (stdout or "")
    if not text.strip():
        return None

    frames = _FRAME_RE.findall(text)

    # 에러 타입/메시지 추출 (뒤에서부터)
    err_type, err_msg = None, None
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line:
            continue
        m = _ERROR_LINE_RE.match(line)
        if m:
            err_type, err_msg = m.group(1), m.group(2)
            break

    if not frames and not err_type:
        return None

    last_frame = frames[-1] if frames else None
    # 프로젝트 내부 파일만 필터링 (site-packages 제외)
    project_frames = [f for f in frames if str(BASE_DIR).lower() in f[0].lower()]
    project_last = project_frames[-1] if project_frames else last_frame

    return {
        "file":     project_last[0] if project_last else "?",
        "line":     project_last[1] if project_last else "?",
        "func":     project_last[2] if project_last else "?",
        "type":     err_type or "UnknownError",
        "message":  (err_msg or "").strip()[:200],
    }


# ─────────────────────────────────────────────
# 개별 테스트 실행
# ─────────────────────────────────────────────
def run_test(filename: str, config: dict) -> dict:
    test_path = BASE_DIR / filename
    if not test_path.exists():
        return {"status": "MISSING", "elapsed": 0.0, "error": None}

    cmd = [sys.executable, str(test_path), *config["args"]]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"

    start = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=config["timeout"],
            env=env,
        )
        elapsed = time.time() - start

        if proc.returncode == 0:
            return {"status": "PASS", "elapsed": elapsed, "error": None,
                    "stdout": proc.stdout, "stderr": proc.stderr}

        err = parse_error(proc.stderr, proc.stdout)
        return {
            "status":  "FAIL",
            "elapsed": elapsed,
            "error":   err,
            "returncode": proc.returncode,
            "stdout":  proc.stdout,
            "stderr":  proc.stderr,
        }
    except subprocess.TimeoutExpired:
        elapsed = time.time() - start
        return {"status": "TIMEOUT", "elapsed": elapsed,
                "error": {"file": filename, "line": "?", "func": "?",
                          "type": "TimeoutExpired",
                          "message": f"{config['timeout']}초 내에 종료되지 않음"}}
    except Exception as e:
        elapsed = time.time() - start
        return {"status": "ERROR", "elapsed": elapsed,
                "error": {"file": filename, "line": "?", "func": "?",
                          "type": type(e).__name__, "message": str(e)[:200]}}


# ─────────────────────────────────────────────
# 결과 출력
# ─────────────────────────────────────────────
def status_mark(status: str) -> str:
    return {
        "PASS":    "[PASS]   ",
        "FAIL":    "[FAIL]   ",
        "TIMEOUT": "[TIMEOUT]",
        "ERROR":   "[ERROR]  ",
        "MISSING": "[MISS]   ",
    }.get(status, f"[{status}]")


def print_result(filename: str, result: dict):
    mark    = status_mark(result["status"])
    elapsed = result["elapsed"]
    print(f"  {mark}  {filename:22s}  ({elapsed:6.2f}s)")

    if result["status"] in ("FAIL", "TIMEOUT", "ERROR") and result.get("error"):
        err = result["error"]
        file_short = Path(err["file"]).name if err["file"] != "?" else "?"
        print(f"           └─ {err['type']}: {err['message']}")
        print(f"              @ {file_short}:{err['line']}  in {err['func']}()")


def run_all(filter_name: str | None = None):
    print("\n" + "=" * 60)
    print("  바이브편집 테스트 하네스 (HARNESS.py)")
    print("=" * 60)

    targets = {k: v for k, v in TEST_CONFIGS.items()
               if filter_name is None or filter_name in k}

    if not targets:
        print(f"  [중단] '{filter_name}' 일치 테스트 없음.")
        return 1

    print(f"  대상 테스트: {len(targets)}개")
    for name in targets:
        print(f"    - {name}")
    print()

    results = {}
    total_start = time.time()

    for filename, config in targets.items():
        print(f"  실행 중: {filename} ...")
        results[filename] = run_test(filename, config)
        print_result(filename, results[filename])
        print()

    total_elapsed = time.time() - total_start

    # ── 요약 ──
    print("=" * 60)
    print("  최종 요약")
    print("=" * 60)
    counts = {"PASS": 0, "FAIL": 0, "TIMEOUT": 0, "ERROR": 0, "MISSING": 0}
    for r in results.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1

    for name, r in results.items():
        print(f"  {status_mark(r['status'])}  {name}")

    print()
    print(f"  통과: {counts['PASS']} / 실패: {counts['FAIL']} / "
          f"타임아웃: {counts['TIMEOUT']} / 에러: {counts['ERROR']} / "
          f"누락: {counts['MISSING']}")
    print(f"  총 소요 시간: {total_elapsed:.2f}s")
    print()

    return 0 if counts["FAIL"] == 0 and counts["TIMEOUT"] == 0 and counts["ERROR"] == 0 else 1


if __name__ == "__main__":
    flt = sys.argv[1] if len(sys.argv) > 1 else None
    sys.exit(run_all(flt))
