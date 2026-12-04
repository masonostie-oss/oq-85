# Decisions and open items (2026-12-04)

Where this disagrees with an older doc, this file wins. Status words: **LOCKED** (decided), **PAPER-OK** (checked on paper and against the RTL), **MEASURED** (ran in RTL or emulator), **VERIFIED** (FPGA or silicon).

## 1. LOCKED
1. **SPI port dropped** (R3-4 cancelled). The real-time clock becomes a bus-attached chip behind the board mapper. `SYS_CAPS` bit 4 and `SYS_IRQ_CAUSE` bit 5 become reserved. Keyboards and mice use the link port.
2. **Packaging:** chip-on-board with wafer.space's default 56-pin ring.
3. **Sprite palettes stay shared** (4 banks of 16).
4. **PopPol's base fact file lives in board ROM**; the card holds additions.
5. **Second controller:** `PAD_STATE3`, read in the same scan as `PAD_STATE2`, on one freed pin. Pins after REV3: 52 + 1 = 53 of 56.
6. **Paper pause:** no new product, app or game docs until a real program has run; ideas go on a parking list.
7. **Multiplier block with writable accumulator** (section 2).
8. **Ten 85 is built from scratch**, not ported from Ten:One. Version 0 is single bank, solo against bots, no card.
9. **No second tile layer in REV3.** Sprite priority and per-tile priority give the NES-style layering; the fetch budget is 5 of 8 slots now, 6 with the attribute map, 8 with an overlay (no slack). Revisit at OQ 90.
10. **Sprites:** keep 32 total, 8 per scanline; decide at the freeze with data.
11. **Tile fetch from the cartridge window or system ROM is a supported feature** (section 3).
12. **Ten 85 rules v1 frozen** (`games/ten85/TEN85_RULES.md`): equal turns with every finisher scoring 1; both pile tops face up; a card still in hand at the end of a round goes to the discard; first to 3 points with a single leader wins; three seeded bot levels.
13. **OWSC changes made for Ten 85 (A1):** unconditional jumps are `jra` (short or long); expression temporaries and call arguments live on the stack; `a - b - c` is now left to right (it was right to left); arrays are RAM-only with 8-bit index, `data` tables are ROM-only. See `docs/OWSC_REFERENCE.md`.
14. **Ten 85 randomness:** 32-bit Galois LFSR (polynomial `$80200003`) with a 16-byte warm-up after seeding. Seeds must come from timing.
15. **File types:** `.owfc` (assembly), `.owsc` (compiler source), `.inc`, `.bin` (raw development image) and **`.owp` = Ostie Works Program** (games, apps and tools: one extension, the header says which). The `.owp` header layout is written in the Platform Contract (B1); until then programs run as raw images. See `docs/FILES_AND_LANGUAGE_PLAN.md`.
16. **OWSC is to become a proper, teachable language:** the 1.0 pass (after Ten 85 v0 shows what hurts, before the freeze at A9) is normal operator precedence, a zero-page locals overlay, 16-bit arithmetic, multiply/divide/modulo helpers, `for` loops, forward calls. Then the guidebook(s), including a beginner book.
17. **Ten 85 screen layout (first picture, 2026-12-04):** cards are tiles; the tile table is in the cart window at `$A000`; the map is at `$7000` (64 columns, so `row*64+col`), OAM at `$7800`; the font is ASCII-ordered from the space (tile id = char - 32) so tile 0 is the blank felt; 213 of 256 tiles used. Details: `games/ten85/SCREEN.md`.
18. **OWSC `include`** is textual, once-only, relative to the including file; the compiler can write a symbol map (`--map`) for harnesses.
19. **OWSC zero-page locals overlay (2026-12-04):** the compiler compiles twice (first pass measures each function's locals and who it calls). Globals keep their declaration-order bytes; locals of all functions share one area after them, each function above all its callers, siblings sharing. Locals no longer keep their value between calls. `@name` of a function inside `asm` counts as a call; a loop of calls is an error. Engine 67 -> 50 bytes.
20. **Watch mode and the screen library (2026-12-04):** the drawing code lives in `ui/table_lib.owsc` (it needs `fs`, `cs`, `scores` declared by the includer: the engine declares them, the static picture declares its own); `ui/watch.owsc` plays four bots live on the engine. Settings go in a generated `ui/_watch_cfg.owsc`. The screen is tested against an independent Python model (`tools/ten85_screen_model.py`), not against itself. Watch mode shows the draw pile as a card back (`draw_up = 0`); the static snapshot and play mode show its top card, which is what rules v1 say. The engine records the card a turn started with (`t_first`) for the screen.
21. **Ten 85 play mode (2026-12-04):** `ui/play.owsc`, you on seat 0 against three bots, played with the pad: a gold ring (tiles) on the draw pile, the discard pile and your hidden slots; A takes the card under the ring, **and a flip lets you choose which hidden slot** (the bots still take the lowest; the host engine got an optional `flip` so the test can replay it); a Queen or King asks where it goes (no question when there is one choice); the card in hand and each placement are shown one at a time; the draw pile's top is face up per rules v1; the seed is the time taken to press A on the title. The engine's `turn()` was split into `turn_prep` / `turn_begin` / `turn_step` (the 75 vectors are unchanged); the player's choices are the globals `flip_pick` and `pick_slot`. Tested by playing a whole match on the emulator against the host engine and the screen model (`tools/test_ten85_play.py`). **Found:** OWSC parameter slots are not shared (64 bytes for the whole program; play mode uses 63), worked round by passing state in globals; the real fix is a compiler change (`games/ten85/OWSC_NEEDS.md` item 11). `log_add(p)` and `rng_seed()` lost their arguments for the same reason.

## 2. Multiplier block (REV3), LOCKED
| Addr | Name | Access | Meaning |
|---|---|---|---|
| $80A0 | MUL_A | RW | operand A |
| $80A1 | MUL_B | RW | operand B; writing starts the product (and adds it to ACC if ACC_EN) |
| $80A2 | MUL_CTRL | RW | bit0 signed; bit1 ACC_EN; bit2 ACC_CLR (write 1 clears, reads 0); bits 7:3 reserved |
| $80A3/4 | MUL_RES_L/H | RO | last product |
| $80A5-7 | ACC_L/M/H | RW | 24-bit accumulator; reading gives the sum, writing loads it |
| $80A8-F | | | reserved, read 0 |

Signed products sign-extend to 24 bits; the accumulator wraps with no flag; the result is ready one system cycle after the write. `SYS_CAPS` bit 3 = multiplier, bit 5 = MAC accumulate. Cost about 24 flops plus a 24-bit adder, no pins. Planned tests: parity ROM `16_mul` (edge operands, a 128-term accumulate chain, clear/load/read-back) and new mutations.

## 3. Tile fetch from the window or system ROM (PAPER-OK)
The PPU builds a full 16-bit address for every fetch with no masking, so tiles, map and OAM may sit in RAM, the cartridge window or system ROM. Only the MMIO page `$80xx` reads 0 for the PPU.
- Bases are high bytes only (256-byte aligned). A table must not cross into `$8000-$80FF`.
- **Reset defaults are a trap:** tile `$60xx`, map `$70xx`, OAM `$78xx` overlap, so only tiles 0 to 127 fit in RAM by default. Boot code must set all three bases.
- The mapper must answer the PPU's reads like the CPU's, and the cart must meet 62.5 ns.
- The bank must not change while a frame is drawing (VBlank only), unless tiles stay in system ROM.
- Mixing ROM tiles and RAM tiles needs a second tile base register; decide at the freeze.

## 4. RTL audit (read 2026-12-04)
- **DMA copy is 1 byte per 2 cycles = 4 MB/s**; fill is 1 byte per cycle. Suspend of 32 KB = 8.2 ms, 64 KB install through RAM = 33 ms, 512 KB card copy = 262 ms, 4 KB copy = 1.0 ms. The file header comment "1 Byte/Cycle Block Copy" is misleading.
- **Memory budget:** every CPU, DMA or PPU access gets two sub-ticks = 62.5 ns.
- **DMA:** start is bit 7 of `DMA_CTRL` with length not 0; registers read back live; **bit 0 (`ctrl_en`) is stored but used by nothing**.
- **Sprites:** 8 per scanline is an area limit (about 43 flops per extra sprite), not a time limit.
- **Suspend read-back rules:** write PSG trigger bits (bit 7 of `$8021`, `$8025`, `$8029`, `$802D`) as 0 on restore; `LINK_CTRL` bit 7 is not stored; `SYS_IRQ_CAUSE` is write-1-to-clear and cannot be restored; `LINK_DATA` reads the receive register, so a pending transmit byte cannot be saved.
- **Pins:** `oq_top` has 52 today.
- **CPU timing:** most instructions 3 cycles; `LD`, `LDZ`, `LDI_P`, `POP`, `CALL` 4; `RET` 5; `RETI` 6; interrupt entry 6.

## 5. Ten 85 balance and randomness (host engine, 20,000 rounds)
1v1 starter win 50.4%; 4-player seats about 25% each; ties 10.3% (1v1) and 22.8% (4 players); Hard beats Easy in 60.4% of rounds and 65.9% of matches; about 4.6 turns per round. The OWSC version matches the frozen vectors and costs about 2,100 cycles per byte (4.2 ms to seed), so a 54-card shuffle is about one frame. A 16-bit LFSR gives only about 65,000 deals; a 32-bit one without warm-up gives near-identical shuffles for neighbouring seeds, hence the warm-up.

## 5b. Ten 85 engine in OWSC (2026-12-04)
`games/ten85/engine/rules.owsc` (deal, shuffle, turn, bot decision, round with equal turns, match) is bit-exact with `ten85_host.py`: every frozen vector (15 unit, 48 round, 4 match), 8 special cases (bot error byte at the threshold, a void first round), 300 fresh random rounds (11 of them void or stalled) and 15 fresh matches. 18 deliberate engine breakages are all caught (`tools/mutate_ten85.py`). Cost at 8 MHz: a turn about 5,800 cycles on average (0.7 ms), a deal with its shuffle about 157,000 (1.2 frames). RAM: about 0.7 KB of arrays. **Known limits:** the turn log keeps 255 entries (a stalled round hitting the 400-cycle limit plays on unlogged). Zero page was nearly full (67 of 80 bytes by the engine alone); the compiler's locals overlay (decision 19) brought it to 50.

## 6. Open items
**Next:** title, menu and setup (bot levels, number of players), end-of-match screen and rematch, then sound (needs the emulator audio hash), pacing and polish. Free parameter space first: share parameter slots in the OWSC compiler, or trim more.
**Before the freeze:** `DMA_CTRL` bit 0 (dead or a gate); sprite per-line decision with synthesis numbers; second tile base register; shared pad scan length; parity ROMs for REV3 packages 2 and 3 (do not exist yet).
**Housekeeping:** `oq_dma.sv` and `oq_core8.sv` headers say REV2; the spec JSON still lists `spi`; remove SPI mentions from older docs; the SoC map page still shows REV2.
**Tools:** mapper and card model in the emulator; link harness and slave-mode parity; emulator audio and an audio hash; frame PNG dump.
**Later:** real board (PCBWay); address-hold check and real synthesis and timing; OQ 90 pin plan.
