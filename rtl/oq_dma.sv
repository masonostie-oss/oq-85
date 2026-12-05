// ============================================================================
// OQ-DMA: Block Copy (1 byte per 2 cycles) & Fill (1 byte per cycle) Accelerator ($8070-$8076)
// Spec: OQ85-REV3 | Full MMIO Readback + Synchronous CE Gating
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_dma (
    input  logic        clk,
    input  logic        ce,            // 1 system-cycle advance pulse
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [3:0]  mmio_addr,     // Offset from $8070 ($0-$6)
    input  logic [7:0]  mmio_wdata,
    output logic [7:0]  mmio_rdata,
    input  logic        mmio_we,
    output logic        dma_active,
    output logic [15:0] dma_addr,
    output logic [7:0]  dma_wdata,
    input  logic [7:0]  dma_rdata,
    output logic        dma_we,
    output logic        irq_done
);

    logic [15:0] src_ptr;
    logic [15:0] dst_ptr;
    logic [15:0] len;
    logic        mode_fill;  // 1 = Fill (src_ptr[7:0]), 0 = Copy (src -> dst)
    logic        irq_en;     // DMA_CTRL[2]
    logic        ctrl_en;    // DMA_CTRL[0]: stored and read back, used by nothing. Reserved, no function; software writes 0
    logic        rd_phase;   // Copy mode: 0 = read src, 1 = write dst
    logic [7:0]  rd_buf;     // Latched byte between Copy read and write phases

    // Bus outputs (held stable across subticks until next ce)
    assign dma_addr  = (!dma_active)             ? 16'h0000 :
                       (mode_fill || rd_phase)   ? dst_ptr  : src_ptr;
    assign dma_wdata = mode_fill ? src_ptr[7:0] : rd_buf;
    assign dma_we    = dma_active && (mode_fill || rd_phase);

    // MMIO Readback ($8070-$8076)
    always_comb begin
        mmio_rdata = 8'h00;
        if (mmio_sel) begin
            case (mmio_addr)
                4'h0: mmio_rdata = src_ptr[7:0];
                4'h1: mmio_rdata = src_ptr[15:8];
                4'h2: mmio_rdata = dst_ptr[7:0];
                4'h3: mmio_rdata = dst_ptr[15:8];
                4'h4: mmio_rdata = len[7:0];
                4'h5: mmio_rdata = len[15:8];
                4'h6: mmio_rdata = {dma_active, 4'b0000, irq_en, mode_fill, ctrl_en};
                default: mmio_rdata = 8'h00;
            endcase
        end
    end

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            src_ptr    <= 16'h0000;
            dst_ptr    <= 16'h0000;
            len        <= 16'h0000;
            mode_fill  <= 1'b0;
            irq_en     <= 1'b0;
            ctrl_en    <= 1'b0;
            dma_active <= 1'b0;
            rd_phase   <= 1'b0;
            rd_buf     <= 8'h00;
            irq_done   <= 1'b0;
        end else begin
            irq_done <= 1'b0;

            // MMIO Writes (only when DMA is idle)
            if (mmio_sel && mmio_we && !dma_active) begin
                case (mmio_addr)
                    4'h0: src_ptr[7:0]  <= mmio_wdata;
                    4'h1: src_ptr[15:8] <= mmio_wdata;
                    4'h2: dst_ptr[7:0]  <= mmio_wdata;
                    4'h3: dst_ptr[15:8] <= mmio_wdata;
                    4'h4: len[7:0]      <= mmio_wdata;
                    4'h5: len[15:8]     <= mmio_wdata;
                    4'h6: begin
                        irq_en    <= mmio_wdata[2];
                        mode_fill <= mmio_wdata[1];
                        ctrl_en   <= mmio_wdata[0];
                        if (mmio_wdata[7] && (len != 16'd0)) begin
                            dma_active <= 1'b1;
                            rd_phase   <= 1'b0;
                        end
                    end
                    default: ;
                endcase
            end else if (ce && dma_active) begin
                if (mode_fill) begin
                    // Fill mode: 1 byte per system cycle
                    dst_ptr <= dst_ptr + 16'd1;
                    len     <= len - 16'd1;
                    if (len == 16'd1) begin
                        dma_active <= 1'b0;
                        if (irq_en) irq_done <= 1'b1;
                    end
                end else begin
                    // Copy mode: read cycle then write cycle
                    if (!rd_phase) begin
                        rd_buf   <= dma_rdata;
                        rd_phase <= 1'b1;
                    end else begin
                        src_ptr  <= src_ptr + 16'd1;
                        dst_ptr  <= dst_ptr + 16'd1;
                        rd_phase <= 1'b0;
                        len      <= len - 16'd1;
                        if (len == 16'd1) begin
                            dma_active <= 1'b0;
                            if (irq_en) irq_done <= 1'b1;
                        end
                    end
                end
            end
        end
    end

endmodule
`default_nettype wire
