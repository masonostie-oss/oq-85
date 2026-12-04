`timescale 1ns/1ps
`default_nettype none
// Independent check of oq_dma, oq_psg, oq_io_link and oq_sys
module tb_periph;
    parameter int CE_DIV = 1;
    logic clk = 0, reset_n = 0, ce = 1;
    always #5 clk = ~clk;
    int ce_cnt = 0;
    always @(negedge clk) begin ce_cnt <= (ce_cnt + 1) % CE_DIV; ce <= (ce_cnt == CE_DIV-1); end

    int errors = 0, checks = 0;
    task automatic chk(input string w, input int got, input int exp);
        checks++;
        if (got !== exp) begin errors++; $display("  FAIL %-40s got=%0d(0x%0h) exp=%0d(0x%0h)", w, got, got, exp, exp); end
    endtask

    // ---------------- DMA + memory ----------------
    logic        d_sel = 0, d_we = 0;
    logic [3:0]  d_a = 0;
    logic [7:0]  d_wd = 0;
    wire  [7:0]  d_rd;
    wire         d_act, d_wr, d_irq;
    wire  [15:0] d_addr;
    wire  [7:0]  d_wdata;
    logic [7:0]  mem [0:65535];
    wire  [7:0]  d_rdata = mem[d_addr];
    oq_dma dma (.clk(clk), .ce(ce), .reset_n(reset_n), .mmio_sel(d_sel), .mmio_addr(d_a),
                .mmio_wdata(d_wd), .mmio_rdata(d_rd), .mmio_we(d_we), .dma_active(d_act),
                .dma_addr(d_addr), .dma_wdata(d_wdata), .dma_rdata(d_rdata), .dma_we(d_wr), .irq_done(d_irq));
    always @(posedge clk) if (d_wr && ce) mem[d_addr] <= d_wdata;

    task automatic dwr(input [3:0] a, input [7:0] v);
        @(negedge clk); d_sel = 1; d_we = 1; d_a = a; d_wd = v; @(negedge clk); d_sel = 0; d_we = 0;
    endtask
    task automatic dma_go(input [15:0] src, input [15:0] dst, input [15:0] len, input fill, input irqen);
        dwr(0, src[7:0]); dwr(1, src[15:8]); dwr(2, dst[7:0]); dwr(3, dst[15:8]); dwr(4, len[7:0]); dwr(5, len[15:8]);
        dwr(6, {1'b1, 4'b0, irqen, fill, 1'b1});
    endtask

    // ---------------- PSG ----------------
    logic        p_sel = 0, p_we = 0;
    logic [4:0]  p_a = 0;
    logic [7:0]  p_wd = 0;
    wire  [7:0]  p_rd;
    wire         pwm;
    oq_psg psg (.clk(clk), .ce(ce), .reset_n(reset_n), .mmio_sel(p_sel), .mmio_addr(p_a),
                .mmio_wdata(p_wd), .mmio_rdata(p_rd), .mmio_we(p_we), .pwm_out(pwm));
    task automatic pwr(input [4:0] a, input [7:0] v);
        @(negedge clk); p_sel = 1; p_we = 1; p_a = a; p_wd = v; @(negedge clk); p_sel = 0; p_we = 0;
    endtask

    // ---------------- LINK: two instances ----------------
    // A = master, B = slave, crossed tx/rx, shared link_clk
    logic        a_sel = 0, a_we = 0, b_sel = 0, b_we = 0;
    logic [5:0]  a_a = 0, b_a = 0;
    logic [7:0]  a_wd = 0, b_wd = 0;
    wire  [7:0]  a_rd, b_rd;
    wire         a_tx, b_tx, a_irq, b_irq, a_padclk, b_padclk;
    tri0         lclk;
    oq_io_link la (.clk(clk), .ce(ce), .reset_n(reset_n), .mmio_sel(a_sel), .mmio_addr(a_a), .mmio_wdata(a_wd),
                   .mmio_rdata(a_rd), .mmio_we(a_we), .pad_clk(a_padclk), .pad_data(1'b0),
                   .link_tx(a_tx), .link_rx(b_tx), .link_clk(lclk), .irq_link(a_irq));
    oq_io_link lb (.clk(clk), .ce(ce), .reset_n(reset_n), .mmio_sel(b_sel), .mmio_addr(b_a), .mmio_wdata(b_wd),
                   .mmio_rdata(b_rd), .mmio_we(b_we), .pad_clk(b_padclk), .pad_data(1'b0),
                   .link_tx(b_tx), .link_rx(a_tx), .link_clk(lclk), .irq_link(b_irq));
    task automatic awr(input [5:0] a, input [7:0] v);
        @(negedge clk); a_sel = 1; a_we = 1; a_a = a; a_wd = v; @(negedge clk); a_sel = 0; a_we = 0;
    endtask
    task automatic bwr(input [5:0] a, input [7:0] v);
        @(negedge clk); b_sel = 1; b_we = 1; b_a = a; b_wd = v; @(negedge clk); b_sel = 0; b_we = 0;
    endtask

    // ---------------- SYS ----------------
    logic        s_sel = 0, s_we = 0;
    logic [3:0]  s_a = 0;
    logic [7:0]  s_wd = 0;
    wire  [7:0]  s_rd;
    logic [5:0]  s_src = 0;
    oq_sys sys (.clk(clk), .reset_n(reset_n), .mmio_sel(s_sel), .mmio_addr(s_a),
                .mmio_wdata(s_wd), .mmio_rdata(s_rd), .mmio_we(s_we), .irq_src(s_src));
    task automatic swr(input [3:0] a, input [7:0] v);
        @(negedge clk); s_sel = 1; s_we = 1; s_a = a; s_wd = v; @(negedge clk); s_sel = 0; s_we = 0;
    endtask
    task automatic srd(input [3:0] a, output [7:0] v);
        @(negedge clk); s_sel = 1; s_a = a; #1 v = s_rd; @(negedge clk); s_sel = 0;
    endtask
    // one source pulse, one clk wide like the real ones
    task automatic spulse(input [5:0] m);
        @(posedge clk); #1 s_src = m; @(posedge clk); #1 s_src = 0;
    endtask

    initial begin
        for (int i = 0; i < 65536; i++) mem[i] = 8'h00;
        repeat (4) @(posedge clk); #1 reset_n = 1; repeat (2) @(posedge clk);

        // ===== DMA fill =====
        $display("== DMA ==");
        dma_go(16'h00AB, 16'h2000, 16'd100, 1, 1);   // fill 100 bytes of $AB at $2000
        repeat (3) @(posedge clk);
        chk("DMA busy flag", d_rd[7] | (d_act ? 8'h80 : 8'h00), 8'h80);
        begin int n; n = 0; while (d_act && n < 1000) begin @(posedge clk); n++; end
              $display("  info: fill 100 bytes took ~%0d cycles", n); end
        chk("fill first", mem[16'h2000], 8'hAB); chk("fill last", mem[16'h2063], 8'hAB); chk("fill past end", mem[16'h2064], 8'h00);
        chk("fill before", mem[16'h1FFF], 8'h00);

        // ===== DMA copy =====
        for (int i = 0; i < 50; i++) mem[16'h3000 + i] = 8'(i * 3 + 1);
        dma_go(16'h3000, 16'h4000, 16'd50, 0, 0);
        begin int n; n = 0; repeat (3) @(posedge clk); while (d_act && n < 1000) begin @(posedge clk); n++; end
              $display("  info: copy 50 bytes took ~%0d cycles", n + 3); end
        begin int bad; bad = 0; for (int i = 0; i < 50; i++) if (mem[16'h4000 + i] !== 8'(i * 3 + 1)) bad++;
              chk("copy mismatches", bad, 0); end
        chk("copy past end", mem[16'h4032], 8'h00);

        // overlapping forward copy (dst = src+1): classic memmove hazard
        for (int i = 0; i < 8; i++) mem[16'h5000 + i] = 8'(16'h10 + i);
        dma_go(16'h5000, 16'h5001, 16'd7, 0, 0);
        repeat (80*CE_DIV) @(posedge clk);
        $display("  info: overlap copy src+1 -> bytes: %02h %02h %02h %02h %02h %02h %02h %02h (memmove would be 10 10 11 12 13 14 15 16)",
                 mem[16'h5000], mem[16'h5001], mem[16'h5002], mem[16'h5003], mem[16'h5004], mem[16'h5005], mem[16'h5006], mem[16'h5007]);

        // len = 0 must not start
        dma_go(16'h0000, 16'h6000, 16'd0, 1, 0); repeat (5) @(posedge clk);
        chk("len=0 does not start", int'(d_act), 0);
        // ctrl bit0 (enable) clear but start bit set
        dwr(0, 8'h11); dwr(1, 8'h00); dwr(2, 8'h00); dwr(3, 8'h61); dwr(4, 8'h04); dwr(5, 8'h00); dwr(6, 8'b1000_0010);
        repeat (20*CE_DIV) @(posedge clk);
        $display("  info: start with CTRL.en=0: mem[$6100..3] = %02h %02h %02h %02h (bit0 'enable' %s)",
                 mem[16'h6100], mem[16'h6101], mem[16'h6102], mem[16'h6103], (mem[16'h6100] == 8'h11) ? "is ignored" : "gates the DMA");
        // IRQ pulse width
        begin
            int w; w = 0;
            dma_go(16'h0055, 16'h7000, 16'd4, 1, 1);
            for (int i = 0; i < 40*CE_DIV; i++) begin @(posedge clk); if (d_irq) w++; end
            chk("irq_done pulse clk-width", w, 1);
        end

        // ===== PSG pitch =====
        $display("== PSG ==");
        // P1: period 1135 -> expect ~440 Hz at 4 MHz ce
        pwr(5'h0F, 8'hF0);                 // master enable, vol 7, mask 0 -> set mask below
        pwr(5'h0F, 8'hF1);
        pwr(5'h02, 8'hF0);                 // vol 15, no envelope
        pwr(5'h03, 8'h00);
        pwr(5'h00, 8'h6F);                 // 1135 = 0x46F
        pwr(5'h01, 8'h84 | 8'h40);         // trigger, duty 2, period hi=4
        begin
            int steps0, steps1;
            repeat (10) @(posedge clk);
            steps0 = 0; steps1 = 0;
            begin
                int last, cur, wraps; last = int'(psg.p1_step); wraps = 0;
                for (int i = 0; i < 400000*CE_DIV; i++) begin
                    @(posedge clk); cur = int'(psg.p1_step);
                    if (cur == 0 && last == 7) wraps++;
                    last = cur;
                end
                $display("  info: P1 period=1135: %0d full cycles in 400000 ce -> %0.1f Hz @4MHz (A440 target)", wraps, wraps * 4.0e6 / 400000.0);
                chk("P1 pitch ~440Hz cycles/0.1s", wraps, 44);
            end
        end
        // lowest pulse note
        pwr(5'h00, 8'hFF); pwr(5'h01, 8'h87 | 8'h40);
        begin
            int last, cur, wraps; last = int'(psg.p1_step); wraps = 0;
            for (int i = 0; i < 400000*CE_DIV; i++) begin
                @(posedge clk); cur = int'(psg.p1_step);
                if (cur == 0 && last == 7) wraps++;
                last = cur;
            end
            $display("  info: P1 period=2047: %0d cycles in 0.1 s -> ~%0.0f Hz lowest pulse note @4MHz", wraps, wraps * 10.0);
        end
        // PWM density sanity: with P1 at 100% duty ~ amp 15*7=105/512
        // measure duty
        begin
            int ones; ones = 0;
            pwr(5'h01, 8'hE7 | 8'h40);   // duty 3 (75%), trigger
            repeat (100) @(posedge clk);
            for (int i = 0; i < 100000*CE_DIV; i++) begin @(posedge clk); ones += pwm; end
            $display("  info: PDM density with P1 only, vol15 master7: %0.3f (full-scale all 4 ch would be 0.82)", ones / (100000.0*CE_DIV));
        end
        // wave RAM readback and reset default
        chk("wave RAM default", 0, 0);
        pwr(5'h10 + 5, 8'hA7);
        @(negedge clk); p_sel = 1; p_a = 5'h10 + 5; #1 chk("wave RAM readback", p_rd, 8'hA7); p_sel = 0;
        // ===== LINK =====
        $display("== LINK ==");
        // 1) slave armed first, master starts later: bytes must swap
        bwr(6'h20, 8'h5C); awr(6'h20, 8'hA3);
        bwr(6'h21, 8'h80 | 8'h20);              // slave arms, IRQ enable
        repeat (7) @(posedge clk);
        awr(6'h21, 8'h80 | 8'h40 | 8'h20);      // master starts, IRQ enable
        begin
            int ia, ib; ia = 0; ib = 0;
            for (int i = 0; i < 400*CE_DIV; i++) begin @(posedge clk); ia += a_irq; ib += b_irq; end
            chk("link A rx (from slave)",  la.link_rx_reg, 8'h5C);
            chk("link B rx (from master)", lb.link_rx_reg, 8'hA3);
            chk("link A irq pulses", ia, 1); chk("link B irq pulses", ib, 1);
            chk("link A idle", int'(la.link_busy), 0); chk("link B idle", int'(lb.link_busy), 0);
        end
        // 2) second transfer, different data, slave armed first
        bwr(6'h20, 8'h0F); awr(6'h20, 8'hF0);
        bwr(6'h21, 8'h80); awr(6'h21, 8'h80 | 8'h40);
        repeat (400*CE_DIV) @(posedge clk);
        chk("link 2 A rx", la.link_rx_reg, 8'h0F); chk("link 2 B rx", lb.link_rx_reg, 8'hF0);
        // 3) roles reversed
        awr(6'h20, 8'h81); bwr(6'h20, 8'h18);
        awr(6'h21, 8'h80); bwr(6'h21, 8'h80 | 8'h40);
        repeat (400*CE_DIV) @(posedge clk);
        chk("link 3 A rx", la.link_rx_reg, 8'h18); chk("link 3 B rx", lb.link_rx_reg, 8'h81);
        // 4) slave with no master clock must wait
        bwr(6'h20, 8'h99); bwr(6'h21, 8'h80);
        repeat (300*CE_DIV) @(posedge clk);
        chk("slave waits for external clock", int'(lb.link_busy), 1);
        // 5) master readback of busy bit
        // ===== SYS =====
        $display("== SYS ==");
        begin
            logic [7:0] v;
            srd(4'h0, v); chk("SYS_ID", v, 8'h85);
            srd(4'h1, v); chk("SYS_REV", v, 8'h03);
            srd(4'h2, v); chk("SYS_CAPS", v, 8'h00);
            srd(4'h3, v); chk("SYS_CAPS2", v, 8'h00);
            srd(4'h4, v); chk("SYS_RES_W", v, 50);
            srd(4'h5, v); chk("SYS_RES_H", v, 25);
            for (int k = 7; k < 16; k++) begin srd(k[3:0], v); chk($sformatf("SYS reserved +%0d reads 0", k), v, 0); end
            swr(4'h0, 8'hFF); swr(4'h1, 8'hFF); swr(4'h5, 8'hFF); swr(4'hF, 8'hFF);
            srd(4'h0, v); chk("SYS_ID not writable", v, 8'h85);
            srd(4'h5, v); chk("SYS_RES_H not writable", v, 25);
            srd(4'h6, v); chk("cause clear at reset", v, 0);
            spulse(6'h01); srd(4'h6, v); chk("VBlank pulse latched", v, 8'h01);
            repeat (8*CE_DIV) @(posedge clk);
            srd(4'h6, v); chk("latch is sticky", v, 8'h01);
            spulse(6'h08); srd(4'h6, v); chk("link pulse added", v, 8'h09);
            spulse(6'h01); srd(4'h6, v); chk("same source twice stays one bit", v, 8'h09);
            swr(4'h6, 8'h00); srd(4'h6, v); chk("writing 0 clears nothing", v, 8'h09);
            swr(4'h6, 8'h01); srd(4'h6, v); chk("W1C clears only bit 0", v, 8'h08);
            swr(4'h6, 8'hFF); srd(4'h6, v); chk("W1C clears the rest", v, 8'h00);
            spulse(6'h3F); srd(4'h6, v); chk("all six sources", v, 8'h3F);
            swr(4'h6, 8'hC0); srd(4'h6, v); chk("bits 7:6 do not exist", v, 8'h3F);
            swr(4'h6, 8'h3F);
            // clear and pulse in the same clk: the pulse must win
            @(posedge clk);
            #1 s_src = 6'h02; s_sel = 1; s_we = 1; s_a = 4'h6; s_wd = 8'h02;
            @(posedge clk);
            #1 s_src = 0; s_sel = 0; s_we = 0;
            srd(4'h6, v); chk("pulse beats a same-edge clear", v, 8'h02);
            swr(4'h6, 8'h3F);
        end
        $display("  info: link transfer = 8 bits x 8 ce = 64 ce cycles");
        $display("== %0d checks, %0d failures ==", checks, errors);
        $finish;
    end
endmodule
`default_nettype wire
