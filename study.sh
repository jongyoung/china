#!/usr/bin/env bash
# 중국어 드라마 학습 화면
#   ./study.sh             브라우저로 열기 (서버가 꺼져 있으면 켠다)
#   ./study.sh install     로그인하면 저절로 켜지는 서비스로 등록하고 바로 켠다 (다시 실행하면 재시작)
#   ./study.sh uninstall   서비스 해제 (기록은 그대로)
#   ./study.sh fill --words 2000 --chars 1000   한국어 풀이를 자주 나오는 것부터 채운다 (claude 사용)
# PORT 기본 8777. HOST=0.0.0.0 이면 같은 공유기의 폰에서도 열린다 (비밀번호 없음). install 때 준 값이 서비스에 남는다.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="$HERE/.venv/bin/python"
PORT="${PORT:-8777}"; HOST="${HOST:-127.0.0.1}"; export PORT HOST
URL="http://127.0.0.1:$PORT"
LABEL=com.jongyoung.china-study
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
up() { curl -s -f -o /dev/null --max-time 2 "$URL/static/app.css"; }
wait_up() { for _ in $(seq 120); do up && return 0; sleep 0.5; done; return 1; }

if [ ! -x "$PY" ]; then
  UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
  "$UV" venv --python 3.12 "$HERE/.venv"
  "$UV" pip install --python "$PY" -r "$HERE/requirements.txt"
fi

case "${1:-}" in
fill) shift; exec "$PY" "$HERE/ai.py" "$@" ;;
install)
  mkdir -p "$HERE/data" "$HOME/Library/LaunchAgents"
  cat > "$PLIST" <<E
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$HERE/server.py</string></array>
  <key>WorkingDirectory</key><string>$HERE</string>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    <key>LANG</key><string>ko_KR.UTF-8</string>
    <key>HOST</key><string>$HOST</string>
    <key>PORT</key><string>$PORT</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HERE/data/server.log</string>
  <key>StandardErrorPath</key><string>$HERE/data/server.log</string>
</dict></plist>
E
  plutil -lint -s "$PLIST"
  if launchctl print "gui/$UID/$LABEL" >/dev/null 2>&1; then
    launchctl bootout "gui/$UID/$LABEL"
    for _ in $(seq 20); do launchctl print "gui/$UID/$LABEL" >/dev/null 2>&1 || break; sleep 0.5; done
  fi
  if up; then echo "포트 $PORT 를 다른 서버가 쓰고 있습니다. 끄고 다시 실행하세요."; exit 1; fi
  launchctl bootstrap "gui/$UID" "$PLIST"
  if wait_up; then echo "켜졌습니다: $URL"; else echo "안 켜졌습니다. $HERE/data/server.log 를 보세요."; exit 1; fi ;;
uninstall)
  launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"; echo "서비스를 해제했습니다." ;;
"")
  if up; then open "$URL"; exit; fi
  ( if wait_up; then open "$URL"; fi ) &
  exec "$PY" "$HERE/server.py" ;;
*) sed -n 2,7p "$0"; exit 1 ;;
esac
