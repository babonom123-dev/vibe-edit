# 바이브편집 WIKI — 파일별 API 레퍼런스

> **에이전트/AI를 위한 빠른 참조 문서**
> 각 파일의 역할, 공개 함수/클래스 시그니처, 의존 관계를 한눈에 파악할 수 있도록 정리.
> 새 작업을 시작하기 전에 이 문서로 전체 구조를 스캔한 뒤 필요한 파일만 열어보세요.

---

## 데이터 흐름 요약

```
[사용자 자연어 명령]
        ↓
  ai_parser.parse_command(command)
        ↓ (providers 체인: gemini → openai → grok → mistral → local)
  {start_sec, end_sec, image_path, position, scale}     ← editor_engine 호환 JSON
        ↓
  editor_engine.overlay_image(config)    또는
  editor_engine.apply_multiple_overlays(config)          ← 다중 오버레이
        ↓ (FFmpeg filter_complex)
  output/*.mp4
        ↓
  preview_server (포트 8765, HTML5 video)
```

---

## 1. 핵심 엔진

### editor_engine.py
FFmpeg 기반 영상 편집 엔진 (챕터 1·4).

**공개 함수:**
| 함수 | 시그니처 | 설명 |
|------|----------|------|
| `overlay_image` | `(config: dict) -> str` | 단일 이미지 오버레이. 출력 파일 절대경로 반환 |
| `apply_multiple_overlays` | `(config: dict) -> str` | 다중 이미지 오버레이 (챕터 4) |
| `run_from_json` | `(json_input: str \| dict) -> str` | JSON 문자열/딕셔너리 자동 라우팅 (`overlays` 키 유무로 단일/다중 분기) |

**상수:**
- `BASE_DIR` / `FFMPEG_DIR` / `OUTPUT_DIR` / `TEMP_DIR` — 프로젝트 경로
- `POSITION_MAP` — 5가지 위치 키워드 → FFmpeg overlay 좌표식

**단일 오버레이 config 스키마:**
```json
{
  "input_video": "test_assets/sample.mp4",
  "start_sec": 5, "end_sec": 15,
  "image_path": "test_assets/logo.png",
  "position": "bottom_left",
  "scale": 80
}
```

**다중 오버레이 config 스키마:**
```json
{
  "input_video": "test_assets/sample.mp4",
  "output_name": "선택사항",
  "overlays": [
    {"image_path": "...", "start_sec": 0,  "end_sec": 10, "position": "top_left",  "scale": 60},
    {"image_path": "...", "start_sec": 15, "end_sec": 25, "position": "bottom_right", "scale": 60}
  ]
}
```

**의존:** `ffmpeg/ffmpeg.exe` (내장 바이너리), Python 표준 라이브러리만.

---

## 2. 자연어 파서

### ai_parser.py
자연어 명령어 → editor_engine 호환 JSON 변환 오케스트레이터 (챕터 2·3).

**공개 함수:**
| 함수 | 시그니처 | 설명 |
|------|----------|------|
| `parse_command` | `(command: str, verbose: bool = True) -> dict \| None` | 프로바이더 체인 순회, 실패 시 `None` |
| `parse_command_with_video` | `(command: str, video_path: str, verbose: bool = True) -> dict \| None` | `input_video` 강제 주입 |
| `list_active_providers` | `(verbose: bool = False) -> list[str]` | 현재 설정된 프로바이더 이름 목록 |

**상수:**
- `SYSTEM_PROMPT` — 모든 LLM에 공통 주입되는 파싱 지침 (한국어)
- `CONFIG_PATH` — `config.json` 경로

**내부 동작:**
1. `_load_config()` → `_migrate_legacy_config()` (구버전 `gemini_api_key` → `providers.gemini.api_key` 자동 이관)
2. `providers.build_provider_chain(config)` 으로 체인 구성
3. 각 프로바이더 순회 → `QuotaExceededError` / `ProviderError` 발생 시 다음 프로바이더로 폴백
4. `_extract_json_from_text()` 로 마크다운 코드블록 제거 후 JSON 파싱
5. 모호한 결과는 `None`

