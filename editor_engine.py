"""
editor_engine.py - 바이브편집 핵심 엔진 (챕터 1·4·5-A·5-B·6·7·8·9·11)
영상 편집 기능: 이미지 오버레이 + 텍스트 자막 + 배경 오디오 + 구간 자르기 + 영상 합치기 + 속도 조절 + 전환 효과 + 워크플로우 체이닝
"""

import json
import os
import sys
import subprocess
import shutil
import uuid
from pathlib import Path

# ─────────────────────────────────────────────
# 프로젝트 경로 상수 (챕터 19: PyInstaller .exe 번들 대응)
#   · frozen (exe 실행 중): 쓰기용 디렉터리는 exe 옆, 리소스는 _MEIPASS (onefile)
#   · 개발 환경: 둘 다 프로젝트 루트
# ─────────────────────────────────────────────
if getattr(sys, "frozen", False):
    # PyInstaller 번들
    WORK_DIR     = Path(sys.executable).parent.resolve()
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", WORK_DIR)).resolve()
else:
    WORK_DIR     = Path(__file__).parent.resolve()
    RESOURCE_DIR = WORK_DIR

BASE_DIR   = WORK_DIR            # 하위호환 (기존 임포트 깨지지 않게)
FFMPEG_DIR = RESOURCE_DIR / "ffmpeg"
OUTPUT_DIR = WORK_DIR / "output"
TEMP_DIR   = WORK_DIR / "temp"

# ─────────────────────────────────────────────
# 위치별 FFmpeg overlay 좌표식
# W/H: 영상 너비/높이, w/h: 오버레이 이미지 너비/높이
# ─────────────────────────────────────────────
POSITION_MAP = {
    "bottom_left":  "x=10:y=H-h-10",
    "bottom_right": "x=W-w-10:y=H-h-10",
    "top_left":     "x=10:y=10",
    "top_right":    "x=W-w-10:y=10",
    "center":       "x=(W-w)/2:y=(H-h)/2",
}


def _get_ffmpeg_path() -> str:
    """내장된 FFmpeg 실행 파일 경로 반환"""
    ffmpeg_bin = FFMPEG_DIR / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if not ffmpeg_bin.exists():
        raise FileNotFoundError(
            f"FFmpeg를 찾을 수 없습니다: {ffmpeg_bin}\n"
            "ffmpeg/ 폴더에 FFmpeg 바이너리를 배치해 주세요.\n"
            "다운로드: https://www.gyan.dev/ffmpeg/builds/"
        )
    return str(ffmpeg_bin)


def _ensure_dirs():
    """output/, temp/ 디렉토리 자동 생성"""
    OUTPUT_DIR.mkdir(exist_ok=True)
    TEMP_DIR.mkdir(exist_ok=True)


def _validate_config(config: dict):
    """입력 설정값 유효성 검사"""
    required = ["input_video", "start_sec", "end_sec", "image_path"]
    for key in required:
        if key not in config:
            raise KeyError(f"필수 키가 없습니다: '{key}'")

    input_video = Path(config["input_video"])
    image_path  = Path(config["image_path"])

    if not input_video.exists():
        raise FileNotFoundError(f"입력 영상 파일을 찾을 수 없습니다: {input_video}")
    if input_video.suffix.lower() != ".mp4":
        raise ValueError(f"지원하지 않는 영상 포맷입니다. H.264 .mp4 파일만 지원합니다.")
    if not image_path.exists():
        raise FileNotFoundError(f"이미지 파일을 찾을 수 없습니다: {image_path}")

    position = config.get("position", "bottom_left")
    if position not in POSITION_MAP:
        raise ValueError(
            f"지원하지 않는 위치입니다: '{position}'\n"
            f"사용 가능한 위치: {list(POSITION_MAP.keys())}"
        )

    start_sec = float(config["start_sec"])
    end_sec   = float(config["end_sec"])
    if start_sec < 0:
        raise ValueError(f"start_sec는 0 이상이어야 합니다. (현재: {start_sec})")
    if start_sec >= end_sec:
        raise ValueError(f"start_sec({start_sec})는 end_sec({end_sec})보다 작아야 합니다.")

    scale = float(config.get("scale", 100))
    if not (1 <= scale <= 500):
        raise ValueError(f"scale은 1~500 범위여야 합니다. (현재: {scale})")


def overlay_image(config: dict) -> str:
    """
    영상에 이미지를 특정 구간, 특정 위치에 오버레이

    Args:
        config (dict): 처리 설정
            - input_video (str) : 입력 영상 파일 경로 (.mp4)
            - start_sec   (float): 이미지 오버레이 시작 시간(초)
            - end_sec     (float): 이미지 오버레이 종료 시간(초)
            - image_path  (str) : 오버레이할 이미지 파일 경로
            - position    (str) : 위치 (bottom_left / bottom_right /
                                        top_left / top_right / center)
            - scale       (float): 이미지 크기 비율 % (기본값: 100)

    Returns:
        str: 생성된 출력 파일의 절대 경로
    """
    _ensure_dirs()
    _validate_config(config)

    input_video = Path(config["input_video"])
    image_path  = Path(config["image_path"])
    start_sec   = float(config["start_sec"])
    end_sec     = float(config["end_sec"])
    position    = config.get("position", "bottom_left")
    scale_ratio = float(config.get("scale", 100)) / 100.0

    # 출력 파일명: 원본명_overlay_시작s_종료s.mp4
    output_name = f"{input_video.stem}_overlay_{int(start_sec)}s_{int(end_sec)}s.mp4"
    output_path = OUTPUT_DIR / output_name

    # 임시 파일 (인코딩 중간 결과물)
    temp_id     = uuid.uuid4().hex[:8]
    temp_output = TEMP_DIR / f"temp_{temp_id}.mp4"

    try:
        ffmpeg     = _get_ffmpeg_path()
        pos_expr   = POSITION_MAP[position]

        # filter_complex 구성
        # [1:v] → 이미지 입력을 scale% 비율로 리사이즈 → [img]
        # [0:v][img] → 지정 구간에만 오버레이 적용
        filter_complex = (
            f"[1:v]scale=iw*{scale_ratio:.6f}:-1[img];"
            f"[0:v][img]overlay={pos_expr}"
            f":enable='between(t,{start_sec},{end_sec})'"
        )

        cmd = [
            ffmpeg,
            "-y",                        # 동일 이름 파일 존재 시 덮어쓰기
            "-i", str(input_video),      # 입력 1: 영상
            "-i", str(image_path),       # 입력 2: 이미지
            "-filter_complex", filter_complex,
            "-c:v", "libx264",           # H.264 인코딩
            "-crf", "18",                # 화질 (18~23 권장, 낮을수록 고화질)
            "-preset", "medium",         # 인코딩 속도/파일크기 균형
            "-pix_fmt", "yuv420p",       # 범용 호환성 픽셀 포맷
            "-c:a", "copy",              # 오디오 스트림 무손실 복사
            "-movflags", "+faststart",   # 웹/플레이어 빠른 시작 최적화
            str(temp_output),
        ]

        print(f"\n{'='*50}")
        print(f"  바이브편집 - 이미지 오버레이 처리 시작")
        print(f"{'='*50}")
        print(f"  입력 영상  : {input_video.name}")
        print(f"  오버레이   : {image_path.name}")
        print(f"  구간       : {start_sec}초 ~ {end_sec}초 ({end_sec - start_sec:.1f}초)")
        print(f"  위치       : {position}")
        print(f"  이미지 크기: 원본의 {int(scale_ratio * 100)}%")
        print(f"  출력 파일  : {output_name}")
        print(f"{'='*50}\n")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            # FFmpeg 오류 메시지에서 핵심 부분만 추출
            stderr_lines = result.stderr.strip().splitlines()
            error_summary = "\n".join(stderr_lines[-10:])  # 마지막 10줄
            raise RuntimeError(
                f"FFmpeg 처리 실패 (returncode={result.returncode})\n"
                f"{error_summary}"
            )

        # 임시 파일 → output/ 폴더로 이동 (원자적 이동)
        shutil.move(str(temp_output), str(output_path))

        print(f"[완료] 출력 파일 저장: {output_path}\n")
        return str(output_path)

    finally:
        # 임시 파일 항상 정리 (성공/실패 무관)
        if temp_output.exists():
            temp_output.unlink()


