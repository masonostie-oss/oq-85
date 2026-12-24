# OQ 85 SoC map

Dec 16, 2026

OQ85-REV3 · map updated from the repo’s `main` (commit a979ed5) and Mason’s Dec 16 calls; corrected Dec 24 for Platform Contract v2, system ROM 0.9 and OWL 85 1.4 · Ostie Works

## What changed since the old map

The old map (OQ85-REV2) described two screens and two clocks. Since then the chip was rebuilt as REV3, frozen on 2026-12-06, synthesized, and given a board, a system ROM (now 0.9) and OWL 85 1.4.

| Area | Old map (REV2) | Now |
| --- | --- | --- |
| Machines | Pocket 200 × 100 at 4 MHz, Station 400 × 200 at 8 MHz, picked by `bin_mode` | one chip, one 400 × 200 screen, 8 MHz on both; Pocket and Station differ only on the board |
| Registers | 37 | 66: SYS block, timer, multiplier, palette banks, attribute map, second pad, overflow line |
| Colors | 16 palette entries | 4 banks × 16, RGB222: 64 colors on screen at once |
| Interrupts | 4 sources, find the cause by reading each block | 5 sources (timer added), `SYS_IRQ_CAUSE` says who |
| Cartridges | banking not designed | board mapper at `$FFE0`: two 8 KB slots, top slot up to 1 MB, side slot up to 512 KB, device RAM, clock chip |
| Chip size | not measured | 1,843 flops, about 12,300 gates, about 0.31 mm² on GF180, 32 MHz at 3.0 V |
| Pins | not listed | 53 of 56 on the chip-on-board ring |
| Open items | link slave parity, emulator audio, cartridge banking | all three done; the open list is now timing and board work (Status section) |
| Graphics card | none | none: OQ-GPU 85 and the M.2 slot are dropped for OQ 85 (Dec 16); cards start at OQ-GPU 90 |

## The chip at a glance

One chip, one screen, one set of software. Pocket 85 and Station 85 use the same chip and the same 400 × 200 picture; the board is the only difference. Numbers come from `spec/oq85_spec.json`, and the RTL and the reference emulator are checked against each other cycle by cycle.

|  | OQ 85 REV3 |
| --- | --- |
| System clock | 8 MHz; the bus clock is four times that, 32 MHz |
| Screen | 400 × 200, 4 bits per pixel, 32 bytes per tile (50 × 25 tiles) |
| Frame | 592 × 225 dots: 8,000,000 ÷ (592 × 225) = 60.06 Hz |
| Background | tile map 64 × 32 (512 × 256 pixels, scrolls both ways), 512 tiles, optional attribute map: flips, palette bank, priority over sprites |
| Sprites | 32 in OAM, 8 per line, 8×8 or 8×16, flips, priority, palette bank, slide off every edge |
| Palette | 4 banks × 16 entries, RGB222: 64 colors on screen at once |
| Sound | 2 pulse, 1 wave (32 × 4-bit samples), 1 noise; 1-bit delta-sigma output |
| Helpers | DMA fill (1 byte a cycle) and copy (1 byte per 2 cycles, 4 MB/s); 16-bit timer with prescaler; 8×8 multiplier with a 24-bit accumulator and a saturating read |
| Input and link | two 16-bit pads read in one scan; a serial link port, master or slave |
| Pins | 53 of 56 on the chip-on-board ring |
| RAM | 32 KB, off chip; the PPU reads video from the same memory |

### Station 85 and Pocket 85

Same chip, same OWL 85, same games. What differs is on the board (Platform Contract v2 section 1, decisions 64, 67 and 75).

|  | Station 85 | Pocket 85 |
| --- | --- | --- |
| Top slot | main cart slot: a game or a drive, up to 1 MB | the same |
| Side slot | memory card or game, up to 512 KB; your profile lives on the drive here | the same, a mini card slot |
| Board ROM / device RAM | 256 KB (OWL 85) / 32 KB battery backed | the same |
| Link port | host (master) | device (slave), for example a Pocket used as a controller |
| Controls | two OQ 85 controller ports; on board Rev A, two USB ports for a keyboard, gamepads and a mouse | built-in pad |
| Power | wall supply | 2 AA NiMH, TPS63802 buck-boost, push-button on/off, low-battery warning |
| Expansion | none: no M.2 slot on OQ 85 (Dec 16) | none |

## What talks to what

The CPU and the DMA take turns on one shared bus; the PPU reads video memory through the same bus in its own slot. Everything outside the chip is on the board.

