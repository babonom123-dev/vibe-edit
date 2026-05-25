# 바이브편집 프로젝트 안내

> **새 세션 시작 시 안내**
> 이 파일을 먼저 읽고 프로젝트 맥락을 파악한 뒤 작업을 시작하세요.
> 현재까지의 진행 상황, 핵심 파일 구조, 다음 목표가 이 문서에 요약되어 있습니다.
> 더 상세한 진행 기록은 `C:\Users\babon\.claude\projects\C--Users-babon------\memory\project_vibe_edit.md` 를 참조하세요.

---

## 프로젝트 개요

- **프로젝트명**: 바이브편집
- **목적**: AI 대화형 범용 영상 편집툴 — 사용자가 자연어로 명령하면 영상 편집이 자동 수행되는 것을 목표
- **기술 스택**: Python 3.x + 내장 FFmpeg + 멀티 LLM API (Gemini / OpenAI / Grok / Mistral / 확장 가능)
- **작업 디렉토리**: `C:\Users\babon\바이브편집`
- **개발 방식**: 챕터 단위 단계적 개발 (각 챕터가 다음 챕터의 토대가 되는 누적 구조)

---

## 완료된 챕터

### [완료] 챕터 1 — editor_engine.py
FFmpeg 기반 영상 특정 구간 이미지 오버레이 엔진.
- 핵심 함수: `overlay_image(config: dict) -> str`
- 내장 FFmpeg 바이너리 사용 (`ffmpeg/ffmpeg.exe`) — 별도 설치 불필요
- 위치 옵션 5종: `bottom_left` / `bottom_right` / `top_left` / `top_right` / `center`
- 이미지 크기 조절 (`scale`, 1~500%)
- 입력 검증 (파일 존재, 시간 범위, 포맷 등)

### [완료] 챕터 2 — ai_parser.py
자연어 명령어를 editor_engine 호환 JSON으로 변환.
- 한국어·영어 자연어 지원 (예: "3분10초부터 3분50초까지 logo.png 좌측하단")
- 시간·위치·크기 자동 추출, 모호하면 `None` 반환
- 통합 파이프라인 테스트: `test_full.py` (자연어 → 파싱 → 영상 생성)

### [완료] 챕터 3 — 멀티 AI 프로바이더 (providers/)
특정 AI에 종속되지 않는 플러그인 아키텍처.
- 지원 프로바이더: Gemini / OpenAI GPT / xAI Grok / Mistral + 로컬 정규식 폴백
- 할당량 초과(HTTP 429) 자동 감지 → 다음 프로바이더로 자동 폴백
- `providers/_openai_compat.py` 로 OpenAI 호환 API 공통 처리 (requests 기반, 추가 SDK 불필요)
- 새 AI 추가 방법: `providers/{name}.py` 생성 + `providers/__init__.py` 의 `PROVIDER_CLASSES` 에 한 줄 등록

### [완료] 챕터 4 — 다중 오버레이 (editor_engine.apply_multiple_overlays)
한 영상에 여러 이미지를 각기 다른 구간·위치에 동시 적용.
- 핵심 함수: `apply_multiple_overlays(config: dict) -> str`
- FFmpeg `filter_complex` 체인으로 N개 오버레이를 순차 합성
- `run_from_json()` 이 config 에 `overlays` 키 유무로 단일/다중 자동 라우팅
- 테스트: `test_multi.py` (4개 시나리오 검증 완료)

### [완료] 챕터 5-B — 배경 오디오 (editor_engine.add_background_audio)
영상에 배경음을 추가하고 원본 오디오와 믹싱.
- 핵심 함수: `add_background_audio(config: dict) -> str`
- FFmpeg `amix` + `volume` + `afade` + `adelay` + `atrim` 조합
- 원본 오디오와 배경음 개별 볼륨 (0~5배)
- 페이드 인/아웃, 특정 구간(start_sec~end_sec) 제한, 짧은 배경음 자동 반복(`-stream_loop -1`)
- 비디오 스트림은 `-c:v copy`로 재인코딩 생략 → 매우 빠름
- `run_from_json()` 이 `audio_path` 키 감지 시 자동 라우팅
- 테스트: `test_audio.py` (4개 시나리오 검증 완료)

### [완료] 챕터 19 — PyInstaller .exe 패키징 (VibeEdit.exe)
단일 .exe + 의존 폴더 구조로 FFmpeg·customtkinter·ffpyplayer 까지 모두 번들링 완료.
- 의존성: `pip install pyinstaller` (6.19.0)
- **onedir 모드 채택** — onefile 로 만들면 FFmpeg(96MB) 를 매 실행마다 `_MEIPASS` 에 압축해제 → 시작 5~15초 지연. onedir 는 exe 옆 폴더로 동봉 → 즉시 실행 + FFmpeg 교체도 간단
- `editor_engine.py` 경로 상수 재설계:
  · `WORK_DIR` — 쓰기용 (exe 옆 또는 개발 시 프로젝트 루트) → `output/`, `temp/`
  · `RESOURCE_DIR` — 읽기전용 (번들 시 `sys._MEIPASS`) → `ffmpeg/`, `fonts/`
  · `BASE_DIR = WORK_DIR` 하위호환 유지
- `app_ui.py` 의 `TRIGGERS_PATH` / `CONFIG_PATH` / `temp/_thumbs` 를 `WORK_DIR` 기준으로 변경
- `vibeedit.spec` — PyInstaller 스펙:
  · `datas`: `ffmpeg/ffmpeg.exe` + `fonts/` (있으면) + `triggers.json` + `collect_data_files("customtkinter")` + `collect_data_files("tkinterdnd2")`
  · `hiddenimports`: `tkinterdnd2` / `ffpyplayer` / `providers` 서브모듈 전체 수집 (동적 임포트 대비)
  · `excludes`: pytest, matplotlib, numpy.tests, pandas, scipy, IPython (빌드 크기 절감)
  · `console=False` (GUI 앱 — 콘솔창 숨김), `upx=False` (FFmpeg 호환성)
