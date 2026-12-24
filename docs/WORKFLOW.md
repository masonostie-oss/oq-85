# How a change gets into main

The repo is `github.com/masonostie-oss/oq-85`. Only Mason merges to `main`. Claude works on branches, and asks before it
pushes one or opens a pull request.

1. **A branch.** One piece of work gets one branch, named for what it does (`fix/colour-path`, `feat/link-play`).
2. **A pull request.** GitHub runs the full test suite on it (`.github/workflows/tests.yml`) and builds OQ85.exe
   (`.github/workflows/windows-app.yml`). Wait for the green ticks.
3. **Merge.** Mason presses **Merge pull request**, then **Delete branch**.
4. **The new exe.** A merge that touches the app or its software rebuilds OQ85.exe and puts the zip on the `windows-app-build` branch. That branch is
   made by GitHub: keep it, and never merge it.

A new decision goes in `docs/DECISIONS.md` with the next free number, in the same pull request as the change. Finishing a step
updates `docs/ROADMAP.md` too. A new version gets its row in [VERSIONS.md](VERSIONS.md), under "When a new version ships".

## On Mason's computer
Work from WSL in `/mnt/c/Users/Mason/Documents/OQ-85`.

- Get the latest: `git switch main`, then `git pull`
- Try a branch before merging: `git fetch origin`, `git switch <branch>`, `bash scripts/run_tests.sh`, then
  `git switch main` to go back
- `LF will be replaced by CRLF` warnings are harmless.
- `dubious ownership`: `git config --global --add safe.directory /mnt/c/Users/Mason/Documents/OQ-85`
- Push rejected with `fetch first`: `git pull --rebase origin main`, then push again.
- Committed the wrong thing and haven't pushed: `git reset --soft HEAD~1`, fix, commit again.
- `.gitignore` keeps build output out (`build/`, `sim/obj_*`, generated ROMs and art). If `git status` ever lists `obj_`
  folders, stop.

## Work that arrives as a zip
Some Claude sessions send a zip with an `OQ-85/` folder that holds only the changed files. If the same work is on a branch,
use the branch and skip the zip.

1. Commit or stash your own changes first, so a bad apply can be undone with `git checkout .`
2. `unzip -o /mnt/c/Users/Mason/Downloads/<name>.zip -d /mnt/c/Users/Mason/Documents/`
3. `bash scripts/run_tests.sh`, then look at `git status`
4. `git switch -c <branch>`, `git add -A`, `git commit -m "what changed"`, `git push -u origin <branch>`, and open a pull
   request

A zip made before 2026-12-24 uses the old folders (`tools/test_*.py`, pictures in `docs/`). Don't unzip one over the repo now:
it would bring the old files back.
