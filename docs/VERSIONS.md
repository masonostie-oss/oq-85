# Versions

Every version of OQ 85 so far, and how to open an old one. The newest is last in each table. All dates are 2026, in UTC, so
late-evening work can show the next day. Numbers in brackets are entries in [DECISIONS.md](DECISIONS.md).

## Play an old version
The ROMs of each OWL 85 version, and each Ten 85 cart, are saved in [ARCHIVE/versions](../ARCHIVE/versions/README.md).

1. In the OQ85.exe start window, use **New...** beside Memory card to make a blank card. An old OWL doesn't know what newer
   ones put on a card, so keep it away from your real one.
2. **System ROM: Choose...** and pick `sysrom.bin` from the version's folder.
3. **Board ROM (OWL): Choose...** and pick `board_rom.bin` from the same folder. The two belong together.
4. For an old Ten 85, **Game cart: Choose...** and pick its `.owp`.
5. **Power on**. Afterwards, **Built-in** on both ROMs and your own card bring today's version back.

## Look at an old version's files
- **On GitHub:** click its commit in the tables below, then **Code, Download ZIP** for a copy.
- **On your computer:** `git fetch origin`, then `git switch --detach` and the commit, such as
  `git switch --detach 857d743407d0434df6b7ff3dd180b473df554936`. `git switch main` goes back.
- **To build on it:** `git switch -c my-branch` and the commit.

Every commit here is in the history of `main`, apart from the two in the `archive` branch, so nothing needs a branch of its
own to stay. The links carry the full commit.

