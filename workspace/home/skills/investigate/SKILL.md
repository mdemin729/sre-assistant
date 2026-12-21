---
name: investigate
description: How to investigate a question about the code of a repository in this workspace. Use when asked why something behaves as it does, where something is implemented, or what changed recently.
---

# Investigate a question about the code

1. Find the repository under `~/repos` and read its `README.md` and `AGENTS.md` or
   `CLAUDE.md` first.
2. Search with `rg` before opening files; open only the files the search points to.
3. For "what changed": `git log --oneline -20 -- <path>` and `git show <commit> -- <path>`.
4. Answer with the file paths and line numbers you read, and quote the lines the answer
   rests on. Say what you did not check.
