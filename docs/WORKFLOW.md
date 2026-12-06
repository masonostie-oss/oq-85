# Workflow: apply an update, check it, push it

The repo is `github.com/masonostie-oss/oq-85`, branch `main`. Work from WSL in the repo folder (`/mnt/c/Users/Mason/Documents/OQ-85`).

New work from a Claude session arrives as a zip overlay: a zip that contains an `OQ-85/` folder with only the changed files.

1. Unzip over the repo, overwrite all:
   `unzip -o /mnt/c/Users/Mason/Downloads/<overlay>.zip -d /mnt/c/Users/Mason/Documents/`
2. Check: `bash scripts/run_tests.sh` (expect 31/31 runs with zero trace differences, 0 / 80000 pixels differ, and ALL PASS on every Ten 85 line, the last one being Ten 85 on the RTL)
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
