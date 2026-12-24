#!/usr/bin/env python3
"""Checks for the desktop app (app/oq85_app.py), run before packaging (about 1 minute):

  1. a program run in the app gives the same frames, cycles and registers as the plain emulator
  2. power-on in the app gives the same frames as tests/test_boot.py's way (emulator + board), on both devices
  3. batteries: the memory card, device RAM and clock settings are written back and read again; reset is warm
  4. writes app/roms/selftest.json, the frame hashes OQ85.exe --self-test must reproduce
"""
from __future__ import annotations

import datetime
import json
import struct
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
        brom = bytearray(owl or b"") + b"\xFF" * max(0, 0x40000 - len(owl or b""))
        side = B.Card(card.read_bytes(), ram_from=0)
        regs = A.rtc_now(None, now)
        bd = B.Board(bytes(brom), side, None, has_top=True, dram_size=0x8000, rtc=B.Rtc(regs))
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
        slot = m.board.top                 # both machines: the cart in the top (main) slot (decision 67)
        check(f"{dev}: cart in its slot with save RAM", slot is not None and slot.ram_from == len(img)
              and len(slot.data) == len(img) + 0x4000)
        slot.data[len(img) + 3] = 0x5A
        m.save_batteries()
        m2 = A.Machine(dev, sysrom=sysrom, owl=owl, cart=cart, card=tmp / f"{dev}.owc", now=now, folder=tmp / dev)
        slot2 = m2.board.top
        check(f"{dev}: cart save kept", slot2.data[len(img) + 3] == 0x5A)

    # first-run setup on a new memory card: the profile is written to the card and kept after a power-off
    K = {"U": E.PAD_BIT_UP, "D": E.PAD_BIT_DOWN, "L": E.PAD_BIT_LEFT, "R": E.PAD_BIT_RIGHT, "A": E.PAD_BIT_A,
         "B": E.PAD_BIT_B, "SEL": E.PAD_BIT_SELECT, "ST": E.PAD_BIT_START}
    def keys(m, seq):
        for k in seq.split():
            for _ in range(3):
                m.frame(K[k])
            for _ in range(12):
                m.frame(0)
    sdir = tmp / "setup"
    card = sdir / "memory_card.owc"
    m = A.Machine("station", sysrom=sysrom, owl=owl, card=card, now=now, folder=sdir)
    for _ in range(400):
        m.frame(0)
    keys(m, "A U D L R A B SEL ST")
    for _ in range(40):
        m.frame(0)
    keys(m, "A A D R R R R A D L L A U L A ST R R A A A")
    for _ in range(120):
        m.frame(0)
    m.save_batteries()
    c = card.read_bytes()
    at = c.find(b"OWLP")
    check("first-run setup writes the profile to the memory card (name OWL)",
          at > 0 and c[at + 8:at + 11] == b"OWL", f"OWLP at {at}")
    m2 = A.Machine("station", sysrom=sysrom, owl=owl, card=card, now=now, folder=sdir)
    pages = set()
    for _ in range(500):
        m2.frame(0)
        pages.add(m2.emu.mem[0x0300 + 27])
    check("after a power-off OWL starts with that profile: no setup or profile page, the launcher",
          not pages & {3, 4, 5} and m2.emu.mem[0x0303] == 3 and m2.emu.mem[0x0300 + 12] == 1,
          f"pages {sorted(pages)}, state {m2.emu.mem[0x0303]}, profile {m2.emu.mem[0x030C]}")

    check("a new memory card is 128 KB with one PROFILE box (OWL makes the Files box in the rest)",
          len(c) == 8 * owp.BANK and c[8] == 8 and c[0x40:0x43] == bytes([1, 0, 1]) and c[0x44:0x4B] == b"PROFILE")
    old = tmp / "old" / "memory_card.owc"
    old.parent.mkdir(parents=True, exist_ok=True)
    o = owp.memory_card(4, "MEMORY CARD", 0x1234)
    old.write_bytes(o)
    A.Machine("station", sysrom=sysrom, owl=owl, card=old, now=now, folder=old.parent)
    g = old.read_bytes()
    check("an older 64 KB memory card grows to 128 KB: header size 8 banks with a good checksum, the box table and "
          "the first 64 KB as they were, the new banks empty",
          len(g) == 8 * owp.BANK and g[8] == 8 and g[0x10:0x3E] == o[0x10:0x3E] and g[0x40:0x10000] == o[0x40:]
          and struct.unpack_from("<H", g, 0x3E)[0] == owp.fletcher16(g, 0, 0x3E) and not any(g[0x10000:]))

    # a song dropped on the exe (decision 58): OWA text or an .owa file, onto the card first-run setup made
    import card_files as CF
    st = tmp / "my song.txt"
    st.write_text((ROOT / "owl" / "songs" / "pocket_waltz.txt").read_text())
    ow = tmp / "waltz.owa"
    ow.write_bytes(CF.song_bytes(st))
    c2 = CF.add_song(c, CF.song_bytes(ow))
    check("a song for the card: OWA text and .owa are songs, a cart is not; it lands in the card's Files box",
          CF.is_song_file(st) and CF.is_song_file(ow) and not CF.is_song_file(cart) and A.classify(ow) != "cart"
          and CF.songs_on(c2) == [CF.song_name(ow.read_bytes())] and c2[:0x40] == c[:0x40], str(CF.songs_on(c2)))

    # debug help (F9 and the error screen): names from the shipped map
    from oq85_debug import Where
    mp = A.built_in("owl.map.json")
    w = Where(mp, m2.board.rom)
    for _ in range(60):
        m2.frame(0)
        w.frame(m2.emu, m2.board.regs())
    tray = json.loads(mp.read_text())["tray"] if mp else {}
    regs = [0, 0, 0, 0, 0, tray.get("rom_page", 0)] + [0] * 10
    check("debug help: the map names OWL's core, a page in slot B and the system ROM's E9 routine",
          any(n.startswith("OWL ") for _, n in w.recent)
          and w.name(tray.get("entry", 0), regs) == "OWL page tray: ov_main"
          and w.name(w.sysrom.addr[w.sysrom.name.index("unimpl")], regs) == "system ROM: unimpl"
          and w.on_error_screen(w.error_lo) and not w.on_error_screen(m2.emu.pc),
          f"{list(w.recent)[-3:]}")

    # the Card menu (decision 66): the card out and back in while OWL runs, a note from the PC, another card
    import owcard
    m2.set_card_present(False)
    for _ in range(30):
        m2.frame(0)
    out_ok = m2.emu.mem[0x260] == 0
    m2.set_card_present(True)
    for _ in range(30):
        m2.frame(0)
    check("Card menu: taking the card out stops OWL writing to it; putting it back carries on",
          out_ok and m2.emu.mem[0x260] == 1, f"ctx.ok {m2.emu.mem[0x260]}")
    note = tmp / "shopping list.txt"
    note.write_text("eggs\nmilk\n")
    m2.set_card_present(False)
    for _ in range(20):
        m2.frame(0)
    img = m2.card_image()
    i, what = owcard.put_path(img, note)
    m2.set_card_image(img)
    m2.set_card_present(True)
    for _ in range(30):
        m2.frame(0)
    m2.save_card()
    names = [e["name"] for e in owcard.entries(bytearray(card.read_bytes()))]
    check("Card menu: a .txt put on the running machine's card is a note in its Files box, saved to the card file",
          what == "note" and "shopping list" in names and m2.emu.mem[0x260] == 1, str(names))
    blank = tmp / "blank64.owc"
    blank.write_bytes(owcard.new_card(64))
    m2.set_card_present(False)
    for _ in range(20):
        m2.frame(0)
    m2.card_path = blank
    m2.set_card_image(blank.read_bytes())
    m2.set_card_present(True)
    pages = set()
    for _ in range(120):
        m2.frame(0)
        pages.add(m2.emu.mem[0x0300 + 27])
    check("Card menu: another card (a new blank 64 KB one) goes in: OWL mounts it and starts its profile setup",
          4 in pages and m2.card_len == 4 * owp.BANK, f"pages {sorted(pages)}")
    check("new blank cards: 64, 128 and 256 KB, each with one PROFILE box",
          all(len(owcard.new_card(kb)) == kb * 1024 and owcard.new_card(kb)[8] == kb // 16 for kb in (64, 128, 256)))

    # game controllers (decision 67): an XInput pad's state as the OQ 85's pad
    import gamepad
    P2 = lambda b: b << 8
    check("a game controller: A, B, Start, Back = A, B, Start, Select; LB/RB = L/R; X/Y = X/Y; a trigger or the right "
          "stick's click = OWL; the left stick past a third = the D-pad",
          gamepad.to_pad(gamepad.X_A | gamepad.X_START) == E.PAD_BIT_A | E.PAD_BIT_START and
          gamepad.to_pad(gamepad.X_B | gamepad.X_BACK) == E.PAD_BIT_B | E.PAD_BIT_SELECT and
          gamepad.to_pad(gamepad.X_LB | gamepad.X_Y) == P2(E.PAD2_BIT_L | E.PAD2_BIT_Y) and
          gamepad.to_pad(0, lt=255) == P2(E.PAD2_BIT_OWL) == gamepad.to_pad(gamepad.X_RTHUMB) and
          gamepad.to_pad(0, lx=-20000, ly=20000) == E.PAD_BIT_LEFT | E.PAD_BIT_UP and
          gamepad.to_pad(0, lx=5000, ly=-5000) == 0)
    check("no XInput here (not Windows): no pads, nothing pressed", gamepad.Pads().pad() == 0 or sys.platform == "win32")

    class FakeXInput:                            # pads in user slots 0 (A held) and 2 (B held); slots 1 and 3 empty
        held = {0: gamepad.X_A, 2: gamepad.X_B}

        def XInputGetState(self, i, ref):
            if i not in self.held:
                return 1167                      # ERROR_DEVICE_NOT_CONNECTED
            ref._obj.Gamepad.wButtons = self.held[i]
            return 0
    pads = gamepad.Pads()
    pads.dll = FakeXInput()
    p1 = pads.pad()
    check("two controllers: the first connected is player 1, the second player 2 (decision 60's two-pad play)",
          p1 == E.PAD_BIT_A and pads.second == E.PAD_BIT_B and pads.connected == 2, f"{p1} {pads.second}")
    m2.frame(0, E.PAD_BIT_B | P2(E.PAD2_BIT_X))
    check("the window's frame gives player 2's buttons to pad 2 (PAD_STATE3 and PAD_STATE4)",
          m2.emu.pad_in3 == E.PAD_BIT_B and m2.emu.pad_in4 == E.PAD2_BIT_X and m2.emu.pad_in == 0)
    m2.frame(0)

    # the keyboard registers (decision 67, board rev 16) behave the same in the Python board and the C core
    def kbd(bd, reg_write, mem):
        out = []
        bd.set_keyboard(True)
        bd.set_mods(True, False)
        for c in (0x41, 0x09):
            bd.key_in(c)
        out.append((mem(0xFFEA), mem(0xFFEB)))
        reg_write(0xFFEA, 0x11)                      # take a key, text mode on
        out.append((mem(0xFFEA), mem(0xFFEB)))
        reg_write(0xFFEA, 0x01)                      # take the last, text mode off
        bd.set_mods(False, True)
        out.append((mem(0xFFEA), mem(0xFFEB)))
        return out
    pe = E.OQ85Emulator()
    pb = B.Board(bytes(0x40000), None, None)
    pb.attach(pe)
    py = kbd(pb, pb.reg_write, lambda a: pe.mem[a])
    fast = None
    if A.fast_available():
        fe = A.F.FastEmulator()
        fb = fe.attach_board(B.Board(bytes(0x40000), None, None))
        fast = kbd(fb, fb.reg_write, lambda a: fe.mem[a])
    check("keyboard registers: status (waiting, plugged in, Shift, Ctrl, text mode) and the queue, the same in the "
          "C core", py == [(0x07, 0x41), (0x17, 0x09), (0x0A, 0x00)] and (fast is None or fast == py), f"{py} {fast}")

    # 3b. OWL 85 1.4 (decision 82): the mouse registers in both cores, the clipboard bridge, two machines linked
    def mouse(bd, reg_write, mem):
        out = [mem(0xFFEE)]
        bd.set_mouse(True)
        bd.mouse_in(100, -30, 0)
        bd.mouse_in(100, -5, 3)                      # the counters keep to -127..127
        out.append(mem(0xFFEE))
        reg_write(0xFFEE, 1)
        out.append((mem(0xFFEE), mem(0xFFEF)))
        reg_write(0xFFEE, 2)
        out.append((mem(0xFFEE), mem(0xFFEF)))
        bd.set_mouse(False)
        out.append((mem(0xFFEE), mem(0xFFEF)))
        return out
    pe = E.OQ85Emulator()
    pb = B.Board(bytes(0x40000), None, None)
    pb.attach(pe)
    py = mouse(pb, pb.reg_write, lambda a: pe.mem[a])
    fast = None
    if A.fast_available():
        fe = A.F.FastEmulator()
        fb = fe.attach_board(B.Board(bytes(0x40000), None, None))
        fast = mouse(fb, fb.reg_write, lambda a: fe.mem[a])
    check("mouse registers (board rev 17): nothing without a mouse; plugged in, buttons, motion waiting; a write of 1 "
          "takes dx, 2 shows dy; pulled out reads 0 again; the same in the C core",
          py == [0, 0x93, (0x83, 127), (0x8B, 256 - 35), (0, 0)] and (fast is None or fast == py), f"{py} {fast}")
    lsdir = tmp / "linked"
    ma = A.Machine("station", sysrom=sysrom, owl=owl, card=lsdir / "a.owc", now=now, folder=lsdir / "a")
    ma.set_clipboard("Line one\r\nLine two\u00e9")
    check("Edit menu's bridge: Windows text onto the OQ 85 clipboard in device RAM (line ends as $0A, characters "
          "the font lacks left out), and back", ma.clipboard() == "Line one\nLine two"
          and bytes(ma.board.dram[:6]) == b"CLIP\x11\x00", repr(ma.clipboard()))
    if A.fast_available():
        mb = A.Machine("pocket", sysrom=sysrom, owl=owl, card=lsdir / "b.owc", now=now, folder=lsdir / "b")
        ma.link, mb.link, ma.link_lead = mb, ma, True
        for _ in range(30):
            mb.frame(0)
            ma.frame(0)
        check("the link cable: the first window runs both machines frame by frame (the C core's run_linked); the "
              "second's own frames only set its buttons", ma.emu.frames == 30 and mb.emu.frames == 30,
              f"{ma.emu.frames} {mb.emu.frames}")

    # 4. hashes for the packaged program's self-test
    hashes = A.selftest_hashes(tmp / "selftest")
    (ROOT / "app" / "roms" / "selftest.json").write_text(json.dumps(hashes, indent=1))
    print("selftest.json:", hashes)
    print("ALL PASS" if not FAIL else f"FAILED: {', '.join(FAIL)}")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
