"""
providers/_openai_compat.py - OpenAI 호환 API 공통 로직

OpenAI, xAI(Grok), Mistral, Together, Groq 등
OpenAI의 /v1/chat/completions 스펙을 따르는 모든 프로바이더를 위한
공통 베이스 클래스.

requests 라이브러리 기반이라 추가 SDK 설치 불필요.
"""

import json
from typing import Optional

from .base import AIProvider, ProviderError, QuotaExceededError


class OpenAICompatibleProvider(AIProvider):
    """
    OpenAI 호환 chat completions API를 사용하는 프로바이더 베이스.

    서브클래스에서 정의:
      - name
      - default_models
      - default_base_url : 설정에서 base_url이 없을 때 사용할 기본 엔드포인트
    """

    default_base_url: str = ""

    def __init__(self, config: dict):
        super().__init__(config)
        if not self.base_url:
            self.base_url = self.default_base_url
        # 마지막 슬래시 제거로 경로 합성 안정화
        self.base_url = self.base_url.rstrip("/")

    def _call_model(self, model_name: str, system_prompt: str, user_input: str) -> str:
        try:
            import requests
        except ImportError as e:
            raise ProviderError(
                "requests 패키지가 설치되지 않았습니다. 설치: pip install requests"
            ) from e

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_input},
            ],
            "temperature": 0.0,
            "max_tokens": 400,
            "response_format": {"type": "json_object"},
        }

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=30)
        except requests.exceptions.RequestException as e:
            raise ProviderError(f"네트워크 오류: {e}") from e

        # HTTP 429 또는 응답 본문에 할당량 관련 문구가 있으면 QuotaExceeded
        if resp.status_code == 429:
            raise QuotaExceededError(f"HTTP 429: {resp.text[:200]}")

        if resp.status_code >= 400:
            body = resp.text[:500]
            if self._is_quota_error(Exception(body)):
                raise QuotaExceededError(f"HTTP {resp.status_code}: {body}")
            raise ProviderError(f"HTTP {resp.status_code}: {body}")

        try:
            data = resp.json()
        except json.JSONDecodeError as e:
            raise ProviderError(f"응답 JSON 파싱 실패: {e}") from e

        # OpenAI 호환 응답 형식: {"choices": [{"message": {"content": "..."}}]}
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderError(f"예상치 못한 응답 구조: {data}") from e

        content = (content or "").strip()
        if not content:
            raise ProviderError(f"{self.name} 응답이 비어있습니다.")
        return content
