# AGENTS.md — Coding Agent Instructions

You should always use English in codes and markdown files.

## Build / Run / Test Commands

You can use `uv run xxx.py` to run python scripts.

## Git

The repository is configured in co-located mode with both Git and **Jujutsu (`jj`)** (`--colocate`). Both `git` and `jj` commands can be used seamlessly.

### Commit Message Format

Format: `<emoji> <short description>`

Rules:

- Use an emoji that matches the change type (e.g. 📝 docs, ✨ new feature, 🐛 fix, 🎨 style, 📊 charts), combined with Conventional Commits format (`feat:`, `fix:`, `refactor:`, `chore:`, `docs:`).
- Keep it short (one line, max ~50 chars)
- Accurately describe what changed in the files
- Use imperative mood, lowercase (e.g. "add", "fix", "update")
- **Write in English**

### Jujutsu (`jj`) Best Practices

- **Update change description**: Use `jj describe -m "<gitmoji> <message>"` to set or update the description of the current working change (`@`).
- **Start a new task / commit**: After completing the current task, use `jj new` to finalize the current change and open a clean working copy.
- **Auto-absorb amendments**: When making secondary fixes to existing commits, run `jj absorb` to automatically fold modifications back into their respective historical changes without manual rebasing.
- **Branches & push**: Keep local bookmarks tracking remote branches (e.g., `jj bookmark track main@origin`); push using `jj git push --bookmark <branch>` or standard `git push`.
- **Safe experimentation**: Use `jj undo` and `jj op log` to safely experiment and revert mistakes.

### Operation Boundaries

- Only execute `git commit` / `jj describe` to finalize changes when the user explicitly requests it.
- Do not push unless the user explicitly asks; "commit" means local commit only, not push.

## Common Tasks

### Editing existing skills

1. Read the skill's `SKILL.md` first to understand the structure
2. Only load references relevant to your change — do not load all references
3. Follow the `❌`/`✅` comparison table pattern for error guidance
4. Verify frontmatter YAML is valid after edits

## Markdown Files

- Write all Markdown files in English (see the rule at the top of this file).
- After editing a Markdown file, format it with Prettier before considering the change done:

  ```sh
  bunx prettier --write path/to/file.md
  ```

- Project-wide Markdown lint rules are defined in `.markdownlint.json` (e.g. MD033 inline-HTML is allowed).

## Python Files

- Format all Python files with Ruff before considering a change done. Run both the formatter and the linter to ensure engineering accuracy:

  ```sh
  uvx ruff format path/to/file.py
  uvx ruff check --fix path/to/file.py
  ```

- Ruff configuration is defined in `ruff.toml` (or `pyproject.toml`) if present; otherwise rely on Ruff defaults.

## Windows-Specific Notes

- Use PowerShell (pwsh) for shell commands
- Quote paths with spaces
