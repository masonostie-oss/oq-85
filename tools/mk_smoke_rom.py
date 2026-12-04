#!/usr/bin/env python3
"""Build sim/smoke_rom.hex, a 16 KB system-ROM image ($C000-$FFFF), straight from spec/oq85_spec.json.
No dependency on owfc.py. Run from the repo root:  python3 tools/mk_smoke_rom.py

The ROM shows a 400x200 test card (colour bars, a text logo, a circle, a line, a frame) made from 4bpp tiles.
The card is drawn here in Python from the picture definition, cut into unique tiles and a 64x32 map; the testbench
renders the expected frame again from the ROM bytes and compares it with what the PPU puts on pix_out.
It also writes sim/golden_station.ppm (the picture a human should see) and sim/smoke_layout.svh (addresses).

What the ROM does:
  1. DMA copy  palette table (16 entries) -> PPU palette registers ($8010)   (DMA writing MMIO)
  2. DMA copy  16-byte table              -> RAM $3000                       (DMA copy check)
  3. DMA copy  tile data                  -> RAM $0200 (tile base)
  4. DMA copy  64x32 tile map             -> RAM $2400 (map base)
  5. DMA fill  RAM $3100..$31FF with 1, DMA-done IRQ enabled                 (DMA fill + IRQ)
  6. Program PPU base registers, start PSG pulse 1 at ~440 Hz, enable the PPU with VBlank IRQ
  7. SEI, then WAI forever; the IRQ handler counts VBlank IRQs in $0010 and other IRQs in $0011;
     the main loop copies PAD_STATE to $0012.
"""
import json, pathlib, sys

root = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent
spec = json.load(open(root / "spec" / "oq85_spec.json"))
OP = {o["mnem"]: int(o["op"], 16) for o in spec["opcodes"]}
SYS = {x["mnem"]: x["sub"] for x in spec["sys_subops"]}
BR = spec["branches"]

class Asm:
    def __init__(self, org): self.org, self.items, self.labels = org, [], {}
    def here(self): return self.org + 2 * len([i for i in self.items if i[0] != "label"])
    def label(self, n): self.labels[n] = self.here()
    def op(self, m, rd=0, lo=0): self.items.append(("op", m, rd, lo))
    def br(self, cond, lab): self.items.append(("br", cond, lab))
    def ldi(self, rd, v):      self.op("LDI", rd, v & 0xFF)
    def st(self, rd, pid, o):  assert 0 <= o < 64; self.op("ST", rd, (pid << 6) | o)
    def ld(self, rd, pid, o):  assert 0 <= o < 64; self.op("LD", rd, (pid << 6) | o)
    def ldz(self, rd, a):      self.op("LDZ", rd, a)
    def stz(self, rd, a):      self.op("STZ", rd, a)
    def addi(self, rd, v):     self.op("ADDI", rd, v)
    def andi(self, rd, v):     self.op("ANDI", rd, v)
    def sys(self, m):          self.op("SYS", 0, SYS[m])
    def bytes(self):
        out, pc = bytearray(), self.org
        for it in self.items:
            if it[0] == "op":
                _, m, rd, lo = it
                out += bytes([lo & 0xFF, (OP[m] << 3) | rd])
            elif it[0] == "br":
                _, cond, lab = it
                off = self.labels[lab] - (pc + 2)
                assert -128 <= off <= 127, (lab, off)
                out += bytes([off & 0xFF, (OP["BR"] << 3) | BR[cond]])
            pc += 2
        return bytes(out)


FONT = {  # 5x7 glyphs, row strings
 "O": ["01110","10001","10001","10001","10001","10001","01110"],
 "Q": ["01110","10001","10001","10001","10101","10010","01101"],
 "8": ["01110","10001","10001","01110","10001","10001","01110"],
 "5": ["11111","10000","11110","00001","00001","10001","01110"],
 " ": ["00000"] * 7,
}
PALETTE_RGB = [(0,0,0),(0,0,2),(2,0,0),(2,0,2),(0,2,0),(0,2,2),(2,2,0),(2,2,2),
               (1,1,1),(0,0,3),(3,0,0),(3,0,3),(0,3,0),(0,3,3),(3,3,0),(3,3,3)]

def make_card():
    W, H = 400, 200
    img = [[1] * W for _ in range(H)]
    for y in range(H):                                   # 8 px frame
        for x in range(W):
            if x < 8 or x >= W - 8 or y < 8 or y >= H - 8: img[y][x] = 7
    for k in range(16):                                  # 16 colour bars, 24 px wide, y 16..47
        for y in range(16, 48):
            for x in range(8 + 24 * k, 32 + 24 * k): img[y][x] = k
    x0, y0 = 144, 80                                     # "OQ 85" at 4x scale
    for ci, ch in enumerate("OQ 85"):
        for gy, row in enumerate(FONT[ch]):
            for gx, bit in enumerate(row):
                if bit == "1":
                    for dy in range(4):
                        for dx in range(4):
                            img[y0 + gy * 4 + dy][x0 + ci * 24 + gx * 4 + dx] = 14
    cx, cy, r = 100, 150, 36                             # circle with outline
    for y in range(H):
        for x in range(W):
            d2 = (x - cx) ** 2 + (y - cy) ** 2
            if d2 <= r * r: img[y][x] = 15 if d2 > (r - 3) ** 2 else 12
    for i in range(160):                                 # diagonal line
        x, y = 200 + i, 120 + (i * 70) // 160
        for t in (0, 1): img[y + t][x] = 10
    for by in range(2):                                  # checker block, tile aligned
        for bx in range(4):
            col = 5 if (bx + by) & 1 else 13
            for y in range(160 + by * 16, 176 + by * 16):
                for x in range(296 + bx * 16, 312 + bx * 16): img[y][x] = col
    pal = [(r << 4) | (g << 2) | b for r, g, b in PALETTE_RGB]
    return img, pal

