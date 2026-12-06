// ============================================================================
// OQ-MUL: 8x8 multiplier with 24-bit MAC accumulator and saturating read ($80A0-$80AF), REV3 R3-3
//
//   $80A0 MUL_A     RW   operand A
//   $80A1 MUL_B     RW   operand B; writing it starts the product (added to ACC when ACC_EN)
//   $80A2 MUL_CTRL  RW   [0] signed  [1] ACC_EN  [2] ACC_CLR (write 1 clears ACC, reads 0)  [7:3] S, the ACC_SAT shift
//   $80A3 MUL_RES_L RO   last product, low byte
//   $80A4 MUL_RES_H RO   last product, high byte
//   $80A5 ACC_L     RW   24-bit accumulator (reading gives the sum, writing loads the byte)
//   $80A6 ACC_M     RW
//   $80A7 ACC_H     RW
//   $80A8 ACC_SAT   RO   ACC >> S (arithmetic; S of 24 and above acts as 23), saturated to -128..127
//   $80A9-$80AF          reserved, read 0, writes ignored
//
// Signed products sign-extend to 24 bits before the add; the accumulator wraps with no flag.  The product and the
// add are registered at the system-cycle edge of the cycle whose bus write stored MUL_B, so MUL_RES and ACC are
// valid in the next cycle (decision 32 allows up to 2; the CPU cannot look sooner than 3).  The signed / ACC_EN
// bits used are the ones in MUL_CTRL when MUL_B is written.  Software model: MulEmulator in poppol/kernels.py.
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_mul (
    input  logic        clk,
    input  logic        ce,            // 1 system-cycle advance pulse
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [3:0]  mmio_addr,     // offset from $80A0
    input  logic [7:0]  mmio_wdata,
    output logic [7:0]  mmio_rdata,
    input  logic        mmio_we
);
    logic [7:0]  op_a, op_b;
    logic [7:0]  ctrl;                 // bit 2 is never stored
    logic [15:0] res;
    logic [23:0] acc;
    logic        go;                   // a MUL_B write is waiting for the system-cycle edge

    wire wr = mmio_sel & mmio_we;

    // product: 9-bit operands so one signed multiplier covers both modes
    wire        sgn  = ctrl[0];
    wire signed [8:0]  ma = {sgn & op_a[7], op_a};
    wire signed [8:0]  mb = {sgn & op_b[7], op_b};
    wire signed [17:0] prod_full = ma * mb;
    wire [15:0] prod = prod_full[15:0];
    wire [23:0] prod_ext = {{8{sgn & prod[15]}}, prod};

    // ACC_SAT: arithmetic shift by S (capped at 23), clamp to a signed byte
    wire [4:0]  sat_sh = (ctrl[7:3] > 5'd23) ? 5'd23 : ctrl[7:3];
    wire signed [23:0] acc_shr = $signed(acc) >>> sat_sh;
    logic [7:0] acc_sat;
    always_comb begin
        if (acc_shr > 24'sd127)        acc_sat = 8'h7F;
        else if (acc_shr < -24'sd128)  acc_sat = 8'h80;
        else                           acc_sat = acc_shr[7:0];
    end

    always_comb begin
        mmio_rdata = 8'h00;
        if (mmio_sel) begin
            case (mmio_addr)
                4'h0: mmio_rdata = op_a;
                4'h1: mmio_rdata = op_b;
                4'h2: mmio_rdata = ctrl;
                4'h3: mmio_rdata = res[7:0];
                4'h4: mmio_rdata = res[15:8];
                4'h5: mmio_rdata = acc[7:0];
                4'h6: mmio_rdata = acc[15:8];
                4'h7: mmio_rdata = acc[23:16];
                4'h8: mmio_rdata = acc_sat;
                default: mmio_rdata = 8'h00;
            endcase
        end
    end

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            op_a <= 8'h00;
            op_b <= 8'h00;
            ctrl <= 8'h00;
            res  <= 16'h0000;
            acc  <= 24'h000000;
            go   <= 1'b0;
        end else begin
            if (ce && go) begin
                go  <= 1'b0;
                res <= prod;
                if (ctrl[1]) acc <= acc + prod_ext;
            end
            // register writes (in oq_top a write and a ce never share a clk)
            if (wr) begin
                case (mmio_addr)
                    4'h0: op_a <= mmio_wdata;
                    4'h1: begin op_b <= mmio_wdata; go <= 1'b1; end
                    4'h2: begin
                        ctrl <= {mmio_wdata[7:3], 1'b0, mmio_wdata[1:0]};
                        if (mmio_wdata[2]) acc <= 24'h000000;
                    end
                    4'h5: acc[7:0]   <= mmio_wdata;
                    4'h6: acc[15:8]  <= mmio_wdata;
                    4'h7: acc[23:16] <= mmio_wdata;
                    default: ;
                endcase
            end
        end
    end

    wire unused_ok = &{1'b0, prod_full[17:16], 1'b0};
endmodule
`default_nettype wire
