"""
ai_parser.py - 바이브편집 자연어 파서 (챕터 3 멀티 프로바이더 + 챕터 10 다중 intent)

자연어 명령어 → editor_engine 호환 JSON 변환.
여러 AI 프로바이더(Gemini / OpenAI GPT / xAI Grok / Mistral 등)를
우선순위 순으로 시도하고, 모두 실패 시 로컬 정규식 파서로 폴백.

챕터 10부터는 단일 오버레이 외에 다음 intent 를 지원:
  - overlay   : 단일 이미지 오버레이
  - trim      : 영상 구간 자르기
  - speed     : 배속/슬로모션
  - concat    : 여러 영상 이어붙이기
  - transition: 전환 효과 (LLM 전용)
  - subtitle  : 텍스트 자막 (LLM 전용)
  - audio     : 배경 오디오 (LLM 전용)

새 프로바이더 추가는 providers/__init__.py 참조.
"""

import json
import re
import sys
from pathlib import Path
from typing import List, Optional

from providers import (
    AIProvider,
    NotConfiguredError,
    ProviderError,
    QuotaExceededError,
    build_provider_chain,
)

# ─────────────────────────────────────────────
# 경로 상수
# ─────────────────────────────────────────────
BASE_DIR    = Path(__file__).parent.resolve()
CONFIG_PATH = BASE_DIR / "config.json"


