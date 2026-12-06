`timescale 1ns/1ps
`default_nettype none
// Full-chip test: oq_top + RAM/ROM model + smoke ROM (sim/smoke_rom.hex, a 400x200 test card).
// 32 MHz sub-tick clock, 8 MHz system clock. Run from the repo root.
module tb_top;
    `include "smoke_layout.svh"
    localparam real HALF_NS = 15.625;

    logic clk = 0, reset_n = 0;
    always #(HALF_NS) clk = ~clk;

    wire [15:0] mem_addr;
    wire [7:0]  mem_wdata;
    wire        mem_we, mem_en;
    logic [7:0] mem_rdata;
    wire        hsync, vsync, blank_n, pwm_out, pad_clk, link_tx, halted;
    wire [5:0]  pix_out;
    tri0        link_clk;

    oq_top dut (.clk(clk), .reset_n(reset_n),
                .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_we(mem_we), .mem_en(mem_en), .mem_rdata(mem_rdata),
                .hsync(hsync), .vsync(vsync), .blank_n(blank_n), .pix_out(pix_out), .pwm_out(pwm_out),
                .pad_clk(pad_clk), .pad_data(1'b1), .link_tx(link_tx), .link_rx(1'b1), .link_clk(link_clk),
                .halted(halted));

    // ---------------- memory model: 32 KB RAM, 16 KB ROM at $C000, cart empty ----------------
    logic [7:0] ram [0:32767];
    logic [7:0] rom [0:16383];
    always_comb begin
        if (mem_addr < 16'h8000)       mem_rdata = ram[mem_addr[14:0]];
        else if (mem_addr >= 16'hC000) mem_rdata = rom[mem_addr[13:0]];
        else                           mem_rdata = 8'hFF;
    end
    always @(posedge clk) if (mem_we && mem_addr < 16'h8000) ram[mem_addr[14:0]] <= mem_wdata;

    // ---------------- protocol monitors ----------------
    int errors = 0, checks = 0;
    task automatic chk(input string w, input int got, input int exp);
        checks++;
        if (got !== exp) begin errors++; $display("  FAIL %-46s got=%0d(0x%0h) exp=%0d(0x%0h)", w, got, got, exp, exp); end
    endtask
    task automatic chk_range(input string w, input int got, input int lo, input int hi);
        checks++;
        if (got < lo || got > hi) begin errors++; $display("  FAIL %-46s got=%0d expected %0d..%0d", w, got, lo, hi); end
    endtask

    logic [15:0] addr_prev = 0;
    int          we_in_mmio = 0, we_addr_unstable = 0, we_not_sub1 = 0, we_count = 0;
    always @(posedge clk) if (reset_n) begin
        if (mem_we) begin
            we_count++;
            if (mem_addr[15:8] == 8'h80) we_in_mmio++;
            if (mem_addr !== addr_prev) we_addr_unstable++;   // address must already be stable when the strobe is high
            if (dut.sub != 2'd1) we_not_sub1++;
        end
        addr_prev <= mem_addr;
    end

    // PSG pitch: count pulse-1 cycles (step 7 -> 0)
    int p1_wraps = 0; int p1_last = 0;
    always @(posedge clk) if (reset_n) begin
        if (int'(dut.u_psg.p1_step) == 0 && p1_last == 7) p1_wraps++;
        p1_last <= int'(dut.u_psg.p1_step);
    end

    // ---------------- frame capture (one pixel per system cycle while blank_n) ----------------
    localparam int W = 400, H = 200;
    logic [5:0] frame [0:W*H-1];
    int         fcount = 0;
    task automatic capture_frame();
        wait (vsync == 1'b1);
        wait (vsync == 1'b0);
        fcount = 0;
        while (fcount < W * H) begin
            @(posedge clk);
            if (dut.ce && blank_n) begin frame[fcount] = pix_out; fcount++; end
        end
    endtask

    initial begin
        int vblk_t0;
        $readmemh("sim/smoke_rom.hex", rom);
        for (int i = 0; i < 32768; i++) ram[i] = 8'h00;
        repeat (6) @(posedge clk); #1 reset_n = 1;

        // let the ROM finish its setup (DMA of tiles and map, ~2.5 ms), then measure over 100 ms of simulated time
        #(3_000_000);
        p1_wraps = 0;
        #(100_000_000);

        $display("== oq_top full-chip, 8 MHz system ==");
        chk("CPU still running (not halted)", int'(halted), 0);
        chk("SP balanced while in WAI loop", int'(dut.u_cpu.r[7]), 8'hFF);
        chk_range("VBlank IRQs counted in 101 ms (60.02 Hz)", int'(ram[16'h0010]), 5, 7);
        chk("DMA-done IRQ counted exactly once", int'(ram[16'h0011]), 1);
        chk("PAD_STATE copied to RAM", int'(ram[16'h0012]), 8'hFF);

        // DMA results
        begin
            int bad; bad = 0;
            for (int i = 0; i < 16; i++) if (ram[16'h3000 + i] !== rom[ROM_DATA + i]) bad++;
            chk("DMA copy ROM->RAM mismatches", bad, 0);
            bad = 0;
            for (int i = 0; i < TILE_BYTES; i++) if (ram[16'h0200 + i] !== rom[ROM_TILE + i]) bad++;
            chk("DMA copy tile data mismatches", bad, 0);
            bad = 0;
            for (int i = 0; i < 2048; i++) if (ram[16'h2400 + i] !== rom[ROM_MAP + i]) bad++;
            chk("DMA copy tile map mismatches", bad, 0);
            bad = 0;
            for (int i = 0; i < 256; i++) if (ram[16'h3100 + i] !== 8'h01) bad++;
            chk("DMA fill bytes != 1 (first/last included)", bad, 0);
            chk("DMA fill did not overrun", int'(ram[16'h3200]), 0);
            chk("DMA fill did not underrun", int'(ram[16'h30FF]), 0);
            for (int i = 0; i < 16; i++)
                chk($sformatf("DMA copy -> PPU palette[%0d]", i), int'(dut.u_ppu.pal[0][i]), int'(rom[ROM_PAL + i][5:0]));
        end
        chk("DMA idle at end", int'(dut.dma_active), 0);

        // bus protocol
        chk("memory writes seen", int'(we_count > 1000), 1);
        chk("mem_we while address in MMIO page", we_in_mmio, 0);
        chk("mem_we with unstable address", we_addr_unstable, 0);
        chk("mem_we outside sub 1", we_not_sub1, 0);

        // PSG pitch: 440 Hz * 0.1 s = 44 cycles
        $display("  info: P1 cycles in 100 ms = %0d (440 Hz -> 44)", p1_wraps);
        chk_range("PSG pitch", p1_wraps, 43, 45);

        capture_frame();     // ROM has long since configured everything
        begin
            int bad, first_bad; bad = 0; first_bad = -1;
            for (int i = 0; i < W*H; i++) begin
                int x, y, tid, pix, idx; logic [5:0] e;
                x = i % W; y = i / W;
                tid = rom[ROM_MAP + (y / 8) * 64 + (x / 8)];
                pix = rom[ROM_TILE + tid * 32 + (y % 8) * 4 + (x % 8) / 2];
                idx = (x % 2 == 0) ? (pix >> 4) : (pix & 15);
                e = rom[ROM_PAL + idx][5:0];
                if (frame[i] !== e) begin bad++; if (first_bad < 0) first_bad = i; end
            end
            $display("  info: frame golden compare: %0d / %0d pixels differ%s", bad, W*H,
                     (bad != 0) ? $sformatf(" (first at x=%0d y=%0d)", first_bad % W, first_bad / W) : "");
            chk("golden frame pixel mismatches", bad, 0);
        end

        $display("== %0d checks, %0d failures ==", checks, errors);
        if (errors == 0) $display("ALL FULL-CHIP TESTS PASSED"); else $display("FULL-CHIP TESTS FAILED");
        $finish;
    end
endmodule
`default_nettype wire
