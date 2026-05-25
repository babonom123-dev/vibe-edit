"""
providers/grok.py - xAI Grok 프로바이더

엔드포인트: https://api.x.ai/v1 (OpenAI 호환 API)
추천 모델: grok-2-latest, grok-beta
API 키 발급: https://console.x.ai/
"""

from ._openai_compat import OpenAICompatibleProvider


class GrokProvider(OpenAICompatibleProvider):
    name = "grok"
    default_models = ["grok-2-latest", "grok-beta"]
    default_base_url = "https://api.x.ai/v1"