# ─────────────────────────────────────────────
# 공통 시스템 프롬프트
# 어떤 AI 프로바이더를 써도 동일하게 적용
# ─────────────────────────────────────────────
SYSTEM_PROMPT = """당신은 영상 편집 자연어 명령어를 JSON으로 변환하는 파서입니다.

먼저 사용자가 원하는 편집 "의도(intent)"를 판단한 뒤, 그에 맞는 JSON 스키마만 출력하세요.
JSON 외의 텍스트, 마크다운 코드블록(```), 설명을 절대 포함하지 마세요.

━━━ 지원 intent 7종 ━━━
overlay     : 영상에 이미지를 특정 구간·위치에 얹음
trim        : 영상의 일부 구간만 잘라냄
speed       : 배속·슬로모션
concat      : 여러 영상 이어붙임
transition  : 여러 영상을 xfade 전환 효과로 이음
subtitle    : 영상에 텍스트 자막 삽입
audio       : 영상에 배경음 삽입·볼륨 조절

━━━ intent별 출력 스키마 ━━━

[overlay]  (이미지를 얹는다)
{"intent":"overlay","input_video":null|"X.mp4","start_sec":float,"end_sec":float,
 "image_path":"X.png","position":"bottom_left|bottom_right|top_left|top_right|center","scale":int}

[trim]  (영상 일부만 잘라낸다)
{"intent":"trim","input_video":null|"X.mp4","start_sec":float,"end_sec":float,"precise":true}

[speed]  (배속·슬로모션. speed는 0.25~4.0)
{"intent":"speed","input_video":null|"X.mp4","speed":float,"keep_audio":true}

[concat]  (영상 이어붙이기)
{"intent":"concat","input_videos":["A.mp4","B.mp4",...],"precise":false}

[transition]  (전환 효과로 이어붙이기)
{"intent":"transition","input_videos":["A.mp4","B.mp4",...],
 "transition":"fade|dissolve|wipeleft|wiperight|slideleft|slideright|circleopen|circleclose",
 "duration":float}

[subtitle]  (자막 삽입. 단일 또는 다중)
단일: {"intent":"subtitle","input_video":null|"X.mp4","text":"내용","start_sec":float,"end_sec":float,
       "position":"top|center|bottom","font_size":48,"color":"white"}
다중: {"intent":"subtitle","input_video":null|"X.mp4","subtitles":[{...},{...}]}

[audio]  (배경음 삽입)
{"intent":"audio","input_video":null|"X.mp4","audio_path":"bgm.mp3",
 "bgm_volume":0.3,"video_volume":1.0,"fade_in":0,"fade_out":0,"loop":true}

━━━ 시간 변환 규칙 ━━━
- "3분10초" → 190, "3:10" → 190, "90초" → 90, "2분" → 120
- "1분30초" → 90, "1시간" → 3600
- "처음", "시작부터", "0초" → 0

━━━ 위치 변환 (overlay) ━━━
- 좌측하단/왼쪽아래 → "bottom_left"
- 우측하단/오른쪽아래 → "bottom_right"
- 좌측상단/왼쪽위 → "top_left"
- 우측상단/오른쪽위 → "top_right"
- 가운데/중앙 → "center"
- 언급 없으면 "bottom_left"

━━━ 속도(speed) 변환 ━━━
- "2배속", "2배 빠르게" → 2.0
- "절반속도", "0.5배", "슬로모션" → 0.5
- "0.25배" → 0.25

━━━ 전환(transition) 변환 ━━━
- "페이드" → fade, "디졸브" → dissolve
- "왼쪽으로 와이프" → wipeleft, "오른쪽으로" → wiperight
- "원형 오픈" → circleopen
- 언급 없으면 "fade" (기본 duration=1.0)

━━━ input_video 규칙 ━━━
- ".mp4" 파일명이 명시되면 추출, 없으면 null

━━━ 워크플로우 (복합 명령) ━━━
사용자가 여러 편집을 "그리고 / 다음에 / ~고 / 그 후 / 그 다음" 같은 연결어로
이어서 지시하면, 각 단계를 순서대로 리스트에 담아 반환:
{"intent":"workflow","steps":[ <intent1 스키마>, <intent2 스키마>, ... ]}

steps 안의 각 원소는 위 7 intent 중 하나의 스키마를 그대로 사용.
체이닝되는 단계에서는 input_video 를 생략(또는 null)해도 됨 — 엔진이 자동 연결.

예) "30초부터 1분까지 자르고 2배속으로"
{"intent":"workflow","steps":[
  {"intent":"trim","start_sec":30,"end_sec":60,"precise":true},
  {"intent":"speed","speed":2.0,"keep_audio":true}
]}

예) "sample.mp4 슬로모션으로 만든 다음 10초부터 20초까지 잘라"
{"intent":"workflow","steps":[
  {"intent":"speed","input_video":"sample.mp4","speed":0.5,"keep_audio":true},
  {"intent":"trim","start_sec":10,"end_sec":20,"precise":true}
]}

━━━ 모호할 때 ━━━
필수 정보가 부족하면 에러 JSON 반환:
{"error":"ambiguous","reason":"한국어 한 문장"}

━━━ 예시 ━━━
입력: "3분10초부터 3분50초까지 logo.png 좌측하단"
출력: {"intent":"overlay","input_video":null,"start_sec":190,"end_sec":230,"image_path":"logo.png","position":"bottom_left","scale":80}

입력: "30초부터 60초까지 잘라줘"
출력: {"intent":"trim","input_video":null,"start_sec":30,"end_sec":60,"precise":true}

입력: "video.mp4 2배속으로"
출력: {"intent":"speed","input_video":"video.mp4","speed":2.0,"keep_audio":true}

입력: "a.mp4랑 b.mp4 이어붙여줘"
출력: {"intent":"concat","input_videos":["a.mp4","b.mp4"],"precise":false}

입력: "a.mp4, b.mp4를 페이드 1초로 전환해서 합쳐"
출력: {"intent":"transition","input_videos":["a.mp4","b.mp4"],"transition":"fade","duration":1.0}

입력: "10초부터 20초까지 '안녕하세요' 자막 하단에"
출력: {"intent":"subtitle","input_video":null,"text":"안녕하세요","start_sec":10,"end_sec":20,"position":"bottom","font_size":48,"color":"white"}

입력: "bgm.mp3 배경음으로 볼륨 0.3"
출력: {"intent":"audio","input_video":null,"audio_path":"bgm.mp3","bgm_volume":0.3,"video_volume":1.0,"loop":true}

입력: "logo.png 붙여줘"
출력: {"error":"ambiguous","reason":"시작 시간과 종료 시간이 없습니다"}
"""


