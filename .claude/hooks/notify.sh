#!/usr/bin/env bash

# Claude Code hooks から呼ばれる音声通知スクリプト。
#
#   notify.sh stop           作業が終わってユーザー入力待ちになったとき（Stop hook）。CLAUDE_NOTIFY_STOP_SILENT=1 なら黙る
#   notify.sh notification   許可待ちなどでブロックしたとき（Notification hook）
#   notify.sh quiet          再通知を止める（UserPromptSubmit / SessionEnd hook、手動実行）
#   notify.sh mute           次の stop を 1 回だけ黙らせる（作業継続中のターンで Claude が使う）
#
# 「終わったよ」は 1 回だけ言う。
# 「確認して」は CONFIRM_SCHEDULE の待ち時間（秒、スペース区切り）で繰り返す。
# 既定は最初の 1 時間は 10 分おき、その後の 3 時間は 1 時間おき。
# 手動で止めたいときは別ターミナルかセッション内で以下を実行する。
#
#   ~/.claude/hooks/notify.sh quiet
#
# bg セッション（claude --bg）は誰も見ていないので、stop・quiet・mute では何もしない。
# mute のフラグと再通知のプロセスは全セッションで共有しているので、子が触ると指揮役の声かけが消えるため。
# 許可待ちの notification は、ユーザーが attach して承認する必要があるので bg でも鳴らす。

set -uo pipefail

CONFIRM_SCHEDULE=${CLAUDE_NOTIFY_CONFIRM_SCHEDULE:-"600 600 600 600 600 600 3600 3600 3600"}
STATE_DIR=${CLAUDE_NOTIFY_STATE_DIR:-${TMPDIR:-/tmp}/claude-notify}

function state_file () {
  local key=${1:-default}
  echo "${STATE_DIR}/${key//[^A-Za-z0-9._-]/_}.pid"
}

function stop_one () {
  local file=$1
  [ -f "${file}" ] || return 0

  local pid=$(cat "${file}" 2>/dev/null)
  # pid が使い回されている可能性があるので、自分のプロセスであることを確かめてから落とす。
  if [ -n "${pid}" ] && ps -o command= -p "${pid}" 2>/dev/null | grep -q 'notify.sh __repeat'; then
    kill "${pid}" >/dev/null 2>&1 || true
    pkill -P "${pid}" >/dev/null 2>&1 || true
  fi
  rm -f "${file}"
}

