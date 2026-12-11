// ============================================================================
// OQ-TOP: OQ 85 SoC top level (REV3)
//   OQ-CORE8 + OQ-PPU + OQ-PSG + OQ-DMA + OQ-LINK/pad + OQ-SYS + OQ-TIMER + OQ-MUL, one shared external memory bus
//
// System cycle = 4 subticks (clk). `ce` is high during subtick 3, so every module
// advances on the clk edge that ends subtick 3.
//
//   sub 0-1 : CPU / DMA slot  (address valid from the start of sub 0)
//               sub 1       : write strobe (registered, glitch-free)
//               end of sub 1: read data latched in m_rdata_q
//   sub 2-3 : PPU slot        (address = PPU vram_addr, data sampled at the ce edge)
//
// The write strobe is a flop that is high only in sub 1; the address mux does not
// switch until the strobe has gone low, so the address is stable around the write.
// Each memory access gets 2 clk periods: 62.5 ns (clk 32 MHz = 31.25 ns period).
//
// Memory map (CPU view):
//   $0000-$7FFF RAM   $8000-$80FF MMIO (inside the chip)   $8100-$BFFF cart   $C000-$FFFF ROM
//   MMIO: $8000-$801F PPU, $8020-$803F PSG, $8040-$806F pad/link, $8070-$807F DMA,
//         $8080-$808F SYS (id, caps, IRQ cause), $8090-$809F timer, $80A0-$80AF multiplier;
//         $80B0-$80FF reserved (reads 0, writes ignored)
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_top (
    input  logic        clk,           // sub-tick clock: 32 MHz (4 per 8 MHz system cycle)
    input  logic        reset_n,

    // External memory bus (RAM / cart / system ROM are decoded outside the chip)
    output logic [15:0] mem_addr,
    output logic [7:0]  mem_wdata,
    output logic        mem_we,        // one clk wide, only in sub 1 of a CPU/DMA write
    output logic        mem_en,        // low while the address is inside the on-chip MMIO page
    input  logic [7:0]  mem_rdata,

    // Video
    output logic        hsync,
    output logic        vsync,
    output logic        blank_n,
    output logic [5:0]  pix_out,

    // Audio
    output logic        pwm_out,

    // Pad / link
    output logic        pad_clk,
    input  logic        pad_data,
    input  logic        pad_data2,     // second pad (REV3 R3-7): shifted in the same scan as pad_data
    output logic        link_tx,
    input  logic        link_rx,
    inout  wire         link_clk,      // needs an external pull-down

    output logic        halted
);

    // ------------------------------------------------------------------------
    // Subtick sequencer and system-cycle enable
    // ------------------------------------------------------------------------
    logic [1:0] sub;

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) sub <= 2'd0;
        else          sub <= sub + 2'd1;
    end

    wire ce = (sub == 2'd3);

    wire ce_pre = (sub == 2'd2);   // the sub-tick before ce: times the registered pad clock

    // PSG runs from a 4 MHz enable (every second system cycle)
    logic psg_tog;
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n)  psg_tog <= 1'b0;
        else if (ce)   psg_tog <= ~psg_tog;
    end
    wire ce_psg = ce & psg_tog;

    // ------------------------------------------------------------------------
    // Bus masters: CPU, with DMA taking over while it runs
    // ------------------------------------------------------------------------
    logic [15:0] cpu_addr;
    logic [7:0]  cpu_wdata;
    logic        cpu_we;
    logic        cpu_req;
    logic [7:0]  cpu_rdata;

    logic        dma_active;
    logic        dma_act_q;
    logic [15:0] dma_addr;
    logic [7:0]  dma_wdata;
    logic        dma_we;
    logic        irq_done;

    // DMA owns the bus only from the first full system cycle after it was started,
    // so the start cycle's CPU write is not mistaken for a DMA write.
    wire dma_own = dma_active & dma_act_q;
    wire ce_dma  = ce & dma_act_q;

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n)  dma_act_q <= 1'b0;
        else if (ce)   dma_act_q <= dma_active;
    end

    // The CPU keeps bus_we high while it is stalled. Back-to-back stores from an
    // unstalled CPU (IRQ entry, CALL) are separate writes and must all go out, so a
    // strobe counts as "already written" only if the CPU was stalled at the ce edge.
    logic cpu_we_seen;
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n)  cpu_we_seen <= 1'b0;
        else if (ce)   cpu_we_seen <= cpu_we & dma_active;
    end

    wire [15:0] m_addr  = dma_own ? dma_addr  : cpu_addr;
    wire [7:0]  m_wdata = dma_own ? dma_wdata : cpu_wdata;
    wire        m_wr    = dma_own ? dma_we    : (cpu_we & ~cpu_we_seen);

    wire m_is_mmio = (m_addr[15:8] == 8'h80);

    // MMIO block selects
    wire ppu_sel = m_is_mmio & (m_addr[7:5] == 3'b000);
    wire psg_sel = m_is_mmio & (m_addr[7:5] == 3'b001);
    wire io_sel  = m_is_mmio & (m_addr[7:6] == 2'b01) & (m_addr[5:4] != 2'b11);
    wire dma_sel = m_is_mmio & (m_addr[7:4] == 4'h7);
    wire sys_sel = m_is_mmio & (m_addr[7:4] == 4'h8);
    wire tmr_sel = m_is_mmio & (m_addr[7:4] == 4'h9);
    wire mul_sel = m_is_mmio & (m_addr[7:4] == 4'hA);

    // Registered write strobe: high in sub 1 only
    logic wr_q;
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n)            wr_q <= 1'b0;
        else if (sub == 2'd0)    wr_q <= m_wr;
        else                     wr_q <= 1'b0;
    end

    // ------------------------------------------------------------------------
    // External memory port
    // ------------------------------------------------------------------------
    logic [15:0] ppu_vaddr;
    logic [7:0]  ppu_vrdata;
    logic        ppu_vreq;

    wire cpu_slot = ~sub[1];

    assign mem_addr  = cpu_slot ? m_addr : ppu_vaddr;
    assign mem_wdata = m_wdata;
    assign mem_we    = wr_q & ~m_is_mmio;
    assign mem_en    = cpu_slot ? ~m_is_mmio : ~(ppu_vaddr[15:8] == 8'h80);

    // PPU never reads MMIO space through the memory port
    assign ppu_vrdata = (ppu_vaddr[15:8] == 8'h80) ? 8'h00 : mem_rdata;

    // ------------------------------------------------------------------------
    // MMIO readback mux (each block returns 0 when not selected)
    // ------------------------------------------------------------------------
    logic [7:0] ppu_rd, psg_rd, io_rd, dma_rd, sys_rd, tmr_rd, mul_rd;
    wire  [7:0] mmio_rd = ppu_rd | psg_rd | io_rd | dma_rd | sys_rd | tmr_rd | mul_rd;
    wire  [7:0] m_rdata = m_is_mmio ? mmio_rd : mem_rdata;

    // Master read data is latched at the end of sub 1 and held through sub 3
    logic [7:0] m_rdata_q;
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n)                m_rdata_q <= 8'h00;
        else if (sub == 2'd1)        m_rdata_q <= m_rdata;
    end
    assign cpu_rdata = m_rdata_q;

    // ------------------------------------------------------------------------
    // Interrupts: every source is a one-clk pulse
    // ------------------------------------------------------------------------
    logic irq_vblank, irq_lyc, irq_link, irq_timer;
    wire  irq = irq_vblank | irq_lyc | irq_done | irq_link | irq_timer;

    // ------------------------------------------------------------------------
    // Blocks
    // ------------------------------------------------------------------------
    oq_core8 u_cpu (
        .clk       (clk),
        .ce        (ce),
        .reset_n   (reset_n),
        .stall     (dma_active),
        .irq       (irq),
        .bus_addr  (cpu_addr),
        .bus_wdata (cpu_wdata),
        .bus_rdata (cpu_rdata),
        .bus_we    (cpu_we),
        .bus_req   (cpu_req),
        .halted    (halted)
    );

    oq_ppu u_ppu (
        .clk        (clk),
        .ce         (ce),
        .reset_n    (reset_n),
        .mmio_sel   (ppu_sel),
        .mmio_addr  (m_addr[4:0]),
        .mmio_wdata (m_wdata),
        .mmio_rdata (ppu_rd),
        .mmio_we    (wr_q),
        .vram_addr  (ppu_vaddr),
        .vram_rdata (ppu_vrdata),
        .vram_req   (ppu_vreq),
        .hsync      (hsync),
        .vsync      (vsync),
        .blank_n    (blank_n),
        .pix_out    (pix_out),
        .irq_vblank (irq_vblank),
        .irq_lyc    (irq_lyc)
    );

    oq_psg u_psg (
        .clk        (clk),
        .ce         (ce_psg),
        .reset_n    (reset_n),
        .mmio_sel   (psg_sel),
        .mmio_addr  (m_addr[4:0]),
        .mmio_wdata (m_wdata),
        .mmio_rdata (psg_rd),
        .mmio_we    (wr_q),
        .pwm_out    (pwm_out)
    );

    oq_dma u_dma (
        .clk        (clk),
        .ce         (ce_dma),
        .reset_n    (reset_n),
        .mmio_sel   (dma_sel),
        .mmio_addr  (m_addr[3:0]),
        .mmio_wdata (m_wdata),
        .mmio_rdata (dma_rd),
        .mmio_we    (wr_q),
        .dma_active (dma_active),
        .dma_addr   (dma_addr),
        .dma_wdata  (dma_wdata),
        .dma_rdata  (m_rdata_q),
        .dma_we     (dma_we),
        .irq_done   (irq_done)
    );

    oq_io_link u_io (
        .clk        (clk),
        .ce         (ce),
        .ce_pre     (ce_pre),
        .reset_n    (reset_n),
        .mmio_sel   (io_sel),
        .mmio_addr  (m_addr[5:0]),
        .mmio_wdata (m_wdata),
        .mmio_rdata (io_rd),
        .mmio_we    (wr_q),
        .pad_clk    (pad_clk),
        .pad_data   (pad_data),
        .pad_data2  (pad_data2),
        .link_tx    (link_tx),
        .link_rx    (link_rx),
        .link_clk   (link_clk),
        .irq_link   (irq_link)
    );

    oq_timer u_tmr (
        .clk        (clk),
        .ce         (ce),
        .reset_n    (reset_n),
        .mmio_sel   (tmr_sel),
        .mmio_addr  (m_addr[3:0]),
        .mmio_wdata (m_wdata),
        .mmio_rdata (tmr_rd),
        .mmio_we    (wr_q),
        .irq_timer  (irq_timer)
    );

    oq_mul u_mul (
        .clk        (clk),
        .ce         (ce),
        .reset_n    (reset_n),
        .mmio_sel   (mul_sel),
        .mmio_addr  (m_addr[3:0]),
        .mmio_wdata (m_wdata),
        .mmio_rdata (mul_rd),
        .mmio_we    (wr_q)
    );

    // Cause latch: bit 4 timer; bit 5 is reserved (the SPI port was cancelled)
    oq_sys u_sys (
        .clk        (clk),
        .reset_n    (reset_n),
        .mmio_sel   (sys_sel),
        .mmio_addr  (m_addr[3:0]),
        .mmio_wdata (m_wdata),
        .mmio_rdata (sys_rd),
        .mmio_we    (wr_q),
        .irq_src    ({1'b0, irq_timer, irq_link, irq_done, irq_lyc, irq_vblank})
    );

    wire unused_ok = &{1'b0, cpu_req, ppu_vreq, 1'b0};

endmodule
`default_nettype wire
