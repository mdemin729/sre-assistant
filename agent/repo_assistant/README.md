# Repository assistant

An ADK agent that answers questions about the code of a list of git repositories. The
repositories are cloned locally, with their submodules, and are the agent's knowledge
base. GitHub and GitLab are treated the same way: anything reachable over HTTPS.

Stages 1 and 2 of the plan below: it runs locally and reads public and private repositories.

## How it works

The agent is a composition of two components of the library in
[`agent/adk_components`](../README.md); `agent.py` here is ten lines.

- `agent/config/default.yaml` holds the settings: `repositories` (by name: `url` over
  HTTPS, optional `ref` — branch or tag — `description`, which the agent uses to
  choose a repository, and `connection` for a private host) and `connections`. A
  profile file next to it (`ADK_PROFILE`) overrides single keys, e.g. a branch.
- `adk_components/git/store.py` clones a repository on first use into
  `agent/.repo-cache/<name>` (shallow, `--recurse-submodules --shallow-submodules`) and
  reuses the clone on later runs and across restarts.
- `adk_components/git/toolset.py` holds the five tools the model calls:
  `list_repositories`, `sync_repository` (download or update), `list_files`,
  `search_code` (`git grep --recurse-submodules`) and `read_file`.
- `adk_components/git/agent.py` is the agent around them (`repository_expert`).
- There is no index and no embeddings. The agent explores a repository the way a
  developer does and cites `repository/path:line`.

Submodules are checked out inside the clone, so listing, search and reading cover the
dependencies a project pulls in that way. Submodule URLs that use SSH on github.com or
gitlab.com are rewritten to HTTPS; other protocols are refused.

## Private repositories

`connections` in `agent/config/default.yaml` describes the private hosts, each with the
name of a secret in Secret Manager that holds a read-only access token (GitLab: a personal, group or project access token with
the `read_repository` scope; GitHub: a fine-grained token with read access to contents):

```yaml
connections:
  gitlab/main: {type: git_host, host: gitlab.com, token: gitlab-read-token}
repositories:
  shop-app: {url: "https://gitlab.com/acme/shop-app.git", connection: gitlab/main}
```

The value is read with Application Default Credentials when git needs it, locally and
in the cloud alike. It is never written to the settings files, to the git configuration or
into the clone: it is placed in the environment of the git child process, and git asks
for it through a credential helper that prints that variable. One token serves every
repository and submodule on the same host. For tests a token may instead come from an
environment variable: `{"env": "GITLAB_READER_TOKEN"}`.

## Integration test with a local GitLab

`agent/tests/gitlab/` starts GitLab CE in Docker and checks the private path end to end.

```bash
bash agent/tests/gitlab/setup.sh        # first start: about 5 minutes, 1.4 GB image, ~4 GB RAM
bash agent/tests/gitlab/test.sh         # store and tools, no model calls
bash agent/tests/gitlab/test.sh --ask   # also asks the agent a question
bash agent/tests/gitlab/test.sh --secret-manager   # token read from Secret Manager (a temporary secret)
docker compose -p gitlab-test down -v   # remove the container and its data
```

`setup.sh` creates a private group `demo` with two private projects (`shop-app`, which
includes `pricing-lib` as a submodule), a user `agent-reader` with the Reporter role and
a `read_repository` token for that user. Generated secrets live in
`agent/tests/gitlab/.env` (git-ignored) and are valid for that container only. GitLab
listens on http://localhost:8939 (8929, GitLab's usual example port, may be taken).

The test checks: no token and a wrong token are refused; the read-only token clones the
project and its private submodule; search and read reach into the submodule; a refresh
works; the token is not found in any file of the cache.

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
| `ADK_PROFILE` | none | the profile: `agent/config/<profile>.yaml` is laid over `default.yaml` |
| `FLOW_GIT__CACHE_DIR` | `agent/.repo-cache` | where the clones live |
| `FLOW_REPOSITORIES__<NAME>__REF` | as in the files | the branch or tag of one repository |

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
| 2 | Private repositories: read-only token per host, taken from an environment variable | done, tested against a local GitLab |
| 3 | Deploy to Cloud Run (private, scale to zero), tokens from Secret Manager, clones in the container file system | |
| 4 | Shared cache: repository snapshots in Cloud Storage, refreshed by a scheduled job | |
| 5 | Cloning arbitrary public repositories named in a request, with limits | |
| 6 | If needed: an index for semantic search; Filestore or a VM for many gigabytes | |

## Not done yet, not tested

- Private repositories on gitlab.com and GitHub: the token path was tested against the
  local GitLab container only.
- That the read-only token cannot push was not checked (the agent has no tool that
  would try).
- The SSH-to-HTTPS rewrite for submodule URLs is configured but was not exercised: the
  test repository's submodule already uses HTTPS.
- Large repositories: the biggest one tried is `google/adk-python` (71 MB as a shallow
  clone, cloned in about 5 seconds).