**의존:** `providers/` 패키지.

---

## 3. 멀티 AI 프로바이더 (providers/)

### providers/__init__.py
레지스트리 + 체인 빌더.

| 공개 심볼 | 타입 | 설명 |
|-----------|------|------|
| `PROVIDER_CLASSES` | `dict[str, Type[AIProvider]]` | 프로바이더 이름 → 클래스 매핑 |
| `DEFAULT_PRIORITY` | `list[str]` | 기본 우선순위 (gemini → openai → grok → mistral → local) |
| `build_provider_chain(config, verbose)` | `-> list[AIProvider]` | 설정된 프로바이더만 순서대로 반환 |

### providers/base.py
추상 인터페이스 + 공통 예외.

| 심볼 | 설명 |
|------|------|
| `AIProvider` | 추상 클래스. `name`, `default_models` 정의 + `_call_model()` 구현 필수 |
| `AIProvider.generate_json(system_prompt, user_input, verbose)` | 모델 리스트 순회하며 호출 |
| `AIProvider.is_configured()` | API 키 존재 여부 (기본 구현) |
| `ProviderError` | 일반 오류 |
| `QuotaExceededError` | 할당량 초과 → 다음 프로바이더로 폴백 신호 |
| `NotConfiguredError` | 미설정 → 조용히 건너뜀 |

### providers/_openai_compat.py
OpenAI 호환 chat completions API 공통 베이스. `requests` 기반.

- `OpenAICompatibleProvider.default_base_url` 서브클래스가 지정
- `response_format: {"type": "json_object"}` 강제 → JSON 응답 보장
- HTTP 429 → `QuotaExceededError` 로 변환

### providers/{gemini,openai,grok,mistral,local}.py
각 구현체. 아래 두 종류로 나뉨.

| 파일 | 상속 | 특이사항 |
|------|------|----------|
| `gemini.py` | `AIProvider` | `google-genai` SDK 사용, `response_mime_type="application/json"` |
| `openai.py` | `OpenAICompatibleProvider` | `https://api.openai.com/v1` |
| `grok.py` | `OpenAICompatibleProvider` | `https://api.x.ai/v1` |
| `mistral.py` | `OpenAICompatibleProvider` | `https://api.mistral.ai/v1` |
| `local.py` | `AIProvider` | 정규식 기반 오프라인 폴백, API 키 불필요, 항상 동작 |

**새 AI 프로바이더 추가 방법:**
1. `providers/{name}.py` 에 `AIProvider` 또는 `OpenAICompatibleProvider` 상속 클래스 작성
2. `providers/__init__.py` 의 `PROVIDER_CLASSES` 딕셔너리에 등록
3. `config.json` 의 `providers` 객체에 항목 추가 + `priority` 리스트에 이름 추가

---

## 4. 미리보기 & 실행 진입점

### preview_server.py
output/ 폴더 영상을 브라우저에서 재생하는 미니 HTTP 서버.
- 포트 `8765`, Python 표준 `http.server` 기반 (추가 패키지 불필요)
- 루트 `/` → 최신 영상 1개만 표시 + `↻ 새로고침` 버튼
- 자동 새로고침 없음 (사용자가 수동으로 진행 흐름을 따라가도록)
- 실행: `python preview_server.py`

### .claude/launch.json
프로젝트의 실행 진입점 목록. 각 항목을 `preview_start` 또는 수동 실행 가능.

| name | 용도 |
|------|------|
| preview | 실시간 영상 미리보기 웹 서버 (포트 8765) |
| test_multi --auto | 챕터 4 다중 오버레이 4개 시나리오 |
| test_full | 자연어 → 영상 통합 파이프라인 |
| test_parser | 파서 단위 테스트 8개 |
| test_providers | 프로바이더 설정·응답 진단 |
| test | editor_engine 단위 테스트 |
| ai_parser 단독 | 파싱만 단독 실행 |

