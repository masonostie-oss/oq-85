#!/usr/bin/env python3
"""Checks for the desktop app (app/oq85_app.py), run before packaging (about 1 minute):

  1. a program run in the app gives the same frames, cycles and registers as the plain emulator
  2. power-on in the app gives the same frames as tools/test_boot.py's way (emulator + board), on both devices
  3. batteries: the memory card, device RAM and clock settings are written back and read again; reset is warm
  4. writes app/roms/selftest.json, the frame hashes OQ85.exe --self-test must reproduce
"""
from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import oq85_app as A   # noqa: E402  (puts emu/, tools/, asm/ on the path)
import oq85_emu as E   # noqa: E402
import oq85_board as B  # noqa: E402
import owp             # noqa: E402

FAIL = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'  ' + detail if detail else ''}")
    if not ok:
        FAIL.append(name)


def frames(m_or_e, n, step):
    for _ in range(n):
        step()
    return m_or_e.render_frame(), m_or_e.cyc, m_or_e.instr, m_or_e.pc, list(m_or_e.r)


def main():
    roms = A.built_in_roms()
    check("shipped ROMs present", "sysrom" in roms and "ten85" in roms and "hwdemo" in roms, ", ".join(sorted(roms)))
    tmp = Path(tempfile.mkdtemp())

    # 1. programs straight on the chip
    for key, base in (("ten85", 0xA000), ("hwdemo", 0x9800)):
        img = roms[key].read_bytes()
        check(f"{key} load address", A.program_base(img) == base, f"${A.program_base(img):04X}")
        m = A.Machine("station", program=img, folder=tmp)
        e = E.OQ85Emulator()
        e.pad_in = e.pad_in2 = 0
        e.load_rom(img, base_addr=base)
        pads = [0] * 20 + [E.PAD_BIT_START] * 3 + [0] * 10 + [E.PAD_BIT_A] * 2 + [0] * 10
        it = iter(pads)
        def em_step():
            e.pad_in = next(it2); e.pad_in2 = 0; e.run_frame()
        it2 = iter(pads)
        a = frames(m.emu, len(pads), lambda: m.frame(next(it)))
        b = frames(e, len(pads), em_step)
        check(f"{key}: app = plain emulator after {len(pads)} frames with buttons", a == b, f"cycle {a[1]}")

    # 2. power-on = emulator + board built the test way
    sysrom = roms["sysrom"].read_bytes()
    owl = roms["owl"].read_bytes() if "owl" in roms else None
    now = A.SELFTEST_TIME
    for dev in A.DEVICES:
        card = tmp / f"{dev}.owc"
        m = A.Machine(dev, sysrom=sysrom, owl=owl, card=card, now=now, folder=tmp / dev)
        brom = bytearray(owl or b"") + b"\xFF" * max(0, 0x20000 - len(owl or b""))
        side = B.Card(card.read_bytes())
        regs = A.rtc_now(None, now)
        bd = B.Board(bytes(brom), side, None, has_top=dev == "station", dram_size=0x8000, rtc=B.Rtc(regs))
        e = E.OQ85Emulator()
        e.pad_in = e.pad_in2 = 0
        e.load_rom(sysrom, 0xC000)
        bd.attach(e)
        n = 40
        a = frames(m.emu, n, lambda: m.frame(0))
        b = frames(e, n, e.run_frame)
        check(f"{dev}: power-on = emulator + board after {n} frames", a == b, f"PC ${a[3]:04X}")
        # 3. batteries
        m.board.dram[5] = 0x42
        m.board.side.data[0x4000] = 0x99
        m.board.rtc.regs[0x20] = 0x77
        m.save_batteries()
        m2 = A.Machine(dev, sysrom=sysrom, owl=owl, card=card, now=now, folder=tmp / dev)
        check(f"{dev}: memory card, device RAM, clock RAM kept",
              m2.board.dram[5] == 0x42 and m2.board.side.data[0x4000] == 0x99 and m2.board.rtc.regs[0x20] == 0x77)
        for _ in range(20):                      # past the hand-off to OWL, which leaves the warm signature
            m2.frame(0)
        m2.reset()
        for _ in range(10):
            m2.frame(0)
        flags = m2.emu.mem[0x201]
        check(f"{dev}: reset keeps RAM (warm start)", owl is None or (flags & 0x80 and not flags & 0x01), f"boot flags ${flags:02X}")

    # a cart with save RAM, on both devices
    pages = {0: bytes(0x2000), 1: bytes(0x2000)}
    cart = tmp / "test_cart.owp"
    img = owp.build_owp(pages, name="TEST CART", entry=0x8100, save_banks=1)
    cart.write_bytes(img)
    check("classify", A.classify(cart) == "cart" and A.classify(roms["sysrom"]) == "sysrom"
          and A.classify(roms["ten85"]) == "program" and A.classify(tmp / "station.owc") == "card")
    for dev in A.DEVICES:
        m = A.Machine(dev, sysrom=sysrom, owl=owl, cart=cart, card=tmp / f"{dev}.owc", now=now, folder=tmp / dev)
        slot = m.board.top if dev == "station" else m.board.side
        check(f"{dev}: cart in its slot with save RAM", slot is not None and slot.ram_from == len(img)
              and len(slot.data) == len(img) + 0x4000)
        slot.data[len(img) + 3] = 0x5A
        m.save_batteries()
        m2 = A.Machine(dev, sysrom=sysrom, owl=owl, cart=cart, card=tmp / f"{dev}.owc", now=now, folder=tmp / dev)
        slot2 = m2.board.top if dev == "station" else m2.board.side
        check(f"{dev}: cart save kept", slot2.data[len(img) + 3] == 0x5A)

    # 4. hashes for the packaged program's self-test
    hashes = A.selftest_hashes(tmp / "selftest")
    (ROOT / "app" / "roms" / "selftest.json").write_text(json.dumps(hashes, indent=1))
    print("selftest.json:", hashes)
    print("ALL PASS" if not FAIL else f"FAILED: {', '.join(FAIL)}")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
