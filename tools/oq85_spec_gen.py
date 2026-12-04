# AUTO-GENERATED from spec/oq85_spec.json -- DO NOT EDIT BY HAND
SPEC_VERSION = 'OQ85-REV3'
PC_RESET = 0xC000
SP_RESET = 0xFF
IRQ_VECTOR = 0xFFFE
RAM_SIZE = 32768
IRQ_ENTRY_CYCLES = 6
VIDEO = {'clock_hz': 8000000, 'width': 400, 'height': 200, 'h_total': 592, 'v_total': 225, 'bpp': 4, 'bytes_per_tile': 32, 'bytes_per_tile_row': 4, 'map_cols': 64, 'map_rows': 32, 'map_bytes': 2048, 'max_sprites': 32, 'max_sprites_per_line': 8, 'oam_bytes_per_sprite': 4, 'palette_entries': 16, 'palette_bits': 6, 'pix_out_bits': 6, 'oam_attr_layout': {'bit7': 'priority (0=front, 1=behind non-zero BG)', 'bit6': 'y_flip', 'bit5': 'x_flip', 'bit4': 'x_hi (9th bit of sprite X, 0..399)', 'bits3_0': 'reserved'}}
SYS = {'id': '0x85', 'rev': '0x03', 'caps': '0x00', 'caps2': '0x00', 'caps_bits': {'attr_map': 0, 'sprite_palette': 1, 'timer': 2, 'multiplier': 3, 'spi': 4}, 'irq_cause_bits': {'vblank': 0, 'lyc': 1, 'dma': 2, 'link': 3, 'timer': 4, 'spi': 5}, 'res_w': 50, 'res_h': 25}
MMIO = {'PPU_CTRL': 32768, 'PPU_STAT': 32769, 'PPU_SCX': 32770, 'PPU_SCY': 32771, 'PPU_LY': 32772, 'PPU_LYC': 32773, 'PPU_TILE_HI': 32774, 'PPU_MAP_HI': 32775, 'PPU_OAM_HI': 32776, 'PPU_SCX_HI': 32777, 'PPU_PAL_BASE': 32784, 'PSG_P1_LO': 32800, 'PSG_P1_HI': 32801, 'PSG_P1_ENV': 32802, 'PSG_P1_SWP': 32803, 'PSG_P2_LO': 32804, 'PSG_P2_HI': 32805, 'PSG_P2_ENV': 32806, 'PSG_P2_SWP': 32807, 'PSG_WAV_LO': 32808, 'PSG_WAV_HI': 32809, 'PSG_WAV_VOL': 32810, 'PSG_NOI_RATE': 32811, 'PSG_NOI_ENV': 32812, 'PSG_NOI_TRIG': 32813, 'PSG_MASTER': 32815, 'PSG_WAVE_RAM': 32816, 'PAD_STATE': 32832, 'LINK_DATA': 32864, 'LINK_CTRL': 32865, 'DMA_SRC_L': 32880, 'DMA_SRC_H': 32881, 'DMA_DST_L': 32882, 'DMA_DST_H': 32883, 'DMA_LEN_L': 32884, 'DMA_LEN_H': 32885, 'DMA_CTRL': 32886, 'SYS_ID': 32896, 'SYS_REV': 32897, 'SYS_CAPS': 32898, 'SYS_CAPS2': 32899, 'SYS_RES_W': 32900, 'SYS_RES_H': 32901, 'SYS_IRQ_CAUSE': 32902}
OPCODES = {'NOP': 0, 'LDI': 1, 'MOV': 2, 'LDZ': 3, 'STZ': 4, 'LD': 5, 'ST': 6, 'LDI_P': 7, 'STI_P': 8, 'PUSH': 9, 'POP': 10, 'ADD': 11, 'ADDI': 12, 'ADC': 13, 'SUB': 14, 'SUBI': 15, 'SBC': 16, 'CMP': 17, 'CMPI': 18, 'AND': 19, 'ANDI': 20, 'OR': 21, 'ORI': 22, 'XOR': 23, 'SHL': 24, 'SHR': 25, 'ROL': 26, 'ROR': 27, 'BR': 28, 'JMP': 29, 'CALL': 30, 'SYS': 31}
OP_CYCLES = {0: 3, 1: 3, 2: 3, 3: 4, 4: 3, 5: 4, 6: 3, 7: 4, 8: 3, 9: 3, 10: 4, 11: 3, 12: 3, 13: 3, 14: 3, 15: 3, 16: 3, 17: 3, 18: 3, 19: 3, 20: 3, 21: 3, 22: 3, 23: 3, 24: 3, 25: 3, 26: 3, 27: 3, 28: 3, 29: 3, 30: 4, 31: 3}
BRANCHES = {'BEQ': 0, 'BNE': 1, 'BCS': 2, 'BCC': 3, 'BMI': 4, 'BPL': 5, 'BVS': 6, 'BRA': 7}
SYS_SUBOPS = {'CLI': 0, 'SEI': 1, 'RET': 2, 'RETI': 3, 'WAI': 4, 'HLT': 5}
SYS_CYCLES = {0: 3, 1: 3, 2: 5, 3: 6, 4: 3, 5: 3}
