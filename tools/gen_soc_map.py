#!/usr/bin/env python3
"""Write the SoC map page (`docs/SOC_MAP.html`) for the frozen REV3 chip.

The register table and the opcode table come from spec/oq85_spec.json, so the page cannot drift from the chip; the
rest is written here.  The page's <head> (styles) is kept from the file on disk.

  python3 tools/gen_soc_map.py           rewrite the page
  python3 tools/gen_soc_map.py --check   exit 1 if the page on disk differs from what this would write
"""
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "SOC_MAP.html"
SPEC = json.loads((ROOT / "spec" / "oq85_spec.json").read_text())

# What each register does, one line.  Every register in the spec must have an entry (checked below).
MEANING = {
    "PPU_CTRL": "[7] display on [6] VBlank IRQ [5] LYC IRQ [4] 8×16 sprites [3] sprites on [2] background on; 1:0 reserved",
    "PPU_STAT": "[7] in VBlank [6] in HBlank (RO); [2] LYC flag, [1] VBlank flag (write 1 to clear); [0] sprite overflow",
    "PPU_SCX": "background scroll X, low 8 bits",
    "PPU_SCY": "background scroll Y",
    "PPU_LY": "line being drawn, 0–224",
    "PPU_LYC": "line to compare with LY",
    "PPU_TILE_HI": "tile data base, high byte",
    "PPU_MAP_HI": "tile map base, high byte",
    "PPU_OAM_HI": "sprite table (OAM) base, high byte",
    "PPU_SCX_HI": "scroll X bit 8 (the map is 512 pixels wide)",
    "PPU_PAL_BANK": "[1:0] palette bank shown at $8010–$801F",
    "PPU_ATTR_HI": "tile attribute map base, high byte",
    "PPU_CTRL2": "[0] ATTR_EN attribute map on [1] LYC_HBLANK: LYC at the blank (h 400) of line LYC",
    "PPU_OVF_LY": "first line that dropped a sprite this frame, $FF when none",
    "PPU_PAL_BASE": "16 palette entries of the selected bank, RGB222, $8010–$801F",
    "PSG_P1_LO": "pulse 1 period, low byte",
    "PSG_P1_HI": "[7] trigger [6:5] duty [2:0] pulse 1 period bits 10:8",
    "PSG_P1_ENV": "[7:4] start volume [3] up/down [2:0] step length",
    "PSG_P1_SWP": "[6:4] sweep time [3] direction [2:0] shift",
    "PSG_P2_LO": "pulse 2 period, low byte",
    "PSG_P2_HI": "[7] trigger [6:5] duty [2:0] pulse 2 period bits 10:8",
    "PSG_P2_ENV": "[7:4] start volume [3] up/down [2:0] step length",
    "PSG_P2_SWP": "[6:4] sweep time [3] direction [2:0] shift",
    "PSG_WAV_LO": "wave channel period, low byte",
    "PSG_WAV_HI": "[7] trigger [2:0] wave period bits 10:8",
    "PSG_WAV_VOL": "[1:0] mute, full, half, quarter",
    "PSG_NOI_RATE": "[7] short 7-bit pattern [6:0] rate",
    "PSG_NOI_ENV": "[7:4] start volume [3] up/down [2:0] step length",
    "PSG_NOI_TRIG": "noise [7] trigger",
    "PSG_MASTER": "[7] sound on [6:4] master volume [3:0] channel enables",
    "PSG_WAVE_RAM": "32 four-bit samples in 16 bytes, $8030–$803F",
    "PAD_STATE": "pad 1: [7] Start [6] Select [5] B [4] A [3] Right [2] Left [1] Down [0] Up",
    "PAD_STATE2": "pad 1 extra: [0] OWL [1] L [2] R [3] X [4] Y",
    "PAD_STATE3": "pad 2, same layout as PAD_STATE",
    "PAD_STATE4": "pad 2 extra, same layout as PAD_STATE2",
    "LINK_DATA": "write: byte to send; read: byte received",
    "LINK_CTRL": "[7] start (reads busy) [6] master, drives the clock [5] IRQ when a byte is done",
    "DMA_SRC_L": "source address (fill: the fill byte), low",
    "DMA_SRC_H": "source address, high",
    "DMA_DST_L": "destination address, low",
    "DMA_DST_H": "destination address, high",
    "DMA_LEN_L": "length in bytes, low",
    "DMA_LEN_H": "length, high",
    "DMA_CTRL": "[7] start [2] IRQ when done [1] fill (0 = copy); [0] reserved, write 0",
    "SYS_ID": "$85",
    "SYS_REV": "$03 (test the capability bits, not this)",
    "SYS_CAPS": "[0] attribute map [1] sprite palettes [2] timer [3] multiplier [5] MAC accumulate: $2F",
    "SYS_CAPS2": "reserved, $00",
    "SYS_RES_W": "native width in tiles: 50",
    "SYS_RES_H": "native height in tiles: 25",
    "SYS_IRQ_CAUSE": "who raised the IRQ: [0] VBlank [1] LYC [2] DMA [3] link [4] timer (write 1 to clear)",
    "TIMER_CNT_L": "count, low (read H, L, H: no latch)",
    "TIMER_CNT_H": "count, high",
    "TIMER_RELOAD_L": "reload value, low",
    "TIMER_RELOAD_H": "reload value, high",
    "TIMER_CTRL": "[7] run [6] IRQ [5] auto-reload [1:0] prescale ÷1, ÷8, ÷64, ÷1024",
    "TIMER_STAT": "[0] expired (write 1 to clear)",
    "MUL_A": "first operand",
    "MUL_B": "second operand; writing it starts the multiply",
    "MUL_CTRL": "[0] signed [1] accumulate [2] clear accumulator [7:3] ACC_SAT shift",
    "MUL_RES_L": "product, low (valid 2 cycles after the MUL_B write)",
    "MUL_RES_H": "product, high",
    "ACC_L": "24-bit accumulator, low",
    "ACC_M": "accumulator, middle",
    "ACC_H": "accumulator, high",
    "ACC_SAT": "accumulator shifted right by MUL_CTRL[7:3], clamped to a signed byte",
}

