// ============================================================================
// OQ-CORE8: 8-Bit Load/Store RISC CPU Core (Fixed 16-Bit Little-Endian Words)
// Spec: OQ85-REV3 | Multi-Cycle FSM (3/4/5/6 Clocks) | 32 Instructions
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

// File scope, not inside the module, so Yosys can read the RTL as it is (Yosys rejects an import inside a module).
/* verilator lint_off IMPORTSTAR */
import oq85_pkg::*;
/* verilator lint_on IMPORTSTAR */

module oq_core8 (
    input  logic        clk,
    input  logic        ce,            // 1 system-cycle advance pulse
    input  logic        reset_n,
    input  logic        stall,
    input  logic        irq,
    output logic [15:0] bus_addr,
    output logic [7:0]  bus_wdata,
    input  logic [7:0]  bus_rdata,
    output logic        bus_we,
    output logic        bus_req,
    output logic        halted
);

    // ------------------------------------------------------------------------
    // Architectural State: R0-R7 (R7 = SP into $0100-$01FF), PC, FLAGS
    // FLAGS layout: [7:5] reserved, [4] I, [3] V, [2] N, [1] C, [0] Z
    // ------------------------------------------------------------------------
    logic [7:0]  r [0:7];
    logic [15:0] pc;
    logic [7:0]  ret_pc_lo;  // Saved return address low byte for CALL
    logic [2:0]  rd_latch;   // Destination register for ST_MEM_RD
    logic [7:0]  lo_latch;   // Low byte of fetched 16-bit instruction
    logic [7:0]  tmp_lo;     // Popped low byte for RET / RETI / IRQ vector
    logic        flag_z, flag_c, flag_n, flag_v, flag_i;
    logic        irq_pending;
    logic        halted_wai;

    wire [15:0] p0 = {r[0], r[1]};
    wire [15:0] p1 = {r[2], r[3]};
    wire [15:0] p2 = {r[4], r[5]};

    wire [7:0] flags_pack = {3'b000, flag_i, flag_v, flag_n, flag_c, flag_z};

    typedef enum logic [3:0] {
        ST_IF_LO,
        ST_IF_HI,
        ST_EXEC,
        ST_MEM_RD,
        ST_CALL_PUSH_PCL,
        ST_POP_FLAGS,
        ST_POP_PCL,
        ST_POP_PCH_JUMP,
        ST_IRQ_PUSH_PCL,
        ST_IRQ_PUSH_FLG,
        ST_IRQ_VEC_LO,
        ST_IRQ_VEC_HI
    } state_t;

    state_t state;

    // ------------------------------------------------------------------------
    // Combinational Instruction Decode & ALU (Clean, Zero BLKSEQ Warnings)
    // ------------------------------------------------------------------------
    wire [4:0]  dec_op  = bus_rdata[7:3];
    wire [2:0]  dec_rd  = bus_rdata[2:0]; // Also branch cond for OP_BR
    wire [2:0]  dec_rs  = lo_latch[7:5];
    wire [1:0]  dec_pid = lo_latch[7:6];
    wire [5:0]  dec_o6  = lo_latch[5:0];
    wire [7:0]  dec_i8  = lo_latch;

    wire [7:0]  a_val   = r[dec_rd];
    wire [7:0]  b_val   = r[dec_rs];

    function automatic logic [15:0] get_ptr(input logic [1:0] sel);
        case (sel)
            2'd0:    get_ptr = p0;
            2'd1:    get_ptr = p1;
            2'd2:    get_ptr = p2;
            default: get_ptr = 16'h0000; // pid == 3 reserved (never collides with R7/SP)
        endcase
    endfunction

    function automatic logic cond_met(input logic [2:0] c);
        case (c)
            3'd0:    cond_met = flag_z;          // BEQ
            3'd1:    cond_met = ~flag_z;         // BNE
            3'd2:    cond_met = flag_c;          // BCS
            3'd3:    cond_met = ~flag_c;         // BCC
            3'd4:    cond_met = flag_n;          // BMI
            3'd5:    cond_met = ~flag_n;         // BPL
            3'd6:    cond_met = flag_v;          // BVS
            default: cond_met = 1'b1;            // BRA
        endcase
    endfunction

    wire [15:0] p_mem  = get_ptr(dec_pid);
    wire [15:0] p_jmp  = get_ptr(dec_i8[1:0]);

    wire [8:0] alu_add  = {1'b0, a_val} + {1'b0, b_val};
    wire [8:0] alu_addi = {1'b0, a_val} + {1'b0, dec_i8};
    wire [8:0] alu_adc  = {1'b0, a_val} + {1'b0, b_val} + {8'd0, flag_c};
    wire [8:0] alu_sub  = {1'b0, a_val} - {1'b0, b_val};
    wire [8:0] alu_subi = {1'b0, a_val} - {1'b0, dec_i8};
    wire [8:0] alu_sbc  = {1'b0, a_val} - {1'b0, b_val} - {8'd0, ~flag_c};

    wire [7:0] res_and  = a_val & b_val;
    wire [7:0] res_andi = a_val & dec_i8;
    wire [7:0] res_or   = a_val | b_val;
    wire [7:0] res_ori  = a_val | dec_i8;
    wire [7:0] res_xor  = a_val ^ b_val;
    wire [7:0] res_shl  = {a_val[6:0], 1'b0};
    wire [7:0] res_shr  = {1'b0, a_val[7:1]};
    wire [7:0] res_rol  = {a_val[6:0], flag_c};
    wire [7:0] res_ror  = {flag_c, a_val[7:1]};

    // ------------------------------------------------------------------------
    // Sequential Control & Execution FSM
    // ------------------------------------------------------------------------
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            state       <= ST_IF_LO;
            pc          <= PC_RESET;
            ret_pc_lo   <= 8'h00;
            rd_latch    <= 3'd0;
            lo_latch    <= 8'h00;
            tmp_lo      <= 8'h00;
            bus_addr    <= PC_RESET;
            bus_wdata   <= 8'h00;
            bus_we      <= 1'b0;
            bus_req     <= 1'b0;
            flag_z      <= 1'b0;
            flag_c      <= 1'b0;
            flag_n      <= 1'b0;
            flag_v      <= 1'b0;
            flag_i      <= 1'b0;
            irq_pending <= 1'b0;
            halted_wai  <= 1'b0;
            halted      <= 1'b0;
            for (int i = 0; i < 7; i++) r[i] <= 8'h00;
            r[7]        <= SP_RESET;
        end else begin
            if (ce && !stall) begin
                bus_we  <= 1'b0;
                bus_req <= 1'b0;

                case (state)
                    ST_IF_LO: begin
                        if (halted) begin
                            state <= ST_IF_LO;
                        end else if (irq_pending && flag_i) begin
                            // Push PC_HI onto hardware stack ($0100 + SP--)
                            irq_pending <= 1'b0;
                            halted_wai  <= 1'b0;
                            bus_addr    <= {8'h01, r[7]};
                            bus_wdata   <= pc[15:8];
                            bus_we      <= 1'b1;
                            bus_req     <= 1'b1;
                            r[7]        <= r[7] - 8'd1;
                            state       <= ST_IRQ_PUSH_PCL;
                        end else if (halted_wai) begin
                            // Wake from WAI on any pending IRQ even when I == 0
                            if (irq_pending) begin
                                irq_pending <= 1'b0;
                                halted_wai  <= 1'b0;
                                bus_addr    <= pc;
                                bus_req     <= 1'b1;
                                pc          <= pc + 16'd1;
                                state       <= ST_IF_HI;
                            end else begin
                                state <= ST_IF_LO;
                            end
                        end else begin
                            bus_addr <= pc;
                            bus_req  <= 1'b1;
                            pc       <= pc + 16'd1;
                            state    <= ST_IF_HI;
                        end
                    end

                    ST_IF_HI: begin
                        lo_latch <= bus_rdata;
                        bus_addr <= pc;
                        bus_req  <= 1'b1;
                        pc       <= pc + 16'd1;
                        state    <= ST_EXEC;
                    end

                    ST_EXEC: begin
                        rd_latch <= dec_rd;

                        case (dec_op)
                            OP_NOP: state <= ST_IF_LO;

                            OP_LDI: begin
                                r[dec_rd] <= dec_i8;
                                flag_z    <= (dec_i8 == 8'h00);
                                flag_n    <= dec_i8[7];
                                state     <= ST_IF_LO;
                            end

                            OP_MOV: begin
                                r[dec_rd] <= b_val;
                                flag_z    <= (b_val == 8'h00);
                                flag_n    <= b_val[7];
                                state     <= ST_IF_LO;
                            end

                            OP_LDZ: begin
                                bus_addr <= {8'h00, dec_i8};
                                bus_req  <= 1'b1;
                                state    <= ST_MEM_RD;
                            end

                            OP_STZ: begin
                                bus_addr  <= {8'h00, dec_i8};
                                bus_wdata <= a_val;
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                state     <= ST_IF_LO;
                            end

                            OP_LD: begin
                                bus_addr <= p_mem + {10'd0, dec_o6};
                                bus_req  <= 1'b1;
                                state    <= ST_MEM_RD;
                            end

                            OP_ST: begin
                                bus_addr  <= p_mem + {10'd0, dec_o6};
                                bus_wdata <= a_val;
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                state     <= ST_IF_LO;
                            end

                            OP_LDI_P: begin
                                bus_addr <= p_mem;
                                bus_req  <= 1'b1;
                                if (dec_pid == 2'd0)      {r[0], r[1]} <= p_mem + 16'd1;
                                else if (dec_pid == 2'd1) {r[2], r[3]} <= p_mem + 16'd1;
                                else if (dec_pid == 2'd2) {r[4], r[5]} <= p_mem + 16'd1;
                                state    <= ST_MEM_RD;
                            end

                            OP_STI_P: begin
                                bus_addr  <= p_mem;
                                bus_wdata <= a_val;
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                if (dec_pid == 2'd0)      {r[0], r[1]} <= p_mem + 16'd1;
                                else if (dec_pid == 2'd1) {r[2], r[3]} <= p_mem + 16'd1;
                                else if (dec_pid == 2'd2) {r[4], r[5]} <= p_mem + 16'd1;
                                state     <= ST_IF_LO;
                            end

                            OP_PUSH: begin
                                bus_addr  <= {8'h01, r[7]};
                                bus_wdata <= a_val;
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                r[7]      <= r[7] - 8'd1;
                                state     <= ST_IF_LO;
                            end

                            OP_POP: begin
                                r[7]     <= r[7] + 8'd1;
                                bus_addr <= {8'h01, (r[7] + 8'd1)};
                                bus_req  <= 1'b1;
                                state    <= ST_MEM_RD;
                            end

                            OP_ADD: begin
                                r[dec_rd] <= alu_add[7:0];
                                flag_z    <= (alu_add[7:0] == 8'h00);
                                flag_c    <= alu_add[8];
                                flag_n    <= alu_add[7];
                                flag_v    <= (~(a_val[7] ^ b_val[7])) & (a_val[7] ^ alu_add[7]);
                                state     <= ST_IF_LO;
                            end

                            OP_ADDI: begin
                                r[dec_rd] <= alu_addi[7:0];
                                flag_z    <= (alu_addi[7:0] == 8'h00);
                                flag_c    <= alu_addi[8];
                                flag_n    <= alu_addi[7];
                                flag_v    <= (~(a_val[7] ^ dec_i8[7])) & (a_val[7] ^ alu_addi[7]);
                                state     <= ST_IF_LO;
                            end

                            OP_ADC: begin
                                r[dec_rd] <= alu_adc[7:0];
                                flag_z    <= (alu_adc[7:0] == 8'h00);
                                flag_c    <= alu_adc[8];
                                flag_n    <= alu_adc[7];
                                flag_v    <= (~(a_val[7] ^ b_val[7])) & (a_val[7] ^ alu_adc[7]);
                                state     <= ST_IF_LO;
                            end

                            OP_SUB: begin
                                r[dec_rd] <= alu_sub[7:0];
                                flag_z    <= (alu_sub[7:0] == 8'h00);
                                flag_c    <= ~alu_sub[8];
                                flag_n    <= alu_sub[7];
                                flag_v    <= (a_val[7] ^ b_val[7]) & (a_val[7] ^ alu_sub[7]);
                                state     <= ST_IF_LO;
                            end

                            OP_SUBI: begin
                                r[dec_rd] <= alu_subi[7:0];
                                flag_z    <= (alu_subi[7:0] == 8'h00);
                                flag_c    <= ~alu_subi[8];
                                flag_n    <= alu_subi[7];
                                flag_v    <= (a_val[7] ^ dec_i8[7]) & (a_val[7] ^ alu_subi[7]);
                                state     <= ST_IF_LO;
                            end

                            OP_SBC: begin
                                r[dec_rd] <= alu_sbc[7:0];
                                flag_z    <= (alu_sbc[7:0] == 8'h00);
                                flag_c    <= ~alu_sbc[8];
                                flag_n    <= alu_sbc[7];
                                flag_v    <= (a_val[7] ^ b_val[7]) & (a_val[7] ^ alu_sbc[7]);
                                state     <= ST_IF_LO;
                            end

                            OP_CMP: begin
                                flag_z <= (alu_sub[7:0] == 8'h00);
                                flag_c <= ~alu_sub[8];
                                flag_n <= alu_sub[7];
                                flag_v <= (a_val[7] ^ b_val[7]) & (a_val[7] ^ alu_sub[7]);
                                state  <= ST_IF_LO;
                            end

                            OP_CMPI: begin
                                flag_z <= (alu_subi[7:0] == 8'h00);
                                flag_c <= ~alu_subi[8];
                                flag_n <= alu_subi[7];
                                flag_v <= (a_val[7] ^ dec_i8[7]) & (a_val[7] ^ alu_subi[7]);
                                state  <= ST_IF_LO;
                            end

                            OP_AND: begin
                                r[dec_rd] <= res_and;
                                flag_z    <= (res_and == 8'h00);
                                flag_n    <= res_and[7];
                                state     <= ST_IF_LO;
                            end

                            OP_ANDI: begin
                                r[dec_rd] <= res_andi;
                                flag_z    <= (res_andi == 8'h00);
                                flag_n    <= res_andi[7];
                                state     <= ST_IF_LO;
                            end

                            OP_OR: begin
                                r[dec_rd] <= res_or;
                                flag_z    <= (res_or == 8'h00);
                                flag_n    <= res_or[7];
                                state     <= ST_IF_LO;
                            end

                            OP_ORI: begin
                                r[dec_rd] <= res_ori;
                                flag_z    <= (res_ori == 8'h00);
                                flag_n    <= res_ori[7];
                                state     <= ST_IF_LO;
                            end

                            OP_XOR: begin
                                r[dec_rd] <= res_xor;
                                flag_z    <= (res_xor == 8'h00);
                                flag_n    <= res_xor[7];
                                state     <= ST_IF_LO;
                            end

                            OP_SHL: begin
                                flag_c    <= a_val[7];
                                r[dec_rd] <= res_shl;
                                flag_z    <= (res_shl == 8'h00);
                                flag_n    <= res_shl[7];
                                state     <= ST_IF_LO;
                            end

                            OP_SHR: begin
                                flag_c    <= a_val[0];
                                r[dec_rd] <= res_shr;
                                flag_z    <= (res_shr == 8'h00);
                                flag_n    <= res_shr[7];
                                state     <= ST_IF_LO;
                            end

                            OP_ROL: begin
                                flag_c    <= a_val[7];
                                r[dec_rd] <= res_rol;
                                flag_z    <= (res_rol == 8'h00);
                                flag_n    <= res_rol[7];
                                state     <= ST_IF_LO;
                            end

                            OP_ROR: begin
                                flag_c    <= a_val[0];
                                r[dec_rd] <= res_ror;
                                flag_z    <= (res_ror == 8'h00);
                                flag_n    <= res_ror[7];
                                state     <= ST_IF_LO;
                            end

                            OP_BR: begin
                                if (cond_met(dec_rd))
                                    pc <= pc + {{8{dec_i8[7]}}, dec_i8};
                                state <= ST_IF_LO;
                            end

                            OP_JMP: begin
                                pc    <= p_jmp;
                                state <= ST_IF_LO;
                            end

                            OP_CALL: begin
                                bus_addr  <= {8'h01, r[7]};
                                bus_wdata <= pc[15:8];
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                r[7]      <= r[7] - 8'd1;
                                ret_pc_lo <= pc[7:0];
                                pc        <= p_jmp;
                                state     <= ST_CALL_PUSH_PCL;
                            end

                            OP_SYS: begin
                                case (dec_i8[2:0])
                                    SYS_CLI: begin
                                        flag_i <= 1'b0;
                                        state  <= ST_IF_LO;
                                    end
                                    SYS_SEI: begin
                                        flag_i <= 1'b1;
                                        state  <= ST_IF_LO;
                                    end
                                    SYS_RET: begin
                                        r[7]     <= r[7] + 8'd1;
                                        bus_addr <= {8'h01, (r[7] + 8'd1)};
                                        bus_req  <= 1'b1;
                                        state    <= ST_POP_PCH_JUMP;
                                    end
                                    SYS_RETI: begin
                                        r[7]     <= r[7] + 8'd1;
                                        bus_addr <= {8'h01, (r[7] + 8'd1)};
                                        bus_req  <= 1'b1;
                                        state    <= ST_POP_FLAGS;
                                    end
                                    SYS_WAI: begin
                                        halted_wai <= 1'b1;
                                        state      <= ST_IF_LO;
                                    end
                                    SYS_HLT: begin
                                        halted <= 1'b1;
                                        state  <= ST_IF_LO;
                                    end
                                    default: state <= ST_IF_LO;
                                endcase
                            end

                            default: state <= ST_IF_LO;
                        endcase
                    end

                    ST_MEM_RD: begin
                        r[rd_latch] <= bus_rdata;
                        flag_z      <= (bus_rdata == 8'h00);
                        flag_n      <= bus_rdata[7];
                        state       <= ST_IF_LO;
                    end

                    ST_CALL_PUSH_PCL: begin
                        bus_addr  <= {8'h01, r[7]};
                        bus_wdata <= ret_pc_lo;
                        bus_we    <= 1'b1;
                        bus_req   <= 1'b1;
                        r[7]      <= r[7] - 8'd1;
                        state     <= ST_IF_LO;
                    end

                    ST_POP_FLAGS: begin
                        flag_z   <= bus_rdata[0];
                        flag_c   <= bus_rdata[1];
                        flag_n   <= bus_rdata[2];
                        flag_v   <= bus_rdata[3];
                        flag_i   <= bus_rdata[4];
                        r[7]     <= r[7] + 8'd1;
                        bus_addr <= {8'h01, (r[7] + 8'd1)};
                        bus_req  <= 1'b1;
                        state    <= ST_POP_PCH_JUMP;
                    end

                    ST_POP_PCH_JUMP: begin
                        tmp_lo   <= bus_rdata;
                        r[7]     <= r[7] + 8'd1;
                        bus_addr <= {8'h01, (r[7] + 8'd1)};
                        bus_req  <= 1'b1;
                        state    <= ST_POP_PCL;
                    end

                    ST_POP_PCL: begin
                        pc    <= {bus_rdata, tmp_lo};
                        state <= ST_IF_LO;
                    end

                    ST_IRQ_PUSH_PCL: begin
                        bus_addr  <= {8'h01, r[7]};
                        bus_wdata <= pc[7:0];
                        bus_we    <= 1'b1;
                        bus_req   <= 1'b1;
                        r[7]      <= r[7] - 8'd1;
                        state     <= ST_IRQ_PUSH_FLG;
                    end

                    ST_IRQ_PUSH_FLG: begin
                        bus_addr  <= {8'h01, r[7]};
                        bus_wdata <= flags_pack;
                        bus_we    <= 1'b1;
                        bus_req   <= 1'b1;
                        r[7]      <= r[7] - 8'd1;
                        flag_i    <= 1'b0;
                        state     <= ST_IRQ_VEC_LO;
                    end

                    ST_IRQ_VEC_LO: begin
                        bus_addr <= IRQ_VEC_LO;
                        bus_req  <= 1'b1;
                        state    <= ST_IRQ_VEC_HI;
                    end

                    ST_IRQ_VEC_HI: begin
                        tmp_lo   <= bus_rdata;
                        bus_addr <= IRQ_VEC_HI;
                        bus_req  <= 1'b1;
                        state    <= ST_POP_PCL;
                    end

                    default: state <= ST_IF_LO;
                endcase
            end

            // Capture IRQ pulses on any subtick so no peripheral pulse is lost.  This comes after the state machine
            // so a pulse on the very clock where the CPU takes (or wakes for) another interrupt wins over that
            // clear (decision 37): only the link in slave mode can pulse on a ce clock, as it follows an outside clock.
            if (irq)
                irq_pending <= 1'b1;
        end
    end

endmodule
`default_nettype wire