- `build_exe.bat` — build/, dist/ 정리 후 `pyinstaller --clean --noconfirm vibeedit.spec` 원샷 실행
- **산출물**: `dist/VibeEdit/VibeEdit.exe` (11.4MB) + `_internal/` 동봉 (총 329MB)
- 스모크 테스트 통과 — 실행 후 6초 정상 구동 (크래시 없음)
- `.gitignore` 신규 — build/, dist/, output/, temp/, config.json, graphify-out/ 등 제외
- HARNESS: 기존 11 PASS / 1 TIMEOUT 유지

### [완료] 챕터 21-D — AI step 카드 드래그·리사이즈 + 수정 적용 재실행
AI 가 생성한 step 카드를 마우스로 직접 시간 조정해 반자동 편집 완성.
- 카드 편집 모드 3종 (시간 범위 있는 카드만):
  · **좌 엣지 8px** 드래그 → start_sec 변경 (커서 ↔ 표시)
  · **우 엣지 8px** 드래그 → end_sec 변경 (커서 ↔)
  · **가운데** 드래그 → 시작/끝 동시 이동 (커서 fleur)
- 마우스 `<Motion>` 으로 엣지 근처 감지 → `cursor` 전환 (`sb_h_double_arrow` / `fleur`)
- `<ButtonPress-1>` 시 `_drag_state` 캐시 기록 (idx, 시작 x_root, 원래 place x/w, edit_mode)
- `<B1-Motion>` 에서 `place()` 재호출로 실시간 이동/크기 변경 (최소 폭 40px, 최소 duration 보장)
- `<ButtonRelease-1>` 에서 이동거리 <3px 이면 **클릭으로 간주 → 기존 산출물 열기**, 그 외엔 place 정보 → `x/TL_PX_PER_SEC` 로 초 환산해 `edited_steps[idx]` 에 `start_sec`/`end_sec` 커밋 + `_summarize_step` 으로 상세 라벨 갱신 + 로그 출력
- 타임라인 헤더에 **↻ 수정 적용** 버튼 추가 (`btn_rerun`) — 초기 비활성, `_render_timeline` 에서 시간 범위 있는 step 감지 시 활성화
- `_on_rerun_edited()` → `_run_edited_pipeline_bg()` — 파싱/경로보정 스킵, 편집된 steps 바로 `run_from_json` 실행 (input_video 자동 주입 + dropped assets 재주입). 체이닝 로직은 `_run_pipeline_bg` 와 동일
- `_finish_running()` 에서 편집 steps 가 있으면 재실행 버튼 재활성화
- HARNESS: 기존 11 PASS / 1 TIMEOUT 유지
- **챕터 21 (A~D) 완료** → 캡컷식 비선형 편집 반자동 구조 완성
- **다음 챕터**: 18 (라이선스 이식) 또는 19 (.exe 패키징)

### [완료] 챕터 21-C2 — 오디오 복원 + 재생헤드 + 타임라인 시크
21-C1 의 비디오 전용 재생에 오디오를 되살리고, 타임라인에 빨간 재생헤드 + 클릭 시크 연결.
- `MediaPlayer` ff_opts 변경: `{"paused": False, "sync": "audio"}` — 오디오 스트림 활성(`an` 삭제) + 오디오 기준 싱크(립싱크 안정)
- `_update_playhead(sec)` — `tl_ruler_canvas` / `tl_track_canvas` 두 캔버스에 `"playhead"` 태그로 빨간 세로선(`#ff4b4b`, width=2) 그리기. 호출마다 delete 후 재생성
- `_frame_tick()` 루프에서 매 프레임마다 `_update_playhead(pts)` 호출 → 실시간 이동
- 타임라인 자동 스크롤: 재생헤드가 화면 밖으로 밀리지 않게 `timeline._parent_canvas.xview_moveto(frac)` — 20% 단위로만 이동해서 떨림 방지
- `_on_timeline_click(event)` — 룰러/트랙 `<Button-1>` 바인딩. `event.x / TL_PX_PER_SEC` 로 초 환산 → `player.seek(sec, relative=False, accurate=True)` 로 시크. 재생헤드·시간 라벨 즉시 반영
- 영상 미로드 상태 클릭 시도 → 재생헤드만 이동(시각 피드백)
- 일시정지 + 시크 후 재생 이어쓰기 — ▶ 누르면 해당 위치부터 재생
- `_destroy_player()` 마지막에 `_update_playhead(0.0)` 로 재생헤드도 초기화
- HARNESS: 기존 11 PASS / 1 TIMEOUT 유지
- **챕터 21-C 완료** → 다음은 21-D (AI step 카드 드래그·리사이즈 → 시간 수정 후 재실행)

