# OQ-85 (Ostie Works 1985 8-Bit SoC)

Ground-up 8-bit load/store RISC SoC (OQ-CORE8), unified 64 KB memory bus, OQ-DMA, OQ-PPU, OQ-PSG, and OQ-LINK for OWOS / OWL Nano-8 (Pocket 85 & Station 85).

## Layout
- rtl/ — SystemVerilog SoC modules
- sim/ — Verilator top-level testbench
- asm/ — Two-pass OWFC assembler and .owfc sources
- emu/ — 64 KB Python emulator and BMP renderer
- lang/ — OWSC compiler and .owsc programs