- **Inside the chip:** OQ-CORE8 (CPU), OQ-DMA, OQ-PPU, OQ-PSG, pad and link, SYS, timer and multiplier, all on one internal register page at `$8000-$80FF`.
- **Bus masters:** the CPU and the DMA only. The PPU has its own fixed slot and never takes a CPU slot.
- **One interrupt line:** the PPU (VBlank, LYC), the DMA, the link and the timer raise one merged IRQ, and `SYS_IRQ_CAUSE` remembers which.
- **On the board:** 32 KB RAM, the 16 KB system ROM, and the board mapper, which answers `$FFE0-$FFEF` and fills the two cart window slots from board ROM, the side slot, the top slot or device RAM. The clock chip sits behind the mapper. On Rev A an ECP5 FPGA is this glue, with a USB host chip for keyboard and mouse and an RP2040 for the 13 buttons.
- **Writes:** every write outside the register page appears on `mem_we`. That is how the mapper hears its registers and how writable cards and device RAM take writes in the window.
- **Out to the world:** 6-bit RGB222 colour with hsync, vsync and blank (HDMI out on Rev A), 1-bit audio on `pwm_out`, the pad scan and the link port.

## Where everything lives

A 16-bit address space. RAM is the memory the program uses freely, and the PPU reads its tiles, map, attributes and sprites from it, or from the cart window and system ROM, so video memory is just memory.

| Range | What | Who answers |
| --- | --- | --- |
| `$0000-$00FF` | zero page (OS part `$00-$2F`, program `$30-$EF`, kit arguments `$F0-$FF`) | RAM |
| `$0100-$01FF` | stack; SP resets to `$FF` | RAM |
| `$0200-$0DFF` | OS RAM: boot info, card context, OWL’s state, music state | RAM |
| `$0E00-$7FFF` | program RAM | RAM |
| `$8000-$80FF` | the chip’s registers; never reaches the board | the chip |
| `$8100-$9FFF` | slot A: bytes `$0100-$1FFF` of its 8 KB page (SHADOW shows the page tag at `$8100-$81FF`) | board mapper |
| `$A000-$BFFF` | slot B: the whole 8 KB page | board mapper |
| `$C000-$FFDF` | system ROM: reset, jump table at `$C008`, the OWL kit | system ROM |
| `$FFE0-$FFEF` | board mapper registers, in place of the system ROM | board mapper |
| `$FFF0-$FFFF` | ROM checksum, then the vectors (reset `$C000`, IRQ through `$FFFE`) | system ROM |

The cart window’s address on a source is (BASE × 16 KB + PAGE × 8 KB + offset) mod 4 MB. A missing card, an empty slot or any address past a source’s end reads `$FF` and takes no writes. Board ROM is 256 KB (16 banks): banks 0-12 hold OWL and its apps, 13-15 PopPol’s Quick brain and base facts. The memory card OQ85.exe makes is 128 KB.

## Registers by block

66 registers in the chip, generated from the spec. In OWFC and OWSC they are constants through `asm/oq85_mmio.inc`. Unused addresses in the page read 0 and ignore writes.