### [완료] 챕터 21-C1 — ffpyplayer 기반 프리뷰 재생 (비디오 전용)
프리뷰 영역의 ▶ 버튼에 실제 영상 재생 기능 연결. 오디오·재생헤드는 21-C2 에서 이어서 구현.
- 의존성: `pip install ffpyplayer` (4.5.3, prebuilt wheel) — 미설치 시 `_PLAYER_OK=False` 로 graceful degrade (▶ 버튼 disabled)
- `MediaPlayer(path, ff_opts={"an": True, "sync": "video"})` — 오디오 스트림 비활성(`an=True`) → 21-C2 에서 `an=False` + 오디오 출력 활성 예정
- `_on_toggle_play()` — 최초 재생 시 플레이어 생성, 이미 생성돼 있으면 `set_pause()` 로 토글. 영상 경로가 바뀌면 기존 플레이어 해제 후 재생성
- `_frame_tick()` — 메인 스레드 `self.after()` 루프 (~30fps). `get_frame()` → `(Image, pts)` 튜플에서 `to_bytearray()[0]` 로 RGB24 바이트 추출 → `PIL.Image.frombytes("RGB", (w,h), data)` → `thumbnail((720,420))` 축소 → `ImageTk.PhotoImage` 로 변환해 `preview_label.configure(image=...)` 로 갱신
- `get_frame()` 이 반환하는 `val` 이 float 이면 다음 프레임까지 대기 시간(초)으로 사용해 `after(ms, ...)` 예약 — CPU 낭비 방지
- `val == "eof"` 이면 재생 완료 처리 후 플레이어 자동 해제
- `_fmt_ts(sec)` 헬퍼로 MM:SS 시간 표시 (`lbl_preview_time` 실시간 갱신)
- `_destroy_player()` — `after_cancel` + `close_player()` 깔끔한 해제. 창 닫기(`_on_close`) / 영상 교체 시 호출
- `_player_frame_photo` 로 PhotoImage GC 방지
- HARNESS: 기존 11 PASS / 1 TIMEOUT 유지 (UI 단독 수정)
- **21-C2 예정 항목**: 오디오 출력 복원 + 타임라인 재생헤드(playhead) + 타임라인 클릭 → 시크

### [완료] 챕터 21-B — 영상 썸네일 프리뷰 + 타임라인 스트립
영상 선택/드롭 시 FFmpeg 으로 썸네일을 추출해 프리뷰 영역과 타임라인 트랙에 표시.
- 의존성: `pip install Pillow` (12.2.0) — 미설치 시 `_THUMB_OK=False` 로 graceful degrade
- `_extract_thumbnails(video_path, count, width, height, duration)` — `temp/_thumbs/thumb_000.jpg…` 로 저장 후 `PIL.Image.open` 로 로드. `-ss` seek + `-frames:v 1` + `scale+pad` 필터로 정해진 크기·검정 letterbox 보장
- `_load_video_for_timeline(path)` — 백그라운드 스레드에서 ① `_get_video_duration` 으로 길이 파싱 ② 대표 썸네일 1장(720×420) ③ 트랙 폭에 맞춘 N장(120×90) 스트립 생성 → `self.after(0, ...)` 로 메인 스레드에서 적용
- `_apply_video_thumbs()` — `_redraw_tl_ruler(duration)` 로 룰러 재계산 후 `preview_label.configure(image=...)` 로 큰 프리뷰 갱신, `tl_track_canvas.create_image()` 로 스트립을 슬롯 간격(total_px/count)에 배치, 10초 단위 검정 수직선 오버레이
- `_thumb_token` 카운터로 경쟁 상태 차단 — 사용자가 짧은 시간에 영상을 여러 번 바꿔도 마지막 요청 결과만 반영
- `_preview_photo` / `_strip_photos` 리스트로 PhotoImage 레퍼런스 유지 (GC 방지)
- `_on_choose_video` / `_on_drop` 훅에서 영상 감지 시 자동 호출
- HARNESS: 기존 11 PASS / 1 TIMEOUT 유지 (UI 단독 수정)

### [완료] 챕터 21-A (재설계) — 통합 반자동 편집 화면
사용자 UX 요구 재반영: **탭 분리 폐기 → 한 화면에 프리뷰+타임라인+AI채팅 공존**, AI 가 만든 step 이 실제 시간 위치에 카드로 뜨는 반자동 방식.
- 레이아웃:
  - row 0 상단 바 (공유)
  - row 1 **프리뷰 플레이어** (가변·큼, placeholder — 21-C 에서 실제 재생 연결)
  - row 2 **통합 타임라인** (고정 190px) — 시간 눈금 ruler + 트랙 + AI step 카드 오버레이
  - row 3 로그 (가변·작음)
  - row 4 AI 채팅 입력
- 프리뷰 영역에 ▶ 재생 버튼(비활성) + 「🔗 기본 플레이어로 열기」 버튼 + 타임 라벨
- 타임라인:
  - `TL_PX_PER_SEC = 10` 척도, 10초 큰눈금 (MM:SS 라벨) + 5초 중눈금 + 1초 소눈금
  - `_render_timeline(steps)`: 각 step 의 `start_sec`/`end_sec` 을 읽어 `place(x, width)` 로 카드 오버레이
  - 시간 범위가 있는 단계(trim/overlay/subtitle/audio)는 실제 시간대에 배치
  - 시간 범위 없는 단계(speed/concat/transition)는 하단에 얇은 띠로 순차 배치
  - 카드 클릭 → 중간 산출물 재생 (기존 동작 유지)
  - 상태 색상 전이(대기→진행→완료/에러) 그대로
- `CTkTabview` 및 tl_library/tl_preview/tl_track 보조 메서드는 제거 — 코드 단일화
- 창 기본 크기 1180×760 유지, minsize 900×560
- **다음 슬라이스**:
  - 21-B: FFmpeg 로 선택 영상 썸네일 N장 추출 → 트랙 배경에 가로 스트립 렌더
  - 21-C: 재생헤드 + ffpyplayer 로 실제 프리뷰 재생
  - 21-D: AI 생성 카드를 드래그·리사이즈로 세밀 조정 → 수정값으로 재실행

### [완료] 챕터 21-A (초안) — 멀티 모드 구조 + 타임라인 편집 스켈레톤
(이 버전은 탭 분리 방식 — 재설계로 대체됨. 아래 기록은 이력 보존용)
캡컷 류의 **비선형 타임라인 편집 모드**를 기존 AI 대화 모드와 병행 가능하게 뼈대 구축.
- `CTkTabview` 도입 → 상단 바 공유, 하위를 2개 탭으로 분리
  - **💬 AI 편집 탭**: 기존 워크플로우 타임라인 카드 + 로그 + 채팅 입력 (챕터 12~17 내용 그대로)
  - **🎞 타임라인 편집 탭**: 좌(미디어 라이브러리) / 우상(프리뷰) / 하(시간 눈금 + 트랙) 3분할
