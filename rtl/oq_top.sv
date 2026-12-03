// ============================================================================
// Ostie Works OQ 85 (1985 8-Bit SoC) - Top-Level Wrapper (oq_top.sv)
// Package: 48-Pin (OQ85-48) | Clock: 4 MHz (Pocket) / 8 MHz (Station)
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_top (
    input  logic        clk_in,        // Master clock (4 MHz Pocket / 8 MHz Station)
    input  logic        reset_n,       // Active-low reset
    input  logic        bin_mode,      // 0 = Pocket 85, 1 = Station 85

    // External 64 KB Unified Memory / Cartridge Bus
    output logic [15:0] addr,
    inout  wire  [7:0]  data,
    output logic        mem_we_n,
    output logic        mem_oe_n,
    output logic        ram_cs_n,
    output logic        cart_cs_n,

    // Interrupts & Wait States
    input  logic        irq_n,
    input  logic        wait_n,

    // OQ-PPU Video Output
    output logic        ppu_hsync,
    output logic        ppu_vsync,
    output logic        ppu_blank_n,
    output logic [3:0]  pix,

    // OQ-PSG Audio Output
    output logic        psg_out,

    // OQ-LINK Serial & Gamepad Shift Interface
    output logic        link_tx,
    input  logic        link_rx,
    inout  wire         link_clk,
    output logic        pad_clk,
    input  logic        pad_data
);

    // CPU master signals
    logic [15:0] cpu_addr;
    logic [7:0]  cpu_wdata;
    logic [7:0]  cpu_rdata;
    logic        cpu_we;
    logic        cpu_req;

    // DMA master signals
    logic        dma_active;
    logic [15:0] dma_addr;
    logic [7:0]  dma_wdata;
    logic [7:0]  dma_rdata;
    logic        dma_we;
    logic        irq_dma_done;

    // PPU signals
    logic [15:0] ppu_vram_addr;
    logic [7:0]  ppu_vram_rdata_lat;
    logic        ppu_vram_req;
    logic        irq_ppu_vblank;
    logic        irq_ppu_lyc;

    // PSG signals
    logic [15:0] psg_pcm_addr;
    logic [7:0]  psg_pcm_rdata_lat;
    logic        psg_pcm_req;

    // IO / Link signals
    logic [7:0]  io_mmio_rdata;
    logic        irq_link;

    // Odd-phase master address/data (DMA priority over CPU)
    wire [15:0] odd_addr  = dma_active ? dma_addr  : cpu_addr;
    wire [7:0]  odd_wdata = dma_active ? dma_wdata : cpu_wdata;
    wire        odd_we    = dma_active ? dma_we    : (cpu_we & cpu_req);

    // Even-phase peripheral fetch address (PPU priority over PSG)
    wire [15:0] even_addr = ppu_vram_req ? ppu_vram_addr :
                            (psg_pcm_req  ? psg_pcm_addr  : 16'h0000);
    wire        even_en   = (~clk_in) && (ppu_vram_req || psg_pcm_req);

    // Arbitrated system bus
    logic [15:0] sys_addr;
    logic [7:0]  sys_wdata;
    logic        sys_we;

    always_comb begin
        if (even_en) begin
            sys_addr  = even_addr;
            sys_wdata = 8'h00;
            sys_we    = 1'b0;
        end else begin
            sys_addr  = odd_addr;
            sys_wdata = odd_wdata;
            sys_we    = odd_we;
        end
    end

    // Latch Even-phase read data at posedge clk_in before bus returns to Odd phase
    always_ff @(posedge clk_in or negedge reset_n) begin
        if (!reset_n) begin
            ppu_vram_rdata_lat <= 8'h00;
            psg_pcm_rdata_lat  <= 8'h00;
        end else if (even_en) begin
            ppu_vram_rdata_lat <= data;
            psg_pcm_rdata_lat  <= data;
        end
    end

    wire is_mmio  = (sys_addr[15:8] == 8'h80);
    wire sel_ppu  = is_mmio && (sys_addr[7:5] == 3'b000); // $8000-$801F
    wire sel_psg  = is_mmio && (sys_addr[7:5] == 3'b001); // $8020-$803F
    wire sel_io   = is_mmio && (sys_addr[7:0] >= 8'h40 && sys_addr[7:0] <= 8'h6F);
    wire sel_dma  = is_mmio && (sys_addr[7:4] == 4'h7);   // $8070-$807F

    assign addr      = sys_addr;
    assign ram_cs_n  = ~(sys_addr[15] == 1'b0);
    assign cart_cs_n = ~((sys_addr[15] == 1'b1) && !is_mmio);
    assign mem_we_n  = ~(sys_we && !is_mmio);
    assign mem_oe_n  = ~(!sys_we && !is_mmio);
    assign data      = (sys_we && !is_mmio) ? sys_wdata : 8'hZZ;

    assign cpu_rdata = sel_io ? io_mmio_rdata : data;
    assign dma_rdata = data;

    wire core_irq = (~irq_n) | irq_ppu_vblank | irq_ppu_lyc | irq_dma_done | irq_link;

    oq_core8 u_core8 (
        .clk       (clk_in),
        .reset_n   (reset_n),
        .stall     (dma_active || !wait_n),
        .irq       (core_irq),
        .bus_addr  (cpu_addr),
        .bus_wdata (cpu_wdata),
        .bus_rdata (cpu_rdata),
        .bus_we    (cpu_we),
        .bus_req   (cpu_req)
    );

    oq_dma u_dma (
        .clk        (clk_in),
        .reset_n    (reset_n),
        .mmio_sel   (sel_dma),
        .mmio_addr  (sys_addr[3:0]),
        .mmio_wdata (sys_wdata),
        .mmio_we    (sys_we),
        .dma_active (dma_active),
        .dma_addr   (dma_addr),
        .dma_wdata  (dma_wdata),
        .dma_rdata  (dma_rdata),
        .dma_we     (dma_we),
        .irq_done   (irq_dma_done)
    );

    oq_ppu u_ppu (
        .clk        (clk_in),
        .reset_n    (reset_n),
        .bin_mode   (bin_mode),
        .mmio_sel   (sel_ppu),
        .mmio_addr  (sys_addr[4:0]),
        .mmio_wdata (sys_wdata),
        .mmio_we    (sys_we),
        .vram_addr  (ppu_vram_addr),
        .vram_rdata (ppu_vram_rdata_lat),
        .vram_req   (ppu_vram_req),
        .hsync      (ppu_hsync),
        .vsync      (ppu_vsync),
        .blank_n    (ppu_blank_n),
        .pix_out    (pix),
        .irq_vblank (irq_ppu_vblank),
        .irq_lyc    (irq_ppu_lyc)
    );

    oq_psg u_psg (
        .clk        (clk_in),
        .reset_n    (reset_n),
        .mmio_sel   (sel_psg),
        .mmio_addr  (sys_addr[4:0]),
        .mmio_wdata (sys_wdata),
        .mmio_we    (sys_we),
        .pcm_addr   (psg_pcm_addr),
        .pcm_rdata  (psg_pcm_rdata_lat),
        .pcm_req    (psg_pcm_req),
        .pwm_out    (psg_out)
    );

    oq_io_link u_io_link (
        .clk        (clk_in),
        .reset_n    (reset_n),
        .mmio_sel   (sel_io),
        .mmio_addr  (sys_addr[5:0]),
        .mmio_wdata (sys_wdata),
        .mmio_rdata (io_mmio_rdata),
        .mmio_we    (sys_we),
        .pad_clk    (pad_clk),
        .pad_data   (pad_data),
        .link_tx    (link_tx),
        .link_rx    (link_rx),
        .link_clk   (link_clk),
        .irq_link   (irq_link)
    );

endmodule