| Block | Name | Address | Access | What it holds |
| --- | --- | --- | --- | --- |
| PPU | PPU\_CTRL | `$8000` | RW | \[7\] display on \[6\] VBlank IRQ \[5\] LYC IRQ \[4\] 8×16 sprites \[3\] sprites on \[2\] background on; 1:0 reserved |
| PPU | PPU\_STAT | `$8001` | RW1C | \[7\] in VBlank \[6\] in HBlank (RO); \[2\] LYC flag, \[1\] VBlank flag (write 1 to clear); \[0\] sprite overflow |
| PPU | PPU\_SCX | `$8002` | RW | background scroll X, low 8 bits |
| PPU | PPU\_SCY | `$8003` | RW | background scroll Y |
| PPU | PPU\_LY | `$8004` | RO | line being drawn, 0–224 |
| PPU | PPU\_LYC | `$8005` | RW | line to compare with LY |
| PPU | PPU\_TILE\_HI | `$8006` | RW | tile data base, high byte |
| PPU | PPU\_MAP\_HI | `$8007` | RW | tile map base, high byte |
| PPU | PPU\_OAM\_HI | `$8008` | RW | sprite table (OAM) base, high byte |
| PPU | PPU\_SCX\_HI | `$8009` | RW | scroll X bit 8 (the map is 512 pixels wide) |
| PPU | PPU\_PAL\_BANK | `$800A` | RW | \[1:0\] palette bank shown at `$8010–$801F` |
| PPU | PPU\_ATTR\_HI | `$800B` | RW | tile attribute map base, high byte |
| PPU | PPU\_CTRL2 | `$800C` | RW | \[0\] ATTR\_EN attribute map on \[1\] LYC\_HBLANK: LYC at the blank (h 400) of line LYC |
| PPU | PPU\_OVF\_LY | `$800D` | RO | first line that dropped a sprite this frame, `$FF` when none |
| PPU | PPU\_PAL\_BASE | `$8010` | RW | 16 palette entries of the selected bank, RGB222, `$8010–$801F` |
| PSG | PSG\_P1\_LO | `$8020` | RW | pulse 1 period, low byte |
| PSG | PSG\_P1\_HI | `$8021` | RW | \[7\] trigger \[6:5\] duty \[2:0\] pulse 1 period bits 10:8 |
| PSG | PSG\_P1\_ENV | `$8022` | RW | \[7:4\] start volume \[3\] up/down \[2:0\] step length |
| PSG | PSG\_P1\_SWP | `$8023` | RW | \[6:4\] sweep time \[3\] direction \[2:0\] shift |
| PSG | PSG\_P2\_LO | `$8024` | RW | pulse 2 period, low byte |
| PSG | PSG\_P2\_HI | `$8025` | RW | \[7\] trigger \[6:5\] duty \[2:0\] pulse 2 period bits 10:8 |
| PSG | PSG\_P2\_ENV | `$8026` | RW | \[7:4\] start volume \[3\] up/down \[2:0\] step length |
| PSG | PSG\_P2\_SWP | `$8027` | RW | \[6:4\] sweep time \[3\] direction \[2:0\] shift |
| PSG | PSG\_WAV\_LO | `$8028` | RW | wave channel period, low byte |
| PSG | PSG\_WAV\_HI | `$8029` | RW | \[7\] trigger \[2:0\] wave period bits 10:8 |
| PSG | PSG\_WAV\_VOL | `$802A` | RW | \[1:0\] mute, full, half, quarter |
| PSG | PSG\_NOI\_RATE | `$802B` | RW | \[7\] short 7-bit pattern \[6:0\] rate |
| PSG | PSG\_NOI\_ENV | `$802C` | RW | \[7:4\] start volume \[3\] up/down \[2:0\] step length |
| PSG | PSG\_NOI\_TRIG | `$802D` | RW | noise \[7\] trigger |
| PSG | PSG\_MASTER | `$802F` | RW | \[7\] sound on \[6:4\] master volume \[3:0\] channel enables |
| PSG | PSG\_WAVE\_RAM | `$8030` | RW | 32 four-bit samples in 16 bytes, `$8030–$803F` |
| IO | PAD\_STATE | `$8040` | RO | pad 1: \[7\] Start \[6\] Select \[5\] B \[4\] A \[3\] Right \[2\] Left \[1\] Down \[0\] Up |
| IO | PAD\_STATE2 | `$8041` | RO | pad 1 extra: \[0\] OWL \[1\] L \[2\] R \[3\] X \[4\] Y |
| IO | PAD\_STATE3 | `$8042` | RO | pad 2, same layout as PAD\_STATE |
| IO | PAD\_STATE4 | `$8043` | RO | pad 2 extra, same layout as PAD\_STATE2 |
| IO | LINK\_DATA | `$8060` | RW | write: byte to send; read: byte received |
| IO | LINK\_CTRL | `$8061` | RW | \[7\] start (reads busy) \[6\] master, drives the clock \[5\] IRQ when a byte is done |
| DMA | DMA\_SRC\_L | `$8070` | RW | source address (fill: the fill byte), low |
| DMA | DMA\_SRC\_H | `$8071` | RW | source address, high |
| DMA | DMA\_DST\_L | `$8072` | RW | destination address, low |
| DMA | DMA\_DST\_H | `$8073` | RW | destination address, high |
| DMA | DMA\_LEN\_L | `$8074` | RW | length in bytes, low |
| DMA | DMA\_LEN\_H | `$8075` | RW | length, high |
| DMA | DMA\_CTRL | `$8076` | RW | \[7\] start \[2\] IRQ when done \[1\] fill (0 = copy); \[0\] reserved, write 0 |
| SYS | SYS\_ID | `$8080` | RO | `$85` |
| SYS | SYS\_REV | `$8081` | RO | `$03` (test the capability bits, not this) |
| SYS | SYS\_CAPS | `$8082` | RO | \[0\] attribute map \[1\] sprite palettes \[2\] timer \[3\] multiplier \[5\] MAC accumulate: `$2F` |
| SYS | SYS\_CAPS2 | `$8083` | RO | reserved, `$00` |
| SYS | SYS\_RES\_W | `$8084` | RO | native width in tiles: 50 |
| SYS | SYS\_RES\_H | `$8085` | RO | native height in tiles: 25 |
| SYS | SYS\_IRQ\_CAUSE | `$8086` | RW1C | who raised the IRQ: \[0\] VBlank \[1\] LYC \[2\] DMA \[3\] link \[4\] timer (write 1 to clear) |
| TIMER | TIMER\_CNT\_L | `$8090` | RO | count, low (read H, L, H: no latch) |
| TIMER | TIMER\_CNT\_H | `$8091` | RO | count, high |
| TIMER | TIMER\_RELOAD\_L | `$8092` | RW | reload value, low |
| TIMER | TIMER\_RELOAD\_H | `$8093` | RW | reload value, high |
| TIMER | TIMER\_CTRL | `$8094` | RW | \[7\] run \[6\] IRQ \[5\] auto-reload \[1:0\] prescale ÷1, ÷8, ÷64, ÷1024 |
| TIMER | TIMER\_STAT | `$8095` | RW1C | \[0\] expired (write 1 to clear) |
| MUL | MUL\_A | `$80A0` | RW | first operand |
| MUL | MUL\_B | `$80A1` | RW | second operand; writing it starts the multiply |
| MUL | MUL\_CTRL | `$80A2` | RW | \[0\] signed \[1\] accumulate \[2\] clear accumulator \[7:3\] ACC\_SAT shift |
| MUL | MUL\_RES\_L | `$80A3` | RO | product, low (valid 2 cycles after the MUL\_B write) |
| MUL | MUL\_RES\_H | `$80A4` | RO | product, high |
| MUL | ACC\_L | `$80A5` | RW | 24-bit accumulator, low |
| MUL | ACC\_M | `$80A6` | RW | accumulator, middle |
| MUL | ACC\_H | `$80A7` | RW | accumulator, high |
| MUL | ACC\_SAT | `$80A8` | RO | accumulator shifted right by MUL\_CTRL\[7:3\], clamped to a signed byte |

