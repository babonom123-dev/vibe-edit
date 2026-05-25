"""
providers/local.py - 로컬 정규표현식 기반 파서 (오프라인 폴백)

모든 AI API가 실패했을 때(할당량 초과, 네트워크 단절 등)
자주 쓰는 자연어 패턴만이라도 파싱해서 파이프라인이 동작하도록 한다.

지원 패턴 (intent 자동 판단):
  - 오버레이 : "N분M초부터 N분M초까지 파일.확장자 위치 [크기 N%]"
  - 자르기   : "N초부터 M초까지 잘라줘"      (이미지 파일 없음)
  - 배속     : "2배속", "3배 빠르게"
  - 슬로모션 : "0.5배", "절반속도", "슬로모션"
  - 합치기   : "A.mp4 B.mp4 이어붙여줘"      (.mp4 파일 2개 이상)
  - 시간 표기: "N분M초" / "N:M" / "처음" / "시작"

AI 프로바이더와 동일한 인터페이스를 제공하여
프로바이더 체인의 마지막 후보로 사용 가능.
"""

import json
import re
from typing import Optional

from .base import AIProvider, ProviderError


# ─────────────────────────────────────────────
# 위치 키워드 매핑
# ─────────────────────────────────────────────
POSITION_MAP = {
    "bottom_left":  ["좌측하단", "왼쪽아래", "왼쪽 하단", "왼쪽 아래", "좌하단", "left bottom", "bottom left", "bottom_left"],
    "bottom_right": ["우측하단", "오른쪽아래", "오른쪽 하단", "오른쪽 아래", "우하단", "right bottom", "bottom right", "bottom_right"],
    "top_left":     ["좌측상단", "왼쪽위", "왼쪽 상단", "왼쪽 위", "좌상단", "left top", "top left", "top_left"],
    "top_right":    ["우측상단", "오른쪽위", "오른쪽 상단", "오른쪽 위", "우상단", "right top", "top right", "top_right"],
    "center":       ["가운데", "중앙", "센터", "center", "middle"],
}

# 시간 패턴: 단위(시간/분/초)별로 독립 매칭하여 합산하는 방식이 가장 안정적
_COLON_TIME_RE = re.compile(r"(\d+):(\d{1,2})(?::(\d{1,2}))?")
_HOUR_RE       = re.compile(r"(\d+)\s*시간")
_MINUTE_RE     = re.compile(r"(\d+)\s*분")
_SECOND_RE     = re.compile(r"(\d+(?:\.\d+)?)\s*초")
_BARE_NUM_RE   = re.compile(r"(\d+(?:\.\d+)?)")


def _parse_time_phrase(phrase: str) -> Optional[float]:
    """
    시간 표현 한 덩어리를 초 단위 float로 변환.
    지원: "3분10초", "1:30", "1:02:30", "90초", "2분", "1시간30분", "처음", "시작"

    ※ 이전 구현은 모든 그룹이 optional인 단일 정규식이라
       "1분30초" 같은 입력에서 빈 매치 후 폴스루로 인해 "30"만 잡히는
       버그가 있었음. 단위별 독립 매칭으로 변경하여 해결.
    """
    p = phrase.strip()

    # 특수 키워드
    if any(k in p for k in ["처음", "시작"]):
        return 0.0

    # 콜론 표기 우선 처리 (1:30, 1:02:30)
    m = _COLON_TIME_RE.search(p)
    if m:
        a, b, c = m.group(1), m.group(2), m.group(3)
        if c is not None:  # H:M:S
            return int(a) * 3600 + int(b) * 60 + int(c)
        return int(a) * 60 + int(b)  # M:S

    # 단위별 독립 매칭 후 합산
    h_match = _HOUR_RE.search(p)
    m_match = _MINUTE_RE.search(p)
    s_match = _SECOND_RE.search(p)

    if h_match or m_match or s_match:
        total = 0.0
        if h_match: total += int(h_match.group(1)) * 3600
        if m_match: total += int(m_match.group(1)) * 60
        if s_match: total += float(s_match.group(1))
        return total

    # 단위 없는 순수 숫자는 초로 간주
    m = _BARE_NUM_RE.search(p)
    if m:
        return float(m.group(1))

    return None


def _extract_position(text: str) -> str:
    """자연어에서 위치 키워드 추출, 없으면 기본 bottom_left"""
    lowered = text.lower()
    for position, keywords in POSITION_MAP.items():
        for kw in keywords:
            if kw in text or kw.lower() in lowered:
                return position
    return "bottom_left"


