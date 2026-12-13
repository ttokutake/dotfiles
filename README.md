# dotfiles

## Shared instructions for Claude Code and Codex

Edit `.agents/AGENTS.md` to update the shared guide. The installer links it as
`~/.claude/CLAUDE.md` and `${CODEX_HOME:-$HOME/.codex}/AGENTS.md`. It repairs a
dangling Claude link left by the old installer and leaves other existing guides
alone. Codex still gives a local `AGENTS.override.md` precedence.

To install only the shared guide links, without running the rest of the installer,
run this from the dotfiles checkout:

```sh
bash .bin/install-agent-guides "$PWD"
```

To test the link installation in a temporary home:

```sh
bash tests/install-agent-guides.sh
```
