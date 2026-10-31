---
name: github-starring
description: >
  Manage GitHub Stars and Star Lists via GITHUB_TOKEN (PAT) or gh CLI, with
  agent-native classification so the AI agent can autonomously decide which
  Star List(s) each starred repository belongs to. Covers Star management
  (star/unstar/list/info/check with keyword, topic, language, and unclassified
  filters), Star List management (create/edit/delete/list/show/add-repo/remove-repo/move-repo),
  and an agent-native classification workflow (context/apply): `context` exports
  each repository's metadata (optionally with a README excerpt via `--readme`) for
  the agent to read and judge, and `apply` applies the decisions.
  A `sync` command fetches all data and writes TOML snapshots.
license: MIT
version: "4.1.0"
---

# GitHub Starring

Manage your GitHub Stars and Star Lists from the command line using a Personal Access Token (PAT) or the authenticated `gh` CLI, and let the AI agent autonomously classify starred repositories into appropriate Star Lists.

## Authentication

The scripts use `GITHUB_TOKEN` (or `GH_TOKEN`) in this priority order:

1. `GITHUB_TOKEN` environment variable
2. `scripts/.env` file containing `GITHUB_TOKEN=ghp_...`
3. Fallback: `gh` CLI (if installed and authenticated via `gh auth login`)

Create a token at <https://github.com/settings/tokens> with these scopes:

- **repo** (for starring/unstarring private and public repos)
- **read:user** / **user** (for reading and mutating Star Lists)

**Mutating Star Lists needs the `user` scope.** A plain `gh auth login` only grants `gist, read:org, repo`: every read works, but `apply`, `add-repo`, `remove-repo`, `move-repo`, and list `add`/`edit`/`remove` are rejected with `INSUFFICIENT_SCOPES`. Batch commands abort on the first such rejection and print the fix:

```bash
gh auth refresh -h github.com -s user
```

Check the current scopes with `gh auth status`.

For fine-grained tokens, grant access to your starred repositories and user data.

## Quick Reference

Run from the `skills/github-starring/scripts` directory (or via `uv run scripts/main.py` from the skill root):

```bash
cd skills/github-starring/scripts

# 0. Configure authentication (optional if gh CLI is already logged in)
echo "GITHUB_TOKEN=ghp_your_token_here" > .env

# 1. Sync everything to output/stars.toml + output/lists.toml
uv run main.py sync

# 2. Star List management
uv run star_lists.py list --no-sync                          # list all lists (fast, from cache)
uv run star_lists.py list --repos                            # list all lists with their repos (live)
uv run star_lists.py show "🤖 LLM" --no-sync -q agent        # inspect a single list and filter repos
uv run star_lists.py add "My New List" -d "Description"      # create a list
uv run star_lists.py edit "My New List" -n "Renamed" -d ".." # edit list name, description, or privacy
uv run star_lists.py remove "Renamed" --yes                  # delete a list (does NOT unstar repos)
uv run star_lists.py add-repo "🤖 LLM" owner/repo1           # add repos to a list (preserves other lists!)
uv run star_lists.py remove-repo "🤖 LLM" owner/repo1 --yes  # remove repos from a list (preserves other lists!)
uv run star_lists.py move-repo "🎲 Fun" "🤖 LLM" owner/repo1 # move repos from one list to another
uv run star_lists.py sync                                    # refresh output/lists.toml

# 3. Star management
uv run stars.py list -n 20                                   # list latest 20 stars (live)
uv run stars.py list --no-sync -l Python -q agent            # search cached stars by language & keyword
uv run stars.py list --no-sync --topic mcp                   # filter cached stars by topic
uv run stars.py list --no-sync --unclassified                # list stars not in any Star List
uv run stars.py list --no-sync --in-list "🤖 LLM"            # list stars belonging to a specific list
uv run stars.py info owner/repo1 owner/repo2 --no-sync       # inspect repo details & Star List memberships
uv run stars.py add owner/repo1 --list "🤖 LLM"              # star repo and assign to a Star List at once
uv run stars.py remove owner/repo1 --yes                     # unstar repo
uv run stars.py check owner/repo                             # check if starred
uv run stars.py sync                                         # refresh output/stars.toml

# 4. Agent-Native Classification (the agent reads each repo and decides)
uv run recommend.py context                                  # export lists + unclassified repos for the agent to read
uv run recommend.py context --all -q agent -n 30             # export specific/all repos for reclassification
uv run recommend.py context --readme 600                     # also attach a README excerpt per target repo
uv run recommend.py apply '[{"repo":"o/r","list":"🤖 LLM"}]' # apply assignments (merges with existing lists)
uv run recommend.py apply '[{"repo":"o/r","lists":["🤖 LLM","🛠️ Dev"]}]' --replace  # overwrite repo's lists
uv run recommend.py apply @assignments.json --dry-run        # preview changes without mutating GitHub
uv run recommend.py apply @assignments.json --workers 6 --rate 60  # paced parallel mutations (the defaults)
```