BLOCK_CLASS = {"PPU": "PPU", "PSG": "PSG", "IO": "IO", "DMA": "DMA", "SYS": "SYS", "TIMER": "SYS", "MUL": "SYS"}

DOES = {
    "NOP": "nothing", "LDI": "load an immediate", "MOV": "copy a register", "LDZ": "load from zero page",
    "STZ": "store to zero page", "LD": "load from memory", "ST": "store to memory",
    "LDI_P": "load through pointer, pointer advances", "STI_P": "store through pointer, pointer advances",
    "PUSH": "push onto the stack", "POP": "pop from the stack", "ADD": "add", "ADDI": "add immediate",
    "ADC": "add with carry", "SUB": "subtract", "SUBI": "subtract immediate", "SBC": "subtract with borrow",
    "CMP": "compare, flags only", "CMPI": "compare immediate, flags only", "AND": "bitwise and",
    "ANDI": "and immediate", "OR": "bitwise or", "ORI": "or immediate", "XOR": "bitwise xor",
    "SHL": "shift left", "SHR": "shift right", "ROL": "rotate left", "ROR": "rotate right",
    "BR": "branch on a condition", "JMP": "jump through a pointer", "CALL": "push return address, jump",
    "SYS": "system operation",
}

MAPPER = [
    ("$FFE0", "SRC_A", "RW", "slot A source: 0 board ROM, 1 side card, 2 top card, 3 device RAM"),
    ("$FFE1", "BASE_A", "RW", "slot A base, in 16 KB banks"),
    ("$FFE2", "PAGE_A", "RW", "slot A page, in 8 KB pages from the base"),
    ("$FFE3", "SRC_B", "RW", "slot B source"),
    ("$FFE4", "BASE_B", "RW", "slot B base"),
    ("$FFE5", "PAGE_B", "RW", "slot B page; games may write it directly (D3); resets to 1"),
    ("$FFE6", "CTRL", "RW", "[0] slot A writable [1] slot B writable [2] SHADOW: the page tag at $8100–$81FF"),
    ("$FFE7", "UNLOCK", "RW", "$5A arms setting a write-enable bit; any other mapper write disarms"),
    ("$FFE8", "STATUS", "RW1C", "[0] side card in [1] side protected [2] top card in [3] top protected [4] side changed [5] top changed (write 1 to clear) [6] battery low"),
    ("$FFE9", "MAP_ID", "RO", "$01, mapper for Platform Contract v0"),
    ("$FFEC", "RTC_ADDR", "RW", "clock chip register number"),
    ("$FFED", "RTC_DATA", "RW", "clock chip register (binary, 24 hours)"),
]


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def register_rows() -> str:
    missing = [m["name"] for m in SPEC["mmio"] if m["name"] not in MEANING]
    extra = sorted(set(MEANING) - {m["name"] for m in SPEC["mmio"]})
    if missing or extra:
        sys.exit(f"gen_soc_map: register meanings out of step with the spec: missing {missing}, unknown {extra}")
    rows = []
    for m in SPEC["mmio"]:
        blk = m["block"]
        rows.append(
            f'<tr class="blk-{BLOCK_CLASS.get(blk, blk)}"><td><span class="dot"></span>{blk}</td>'
            f'<td class="mono">{m["name"]}</td><td class="mono">${int(m["addr"], 16):04X}</td>'
            f'<td class="mono">{m["access"]}</td><td>{esc(MEANING[m["name"]])}</td></tr>')
    return "\n".join(rows)


def opcode_rows() -> str:
    rows = []
    for o in SPEC["opcodes"]:
        flags = o["flags"] or "–"
        rows.append(
            f'<tr><td class="mono">{int(o["op"], 16):02X}</td><td class="mono">{o["mnem"]}</td>'
            f'<td>{DOES[o["mnem"]]}</td><td class="mono">{o["fmt"]}</td><td class="n">{o["cycles"]}</td>'
            f'<td class="mono">{flags}</td></tr>')
    return "\n".join(rows)


def mapper_rows() -> str:
    return "\n".join(
        f'<tr class="blk-BRD"><td class="mono">{a}</td><td class="mono">{n}</td><td class="mono">{acc}</td>'
        f'<td>{esc(d)}</td></tr>' for a, n, acc, d in MAPPER)


def chips(names) -> str:
    return "".join(f"<li>{n}</li>" for n in names)