- `_build_timeline/_build_center/_build_bottom_bar` 시그니처에 `parent` 인자 추가 → 탭 프레임에 부착
- 타임라인 편집 스켈레톤 3개 섹션:
  - `_build_tl_library`: 220px 고정 좌패널, `+ 영상 가져오기` 버튼, 드롭·영상선택 시 자동 등록
  - `_build_tl_preview`: 검은 배경 프리뷰 영역 + ▶ 버튼(비활성) + 타임 라벨 (21-C 에서 실제 연결)
  - `_build_tl_track`: 가로 스크롤 영역 안에 tk.Canvas 2개 — ruler(시간 눈금) + 트랙 캔버스
- `_redraw_tl_ruler(duration_sec)`: 10초 큰 눈금(MM:SS 라벨) + 5초 중간 + 1초 작은 눈금, `TL_PX_PER_SEC=8` 척도로 그리기
- `_tl_register_media(path)`: 라이브러리에 중복 없이 추가 + UI 재렌더
- 기존 `_on_choose_video` / `_on_drop` 에 라이브러리 자동 등록 훅 추가 (영상 하나로 양쪽 모드 공유)
- 창 기본 크기 확대: 1180×760 (이전 860×620)
- **다음 슬라이스**:
  - 21-B: 영상 드롭 → FFmpeg 썸네일 N장 추출 → 트랙에 가로 스트립으로 렌더
  - 21-C: 재생헤드(playhead) + 프리뷰 플레이어 실제 연결 (ffpyplayer 등)
  - 21-D: 클립 자르기/드래그 후 내보내기 → 기존 `editor_engine` 재사용

### [완료] 챕터 17-B — 프로바이더 관리 (활성 토글·순서·연결 테스트)
17-A 의 설정 창을 확장해 **priority 순서**, **활성/비활성 토글**, **실제 연결 테스트**까지 관리.
- 설정 창 재구성: 카드 안에 체크박스 + 레이블 + **★ 기본** 뱃지(priority[0]) + ↑↓ 순서 버튼 + API 키 + 👁 + 🔌 + 상태 라벨
- 순서 변경: `_move_provider(state, pid, ±1)` — order 리스트 스왑 후 rerender
- 활성 토글: `CTkCheckBox` 변경 시 state["active"] 갱신 → rerender 로 기본 뱃지 재계산
- 저장 시 `priority` = 체크된 provider 를 현재 UI 순서대로 + `local` 은 폴백용으로 항상 맨 끝에 자동 추가
- **🔌 연결 테스트**: `providers.PROVIDER_CLASSES[pid]` 인스턴스를 최신 입력 API 키로 초기화 → `generate_json()` 로 `{"ok":true}` 응답 요청 → 결과를 카드 상태 라벨에 색상 구분(✅ OK / ⚠ 할당량초과 / ❌ 실패)
- 테스트는 `threading.Thread(daemon=True)` 로 실행 → 끝나면 `self.after(0, ...)` 로 UI 갱신 (블로킹 방지)
- `_settings_state` 를 self attribute 로 보관해 비동기 콜백에서 카드 참조 가능
- rerender 시 입력값·👁 가시 상태·상태 라벨 모두 보존
- HARNESS: 기존 11 PASS / 1 TIMEOUT 유지

### [완료] 챕터 17-A — API 키 설정 UI (app_ui.py + config.json)
멀티 프로바이더 API 키를 GUI 에서 입력·저장 (수동으로 config.json 편집 불필요).
- 상단 바에 「⚙ 설정」버튼 추가 → `_on_open_settings()` 로 `CTkToplevel` 싱글톤 팝업
- `load_config()` / `save_config()` 파일 I/O 유틸 + `_mask_key()` 마스킹 헬퍼
- `PROVIDER_KEYS` 상수로 관리 대상 정의 (gemini / openai / grok / mistral + 레이블 + 키 발급 URL)
- 각 provider 카드: 레이블 + API 키 입력(기본 `show="•"`) + 👁 토글 버튼(가림/보임) + 키 발급 링크 표시
- 저장 시 `load_config()` 로 최신 config 다시 읽어 `priority`/`models`/`_주석` 등 기존 필드 보존 → `providers.*.api_key` 만 덮어씀
- gemini 특수 처리: 루트 `gemini_api_key` 가 legacy 폴백으로 사용되고 있어서, 저장 시 provider 의 api_key 가 비어있지 않으면 루트 키도 동기화
- 저장 완료 시 로그창에 "API 키 N개 등록됨" + `messagebox.showinfo` 확인 팝업
- 17-B 에서 provider 활성/비활성 토글, priority 순서 변경, 연결 테스트 버튼 연결 예정
- HARNESS: 기존 11 PASS 유지 (UI 단독 수정)

### [완료] 챕터 16-B — 전역 핫키 (app_ui.py + keyboard 라이브러리)
트리거별로 전역 단축키를 등록해 창이 비활성 상태여도 키 조합만 누르면 편집 실행.
- 의존성: `pip install keyboard` (0.13.5) — 설치 안돼있으면 `_HOTKEY_OK=False` 로 graceful degrade (UI 에 안내 표시, 핫키 입력 비활성화)
- `triggers.json` 스키마 확장: 각 항목에 `hotkey` 필드 추가 (빈 문자열이면 미바인딩)
- 관리 창에 「핫키」입력 필드 추가 — 예) `ctrl+alt+i` (keyboard 라이브러리 문법)
- 목록 row 에 `⌨ ctrl+alt+i` 배지 표시 (파란색)
- `_reload_hotkeys()` — 시작 시 + 트리거 추가/삭제 시 호출되어 전체 재바인딩
  - `_keyboard.remove_hotkey()` 로 기존 핸들 해제 후 `add_hotkey()` 로 재등록
  - 핫키 중복 등록 시 경고 팝업 (같은 조합을 다른 키워드가 이미 쓰고 있으면 거부)
