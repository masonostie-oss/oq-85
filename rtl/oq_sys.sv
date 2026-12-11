// ============================================================================
// OQ-SYS: identity, capabilities, native size and interrupt-cause latch ($8080-$808F)
//
//   $8080 SYS_ID         RO   $85
//   $8081 SYS_REV        RO   spec revision
//   $8082 SYS_CAPS       RO   feature bits (set as each feature exists)
//   $8083 SYS_CAPS2      RO   reserved, reads 0
//   $8084 SYS_RES_W      RO   native width in 8-pixel tiles
//   $8085 SYS_RES_H      RO   native height in tiles
//   $8086 SYS_IRQ_CAUSE  RW1C bit0 VBlank, 1 LYC, 2 DMA, 3 link, 4 timer, 5 reserved (was SPI, cancelled)
//   $8087-$808F               reserved, read 0, writes ignored
//
// Every interrupt source is a one-clk pulse (high in sub 0 of the cycle after the event).
// The latch samples the sources on every clk, so the cause bit is already set when the
// CPU's read of that cycle is latched (end of sub 1).  A write-one-to-clear that lands in
// the same clk as a new pulse loses to the pulse, so no interrupt can be lost.
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

// File scope, not inside the module, so Yosys can read the RTL as it is (Yosys rejects an import inside a module).
/* verilator lint_off IMPORTSTAR */
import oq85_pkg::*;
/* verilator lint_on IMPORTSTAR */

module oq_sys (
    input  logic        clk,
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [3:0]  mmio_addr,     // offset from $8080
    input  logic [7:0]  mmio_wdata,
    output logic [7:0]  mmio_rdata,
    input  logic        mmio_we,
    input  logic [5:0]  irq_src        // {reserved (was SPI), timer, link, dma, lyc, vblank}
);

    logic [5:0] cause;

    always_comb begin
        mmio_rdata = 8'h00;
        if (mmio_sel) begin
            case (mmio_addr)
                4'h0: mmio_rdata = SYS_ID_VAL;
                4'h1: mmio_rdata = SYS_REV_VAL;
                4'h2: mmio_rdata = SYS_CAPS_VAL;
                4'h3: mmio_rdata = SYS_CAPS2_VAL;
                4'h4: mmio_rdata = SYS_RES_W_VAL;
                4'h5: mmio_rdata = SYS_RES_H_VAL;
                4'h6: mmio_rdata = {2'b00, cause};
                default: mmio_rdata = 8'h00;
            endcase
        end
    end

    wire clr_cause = mmio_sel & mmio_we & (mmio_addr == 4'h6);

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            cause <= 6'h00;
        end else begin
            cause <= (cause & ~(clr_cause ? mmio_wdata[5:0] : 6'h00)) | irq_src;
        end
    end

    wire unused_ok = &{1'b0, mmio_addr[3], mmio_wdata[7:6], 1'b0};
endmodule
`default_nettype wire
