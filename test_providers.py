"""
test_providers.py - 멀티 프로바이더 진단 스크립트

각 AI 프로바이더의 설정 상태를 점검하고,
설정된 프로바이더마다 동일한 명령어로 실제 호출해 응답을 비교.

사용법:
  python test_providers.py                 # 전체 진단 (기본 명령어)
  python test_providers.py "커스텀 명령어"  # 특정 명령어로 각 프로바이더 비교
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from ai_parser import SYSTEM_PROMPT, _migrate_legacy_config, _load_config
from providers import (
    PROVIDER_CLASSES,
    DEFAULT_PRIORITY,
    NotConfiguredError,
    QuotaExceededError,
    ProviderError,
)


DEFAULT_COMMAND = "1분10초부터 1분50초까지 logo.png 좌측하단"


def _mask(key: str) -> str:
    """API 키 앞뒤만 남기고 마스킹"""
    if not key:
        return "(비어있음)"
    if len(key) <= 12:
        return "*" * len(key)
    return f"{key[:8]}...{key[-4:]}"


def show_status():
    """각 프로바이더 설정 상태 요약 출력"""
    print("\n" + "=" * 60)
    print("  프로바이더 설정 상태")
    print("=" * 60)

    try:
        config = _migrate_legacy_config(_load_config())
    except FileNotFoundError as e:
        print(f"\n[오류] {e}")
        return None

    providers_cfg = config.get("providers", {}) or {}
    priority      = config.get("priority") or DEFAULT_PRIORITY

    print(f"\n우선순위: {' → '.join(priority)}\n")

    for name in priority:
        cls = PROVIDER_CLASSES.get(name)
        if cls is None:
            print(f"  ✗ {name:<8} (등록되지 않은 프로바이더)")
            continue

        pcfg = providers_cfg.get(name, {}) or {}
        try:
            instance = cls(pcfg)
        except Exception as e:
            print(f"  ✗ {name:<8} 초기화 실패: {e}")
            continue

        if instance.is_configured():
            models  = ", ".join(instance.models)
            key_str = _mask(instance.api_key) if instance.api_key else "(불필요)"
            print(f"  ✓ {name:<8} 설정됨   | 키: {key_str}")
            print(f"    {'':<10} 모델: {models}")
        else:
            print(f"  ⊘ {name:<8} 미설정   (api_key 비어있음)")

    return config


def test_each_provider(command: str, config: dict):
    """설정된 프로바이더마다 동일 명령어 호출 → 응답 비교"""
    print("\n" + "=" * 60)
    print(f"  개별 프로바이더 호출 테스트")
    print(f"  명령어: \"{command}\"")
    print("=" * 60)

    providers_cfg = config.get("providers", {}) or {}
    priority      = config.get("priority") or DEFAULT_PRIORITY

    results = {}
    for name in priority:
        cls = PROVIDER_CLASSES.get(name)
        if cls is None:
            continue

        pcfg     = providers_cfg.get(name, {}) or {}
        instance = cls(pcfg)

        if not instance.is_configured():
            continue

        print(f"\n[{name}] 호출 중...")
        try:
            raw = instance.generate_json(SYSTEM_PROMPT, command, verbose=True)
            print(f"  응답 원문: {raw[:300]}")
            # JSON 파싱 시도
            try:
                parsed = json.loads(raw)
                print(f"  파싱 결과: {json.dumps(parsed, ensure_ascii=False)}")
                results[name] = parsed
            except json.JSONDecodeError:
                print(f"  [경고] 응답이 순수 JSON이 아닙니다.")
                results[name] = {"_raw": raw}
        except QuotaExceededError as e:
            print(f"  [할당량 초과] {e}")
            results[name] = {"_error": "quota", "_msg": str(e)}
        except NotConfiguredError as e:
            print(f"  [미설정] {e}")
            results[name] = {"_error": "not_configured"}
        except ProviderError as e:
            print(f"  [실패] {e}")
            results[name] = {"_error": str(e)}

    # 요약 비교
    print("\n" + "=" * 60)
    print("  요약")
    print("=" * 60)
    if not results:
        print("  설정된 프로바이더가 없습니다. (로컬 파서 제외)")
    else:
        for name, res in results.items():
            mark = "✓" if "_error" not in res else "✗"
            print(f"  {mark} {name:<8} → {json.dumps(res, ensure_ascii=False)[:100]}")


if __name__ == "__main__":
    command = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else DEFAULT_COMMAND

    config = show_status()
    if config is not None:
        test_each_provider(command, config)