Access: RW read and write, RO read only, RW1C write 1 to clear a flag. Bits are in \[brackets\]; bits not named are reserved: they read 0 and software writes 0.

### Board mapper registers (`$FFE0-$FFEF`)

Not part of the chip, but every Pocket 85 and Station 85 board has them (Platform Contract v2 section 4).

| Address | Name | Access | What it holds |
| --- | --- | --- | --- |
| `$FFE0` | SRC\_A | RW | slot A source: 0 board ROM, 1 side slot, 2 top slot, 3 device RAM |
| `$FFE1` | BASE\_A | RW | slot A base, in 16 KB banks |
| `$FFE2` | PAGE\_A | RW | slot A page, in 8 KB pages from the base |
| `$FFE3-5` | SRC\_B, BASE\_B, PAGE\_B | RW | the same for slot B; games may write PAGE\_B directly; resets to 1 |
| `$FFE6` | CTRL | RW | \[0\] slot A writable \[1\] slot B writable \[2\] SHADOW |
| `$FFE7` | UNLOCK | RW | `$5A` arms setting a write-enable bit; any other mapper write disarms |
| `$FFE8` | STATUS | RW1C | \[0\] side in \[1\] side protected \[2\] top in \[3\] top protected \[4\] side changed \[5\] top changed \[6\] battery low |
| `$FFE9` | MAP\_ID | RO | `$01` |
| `$FFEA` | KEY\_STATUS | RW | \[0\] key waiting (write 1 takes it) \[1\] keyboard in \[2\] Shift \[3\] Ctrl \[4\] text mode |
| `$FFEB` | KEY\_DATA | RO | waiting key: ASCII `$20-$7E`, `$08`, `$09`, `$0D`, `$1B`, `$7F`, arrows `$11-$14`; 16-key queue |
| `$FFEC` | RTC\_ADDR | RW | clock chip register number |
| `$FFED` | RTC\_DATA | RW | clock chip register (binary, 24 hours; year 85-99 = 1985-1999, 0-84 = 2000-2084) |
| `$FFEE` | MOUSE | RW | read: \[0\] left \[1\] right \[2\] middle button \[3\] MOUSE\_DATA shows dy (else dx) \[4\] motion waiting \[7\] mouse in; 0 with no mouse. Write 1: latch the motion and show dx; write 2: show dy |
| `$FFEF` | MOUSE\_DATA | RO | the latched dx or dy, signed, -127 to 127 (right and down are positive) |

At reset both slots show board ROM: page 0 in slot A, page 1 in slot B. A program switches its own code page with `call_bank` (kit entry 77, 47 cycles there and back).

