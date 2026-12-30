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
skill=personal-app-bootstrap
source_dir=$repository/.agents/skills/$skill
skills=$HOME/.agents/skills
destination=$skills/$skill
unset CODEX_HOME

mkdir -p "$(dirname "$guide")"
cp "$root/.agents/AGENTS.md" "$guide"
mkdir -p "$source_dir" "$skills/other"
cp "$root/.agents/skills/$skill/SKILL.md" "$source_dir/"
cp "$root/.agents/skills/$skill/check.py" "$source_dir/"
printf 'unrelated skill\n' > "$skills/other/SKILL.md"

install_guides() {
  bash "$root/.bin/install-agent-guides" "$@" "$repository"
}

assert_guide() {
  [[ "$(readlink "$1")" == "$guide" ]] && cmp -s "$guide" "$1"
}

# A Codex-only setup neither creates a Claude directory nor repairs legacy links.
(
  export HOME="$tmp/codex only"
  install_guides --codex-only
  [[ ! -e "$HOME/.claude" ]]
  mkdir "$HOME/.claude"
  ln -s "$repository/.claude/CLAUDE.md" "$HOME/.claude/CLAUDE.md"
  install_guides --codex-only
  [[ "$(readlink "$HOME/.claude/CLAUDE.md")" == "$repository/.claude/CLAUDE.md" ]]
  assert_guide "$HOME/.codex/AGENTS.md"
  [[ "$(readlink "$HOME/.agents/skills/$skill")" == "$source_dir" ]]
)

install_guides
assert_guide "$claude"
assert_guide "$codex"
[[ "$(readlink "$destination")" == "$source_dir" ]]
cmp "$source_dir/SKILL.md" "$destination/SKILL.md"
cmp "$source_dir/check.py" "$destination/check.py"
install_guides
assert_guide "$claude"
assert_guide "$codex"

[[ "$(readlink "$destination")" == "$source_dir" ]]
[[ "$(cat "$skills/other/SKILL.md")" == 'unrelated skill' ]]
[[ ! -e "$source_dir/$skill" && ! -e "$HOME/.codex/skills/$skill" ]]

# A local copy, a dangling link and a legacy installation all take precedence.
rm "$destination"
mkdir "$destination"
printf 'local skill\n' > "$destination/SKILL.md"
install_guides
[[ ! -L "$destination" && ! -e "$destination/$skill" ]]
[[ "$(cat "$destination/SKILL.md")" == 'local skill' ]]
mv "$destination" "$tmp/local skill"
ln -s "$tmp/missing skill" "$destination"
install_guides
[[ "$(readlink "$destination")" == "$tmp/missing skill" ]]
rm "$destination"
mkdir -p "$HOME/.codex/skills"
ln -s "$tmp/local skill" "$HOME/.codex/skills/$skill"
install_guides
[[ ! -L "$destination" && ! -e "$destination" ]]
[[ "$(cat "$HOME/.codex/skills/$skill/SKILL.md")" == 'local skill' ]]

# Never add files to another checkout through a symlinked parent.
mv "$skills" "$tmp/shared"
ln -s "$tmp/shared" "$skills"
rm "$HOME/.codex/skills/$skill"
install_guides
[[ ! -L "$tmp/shared/$skill" && ! -e "$tmp/shared/$skill" ]]
rm "$skills"
mv "$tmp/shared" "$skills"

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
[[ "$(readlink "$destination")" == "$source_dir" ]]
[[ ! -L "$CODEX_HOME/skills/$skill" ]]
[[ "$(cat "$CODEX_HOME/AGENTS.override.md")" == 'local override' ]]
[[ "$(readlink "$codex")" == "$tmp/another missing guide" ]]

rm "$claude" "$CODEX_HOME/AGENTS.md" "$destination"
: > "$source_dir/SKILL.md"
if install_guides; then
  printf 'Expected failure for an empty skill\n' >&2
  exit 1
fi
[[ ! -L "$destination" && ! -L "$claude" && ! -L "$CODEX_HOME/AGENTS.md" ]]
cp "$root/.agents/skills/$skill/SKILL.md" "$source_dir/"
rm "$guide"
if install_guides; then
  printf 'Expected failure when the shared guide is missing\n' >&2
  exit 1
fi
[[ ! -L "$claude" && ! -L "$CODEX_HOME/AGENTS.md" ]]

printf 'Agent guide and skill installation tests passed\n'
