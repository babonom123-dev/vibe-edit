"""
providers/gemini.py - Google Gemini 프로바이더

SDK: google-genai (설치: pip install google-genai)
모델: gemini-2.0-flash, gemini-2.0-flash-lite 등
API 키 발급: https://aistudio.google.com/apikey
"""

from .base import AIProvider, ProviderError, QuotaExceededError


class GeminiProvider(AIProvider):
    name = "gemini"
    default_models = ["gemini-2.0-flash", "gemini-2.0-flash-lite"]

    def __init__(self, config: dict):
        super().__init__(config)
        self._client = None

    def _build_client(self):
        """google-genai 클라이언트 지연 초기화"""
        if self._client is not None:
            return self._client

        try:
            from google import genai
        except ImportError as e:
            raise ProviderError(
                "google-genai 패키지가 설치되지 않았습니다. "
                "설치: pip install google-genai"
            ) from e

        self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _call_model(self, model_name: str, system_prompt: str, user_input: str) -> str:
        try:
            from google.genai import types as genai_types
        except ImportError as e:
            raise ProviderError("google-genai 패키지가 설치되지 않았습니다.") from e

        client = self._build_client()

        try:
            response = client.models.generate_content(
                model=model_name,
                contents=user_input,
                config=genai_types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.0,
                    max_output_tokens=300,
                    response_mime_type="application/json",
                ),
            )
        except Exception as e:
            # 할당량 초과 패턴 감지
            if self._is_quota_error(e):
                raise QuotaExceededError(str(e)) from e
            raise

        text = (response.text or "").strip()
        if not text:
            raise ProviderError("Gemini 응답이 비어있습니다.")
        return text
