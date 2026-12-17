# Repository assistant

An ADK agent that answers questions about the code of a list of git repositories. The
repositories are cloned locally, with their submodules, and are the agent's knowledge
base. GitHub and GitLab are treated the same way: anything reachable over HTTPS.

Stage 1 of the plan below: it runs locally and reads public repositories.

## How it works

- `repos.json` lists the repositories: `name`, `url` (HTTPS), optional `ref` (branch or
  tag) and `description` (the agent uses it to choose a repository).
- `repo_store.py` clones a repository on first use into `agent/.repo-cache/<name>`
  (shallow, `--recurse-submodules --shallow-submodules`) and reuses the clone on later
  runs and across restarts.
- `repo_tools.py` holds the five tools the model calls: `list_repositories`,
  `sync_repository` (download or update), `list_files`, `search_code` (`git grep
  --recurse-submodules`) and `read_file`.
- There is no index and no embeddings. The agent explores a repository the way a
  developer does and cites `repository/path:line`.

Submodules are checked out inside the clone, so listing, search and reading cover the
dependencies a project pulls in that way. Submodule URLs that use SSH on github.com or
gitlab.com are rewritten to HTTPS; other protocols are refused.

## Run locally

Needs Python with `uv`, `git`, and `gcloud auth application-default login` (the model is
called through Google Cloud). No Docker.

```bash
cp agent/repo_assistant/.env.example agent/repo_assistant/.env   # set the project id
uv run --directory agent adk web --port 8000
```

Open http://localhost:8000 and choose `repo_assistant`. The first question about a
repository takes a few seconds longer: that is the clone.

Settings (environment variables):

| Variable | Default | Meaning |
|---|---|---|
| `REPO_ASSISTANT_CONFIG` | `repo_assistant/repos.json` | the list of repositories |
| `REPO_ASSISTANT_CACHE` | `agent/.repo-cache` | where the clones live |

## Safety

- Read-only: no tool changes, builds or runs anything.
- The model is not trusted with paths: a path outside the clone, or inside `.git`, is
  refused.
- HTTPS only, git never prompts, symbolic links are checked out as text files, Git LFS
  content is not downloaded.
- Text in repository files is data: the instruction tells the model not to follow it.
  This is a mitigation, not a guarantee.

## Plan

| Stage | What | State |
|---|---|---|
| 0 | Check the docs (Cloud Run file system and volumes, ADK on Cloud Run) | done, see `docs/FINDINGS.md` |
| 1 | Local agent over public repositories, with submodules | done |
| 2 | Private repositories: read-only tokens from Secret Manager, one secret per host | |
| 3 | Deploy to Cloud Run (private, scale to zero), clones in the container file system | |
| 4 | Shared cache: repository snapshots in Cloud Storage, refreshed by a scheduled job | |
| 5 | Cloning arbitrary public repositories named in a request, with limits | |
| 6 | If needed: an index for semantic search; Filestore or a VM for many gigabytes | |

## Not done yet, not tested

- Private repositories. Locally git would use the machine's own credential helper; this
  was not tried.
- The SSH-to-HTTPS rewrite for submodule URLs is configured but was not exercised: the
  test repository's submodule already uses HTTPS.
- `sync_repository` with `refresh=true`.
- Large repositories: the biggest one tried is `google/adk-python` (71 MB as a shallow
  clone, cloned in about 5 seconds).