def body() -> str:
    v = SPEC["video"]
    a = SPEC["architecture"]
    rev = SPEC["spec_version"]
    hz = v["clock_hz"]
    fps = hz / (v["h_total"] * v["v_total"])
    branches = sorted(SPEC["branches"], key=SPEC["branches"].get)
    subops = [s["mnem"] for s in sorted(SPEC["sys_subops"], key=lambda s: s["sub"])]
    n_regs = len(SPEC["mmio"])
    return f"""<main>
<header>
  <div class="tag">{rev} · frozen 2026-12-06 · Ostie Works</div>
  <h1>OQ 85 SoC Map</h1>
  <p>One chip, one screen, one set of software. Pocket 85 and Station 85 use the same chip and the same {v["width"]} × {v["height"]} picture; they differ only on the board, where the Pocket has no top cart slot. Every number here comes from <span class="mono">spec/oq85_spec.json</span> (the register and instruction tables are generated from it by <span class="mono">tools/gen_soc_map.py</span>), and the RTL and the emulator are checked against each other cycle by cycle.</p>
</header>

<section>
  <h2>The chip at a glance</h2>
  <p class="lede">REV3 is the chip that goes to silicon: the Phase 2 core plus a SYS block, a timer, a multiplier, palette banks, a tile attribute map and a second pad. Nothing on it is waiting for a decision.</p>
  <div class="tbl"><table>
    <tr><th></th><th>OQ 85 REV3</th></tr>
    <tr><td>System clock</td><td>{hz // 1_000_000} MHz; the bus clock is four times that, {hz * 4 // 1_000_000} MHz</td></tr>
    <tr><td>Screen</td><td>{v["width"]} × {v["height"]}, {v["bpp"]} bits per pixel, {v["bytes_per_tile"]} bytes per tile</td></tr>
    <tr><td>Frame</td><td>{v["h_total"]} × {v["v_total"]} dots: {hz:,} ÷ ({v["h_total"]} × {v["v_total"]}) = {fps:.2f} Hz</td></tr>
    <tr><td>Background</td><td>tile map {v["map_cols"]} × {v["map_rows"]} (512 × 256 pixels, scrolls both ways), 512 tiles, optional attribute map: flips, palette bank, priority over sprites</td></tr>
    <tr><td>Sprites</td><td>{v["max_sprites"]} in OAM, {v["max_sprites_per_line"]} per line, 8×8 or 8×16, flips, priority, palette bank, slide off every edge</td></tr>
    <tr><td>Palette</td><td>{v["palette_banks"]} banks × {v["palette_entries"]} entries, RGB222 (all 64 colors at once)</td></tr>
    <tr><td>Sound</td><td>2 pulse, 1 wave ({SPEC["audio"]["wave_samples"]} × {SPEC["audio"]["wave_bits_per_sample"]}-bit samples), 1 noise; 1-bit delta-sigma output</td></tr>
    <tr><td>Helpers</td><td>DMA fill and copy; 16-bit timer with prescaler; 8×8 multiplier with a 24-bit accumulator and a saturating read</td></tr>
    <tr><td>Input and link</td><td>two 16-bit pads read together; a serial link port, master or slave</td></tr>
    <tr><td>Pins</td><td>53 of 56 on the chip-on-board ring</td></tr>
    <tr><td>Pocket 85 / Station 85</td><td>same chip and software; the Station board has a top cart slot, the Pocket does not</td></tr>
  </table></div>
</section>

<section>
  <h2>What talks to what</h2>
  <p class="lede">The CPU and the DMA take turns on one shared bus. The PPU reads video memory through the same bus, in its own slot. Everything outside the dashed line is on the board.</p>
  <figure>
    <div class="fig">
    <svg viewBox="0 0 940 700" role="img" aria-label="Block diagram: CPU and DMA share the oq_top bus with the PPU; oq_top decodes MMIO to the PPU, PSG, pad and link, and SYS, timer and multiplier blocks on chip, and drives an external bus to RAM, the board mapper with its cards, and system ROM.">
      <defs><marker id="ah1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>
      <rect class="chip" x="20" y="20" width="660" height="490" rx="10"/>
      <text class="d" x="36" y="42">OQ 85 chip</text>

      <rect class="box cpu" x="44" y="70" width="150" height="96" rx="5"/>
      <text class="b cpu-t" x="119" y="96" text-anchor="middle">OQ-CORE8</text>
      <text class="d" x="119" y="116" text-anchor="middle">CPU, 8 registers</text>
      <text class="d" x="119" y="134" text-anchor="middle">3 to 6 cycles each</text>
      <text class="md" x="119" y="152" text-anchor="middle">reset PC ${int(a["pc_reset"], 16):04X}</text>

      <rect class="box dma" x="44" y="220" width="150" height="96" rx="5"/>
      <text class="b dma-t" x="119" y="246" text-anchor="middle">OQ-DMA</text>
      <text class="d" x="119" y="266" text-anchor="middle">fill and copy</text>
      <text class="d" x="119" y="284" text-anchor="middle">takes the bus, stalls CPU</text>
      <text class="md" x="119" y="302" text-anchor="middle">regs $8070–$807F</text>

      <rect class="box spine" x="250" y="60" width="130" height="410" rx="5"/>
      <text class="b" x="315" y="90" text-anchor="middle">oq_top</text>
      <text class="d" x="315" y="112" text-anchor="middle">4 sub-ticks per</text>
      <text class="d" x="315" y="128" text-anchor="middle">system cycle</text>
      <text class="d" x="315" y="156" text-anchor="middle">address decode</text>
      <text class="d" x="315" y="178" text-anchor="middle">read-data mux</text>
      <text class="d" x="315" y="200" text-anchor="middle">IRQ merge (OR)</text>
      <text class="d" x="315" y="222" text-anchor="middle">DMA stall gate</text>

      <line class="ln" x1="194" y1="94" x2="250" y2="94" marker-start="url(#ah1)" marker-end="url(#ah1)"/>
      <text class="m" x="222" y="87" text-anchor="middle">bus</text>
      <line class="ln" x1="250" y1="140" x2="194" y2="140" marker-end="url(#ah1)"/>
      <text class="m" x="222" y="133" text-anchor="middle">irq</text>
      <line class="ln" x1="194" y1="250" x2="250" y2="250" marker-start="url(#ah1)" marker-end="url(#ah1)"/>
      <text class="m" x="222" y="243" text-anchor="middle">bus</text>
      <line class="ln" x1="194" y1="288" x2="250" y2="288" marker-end="url(#ah1)"/>
      <text class="m" x="222" y="281" text-anchor="middle">done</text>

      <rect class="box ppu" x="460" y="40" width="170" height="124" rx="5"/>
      <text class="b ppu-t" x="545" y="64" text-anchor="middle">OQ-PPU</text>
      <text class="d" x="545" y="84" text-anchor="middle">tiles, attributes, 32 sprites</text>
      <text class="d" x="545" y="102" text-anchor="middle">4 palette banks</text>
      <text class="md" x="545" y="120" text-anchor="middle">$8000–$801F</text>
      <line class="ln" x1="380" y1="76" x2="460" y2="76" marker-start="url(#ah1)" marker-end="url(#ah1)"/>
      <text class="m" x="420" y="69" text-anchor="middle">regs</text>
      <line class="ln" x1="460" y1="112" x2="380" y2="112" marker-end="url(#ah1)"/>
      <text class="m" x="420" y="105" text-anchor="middle">irq</text>
      <line class="ln" x1="460" y1="146" x2="380" y2="146" marker-end="url(#ah1)"/>
      <text class="md" x="420" y="139" text-anchor="middle">VRAM reads</text>

      <rect class="box psg" x="460" y="186" width="170" height="74" rx="5"/>
      <text class="b" x="545" y="210" text-anchor="middle" style="fill:var(--psg-s)">OQ-PSG</text>
      <text class="d" x="545" y="230" text-anchor="middle">2 pulse, wave, noise</text>
      <text class="md" x="545" y="248" text-anchor="middle">$8020–$803F</text>
      <line class="ln" x1="380" y1="223" x2="460" y2="223" marker-start="url(#ah1)" marker-end="url(#ah1)"/>
      <text class="m" x="420" y="216" text-anchor="middle">regs</text>

      <rect class="box io" x="460" y="282" width="170" height="84" rx="5"/>
      <text class="b" x="545" y="306" text-anchor="middle" style="fill:var(--io-s)">OQ-IO</text>
      <text class="d" x="545" y="326" text-anchor="middle">two pads, link port</text>
      <text class="md" x="545" y="344" text-anchor="middle">$8040–$806F</text>
      <line class="ln" x1="380" y1="316" x2="460" y2="316" marker-start="url(#ah1)" marker-end="url(#ah1)"/>
      <text class="m" x="420" y="309" text-anchor="middle">regs</text>
      <line class="ln" x1="460" y1="346" x2="380" y2="346" marker-end="url(#ah1)"/>
      <text class="m" x="420" y="339" text-anchor="middle">irq</text>

      <rect class="box sys" x="460" y="388" width="170" height="96" rx="5"/>
      <text class="b sys-t" x="545" y="412" text-anchor="middle">SYS · timer · MUL</text>
      <text class="d" x="545" y="432" text-anchor="middle">ID, IRQ cause, 16-bit timer,</text>
      <text class="d" x="545" y="450" text-anchor="middle">8×8 multiply, accumulator</text>
      <text class="md" x="545" y="468" text-anchor="middle">$8080–$80AF</text>
      <line class="ln" x1="380" y1="418" x2="460" y2="418" marker-start="url(#ah1)" marker-end="url(#ah1)"/>
      <text class="m" x="420" y="411" text-anchor="middle">regs</text>
      <line class="ln" x1="460" y1="452" x2="380" y2="452" marker-end="url(#ah1)"/>
      <text class="m" x="420" y="445" text-anchor="middle">irq</text>

      <line class="ln" x1="630" y1="92" x2="730" y2="92" marker-end="url(#ah1)"/>
      <text class="m" x="742" y="88">hsync, vsync, blank_n</text>
      <text class="m" x="742" y="106">pix_out[5:0]  RGB222</text>
      <line class="ln" x1="630" y1="223" x2="730" y2="223" marker-end="url(#ah1)"/>
      <text class="m" x="742" y="219">pwm_out</text>
      <text class="d" x="742" y="236">1-bit delta-sigma</text>
      <line class="ln" x1="630" y1="316" x2="730" y2="316" marker-start="url(#ah1)" marker-end="url(#ah1)"/>
      <text class="m" x="742" y="304">pad_clk, pad_data,</text>
      <text class="m" x="742" y="320">pad_data2</text>
      <text class="m" x="742" y="338">link_tx, link_rx, link_clk</text>

      <line class="ln" x1="315" y1="470" x2="315" y2="550" marker-start="url(#ah1)" marker-end="url(#ah1)"/>
      <text class="m" x="327" y="532">mem_addr[15:0]  mem_wdata  mem_we  mem_en  → board</text>
      <path class="ln" d="M150 562 H790 M150 562 V586 M470 562 V586 M790 562 V586" marker-end="none"/>

      <rect class="box mem" x="50" y="586" width="200" height="56" rx="5"/>
      <text class="b" x="150" y="610" text-anchor="middle">RAM, 32 KB</text>
      <text class="md" x="150" y="628" text-anchor="middle">$0000–$7FFF</text>
      <rect class="box brd" x="290" y="586" width="360" height="72" rx="5"/>
      <text class="b brd-t" x="470" y="608" text-anchor="middle">Board mapper, regs $FFE0–$FFEF</text>
      <text class="md" x="470" y="626" text-anchor="middle">slot A $8100–$9FFF · slot B $A000–$BFFF</text>
      <text class="d" x="470" y="645" text-anchor="middle">board ROM, side card, top card, device RAM, clock chip</text>
      <rect class="box mem" x="690" y="586" width="200" height="56" rx="5"/>
      <text class="b" x="790" y="610" text-anchor="middle">System ROM, 16 KB</text>
      <text class="md" x="790" y="628" text-anchor="middle">$C000–$FFFF</text>
      <text class="d" x="470" y="688" text-anchor="middle">mem_rdata comes back from here; the mapper answers its own register block in place of the ROM</text>
    </svg>
    </div>
    <figcaption>The CPU and DMA are the only bus masters. The PPU (VBlank, LYC), the DMA, the link and the timer all raise one merged IRQ line, and <code>SYS_IRQ_CAUSE</code> remembers which. Writes to anything outside the MMIO page appear on <code>mem_we</code>, which is how the board mapper hears its registers and how writable cards and device RAM take writes in the window.</figcaption>
  </figure>
</section>

<section>
  <h2>Where everything lives</h2>
  <p class="lede">A 16-bit address space. RAM is the memory the program uses freely, and the PPU reads its tiles, map, attributes and sprites from it (or from the window and system ROM), so video memory is just memory.</p>
  <figure>
    <div class="fig">
    <svg viewBox="0 0 940 600" role="img" aria-label="Memory map: RAM $0000 to $7FFF, a 256-byte MMIO page at $8000, the window $8100 to $BFFF in two 8 KB slots, system ROM $C000 to $FFFF with the board mapper registers at $FFE0, and the MMIO page enlarged into PPU, PSG, pad and link, DMA, SYS, timer and multiplier ranges.">
      <rect class="box mem" x="70" y="30" width="150" height="250" />
      <text class="b" x="145" y="150" text-anchor="middle">RAM</text>
      <text class="d" x="145" y="170" text-anchor="middle">32 KB, on the bus</text>
      <rect class="box io" x="70" y="280" width="150" height="14"/>
      <rect class="box brd" x="70" y="294" width="150" height="60"/>
      <text class="b" x="145" y="322" text-anchor="middle">Slot A</text>
      <text class="d" x="145" y="340" text-anchor="middle">code, 8 KB page</text>
      <rect class="box brd" x="70" y="354" width="150" height="60"/>
      <text class="b" x="145" y="382" text-anchor="middle">Slot B</text>
      <text class="d" x="145" y="400" text-anchor="middle">data and art</text>
      <rect class="box mem" x="70" y="414" width="150" height="125"/>
      <text class="b" x="145" y="470" text-anchor="middle">System ROM</text>
      <text class="d" x="145" y="490" text-anchor="middle">16 KB</text>
      <g class="md" text-anchor="end">
        <text x="62" y="34">$0000</text><text x="62" y="284">$8000</text><text x="62" y="358">$A000</text><text x="62" y="418">$C000</text><text x="62" y="543">$FFFF</text>
      </g>
      <line class="ln thin" x1="220" y1="30" x2="250" y2="30"/>
      <line class="ln thin" x1="220" y1="64" x2="250" y2="64"/>
      <line class="ln thin" x1="220" y1="100" x2="250" y2="100"/>
      <text class="m" x="258" y="34">$0000–$00FF</text><text class="d" x="364" y="34">zero page, reached by LDZ and STZ</text>
      <text class="m" x="258" y="68">$0100–$01FF</text><text class="d" x="364" y="68">stack, R7 is SP, resets to $FF</text>
      <text class="m" x="258" y="104">$0200–$7FFF</text><text class="d" x="364" y="104">free RAM: tiles, maps, OAM, code, data</text>

      <text class="m" x="258" y="328">$8100–$9FFF</text><text class="d" x="364" y="328">slot A, bytes $0100–$1FFF of its page</text>
      <text class="m" x="258" y="388">$A000–$BFFF</text><text class="d" x="364" y="388">slot B, a whole 8 KB page</text>
      <text class="m" x="258" y="472">$C000–$FFFF</text><text class="d" x="364" y="472">reset starts at $C000</text>
      <text class="d" x="364" y="490">$FFE0–$FFEF board mapper registers</text>
      <text class="d" x="364" y="508">$FFFE–$FFFF hold the IRQ vector</text>
      <line class="ln thin" x1="220" y1="328" x2="250" y2="328"/><line class="ln thin" x1="220" y1="388" x2="250" y2="388"/><line class="ln thin" x1="220" y1="472" x2="250" y2="472"/>

      <text class="m" x="258" y="290" style="fill:var(--io-s)">$8000–$80FF</text><text class="d" x="364" y="290">MMIO, inside the chip</text>

      <text class="d" x="620" y="122">The MMIO page, enlarged</text>
      <rect x="620" y="130" width="300" height="280" rx="6" fill="var(--panel)" stroke="var(--line)" stroke-width="1.2"/>
      <g>
        <rect class="box ppu" x="632" y="140" width="276" height="26" rx="3"/>
        <text class="m" x="642" y="157">$8000–$801F</text><text x="738" y="157">PPU  (palette at $8010)</text>
        <rect class="box psg" x="632" y="170" width="276" height="26" rx="3"/>
        <text class="m" x="642" y="187">$8020–$803F</text><text x="738" y="187">PSG  (wave RAM at $8030)</text>
        <rect class="box io" x="632" y="200" width="276" height="26" rx="3"/>
        <text class="m" x="642" y="217">$8040–$806F</text><text x="738" y="217">Pads and link</text>
        <rect class="box dma" x="632" y="230" width="276" height="26" rx="3"/>
        <text class="m" x="642" y="247">$8070–$807F</text><text x="738" y="247">DMA</text>
        <rect class="box sys" x="632" y="260" width="276" height="26" rx="3"/>
        <text class="m" x="642" y="277">$8080–$808F</text><text x="738" y="277">SYS  (ID, caps, IRQ cause)</text>
        <rect class="box sys" x="632" y="290" width="276" height="26" rx="3"/>
        <text class="m" x="642" y="307">$8090–$809F</text><text x="738" y="307">Timer</text>
        <rect class="box sys" x="632" y="320" width="276" height="26" rx="3"/>
        <text class="m" x="642" y="337">$80A0–$80AF</text><text x="738" y="337">Multiplier</text>
        <rect x="632" y="350" width="276" height="48" rx="3" fill="none" stroke="var(--line)" stroke-dasharray="4 4"/>
        <text class="m" x="642" y="378">$80B0–$80FF</text><text class="d" x="738" y="378">unassigned, reads 0</text>
      </g>
    </svg>
    </div>
    <figcaption>The MMIO page and the slots are drawn out of scale so they can be seen. Addresses $8000–$80FF never reach the board, so a card cannot answer to them; that is why slot A shows its page from byte $0100. The first 256 bytes of every page are its page tag (headers), and the mapper's SHADOW bit shows slot A's tag at $8100–$81FF.</figcaption>
  </figure>
</section>

<section>
  <h2>Registers by block</h2>
  <p class="lede">{n_regs} registers, generated from the spec. In OWFC and OWSC they are available as constants through <span class="mono">asm/oq85_mmio.inc</span>. Unused addresses in the page read 0 and ignore writes.</p>
  <div class="tbl"><table>
    <tr><th>Block</th><th>Name</th><th>Address</th><th>Access</th><th>What it holds</th></tr>
{register_rows()}
  </table></div>
  <p class="lede" style="margin-top:12px">Access: RW read and write, RO read only, RW1C write 1 to clear a flag. Bits in [brackets]; bits not named are reserved: they read 0 and software writes 0.</p>
</section>

<section>
  <h2>Who owns the bus, and when</h2>
  <p class="lede">One system cycle is four bus-clock sub-ticks. The CPU or DMA gets the first two, the PPU the last two. That is why the PPU can fetch video memory every cycle without ever stealing a CPU slot.</p>
  <figure>
    <div class="fig">
    <svg viewBox="0 0 940 330" role="img" aria-label="One system cycle split into four sub-ticks: CPU or DMA owns sub-ticks 0 and 1, the PPU owns 2 and 3, a write strobe is high in sub-tick 1, read data is latched at the end of sub-tick 1, and all blocks advance at the cycle edge.">
      <defs><marker id="ah3" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>
      <g class="grid"><line x1="170" y1="40" x2="170" y2="250"/><line x1="350" y1="40" x2="350" y2="250"/><line x1="530" y1="40" x2="530" y2="250"/><line x1="710" y1="40" x2="710" y2="250"/><line x1="890" y1="40" x2="890" y2="250"/></g>
      <g class="m" text-anchor="middle"><text x="260" y="32">sub 0</text><text x="440" y="32">sub 1</text><text x="620" y="32">sub 2</text><text x="800" y="32">sub 3</text></g>
      <text class="d" x="16" y="82">bus owner</text>
      <rect class="box cpu" x="170" y="62" width="360" height="40" rx="3"/><text x="350" y="87" text-anchor="middle">CPU, or the DMA when it holds the bus</text>
      <rect class="box ppu" x="530" y="62" width="360" height="40" rx="3"/><text x="710" y="87" text-anchor="middle">PPU video fetch</text>

      <text class="d" x="16" y="152">read</text>
      <rect x="170" y="132" width="360" height="30" rx="3" fill="none" stroke="currentColor" stroke-width="1.2" stroke-dasharray="4 4"/>
      <text class="md" x="350" y="152" text-anchor="middle">address on the bus, memory answers</text>
      <line class="ln" x1="530" y1="124" x2="530" y2="170"/><text class="m" x="538" y="122">data latched here</text>

      <text class="d" x="16" y="212">write</text>
      <rect class="box cpu" x="350" y="196" width="180" height="30" rx="3"/>
      <text class="m" x="440" y="216" text-anchor="middle">mem_we high</text>
      <text class="md" x="170" y="216">address and data set up</text>
      <text class="md" x="545" y="216">write lands at this edge</text>

      <text class="d" x="16" y="272">cycle edge</text>
      <text class="md" x="170" y="274">CPU, DMA, PPU, pads, link and timer all advance on the edge at the end of sub 3</text>
      <text class="md" x="170" y="292">a read in a cycle sees memory as the previous cycle left it (read before write)</text>
    </svg>
    </div>
    <figcaption>One sub-tick is one bus clock, 31.25 ns. Memory, including the board mapper's address path, has two sub-ticks to answer: 62.5 ns from address to latched data. A mapper register write takes effect at the end of sub 1, so the PPU's fetch in the same cycle already sees the new page. When the DMA runs it owns sub-ticks 0 and 1 and the CPU is held; the CPU's write strobe is gated so a held write is not repeated.</figcaption>
  </figure>
</section>

<section>
  <h2>The CPU: OQ-CORE8</h2>
  <p class="lede">An 8-bit load/store design with fixed {a["instruction_bits"]}-bit instructions, {a["endianness"]}-endian. Memory is touched only by load and store instructions, so everything else is register to register.</p>
  <div class="two">
    <div>
      <div class="tag">Instruction word</div>
      <div class="word"><div style="flex:5">op<small>bits 15–11</small></div><div style="flex:3">rd<small>10–8</small></div><div style="flex:8">operand<small>7–0, register, immediate, offset or branch</small></div></div>
      <div class="tag">Registers</div>
      <ul class="plain">
        <li><span class="mono">R0–R7</span>, 8 bits each</li>
        <li>Pointer pairs: <span class="mono">P0 = R0:R1</span>, <span class="mono">P1 = R2:R3</span>, <span class="mono">P2 = R4:R5</span>. A fourth pointer id is reserved and reads $0000.</li>
        <li><span class="mono">R7</span> is the stack pointer; the stack is page $0100 and SP resets to $FF</li>
        <li>Flags: <span class="mono">Z C N V I</span></li>
      </ul>
    </div>
    <div>
      <div class="tag">Branch conditions</div>
      <ul class="chips">{chips(branches)}</ul>
      <div class="tag" style="margin-top:16px">System operations</div>
      <ul class="chips">{chips(subops)}</ul>
      <p style="margin:14px 0 0;color:var(--muted);font-size:13.5px">Most instructions take 3 cycles. LDZ, LD, LDI_P, POP and CALL take 4, RET 5, RETI 6. Interrupt entry takes {SPEC["irq_entry_cycles"]}. Multiplying and shifting a product back to a byte is done by the multiplier block, not by instructions.</p>
    </div>
  </div>
  <div class="tbl" style="margin-top:20px"><table>
    <tr><th>Op</th><th>Mnemonic</th><th>Does</th><th>Operands</th><th class="n">Cycles</th><th>Flags set</th></tr>
{opcode_rows()}
  </table></div>
</section>

<section>
  <h2>How a pixel is made</h2>
  <p class="lede">The PPU renders one dot per system cycle. The background is fetched a tile ahead (map byte, attribute byte, then four bytes of the tile row); sprites for the next line are picked during the horizontal blank.</p>
  <figure>
    <div class="fig">
    <svg viewBox="0 0 940 380" role="img" aria-label="Pixel pipeline: tile map with attributes, tile row fetch and pixel buffers on the background lane; OAM, HBlank scan and sprite line buffer on the sprite lane; both feed a compositor, then four palette banks, then pix_out.">
      <defs><marker id="ah4" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>
      <rect class="box mem" x="16" y="110" width="110" height="140" rx="5"/>
      <text class="b" x="71" y="160" text-anchor="middle">Memory</text>
      <text class="d" x="71" y="180" text-anchor="middle">RAM, window</text>
      <text class="d" x="71" y="196" text-anchor="middle">or system ROM</text>
      <text class="d" x="16" y="44">Background, every line</text>
      <text class="d" x="16" y="352">Sprites, picked in HBlank</text>

      <rect class="box ppu" x="160" y="60" width="130" height="64" rx="5"/><text class="b" x="225" y="86" text-anchor="middle">Map + attributes</text><text class="d" x="225" y="106" text-anchor="middle">64×32, 1 B each</text>
      <rect class="box ppu" x="330" y="60" width="130" height="64" rx="5"/><text class="b" x="395" y="86" text-anchor="middle">Tile row fetch</text><text class="d" x="395" y="106" text-anchor="middle">4 B per row, flips</text>
      <rect class="box ppu" x="500" y="60" width="130" height="64" rx="5"/><text class="b" x="565" y="86" text-anchor="middle">Pixel buffers</text><text class="d" x="565" y="106" text-anchor="middle">current + next 8 px</text>
      <line class="ln" x1="290" y1="92" x2="330" y2="92" marker-end="url(#ah4)"/><line class="ln" x1="460" y1="92" x2="500" y2="92" marker-end="url(#ah4)"/>
      <text class="md" x="395" y="144" text-anchor="middle">512 tiles · scroll: SCX (9 bits), SCY</text>

      <rect class="box ppu" x="160" y="236" width="130" height="64" rx="5"/><text class="b" x="225" y="262" text-anchor="middle">OAM</text><text class="d" x="225" y="282" text-anchor="middle">32 × 4 bytes</text>
      <rect class="box ppu" x="330" y="236" width="130" height="64" rx="5"/><text class="b" x="395" y="262" text-anchor="middle">HBlank scan</text><text class="d" x="395" y="282" text-anchor="middle">first 8 on the line</text>
      <rect class="box ppu" x="500" y="236" width="130" height="64" rx="5"/><text class="b" x="565" y="262" text-anchor="middle">Line buffer</text><text class="d" x="565" y="282" text-anchor="middle">8 sprite rows</text>
      <line class="ln" x1="290" y1="268" x2="330" y2="268" marker-end="url(#ah4)"/><line class="ln" x1="460" y1="268" x2="500" y2="268" marker-end="url(#ah4)"/>
      <text class="md" x="395" y="320" text-anchor="middle">more than 8: overflow flag + PPU_OVF_LY</text>
      <text class="md" x="395" y="336" text-anchor="middle">X and Y wrap: sprites slide off every edge</text>

      <line class="ln thin" x1="126" y1="150" x2="160" y2="100" marker-end="url(#ah4)"/><line class="ln thin" x1="126" y1="210" x2="160" y2="262" marker-end="url(#ah4)"/>

      <rect class="box ppu" x="680" y="132" width="130" height="116" rx="5"/>
      <text class="b" x="745" y="158" text-anchor="middle">Compositor</text><text class="d" x="745" y="178" text-anchor="middle">OAM slot 0 wins</text><text class="d" x="745" y="196" text-anchor="middle">sprite bit 7: behind BG</text><text class="d" x="745" y="214" text-anchor="middle">tile bit 7: BG in front</text><text class="d" x="745" y="232" text-anchor="middle">bank + 4-bit index</text>
      <line class="ln" x1="630" y1="92" x2="680" y2="160" marker-end="url(#ah4)"/><line class="ln" x1="630" y1="268" x2="680" y2="220" marker-end="url(#ah4)"/>

      <rect class="box ppu" x="836" y="132" width="92" height="116" rx="5"/>
      <text class="b" x="882" y="160" text-anchor="middle">Palette</text><text class="d" x="882" y="180" text-anchor="middle">4 banks</text><text class="d" x="882" y="198" text-anchor="middle">× 16 × 6 bit</text><text class="md" x="882" y="216" text-anchor="middle">$8010</text>
      <line class="ln" x1="810" y1="190" x2="836" y2="190" marker-end="url(#ah4)"/>
      <line class="ln" x1="882" y1="248" x2="882" y2="286" marker-end="url(#ah4)"/>
      <text class="m" x="882" y="304" text-anchor="middle">pix_out[5:0]</text>
    </svg>
    </div>
    <figcaption>Background and sprites meet in the compositor, which sends a palette bank and a 4-bit color index to the palette; the palette answers with 6 bits, two per color channel. Index 0 of a sprite is transparent; index 0 of the background shows color 0 of its tile's bank. With <code>PPU_CTRL2</code> bit 0 off there are no attributes: bank 0, no flips, tiles 0–255, and the same timing as before.</figcaption>
  </figure>
</section>

<section>
  <h2>How an interrupt goes</h2>
  <p class="lede">There is one IRQ line and one vector. <span class="mono">SYS_IRQ_CAUSE</span> says who raised it; each block's own flag says the rest.</p>
  <div class="two">
    <div>
      <div class="tag">Sources, OR-ed together</div>
      <ul class="plain">
        <li>PPU VBlank (enable: <span class="mono">PPU_CTRL</span> bit 6)</li>
        <li>PPU LY = LYC (<span class="mono">PPU_CTRL</span> bit 5), at the start of the line or, with <span class="mono">PPU_CTRL2</span> bit 1, at its blank</li>
        <li>DMA finished (<span class="mono">DMA_CTRL</span> bit 2)</li>
        <li>Link byte finished (<span class="mono">LINK_CTRL</span> bit 5)</li>
        <li>Timer expired (<span class="mono">TIMER_CTRL</span> bit 6)</li>
      </ul>
      <p style="margin:12px 0 0;color:var(--muted);font-size:13.5px">Each source is a one-clock pulse. The board has no interrupt line: card changes and the clock chip are read from the mapper in the VBlank handler.</p>
    </div>
    <div>
      <div class="tag">Sequence</div>
      <ol class="steps">
        <li>A source pulses. The CPU holds it as pending, on any sub-tick, and <span class="mono">SYS_IRQ_CAUSE</span> sets its bit.</li>
        <li>At the next instruction boundary, if the I flag is set, the CPU takes it. Entry takes {SPEC["irq_entry_cycles"]} cycles: it pushes PC high, PC low, then flags, and jumps through <span class="mono">${int(a["irq_vector"], 16):04X}</span>. A pulse that lands on the entry clock itself stays pending for next time.</li>
        <li>The handler reads <span class="mono">SYS_IRQ_CAUSE</span>, serves each source and writes 1 to the bits it served (RW1C).</li>
        <li><span class="mono">RETI</span> (6 cycles) pops flags and PC and resumes.</li>
      </ol>
      <p style="margin:12px 0 0;color:var(--muted);font-size:13.5px"><span class="mono">WAI</span> sleeps until any IRQ is pending, even with I clear, and serves it only if I is set. <span class="mono">HLT</span> stops the CPU for good.</p>
    </div>
  </div>
</section>

<section>
  <h2>On the board: mapper, cards and clock</h2>
  <p class="lede">Not part of the chip, but every Pocket 85 and Station 85 board has it (Platform Contract v0). The mapper fills the two window slots from one of four sources: the board ROM, the side slot's memory card, the top slot's cart (Station only) or device RAM. Addresses are base × 16 KB + page × 8 KB, and a missing card reads $FF.</p>
  <div class="tbl"><table>
    <tr><th>Address</th><th>Name</th><th>Access</th><th>What it holds</th></tr>
{mapper_rows()}
  </table></div>
  <p class="lede" style="margin-top:12px">At reset both slots show the board ROM: page 0 in slot A, page 1 in slot B. A program switches its own code page with a <span class="mono">call_bank</span> routine in system ROM (47 cycles there and back). The link port carries the contract's open frame protocol to controllers and other machines at about 35 KB/s.</p>
</section>

<section>
  <h2>Where each part lives in the repo</h2>
  <div class="tbl"><table>
    <tr><th>Part</th><th>File</th><th>Checked by</th></tr>
    <tr><td>Numbers, opcodes, register names</td><td class="mono">spec/oq85_spec.json</td><td>generates the RTL headers, assembler tables, emulator constants and this page's tables</td></tr>
    <tr><td>CPU</td><td class="mono">rtl/oq_core8.sv</td><td>186 checks, run at full speed and at one clock enable in four</td></tr>
    <tr><td>PPU</td><td class="mono">rtl/oq_ppu.sv</td><td>golden frame, hardware demo (48 frames), Ten 85 on the RTL, parity ROMs 06–08, 11, 18, 19, 22</td></tr>
    <tr><td>PSG</td><td class="mono">rtl/oq_psg.sv</td><td>peripheral tests and the audio hash in every parity trace</td></tr>
    <tr><td>DMA</td><td class="mono">rtl/oq_dma.sv</td><td>peripheral tests and parity ROM 05</td></tr>
    <tr><td>Pads and link</td><td class="mono">rtl/oq_io_link.sv</td><td>parity ROMs 09, 10; two chips on one cable (<span class="mono">tests/test_link.py</span>)</td></tr>
    <tr><td>SYS, timer, multiplier</td><td class="mono">rtl/oq_sys.sv, oq_timer.sv, oq_mul.sv</td><td>parity ROMs 14, 15, 16; <span class="mono">tests/test_rev3.py</span>; the PopPol kernels</td></tr>
    <tr><td>Bus, decode, timing</td><td class="mono">rtl/oq_top.sv</td><td>full-chip tests</td></tr>
    <tr><td>Board mapper and clock chip</td><td class="mono">rtl/board/</td><td>parity ROMs 23–25 and <span class="mono">tests/test_board.py</span></td></tr>
    <tr><td>Emulator</td><td class="mono">emu/oq85_emu.py, oq85_board.py</td><td>cycle-by-cycle trace identical to the RTL on 34 ROMs</td></tr>
    <tr><td>Assembler OWFC</td><td class="mono">asm/owfc.py</td><td>toolchain unit tests</td></tr>
    <tr><td>Compiler OWSC</td><td class="mono">lang/owsc.py</td><td>toolchain unit tests</td></tr>
  </table></div>
</section>

<footer>Status: REV3 frozen on 2026-12-06 (decisions 1–38 in <span class="mono">docs/DECISIONS.md</span>, audit in <span class="mono">docs/history/REV3_FREEZE_AUDIT.md</span>). RTL and emulator agree on every parity ROM. Next for the chip: Phase 5, real synthesis, timing and the pin ring.</footer>
</main>
"""