def _extract_scale(text: str) -> float:
    """크기/퍼센트 추출, 없으면 80"""
    # "50%" 패턴
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    if m:
        return float(m.group(1))
    # "크기 50", "scale 50"
    m = re.search(r"(?:크기|scale)\s*(\d+(?:\.\d+)?)", text, re.IGNORECASE)
    if m:
        return float(m.group(1))
    # 키워드
    if any(k in text.lower() for k in ["크게", "large"]):
        return 150.0
    if any(k in text.lower() for k in ["작게", "small"]):
        return 50.0
    if "절반" in text:
        return 50.0
    return 80.0


def _extract_image(text: str) -> Optional[str]:
    """이미지 파일명 추출 (.png/.jpg/.jpeg/.webp/.gif)"""
    m = re.search(r"([A-Za-z0-9_\-\.]+\.(?:png|jpg|jpeg|webp|gif))",
                  text, re.IGNORECASE)
    return m.group(1) if m else None


def _extract_video(text: str) -> Optional[str]:
    """영상 파일명 추출 (.mp4/.mov/.avi/.mkv) — 첫 번째"""
    m = re.search(r"([A-Za-z0-9_\-\.]+\.(?:mp4|mov|avi|mkv|webm))",
                  text, re.IGNORECASE)
    return m.group(1) if m else None


def _extract_all_videos(text: str) -> list:
    """문자열 내 모든 영상 파일명 순서대로 반환 (concat/transition 용)."""
    return re.findall(r"[A-Za-z0-9_\-\.]+\.(?:mp4|mov|avi|mkv|webm)",
                      text, re.IGNORECASE)


def _extract_speed(text: str) -> Optional[float]:
    """
    배속/슬로모션 자연어에서 speed 값(float) 추출.
    예: "2배속" → 2.0, "0.5배" → 0.5, "절반속도" → 0.5, "슬로모션" → 0.5
    """
    lowered = text.lower()

    # 키워드 우선
    if any(k in text for k in ["슬로모션", "슬로우", "slow motion"]):
        return 0.5
    if any(k in text for k in ["절반속도", "절반 속도", "반속"]):
        return 0.5
    if "2배속" in text or "두배속" in text or "두 배속" in text:
        return 2.0
    if "3배속" in text or "세배속" in text:
        return 3.0
    if "4배속" in text or "네배속" in text:
        return 4.0

    # "N배속", "N배 빠르게/느리게"
    m = re.search(r"(\d+(?:\.\d+)?)\s*배\s*속", text)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*배\s*(?:빠르|fast)", text, re.IGNORECASE)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*배\s*(?:느리|slow)", text, re.IGNORECASE)
    if m:
        # "2배 느리게" → 0.5
        val = float(m.group(1))
        return 1.0 / val if val > 0 else None
    m = re.search(r"speed[:=\s]+(\d+(?:\.\d+)?)", text, re.IGNORECASE)
    if m:
        return float(m.group(1))

    return None


# 의도(intent) 판단 키워드
_INTENT_TRIM     = ("자르", "잘라", "trim", "cut", "구간")
_INTENT_CONCAT   = ("이어붙", "이어 붙", "합치", "합쳐", "concat", "붙여")
_INTENT_SPEED_KW = ("배속", "배 빠르", "배 느리", "슬로모션", "슬로우", "slow motion",
                    "절반속도", "절반 속도", "반속")