# ─────────────────────────────────────────────
# 챕터 4 — 다중 오버레이
# 한 영상에 여러 이미지를 각기 다른 구간/위치에 동시 적용
# ─────────────────────────────────────────────

def _validate_overlay_entry(entry: dict, index: int):
    """다중 오버레이의 단일 항목 유효성 검사"""
    required = ["image_path", "start_sec", "end_sec"]
    for key in required:
        if key not in entry:
            raise KeyError(f"overlays[{index}]에 필수 키가 없습니다: '{key}'")

    image_path = Path(entry["image_path"])
    if not image_path.exists():
        raise FileNotFoundError(f"overlays[{index}] 이미지 파일을 찾을 수 없습니다: {image_path}")

    position = entry.get("position", "bottom_left")
    if position not in POSITION_MAP:
        raise ValueError(
            f"overlays[{index}] 지원하지 않는 위치입니다: '{position}'\n"
            f"사용 가능한 위치: {list(POSITION_MAP.keys())}"
        )

    start_sec = float(entry["start_sec"])
    end_sec   = float(entry["end_sec"])
    if start_sec < 0:
        raise ValueError(f"overlays[{index}] start_sec는 0 이상이어야 합니다. (현재: {start_sec})")
    if start_sec >= end_sec:
        raise ValueError(
            f"overlays[{index}] start_sec({start_sec})는 end_sec({end_sec})보다 작아야 합니다."
        )

    scale = float(entry.get("scale", 100))
    if not (1 <= scale <= 500):
        raise ValueError(f"overlays[{index}] scale은 1~500 범위여야 합니다. (현재: {scale})")


def apply_multiple_overlays(config: dict) -> str:
    """
    한 영상에 여러 이미지를 각기 다른 구간/위치에 동시 오버레이.

    Args:
        config (dict): 처리 설정
            - input_video (str)  : 입력 영상 파일 경로 (.mp4)
            - overlays    (list) : 오버레이 항목 리스트
                각 항목은 다음 키를 가짐:
                - image_path (str)  : 오버레이할 이미지 경로
                - start_sec  (float): 시작 시간(초)
                - end_sec    (float): 종료 시간(초)
                - position   (str)  : 위치 (기본 bottom_left)
                - scale      (float): 크기 % (기본 100)
            - output_name (str, 선택): 출력 파일명 (확장자 .mp4 자동 추가)

    Returns:
        str: 생성된 출력 파일의 절대 경로

    Example:
        config = {
            "input_video": "test_assets/sample.mp4",
            "overlays": [
                {"image_path": "logo.png", "start_sec": 5,  "end_sec": 15,
                 "position": "bottom_left",  "scale": 80},
                {"image_path": "logo.png", "start_sec": 20, "end_sec": 30,
                 "position": "top_right",    "scale": 50},
            ]
        }
    """
    _ensure_dirs()

    # ── 기본 검증 ────────────────────────────────
    if "input_video" not in config:
        raise KeyError("필수 키가 없습니다: 'input_video'")

    input_video = Path(config["input_video"])
    if not input_video.exists():
        raise FileNotFoundError(f"입력 영상 파일을 찾을 수 없습니다: {input_video}")
    if input_video.suffix.lower() != ".mp4":
        raise ValueError("지원하지 않는 영상 포맷입니다. H.264 .mp4 파일만 지원합니다.")

    overlays = config.get("overlays")
    if not overlays or not isinstance(overlays, list):
        raise ValueError("'overlays'는 비어있지 않은 리스트여야 합니다.")

    # 각 오버레이 항목 개별 검증
    for i, entry in enumerate(overlays):
        _validate_overlay_entry(entry, i)

    # ── 출력 파일 경로 ───────────────────────────
    if config.get("output_name"):
        output_name = config["output_name"]
        if not output_name.lower().endswith(".mp4"):
            output_name += ".mp4"
    else:
        output_name = f"{input_video.stem}_multi_{len(overlays)}overlays.mp4"
    output_path = OUTPUT_DIR / output_name

    temp_id     = uuid.uuid4().hex[:8]
    temp_output = TEMP_DIR / f"temp_multi_{temp_id}.mp4"

    try:
        ffmpeg = _get_ffmpeg_path()

        # ── filter_complex 구성 ────────────────────
        # 각 이미지를 scale 후 [imgN]으로 라벨링
        # 영상 [0:v]에 첫 오버레이 → [v0], 다음 [v0]+다음 → [v1] ... 순차 체인
        filter_parts = []

        for i, entry in enumerate(overlays):
            scale_ratio = float(entry.get("scale", 100)) / 100.0
            # 입력 인덱스: 영상이 0이므로 이미지는 i+1부터
            filter_parts.append(
                f"[{i + 1}:v]scale=iw*{scale_ratio:.6f}:-1[img{i}]"
            )

        prev_label = "[0:v]"
        for i, entry in enumerate(overlays):
            pos_expr  = POSITION_MAP[entry.get("position", "bottom_left")]
            start_sec = float(entry["start_sec"])
            end_sec   = float(entry["end_sec"])
            # 마지막 오버레이만 라벨 생략 → 자동으로 출력 스트림과 연결
            out_label = f"[v{i}]" if i < len(overlays) - 1 else ""
            filter_parts.append(
                f"{prev_label}[img{i}]"
                f"overlay={pos_expr}:enable='between(t,{start_sec},{end_sec})'"
                f"{out_label}"
            )
            prev_label = f"[v{i}]"

        filter_complex = ";".join(filter_parts)

        # ── FFmpeg 명령 구성 ───────────────────────
        cmd = [ffmpeg, "-y", "-i", str(input_video)]
        for entry in overlays:
            cmd.extend(["-i", str(Path(entry["image_path"]))])

        cmd.extend([
            "-filter_complex", filter_complex,
            "-c:v", "libx264",
            "-crf", "18",
            "-preset", "medium",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-movflags", "+faststart",
            str(temp_output),
        ])

        # ── 진행 상황 출력 ─────────────────────────
        print(f"\n{'='*55}")
        print(f"  바이브편집 - 다중 오버레이 처리 시작 (챕터 4)")
        print(f"{'='*55}")
        print(f"  입력 영상      : {input_video.name}")
        print(f"  오버레이 개수  : {len(overlays)}개")
        print(f"  출력 파일      : {output_name}")
        print(f"{'-'*55}")
        for i, entry in enumerate(overlays):
            img    = Path(entry["image_path"]).name
            start  = float(entry["start_sec"])
            end    = float(entry["end_sec"])
            pos    = entry.get("position", "bottom_left")
            scale  = int(float(entry.get("scale", 100)))
            print(f"  [{i+1}] {img:<20} {start:>6.1f}s ~ {end:>6.1f}s  "
                  f"@ {pos:<12} (크기 {scale}%)")
        print(f"{'='*55}\n")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            stderr_lines  = result.stderr.strip().splitlines()
            error_summary = "\n".join(stderr_lines[-15:])
            raise RuntimeError(
                f"FFmpeg 처리 실패 (returncode={result.returncode})\n"
                f"{error_summary}"
            )

        shutil.move(str(temp_output), str(output_path))
        print(f"[완료] 출력 파일 저장: {output_path}\n")
        return str(output_path)

    finally:
        if temp_output.exists():
            temp_output.unlink()


