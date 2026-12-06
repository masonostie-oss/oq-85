// AUTO-GENERATED from spec/oq85_spec.json -- DO NOT EDIT BY HAND
`ifndef OQ85_PKG_SV
`define OQ85_PKG_SV

`timescale 1ns/1ps

/* verilator lint_off UNUSEDPARAM */
package oq85_pkg;
    localparam logic [15:0] PC_RESET   = 16'hC000;
    localparam logic [7:0]  SP_RESET   = 8'hFF;
    localparam logic [15:0] IRQ_VEC_LO = 16'hFFFE;
    localparam logic [15:0] IRQ_VEC_HI = 16'hFFFF;

    // Video timing: one screen for the whole OQ 85 family (8 MHz system clock, 60.06 Hz)
    localparam logic [9:0] VID_W       = 10'd400;
    localparam logic [7:0] VID_H       = 8'd200;
    localparam logic [9:0] VID_H_TOTAL = 10'd592;
    localparam logic [7:0] VID_V_TOTAL = 8'd225;

    // SYS block ($8080): identity and capabilities (caps bits are set as each feature lands)
    localparam logic [7:0] SYS_ID_VAL    = 8'h85;
    localparam logic [7:0] SYS_REV_VAL   = 8'h03;
    localparam logic [7:0] SYS_CAPS_VAL  = 8'h2F;
    localparam logic [7:0] SYS_CAPS2_VAL = 8'h00;
    localparam logic [7:0] SYS_RES_W_VAL = 8'd50;
    localparam logic [7:0] SYS_RES_H_VAL = 8'd25;

    // Opcodes (5-bit)
    localparam logic [4:0] OP_NOP    = 5'h00;
    localparam logic [4:0] OP_LDI    = 5'h01;
    localparam logic [4:0] OP_MOV    = 5'h02;
    localparam logic [4:0] OP_LDZ    = 5'h03;
    localparam logic [4:0] OP_STZ    = 5'h04;
    localparam logic [4:0] OP_LD     = 5'h05;
    localparam logic [4:0] OP_ST     = 5'h06;
    localparam logic [4:0] OP_LDI_P  = 5'h07;
    localparam logic [4:0] OP_STI_P  = 5'h08;
    localparam logic [4:0] OP_PUSH   = 5'h09;
    localparam logic [4:0] OP_POP    = 5'h0A;
    localparam logic [4:0] OP_ADD    = 5'h0B;
    localparam logic [4:0] OP_ADDI   = 5'h0C;
    localparam logic [4:0] OP_ADC    = 5'h0D;
    localparam logic [4:0] OP_SUB    = 5'h0E;
    localparam logic [4:0] OP_SUBI   = 5'h0F;
    localparam logic [4:0] OP_SBC    = 5'h10;
    localparam logic [4:0] OP_CMP    = 5'h11;
    localparam logic [4:0] OP_CMPI   = 5'h12;
    localparam logic [4:0] OP_AND    = 5'h13;
    localparam logic [4:0] OP_ANDI   = 5'h14;
    localparam logic [4:0] OP_OR     = 5'h15;
    localparam logic [4:0] OP_ORI    = 5'h16;
    localparam logic [4:0] OP_XOR    = 5'h17;
    localparam logic [4:0] OP_SHL    = 5'h18;
    localparam logic [4:0] OP_SHR    = 5'h19;
    localparam logic [4:0] OP_ROL    = 5'h1A;
    localparam logic [4:0] OP_ROR    = 5'h1B;
    localparam logic [4:0] OP_BR     = 5'h1C;
    localparam logic [4:0] OP_JMP    = 5'h1D;
    localparam logic [4:0] OP_CALL   = 5'h1E;
    localparam logic [4:0] OP_SYS    = 5'h1F;

    // SYS sub-opcodes (3-bit)
    localparam logic [2:0] SYS_CLI   = 3'd0;
    localparam logic [2:0] SYS_SEI   = 3'd1;
    localparam logic [2:0] SYS_RET   = 3'd2;
    localparam logic [2:0] SYS_RETI  = 3'd3;
    localparam logic [2:0] SYS_WAI   = 3'd4;
    localparam logic [2:0] SYS_HLT   = 3'd5;

    // MMIO Addresses ($8000-$80FF)
    localparam logic [15:0] MMIO_PPU_CTRL     = 16'h8000;
    localparam logic [15:0] MMIO_PPU_STAT     = 16'h8001;
    localparam logic [15:0] MMIO_PPU_SCX      = 16'h8002;
    localparam logic [15:0] MMIO_PPU_SCY      = 16'h8003;
    localparam logic [15:0] MMIO_PPU_LY       = 16'h8004;
    localparam logic [15:0] MMIO_PPU_LYC      = 16'h8005;
    localparam logic [15:0] MMIO_PPU_TILE_HI  = 16'h8006;
    localparam logic [15:0] MMIO_PPU_MAP_HI   = 16'h8007;
    localparam logic [15:0] MMIO_PPU_OAM_HI   = 16'h8008;
    localparam logic [15:0] MMIO_PPU_SCX_HI   = 16'h8009;
    localparam logic [15:0] MMIO_PPU_PAL_BANK = 16'h800A;
    localparam logic [15:0] MMIO_PPU_ATTR_HI  = 16'h800B;
    localparam logic [15:0] MMIO_PPU_CTRL2    = 16'h800C;
    localparam logic [15:0] MMIO_PPU_OVF_LY   = 16'h800D;
    localparam logic [15:0] MMIO_PPU_PAL_BASE = 16'h8010;
    localparam logic [15:0] MMIO_PSG_P1_LO    = 16'h8020;
    localparam logic [15:0] MMIO_PSG_P1_HI    = 16'h8021;
    localparam logic [15:0] MMIO_PSG_P1_ENV   = 16'h8022;
    localparam logic [15:0] MMIO_PSG_P1_SWP   = 16'h8023;
    localparam logic [15:0] MMIO_PSG_P2_LO    = 16'h8024;
    localparam logic [15:0] MMIO_PSG_P2_HI    = 16'h8025;
    localparam logic [15:0] MMIO_PSG_P2_ENV   = 16'h8026;
    localparam logic [15:0] MMIO_PSG_P2_SWP   = 16'h8027;
    localparam logic [15:0] MMIO_PSG_WAV_LO   = 16'h8028;
    localparam logic [15:0] MMIO_PSG_WAV_HI   = 16'h8029;
    localparam logic [15:0] MMIO_PSG_WAV_VOL  = 16'h802A;
    localparam logic [15:0] MMIO_PSG_NOI_RATE = 16'h802B;
    localparam logic [15:0] MMIO_PSG_NOI_ENV  = 16'h802C;
    localparam logic [15:0] MMIO_PSG_NOI_TRIG = 16'h802D;
    localparam logic [15:0] MMIO_PSG_MASTER   = 16'h802F;
    localparam logic [15:0] MMIO_PSG_WAVE_RAM = 16'h8030;
    localparam logic [15:0] MMIO_PAD_STATE    = 16'h8040;
    localparam logic [15:0] MMIO_PAD_STATE2   = 16'h8041;
    localparam logic [15:0] MMIO_PAD_STATE3   = 16'h8042;
    localparam logic [15:0] MMIO_PAD_STATE4   = 16'h8043;
    localparam logic [15:0] MMIO_LINK_DATA    = 16'h8060;
    localparam logic [15:0] MMIO_LINK_CTRL    = 16'h8061;
    localparam logic [15:0] MMIO_DMA_SRC_L    = 16'h8070;
    localparam logic [15:0] MMIO_DMA_SRC_H    = 16'h8071;
    localparam logic [15:0] MMIO_DMA_DST_L    = 16'h8072;
    localparam logic [15:0] MMIO_DMA_DST_H    = 16'h8073;
    localparam logic [15:0] MMIO_DMA_LEN_L    = 16'h8074;
    localparam logic [15:0] MMIO_DMA_LEN_H    = 16'h8075;
    localparam logic [15:0] MMIO_DMA_CTRL     = 16'h8076;
    localparam logic [15:0] MMIO_SYS_ID       = 16'h8080;
    localparam logic [15:0] MMIO_SYS_REV      = 16'h8081;
    localparam logic [15:0] MMIO_SYS_CAPS     = 16'h8082;
    localparam logic [15:0] MMIO_SYS_CAPS2    = 16'h8083;
    localparam logic [15:0] MMIO_SYS_RES_W    = 16'h8084;
    localparam logic [15:0] MMIO_SYS_RES_H    = 16'h8085;
    localparam logic [15:0] MMIO_SYS_IRQ_CAUSE = 16'h8086;
    localparam logic [15:0] MMIO_TIMER_CNT_L  = 16'h8090;
    localparam logic [15:0] MMIO_TIMER_CNT_H  = 16'h8091;
    localparam logic [15:0] MMIO_TIMER_RELOAD_L = 16'h8092;
    localparam logic [15:0] MMIO_TIMER_RELOAD_H = 16'h8093;
    localparam logic [15:0] MMIO_TIMER_CTRL   = 16'h8094;
    localparam logic [15:0] MMIO_TIMER_STAT   = 16'h8095;
    localparam logic [15:0] MMIO_MUL_A        = 16'h80A0;
    localparam logic [15:0] MMIO_MUL_B        = 16'h80A1;
    localparam logic [15:0] MMIO_MUL_CTRL     = 16'h80A2;
    localparam logic [15:0] MMIO_MUL_RES_L    = 16'h80A3;
    localparam logic [15:0] MMIO_MUL_RES_H    = 16'h80A4;
    localparam logic [15:0] MMIO_ACC_L        = 16'h80A5;
    localparam logic [15:0] MMIO_ACC_M        = 16'h80A6;
    localparam logic [15:0] MMIO_ACC_H        = 16'h80A7;
    localparam logic [15:0] MMIO_ACC_SAT      = 16'h80A8;
endpackage
/* verilator lint_on UNUSEDPARAM */

`endif
