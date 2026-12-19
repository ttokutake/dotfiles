#!/usr/bin/env bash

set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

export HOME="$tmp/home with spaces"
repository="$HOME/repositories/dotfiles"
guide="$repository/.agents/AGENTS.md"
claude="$HOME/.claude/CLAUDE.md"
codex="$HOME/.codex/AGENTS.md"
unset CODEX_HOME

mkdir -p "$(dirname "$guide")"
cp "$root/.agents/AGENTS.md" "$guide"

install_guides() {
  bash "$root/.bin/install-agent-guides" "$repository"
}

assert_guide() {
  [[ "$(readlink "$1")" == "$guide" ]] && cmp -s "$guide" "$1"
}

install_guides
assert_guide "$claude"
assert_guide "$codex"
install_guides
assert_guide "$claude"
assert_guide "$codex"

rm "$claude"
ln -s "$repository/.claude/CLAUDE.md" "$claude"
[[ -L "$claude" && ! -e "$claude" ]]
install_guides
assert_guide "$claude"

rm "$claude"
mkdir -p "$repository/.claude"
printf 'old but still valid instructions\n' > "$repository/.claude/CLAUDE.md"
ln -s "$repository/.claude/CLAUDE.md" "$claude"
install_guides
[[ "$(readlink "$claude")" == "$repository/.claude/CLAUDE.md" ]]

rm "$claude" "$codex"
printf 'local instructions\n' > "$claude"
ln -s "$tmp/another missing guide" "$codex"
install_guides
[[ "$(cat "$claude")" == 'local instructions' && ! -L "$claude" ]]
[[ "$(readlink "$codex")" == "$tmp/another missing guide" ]]

export CODEX_HOME="$tmp/custom Codex home"
mkdir -p "$CODEX_HOME"
printf 'local override\n' > "$CODEX_HOME/AGENTS.override.md"
install_guides
assert_guide "$CODEX_HOME/AGENTS.md"
[[ "$(cat "$CODEX_HOME/AGENTS.override.md")" == 'local override' ]]
[[ "$(readlink "$codex")" == "$tmp/another missing guide" ]]

rm "$claude" "$CODEX_HOME/AGENTS.md" "$guide"
if install_guides; then
  printf 'Expected failure when the shared guide is missing\n' >&2
  exit 1
fi
[[ ! -L "$claude" && ! -L "$CODEX_HOME/AGENTS.md" ]]

printf 'Agent guide installation tests passed\n'
