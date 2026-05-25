"""
preview_server.py - 바이브편집 실시간 미리보기 웹 서버

output/ 폴더의 가장 최근 영상 1개를 브라우저에서 재생.
타임라인 드래그로 원하는 구간을 직접 확인 가능.

Python 표준 라이브러리만 사용 — 추가 패키지 설치 불필요.

실행:
  python preview_server.py
접속:
  http://127.0.0.1:8765/
"""

import http.server
import os
import re
import socketserver
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote


# ─────────────────────────────────────────────
# 설정
# ─────────────────────────────────────────────
BASE_DIR   = Path(__file__).parent.resolve()
OUTPUT_DIR = BASE_DIR / "output"
PORT       = 8765
HOST       = "127.0.0.1"


# ─────────────────────────────────────────────
# 인덱스 페이지 HTML 템플릿
# ─────────────────────────────────────────────
INDEX_TEMPLATE = """<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <title>바이브편집 미리보기</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Malgun Gothic", sans-serif;
      max-width: 960px; margin: 0 auto; padding: 24px;
      background: #0f1115; color: #e6e6e6;
    }}
    .header {{
      display: flex; align-items: center; justify-content: space-between;
      margin-bottom: 8px;
    }}
    h1 {{
      font-size: 22px; margin: 0;
      background: linear-gradient(90deg, #6ee7b7, #3b82f6);
      -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    }}
    .reload-btn {{
      background: #3b82f6; color: white; border: none;
      padding: 8px 16px; border-radius: 6px; cursor: pointer;
      font-size: 13px; font-weight: 600;
    }}
    .reload-btn:hover {{ background: #2563eb; }}
    .meta {{ color: #888; font-size: 13px; margin-bottom: 20px; }}
    .card {{
      background: #1a1d23;
      padding: 16px;
      border-radius: 10px;
      border: 1px solid #2a2e36;
    }}
    .card h3 {{
      margin: 0 0 8px; font-size: 14px; font-weight: 600;
      color: #e6e6e6; word-break: break-all;
    }}
    .card .info {{
      display: flex; gap: 14px;
      font-size: 12px; color: #888; margin-bottom: 12px;
    }}
    video {{
      width: 480px; max-width: 100%;
      border-radius: 6px;
      background: #000; display: block;
    }}
    .empty {{
      text-align: center; color: #888;
      padding: 80px 20px; background: #1a1d23;
      border-radius: 10px; border: 1px dashed #2a2e36;
    }}
    .empty h2 {{ color: #e6e6e6; font-size: 16px; margin: 0 0 8px; }}
    .empty code {{
      background: #0f1115; padding: 4px 10px;
      border-radius: 4px; color: #6ee7b7; font-size: 13px;
    }}
  </style>
</head>
<body>
  <div class="header">
    <h1>🎬 바이브편집 미리보기</h1>
    <button class="reload-btn" onclick="location.reload()">↻ 새로고침</button>
  </div>
  <div class="meta">
    가장 최근에 생성된 영상만 표시 · 변경사항이 있으면 새로고침 버튼을 눌러주세요.
  </div>
  {body}
</body>
</html>"""

EMPTY_BLOCK = """
<div class="empty">
  <h2>아직 생성된 영상이 없습니다</h2>
  <p>테스트를 실행하면 여기에 표시됩니다.</p>
</div>"""


def _format_size(num_bytes: int) -> str:
    mb = num_bytes / (1024 * 1024)
    if mb < 1:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{mb:.2f} MB"


def _build_video_card() -> str:
    """output/ 폴더에서 가장 최근 영상 1개를 카드로 표시."""
    if not OUTPUT_DIR.exists():
        return ""

    videos = sorted(
        OUTPUT_DIR.glob("*.mp4"),
        key=lambda p: -p.stat().st_mtime,
    )
    if not videos:
        return ""

    latest    = videos[0]
    stat      = latest.stat()
    size_str  = _format_size(stat.st_size)
    rel_url   = quote(f"output/{latest.name}")
    mtime_str = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")

    # controls 속성으로 타임라인 드래그/재생/볼륨 기본 지원
    return f"""
<div class="card">
  <h3>{latest.name}</h3>
  <div class="info">
    <span>📦 {size_str}</span>
    <span>🕒 {mtime_str}</span>
  </div>
  <video controls preload="metadata">
    <source src="/{rel_url}" type="video/mp4">
    브라우저가 video 태그를 지원하지 않습니다.
  </video>
</div>"""


# ─────────────────────────────────────────────
# HTTP 핸들러
# ─────────────────────────────────────────────
_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


class PreviewHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send_index()
            return
        # .mp4 파일은 Range 요청 지원 (타임라인 드래그/탐색을 위해 필수)
        if self.path.lower().endswith(".mp4"):
            self._send_mp4_with_range()
            return
        super().do_GET()

    def _send_mp4_with_range(self):
        """HTTP Range 요청을 처리해 브라우저가 영상 탐색(seek) 가능하도록 지원."""
        # URL 경로 → 실제 파일 경로
        rel_path = unquote(self.path.lstrip("/"))
        file_path = (BASE_DIR / rel_path).resolve()

        # 경로 탈출 방지 (BASE_DIR 밖으로 못 나가게)
        try:
            file_path.relative_to(BASE_DIR)
        except ValueError:
            self.send_error(403, "Forbidden")
            return

        if not file_path.is_file():
            self.send_error(404, "Not Found")
            return

        file_size = file_path.stat().st_size
        range_header = self.headers.get("Range")

        start, end = 0, file_size - 1
        status = 200

        if range_header:
            m = _RANGE_RE.match(range_header)
            if m:
                s, e = m.group(1), m.group(2)
                if s:
                    start = int(s)
                if e:
                    end = int(e)
                if start >= file_size or end >= file_size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.end_headers()
                    return
                status = 206  # Partial Content

        length = end - start + 1

        self.send_response(status)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        # 부분 읽기 전송
        with open(file_path, "rb") as f:
            f.seek(start)
            remaining = length
            chunk_size = 64 * 1024
            while remaining > 0:
                chunk = f.read(min(chunk_size, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    # 브라우저가 탐색 중 연결 끊으면 정상 — 무시
                    return
                remaining -= len(chunk)

    def _send_index(self):
        body = _build_video_card() or EMPTY_BLOCK
        html = INDEX_TEMPLATE.format(body=body)
        encoded = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, fmt, *args):
        if any(skip in self.path for skip in (".mp4", "favicon")):
            return
        super().log_message(fmt, *args)


# ─────────────────────────────────────────────
# 서버 시작점
# ─────────────────────────────────────────────
def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print("━" * 55)
    print(f"  바이브편집 미리보기 서버 시작")
    print("━" * 55)
    print(f"  주소     : http://{HOST}:{PORT}/")
    print(f"  output/  : {OUTPUT_DIR}")
    print(f"  종료     : Ctrl+C")
    print("━" * 55)

    try:
        with socketserver.ThreadingTCPServer((HOST, PORT), PreviewHandler) as httpd:
            httpd.allow_reuse_address = True
            httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[종료] 미리보기 서버를 멈춥니다.")
        sys.exit(0)
    except OSError as e:
        if "Address already in use" in str(e) or "10048" in str(e):
            print(f"\n[오류] 포트 {PORT}가 이미 사용 중입니다.")
        else:
            print(f"\n[오류] 서버 시작 실패: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