Or use the unified CLI (`main.py`):

```bash
uv run main.py lists list --no-sync
uv run main.py lists show "🤖 LLM" --no-sync
uv run main.py stars list --unclassified --no-sync
uv run main.py recommend context
uv run main.py sync
```

## Architecture & Scripts

| Script          | Purpose                                                                                    | Key subcommands                                                                            |
| --------------- | ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------ |
| `main.py`       | Unified CLI router; combined `sync` entrypoint                                             | `lists`, `stars`, `recommend`, `sync`                                                      |
| `star_lists.py` | Manage Star Lists (create/edit/delete/list/show/add/remove/move/sync)                      | `list`, `show`, `add`, `edit`, `remove`, `add-repo`, `remove-repo`, `move-repo`, `sync`    |
| `stars.py`      | Manage starred repositories (star/unstar/list/info/check/sync)                             | `list`, `info`, `add`, `remove`, `check`, `sync`                                           |
| `recommend.py`  | Agent-native context exporter and assignment applier                                       | `context`, `apply`                                                                         |
| `common.py`     | Shared helpers: auth, REST/GraphQL calls, retries, rate-limit pacing, TOML & node_id cache | `sync_all`, `sync_stars`, `sync_lists`, `build_repo_to_lists_map`, `fetch_readme_excerpts` |

---

## Agent-Native Classification Workflow (AI Autonomous Classification)

When the user asks you (the AI Agent) to classify unclassified stars, organize their GitHub stars into Star Lists, or audit existing classifications, **you are the classifier**: read the repository information exported by `recommend context` and decide. There is no automatic scorer — text similarity against list names was tried and removed because it was wrong far too often to be useful.

### Step 1: Sync & Export Classification Context

First, if the user recently starred new repositories (or if `output/stars.toml` / `output/lists.toml` is stale), run `sync` or pass `--sync` to `context`:

```bash
cd skills/github-starring/scripts
uv run main.py recommend context --sync -n 50
```

If local TOML snapshots are already fresh, omit `--sync` for instant output:

```bash
uv run main.py recommend context -n 50
```

- By default, `context` outputs a compact Markdown brief containing:
  1. **All Available Star Lists**: each list's display name (e.g. `🤖 LLM`), slug (`llm`), GraphQL ID, description, top languages, and sample repositories.
  2. **Target Repositories to Classify**: each repository's `owner/repo`, primary language, topics, description, current lists (if `--all` is used), and — with `--readme N` — the first N characters of its README.
- If there are more than 50 unclassified repos, paginate through them with `--offset 50 -n 50`, `--offset 100 -n 50`, etc.
- To audit or re-classify already classified repos, pass `--all` (optionally combined with `-q <keyword>`, `-l <lang>`, or explicit `owner/repo` arguments).
- Pass `--readme N` (e.g. `--readme 600`) whenever target repos may have terse or missing descriptions; it costs one REST request per target repo, fetched in parallel.

### Step 2: Agent Semantic Reasoning

Read the output of `recommend context` and decide the best Star List(s) for each repository:

1. **Understand the repository's true purpose** from its `description`, `topics`, `language`, and README excerpt — not from its name. Domain jargon hides the answer (e.g., `black-forest-labs/flux2` is an image generation model -> `🎨 Image`; `PrefectHQ/fastmcp` is an MCP framework -> `🤖 LLM`). When the exported information is still not enough to decide, inspect the repository (re-run `context` with `--readme`, or read its README) instead of guessing.
2. **Single or multi-list assignment**: Assign each repo to the most fitting Star List, or to 2 lists when it genuinely spans categories (e.g., an AI web crawler fits both `🤖 LLM` and `🌐 Web`).
3. **Propose a new Star List if needed**: If a group of repos clearly belongs to a new domain not covered by existing lists, you can create a new list via `uv run star_lists.py add "<Emoji> <Name>" -d "<Description>"` (after confirming with the user if appropriate). Keep one emoji per list: two lists sharing an emoji (e.g. `🎨 Image` and `🎨 Design`) are easy to mix up, so rename one with `star_lists.py edit <list> --name "<New Emoji> <Name>"`.
4. **Match by list name, slug, or emoji-stripped name**: `apply`, `add-repo`, `remove-repo`, and `move-repo` all accept the full name (`"🤖 LLM"`), the slug (`"llm"`), the name without emoji (`"LLM"`), or the GraphQL ID (`"UL_..."`).
5. **Decide the scope of each list before judging repos**: write down what every existing list covers (and what has no home yet), then place each repo against those definitions. On a full audit expect to read every repo; a few hundred decisions is normal.
6. **Validate before applying**: machine-check the decisions (each repo really is in the list you are moving it from, every target list exists, no repo is assigned twice), then always run `apply --dry-run` and keep its output as the revert record (`previous_lists` -> `target_lists`).
7. **GraphQL cannot batch the fetch**: one nested query holding every list and its items is rejected by GitHub's gateway (`HTTP 502`) once it grows past a few hundred items, so lists are fetched with one request per list, in parallel.
8. **Stay inside GitHub's rate limits when applying**: `apply` sends at most one mutation per second (`--rate 60`) and keeps at most `--workers 6` requests in flight, so several hundred repos take a few minutes instead of one round trip each. Do not raise `--rate` past 80 or run a second `apply` while one is still running; see [Rate Limits](#rate-limits).

### Step 3: Present or Apply Assignments

- If the user asked you to classify automatically, or after the user approves your proposed table, execute `recommend apply`:

```bash
uv run main.py recommend apply '[
  {"repo": "owner/repo1", "list": "🤖 LLM"},
  {"repo": "owner/repo2", "lists": ["🎨 Image", "🤖 LLM"]}
]'
```

- For larger batches, write the JSON array to a file (e.g. `../output/assignments.json`) and pass `@../output/assignments.json`:

```bash
uv run main.py recommend apply @../output/assignments.json
```

- **Merge vs. Replace**:
  - By default, `recommend apply` **merges** new list assignments with any lists the repository already belongs to (it never accidentally wipes existing list memberships).
  - When re-classifying a repo from scratch (moving it out of old lists and into the newly specified list(s)), pass `--replace`:

```bash
uv run main.py recommend apply '[{"repo": "owner/repo", "list": "🛠️ Dev"}]' --replace
```

---

## Rate Limits