EXTRA_CSS = """svg .sys { fill: rgba(31,120,150,.11); stroke: #1f7896; } .sys-t { fill: #1f7896 !important; }
svg .brd { fill: rgba(120,110,40,.10); stroke: #8a7a1e; } .brd-t { fill: #8a7a1e !important; }
.blk-SYS .dot { background: #1f7896; }
tr[class^="blk-"] td:first-child { white-space: nowrap; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) svg .sys { fill: rgba(90,190,220,.13); stroke: #5abedc; } :root:not([data-theme="light"]) .sys-t { fill: #5abedc !important; } :root:not([data-theme="light"]) svg .brd { fill: rgba(220,200,90,.12); stroke: #dcc85a; } :root:not([data-theme="light"]) .brd-t { fill: #dcc85a !important; } :root:not([data-theme="light"]) .blk-SYS .dot { background: #5abedc; } }
"""
CSS_MARK = "/* REV3 colors: SYS block and board */"


def build() -> str:
    old = PAGE.read_text()
    head, sep, _ = old.partition("<main>")
    if not sep:
        sys.exit("gen_soc_map: no <main> in the page")
    if CSS_MARK in head:                       # drop the block this script added last time, then add it again
        i = head.index(CSS_MARK)
        head = head[:i] + head[head.index("</style>", i):]
    head = head.replace("</style>\n\n", f"{CSS_MARK}\n{EXTRA_CSS}</style>\n\n", 1)
    return head + body() + "\n</body></html>\n"


def main() -> None:
    new = build()
    if "--check" in sys.argv[1:]:
        if PAGE.read_text() != new:
            print("SoC map page is out of date: run python3 tools/gen_soc_map.py")
            sys.exit(1)
        print(f"SoC map page matches the spec ({SPEC['spec_version']}, {len(SPEC['mmio'])} registers)")
        return
    PAGE.write_text(new)
    print(f"wrote {PAGE.name}")


if __name__ == "__main__":
    main()
