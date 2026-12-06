// ============================================================================
// OQ-RTC: model of the board's MC146818-style clock chip behind the mapper (decision 1; W6)
//
//   64 registers: 0 seconds, 2 minutes, 4 hours (24 h, binary), 6 day of week (1-7), 7 date, 8 month, 9 year (0-99);
//   1, 3, 5 alarm (stored only: the board has no interrupt line for it); A, B stored (A bit 7 reads 0;
//   B bit 7 SET stops the clock); C reads $00; D reads $80; 14-63 battery RAM.
//   `tick` is the once-a-second pulse from the chip's own crystal (the testbench makes it).  No reset: the clock is
//   battery-backed; the testbench loads its registers.  emu/oq85_board.py Rtc is the matching model.
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_rtc (
    input  logic       clk,
    input  logic       tick,
    input  logic [5:0] addr,
    input  logic       we,
    input  logic [7:0] wdata,
    output logic [7:0] rdata
);
    logic [7:0] regs [0:63];

    always_comb begin
        case (addr)
            6'h0A:   rdata = {1'b0, regs[10][6:0]};
            6'h0C:   rdata = 8'h00;
            6'h0D:   rdata = 8'h80;
            default: rdata = regs[addr];
        endcase
    end

    function automatic logic [7:0] days_in(input logic [7:0] month, input logic [1:0] year_lo);
        case (month)
            8'd2:                    days_in = (year_lo == 2'b00) ? 8'd29 : 8'd28;
            8'd4, 8'd6, 8'd9, 8'd11: days_in = 8'd30;
            default:                 days_in = 8'd31;
        endcase
    endfunction

    always_ff @(posedge clk) begin
        if (tick && !regs[11][7]) begin
            if (regs[0] + 8'd1 < 8'd60) regs[0] <= regs[0] + 8'd1;
            else begin
                regs[0] <= 8'd0;
                if (regs[2] + 8'd1 < 8'd60) regs[2] <= regs[2] + 8'd1;
                else begin
                    regs[2] <= 8'd0;
                    if (regs[4] + 8'd1 < 8'd24) regs[4] <= regs[4] + 8'd1;
                    else begin
                        regs[4] <= 8'd0;
                        regs[6] <= (regs[6] >= 8'd7) ? 8'd1 : regs[6] + 8'd1;
                        if (regs[7] < days_in(regs[8], regs[9][1:0])) regs[7] <= regs[7] + 8'd1;
                        else begin
                            regs[7] <= 8'd1;
                            if (regs[8] < 8'd12) regs[8] <= regs[8] + 8'd1;
                            else begin
                                regs[8] <= 8'd1;
                                regs[9] <= (regs[9] >= 8'd99) ? 8'd0 : regs[9] + 8'd1;
                            end
                        end
                    end
                end
            end
        end
        if (we) regs[addr] <= wdata;
    end
endmodule
`default_nettype wire