## OWL 85
| Version | Date | What it brought | Commit |
|---|---|---|---|
| 0.1 | Dec 9 | The first start from board ROM: logo, chime, a bare launcher, and Arcade starting Ten 85 (decision 43) | [22aa3f0](https://github.com/masonostie-oss/oq-85/tree/22aa3f056975cb90a2179fd0805c86f06a942716) |
| v1, the early 1.0 | Dec 10 | First-run setup with PopPol, profiles, memory cards, the System screen, the Tray, Spaces, Settings, Ask PopPol (45-48) | [6b32c66](https://github.com/masonostie-oss/oq-85/tree/6b32c66c7847cc8e5adf133958cf1a61cdafe1be) |
| 1.0 | Dec 11 | Drives, Notebook, Time, Utilities, Listen, Arcade scores, Cart in place of Spaces, one meaning per button, hold OWL to leave a game (49-55) | [857d743](https://github.com/masonostie-oss/oq-85/tree/857d743407d0434df6b7ff3dd180b473df554936) |
| 1.1 | Dec 11 | Files that survive a power cut or a pulled card, a check at every start, both slots in Drives and Arcade, Start menus on the launcher, an alarm over any app, "How do I...?" (57, 62, 64-66) | [863575c](https://github.com/masonostie-oss/oq-85/tree/863575cf2f9779082910dab294091538c936239f) |
| 1.2 | Dec 12 | One system volume, setting the clock in Settings, Format offered first on a blank card, typing on a keyboard, gamepads, two slots on the Pocket (67, 69) | [defca05](https://github.com/masonostie-oss/oq-85/tree/defca0599869d348ae90f7befab39a222ce6bfe8) |
| 1.3 | Dec 16 | Decimals and percent in the calculator, a clock that runs 1985 to 2084 (71) | [fdb94b5](https://github.com/masonostie-oss/oq-85/tree/fdb94b516a85cd2bbf692daa410eb95d01541480) |
| 1.4 | Dec 16 | A clipboard between apps, a mouse pointer, sending a file over the link cable (82). **Current**, now on system ROM 0.9 | [512b879](https://github.com/masonostie-oss/oq-85/tree/512b87966b8ba56631668a195abf0d7ae052b84f) |

## System ROM
| Version | Date | What it brought | Commit |
|---|---|---|---|
| 0.1 | Dec 6 | The boot ROM: self-test, error screens and beeps, the hand-off to OWL (decision 40) | [966b0e1](https://github.com/masonostie-oss/oq-85/tree/966b0e17bbe12c56a1487e6dcbafebe9708fa027) |
| 0.2 | Dec 9 | `sys_launch`, which starts a program (43) | [22aa3f0](https://github.com/masonostie-oss/oq-85/tree/22aa3f056975cb90a2179fd0805c86f06a942716) |
| 0.3 | Dec 10 | The memory card routines (45) | [6b32c66](https://github.com/masonostie-oss/oq-85/tree/6b32c66c7847cc8e5adf133958cf1a61cdafe1be) |
| 0.4 | Dec 10 | `sys_exit`, the way back to OWL (49) | [5633dfe](https://github.com/masonostie-oss/oq-85/tree/5633dfee8cbda3911e6c6ae5bc631dc5b4ff28db) |
| 0.5 | Dec 10 | The OWL kit: screens, text, input and cards shared by OWL and games (50) | [4c69914](https://github.com/masonostie-oss/oq-85/tree/4c699144245470df6ea9d6b1e4d168572d8c1fb4) |
| 0.6 | Dec 11 | Game saves and bank calls (57) | [310dd3f](https://github.com/masonostie-oss/oq-85/tree/310dd3f7bf6888160c21de0782fa5f2ab6499407) |
| 0.7 | Dec 11 | `irq_set`, so a game can run its own interrupt (62). It kept this number while OWL 1.1 and 1.2 changed it | [c68ecbf](https://github.com/masonostie-oss/oq-85/tree/c68ecbf2442b85215622479186a7718d764358b9) |
| 0.8 | Dec 16 | The clipboard calls (82) | [512b879](https://github.com/masonostie-oss/oq-85/tree/512b87966b8ba56631668a195abf0d7ae052b84f) |
| 0.9 | Dec 24 | Checks at launch that a program fits the machine (84). **Current** | [69ddc34](https://github.com/masonostie-oss/oq-85/tree/69ddc34ec4fd71045e4d7b416634706dd0735fb6) |

## Platform Contract
v0 was a draft of Dec 6, kept in the Claude project and never in this repo.

| Version | Date | What it brought | Commit |
|---|---|---|---|
| v1 | Dec 11 | Written from the code at OWL 1.0. It grew in place through system ROM 0.8 | [87923a7](https://github.com/masonostie-oss/oq-85/tree/87923a77e57417efea30bfdab9f9193fac031292) |
| v2 | Dec 24 | The first version a program can ask for and the system checks (decision 84). Written Dec 17. **Current** | [69ddc34](https://github.com/masonostie-oss/oq-85/tree/69ddc34ec4fd71045e4d7b416634706dd0735fb6) |

## Ten 85
| Version | Date | What it brought | Commit |
|---|---|---|---|
| first playable | Dec 4 | One player against three bots, on the emulator | [e896629](https://github.com/masonostie-oss/oq-85/tree/e89662904badae6b130f5daab259becf26fa4b40) |
| 1.0 | Dec 11 | Sound, setup for 2 to 4 players, bot levels, rematch; a cart of its own; hold OWL to leave (decisions 28, 29, 48, 49) | [857d743](https://github.com/masonostie-oss/oq-85/tree/857d743407d0434df6b7ff3dd180b473df554936) |
| the finish | Dec 12 | Saves with Continue, stats, two-pad play, table colors (60, 70). Its cart already says 1.1.0 | [eb4cac7](https://github.com/masonostie-oss/oq-85/tree/eb4cac7a0a41f7930afb20bdadd72de479d16942) |
| 1.1 | Dec 24 | Safer saves, a real Easy bot, the rules book, hints, trophies, a summary after each round (80). **Current** | [364ea0b](https://github.com/masonostie-oss/oq-85/tree/364ea0be1a1cbdc3a268e3e47602e196b0344e97) |

## OQ85.exe
| Version | Date | What it brought | Commit |
|---|---|---|---|
| 1.0 | Dec 11 | The app on `main` for the first time. Test builds go back to Dec 9 | [857d743](https://github.com/masonostie-oss/oq-85/tree/857d743407d0434df6b7ff3dd180b473df554936) |
| 1.1 | Dec 11 | The Card menu, notes and songs dropped onto the card, a start window that stays open (decisions 58, 66). Controllers, typing and full screen came with OWL 1.2 under the same number (67) | [863575c](https://github.com/masonostie-oss/oq-85/tree/863575cf2f9779082910dab294091538c936239f) |
| 1.4 | Dec 16 | Your PC's mouse, the Windows clipboard, a second machine on the link cable (82). **Current**. There was no 1.2 or 1.3 | [512b879](https://github.com/masonostie-oss/oq-85/tree/512b87966b8ba56631668a195abf0d7ae052b84f) |

### Old OQ85.exe downloads
The `windows-app-build` branch holds only the newest zip. GitHub also keeps the zip of each build for 90 days: open a build
below while signed in to GitHub and take **OQ85-windows** at the bottom of the page.

| Build | Made | Kept until about |
|---|---|---|
| [OWL v1, the early 1.0](https://github.com/masonostie-oss/oq-85/actions/runs/48463258667) | Dec 10 | Mar 10, 2027 |
| [OWL 1.0](https://github.com/masonostie-oss/oq-85/actions/runs/48721241291) | Dec 11 | Mar 11, 2027 |
| [OWL 1.1, OQ85.exe 1.1](https://github.com/masonostie-oss/oq-85/actions/runs/48739516664) | Dec 11 | Mar 11, 2027 |
| [OWL 1.2](https://github.com/masonostie-oss/oq-85/actions/runs/48952054807) | Dec 12 | Mar 12, 2027 |
| [Ten 85, the finish](https://github.com/masonostie-oss/oq-85/actions/runs/48993597646) | Dec 12 | Mar 12, 2027 |
| [OWL 1.3](https://github.com/masonostie-oss/oq-85/actions/runs/49838039204) | Dec 16 | Mar 16, 2027 |
| [OWL 1.4, OQ85.exe 1.4](https://github.com/masonostie-oss/oq-85/actions/runs/49925712790) | Dec 16 | Mar 16, 2027 |

After that the zip is gone, but its source isn't: the commit can be built again, and the saved ROMs run in today's app.

## The chip
| Version | Date | What it brought | Commit |
|---|---|---|---|
| before REV3 | Dec 3 | The first chip in this repo, with its assembler, compiler and emulator | [d5e155c](https://github.com/masonostie-oss/oq-85/tree/d5e155c4181476e498468152f5fcb8ec85481590) |
| REV3, package 1 | Dec 4 | One screen for the whole family, and the SYS block | [de1697e](https://github.com/masonostie-oss/oq-85/tree/de1697eca65388b99351028292be0f9c0fa1f401) |
| REV3, package 2 | Dec 6 | Second pad, timer, multiplier, sprites that slide in at the edges (decision 35) | [9292482](https://github.com/masonostie-oss/oq-85/tree/92924822492296c896feb1d78842aaf53d95c957) |
| REV3, package 3 | Dec 6 | Four palette banks, the tile attribute map, two extras for raster effects (34) | [f8268fa](https://github.com/masonostie-oss/oq-85/tree/f8268fadbcb7031c651df13ca1bad025d85719aa) |
| REV3 frozen | Dec 6 | With the audit's two fixes (37-39) | [adc6e84](https://github.com/masonostie-oss/oq-85/tree/adc6e84cb0db00372493c75b4b92e41eb75df2fb) |
| REV3 with the pin fixes | Dec 11 | Registered video and pad-clock pins (56). **Current** | [36e0be7](https://github.com/masonostie-oss/oq-85/tree/36e0be71cbc34473104893751910a338e914fa2f) |

## The OWSC language
| Version | Date | What it brought | Commit |
|---|---|---|---|
| OWSC 1.0 | Dec 9 | The language with its grammar frozen (decision 44). **Current**, with optional additions since | [22aa3f0](https://github.com/masonostie-oss/oq-85/tree/22aa3f056975cb90a2179fd0805c86f06a942716) |

## Old branches
These 25 finished branches were cleared out in the tidy-up of Dec 24. Nothing in them is lost: the first 23 are inside `main`, and the
[archive branch](https://github.com/masonostie-oss/oq-85/tree/archive) keeps the history of the last two. That branch stays, and is never merged.

| Branch | Last commit | Date | What it was |
|---|---|---|---|
| `ci/fast-core-tests` | [350e4f3](https://github.com/masonostie-oss/oq-85/commit/350e4f3b269cb0f01510d05576b1ad1bcc42a150) | Dec 11 | PR 4: the full test run on GitHub |
| `contract-v2` | [4e71693](https://github.com/masonostie-oss/oq-85/commit/4e71693a9d5a94848157fc57ebbda2392a21e9dc) | Dec 17 | Platform Contract v2 |
| `docs/after-1-0` | [67701a2](https://github.com/masonostie-oss/oq-85/commit/67701a20bf186f88f85048c60ccc8c790d6cda1b) | Dec 11 | PR 11: documents after OWL 1.0 |
| `docs/platform-contract-v1` | [fd1cbd2](https://github.com/masonostie-oss/oq-85/commit/fd1cbd2e3c634305433556179e4c5b3000563c48) | Dec 11 | PR 5 |
| `docs/soc-map-md` | [267b59e](https://github.com/masonostie-oss/oq-85/commit/267b59e77812bf598294574b3d99d3fc260b6d03) | Dec 16 | PR 12: the SoC map as a page |
| `exe-to-main` | [9a9a1a5](https://github.com/masonostie-oss/oq-85/commit/9a9a1a5cdc10f5995a0bfe3b7b18f2bc6f88f8ed) | Dec 11 | PR 2: OQ85.exe comes to `main` |
| `feat/exe-song-drop` | [e8ab1ff](https://github.com/masonostie-oss/oq-85/commit/e8ab1fffb8a528c650c165cc3163dd86a3063f9c) | Dec 11 | PR 8: songs dropped onto OQ85.exe |
| `feat/game-saves` | [d049c84](https://github.com/masonostie-oss/oq-85/commit/d049c848370559870505ec89761025c49189ad65) | Dec 11 | PR 6 |
| `feat/irq-hook` | [56eb54e](https://github.com/masonostie-oss/oq-85/commit/56eb54e4e6dcccb6a0f385b3de51240d5a2849c5) | Dec 11 | PR 7 |
| `feat/quick-actions` | [a3cfb95](https://github.com/masonostie-oss/oq-85/commit/a3cfb9542fd18150343b3fc89242af7dad945fb1) | Dec 11 | PR 10: Start menus on the launcher |
| `feat/two-slots` | [412b21c](https://github.com/masonostie-oss/oq-85/commit/412b21cd4e4c95cf0b9fff46f0478c0fec7fa44a) | Dec 11 | PR 9 |
| `fix/confirm-box` | [b77136d](https://github.com/masonostie-oss/oq-85/commit/b77136da427c8805628cb9a6511dacaa0ee65456) | Dec 11 | PR 3: a text fix in Arcade |
| `fix/main-green-owl-1-4` | [a9eee20](https://github.com/masonostie-oss/oq-85/commit/a9eee203a90b2ddd2371dc3f5bdf66efd259fe5d) | Dec 16 | PR 13: OWL 1.4 goes to `main` |
| `owl-1-2` | [defca05](https://github.com/masonostie-oss/oq-85/commit/defca0599869d348ae90f7befab39a222ce6bfe8) | Dec 12 | OWL 1.2 |
| `owl-1-3` | [fdb94b5](https://github.com/masonostie-oss/oq-85/commit/fdb94b516a85cd2bbf692daa410eb95d01541480) | Dec 16 | OWL 1.3 |
| `owl-1-4` | [06a6b30](https://github.com/masonostie-oss/oq-85/commit/06a6b30dee9403c255ecf891c9710cad849d66cf) | Dec 16 | OWL 1.4 |
| `owl-kit` | [863575c](https://github.com/masonostie-oss/oq-85/commit/863575cf2f9779082910dab294091538c936239f) | Dec 11 | OWL 1.1 |
| `records-2026-12-24` | [6b0df13](https://github.com/masonostie-oss/oq-85/commit/6b0df13a8d37a33f3b8cbe53255fc77e6897e3ae) | Dec 24 | Decision 85 and the roadmap |
| `records-tidy` | [d9d1acc](https://github.com/masonostie-oss/oq-85/commit/d9d1acc18c49ed7a505d38f6b351d78722d01b6f) | Dec 17 | PR 14 |
| `rtl/phase5-registered-outputs` | [337f893](https://github.com/masonostie-oss/oq-85/commit/337f8932f1440140e398eb73bd90daf7d0b3ef97) | Dec 11 | PR 1: the pin fixes |
| `ten85-1-1-owl14` | [e129121](https://github.com/masonostie-oss/oq-85/commit/e129121dc429d949751b2613d6df0261c7537f4d) | Dec 24 | PR 15: Ten 85 1.1 |
| `ten85-finish` | [eb4cac7](https://github.com/masonostie-oss/oq-85/commit/eb4cac7a0a41f7930afb20bdadd72de479d16942) | Dec 12 | Ten 85, the finish |
| `tidy/repo-layout` | [1b61ce3](https://github.com/masonostie-oss/oq-85/commit/1b61ce3ad9f5caa000330fb0ada89651662badc5) | Dec 24 | PR 16: the tidy-up |
| `windows-app` | [511374d](https://github.com/masonostie-oss/oq-85/commit/511374d170e5803c2d97815967c640ef1e9d6829) | Dec 16 | The first OQ85.exe work, Dec 9 to 16. **42 commits not in `main`**, though its last state is the same as `owl-1-4`. Kept in `archive` |
| `ten85-1-1` | [adbc5c6](https://github.com/masonostie-oss/oq-85/commit/adbc5c61b4bac3e64301d876c9ab661f45a4d1f9) | Dec 16 | An older copy of Ten 85 1.1, replaced by `ten85-1-1-owl14`. **1 commit not in `main`**. Kept in `archive` |

## When a new version ships
In the same pull request, add its row here and save its ROMs: run `python3 tools/build_owl.py`, then copy `sysrom.bin` and
`board_rom.bin` from `build/owl/` to a new folder in `ARCHIVE/versions/` (and `ten85.owp` if the game changed).

## Extra: give each version a name
Optional, for a day at the computer. Tags let you type `git switch --detach owl-1.4` in place of the long commit, and GitHub
lists them. Run this in the OQ-85 folder, in PowerShell or WSL; the last line shows the tags that are on GitHub.

```
git fetch origin
git tag first-import d5e155c4181476e498468152f5fcb8ec85481590
git tag rev3-package1 de1697eca65388b99351028292be0f9c0fa1f401
git tag rev3-package2 92924822492296c896feb1d78842aaf53d95c957
git tag rev3-package3 f8268fadbcb7031c651df13ca1bad025d85719aa
git tag rev3-frozen adc6e84cb0db00372493c75b4b92e41eb75df2fb
git tag rev3-pins 36e0be71cbc34473104893751910a338e914fa2f
git tag owsc-1.0 22aa3f056975cb90a2179fd0805c86f06a942716
git tag sysrom-0.1 966b0e17bbe12c56a1487e6dcbafebe9708fa027
git tag sysrom-0.2 22aa3f056975cb90a2179fd0805c86f06a942716
git tag sysrom-0.3 6b32c66c7847cc8e5adf133958cf1a61cdafe1be
git tag sysrom-0.4 5633dfee8cbda3911e6c6ae5bc631dc5b4ff28db
git tag sysrom-0.5 4c699144245470df6ea9d6b1e4d168572d8c1fb4
git tag sysrom-0.6 310dd3f7bf6888160c21de0782fa5f2ab6499407
git tag sysrom-0.7 c68ecbf2442b85215622479186a7718d764358b9
git tag sysrom-0.8 512b87966b8ba56631668a195abf0d7ae052b84f
git tag sysrom-0.9 69ddc34ec4fd71045e4d7b416634706dd0735fb6
git tag contract-v1 87923a77e57417efea30bfdab9f9193fac031292
git tag contract-v2 69ddc34ec4fd71045e4d7b416634706dd0735fb6
git tag owl-0.1 22aa3f056975cb90a2179fd0805c86f06a942716
git tag owl-1.0-early 6b32c66c7847cc8e5adf133958cf1a61cdafe1be
git tag owl-1.0 857d743407d0434df6b7ff3dd180b473df554936
git tag owl-1.1 863575cf2f9779082910dab294091538c936239f
git tag owl-1.2 defca0599869d348ae90f7befab39a222ce6bfe8
git tag owl-1.3 fdb94b516a85cd2bbf692daa410eb95d01541480
git tag owl-1.4 512b87966b8ba56631668a195abf0d7ae052b84f
git tag ten85-first e89662904badae6b130f5daab259becf26fa4b40
git tag ten85-1.0 857d743407d0434df6b7ff3dd180b473df554936
git tag ten85-1.1-early eb4cac7a0a41f7930afb20bdadd72de479d16942
git tag ten85-1.1 364ea0be1a1cbdc3a268e3e47602e196b0344e97
git tag exe-1.0 857d743407d0434df6b7ff3dd180b473df554936
git tag exe-1.1 863575cf2f9779082910dab294091538c936239f
git tag exe-1.4 512b87966b8ba56631668a195abf0d7ae052b84f
git tag archive/windows-app 511374d170e5803c2d97815967c640ef1e9d6829
git tag archive/ten85-1-1 adbc5c61b4bac3e64301d876c9ab661f45a4d1f9
git push origin refs/tags/first-import refs/tags/rev3-package1 refs/tags/rev3-package2 refs/tags/rev3-package3 refs/tags/rev3-frozen refs/tags/rev3-pins refs/tags/owsc-1.0 refs/tags/sysrom-0.1 refs/tags/sysrom-0.2 refs/tags/sysrom-0.3 refs/tags/sysrom-0.4 refs/tags/sysrom-0.5 refs/tags/sysrom-0.6 refs/tags/sysrom-0.7 refs/tags/sysrom-0.8 refs/tags/sysrom-0.9 refs/tags/contract-v1 refs/tags/contract-v2 refs/tags/owl-0.1 refs/tags/owl-1.0-early refs/tags/owl-1.0 refs/tags/owl-1.1 refs/tags/owl-1.2 refs/tags/owl-1.3 refs/tags/owl-1.4 refs/tags/ten85-first refs/tags/ten85-1.0 refs/tags/ten85-1.1-early refs/tags/ten85-1.1 refs/tags/exe-1.0 refs/tags/exe-1.1 refs/tags/exe-1.4 refs/tags/archive/windows-app refs/tags/archive/ten85-1-1
git ls-remote --tags origin
```