## Bus timing

One system cycle is four bus-clock sub-ticks. The CPU or the DMA gets the first two, the PPU the last two, so the PPU fetches video memory every cycle without ever taking a CPU slot.

| Sub-tick | 0 | 1 | 2 | 3 |
| --- | --- | --- | --- | --- |
| Owner | CPU or DMA | CPU or DMA | PPU | PPU |
| What happens | address out | data latched, mapper writes land | address out | data latched |

- **Sub-tick:** one bus clock, 31.25 ns at 32 MHz. Memory, including the board mapper’s address path, has two sub-ticks to answer: 62.5 ns from address to latched data.
- **Mapper writes:** a mapper register write takes effect at the end of sub-tick 1, so the PPU’s fetch in the same cycle already sees the new page.
- **DMA:** when the DMA runs it owns sub-ticks 0 and 1 and the CPU is held. The CPU’s write strobe is gated so a held write is not repeated. Copy moves 1 byte every 2 cycles (4 MB/s), fill 1 byte every cycle.
- **Video pins (Phase 5, on main):** `hsync`, `vsync`, `blank_n` and `pix_out` come from flops loaded every sub-tick. They change one sub-tick after the dot and hold through sub-tick 3. `pad_clk` is a flop too.

### At the pins (synthesis estimate, 3.0 V slow corner)

| Signal | Ready after | Note |
| --- | --- | --- |
| `mem_addr` | about 15 ns | from the start of the slot |
| `mem_we` | about 13 ns |  |
| `mem_en` | about 32 ns | slow because it is decoded logic |
| read data | needed by about 57 ns |  |

That leaves memory about 40 ns when the board decodes its chip select from `mem_addr`, or about 25 ns if it waits for `mem_en`. A 55 ns memory part would hold the bus clock to about 25.6 MHz (about 21 MHz via `mem_en`), so the full 32 MHz needs faster memory. These are synthesis estimates, not timed place and route.

## CPU: OQ-CORE8

Unchanged since the old map. An 8-bit load/store design with fixed 16-bit instructions, little-endian. Only load and store instructions touch memory; everything else is register to register.

- **Instruction word:** op in bits 15-11, rd in bits 10-8, and bits 7-0 hold a register, an immediate, an offset or a branch.
- **Registers:** R0-R7, 8 bits each. Pointer pairs P0 = R0:R1, P1 = R2:R3, P2 = R4:R5; a fourth pointer id is reserved and reads `$0000`.
- **Stack:** R7 is the stack pointer. The stack is page `$0100` and SP resets to `$FF`.
- **Flags:** Z, C, N, V, I.
- **Branches:** BEQ, BNE, BCS, BCC, BMI, BPL, BVS, BRA.
- **System operations:** CLI, SEI, RET, RETI, WAI, HLT.
- **Reset and IRQ:** PC starts at `$C000`; the IRQ vector is at `$FFFE`.

Most instructions take 3 cycles. LDZ, LD, LDI\_P, POP and CALL take 4, RET 5, RETI 6, and interrupt entry 6. Multiplying, and shifting a product back to a byte, is done by the multiplier block (`$80A0-$80A8`), not by instructions.

| Op | Mnemonic | Does | Operands | Cycles | Flags |
| --- | --- | --- | --- | --- | --- |
| 00 | NOP | nothing | none | 3 | – |
| 01 | LDI | load an immediate | rd, imm | 3 | ZN |
| 02 | MOV | copy a register | rd, rs | 3 | ZN |
| 03 | LDZ | load from zero page | rd, zp | 4 | ZN |
| 04 | STZ | store to zero page | rd, zp | 3 | – |
| 05 | LD | load from memory | rd, mem | 4 | ZN |
| 06 | ST | store to memory | rd, mem | 3 | – |
| 07 | LDI\_P | load through pointer, pointer advances | rd, ptr+ | 4 | ZN |
| 08 | STI\_P | store through pointer, pointer advances | rd, ptr+ | 3 | – |
| 09 | PUSH | push onto the stack | rd | 3 | – |
| 0A | POP | pop from the stack | rd | 4 | ZN |
| 0B | ADD | add | rd, rs | 3 | ZCNV |
| 0C | ADDI | add immediate | rd, imm | 3 | ZCNV |
| 0D | ADC | add with carry | rd, rs | 3 | ZCNV |
| 0E | SUB | subtract | rd, rs | 3 | ZCNV |
| 0F | SUBI | subtract immediate | rd, imm | 3 | ZCNV |
| 10 | SBC | subtract with borrow | rd, rs | 3 | ZCNV |
| 11 | CMP | compare, flags only | rd, rs | 3 | ZCNV |
| 12 | CMPI | compare immediate, flags only | rd, imm | 3 | ZCNV |
| 13 | AND | bitwise and | rd, rs | 3 | ZN |
| 14 | ANDI | and immediate | rd, imm | 3 | ZN |
| 15 | OR | bitwise or | rd, rs | 3 | ZN |
| 16 | ORI | or immediate | rd, imm | 3 | ZN |
| 17 | XOR | bitwise xor | rd, rs | 3 | ZN |
| 18 | SHL | shift left | rd | 3 | ZCN |
| 19 | SHR | shift right | rd | 3 | ZCN |
| 1A | ROL | rotate left | rd | 3 | ZCN |
| 1B | ROR | rotate right | rd | 3 | ZCN |
| 1C | BR | branch on a condition | cond, rel | 3 | – |
| 1D | JMP | jump through a pointer | ptr | 3 | – |
| 1E | CALL | push return address, jump | ptr | 4 | – |
| 1F | SYS | system operation | sys | 3 | – |

