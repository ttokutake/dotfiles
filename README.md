# dotfiles

## Shared instructions for Claude Code and Codex

Edit `.agents/AGENTS.md` to update the shared guide. The installer links it as
`~/.claude/CLAUDE.md` and `${CODEX_HOME:-$HOME/.codex}/AGENTS.md`. It repairs a
dangling Claude link left by the old installer and leaves other existing guides
alone. Codex still gives a local `AGENTS.override.md` precedence.

The installer also links the Codex skill `personal-app-bootstrap` under
`~/.agents/skills/`, leaving existing skills in place.

To install just the guides and skill, run this from the dotfiles checkout:

```sh
bash .bin/install-agent-guides "$PWD"
```

For Codex only, run `bash .bin/install-agent-guides --codex-only "$PWD"`
to link the guide and skill without touching Claude Code settings.

To test the link installation in a temporary home:

```sh
bash tests/install-agent-guides.sh
```
