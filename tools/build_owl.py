#!/usr/bin/env python3
"""Build OWL 85 (owl/owl.owsc and its pages owl/ov/<page>.owsc) and the board ROM image it lives in, plus the system ROM.

  python3 tools/build_owl.py [outdir]        default build/owl/

Writes, in outdir:
  board_rom.bin   256 KB (16 banks of 16 KB, decisions 48 and 51): OWL and its apps in banks 0-12, banks 13-15 kept
                  for PopPol's Quick brain, its code, word list and base fact file; unused space $FF.  No games: Arcade plays the cart that is in
  sysrom.bin      the system ROM (tools/build_sysrom.py), to run with it
  owl.owp         OWL alone (type 2, an OWL app; 13 banks = 26 pages of 8 KB, below)
  ten85.owp       Ten 85 play mode as a game cart (type 1; tools/build_ten85.py owl)
  owl.map.json    the symbol maps (core and pages)

OWL's pages (8 KB each).  The core runs from slot A; every other page is mapped into slot B ($A000-$BFFF) when needed:
  0  the core (owl/owl.owsc, $8100-$9FFF)         1  the art tiles (owl/gen/owl_tiles.bin), copied to tile RAM
  2-6  the logical pages in PAGES below, packed by GROUPS (two to a ROM page); 7-25 free for the apps
A logical page is an OWSC library (owsc --library: no start code) compiled for where it sits in slot B, whose first
function is `fn ov_main() -> u8`.  Shared code (the OWL kit) is in the system ROM (decision 50), so a page holds only
its own code; it never calls the core.
Its zero page is the same $30-$BF as the core's: the core saves its own to $0C80 while a page runs.  A page's arrays
go from $0A00 (OS RAM); the core's from $0D40.  The last 8 bytes of OWL's last page hold the bank checksum table.
Everything is compiled with the peephole pass (owsc --opt, lang/owsc_opt.py).

Board ROM layout:
  bank 0-12   OWL      the system ROM checks bank 0 at power-on (E4 if bad) and jumps to OWL's entry
  bank 13-15  kept for PopPol's Quick brain (decision 51; the Deep brain is a PopPol cart)

Run it in OQ85.exe: Board ROM (OWL): Choose... build/owl/board_rom.bin
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("asm", "lang", "tools"):
    sys.path.insert(0, str(ROOT / _p))
import build_sysrom  # noqa: E402
import build_ten85   # noqa: E402
import owfc          # noqa: E402
import owp           # noqa: E402
import owsc          # noqa: E402
import owa           # noqa: E402

SRC = ROOT / "owl" / "owl.owsc"
OV = ROOT / "owl" / "ov"
GEN = ROOT / "owl" / "gen"
BASE = 0x8100
CORE_RAM = (0x0D40, 0x0E00)  # the core's own arrays
PAGE_RAM = (0x0A00, 0x0BF0)  # a page's own arrays
APP_RAM = (0x1000, 0x4000)   # an app page's big arrays, at fixed addresses (text, the Files box's directory and blocks)
OS_RAM = (0x0200, 0x0E00)
PAGES = {2: "boot", 3: "setup", 4: "profile", 5: "card", 6: "system", 7: "drives", 8: "settings", 9: "tray", 10: "tests",
         11: "ask", 12: "notebook", 13: "time", 14: "util", 15: "noteedit", 16: "listen", 17: "arcade", 18: "dtools", 19: "dname", 20: "howto",
         21: "notetools", 22: "link"}
# the logical pages above share 8 KB board ROM pages (decision 50): each group fills one ROM page from 2 on, one after
# the other from $A000.  The core finds a logical page through pg_phys / pg_entry (owl/gen/owl_pages.owsc).
GROUPS = [["boot"], ["setup"], ["profile"], ["card", "ask"], ["system", "tests"], ["tray"], ["drives"], ["dtools", "howto"], ["dname"],
          ["notebook", "notetools"], ["noteedit"], ["time", "settings"], ["util"], ["listen"], ["arcade"], ["link"]]
FIRST_PAGE = 2
OWL_BANKS = 13                  # decision 51: OWL and its apps; banks 13-15 are PopPol's Quick brain
OPT = True                      # the peephole pass (lang/owsc_opt.py): same behaviour, smaller pages
BANKS = 16
VERSION = (1, 4, 0)
FIXED = ("bi", "os", "ctx", "rq", "buf", "buf2", "place", "ov_ret", "zsave", "oam", "numbuf", "ck", "dhead", "ev", "mu", "idle", "ms", "clh", "ns", "gs", "gs_box", "gs_new", "gs_back")


def _arrays(comp) -> dict:
    return {n: (a.base, comp.size_of(a.ty)) for n, a in comp.arrays.items() if not a.is_data}


def _check_ram(name: str, arrays: dict, lo: int, hi: int) -> None:
    for n, (a, ln) in arrays.items():
        if n in FIXED:
            continue
        if n == "oam":
            continue
        ok = lo <= a and a + ln <= hi
        if name.startswith("page"):
            ok = ok or (APP_RAM[0] <= a and a + ln <= APP_RAM[1])
        assert ok, f"{name}: array {n} at ${a:04X} (+{ln}) is outside ${lo:04X}-${hi - 1:04X}"


def build_page(stem: str, at: int = 0xA000) -> tuple[bytes, dict, dict]:
    """One logical page, compiled to run from `at` in slot B."""
    path = OV / f"{stem}.owsc"
    text, comp = owsc.compile_program_ex(path.read_text(), base_addr=at, path=path, ram_base=PAGE_RAM[0],
                                         program="library", prune=True, opt=OPT)
    labels: dict = {}
    img = bytes(owfc.assemble(text, base_addr=at, base_dir=path.parent, labels_out=labels))
    assert labels.get("ov_main") == at, f"page {stem}: ov_main must be the first function (at ${at:04X})"
    arrays = _arrays(comp)
    _check_ram(f"page {stem}", arrays, *PAGE_RAM)
    return img, labels, arrays


def build_pages() -> tuple[dict, dict, dict, dict]:
    """The groups of GROUPS, each one ROM page.  Returns rom pages, maps, sizes, and stem -> (rom page, entry)."""
    pages, maps, sizes, where = {}, {}, {}, {}
    assert sorted(st for g in GROUPS for st in g) == sorted(PAGES.values())
    for i, group in enumerate(GROUPS):
        n = FIRST_PAGE + i
        room = 0x2000 - (2 * OWL_BANKS if n == 2 * OWL_BANKS - 1 else 0)
        img = b""
        for stem in group:
            at = 0xA000 + len(img)
            pimg, plab, parr = build_page(stem, at)
            img += pimg
            maps[stem] = {"labels": plab, "arrays": parr}
            sizes[stem] = len(pimg)
            where[stem] = (n, at)
        assert len(img) <= room, f"ROM page {n} ({' + '.join(group)}) is {len(img):,} bytes: over its {room:,}"
        pages[n] = img
    return pages, maps, sizes, where


def build(out: Path | str = ROOT / "build" / "owl") -> dict:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(ROOT / "tools" / "gen_owl_art.py")], check=True, capture_output=True)
    # Listen's built-in songs (tools/owa.py): a ROM page of their own after the groups, read with card_xfer
    songs = owa.starters()
    song_page = FIRST_PAGE + len(GROUPS)
    blob, offs = b"", []
    for sd in songs:
        offs.append((song_page & 1) * 0x2000 + len(blob))
        blob += sd
    assert len(blob) <= 0x2000, "the built-in songs are over 8 KB"
    (GEN / "owl_cfg.owsc").write_text(
        "// GENERATED by tools/build_owl.py - do not edit.  OWL's version; where Listen's built-in songs are.\n"
        f"const OWL_MAJOR = {VERSION[0]};\nconst OWL_MINOR = {VERSION[1]};\n"
        f"const SONGS_BUILT_IN = {len(songs)};\nconst SONG_BANK = {song_page >> 1};\n"
        f"data song_off: u16 = [{', '.join(f'${o:04X}' for o in offs)}];\n")

    build_sysrom.gen_kit()                             # owl/gen/kit.owsc: the kit's entries, which every page calls
    # the pages first: the core needs to know where they are
    ppages, pmaps, psizes, where = build_pages()
    lp = range(0, max(PAGES) + 1)
    phys = [where[PAGES[k]][0] if k in PAGES else 0 for k in lp]
    entry = [where[PAGES[k]][1] if k in PAGES else 0 for k in lp]
    (GEN / "owl_pages.owsc").write_text(
        "// GENERATED by tools/build_owl.py - do not edit.  Where each logical page (PG_*) is: its ROM page and entry.\n"
        f"data pg_phys = [{', '.join(map(str, phys))}];\n"
        f"data pg_entry: u16 = [{', '.join(f'${e:04X}' for e in entry)}];\n")

    # the core
    text, comp = owsc.compile_program_ex(SRC.read_text(), base_addr=BASE, path=SRC, ram_base=CORE_RAM[0], prune=True, opt=OPT)
    labels: dict = {}
    img = owfc.assemble(text, base_addr=BASE, base_dir=SRC.parent, labels_out=labels)
    code, rest = img[:0xA000 - BASE], img[0xA000 - BASE:]
    assert not any(rest[:-2] if len(rest) >= 0x2000 else rest), "OWL's core is larger than slot A ($8100-$9FFF)"
    assert labels["owl_art_in_ram"] < 0xA000
    arrays = _arrays(comp)
    _check_ram("core", arrays, *CORE_RAM)
    tiles = (GEN / "owl_tiles.bin").read_bytes()
    assert len(tiles) <= 0x2000

    pages = {0: bytes(0x100) + bytes(code), 1: tiles}
    maps = {"core": {"labels": labels, "arrays": arrays}}
    sizes = {"core": BASE + max(i for i, b in enumerate(code) if b) + 1 - BASE}
    pages.update(ppages)
    pages[song_page] = blob
    maps.update(pmaps)
    sizes.update(psizes)
    pages.setdefault(2 * OWL_BANKS - 1, b"")               # OWL takes all its banks; the pages after the groups are free
    owl_img = owp.build_owp(pages, name="OWL", entry=BASE, ptype=2, author="OSTIE WORKS", number=0, version=VERSION,
                            b_page=1)
    assert len(owl_img) == OWL_BANKS * owp.BANK
    (out / "owl.owp").write_bytes(owl_img)

    # Ten 85
    t_path, _ = build_ten85.build_owl(out)
    ten = t_path.read_bytes()
    assert len(ten) <= 2 * owp.BANK

    # the board ROM
    rom = bytearray(b"\xFF" * (BANKS * owp.BANK))
    rom[0:len(owl_img)] = owl_img
    (out / "board_rom.bin").write_bytes(rom)
    (out / "sysrom.bin").write_bytes(build_sysrom.build())

    # the symbol maps: OQ85.exe's debug help (F9, and the error screen) names the function the chip is in from these
    mp = {k: {"labels": {a: b for a, b in v["labels"].items() if not a.startswith("_")},
              "arrays": {a: list(b) for a, b in v["arrays"].items()}} for k, v in maps.items()}
    mp["core"]["rom_page"], mp["core"]["entry"] = 0, BASE
    for stem, (n, at) in where.items():
        mp[stem]["rom_page"], mp[stem]["entry"] = n, at
    mp["sysrom"] = {"labels": {a: b for a, b in build_sysrom.labels().items()
                               if not a.startswith("_") and isinstance(b, int) and b >= 0xC000}, "arrays": {}}
    (out / "owl.map.json").write_text(json.dumps(mp, indent=1))
    return {"code_end": BASE + sizes["core"], "labels": labels, "pages": {k: v["labels"] for k, v in maps.items()},
            "sizes": sizes, "arrays": arrays, "where": where, "free_pages": 2 * OWL_BANKS - FIRST_PAGE - len(GROUPS) - 1, "art_tiles": len(tiles) // 32,
            "board_rom": str(out / "board_rom.bin"), "sysrom": str(out / "sysrom.bin")}


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "owl"
    info = build(out)
    s = info["sizes"]
    print(f"OWL {VERSION[0]}.{VERSION[1]}.{VERSION[2]}: core $8100-${info['code_end'] - 1:04X} ({s['core']:,} bytes, "
          f"{0xA000 - info['code_end']:,} free in slot A), {info['art_tiles']} art tiles in page 1")
    for i, g in enumerate(GROUPS):
        used = sum(s[st] for st in g)
        print(f"ROM page {FIRST_PAGE + i}: " + " + ".join(f"{st} {s[st]:,} B" for st in g) + f"  ({0x2000 - used:,} free)")
    print(f"ROM page {FIRST_PAGE + len(GROUPS)}: Listen's built-in songs")
    print(f"free ROM pages: {info['free_pages']} (pages {FIRST_PAGE + len(GROUPS) + 1}-{2 * OWL_BANKS - 1})")
    print(f"board ROM: {BANKS} banks (OWL 0-{OWL_BANKS - 1}, {OWL_BANKS}-{BANKS - 1} kept for PopPol's Quick brain) -> {info['board_rom']}")
    print(f"system ROM -> {info['sysrom']}")


if __name__ == "__main__":
    main()
