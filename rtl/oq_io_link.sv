// ============================================================================
// OQ-LINK / pad: pad scan and serial link ($8040-$806F)
//   $8040 PAD_STATE   RO  pad 1: [7]Start [6]Select [5]B [4]A [3]Right [2]Left [1]Down [0]Up
//   $8041 PAD_STATE2  RO  pad 1 extra byte (REV3): [0] OWL button [1] L [2] R [3] X [4] Y, [7:5] spare
//   $8042 PAD_STATE3  RO  pad 2, same layout as PAD_STATE (REV3, second pad data line)
//   $8043 PAD_STATE4  RO  pad 2 extra byte, same layout as PAD_STATE2 (REV3)
//   $8060 LINK_DATA   RW  $8061 LINK_CTRL RW
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_io_link (
    input  logic        clk,
    input  logic        ce,            // 1 system-cycle advance pulse
    input  logic        ce_pre,        // high the sub-tick before ce (sub 2); times the registered pad clock
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [5:0]  mmio_addr,     // Offset from $8040 ($00-$2F)
    input  logic [7:0]  mmio_wdata,
    output logic [7:0]  mmio_rdata,
    input  logic        mmio_we,
    output logic        pad_clk,
    input  logic        pad_data,      // pad 1 serial data
    input  logic        pad_data2,     // pad 2 serial data (REV3 R3-7), shifted in the same scan
    output logic        link_tx,
    input  logic        link_rx,
    inout  wire         link_clk,
    output logic        irq_link
);

    // 16-bit pad scan on two data lines (REV3 R3-7): 256 idle cycles, then 16 shift cycles, bit 15 first.
    // Pad 1 word = {PAD_STATE, PAD_STATE2}, pad 2 word = {PAD_STATE3, PAD_STATE4}; all four update together at the
    // end of the scan (every 272 system cycles).
    logic [7:0]  pad_state, pad_state2, pad_state3, pad_state4;
    logic [14:0] pad_shift_hi;  // pad 1 bits [15:1] shifted in before the final LSB
    logic [14:0] pad2_shift_hi; // pad 2 bits [15:1]
    logic [4:0]  pad_bit_cnt;
    logic [7:0] pad_poll_div;

    logic [7:0] link_tx_reg;
    logic [7:0] link_rx_reg;
    logic [6:0] link_cfg;      // Bits [6:0] of LINK_CTRL (bit 5 = IRQ enable, bit 6 = master clk)
    logic [3:0] link_bit_cnt;
    logic       link_busy;
    logic       link_clk_int;
    logic [1:0] link_div;      // master: half-period = 4 ce cycles (slow enough for a slower slave to follow)
    logic [1:0] lclk_sync;     // slave: 2-flop synchroniser for the external link clock
    logic       lclk_prev;

    wire ext_rise =  lclk_sync[1] & ~lclk_prev;
    wire ext_fall = ~lclk_sync[1] &  lclk_prev;

    wire [15:0] pad_next_word  = {pad_shift_hi, pad_data};
    wire [15:0] pad2_next_word = {pad2_shift_hi, pad_data2};

    // Pad clock (Phase 5, synthesis finding): this used to be ce && clk, a gated clock on a pin. It is now a flop
    // that is high for the sub-tick that ends in the shift edge (sub 3), so the pad sees the same rising edge as
    // before, one pulse per shifted bit, with no glitch. pad_cnt_after is the bit count the scan will hold during
    // that sub-tick, so the pulse stops exactly when the scan does.
    wire [4:0] pad_cnt_after = !ce                     ? pad_bit_cnt :
                               (pad_bit_cnt != 5'd0)   ? pad_bit_cnt - 5'd1 :
                               (pad_poll_div == 8'hFF) ? 5'd16 : 5'd0;
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) pad_clk <= 1'b0;
        else          pad_clk <= ce_pre && (pad_cnt_after != 5'd0);
    end
    assign link_clk = (link_busy && link_cfg[6]) ? link_clk_int : 1'bZ;
    assign link_tx  = link_busy ? link_tx_reg[7] : 1'b1;

    always_comb begin
        mmio_rdata = 8'h00;
        if (mmio_sel) begin
            case (mmio_addr)
                6'h00:   mmio_rdata = pad_state;
                6'h01:   mmio_rdata = pad_state2;
                6'h02:   mmio_rdata = pad_state3;
                6'h03:   mmio_rdata = pad_state4;
                6'h20:   mmio_rdata = link_rx_reg;
                6'h21:   mmio_rdata = {link_busy, link_cfg};
                default: mmio_rdata = 8'h00;
            endcase
        end
    end

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            pad_state    <= 8'h00;
            pad_state2   <= 8'h00;
            pad_state3   <= 8'h00;
            pad_state4   <= 8'h00;
            pad_shift_hi <= 15'd0;
            pad2_shift_hi <= 15'd0;
            pad_bit_cnt  <= 5'd0;
            pad_poll_div <= 8'd0;
            link_tx_reg  <= 8'h00;
            link_rx_reg  <= 8'h00;
            link_cfg     <= 7'd0;
            link_bit_cnt <= 4'd0;
            link_busy    <= 1'b0;
            link_clk_int <= 1'b0;
            link_div     <= 2'd0;
            lclk_sync    <= 2'd0;
            lclk_prev    <= 1'b0;
            irq_link     <= 1'b0;
        end else begin
            irq_link <= 1'b0;

            // MMIO writes for LINK ($8060-$8061)
            if (mmio_sel && mmio_we) begin
                if (mmio_addr == 6'h20) begin
                    link_tx_reg <= mmio_wdata;
                end else if (mmio_addr == 6'h21) begin
                    link_cfg <= mmio_wdata[6:0];
                    if (mmio_wdata[7] && !link_busy) begin
                        link_busy    <= 1'b1;
                        link_bit_cnt <= 4'd8;
                        link_clk_int <= 1'b0;
                        link_div     <= 2'd0;
                    end
                end
            end

            // Slave: follow the external link clock (board needs a pull-down on link_clk)
            lclk_sync <= {lclk_sync[0], link_clk};
            lclk_prev <= lclk_sync[1];
            if (link_busy && !link_cfg[6]) begin
                if (ext_rise)
                    link_rx_reg <= {link_rx_reg[6:0], link_rx};
                if (ext_fall) begin
                    link_tx_reg <= {link_tx_reg[6:0], 1'b0};
                    if (link_bit_cnt == 4'd1) begin
                        link_busy    <= 1'b0;
                        link_bit_cnt <= 4'd0;
                        if (link_cfg[5]) irq_link <= 1'b1;
                    end else begin
                        link_bit_cnt <= link_bit_cnt - 4'd1;
                    end
                end
            end

            if (ce) begin
                // Periodic 16-bit gamepad shift-in scan, both pads at once
                if (pad_bit_cnt == 5'd0) begin
                    pad_poll_div <= pad_poll_div + 8'd1;
                    if (pad_poll_div == 8'hFF) begin
                        pad_bit_cnt   <= 5'd16;
                        pad_shift_hi  <= 15'd0;
                        pad2_shift_hi <= 15'd0;
                    end
                end else begin
                    pad_shift_hi  <= {pad_shift_hi[13:0], pad_data};
                    pad2_shift_hi <= {pad2_shift_hi[13:0], pad_data2};
                    if (pad_bit_cnt == 5'd1) begin
                        pad_state   <= pad_next_word[15:8];
                        pad_state2  <= pad_next_word[7:0];
                        pad_state3  <= pad2_next_word[15:8];
                        pad_state4  <= pad2_next_word[7:0];
                        pad_bit_cnt <= 5'd0;
                    end else begin
                        pad_bit_cnt <= pad_bit_cnt - 5'd1;
                    end
                end

                // Master serial shift transfer (4 ce per half-period)
                if (link_busy && link_cfg[6]) begin
                    link_div <= link_div + 2'd1;
                    if (link_div == 2'd3) begin
                        if (!link_clk_int) begin
                            link_clk_int <= 1'b1;
                            link_rx_reg  <= {link_rx_reg[6:0], link_rx};
                        end else begin
                            link_clk_int <= 1'b0;
                            link_tx_reg  <= {link_tx_reg[6:0], 1'b0};
                            if (link_bit_cnt == 4'd1) begin
                                link_busy    <= 1'b0;
                                link_bit_cnt <= 4'd0;
                                if (link_cfg[5]) irq_link <= 1'b1;
                            end else begin
                                link_bit_cnt <= link_bit_cnt - 4'd1;
                            end
                        end
                    end
                end
            end
        end
    end

endmodule
`default_nettype wire