---

## 5. 테스트 파일

| 파일 | 대상 | 실행 인수 | 특이사항 |
|------|------|-----------|----------|
| `test.py` | editor_engine (챕터 1) | 없음 | FFmpeg 위치/오류 처리 검증 |
| `test_parser.py` | ai_parser (챕터 2·3) | 없음 | 8개 케이스 (Gemini 할당량 초과 시 로컬 폴백) |
| `test_full.py` | 통합 파이프라인 | 자연어 명령어 (선택) | 기본 명령어 내장, 인수 없으면 자동 사용 |
| `test_providers.py` | 프로바이더 진단 (챕터 3) | 자연어 명령어 (선택) | 각 프로바이더 상태 + 개별 호출 비교 |
| `test_multi.py` | 다중 오버레이 (챕터 4) | `--auto` (비대화형) 또는 없음 | 4개 시나리오, 대화형 모드는 Enter 대기 |

**모든 테스트 일괄 실행:** `python HARNESS.py`

---

## 6. 설정 파일

### config.json (루트)
```json
{
  "gemini_api_key": "구버전 호환 (자동으로 providers.gemini.api_key로 이관)",
  "priority": ["gemini", "openai", "grok", "mistral", "local"],
  "providers": {
    "gemini":  {"api_key": "", "models": [...]},
    "openai":  {"api_key": "", "models": [...]},
    "grok":    {"api_key": "", "models": [...]},
    "mistral": {"api_key": "", "models": [...]}
  }
}
```

### .claude/settings.local.json
Claude Code 세션별 설정 (자동 관리, 수동 편집 불필요).

---

## 7. 데이터 폴더

| 폴더 | 용도 | 커밋 여부 |
|------|------|-----------|
| `ffmpeg/` | 내장 FFmpeg 바이너리 (ffmpeg.exe 등) | 커밋 제외 권장 (용량 큼) |
| `output/` | 최종 결과 영상 | 커밋 제외 |
| `temp/` | FFmpeg 임시 파일 (성공/실패 무관 자동 정리) | 커밋 제외 |
| `test_assets/` | 테스트 원본 (sample.mp4, logo.png) | 커밋 권장 |
| `__pycache__/` | Python 바이트코드 캐시 | 커밋 제외 |

---

## 8. 챕터별 완료 매핑

| 챕터 | 핵심 파일 | 공개 진입점 |
|------|-----------|-------------|
| 1 | editor_engine.py | `overlay_image(config)` |
| 2 | ai_parser.py + test_full.py | `parse_command(command)` |
| 3 | providers/ 패키지 | `build_provider_chain(config)` |
| 4 | editor_engine.apply_multiple_overlays + test_multi.py | `apply_multiple_overlays(config)` |

---

## 9. 에이전트 작업 시 주의사항

1. **ai_parser 변경 시** — `providers/` 인터페이스(`AIProvider.generate_json`)를 깨지 않도록 주의. 모든 프로바이더가 동일 시그니처 사용.
2. **editor_engine 변경 시** — `run_from_json()`의 단일/다중 자동 분기를 깨지 않도록 주의. `overlays` 키 존재 여부가 분기 기준.
3. **새 테스트 추가 시** — `test_*.py` 규칙을 따르고, HARNESS.py의 `TEST_CONFIGS`에 등록하면 일괄 실행에 포함됨.
4. **새 프로바이더 추가 시** — `PROVIDER_CLASSES`에 등록 + `DEFAULT_PRIORITY`에 이름 추가 + `config.json.providers`에 항목 추가 (3군데 모두).
5. **미리보기와 연동** — `output/*.mp4` 이름만 고유하면 미리보기 서버가 자동 감지. 시나리오를 구분하려면 `output_name` 을 명시.
