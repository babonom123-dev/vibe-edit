"""
providers/openai.py - OpenAI GPT 프로바이더

엔드포인트: https://api.openai.com/v1
추천 모델: gpt-4o-mini (저렴·빠름), gpt-4o (정확)
API 키 발급: https://platform.openai.com/api-keys
"""

from ._openai_compat import OpenAICompatibleProvider


class OpenAIProvider(OpenAICompatibleProvider):
    name = "openai"
    default_models = ["gpt-4o-mini", "gpt-4o"]
    default_base_url = "https://api.openai.com/v1"