- `_on_hotkey_fired(keyword, command)` — keyboard 는 별도 스레드에서 콜백을 호출하므로 반드시 `self.after(0, ...)` 로 메인 스레드로 넘겨 처리
  - 메인 스레드에서 `entry_cmd` 에 command 주입 → 기존 `_on_send()` 파이프라인 재사용
  - `is_running` 체크 — 이전 작업 진행 중이면 무시 + 로그 남김
- `_on_close()` — 창 닫을 때 등록된 모든 핫키 해제 (프로세스 종료 후에도 OS 레벨에 남는 것 방지)
- 기본 샘플 핫키 추가: `/인트로 → Ctrl+Alt+I`, `/하이라이트 → Ctrl+Alt+H`
- HARNESS: 기존 11 PASS 유지 (UI 단독 수정)

### [완료] 챕터 16-A — 트리거 등록 UI + 저장 (app_ui.py + triggers.json)
자주 쓰는 명령어를 짧은 키워드로 등록해 "/키워드" 로 호출.
- `triggers.json` 프로젝트 루트에 `{"triggers":[{"keyword","command"}, ...]}` 저장
- `load_triggers()` / `save_triggers()` 파일 I/O 유틸
- 상단 바에 「⚡ 트리거」 버튼 추가 → `_on_open_triggers()` 로 `CTkToplevel` 관리 팝업
- 관리 창: 목록(CTkScrollableFrame) + 키워드/명령어 입력 폼 + 추가·삭제 버튼
- 중복 키워드 등록 시 덮어쓰기
- 채팅 전송 시 `_expand_trigger(text)` 이 `/키워드` 또는 `/키워드 추가텍스트` 패턴을 등록된 command 로 치환 후 기존 파이프라인 실행
- 기본 샘플 2개 제공: `/인트로` (0~10초 자르기), `/하이라이트` (30s~1m + 1.5배속)
- 챕터 16-B에서 핫키(전역 키보드 후킹) 연결 예정
- HARNESS: 11 PASS 유지

### [완료] 챕터 15 — 타임라인 (app_ui.py)
워크플로우 단계를 가로 스크롤 카드로 시각화 + 단계별 중간 산출물 재생.
- 레이아웃 재편: row0 상단 / row1 **타임라인(130px 고정)** / row2 로그(가변) / row3 하단
- `ctk.CTkScrollableFrame(orientation="horizontal")` 안에 step 카드 가로 배치, 카드 사이 `▶` 화살표
- `INTENT_META` — intent 별 이모지 + 한국어 라벨 (overlay/subtitle/audio/trim/concat/speed/transition)
- `STATUS_COLORS` — pending(회색) / running(파랑) / done(초록) / error(빨강)
- `_create_step_card()` — 160×72 카드에 제목(이모지+번호+intent) / 요약 / 상태 라벨
- `_summarize_step()` — intent 별 한 줄 요약 (예: trim "30s → 60s", speed "2.0×", overlay "logo.png · bottom_left")
- 실행 흐름 교체: `run_pipeline` 호출 대신 UI 내부에서 step-by-step 루프로 `run_from_json` 직접 호출 → 각 단계 결과를 카드에 저장
- `_update_step_status(i, status, output)` — `self.after(0, ...)` 로 메인 스레드에서 색상·라벨·경로 갱신
- **카드 클릭** → 해당 단계 중간 산출물을 기본 플레이어로 열기 (`os.startfile` 플랫폼 분기)
- 에러 발생 시 해당 카드만 빨강 + 메시지 표시
- HARNESS: 기존 11 PASS 유지

### [완료] 챕터 14 — 드래그앤드롭 (app_ui.py + tkinterdnd2)
창에 영상·이미지·오디오 파일을 드롭하면 자동 분류·등록.
- 의존성: `pip install tkinterdnd2` (0.4.3) — customtkinter 와 결합하려면 `CtkDnD(ctk.CTk, TkinterDnD.DnDWrapper)` 혼합 클래스 필요 (`TkinterDnD._require(self)` 로 Tcl 확장 로드)
- 확장자 분류: `VIDEO_EXTS` / `IMAGE_EXTS` / `AUDIO_EXTS` + `_classify(path)` 헬퍼
- `_parse_drop_data()` — tkinterdnd2 가 넘겨주는 `"{경로 with space} 다른경로"` 문자열을 수동 파싱 (중괄호 + 공백 구분)
- `_on_drop(event)` — 파일별 분류:
  - 영상 → `self.selected_video` 로 즉시 지정 + 라벨 갱신
  - 이미지 → `self.dropped_images` 리스트에 누적 (중복 제거)
  - 오디오 → `self.dropped_audios` 리스트에 누적
- 드롭 타겟: 창 본체(`self`) + 로그 텍스트박스 둘 다 등록
- `_inject_dropped_assets(step)` — 파이프라인 실행 시 step 의 `image_path`/`audio_path` 가 존재하지 않으면 드롭 목록에서 basename 매칭, 없으면 가장 최근 드롭으로 폴백
- HARNESS: 기존 11 PASS 유지 (UI 단독 수정)

