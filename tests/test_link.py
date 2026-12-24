#!/usr/bin/env python3
"""Link port with two chips (W6, roadmap A7): slave mode on the RTL and the emulator, and the Platform Contract's link
protocol between a Station (host) and a Pocket used as a controller.

  python3 tools/test_link.py            (about 1 minute; needs Verilator)

1. pair 1 (asm/link/l1_raw_*): 160 bytes master -> slave, polled and interrupt-driven, the slave interrupt-driven next
   to a fast timer interrupt.  Both chips' traces identical on RTL and emulator; every byte arrived; every reply is the
   byte before XOR $5A.
2. pair 2 (asm/link/l2_proto_*): reset, assign, identify, poll, a frame to an absent device, a bad check byte, reset.
   Traces identical; every frame on the wire is checked by an independent parser written from the contract
   (sync, addresses, type, length, check byte, the descriptor's fields, the report = the Pocket's pad).
3. the least pause between bytes that the interrupt-driven slave keeps up with (emulator), and what that means for
   the link's speed (the contract's estimate assumed the raw 500 kbit/s).
4. (with decision 37) pair 3 (asm/link/l3_race_dev.owfc): a link interrupt landing on the clock where the CPU enters
   another interrupt is not lost.
Exit code 0 = all pass."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "asm"))
import link2   # noqa: E402
import owfc    # noqa: E402
import parity  # noqa: E402

LINK = ROOT / "asm" / "link"
WORK = ROOT / "sim" / "parity_out"
fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


# ---------------- an independent parser of the contract's frames ----------------
def frames(stream):
    """Frames found in a byte stream: [(start index, to, from, type, payload, check ok)].  Bytes outside a frame
    (the fillers, $FF) are skipped; a frame starts at $A5."""
    out, i = [], 0
    while i < len(stream):
        if stream[i] != 0xA5 or i + 5 > len(stream):
            i += 1
            continue
        to, frm, typ, ln = stream[i + 1:i + 5]
        if ln > 32 or i + 6 + ln > len(stream):
            i += 1
            continue
        body = stream[i + 1:i + 5 + ln]
        chk = stream[i + 5 + ln]
        out.append((i, to, frm, typ, bytes(stream[i + 5:i + 5 + ln]), (sum(body) & 0xFF) == chk))
        i += 6 + ln
    return out


def test_raw(tag, dev):
    da, db, log, emus = link2.run(LINK / "l1_raw_host.owfc", LINK / dev, 250_000, WORK, quiet=True)
    check(f"{tag}: chip A trace identical on RTL and emulator", da == 0, f"{da} differences")
    check(f"{tag}: chip B trace identical on RTL and emulator", db == 0, f"{db} differences")
    a, b = emus
    sent = [s for _, s, _ in log]
    got_b = list(b.mem[0x400:0x400 + len(sent)])
    check(f"{tag}: 160 bytes sent, every one arrived at the slave in order", len(sent) == 160 and got_b == sent,
          f"{len(sent)} sent")
    replies = [r for _, _, r in log]
    exp = [0xC3] + [x ^ 0x5A for x in sent[:-1]]
    check(f"{tag}: every reply is the slave's answer to the byte before", replies == exp)
    return a, b


def test_proto():
    host, dev = LINK / "l2_proto_host.owfc", LINK / "l2_proto_dev.owfc"
    da, db, log, emus = link2.run(host, dev, 200_000, WORK, pads=(0xFF, 0x5A), quiet=True)
    check("pair 2 (protocol): chip A trace identical on RTL and emulator", da == 0, f"{da} differences")
    check("pair 2 (protocol): chip B trace identical on RTL and emulator", db == 0, f"{db} differences")
    return proto_checks(log, emus, 0x5A, verbose=True)


def proto_checks(log, emus, pad, verbose=False):
    sent = [s for _, s, _ in log]
    recv = [r for _, _, r in log]
    ok_all = True

    def c(name, ok, detail=""):
        nonlocal ok_all
        ok_all &= bool(ok)
        if verbose:
            check(name, ok, detail)

    hf = frames(sent)
    c("host frames: 10 sent, all well formed (one with a bad check byte on purpose)",
      len(hf) == 10 and [f[5] for f in hf].count(False) == 1, f"{len(hf)} frames")
    df = frames(recv)
    c("device frames: 4 replies, every check byte right, all to the host from address 1",
      len(df) == 4 and all(f[5] and f[1] == 0 and f[2] == 1 for f in df), f"{[(f[3], f[4].hex()) for f in df]}")
    if len(df) == 4:
        ack, desc, rep1, rep2 = df
        c("assign 1 answered with ack ($07: type $03, ok)", ack[3] == 0x07 and ack[4] == bytes([3, 0]))
        d = desc[4]
        c("identify answered with the 22-byte descriptor", desc[3] == 0x02 and len(d) == 22)
        if len(d) == 22:
            c("descriptor: class $04 (console as controller), maker 1, model $85, protocol 0, report 2 bytes, own battery",
              d[0] == 0x04 and d[2:4] == b"\x01\x00" and d[4:6] == b"\x85\x00" and d[6] == 0 and d[7] == 2 and d[8] == 0x04)
            c("descriptor name", d[10:22] == b"POCKET 85   ", repr(d[10:22]))
        c("both polls answered with the report = the Pocket's pad (PAD_STATE, PAD_STATE2)",
          rep1[3] == rep2[3] == 0x04 and rep1[4] == rep2[4] == bytes([pad, 0x00]))
        # the replies came where the host asked: after assign 1, identify, the first and the last good poll to 1
        starts = [f[0] for f in hf]
        where = [sum(1 for s in starts if s < f[0]) for f in df]
        c("replies follow assign 1, identify and the two good polls of device 1; silence after assign 2, the poll of "
          "device 2, the bad check byte and the poll after the reset", where == [2, 4, 5, 8], f"after frames {where}")
    b = emus[1]
    c("the device received every byte the host sent", list(b.mem[0x400:0x400 + len(sent)]) == sent)
    return ok_all


def gap_sweep():
    """The least GAP (6-cycle loops after each byte) that still works, emulator only."""
    src = (LINK / "l2_proto_host.owfc").read_text()
    assert "    ldi r6, #24\n    stz r6, GAP" in src
    dev = parity.to_image(LINK / "l2_proto_dev.owfc", 0xC000)
    best = None
    for gap in (24, 16, 12, 10, 8, 6, 4, 2, 1):
        img = owfc.assemble(src.replace("    ldi r6, #24\n    stz r6, GAP", f"    ldi r6, #{gap}\n    stz r6, GAP"),
                            base_addr=0xC000, base_dir=LINK)
        emus, log = link2.run_emu((img, 0xC000), dev, 200_000, (0xFF, 0x5A))
        if not proto_checks(log, emus, 0x5A):
            break
        cyc = [c for c, _, _ in log]
        # bytes inside a run of fillers: the steady per-byte cost
        steps = sorted(b - a for a, b in zip(cyc, cyc[1:]))
        best = (gap, steps[len(steps) // 4])
    return best


def main():
    print("--- pair 1: raw bytes, the slave interrupt-driven next to a timer interrupt")
    test_raw("pair 1", "l1_raw_dev.owfc")
    print("--- pair 2: the Platform Contract link protocol, Station host and Pocket controller")
    test_proto()
    print("--- pair 2 on the emulator: the least pause between bytes the interrupt-driven slave keeps up with")
    best = gap_sweep()
    check("the protocol works at the shipped pause (GAP 24)", best is not None)
    if best:
        gap, per = best
        bps = 8_000_000 / per
        print(f"  info: least pause that works: GAP {gap} ({gap * 6} cycles); one byte every {per} cycles = "
              f"{bps / 1000:.1f} KB/s = {bps / 60:.0f} bytes per video frame (raw line rate: 62.5 KB/s, 1,040 per frame)")
        frame_rate = bps * 32 / 38                       # a 32-byte data frame carries 38 bytes on the wire
        print(f"  info: a 64 KB install in 32-byte data frames, no acks: about {65536 / frame_rate:.1f} s")
    if (LINK / "l3_race_dev.owfc").exists():
        print("--- pair 3: a link interrupt on the same clock as the CPU entering another one (decision 37)")
        test_raw("pair 3", "l3_race_dev.owfc")
    print("ALL PASS" if not fails else f"FAILED: {fails}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
