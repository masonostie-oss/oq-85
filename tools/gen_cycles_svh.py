#!/usr/bin/env python3
"""Generate sim/spec_cycles.svh (per-opcode cycle table) from spec/oq85_spec.json.
Run from the repo root:  python3 tools/gen_cycles_svh.py"""
import json, pathlib
root = pathlib.Path(__file__).resolve().parent.parent
s = json.load(open(root / "spec" / "oq85_spec.json"))
ops = sorted(s["opcodes"], key=lambda o: int(o["op"], 16))
subs = {x["sub"]: x["cycles"] for x in s["sys_subops"]}
out = ["// generated from spec/oq85_spec.json -- do not edit",
       "int EXP_CYC [0:31] = '{" + ",".join(str(o["cycles"]) for o in ops) + "};",
       "int EXP_SYS [0:7] = '{" + ",".join(str(subs.get(i, 3)) for i in range(8)) + "};",
       "int EXP_IRQ = %d;" % s["irq_entry_cycles"]]
(root / "sim" / "spec_cycles.svh").write_text("\n".join(out) + "\n")
print("wrote sim/spec_cycles.svh")
