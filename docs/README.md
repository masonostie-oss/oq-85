# Documents

If two documents disagree, `DECISIONS.md` wins on what was decided, and the code wins on what is built.

| Read this | For |
|---|---|
| [ROADMAP.md](ROADMAP.md) | what is done, what is next, what waits |
| [SOC_MAP.md](SOC_MAP.md) | the whole chip on one page: registers, opcodes, timing. [SOC_MAP.html](SOC_MAP.html) is the picture version, made by `tools/gen_soc_map.py` |
| [PLATFORM_CONTRACT.md](PLATFORM_CONTRACT.md) | what a program can count on: memory map, system calls, cards, launch, controls, link |
| [OWSC_GUIDE.md](OWSC_GUIDE.md) | learning to program the OQ 85, with examples in `guide/` |
| [OWSC_REFERENCE.md](OWSC_REFERENCE.md) | the exact rules of the OWSC language |
| [MAPPER_CARD_LINK.md](MAPPER_CARD_LINK.md) | how the board parts and the link port were built and measured |
| [DECISIONS.md](DECISIONS.md) | each decision, numbered and dated |
| [VERSIONS.md](VERSIONS.md) | each version there has been, and how to open an old one |
| [WORKFLOW.md](WORKFLOW.md) | how a change gets into `main` |

Other parts keep their notes beside the code: [OWL 85 and booting](../owl/BOOT.md), [OQ85.exe](../app/README.md),
[Ten 85's rules](../games/ten85/TEN85_RULES.md), [the hardware demo](../demos/hwdemo/README.md),
[PopPol's kernels](../poppol/README.md), [chip size and speed](../scripts/synth/README.md), [tests](../tests/README.md).

`history/` holds finished build notes, the REV3 change list and audit, the first roadmap and the old status log. They were
true on their dates and aren't updated. `images/` holds today's pictures, and
`history/owl85-v1-pictures/` the first OWL 85 screens.

The design documents for OWL Nano-8, PopPol, the games and Studio 85 are in the Claude project "oq 85 soc", not here.

## Words used for how sure something is
**LOCKED** is decided. **PAPER-OK** is checked on paper and against the RTL. **MEASURED** ran on the chip model or the
emulator. **VERIFIED** ran on an FPGA or silicon, and nothing is VERIFIED yet.