### [완료] 챕터 13 — 백엔드 연결 (app_ui.py + ai_parser + editor_engine)
UI 의 전송 버튼에 실제 편집 파이프라인을 연결.
- `_on_send()` → 백그라운드 스레드(`threading.Thread`, daemon=True) 로 `_run_pipeline_bg()` 실행 → UI 프리즈 방지
- 파이프라인: `parse_workflow(command)` → `_resolve_paths(step)` (test_full 재사용) → `run_pipeline(resolved)`
- **영상 선택 우선 규칙**: 첫 step 이 `input_video` 를 쓰고 명령어에 파일명이 없으면(로컬 폴백이 sample.mp4 를 기본으로 채운 경우) UI 에서 선택한 영상으로 덮어쓰기. 명령어에 파일명이 있거나 `input_videos` 리스트면 보존
- 중복 실행 방지: `is_running` 플래그 + 버튼 비활성화 (`"실행 중..."` 표시) → 완료 시 `self.after(0, ...)` 로 메인 스레드에서 복원
- 스레드 안전 로그: `_ui_log(line)` 이 `print` + `self.after(0, append)` 조합
- 「📂 output 열기」 버튼 추가 — 플랫폼별 폴더 열기 (`os.startfile` / `open` / `xdg-open`)
- 결과 산출물 이름·크기를 로그창에 표시
- HARNESS: 기존 11 PASS 유지 (UI 변경만이라 스위트 영향 없음)

### [완료] 챕터 12 — 기본 UI 창 (app_ui.py)
customtkinter 기반 데스크톱 GUI 셸 — **백엔드 미연결, 시각적 스켈레톤만**.
- `app_ui.py` 단일 파일, `VibeEditApp(ctk.CTk)` 클래스
- 레이아웃 3단: 상단(영상 선택 바) / 중앙(로그 텍스트박스, 가변) / 하단(채팅 입력 + 전송)
- 상단 「영상 선택」 버튼 → `tkinter.filedialog.askopenfilename` (mp4/mov/avi/mkv/webm)
  - 선택 경로를 `self.selected_video` 저장, 파일명을 라벨에 표시
- 하단 채팅 입력창(Enter 키 바인딩) + 전송 버튼 → `print("[전송] ...")` 터미널 출력 + 로그창 반영
- 테마: dark 모드 + blue 컬러, 720×480 기본 / 560×360 최소
- 입력 전 상태에서도 안내 메시지 2줄 자동 출력 (UI 동작 확인용)
- `.claude/launch.json` 에 "app_ui (데스크톱 UI 셸 - 챕터 12)" 진입점 추가
- 의존성: `pip install customtkinter` (5.2.2 설치됨)
- 백엔드(ai_parser/editor_engine) 연결은 **챕터 13**에서 진행

### [완료] 챕터 11 — 워크플로우 체이닝 (parse_workflow + run_pipeline)
한 번의 자연어 명령으로 **여러 편집을 순차 적용** (예: "30초부터 1분까지 자르고 2배속으로").
- `ai_parser.parse_workflow(command)` — 연결어(`그리고 / 다음에 / 그 다음 / ~한 다음 / ~고`) 로 문장을 분할해 각 조각을 `parse_command` 로 파싱 후 `{"intent":"workflow","steps":[...]}` 로 묶음
- `_split_by_connectors()` + `_WORKFLOW_CONNECTORS` 정규식 — 한국어 연결어 패턴 탐지
- **중요**: 분할을 먼저 시도 후 단일 명령 폴백 (로컬 폴백이 전체 문장을 단일 intent 로 탐욕 매칭하는 문제 회피)
- SYSTEM_PROMPT 에 `workflow` 스키마 추가 — LLM 도 복합 명령을 workflow 로 반환 가능
- `_validate_by_intent()` 에 workflow 브랜치 — 각 step 을 재귀 검증 (중첩 workflow 거부)
- `editor_engine.run_pipeline(steps)` — 각 단계의 출력물을 다음 단계의 `input_video` 로 체이닝 (단, `input_videos` 리스트는 원본 유지 — concat/transition 다중 입력 보존)
- `run_from_json({"intent":"workflow",...})` 는 `run_pipeline(steps)` 호출로 라우팅
- `test_full.py` 가 workflow intent 감지 시 자동으로 `run_pipeline` 로 실행
- 단일 명령도 `{"intent":"workflow","steps":[<single>]}` 로 승격해 인터페이스 일관성 확보
- 테스트: `test_workflow.py` (4개 시나리오: 자르기+배속 / 배속+자르기 / 3단계 / 단일→승격) 모두 통과

### [완료] 챕터 10 — ai_parser 다중 intent 확장
자연어 → 단일 오버레이만 이해하던 파서를 **7가지 intent** 분류기로 확장.
- intent: `overlay` / `trim` / `speed` / `concat` / `transition` / `subtitle` / `audio`
- `ai_parser.SYSTEM_PROMPT` 재설계 — LLM이 의도 먼저 판단 후 해당 스키마 JSON 생성
- `_validate_by_intent()` 헬퍼로 intent별 필수 필드 검증 + 기본값 보정
- `providers/local.py` 로컬 폴백 확장: AI 없어도 `trim` / `speed` / `concat` / `overlay` 처리
  - `_extract_speed()`: "2배속", "슬로모션", "절반속도" 등 키워드 → float
  - `_extract_all_videos()`: .mp4 파일명 여러 개 순서대로 추출
  - intent 결정 키워드: `_INTENT_TRIM` / `_INTENT_CONCAT` / `_INTENT_SPEED_KW`
- `test_full.py` 범용 파이프라인으로 재작성: intent별 경로 보정 + `run_from_json` 호출
- 파서 반환값이 그대로 `editor_engine.run_from_json`에 들어가 자동 라우팅
- 테스트: `test_parser.py` (기존 8 + 신규 7 = 15 케이스 전체 PASS), 자연어 3종 end-to-end(잘라줘/2배속/슬로모션) 모두 영상 생성 성공

