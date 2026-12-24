# OQ 85 Platform Contract v2 (OWL 85 1.4, system ROM 0.9, 2026-12-17)

What a program for the OQ 85 can count on, and what it must do in return. **It is written from the code at OWL 85
1.4 with system ROM 0.9** (decision 84). Where this page and the code differ, the code is right and this page is the
bug; the files named in each section are where to check. Decision numbers are `docs/DECISIONS.md`.

**Contract versions.** v0 was the first draft (a Claude project doc, 2026-12-06, decisions D1-D3). v1 (2026-12-11)
was written from the code at OWL 85 1.0 (system ROM 0.5), and grew in place through system ROM 0.8. **v2 is the
first version a program can ask for and the system checks:** system ROM 0.9 says it keeps contract 2 (boot info
`$020D`), and `sys_launch` refuses a program whose header asks for a newer contract, a bigger screen or chip
features this machine lacks (section 7, "Does it fit?").

**New since v1:** the contract version and the launch checks (sections 5, 6, 7); game saves, bank calls and the
interrupt hook (system ROM 0.6-0.7, decisions 57 and 62); the card layout for saves and the power-fail write guard
(decisions 57 and 75); both machines with two slots (decisions 64 and 67); USB keyboard registers and text mode
(decision 67); the USB mouse at `$FFEE`/`$FFEF`, the clipboard (kit entries 81-83) and link-cable file send
(decision 82); programs reading the clock chip (decision 74); the OWL button leaves the game, so games save often
(decision 69); OQ-GPU 85 shelved (section 13, decision 83).

The chip (REV3) is frozen (decision 39). The board (mapper, cards, clock chip), the system ROM and this contract are
not: they grow by **adding**, never by moving or changing what has shipped.

## 1. The two machines
| | Station 85 | Pocket 85 |
|---|---|---|
| Side slot | a game or a drive (memory card), at most 512 KB; your profile is on the drive here | the same, a mini card slot (decision 67) |
| Top slot | the main cart slot: a game or a drive, at most 1 MB (decision 64) | the same (decision 67: "then they both match technically") |
| Board ROM | 256 KB, OWL 85 | the same |
| Device RAM | 32 KB, battery backed | the same |
| Clock chip | MC146818 style, battery RAM holds the device settings | the same |
| Link port | host (master) | device (slave), e.g. a Pocket used as a controller |
| Controllers | two OQ 85 controller ports; on board Rev A also two USB ports (a USB keyboard, a USB mouse, USB gamepads; section 8) | the built-in pad |

The test boards that every tool uses are `tools/oq85_boards.py` (`station`, `pocket`).