## Pixel pipeline

The PPU draws one dot per system cycle: 400 visible dots of a 592-dot line, 200 visible lines of 225, 60.06 frames a second.

1. **Background fetch, a tile ahead:** the map byte, the attribute byte, then the four bytes of the tile row (4 bits a pixel, 32 bytes a tile). The map is 64 × 32 tiles, 512 pixels wide, scrolled by `PPU_SCX`, `PPU_SCX_HI` and `PPU_SCY`.
2. **Sprites:** during the horizontal blank the PPU picks up to 8 of the 32 sprites for the next line. A ninth sets the overflow flag and `PPU_OVF_LY` records the first line that dropped one.
3. **Compositor:** background and sprite meet here and send a palette bank (0-3) and a 4-bit colour index to the palette.
4. **Palette:** 4 banks of 16 entries answer with 6 bits, two per colour channel (RGB222). That is 64 colours on screen at once, out of 64.
5. **Out:** `pix_out` (6 bits), `hsync`, `vsync` and `blank_n` come from flops, one sub-tick after the dot.

- **Transparency:** index 0 of a sprite is see-through; index 0 of the background shows colour 0 of its tile’s bank.
- **Attribute map off** (`PPU_CTRL2` bit 0 clear): bank 0, no flips, tiles 0-255, and the same timing.
- **Known timing issue:** the colour path into the `pix_out` flops takes about 32 ns against a 31.25 ns sub-tick at the slow corner, about 0.6 ns over. The planned fix loads the colour once per dot, which gives it 3 sub-ticks. Mason picked “fix it now” in the finish plan; it is not on main yet.

## Interrupts

There is one IRQ line and one vector at `$FFFE`. `SYS_IRQ_CAUSE` (`$8086`) says who raised it, and each block’s own flag says the rest. The old map had four sources; the timer makes five.

| Bit | Source | Enabled by |
| --- | --- | --- |
| 0 | PPU VBlank | `PPU_CTRL` bit 6 |
| 1 | PPU LY = LYC, at the start of the line or, with `PPU_CTRL2` bit 1, at its blank | `PPU_CTRL` bit 5 |
| 2 | DMA finished | `DMA_CTRL` bit 2 |
| 3 | link byte finished | `LINK_CTRL` bit 5 |
| 4 | timer expired | `TIMER_CTRL` bit 6 |

Each source is a one-clock pulse. The board has no interrupt line: card changes and the clock chip are read from the mapper in the VBlank handler, and the keyboard queue is polled the same way.

1. A source pulses. The CPU holds it as pending, on any sub-tick, and `SYS_IRQ_CAUSE` sets its bit.
2. At the next instruction boundary, if the I flag is set, the CPU takes it. Entry takes 6 cycles: push PC high, PC low, then flags, and jump through `$FFFE`. A pulse that lands on the entry clock itself stays pending for next time.
3. The handler reads `SYS_IRQ_CAUSE`, serves each source and writes 1 to the bits it served.
4. RETI (6 cycles) pops flags and PC and resumes.

WAI sleeps until any IRQ is pending, even with I clear, and serves it only if I is set. HLT stops the CPU for good. The vector lives in system ROM, so games hook interrupts through OWL kit entry 80 (`irq_set`); the ROM stub adds about 115 cycles before the game’s handler runs.

## Board and cartridge slots

The board is everything outside the chip. The mapper rules come from Platform Contract v2 section 4; the Rev A parts come from the Rev A board spec and Mason’s Dec 12 and Dec 16 calls, not from the repo.

