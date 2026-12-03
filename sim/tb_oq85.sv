// ============================================================================
// TB_OQ85: Top-Level 48-Pin System Testbench for OQ-85 SoC (oq_top)
// Supports both built-in self-checks and external +ROM=<file.bin> execution
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module tb_oq85;

    logic        clk      = 1'b0;
    logic        reset_n  = 1'b0;
    logic        bin_mode = 1'b0; // 0 = Pocket 85 (200x100), 1 = Station 85 (400x200)

    // 48-Pin External Boundary Wires
    logic [15:0] addr;
    wire  [7:0]  data;
    logic        mem_we_n;
    logic        mem_oe_n;
    logic        ram_cs_n;
    logic        cart_cs_n;
    logic        irq_n  = 1'b1;
    logic        wait_n = 1'b1;

    logic        ppu_hsync;
    logic        ppu_vsync;
    logic        ppu_blank_n;
    logic [3:0]  pix;
    logic        psg_out;

    logic        link_tx;
    logic        link_rx;
    wire         link_clk;
    logic        pad_clk;
    logic        pad_data;

    // Unified 64 KB External Memory Model ($0000-$7FFF SRAM, $C000-$FFFF ROM)
    logic [7:0]  mem [0:65535];

    // Drive external bidirectional data bus when oq_top asserts MEM_OE_N
    assign data = (!mem_oe_n && (!ram_cs_n || !cart_cs_n)) ? mem[addr] : 8'hZZ;

    // Synchronous SRAM write when oq_top asserts MEM_WE_N inside RAM region
    always_ff @(posedge clk) begin
        if (!mem_we_n && !ram_cs_n && (addr < 16'h8000)) begin
            mem[addr] <= data;
        end
    end

    assign pad_data = 1'b1;
    assign link_rx  = link_tx; // Serial loopback

    // Clock generator (8 MHz -> 125 ns period)
    always #62.5 clk = ~clk;

    // ------------------------------------------------------------------------
    // Top-Level DUT (48-Pin OQ-85 SoC)
    // ------------------------------------------------------------------------
    oq_top u_dut (
        .clk_in      (clk),
        .reset_n     (reset_n),
        .bin_mode    (bin_mode),
        .addr        (addr),
        .data        (data),
        .mem_we_n    (mem_we_n),
        .mem_oe_n    (mem_oe_n),
        .ram_cs_n    (ram_cs_n),
        .cart_cs_n   (cart_cs_n),
        .irq_n       (irq_n),
        .wait_n      (wait_n),
        .ppu_hsync   (ppu_hsync),
        .ppu_vsync   (ppu_vsync),
        .ppu_blank_n (ppu_blank_n),
        .pix         (pix),
        .psg_out     (psg_out),
        .link_tx     (link_tx),
        .link_rx     (link_rx),
        .link_clk    (link_clk),
        .pad_clk     (pad_clk),
        .pad_data    (pad_data)
    );

    // ------------------------------------------------------------------------
    // Micro-Assembler Helpers for Built-In Hardware Self-Test
    // ------------------------------------------------------------------------
    logic [15:0] pc_cur;

    task automatic emit(input logic [15:0] word);
        mem[pc_cur]     = word[7:0];
        mem[pc_cur + 1] = word[15:8];
        pc_cur          = pc_cur + 16'd2;
    endtask

    function automatic logic [15:0] enc_ldi (input logic [2:0] rd, input logic [7:0] imm);
        return {5'h01, rd, imm};
    endfunction
    function automatic logic [15:0] enc_ldz (input logic [2:0] rd, input logic [7:0] zp);
        return {5'h03, rd, zp};
    endfunction
    function automatic logic [15:0] enc_stz (input logic [2:0] rd, input logic [7:0] zp);
        return {5'h04, rd, zp};
    endfunction
    function automatic logic [15:0] enc_st  (input logic [2:0] rd, input logic [1:0] pid, input logic [5:0] o6);
        return {5'h06, rd, pid, o6};
    endfunction
    function automatic logic [15:0] enc_push(input logic [2:0] rd);
        return {5'h09, rd, 8'h00};
    endfunction
    function automatic logic [15:0] enc_pop (input logic [2:0] rd);
        return {5'h0A, rd, 8'h00};
    endfunction
    function automatic logic [15:0] enc_add (input logic [2:0] rd, input logic [2:0] rs);
        return {5'h0B, rd, rs, 5'b0};
    endfunction
    function automatic logic [15:0] enc_addi(input logic [2:0] rd, input logic [7:0] imm);
        return {5'h0C, rd, imm};
    endfunction
    function automatic logic [15:0] enc_subi(input logic [2:0] rd, input logic [7:0] imm);
        return {5'h0F, rd, imm};
    endfunction
    function automatic logic [15:0] enc_br  (input logic [2:0] cnd, input logic [7:0] rel8);
        return {5'h1C, cnd, rel8};
    endfunction
    function automatic logic [15:0] enc_call(input logic [1:0] pid);
        return {5'h1E, 3'b000, 6'b0, pid};
    endfunction
    function automatic logic [15:0] enc_sys (input logic [2:0] sub);
        return {5'h1F, 3'b000, 5'b0, sub};
    endfunction

    task automatic build_builtin_rom();
        logic [15:0] loop_pc;
        localparam logic [15:0] SUB_ADDR = 16'hC100;
        localparam logic [15:0] ISR_ADDR = 16'hC200;

        pc_cur = 16'hC000;
        emit(enc_ldi(3'd7, 8'hFF));

        // TEST 1: ALU + Conditional Branch Loop (5..1 = $0F -> $0010)
        emit(enc_ldi(3'd4, 8'h00));
        emit(enc_ldi(3'd5, 8'h05));
        loop_pc = pc_cur;
        emit(enc_add (3'd4, 3'd5));
        emit(enc_subi(3'd5, 8'h01));
        emit(enc_br  (3'd1, 8'(signed'(loop_pc) - signed'(pc_cur + 16'd2))));
        emit(enc_stz (3'd4, 8'h10));

        // TEST 2: Hardware Stack PUSH/POP + CALL/RET
        emit(enc_ldi(3'd6, 8'hAB));
        emit(enc_ldi(3'd2, SUB_ADDR[15:8]));
        emit(enc_ldi(3'd3, SUB_ADDR[7:0]));
        emit(enc_call(2'd1));
        emit(enc_stz (3'd4, 8'h11));
        emit(enc_stz (3'd6, 8'h12));

        // TEST 3: DMA Fill ($2000-$200F with $A5)
        emit(enc_ldi(3'd0, 8'h80));
        emit(enc_ldi(3'd1, 8'h70));
        emit(enc_ldi(3'd4, 8'hA5)); emit(enc_st(3'd4, 2'd0, 6'd0));
        emit(enc_ldi(3'd4, 8'h00)); emit(enc_st(3'd4, 2'd0, 6'd2));
        emit(enc_ldi(3'd4, 8'h20)); emit(enc_st(3'd4, 2'd0, 6'd3));
        emit(enc_ldi(3'd4, 8'h10)); emit(enc_st(3'd4, 2'd0, 6'd4));
        emit(enc_ldi(3'd4, 8'h00)); emit(enc_st(3'd4, 2'd0, 6'd5));
        emit(enc_ldi(3'd4, 8'h83)); emit(enc_st(3'd4, 2'd0, 6'd6));

        // TEST 4: DMA Block Copy ($2000-$200F -> $2100-$210F)
        emit(enc_ldi(3'd4, 8'h00)); emit(enc_st(3'd4, 2'd0, 6'd0));
        emit(enc_ldi(3'd4, 8'h20)); emit(enc_st(3'd4, 2'd0, 6'd1));
        emit(enc_ldi(3'd4, 8'h00)); emit(enc_st(3'd4, 2'd0, 6'd2));
        emit(enc_ldi(3'd4, 8'h21)); emit(enc_st(3'd4, 2'd0, 6'd3));
        emit(enc_ldi(3'd4, 8'h10)); emit(enc_st(3'd4, 2'd0, 6'd4));
        emit(enc_ldi(3'd4, 8'h00)); emit(enc_st(3'd4, 2'd0, 6'd5));
        emit(enc_ldi(3'd4, 8'h81)); emit(enc_st(3'd4, 2'd0, 6'd6));

        // TEST 5: PPU LYC ($05) & VBlank ($64) IRQs with WAI/RETI
        emit(enc_ldi(3'd0, 8'h80));
        emit(enc_ldi(3'd1, 8'h00));
        emit(enc_ldi(3'd4, 8'h05)); emit(enc_st(3'd4, 2'd0, 6'd5));
        emit(enc_ldi(3'd4, 8'hE4)); emit(enc_st(3'd4, 2'd0, 6'd0));
        emit(enc_sys(3'd1));
        emit(enc_sys(3'd4));
        emit(enc_sys(3'd4));
        emit(enc_sys(3'd0));
        emit(enc_ldi(3'd4, 8'h55));
        emit(enc_stz(3'd4, 8'h21));
        emit(enc_sys(3'd4));

        // Subroutine at $C100
        pc_cur = SUB_ADDR;
        emit(enc_push(3'd6));
        emit(enc_ldi (3'd6, 8'h20));
        emit(enc_add (3'd4, 3'd6));
        emit(enc_pop (3'd6));
        emit(enc_sys (3'd2));

        // IRQ Handler at $C200
        pc_cur = ISR_ADDR;
        emit(enc_push(3'd4));
        emit(enc_ldz (3'd4, 8'h20));
        emit(enc_addi(3'd4, 8'h01));
        emit(enc_stz (3'd4, 8'h20));
        emit(enc_ldi (3'd4, 8'h06));
        emit(enc_st  (3'd4, 2'd0, 6'd1));
        emit(enc_pop (3'd4));
        emit(enc_sys (3'd3));

        mem[16'hFFFE] = ISR_ADDR[7:0];
        mem[16'hFFFF] = ISR_ADDR[15:8];
    endtask

    integer errors = 0;
    integer cyc;
    integer max_cyc = 60000;
    string  rom_path = "";
    int     fd, nread;

    task automatic check_byte(input string label, input logic [15:0] taddr, input logic [7:0] exp);
        if (mem[taddr] !== exp) begin
            $display("  [FAIL] %s @ $%04X: got $%02X, expected $%02X", label, taddr, mem[taddr], exp);
            errors = errors + 1;
        end else begin
            $display("  [PASS] %s @ $%04X == $%02X", label, taddr, mem[taddr]);
        end
    endtask

    initial begin
        for (int i = 0; i < 65536; i++) mem[i] = 8'h00;

        void'($value$plusargs("MAX_CYC=%d", max_cyc));

        if ($value$plusargs("ROM=%s", rom_path) && rom_path != "") begin
            fd = $fopen(rom_path, "rb");
            if (fd == 0) begin
                $display("[ERROR] Could not open ROM file: %s", rom_path);
                $finish;
            end
            nread = $fread(mem, fd, 16'hC000, 16384);
            $fclose(fd);
            $display("=== Loaded %0d bytes from %s into $C000-$FFFF ===", nread, rom_path);

            reset_n = 1'b0;
            repeat (5) @(posedge clk);
            reset_n = 1'b1;

            for (cyc = 0; cyc < max_cyc; cyc = cyc + 1) begin
                @(posedge clk);
            end

            $display("=== External ROM Finished (%0d cycles) ===", max_cyc);
            $display("  Zero-Page[$0010] = $%02X (%0d)", mem[16'h0010], mem[16'h0010]);
            $display("  Zero-Page[$0011] = $%02X (%0d)", mem[16'h0011], mem[16'h0011]);
            $display("  VRAM T0[0..7]    = %02X%02X%02X%02X%02X%02X%02X%02X",
                mem[16'h6000], mem[16'h6001], mem[16'h6002], mem[16'h6003],
                mem[16'h6004], mem[16'h6005], mem[16'h6006], mem[16'h6007]);
            $display("  VRAM M0[0..7]    = %02X%02X%02X%02X%02X%02X%02X%02X",
                mem[16'h7000], mem[16'h7001], mem[16'h7002], mem[16'h7003],
                mem[16'h7004], mem[16'h7005], mem[16'h7006], mem[16'h7007]);
            $display("  OAM  S0[0..3]    = %02X%02X%02X%02X",
                mem[16'h7800], mem[16'h7801], mem[16'h7802], mem[16'h7803]);
        end else begin
            build_builtin_rom();
            $display("=== Starting Top-Level oq_top Self-Checking Simulation ===");
            reset_n = 1'b0;
            repeat (5) @(posedge clk);
            reset_n = 1'b1;

            for (cyc = 0; cyc < max_cyc; cyc = cyc + 1) begin
                @(posedge clk);
                if (mem[16'h0021] == 8'h55) begin
                    $display("Completed test ROM in %0d clock cycles.", cyc);
                    break;
                end
            end

            if (mem[16'h0021] !== 8'h55) begin
                $display("  [FAIL] Timeout waiting for completion sentinel ($0021 == $55).");
                errors = errors + 1;
            end

            check_byte("Test 1 (ALU/Branch sum)", 16'h0010, 8'h0F);
            check_byte("Test 2 (CALL/RET result)", 16'h0011, 8'h2F);
            check_byte("Test 2 (PUSH/POP R6)",     16'h0012, 8'hAB);

            for (int b = 0; b < 16; b++) begin
                if (mem[16'h2000 + b] !== 8'hA5) begin
                    $display("  [FAIL] Test 3 (DMA Fill) @ $%04X: got $%02X", 16'h2000 + b, mem[16'h2000 + b]);
                    errors = errors + 1;
                end
                if (mem[16'h2100 + b] !== 8'hA5) begin
                    $display("  [FAIL] Test 4 (DMA Copy) @ $%04X: got $%02X", 16'h2100 + b, mem[16'h2100 + b]);
                    errors = errors + 1;
                end
            end
            $display("  [PASS] Test 3 & 4 (DMA Fill $2000-$200F & Copy $2100-$210F verified)");

            check_byte("Test 5 (PPU LYC+VBlank IRQ count)", 16'h0020, 8'h02);
            check_byte("Test 5 (Completion sentinel)",      16'h0021, 8'h55);

            if (errors == 0)
                $display("=== ALL TOP-LEVEL OQ-85 TESTS PASSED ===");
            else
                $display("=== OQ-85 FAILED WITH %0d ERROR(S) ===", errors);
        end

        $finish;
    end

endmodule