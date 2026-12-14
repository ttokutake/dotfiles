#!/usr/bin/env bash

# Claude Code の PostToolUse hook（matcher: Bash）から呼ばれ、`gh pr create` で PR を作った直後に
# 「この PR を見張る」指示を Claude に返す。CLAUDE.md の「PR 作成後のモニタリング」を置き換えたもの。
#
# PR を作ったセッションにだけ届くので、ほかのセッションの CLAUDE.md で毎回読ませずに済む。
# 出力の URL が取れないとき（失敗・--web・--dry-run など）は何も言わない。
#
# 手で確かめるとき:
#   echo '{"tool_input":{"command":"gh pr create"},"tool_response":{"stdout":"https://github.com/o/r/pull/1\n"}}' \
#     | ~/.claude/hooks/pr_watch_reminder.sh

set -uo pipefail

PR_WATCH=${CLAUDE_PR_WATCH_SCRIPT:-$HOME/Documents/work/.claude/skills/morning-routine/scripts/pr_watch.sh}

command -v jq >/dev/null 2>&1 || exit 0

input=$(cat)

command=$(printf '%s' "${input}" | jq -r '.tool_input.command // empty' 2>/dev/null)
[[ "${command}" =~ (^|[^[:alnum:]_-])gh[[:space:]]+pr[[:space:]]+create([[:space:]]|$) ]] || exit 0

output=$(printf '%s' "${input}" | jq -r '[.tool_response.stdout?, .tool_response.output?, (.tool_response | strings)] | map(select(. != null)) | join("\n")' 2>/dev/null)
url=$(printf '%s' "${output}" | grep -oE 'https://github\.com/[^/[:space:]]+/[^/[:space:]]+/pull/[0-9]+' | tail -n 1)
[ -n "${url}" ] || exit 0

if [ -x "${PR_WATCH}" ]; then
  message="PR を作ったので、頼まれていなくても新しいコメント・CI の失敗・マージコンフリクトを見張ること。Monitor ツールで \`${PR_WATCH} ${url}\` を \`timeout_ms: 1800000\` で起動し、時間切れの通知が来たら同じコマンドで起動し直す。\`sleep\` のループは使わない。「動きなし」か「終了」の行が出たら見張りを終えてよい。今の状態を 1 回だけ見たいときは \`--once\` を付ける。"
else
  message="PR を作ったので、頼まれていなくても新しいコメント・CI の失敗・マージコンフリクトを、利用できる監視手段で見張ること。PR: ${url}"
fi

jq -n --arg message "${message}" '{
  hookSpecificOutput: {
    hookEventName: "PostToolUse",
    additionalContext: $message
  }
}'

exit 0