### [완료] 챕터 9 — 전환 효과 (editor_engine.apply_transition)
영상 사이에 xfade 기반 전환 효과를 넣어 자연스럽게 이어붙임.
- 핵심 함수: `apply_transition(config: dict) -> str`
- config 키: `input_videos` (리스트, 최소 2개), `transition` (fade/dissolve/wipeleft/slideright/circleopen 등 29종), `duration` (기본 1.0초), `output_name` (선택)
- `_get_video_duration()` 헬퍼로 ffprobe 없이 `ffmpeg -i` stderr에서 길이 추출
- 비디오 `xfade` + 오디오 `acrossfade` 동시 적용 → 화면·소리가 같이 블렌드
- 입력을 1280x720 / 30fps / 44.1kHz stereo 로 먼저 정규화해 xfade 안정성 확보
- 누적 offset 계산: `offset_i = Σ(0..i-1) L - (i)*duration`
- `run_from_json()` 이 `input_videos` + `transition` 조합 감지 시 자동 라우팅 (concat보다 우선)
- 출력 파일명: `transition_{name}_{N}videos.mp4` 또는 `output_name` 지정값
- 테스트: `test_transition.py` (5개 시나리오: fade / wipeleft / circleopen / dissolve 긴 전환 / slidedown) 모두 통과

### [완료] 챕터 8 — 속도 조절 (editor_engine.change_speed)
영상 재생 속도를 변경 (배속·슬로모션).
- 핵심 함수: `change_speed(config: dict) -> str`
- config 키: `input_video`, `speed` (0.25~4.0), `keep_audio` (기본 True), `output_name` (선택)
- 비디오: `setpts=PTS/speed` 로 프레임 재타이밍
- 오디오: `atempo` 체인 — 한 번에 0.5~2.0만 지원하므로 범위 벗어나면 자동 합성 (예: 4.0x → atempo=2.0,atempo=2.0)
- 오디오 피치(음 높이) 보존 — 빠르게 해도 목소리 톤 그대로
- `keep_audio=False`: 오디오 제거 (타임랩스·무음 클립 용도)
- `run_from_json()` 이 `speed` 키 감지 시 자동 라우팅
- 출력 파일명: `{stem}_speed_{N}x.mp4` 또는 `output_name` 지정값
- 테스트: `test_speed.py` (5개 시나리오: 2x / 4x 체인 / 0.5x / 0.25x 체인 / 3x 무음) 모두 통과
- 출력 파일 크기가 배속과 반비례하는 것을 확인 (2x→10MB, 0.25x→34MB)

### [완료] 챕터 7 — 영상 합치기 (editor_engine.concat_videos)
여러 영상을 순서대로 이어붙여 하나의 파일로 저장.
- 핵심 함수: `concat_videos(config: dict) -> str`
- config 키: `input_videos` (리스트, 최소 2개), `precise` (기본 False), `output_name` (선택)
- `precise=False`: FFmpeg concat demuxer + `-c copy` → 초고속 (같은 코덱 필요)
- `precise=True`: concat filter로 해상도(1280x720)·오디오(44100Hz stereo) 정규화 후 재인코딩 — 해상도·코덱 달라도 OK
- `run_from_json()` 이 `input_videos` 키 감지 시 자동 라우팅 (최우선)
- 출력 파일명: `concat_{N}videos.mp4` 또는 `output_name` 지정값
- 테스트: `test_concat.py` (4개 시나리오: 2클립 고속 / 3클립 고속 / 순서변경 / 재인코딩) 모두 통과
- 테스트는 sample.mp4를 trim해 3개 클립(`test_assets/_concat_clips/`)을 만들고 재사용

### [완료] 챕터 6 — 영상 구간 자르기 (editor_engine.trim_video)
영상에서 특정 구간만 잘라내 새 파일로 저장.
- 핵심 함수: `trim_video(config: dict) -> str`
- config 키: `input_video`, `start_sec`, `end_sec`, `precise` (기본 True), `output_name` (선택)
- `precise=True`: `-i` 뒤 `-ss` + libx264 재인코딩 → 프레임 정확
- `precise=False`: `-i` 앞 `-ss` + `-c copy` → 초고속, 키프레임 단위
- `run_from_json()` 이 `start_sec`+`end_sec`만 있으면(다른 키 없음) 자동 라우팅
- 출력 파일명: `{stem}_trim_{start}s_{end}s.mp4` 또는 `output_name` 지정값
- 테스트: `test_trim.py` (4개 시나리오: 정확/고속/긴 구간/짧은 하이라이트) 모두 통과