# ─────────────────────────────────────────────
# 설정 로드 & 자동 마이그레이션
# ─────────────────────────────────────────────

def _load_config() -> dict:
    """config.json 로드. 없으면 예시 메시지 포함 예외."""
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"config.json을 찾을 수 없습니다: {CONFIG_PATH}\n"
            "프로젝트 폴더에 config.json을 생성하고 사용할 AI 프로바이더의 API 키를 입력해 주세요.\n"
            "지원: gemini / openai / grok / mistral (하나 이상만 있어도 작동)"
        )

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _migrate_legacy_config(config: dict) -> dict:
    """
    구버전 config.json (gemini_api_key 단일 키만 있는 경우)을
    신버전 구조(providers 딕셔너리)로 자동 이관.

    기존 필드는 건드리지 않고 providers 구조를 보완만 한다.
    """
    cfg = dict(config)  # 얕은 복사
    cfg.setdefault("providers", {})

    # 구버전 gemini_api_key 자동 이관
    legacy_gemini = (cfg.get("gemini_api_key") or "").strip()
    if legacy_gemini and legacy_gemini not in ("여기에_키_입력", "YOUR_API_KEY_HERE"):
        gemini_cfg = cfg["providers"].setdefault("gemini", {})
        if not gemini_cfg.get("api_key"):
            gemini_cfg["api_key"] = legacy_gemini

    return cfg


# ─────────────────────────────────────────────
# 응답 JSON 추출 유틸
# ─────────────────────────────────────────────

def _extract_json_from_text(text: str) -> Optional[dict]:
    """
    응답 텍스트에서 JSON 추출.
    일부 모델이 마크다운 코드블록으로 감싸 보내는 경우까지 대응.
    """
    cleaned = re.sub(r"```(?:json)?\s*", "", text)
    cleaned = cleaned.replace("```", "").strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # 중괄호 기준으로 첫 JSON 블록 추출 재시도
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    return None


# ─────────────────────────────────────────────
# 메인 파서
# ─────────────────────────────────────────────

