# REV3 pre-freeze hardware audit (2026-12-06)

**Verdict: two small chip fixes are left. With them, nothing else on the chip needs to change, and REV3 is ready to
freeze.** Both fixes are built and tested in a separate overlay (w6b, decisions 37 and 38), so they go in only with
Mason's yes. Everything else on the list below is either a "keep as is" for the freeze or paper and toolchain work.

How this was checked: every open item in `DECISIONS.md` (sections 3, 4 and 6), `ROADMAP.md` (known gaps),
`REV3_CHANGELIST.md`, `REV3_PACKAGE23_NOTES.md` and the hardware demo's findings, plus what the mapper, card and link
work (`docs/MAPPER_CARD_LINK.md`) needed from the chip. That work drove the chip from outside in new ways: a board
mapper on the memory bus answering the CPU, DMA and the picture chip; two chips on the link cable with slave mode
for the first time.

## A. Chip changes that need Mason's go (built in overlay w6b)
| # | What | Why | Cost | Recommendation |
|---|---|---|---|---|
| 1 | **Decision 37: a link interrupt can be dropped.** The CPU captures interrupt pulses on every clock, but the clear when it enters (or wakes for) an interrupt came after the capture in the code, so a pulse on that exact clock was lost. Only the link in slave mode can pulse there, because it follows the other machine's clock. | Found by the two-chip bench: with a timer interrupt running, the RTL dropped a link interrupt that the emulator kept (`asm/link/l3_race_dev.owfc` makes it happen). A handler that serves one cause per entry would leave a received byte waiting until some other interrupt came. | Two lines moved in `oq_core8.sv`; no gates. Every other source pulses away from that clock, so nothing else changes: 34 of 34 parity ROMs identical. | **Yes** |
| 2 | **Decision 38: an overflow on line 0 is never reported.** Line 0's sprites are evaluated in the blank of line 224, and the overflow flag and `PPU_OVF_LY` were reset at the end of line 224, after it. | Known since package 3. A program that rotates sprite order where `PPU_OVF_LY` says would miss line 0. | Moves the reset to the start of line 0's evaluation (h 400 of line 224); no gates. The flags stay readable through the whole VBlank as before, minus the last 176 cycles of line 224. | **Yes** |

## B. Freeze-time items where I recommend keeping the chip as it is
| # | Item | Recommendation and why |
|---|---|---|
| 3 | Sprites: 8 per line, 32 in all (decision 10, "decide at the freeze") | **Keep.** The demo measured 88 of the 176 blank cycles used; 8 is an area choice, and R3-8, palette banks and `PPU_OVF_LY` cover what the demo missed. |
| 4 | Second tile base register (`DECISIONS.md` section 3) | **Not needed.** With the attribute map's tile bit 8, tile base `$A000` gives tiles 0-255 in slot B (the cart's art) and 256-511 in system ROM (the font); a program's own tiles are copied to RAM. |
| 5 | An interrupt pin for card insert or remove and the clock chip's alarm | **Not needed.** The mapper's STATUS (present and changed bits) is polled in the system's VBlank work, about 10 cycles a frame (ROMs 23 and 24 do it). Pins stay 53 of 56. |
| 6 | Link speed | **Keep.** An interrupt-driven slave keeps up with a byte every 230 cycles: about 35 KB/s, so a 64 KB install takes about 2.2 s, not the contract's 1.0 to 1.3 s. A byte FIFO or link DMA would be new silicon for one second saved. Fix the contract's numbers instead. |
| 7 | Link hot-plug and two masters | **No chip change; two rules.** The slave has no abort, and one plugged in mid-byte stays out of step until it re-arms in a quiet moment: on a bad frame the device stops re-arming for 2 ms, and the host leaves quiet time every frame (a poll uses under 2% of it). Two machines both switched to master would drive `link_clk` against each other: the host is chosen in software before either switches, and the board puts a series resistor in `link_clk` at each port. |
| 8 | Pin plan (roadmap B3) | **Freeze at 53 of 56.** The mapper, the cards, the clock chip and the link needed no new pin. |
| 9 | Suspend read-back limits (`DECISIONS.md` section 4: `LINK_DATA` transmit byte, `SYS_IRQ_CAUSE`, `LINK_CTRL` bit 7) | **Keep.** The system suspends only where these do not matter (between link frames, after the dispatcher). |
| 10 | Mapper delay inside the 62.5 ns budget, address hold after the write strobe | **Board and Phase 5 work**, not the chip's RTL. |

## C. Not chip work
| # | Item | Where it goes |
|---|---|---|
| 11 | The SoC map page (`OQ 85 SoC Map.html`) still shows REV2 | Rewrite it once the freeze is decided (the REV3 freeze thread). |
| 12 | Demo finding 4: sprites shared the background palette | Answered by R3-5 (four palette banks, sprite bank select): nothing left. |
| 13 | Demo finding 5: name places in RAM for the map, OAM, a shadow OAM and a palette copy | Platform Contract v1 (paper). A suggestion that fits the kit: attribute map `$6800`, map `$7000`, OAM `$7800`, shadow OAM `$7880`, palette copy `$7900` (64 bytes), art in slot B. |
| 14 | Demo finding 6: 16-bit arithmetic in OWSC | OWSC 1.0 (decision 16): toolchain. |
| 15 | Contract numbers measured by W6 | call_bank round trip 47 cycles (estimate 60-80); link about 35 KB/s (estimate 62.5). |
