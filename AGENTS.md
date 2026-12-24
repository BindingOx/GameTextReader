# AGENTS.md

## Remote safety (GitHub)

`origin` is `BindingOx/GameTextReader`, the user's fork of `MertenNor/GameTextReader`. It holds the user's own commits (tray + patcher). Nothing else has them except the local clone.

- Never run `gh repo delete`, `git push --force`, or delete remote branches without first showing the target's last commits and getting a yes for that exact target.
- Before `gh repo fork`, check whether a fork exists: `gh repo view BindingOx/GameTextReader --json isFork,parent`. If it does, never pass `--fork-name`: GitHub returns the existing fork and renames it. (This once caused the fork to be renamed and then deleted; only GitHub support can restore a deleted fork.)
- After creating any repo, confirm it is new before touching it: its default branch must be empty or upstream-only. User commits in it mean it is theirs.
- For upstream PRs, make a branch from the upstream tag in a separate clone (e.g. `C:\Users\Admin\GTR\pr`), push to `origin`, and PR to `MertenNor/GameTextReader`. Do not mix fork-only files (patcher, README fork notes) into it.