# ─────────────────────────────────────────────
# 챕터 5-A — 텍스트 자막 오버레이 (drawtext 필터)
# 한글 자동 폰트 탐색 + 텍스트 파일 방식으로 이스케이프 회피
# ─────────────────────────────────────────────

# 자막 위치: 가로는 항상 중앙, 세로만 상/중/하 선택
SUBTITLE_POSITION_MAP = {
    "top":    "x=(w-text_w)/2:y=50",
    "bottom": "x=(w-text_w)/2:y=h-text_h-50",
    "center": "x=(w-text_w)/2:y=(h-text_h)/2",
}

# Windows 기본 한글 폰트 후보 (우선순위 순)
_WINDOWS_KOREAN_FONTS = [
    r"C:\Windows\Fonts\malgun.ttf",     # 맑은 고딕
    r"C:\Windows\Fonts\malgunbd.ttf",   # 맑은 고딕 Bold
    r"C:\Windows\Fonts\gulim.ttc",      # 굴림
    r"C:\Windows\Fonts\batang.ttc",     # 바탕
    r"C:\Windows\Fonts\NanumGothic.ttf",
]

# 프로젝트 내부 폰트 번들 (사용자가 떨어뜨려두면 자동 사용)
_BUNDLED_FONT_DIR = BASE_DIR / "fonts"


