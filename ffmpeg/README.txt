이 폴더에 FFmpeg 바이너리를 배치하세요.

=== 다운로드 방법 ===

1. https://www.gyan.dev/ffmpeg/builds/ 접속
2. "release builds" 섹션에서
   ffmpeg-release-essentials.zip 다운로드
3. 압축 해제 후 bin/ 폴더 안의 아래 파일을 이 폴더에 복사:
   - ffmpeg.exe
   - ffprobe.exe  (선택사항)

=== 최종 폴더 구조 ===

ffmpeg/
├── ffmpeg.exe      ← 필수
├── ffprobe.exe     ← 선택
└── README.txt

=== 확인 방법 ===

터미널에서 실행:
  ffmpeg\ffmpeg.exe -version