def cut_tiles(img):
    uniq, tmap, data = {}, [], []
    for ty in range(32):
        for tx in range(64):
            rows = []
            for y in range(8):
                yy = ty * 8 + y
                rows.append([img[yy][tx * 8 + x] if (yy < 200 and tx < 50) else 1 for x in range(8)])
            key = tuple(map(tuple, rows))
            if key not in uniq:
                uniq[key] = len(uniq); data.append(key)
            tmap.append(uniq[key])
    assert len(data) <= 256, len(data)
    tiles = []
    for key in data:
        tb = bytearray()
        for row in key:
            for x in range(0, 8, 2): tb.append((row[x] << 4) | row[x + 1])
        tiles.append(bytes(tb))
    return tiles, bytes(tmap)

P0, P1 = 0, 1            # P0 = R0:R1 = $8000   P1 = R2:R3 = $8040
a = Asm(0xC000)
a.ldi(0, 0x80); a.ldi(1, 0x00); a.ldi(2, 0x80); a.ldi(3, 0x40)

def dma(src, dst, ln, ctrl):
    for off, v in ((0x30, src & 255), (0x31, src >> 8), (0x32, dst & 255), (0x33, dst >> 8),
                   (0x34, ln & 255), (0x35, ln >> 8), (0x36, ctrl)):
        a.ldi(6, v); a.st(6, P1, off)           # $8070 + n  =  P1 + $30 + n

PAL_TBL, DATA_TBL, TILE_TBL, MAP_TBL = 0xC280, 0xC290, 0xC400, None
img, pal = make_card()
tiles, tmap = cut_tiles(img)
MAP_TBL = TILE_TBL + 32 * len(tiles)
dma(PAL_TBL,  0x8010, 16,                 0x81)    # start | enable, copy
dma(DATA_TBL, 0x3000, 16,                 0x81)
dma(TILE_TBL, 0x0200, 32 * len(tiles),    0x81)
dma(MAP_TBL,  0x2400, 2048,               0x81)
dma(0x0001,   0x3100, 0x0100,             0x87)    # start | irq | fill | enable   (fill value = SRC_L = 1)

for off, v in ((6, 0x02), (7, 0x24), (8, 0x2C)):   # TILE_HI, MAP_HI, OAM_HI
    a.ldi(6, v); a.st(6, P0, off)
for off, v in ((0x2F, 0xF1), (0x22, 0xF0), (0x20, 0x6F), (0x21, 0xC4)):   # PSG: P1 ~440 Hz
    a.ldi(6, v); a.st(6, P0, off)
a.ldi(6, 0xC4); a.st(6, P0, 0)                  # PPU_CTRL = display | VBlank IRQ | BG
a.sys("SEI")
a.label("loop")
a.sys("WAI")
a.ld(6, P1, 0)                                  # PAD_STATE
a.stz(6, 0x12)
a.br("BRA", "loop")

h = Asm(0xC100)                                 # IRQ handler (P0 = $8000 still valid)
h.ld(4, P0, 1)                                  # PPU_STAT
h.andi(4, 0x02)                                 # VBlank flag
h.br("BEQ", "other")
h.ldi(5, 0x02); h.st(5, P0, 1)                  # write-1-to-clear
h.ldz(4, 0x10); h.addi(4, 1); h.stz(4, 0x10)
h.sys("RETI")
h.label("other")
h.ldz(4, 0x11); h.addi(4, 1); h.stz(4, 0x11)
h.sys("RETI")

rom = bytearray([0xFF] * 0x4000)
def put(addr, data): rom[addr - 0xC000: addr - 0xC000 + len(data)] = data
put(0xC000, a.bytes()); put(0xC100, h.bytes())
put(PAL_TBL, bytes(pal))
put(DATA_TBL, bytes(((i * 7 + 3) & 0xFF) for i in range(16)))
put(TILE_TBL, b"".join(tiles))
put(MAP_TBL, tmap)
put(0xFFFE, bytes([0x00, 0xC1]))                                  # IRQ vector -> $C100
assert len(a.bytes()) < 0x100 and len(h.bytes()) < 0x80 and MAP_TBL + 2048 <= 0xFFFE
(root / "sim" / "smoke_rom.hex").write_text("\n".join(f"{b:02x}" for b in rom) + "\n")
print(f"wrote sim/smoke_rom.hex: main {len(a.bytes())} B, handler {len(h.bytes())} B")

# golden picture for humans (RGB222 scaled by 85) and the layout the testbench needs
def rgb(c):
    return bytes(v * 85 for v in PALETTE_RGB[c])
(root / "sim" / "golden_station.ppm").write_bytes(b"P6\n400 200\n255\n" + b"".join(rgb(img[y][x]) for y in range(200) for x in range(400)))
(root / "sim" / "smoke_layout.svh").write_text(
    "// generated by tools/mk_smoke_rom.py -- do not edit\n"
    f"localparam int ROM_PAL  = 16'h{PAL_TBL - 0xC000:04X};\n"
    f"localparam int ROM_DATA = 16'h{DATA_TBL - 0xC000:04X};\n"
    f"localparam int ROM_TILE = 16'h{TILE_TBL - 0xC000:04X};\n"
    f"localparam int ROM_MAP  = 16'h{MAP_TBL - 0xC000:04X};\n"
    f"localparam int TILE_BYTES = {32 * len(tiles)};\n")
print(f"card: {len(tiles)} unique tiles")
