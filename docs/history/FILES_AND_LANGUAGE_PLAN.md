# File types and the OWSC language plan (2026-12-04)

## File types
| Extension | What | Status |
|---|---|---|
| `.owfc` | OWFC assembly source | in use |
| `.owsc` | OWSC source | in use |
| `.inc` | assembler include (generated MMIO names, `noise.inc`) | in use |
| `.bin` | raw development image the emulator loads at `$C000` | in use; not shippable |
| **`.owp`** | **Ostie Works Program**: a finished, shippable program (game, OWL app, tool): a header plus code and data. What goes on a card or cart and what is copied over the link | **name LOCKED by Mason 2026-12-04** (first suggested as `.owg`, widened to programs); **format not written yet** |

`.owp` header (PROPOSED, to be settled in the Platform Contract card-header section, roadmap B1): magic, format version, program type (game / app / tool), name, author owner ID, version, minimum resolution, number of 16 KB banks, save size, entry point, checksum. The compiler and assembler will gain an `.owp` output once the header is written. Studio project files and save files get their own extensions later (not decided).

## Languages on the device
All software on the device is machine code produced by OWFC or OWSC. Data formats are separate: Studio's event blocks compile to real code, OWSC and then machine code (decision 59; this replaced an earlier plan for bytecode run by an interpreter; levels 3 and 4 use OWSC directly), and PopPol's model weights are data. Tools (assembler, compiler, emulator, tests, host engines) are Python and the chip is SystemVerilog; none of that ships on the device.

## OWSC: from "works for Ten 85" to a proper language (goal: a real language and an eventual "how to code OWSC for dummies" book)
**2026-12-09: done as OWSC 1.0, grammar frozen (decision 44, `docs/OWSC_REFERENCE.md`).** Precedence, `u16`, multiply/divide, `for`, forward calls, modules and the zero-page options are in; recursion is still out (fixed frames), and error messages got clearer but have no "did you mean" yet. The list below is the history. Next: the guidebooks.

Today: works and is tested, but small. Known gaps, in the order they will probably matter:
1. ~~**`include`**~~ **done 2026-12-04** (`include "file";`, textual, once-only). Modules with their own names do not exist; every name is global. The **zero-page locals overlay** is done too (locals share bytes by call graph; engine 67 -> 50 of 80). Still to come: operator precedence, `u16` arithmetic, multiply and divide, `for`, forward calls.
2. **Operator precedence:** today expressions are left to right with no precedence (`a + b << 1` is `(a + b) << 1`). That surprises every newcomer and a book would have to apologise for it. Changing it later breaks existing programs, so decide before the grammar freeze while only Ten 85 and the kit use OWSC.
3. **16-bit arithmetic** (`u16` is stored but expressions are 8-bit), multiplication, division, modulo (shifts and masks today; a multiply helper before REV3 package 2, then the hardware multiplier).
4. **Forward calls / declarations, recursion** (parameters have fixed slots, shared by call chain), `for` loops, `switch`.
5. **Banks:** multi-bank programs wait for the mapper (Platform Contract).
6. **Error messages** with line numbers and a "did you mean" for common slips; the PopPol Code Check will reuse the same rules.

Order: let Ten 85 v0 and v1 show which of these hurt, then one deliberate language pass (precedence, include, u16, for), then **freeze OWSC 1.0** (roadmap A9), then the guidebooks (SoC map, level-coding, "for dummies").
