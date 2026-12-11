# Workflow: apply an update, check it, push it

The repo is `github.com/masonostie-oss/oq-85`, branch `main`. Work from WSL in the repo folder (`/mnt/c/Users/Mason/Documents/OQ-85`).

New work from a Claude session arrives as a zip overlay: a zip that contains an `OQ-85/` folder with only the changed files.

1. Unzip over the repo, overwrite all:
   `unzip -o /mnt/c/Users/Mason/Downloads/<overlay>.zip -d /mnt/c/Users/Mason/Documents/`
2. Check: `bash scripts/run_tests.sh` (it stops at the first failure; a clean run ends with `=== ALL SUITES PASSED`. What each step prints is in the README, "Run the checks")
3. Look: `git status`
4. Save: `git add -A` then `git commit -m "what changed"`
5. Upload: `git push origin main`

Rules of thumb
- Commit before starting a new overlay, so any overlay can be undone with `git checkout .` (changed files) after a bad apply.
- `.gitignore` keeps build output out (`sim/obj_*`, `sim/parity_out`, generated parity ROMs, the kit's `.bin` and `.bmp`, `build/` and the generated Ten 85 art such as `tiles.bin`). Hand-written `.owfc` sources are committed. If `git status` ever lists `obj_` folders, stop.
- `LF will be replaced by CRLF` warnings are harmless.
- `dubious ownership`: `git config --global --add safe.directory /mnt/c/Users/Mason/Documents/OQ-85`
- Push rejected with `fetch first`: `git pull --rebase origin main`, then push again.
- Committed the wrong thing, not pushed yet: `git reset --soft HEAD~1`, fix, commit again.

## Work that arrives as a branch
Some Claude sessions push a branch to GitHub instead of sending a zip (for example `exe-to-main`, `fix/confirm-box`).
Nothing reaches `main` until Mason merges it: Claude asks before opening a pull request, and never pushes to `main`.
GitHub Actions runs the whole suite on every push and pull request (`.github/workflows/tests.yml`; the Windows app's
own build is `.github/workflows/windows-app.yml`), so a pull request shows a green tick or a red cross before it is
merged. To try a branch at home first: `git fetch origin`, `git switch <branch>`, `bash scripts/run_tests.sh`, then
`git switch main` to go back.

