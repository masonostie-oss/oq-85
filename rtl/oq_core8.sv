// ============================================================================
// OQ-CORE8: 8-Bit Load/Store RISC CPU Core (Fixed 16-Bit Little-Endian Words)
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_core8 (
    input  logic        clk,
    input  logic        reset_n,
    input  logic        stall,
    input  logic        irq,
    output logic [15:0] bus_addr,
    output logic [7:0]  bus_wdata,
    input  logic [7:0]  bus_rdata,
    output logic        bus_we,
    output logic        bus_req
);

    // ------------------------------------------------------------------------
    // Architectural State: R0-R7 (R7 = SP into $0100-$01FF), PC, FLAGS
    // FLAGS layout: [7:5] reserved, [4] I, [3] V, [2] N, [1] C, [0] Z
    // ------------------------------------------------------------------------
    logic [7:0]  r [0:7];
    logic [15:0] pc;
    logic [15:0] ret_pc;     // Saved return address for CALL
    logic [15:0] ir;
    logic [7:0]  lo_latch;
    logic [7:0]  tmp_lo;     // Holds popped low byte for 16-bit RET/RETI
    logic [7:0]  tmp_flags;  // Holds popped FLAGS byte for RETI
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
    logic [8:0] alu_tmp;

    function automatic logic [15:0] get_ptr(input logic [1:0] sel);
        case (sel)
            2'd0:    get_ptr = p0;
            2'd1:    get_ptr = p1;
            2'd2:    get_ptr = p2;
            default: get_ptr = {r[6], r[7]};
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

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            state       <= ST_IF_LO;
            pc          <= 16'hC000;
            ret_pc      <= 16'h0000;
            ir          <= 16'h0000;
            lo_latch    <= 8'h00;
            tmp_lo      <= 8'h00;
            tmp_flags   <= 8'h00;
            bus_addr    <= 16'hC000;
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
            for (int i = 0; i < 8; i++) r[i] <= 8'h00;
        end else if (!stall) begin
            if (irq)
                irq_pending <= 1'b1;

            bus_we  <= 1'b0;
            bus_req <= 1'b0;

            case (state)
                ST_IF_LO: begin
                    if (irq_pending && flag_i) begin
                        // Push PC_HI first onto stack ($0100 + SP--)
                        irq_pending <= 1'b0;
                        halted_wai  <= 1'b0;
                        bus_addr    <= {8'h01, r[7]};
                        bus_wdata   <= pc[15:8];
                        bus_we      <= 1'b1;
                        bus_req     <= 1'b1;
                        r[7]        <= r[7] - 8'd1;
                        state       <= ST_IRQ_PUSH_PCL;
                    end else if (halted_wai) begin
                        // Stay halted in WAI until an IRQ wakes the core
                        state <= ST_IF_LO;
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
                    ir <= {bus_rdata, lo_latch};
                    begin
                        logic [4:0]  op;
                        logic [2:0]  rd, rs, cnd;
                        logic [1:0]  pid;
                        logic [5:0]  o6;
                        logic [7:0]  i8, a_val, b_val, res8;
                        logic [15:0] p_val, next_pc;

                        op      = bus_rdata[7:3];
                        rd      = bus_rdata[2:0];
                        cnd     = bus_rdata[2:0];
                        rs      = lo_latch[7:5];
                        pid     = lo_latch[7:6];
                        o6      = lo_latch[5:0];
                        i8      = lo_latch;
                        a_val   = r[rd];
                        b_val   = r[rs];
                        p_val   = get_ptr(pid);
                        next_pc = pc;

                        case (op)
                            5'h00: state <= ST_IF_LO; // NOP

                            5'h01: begin // LDI Rd, #imm8
                                r[rd]  <= i8;
                                flag_z <= (i8 == 8'h00);
                                flag_n <= i8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h02: begin // MOV Rd, Rs
                                r[rd]  <= b_val;
                                flag_z <= (b_val == 8'h00);
                                flag_n <= b_val[7];
                                state  <= ST_IF_LO;
                            end

                            5'h03: begin // LDZ Rd, zp8
                                bus_addr <= {8'h00, i8};
                                bus_req  <= 1'b1;
                                state    <= ST_MEM_RD;
                            end

                            5'h04: begin // STZ Rd, zp8
                                bus_addr  <= {8'h00, i8};
                                bus_wdata <= a_val;
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                state     <= ST_IF_LO;
                            end

                            5'h05: begin // LD Rd, [Ptr + off6]
                                bus_addr <= p_val + {10'd0, o6};
                                bus_req  <= 1'b1;
                                state    <= ST_MEM_RD;
                            end

                            5'h06: begin // ST Rd, [Ptr + off6]
                                bus_addr  <= p_val + {10'd0, o6};
                                bus_wdata <= a_val;
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                state     <= ST_IF_LO;
                            end

                            5'h07: begin // LDI_P Rd, [Ptr]+
                                bus_addr <= p_val;
                                bus_req  <= 1'b1;
                                if (pid == 2'd0)      {r[0], r[1]} <= p_val + 16'd1;
                                else if (pid == 2'd1) {r[2], r[3]} <= p_val + 16'd1;
                                else if (pid == 2'd2) {r[4], r[5]} <= p_val + 16'd1;
                                state    <= ST_MEM_RD;
                            end

                            5'h08: begin // STI_P Rd, [Ptr]+
                                bus_addr  <= p_val;
                                bus_wdata <= a_val;
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                if (pid == 2'd0)      {r[0], r[1]} <= p_val + 16'd1;
                                else if (pid == 2'd1) {r[2], r[3]} <= p_val + 16'd1;
                                else if (pid == 2'd2) {r[4], r[5]} <= p_val + 16'd1;
                                state     <= ST_IF_LO;
                            end

                            5'h09: begin // PUSH Rd ($0100 + SP--)
                                bus_addr  <= {8'h01, r[7]};
                                bus_wdata <= a_val;
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                r[7]      <= r[7] - 8'd1;
                                state     <= ST_IF_LO;
                            end

                            5'h0A: begin // POP Rd (++SP -> $0100 + SP)
                                r[7]     <= r[7] + 8'd1;
                                bus_addr <= {8'h01, (r[7] + 8'd1)};
                                bus_req  <= 1'b1;
                                state    <= ST_MEM_RD;
                            end

                            5'h0B: begin // ADD Rd, Rs
                                alu_tmp = {1'b0, a_val} + {1'b0, b_val};
                                res8    = alu_tmp[7:0];
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_c <= alu_tmp[8];
                                flag_n <= res8[7];
                                flag_v <= (~(a_val[7] ^ b_val[7])) & (a_val[7] ^ res8[7]);
                                state  <= ST_IF_LO;
                            end

                            5'h0C: begin // ADDI Rd, #imm8
                                alu_tmp = {1'b0, a_val} + {1'b0, i8};
                                res8    = alu_tmp[7:0];
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_c <= alu_tmp[8];
                                flag_n <= res8[7];
                                flag_v <= (~(a_val[7] ^ i8[7])) & (a_val[7] ^ res8[7]);
                                state  <= ST_IF_LO;
                            end

                            5'h0D: begin // ADC Rd, Rs
                                alu_tmp = {1'b0, a_val} + {1'b0, b_val} + {8'd0, flag_c};
                                res8    = alu_tmp[7:0];
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_c <= alu_tmp[8];
                                flag_n <= res8[7];
                                flag_v <= (~(a_val[7] ^ b_val[7])) & (a_val[7] ^ res8[7]);
                                state  <= ST_IF_LO;
                            end

                            5'h0E: begin // SUB Rd, Rs
                                alu_tmp = {1'b0, a_val} - {1'b0, b_val};
                                res8    = alu_tmp[7:0];
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_c <= ~alu_tmp[8];
                                flag_n <= res8[7];
                                flag_v <= (a_val[7] ^ b_val[7]) & (a_val[7] ^ res8[7]);
                                state  <= ST_IF_LO;
                            end

                            5'h0F: begin // SUBI Rd, #imm8
                                alu_tmp = {1'b0, a_val} - {1'b0, i8};
                                res8    = alu_tmp[7:0];
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_c <= ~alu_tmp[8];
                                flag_n <= res8[7];
                                flag_v <= (a_val[7] ^ i8[7]) & (a_val[7] ^ res8[7]);
                                state  <= ST_IF_LO;
                            end

                            5'h10: begin // SBC Rd, Rs
                                alu_tmp = {1'b0, a_val} - {1'b0, b_val} - {8'd0, ~flag_c};
                                res8    = alu_tmp[7:0];
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_c <= ~alu_tmp[8];
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h11: begin // CMP Rd, Rs
                                alu_tmp = {1'b0, a_val} - {1'b0, b_val};
                                flag_z <= (alu_tmp[7:0] == 8'h00);
                                flag_c <= ~alu_tmp[8];
                                flag_n <= alu_tmp[7];
                                state  <= ST_IF_LO;
                            end

                            5'h12: begin // CMPI Rd, #imm8
                                alu_tmp = {1'b0, a_val} - {1'b0, i8};
                                flag_z <= (alu_tmp[7:0] == 8'h00);
                                flag_c <= ~alu_tmp[8];
                                flag_n <= alu_tmp[7];
                                state  <= ST_IF_LO;
                            end

                            5'h13: begin // AND Rd, Rs
                                res8   = a_val & b_val;
                                r[rd] <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h14: begin // ANDI Rd, #imm8
                                res8   = a_val & i8;
                                r[rd] <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h15: begin // OR Rd, Rs
                                res8   = a_val | b_val;
                                r[rd] <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h16: begin // ORI Rd, #imm8
                                res8   = a_val | i8;
                                r[rd] <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h17: begin // XOR Rd, Rs
                                res8   = a_val ^ b_val;
                                r[rd] <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h18: begin // SHL Rd
                                flag_c <= a_val[7];
                                res8    = {a_val[6:0], 1'b0};
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h19: begin // SHR Rd
                                flag_c <= a_val[0];
                                res8    = {1'b0, a_val[7:1]};
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h1A: begin // ROL Rd (through Carry)
                                flag_c <= a_val[7];
                                res8    = {a_val[6:0], flag_c};
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h1B: begin // ROR Rd (through Carry)
                                flag_c <= a_val[0];
                                res8    = {flag_c, a_val[7:1]};
                                r[rd]  <= res8;
                                flag_z <= (res8 == 8'h00);
                                flag_n <= res8[7];
                                state  <= ST_IF_LO;
                            end

                            5'h1C: begin // BR cond, rel8
                                if (cond_met(cnd))
                                    pc <= next_pc + {{8{i8[7]}}, i8};
                                state <= ST_IF_LO;
                            end

                            5'h1D: begin // JMP Ptr (pid in i8[1:0])
                                pc    <= get_ptr(i8[1:0]);
                                state <= ST_IF_LO;
                            end

                            5'h1E: begin // CALL Ptr: push return PC_HI, save ret_pc, jump to Ptr
                                bus_addr  <= {8'h01, r[7]};
                                bus_wdata <= next_pc[15:8];
                                bus_we    <= 1'b1;
                                bus_req   <= 1'b1;
                                r[7]      <= r[7] - 8'd1;
                                ret_pc    <= next_pc;
                                pc        <= get_ptr(i8[1:0]);
                                state     <= ST_CALL_PUSH_PCL;
                            end

                            5'h1F: begin // SYS: 0=CLI, 1=SEI, 2=RET, 3=RETI, 4=WAI
                                case (i8[2:0])
                                    3'd0: begin
                                        flag_i <= 1'b0;
                                        state  <= ST_IF_LO;
                                    end
                                    3'd1: begin
                                        flag_i <= 1'b1;
                                        state  <= ST_IF_LO;
                                    end
                                    3'd2: begin // RET: pop PC_LO, then PC_HI
                                        r[7]     <= r[7] + 8'd1;
                                        bus_addr <= {8'h01, (r[7] + 8'd1)};
                                        bus_req  <= 1'b1;
                                        state    <= ST_POP_PCH_JUMP;
                                    end
                                    3'd3: begin // RETI: pop FLAGS, then PC_LO, then PC_HI
                                        r[7]     <= r[7] + 8'd1;
                                        bus_addr <= {8'h01, (r[7] + 8'd1)};
                                        bus_req  <= 1'b1;
                                        state    <= ST_POP_FLAGS;
                                    end
                                    3'd4: begin // WAI
                                        halted_wai <= 1'b1;
                                        state      <= ST_IF_LO;
                                    end
                                    default: state <= ST_IF_LO;
                                endcase
                            end

                            default: state <= ST_IF_LO;
                        endcase
                    end
                end

                ST_MEM_RD: begin
                    r[ir[10:8]] <= bus_rdata;
                    flag_z      <= (bus_rdata == 8'h00);
                    flag_n      <= bus_rdata[7];
                    state       <= ST_IF_LO;
                end

                ST_CALL_PUSH_PCL: begin
                    bus_addr  <= {8'h01, r[7]};
                    bus_wdata <= ret_pc[7:0];
                    bus_we    <= 1'b1;
                    bus_req   <= 1'b1;
                    r[7]      <= r[7] - 8'd1;
                    state     <= ST_IF_LO;
                end

                ST_POP_FLAGS: begin
                    tmp_flags <= bus_rdata;
                    flag_z    <= bus_rdata[0];
                    flag_c    <= bus_rdata[1];
                    flag_n    <= bus_rdata[2];
                    flag_v    <= bus_rdata[3];
                    flag_i    <= bus_rdata[4];
                    r[7]      <= r[7] + 8'd1;
                    bus_addr  <= {8'h01, (r[7] + 8'd1)};
                    bus_req   <= 1'b1;
                    state     <= ST_POP_PCH_JUMP;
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
                    flag_i    <= 1'b0; // Mask further IRQs inside handler
                    state     <= ST_IRQ_VEC_LO;
                end

                ST_IRQ_VEC_LO: begin
                    bus_addr <= 16'hFFFE;
                    bus_req  <= 1'b1;
                    state    <= ST_IRQ_VEC_HI;
                end

                ST_IRQ_VEC_HI: begin
                    tmp_lo   <= bus_rdata;
                    bus_addr <= 16'hFFFF;
                    bus_req  <= 1'b1;
                    state    <= ST_POP_PCL;
                end

                default: state <= ST_IF_LO;
            endcase
        end
    end

endmodule
`default_nettype wire