"""
app_ui.py - 바이브편집 데스크톱 UI (챕터 12·13·14·15·16-A·16-B)

customtkinter 기반 GUI + 백엔드 연결 + 드래그앤드롭 + 타임라인 + 트리거 + 핫키:
  - 영상 파일 선택 / 드래그앤드롭
  - 채팅 입력창 + 전송 버튼 (Enter 키 지원)
  - 전송 → ai_parser.parse_workflow → step-by-step 실행 → output/ 저장
  - 편집은 백그라운드 스레드에서 수행 (UI 프리즈 방지)
  - output 폴더 열기 버튼
  - 영상·이미지·오디오 파일을 창에 드롭하면 자동 분류·등록
  - 타임라인: 워크플로우 단계를 가로 스크롤 카드로 시각화
  - 트리거(16-A): "/키워드" 로 등록된 명령어 호출
  - **핫키(16-B)**: 트리거별로 전역 단축키(Ctrl+Alt+I 등) 등록 → 키 조합 누르면 자동 실행

사용법:
    python app_ui.py
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk
from tkinterdnd2 import DND_FILES, TkinterDnD

# 챕터 16-B: 전역 핫키 (선택적 — 미설치 시 graceful degrade)
try:
    import keyboard as _keyboard  # pip install keyboard
    _HOTKEY_OK = True
except Exception:
    _keyboard = None
    _HOTKEY_OK = False

# 백엔드 모듈 (같은 폴더)
sys.path.insert(0, str(Path(__file__).parent))
from ai_parser    import parse_workflow
from editor_engine import run_from_json, OUTPUT_DIR
from editor_engine import _get_ffmpeg_path, _get_video_duration  # 챕터 21-B
from test_full    import _resolve_paths  # 파일명 → 경로 보정 재사용

# 챕터 21-B: 영상 썸네일 추출용 (선택적 — 미설치 시 graceful degrade)
try:
    from PIL import Image, ImageTk
    _THUMB_OK = True
except Exception:
    Image = ImageTk = None  # type: ignore
    _THUMB_OK = False

# 챕터 21-C1: ffpyplayer 로 프리뷰 재생 (비디오 전용 — 오디오는 21-C2)
try:
    from ffpyplayer.player import MediaPlayer
    _PLAYER_OK = True
except Exception:
    MediaPlayer = None  # type: ignore
    _PLAYER_OK = False


# ─────────────────────────────────────────────
# intent 별 표시용 이모지·색상
# ─────────────────────────────────────────────
INTENT_META = {
    "overlay":    ("🖼", "이미지 오버레이"),
    "subtitle":   ("💬", "자막"),
    "audio":      ("🎵", "배경 오디오"),
    "trim":       ("✂", "구간 자르기"),
    "concat":     ("🔗", "이어붙이기"),
    "speed":      ("⏩", "속도 조절"),
    "transition": ("🌊", "전환 효과"),
}

STATUS_COLORS = {
    "pending": ("#555", "#777"),   # 회색
    "running": ("#1f6aa5", "#3b8ed0"),  # 파랑 (blue 테마)
    "done":    ("#1b5e20", "#2e7d32"),  # 초록
    "error":   ("#8e1a1a", "#c0392b"),  # 빨강
}


# ─────────────────────────────────────────────
# 트리거 저장소 (챕터 16-A)
#   - triggers.json 에 {"triggers":[{"keyword":..., "command":...}, ...]} 저장
#   - 채팅창에 "/키워드" 입력 시 해당 command 로 치환 후 파싱/실행
# ─────────────────────────────────────────────
# 챕터 19: PyInstaller 번들에서도 exe 옆 디렉터리에 읽고 쓰기 위해 WORK_DIR 재사용
from editor_engine import WORK_DIR as _WORK_DIR

TRIGGERS_PATH = _WORK_DIR / "triggers.json"
CONFIG_PATH   = _WORK_DIR / "config.json"   # 챕터 17-A

# 챕터 17-A: 설정 창에서 관리할 provider 목록 (config.json 의 providers 키와 매칭)
PROVIDER_KEYS = [
    ("gemini",  "Google Gemini",    "https://aistudio.google.com/apikey"),
    ("openai",  "OpenAI GPT",       "https://platform.openai.com/api-keys"),
    ("grok",    "xAI Grok",         "https://console.x.ai/"),
    ("mistral", "Mistral AI",       "https://console.mistral.ai/"),
]


def load_config() -> dict:
    """config.json 을 읽어 dict 반환. 없거나 파싱 실패하면 빈 스켈레톤."""
    if not CONFIG_PATH.exists():
        return {"providers": {}}
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"providers": {}}


def save_config(cfg: dict) -> None:
    """config.json 쓰기 — 기존 포맷 유지, UTF-8, 들여쓰기 2."""
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _mask_key(key: str) -> str:
    """API 키 마스킹 — 앞 4 + **** + 뒤 4."""
    if not key:
        return ""
    if len(key) <= 10:
        return "•" * len(key)
    return f"{key[:4]}{'•' * (len(key) - 8)}{key[-4:]}"


def load_triggers() -> list[dict]:
    if not TRIGGERS_PATH.exists():
        return []
    try:
        data = json.loads(TRIGGERS_PATH.read_text(encoding="utf-8"))
        return data.get("triggers", [])
    except Exception:
        return []


def save_triggers(triggers: list[dict]) -> None:
    TRIGGERS_PATH.write_text(
        json.dumps({"triggers": triggers}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ─────────────────────────────────────────────
# 확장자 분류
# ─────────────────────────────────────────────
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
AUDIO_EXTS = {".mp3", ".wav", ".aac", ".m4a", ".ogg", ".flac"}


def _classify(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in VIDEO_EXTS: return "video"
    if ext in IMAGE_EXTS: return "image"
    if ext in AUDIO_EXTS: return "audio"
    return "other"


# ─────────────────────────────────────────────
# TkinterDnD + CustomTkinter 결합 (공식 패턴)
# ─────────────────────────────────────────────
class CtkDnD(ctk.CTk, TkinterDnD.DnDWrapper):
    """customtkinter.CTk 에 tkinterdnd2 DnD 기능을 주입한 혼합 루트."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.TkdndVersion = TkinterDnD._require(self)


# ─────────────────────────────────────────────
# 테마 설정
# ─────────────────────────────────────────────
ctk.set_appearance_mode("dark")        # system / light / dark
ctk.set_default_color_theme("blue")    # blue / dark-blue / green


