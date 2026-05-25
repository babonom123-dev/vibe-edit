"""
providers/mistral.py - Mistral AI 프로바이더

엔드포인트: https://api.mistral.ai/v1 (OpenAI 호환 chat completions)
추천 모델: mistral-small-latest, mistral-large-latest
API 키 발급: https://console.mistral.ai/
"""

from ._openai_compat import OpenAICompatibleProvider


class MistralProvider(OpenAICompatibleProvider):
    name = "mistral"
    default_models = ["mistral-small-latest", "mistral-large-latest"]
    default_base_url = "https://api.mistral.ai/v1"
