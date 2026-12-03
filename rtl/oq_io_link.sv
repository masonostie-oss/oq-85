// ============================================================================
// OQ-IO-LINK: Gamepad Shift Controller, 6-Pin Serial Link & MMIO Read Mux
// ============================================================================
`default_nettype none

module oq_io_link (
    input  logic        clk,
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [5:0]  mmio_addr,     // Offset from $8040 ($00-$2F)
    input  logic [7:0]  mmio_wdata,
    output logic [7:0]  mmio_rdata,
    input  logic        mmio_we,
    output logic        pad_clk,
    input  logic        pad_data,
    output logic        link_tx,
    input  logic        link_rx,
    inout  wire         link_clk,
    output logic        irq_link
);

    logic [7:0] pad_state;
    logic [7:0] pad_shift_reg;
    logic [3:0] pad_bit_cnt;
    logic [7:0] pad_poll_div;

    logic [7:0] link_tx_reg;
    logic [7:0] link_rx_reg;
    logic [7:0] link_ctrl;
    logic [3:0] link_bit_cnt;
    logic       link_busy;
    logic       link_clk_int;

    assign pad_clk  = (pad_bit_cnt != 4'd0) ? clk : 1'b0;
    assign link_clk = (link_busy && link_ctrl[6]) ? link_clk_int : 1'bZ;
    assign link_tx  = link_busy ? link_tx_reg[7] : 1'b1;

    always_comb begin
        mmio_rdata = 8'h00;
        if (mmio_sel) begin
            case (mmio_addr)
                6'h00: mmio_rdata = pad_state;               // $8040 PAD_STATE
                6'h20: mmio_rdata = link_rx_reg;             // $8060 LINK_DATA
                6'h21: mmio_rdata = {link_busy, link_ctrl[6:0]}; // $8061 LINK_CTRL
                default: mmio_rdata = 8'h00;
            endcase
        end
    end

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            pad_state     <= 8'h00;
            pad_shift_reg <= 8'h00;
            pad_bit_cnt   <= 4'd0;
            pad_poll_div  <= 8'd0;
            link_tx_reg   <= 8'h00;
            link_rx_reg   <= 8'h00;
            link_ctrl     <= 8'h00;
            link_bit_cnt  <= 4'd0;
            link_busy     <= 1'b0;
            link_clk_int  <= 1'b0;
            irq_link      <= 1'b0;
        end else begin
            irq_link <= 1'b0;

            // Periodic 8-bit gamepad shift-in scan
            if (pad_bit_cnt == 4'd0) begin
                pad_poll_div <= pad_poll_div + 8'd1;
                if (pad_poll_div == 8'hFF) begin
                    pad_bit_cnt   <= 4'd8;
                    pad_shift_reg <= 8'h00;
                end
            end else begin
                pad_shift_reg <= {pad_shift_reg[6:0], pad_data};
                if (pad_bit_cnt == 4'd1) begin
                    pad_state   <= {pad_shift_reg[6:0], pad_data};
                    pad_bit_cnt <= 4'd0;
                end else begin
                    pad_bit_cnt <= pad_bit_cnt - 4'd1;
                end
            end

            // MMIO writes for LINK ($8060-$8061)
            if (mmio_sel && mmio_we) begin
                if (mmio_addr == 6'h20) begin
                    link_tx_reg <= mmio_wdata;
                end else if (mmio_addr == 6'h21) begin
                    link_ctrl <= mmio_wdata;
                    if (mmio_wdata[7] && !link_busy) begin
                        link_busy    <= 1'b1;
                        link_bit_cnt <= 4'd8;
                        link_clk_int <= 1'b0;
                    end
                end
            end

            // Synchronous serial shift transfer
            if (link_busy) begin
                if (!link_clk_int) begin
                    link_clk_int <= 1'b1;
                    link_rx_reg  <= {link_rx_reg[6:0], link_rx};
                end else begin
                    link_clk_int <= 1'b0;
                    link_tx_reg  <= {link_tx_reg[6:0], 1'b0};
                    if (link_bit_cnt == 4'd1) begin
                        link_busy    <= 1'b0;
                        link_bit_cnt <= 4'd0;
                        if (link_ctrl[5]) irq_link <= 1'b1;
                    end else begin
                        link_bit_cnt <= link_bit_cnt - 4'd1;
                    end
                end
            end
        end
    end

endmodule