### [완료] 챕터 5-A — 텍스트 자막 오버레이 (editor_engine.add_subtitle)
영상에 텍스트 자막을 특정 구간·위치에 표시.
- 핵심 함수: `add_subtitle(config: dict) -> str`
- FFmpeg `drawtext` 필터 사용 (단일/다중 자막 모두 지원)
- Windows 한글 폰트 자동 탐색 (맑은 고딕 → 굴림 → 바탕 → 나눔고딕 순)
- 프로젝트 루트 `fonts/` 폴더에 폰트 파일을 떨어뜨리면 시스템 폰트보다 우선 사용
- 위치: `top` / `center` / `bottom` (가로는 중앙 고정)
- 옵션: `font_size` (8~300), `color` (FFmpeg 색상명 또는 #RRGGBB), `font_path` (개별 override)
- 텍스트를 임시 파일로 저장 후 `textfile=` 옵션으로 전달 → 이스케이프/한글 문제 회피
- `run_from_json()` 이 `subtitles` 또는 `text` 키 감지 시 자동 라우팅
- 테스트: `test_subtitle.py` (4개 시나리오 검증 완료)

---

## 폴더 구조

```
바이브편집/
├── CLAUDE.md                  ← 이 파일 (새 세션 시작 시 먼저 읽기)
├── editor_engine.py           # 챕터 1·4·5-A·5-B·6·7·8·9·11 — FFmpeg 엔진 (+ 워크플로우 체이닝)
├── ai_parser.py               # 챕터 3·10 — 프로바이더 체인 + 7가지 intent 분류
├── app_ui.py                  # 챕터 12~17 + 21-A — 멀티모드(AI/타임라인) UI 셸
├── triggers.json              # 챕터 16-A·16-B — 키워드/명령어/핫키 저장소
├── preview_server.py          # 실시간 미리보기 웹 서버 (포트 8765)
├── providers/                 # 챕터 3 — 멀티 AI 프로바이더 패키지
│   ├── __init__.py            #   레지스트리 + build_provider_chain()
│   ├── base.py                #   AIProvider 추상 클래스
│   ├── _openai_compat.py      #   OpenAI 호환 API 공통 베이스
│   ├── gemini.py              #   Google Gemini
│   ├── openai.py              #   OpenAI GPT
│   ├── grok.py                #   xAI Grok
│   ├── mistral.py             #   Mistral AI
│   └── local.py               #   정규식 기반 오프라인 폴백
├── test.py                    # editor_engine 단위 테스트
├── test_parser.py             # ai_parser 단위 테스트 (8개 케이스)
├── test_full.py               # 자연어 → 영상 통합 파이프라인 테스트
├── test_providers.py          # 프로바이더 설정·응답 진단 도구
├── test_multi.py              # 챕터 4 — 다중 오버레이 시나리오 테스트
├── test_subtitle.py           # 챕터 5-A — 자막 시나리오 테스트
├── test_audio.py              # 챕터 5-B — 배경 오디오 시나리오 테스트
├── test_trim.py               # 챕터 6 — 영상 구간 자르기 시나리오 테스트
├── test_concat.py             # 챕터 7 — 영상 합치기 시나리오 테스트
├── test_speed.py              # 챕터 8 — 속도 조절 시나리오 테스트
├── test_transition.py         # 챕터 9 — 전환 효과 시나리오 테스트
├── test_workflow.py           # 챕터 11 — 워크플로우 체이닝 시나리오 테스트
├── HARNESS.py                 # 테스트 자동화 하네스 (전체 일괄 실행)
├── WIKI.md                    # 파일별 API 레퍼런스 (에이전트용)
├── config.json                # 멀티 프로바이더 API 키 설정
├── .claude/
│   └── launch.json            # 실행 진입점 목록 (미리보기 서버 포함)
├── ffmpeg/                    # 내장 FFmpeg 바이너리
├── fonts/                     # (선택) 커스텀 폰트 번들 - 자막에서 우선 사용
├── output/                    # 생성된 결과 영상
├── temp/                      # FFmpeg 임시 파일
└── test_assets/
    ├── sample.mp4             # 테스트용 원본 영상
    ├── logo.png               # 테스트용 오버레이 이미지
    └── bgm_test.mp3           # 테스트용 배경음 (30초 톤 믹스)
```

---

## 다음 목표 — 챕터 12~20 로드맵 (확정)

챕터 1~11 완료. **엔진 9기능 + 자연어 파서 7 intent + 워크플로우 체이닝**까지 연결됨.
이후는 **데스크톱 앱(.exe) 배포**까지 가는 경로로 로드맵 확정:

| 챕터 | 제목           | 목표 |
|------|----------------|------|
| 12   | 기본 UI 창     | 데스크톱 GUI 셸 — 메인 윈도우, 영상 미리보기 영역, 명령 입력창 |
| 13   | 백엔드 연결    | UI ↔ ai_parser / editor_engine 연동, 비동기 실행 / 진행 표시 |
| 14   | 드래그앤드롭   | 영상·이미지·오디오 파일을 창에 드롭해 자동 등록 |
| 15   | 타임라인       | 편집 결과를 시각적 타임라인으로 표시, 단계별 미리보기 |
| 16   | 트리거 시스템  | 키워드·핫키·이벤트로 편집 자동 실행 |
| 17   | API 키 설정 UI | 멀티 프로바이더(`config.json`) 를 설정 창에서 관리 |
| 18   | 라이선스 이식  | 기존 라이선스 시스템을 프로젝트에 이식 / 적용 |
| 19   | .exe 패키징    | PyInstaller 등으로 단일 실행 파일 빌드, FFmpeg·fonts 번들링 |
| 20   | 최종 테스트    | end-to-end 시나리오 검증, 배포본 QA |
| 21   | 타임라인 편집 모드 | 캡컷식 비선형 편집(미디어 라이브러리+프리뷰+타임라인 트랙) — A/B/C/D 로 분할 |

### 챕터 진행 루틴 (고정)
1. 챕터 하나 구현
2. `python HARNESS.py` 실행해서 확인
3. `graphify update .` 로 그래프 갱신
4. 다음 챕터로 이동

천천히, 루틴을 지키면서 간다.

---

## 새 세션 작업 방식

1. 이 `CLAUDE.md` 를 가장 먼저 읽고 현재 프로젝트 상태를 파악한다.
2. `memory/project_vibe_edit.md` 에 더 상세한 진행 기록이 있으므로 필요 시 함께 참조한다.
3. 챕터 진행 방향은 사용자가 결정한다 — 임의로 새 챕터를 시작하지 말고 사용자 지시를 기다린다.
4. 파일 수정·생성·삭제·스크립트 실행은 전역 CLAUDE.md 규칙(`C:\Users\babon\.claude\CLAUDE.md`)에 따라 자동 진행한다.
5. 미리보기 서버(`preview_server.py`, 포트 8765)가 켜져 있으면 작업 결과를 브라우저에서 즉시 확인 가능하다.
6. 작업 도중 사용자 동의·선택이 필요할 때는 전역 규칙에 따라 알림음을 울린 뒤 질문한다.

## graphify

This project has a graphify knowledge graph at graphify-out/.

Rules:
- Before answering architecture or codebase questions, read graphify-out/GRAPH_REPORT.md for god nodes and community structure
- If graphify-out/wiki/index.md exists, navigate it instead of reading raw files
- After modifying code files in this session, run `graphify update .` to keep the graph current (AST-only, no API cost)