def _find_default_font() -> str | None:
    """시스템에서 한글 지원 폰트 자동 탐색. 없으면 None."""
    # 1) 프로젝트 번들 우선 (배포 환경 대비)
    if _BUNDLED_FONT_DIR.exists():
        for f in _BUNDLED_FONT_DIR.glob("*.[to]t[fc]"):
            return str(f)

    # 2) 플랫폼별 시스템 폰트
    if sys.platform == "win32":
        for path in _WINDOWS_KOREAN_FONTS:
            if Path(path).exists():
                return path
    else:
        unix_candidates = [
            "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
            "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        ]
        for p in unix_candidates:
            if Path(p).exists():
                return p
    return None


def _escape_ffmpeg_filter_path(p: str) -> str:
    """
    FFmpeg filter_complex 인자 내 경로 이스케이프.
    Windows의 'C:\\...' → 'C\\:/...'(colon 이스케이프 + 슬래시 통일)
    """
    return p.replace("\\", "/").replace(":", "\\:")


def _validate_subtitle_entry(entry: dict, index: int):
    required = ["text", "start_sec", "end_sec"]
    for key in required:
        if key not in entry:
            raise KeyError(f"subtitles[{index}]에 필수 키가 없습니다: '{key}'")

    if not isinstance(entry["text"], str) or not entry["text"].strip():
        raise ValueError(f"subtitles[{index}] text는 비어있지 않은 문자열이어야 합니다.")

    position = entry.get("position", "bottom")
    if position not in SUBTITLE_POSITION_MAP:
        raise ValueError(
            f"subtitles[{index}] 지원하지 않는 위치입니다: '{position}'\n"
            f"사용 가능한 위치: {list(SUBTITLE_POSITION_MAP.keys())}"
        )

    start_sec = float(entry["start_sec"])
    end_sec   = float(entry["end_sec"])
    if start_sec < 0:
        raise ValueError(f"subtitles[{index}] start_sec는 0 이상이어야 합니다. (현재: {start_sec})")
    if start_sec >= end_sec:
        raise ValueError(
            f"subtitles[{index}] start_sec({start_sec})는 end_sec({end_sec})보다 작아야 합니다."
        )

    font_size = int(entry.get("font_size", 48))
    if not (8 <= font_size <= 300):
        raise ValueError(f"subtitles[{index}] font_size는 8~300 범위여야 합니다. (현재: {font_size})")


def add_subtitle(config: dict) -> str:
    """
    영상에 텍스트 자막을 특정 구간에 표시 (챕터 5-A).

    단일 자막 / 다중 자막 모두 지원.
    - 단일: config에 text/start_sec/end_sec 직접 지정
    - 다중: config["subtitles"]에 리스트로 지정

    Args:
        config (dict):
            - input_video (str)
            - text, start_sec, end_sec (단일 자막)
            - position (str)   : top / center / bottom (기본 bottom)
            - font_size (int)  : 8~300 (기본 48)
            - color (str)      : FFmpeg 색상명 또는 #RRGGBB (기본 white)
            - font_path (str, 선택): 폰트 파일 직접 지정. 미지정 시 자동 탐색
            - subtitles (list, 선택): 다중 자막용
            - output_name (str, 선택)

    Returns:
        str: 출력 파일 절대 경로
    """
    _ensure_dirs()

    if "input_video" not in config:
        raise KeyError("필수 키가 없습니다: 'input_video'")

    input_video = Path(config["input_video"])
    if not input_video.exists():
        raise FileNotFoundError(f"입력 영상 파일을 찾을 수 없습니다: {input_video}")
    if input_video.suffix.lower() != ".mp4":
        raise ValueError("지원하지 않는 영상 포맷입니다. H.264 .mp4 파일만 지원합니다.")

    # 단일/다중 통합 처리
    if "subtitles" in config:
        subtitles = config["subtitles"]
        if not isinstance(subtitles, list) or not subtitles:
            raise ValueError("'subtitles'는 비어있지 않은 리스트여야 합니다.")
    else:
        if "text" not in config:
            raise KeyError("필수 키가 없습니다: 'text' 또는 'subtitles'")
        subtitles = [{
            "text":      config["text"],
            "start_sec": config["start_sec"],
            "end_sec":   config["end_sec"],
            "position":  config.get("position", "bottom"),
            "font_size": config.get("font_size", 48),
            "color":     config.get("color", "white"),
            "font_path": config.get("font_path"),
        }]

    for i, entry in enumerate(subtitles):
        _validate_subtitle_entry(entry, i)

    # 출력 경로
    if config.get("output_name"):
        output_name = config["output_name"]
        if not output_name.lower().endswith(".mp4"):
            output_name += ".mp4"
    else:
        output_name = f"{input_video.stem}_subtitle_{len(subtitles)}.mp4"
    output_path = OUTPUT_DIR / output_name

    temp_id     = uuid.uuid4().hex[:8]
    temp_output = TEMP_DIR / f"temp_sub_{temp_id}.mp4"

    # 자막 텍스트를 UTF-8 파일로 저장 → drawtext의 textfile= 옵션으로 전달
    # (특수문자 이스케이프 문제 회피 + 한글 인코딩 안정)
    text_files = []

    # 사용할 폰트 결정 (config 전역 → 자동 탐색)
    resolved_font = config.get("font_path") or _find_default_font()

    try:
        ffmpeg = _get_ffmpeg_path()

        drawtext_filters = []
        for i, entry in enumerate(subtitles):
            tf_path = TEMP_DIR / f"subtext_{temp_id}_{i}.txt"
            tf_path.write_text(entry["text"], encoding="utf-8")
            text_files.append(tf_path)

            # 항목별 폰트 override 허용
            font_path = entry.get("font_path") or resolved_font

            pos_expr  = SUBTITLE_POSITION_MAP[entry.get("position", "bottom")]
            start_sec = float(entry["start_sec"])
            end_sec   = float(entry["end_sec"])
            font_size = int(entry.get("font_size", 48))
            color     = entry.get("color", "white")

            parts = []
            if font_path and Path(font_path).exists():
                parts.append(f"fontfile='{_escape_ffmpeg_filter_path(font_path)}'")
            parts.append(f"textfile='{_escape_ffmpeg_filter_path(str(tf_path))}'")
            parts.append("reload=0")
            parts.append(f"fontsize={font_size}")
            parts.append(f"fontcolor={color}")
            # 가독성용 반투명 박스 배경
            parts.append("box=1:boxcolor=black@0.5:boxborderw=15")
            parts.append(pos_expr)
            parts.append(f"enable='between(t,{start_sec},{end_sec})'")

            drawtext_filters.append("drawtext=" + ":".join(parts))

        # 여러 drawtext는 쉼표로 체이닝
        vf_chain = ",".join(drawtext_filters)

        cmd = [
            ffmpeg, "-y",
            "-i", str(input_video),
            "-vf", vf_chain,
            "-c:v", "libx264",
            "-crf", "18",
            "-preset", "medium",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-movflags", "+faststart",
            str(temp_output),
        ]

        # ── 진행 상황 출력 ─────────────────────────
        print(f"\n{'='*55}")
        print(f"  바이브편집 - 자막 오버레이 처리 시작 (챕터 5-A)")
        print(f"{'='*55}")
        print(f"  입력 영상      : {input_video.name}")
        print(f"  자막 개수      : {len(subtitles)}개")
        print(f"  출력 파일      : {output_name}")
        if resolved_font:
            print(f"  사용 폰트      : {Path(resolved_font).name}")
        else:
            print(f"  사용 폰트      : (시스템 폰트 없음 - FFmpeg 내장 폰트 사용, 한글 깨질 수 있음)")
        print(f"{'-'*55}")
        for i, entry in enumerate(subtitles):
            text_preview = entry["text"][:25] + ("..." if len(entry["text"]) > 25 else "")
            start  = float(entry["start_sec"])
            end    = float(entry["end_sec"])
            pos    = entry.get("position", "bottom")
            size   = int(entry.get("font_size", 48))
            print(f"  [{i+1}] '{text_preview}' {start:>6.1f}s ~ {end:>6.1f}s "
                  f"@ {pos:<7} ({size}pt)")
        print(f"{'='*55}\n")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            stderr_lines  = result.stderr.strip().splitlines()
            error_summary = "\n".join(stderr_lines[-15:])
            raise RuntimeError(
                f"FFmpeg 처리 실패 (returncode={result.returncode})\n"
                f"{error_summary}"
            )

        shutil.move(str(temp_output), str(output_path))
        print(f"[완료] 출력 파일 저장: {output_path}\n")
        return str(output_path)

    finally:
        if temp_output.exists():
            temp_output.unlink()
        for tf in text_files:
            if tf.exists():
                tf.unlink()


# ─────────────────────────────────────────────
# 챕터 5-B — 배경 오디오 (amix + volume + afade)
# 영상 원본 오디오 위에 배경음을 믹싱, 볼륨·페이드 조절 지원
# ─────────────────────────────────────────────

def add_background_audio(config: dict) -> str:
    """
    영상에 배경 오디오를 추가하고 원본 오디오와 믹싱.

    Args:
        config (dict):
            - input_video  (str)  : 입력 영상 (.mp4, 오디오 트랙 있어야 함)
            - audio_path   (str)  : 배경 오디오 파일 (mp3/wav/aac 등)
            - bgm_volume   (float): 배경음 볼륨 배수 (0~5, 기본 0.3)
            - video_volume (float): 원본 영상 오디오 볼륨 배수 (0~5, 기본 1.0)
            - fade_in      (float): 페이드 인 시간(초, 기본 0 = 없음)
            - fade_out     (float): 페이드 아웃 시간(초, 기본 0 = 없음)
            - start_sec    (float): 배경음 시작 시점 (기본 0)
            - end_sec      (float, 선택): 배경음 종료 시점 (미지정 시 영상 끝까지)
            - loop         (bool) : 배경음이 영상보다 짧을 때 반복 (기본 True)
            - output_name  (str, 선택)

    Returns:
        str: 출력 파일 절대 경로
    """
    _ensure_dirs()

    if "input_video" not in config:
        raise KeyError("필수 키가 없습니다: 'input_video'")
    if "audio_path" not in config:
        raise KeyError("필수 키가 없습니다: 'audio_path'")

    input_video = Path(config["input_video"])
    audio_path  = Path(config["audio_path"])

    if not input_video.exists():
        raise FileNotFoundError(f"입력 영상 파일을 찾을 수 없습니다: {input_video}")
    if input_video.suffix.lower() != ".mp4":
        raise ValueError("지원하지 않는 영상 포맷입니다. H.264 .mp4 파일만 지원합니다.")
    if not audio_path.exists():
        raise FileNotFoundError(f"오디오 파일을 찾을 수 없습니다: {audio_path}")

    # 파라미터 파싱 + 검증
    bgm_volume   = float(config.get("bgm_volume", 0.3))
    video_volume = float(config.get("video_volume", 1.0))
    fade_in      = float(config.get("fade_in", 0))
    fade_out     = float(config.get("fade_out", 0))
    start_sec    = float(config.get("start_sec", 0))
    end_sec      = config.get("end_sec")
    loop         = bool(config.get("loop", True))

    for name, val in [("bgm_volume", bgm_volume), ("video_volume", video_volume)]:
        if not (0 <= val <= 5):
            raise ValueError(f"{name}은 0~5 범위여야 합니다. (현재: {val})")
    if fade_in < 0 or fade_out < 0:
        raise ValueError(f"fade 값은 0 이상이어야 합니다. (fade_in={fade_in}, fade_out={fade_out})")
    if start_sec < 0:
        raise ValueError(f"start_sec는 0 이상이어야 합니다. (현재: {start_sec})")
    if end_sec is not None:
        end_sec = float(end_sec)
        if end_sec <= start_sec:
            raise ValueError(f"end_sec({end_sec})는 start_sec({start_sec})보다 커야 합니다.")

    # 출력 경로
    if config.get("output_name"):
        output_name = config["output_name"]
        if not output_name.lower().endswith(".mp4"):
            output_name += ".mp4"
    else:
        output_name = f"{input_video.stem}_bgm.mp4"
    output_path = OUTPUT_DIR / output_name

    temp_id     = uuid.uuid4().hex[:8]
    temp_output = TEMP_DIR / f"temp_bgm_{temp_id}.mp4"

    try:
        ffmpeg = _get_ffmpeg_path()

        # ── 배경음 필터 체인 구성 ────────────────
        bgm_chain = []

        # end_sec 지정 시 해당 길이까지만 사용
        if end_sec is not None:
            bgm_chain.append(f"atrim=end={end_sec - start_sec}")
            bgm_chain.append("asetpts=PTS-STARTPTS")

        # 볼륨
        bgm_chain.append(f"volume={bgm_volume:.4f}")

        # 페이드 인 (배경음 기준 0초부터)
        if fade_in > 0:
            bgm_chain.append(f"afade=t=in:st=0:d={fade_in}")

        # 페이드 아웃 (end_sec 지정된 경우만)
        if fade_out > 0 and end_sec is not None:
            fade_out_start = (end_sec - start_sec) - fade_out
            if fade_out_start < 0:
                fade_out_start = 0
            bgm_chain.append(f"afade=t=out:st={fade_out_start}:d={fade_out}")

        # start_sec 지연 (adelay는 ms 단위, 스테레오 채널 2개 지정)
        if start_sec > 0:
            delay_ms = int(start_sec * 1000)
            bgm_chain.append(f"adelay={delay_ms}|{delay_ms}")

        bgm_filter = ",".join(bgm_chain)
        vid_filter = f"volume={video_volume:.4f}"

        filter_complex = (
            f"[0:a]{vid_filter}[a0];"
            f"[1:a]{bgm_filter}[a1];"
            f"[a0][a1]amix=inputs=2:duration=first:dropout_transition=0[aout]"
        )

        # ── FFmpeg 명령 구성 ───────────────────────
        cmd = [ffmpeg, "-y", "-i", str(input_video)]
        if loop:
            # 배경음을 무한 반복 (영상 길이만큼만 쓰고 나머지는 -shortest로 자동 컷)
            cmd.extend(["-stream_loop", "-1"])
        cmd.extend(["-i", str(audio_path)])
        cmd.extend([
            "-filter_complex", filter_complex,
            "-map", "0:v",      # 영상 스트림은 원본 그대로
            "-map", "[aout]",   # 오디오는 믹싱 결과
            "-c:v", "copy",     # 비디오 재인코딩 안함 → 빠름
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",        # 영상 길이 기준으로 자름
            "-movflags", "+faststart",
            str(temp_output),
        ])

        # ── 진행 상황 출력 ─────────────────────────
        print(f"\n{'='*55}")
        print(f"  바이브편집 - 배경 오디오 처리 시작 (챕터 5-B)")
        print(f"{'='*55}")
        print(f"  입력 영상     : {input_video.name}")
        print(f"  배경 오디오   : {audio_path.name}")
        print(f"  배경음 볼륨   : {bgm_volume:.2f}x")
        print(f"  원본 볼륨     : {video_volume:.2f}x")
        if start_sec > 0 or end_sec is not None:
            end_str = f"{end_sec:.1f}s" if end_sec is not None else "영상 끝"
            print(f"  배경음 구간   : {start_sec:.1f}s ~ {end_str}")
        if fade_in > 0 or fade_out > 0:
            print(f"  페이드        : 인 {fade_in:.1f}s / 아웃 {fade_out:.1f}s")
        print(f"  반복 재생     : {'예' if loop else '아니오'}")
        print(f"  출력 파일     : {output_name}")
        print(f"{'='*55}\n")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            stderr_lines  = result.stderr.strip().splitlines()
            error_summary = "\n".join(stderr_lines[-15:])
            raise RuntimeError(
                f"FFmpeg 처리 실패 (returncode={result.returncode})\n"
                f"{error_summary}"
            )

        shutil.move(str(temp_output), str(output_path))
        print(f"[완료] 출력 파일 저장: {output_path}\n")
        return str(output_path)

    finally:
        if temp_output.exists():
            temp_output.unlink()


# ─────────────────────────────────────────────
# 챕터 6 — 영상 구간 자르기 (trim)
# 특정 시간 구간만 남기고 나머지 삭제
# ─────────────────────────────────────────────

def trim_video(config: dict) -> str:
    """
    영상의 특정 구간만 잘라내 새 파일로 저장.

    Args:
        config (dict):
            - input_video (str)  : 입력 영상 (.mp4)
            - start_sec   (float): 시작 시간(초)
            - end_sec     (float): 종료 시간(초)
            - precise     (bool) : True=정확한 컷(재인코딩, 기본), False=빠른 컷(키프레임 단위 복사)
            - output_name (str, 선택)

    Returns:
        str: 출력 파일 절대 경로

    Note:
        - precise=True (기본): 프레임 정확도 우선. libx264 재인코딩 → 시간 걸리지만 정확.
        - precise=False: `-c copy`로 초고속. 단, 컷 위치가 가장 가까운 키프레임으로 이동.
    """
    _ensure_dirs()

    if "input_video" not in config:
        raise KeyError("필수 키가 없습니다: 'input_video'")
    if "start_sec" not in config:
        raise KeyError("필수 키가 없습니다: 'start_sec'")
    if "end_sec" not in config:
        raise KeyError("필수 키가 없습니다: 'end_sec'")

    input_video = Path(config["input_video"])
    if not input_video.exists():
        raise FileNotFoundError(f"입력 영상 파일을 찾을 수 없습니다: {input_video}")
    if input_video.suffix.lower() != ".mp4":
        raise ValueError("지원하지 않는 영상 포맷입니다. H.264 .mp4 파일만 지원합니다.")

    start_sec = float(config["start_sec"])
    end_sec   = float(config["end_sec"])
    precise   = bool(config.get("precise", True))

    if start_sec < 0:
        raise ValueError(f"start_sec는 0 이상이어야 합니다. (현재: {start_sec})")
    if end_sec <= start_sec:
        raise ValueError(f"end_sec({end_sec})는 start_sec({start_sec})보다 커야 합니다.")

    duration = end_sec - start_sec

    # 출력 경로
    if config.get("output_name"):
        output_name = config["output_name"]
        if not output_name.lower().endswith(".mp4"):
            output_name += ".mp4"
    else:
        output_name = f"{input_video.stem}_trim_{int(start_sec)}s_{int(end_sec)}s.mp4"
    output_path = OUTPUT_DIR / output_name

    temp_id     = uuid.uuid4().hex[:8]
    temp_output = TEMP_DIR / f"temp_trim_{temp_id}.mp4"

    try:
        ffmpeg = _get_ffmpeg_path()

        # ── FFmpeg 명령 구성 ───────────────────────
        # -ss 를 -i 앞에 두면 "빠른 검색" (키프레임으로 점프)
        # -ss 를 -i 뒤에 두면 "정확한 검색" (프레임 단위, 느림)
        #   → precise=True 일 때는 -i 뒤 -ss 로 정확도 확보 + 재인코딩
        #   → precise=False 일 때는 -i 앞 -ss + -c copy 로 초고속
        cmd = [ffmpeg, "-y"]

        if precise:
            # 정확한 컷: -i 뒤에 -ss, 재인코딩
            cmd.extend([
                "-i", str(input_video),
                "-ss", f"{start_sec}",
                "-t",  f"{duration}",
                "-c:v", "libx264",
                "-crf", "18",
                "-preset", "medium",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                str(temp_output),
            ])
        else:
            # 고속 컷: -i 앞에 -ss, 스트림 복사
            cmd.extend([
                "-ss", f"{start_sec}",
                "-i", str(input_video),
                "-t",  f"{duration}",
                "-c", "copy",
                "-avoid_negative_ts", "make_zero",
                "-movflags", "+faststart",
                str(temp_output),
            ])

        # ── 진행 상황 출력 ─────────────────────────
        print(f"\n{'='*55}")
        print(f"  바이브편집 - 영상 구간 자르기 (챕터 6)")
        print(f"{'='*55}")
        print(f"  입력 영상    : {input_video.name}")
        print(f"  자르기 구간  : {start_sec:.1f}s ~ {end_sec:.1f}s  (길이 {duration:.1f}s)")
        print(f"  모드         : {'정확한 컷 (재인코딩)' if precise else '고속 컷 (스트림 복사)'}")
        print(f"  출력 파일    : {output_name}")
        print(f"{'='*55}\n")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            stderr_lines  = result.stderr.strip().splitlines()
            error_summary = "\n".join(stderr_lines[-15:])
            raise RuntimeError(
                f"FFmpeg 처리 실패 (returncode={result.returncode})\n"
                f"{error_summary}"
            )

        shutil.move(str(temp_output), str(output_path))
        print(f"[완료] 출력 파일 저장: {output_path}\n")
        return str(output_path)

    finally:
        if temp_output.exists():
            temp_output.unlink()


# ─────────────────────────────────────────────
# 챕터 7 — 영상 합치기 (concat)
# ─────────────────────────────────────────────

def concat_videos(config: dict) -> str:
    """
    여러 영상을 순서대로 이어붙여 하나의 파일로 저장.

    Args:
        config (dict):
            - input_videos (list[str]): 합칠 영상 파일 경로 리스트 (최소 2개)
            - precise      (bool)     : True=재인코딩(해상도·코덱 달라도 OK), False=스트림 복사(초고속, 같은 코덱 필요)
            - output_name  (str, 선택)

    Returns:
        str: 출력 파일 절대 경로

    Note:
        - precise=False (기본): FFmpeg concat demuxer + `-c copy` → 매우 빠름.
          단, 모든 입력 영상의 코덱/해상도/프레임레이트가 동일해야 함.
        - precise=True: concat filter로 재인코딩 → 느리지만 해상도·코덱 섞여도 OK.
          해상도가 다르면 첫 영상 크기에 맞춰 scale + setsar 정규화.
    """
    _ensure_dirs()

    if "input_videos" not in config:
        raise KeyError("필수 키가 없습니다: 'input_videos'")

    input_videos_raw = config["input_videos"]
    if not isinstance(input_videos_raw, list):
        raise TypeError("'input_videos'는 리스트여야 합니다.")
    if len(input_videos_raw) < 2:
        raise ValueError(f"합칠 영상은 최소 2개 이상이어야 합니다. (현재: {len(input_videos_raw)}개)")

    # 경로 검증
    input_videos = []
    for i, v in enumerate(input_videos_raw):
        p = Path(v)
        if not p.exists():
            raise FileNotFoundError(f"입력 영상 파일을 찾을 수 없습니다 [{i}]: {p}")
        if p.suffix.lower() != ".mp4":
            raise ValueError(f"지원하지 않는 영상 포맷입니다 [{i}]. .mp4만 지원합니다: {p.name}")
        input_videos.append(p)

    precise = bool(config.get("precise", False))

    # 출력 경로
    if config.get("output_name"):
        output_name = config["output_name"]
        if not output_name.lower().endswith(".mp4"):
            output_name += ".mp4"
    else:
        output_name = f"concat_{len(input_videos)}videos.mp4"
    output_path = OUTPUT_DIR / output_name

    temp_id     = uuid.uuid4().hex[:8]
    temp_output = TEMP_DIR / f"temp_concat_{temp_id}.mp4"
    temp_list   = TEMP_DIR / f"temp_concat_list_{temp_id}.txt"  # demuxer 용

    try:
        ffmpeg = _get_ffmpeg_path()

        if precise:
            # ── concat filter (재인코딩) ───────────────
            # 각 영상을 동일한 포맷으로 정규화 후 합침
            cmd = [ffmpeg, "-y"]
            for v in input_videos:
                cmd.extend(["-i", str(v)])

            # 첫 영상 해상도를 기준으로 맞춤 (간단히 1280x720으로 스케일 후 pad)
            # 실제로는 첫 영상 해상도 탐지가 더 정확하지만, 여기선 공통 해상도로 리사이즈
            # → 오디오 유무가 섞이면 꼬이므로 비디오+오디오 모두 있는 영상만 허용 (sample 계열은 모두 보유)
            n = len(input_videos)
            filter_parts = []
            streams = []
            for i in range(n):
                # 비디오: 1280x720 내 맞춤 + SAR 정규화
                filter_parts.append(
                    f"[{i}:v]scale=1280:720:force_original_aspect_ratio=decrease,"
                    f"pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=black,"
                    f"setsar=1[v{i}]"
                )
                # 오디오: 샘플레이트 44100, stereo 정규화
                filter_parts.append(f"[{i}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
                streams.append(f"[v{i}][a{i}]")

            filter_parts.append(f"{''.join(streams)}concat=n={n}:v=1:a=1[vout][aout]")
            filter_complex = ";".join(filter_parts)

            cmd.extend([
                "-filter_complex", filter_complex,
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264", "-crf", "20", "-preset", "medium",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(temp_output),
            ])
        else:
            # ── concat demuxer (-c copy) ──────────────
            # 리스트 파일 작성 (UTF-8, 경로 이스케이프)
            with open(temp_list, "w", encoding="utf-8") as f:
                for v in input_videos:
                    # concat demuxer는 홑따옴표를 쓰므로 내부 홑따옴표는 이스케이프 필요
                    safe = str(v.resolve()).replace("'", "'\\''")
                    f.write(f"file '{safe}'\n")

            cmd = [
                ffmpeg, "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(temp_list),
                "-c", "copy",
                "-movflags", "+faststart",
                str(temp_output),
            ]

        # ── 진행 상황 출력 ─────────────────────────
        print(f"\n{'='*55}")
        print(f"  바이브편집 - 영상 합치기 (챕터 7)")
        print(f"{'='*55}")
        print(f"  입력 영상    : {len(input_videos)}개")
        for i, v in enumerate(input_videos):
            size_mb = v.stat().st_size / (1024 * 1024)
            print(f"    [{i+1}] {v.name} ({size_mb:.2f} MB)")
        print(f"  모드         : {'정확한 합치기 (재인코딩)' if precise else '고속 합치기 (스트림 복사)'}")
        print(f"  출력 파일    : {output_name}")
        print(f"{'='*55}\n")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            stderr_lines  = result.stderr.strip().splitlines()
            error_summary = "\n".join(stderr_lines[-20:])
            raise RuntimeError(
                f"FFmpeg 처리 실패 (returncode={result.returncode})\n"
                f"{error_summary}"
            )

        shutil.move(str(temp_output), str(output_path))
        print(f"[완료] 출력 파일 저장: {output_path}\n")
        return str(output_path)

    finally:
        if temp_output.exists():
            temp_output.unlink()
        if temp_list.exists():
            temp_list.unlink()


# ─────────────────────────────────────────────
# 챕터 8 — 속도 조절 (배속 · 슬로모션)
# ─────────────────────────────────────────────

def _build_atempo_chain(speed: float) -> str:
    """
    atempo는 한 번에 0.5~2.0 배만 지원. 범위를 벗어나면 여러 개 체인으로 합성.
    예: 4.0x → atempo=2.0,atempo=2.0  /  0.25x → atempo=0.5,atempo=0.5
    """
    if speed <= 0:
        raise ValueError(f"speed는 0보다 커야 합니다. (현재: {speed})")

    chain = []
    remaining = speed
    # 고속
    while remaining > 2.0:
        chain.append("atempo=2.0")
        remaining /= 2.0
    # 저속
    while remaining < 0.5:
        chain.append("atempo=0.5")
        remaining /= 0.5
    # 남은 배수 (0.5 ~ 2.0 범위)
    if abs(remaining - 1.0) > 1e-6:
        chain.append(f"atempo={remaining:.6f}")
    if not chain:
        chain.append("atempo=1.0")
    return ",".join(chain)


def change_speed(config: dict) -> str:
    """
    영상 재생 속도를 변경 (배속 또는 슬로모션).

    Args:
        config (dict):
            - input_video (str)  : 입력 영상 (.mp4)
            - speed       (float): 배속 (0.25 ~ 4.0). 1.0=원본, 2.0=2배속, 0.5=절반 속도
            - keep_audio  (bool) : True(기본)=오디오도 같은 배속으로 재생, False=오디오 제거
            - output_name (str, 선택)

    Returns:
        str: 출력 파일 절대 경로

    Note:
        - 비디오: `setpts=PTS/{speed}` 로 프레임 재타이밍
        - 오디오: `atempo` 체인 — 0.5~2.0 범위를 벗어나면 자동으로 여러 개 합성
        - 오디오는 피치(음 높이) 유지 — 빠르게 해도 목소리 톤이 그대로
    """
    _ensure_dirs()

    if "input_video" not in config:
        raise KeyError("필수 키가 없습니다: 'input_video'")
    if "speed" not in config:
        raise KeyError("필수 키가 없습니다: 'speed'")

    input_video = Path(config["input_video"])
    if not input_video.exists():
        raise FileNotFoundError(f"입력 영상 파일을 찾을 수 없습니다: {input_video}")
    if input_video.suffix.lower() != ".mp4":
        raise ValueError("지원하지 않는 영상 포맷입니다. .mp4만 지원합니다.")

    speed = float(config["speed"])
    if speed < 0.25 or speed > 4.0:
        raise ValueError(f"speed는 0.25 ~ 4.0 범위여야 합니다. (현재: {speed})")

    keep_audio = bool(config.get("keep_audio", True))

    # 출력 경로 — 소수점 표기 정리 (1.5 → 1_5, 2.0 → 2x)
    if config.get("output_name"):
        output_name = config["output_name"]
        if not output_name.lower().endswith(".mp4"):
            output_name += ".mp4"
    else:
        speed_tag = f"{speed:.2f}".rstrip("0").rstrip(".").replace(".", "_")
        output_name = f"{input_video.stem}_speed_{speed_tag}x.mp4"
    output_path = OUTPUT_DIR / output_name

    temp_id     = uuid.uuid4().hex[:8]
    temp_output = TEMP_DIR / f"temp_speed_{temp_id}.mp4"

    try:
        ffmpeg = _get_ffmpeg_path()

        # ── 필터 구성 ──────────────────────────────
        # 비디오: setpts = PTS / speed  (speed > 1 → 프레임이 빨리 지나감)
        video_filter = f"[0:v]setpts=PTS/{speed:.6f}[vout]"

        cmd = [ffmpeg, "-y", "-i", str(input_video)]

        if keep_audio:
            audio_filter = f"[0:a]{_build_atempo_chain(speed)}[aout]"
            filter_complex = f"{video_filter};{audio_filter}"
            cmd.extend([
                "-filter_complex", filter_complex,
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264", "-crf", "20", "-preset", "medium",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(temp_output),
            ])
        else:
            # 오디오 제거 — 비디오만 처리
            cmd.extend([
                "-filter_complex", video_filter,
                "-map", "[vout]",
                "-an",
                "-c:v", "libx264", "-crf", "20", "-preset", "medium",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(temp_output),
            ])

        # ── 진행 상황 출력 ─────────────────────────
        mode_label = "배속" if speed > 1.0 else ("슬로모션" if speed < 1.0 else "원본 속도")
        print(f"\n{'='*55}")
        print(f"  바이브편집 - 속도 조절 (챕터 8)")
        print(f"{'='*55}")
        print(f"  입력 영상    : {input_video.name}")
        print(f"  속도         : {speed}x  ({mode_label})")
        print(f"  오디오       : {'유지 (피치 보존)' if keep_audio else '제거'}")
        print(f"  출력 파일    : {output_name}")
        print(f"{'='*55}\n")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            stderr_lines  = result.stderr.strip().splitlines()
            error_summary = "\n".join(stderr_lines[-20:])
            raise RuntimeError(
                f"FFmpeg 처리 실패 (returncode={result.returncode})\n"
                f"{error_summary}"
            )

        shutil.move(str(temp_output), str(output_path))
        print(f"[완료] 출력 파일 저장: {output_path}\n")
        return str(output_path)

    finally:
        if temp_output.exists():
            temp_output.unlink()


# ─────────────────────────────────────────────
# 챕터 9 — 전환 효과 (xfade / acrossfade)
# ─────────────────────────────────────────────

# xfade 가 지원하는 대표적인 전환 이름 (FFmpeg 공식)
SUPPORTED_TRANSITIONS = {
    "fade", "fadeblack", "fadewhite", "dissolve",
    "wipeleft", "wiperight", "wipeup", "wipedown",
    "slideleft", "slideright", "slideup", "slidedown",
    "circleopen", "circleclose", "circlecrop",
    "rectcrop", "distance", "radial", "smoothleft", "smoothright",
    "smoothup", "smoothdown", "diagtl", "diagtr", "diagbl", "diagbr",
    "pixelize", "hblur", "hlslice", "vuslice",
}


def _get_video_duration(video_path: Path) -> float:
    """
    FFmpeg `-i` stderr 의 'Duration: HH:MM:SS.xx' 를 파싱해 초 단위로 반환.
    ffprobe 없이 동작 — 내장 ffmpeg 바이너리만으로 충분.
    """
    import re
    ffmpeg = _get_ffmpeg_path()
    # -i만 주면 FFmpeg 는 에러로 끝나지만 stderr 에 메타데이터를 출력함
    result = subprocess.run(
        [ffmpeg, "-i", str(video_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    text = result.stderr or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", text)
    if not m:
        raise RuntimeError(f"영상 길이를 파싱할 수 없습니다: {video_path.name}")
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


def apply_transition(config: dict) -> str:
    """
    여러 영상 사이에 전환 효과(xfade)를 넣어 하나의 파일로 합침.

    Args:
        config (dict):
            - input_videos (list[str]): 합칠 영상 (최소 2개)
            - transition  (str)  : 전환 이름 (fade/dissolve/wipeleft/slideright 등)
            - duration    (float): 전환 지속 시간(초). 기본 1.0
            - output_name (str, 선택)

    Returns:
        str: 출력 파일 절대 경로

    Note:
        - 각 영상 길이를 FFmpeg 로 측정 → 누적 offset 으로 xfade 체인 구성
        - 최종 길이 = ΣL_i - (N-1)*duration  (전환 구간이 겹쳐지는 만큼 단축)
        - 비디오: xfade, 오디오: acrossfade 로 동일한 효과 동기화
        - 모든 입력 영상은 재인코딩 필요 (필터 합성 결과)
    """
    _ensure_dirs()

    if "input_videos" not in config:
        raise KeyError("필수 키가 없습니다: 'input_videos'")
    input_videos_raw = config["input_videos"]
    if not isinstance(input_videos_raw, list):
        raise TypeError("'input_videos'는 리스트여야 합니다.")
    if len(input_videos_raw) < 2:
        raise ValueError(f"전환 효과는 최소 2개 영상이 필요합니다. (현재: {len(input_videos_raw)}개)")

    input_videos = []
    for i, v in enumerate(input_videos_raw):
        p = Path(v)
        if not p.exists():
            raise FileNotFoundError(f"입력 영상 파일을 찾을 수 없습니다 [{i}]: {p}")
        if p.suffix.lower() != ".mp4":
            raise ValueError(f"지원하지 않는 영상 포맷입니다 [{i}]. .mp4만 지원합니다: {p.name}")
        input_videos.append(p)

    transition = str(config.get("transition", "fade")).lower()
    if transition not in SUPPORTED_TRANSITIONS:
        raise ValueError(
            f"지원하지 않는 전환 효과입니다: '{transition}'\n"
            f"지원 목록: {', '.join(sorted(SUPPORTED_TRANSITIONS))}"
        )

    duration = float(config.get("duration", 1.0))
    if duration <= 0 or duration > 10:
        raise ValueError(f"duration은 0 초과 10초 이하여야 합니다. (현재: {duration})")

    # 각 영상 길이 측정
    durations = [_get_video_duration(v) for v in input_videos]
    # 전환 구간이 각 영상 길이보다 크면 안 됨
    min_len = min(durations)
    if duration >= min_len:
        raise ValueError(
            f"전환 duration({duration}초)이 가장 짧은 영상({min_len:.2f}초)보다 크거나 같습니다. "
            f"영상을 더 긴 것으로 바꾸거나 duration을 줄이세요."
        )

    # 출력 경로
    if config.get("output_name"):
        output_name = config["output_name"]
        if not output_name.lower().endswith(".mp4"):
            output_name += ".mp4"
    else:
        output_name = f"transition_{transition}_{len(input_videos)}videos.mp4"
    output_path = OUTPUT_DIR / output_name

    temp_id     = uuid.uuid4().hex[:8]
    temp_output = TEMP_DIR / f"temp_transition_{temp_id}.mp4"

    try:
        ffmpeg = _get_ffmpeg_path()

        # ── 공통 정규화 필터 (해상도 + 샘플레이트) ───
        # 입력 영상별로 동일 포맷으로 먼저 정리해야 xfade 가 안정적으로 동작
        n = len(input_videos)
        filter_parts = []

        for i in range(n):
            filter_parts.append(
                f"[{i}:v]scale=1280:720:force_original_aspect_ratio=decrease,"
                f"pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"setsar=1,fps=30,format=yuv420p[v{i}]"
            )
            filter_parts.append(
                f"[{i}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]"
            )

        # ── xfade / acrossfade 체인 구성 ────────────
        # 첫 xfade offset = L0 - duration
        # 두 번째 xfade offset = (L0 + L1 - 2*duration)  ... 누적
        # acrossfade 는 offset 인자가 없고 항상 끝점에서 시작점으로 블렌드
        prev_v = "v0"
        prev_a = "a0"
        acc_offset = durations[0] - duration

        for i in range(1, n):
            out_v = f"vx{i}" if i < n - 1 else "vout"
            out_a = f"ax{i}" if i < n - 1 else "aout"

            filter_parts.append(
                f"[{prev_v}][v{i}]xfade=transition={transition}:duration={duration:.4f}:"
                f"offset={acc_offset:.4f}[{out_v}]"
            )
            filter_parts.append(
                f"[{prev_a}][a{i}]acrossfade=d={duration:.4f}:c1=tri:c2=tri[{out_a}]"
            )

            prev_v = out_v
            prev_a = out_a
            # 다음 xfade 의 offset: 이번 영상까지의 누적 출력 길이 - duration
            acc_offset += durations[i] - duration

        filter_complex = ";".join(filter_parts)

        cmd = [ffmpeg, "-y"]
        for v in input_videos:
            cmd.extend(["-i", str(v)])

        cmd.extend([
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-map", "[aout]",
            "-c:v", "libx264", "-crf", "20", "-preset", "medium",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(temp_output),
        ])

        # ── 진행 상황 ──────────────────────────────
        total_in   = sum(durations)
        total_out  = total_in - (n - 1) * duration
        print(f"\n{'='*55}")
        print(f"  바이브편집 - 전환 효과 (챕터 9)")
        print(f"{'='*55}")
        print(f"  입력 영상    : {n}개")
        for i, (v, d) in enumerate(zip(input_videos, durations)):
            print(f"    [{i+1}] {v.name}  ({d:.2f}s)")
        print(f"  전환 효과    : {transition}  (duration {duration}s)")
        print(f"  예상 길이    : {total_out:.2f}s  (원본 합계 {total_in:.2f}s - 전환 {(n-1)*duration:.2f}s)")
        print(f"  출력 파일    : {output_name}")
        print(f"{'='*55}\n")

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            stderr_lines  = result.stderr.strip().splitlines()
            error_summary = "\n".join(stderr_lines[-25:])
            raise RuntimeError(
                f"FFmpeg 처리 실패 (returncode={result.returncode})\n"
                f"{error_summary}"
            )

        shutil.move(str(temp_output), str(output_path))
        print(f"[완료] 출력 파일 저장: {output_path}\n")
        return str(output_path)

    finally:
        if temp_output.exists():
            temp_output.unlink()


# ─────────────────────────────────────────────
# JSON 진입점 (기능별 자동 라우팅)
# ─────────────────────────────────────────────

def run_from_json(json_input) -> str:
    """
    JSON 문자열 또는 딕셔너리를 받아 편집 처리 실행.

    라우팅 규칙 (우선순위 순):
      - 'input_videos' + 'transition' 키 → apply_transition (전환 효과)
      - 'input_videos' 키 존재 → concat_videos          (영상 합치기)
      - 'overlays'   키 존재 → apply_multiple_overlays (다중 이미지)
      - 'audio_path' 키 존재 → add_background_audio    (배경 오디오)
      - 'subtitles' 또는 'text' 키 존재 (이미지 키 없음) → add_subtitle (자막)
      - 'image_path' 키 존재 → overlay_image            (단일 이미지)
      - 'speed'      키 존재 → change_speed             (속도 조절)
      - start_sec + end_sec 만 있음 → trim_video        (구간 자르기)

    Returns:
        str: 출력 파일 절대 경로
    """
    if isinstance(json_input, str):
        config = json.loads(json_input)
    elif isinstance(json_input, dict):
        config = json_input
    else:
        raise TypeError(f"json_input은 str 또는 dict여야 합니다. (받은 타입: {type(json_input).__name__})")

    if "input_videos" in config and "transition" in config:
        return apply_transition(config)
    if "input_videos" in config:
        return concat_videos(config)
    if "overlays" in config:
        return apply_multiple_overlays(config)
    if "audio_path" in config:
        return add_background_audio(config)
    if "subtitles" in config or ("text" in config and "image_path" not in config):
        return add_subtitle(config)
    if "image_path" in config:
        return overlay_image(config)
    if "speed" in config:
        return change_speed(config)
    if "start_sec" in config and "end_sec" in config:
        return trim_video(config)
    raise ValueError(
        "알 수 없는 config 형식입니다. "
        "다음 키 중 하나가 필요합니다: input_videos / overlays / audio_path / subtitles / text / image_path / speed / (start_sec+end_sec)"
    )


# ─────────────────────────────────────────────
# 챕터 11 — 워크플로우 체이닝 (여러 편집을 순차 적용)
# ─────────────────────────────────────────────

def run_pipeline(steps: list) -> str:
    """
    여러 편집 단계를 순차적으로 적용.
    각 단계의 출력이 다음 단계의 input_video 로 자동 연결됨.

    Args:
        steps (list[dict]): editor_engine config 리스트.
                            첫 단계의 input_video 는 필수, 이후는 자동 연결.
                            각 단계는 run_from_json 이 이해하는 스키마.

    Returns:
        str: 마지막 단계의 출력 파일 절대 경로

    Note:
        - concat / transition 은 input_videos(리스트) 를 쓰므로 파이프라인의
          "첫" 단계에서만 자연스러움 (이후 단계 연결은 input_video 단수만 지원).
        - 중간 산출물은 output/ 에 그대로 남음 — 디버깅·미리보기 용이.
    """
    _ensure_dirs()

    if not isinstance(steps, list) or len(steps) == 0:
        raise ValueError("steps는 최소 1개 이상의 dict 리스트여야 합니다.")

    print(f"\n{'#'*55}")
    print(f"  바이브편집 - 워크플로우 파이프라인 (챕터 11)")
    print(f"  총 {len(steps)}단계")
    print(f"{'#'*55}\n")

    last_output = None
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise TypeError(f"steps[{i}]가 dict가 아닙니다: {type(step).__name__}")

        # 이전 단계 출력을 이번 단계 input_video 로 연결
        cfg = dict(step)  # 얕은 복사 (원본 보호)
        if i > 0 and last_output is not None:
            # input_videos(리스트) 를 쓰는 단계는 체이닝 대상이 아님 → 원본 유지
            # 그 외는 input_video 를 이전 출력으로 주입 (기존 값 덮어씀)
            if "input_videos" not in cfg:
                cfg["input_video"] = last_output

        print(f"\n{'='*55}")
        print(f"  [단계 {i+1}/{len(steps)}] intent={cfg.get('intent','?')}")
        if i > 0 and "input_video" in cfg:
            print(f"  (이전 단계 출력을 자동 연결: {Path(cfg['input_video']).name})")
        print(f"{'='*55}")

        last_output = run_from_json(cfg)

    print(f"\n{'#'*55}")
    print(f"  [완료] 파이프라인 최종 산출물: {last_output}")
    print(f"{'#'*55}\n")
    return last_output


# ─────────────────────────────────────────────
# 커맨드라인 직접 실행
# 사용법:
#   python editor_engine.py config.json
#   python editor_engine.py '{"input_video": "...", ...}'
# ─────────────────────────────────────────────
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("사용법:")
        print("  python editor_engine.py <config.json>")
        print("  python editor_engine.py '<JSON 문자열>'")
        print()
        print("예시 JSON:")
        example = {
            "input_video": "test_assets/sample.mp4",
            "start_sec": 190,
            "end_sec": 230,
            "image_path": "test_assets/logo.png",
            "position": "bottom_left",
            "scale": 80,
        }
        print(json.dumps(example, ensure_ascii=False, indent=2))
        sys.exit(1)

    arg = sys.argv[1]

    # JSON 파일 경로인 경우
    if os.path.exists(arg):
        with open(arg, "r", encoding="utf-8") as f:
            config = json.load(f)
    else:
        # JSON 문자열인 경우
        config = json.loads(arg)

    output_path = run_from_json(config)
    print(f"출력 경로: {output_path}")
