# vibe-edit (바이브편집)

> ⚠️ **개인 학습 프로젝트 — 운영 중단 (Archived)**
> 챕터 1~21 까지 진행한 뒤 봉인했습니다. 코드와 진행 기록은 학습 자료로 보존되어 있으며, 추가 개발은 진행하지 않습니다.

---

## 개요

**AI 자연어 명령 기반 영상 편집툴.**
사용자가 한국어·영어 자연어로 명령하면, 멀티 LLM 파이프라인이 명령을 분석해 FFmpeg 기반 영상 편집을 자동 수행합니다.

- 자연어 → JSON 명령 변환 (Gemini / OpenAI / Grok / Mistral + 로컬 폴백)
- 영상 편집 엔진: 오버레이·자막·배경음·자르기·합치기·속도조절·전환효과·워크플로우 체이닝
- customtkinter 기반 GUI (드래그앤드롭·타임라인·트리거·핫키·프리뷰 재생)
- PyInstaller .exe 패키징 (FFmpeg·폰트 번들)

---

## 기술 스택

- Python 3.x
- FFmpeg (번들)
- customtkinter (UI)
- ffpyplayer (프리뷰 재생)
- Pillow (썸네일)
- tkinterdnd2 (드래그앤드롭)
- keyboard (전역 핫키)
- PyInstaller (.exe 빌드)

---

## 진행 챕터 (1~21)

| 챕터 | 내용 |
|------|------|
| 1 | FFmpeg 기반 이미지 오버레이 엔진 |
| 2 | 자연어 → JSON 파서 |
| 3 | 멀티 AI 프로바이더 (플러그인 구조) |
| 4 | 다중 오버레이 |
| 5-A | 텍스트 자막 |
| 5-B | 배경 오디오 |
| 6 | 영상 구간 자르기 |
| 7 | 영상 합치기 |
| 8 | 속도 조절 |
| 9 | 전환 효과 (xfade) |
| 10 | 다중 intent 파서 |
| 11 | 워크플로우 체이닝 |
| 12~17 | UI 셸 / 백엔드 연결 / 드래그앤드롭 / 타임라인 / 트리거 / API 키 설정 |
| 19 | PyInstaller .exe 패키징 |
| 21 | 비선형 타임라인 편집 (썸네일·재생·드래그 리사이즈) |

> 상세 진행 기록은 [`CLAUDE.md`](CLAUDE.md) 참조.

---

## 실행 환경 준비 (직접 받아야 하는 파일)

저장소 크기 절감을 위해 일부 바이너리·테스트 영상은 제외했습니다.

### 1. FFmpeg 바이너리
- `ffmpeg/ffmpeg.exe` (Windows 빌드) 를 직접 받아 `ffmpeg/` 폴더에 배치
- 공식: https://www.gyan.dev/ffmpeg/builds/ (essentials 빌드 권장)

### 2. 테스트 영상 (선택)
- `test_assets/sample.mp4` 는 개인 보유 영상이므로 미포함
- 임의의 .mp4 파일을 `test_assets/sample.mp4` 로 배치하면 모든 테스트 동작

### 3. API 키 설정 (선택)
- `config.json` 도 미포함
- 앱 실행 후 `⚙ 설정` 버튼에서 GUI로 입력 가능 (Gemini / OpenAI / Grok / Mistral)
- 키 없이도 로컬 정규식 폴백으로 기본 기능 동작

---

## 실행 방법

```bash
pip install customtkinter Pillow tkinterdnd2 ffpyplayer keyboard
python app_ui.py
```

빌드:
```bash
build_exe.bat
```

---

## 라이선스

MIT License (LICENSE 참조)

---

## 회고 — 왜 중단했나

CapCut·Premiere 같은 성숙한 영상편집툴과 직접 경쟁하는 솔로 개발은 ROI 가 맞지 않다고 판단하여 운영을 중단했습니다.

다만 본 프로젝트를 통해 학습한 내용은 다음 프로젝트로 이어집니다:
- FFmpeg 명령어 체이닝 / filter_complex 활용
- 멀티 LLM 프로바이더 추상화 패턴
- customtkinter / PyInstaller 배포 워크플로우
- 자연어 → JSON → 실행 파이프라인 설계

다음 방향은 *영상 편집 자체* 가 아닌 **콘텐츠 운영·SEO·마케팅 자동화 AI 에이전트** 입니다.