def parse_command(command: str, verbose: bool = True) -> Optional[dict]:
    """
    자연어 명령어를 editor_engine 호환 JSON으로 변환.

    여러 AI 프로바이더를 config.json의 priority 순서대로 시도.
    할당량 초과(429) 시 다음 프로바이더로 자동 폴백.
    모두 실패해도 로컬 규칙 파서가 기본 패턴은 처리.

    Args:
        command (str) : 자연어 편집 명령어
        verbose (bool): 처리 과정 출력 여부

    Returns:
        dict : editor_engine.py 호환 JSON
        None : 모호하거나 모든 프로바이더 실패
    """
    if not command or not command.strip():
        if verbose:
            print("[오류] 빈 명령어입니다.")
        return None

    command = command.strip()
    if verbose:
        print(f"\n[파싱 시작] {command}")

    # 설정 로드 및 프로바이더 체인 구성
    config = _migrate_legacy_config(_load_config())
    chain  = build_provider_chain(config, verbose=verbose)

    if not chain:
        if verbose:
            print("[오류] 설정된 AI 프로바이더가 없습니다.")
            print("  config.json의 providers.{gemini|openai|grok|mistral}.api_key 에")
            print("  하나 이상의 실제 API 키를 입력해 주세요.")
        return None

    if verbose:
        names = " → ".join(p.name for p in chain)
        print(f"[프로바이더 체인] {names}")

    # 체인 순회: 각 프로바이더를 차례로 시도
    last_error: Optional[Exception] = None
    raw_text: Optional[str] = None

    for provider in chain:
        try:
            raw_text = provider.generate_json(
                system_prompt=SYSTEM_PROMPT,
                user_input=command,
                verbose=verbose,
            )
            if verbose:
                print(f"[응답 수신] {provider.name}: {raw_text[:200]}")
            break
        except QuotaExceededError as e:
            if verbose:
                print(f"[{provider.name}] 할당량 초과 → 다음 프로바이더로 폴백")
            last_error = e
            continue
        except NotConfiguredError as e:
            if verbose:
                print(f"[{provider.name}] 미설정 → 건너뜀")
            last_error = e
            continue
        except ProviderError as e:
            if verbose:
                print(f"[{provider.name}] 실패: {e} → 다음 프로바이더로 폴백")
            last_error = e
            continue

    if raw_text is None:
        if verbose:
            print(f"[실패] 모든 프로바이더 실패. 마지막 오류: {last_error}")
        return None

    # JSON 추출
    result = _extract_json_from_text(raw_text)
    if result is None:
        if verbose:
            print("[경고] 응답을 JSON으로 파싱할 수 없습니다.")
        return None

    # 모호한 명령어 응답 처리
    if result.get("error") == "ambiguous":
        if verbose:
            print(f"[모호한 명령어] {result.get('reason', '알 수 없는 이유')}")
        return None

    # intent 판단 — 명시되어 있으면 존중, 없으면 키 기반 추론 (하위 호환)
    intent = result.get("intent")
    if not intent:
        if "image_path" in result and result.get("image_path"):
            intent = "overlay"
        elif "speed" in result:
            intent = "speed"
        elif "input_videos" in result and "transition" in result:
            intent = "transition"
        elif "input_videos" in result:
            intent = "concat"
        elif "subtitles" in result or "text" in result:
            intent = "subtitle"
        elif "audio_path" in result:
            intent = "audio"
        elif "start_sec" in result and "end_sec" in result:
            intent = "trim"
        else:
            if verbose:
                print("[경고] intent를 판단할 수 없습니다.")
            return None

    validated = _validate_by_intent(intent, result, verbose=verbose)
    if validated is None:
        return None

    if verbose:
        print(f"[파싱 완료 · intent={intent}] {json.dumps(validated, ensure_ascii=False)}")

    return validated


# ─────────────────────────────────────────────
# intent 별 검증/정규화
# ─────────────────────────────────────────────

def _as_float(x):
    return float(x) if x is not None else None


