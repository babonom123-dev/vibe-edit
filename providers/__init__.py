"""
providers/__init__.py - AI 프로바이더 레지스트리 & 체인 빌더

config.json을 받아 우선순위 순으로 AIProvider 인스턴스 리스트를 반환한다.
새 프로바이더 추가 방법:
  1. providers/xxx.py에 AIProvider 서브클래스 구현
  2. 아래 PROVIDER_CLASSES 딕셔너리에 등록
"""

from typing import Dict, List, Type

from .base import (
    AIProvider,
    ProviderError,
    QuotaExceededError,
    NotConfiguredError,
)
from .gemini import GeminiProvider
from .openai import OpenAIProvider
from .grok import GrokProvider
from .mistral import MistralProvider
from .local import LocalRuleProvider


# ─────────────────────────────────────────────
# 프로바이더 레지스트리
# 새 AI 업체를 추가하려면 여기에 한 줄만 더하면 됨
# ─────────────────────────────────────────────
PROVIDER_CLASSES: Dict[str, Type[AIProvider]] = {
    "gemini":  GeminiProvider,
    "openai":  OpenAIProvider,
    "grok":    GrokProvider,
    "mistral": MistralProvider,
    "local":   LocalRuleProvider,
}

DEFAULT_PRIORITY = ["gemini", "openai", "grok", "mistral", "local"]


def build_provider_chain(config: dict, verbose: bool = True) -> List[AIProvider]:
    """
    config dict에서 우선순위(priority)에 따라 AIProvider 인스턴스 체인 생성.
    is_configured()가 False인 프로바이더는 체인에서 제외.

    Args:
        config: config.json 전체 딕셔너리
        verbose: 스킵 사유 출력 여부

    Returns:
        우선순위 순으로 정렬된 설정 완료 프로바이더 리스트
    """
    providers_cfg = config.get("providers", {}) or {}
    priority      = config.get("priority") or DEFAULT_PRIORITY

    chain: List[AIProvider] = []

    for name in priority:
        cls = PROVIDER_CLASSES.get(name)
        if cls is None:
            if verbose:
                print(f"[경고] 알 수 없는 프로바이더: {name} (건너뜀)")
            continue

        provider_config = providers_cfg.get(name, {}) or {}
        try:
            instance = cls(provider_config)
        except Exception as e:
            if verbose:
                print(f"[경고] {name} 초기화 실패 → 건너뜀: {e}")
            continue

        if not instance.is_configured():
            # API 키 미설정인 프로바이더는 조용히 건너뜀
            continue

        chain.append(instance)

    return chain


__all__ = [
    "AIProvider",
    "ProviderError",
    "QuotaExceededError",
    "NotConfiguredError",
    "GeminiProvider",
    "OpenAIProvider",
    "GrokProvider",
    "MistralProvider",
    "LocalRuleProvider",
    "PROVIDER_CLASSES",
    "DEFAULT_PRIORITY",
    "build_provider_chain",
]
