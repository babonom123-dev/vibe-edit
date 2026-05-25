"""
providers/base.py - AI 프로바이더 공통 인터페이스

모든 AI 프로바이더(Gemini, OpenAI, Grok, Mistral 등)는
이 추상 클래스를 상속받아 동일한 방식으로 호출 가능.

확장 방법:
  1. 이 파일의 AIProvider를 상속
  2. name, default_models 정의
  3. _call_model() 구현
  4. providers/__init__.py의 PROVIDER_CLASSES에 등록
"""

from abc import ABC, abstractmethod
from typing import List, Optional


# ─────────────────────────────────────────────
# 커스텀 예외
# ─────────────────────────────────────────────

class ProviderError(Exception):
    """프로바이더 공통 오류 (일반적인 호출 실패)"""


class QuotaExceededError(ProviderError):
    """API 할당량 초과 — 다음 프로바이더로 넘어가야 하는 신호"""


class NotConfiguredError(ProviderError):
    """API 키가 없거나 설정 미완료 — 조용히 건너뛰어야 함"""


# ─────────────────────────────────────────────
# 추상 클래스
# ─────────────────────────────────────────────

class AIProvider(ABC):
    """
    AI 프로바이더 공통 인터페이스.

    하위 클래스는 다음을 반드시 정의:
      - name: str               (레지스트리 키로 사용, 소문자)
      - default_models: list    (할당량 초과 시 순차 폴백용)
      - _call_model(...)        (실제 API 호출 구현)
    """

    name: str = ""
    default_models: List[str] = []

    def __init__(self, config: dict):
        """
        Args:
            config: 해당 프로바이더의 설정 딕셔너리
                    예: {"api_key": "...", "models": [...], "base_url": "..."}
        """
        self.api_key = (config.get("api_key") or "").strip()
        self.models = config.get("models") or self.default_models
        self.base_url = config.get("base_url")
        self.extra_config = config

    # ── 설정 관련 ───────────────────────────────

    def is_configured(self) -> bool:
        """API 키가 비어있지 않으면 True (기본 구현)"""
        placeholders = {"", "여기에_키_입력", "YOUR_API_KEY_HERE", "PLACEHOLDER"}
        return self.api_key not in placeholders

    # ── 메인 진입점 ─────────────────────────────

    def generate_json(
        self,
        system_prompt: str,
        user_input: str,
        verbose: bool = True,
    ) -> str:
        """
        시스템 프롬프트와 사용자 입력을 받아 JSON 형식 응답 텍스트 반환.
        모델 리스트를 순회하며 할당량 초과 시 다음 모델로 폴백.

        Raises:
            NotConfiguredError : API 키 미설정
            QuotaExceededError : 모든 모델의 할당량 소진
            ProviderError      : 기타 오류
        """
        if not self.is_configured():
            raise NotConfiguredError(f"{self.name}: API 키가 설정되지 않았습니다.")

        last_error: Optional[Exception] = None

        for model_name in self.models:
            try:
                text = self._call_model(model_name, system_prompt, user_input)
                if verbose:
                    print(f"[{self.name}] {model_name} 사용")
                return text
            except QuotaExceededError as e:
                if verbose:
                    print(f"[{self.name}] {model_name} 할당량 초과 → 다음 모델 시도")
                last_error = e
                continue
            except Exception as e:
                if self._is_quota_error(e):
                    if verbose:
                        print(f"[{self.name}] {model_name} 할당량 초과 → 다음 모델 시도")
                    last_error = QuotaExceededError(str(e))
                    continue
                # 그 외 오류는 즉시 상위로 전파 (다음 프로바이더 시도용)
                raise ProviderError(f"{self.name} / {model_name} 오류: {e}") from e

        # 모든 모델이 할당량 초과
        raise QuotaExceededError(
            f"{self.name}: 모든 모델의 할당량 소진 ({', '.join(self.models)})"
        ) from last_error

    # ── 서브클래스가 구현 ───────────────────────

    @abstractmethod
    def _call_model(self, model_name: str, system_prompt: str, user_input: str) -> str:
        """
        단일 모델 호출. JSON 형식 응답 문자열을 반환해야 함.
        할당량 초과 시 QuotaExceededError 또는
        HTTP 429 / "RESOURCE_EXHAUSTED" 문구가 포함된 예외를 발생시켜야 함.
        """

    # ── 공통 유틸 ───────────────────────────────

    @staticmethod
    def _is_quota_error(error: Exception) -> bool:
        """메시지 기반 할당량 초과 감지 (HTTP 429, RESOURCE_EXHAUSTED 등)"""
        msg = str(error).lower()
        keywords = ["429", "resource_exhausted", "quota", "rate limit", "rate_limit",
                    "too many requests", "insufficient_quota"]
        return any(k in msg for k in keywords)