# ─────────────────────────────────────────────
# 메인 앱
# ─────────────────────────────────────────────
class VibeEditApp(CtkDnD):
    def __init__(self):
        super().__init__()

        # ── 윈도우 기본 설정 ──
        self.title("바이브편집 — 반자동 편집 (챕터 21-A · 통합뷰)")
        self.geometry("1180x760")
        self.minsize(900, 560)

        # 상태 저장
        self.selected_video: str | None = None
        self.dropped_images: list[str] = []   # 드롭된 이미지 목록
        self.dropped_audios: list[str] = []   # 드롭된 오디오 목록
        self.is_running: bool = False          # 편집 중복 실행 방지
        self.step_cards: list[dict] = []       # 타임라인 카드 위젯·출력 경로
        self.triggers: list[dict] = load_triggers()  # 챕터 16-A 트리거 목록
        self.trigger_win: ctk.CTkToplevel | None = None  # 관리 창 싱글톤
        self._registered_hotkeys: list = []  # 챕터 16-B: keyboard.add_hotkey 핸들 목록
        self.settings_win: ctk.CTkToplevel | None = None  # 챕터 17-A: 설정 창 싱글톤

        # 챕터 21-B: 영상 썸네일 상태
        self._preview_photo = None      # PhotoImage (프리뷰 큰 썸네일) — GC 방지용
        self._strip_photos: list = []   # 트랙 썸네일 스트립 참조
        self._thumb_token: int = 0      # 동시에 다른 영상 로드 시 경쟁 무효화용
        self.video_duration: float = 0.0  # 로드된 영상 길이(초)

        # 챕터 21-D: 편집 중인 step 목록 (드래그/리사이즈로 수정 가능)
        self.edited_steps: list[dict] = []
        self._drag_state: dict | None = None   # 드래그 진행 상태 캐시

        # 챕터 21-C1: 프리뷰 플레이어 상태 (비디오만, 오디오는 21-C2)
        self._player = None              # ffpyplayer.MediaPlayer 인스턴스
        self._player_path: str | None = None  # 현재 로드된 영상
        self._player_playing: bool = False
        self._player_after_id = None     # after() 루프 핸들
        self._player_frame_photo = None  # GC 방지

        # 스크럽 프록시 캐시 — 영상 로드 시 FFmpeg 로 0.167s 간격 썸네일 미리 추출
        # 드래그 시 디코더 seek 없이 배열 조회만 → 즉각 반응 (편집 툴 표준)
        self._scrub_cache_images: list = []   # PIL.Image 리스트 (0번 = 0s, 1번 = interval*1s ...)
        self._scrub_cache_interval: float = 1.0 / 6  # 0.167s = 30fps 5프레임 간격
        self._scrub_cache_token: int = 0       # 영상 바뀔 때 경쟁 무효화
        self._scrub_cache_ready: bool = False

        # 챕터 22-A: 미디어 라이브러리 (캡컷식 좌측 패널)
        # 각 항목: {"path": str, "kind": "video|image|audio", "duration": float,
        #          "name": str, "thumb_pil": PIL.Image|None, "thumb_photo": PhotoImage|None,
        #          "card": CTkFrame, "tk_thumb": CTkLabel}
        self.media_library: list[dict] = []
        self._media_thumb_w = 96
        self._media_thumb_h = 64

        # 챕터 22-B: 타임라인 클립 (라이브러리 → 타임라인 드롭 결과물)
        # 각 항목: {"id": int, "media": dict, "kind": str, "track": "V2"|...|"A1"|...,
        #          "start_sec": float, "duration": float, "frame": CTkFrame|None}
        self.timeline_clips: list[dict] = []
        self._clip_id_seq: int = 0
        # 미디어 카드 드래그 상태 (라이브러리 → 타임라인)
        self._media_drag: dict | None = None
        self._media_drag_ghost = None  # tk.Toplevel

        # 챕터 22-C: 멀티 트랙 슬롯 (자동 증식)
        # · V1 = 메인 영상 스트립(기존 tl_track_canvas), V2/V3... = 오버레이 비디오/이미지
        # · A1/A2... = 오디오 트랙 (메인 영상 V1 의 원본 오디오와 별개)
        # 클립 드롭 시 같은 트랙에 시간 겹치면 다음 트랙으로 자동 라우팅 / 없으면 새로 만듦
        self.video_tracks: list[dict] = [{"id": "V2", "type": "video"}]
        self.audio_tracks: list[dict] = [{"id": "A1", "type": "audio"}]

        # 챕터 22-D1: 클립 본체 드래그 상태 캐시
        # {"clip": dict, "x_root_start": int, "start_sec_orig": float,
        #  "active": bool}
        self._clip_drag: dict | None = None

        # 레이아웃 (챕터 21-A 재설계 v2 — 사용자 피드백 반영):
        #   row 0: 상단 바           (고정)
        #   row 1: 프리뷰 플레이어   (가변·남는 공간 전부)
        #   row 2: 타임라인          (고정 190px)
        #   row 3: 로그 (4줄)        (고정 ~110px) — 🗖 확대 버튼으로 팝업에서 크게 보기 가능
        #   row 4: AI 채팅 입력      (고정)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)   # 프리뷰가 남는 공간 차지

        # 로그 팝업 상태 — _build_center 안 welcome 메시지가 _append_log 를
        # 호출하므로 반드시 build 전에 초기화해야 AttributeError 방지
        self.log_popup: ctk.CTkToplevel | None = None
        self.log_popup_box = None

        self._build_top_bar()
        self._build_preview(self)
        self._build_timeline(self)
        self._build_center(self)
        self._build_bottom_bar(self)

        # 드래그앤드롭 등록 — 창 전체를 대상으로
        self._setup_dnd()

        # 챕터 16-B: 시작 시 등록된 핫키 바인딩 + 종료 시 해제
        self._reload_hotkeys()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ─────────────────────────────────────────
    # 상단: 영상 선택 + output 열기
    # ─────────────────────────────────────────
    def _build_top_bar(self):
        top = ctk.CTkFrame(self, corner_radius=0)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(1, weight=1)

        self.btn_choose = ctk.CTkButton(
            top, text="영상 선택", width=120,
            command=self._on_choose_video,
        )
        self.btn_choose.grid(row=0, column=0, padx=(16, 8), pady=12)

        self.lbl_video = ctk.CTkLabel(
            top, text="(선택된 영상 없음)",
            anchor="w", text_color=("gray30", "gray70"),
        )
        self.lbl_video.grid(row=0, column=1, padx=(0, 8), pady=12, sticky="ew")

        self.btn_triggers = ctk.CTkButton(
            top, text="⚡ 트리거", width=100,
            fg_color="transparent", border_width=1,
            command=self._on_open_triggers,
        )
        self.btn_triggers.grid(row=0, column=2, padx=(0, 6), pady=12)

        self.btn_settings = ctk.CTkButton(   # 챕터 17-A
            top, text="⚙ 설정", width=90,
            fg_color="transparent", border_width=1,
            command=self._on_open_settings,
        )
        self.btn_settings.grid(row=0, column=3, padx=(0, 6), pady=12)

        self.btn_output = ctk.CTkButton(
            top, text="📂 output 열기", width=140,
            fg_color="transparent", border_width=1,
            command=self._on_open_output,
        )
        self.btn_output.grid(row=0, column=4, padx=(0, 16), pady=12)

    # ─────────────────────────────────────────
    # 프리뷰 플레이어 (챕터 21-A 재설계)
    #   - 21-A: placeholder (영상 파일명 + 안내문)
    #   - 21-C 에서 실제 ffpyplayer 연결 예정
    # ─────────────────────────────────────────
    def _build_preview(self, parent):
        # 챕터 22-A: row 1 을 좌측 미디어 라이브러리 + 우측 프리뷰로 2분할
        main_row = ctk.CTkFrame(parent, fg_color="transparent")
        main_row.grid(row=1, column=0, sticky="nsew", padx=0, pady=0)
        main_row.grid_columnconfigure(0, weight=0, minsize=260)  # 라이브러리 고정폭
        main_row.grid_columnconfigure(1, weight=1)               # 프리뷰 가변
        main_row.grid_rowconfigure(0, weight=1)

        # 좌: 미디어 라이브러리 패널
        self._build_media_library(main_row)

        # 우: 기존 프리뷰 (wrap 컨테이너)
        wrap = ctk.CTkFrame(main_row, corner_radius=8,
                             fg_color=("#111", "#0a0a0a"))
        wrap.grid(row=0, column=1, sticky="nsew", padx=(4, 8), pady=(4, 4))
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_rowconfigure(0, weight=1)

        self.preview_label = ctk.CTkLabel(
            wrap,
            text="🎬\n\n(영상을 선택하거나 드롭하세요)",
            font=("Segoe UI", 14, "bold"),
            text_color=("gray80", "gray65"),
        )
        # 라벨이 프리뷰 영역 전체를 채우도록 패딩 제거
        self.preview_label.grid(row=0, column=0, sticky="nsew",
                                 padx=0, pady=0)
        # 창 리사이즈 → 현재 보이는 프레임도 새 크기에 맞춰 재스케일
        self.preview_label.bind("<Configure>", self._on_preview_resize)

        # 컨트롤 바
        ctrl = ctk.CTkFrame(wrap, fg_color="transparent", height=36)
        ctrl.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        ctrl.grid_columnconfigure(2, weight=1)

        # 챕터 21-C1: 재생/일시정지 (비디오 전용 — 오디오는 21-C2)
        self.btn_play = ctk.CTkButton(
            ctrl, text="▶", width=38, height=28,
            state="normal" if _PLAYER_OK else "disabled",
            command=self._on_toggle_play,
        )
        self.btn_play.grid(row=0, column=0, padx=(4, 6))

        self.btn_preview_open = ctk.CTkButton(
            ctrl, text="🔗 기본 플레이어로 열기", height=28,
            fg_color="transparent", border_width=1,
            command=self._open_current_preview,
        )
        self.btn_preview_open.grid(row=0, column=1, padx=(0, 10))

        self.lbl_preview_time = ctk.CTkLabel(
            ctrl, text="00:00 / 00:00",
            font=("Consolas", 11),
        )
        self.lbl_preview_time.grid(row=0, column=2, sticky="w")

    # ─────────────────────────────────────────
    # 챕터 22-A: 미디어 라이브러리 (캡컷식 좌측 패널)
    #   · 영상/이미지/오디오를 카드 그리드로 표시
    #   · 드래그앤드롭으로 등록 (기존 _on_drop 훅에서 _register_media 호출)
    #   · 「+ 가져오기」 버튼으로 다중 선택 등록
    #   · 22-B 에서 카드 → 타임라인 드롭으로 클립 생성 예정
    # ─────────────────────────────────────────
    def _build_media_library(self, parent):
        wrap = ctk.CTkFrame(parent, corner_radius=8,
                            fg_color=("#1a1a1a", "#141414"))
        wrap.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=(4, 4))
        wrap.grid_columnconfigure(0, weight=1)
        wrap.grid_rowconfigure(1, weight=1)

        # 헤더: 제목 + 가져오기 버튼
        head = ctk.CTkFrame(wrap, fg_color="transparent", height=34)
        head.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            head, text="📁 미디어",
            font=("Segoe UI", 13, "bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        self.btn_media_import = ctk.CTkButton(
            head, text="+ 가져오기", width=84, height=26,
            fg_color="transparent", border_width=1,
            command=self._on_media_import,
        )
        self.btn_media_import.grid(row=0, column=1, padx=(4, 0))

        # 카드 그리드 (스크롤)
        self.media_scroll = ctk.CTkScrollableFrame(
            wrap, fg_color=("#0e0e0e", "#0a0a0a"),
            corner_radius=4,
        )
        self.media_scroll.grid(row=1, column=0, sticky="nsew",
                               padx=8, pady=(0, 8))
        # 2열 카드 레이아웃 — 카드 자연 크기 유지 (stretch 금지)
        # weight=0 + uniform 제거 → 카드가 fixed size 로 표시됨
        self.media_scroll.grid_columnconfigure(0, weight=0, minsize=118)
        self.media_scroll.grid_columnconfigure(1, weight=0, minsize=118)

        # 비어있을 때 안내
        self.lbl_media_empty = ctk.CTkLabel(
            self.media_scroll,
            text="(여기에 영상·이미지·오디오를\n드래그하세요)",
            text_color=("gray45", "gray55"),
            font=("Segoe UI", 11),
            justify="center",
        )
        self.lbl_media_empty.grid(row=0, column=0, columnspan=2,
                                   pady=(40, 0))

    def _on_media_import(self):
        """+ 가져오기 — 다중 파일 선택해 라이브러리에 등록."""
        paths = filedialog.askopenfilenames(
            title="미디어 가져오기",
            filetypes=[
                ("미디어 파일",
                 "*.mp4 *.mov *.avi *.mkv *.webm "
                 "*.png *.jpg *.jpeg *.bmp *.gif *.webp "
                 "*.mp3 *.wav *.aac *.m4a *.flac *.ogg"),
                ("모든 파일", "*.*"),
            ],
        )
        if not paths:
            return
        for p in paths:
            self._register_media(p)

    def _register_media(self, path: str) -> dict | None:
        """미디어 1개를 라이브러리에 등록 + 썸네일 생성 + 카드 렌더.
        이미 등록된 경로면 무시. 반환값: 등록된 dict (or None 실패)."""
        try:
            full = str(Path(path).resolve())
        except Exception:
            return None
        if not Path(full).exists():
            return None
        # 중복 차단
        for it in self.media_library:
            if it["path"] == full:
                return it
        kind = _classify(Path(full))
        if kind == "other":
            return None
        item = {
            "path": full,
            "kind": kind,
            "duration": 0.0,
            "name": Path(full).name,
            "thumb_pil": None,
            "thumb_photo": None,
            "card": None,
        }
        self.media_library.append(item)
        # 카드 즉시 렌더 (썸네일 없는 placeholder 우선)
        self._render_media_library()
        # 썸네일 생성은 백그라운드에서
        threading.Thread(
            target=self._build_media_thumb,
            args=(item,), daemon=True,
        ).start()
        self._append_log(f"[미디어] 등록: {item['name']} ({kind})")

        # 22-E 보강: 영상이 첫 등록인데 메인 영상이 없으면 자동 승격
        # (사용자가 별도로 「영상 선택」 안 눌러도 가져오기만으로 메인 설정됨)
        if kind == "video":
            if not self.selected_video or not Path(self.selected_video).exists():
                self.selected_video = full
                try:
                    self.lbl_video.configure(
                        text=Path(full).name,
                        text_color=("gray10", "gray90"),
                    )
                except Exception:
                    pass
                self._append_log(
                    f"[미디어] {Path(full).name} 을 메인 영상으로 자동 설정"
                )
                # 썸네일/스트립 갱신
                try:
                    self._load_video_for_timeline(full)
                except Exception:
                    pass
        return item

    def _build_media_thumb(self, item: dict):
        """백그라운드: 미디어 종류별로 썸네일 생성 → 메인 스레드에서 카드 갱신.
        · 영상: FFmpeg 첫 프레임 추출
        · 이미지: PIL 직접 로드 + thumbnail
        · 오디오: 음표 아이콘 (썸네일 없이)"""
        if not _THUMB_OK:
            return
        kind = item["kind"]
        path = item["path"]
        w, h = self._media_thumb_w, self._media_thumb_h
        pil = None
        duration = 0.0
        try:
            if kind == "video":
                try:
                    duration = _get_video_duration(Path(path))
                except Exception:
                    duration = 0.0
                imgs = self._extract_thumbnails(
                    path, count=1, width=w, height=h,
                    duration=max(duration, 0.5))
                if imgs:
                    pil = imgs[0]
            elif kind == "image":
                try:
                    src = Image.open(path).convert("RGB")
                    src.thumbnail((w, h))
                    # 검정 패딩으로 정확한 크기 맞추기
                    canvas = Image.new("RGB", (w, h), "black")
                    ox = (w - src.width) // 2
                    oy = (h - src.height) // 2
                    canvas.paste(src, (ox, oy))
                    pil = canvas
                except Exception:
                    pil = None
            elif kind == "audio":
                # 오디오는 단색 배경 + 텍스트로 표현 (PhotoImage 없이 카드에 ♪)
                pil = None
        except Exception as e:
            self._ui_log(f"[미디어] 썸네일 실패: {e}")
        item["thumb_pil"] = pil
        item["duration"] = duration
        # 메인 스레드에서 카드만 갱신 (전체 재렌더 X — 깜박임 방지)
        self.after(0, lambda it=item: self._update_media_card(it))

    def _render_media_library(self):
        """전체 카드 그리드를 처음부터 그림 (등록·삭제 시 호출)."""
        # 기존 카드 제거
        for it in self.media_library:
            card = it.get("card")
            if card is not None:
                try:
                    card.destroy()
                except Exception:
                    pass
                it["card"] = None
        # 안내 라벨 표시/숨김
        try:
            self.lbl_media_empty.grid_forget()
        except Exception:
            pass
        if not self.media_library:
            try:
                self.lbl_media_empty.grid(row=0, column=0, columnspan=2,
                                          pady=(40, 0))
            except Exception:
                pass
            return
        # 2열 그리드로 배치 — 카드 자연 크기, 좌상단 정렬 (stretch 금지)
        for idx, it in enumerate(self.media_library):
            r, c = divmod(idx, 2)
            card = self._create_media_card(self.media_scroll, it)
            card.grid(row=r, column=c, padx=4, pady=4, sticky="nw")
            it["card"] = card

    def _create_media_card(self, parent, item: dict):
        """카드 1개 생성 — 썸네일 + 종류 뱃지 + 파일명. 고정 크기 (stretch 금지)."""
        # 종류별 컬러
        kind_color = {
            "video": ("#2563eb", "#1d4ed8"),
            "image": ("#16a34a", "#15803d"),
            "audio": ("#9333ea", "#7e22ce"),
        }.get(item["kind"], ("#444", "#333"))
        # 카드 고정 크기 — thumbnail(96+8 padding) + name(2 line) + margins ≈ 110×96
        CARD_W = 110
        CARD_H = 96
        card = ctk.CTkFrame(parent, corner_radius=6,
                            fg_color=("#1f1f1f", "#181818"),
                            border_width=1,
                            border_color=("#2a2a2a", "#252525"),
                            width=CARD_W, height=CARD_H)
        card.grid_propagate(False)  # 내부 위젯이 카드 크기 키우는 것 차단
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(0, weight=0)
        card.grid_rowconfigure(1, weight=0)

        # 썸네일 영역 (라벨 — 추후 이미지 주입)
        thumb = ctk.CTkLabel(
            card, text="", width=self._media_thumb_w,
            height=self._media_thumb_h,
            fg_color=("#0a0a0a", "#050505"),
            corner_radius=4,
        )
        thumb.grid(row=0, column=0, padx=4, pady=(4, 2), sticky="ew")
        # 종류 뱃지 (좌상단 작은 라벨)
        badge_text = {"video": "영상", "image": "이미지",
                      "audio": "오디오"}.get(item["kind"], "?")
        badge = ctk.CTkLabel(
            card, text=badge_text,
            font=("Segoe UI", 9, "bold"),
            text_color="white",
            fg_color=kind_color, corner_radius=3,
            width=36, height=16,
        )
        badge.place(x=6, y=6)
        # 파일명 — 한 줄 표시 + 길면 ellipsis
        name = item["name"]
        if len(name) > 13:
            name = name[:11] + "…"
        lbl_name = ctk.CTkLabel(
            card, text=name,
            font=("Segoe UI", 9),
            anchor="w",
            width=CARD_W - 12, height=18,
        )
        lbl_name.grid(row=1, column=0, padx=6, pady=(0, 4), sticky="ew")

        # 썸네일 즉시 적용 (이미 생성된 경우)
        item["tk_thumb"] = thumb
        if item.get("thumb_pil") is not None:
            self._apply_media_thumb_photo(item)
        elif item["kind"] == "audio":
            thumb.configure(text="♪", font=("Segoe UI", 28, "bold"),
                             text_color=("#c084fc", "#a855f7"))

        # 호버 효과 — 미래 드래그 시작 지점 (22-B 에서 활용)
        def _on_enter(_e):
            try:
                card.configure(border_color=kind_color)
            except Exception:
                pass

        def _on_leave(_e):
            try:
                card.configure(border_color=("#2a2a2a", "#252525"))
            except Exception:
                pass
        for w in (card, thumb, lbl_name, badge):
            w.bind("<Enter>", _on_enter)
            w.bind("<Leave>", _on_leave)
        # 더블클릭 → 영상이면 메인 영상으로 지정 (편의 기능)

        def _on_double(_e, it=item):
            if it["kind"] == "video":
                self.selected_video = it["path"]
                self.lbl_video.configure(text=Path(it["path"]).name,
                                          text_color=("gray10", "gray90"))
                self._append_log(f"[미디어] 메인 영상으로 설정 · {it['name']}")
                self._load_video_for_timeline(it["path"])
        for w in (card, thumb, lbl_name):
            w.bind("<Double-Button-1>", _on_double)

        # 챕터 22-B: 드래그 시작 — 카드 잡고 타임라인으로 드롭
        for w in (card, thumb, lbl_name, badge):
            w.bind("<ButtonPress-1>",
                   lambda e, it=item: self._on_media_drag_start(e, it))
            w.bind("<B1-Motion>",
                   lambda e: self._on_media_drag_motion(e))
            w.bind("<ButtonRelease-1>",
                   lambda e: self._on_media_drag_release(e))
        return card

    def _apply_media_thumb_photo(self, item: dict):
        """카드의 썸네일 라벨에 PIL → PhotoImage 변환해서 표시."""
        if not _THUMB_OK:
            return
        pil = item.get("thumb_pil")
        thumb_lbl = item.get("tk_thumb")
        if pil is None or thumb_lbl is None:
            return
        try:
            photo = ImageTk.PhotoImage(pil)
            item["thumb_photo"] = photo  # GC 방지
            thumb_lbl.configure(image=photo, text="")
        except Exception:
            pass

    def _update_media_card(self, item: dict):
        """백그라운드 썸네일 생성 후 카드의 썸네일·길이만 갱신."""
        if item.get("card") is None:
            return
        self._apply_media_thumb_photo(item)

    # ─────────────────────────────────────────
    # 챕터 22-B: 미디어 카드 → 타임라인 드래그·드롭
    #   · 카드 ButtonPress → 드래그 시작 (3px threshold 로 실수 클릭 차단)
    #   · Motion → 화면에 ghost Toplevel 따라옴 + 타임라인 드롭존 하이라이트
    #   · Release → ghost 위치 검사:
    #       타임라인 오버레이/스트립 캔버스 위면 → 클립 생성
    #       그 외 → 취소
    # ─────────────────────────────────────────
    _DRAG_THRESHOLD_PX = 4

    def _on_media_drag_start(self, event, item: dict):
        """카드 클릭 시 드래그 후보 등록 (실제 드래그는 threshold 넘어야 시작)."""
        self._media_drag = {
            "item": item,
            "x_root_start": event.x_root,
            "y_root_start": event.y_root,
            "armed": True,    # 드래그 시작 후보
            "active": False,  # 실제 드래그 진행 중
        }

    def _on_media_drag_motion(self, event):
        """카드에서 시작된 모션 — threshold 넘으면 ghost 띄우고 추종."""
        st = self._media_drag
        if not st or not st.get("armed"):
            return
        dx = abs(event.x_root - st["x_root_start"])
        dy = abs(event.y_root - st["y_root_start"])
        if not st["active"]:
            if max(dx, dy) < self._DRAG_THRESHOLD_PX:
                return
            # 드래그 활성화 → ghost 생성
            st["active"] = True
            self._create_drag_ghost(st["item"])
        # ghost 위치 갱신
        self._move_drag_ghost(event.x_root, event.y_root)
        # 드롭존 하이라이트
        self._update_drop_target_hint(event.x_root, event.y_root)

    def _on_media_drag_release(self, event):
        """드래그 종료 — ghost 제거 후 드롭 위치 판정해 클립 생성."""
        st = self._media_drag
        self._media_drag = None
        if not st:
            return
        active = st.get("active", False)
        self._destroy_drag_ghost()
        self._clear_drop_target_hint()
        if not active:
            return
        # 드롭 위치 검사 — 커서 아래 위젯 확인
        try:
            target = self.winfo_containing(event.x_root, event.y_root)
        except Exception:
            target = None
        if target is None:
            return
        # 타임라인 캔버스 위에서 떨어졌는지
        accepted = self._is_drop_target(target)
        if not accepted:
            self._append_log("[클립] 타임라인 밖 — 취소")
            return
        # 캔버스 좌표로 변환 → 초/트랙 결정
        sec, track = self._compute_drop_position(target, event.x_root,
                                                  event.y_root,
                                                  st["item"]["kind"])
        self._create_clip(st["item"], start_sec=sec, track=track)

    def _is_drop_target(self, widget) -> bool:
        """widget 또는 부모가 타임라인 드롭 캔버스인지 확인."""
        targets = (
            getattr(self, "tl_overlay_canvas", None),
            getattr(self, "tl_track_canvas", None),
        )
        cur = widget
        for _ in range(6):  # 부모 6단계까지 탐색 (clip frame 안에 떨어졌을 수도)
            if cur is None:
                return False
            if cur in targets:
                return True
            try:
                cur = cur.master
            except Exception:
                return False
        return False

    def _compute_drop_position(self, target, x_root: int, y_root: int,
                                kind: str) -> tuple[float, str]:
        """드롭 좌표 → (start_sec, 선호 트랙) 결정.
        · 챕터 22-C: 커서 Y 가 어느 트랙 행에 있는지 감지해 그 트랙 우선 사용
        · 충돌 감지·트랙 라우팅은 _find_or_create_track 가 처리"""
        oc = self.tl_overlay_canvas
        # x → sec (오버레이 캔버스 기준)
        cx = x_root - oc.winfo_rootx()
        sec = max(0.0, cx / self.TL_PX_PER_SEC)
        dur = self.video_duration or 0
        if dur > 0:
            sec = min(sec, max(dur - 0.1, 0.0))
        sec = round(sec, 2)

        # y → 트랙 — 커서가 떨어진 트랙 행 검사
        cy = y_root - oc.winfo_rooty()
        all_tr = self._all_tracks()
        track = None
        for tr in all_tr:
            ty = self._track_y(tr["id"])
            if ty - 2 <= cy <= ty + self._TRACK_H + 2:
                # 종류 매칭 — 비디오 카드를 오디오 트랙에 떨어뜨려도 강제 변환
                if kind == "audio" and tr["id"].startswith("V"):
                    continue
                if kind != "audio" and tr["id"].startswith("A"):
                    continue
                track = tr["id"]
                break
        if track is None:
            # 종류 기본 트랙
            track = "A1" if kind == "audio" else "V2"
        return sec, track

    def _all_drop_canvases(self):
        """타임라인 드롭존 후보 모음."""
        return (self.tl_overlay_canvas, self.tl_track_canvas,
                self.tl_ruler_canvas)

    # ── ghost (드래그 중 떠다니는 미니 썸네일) ──
    def _create_drag_ghost(self, item: dict):
        """반투명 미니 카드 Toplevel — 커서 옆에 떠다님."""
        try:
            top = tk.Toplevel(self)
            top.overrideredirect(True)
            try:
                top.wm_attributes("-alpha", 0.78)
                top.wm_attributes("-topmost", True)
            except Exception:
                pass
            top.configure(bg="#222")
            kind = item["kind"]
            color = {"video": "#2563eb", "image": "#16a34a",
                     "audio": "#9333ea"}.get(kind, "#444")
            wrap = tk.Frame(top, bg=color, padx=2, pady=2)
            wrap.pack()
            inner = tk.Frame(wrap, bg="#1a1a1a")
            inner.pack()
            # 썸네일 (있으면)
            if item.get("thumb_photo") is not None:
                lbl = tk.Label(inner, image=item["thumb_photo"], bg="#1a1a1a",
                               bd=0)
                lbl.pack(side="left", padx=(0, 4))
            else:
                txt = "♪" if kind == "audio" else "▣"
                tk.Label(inner, text=txt, bg="#1a1a1a", fg="white",
                         font=("Segoe UI", 18, "bold"),
                         width=4).pack(side="left", padx=(0, 4))
            tk.Label(inner, text=item["name"][:18], bg="#1a1a1a",
                     fg="white", font=("Segoe UI", 9)).pack(
                side="left", padx=(0, 6))
            self._media_drag_ghost = top
        except Exception as e:
            self._ui_log(f"[클립] ghost 생성 실패: {e}")
            self._media_drag_ghost = None

    def _move_drag_ghost(self, x_root: int, y_root: int):
        g = self._media_drag_ghost
        if g is None:
            return
        try:
            g.geometry(f"+{x_root + 14}+{y_root + 12}")
        except Exception:
            pass

    def _destroy_drag_ghost(self):
        g = self._media_drag_ghost
        self._media_drag_ghost = None
        if g is None:
            return
        try:
            g.destroy()
        except Exception:
            pass

    def _update_drop_target_hint(self, x_root: int, y_root: int):
        """드래그 중 커서가 타임라인 위면 캔버스 테두리 강조."""
        try:
            target = self.winfo_containing(x_root, y_root)
        except Exception:
            target = None
        on = self._is_drop_target(target) if target else False
        try:
            self.tl_overlay_canvas.configure(
                highlightthickness=2 if on else 0,
                highlightbackground="#3a78d8" if on else "#000",
            )
        except Exception:
            pass

    def _clear_drop_target_hint(self):
        try:
            self.tl_overlay_canvas.configure(
                highlightthickness=0, highlightbackground="#000")
        except Exception:
            pass

    # ── 챕터 22-C: 멀티 트랙 동적 관리 ──
    _TRACK_H = 32      # 트랙 1개 높이
    _TRACK_GAP = 4     # 트랙 사이 여백
    _TRACK_TOP_PAD = 4 # 캔버스 상단 여백

    def _track_block_height(self) -> int:
        """현재 비디오+오디오 트랙 전체 합산 높이 (오버레이 캔버스 필요 높이).
        클립이 한 개도 없으면 트랙 영역을 최소화 (V1 메인 스트립이 잘 보이게)."""
        # 클립 0개면 미니멀 모드 — 트랙 라벨만 보이는 16px 슬롯 두 개
        has_clips = bool(self.timeline_clips)
        if not has_clips:
            return self._TRACK_TOP_PAD + 2 * (16 + 2) + 2  # ~42px
        n = len(self.video_tracks) + len(self.audio_tracks)
        return self._TRACK_TOP_PAD + n * (self._TRACK_H + self._TRACK_GAP) + 4

    def _track_y(self, track_id: str) -> int:
        """트랙 id → 오버레이 캔버스 내부 y 좌표 (트랙 영역 시작점).
        미니멀 모드(클립 0개)에선 슬롯 16px, 일반엔 32px."""
        order: list[dict] = list(self.video_tracks) + list(self.audio_tracks)
        slot_h = 16 if not self.timeline_clips else self._TRACK_H
        slot_gap = 2 if not self.timeline_clips else self._TRACK_GAP
        y = self._TRACK_TOP_PAD
        for tr in order:
            if tr["id"] == track_id:
                return y
            y += slot_h + slot_gap
        return self._TRACK_TOP_PAD

    def _track_type(self, track_id: str) -> str:
        """트랙 id → 'video' | 'audio'"""
        return "audio" if track_id.startswith("A") else "video"

    def _all_tracks(self):
        """렌더용 — 비디오 먼저, 오디오 다음."""
        return list(self.video_tracks) + list(self.audio_tracks)

    def _track_list_for_type(self, type_: str) -> list[dict]:
        return self.audio_tracks if type_ == "audio" else self.video_tracks

    def _find_or_create_track(self, type_: str,
                               start: float, duration: float) -> str:
        """[start, start+duration] 가 겹치지 않는 첫 트랙 찾기, 없으면 새 트랙 생성."""
        end = start + duration
        tracks = self._track_list_for_type(type_)
        for tr in tracks:
            tid = tr["id"]
            overlap = False
            for c in self.timeline_clips:
                if c["track"] != tid:
                    continue
                cs = c["start_sec"]
                ce = cs + c["duration"]
                # [start,end) ∩ [cs,ce) 비어있으면 OK
                if not (end <= cs or start >= ce):
                    overlap = True
                    break
            if not overlap:
                return tid
        # 모두 겹침 → 새 트랙 추가
        prefix = "A" if type_ == "audio" else "V"
        # 비디오 번호는 V2 부터 시작 (V1 = 메인 영상 스트립이라 예약)
        offset = 2 if type_ == "video" else 1
        next_num = len(tracks) + offset
        new_id = f"{prefix}{next_num}"
        tracks.append({"id": new_id, "type": type_})
        self._append_log(f"[트랙] {new_id} 자동 생성")
        # tl_body / overlay 높이 갱신은 redraw 시 자동
        self._resize_track_area()
        return new_id

    def _resize_track_area(self):
        """오버레이 캔버스 + tl_body 높이를 트랙 수에 맞춰 재조정.
        클립 0개면 트랙 영역을 미니멀(40px)로 축소 → V1 메인 스트립이 부각."""
        if not hasattr(self, "tl_overlay_canvas"):
            return
        # 클립 0개면 슬롯 최소화 (max() 의 floor 도 함께 낮춤)
        floor = 40 if not self.timeline_clips else 80
        h_overlay = max(floor, self._track_block_height())
        h_body = h_overlay + 120  # 메인 스트립 120px 고정
        try:
            self.tl_overlay_canvas.place_configure(height=h_overlay)
            self.tl_track_canvas.place_configure(y=h_overlay, height=120)
            self.tl_body.configure(height=h_body)
        except Exception:
            pass

    def _redraw_overlay_tracks(self, duration_sec: float, total_px: int,
                                major: float, px: int):
        """동적 트랙 수에 맞춰 오버레이 캔버스 배경/구분선/라벨 재그림."""
        oc = self.tl_overlay_canvas
        oc.delete("all")
        # 높이 동기화
        self._resize_track_area()
        h_overlay = max(80, self._track_block_height())
        oc.configure(width=total_px, height=h_overlay)
        # 트랙별 배경 + 라벨 (미니멀 모드에선 슬롯 16px, 일반 32px)
        slot_h = 16 if not self.timeline_clips else self._TRACK_H
        all_tr = self._all_tracks()
        for tr in all_tr:
            tid = tr["id"]
            y = self._track_y(tid)
            is_audio = tid.startswith("A")
            bg = "#161616" if is_audio else "#1a1a1a"
            oc.create_rectangle(0, y - 2, total_px, y + slot_h + 2,
                                 outline="", fill=bg)
            # 분리선
            oc.create_line(0, y + slot_h + 2, total_px,
                            y + slot_h + 2,
                            fill="#2c2c2c", width=1)
            # 라벨
            oc.create_text(
                8, y + slot_h // 2, text=tid, anchor="w",
                fill="#9d4edd" if is_audio else "#3a78d8",
                font=("Consolas", 9, "bold"),
            )
        # major 격자 (전체 영역) — inline _frange (nested 함수라 여기선 직접 루프)
        if major > 0:
            t = 0.0
            while t <= duration_sec + 1e-6:
                x = t * px
                oc.create_line(x, 0, x, h_overlay, fill="#262626", width=1)
                t += major
        # 클립 재배치 (좌표 재계산)
        self._render_timeline_clips()

    # ── 클립 생성/렌더 ──
    def _create_clip(self, item: dict, start_sec: float, track: str):
        """타임라인에 새 클립 추가 + 렌더 (충돌 감지 후 트랙 자동 라우팅)."""
        # 종류별 기본 길이
        kind = item["kind"]
        if kind == "image":
            duration = 5.0
        elif kind in ("video", "audio"):
            duration = float(item.get("duration") or 5.0)
            if duration <= 0:
                duration = 5.0
        else:
            duration = 5.0
        # 챕터 22-C: 충돌 감지 → 빈 트랙 자동 선택 / 없으면 새로 만듦
        type_ = "audio" if kind == "audio" else "video"
        resolved_track = self._find_or_create_track(type_, start_sec, duration)
        if resolved_track != track:
            self._append_log(
                f"[트랙] {track} 충돌 → {resolved_track} 로 라우팅"
            )
        self._clip_id_seq += 1
        clip = {
            "id": self._clip_id_seq,
            "media": item,
            "kind": kind,
            "track": resolved_track,
            "start_sec": float(start_sec),
            "duration": float(duration),
            "frame": None,
        }
        self.timeline_clips.append(clip)
        # 트랙이 새로 추가됐을 수 있으니 룰러부터 다시 그려 영역 동기화
        self._redraw_tl_ruler(self.video_duration or self.tl_duration)
        self._append_log(
            f"[클립] {item['name']} → {resolved_track} @ {start_sec:.2f}s "
            f"({duration:.2f}s)"
        )
        # 22-E 보강: 첫 영상 클립 + 메인 미설정이면 메인 영상으로 자동 승격
        if kind == "video":
            if (not self.selected_video
                    or not Path(self.selected_video).exists()):
                self.selected_video = item["path"]
                try:
                    self.lbl_video.configure(
                        text=Path(item["path"]).name,
                        text_color=("gray10", "gray90"),
                    )
                except Exception:
                    pass
                self._append_log(
                    f"[클립] {item['name']} 을 메인 영상으로 자동 설정"
                )
                try:
                    self._load_video_for_timeline(item["path"])
                except Exception:
                    pass

    def _render_timeline_clips(self):
        """모든 클립 재배치 (룰러 redraw / 줌 변경 시 호출)."""
        for clip in self.timeline_clips:
            fr = clip.get("frame")
            if fr is not None:
                try:
                    fr.destroy()
                except Exception:
                    pass
                clip["frame"] = None
            self._render_one_clip(clip)

    def _render_one_clip(self, clip: dict):
        """클립 1개 — 동적 트랙 위치에 tk.Frame 으로 그리기 (22-C: 동적 y)."""
        if not hasattr(self, "tl_overlay_canvas"):
            return
        px = self.TL_PX_PER_SEC
        x = int(round(clip["start_sec"] * px))
        w = max(20, int(round(clip["duration"] * px)))
        track = clip["track"]
        kind = clip["kind"]
        # 챕터 22-C: 동적 트랙 좌표
        y = self._track_y(track)
        h = self._TRACK_H
        color = {"video": ("#1d4ed8", "#2563eb"),
                 "image": ("#15803d", "#16a34a"),
                 "audio": ("#7e22ce", "#9333ea")}.get(
            kind, ("#444", "#555"))
        # 클립 프레임 — tk.Frame on canvas (CTk 라벨 안 어울려서 native 사용)
        fr = tk.Frame(self.tl_overlay_canvas,
                      bg=color[1], highlightthickness=1,
                      highlightbackground=color[0])
        # 라벨 (이름 + 시간)
        name = clip["media"]["name"]
        if len(name) > 14:
            name = name[:11] + "..."
        lbl = tk.Label(
            fr, text=f"{name}",
            bg=color[1], fg="white",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        lbl.pack(fill="x", padx=4, pady=(2, 0))
        lbl_t = tk.Label(
            fr, text=f"{clip['duration']:.1f}s",
            bg=color[1], fg="#e5e5e5",
            font=("Consolas", 8),
            anchor="w",
        )
        lbl_t.pack(fill="x", padx=4)
        # 캔버스 안 절대 좌표 배치
        fr.place(in_=self.tl_overlay_canvas, x=x, y=y, width=w, height=h)
        clip["frame"] = fr
        clip["lbl_dur"] = lbl_t  # 22-D2: 리사이즈 시 길이 라벨 갱신용
        # 우클릭 → 삭제 (편의)

        def _on_right(e, c=clip):
            self._remove_clip(c)
        for w_ in (fr, lbl, lbl_t):
            w_.bind("<Button-3>", _on_right)

        # 챕터 22-D1~D6: 통합 마우스 핸들러 (모드 자동 감지: move / resize_left / resize_right)
        for w_ in (fr, lbl, lbl_t):
            w_.bind("<ButtonPress-1>",
                    lambda e, c=clip: self._on_clip_press(e, c))
            w_.bind("<B1-Motion>",
                    lambda e, c=clip: self._on_clip_motion(e, c))
            w_.bind("<ButtonRelease-1>",
                    lambda e, c=clip: self._on_clip_release(e, c))
            # D5: 호버 시 엣지 근처 → 리사이즈 커서, 가운데 → 이동 커서
            w_.bind("<Motion>",
                    lambda e, c=clip: self._on_clip_hover(e, c))

    def _remove_clip(self, clip: dict):
        try:
            if clip.get("frame") is not None:
                clip["frame"].destroy()
        except Exception:
            pass
        if clip in self.timeline_clips:
            self.timeline_clips.remove(clip)
        self._append_log(
            f"[클립] 삭제: {clip['media']['name']} ({clip['track']})"
        )

    # ─────────────────────────────────────────
    # 챕터 22-E: 타임라인 → editor_engine 렌더 파이프라인
    #   · 메인 영상 V1 = self.selected_video
    #   · V2/V3+ image clips → apply_multiple_overlays (한 단계로 묶음)
    #   · A1/A2+ audio clips → add_background_audio 를 트랙별로 체이닝
    #   · V2/V3+ video clips 는 editor_engine 미지원 — 일단 경고 후 스킵
    #   · 결과는 run_pipeline 로 직렬 실행 (각 단계 출력 → 다음 단계 input_video)
    # ─────────────────────────────────────────
    def _serialize_timeline_to_workflow(self) -> list[dict]:
        """현재 타임라인 상태 → editor_engine workflow steps 리스트.
        run_pipeline 에 그대로 넘기면 됨."""
        if not self.timeline_clips:
            raise ValueError("타임라인이 비어있습니다.")

        # 종류별 분리
        image_overlays = []
        audio_clips_per_track: dict[str, list] = {}
        video_clips: list[dict] = []
        for c in self.timeline_clips:
            kind = c["kind"]
            track = c["track"]
            if kind == "image" and track.startswith("V"):
                # 트랙 번호 → 화면 위치 자동 매핑 (V2=br, V3=bl, V4=tr, V5=tl, V6+=center)
                pos_map = {2: "bottom_right", 3: "bottom_left",
                           4: "top_right", 5: "top_left"}
                tnum = int(track[1:]) if track[1:].isdigit() else 2
                position = pos_map.get(tnum, "center")
                image_overlays.append({
                    "image_path": c["media"]["path"],
                    "start_sec": float(c["start_sec"]),
                    "end_sec": float(c["start_sec"] + c["duration"]),
                    "position": position,
                    "scale": 100,
                })
            elif kind == "audio" and track.startswith("A"):
                audio_clips_per_track.setdefault(track, []).append(c)
            elif kind == "video" and track.startswith("V"):
                video_clips.append(c)

        # ── 메인 영상 결정 ──
        # 우선순위: 1) self.selected_video  2) 타임라인의 첫 영상 클립
        main_video = self.selected_video
        if not main_video or not Path(main_video).exists():
            if video_clips:
                # 시작 시간 빠른 영상 클립을 메인으로 자동 승격
                first_video = sorted(
                    video_clips, key=lambda x: x["start_sec"]
                )[0]
                main_video = first_video["media"]["path"]
                self.selected_video = main_video
                try:
                    self.lbl_video.configure(
                        text=Path(main_video).name,
                        text_color=("gray10", "gray90"),
                    )
                except Exception:
                    pass
                self._ui_log(
                    f"[렌더] 메인 영상 자동 설정 → {Path(main_video).name} "
                    f"(타임라인의 영상 클립)"
                )
                # 첫 영상은 메인으로 쓰이므로 PIP 후보에서 제외
                video_clips = [c for c in video_clips if c is not first_video]
            else:
                raise ValueError(
                    "메인 영상이 없습니다. 영상을 가져오거나 타임라인에 놓아주세요."
                )

        # 남은 영상 클립 (PIP 후보) — editor_engine 미지원이라 안내만
        if video_clips:
            self._ui_log(
                f"[렌더] 추가 영상 클립 {len(video_clips)}개 스킵 "
                f"(영상 위 영상 합성은 미구현): "
                f"{', '.join(c['media']['name'] for c in video_clips[:3])}"
                + (" 외" if len(video_clips) > 3 else "")
            )

        steps: list[dict] = []

        # 1. 이미지 오버레이들 — 한 번에 묶어서 단일 step
        if image_overlays:
            steps.append({
                "intent": "overlay",
                "input_video": main_video,
                "overlays": image_overlays,
            })

        # 2. 오디오 트랙들 — 트랙당 1 step (트랙 안에 여러 클립 있으면 각각 step)
        first_step_audio = (len(steps) == 0)
        for track_id in sorted(audio_clips_per_track.keys()):
            for c in audio_clips_per_track[track_id]:
                step = {
                    "intent": "audio",
                    "audio_path": c["media"]["path"],
                    "start_sec": float(c["start_sec"]),
                    "end_sec": float(c["start_sec"] + c["duration"]),
                    "volume": 1.0,
                    "bg_volume": 0.6,
                }
                if first_step_audio:
                    step["input_video"] = main_video
                    first_step_audio = False
                steps.append(step)

        # 3. 클립이 영상 1개뿐이고 다른 변형 없음 → 영상 그대로 메인 영상으로 노출
        if not steps and main_video:
            self._ui_log(
                "[렌더] 변형할 클립 없음 — 영상 메인으로만 설정됨 "
                "(이미지/오디오 추가 후 다시 렌더해주세요)"
            )
            raise ValueError(
                "이미지나 오디오 클립이 없어 렌더할 변경 사항이 없습니다.\n"
                "영상은 이미 메인으로 설정됐으니 이미지/오디오를 타임라인에 놓고 다시 시도하세요."
            )
        return steps

    # 22-E 보강: 해상도 프리셋 (라벨 → (W, H), None=원본 유지)
    _RESOLUTION_PRESETS = [
        ("원본 유지",                None),
        ("720p HD (1280×720)",        (1280, 720)),
        ("1080p FHD (1920×1080)",     (1920, 1080)),
        ("1440p QHD (2560×1440)",     (2560, 1440)),
        ("4K UHD (3840×2160)",        (3840, 2160)),
    ]

    # 품질 프리셋 (CRF 값 — 낮을수록 고화질·큰 파일)
    _QUALITY_PRESETS = [
        ("표준 (균형)",     "23"),
        ("고화질 (큰 파일)", "18"),
        ("최고화질 (매우 큼)","15"),
        ("저용량 (작은 파일)","28"),
    ]

    def _on_render_timeline(self):
        """🎬 타임라인 렌더 버튼 — 옵션 다이얼로그 → 백그라운드 실행."""
        if self.is_running:
            self._append_log("[렌더] 다른 작업이 실행 중입니다.")
            return
        try:
            steps = self._serialize_timeline_to_workflow()
        except ValueError as e:
            messagebox.showwarning("타임라인 렌더", str(e))
            return
        # 옵션 다이얼로그 표시
        self._show_render_dialog(steps)

    def _show_render_dialog(self, steps: list[dict]):
        """내보내기 옵션 다이얼로그 — 해상도·품질 선택 후 실행 시작."""
        dlg = ctk.CTkToplevel(self)
        dlg.title("내보내기 옵션")
        dlg.geometry("440x340")
        dlg.transient(self)
        dlg.grab_set()
        dlg.resizable(False, False)

        # 헤더
        ctk.CTkLabel(
            dlg, text="🎬 내보내기",
            font=("Segoe UI", 18, "bold"),
        ).pack(pady=(20, 4))
        ctk.CTkLabel(
            dlg, text=f"타임라인 {len(steps)} 단계 실행 예정",
            text_color=("gray40", "gray60"),
            font=("Segoe UI", 11),
        ).pack(pady=(0, 16))

        # 해상도 선택
        frm_res = ctk.CTkFrame(dlg, fg_color="transparent")
        frm_res.pack(fill="x", padx=24, pady=(0, 8))
        ctk.CTkLabel(
            frm_res, text="해상도", anchor="w",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w")
        res_var = ctk.StringVar(value=self._RESOLUTION_PRESETS[2][0])  # 1080p 기본
        ctk.CTkOptionMenu(
            frm_res, variable=res_var,
            values=[p[0] for p in self._RESOLUTION_PRESETS],
            width=380,
        ).pack(fill="x", pady=(4, 0))

        # 품질 선택
        frm_q = ctk.CTkFrame(dlg, fg_color="transparent")
        frm_q.pack(fill="x", padx=24, pady=(8, 8))
        ctk.CTkLabel(
            frm_q, text="품질", anchor="w",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w")
        q_var = ctk.StringVar(value=self._QUALITY_PRESETS[0][0])  # 표준 기본
        ctk.CTkOptionMenu(
            frm_q, variable=q_var,
            values=[p[0] for p in self._QUALITY_PRESETS],
            width=380,
        ).pack(fill="x", pady=(4, 0))

        # 안내
        ctk.CTkLabel(
            dlg,
            text=("원본 유지 = 입력 영상 해상도 그대로 / "
                  "다른 옵션 선택 시 추가 인코딩 시간 발생"),
            text_color=("gray45", "gray55"),
            font=("Segoe UI", 9),
            wraplength=380, justify="center",
        ).pack(pady=(8, 0))

        # 버튼
        btn_frm = ctk.CTkFrame(dlg, fg_color="transparent")
        btn_frm.pack(pady=(16, 16))

        def _on_start():
            res_label = res_var.get()
            target_res = next(
                (p[1] for p in self._RESOLUTION_PRESETS
                 if p[0] == res_label), None)
            q_label = q_var.get()
            crf = next(
                (p[1] for p in self._QUALITY_PRESETS
                 if p[0] == q_label), "23")
            dlg.destroy()
            self._start_render(steps, res_label, target_res, q_label, crf)

        ctk.CTkButton(
            btn_frm, text="취소", width=110,
            fg_color="transparent", border_width=1,
            command=dlg.destroy,
        ).grid(row=0, column=0, padx=8)
        ctk.CTkButton(
            btn_frm, text="🎬 시작", width=150,
            fg_color=("#16a34a", "#15803d"),
            font=("Segoe UI", 11, "bold"),
            command=_on_start,
        ).grid(row=0, column=1, padx=8)

    def _start_render(self, steps: list[dict], res_label: str,
                       target_res: tuple | None, q_label: str, crf: str):
        """다이얼로그 확정 후 백그라운드 렌더 시작."""
        preview = "\n".join(
            f"  {i+1}. {s.get('intent','?')} "
            f"({len(s.get('overlays', [])) or 1}개)"
            for i, s in enumerate(steps)
        )
        self._append_log(
            f"[렌더] 시작 — {len(steps)} 단계 / 해상도 {res_label} / "
            f"품질 {q_label}\n{preview}"
        )
        self.is_running = True
        self.btn_render.configure(text="렌더 중...", state="disabled")
        threading.Thread(
            target=self._render_timeline_bg,
            args=(steps, res_label, target_res, crf),
            daemon=True,
        ).start()

    @staticmethod
    def _format_filesize(n_bytes: int) -> str:
        """바이트 → MB / GB 표기. 1MB 미만은 KB 도 표시."""
        try:
            n = float(n_bytes)
        except Exception:
            return "0 B"
        if n < 1024:
            return f"{int(n)} B"
        if n < 1024 * 1024:
            return f"{n / 1024:.1f} KB"
        if n < 1024 * 1024 * 1024:
            return f"{n / 1024 / 1024:.1f} MB"
        return f"{n / 1024 / 1024 / 1024:.2f} GB"

    def _apply_resolution_pass(self, input_path: str,
                                target_res: tuple, label: str,
                                crf: str) -> str | None:
        """해상도 변환 — FFmpeg 추가 인코딩 패스. 종횡비 보존(letterbox)."""
        try:
            from editor_engine import _get_ffmpeg_path
        except Exception:
            self._ui_log("[렌더] FFmpeg 경로 조회 실패")
            return None
        in_path = Path(input_path)
        # 라벨에서 짧은 이름 추출 (예: "1080p FHD (...)" → "1080p")
        short = label.split(" ")[0].lower()
        out_path = in_path.parent / f"{in_path.stem}_{short}.mp4"
        W, H = target_res
        ffmpeg = _get_ffmpeg_path()
        cmd = [
            ffmpeg, "-y", "-loglevel", "error",
            "-i", str(in_path),
            "-vf",
            (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
             f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black"),
            "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-c:a", "copy",
            str(out_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=900)
            if proc.returncode != 0:
                err = proc.stderr.decode("utf-8", errors="ignore")[:300]
                self._ui_log(f"[렌더] 해상도 변환 실패: {err}")
                return None
            if not out_path.exists():
                return None
            return str(out_path)
        except Exception as e:
            self._ui_log(f"[렌더] 해상도 변환 예외: {e}")
            return None

    def _render_timeline_bg(self, steps: list[dict], res_label: str,
                             target_res: tuple | None, crf: str):
        """백그라운드 — run_pipeline → (선택) 해상도 변환 → 크기·완료 보고."""
        result = None
        final_path = None
        err = None
        try:
            from editor_engine import run_pipeline
            result = run_pipeline(steps)
            self._ui_log(f"[렌더] 1차 완료 → {Path(result).name}")
            final_path = result
            # 해상도 변환 단계 (원본 유지 면 스킵)
            if target_res is not None:
                self._ui_log(
                    f"[렌더] 해상도 변환 ({target_res[0]}×{target_res[1]}) "
                    f"+ 품질 CRF {crf} ..."
                )
                scaled = self._apply_resolution_pass(
                    result, target_res, res_label, crf)
                if scaled:
                    final_path = scaled
                    self._ui_log(
                        f"[렌더] 해상도 변환 완료 → {Path(scaled).name}")
                else:
                    self._ui_log(
                        "[렌더] 해상도 변환 실패 — 원본 해상도 산출물 유지")
            # 파일 크기
            try:
                size = os.path.getsize(final_path)
                self._ui_log(
                    f"[렌더] 최종 산출물: {Path(final_path).name} "
                    f"({self._format_filesize(size)})"
                )
            except Exception:
                pass
        except Exception as e:
            err = str(e)
            self._ui_log(f"[렌더] 실패: {e}")
        finally:
            def _restore():
                self.is_running = False
                self.btn_render.configure(
                    text="🎬 타임라인 렌더", state="normal")
                if err:
                    messagebox.showerror("타임라인 렌더", err)
                elif final_path:
                    try:
                        size = os.path.getsize(final_path)
                        size_str = self._format_filesize(size)
                    except Exception:
                        size_str = "?"
                    msg = (
                        f"렌더 완료\n\n"
                        f"파일명: {Path(final_path).name}\n"
                        f"해상도: {res_label}\n"
                        f"크기:   {size_str}\n\n"
                        f"폴더를 열까요?"
                    )
                    if messagebox.askyesno("타임라인 렌더", msg):
                        try:
                            out_dir = str(Path(final_path).parent)
                            if sys.platform.startswith("win"):
                                os.startfile(out_dir)  # type: ignore
                            elif sys.platform == "darwin":
                                subprocess.Popen(["open", out_dir])
                            else:
                                subprocess.Popen(["xdg-open", out_dir])
                        except Exception:
                            pass
            self.after(0, _restore)

    # ─────────────────────────────────────────
    # 챕터 22-D1~D6: 클립 인터랙션 (이동/리사이즈/트랙변경/충돌회피/스냅)
    #   D1: 본체 드래그 → start_sec 이동
    #   D2: 좌·우 엣지(8px) 드래그 → 길이 리사이즈
    #   D3: Y 축 드래그 → 같은 종류 트랙 간 이동 (V↔V, A↔A)
    #   D4: Release 시 충돌 검사 → 충돌이면 원위치 롤백
    #   D5: 호버 시 커서 자동 전환 (엣지 = sb_h_double_arrow / 본체 = fleur)
    #   D6: 다른 클립 엣지·재생헤드·0초·끝 에 자석 스냅 (6px 이내)
    # ─────────────────────────────────────────
    _CLIP_EDGE_PX = 8       # 엣지 핸들 너비
    _CLIP_MIN_DUR = 0.1     # 최소 클립 길이 (초)
    _SNAP_PX = 6            # 자석 스냅 거리 (px)

    def _detect_clip_mode(self, event, clip: dict) -> str:
        """클릭 위치(클립 위젯 내부 x) → 'move' | 'resize_left' | 'resize_right'."""
        fr = clip.get("frame")
        if fr is None:
            return "move"
        try:
            w = fr.winfo_width()
        except Exception:
            return "move"
        # 짧은 클립은 본체가 너무 작아 리사이즈만 가능 / 긴 클립은 엣지 핸들 분리
        edge = self._CLIP_EDGE_PX
        if w < edge * 3:
            edge = max(2, w // 3)
        if event.x <= edge:
            return "resize_left"
        if event.x >= w - edge:
            return "resize_right"
        return "move"

    def _snap_sec(self, sec: float, exclude: dict | None = None) -> float:
        """다른 클립 엣지·재생헤드·0초·영상 끝 중 가장 가까운 점에 스냅 (threshold 이내일 때만)."""
        px = self.TL_PX_PER_SEC
        threshold = self._SNAP_PX / max(px, 1)
        candidates = [0.0]
        if self.video_duration:
            candidates.append(float(self.video_duration))
        ph = getattr(self, "_playhead_sec", None)
        if ph is not None:
            candidates.append(float(ph))
        for c in self.timeline_clips:
            if c is exclude:
                continue
            candidates.append(float(c["start_sec"]))
            candidates.append(float(c["start_sec"] + c["duration"]))
        best = sec
        best_d = threshold
        for cand in candidates:
            d = abs(sec - cand)
            if d < best_d:
                best_d = d
                best = cand
        return best

    def _resolve_track_y(self, clip: dict, y_root: int,
                          default_track: str) -> str:
        """드롭하려는 Y 좌표 → 같은 종류의 트랙 id (없으면 default 유지)."""
        oc = self.tl_overlay_canvas
        try:
            cy = y_root - oc.winfo_rooty()
        except Exception:
            return default_track
        type_ = "audio" if clip["kind"] == "audio" else "video"
        for tr in self._track_list_for_type(type_):
            ty = self._track_y(tr["id"])
            if ty - 4 <= cy <= ty + self._TRACK_H + 4:
                return tr["id"]
        return default_track

    def _on_clip_hover(self, event, clip: dict):
        """드래그 아닐 때 — 엣지/본체 위치 따라 커서 전환."""
        if self._clip_drag is not None:
            return
        mode = self._detect_clip_mode(event, clip)
        cur = "sb_h_double_arrow" if mode != "move" else "fleur"
        try:
            event.widget.configure(cursor=cur)
        except Exception:
            pass

    def _on_clip_press(self, event, clip: dict):
        """클립 잡기 — 모드 자동 감지(move/resize_left/resize_right) 후 상태 캐시."""
        mode = self._detect_clip_mode(event, clip)
        self._clip_drag = {
            "clip": clip,
            "mode": mode,
            "x_root_start": event.x_root,
            "y_root_start": event.y_root,
            "start_sec_orig": float(clip["start_sec"]),
            "duration_orig": float(clip["duration"]),
            "track_orig": clip["track"],
            "active": False,
        }

    def _on_clip_motion(self, event, clip: dict):
        """드래그 중 — 모드별로 X 이동 / Y 트랙 변경 / 길이 리사이즈."""
        st = self._clip_drag
        if not st or st.get("clip") is not clip:
            return
        dx = event.x_root - st["x_root_start"]
        dy = event.y_root - st["y_root_start"]
        if not st["active"] and abs(dx) < 2 and abs(dy) < 2:
            return
        st["active"] = True
        px = self.TL_PX_PER_SEC
        mode = st["mode"]
        dur_total = self.video_duration or 0
        fr = clip.get("frame")
        if fr is None:
            return

        if mode == "move":
            # X: 시간 이동
            new_sec = max(0.0, st["start_sec_orig"] + dx / px)
            new_sec = self._snap_sec(new_sec, exclude=clip)  # D6 스냅
            if dur_total > 0:
                new_sec = min(new_sec,
                               max(dur_total - st["duration_orig"], 0.0))
            # Y: 트랙 변경 (같은 종류만)
            new_track = self._resolve_track_y(
                clip, event.y_root, st["track_orig"])
            new_y = self._track_y(new_track)
            try:
                fr.place_configure(
                    x=int(round(new_sec * px)),
                    y=new_y,
                )
            except Exception:
                pass
            st["pending_sec"] = new_sec
            st["pending_track"] = new_track
            st["pending_dur"] = st["duration_orig"]

        elif mode == "resize_left":
            # 좌 엣지 이동: start_sec 변경, end 고정, duration 자동 보정
            end = st["start_sec_orig"] + st["duration_orig"]
            new_sec = max(0.0, st["start_sec_orig"] + dx / px)
            new_sec = self._snap_sec(new_sec, exclude=clip)
            if new_sec > end - self._CLIP_MIN_DUR:
                new_sec = end - self._CLIP_MIN_DUR
            new_dur = end - new_sec
            try:
                fr.place_configure(
                    x=int(round(new_sec * px)),
                    width=max(20, int(round(new_dur * px))),
                )
            except Exception:
                pass
            self._update_clip_dur_label(clip, new_dur)
            st["pending_sec"] = new_sec
            st["pending_dur"] = new_dur
            st["pending_track"] = st["track_orig"]

        elif mode == "resize_right":
            # 우 엣지 이동: duration 변경, start 고정
            new_dur = max(self._CLIP_MIN_DUR,
                           st["duration_orig"] + dx / px)
            new_end = self._snap_sec(
                st["start_sec_orig"] + new_dur, exclude=clip)
            new_dur = max(self._CLIP_MIN_DUR,
                           new_end - st["start_sec_orig"])
            if dur_total > 0:
                max_dur = max(dur_total - st["start_sec_orig"],
                               self._CLIP_MIN_DUR)
                new_dur = min(new_dur, max_dur)
            try:
                fr.place_configure(
                    width=max(20, int(round(new_dur * px))),
                )
            except Exception:
                pass
            self._update_clip_dur_label(clip, new_dur)
            st["pending_sec"] = st["start_sec_orig"]
            st["pending_dur"] = new_dur
            st["pending_track"] = st["track_orig"]

    def _on_clip_release(self, event, clip: dict):
        """드래그 종료 — 충돌 검사 후 커밋 또는 원위치 롤백."""
        st = self._clip_drag
        self._clip_drag = None
        if not st or st.get("clip") is not clip:
            return
        if not st.get("active"):
            return
        mode = st["mode"]
        new_sec = round(float(st.get("pending_sec",
                                      st["start_sec_orig"])), 2)
        new_dur = round(float(st.get("pending_dur",
                                      st["duration_orig"])), 2)
        new_track = st.get("pending_track", st["track_orig"])
        old_sec = st["start_sec_orig"]
        old_dur = st["duration_orig"]
        old_track = st["track_orig"]

        # D4: 충돌 검사 — 같은 트랙의 다른 클립과 시간 범위 겹침 확인
        end = new_sec + new_dur
        overlap_with = None
        for c in self.timeline_clips:
            if c is clip:
                continue
            if c["track"] != new_track:
                continue
            cs = c["start_sec"]
            ce = cs + c["duration"]
            if not (end <= cs or new_sec >= ce):
                overlap_with = c
                break

        px = self.TL_PX_PER_SEC
        fr = clip.get("frame")
        if overlap_with is not None:
            # 롤백 — 시각적으로도 원위치 복귀
            try:
                fr.place_configure(
                    x=int(round(old_sec * px)),
                    y=self._track_y(old_track),
                    width=max(20, int(round(old_dur * px))),
                )
            except Exception:
                pass
            self._update_clip_dur_label(clip, old_dur)
            self._append_log(
                f"[클립] {clip['media']['name']} 충돌 "
                f"({overlap_with['media']['name']}) — 원위치 복귀"
            )
            return

        # 커밋
        clip["start_sec"] = new_sec
        clip["duration"] = new_dur
        clip["track"] = new_track
        # 라벨 정합성 보장
        self._update_clip_dur_label(clip, new_dur)

        # 로그 — 모드별 메시지
        msg = f"[클립] {clip['media']['name']}"
        if mode == "move":
            if old_track != new_track:
                msg += f" {old_track}→{new_track}"
            msg += f" @ {old_sec:.2f}s → {new_sec:.2f}s"
        elif mode == "resize_left":
            msg += f" 좌엣지: {old_sec:.2f}s → {new_sec:.2f}s (길이 {new_dur:.2f}s)"
        elif mode == "resize_right":
            msg += f" 우엣지: 길이 {old_dur:.2f}s → {new_dur:.2f}s"
        self._append_log(msg)

    def _update_clip_dur_label(self, clip: dict, dur: float):
        """클립 카드의 길이 라벨 텍스트 갱신 (리사이즈 시)."""
        lbl = clip.get("lbl_dur")
        if lbl is None:
            return
        try:
            lbl.configure(text=f"{dur:.1f}s")
        except Exception:
            pass

    def _open_current_preview(self):
        """현재 선택된 영상을 외부 플레이어로 열기 (21-C 까지 임시)."""
        path = self.selected_video
        if not path or not Path(path).exists():
            self._append_log("[프리뷰] 선택된 영상이 없습니다.")
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as e:
            self._append_log(f"[프리뷰] 열기 실패: {e}")

    # ─────────────────────────────────────────
    # 타임라인 (챕터 21-A 재설계 — 통합형)
    #   구성:
    #     · 시간 눈금 ruler (tk.Canvas)
    #     · 트랙 배경 (tk.Canvas) — 추후 영상 썸네일 스트립(21-B)
    #     · AI step 카드 레이어 — start_sec~end_sec 위치에 CTkFrame 오버레이
    #   동작:
    #     · AI 파이프라인 실행 시 각 step 을 시간 위치에 카드로 놓음
    #     · 카드 클릭 → 중간 산출물 재생 / 진행 상태 색상 표시
    # ─────────────────────────────────────────
    # 타임라인 줌: 5단계 — 낮을수록 전체 조망, 높을수록 프레임 단위 정밀 편집
    # 40px/s 기본 = 1px = 25ms (일반 30fps 한 프레임 ≈ 1.3px 로 분해 가능)
    TL_ZOOM_LEVELS = (15, 25, 40, 80, 150)
    TL_ZOOM_DEFAULT_IDX = 2   # 40 px/s
    TL_DEFAULT_DURATION = 180  # 기본 3분 (영상 듀레이션 로드 전 fallback)

    @property
    def TL_PX_PER_SEC(self) -> int:
        return self.TL_ZOOM_LEVELS[getattr(self, "_tl_zoom_idx",
                                            self.TL_ZOOM_DEFAULT_IDX)]

    def _build_timeline(self, parent):
        # 챕터 22-B: 오버레이 트랙 영역(80px) 추가로 wrapper·timeline·tl_body 확장
        wrapper = ctk.CTkFrame(parent, corner_radius=6, height=300)
        wrapper.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 4))
        wrapper.grid_columnconfigure(0, weight=1)
        wrapper.grid_propagate(False)

        # 헤더 + 줌 컨트롤
        header = ctk.CTkFrame(wrapper, fg_color="transparent", height=24)
        header.grid(row=0, column=0, sticky="ew", padx=10, pady=(6, 2))
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            header, text="🎞 타임라인",
            anchor="w", font=("Segoe UI", 11, "bold"),
            text_color=("gray20", "gray80"),
        ).grid(row=0, column=0, sticky="w")

        # 실시간 커서 시간 (MM:SS.mmm) — 드래그/호버 시 갱신
        self.lbl_timeline_cursor = ctk.CTkLabel(
            header,
            text="00:00.000",
            anchor="w",
            font=("Consolas", 11, "bold"),
            text_color=("#4aa3ff", "#6bb6ff"),
        )
        self.lbl_timeline_cursor.grid(row=0, column=1, sticky="w",
                                       padx=(10, 0))

        self.lbl_timeline_hint = ctk.CTkLabel(
            header,
            text="— 타임라인 클릭·드래그로 위치 이동",
            anchor="w",
            text_color=("gray40", "gray60"),
            font=("Segoe UI", 9),
        )
        self.lbl_timeline_hint.grid(row=0, column=2, sticky="w", padx=(8, 0))
        # hint 가 남는 공간 흡수 (column weight 를 2 로 재설정)
        header.grid_columnconfigure(1, weight=0)
        header.grid_columnconfigure(2, weight=1)

        # 줌 컨트롤 (— / 라벨 / +)
        self._tl_zoom_idx = self.TL_ZOOM_DEFAULT_IDX
        self.btn_zoom_out = ctk.CTkButton(
            header, text="−", width=26, height=22,
            fg_color="transparent", border_width=1,
            font=("Segoe UI", 12, "bold"),
            command=lambda: self._change_zoom(-1),
        )
        self.btn_zoom_out.grid(row=0, column=3, padx=(4, 2))

        self.lbl_zoom = ctk.CTkLabel(
            header, text=f"{self.TL_PX_PER_SEC}px/s",
            font=("Consolas", 9),
            text_color=("gray40", "gray60"),
            width=52,
        )
        self.lbl_zoom.grid(row=0, column=4, padx=(0, 2))

        self.btn_zoom_in = ctk.CTkButton(
            header, text="+", width=26, height=22,
            fg_color="transparent", border_width=1,
            font=("Segoe UI", 12, "bold"),
            command=lambda: self._change_zoom(+1),
        )
        self.btn_zoom_in.grid(row=0, column=5, padx=(0, 6))

        # 챕터 21-D: 수정된 카드로 재실행
        self.btn_rerun = ctk.CTkButton(
            header, text="↻ 수정 적용", width=110, height=22,
            fg_color="transparent", border_width=1,
            font=("Segoe UI", 10),
            command=self._on_rerun_edited,
        )
        self.btn_rerun.grid(row=0, column=6, padx=(6, 0), sticky="e")
        self.btn_rerun.configure(state="disabled")

        # 챕터 22-E: 타임라인 클립 → editor_engine workflow 렌더
        self.btn_render = ctk.CTkButton(
            header, text="🎬 타임라인 렌더", width=140, height=22,
            fg_color=("#16a34a", "#15803d"),
            font=("Segoe UI", 10, "bold"),
            command=self._on_render_timeline,
        )
        self.btn_render.grid(row=0, column=7, padx=(6, 0), sticky="e")

        # 본체: 가로 스크롤 프레임 (스크롤바 ~15px 공간 + 썸네일 100px + 룰러 22px 여유)
        self.timeline = ctk.CTkScrollableFrame(
            wrapper, orientation="horizontal",
            height=250, fg_color=("gray85", "gray14"),
        )
        self.timeline.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))

        # 내부 고정폭 컨테이너 (ruler 위 / 트랙 아래 / 카드 오버레이)
        self.tl_inner = tk.Frame(
            self.timeline, bg="#181818",
        )
        self.tl_inner.pack(side="left", anchor="nw", fill="y")

        self.tl_ruler_canvas = tk.Canvas(
            self.tl_inner, height=22, bg="#222",
            highlightthickness=0,
        )
        self.tl_ruler_canvas.pack(side="top", fill="x")

        # 트랙+카드를 겹쳐 올릴 컨테이너 (place 사용)
        # 챕터 22-B: 오버레이 80px (이미지·오디오 클립) + 메인 영상 스트립 120px = 200px
        # ▸ 오버레이 영역 (y 0..80): 미디어 라이브러리에서 드롭한 클립 표시
        #   · 이미지/영상 트랙 (V2): y 4..38
        #   · 오디오 트랙 (A1):     y 42..76
        # ▸ 메인 스트립 영역 (y 80..200): 기존 tl_track_canvas (스크럽 + 썸네일)
        self.tl_body = tk.Frame(self.tl_inner, height=200, bg="#181818")
        self.tl_body.pack(side="top", fill="x")
        self.tl_body.pack_propagate(False)
        self.tl_body.configure(height=200)

        # 오버레이 트랙 캔버스 (드롭 타겟)
        self.tl_overlay_canvas = tk.Canvas(
            self.tl_body, height=80, bg="#1d1d1d",
            highlightthickness=0,
        )
        self.tl_overlay_canvas.place(x=0, y=0, relwidth=1, height=80)

        # 메인 영상 스트립 (기존)
        self.tl_track_canvas = tk.Canvas(
            self.tl_body, height=120, bg="#181818",
            highlightthickness=0,
        )
        self.tl_track_canvas.place(x=0, y=80, relwidth=1, height=120)

        # 챕터 21-C2/스무스 스크럽: 프레스·드래그·릴리즈 분리해서 부드럽게 따라가기
        for canvas in (self.tl_ruler_canvas, self.tl_track_canvas):
            canvas.bind("<Button-1>",        self._on_timeline_click)
            canvas.bind("<B1-Motion>",       self._on_timeline_drag)
            canvas.bind("<ButtonRelease-1>", self._on_timeline_release)
            # 호버 시 커서 시간(MM:SS.mmm) 미리보기 — 드래그 아닐 때만
            canvas.bind("<Motion>",          self._on_timeline_hover)
            canvas.bind("<Leave>",           self._on_timeline_leave)

        # 상태: step_cards[i] = {"frame":..., "output":..., "intent":...}
        self.step_cards = []
        self.tl_duration = self.TL_DEFAULT_DURATION
        self._redraw_tl_ruler(self.tl_duration)

    # 줌 레벨별 눈금 간격 테이블 (단위: 초)
    #   (major, mid, minor, micro) — 각 단계를 그릴지 말지는 렌더러가 판단
    #   major: 라벨 달린 큰 눈금 / mid: 숫자 없는 중간 / minor: 얇은 보조 / micro: 미세
    _TL_TICK_PRESETS = {
        15:  (30.0, 10.0, 5.0,  1.0),   # 매우 축소: 30초 라벨 / 10초 / 5초 / 1초
        25:  (10.0, 5.0,  1.0,  0.5),   # 축소
        40:  (5.0,  1.0,  0.5,  0.1),   # 기본 (1픽셀 = 25ms)
        80:  (2.0,  1.0,  0.5,  0.1),   # 확대 — 프레임급
        150: (1.0,  0.5,  0.1,  0.05),  # 최대 — 한 프레임 분해
    }

    def _change_zoom(self, delta: int):
        """줌 인/아웃 — 재생헤드 유지 + 스크롤 위치 재조정."""
        new_idx = max(0, min(len(self.TL_ZOOM_LEVELS) - 1,
                             self._tl_zoom_idx + delta))
        if new_idx == self._tl_zoom_idx:
            return
        prev_px = self.TL_PX_PER_SEC
        self._tl_zoom_idx = new_idx
        new_px = self.TL_PX_PER_SEC
        # 라벨 갱신
        if hasattr(self, "lbl_zoom"):
            self.lbl_zoom.configure(text=f"{new_px}px/s")
        # 룰러/트랙 재렌더 (썸네일 스트립 포함)
        dur = self.video_duration or self.tl_duration
        self._redraw_tl_ruler(dur)
        # 썸네일 스트립 재배치 (재추출 안 하고 이미지만 새 폭으로)
        if self._strip_photos:
            self._rescale_strip_for_zoom(dur)
        # AI step 카드가 있으면 재렌더 (edited_steps 우선)
        if getattr(self, "edited_steps", None):
            self._render_timeline(self.edited_steps)
        # 재생헤드 위치 유지
        self._update_playhead(getattr(self, "_playhead_sec", 0.0))

    def _rescale_strip_for_zoom(self, duration_sec: float):
        """줌 변경 시 기존 썸네일 스트립 이미지를 새 픽셀 스케일로 재배치."""
        tc = self.tl_track_canvas
        if not self._strip_photos:
            return
        tc.delete("strip")
        px = self.TL_PX_PER_SEC
        total_px = max(int(duration_sec * px) + 40, 800)
        count = len(self._strip_photos)
        slot_w = total_px / count
        for i, photo in enumerate(self._strip_photos):
            x = int(i * slot_w)
            tc.create_image(x, 4, anchor="nw", image=photo, tags=("strip",))
        for s in range(0, int(duration_sec) + 1, 10):
            x = s * px
            tc.create_line(x, 0, x, 120, fill="#000", width=1, tags=("strip",))

    def _redraw_tl_ruler(self, duration_sec: float):
        """시간 눈금 재설계 (챕터 21-C3): 줌 레벨에 따라 적응형 4단 눈금.
        · major: 라벨 달린 큰 눈금 (MM:SS)
        · mid:   숫자만 얇게 (공간 충분할 때)
        · minor: 얇은 보조 눈금
        · micro: 아주 미세한 틱 (픽셀 간격 ≥ 3px 일 때만)"""
        px = self.TL_PX_PER_SEC
        total_px = max(int(duration_sec * px) + 40, 800)
        c = self.tl_ruler_canvas
        c.delete("all")
        c.configure(width=total_px)

        major, mid, minor, micro = self._TL_TICK_PRESETS.get(
            px, (5.0, 1.0, 0.5, 0.1))

        # micro 는 픽셀 간격이 너무 좁으면 생략 (어차피 겹쳐 안 보임)
        show_micro = (micro * px) >= 3
        show_minor = (minor * px) >= 2
        # mid 숫자 라벨도 px 공간 ≥ 28 일 때만 표시
        show_mid_label = (mid * px) >= 28

        def _frange(start, stop, step):
            """float step 누적 오차 방지용."""
            n = int(round(stop / step)) + 1
            for i in range(n):
                yield i * step

        # 미세 → 작 → 중 → 큰 순으로 그려야 뒤 레이어가 덮음
        if show_micro:
            for t in _frange(0, duration_sec, micro):
                x = t * px
                c.create_line(x, 18, x, 22, fill="#333")
        if show_minor:
            for t in _frange(0, duration_sec, minor):
                x = t * px
                c.create_line(x, 14, x, 22, fill="#555")
        for t in _frange(0, duration_sec, mid):
            x = t * px
            c.create_line(x, 10, x, 22, fill="#777")
            if show_mid_label and (t % major) != 0:
                # mid 숫자는 "1.5s" 또는 ".5" 축약 — 초 단위면 그냥 정수
                if mid >= 1:
                    txt = f"{int(t)}"
                else:
                    txt = f"{t:.1f}".rstrip("0").rstrip(".")
                c.create_text(x + 2, 18, text=txt, anchor="w",
                              fill="#888", font=("Consolas", 8))
        # 큰 눈금 + MM:SS 라벨
        for t in _frange(0, duration_sec, major):
            x = t * px
            c.create_line(x, 0, x, 22, fill="#aaa", width=1)
            label = self._fmt_ts(t, ms=False)
            c.create_text(x + 3, 9, text=label, anchor="w",
                          fill="#d8d8d8", font=("Consolas", 9, "bold"))

        # 트랙 격자
        tc = self.tl_track_canvas
        tc.delete("all")
        self.tl_inner.configure(width=total_px)
        self.tl_body.configure(width=total_px)
        tc.configure(width=total_px)
        # 격자는 major 단위만 (너무 촘촘하면 시각 노이즈)
        for t in _frange(0, duration_sec, major):
            x = t * px
            tc.create_line(x, 0, x, 120, fill="#2a2a2a", width=1)
        tc.create_text(
            total_px // 2, 60,
            text="(AI 단계 카드가 여기에 표시됩니다)",
            fill="#3a3a3a", font=("Segoe UI", 10),
            tags=("hint",),
        )

        # 챕터 22-B/22-C: 오버레이 트랙 캔버스 — 동적 멀티 트랙 그리기
        if hasattr(self, "tl_overlay_canvas"):
            self._redraw_overlay_tracks(duration_sec, total_px, major, px)

    # ─────────────────────────────────────────
    # 챕터 21-B: 영상 썸네일 추출 + 프리뷰/스트립 렌더링
    # ─────────────────────────────────────────
    _STRIP_THUMB_H = 110    # 트랙 썸네일 높이(px) — tl_body 120px 안에 4px 여백으로 안착
    _STRIP_THUMB_W = 160    # 트랙 썸네일 폭(px) — 16:9 비율 가까이 (160:90)
    # 최대 해상도 상한 (프리뷰 영역이 아무리 커져도 이 이상은 안 키움 — GPU/메모리 보호)
    _PREVIEW_MAX_W = 1920
    _PREVIEW_MAX_H = 1080
    # 초기 추출용 기본 크기 (프리뷰 위젯이 아직 렌더 전이어서 크기를 모를 때 사용)
    _PREVIEW_FALLBACK_W = 1280
    _PREVIEW_FALLBACK_H = 720

    def _on_preview_resize(self, event=None):
        """프리뷰 라벨 크기 변경 시 현재 프레임을 새 크기로 재렌더.
        ffpyplayer 의 현재 프레임을 직접 재스케일할 순 없어, 상태별로 분기:
          · 재생 중: _frame_tick 이 다음 틱에서 새 크기로 그리므로 no-op
          · 정지/초기: 마지막으로 잡아둔 PIL 원본을 다시 fit → 리사이즈 반영
        """
        # 원본 PIL 이 남아있으면 다시 fit 해서 갱신
        src = getattr(self, "_last_preview_pil", None)
        if src is None or not _THUMB_OK:
            return
        # 너무 자주 호출 방지 (디바운스)
        if getattr(self, "_resize_after_id", None) is not None:
            try:
                self.after_cancel(self._resize_after_id)
            except Exception:
                pass
        self._resize_after_id = self.after(80, self._do_preview_resize)

    def _do_preview_resize(self):
        self._resize_after_id = None
        src = getattr(self, "_last_preview_pil", None)
        if src is None:
            return
        try:
            fitted = self._fit_to_preview(src)
            self._preview_photo = ImageTk.PhotoImage(fitted)
            self.preview_label.configure(image=self._preview_photo, text="")
        except Exception:
            pass

    def _fit_to_preview(self, pil, fast: bool = False):
        """preview_label 의 실시간 위젯 크기에 맞춰 PIL 이미지를 비율 유지 리사이즈.
        · 위젯이 아직 렌더 전이거나 1x1 이면 fallback 사이즈 사용
        · 원본보다 키울 때도 허용 (영상 전체를 가득 채우기 위해)
        · fast=True : NEAREST (드래그용 — 품질보다 속도, 3~5배 빠름)
          fast=False: BILINEAR (재생/정지 — 부드러운 출력)"""
        if not _THUMB_OK:
            return pil
        try:
            w_box = self.preview_label.winfo_width()
            h_box = self.preview_label.winfo_height()
        except Exception:
            w_box = h_box = 0
        if w_box < 10 or h_box < 10:
            w_box = self._PREVIEW_FALLBACK_W
            h_box = self._PREVIEW_FALLBACK_H
        # 상한 clamp
        w_box = min(w_box, self._PREVIEW_MAX_W)
        h_box = min(h_box, self._PREVIEW_MAX_H)

        iw, ih = pil.size
        if iw <= 0 or ih <= 0:
            return pil
        # 비율 유지하면서 박스 안을 최대한 채우는 스케일 계산
        scale = min(w_box / iw, h_box / ih)
        new_w = max(int(iw * scale), 1)
        new_h = max(int(ih * scale), 1)
        resampler = Image.NEAREST if fast else Image.BILINEAR
        # 리사이즈
        if (new_w, new_h) != (iw, ih):
            fitted = pil.resize((new_w, new_h), resampler)
        else:
            fitted = pil
        # 박스 정확히 맞추기 + 검정 letterbox 패딩 (위·아래·좌·우 균등)
        # → CTkLabel 의 내부 정렬 동작과 무관하게 항상 정확한 letterbox
        if (new_w, new_h) == (w_box, h_box):
            return fitted
        canvas = Image.new("RGB", (w_box, h_box), "black")
        ox = (w_box - new_w) // 2
        oy = (h_box - new_h) // 2
        canvas.paste(fitted, (ox, oy))
        return canvas

    def _extract_thumbnails(self, video_path: str, count: int,
                            width: int, height: int, duration: float) -> list:
        """
        FFmpeg 로 영상에서 균등 간격 썸네일 N장을 추출해 PIL.Image 목록 반환.
        temp/ 에 JPG 로 저장 후 로드 → 필요없어지면 재생성되니 남아도 무방.
        """
        if not _THUMB_OK:
            return []
        temp_dir = _WORK_DIR / "temp" / "_thumbs"
        temp_dir.mkdir(parents=True, exist_ok=True)
        # 기존 파일 정리 (stale 방지)
        for old in temp_dir.glob("thumb_*.jpg"):
            try:
                old.unlink()
            except Exception:
                pass

        ffmpeg = _get_ffmpeg_path()
        images = []
        # 시간 포인트: 0, d/N, 2d/N, ... (N-1)d/N + 마지막은 d-0.2 로 보정
        step = max(duration / max(count, 1), 0.001)
        for i in range(count):
            t = min(i * step + step * 0.1, max(duration - 0.2, 0.0))
            out_path = temp_dir / f"thumb_{i:03d}.jpg"
            cmd = [
                ffmpeg, "-y", "-loglevel", "error",
                "-ss", f"{t:.3f}",
                "-i", str(video_path),
                "-frames:v", "1",
                "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                       f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black",
                "-q:v", "4",
                str(out_path),
            ]
            try:
                subprocess.run(cmd, capture_output=True, timeout=30)
                if out_path.exists():
                    img = Image.open(out_path).copy()
                    images.append(img)
            except Exception as e:
                self._ui_log(f"[썸네일] 프레임 {i} 추출 실패: {e}")
        return images

    def _load_video_for_timeline(self, video_path: str):
        """
        영상 선택/드롭 후 호출:
          1) 길이 파싱 → 룰러 재계산
          2) 대표 썸네일 1장 → 프리뷰 라벨에 표시
          3) 트랙 폭만큼 썸네일 스트립 생성 → tl_track_canvas 에 배치
        백그라운드 스레드에서 실행 (FFmpeg 호출이라 수 초 소요).
        """
        if not _THUMB_OK:
            self._ui_log("[썸네일] Pillow 미설치 — 썸네일 비활성 (pip install Pillow)")
            return

        self._thumb_token += 1
        token = self._thumb_token

        # 챕터 21-C1: 이전 재생 세션 정리 (영상 바뀌면 플레이어 재생성)
        if self._player is not None and self._player_path != video_path:
            self._destroy_player()

        def _worker():
            try:
                # 1) 영상 길이
                try:
                    duration = _get_video_duration(Path(video_path))
                except Exception as e:
                    self._ui_log(f"[썸네일] 길이 파싱 실패: {e}")
                    duration = float(self.TL_DEFAULT_DURATION)

                if token != self._thumb_token:
                    return

                # 2) 프리뷰용 큰 썸네일 (중앙 프레임) — 1장만
                # FFmpeg 로는 넉넉한 해상도로 추출해두고, UI 표시 시 위젯 크기에 맞춰 리사이즈
                big = self._extract_thumbnails(
                    video_path, count=1,
                    width=self._PREVIEW_FALLBACK_W,
                    height=self._PREVIEW_FALLBACK_H,
                    duration=duration,
                )

                # 3) 스트립 개수: 트랙 길이 / 썸네일 폭
                total_px = max(int(duration * self.TL_PX_PER_SEC) + 40, 800)
                strip_count = max(total_px // self._STRIP_THUMB_W, 1)
                strip = self._extract_thumbnails(
                    video_path, count=strip_count,
                    width=self._STRIP_THUMB_W,
                    height=self._STRIP_THUMB_H,
                    duration=duration,
                )

                if token != self._thumb_token:
                    return

                self.after(0, lambda: self._apply_video_thumbs(
                    token, duration, big, strip, video_path))

                # 4) 스크럽 프록시 캐시 — dense 썸네일 (드래그 전용, 병렬 실행)
                self._build_scrub_cache(video_path, duration)
            except Exception as e:
                self._ui_log(f"[썸네일] 처리 실패: {e}")

        threading.Thread(target=_worker, daemon=True).start()

    # ─────────────────────────────────────────
    # 스크럽 프록시 캐시 (dense 썸네일) — 드래그 시 즉각 반응용
    #   · FFmpeg 한 번 호출로 영상 전체를 JPEG 로 dump
    #   · target_fps=6 → 0.167s 간격 (30fps 기준 5프레임)
    #   · 해상도 400x225 (작게 — 메모리 절약, 드래그 미리보기엔 충분)
    #   · 완료 전엔 기존 ffpyplayer seek 로 폴백
    # ─────────────────────────────────────────
    _SCRUB_CACHE_FPS = 6
    _SCRUB_CACHE_W = 400
    _SCRUB_CACHE_H = 225

    def _build_scrub_cache(self, video_path: str, duration: float):
        """영상 전체를 dense 썸네일로 pre-extract 해 self._scrub_cache_images 에 로드.
        백그라운드 스레드에서 실행 (수 초~수십 초 소요, 영상 길이에 비례)."""
        if not _THUMB_OK:
            return
        self._scrub_cache_token += 1
        token = self._scrub_cache_token
        self._scrub_cache_ready = False

        def _worker():
            import shutil
            try:
                cache_dir = _WORK_DIR / "temp" / "_scrub_cache"
                # 이전 캐시 정리 (영상 바뀌면 stale 방지)
                if cache_dir.exists():
                    try:
                        shutil.rmtree(cache_dir, ignore_errors=True)
                    except Exception:
                        pass
                cache_dir.mkdir(parents=True, exist_ok=True)

                fps = self._SCRUB_CACHE_FPS
                w = self._SCRUB_CACHE_W
                h = self._SCRUB_CACHE_H
                ffmpeg = _get_ffmpeg_path()
                # 단일 FFmpeg 호출로 영상 전체를 dense JPEG 시퀀스로
                # fps 필터 = 초당 N 프레임만 샘플링 (입력 fps 무관 균등)
                cmd = [
                    ffmpeg, "-y", "-loglevel", "error",
                    "-i", str(video_path),
                    "-vf", (
                        f"fps={fps},"
                        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black"
                    ),
                    "-q:v", "5",
                    str(cache_dir / "f_%05d.jpg"),
                ]
                self._ui_log(f"[스크럽캐시] 생성 시작 · {duration:.1f}s × {fps}fps")
                subprocess.run(cmd, capture_output=True, timeout=max(60, int(duration * 2)))

                if token != self._scrub_cache_token:
                    return

                # 로드
                images = []
                for f in sorted(cache_dir.glob("f_*.jpg")):
                    if token != self._scrub_cache_token:
                        return
                    try:
                        images.append(Image.open(f).copy())
                    except Exception:
                        continue

                if token != self._scrub_cache_token:
                    return

                self._scrub_cache_images = images
                self._scrub_cache_interval = 1.0 / fps
                self._scrub_cache_ready = True
                self._ui_log(f"[스크럽캐시] 준비 완료 · {len(images)}장")
            except Exception as e:
                self._ui_log(f"[스크럽캐시] 실패: {e}")

        threading.Thread(target=_worker, daemon=True).start()

    def _display_cached_scrub(self, sec: float) -> bool:
        """캐시에서 sec 에 가장 가까운 썸네일을 프리뷰에 표시.
        · 캐시 없으면 False — 호출자가 폴백 경로로 처리"""
        if not self._scrub_cache_ready or not self._scrub_cache_images:
            return False
        if not _THUMB_OK:
            return False
        idx = int(round(sec / self._scrub_cache_interval))
        idx = max(0, min(idx, len(self._scrub_cache_images) - 1))
        try:
            src = self._scrub_cache_images[idx]
            self._last_preview_pil = src
            fitted = self._fit_to_preview(src, fast=True)
            self._player_frame_photo = ImageTk.PhotoImage(fitted)
            self.preview_label.configure(
                image=self._player_frame_photo, text="")
            return True
        except Exception:
            return False

    def _apply_video_thumbs(self, token: int, duration: float,
                            big_images: list, strip_images: list,
                            video_path: str):
        """메인 스레드에서 PhotoImage 변환 및 위젯 갱신."""
        if token != self._thumb_token:
            return

        self.video_duration = duration
        self._redraw_tl_ruler(duration)

        # 1) 프리뷰 큰 썸네일 — 위젯 크기에 맞춰 가득 채우기
        if big_images and hasattr(self, "preview_label"):
            # 위젯 크기 측정 위해 pending idle tasks 먼저 flush
            try:
                self.preview_label.update_idletasks()
            except Exception:
                pass
            self._last_preview_pil = big_images[0]
            img = self._fit_to_preview(big_images[0])
            self._preview_photo = ImageTk.PhotoImage(img)
            self.preview_label.configure(
                image=self._preview_photo,
                text="",
            )

        # 2) 스트립 렌더
        tc = self.tl_track_canvas
        tc.delete("hint")           # 가이드 문구 제거
        tc.delete("strip")           # 기존 스트립 제거
        self._strip_photos = []
        total_px = max(int(duration * self.TL_PX_PER_SEC) + 40, 800)
        count = len(strip_images)
        if count == 0:
            return
        # 스트립을 트랙 전체 폭에 균등 배치 (슬롯 폭 = total_px / count)
        slot_w = total_px / count
        for i, pil_img in enumerate(strip_images):
            photo = ImageTk.PhotoImage(pil_img)
            self._strip_photos.append(photo)
            x = int(i * slot_w)
            tc.create_image(
                x, 4, anchor="nw",
                image=photo, tags=("strip",),
            )
        # 스트립 위에 반투명 격자 다시 (10초 단위)
        for s in range(0, int(duration) + 1, 10):
            x = s * self.TL_PX_PER_SEC
            tc.create_line(x, 0, x, 120, fill="#000", width=1,
                           tags=("strip",))
        # V1 라벨 — 메인 영상 스트립 좌상단 (V2/A1 와 일관성)
        tc.delete("v1_label")
        tc.create_rectangle(0, 0, 28, 18, fill="#0a0a0a", outline="",
                             tags=("v1_label",))
        tc.create_text(8, 9, text="V1", anchor="w",
                       fill="#3a78d8",
                       font=("Consolas", 9, "bold"),
                       tags=("v1_label",))

        self._ui_log(
            f"[썸네일] {Path(video_path).name} · {duration:.1f}s "
            f"· 스트립 {count}장 생성")

    # ─────────────────────────────────────────
    # 챕터 21-C1: 프리뷰 재생 (비디오 전용, 오디오 OFF)
    # ─────────────────────────────────────────
    _PLAYER_TICK_MS = 33   # ~30fps UI 갱신 주기

    def _on_toggle_play(self):
        """재생/일시정지 버튼."""
        if not _PLAYER_OK:
            self._append_log("[재생] ffpyplayer 미설치 — pip install ffpyplayer")
            return
        if not self.selected_video:
            self._append_log("[재생] 영상을 먼저 선택하세요.")
            return

        # 최초 재생 or 영상 변경 시 새 플레이어 생성
        if self._player is None or self._player_path != self.selected_video:
            self._destroy_player()
            try:
                # 챕터 21-C2: 오디오 복원 — 기본 오디오 출력 장치 사용
                # sync='audio' 로 오디오 기준 싱크 (더 자연스러움)
                ff_opts = {"paused": False, "sync": "audio"}
                self._player = MediaPlayer(self.selected_video, ff_opts=ff_opts)
                self._player_path = self.selected_video
                self._append_log(f"[재생] 시작 · {Path(self.selected_video).name}")
            except Exception as e:
                self._append_log(f"[재생] 플레이어 생성 실패: {e}")
                self._player = None
                return
            self._player_playing = True
            self.btn_play.configure(text="⏸")
            self._schedule_frame_tick()
            return

        # 기존 플레이어 토글
        self._player_playing = not self._player_playing
        try:
            self._player.set_pause(not self._player_playing)
        except Exception:
            pass
        # 스크럽 뒤엔 볼륨이 0 인 채로 남아있을 수 있어 재생 복귀 시 복원
        if self._player_playing:
            try:
                self._player.set_volume(1.0)
            except Exception:
                pass
        self.btn_play.configure(text="⏸" if self._player_playing else "▶")
        if self._player_playing:
            self._schedule_frame_tick()

    def _schedule_frame_tick(self):
        if self._player_after_id is not None:
            try:
                self.after_cancel(self._player_after_id)
            except Exception:
                pass
        self._player_after_id = self.after(self._PLAYER_TICK_MS, self._frame_tick)

    def _frame_tick(self):
        """
        메인 스레드에서 다음 프레임을 당겨와 preview_label 에 그림.
        ffpyplayer 는 내부 스레드로 디코드하므로 Tk 스레드 안전성 문제 없음.
        """
        self._player_after_id = None
        if self._player is None or not self._player_playing:
            return
        # 스크럽 중이면 _frame_tick 진입 차단 (캐시가 preview 담당)
        if getattr(self, "_scrub_dragging", False):
            return

        try:
            frame, val = self._player.get_frame()
        except Exception as e:
            self._append_log(f"[재생] 프레임 획득 실패: {e}")
            self._pause_player()
            return

        # val == 'eof' → 끝까지 재생됨
        if val == "eof":
            self._append_log("[재생] 완료 (EOF)")
            self._pause_player()
            # EOF 상태에서도 버튼은 다시 ▶ 로 돌리고 재시작 대비해 플레이어 해제
            self._destroy_player()
            return

        if frame is not None:
            img, pts = frame
            try:
                w, h = img.get_size()
                data = bytes(img.to_bytearray()[0])
                # ffpyplayer 가 RGB24 로 반환 (기본 out_fmt)
                pil = Image.frombytes("RGB", (w, h), data)
                self._last_preview_pil = pil
                # 프리뷰 영역 크기에 맞춰 가득 채우기 (위젯 실시간 크기 기준)
                pil = self._fit_to_preview(pil)
                self._player_frame_photo = ImageTk.PhotoImage(pil)
                self.preview_label.configure(
                    image=self._player_frame_photo, text="")
                # 시간 라벨 갱신
                dur = self.video_duration or 0
                self.lbl_preview_time.configure(
                    text=f"{self._fmt_ts(pts)} / {self._fmt_ts(dur)}")
                # 챕터 21-C2: 타임라인 재생헤드 위치 갱신
                self._update_playhead(pts)
            except Exception as e:
                self._append_log(f"[재생] 프레임 렌더 실패: {e}")

        # val 이 float(>0) 이면 다음 프레임까지 대기 시간 (초)
        delay_ms = self._PLAYER_TICK_MS
        if isinstance(val, float) and val > 0:
            delay_ms = max(5, int(val * 1000))
        self._player_after_id = self.after(delay_ms, self._frame_tick)

    @staticmethod
    def _fmt_ts(sec: float, ms: bool = False) -> str:
        """초 → 'MM:SS' 또는 'MM:SS.mmm' (ms=True) 표시."""
        try:
            sec = max(0.0, float(sec))
        except Exception:
            sec = 0.0
        whole = int(sec)
        m, s = divmod(whole, 60)
        if ms:
            millis = int(round((sec - whole) * 1000))
            if millis >= 1000:
                millis = 999
            return f"{m:02d}:{s:02d}.{millis:03d}"
        return f"{m:02d}:{s:02d}"

    def _pause_player(self):
        self._player_playing = False
        if hasattr(self, "btn_play"):
            self.btn_play.configure(text="▶")
        if self._player is not None:
            try:
                self._player.set_pause(True)
            except Exception:
                pass

    def _destroy_player(self):
        if self._player_after_id is not None:
            try:
                self.after_cancel(self._player_after_id)
            except Exception:
                pass
            self._player_after_id = None
        if self._player is not None:
            try:
                self._player.close_player()
            except Exception:
                pass
            self._player = None
        self._player_path = None
        self._player_playing = False
        if hasattr(self, "btn_play"):
            self.btn_play.configure(text="▶")
        # 챕터 21-C2: 재생헤드도 초기 위치로
        self._update_playhead(0.0)

    # ─────────────────────────────────────────
    # 챕터 21-C2: 재생헤드(playhead) + 타임라인 클릭 시크
    # ─────────────────────────────────────────
    def _update_playhead(self, sec: float):
        """룰러/트랙 캔버스에 빨간 세로선(재생헤드)을 그 시간 위치로 이동.
        좌표는 float 로 유지해 sub-pixel 스무딩. (int 변환하면 10px=1s 척도에서
        0.1s 단위로 탁탁 끊겨 보임)"""
        try:
            sec = max(0.0, float(sec))
        except Exception:
            sec = 0.0
        self._playhead_sec = sec
        px = self.TL_PX_PER_SEC
        x = sec * px  # float 유지 (0.01s 단위 스무딩)
        # ruler
        rc = self.tl_ruler_canvas
        rc.delete("playhead")
        rc.create_line(x, 0, x, 22, fill="#ff4b4b", width=2,
                       tags=("playhead",))
        # track
        tc = self.tl_track_canvas
        tc.delete("playhead")
        tc.create_line(x, 0, x, 120, fill="#ff4b4b", width=2,
                       tags=("playhead",))
        # 트랙 스크롤 뷰 자동 따라가기 (재생헤드가 화면 밖이면 중앙으로)
        # ⚠ 드래그 중엔 절대 자동 스크롤 금지 — 위젯이 커서 밑에서 밀리면
        #    event.x 가 갑자기 점프해서 sec 매핑이 튐 (25→50→1분 건너뜀 버그)
        if getattr(self, "_scrub_dragging", False):
            return
        try:
            total_w = int(tc.cget("width"))
            if total_w > 0:
                # 캔버스 가시 영역 — timeline (CTkScrollableFrame) 기준이라
                # 간단히 x 비율로 xview_moveto
                frac_left = max(0.0, (x - 200) / max(total_w, 1))
                # 너무 잦은 스크롤은 거슬리므로 20% 단위로만 이동
                if not hasattr(self, "_last_scroll_frac"):
                    self._last_scroll_frac = -1.0
                if abs(frac_left - self._last_scroll_frac) > 0.1:
                    self.timeline._parent_canvas.xview_moveto(frac_left)
                    self._last_scroll_frac = frac_left
        except Exception:
            pass

    # 스크럽 정책 (사용자 피드백 반영):
    #   · 드래그 중: 재생헤드·시간 라벨만 즉시 갱신, **플레이어 시크/오디오 출력 없음**
    #   · 드래그 시작 시 재생중이었으면 일시정지해서 오디오 튐 완전 차단
    #   · 릴리즈 시점에만 단일 accurate seek + 원래 재생중이었으면 재개
    # → "드래그 = 메아리 오디오" 문제 해결

    def _sec_from_event(self, event) -> float:
        """마우스 이벤트 x 좌표 → 초 (0.001s 단위). 캔버스 스크롤 offset 반영."""
        try:
            cx = event.widget.canvasx(event.x)
        except Exception:
            cx = event.x
        sec = max(0.0, cx / self.TL_PX_PER_SEC)
        dur = self.video_duration or 0
        if dur > 0:
            sec = min(sec, max(dur - 0.001, 0.0))
        return round(sec, 3)

    # 드래그 중 프레임 갱신 (ffpyplayer 인메모리 디코더 재사용 → 빠름)
    _SCRUB_FRAME_MS = 15     # accurate seek 비용(~10~30ms) 고려한 현실적 간격
    # (스크럽 프레임 크기는 _fit_to_preview 가 위젯 실시간 크기로 계산)

    def _ensure_scrub_player(self):
        """드래그 중 쓸 플레이어를 준비. 없으면 생성.
        · 드래그 중엔 캐시 썸네일이 preview 를 담당하므로 decoder 는 idle (pause=True)
        · 릴리즈 시 슬로우패스/재생복귀에서 필요할 때만 일시 unpause"""
        if not _PLAYER_OK or not self.selected_video:
            return None
        if self._player is None or self._player_path != self.selected_video:
            self._destroy_player()
            try:
                ff_opts = {"paused": False, "sync": "audio"}
                self._player = MediaPlayer(self.selected_video, ff_opts=ff_opts)
                self._player_path = self.selected_video
            except Exception as e:
                self._append_log(f"[스크럽] 플레이어 준비 실패: {e}")
                self._player = None
                return None
        # 오디오 완전 차단 + decoder 정지 (drag 중엔 프레임 필요없음)
        try:
            self._player.set_volume(0.0)
        except Exception:
            pass
        try:
            self._player.set_pause(True)
        except Exception:
            pass
        return self._player

    def _on_timeline_click(self, event):
        """프레스 — 드래그 세션 시작.
        · 재생 중이든 정지 중이든 동일하게 '정지+스크럽' 상태로 강제 전환
          → 재생 중 드래그도 정지 상태 드래그와 똑같이 부드럽게 따라옴
        · 드래그 프리뷰용 인메모리 플레이어 재사용 (FFmpeg 서브프로세스 X)"""
        sec = self._sec_from_event(event)

        # ① 상태 플래그 먼저 설정 — 잔여 _frame_tick 콜백·race 모두 차단
        self._scrub_was_playing = bool(
            self._player is not None and self._player_playing)
        self._scrub_dragging = True
        self._player_playing = False
        self._scrub_last_frame_ms = 0

        # ② 예약된 _frame_tick 즉시 취소 (정지 모드 진입)
        if self._player_after_id is not None:
            try:
                self.after_cancel(self._player_after_id)
            except Exception:
                pass
            self._player_after_id = None

        # ③ 재생 중이었으면 UI·플레이어를 정지 상태로 동기화 (오디오 끊기·decoder idle)
        if self._scrub_was_playing and hasattr(self, "btn_play"):
            self.btn_play.configure(text="▶")
        # 플레이어 mute + pause (재생 중이었어도 캐시가 preview 담당하므로 decoder 불필요)
        if self._player is not None:
            try:
                self._player.set_volume(0.0)
            except Exception:
                pass
            try:
                self._player.set_pause(True)
            except Exception:
                pass
        else:
            # 플레이어가 아직 없으면 (한 번도 재생 안 한 상태) 스크럽용으로 준비
            self._ensure_scrub_player()

        # ④ 즉시 캐시 썸네일 표시 — 정지·재생 모드 동일 동작
        self._apply_scrub_visual(sec)
        self._request_scrub_frame(sec, force=True)

    def _on_timeline_drag(self, event):
        """드래그 중 — 재생헤드 + 프리뷰 썸네일 동시 추종 (오디오는 무음)."""
        if not getattr(self, "_scrub_dragging", False):
            return
        sec = self._sec_from_event(event)
        self._apply_scrub_visual(sec)
        self._request_scrub_frame(sec, force=False)

    def _on_timeline_release(self, event):
        """릴리즈 — 최종 위치로 accurate seek + 오디오·재생 상태 복원.
        · 재생 복귀 모드: _frame_tick 이 고해상도 그리므로 캐시 썸네일 그대로 유지
        · 정지 복귀 모드: ffpyplayer 로 직접 고해상도 프레임 grab 해 원본 화질 복원"""
        if not getattr(self, "_scrub_dragging", False):
            return
        self._scrub_dragging = False
        sec = self._sec_from_event(event)
        self._apply_scrub_visual(sec)
        # 우선 캐시 프레임으로 즉시 반영 (사용자가 떼는 순간 시각 튕김 없음)
        self._display_cached_scrub(sec)

        if self._player is not None:
            try:
                self._player.seek(sec, relative=False, accurate=True)
            except Exception as e:
                self._append_log(f"[시크] 실패: {e}")
            # 드래그 시작 전에 재생중이었으면 → 오디오 복원 + 재개
            if getattr(self, "_scrub_was_playing", False):
                try:
                    self._player.set_volume(1.0)
                except Exception:
                    pass
                try:
                    self._player.set_pause(False)
                except Exception:
                    pass
                self._player_playing = True
                if hasattr(self, "btn_play"):
                    self.btn_play.configure(text="⏸")
                self._schedule_frame_tick()
            else:
                # 정지 상태: 고해상도 최종 프레임 한 번 뽑아 프리뷰 원본 화질로 복원
                self._grab_scrub_frame(sec)
                try:
                    self._player.set_pause(True)
                except Exception:
                    pass
        self._scrub_was_playing = False

    def _on_timeline_hover(self, event):
        """드래그 아닐 때 커서 따라 MM:SS.mmm 표시."""
        if getattr(self, "_scrub_dragging", False):
            return
        sec = self._sec_from_event(event)
        if hasattr(self, "lbl_timeline_cursor"):
            self.lbl_timeline_cursor.configure(
                text=self._fmt_ts(sec, ms=True))

    def _on_timeline_leave(self, event):
        """마우스 벗어나면 재생헤드 위치로 복귀."""
        if getattr(self, "_scrub_dragging", False):
            return
        sec = getattr(self, "_playhead_sec", 0.0)
        if hasattr(self, "lbl_timeline_cursor"):
            self.lbl_timeline_cursor.configure(
                text=self._fmt_ts(sec, ms=True))

    def _apply_scrub_visual(self, sec: float):
        """재생헤드 + 시간 라벨 갱신 — 프리뷰 하단 MM:SS, 헤더는 MM:SS.mmm."""
        self._update_playhead(sec)
        dur = self.video_duration or 0
        self.lbl_preview_time.configure(
            text=f"{self._fmt_ts(sec, ms=True)} / {self._fmt_ts(dur)}")
        if hasattr(self, "lbl_timeline_cursor"):
            self.lbl_timeline_cursor.configure(
                text=self._fmt_ts(sec, ms=True))

    # ─────────────────────────────────────────
    # 드래그 중 프리뷰 프레임 (인메모리 디코더 재사용 — 빠름)
    #   기존 ffpyplayer.MediaPlayer 는 이미 디코더를 들고 있음:
    #   seek(accurate=False) → get_frame() 수 ms 로 완료.
    #   FFmpeg 서브프로세스 방식(60~120ms)보다 10~20배 빠름.
    # ─────────────────────────────────────────
    def _request_scrub_frame(self, sec: float, force: bool):
        """쓰로틀된 프레임 추출 요청.
        ⚡ FAST PATH: 스크럽 캐시가 준비됐으면 배열 조회로 즉시 표시 (throttle 무시)
                      — ffpyplayer seek 없이 수 ms 내 완료, 드래그와 완벽 동기화
        🐢 SLOW PATH: 캐시 준비 전엔 ffpyplayer accurate seek 로 폴백 (쓰로틀 적용)"""
        import time
        if not _THUMB_OK:
            return
        # FAST PATH: 캐시 히트 — 바로 표시하고 끝
        if self._display_cached_scrub(sec):
            return
        # SLOW PATH: ffpyplayer seek 기반
        now_ms = int(time.monotonic() * 1000)
        last = getattr(self, "_scrub_last_frame_ms", 0)
        self._scrub_pending_sec = sec
        if not force and (now_ms - last) < self._SCRUB_FRAME_MS:
            # 쓰로틀로 스킵 — 마지막에 한 번 더 반영되도록 예약
            if not getattr(self, "_scrub_pending_scheduled", False):
                self._scrub_pending_scheduled = True
                self.after(self._SCRUB_FRAME_MS, self._flush_pending_scrub)
            return
        self._scrub_last_frame_ms = now_ms
        self._grab_scrub_frame(sec)

    def _flush_pending_scrub(self):
        """쓰로틀로 미룬 마지막 위치 반영."""
        self._scrub_pending_scheduled = False
        if not getattr(self, "_scrub_dragging", False):
            return
        sec = getattr(self, "_scrub_pending_sec", None)
        if sec is None:
            return
        self._request_scrub_frame(sec, force=True)

    def _grab_scrub_frame(self, sec: float):
        """실제 프레임 grab — ffpyplayer 인메모리 디코더로.
        ⚠ ffpyplayer 는 seek 직후에도 버퍼된 이전 프레임을 먼저 반환할 수 있음.
           → 반환된 frame 의 pts 를 target sec 와 비교해, 오차 0.2s 이내일 때만 채택.
           → 오차 크면 stale 이라 버리고 폴링 계속.
        · accurate=True: 정확한 타겟 프레임까지 실제 디코드
        · NEAREST 리샘플링 (드래그 품질 희생, 3~5배 빠름)
        · 최대 20회 × 1.5ms = ~30ms 예산 (충분히 빠르고 정확)"""
        player = self._player or self._ensure_scrub_player()
        if player is None:
            return
        # get_frame 이 프레임 반환하려면 decoder 가 돌아야 함 → 일시 unpause
        try:
            player.set_pause(False)
        except Exception:
            pass
        try:
            player.seek(sec, relative=False, accurate=True)
        except Exception:
            try:
                player.set_pause(True)
            except Exception:
                pass
            return

        frame = None
        import time as _t
        tolerance = 0.2  # 200ms 허용 (편집용 드래그 시각 동기화엔 충분)
        for _ in range(20):
            try:
                f, val = player.get_frame(show=True)
            except Exception:
                return
            if val == "eof":
                return
            if f is None:
                _t.sleep(0.0015)
                continue
            # 프레임의 pts 가 target 근처인지 확인 (stale 프레임 버리기)
            try:
                _img, pts = f
                if abs(float(pts) - float(sec)) <= tolerance:
                    frame = f
                    break
                # 너무 앞선 프레임(큰 pts) 이면 accept — 이미 타겟 지나침
                if float(pts) > float(sec) + tolerance:
                    frame = f
                    break
            except Exception:
                frame = f
                break
            _t.sleep(0.0015)

        # 슬로우패스에서 grab 끝나면 다시 pause 로 복귀 (드래그 중 decoder idle 유지)
        # 단, 스크럽 드래그 중이 아니고 재생 상태면 건드리지 않음 (release 흐름에서 재개)
        if getattr(self, "_scrub_dragging", False):
            try:
                player.set_pause(True)
            except Exception:
                pass

        if frame is None:
            # 이번 프레임은 패스 — throttle 카운터 리셋해서 바로 다음에 재시도 허용
            self._scrub_last_frame_ms = 0
            return
        img, pts = frame
        try:
            w, h = img.get_size()
            data = bytes(img.to_bytearray()[0])
            pil = Image.frombytes("RGB", (w, h), data)
            self._last_preview_pil = pil
            # 드래그 중: NEAREST 고속 리샘플링
            pil = self._fit_to_preview(pil, fast=True)
            self._player_frame_photo = ImageTk.PhotoImage(pil)
            self.preview_label.configure(
                image=self._player_frame_photo, text="")
        except Exception:
            pass

    # ─────────────────────────────────────────
    # 로그 박스 (4줄 고정 + 휠 스크롤 + 팝업 확대 버튼)
    # ─────────────────────────────────────────
    def _build_center(self, parent):
        log_wrap = ctk.CTkFrame(parent, fg_color="transparent")
        log_wrap.grid(row=3, column=0, sticky="ew", padx=16, pady=(2, 4))
        log_wrap.grid_columnconfigure(0, weight=1)

        # 헤더: 라벨 + 🗖 확대 버튼 + 🗑 지우기 버튼
        head = ctk.CTkFrame(log_wrap, fg_color="transparent", height=22)
        head.grid(row=0, column=0, sticky="ew")
        head.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            head, text="📋 로그",
            anchor="w", font=("Segoe UI", 10, "bold"),
            text_color=("gray30", "gray70"),
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            head, text="🗑 지우기", width=70, height=22,
            fg_color="transparent", border_width=1,
            font=("Segoe UI", 10),
            command=self._clear_log,
        ).grid(row=0, column=1, padx=(4, 4))

        ctk.CTkButton(
            head, text="🗖 확대", width=70, height=22,
            fg_color="transparent", border_width=1,
            font=("Segoe UI", 10),
            command=self._open_log_popup,
        ).grid(row=0, column=2)

        # 로그 박스 본체 — 6~7줄 높이 (마우스 휠로 과거 로그 스크롤)
        self.log_box = ctk.CTkTextbox(
            log_wrap, state="disabled", wrap="word",
            font=("Consolas", 11),
            height=130,   # ≈ 6~7줄 (이전 90 → 가독성 향상)
        )
        self.log_box.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        self._append_log("[안내] 바이브편집 (챕터 21-A 통합뷰) 실행됨.")
        self._append_log("       영상/이미지/오디오를 드롭하거나 상단 「영상 선택」으로 불러오세요.")
        self._append_log("       예) '30초부터 1분까지 자르고 2배속으로'")
        self._append_log("       🗖 확대 버튼으로 로그 팝업 / 🗑 로 지우기.")

    # ─────────────────────────────────────────
    # 하단: 채팅 입력 + 전송
    # ─────────────────────────────────────────
    def _build_bottom_bar(self, parent):
        bottom = ctk.CTkFrame(parent, corner_radius=0)
        # row 0: 상단바 / 1: 프리뷰 / 2: 타임라인 / 3: 로그 / 4: 채팅 입력
        bottom.grid(row=4, column=0, sticky="ew")
        bottom.grid_columnconfigure(0, weight=1)

        self.entry_cmd = ctk.CTkEntry(
            bottom,
            placeholder_text="예) 1분10초부터 1분50초까지 logo.png 좌측하단",
            height=32,
        )
        self.entry_cmd.grid(row=0, column=0, padx=(16, 8), pady=6, sticky="ew")
        self.entry_cmd.bind("<Return>", lambda _e: self._on_send())

        self.btn_send = ctk.CTkButton(
            bottom, text="전송", width=80, height=32,
            command=self._on_send,
        )
        self.btn_send.grid(row=0, column=1, padx=(0, 16), pady=6)

    # ─────────────────────────────────────────
    # 드래그앤드롭 셋업
    # ─────────────────────────────────────────
    def _setup_dnd(self):
        """창 전체 + 로그 영역을 드롭 타겟으로 등록."""
        for widget in (self, self.log_box):
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self._on_drop)

    def _parse_drop_data(self, data: str) -> list[Path]:
        """
        tkinterdnd2 가 전달하는 문자열에서 파일 경로 리스트 추출.
        공백 포함 경로는 {중괄호} 로 감싸져 있음.
        """
        paths: list[str] = []
        buf = ""
        in_brace = False
        for ch in data:
            if ch == "{":
                in_brace = True
                buf = ""
            elif ch == "}":
                in_brace = False
                paths.append(buf)
                buf = ""
            elif ch == " " and not in_brace:
                if buf:
                    paths.append(buf)
                    buf = ""
            else:
                buf += ch
        if buf:
            paths.append(buf)
        return [Path(p) for p in paths if p]

    def _on_drop(self, event):
        """드롭된 파일을 종류별로 분류해 상태에 반영."""
        paths = self._parse_drop_data(event.data)
        if not paths:
            return

        for p in paths:
            if not p.exists():
                self._append_log(f"[드롭·무시] 존재하지 않음: {p}")
                continue

            kind = _classify(p)
            full = str(p.resolve())

            if kind == "video":
                self.selected_video = full
                self.lbl_video.configure(text=p.name,
                                          text_color=("gray10", "gray90"))
                self._append_log(f"[드롭·영상] {full}")
                # 챕터 21-A 재설계: 프리뷰 라벨 갱신
                if hasattr(self, "preview_label"):
                    self.preview_label.configure(
                        image="",
                        text=f"🎬  {p.name}\n\n(썸네일 추출 중...)"
                    )
                # 챕터 21-B: 썸네일/스트립 생성
                self._load_video_for_timeline(full)
                # 챕터 22-A: 미디어 라이브러리 등록
                self._register_media(full)
            elif kind == "image":
                if full not in self.dropped_images:
                    self.dropped_images.append(full)
                self._append_log(f"[드롭·이미지] {full}")
                self._register_media(full)
            elif kind == "audio":
                if full not in self.dropped_audios:
                    self.dropped_audios.append(full)
                self._append_log(f"[드롭·오디오] {full}")
                self._register_media(full)
            else:
                self._append_log(f"[드롭·기타] {full}")

    # ─────────────────────────────────────────
    # 이벤트: 영상 선택
    # ─────────────────────────────────────────
    def _on_choose_video(self):
        path = filedialog.askopenfilename(
            title="영상 파일 선택",
            filetypes=[
                ("영상 파일", "*.mp4 *.mov *.avi *.mkv *.webm"),
                ("모든 파일", "*.*"),
            ],
        )
        if not path:
            return
        self.selected_video = path
        self.lbl_video.configure(text=Path(path).name,
                                  text_color=("gray10", "gray90"))
        msg = f"[영상 선택] {path}"
        print(msg)
        self._append_log(msg)
        # 챕터 21-A 재설계: 프리뷰 라벨 갱신
        if hasattr(self, "preview_label"):
            self.preview_label.configure(
                image="",
                text=f"🎬  {Path(path).name}\n\n(썸네일 추출 중...)"
            )
        # 챕터 21-B: 썸네일/스트립 생성
        self._load_video_for_timeline(path)
        # 챕터 22-A: 미디어 라이브러리 등록
        self._register_media(path)

    # ─────────────────────────────────────────
    # 이벤트: output 폴더 열기
    # ─────────────────────────────────────────
    def _on_open_output(self):
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        path = str(OUTPUT_DIR)
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
            self._append_log(f"[열기] {path}")
        except Exception as e:
            self._append_log(f"[에러] 폴더 열기 실패: {e}")

    # ─────────────────────────────────────────
    # 이벤트: 전송 (백엔드 실행)
    # ─────────────────────────────────────────
    def _on_send(self):
        if self.is_running:
            self._append_log("[중복] 이전 작업이 아직 진행 중입니다.")
            return

        text = self.entry_cmd.get().strip()
        if not text:
            return

        # 챕터 16-A: "/키워드" → 등록된 command 로 치환
        expanded = self._expand_trigger(text)
        if expanded != text:
            self._append_log(f"[트리거] {text} → {expanded}")
            text = expanded

        self.entry_cmd.delete(0, "end")
        self._append_log(f"> {text}")
        print(f"[전송] {text}")

        # 실행 잠금 + 버튼 비활성화
        self.is_running = True
        self.btn_send.configure(state="disabled", text="실행 중...")

        # 백그라운드 스레드로 편집 수행 (UI 프리즈 방지)
        thread = threading.Thread(
            target=self._run_pipeline_bg,
            args=(text, self.selected_video),
            daemon=True,
        )
        thread.start()

    # ─────────────────────────────────────────
    # 백그라운드 워커: 파싱 → 엔진 실행
    # ─────────────────────────────────────────
    def _run_pipeline_bg(self, command: str, selected_video: str | None):
        try:
            # 1) 자연어 → workflow JSON
            self._ui_log("[1/3] 자연어 파싱 중...")
            parsed = parse_workflow(command, verbose=False)
            if parsed is None:
                # 22-E 보강: 친절한 안내 — 가능한 원인과 대처
                self._ui_log(
                    "[실패] 명령어를 이해하지 못했습니다.\n"
                    "  · AI 프로바이더(Gemini/Mistral/OpenAI/Grok) "
                    "가 모두 응답 실패했거나 키 미설정\n"
                    "  · 로컬 폴백도 명령 패턴을 인식 못함\n"
                    "  → ⚙ 설정 → API 키 등록 후 재시도\n"
                    "  → 또는 명확한 표현 시도: "
                    "'0초부터 5초까지 잘라줘', '2배속으로 만들어줘', "
                    "'30초부터 1분까지 자르고 2배속으로'"
                )
                return

            steps = parsed.get("steps", [])
            if not steps:
                self._ui_log("[실패] 실행 가능한 단계가 없습니다.")
                return

            self._ui_log(f"       → {len(steps)}단계 워크플로우: "
                         f"{[s.get('intent') for s in steps]}")

            # 2) 경로 보정 + 선택 영상 / 드롭 자산 주입
            self._ui_log("[2/3] 경로 보정 중...")
            resolved = []
            for i, step in enumerate(steps):
                rs = _resolve_paths(step)
                # 첫 단계에 한해 UI에서 선택한 영상을 input_video 로 덮어쓰기
                if i == 0 and selected_video and "input_videos" not in rs:
                    if self._is_default_video(rs.get("input_video"), step.get("input_video")):
                        rs["input_video"] = selected_video
                # 드롭된 이미지·오디오로 경로 보정 (파일명 매칭 또는 누락 자산 자동 주입)
                rs = self._inject_dropped_assets(rs)
                resolved.append(rs)
                self._ui_log(f"       step[{i+1}] {rs.get('intent')}")

            # 타임라인 카드 렌더링 (대기 상태)
            self.after(0, lambda r=resolved: self._render_timeline(r))

            # 3) 엔진 실행 — step-by-step (run_pipeline 로직을 복제해 단계별 출력 추적)
            self._ui_log("[3/3] 엔진 실행 중... (시간이 걸릴 수 있습니다)")
            last_output: str | None = None
            final_output: str | None = None
            for i, step in enumerate(resolved):
                cfg = dict(step)
                # 체이닝: 첫 단계 이후로는 이전 출력을 input_video 로
                if i > 0 and last_output and "input_videos" not in cfg:
                    cfg["input_video"] = last_output

                self.after(0, lambda idx=i: self._update_step_status(idx, "running"))
                self._ui_log(f"       ▶ step[{i+1}/{len(resolved)}] {cfg.get('intent')}")
                try:
                    out_path = run_from_json(cfg)
                except Exception as e:
                    self.after(0, lambda idx=i, msg=str(e):
                               self._update_step_status(idx, "error", msg))
                    raise
                last_output = out_path
                final_output = out_path
                self.after(0, lambda idx=i, op=out_path:
                           self._update_step_status(idx, "done", output=op))

            if final_output:
                out = Path(final_output)
                sz_mb = out.stat().st_size / (1024 * 1024) if out.exists() else 0
                self._ui_log(f"[완료] 산출물: {out.name} ({sz_mb:.2f} MB)")
                self._ui_log(f"       경로: {final_output}")

        except Exception as e:
            self._ui_log(f"[에러] 실행 중 예외: {type(e).__name__}: {e}")

        finally:
            # UI 상태 복원 — 메인 스레드에서
            self.after(0, self._finish_running)

    # ─────────────────────────────────────────
    # 챕터 21-D: 드래그로 수정된 카드로 재실행
    # ─────────────────────────────────────────
    def _on_rerun_edited(self):
        if self.is_running:
            self._append_log("[재실행] 이미 작업 진행 중입니다.")
            return
        if not self.edited_steps:
            self._append_log("[재실행] 편집할 단계가 없습니다. 먼저 명령을 실행하세요.")
            return
        # input_video 주입: 첫 단계에 선택 영상
        import copy
        steps = [copy.deepcopy(s) for s in self.edited_steps]
        if steps and self.selected_video and "input_videos" not in steps[0]:
            steps[0]["input_video"] = self.selected_video
        steps = [self._inject_dropped_assets(s) for s in steps]

        self.is_running = True
        self.btn_send.configure(state="disabled", text="실행 중...")
        self.btn_rerun.configure(state="disabled")
        self._append_log(f"[재실행] 수정된 {len(steps)}단계 적용 중...")
        threading.Thread(
            target=self._run_edited_pipeline_bg,
            args=(steps,),
            daemon=True,
        ).start()

    def _run_edited_pipeline_bg(self, resolved: list[dict]):
        """수정된 steps 를 파싱 단계 건너뛰고 바로 엔진 실행."""
        try:
            self.after(0, lambda r=resolved: self._render_timeline(r))
            last_output: str | None = None
            final_output: str | None = None
            for i, step in enumerate(resolved):
                cfg = dict(step)
                if i > 0 and last_output and "input_videos" not in cfg:
                    cfg["input_video"] = last_output
                self.after(0, lambda idx=i: self._update_step_status(idx, "running"))
                self._ui_log(
                    f"       ▶ step[{i+1}/{len(resolved)}] {cfg.get('intent')} "
                    f"({cfg.get('start_sec', '-')}s → {cfg.get('end_sec', '-')}s)")
                try:
                    out_path = run_from_json(cfg)
                except Exception as e:
                    self.after(0, lambda idx=i, msg=str(e):
                               self._update_step_status(idx, "error", msg))
                    raise
                last_output = out_path
                final_output = out_path
                self.after(0, lambda idx=i, op=out_path:
                           self._update_step_status(idx, "done", output=op))
            if final_output:
                out = Path(final_output)
                sz_mb = out.stat().st_size / (1024 * 1024) if out.exists() else 0
                self._ui_log(f"[재실행·완료] 산출물: {out.name} ({sz_mb:.2f} MB)")
        except Exception as e:
            self._ui_log(f"[재실행·에러] {type(e).__name__}: {e}")
        finally:
            self.after(0, self._finish_running)

    # ─────────────────────────────────────────
    # 트리거 (챕터 16-A)
    # ─────────────────────────────────────────
    def _expand_trigger(self, text: str) -> str:
        """
        "/키워드" 또는 "/키워드 추가텍스트" 로 시작하면 등록된 command 로 치환.
        일치하지 않으면 원문 그대로 반환.
        """
        if not text.startswith("/"):
            return text
        # 공백 기준 첫 토큰에서 / 제거한 것이 키워드
        first, _, rest = text.partition(" ")
        keyword = first[1:].strip()
        if not keyword:
            return text
        for t in self.triggers:
            if t.get("keyword", "").strip() == keyword:
                cmd = t.get("command", "").strip()
                return f"{cmd} {rest}".strip() if rest else cmd
        return text

    def _on_open_triggers(self):
        """트리거 관리 팝업 창."""
        if self.trigger_win is not None and self.trigger_win.winfo_exists():
            self.trigger_win.lift()
            self.trigger_win.focus()
            return

        win = ctk.CTkToplevel(self)
        win.title("트리거 관리 (챕터 16-A · 16-B)")
        win.geometry("620x540")
        win.transient(self)
        self.trigger_win = win

        # 안내
        hotkey_note = (
            "  · 핫키 형식: 'ctrl+alt+i' 등 (keyboard 라이브러리 문법, 빈 칸이면 미바인딩)"
            if _HOTKEY_OK else
            "  · 핫키 기능 비활성(keyboard 미설치) — pip install keyboard 후 재실행"
        )
        ctk.CTkLabel(
            win,
            text=(
                "채팅창에 \"/키워드\" 로 입력하면 등록된 명령어로 치환되어 실행됩니다.\n"
                + hotkey_note
            ),
            anchor="w", justify="left",
            text_color=("gray30", "gray70"),
        ).pack(fill="x", padx=16, pady=(12, 4))

        # 목록 영역
        list_frame = ctk.CTkScrollableFrame(win, height=240)
        list_frame.pack(fill="both", expand=True, padx=16, pady=8)

        # 입력 영역
        form = ctk.CTkFrame(win)
        form.pack(fill="x", padx=16, pady=(0, 8))
        form.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(form, text="키워드", width=70).grid(row=0, column=0,
                                                         padx=(10, 6), pady=6)
        ent_key = ctk.CTkEntry(form, placeholder_text="예) 인트로")
        ent_key.grid(row=0, column=1, padx=(0, 10), pady=6, sticky="ew")

        ctk.CTkLabel(form, text="명령어", width=70).grid(row=1, column=0,
                                                         padx=(10, 6), pady=6)
        ent_cmd = ctk.CTkEntry(form, placeholder_text="예) 0초부터 10초까지 잘라줘")
        ent_cmd.grid(row=1, column=1, padx=(0, 10), pady=6, sticky="ew")

        # 챕터 16-B: 핫키 입력
        ctk.CTkLabel(form, text="핫키", width=70).grid(row=2, column=0,
                                                        padx=(10, 6), pady=6)
        ent_hot = ctk.CTkEntry(
            form,
            placeholder_text="예) ctrl+alt+i (비워두면 핫키 없음)",
        )
        ent_hot.grid(row=2, column=1, padx=(0, 10), pady=6, sticky="ew")
        if not _HOTKEY_OK:
            ent_hot.configure(state="disabled")

        def refresh_list():
            for child in list_frame.winfo_children():
                child.destroy()
            if not self.triggers:
                ctk.CTkLabel(
                    list_frame, text="(등록된 트리거 없음)",
                    text_color=("gray50", "gray60"),
                ).pack(padx=10, pady=20)
                return
            for idx, t in enumerate(self.triggers):
                row = ctk.CTkFrame(list_frame, fg_color=("gray88", "gray22"))
                row.pack(fill="x", padx=4, pady=3)
                ctk.CTkLabel(
                    row, text=f"/{t.get('keyword','')}",
                    width=100, anchor="w",
                    font=("Segoe UI", 11, "bold"),
                ).pack(side="left", padx=(10, 6), pady=6)
                ctk.CTkLabel(
                    row, text=t.get("command", ""),
                    anchor="w", justify="left",
                ).pack(side="left", fill="x", expand=True, pady=6)
                # 핫키 배지 (있을 때만)
                hk = (t.get("hotkey") or "").strip()
                if hk:
                    ctk.CTkLabel(
                        row, text=f"⌨ {hk}",
                        width=110, anchor="e",
                        font=("Consolas", 10, "bold"),
                        text_color=("#1f6aa5", "#4aa3e0"),
                    ).pack(side="right", padx=(0, 6), pady=6)
                ctk.CTkButton(
                    row, text="삭제", width=60, height=26,
                    fg_color="transparent", border_width=1,
                    command=lambda i=idx: remove_at(i),
                ).pack(side="right", padx=(6, 10), pady=6)

        def remove_at(i: int):
            if 0 <= i < len(self.triggers):
                removed = self.triggers.pop(i)
                save_triggers(self.triggers)
                self._append_log(f"[트리거·삭제] /{removed.get('keyword','')}")
                self._reload_hotkeys()   # 16-B: 핫키도 재바인딩
                refresh_list()

        def add_trigger():
            kw = ent_key.get().strip().lstrip("/")
            cmd = ent_cmd.get().strip()
            hk = ent_hot.get().strip().lower()
            if not kw or not cmd:
                messagebox.showwarning("입력 필요",
                                       "키워드와 명령어를 모두 입력하세요.",
                                       parent=win)
                return
            # 핫키 중복 체크 (다른 트리거가 같은 핫키를 이미 사용 중이면 경고)
            if hk:
                for t in self.triggers:
                    if t.get("keyword") != kw and (t.get("hotkey") or "").lower() == hk:
                        messagebox.showwarning(
                            "핫키 중복",
                            f"핫키 '{hk}' 는 /{t.get('keyword')} 에서 이미 사용 중입니다.",
                            parent=win,
                        )
                        return
            # 중복 키워드는 덮어쓰기
            for t in self.triggers:
                if t.get("keyword") == kw:
                    t["command"] = cmd
                    t["hotkey"]  = hk
                    break
            else:
                self.triggers.append({"keyword": kw, "command": cmd, "hotkey": hk})
            save_triggers(self.triggers)
            hk_suffix = f"  (핫키: {hk})" if hk else ""
            self._append_log(f"[트리거·등록] /{kw} → {cmd}{hk_suffix}")
            ent_key.delete(0, "end")
            ent_cmd.delete(0, "end")
            ent_hot.delete(0, "end")
            self._reload_hotkeys()   # 16-B: 핫키 재바인딩
            refresh_list()

        btns = ctk.CTkFrame(win, fg_color="transparent")
        btns.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkButton(btns, text="추가 / 저장", command=add_trigger).pack(
            side="left", padx=(0, 6))
        ctk.CTkButton(
            btns, text="닫기", fg_color="transparent", border_width=1,
            command=win.destroy,
        ).pack(side="right")

        refresh_list()

    # ─────────────────────────────────────────
    # API 키 설정 UI (챕터 17-A + 17-B)
    #   17-A: API 키 입력/저장, 마스킹
    #   17-B: 활성 토글, 순서 변경(↑↓), 연결 테스트, 기본 provider 표시
    # ─────────────────────────────────────────
    def _on_open_settings(self):
        """멀티 프로바이더 config.json 을 관리하는 팝업."""
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus()
            return

        cfg = load_config()
        providers = cfg.get("providers", {})
        priority_cfg = cfg.get("priority") or [p[0] for p in PROVIDER_KEYS]

        # UI 상 순서: config.priority 에 있는 것 먼저 (그 순서대로),
        # 그 뒤에 PROVIDER_KEYS 중 priority 에 없는 것들. local 은 제외(폴백 전용).
        all_ids = [p[0] for p in PROVIDER_KEYS]
        ordered = [p for p in priority_cfg if p in all_ids]
        for p in all_ids:
            if p not in ordered:
                ordered.append(p)

        # 활성 여부: priority 에 들어있으면 활성
        active_state: dict[str, bool] = {
            p: (p in priority_cfg) for p in all_ids
        }

        win = ctk.CTkToplevel(self)
        win.title("API 키 설정 (챕터 17-A · 17-B)")
        win.geometry("760x600")
        win.transient(self)
        self.settings_win = win

        ctk.CTkLabel(
            win,
            text=(
                "멀티 AI 프로바이더 관리 — 맨 위가 기본(default), 아래로 순차 폴백.\n"
                "  · 체크 해제 시 priority 에서 제외 (호출 대상에서 빠짐)\n"
                "  · ↑/↓ 로 순서 변경 · 🔌 로 실제 연결 테스트 · 👁 로 키 보임 토글\n"
                "  · 모든 API 가 실패하면 providers/local.py (정규식 폴백)이 자동 처리"
            ),
            anchor="w", justify="left",
            text_color=("gray30", "gray70"),
        ).pack(fill="x", padx=16, pady=(12, 4))

        body = ctk.CTkScrollableFrame(win, height=400)
        body.pack(fill="both", expand=True, padx=16, pady=8)

        state: dict = {
            "order": ordered,              # 현재 UI 순서 (provider id 리스트)
            "active": active_state,        # 활성 체크 상태
            "entries": {},                 # pid → CTkEntry
            "cards": {},                   # pid → card frame + 위젯들
            "body": body,
        }

        def rerender():
            self._render_provider_cards(state, providers, cfg)

        state["rerender"] = rerender
        self._settings_state = state   # _update_test_status 용 참조
        rerender()

        # 저장 / 닫기 버튼
        btns = ctk.CTkFrame(win, fg_color="transparent")
        btns.pack(fill="x", padx=16, pady=(0, 12))

        def do_save():
            latest = load_config()
            latest.setdefault("providers", {})
            for pid in [p[0] for p in PROVIDER_KEYS]:
                ent = state["entries"].get(pid)
                if ent is None:
                    continue
                new_key = ent.get().strip()
                latest["providers"].setdefault(pid, {})
                latest["providers"][pid]["api_key"] = new_key
                if pid == "gemini" and new_key:
                    latest["gemini_api_key"] = new_key
            # priority: 활성 체크된 provider 를 UI 순서대로 + local 은 항상 맨 끝
            new_priority = [
                p for p in state["order"] if state["active"].get(p)
            ]
            if "local" not in new_priority:
                new_priority.append("local")
            latest["priority"] = new_priority
            save_config(latest)

            filled = sum(
                1 for pid in [p[0] for p in PROVIDER_KEYS]
                if (state["entries"][pid].get().strip() if pid in state["entries"] else "")
            )
            self._append_log(
                f"[설정·저장] API 키 {filled}개 · priority={new_priority}"
            )
            messagebox.showinfo(
                "저장 완료",
                f"API 키 {filled}개, priority 순서 {len(new_priority)}개가 저장되었습니다.",
                parent=win,
            )

        ctk.CTkButton(btns, text="💾 저장", command=do_save).pack(
            side="left", padx=(0, 6))
        ctk.CTkButton(
            btns, text="닫기", fg_color="transparent", border_width=1,
            command=win.destroy,
        ).pack(side="right")

    def _render_provider_cards(self, state: dict, providers: dict, cfg: dict):
        """설정 창 안 provider 카드 목록을 현재 state['order'] 대로 재렌더링."""
        body = state["body"]
        # 기존 위젯 제거 (entry 값은 저장 후 복원)
        saved_keys = {
            pid: (ent.get() if ent.winfo_exists() else "")
            for pid, ent in state["entries"].items()
        }
        saved_visible = {
            pid: card.get("key_visible", False)
            for pid, card in state["cards"].items()
        }
        saved_status = {
            pid: card.get("status_text", "")
            for pid, card in state["cards"].items()
        }
        for child in body.winfo_children():
            child.destroy()
        state["entries"].clear()
        state["cards"].clear()

        label_map = {pid: (label, url) for pid, label, url in PROVIDER_KEYS}

        for idx, pid in enumerate(state["order"]):
            label, url = label_map.get(pid, (pid, ""))

            # 기존 config 또는 저장된 입력값
            initial_key = saved_keys.get(pid)
            if initial_key is None:
                p_cfg = providers.get(pid, {})
                initial_key = p_cfg.get("api_key", "") or ""
                if pid == "gemini" and not initial_key:
                    initial_key = cfg.get("gemini_api_key", "") or ""

            is_default = (idx == 0 and state["active"].get(pid))

            card = ctk.CTkFrame(body, fg_color=("gray88", "gray20"))
            card.pack(fill="x", padx=4, pady=4)
            card.grid_columnconfigure(3, weight=1)

            # ── row 0: 헤더 (체크박스 + 레이블 + 기본 뱃지 + ↑↓) ──
            chk_var = ctk.BooleanVar(value=state["active"].get(pid, False))

            def _on_toggle(p=pid, v=chk_var):
                state["active"][p] = bool(v.get())
                state["rerender"]()

            chk = ctk.CTkCheckBox(
                card, text="", width=20, variable=chk_var,
                command=_on_toggle,
            )
            chk.grid(row=0, column=0, padx=(10, 4), pady=(8, 2))

            title_text = f"{label}"
            if is_default:
                title_text = f"{label}  ★ 기본"
            ctk.CTkLabel(
                card, text=title_text,
                anchor="w", font=("Segoe UI", 12, "bold"),
                text_color=(("#1f6aa5", "#4aa3e0") if is_default else ("gray10", "gray90")),
            ).grid(row=0, column=1, columnspan=2, sticky="w",
                   padx=(0, 6), pady=(8, 2))

            # ↑ ↓ 순서 변경
            up_btn = ctk.CTkButton(
                card, text="↑", width=30, height=26,
                fg_color="transparent", border_width=1,
                command=lambda p=pid: self._move_provider(state, p, -1),
            )
            up_btn.grid(row=0, column=4, padx=(0, 2), pady=(6, 0))
            if idx == 0:
                up_btn.configure(state="disabled")

            dn_btn = ctk.CTkButton(
                card, text="↓", width=30, height=26,
                fg_color="transparent", border_width=1,
                command=lambda p=pid: self._move_provider(state, p, +1),
            )
            dn_btn.grid(row=0, column=5, padx=(0, 10), pady=(6, 0))
            if idx == len(state["order"]) - 1:
                dn_btn.configure(state="disabled")

            # ── row 1: API 키 입력 + 👁 토글 + 🔌 테스트 ──
            ctk.CTkLabel(card, text="API 키", width=60).grid(
                row=1, column=0, columnspan=2, padx=(10, 6), pady=4, sticky="w")

            ent = ctk.CTkEntry(card)
            if initial_key:
                ent.insert(0, initial_key)
            key_visible = saved_visible.get(pid, False)
            ent.configure(show="" if key_visible else "•")
            ent.grid(row=1, column=2, columnspan=2, padx=(0, 6),
                     pady=4, sticky="ew")

            eye_btn = ctk.CTkButton(
                card, text=("🙈" if key_visible else "👁"),
                width=36, height=28,
                fg_color="transparent", border_width=1,
            )

            def _toggle_eye(p=pid, e=ent, b=eye_btn):
                card_info = state["cards"].get(p, {})
                vis = not card_info.get("key_visible", False)
                card_info["key_visible"] = vis
                e.configure(show="" if vis else "•")
                b.configure(text="🙈" if vis else "👁")

            eye_btn.configure(command=_toggle_eye)
            eye_btn.grid(row=1, column=4, padx=(0, 2), pady=4)

            test_btn = ctk.CTkButton(
                card, text="🔌", width=36, height=28,
                fg_color="transparent", border_width=1,
                command=lambda p=pid: self._test_provider(state, p),
            )
            test_btn.grid(row=1, column=5, padx=(0, 10), pady=4)

            # ── row 2: 키 발급 링크 + 상태 라벨 ──
            ctk.CTkLabel(
                card, text=f"키 발급: {url}",
                anchor="w", font=("Consolas", 9),
                text_color=("gray50", "gray60"),
            ).grid(row=2, column=0, columnspan=4, sticky="w",
                   padx=10, pady=(0, 8))

            status_lbl = ctk.CTkLabel(
                card, text=saved_status.get(pid, ""),
                anchor="e", font=("Segoe UI", 10, "bold"),
                text_color=("gray40", "gray70"),
            )
            status_lbl.grid(row=2, column=4, columnspan=2, sticky="e",
                            padx=(0, 10), pady=(0, 8))

            state["entries"][pid] = ent
            state["cards"][pid] = {
                "frame": card,
                "status_lbl": status_lbl,
                "status_text": saved_status.get(pid, ""),
                "key_visible": key_visible,
                "test_btn": test_btn,
            }

    def _move_provider(self, state: dict, pid: str, delta: int):
        """provider 카드 순서 이동 (delta=-1 위, +1 아래)."""
        order = state["order"]
        if pid not in order:
            return
        i = order.index(pid)
        j = i + delta
        if j < 0 or j >= len(order):
            return
        order[i], order[j] = order[j], order[i]
        state["rerender"]()

    def _test_provider(self, state: dict, pid: str):
        """🔌 실제 provider 에 핑을 날려 응답 가능 여부 확인 (백그라운드 스레드)."""
        card = state["cards"].get(pid)
        if not card:
            return
        # 최신 입력값으로 config 스냅샷
        api_key = state["entries"][pid].get().strip()
        if not api_key:
            self._update_test_status(pid, "⚠ 키 없음", "warn")
            return

        self._update_test_status(pid, "⏳ 테스트 중...", "info")
        card["test_btn"].configure(state="disabled")

        def worker():
            result_text, kind = self._run_provider_ping(pid, api_key)
            self.after(0, lambda: self._update_test_status(pid, result_text, kind))
            self.after(0, lambda: card["test_btn"].configure(state="normal"))

        threading.Thread(target=worker, daemon=True).start()

    def _run_provider_ping(self, pid: str, api_key: str) -> tuple[str, str]:
        """
        지정 provider 를 인스턴스화해 간단한 JSON 요청을 날려본다.
        반환: (UI 표시 문자열, 상태 kind: 'ok'/'warn'/'err')
        """
        try:
            from providers import PROVIDER_CLASSES
            from providers.base import QuotaExceededError, NotConfiguredError
        except Exception as e:
            return (f"❌ 로더 실패: {e}", "err")

        cls = PROVIDER_CLASSES.get(pid)
        if cls is None:
            return ("❌ 미등록 provider", "err")

        try:
            # 원본 models 유지하기 위해 config 에서 models 를 읽어옴
            cfg = load_config()
            p_cfg = dict((cfg.get("providers") or {}).get(pid) or {})
            p_cfg["api_key"] = api_key
            instance = cls(p_cfg)
        except Exception as e:
            return (f"❌ 초기화 실패: {e}", "err")

        try:
            text = instance.generate_json(
                system_prompt='Respond with valid minimal JSON only: {"ok":true}',
                user_input="ping",
                verbose=False,
            )
            # JSON 파싱 시도 — 응답 형식이 엉성해도 OK 로 간주 (연결 자체는 성공)
            snippet = (text or "")[:24].replace("\n", " ")
            return (f"✅ 응답 OK · {snippet}", "ok")
        except QuotaExceededError:
            return ("⚠ 할당량 초과", "warn")
        except NotConfiguredError:
            return ("⚠ 설정 미완료", "warn")
        except Exception as e:
            msg = str(e)[:40]
            return (f"❌ 실패: {msg}", "err")

    def _update_test_status(self, pid: str, text: str, kind: str):
        """테스트 결과 라벨 갱신 (메인 스레드에서만 호출)."""
        win = self.settings_win
        if win is None or not win.winfo_exists():
            return
        card = None
        # state 는 지역 변수라 직접 접근 불가 — 카드에 저장된 라벨로 갱신
        for w in win.winfo_children():
            pass  # placeholder
        # 간단화: 각 카드의 status_lbl 를 pid 로 찾아 저장된 참조를 이용
        # (settings_win 에서만 쓰이므로 카드 참조를 state 에 저장해두었음)
        # 하지만 state 는 _on_open_settings 지역 변수 — 대신 attribute 로 보존
        state = getattr(self, "_settings_state", None)
        if state is None:
            return
        card = state["cards"].get(pid)
        if not card:
            return
        color = {
            "ok":   ("#1b5e20", "#4caf50"),
            "warn": ("#8a6d00", "#e0a800"),
            "err":  ("#8e1a1a", "#ef5350"),
            "info": ("gray30", "gray70"),
        }.get(kind, ("gray30", "gray70"))
        card["status_lbl"].configure(text=text, text_color=color)
        card["status_text"] = text

    # ─────────────────────────────────────────
    # 핫키 (챕터 16-B)
    # ─────────────────────────────────────────
    def _reload_hotkeys(self):
        """
        등록된 모든 트리거의 hotkey 를 keyboard 라이브러리로 재바인딩.
        기존 바인딩은 전부 해제 후 새로 등록 (트리거 추가/삭제 시 호출).
        """
        if not _HOTKEY_OK:
            return

        # 기존 바인딩 해제
        for handle in self._registered_hotkeys:
            try:
                _keyboard.remove_hotkey(handle)
            except Exception:
                pass
        self._registered_hotkeys = []

        # 새 바인딩
        bound = 0
        for t in self.triggers:
            hk = (t.get("hotkey") or "").strip()
            cmd = (t.get("command") or "").strip()
            if not hk or not cmd:
                continue
            try:
                handle = _keyboard.add_hotkey(
                    hk,
                    lambda c=cmd, kw=t.get("keyword", ""):
                        self.after(0, lambda: self._on_hotkey_fired(kw, c)),
                )
                self._registered_hotkeys.append(handle)
                bound += 1
            except Exception as e:
                self._append_log(f"[핫키·실패] /{t.get('keyword')} ({hk}): {e}")

        if bound:
            self._append_log(f"[핫키] {bound}개 바인딩 완료")

    def _on_hotkey_fired(self, keyword: str, command: str):
        """
        핫키가 눌렸을 때 메인 스레드에서 호출.
        채팅창에 명령어를 세팅하고 _on_send 로 파이프라인을 실행.
        (keyboard 콜백은 별도 스레드에서 오므로 반드시 self.after 로 넘겨서 호출할 것)
        """
        if self.is_running:
            self._append_log(f"[핫키·무시] /{keyword} — 이전 작업 진행 중")
            return
        self._append_log(f"[핫키·발동] /{keyword} → {command}")
        # 입력창에 반영 후 전송
        self.entry_cmd.delete(0, "end")
        self.entry_cmd.insert(0, command)
        self._on_send()

    def _on_close(self):
        """종료 시 핫키 해제 후 창 닫기."""
        if _HOTKEY_OK:
            for handle in self._registered_hotkeys:
                try:
                    _keyboard.remove_hotkey(handle)
                except Exception:
                    pass
            self._registered_hotkeys = []
        # 챕터 21-C1: 재생 중이면 플레이어 해제 후 종료
        self._destroy_player()
        self.destroy()

    # ─────────────────────────────────────────
    # 타임라인 렌더링 / 상태 업데이트 (챕터 21-A 재설계)
    #   - steps[i] 의 start_sec/end_sec 을 읽어 실제 시간 위치(x,width)에 카드 배치
    #   - 시간 범위가 없는 단계(speed/concat 등)는 전체폭 얇은 띠로 표시
    # ─────────────────────────────────────────
    def _render_timeline(self, steps: list[dict]):
        """steps 기반으로 ruler 재계산 + 카드 오버레이."""
        # 기존 카드 제거
        for card in self.step_cards:
            try:
                card["frame"].destroy()
            except Exception:
                pass
        self.step_cards = []

        # 챕터 21-D: 편집 대상으로 복사 보관 (드래그로 수정됨)
        import copy
        self.edited_steps = [copy.deepcopy(s) for s in steps]
        # 시간 범위 있는 step 이 하나라도 있으면 재실행 버튼 활성화
        has_range = any(
            isinstance(s.get("start_sec"), (int, float)) and
            isinstance(s.get("end_sec"), (int, float))
            for s in steps
        )
        if hasattr(self, "btn_rerun"):
            self.btn_rerun.configure(
                state="normal" if (has_range and steps) else "disabled")

        # 전체 duration 추정: 마지막 end_sec 또는 기본값
        max_end = 0
        for step in steps:
            es = step.get("end_sec")
            if isinstance(es, (int, float)) and es > max_end:
                max_end = es
        duration = max(max_end + 10, self.TL_DEFAULT_DURATION)
        self.tl_duration = duration
        self._redraw_tl_ruler(duration)
        # 카드 깔리면 안내 텍스트 제거
        self.tl_track_canvas.delete("all")
        # 격자만 다시
        for s in range(0, int(duration) + 1, 10):
            x = s * self.TL_PX_PER_SEC
            self.tl_track_canvas.create_line(x, 0, x, 120,
                                              fill="#2a2a2a", width=1)

        if not steps:
            return

        # 시간 범위 없는 단계는 수평으로 세로 슬롯에 배치 (track 상단)
        px = self.TL_PX_PER_SEC
        no_range_offset_x = 10
        for i, step in enumerate(steps):
            start = step.get("start_sec")
            end = step.get("end_sec")

            if isinstance(start, (int, float)) and isinstance(end, (int, float)) and end > start:
                x = int(start * px)
                w = max(int((end - start) * px), 80)
                y = 8
                h = 64
            else:
                # 시간 범위 없는 단계 — 하단에 순차 배치
                x = no_range_offset_x
                w = 120
                y = 74
                h = 22
                no_range_offset_x += w + 6

            card = self._create_step_card(i, step, w, h)
            card["frame"].place(in_=self.tl_body, x=x, y=y, width=w, height=h)
            self.step_cards.append(card)

    def _create_step_card(self, index: int, step: dict,
                          width: int, height: int) -> dict:
        """단계 하나에 해당하는 카드 위젯 (타임라인 오버레이용)."""
        intent = step.get("intent", "?")
        emoji, label = INTENT_META.get(intent, ("❔", intent))

        frame = ctk.CTkFrame(
            self.tl_body,
            corner_radius=5,
            fg_color=STATUS_COLORS["pending"],
            border_width=1, border_color="#333",
        )

        title = ctk.CTkLabel(
            frame, text=f"{emoji} {index+1}.{label}",
            anchor="w", font=("Segoe UI", 10, "bold"),
            text_color="white",
        )
        title.place(x=6, y=2, relwidth=1, height=14)

        summary = self._summarize_step(step)
        detail = ctk.CTkLabel(
            frame, text=summary,
            anchor="w", font=("Segoe UI", 9),
            text_color=("gray90", "gray85"),
        )
        if height >= 40:
            detail.place(x=6, y=18, relwidth=1, height=14)

        status = ctk.CTkLabel(
            frame, text="● 대기",
            anchor="w", font=("Segoe UI", 8),
            text_color="white",
        )
        if height >= 56:
            status.place(x=6, y=36, relwidth=1, height=12)

        # 챕터 21-D: 시간 범위가 있는 카드는 드래그/리사이즈 지원
        #   · 좌/우 가장자리 8px 근처 드래그 → start/end 수정 (커서 ↔)
        #   · 가운데 드래그 → 전체 이동 (start/end 동시 shift)
        #   · 이동 거리 < 5px 는 '클릭' 으로 간주 → 중간 산출물 열기
        editable = height >= 40  # 시간 범위 있는 카드만
        edge = 8

        def _set_cursor(e, idx=index, h=height):
            if not editable:
                return
            fr = self.step_cards[idx]["frame"] if idx < len(self.step_cards) else None
            if fr is None:
                return
            w = fr.winfo_width()
            if e.x <= edge or e.x >= w - edge:
                fr.configure(cursor="sb_h_double_arrow")
            else:
                fr.configure(cursor="fleur")

        def _on_press(e, idx=index):
            self._drag_state = {
                "idx": idx,
                "start_x_root": e.x_root,
                "press_x": e.x,
                "edit_mode": None,     # move / resize-l / resize-r / click
                "orig_x": None,
                "orig_w": None,
                "moved": False,
            }
            if idx >= len(self.step_cards):
                return
            card = self.step_cards[idx]
            fr = card["frame"]
            # 현재 place 정보
            info = fr.place_info()
            try:
                self._drag_state["orig_x"] = int(info.get("x", 0))
                self._drag_state["orig_w"] = int(info.get("width", 0))
            except Exception:
                self._drag_state["orig_x"] = 0
                self._drag_state["orig_w"] = fr.winfo_width()
            w = self._drag_state["orig_w"] or fr.winfo_width()
            if not editable:
                self._drag_state["edit_mode"] = "click"
            elif e.x <= edge:
                self._drag_state["edit_mode"] = "resize-l"
            elif e.x >= w - edge:
                self._drag_state["edit_mode"] = "resize-r"
            else:
                self._drag_state["edit_mode"] = "move"

        def _on_motion(e, idx=index):
            st = self._drag_state
            if not st or st["idx"] != idx:
                return
            dx = e.x_root - st["start_x_root"]
            if abs(dx) >= 3:
                st["moved"] = True
            mode = st["edit_mode"]
            if mode in (None, "click"):
                return
            if idx >= len(self.step_cards):
                return
            fr = self.step_cards[idx]["frame"]
            ox = st["orig_x"] or 0
            ow = st["orig_w"] or fr.winfo_width()
            px = self.TL_PX_PER_SEC
            if mode == "move":
                new_x = max(0, ox + dx)
                fr.place(in_=self.tl_body, x=new_x, width=ow)
            elif mode == "resize-l":
                new_x = max(0, min(ox + dx, ox + ow - 40))
                new_w = max(40, ow - (new_x - ox))
                fr.place(in_=self.tl_body, x=new_x, width=new_w)
            elif mode == "resize-r":
                new_w = max(40, ow + dx)
                fr.place(in_=self.tl_body, x=ox, width=new_w)

        def _on_release(e, idx=index):
            st = self._drag_state
            self._drag_state = None
            if not st or st["idx"] != idx:
                return
            if idx >= len(self.step_cards):
                return
            fr = self.step_cards[idx]["frame"]
            # 이동 거의 없음 → 클릭으로 간주
            if not st["moved"]:
                self._open_step_output(idx)
                return
            if st["edit_mode"] in (None, "click"):
                return
            # 현재 place 에서 최종 x/width 읽어 초 단위로 환산
            info = fr.place_info()
            try:
                x = int(info.get("x", 0))
                w = int(info.get("width", 0))
            except Exception:
                return
            px = self.TL_PX_PER_SEC
            new_start = round(x / px, 2)
            new_end = round((x + w) / px, 2)
            if idx < len(self.edited_steps):
                es = self.edited_steps[idx]
                es["start_sec"] = new_start
                es["end_sec"] = new_end
                # 카드 상세 라벨 갱신
                try:
                    self.step_cards[idx]["detail"].configure(
                        text=self._summarize_step(es))
                except Exception:
                    pass
                self._append_log(
                    f"[편집] step#{idx+1} {es.get('intent')}: "
                    f"{new_start}s → {new_end}s")

        for w in (frame, title, detail, status):
            w.bind("<Button-1>", _on_press)
            w.bind("<B1-Motion>", _on_motion)
            w.bind("<ButtonRelease-1>", _on_release)
            if editable:
                w.bind("<Motion>", _set_cursor)

        return {
            "frame": frame, "title": title, "detail": detail,
            "status": status, "output": None, "intent": intent,
        }

    def _summarize_step(self, step: dict) -> str:
        """카드에 표시할 한 줄 요약."""
        intent = step.get("intent")
        if intent == "trim":
            return f"{step.get('start_sec', 0)}s → {step.get('end_sec', 0)}s"
        if intent == "speed":
            return f"{step.get('speed', 1.0)}×"
        if intent == "overlay":
            img = Path(str(step.get("image_path") or "")).name or "?"
            return f"{img} · {step.get('position', '?')}"
        if intent == "subtitle":
            txt = step.get("text") or "(자막)"
            return (txt[:12] + "…") if len(str(txt)) > 12 else str(txt)
        if intent == "audio":
            aud = Path(str(step.get("audio_path") or "")).name or "?"
            return aud
        if intent == "concat":
            n = len(step.get("input_videos") or [])
            return f"{n}개 클립"
        if intent == "transition":
            n = len(step.get("input_videos") or [])
            return f"{step.get('transition', '?')} · {n}개"
        return ""

    def _update_step_status(self, index: int, status: str,
                             msg: str = "", output: str | None = None):
        """카드 색상·상태 라벨·출력 경로 갱신."""
        if index >= len(self.step_cards):
            return
        card = self.step_cards[index]
        card["frame"].configure(fg_color=STATUS_COLORS.get(status,
                                                            STATUS_COLORS["pending"]))
        label_map = {
            "pending": "● 대기",
            "running": "● 진행 중",
            "done":    "● 완료",
            "error":   "● 에러",
        }
        card["status"].configure(text=label_map.get(status, status))
        if output:
            card["output"] = output
        if msg and status == "error":
            card["detail"].configure(text=(msg[:24] + "…")
                                     if len(msg) > 24 else msg)

    def _open_step_output(self, index: int):
        """카드 클릭 시 해당 단계의 중간 산출물을 기본 플레이어로 열기."""
        if index >= len(self.step_cards):
            return
        path = self.step_cards[index].get("output")
        if not path or not Path(path).exists():
            self._append_log(f"[타임라인] step[{index+1}] 아직 산출물 없음")
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
            self._append_log(f"[타임라인] step[{index+1}] 열기: {Path(path).name}")
        except Exception as e:
            self._append_log(f"[타임라인] 열기 실패: {e}")

    def _inject_dropped_assets(self, step: dict) -> dict:
        """
        드롭된 이미지·오디오를 step 경로에 주입.
        - step["image_path"] 가 존재하지 않는 파일이면, 드롭 목록에서 basename 매칭 또는
          마지막 드롭 이미지로 폴백.
        - step["audio_path"] 도 동일.
        """
        result = dict(step)

        img = result.get("image_path")
        if img and not Path(img).exists() and self.dropped_images:
            name = Path(img).name.lower()
            match = next((d for d in self.dropped_images
                          if Path(d).name.lower() == name), None)
            result["image_path"] = match or self.dropped_images[-1]

        aud = result.get("audio_path")
        if aud and not Path(aud).exists() and self.dropped_audios:
            name = Path(aud).name.lower()
            match = next((d for d in self.dropped_audios
                          if Path(d).name.lower() == name), None)
            result["audio_path"] = match or self.dropped_audios[-1]

        return result

    def _is_default_video(self, resolved_path: str | None,
                          original: str | None) -> bool:
        """
        명령어에서 사용자가 구체적인 영상 파일명을 지정하지 않았는지 판별.
        ai_parser 의 로컬 폴백은 파일명이 없으면 sample.mp4 로 기본값을 채움.
        """
        if not original or not resolved_path:
            return True
        # 원본이 None/빈값이면 기본값이 채워진 것
        if not str(original).strip():
            return True
        # sample.mp4 가 기본값으로 들어온 경우
        if Path(str(resolved_path)).name.lower() == "sample.mp4" and \
           "sample" not in str(original).lower():
            return True
        return False

    def _finish_running(self):
        self.is_running = False
        self.btn_send.configure(state="normal", text="전송")
        # 챕터 21-D: 편집된 steps 가 있으면 재실행 버튼 재활성화
        if hasattr(self, "btn_rerun") and self.edited_steps:
            has_range = any(
                isinstance(s.get("start_sec"), (int, float)) and
                isinstance(s.get("end_sec"), (int, float))
                for s in self.edited_steps
            )
            if has_range:
                self.btn_rerun.configure(state="normal")

    # ─────────────────────────────────────────
    # 로그창 유틸 (스레드 안전) + 팝업 확대
    # ─────────────────────────────────────────
    def _append_log(self, line: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", line + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        # 팝업 로그 동기화
        if self.log_popup_box is not None:
            try:
                if self.log_popup is not None and self.log_popup.winfo_exists():
                    self.log_popup_box.configure(state="normal")
                    self.log_popup_box.insert("end", line + "\n")
                    self.log_popup_box.see("end")
                    self.log_popup_box.configure(state="disabled")
            except Exception:
                pass

    def _clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        if self.log_popup_box is not None:
            try:
                self.log_popup_box.configure(state="normal")
                self.log_popup_box.delete("1.0", "end")
                self.log_popup_box.configure(state="disabled")
            except Exception:
                pass

    def _open_log_popup(self):
        """🗖 확대 — 큰 팝업 창에서 로그 보기. 메인 로그와 실시간 동기화."""
        if self.log_popup is not None and self.log_popup.winfo_exists():
            self.log_popup.lift()
            self.log_popup.focus()
            return

        win = ctk.CTkToplevel(self)
        win.title("로그 확대 보기")
        win.geometry("820x560")
        win.transient(self)
        self.log_popup = win

        box = ctk.CTkTextbox(win, wrap="word", font=("Consolas", 12))
        box.pack(fill="both", expand=True, padx=12, pady=12)
        box.configure(state="normal")
        # 기존 로그 내용 복사
        current = self.log_box.get("1.0", "end")
        box.insert("1.0", current)
        box.see("end")
        box.configure(state="disabled")
        self.log_popup_box = box

        def _on_close():
            self.log_popup_box = None
            self.log_popup = None
            win.destroy()
        win.protocol("WM_DELETE_WINDOW", _on_close)

    def _ui_log(self, line: str):
        """백그라운드 스레드에서도 안전하게 로그창에 쓰기."""
        print(line)
        self.after(0, lambda: self._append_log(line))


# ─────────────────────────────────────────────
# 엔트리 포인트
# ─────────────────────────────────────────────
def main():
    app = VibeEditApp()
    app.mainloop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[종료] 사용자 중단")
        sys.exit(0)
