`timescale 1ns/1ps
`default_nettype none
// Independent self-test for oq_core8 (written for the check-up, not part of the user's repo)
module tb_core8;
    import oq85_pkg::*;
    `include "spec_cycles.svh"

    parameter int CE_DIV = 1;

    logic clk = 0, reset_n = 0, stall = 0, irq = 0;
    logic ce = 1;
    wire [15:0] a;
    wire [7:0]  wd;
    wire        we, req, halted;
    logic [7:0] rd;
    logic [7:0] mem [0:65535];
    logic       garble = 0;

    oq_core8 dut (.clk(clk), .ce(ce), .reset_n(reset_n), .stall(stall), .irq(irq),
                  .bus_addr(a), .bus_wdata(wd), .bus_rdata(rd), .bus_we(we),
                  .bus_req(req), .halted(halted));

    assign rd = garble ? 8'hA5 : mem[a];
    always @(posedge clk) if (we && !garble) mem[a] <= wd;

    always #5 clk = ~clk;

    // ce generator
    int ce_cnt = 0;
    always @(negedge clk) begin
        ce_cnt <= (ce_cnt + 1) % CE_DIV;
        ce     <= (ce_cnt == CE_DIV-1);
    end

    // entry log
    int cyc = 0;
    int ent_cyc [0:4095];
    int ent_pc  [0:4095];
    int n_ent = 0;
    int prev_state = 1;
    always @(posedge clk) if (reset_n && ce) begin
        cyc <= cyc + 1;
        if (dut.state == 0 && prev_state != 0 && !dut.halted && n_ent < 4095) begin
            ent_cyc[n_ent] = cyc;
            ent_pc[n_ent]  = dut.pc;
            n_ent++;
        end
        prev_state <= int'(dut.state);
    end

    int errors = 0;
    int checks = 0;
    task automatic chk(input string what, input int got, input int exp);
        checks++;
        if (got !== exp) begin
            errors++;
            $display("  FAIL %-34s got=0x%0h exp=0x%0h", what, got, exp);
        end
    endtask

    // ---------------- tiny assembler ----------------
    int pcw;
    int exp_q [0:4095];
    int n_exp;
    task automatic prog_begin();
        for (int i = 0; i < 65536; i += 2) begin mem[i] = 8'h05; mem[i+1] = 8'hF8; end // HLT everywhere
        pcw = 16'hC000; n_exp = 0;
        mem[16'hFFFE] = 8'h00; mem[16'hFFFF] = 8'hC1;  // IRQ vector -> $C100
    endtask
    task automatic emit(input [4:0] op, input [2:0] r, input [7:0] lo);
        mem[pcw] = lo; mem[pcw+1] = {op, r}; pcw += 2;
        exp_q[n_exp++] = (op == OP_SYS) ? EXP_SYS[lo[2:0]] : EXP_CYC[op];
    endtask
    task automatic emit_nc(input [4:0] op, input [2:0] r, input [7:0] lo);
        mem[pcw] = lo; mem[pcw+1] = {op, r}; pcw += 2;   // no cycle expectation
    endtask
    task automatic hlt(); emit(OP_SYS, 0, 8'd5); endtask

    task automatic run_prog(input int max_cycles);
        reset_n = 0; stall = 0; irq = 0; n_ent = 0; cyc = 0; prev_state = 1; ce_cnt = 0;
        repeat (4) @(posedge clk);
        #1 reset_n = 1;
        for (int i = 0; i < max_cycles * CE_DIV && !halted; i++) @(posedge clk);
        repeat (3 * CE_DIV) @(posedge clk);
    endtask

    // register / flag peeks
    function automatic int R(input int i); return int'(dut.r[i]); endfunction
    function automatic int F(); return int'(dut.flags_pack); endfunction

    function automatic int fz(); return int'(dut.flag_z); endfunction
    function automatic int fc(); return int'(dut.flag_c); endfunction
    function automatic int fn(); return int'(dut.flag_n); endfunction
    function automatic int fv(); return int'(dut.flag_v); endfunction

    task automatic flagchk(input string nm, input int z, input int c, input int n, input int v);
        chk({nm," Z"}, fz(), z); chk({nm," C"}, fc(), c); chk({nm," N"}, fn(), n); chk({nm," V"}, fv(), v);
    endtask

    // ---------------- tests ----------------
    initial begin
        $display("== oq_core8 self-test, CE_DIV=%0d ==", CE_DIV);

        // ---- T0 reset state
        prog_begin(); hlt();
        reset_n = 0; repeat (3) @(posedge clk); #1;
        chk("reset pc",  dut.pc, PC_RESET);
        chk("reset R7",  R(7), 8'hFF);
        chk("reset R0",  R(0), 0);
        chk("reset flags", F(), 0);

        // ---- T1 cycle count of every opcode against spec table
        prog_begin();
        emit(OP_LDI,  0, 8'h02); emit(OP_LDI, 1, 8'h00);     // P0 = $0200
        emit(OP_LDI,  2, 8'h03); emit(OP_LDI, 3, 8'h00);     // P1 = $0300
        emit(OP_LDI,  6, 8'h55);
        emit(OP_NOP,  0, 0);
        emit(OP_MOV,  4, 8'hC0);                              // MOV R4,R6
        emit(OP_LDZ,  4, 8'h10);
        emit(OP_STZ,  4, 8'h10);
        emit(OP_LD,   4, 8'h00);                              // LD R4,[P0+0]
        emit(OP_ST,   4, 8'h01);
        emit(OP_LDI_P,4, 8'h40);                              // LDI_P R4,[P1]
        emit(OP_STI_P,4, 8'h40);
        emit(OP_PUSH, 6, 0);
        emit(OP_POP,  4, 0);
        emit(OP_ADD,  4, 8'hC0); emit(OP_ADDI,4, 8'h01); emit(OP_ADC,4, 8'hC0);
        emit(OP_SUB,  4, 8'hC0); emit(OP_SUBI,4, 8'h01); emit(OP_SBC,4, 8'hC0);
        emit(OP_CMP,  4, 8'hC0); emit(OP_CMPI,4, 8'h01);
        emit(OP_AND,  4, 8'hC0); emit(OP_ANDI,4, 8'hF0); emit(OP_OR, 4, 8'hC0); emit(OP_ORI,4, 8'h0F); emit(OP_XOR,4, 8'hC0);
        emit(OP_SHL,  4, 0); emit(OP_SHR,4, 0); emit(OP_ROL,4, 0); emit(OP_ROR,4, 0);
        emit(OP_BR,   7, 8'h00);                              // BRA +0 (taken)
        emit(OP_BR,   0, 8'h00);                              // BEQ +0
        emit(OP_BR,   1, 8'h00);                              // BNE +0
        emit(OP_SYS,  0, 8'd0); emit(OP_SYS, 0, 8'd1); emit(OP_SYS, 0, 8'd0);   // CLI SEI CLI
        // JMP P2 -> next instruction + 0 (target = pc after the 3 insns below)
        emit(OP_LDI, 4, 8'hC0); emit(OP_LDI, 5, 8'(pcw + 4));  // P2 = addr just after JMP
        emit(OP_JMP, 0, 8'd2);
        // CALL P2 -> subroutine at X+4, BRA over it
        begin
            int x;
            emit(OP_LDI, 4, 8'hC0); emit(OP_LDI, 5, 8'(pcw + 6));
            x = pcw;
            emit(OP_CALL, 0, 8'd2);                           // at x; target x+4
            emit(OP_BR,   7, 8'h02);                          // at x+2: skip RET
            emit(OP_SYS,  0, 8'd2);                           // at x+4: RET (5 cycles)
            // RET is executed once (at the callee) -> exp_q entry for the RET is in order after CALL?
            // order of execution: CALL, RET, BRA  -> fix expectation order
            exp_q[n_exp-3] = EXP_CYC[OP_CALL];
            exp_q[n_exp-2] = EXP_CYC[OP_BR];
            exp_q[n_exp-1] = EXP_SYS[2];
            // executed order is CALL(x), RET(x+4), BRA(x+2): swap last two
            begin int t; t = exp_q[n_exp-2]; exp_q[n_exp-2] = exp_q[n_exp-1]; exp_q[n_exp-1] = t; end
        end
        // RETI needs a valid frame on the stack: push flags, PCL, PCH manually via PUSH
        emit(OP_LDI, 6, 8'hC0);  emit(OP_PUSH, 6, 0);         // PCH
        emit(OP_LDI, 6, 8'(pcw + 2*4 + 2)); emit(OP_PUSH, 6, 0); // PCL: address after RETI
        emit(OP_LDI, 6, 8'h10);  emit(OP_PUSH, 6, 0);         // flags
        emit(OP_SYS, 0, 8'd3);                                // RETI (6 cycles)
        hlt();
        run_prog(2000);
        $display("  T1: executed %0d instruction entries", n_ent);
        for (int i = 0; i + 1 < n_ent && i < n_exp; i++) begin
            int d; d = ent_cyc[i+1] - ent_cyc[i];
            if (d !== exp_q[i]) begin
                errors++;
                $display("  FAIL cycles insn#%0d pc=%04h  measured=%0d  spec=%0d  op=%0h", i, ent_pc[i], d, exp_q[i], mem[ent_pc[i]+1] >> 3);
            end
            checks++;
        end
        chk("T1 halted", int'(halted), 1);
        chk("T1 R7 balanced", R(7), 8'hFF);

        // ---- T2 flag semantics
        prog_begin(); emit(OP_LDI,6,8'h80); emit(OP_SUBI,6,8'h01); hlt(); run_prog(50);
        chk("SUBI 80-1 result", R(6), 8'h7F); flagchk("SUBI 80-1", 0,1,0,1);

        prog_begin(); emit(OP_LDI,6,8'h7F); emit(OP_ADDI,6,8'h01); hlt(); run_prog(50);
        chk("ADDI 7F+1 result", R(6), 8'h80); flagchk("ADDI 7F+1", 0,0,1,1);

        prog_begin(); emit(OP_LDI,6,8'hFF); emit(OP_ADDI,6,8'h01); hlt(); run_prog(50);
        chk("ADDI FF+1 result", R(6), 8'h00); flagchk("ADDI FF+1", 1,1,0,0);

        prog_begin(); emit(OP_LDI,6,8'h00); emit(OP_SUBI,6,8'h01); hlt(); run_prog(50);
        chk("SUBI 00-1 result", R(6), 8'hFF); flagchk("SUBI 00-1", 0,0,1,0);

        prog_begin(); emit(OP_LDI,0,8'h80); emit(OP_LDI,1,8'h01); emit(OP_CMP,0,8'h20); hlt(); run_prog(50);
        chk("CMP keeps Rd", R(0), 8'h80); flagchk("CMP 80,01", 0,1,0,1);

        prog_begin(); emit(OP_LDI,0,8'h80); emit(OP_CMPI,0,8'h01); hlt(); run_prog(50);
        chk("CMPI keeps Rd", R(0), 8'h80); flagchk("CMPI 80,01", 0,1,0,1);

        prog_begin(); emit(OP_LDI,0,8'h05); emit(OP_CMPI,0,8'h05); hlt(); run_prog(50);
        flagchk("CMPI 5,5", 1,1,0,0);

        // SBC with carry set (no borrow): 80 - 01 - 0 = 7F, V=1
        prog_begin(); emit(OP_LDI,0,8'h80); emit(OP_LDI,1,8'h01); emit(OP_SUBI,2,8'h00); emit(OP_SBC,0,8'h20); hlt(); run_prog(50);
        chk("SBC C=1 result", R(0), 8'h7F); flagchk("SBC C=1", 0,1,0,1);
        // SBC with carry clear (borrow): 01 - 00 - 1 = 00
        prog_begin(); emit(OP_LDI,0,8'h01); emit(OP_LDI,1,8'h00); emit(OP_ADDI,2,8'h00); emit(OP_SBC,0,8'h20); hlt(); run_prog(50);
        chk("SBC C=0 result", R(0), 8'h00); flagchk("SBC C=0", 1,1,0,0);
        // ADC 7F + 00 + C(1) = 80, V=1
        prog_begin(); emit(OP_LDI,0,8'h7F); emit(OP_LDI,1,8'h00); emit(OP_LDI,2,8'hFF); emit(OP_ADDI,2,8'h01); emit(OP_ADC,0,8'h20); hlt(); run_prog(50);
        chk("ADC result", R(0), 8'h80); flagchk("ADC 7F+0+1", 0,0,1,1);

        // shifts / rotates
        prog_begin(); emit(OP_LDI,0,8'h81); emit(OP_SHL,0,0); hlt(); run_prog(50);
        chk("SHL", R(0), 8'h02); flagchk("SHL 81", 0,1,0,0);
        prog_begin(); emit(OP_LDI,0,8'h81); emit(OP_SHR,0,0); hlt(); run_prog(50);
        chk("SHR", R(0), 8'h40); flagchk("SHR 81", 0,1,0,0);
        prog_begin(); emit(OP_LDI,0,8'h81); emit(OP_LDI,1,8'hFF); emit(OP_ADDI,1,8'h01); emit(OP_ROL,0,0); hlt(); run_prog(50);
        chk("ROL (C=1)", R(0), 8'h03); flagchk("ROL 81 C=1", 0,1,0,0);
        prog_begin(); emit(OP_LDI,0,8'h02); emit(OP_LDI,1,8'hFF); emit(OP_ADDI,1,8'h01); emit(OP_ROR,0,0); hlt(); run_prog(50);
        chk("ROR (C=1)", R(0), 8'h81); flagchk("ROR 02 C=1", 0,0,1,0);

        // logic keeps C and V
        prog_begin(); emit(OP_LDI,1,8'h7F); emit(OP_ADDI,1,8'h01); emit(OP_LDI,0,8'hF0); emit(OP_ANDI,0,8'h0F); hlt(); run_prog(50);
        chk("ANDI result", R(0), 0); flagchk("ANDI keeps C,V", 1,0,0,1);

        // ---- T3 branches (taken: R3 stays 0; not taken: R3 becomes 1)
        begin
            // cond, flag setup instruction(s), expected taken
            // Z set: SUBI R2 #0 after LDI 0 -> Z=1,C=1,N=0,V=0 ; Z clear: LDI R2 #1; SUBI 0 -> Z=0,C=1
            for (int c = 0; c < 8; c++) begin
                for (int t = 0; t < 2; t++) begin
                    int taken_exp;
                    prog_begin();
                    emit_nc(OP_LDI,3,8'h00);
                    case (c)
                        0: begin emit_nc(OP_LDI,2,t?8'h00:8'h01); emit_nc(OP_CMPI,2,8'h00); taken_exp = t; end        // BEQ
                        1: begin emit_nc(OP_LDI,2,t?8'h01:8'h00); emit_nc(OP_CMPI,2,8'h00); taken_exp = t; end        // BNE
                        2: begin emit_nc(OP_LDI,2,t?8'h05:8'h01); emit_nc(OP_CMPI,2,8'h03); taken_exp = t; end        // BCS (no borrow)
                        3: begin emit_nc(OP_LDI,2,t?8'h01:8'h05); emit_nc(OP_CMPI,2,8'h03); taken_exp = t; end        // BCC
                        4: begin emit_nc(OP_LDI,2,t?8'h80:8'h01); emit_nc(OP_CMPI,2,8'h00); taken_exp = t; end        // BMI
                        5: begin emit_nc(OP_LDI,2,t?8'h01:8'h80); emit_nc(OP_CMPI,2,8'h00); taken_exp = t; end        // BPL
                        6: begin emit_nc(OP_LDI,2,t?8'h80:8'h01); emit_nc(OP_CMPI,2,t?8'h01:8'h01); taken_exp = t; end // BVS: 80-01 -> V=1 ; t=0 -> 01-01 V=0
                        7: begin emit_nc(OP_NOP,0,0); taken_exp = 1; end                                              // BRA always
                    endcase
                    emit_nc(OP_BR, c[2:0], 8'h02);   // skip the next insn if taken
                    emit_nc(OP_LDI,3,8'h01);
                    hlt(); run_prog(100);
                    if (c == 7 && t == 1) continue;
                    chk($sformatf("BR cond %0d taken=%0d", c, t), R(3), taken_exp ? 0 : 1);
                end
            end
            // backward branch loop
            prog_begin(); emit_nc(OP_LDI,0,8'h05); emit_nc(OP_LDI,1,8'h00);
            emit_nc(OP_ADDI,1,8'h02); emit_nc(OP_SUBI,0,8'h01); emit_nc(OP_BR,1,8'hFA);   // BNE -6 -> ADDI
            hlt(); run_prog(200);
            chk("loop R0", R(0), 0); chk("loop R1", R(1), 10);
        end

        // ---- T4 stack / call / ret
        prog_begin();
        emit_nc(OP_LDI,0,8'hAA); emit_nc(OP_PUSH,0,0);
        emit_nc(OP_LDI,0,8'hBB); emit_nc(OP_PUSH,0,0);
        emit_nc(OP_POP,1,0); emit_nc(OP_POP,2,0);
        hlt(); run_prog(100);
        chk("PUSH mem $01FF", mem[16'h01FF], 8'hAA); chk("PUSH mem $01FE", mem[16'h01FE], 8'hBB);
        chk("POP R1", R(1), 8'hBB); chk("POP R2", R(2), 8'hAA); chk("SP restored", R(7), 8'hFF);

        prog_begin();
        emit_nc(OP_LDI,4,8'hC0); emit_nc(OP_LDI,5,8'h08);                       // P2 = $C008
        // CALL at C004; return addr = C006; callee at C008
        emit_nc(OP_CALL,0,8'd2);                // C004
        emit_nc(OP_BR,7,8'h04);                 // C006: after return -> skip over callee to C00C
        emit_nc(OP_LDI,6,8'h99);                // C008 callee
        emit_nc(OP_SYS,0,8'd2);                 // C00A RET
        emit_nc(OP_LDI,3,8'h42);                // C00C
        hlt(); run_prog(100);
        chk("CALL pushes PCH", mem[16'h01FF], 8'hC0); chk("CALL pushes PCL", mem[16'h01FE], 8'h06);
        chk("callee ran", R(6), 8'h99); chk("returned, R3", R(3), 8'h42); chk("SP after RET", R(7), 8'hFF);

        // ---- T5 pointer modes
        prog_begin();
        emit_nc(OP_LDI,0,8'h01); emit_nc(OP_LDI,1,8'hFF);        // P0=$01FF
        emit_nc(OP_LDI,6,8'h5A);
        emit_nc(OP_STI_P,6,8'h00);                                // [P0]=5A, P0=$0200
        hlt(); run_prog(100);
        chk("STI_P data", mem[16'h01FF], 8'h5A); chk("STI_P P0 hi", R(0), 8'h02); chk("STI_P P0 lo", R(1), 8'h00);

        prog_begin();
        mem[16'h0300] = 8'h77; mem[16'h033F] = 8'h88;
        emit_nc(OP_LDI,2,8'h03); emit_nc(OP_LDI,3,8'h00);
        emit_nc(OP_LD,6,8'h40 | 6'd0);                            // LD R6,[P1+0]
        emit_nc(OP_LD,5,8'h40 | 6'd63);                           // LD R5,[P1+63]
        hlt(); run_prog(100);
        chk("LD [P1+0]", R(6), 8'h77); chk("LD [P1+63]", R(5), 8'h88);

        // pid 3: address = 0 + o6, must not use R7
        prog_begin();
        mem[16'h0007] = 8'h3C;
        emit_nc(OP_LD,6,8'hC0 | 6'd7);
        emit_nc(OP_LDI,4,8'h6D);
        emit_nc(OP_ST,4,8'hC0 | 6'd9);
        emit_nc(OP_JMP,0,8'd3);                                   // JMP pid3 -> $0000 (reserved target)
        hlt(); run_prog(100);
        chk("LD pid3", R(6), 8'h3C); chk("ST pid3", mem[9], 8'h6D);

        // LDI_P with Rd inside the pointer (document behaviour)
        prog_begin(); mem[16'h0200] = 8'hEE;
        emit_nc(OP_LDI,0,8'h02); emit_nc(OP_LDI,1,8'h00);
        emit_nc(OP_LDI_P,1,8'h00);                                // LDI_P R1,[P0]
        hlt(); run_prog(100);
        $display("  info: LDI_P R1,[P0]: P0 = %02h%02h (load wins over auto-inc low byte)", R(0), R(1));

        // ---- T6 IRQ
        prog_begin();
        emit_nc(OP_SYS,0,8'd1);                                   // SEI
        for (int i = 0; i < 10; i++) emit_nc(OP_ADDI,0,8'h01);    // R0 += 1 x10
        hlt();
        // handler at $C100
        pcw = 16'hC100;
        emit_nc(OP_LDI,5,8'h77); emit_nc(OP_ADDI,4,8'h01); emit_nc(OP_SYS,0,8'd3);   // RETI
        reset_n = 0; stall = 0; irq = 0; n_ent = 0; cyc = 0; prev_state = 1; ce_cnt = 0;
        repeat (4) @(posedge clk); #1 reset_n = 1;
        repeat (12 * CE_DIV) @(posedge clk);
        #1 irq = 1; @(posedge clk); #1 irq = 0;
        for (int i = 0; i < 600 && !halted; i++) @(posedge clk);
        repeat (3 * CE_DIV) @(posedge clk);
        chk("IRQ handler ran once", R(4), 1); chk("IRQ handler R5", R(5), 8'h77);
        chk("IRQ: no insn skipped/repeated R0", R(0), 10);

        // ---- T6b a second pulse on the very clock the CPU enters the interrupt is kept (decision 37)
        // Every interrupt source in oq_top is a registered one-clock pulse; the link in slave mode can land one on
        // the entry clock. Same program and handler as T6: the handler must run twice.
        reset_n = 0; stall = 0; irq = 0; n_ent = 0; cyc = 0; prev_state = 1; ce_cnt = 0;
        repeat (4) @(posedge clk); #1 reset_n = 1;
        repeat (12 * CE_DIV) @(posedge clk);
        #1 irq = 1; @(posedge clk); #1 irq = 0;
        for (int i = 0; i < 200 && !(ce_cnt == CE_DIV-1 && dut.state == 0 && dut.irq_pending && dut.flag_i); i++) @(posedge clk) #1;
        irq = 1; @(posedge clk); #1 irq = 0;                     // lands on the entry clock
        for (int i = 0; i < 800 && !halted; i++) @(posedge clk);
        repeat (3 * CE_DIV) @(posedge clk);
        chk("IRQ pulse on the entry clock kept (handler twice)", R(4), 2);
        chk("IRQ pulse on the entry clock: no insn skipped/repeated R0", R(0), 10);
        chk("IRQ: SP restored", R(7), 8'hFF); chk("IRQ: I restored by RETI", int'(dut.flag_i), 1);
        chk("IRQ stack flags has I", mem[16'h01FD] & 8'h10, 8'h10);
        begin
            int found; found = 0;
            for (int i = 0; i + 1 < n_ent; i++)
                if (ent_pc[i+1] == 16'hC100 && !found) begin
                    found = 1;
                    $display("  info: irq entry took %0d cycles (spec %0d)", ent_cyc[i+1] - ent_cyc[i], EXP_IRQ);
                    chk("IRQ entry cycles", ent_cyc[i+1] - ent_cyc[i], EXP_IRQ);
                end
            chk("IRQ entry found", found, 1);
        end

        // IRQ with I=0 stays pending until SEI
        prog_begin();
        for (int i = 0; i < 6; i++) emit_nc(OP_NOP,0,0);
        emit_nc(OP_SYS,0,8'd1);                                   // SEI
        for (int i = 0; i < 6; i++) emit_nc(OP_NOP,0,0);
        hlt();
        pcw = 16'hC100; emit_nc(OP_ADDI,4,8'h01); emit_nc(OP_SYS,0,8'd3);
        reset_n = 0; irq = 0; ce_cnt = 0; repeat (4) @(posedge clk); #1 reset_n = 1;
        repeat (4 * CE_DIV) @(posedge clk); #1 irq = 1; @(posedge clk); #1 irq = 0;
        repeat (300) @(posedge clk);
        chk("pending IRQ fires after SEI (R4)", R(4), 1);

        // ---- T7 WAI / HLT
        prog_begin();
        emit_nc(OP_SYS,0,8'd4);                                   // WAI (I=0)
        emit_nc(OP_LDI,3,8'h21);
        hlt();
        reset_n = 0; irq = 0; ce_cnt = 0; repeat (4) @(posedge clk); #1 reset_n = 1;
        repeat (30 * CE_DIV) @(posedge clk);
        chk("WAI sleeps", R(3), 0);
        #1 irq = 1; @(posedge clk); #1 irq = 0;
        repeat (30 * CE_DIV) @(posedge clk);
        chk("WAI wakes on IRQ with I=0", R(3), 8'h21);
        chk("WAI wake didn't vector (R7)", R(7), 8'hFF);

        prog_begin();
        emit_nc(OP_SYS,0,8'd1); emit_nc(OP_SYS,0,8'd4); emit_nc(OP_LDI,3,8'h21); hlt();
        pcw = 16'hC100; emit_nc(OP_LDI,4,8'h09); emit_nc(OP_SYS,0,8'd3);
        reset_n = 0; irq = 0; ce_cnt = 0; repeat (4) @(posedge clk); #1 reset_n = 1;
        repeat (30 * CE_DIV) @(posedge clk);
        #1 irq = 1; @(posedge clk); #1 irq = 0;
        repeat (80 * CE_DIV) @(posedge clk);
        chk("WAI with I=1 vectors (R4)", R(4), 9); chk("then resumes after WAI", R(3), 8'h21);

        prog_begin(); hlt();
        reset_n = 0; irq = 0; ce_cnt = 0; repeat (4) @(posedge clk); #1 reset_n = 1;
        repeat (20 * CE_DIV) @(posedge clk);
        chk("HLT halted", int'(halted), 1);
        #1 irq = 1; @(posedge clk); #1 irq = 0; repeat (30 * CE_DIV) @(posedge clk);
        chk("HLT ignores IRQ (still halted)", int'(halted), 1);

        // ---- T8 stall behaviour (contract for oq_top / DMA)
        prog_begin();
        emit_nc(OP_LDI,0,8'h11); emit_nc(OP_LDI,1,8'h22); emit_nc(OP_LDI,2,8'h33); emit_nc(OP_LDI,3,8'h44); hlt();
        reset_n = 0; irq = 0; ce_cnt = 0; repeat (4) @(posedge clk); #1 reset_n = 1;
        repeat (4 * CE_DIV) @(posedge clk); stall = 1; repeat (20 * CE_DIV) @(posedge clk); #1 stall = 0;
        for (int i = 0; i < 100 && !halted; i++) @(posedge clk);
        repeat (3 * CE_DIV) @(posedge clk);
        chk("stall with stable bus: result R3", R(3), 8'h44);

        // does bus_we stay asserted while stalled? (top must mask CPU writes during DMA)
        prog_begin();
        emit_nc(OP_LDI,0,8'h11); emit_nc(OP_STZ,0,8'h20); emit_nc(OP_NOP,0,0); hlt();
        reset_n = 0; irq = 0; ce_cnt = 0; repeat (4) @(posedge clk); #1 reset_n = 1;
        begin
            int guard; guard = 0;
            while (!(we === 1'b1) && guard < 200) begin @(posedge clk); guard++; end
            stall = 1; repeat (8 * CE_DIV) @(posedge clk);
            $display("  info: bus_we while stalled = %0d (CPU keeps its strobe high; oq_top must gate it)", we);
            stall = 0;
        end
        for (int i = 0; i < 100 && !halted; i++) @(posedge clk);

        $display("== %0d checks, %0d failures ==", checks, errors);
        if (errors == 0) $display("ALL CORE8 TESTS PASSED"); else $display("CORE8 TESTS FAILED");
        $finish;
    end
endmodule
`default_nettype wire
