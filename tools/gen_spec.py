#!/usr/bin/env python3
"""Generate RTL, Python, and OWFC definitions from spec/oq85_spec.json."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = json.loads((ROOT / "spec" / "oq85_spec.json").read_text())


def gen_sv_header() -> str:
    vid = SPEC["video"]
    lines = [
        "// AUTO-GENERATED from spec/oq85_spec.json -- DO NOT EDIT BY HAND",
        "`ifndef OQ85_PKG_SV",
        "`define OQ85_PKG_SV",
        "",
        "`timescale 1ns/1ps", "", "/* verilator lint_off UNUSEDPARAM */", "package oq85_pkg;",
        f"    localparam logic [15:0] PC_RESET   = 16'h{int(SPEC['architecture']['pc_reset'], 16):04X};",
        f"    localparam logic [7:0]  SP_RESET   = 8'h{int(SPEC['architecture']['sp_reset'], 16):02X};",
        f"    localparam logic [15:0] IRQ_VEC_LO = 16'h{int(SPEC['architecture']['irq_vector'], 16):04X};",
        f"    localparam logic [15:0] IRQ_VEC_HI = 16'h{int(SPEC['architecture']['irq_vector'], 16) + 1:04X};",
        "",
        "    // Video timing: one screen for the whole OQ 85 family (8 MHz system clock, 60.06 Hz)",
        f"    localparam logic [9:0] VID_W       = 10'd{vid['width']};",
        f"    localparam logic [7:0] VID_H       = 8'd{vid['height']};",
        f"    localparam logic [9:0] VID_H_TOTAL = 10'd{vid['h_total']};",
        f"    localparam logic [7:0] VID_V_TOTAL = 8'd{vid['v_total']};",
        "",
        "    // SYS block ($8080): identity and capabilities (caps bits are set as each feature lands)",
        f"    localparam logic [7:0] SYS_ID_VAL    = 8'h{int(SPEC['sys']['id'], 16):02X};",
        f"    localparam logic [7:0] SYS_REV_VAL   = 8'h{int(SPEC['sys']['rev'], 16):02X};",
        f"    localparam logic [7:0] SYS_CAPS_VAL  = 8'h{int(SPEC['sys']['caps'], 16):02X};",
        f"    localparam logic [7:0] SYS_CAPS2_VAL = 8'h{int(SPEC['sys']['caps2'], 16):02X};",
        f"    localparam logic [7:0] SYS_RES_W_VAL = 8'd{vid['width'] // 8};",
        f"    localparam logic [7:0] SYS_RES_H_VAL = 8'd{vid['height'] // 8};",
        "",
        "    // Opcodes (5-bit)",
    ]
    for entry in SPEC["opcodes"]:
        op = int(entry["op"], 16)
        lines.append(f"    localparam logic [4:0] OP_{entry['mnem']:<6} = 5'h{op:02X};")
    lines.append("")
    lines.append("    // SYS sub-opcodes (3-bit)")
    for entry in SPEC["sys_subops"]:
        lines.append(f"    localparam logic [2:0] SYS_{entry['mnem']:<5} = 3'd{entry['sub']};")
    lines.append("")
    lines.append("    // MMIO Addresses ($8000-$80FF)")
    for reg in SPEC["mmio"]:
        addr = int(reg["addr"], 16)
        lines.append(f"    localparam logic [15:0] MMIO_{reg['name']:<12} = 16'h{addr:04X};")
    lines.extend(["endpackage", "/* verilator lint_on UNUSEDPARAM */", "", "`endif", ""])
    return "\n".join(lines)


def gen_python_defs() -> str:
    mmio = {r["name"]: int(r["addr"], 16) for r in SPEC["mmio"]}
    opcodes = {o["mnem"]: int(o["op"], 16) for o in SPEC["opcodes"]}
    cycles = {int(o["op"], 16): o["cycles"] for o in SPEC["opcodes"]}
    sys_subops = {s["mnem"]: s["sub"] for s in SPEC["sys_subops"]}
    sys_cycles = {s["sub"]: s["cycles"] for s in SPEC["sys_subops"]}
    lines = [
        "# AUTO-GENERATED from spec/oq85_spec.json -- DO NOT EDIT BY HAND",
        f"SPEC_VERSION = {SPEC['spec_version']!r}",
        f"PC_RESET = 0x{int(SPEC['architecture']['pc_reset'], 16):04X}",
        f"SP_RESET = 0x{int(SPEC['architecture']['sp_reset'], 16):02X}",
        f"IRQ_VECTOR = 0x{int(SPEC['architecture']['irq_vector'], 16):04X}",
        f"RAM_SIZE = {SPEC['architecture']['ram_bytes']}",
        f"IRQ_ENTRY_CYCLES = {SPEC['irq_entry_cycles']}",
        f"VIDEO = {SPEC['video']!r}",
        f"SYS = {dict(SPEC['sys'], res_w=SPEC['video']['width'] // 8, res_h=SPEC['video']['height'] // 8)!r}",
        f"MMIO = {mmio!r}",
        f"OPCODES = {opcodes!r}",
        f"OP_CYCLES = {cycles!r}",
        f"BRANCHES = {SPEC['branches']!r}",
        f"SYS_SUBOPS = {sys_subops!r}",
        f"SYS_CYCLES = {sys_cycles!r}",
        "",
    ]
    return "\n".join(lines)


def gen_owfc_inc() -> str:
    lines = ["; AUTO-GENERATED from spec/oq85_spec.json -- DO NOT EDIT BY HAND"]
    for reg in SPEC["mmio"]:
        addr = int(reg["addr"], 16)
        lines.append(f".equ {reg['name']:<12} ${addr:04X} ; {reg['block']} ({reg['access']})")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    (ROOT / "rtl" / "oq85_pkg.sv").write_text(gen_sv_header())
    (ROOT / "tools" / "oq85_spec_gen.py").write_text(gen_python_defs())
    (ROOT / "asm" / "oq85_mmio.inc").write_text(gen_owfc_inc())
    print(f"Generated RTL, Python, and OWFC headers for {SPEC['spec_version']}.")


if __name__ == "__main__":
    main()