function stop_all () {
  local file
  for file in "${STATE_DIR}"/*.pid; do
    [ -e "${file}" ] || continue
    stop_one "${file}"
  done
}

function speak () {
  local key=$1
  local message=$2
  local schedule=${3:-}

  mkdir -p "${STATE_DIR}"
  stop_one "$(state_file "${key}")"

  say "${message}" || true

  if [ -n "${schedule// /}" ]; then
    nohup "$0" __repeat "${key}" "${message}" "${schedule}" >/dev/null 2>&1 &
    echo $! > "$(state_file "${key}")"
  fi
}

# バックグラウンドで再通知を繰り返す。stop_one に kill されるか schedule を使い切ったら終わる。
function repeat () {
  local key=$1
  local message=$2
  local schedule=$3

  # sleep 中に kill されたとき、次の say に進まずその場で終わるようにする。
  trap 'rm -f "$(state_file "${key}")"; exit 0' TERM INT

  local wait
  for wait in ${schedule}; do
    sleep "${wait}"
    say "${message}" || true
  done
  rm -f "$(state_file "${key}")"
}

function json_value () {
  local key=$1
  jq -r --arg key "${key}" '.[$key] // empty' 2>/dev/null
}

# 直近のターンでツールを使ったかどうかを返す。ツールを一度も使っていないターンは
# 単なる会話の返事とみなして声をかけない。判定できないときは had_tool_use を返す。
function turn_kind () {
  local transcript=$1

  [ -n "${transcript}" ] && [ -f "${transcript}" ] || { echo had_tool_use; return; }

  tail -n 1000 "${transcript}" 2>/dev/null | jq -s -r '
    def is_prompt:
      .type == "user"
      and ((.message.content | type) == "string"
           or ((.message.content | type) == "array"
               and ([.message.content[]? | select(.type == "tool_result")] | length) == 0));
    def is_tool_use:
      .type == "assistant"
      and ([.message.content[]? | select(.type == "tool_use")] | length) > 0;

    [ .[] | select(.isSidechain != true) ]
    | reverse
    | [ .[] | if is_prompt then "prompt" elif is_tool_use then "tool" else "other" end ]
    | (index("prompt") // length) as $turn
    | if length == 0 then "had_tool_use"
      elif (.[0:$turn] | index("tool")) then "had_tool_use"
      else "conversation_only" end
  ' 2>/dev/null || echo had_tool_use
}

# bg セッションかどうか。シェルの環境変数で分かればそれを使い、
# hook に環境変数が渡らない場合に備えて、session_id を claude agents の kind でも確かめる。
function is_background () {
  local session_id=${1:-}
  [ "${CLAUDE_CODE_SESSION_ATTENDED:-}" = 0 ] && return 0
  [ -n "${CLAUDE_JOB_DIR:-}" ] && return 0
  [ -n "${session_id}" ] || return 1
  command -v claude >/dev/null 2>&1 || return 1
  claude agents --json 2>/dev/null \
    | jq -e --arg sid "${session_id}" 'any(.[]; .sessionId == $sid and .kind == "background")' >/dev/null 2>&1
}

# hook から呼ばれたときだけ標準入力の JSON を読む。手で実行したときは端末なので読まない。
function read_input () {
  [ -t 0 ] && return 0
  cat
}

command -v say >/dev/null 2>&1 || exit 0

event=${1:-}
case "${event}" in
  __repeat)
    repeat "${2:-default}" "${3:-確認して}" "${4:-}"
    ;;

  stop)
    input=$(cat)
    # bg セッションは黙る。mute のフラグも消費しない（指揮役の mute を子が使ってしまわないように）。
    is_background "$(printf '%s' "${input}" | json_value session_id)" && exit 0
    # mute されたターンは黙って通り過ぎる。
    if [ -f "${STATE_DIR}/mute" ]; then
      rm -f "${STATE_DIR}/mute"
      exit 0
    fi
    # CLAUDE_NOTIFY_STOP_SILENT=1 のときは「終わったよ」を言わず、このセッションの「確認して」の繰り返しだけ止める。
    # 許可を出したあとターンが終わっても「確認して」が鳴り続けないようにするため。
    if [ "${CLAUDE_NOTIFY_STOP_SILENT:-0}" = 1 ]; then
      stop_one "$(state_file "$(printf '%s' "${input}" | json_value session_id)")"
      exit 0
    fi
    if [ "${CLAUDE_NOTIFY_ALWAYS:-0}" != 1 ]; then
      transcript=$(printf '%s' "${input}" | json_value transcript_path)
      [ "$(turn_kind "${transcript}")" = conversation_only ] && exit 0
    fi
    speak "$(printf '%s' "${input}" | json_value session_id)" '終わったよ'
    ;;

  notification)
    input=$(cat)
    # 入力待ちの通知は Stop hook と重複するので無視し、許可待ちなどにだけ反応する。
    case "$(printf '%s' "${input}" | json_value message)" in
      *'waiting for your input'*) exit 0 ;;
    esac
    speak "$(printf '%s' "${input}" | json_value session_id)" '確認して' "${CONFIRM_SCHEDULE}"
    ;;

  quiet)
    input=$(read_input)
    # 子の UserPromptSubmit・SessionEnd で、指揮役の「確認して」を止めない。
    is_background "$(printf '%s' "${input}" | json_value session_id)" && exit 0
    stop_all
    rm -f "${STATE_DIR}/mute"
    ;;

  mute)
    is_background && exit 0
    stop_all
    mkdir -p "${STATE_DIR}"
    touch "${STATE_DIR}/mute"
    ;;

  *)
    echo "usage: $(basename "$0") {stop|notification|quiet|mute}" >&2
    exit 2
    ;;
esac

exit 0