def _validate_by_intent(intent: str, result: dict, verbose: bool) -> Optional[dict]:
    """intent별 필수 필드를 검증하고 기본값을 보정한 dict 반환."""
    try:
        if intent == "workflow":
            raw_steps = result.get("steps")
            if not isinstance(raw_steps, list) or len(raw_steps) == 0:
                if verbose: print("[경고] workflow: 'steps' 리스트가 비어있음")
                return None
            validated_steps = []
            for i, step in enumerate(raw_steps):
                if not isinstance(step, dict):
                    if verbose: print(f"[경고] workflow.steps[{i}]가 dict 아님")
                    return None
                sub_intent = step.get("intent")
                if not sub_intent:
                    if verbose: print(f"[경고] workflow.steps[{i}]: intent 누락")
                    return None
                # 중첩된 workflow 는 금지 (재귀 방지)
                if sub_intent == "workflow":
                    if verbose: print(f"[경고] workflow.steps[{i}]: 중첩된 workflow 는 허용되지 않음")
                    return None
                validated_sub = _validate_by_intent(sub_intent, step, verbose=verbose)
                if validated_sub is None:
                    if verbose: print(f"[경고] workflow.steps[{i}] 검증 실패")
                    return None
                validated_steps.append(validated_sub)
            return {"intent": "workflow", "steps": validated_steps}

        if intent == "overlay":
            for k in ("start_sec", "end_sec", "image_path"):
                if result.get(k) in (None, ""):
                    if verbose: print(f"[경고] overlay: '{k}' 누락")
                    return None
            return {
                "intent":      "overlay",
                "input_video": result.get("input_video"),
                "start_sec":   float(result["start_sec"]),
                "end_sec":     float(result["end_sec"]),
                "image_path":  result["image_path"],
                "position":    result.get("position") or "bottom_left",
                "scale":       float(result.get("scale", 80)),
            }

        if intent == "trim":
            for k in ("start_sec", "end_sec"):
                if result.get(k) is None:
                    if verbose: print(f"[경고] trim: '{k}' 누락")
                    return None
            return {
                "intent":      "trim",
                "input_video": result.get("input_video"),
                "start_sec":   float(result["start_sec"]),
                "end_sec":     float(result["end_sec"]),
                "precise":     bool(result.get("precise", True)),
            }

        if intent == "speed":
            if result.get("speed") is None:
                if verbose: print("[경고] speed: 'speed' 누락")
                return None
            return {
                "intent":      "speed",
                "input_video": result.get("input_video"),
                "speed":       float(result["speed"]),
                "keep_audio":  bool(result.get("keep_audio", True)),
            }

        if intent == "concat":
            videos = result.get("input_videos")
            if not isinstance(videos, list) or len(videos) < 2:
                if verbose: print("[경고] concat: 'input_videos' 최소 2개 필요")
                return None
            return {
                "intent":       "concat",
                "input_videos": list(videos),
                "precise":      bool(result.get("precise", False)),
            }

        if intent == "transition":
            videos = result.get("input_videos")
            if not isinstance(videos, list) or len(videos) < 2:
                if verbose: print("[경고] transition: 'input_videos' 최소 2개 필요")
                return None
            return {
                "intent":       "transition",
                "input_videos": list(videos),
                "transition":   result.get("transition") or "fade",
                "duration":     float(result.get("duration", 1.0)),
            }

        if intent == "subtitle":
            if "subtitles" in result:
                subs = result["subtitles"]
                if not isinstance(subs, list) or len(subs) == 0:
                    if verbose: print("[경고] subtitle: 'subtitles' 리스트가 비어있음")
                    return None
                return {
                    "intent":      "subtitle",
                    "input_video": result.get("input_video"),
                    "subtitles":   subs,
                }
            if not result.get("text"):
                if verbose: print("[경고] subtitle: 'text' 누락")
                return None
            if result.get("start_sec") is None or result.get("end_sec") is None:
                if verbose: print("[경고] subtitle: 시간 범위 누락")
                return None
            return {
                "intent":      "subtitle",
                "input_video": result.get("input_video"),
                "text":        result["text"],
                "start_sec":   float(result["start_sec"]),
                "end_sec":     float(result["end_sec"]),
                "position":    result.get("position") or "bottom",
                "font_size":   int(result.get("font_size", 48)),
                "color":       result.get("color") or "white",
            }

        if intent == "audio":
            if not result.get("audio_path"):
                if verbose: print("[경고] audio: 'audio_path' 누락")
                return None
            return {
                "intent":       "audio",
                "input_video":  result.get("input_video"),
                "audio_path":   result["audio_path"],
                "bgm_volume":   float(result.get("bgm_volume", 0.3)),
                "video_volume": float(result.get("video_volume", 1.0)),
                "fade_in":      float(result.get("fade_in", 0)),
                "fade_out":     float(result.get("fade_out", 0)),
                "loop":         bool(result.get("loop", True)),
            }

    except (TypeError, ValueError) as e:
        if verbose:
            print(f"[경고] {intent}: 타입 변환 실패 — {e}")
        return None

    if verbose:
        print(f"[경고] 알 수 없는 intent: {intent}")
    return None