`apply` is built around the limits GitHub documents for personal access tokens ([REST](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api), [GraphQL](https://docs.github.com/en/graphql/overview/rate-limits-and-query-limits-for-the-graphql-api)):

| Limit                                                 | GitHub's number                                 | What this skill does                                                               |
| ----------------------------------------------------- | ----------------------------------------------- | ---------------------------------------------------------------------------------- |
| Concurrent requests (REST + GraphQL share one budget) | at most 100                                     | `--workers` (default 6, capped at 32) bounds the in-flight mutations               |
| GraphQL secondary limit                               | 2,000 points/min; a request with a mutation = 5 | at most 400 mutations/min would fit; the pacing below is far stricter              |
| Content-generating requests                           | 80/min and 500/h                                | `--rate` (default 60, capped at 80) keeps a 25% margin under the per-minute number |
| Guidance for mutations                                | pause at least 1 second between them            | one mutation per second by default; the pool only overlaps the network round trips |

- Every mutation in the skill (including `add-repo`, `remove-repo`, `move-repo`) passes through the same pacer, so mixing commands cannot exceed the rate.
- Repos whose membership is already correct are skipped without a request, and `context` / `apply --dry-run` never mutate.
- On a `403`/`429` rate-limit response **all** requests pause: for `retry-after` seconds when GitHub sends it, otherwise until `x-ratelimit-reset` when the budget is exhausted, otherwise for a minute, doubling on each repeated hit. After 3 consecutive limits the command fails instead of hammering the API.
- `apply` reports `elapsed_seconds` and the summary JSON keeps one `results` entry per repo, in input order.

---

## `recommend context --json` Output

```json
{
  "generated_at": "2026-12-11T...",
  "total_stars": 835,
  "total_lists": 21,
  "total_unclassified": 0,
  "offset": 0,
  "returned_repos": 50,
  "lists": [
    {
      "id": "UL_xxx",
      "name": "🤖 LLM",
      "slug": "llm",
      "description": "LLM, agents, MCP, AI frameworks",
      "total_count": 63,
      "top_languages": ["Python", "TypeScript"],
      "sample_repos": ["PrefectHQ/fastmcp"]
    }
  ],
  "repos": [
    {
      "repo": "owner/repo",
      "description": "A tool for...",
      "language": "Python",
      "topics": ["cli", "automation"],
      "homepage": "",
      "stargazers_count": 1234,
      "archived": false,
      "current_lists": [],
      "readme": "Only present when --readme N is passed: the first N characters of the README."
    }
  ]
}
```

## Common Mistakes & Best Practices

| ❌ Don't                                                                                  | ✅ Do                                                                                                                   |
| ----------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| Call raw `updateUserListsForItem` with only `[new_list_id]` (wipes existing memberships!) | Use `star_lists.py add-repo`, `remove-repo`, `move-repo`, or `recommend.py apply` which preserve existing lists         |
| Fetch live GraphQL lists on every read-only query when cache is already fresh             | Pass `--no-sync` to `lists list`, `lists show`, `stars list`, and `stars info` for instant local TOML queries           |
| Classify a repo from its name when its description is terse or empty                      | Re-run `recommend context --readme N` and read the README excerpt before choosing the Star List(s)                      |
| Pass `--replace` to `recommend apply` when you only want to add a secondary list          | Omit `--replace` (default merges with existing lists); only use `--replace` when intentionally overwriting lists        |
| Crank `--rate` past 80 or stack several `apply` runs to go faster                         | Keep the defaults (1 mutation/s, 6 workers); a secondary rate limit costs a pause of a minute or more for every request |

---

## Output Files

After running `sync`, the `output/` directory contains two TOML snapshots:

### `output/stars.toml`

```toml
generated_at = "2026-10-31T..."
total = 835

[[stars]]
full_name = "owner/repo"
name = "repo"
owner = "owner"
owner_type = "User"
description = "..."
url = "https://github.com/owner/repo"
homepage = ""
language = "Python"
stargazers_count = 12345
forks_count = 123
open_issues_count = 45
license = "MIT"
topics = ["cli", "tools"]
archived = false
fork = false
is_private = false
created_at = "2020-01-01T00:00:00Z"
updated_at = "2026-08-01T00:00:00Z"
pushed_at = "2026-08-15T00:00:00Z"
starred_at = "2026-03-29T12:00:00Z"
node_id = "R_kgDO..."
database_id = 123456789
```

### `output/lists.toml`

```toml
generated_at = "2026-10-31T..."
total_lists = 20
total_repos_in_lists = 836

[[lists]]
id = "UL_kwDO..."
name = "🤖 LLM"
slug = "llm"
description = "大语言模型、Agent、MCP、AI框架"
is_private = false
created_at = "2026-03-29T..."
updated_at = "2026-08-01T..."
last_added_at = "2026-08-15T..."
total_count = 63

[[lists.repos]]
name_with_owner = "some/repo"
description = "..."
url = "https://github.com/some/repo"
stargazers_count = 5000
language = "Python"
```

## Safety Rules

1. **Destructive actions confirm by default**: `remove` (lists, stars, and list items) prompts for confirmation unless `--yes` is passed.
2. **Deleting a list does NOT unstar its repos**; it only removes the grouping.
3. **Removing a repo from a list does NOT unstar it**, and **does NOT remove it from other lists**.
4. **Adding a repo to a list preserves its existing list memberships** (unless `recommend apply --replace` is explicitly used).
5. **Mutations auto-sync**: after a successful `add`/`edit`/`remove`/`move-repo`/`apply`, the corresponding TOML file is refreshed automatically.
6. **No credentials are stored in code**: the token is read from environment variables, `scripts/.env` (gitignored), or `gh auth token`.
7. **`recommend.py` never mutates data in `context` or `apply --dry-run` modes**.

---

## Tests

Offline regression tests (network calls are mocked) live in `tests/`. Run them from the skill root:

```bash
uv run --with pytest pytest tests
```

If the default pytest temp directory is not writable, pass `--basetemp=output/pytest-tmp -p no:cacheprovider`.