## 2. The CPU's address map
| Range | What | Who owns it |
|---|---|---|
| `$0000-$002F` | page 0, OS part (`$0C-$2F`: the system ROM's OWSC variables during a kit call) | the system ROM |
| `$0030-$00EF` | page 0, the program's | the program (cleared at launch) |
| `$00C0-$00EF` | inside the program's part: **the system ROM's parameter slots during a kit call** | a program that calls entries 12 and up keeps nothing here across the call |
| `$00F0-$00FF` | the kit's argument block (`$F0` convention, section 5) | written by the caller just before a kit call |
| `$0100-$01FF` | the stack | shared; reset at launch |
| `$0200-$0DFF` | OS RAM: boot info `$0200-$025F`, card context `$0260`, CardReq `$0270`, the kit's mouse state `$02A0` and clipboard header `$02B0`, OWL's state `$0300`, music state `$03F0`, OWL's saved zero page `$0C80` | the system ROM and OWL |
| `$0E00-$7FFF` | program RAM | the program (cleared at launch) |
| `$8000-$80FF` | the chip's registers (`asm/oq85_mmio.inc`, generated from `spec/oq85_spec.json`) | |
| `$8100-$9FFF` | **slot A**: bytes `$0100-$1FFF` of its 8 KB page (SHADOW shows the page's tag `$0000-$00FF` at `$8100-$81FF`) | the mapper |
| `$A000-$BFFF` | **slot B**: the whole 8 KB page | the mapper |
| `$C000-$FFDF` | the system ROM (16 KB less the mapper's registers) | |
| `$FFE0-$FFEF` | the mapper's registers, in place of the system ROM | the board |
| `$FFF0-$FFFF` | system ROM: its checksum at `$FFF0`, then the vectors | |

Inside OWL (not a rule for games): the core runs in slot A from board ROM; its pages are mapped into slot B; a page
keeps `$3A00-$3FFF` free for the song that plays behind it (decision 54).

## 3. System ROM and board ROM: the split
- **System ROM** (`owl/sysrom/`, 16 KB at `$C000`): the part that must work when everything else is broken. Reset,
  RAM test, self-test, the error screens (E1-E4, E9), the card and program checks, `sys_launch`, `sys_exit`, the card
  routines (place, diary, card I/O), and the OWL kit that OWL and programs share (entries 12-80). It knows nothing
  about OWL's apps. **Version 0.9** (contract v2); **1,421 bytes are free**: 16 in the hand-written part
  (`$C000-$CFFF`, now full) and 1,405 in the OWSC part (`python3 tools/build_sysrom.py` prints the budget and stops
  the build if a part outgrows its room). New hand-written code has to go in the OWSC part from now on.
- **Board ROM** (`build/owl/board_rom.bin`, 256 KB, 16 banks): OWL 85 itself, an `.owp` of type 2. Banks 0-12 are OWL
  and its apps (the core, page 1 its art, and pages 2-17 sharing 8 KB ROM pages two at a time, decision 50); banks
  13-15 are kept for PopPol's Quick brain and base fact file (decision 51). **No games in board ROM** (decision 48):
  games are carts or are installed on the memory card.
- The boot flow, the error codes and their beeps, and the boot info block are in `owl/BOOT.md`.

## 4. The board mapper (`$FFE0-$FFEF`)
| Reg | Name | What |
|---|---|---|
| `$FFE0` | SRC_A | slot A's source: 0 board ROM, 1 side card, 2 top slot, 3 device RAM |
| `$FFE1` | BASE_A | slot A's base bank (16 KB units) |
| `$FFE2` | PAGE_A | slot A's page (8 KB units, from the base) |
| `$FFE3-5` | SRC_B, BASE_B, PAGE_B | the same for slot B. A game may write PAGE_B directly (D3) |
| `$FFE6` | CTRL | [0] write enable slot A, [1] write enable slot B, [2] SHADOW |
| `$FFE7` | UNLOCK | write `$5A` just before a CTRL write that sets a write-enable bit; reads `$5A` while armed |
| `$FFE8` | STATUS | [0] side present [1] side write-protect [2] top present [3] top write-protect [4] side changed [5] top changed (write 1 to clear) [6] device RAM battery low |
| `$FFE9` | MAP_ID | `$01` |
| `$FFEA` | KEY_STATUS | [0] a typed key is waiting [1] a keyboard is plugged in [2] Shift held [3] Ctrl held [4] **text mode** (read/write: while set, the keyboard's character keys only type and stop acting as pad buttons; arrows, Enter and Esc still do). A write sets bit 4 from the value, and 1 in bit 0 takes the waiting key so the next one shows (decision 67; board Rev A rev 16) |
| `$FFEB` | KEY_DATA | the waiting key, 0 when none: ASCII `$20-$7E`, `$08` backspace, `$09` tab, `$0D` enter, `$1B` escape, `$7F` delete, `$11-$14` up, down, left, right. The board queues up to 16 keys; more are dropped. Reset clears the queue and text mode |
| `$FFEC/D` | RTC_ADDR, RTC_DATA | the clock chip (section 9) |
| `$FFEE` | MOUSE | read: [0] left [1] right [2] middle button held [3] `MOUSE_DATA` shows dy (else dx) [4] motion waiting [7] a mouse is plugged in; 0 with no mouse. Write 1: latch the motion counted since the last latch (dx and dy, each clamped to -127..127) and show dx; write 2: show dy (decision 82; board Rev A rev 17) |
| `$FFEF` | MOUSE_DATA | the latched dx or dy, signed (right and down are positive) |

Address on a source = (BASE x 16 KB + PAGE x 8 KB + offset) mod 4 MB. A missing card, an empty slot
and any address past a source's end read `$FF` and take no writes. A write reaches a source only with the slot's
write-enable bit set, a source that is not board ROM, the card present with its write-protect slider off, and a RAM
byte. Reset: both slots board ROM, base 0, PAGE_A 0, PAGE_B 1, CTRL 0. A PAGE_A write takes effect for the very next
instruction (the code under you changes). The details picked when the contract was first built are decision 36.
Files: `emu/oq85_board.py`, `rtl/board/oq_mapper.sv`, `tests/test_board.py`.

## 5. System calls: the jump table
Entry *n* is at **`$C008 + 8n`**, 128 entries (`$C008-$C407`). Call it with the usual `call` through a pointer
register. **A shipped entry never moves, goes or changes**: `owl/sysrom/kit_abi.txt` is the list, and
`tools/build_sysrom.py` stops if one differs; new entries are added at the end with `--abi`.

- **0-11, hand-written** (registers in, registers out; table in `owl/BOOT.md`): 0 sys_info, 1 fletcher16, 2 puts,
  3 font_load, 4 sys_error, 5 card_check, 6 sys_launch, 7 save_place, 8 load_place, 9 diary_log, 10 card_io,
  11 sys_exit.
- **12-83, the OWL kit** (OWSC in the system ROM, `owl/kit/kit.owsc`): arguments go in the **block at `$F0-$FF`**,
  written by the caller in the order `kit_abi.txt` gives; a result comes back in r4 (r4:r5 for a u16), as for any OWSC function. OWSC programs declare them
  as `extern fn name(a: u8 at $F0, ...)`; `owl/gen/kit.owsc` (made by the build) declares them all. A kit call uses
  `$0C-$2F` and `$C0-$EF` as its own working space (section 2).
- **24 entries are retired** (decision 55): 27-29, 31, 33, 40-42, 44, 45, 50, 52, 53, 56-66 moved into OWL
  (`owl/lib/local.owsc`). Their numbers stay reserved and **go to error E9** ("missing system routine"), as do 84-127
  until something is added there.
- **What a program may call:** **11 `sys_exit`**, **37 `card_xfer`** (to copy from its own banks: source `SRC_A`,
  bank `BASE_A` + page / 2), **76 `score_submit`** (score in `$F0-$F1`), **77 `call_bank`**, **78 `game_save`** and
  **79 `game_load`** (system ROM 0.6 on, decision 57), **80 `irq_set`** (0.7 on, decision 62), **81 `clip_put`**, **82 `clip_get`** and **83 `clip_len`** (0.8 on, decision 82: the
  clipboard); check the version at `$C006` first. The rest of the kit is
  OWL's and may change shape inside OWL; a program that uses more is on its own.

**Versions: which system ROM has what.** A program that needs an entry checks the system ROM version at `$C006`
(major, minor; also in the boot info at `$020B`) before calling it, or asks for contract 2 in its header and lets
`sys_launch` check (section 7). An entry missing from an older ROM goes to E9.

| System ROM | Contract | Adds |
|---|---|---|
| 0.2 | v0 | `sys_launch` (entry 6) |
| 0.3 | v0 | `save_place`, `load_place`, `diary_log`, `card_io` (7-10) |
| 0.4 | v0 | `sys_exit` (11) |
| 0.5 | v1 | the OWL kit (12-76); OWL 85 1.0 |
| 0.6 | v1 | `call_bank`, `game_save`, `game_load` (77-79) |
| 0.7 | v1 | `irq_set` (80) |
| 0.8 | v1 | `clip_put`, `clip_get`, `clip_len` (81-83); OWL 85 1.4 |
| 0.9 | **v2** | the contract version in the boot info (`$020D` = 2) and the launch checks; no new entries |

A system ROM before 0.9 leaves `$020D` at 0 and does not look at the header's contract, screen or SYS_CAPS fields.

## 6. Cards and program files
All multi-byte fields are little-endian. Checksums are Fletcher-16 = (sum2 << 8) | sum1, both mod 255, from 0.
Layouts and the tool: `tools/owp.py`.

**Card header** (bytes `$00-$3F`, page 0's tag): `$00` "OWCD", `$04` version 0, `$05` kind (1 ROM program,
2 battery-RAM memory card, 3 ROM + save RAM), `$06` target chip `$85`, `$07` lowest contract version, `$08` size in
16 KB banks (2), `$0A` save RAM banks, `$0B` flags ([0] box table [1] formatted by OWL), `$0C` serial (4), `$10` name
(16), `$3E` checksum over `$00-$3D`. A kind 3 card's save RAM banks follow its ROM banks.

**Box table** (memory cards, `$40-$BF`): 8 entries of 16 bytes: start bank (2), length in banks (2), name (8), owner
ID (2), flags ([0] write-protect [1] in use), type (1 profile box, 2 program box, 3 Files box).

**Program header** (`$80-$FF` of a game cart or `.owp`): `$80` "OWP" + format 0, `$84` type (1 game, 2 OWL app),
`$85` chip `$85`, **`$86` lowest contract version** (checked, section 7), **`$87` lowest screen** (1 = 400 x 200, the
OQ 85's only screen; 0 is read as 1; checked), `$88` size in banks (2), `$8A` save blocks, `$8B` flags (bit 7 reserved,
write 0; section 13), **`$8C` the SYS_CAPS bits it needs, then the SYS_CAPS2 bits** (checked), `$8E` entry address (2),
`$90` author ID (2), `$92` program number (2), `$94` version (3), `$97` slot B page at start, `$98` name (16), `$A8` author name (16), `$B8` icon (page,
offset), `$F8` bank checksum table (page, offset), `$FC` body checksum (from `$0100` to the end), `$FE` header
checksum over `$80-$FD`. **A program's key** is its author ID and program number (4 bytes); places and scores are
filed under it. The card header's `$07` (lowest contract version) is for tools; nothing checks it yet. The system ROM
checks the program header's `$86`. `tools/owp.py` has `CONTRACT_VERSION = 2`; its builders leave both at 0 unless told
(`contract=2`), so carts built before v2 stay byte for byte the same.

**The memory card is 128 KB** (8 banks) since OWL 85 1.0: OQ85.exe makes new cards that size and grows an older 64 KB card to
128 KB without losing anything on it. OWL formats it with a profile box and a Files box in the free banks; Arcade
installs a game as a program box whose banks come from the end of the Files box when no file uses them.
Either slot takes a game or a drive (decision 64): OWL's Drives shows each slot by what is in it (a drive's Files box,
or a game), Cart and Arcade play a game from either slot (Cart and Start take the top slot's when both hold one), and
Arcade installs either slot's game on your card. The profile stays on the drive in the side slot; a drive in the top
slot is files only (OWL makes no box there: a card is set up in the side slot).

**The profile box** (box type 1, first bank; `owl/abi/card.owsc`): `$0000` profile header, `$0100` the Tray
(16 x 4), `$0140` place keys (16 x 4), `$0180` place ages, `$0200` places (16 x 32), `$0400` saved bundles (8 x 80,
no longer used by OWL), `$0800` the diary (256 x 8), `$1200` scores (32 records of 16: key, best six u16).
`$1400` game save directory (16 records of 8: the program's key, the slot + 1, 3 spare; 0 = free) and `$1600-$35FF`
the saves (16 x 512), system ROM 0.6 on (decision 57). `$3600-$3FFF` is not used.

**The Files box** (box type 3, `owl/lib/files.owsc`): `$0000` directory (64 entries of 32 bytes: name 16, type,
flags, size, first block, when, owner key), `$0800` block table (one byte per 512-byte block), blocks from `$0A00`.
File types: 1 note, 2 song (`.owa`), 3 save (reserved, not used yet). A write puts the data first and the
directory last, so a power cut leaves the old file or the new one.

**When power fails (decision 75):** the board refuses a save write while the supply is failing (a write guard below
about 4.5 V); the old save stays whole, so a program must not take a refused write as done (OWL's write-then-switch
order already keeps the old copy).

## 7. Starting and leaving a program (the app lifecycle)
**Starting** is `sys_launch` (entry 6) with r4 = the source (0 board ROM, 1 side, 2 top, 3 device RAM) and r5 = the
program's first bank there. It checks the card and program headers and whether the program fits this machine (below),
then: the display, the attribute map and the music off; program RAM (`$0030-$00EF`, `$0E00-$7FFF`) cleared; both slots on the source at that base, slot A page 0,
slot B the header's page; a fresh stack; a call to the entry address. Refused, it returns the check's result bits
(also in the boot info's last record, `$0258`).

**Does it fit? (contract v2, system ROM 0.9 on, decision 84).** `card_check` (entry 5) and `sys_launch` add three
bits to the result: **[4]** the program header's `$86` asks for a newer contract than the ROM keeps (2); **[5]** its
`$87` asks for a bigger screen than 400 x 200 (any code above 1); **[6]** its `$8C`/`$8D` name a SYS_CAPS or
SYS_CAPS2 bit the chip does not have (the chip's `SYS_CAPS` reads `$2F`: [0] attribute map [1] sprite palettes
[2] timer [3] multiplier [5] multiply-accumulate; bit 4 and SYS_CAPS2 are reserved and read 0). `sys_launch` starts
a program only with both headers good and none of the three set. OWL's launcher then says **"That game needs a newer
OQ 85."**, and the boot's E4 screen offers only a cart that fits. **Write the lowest values that are true:** a game
that needs nothing past v1 keeps `$86` at 0 or 1 and runs on every system ROM; a game that calls the clipboard
asks for 2 (or checks `$C006` for 0.8 itself); `$8C` lists only the blocks the game cannot run without.

**A program starts with:** its own image in both slots, cleared RAM, the chip's plain screen (no attribute map) with the display off, and no
music. Interrupts are off (system ROM 0.7 on) and no handler is set. Everything else (enabling interrupts, tiles, palettes,
the screen) is the program's to set; it should not assume
anything else OWL left behind.

**Interrupts (system ROM 0.7 on, decision 62):** the interrupt vector at `$FFFE` is in the system ROM, so a program
sets its handler with **kit entry 80 `irq_set(address)`** and turns interrupts on itself (`sei`, and the block's own
enable bit, for example `PPU_CTRL` bit 6 for VBlank). The ROM's stub saves every register, calls the handler with
r4 = `SYS_IRQ_CAUSE` as read, clears exactly those cause bits and returns with `reti`. The handler ends with `ret`,
clears its own block's flags (`PPU_STAT` and the like; the stub clears only the cause latch), sits where it can be reached whatever slot B shows (slot A or RAM), and uses neither the kit nor zero
page or OWSC functions the interrupted code uses. The stub adds about 115 cycles to the chip's 6 for the entry.
`irq_set(0)` removes it; `sys_launch`, `sys_exit` and a program's return remove it and turn interrupts off.

**Leaving:**
- **The OWL button rule (decision 49):** every program watches the OWL button (PAD_STATE2 bit 0) and calls
  **`sys_exit` (entry 11)** once it has been held **20 frames**. `sys_exit` turns the sound off and goes back to OWL
  from anywhere, as if the entry had returned; OWL opens the launcher where it was, no logo. The frozen chip cannot
  stop a program from outside, so this is the program's job; the reset switch is the fallback.
- **No suspend, so save often (decision 69):** the OWL button leaves the game; it does not pause it, and nothing keeps
  the game's RAM. Every game saves or checkpoints often enough that leaving loses little: at each natural break (a
  round, a level, a checkpoint, a menu) and whenever something worth keeping happens, with `game_save` (entry 78) or
  the cart's own save memory, and offers to carry on from that save next time.
- Returning from the entry does the same.

**Keeping your place:** `save_place` / `load_place` (entries 7, 8) keep one 32-byte record per program key in the
owner's profile box (16 records; the oldest is reused). OWL uses them for its own apps; a program started by OWL is
filed under its key.

**Scores:** `score_submit` (entry 76) keeps the program's best six in the profile box and writes a diary line;
returns its place (1-6) or 0. Ten 85 reports 21 for a win in three rounds, one less for each round more.

**Saves:** a kind 3 cart keeps its saves in its own save RAM (map it into slot B with the write-enable unlock).
Any program can save with **`game_save(slot, ram, len)`** and load with **`game_load(slot, ram, len)`** (entries
78, 79; system ROM 0.6 on), up to 512 bytes a save, from whichever slot it runs (call them from slot A: they move
slot B and put it back):
- **A kind 3 cart with save memory:** save *n* is at *n* x 512 in it (the first save bank, then on), so a cart with
  one bank has saves 0-31. `game_load` always copies it back (a new chip reads as it came), so the game checks its own
  data. No profile is needed.
- **Any other program** (a cart without save memory, a game installed on a memory card): the owner's profile box, filed
  under the program's key and the slot (0-254), so a game never sees another game's saves. 16 saves on the card,
  shared by every game. The data is written before the directory record, so a power cut leaves the old save or the
  new one. With no profile mounted (a cart started with A held) both return 0; the game goes on without saving.

`game_save` returns 1 saved, 0 no profile mounted, 2 no room (past the cart's save memory, or the card's 16 records
taken), 3 longer than 512; `game_load` returns 1, 0 none (RAM untouched), 2 or 3.

**Bank calls:** `call_bank(page, address)` (entry 77) puts slot A on that page of the running program (pages counted
from its base, 8 KB each), calls the address, and puts slot A back. It runs from the system ROM, so the caller may
itself sit in slot A. The routine called gets nothing in registers and should keep r6 and r7.

## 8. Controls
`PAD_STATE` (`$8040`), pad 1: 7 Start, 6 Select, 5 B, 4 A, 3 R(ight), 2 L(eft), 1 D(own), 0 U(p).
`PAD_STATE2` (`$8041`): 0 **OWL**, 1 L shoulder, 2 R shoulder, 3 X, 4 Y. Pad 2 is `PAD_STATE3`/`PAD_STATE4`, the same
layout (decision 35). A bit is 1 while held.

**Buttons held at power-on** (boot option, `$0204`): Start + Select the System screen, B skip reopening the last
place, A start the cart, OWL safe start (the card is left alone).

**One meaning per button in OWL** (decision 52; a good habit for programs, not a rule): A opens or does, B goes back,
Start the screen's menu, Select the help line (again: ask PopPol), L/R switch tabs, Y puts the thing under the cursor
in the Tray, X removes (asking first), OWL held opens the Tray (in OWL) or leaves the program (anywhere else).

**OQ85.exe's keys** (`app/README.md`): arrows or WASD, A/B = Z/X (J/K), Start/Select = Enter (Space)/Shift, L/R =
Q/E (L/R), X/Y = C/V, OWL = O, Tab fast forward, M sound, **F5 the reset switch**, **F9 "where is it?"** (names the
OWL function the chip is in and writes `debug.txt`), **F11 or Alt+Enter full screen**, F12 a picture, Esc stop. The PC's mouse is a Station's USB mouse (`$FFEE`), the Edit menu bridges the clipboard with Windows, and Devices joins a second machine by a link cable (decision 82).

**Keyboards and gamepads (decision 67).** A keyboard does two things at once, on OQ85.exe and on board Rev A (its two
USB ports, read by a small USB host chip through the FPGA) alike: each key works as its pad button (the key map
above; F5 is the reset switch), and the key's character goes into the board's queue (`KEY_STATUS`/`KEY_DATA`,
section 4), so text can be typed straight into a program. A program with a text field open sets **text mode**
(`KEY_STATUS` bit 4) so letters only type, clears it when the field closes, and, when a key came through `KEY_DATA`
in a frame, ignores that frame's new pad presses (Enter is also Start). OWL does all three in Notebook, names and
the on-screen keyboard, and clears text mode at every start. Gamepads: on Rev A the first USB gamepad is player 1
and the second player 2 (`PAD_STATE`/`PAD_STATE2`, `PAD_STATE3`/`PAD_STATE4`), beside the two OQ 85 controller
ports; OQ85.exe does the same with XInput pads, player 1 beside the keyboard (D-pad or left stick, A B X Y, Start, Back = Select, LB/RB = L/R, a
trigger or the right stick's click = OWL).

**The mouse (decision 82).** On board Rev A a USB mouse reads through the mapper (section 4): `$FFEE` bit 7 says one
is plugged in, bits 0-2 are the buttons held. Once a frame, write 1 to `$FFEE` (the motion since the last latch is
taken, each axis clamped to -127..127, and `$FFEF` shows dx), read `$FFEF`, write 2, read `$FFEF` again for dy
(right and down are positive). In OWL the kit does this in its frame wait and draws the pointer as sprite 0: left
click is A, right B, middle Start. **A game reads the registers itself**: the kit's pointer is OWL's (sprite 0 is the
game's). OQ85.exe's mouse is a Station's USB mouse (Devices menu).

**The clipboard (decision 82, system ROM 0.8 on).** One clipboard for every app and game, at most **8,000 bytes** of
text (line ends `$0A`), kept in device RAM bank 0 so it outlives a game and a power-off. **`clip_put(ram, len)`**
(entry 81) makes `len` bytes the clipboard (0 empties it; returns 1, or 0 when longer than 8,000),
**`clip_get(ram, max)`** (82) copies up to `max` bytes and returns how many, **`clip_len()`** (83) returns the length
(0 when empty). The header is written last, so a power cut leaves the old text or the new. OQ85.exe's Edit menu
bridges it with Windows.

**The system volume (decision 67):** the device setting at clock chip `$11` (0 silent to 7; boot info `$0213`,
`BI_SET + 3`, kept current by OWL). OWL's sounds and its music use it as `PSG_MASTER` bits 6-4. A program that
wants to follow it writes `PSG_MASTER = $80 | (volume << 4) | channels`; the error beeps of the system ROM stay
loud on purpose.

## 9. The clock chip
MC146818 style, behind the mapper (`$FFEC` register select, `$FFED` data): 0 seconds, 2 minutes, 4 hours (24 h,
binary), 6 day of week (1-7), 7 date, 8 month, 9 year (0-99); the alarm bytes are stored only (no interrupt pin);
B bit 7 stops it. Battery RAM `$0E-$2D` holds the device settings (layout in `owl/sysrom/sysram.inc`: setup done,
logo and chime off, 12-hour clock, volume, brightness, accent colour, TV scale, overscan, date format, Fletcher-16).
`$2E-$30` hold the Time app's alarm. Read and write through kit entries 34 `rtc` and 35 `rtc_set`.
**Programs (decision 74):** a program may write `RTC_ADDR` (`$FFEC`) and read `RTC_DATA` (`$FFED`) for the clock
registers 0-9, battery RAM `$10` (the volume) and `$2E-$30` (the alarm); it never writes `RTC_DATA` (setting the
clock and the settings is OWL's). The year register's 85-99 are 1985-1999 and 0-84 are 2000-2084 (decision 71).

## 10. The link port
Station is the host (master), devices are slaves; the chip's link block in slave mode, a byte in each interrupt.
**Frame:** `$A5`, to, from, type, length (0-32), payload, check (8-bit sum of to .. the last payload byte). Filler
bytes are `$FF`. Address 0 is the host, `$0F` everyone. **Types:** `$00` poll (answered by `$04` report: PAD_STATE,
PAD_STATE2), `$01` identify (answered by `$02` descriptor, 22 bytes: class, maker, model, protocol version, report
length, flags, parts, name 12), `$03` assign (payload: the new address; taken by a device without one, answered by
`$07` ack), `$08` reset (forget the address). Frames to another address are ignored; a bad check byte is ignored.
Files: `asm/link/l2_proto_*.owfc`, `tests/test_link.py` (a parser written from these rules checks every frame).

**File send (decision 82, OWL 85 1.4).** Two machines joined by a cable, no host: the sender is master, the
receiver arms its link block as a slave (Drives, Start, Link cable...). Both use address 0. Types: `$10` offer
(payload: name 16, type 1, key 2, size 2; at most 8 KB), `$11` data (sequence number, then up to 31 bytes), `$12`
end (two running sums of the data mod 256), `$13` stop. The receiver answers each frame in the next exchange with
one byte: `$06` ACK, `$15` NAK (bad check or sequence: send again), `$18` NO (no room, or cancelled). The sender
tries a frame 8 times before giving up. The receiver keeps the file in its Files box only after the end frame's
sums match. OQ85.exe joins two windows with a cable (Devices menu) and steps both machines in lockstep. File send is
OWL's (Drives); a program uses the link block itself, and **link play between two games is not in the contract yet**
(it comes with Royale 85 1.1, section 12).

## 11. Measured numbers (decision 36)
- A bank call round trip (save PAGE_A, map, call, restore, return): **47 cycles** (5.9 µs).
- Link with an interrupt-driven device: a byte every **230 cycles** at best, the host pausing about 72 cycles after a
  byte and 1,500 after a frame: **about 35 KB/s, 580 bytes a video frame** (not the raw 62.5 KB/s); a 64 KB install
  about 2.2 s. Polling a controller costs under 2% of the link per frame.
- Boot to OWL: 201 ms cold, 99 ms warm.
- Link file send (decision 82): a 2 KB note in 48 video frames (0.8 s), about 2.6 KB/s with every frame answered.

## 12. Not in the contract yet (the gaps at v2)
Each needs code first; this page follows the code.
1. **Link play** between two machines (a Station and a Pocket each running the game from its own cart): planned with
   Royale 85 1.1, with OWL's link options in Settings (decision 75 (5c)). File send is built (section 10).
2. **The board FPGA's registers:** the keyboard (`$FFEA`/`$FFEB`) and mouse (`$FFEE`/`$FFEF`) registers are in the
   emulator, the C core and OQ85.exe, not yet in `rtl/board/oq_mapper.sv` (finish plan step 6).
3. **Files type 3 (save)** in the Files box stays reserved (Drives copying a cart's save to a file is on OWL's backlog,
   decision 74).
4. **New system ROM code** has 16 bytes left in the hand-written part; whatever comes next goes in the OWSC part
   (1,405 bytes free) or replaces a retired entry's room.

Closed since v1: game saves (decision 57), songs onto the card (58), quick actions (65), the clipboard (82), the
contract version and the resolution and SYS_CAPS checks at launch (84).

## 13. Shelved: OQ-GPU 85 (decision 73, dropped by decision 83; nothing was built)
**Dropped on 2026-12-16 (decision 83):** the GPU line starts at OQ-GPU 90 (M.2 on Station 90 only). Nothing below is
part of the contract. What it had claimed is free again: `$FFEE` is now the mouse (section 4); mapper STATUS bit 7,
program header `$8B` bit 7 and boot info bytes `$0234-$0237` are reserved (read 0, write 0), and slot sources stay
2-bit (0-3). `tools/owp.py` no longer has a `gpu85` option. The picks are kept below as history only.

The graphics card on Station 85's M.2 slot (a 2242 card, an ECP5 LFE5U-12F, 512 KB of 10 ns SRAM; 64 sprites on top of
the chip's 32, a tile/rotate layer with a line table, a 256-colour palette, shadow sprites, FADE, mixed with the chip's
picture by key colour; Pocket 85 has no slot). Every game must run without it.
- **Mapping:** `SRC_B = 4` shows the card in slot B: its VRAM `$000000-$07FFFF` (write-only) through BASE_B and PAGE_B,
  and its registers at BASE_B `$FF`, PAGE_B 1. SRC_A and SRC_B become 3-bit fields. MAP_ID stays `$01`.
- **STATUS** bit 7: the card is in and ready.
- **`$FFEE` CARD_CTRL:** write bit 0 to reset the card; reads say whether the card's ID matched and whether it is ready.
- **Program header** `$8B` bit 7: the game is better with OQ-GPU 85 (`tools/owp.py`: `gpu85=True`).
- A program whose own tiles live in slot B maps the card there only during VBlank.
- **Boot:** the card's ID bytes at `$0234-$0237` in the boot info block (boot info version 1); the boot waits up to about
  250 ms for the card; `sys_launch` and `sl_back` each write `$FFEE` once.
