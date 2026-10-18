---
description: Commit everything so the repo is clean
model: claude-haiku-5-5
effort: low
---

Commit everything, I want a clean repo.

1. Run `git status` to see what is pending.
2. Stage all changes, including untracked files, with `git add -A`.
3. Write one short commit message that summarizes the changes in imperative mood.
4. Commit with that message and end it with:
   Co-Authored-By: Claude Haiku 5.5 <noreply@anthropic.com>
5. Run `git status` again and confirm the working tree is clean.

Do not push, do not amend existing commits, and do not skip hooks.
