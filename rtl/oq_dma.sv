// ============================================================================
// OQ-DMA: 1 Byte/Cycle Block Copy & Fill Accelerator ($8070-$8076)
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_dma (
    input  logic        clk,
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [3:0]  mmio_addr,
    input  logic [7:0]  mmio_wdata,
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
    logic [15:0] rem_len;
    logic [7:0]  rd_buf;     // Latches source byte during Copy read phase
    logic        mode_fill;  // 0 = Copy [src_ptr] -> [dst_ptr], 1 = Fill src_ptr[7:0] -> [dst_ptr]
    logic        dst_inc;    // 1 = increment dst_ptr, 0 = fixed address (e.g., FIFO)
    logic        irq_en;
    logic        busy;
    logic        rd_phase;   // 0 = read source byte (Copy), 1 = write destination byte

    assign dma_active = busy;
    assign dma_we     = busy && (mode_fill || rd_phase);
    assign dma_addr   = (!mode_fill && !rd_phase) ? src_ptr : dst_ptr;
    assign dma_wdata  = mode_fill ? src_ptr[7:0] : rd_buf;

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            src_ptr   <= 16'h0000;
            dst_ptr   <= 16'h0000;
            rem_len   <= 16'h0000;
            rd_buf    <= 8'h00;
            mode_fill <= 1'b0;
            dst_inc   <= 1'b1;
            irq_en    <= 1'b0;
            busy      <= 1'b0;
            rd_phase  <= 1'b0;
            irq_done  <= 1'b0;
        end else begin
            irq_done <= 1'b0;

            // MMIO register writes when not actively transferring
            if (mmio_sel && mmio_we && !busy) begin
                case (mmio_addr)
                    4'h0: src_ptr[7:0]   <= mmio_wdata; // $8070 DMA_SRC_L (or fill byte)
                    4'h1: src_ptr[15:8]  <= mmio_wdata; // $8071 DMA_SRC_H
                    4'h2: dst_ptr[7:0]   <= mmio_wdata; // $8072 DMA_DST_L
                    4'h3: dst_ptr[15:8]  <= mmio_wdata; // $8073 DMA_DST_H
                    4'h4: rem_len[7:0]   <= mmio_wdata; // $8074 DMA_LEN_L
                    4'h5: rem_len[15:8]  <= mmio_wdata; // $8075 DMA_LEN_H
                    4'h6: begin                         // $8076 DMA_CTRL
                        irq_en    <= mmio_wdata[6];
                        mode_fill <= mmio_wdata[1];
                        dst_inc   <= mmio_wdata[0];
                        if (mmio_wdata[7] && (rem_len != 16'h0000)) begin
                            busy     <= 1'b1;
                            rd_phase <= 1'b0;
                        end
                    end
                    default: ;
                endcase
            end else if (busy) begin
                if (mode_fill) begin
                    // 1 byte per cycle hardware fill
                    if (dst_inc) dst_ptr <= dst_ptr + 16'd1;
                    if (rem_len == 16'd1) begin
                        rem_len  <= 16'd0;
                        busy     <= 1'b0;
                        irq_done <= irq_en;
                    end else begin
                        rem_len <= rem_len - 16'd1;
                    end
                end else begin
                    // Copy mode: latch source byte on rd_phase==0, write on rd_phase==1
                    if (!rd_phase) begin
                        rd_buf   <= dma_rdata;
                        rd_phase <= 1'b1;
                    end else begin
                        src_ptr <= src_ptr + 16'd1;
                        if (dst_inc) dst_ptr <= dst_ptr + 16'd1;
                        rd_phase <= 1'b0;
                        if (rem_len == 16'd1) begin
                            rem_len  <= 16'd0;
                            busy     <= 1'b0;
                            irq_done <= irq_en;
                        end else begin
                            rem_len <= rem_len - 16'd1;
                        end
                    end
                end
            end
        end
    end

endmodule
`default_nettype wire