def _extract_time_range(text: str) -> Optional[tuple]:
    """
    "A부터 B까지" 패턴에서 시작/종료 시간 추출.
    영어 패턴 "from A to B"도 지원.
    """
    # 한국어: "A부터 B까지"
    m = re.search(r"(.+?)\s*부터\s*(.+?)\s*까지", text)
    if m:
        start = _parse_time_phrase(m.group(1))
        end   = _parse_time_phrase(m.group(2))
        if start is not None and end is not None:
            return (start, end)

    # 영어: "from A to B"
    m = re.search(r"from\s+(.+?)\s+to\s+(.+?)(?:\s|$)", text, re.IGNORECASE)
    if m:
        start = _parse_time_phrase(m.group(1))
        end   = _parse_time_phrase(m.group(2))
        if start is not None and end is not None:
            return (start, end)

    # "A~B" 또는 "A-B"
    m = re.search(r"(\d+(?::\d+)?(?:분\d*초?|초)?)\s*[~\-]\s*(\d+(?::\d+)?(?:분\d*초?|초)?)", text)
    if m:
        start = _parse_time_phrase(m.group(1))
        end   = _parse_time_phrase(m.group(2))
        if start is not None and end is not None:
            return (start, end)

    # "X까지" — 시작 명시 없으면 0초부터 X초까지로 해석
    # 예: "5초까지", "1분까지", "30초까지 잘라줘"
    m = re.search(r"([\d:]+(?:분\d*초?|초)?)\s*까지", text)
    if m:
        end = _parse_time_phrase(m.group(1))
        if end is not None and end > 0:
            return (0.0, end)

    # "처음 X초", "처음 X분", "앞부분 X초" 류 — 시작 0초 ~ X
    m = re.search(r"(?:처음|앞부분|앞)\s*([\d:]+(?:분\d*초?|초)?)", text)
    if m:
        end = _parse_time_phrase(m.group(1))
        if end is not None and end > 0:
            return (0.0, end)

    # "X초만" / "X분만" — 시작 0초 ~ X (강조 표현)
    m = re.search(r"([\d:]+(?:분\d*초?|초)?)\s*만\b", text)
    if m:
        end = _parse_time_phrase(m.group(1))
        if end is not None and end > 0:
            return (0.0, end)

    # "X부터" — 시작만 명시. trim 으로 쓰려면 end 도 있어야 하므로 무시.
    # "X초 이후" 같은 패턴은 영상 길이 모르면 처리 못함 → AI 가 처리하도록 None

    return None


class LocalRuleProvider(AIProvider):
    """
    로컬 규칙 기반 파서. API 키 불필요, 항상 동작.
    AI 호출 없이 자주 쓰는 패턴만 매칭하므로 100% 커버리지는 아니다.
    """

    name = "local"
    default_models = ["regex-v1"]

    def is_configured(self) -> bool:
        # 외부 API가 아니므로 항상 사용 가능
        return True

    def _call_model(self, model_name: str, system_prompt: str, user_input: str) -> str:
        text    = user_input.strip()
        lowered = text.lower()

        # ── intent 판단 ───────────────────────────
        all_videos = _extract_all_videos(text)
        image      = _extract_image(text)
        speed      = _extract_speed(text)
        has_trim   = any(k in text for k in _INTENT_TRIM) or any(k in lowered for k in ("trim", "cut"))
        has_concat = any(k in text for k in _INTENT_CONCAT) or "concat" in lowered
        has_speed  = any(k in text for k in _INTENT_SPEED_KW) or speed is not None

        # 1) 영상 합치기 — 영상 파일 2개 이상 + 합치기 키워드
        if has_concat and len(all_videos) >= 2:
            return json.dumps({
                "intent":       "concat",
                "input_videos": all_videos,
                "precise":      False,
            }, ensure_ascii=False)

        # 2) 속도 조절 — speed 키워드 또는 배속 숫자
        if has_speed:
            if speed is None:
                return json.dumps({
                    "error": "ambiguous",
                    "reason": "로컬 파서가 배속 수치를 찾지 못했습니다. 예: '2배속', '슬로모션'."
                }, ensure_ascii=False)
            return json.dumps({
                "intent":      "speed",
                "input_video": _extract_video(text),
                "speed":       speed,
                "keep_audio":  True,
            }, ensure_ascii=False)

        # 3) 이미지 오버레이 / 자르기 / 모호
        time_range = _extract_time_range(text)
        if time_range is None:
            return json.dumps({
                "error": "ambiguous",
                "reason": "로컬 파서가 시작/종료 시간을 찾지 못했습니다."
            }, ensure_ascii=False)
        start_sec, end_sec = time_range

        # 3a) 영상 자르기 — 이미지 없음 + 자르기 키워드 (또는 시간 범위만)
        if image is None and has_trim:
            return json.dumps({
                "intent":      "trim",
                "input_video": _extract_video(text),
                "start_sec":   float(start_sec),
                "end_sec":     float(end_sec),
                "precise":     True,
            }, ensure_ascii=False)

        # 3b) 오버레이
        if image is None:
            return json.dumps({
                "error": "ambiguous",
                "reason": "로컬 파서가 이미지 파일명/의도를 특정하지 못했습니다."
            }, ensure_ascii=False)

        position = _extract_position(text)
        scale    = _extract_scale(text)
        return json.dumps({
            "intent":      "overlay",
            "input_video": _extract_video(text),
            "start_sec":   float(start_sec),
            "end_sec":     float(end_sec),
            "image_path":  image,
            "position":    position,
            "scale":       float(scale),
        }, ensure_ascii=False)
