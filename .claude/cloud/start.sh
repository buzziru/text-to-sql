#!/bin/bash
# SessionStart: 클라우드 세션이면 남은 작업 브랜치로 옮겨 환경을 갖추고, 작업 기록을 원격과 맞춘 뒤, 하네스 신호를 낸다.
# 하네스 신호가 받아 온 기록을 읽으므로 차례로 돌린다.
input=$(cat)
cd "$CLAUDE_PROJECT_DIR" || exit 0

if [ "$CLAUDE_CODE_REMOTE" = true ]; then
  log=$(mktemp)
  git config core.hooksPath .claude/githooks
  [ "$(git rev-parse --is-shallow-repository)" = true ] && git fetch -q --unshallow 2>>"$log"
  git fetch -q origin +refs/heads/main:refs/remotes/origin/main 2>>"$log"
  printf '%s' "$input" | python3 .claude/harness/resume_branch.py
  git fetch -q origin +refs/notes/commits:refs/notes/commits 2>>"$log"
  [ -d data ] || [ ! -d /opt/text-to-sql/data ] || cp -r /opt/text-to-sql/data data
  if ! bash .claude/cloud/prepare.sh >>"$log" 2>&1; then
    echo "클라우드 환경을 갖추지 못했다. 아래 오류를 고치고 .claude/cloud/prepare.sh를 다시 돌린다."
    tail -n 5 "$log"
  fi
elif [ -d "$HOME/.claude/rules" ] && ! diff -rq --strip-trailing-cr "$HOME/.claude/rules" .claude/rules/common >/dev/null; then
  echo "전역 규칙(~/.claude/rules)과 저장소의 사본(.claude/rules/common)이 다르다. 전역이 바뀌었으면 다음 작업 PR에서 사본을 맞춘다."
fi

uv run --no-sync python .claude/harness/records.py start 2>&1
printf '%s' "$input" | node .claude/harness/scripts/signals.mjs session