| Part | Size or detail | Where it shows |
| --- | --- | --- |
| Board ROM | 256 KB: banks 0-12 hold OWL, banks 13-15 PopPol | source 0 |
| Side slot (memory card or guest game) | up to 512 KB; the standard memory card is 128 KB | source 1 |
| Top slot (main cart slot, on both) | up to 1 MB cart | source 2 |
| Device RAM | 32 KB, write-guarded | source 3 |
| System ROM | 16 KB at `$C000-$FFFF`, not banked | always |
| Clock chip | behind `$FFEC-$FFED` | mapper |

- **Address in a source:** (BASE × 16 KB + PAGE × 8 KB + offset) mod 4 MB. A missing card reads `$FF`.
- **Write guard:** a slot only takes writes after `$5A` to UNLOCK and its CTRL bit set; any other mapper write disarms it.
- **Pocket 85 vs Station 85:** same chip, same software. Both have the top slot and the side slot (decision 67). The Pocket runs on 2 AA NiMH cells through a TPS63802, with a push-button switch and a low-battery warning (STATUS bit 6).
- **Rev A glue:** an ECP5 FPGA is the mapper and memory glue (187 of 197 pins planned), HDMI is the only video out, an RP2040 reads the 13 buttons, and a USB host chip takes keyboard and mouse.
- **Rev A debug path:** a logic analyzer header plus JTAG (finish plan pick). The M.2 slot is gone from OQ 85 (Dec 16: no OQ-GPU 85; graphics cards start at OQ-GPU 90 on Station 90).
- **Link port:** the contract’s open frame protocol (frame start `$A5`) to controllers and other machines, about 35 KB/s measured.
- **Boot:** about 201 ms cold and 99 ms warm, measured in the emulator.

## Chip synthesis numbers

From `scripts/synth/README.md` (Yosys with the GF180 library, decision 56). They are synthesis estimates: wire delay, pads and place and route are not in them yet.

| Measure | Value |
| --- | --- |
| Flops | 1,843 (1,135 of them hold memories such as the palette and sprite table) |
| Gates | about 12,300 |
| Cell area | about 0.31 mm² (about 0.45-0.5 mm² core before pads) |
| Pins used | 53 of 56 |

| Block | Area (µm², typical) |
| --- | --- |
| PPU | 161,000 |
| PSG | 58,000 |
| CPU | 40,000 |
| Multiplier | 23,000 |
| Pads and link | 13,600 |
| DMA | 11,500 |
| Timer | 7,800 |
| Top and decode | 4,000 |
| IRQ | 1,200 |

| Slowest paths at 3.0 V slow corner | Takes | Has |
| --- | --- | --- |
| Multiplier | 39.6 ns | 62.5 ns |
| PPU sprite compare | 37.8 ns | 125 ns |
| Colour into `pix_out` flops | about 32 ns | 31.25 ns (about 0.6 ns over, fix planned) |
| `mem_en` logic | 22.2 ns | see Bus timing |

Pins: `clk`, `reset_n`, `mem_addr` (16), `mem_wdata` (8), `mem_rdata` (8), `mem_we`, `mem_en`, `hsync`, `vsync`, `blank_n`, `pix_out` (6), `pwm_out`, `pad_clk`, `pad_data`, `pad_data2`, `link_tx`, `link_rx`, `link_clk`, `halted`.

## Repo file table

Repo `masonostie-oss/oq-85`, main at commit `a979ed5` (Dec 16, OWL 85 1.3). Check counts are from the repo’s own map page; I did not re-run the full suite.

