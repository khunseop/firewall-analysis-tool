#!/usr/bin/env bash
# FAT 맥북 실행 스크립트 — Finder에서 더블클릭하거나 터미널에서 ./start_mac.command
#
# 처음 실행: 가상환경·패키지 설치 → 프론트 빌드 → DB 마이그레이션 → 관리자 계정 생성 → 서버 실행
# 다음부터: 바뀐 것만 다시 설치/빌드하고 바로 실행
#
# 옵션
#   PORT=9000 ./start_mac.command   포트 변경 (기본 8000)
#   HOST=0.0.0.0 ./start_mac.command 다른 PC에서도 접속 허용 (기본 127.0.0.1)
#   ./start_mac.command --rebuild   프론트 강제 재빌드
set -euo pipefail

cd "$(dirname "$0")"
ROOT="$(pwd)"
PORT="${PORT:-8000}"
HOST="${HOST:-127.0.0.1}"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
STAMP_DIR="$VENV/.fat-stamps"

info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[!]\033[0m %s\n' "$*"; read -r -p "엔터를 누르면 닫힙니다..." _ || true; exit 1; }

# 파일 내용이 지난번과 다르면 0(참) — 바뀐 경우에만 설치/빌드하기 위함
changed() {
  local name="$1"; shift
  local sum; sum="$(cat "$@" | shasum | cut -d' ' -f1)"
  [[ "$(cat "$STAMP_DIR/$name" 2>/dev/null)" != "$sum" ]]
}
mark() {
  local name="$1"; shift
  cat "$@" | shasum | cut -d' ' -f1 > "$STAMP_DIR/$name"
}

# ---- 1. 필수 도구 확인 ----
command -v python3 >/dev/null || fail "python3가 없습니다. 설치: brew install python@3.13"
command -v npm >/dev/null || fail "Node.js가 없습니다. 설치: brew install node"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
  || fail "Python 3.10 이상이 필요합니다 (현재 $(python3 --version)). 설치: brew install python@3.13"

# ---- 2. 백엔드 가상환경·패키지 ----
if [[ ! -x "$PY" ]]; then
  info "Python 가상환경 생성 (.venv)"
  python3 -m venv "$VENV"
fi
mkdir -p "$STAMP_DIR"
if changed requirements backend/requirements.txt; then
  info "백엔드 패키지 설치"
  "$PY" -m pip install --upgrade pip -q
  # greenlet: SQLAlchemy async에 필요하지만 일부 환경에서 자동 설치되지 않음
  "$PY" -m pip install -r backend/requirements.txt greenlet -q
  mark requirements backend/requirements.txt
fi

# ---- 3. 프론트엔드 빌드 ----
if [[ ! -d frontend/node_modules ]] || changed npm frontend/package-lock.json; then
  info "프론트엔드 패키지 설치"
  (cd frontend && npm ci --no-audit --no-fund)
  mark npm frontend/package-lock.json
fi
# 소스가 마지막 빌드 이후 바뀌었으면 재빌드
if [[ "${1:-}" == "--rebuild" || ! -f frontend/dist/index.html ]] \
   || [[ -n "$(find frontend/src frontend/index.html frontend/vite.config.ts -newer frontend/dist/index.html -print -quit)" ]]; then
  info "프론트엔드 빌드 (1~2분 걸릴 수 있음)"
  (cd frontend && npm run build)
fi

# ---- 4. DB 마이그레이션 (적용할 게 있으면 먼저 백업) ----
current="$("$PY" backend/migrate.py current 2>/dev/null | tail -1 | awk '{print $1}')"
head="$("$PY" backend/migrate.py heads 2>/dev/null | tail -1 | awk '{print $1}')"
if [[ "$current" != "$head" ]]; then
  if [[ -f backend/fat.db ]]; then
    backup="backend/fat.db.$(date +%Y%m%d-%H%M).bak"
    info "DB 백업: $backup"
    "$PY" -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d)" backend/fat.db "$backup"
  fi
  info "DB 마이그레이션"
  "$PY" backend/migrate.py || fail "마이그레이션 실패"
fi

# ---- 5. 관리자 계정 (사용자가 하나도 없을 때만) ----
users="$("$PY" -c "import sqlite3; print(sqlite3.connect('backend/fat.db').execute('select count(*) from users').fetchone()[0])")"
if [[ "$users" == "0" ]]; then
  info "관리자 계정을 만듭니다 (아이디: admin, 비밀번호 8자 이상)"
  "$PY" backend/create_admin.py || fail "관리자 계정 생성 실패"
fi

# ---- 6. 서버 실행 ----
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  fail "포트 $PORT 가 이미 사용 중입니다. 다른 포트: PORT=9000 ./start_mac.command"
fi
URL="http://127.0.0.1:$PORT"
info "서버 시작: $URL  (종료: Ctrl+C 또는 이 창 닫기)"
( for _ in $(seq 1 30); do curl -s -o /dev/null "$URL" && { open "$URL"; break; }; sleep 1; done ) &
exec "$PY" -m uvicorn app.main:app --app-dir backend --host "$HOST" --port "$PORT"
