# Git workflow across computers

## Set up another computer

Sign in to the GitHub account with access to this repository and clone it with `gh repo clone OWNER/REPOSITORY` or `git clone` using its GitHub URL. From the repository root, enable the local push guard on each clone:

```powershell
git config --local core.hooksPath .githooks
python tools/project.py status
```

The project generator enables this guard for the new project's first checkout. The guard allows the first push that creates `main`, rejects subsequent direct pushes to `main`, and checks online `origin/main` so stale branch pushes that lack the latest `origin/main` commits are blocked (override intentionally with `STOPWATCH_ALLOW_BEHIND=1`, or skip when offline via `STOPWATCH_OFFLINE=1`). Each new clone needs its own Git configuration. If the clone already uses a custom hooks path, integrate the `pre-push` check into that hook before changing the path.

## Make and merge a change

```mermaid
flowchart LR
  Sync["1. project.py status & git pull --ff-only"] --> Lock["2. project.py lock --owner agent [--hardware]"]
  Lock --> Branch["3. Create branch from origin/main"]
  Branch --> Verify["4. Edit, verify & push branch (pre-push guard)"]
  Verify --> PR["5. PR -> green merge-ready CI -> merge"]
  PR --> Unlock["6. Pull main & project.py unlock"]
```

1. In a clean working tree, run `python tools/project.py status` (which checks online `origin/main`, latest boilerplate release, and GitHub `in-work` locks automatically), run `git fetch origin`, and acquire a lock (`python tools/project.py lock --owner "<agent>" --note "<task>" [--hardware]`) before shared or device work. Then start a new branch from `origin/main`, for example `git switch -c codex/add-lap-timing origin/main`. Give each task its own branch. A separate Git worktree can hold another branch when working in parallel on one computer.
2. Commit the work on that branch and push it with `git push -u origin HEAD`. From another computer, fetch and check out the same remote branch before continuing that task. Coordinate edits when two people or sessions work on the same branch.
3. Open a pull request into `main`. Describe the change and link its requirement IDs and test evidence. Review the diff, address conflicts or failures, and merge through GitHub once `merge-ready` passes. The check covers the starter and all module jobs.
4. After the merge, switch to `main`, run `git pull --ff-only`, and release any repo/hardware lock with `python tools/project.py unlock --owner "<agent>"`. Start the next change from the updated `origin/main`.

## Configure a GitHub repository

When the repository supports branch protection or rulesets, target `main`, require a pull request and the `merge-ready` status check, block force pushes and deletion, and include administrators in the rule. On a single-account project, choose zero mandatory approvals until another reviewer is available. Review the diff before merging.

If GitHub reports that protection is unavailable for the current private repository, the local guard applies in configured clones and the PR check still reports results. GitHub does not enforce the PR requirement on other clients in that case. Set up the server rule when private protection is available or when the project is intentionally made public.