| What | Where | Checked by |
| --- | --- | --- |
| The spec (registers, opcodes, version) | `spec/oq85_spec.json` | `tools/gen_soc_map.py --check` (passes: OQ85-REV3, 66 registers) |
| CPU | `rtl/oq_core8.sv` | 186 checks, at full speed and at one clock enable in four |
| PPU | `rtl/oq_ppu.sv` | golden frame, hardware demo, Ten 85 on the RTL, parity ROMs |
| PSG | `rtl/oq_psg.sv` | peripheral tests and the audio hash in every parity trace |
| DMA | `rtl/oq_dma.sv` | peripheral tests and parity ROM 05 |
| Pads and link | `rtl/oq_io_link.sv` | parity ROMs 09, 10; two chips on one cable (`tools/test_link.py`) |
| SYS, timer, multiplier | `rtl/oq_sys.sv`, `oq_timer.sv`, `oq_mul.sv` | parity ROMs 14-16, `tools/test_rev3.py`, PopPol kernels |
| Bus, decode, pins | `rtl/oq_top.sv`, `rtl/oq85_pkg.sv` | full-chip tests (`sim/tb_oq85.sv`) |
| Board mapper and clock chip | `rtl/board/oq_mapper.sv`, `oq_rtc.sv` | parity ROMs 23-25, `tools/test_board.py` |
| Reference emulator | `emu/oq85_emu.py`, `emu/oq85_board.py` | trace identical to the RTL on 34 ROMs |
| Fast emulator (C core of OQ85.exe) | `emu/fast/oq85core.c`, `emu/oq85_fast.py` | checked against the reference emulator |
| PC app OQ85.exe | `app/` | `app/test_app.py` |
| OWL 85 and the system ROM | `owl/` (incl. `owl/sysrom`) | `tools/test_owl.py`, `tools/build_sysrom.py` |
| Assembler OWFC | `asm/owfc.py`, `asm/oq85_mmio.inc` | toolchain unit tests |
| Compiler OWSC | `lang/owsc.py`, `lang/oq85_kit.owsc` | toolchain unit tests |
| Synthesis | `scripts/synth/` | `synth.sh`, `timing.py` |
| This map as a page | `OQ 85 SoC Map.html` | made by `tools/gen_soc_map.py` |
| Rules and history | `docs/PLATFORM_CONTRACT.md`, `docs/DECISIONS.md`, `docs/ROADMAP.md` |  |

System ROM 0.9 (`tools/build_sysrom.py`, Dec 24): 1,421 of 16,384 bytes free, jump table 60 of 128 entries (48 kit).

## Status and open items

**Where it stands (Dec 16):** REV3 frozen on Dec 6 (decision 39) and reopened once for the Phase 5 pin fixes (decision 56), which are merged on main. OWL 85 1.4 is on main; system ROM 0.9 and Platform Contract v2 are done (decision 84). RTL and emulator agree on every parity ROM.

The old map’s three open items are all done: link slave parity (two chips on one cable), emulator audio, and cartridge banking (the board mapper).

**In the oq 85 soc project (not on main yet):**

- Ten 85 1.1 last test run, then the Jumper 85 greybox.

**Next for the chip and board (finish plan order):**

1. Fix the 0.6 ns colour path.
2. Timing with OpenSTA and multicycle constraints, then place and route with pads.
3. FPGA build and pin file for the Rev A board; update Rev A for the logic analyzer header and JTAG.

**Open:**

- Keyboard registers `$FFEA-$FFEB` are in the contract but main’s board model, C core and RTL mapper don’t answer them yet.
- OQ85.exe stays unsigned until it is shared.
- Buying hardware waits until much later (Mason, Dec 16).

**Direction (Mason, Dec 16):** OQ 85 matches Windows 1.0 at home jobs; OQ 90 is the full rival. Studio 85.exe is a PC tool only, with no Studio cart.

## Notes: disagreements and unconfirmed

Where the old map, the repo and the notes disagreed, this is what I went with.

| Point | Sources disagree | Went with | Why |
| --- | --- | --- | --- |
| Two machines | old map: Pocket 4 MHz 200 × 100 2bpp, Station 8 MHz 400 × 200 | one chip, 400 × 200, 8 MHz in both | REV3 spec and every RTL file |
| `$FFEE-$FFEF` | Contract v1 section 13: OQ-GPU 85 card control; OWL 85 1.4: mouse | mouse | Mason dropped OQ-GPU 85 on Dec 16; contract v2 section 4 has the mouse layout |
| Keyboard `$FFEA-$FFEB` | Contract and OWL tests have them; main’s board model, C core and RTL don’t | listed as part of the board | decision 67; main is behind the OWL 1.2 work |
| M.2 slot | ROADMAP phase 5 and `tools/oq85_boards.py` still list it for OQ-GPU 85 | no M.2 on OQ 85 | Mason’s Dec 16 call |
| Phase 5 fixes | DECISIONS section 6 says they wait on PR #1 | done | the registered pins are in `oq_ppu.sv` and `oq_io_link.sv` on main |
| System ROM free space | Contract: 4.4 KB (at 1.0); build today: 3,427 B; home pass reports about 2.8 KB | 1,421 B at system ROM 0.9 | built Dec 24 with contract v2; the older figures are earlier versions |
| CPU checks | map page 186, ROADMAP 184 | 186 | newer page |

**Not confirmed by me:** the test counts (186 checks, 34 ROMs) come from the repo page, not a fresh run. The Rev A board facts come from the board spec, not the repo. The sub-tick “what happens” row in Bus timing is read from the two-sub-tick memory rule.