def parse_workflow(command: str, verbose: bool = True) -> Optional[dict]:
    """
    복합 명령 전용 진입점. 반환값은 항상 워크플로우 dict:
        {"intent": "workflow", "steps": [{...}, {...}, ...]}

    LLM 이 단일 intent 로 판단해도 steps 1개짜리 workflow 로 감싸서 반환.
    LLM 이 실패하거나 미설정일 때는 로컬에서 연결어("그리고 / 다음에 / ~고 / 그 후 / 그 다음")
    기준으로 문장을 분할하고 각 조각을 parse_command 로 파싱해 조립.
    """
    if not command or not command.strip():
        if verbose:
            print("[오류] 빈 명령어입니다.")
        return None

    command = command.strip()

    # ─ 1차: 연결어 분할을 먼저 시도 ────────────────
    # LLM 이 단일 intent 로 오판하는 경우를 막기 위해, 한국어 연결어("그리고 / 다음에 /
    # 그 후 / ~한 다음 / ~고") 가 있으면 조각으로 먼저 쪼갠다.
    segments = _split_by_connectors(command)
    if len(segments) >= 2:
        if verbose:
            print(f"\n[워크플로우] 연결어 분할 감지 → {len(segments)}개 조각")
            for i, s in enumerate(segments):
                print(f"    [{i+1}] {s!r}")

        steps = []
        for seg in segments:
            step = parse_command(seg, verbose=verbose)
            if step is None:
                if verbose:
                    print(f"[워크플로우 중단] 조각 파싱 실패: {seg!r}")
                return None
            # 중첩 워크플로우 방지 (각 조각이 다시 workflow 로 오인되지 않도록)
            if step.get("intent") == "workflow":
                inner = step.get("steps") or []
                steps.extend(inner)
            else:
                steps.append(step)
        return {"intent": "workflow", "steps": steps}

    # ─ 2차: 연결어 없음 → 단일 명령어 처리 ─────────
    result = parse_command(command, verbose=verbose)
    if result is None:
        return None
    if result.get("intent") == "workflow":
        return result
    # 단일 intent 를 steps 1개짜리 워크플로우로 승격
    return {"intent": "workflow", "steps": [result]}


# 연결어 정규식 — 순서대로 매칭 (긴 것 우선)
_WORKFLOW_CONNECTORS = re.compile(
    r"\s*(?:그\s*다음에?|그\s*후에?|다음에?|그리고(?:\s*나서)?|그\s*뒤에?|"
    r"(?<=[가-힣])(?:한|된)\s*다음에?|"
    r"(?<=[가-힣])고(?=\s)"
    r")\s+"
)


def _split_by_connectors(command: str) -> List[str]:
    """
    "A하고 B 그리고 C" 같은 문장을 ["A", "B", "C"] 로 분할.
    너무 공격적으로 자르지 않기 위해 명확한 연결어만 매칭.
    """
    parts = _WORKFLOW_CONNECTORS.split(command)
    return [p.strip() for p in parts if p and p.strip()]


def parse_command_with_video(
    command: str,
    video_path: str,
    verbose: bool = True,
) -> Optional[dict]:
    """
    input_video를 미리 지정한 상태로 파싱.
    명령어에 영상 파일이 명시되지 않아도 video_path로 채워 넣는다.
    """
    result = parse_command(command, verbose=verbose)
    if result is not None:
        result["input_video"] = video_path
    return result


# ─────────────────────────────────────────────
# 프로바이더 상태 진단용 헬퍼
# ─────────────────────────────────────────────

def list_active_providers(verbose: bool = False) -> List[str]:
    """
    현재 config.json 기준 활성화된 프로바이더 이름 리스트 반환.
    설정 점검용.
    """
    try:
        config = _migrate_legacy_config(_load_config())
    except FileNotFoundError:
        return []
    chain = build_provider_chain(config, verbose=verbose)
    return [p.name for p in chain]


# ─────────────────────────────────────────────
# 커맨드라인 직접 실행
# ─────────────────────────────────────────────
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("사용법: python ai_parser.py \"자연어 명령어\"")
        print()
        print("예시:")
        print("  python ai_parser.py \"3분10초부터 3분50초까지 logo.png 좌측하단\"")
        print("  python ai_parser.py \"1:30부터 2:00까지 watermark.png 우측상단 크기 50%\"")
        print()
        active = list_active_providers()
        if active:
            print(f"활성 프로바이더: {' → '.join(active)}")
        else:
            print("활성 프로바이더 없음 — config.json을 확인해 주세요.")
        sys.exit(1)

    command = " ".join(sys.argv[1:])
    result  = parse_command(command)

    print()
    if result:
        print("변환 결과:")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("결과: null (모호하거나 파싱 불가)")
