`timescale 1ns/1ps
`default_nettype none
// RTL trace testbench: oq_top + memory model, writes the same trace lines as emu/oq85_emu.py --trace.
//
//   32 MHz sub-tick clock, 8 MHz system clock (the one OQ 85 screen, 400x200)
//   plusargs:
//     +rom=<file.hex>   16 KB image for $C000-$FFFF, one hex byte per line (tools/parity.py writes it)
//     +cart=<file.hex>  16 KB image for $8000-$BFFF (the cart window is $8100-$BFFF; the first 256 bytes are never
//                       seen because $80xx is the on-chip MMIO page).  Read-only, like the emulator.  Without it the
//                       cart window is empty and reads $FF.
//     +frame=<file.ppm> after every completed video frame, write that frame here (400x200 P6 PPM, maxval 3: the
//                       6-bit RGB222 pixel exactly as it leaves pix_out, one channel per 2 bits).  The file holds
//                       the last completed frame when the run ends.  (While the display is off, blank_n stays low
//                       and a frame has fewer than 80,000 visible pixels; the P line's count shows it.)
//     +cycles=<N>       stop after N system-cycle edges
//     +trace=<file>     output trace file
//     +level=<1|2>     2 adds one C line per system cycle
//     +pad=<hex>        byte the pad hardware shifts in (bit 7 first), default FF
//     +pad2=<hex> +pad3=<hex> +pad4=<hex>   REV3 16-bit scan: pad 1 shifts in {pad, pad2}, pad 2 (second data line)
//                       {pad3, pad4}, bit 15 first; defaults 00
//     +padseq=<file>    scripted pad: one "cycle byte" pair per line (decimal cycle, hex byte), cycles rising; from
//                       system cycle N on (the N-th ce edge, counted from 0 like the trace) the pad hardware presents
//                       that byte.  The byte changes in sub 1 of cycle N, away from the ce edge, so the chip sees it
//                       first at edge N exactly like the emulator's pad_in (tools/parity.py --padseq).
//     +framedir=<dir>   also write every completed frame to <dir>/fNNNN.ppm (NNNN = frame number, like the P line)
//
// Trace lines (pre-edge state, see emu/oq85_emu.py for the matching code):
//   F cyc pc regs flags      instruction fetch          Q cyc pc flags sp    interrupt entry
//   W cyc addr data          bus write (RAM or MMIO)    P n count hash       video frame pixel-stream hash
//   C ...                    per-cycle state (level 2)  E ...                final state
module tb_trace;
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
    logic       pad_data, pad_data2;
    logic [7:0] pad_byte, pad_byte2, pad_byte3, pad_byte4;

    oq_top dut (.clk(clk), .reset_n(reset_n),
                .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_we(mem_we), .mem_en(mem_en), .mem_rdata(mem_rdata),
                .hsync(hsync), .vsync(vsync), .blank_n(blank_n), .pix_out(pix_out), .pwm_out(pwm_out),
                .pad_clk(pad_clk), .pad_data(pad_data), .pad_data2(pad_data2), .link_tx(link_tx), .link_rx(1'b1), .link_clk(link_clk),
                .halted(halted));

    // pad hardware: present the bit the chip is about to shift in (16-bit word, bit 15 first)
    wire [15:0] pad_word  = {pad_byte, pad_byte2};
    wire [15:0] pad_word2 = {pad_byte3, pad_byte4};
    always_comb pad_data  = (dut.u_io.pad_bit_cnt != 5'd0) ? pad_word[dut.u_io.pad_bit_cnt - 5'd1]  : 1'b1;
    always_comb pad_data2 = (dut.u_io.pad_bit_cnt != 5'd0) ? pad_word2[dut.u_io.pad_bit_cnt - 5'd1] : 1'b1;

    // memory: 32 KB RAM, 16 KB cart window image at $8000-$BFFF ($FF when no +cart), 16 KB ROM at $C000.
    // The bus answers the PPU's slot exactly like the CPU's, so tiles, map and OAM can live in the cart window.
    logic [7:0] ram  [0:32767];
    logic [7:0] rom  [0:16383];
    logic [7:0] cart [0:16383];
    always_comb begin
        if (mem_addr < 16'h8000)       mem_rdata = ram[mem_addr[14:0]];
        else if (mem_addr >= 16'hC000) mem_rdata = rom[mem_addr[13:0]];
        else                           mem_rdata = cart[mem_addr[13:0]];
    end
    always @(posedge clk) if (mem_we && mem_addr < 16'h8000) ram[mem_addr[14:0]] <= mem_wdata;

    // ---------------- trace ----------------
    integer f;
    int     cyc = 0, maxcyc = 1000, level = 1;
    int     frame_no = 0, vis_count = 0;
    logic [31:0] vis_hash = 32'h811C9DC5;
    // audio: the 1-bit PDM output sampled before every 4 MHz PSG enable (emu/oq85_emu.py Psg keeps the same hash)
    int          aud_ticks = 0, aud_ones = 0;
    logic [31:0] aud_hash = 32'h811C9DC5;
    string  romf, tracef, cartf, framef, padseqf, framedir;
    logic   have_frame_out = 0, have_frame_dir = 0;
    // scripted pad: change cycle and byte, at most 4096 changes
    int          pseq_cyc [0:4095];
    logic [7:0]  pseq_val [0:4095];
    int          pseq_n = 0, pseq_i = 0;
    logic [5:0] fbuf [0:79999];          // pixels of the frame being drawn, in pix_out order (row by row)
    // statistics printed at the end (stdout, not the trace, so the trace format stays the emulator's)
    int     ppu_cart_reads = 0, ppu_rom_reads = 0, ppu_ram_reads = 0;
    logic   running = 0;

    function automatic logic [31:0] fnv_step(input logic [31:0] h, input logic [7:0] b);
        fnv_step = (h ^ {24'd0, b}) * 32'h01000193;
    endfunction

    wire [1:0] sub_w = dut.sub;

    // count where the PPU's fetches land (its slot is sub 2-3; sample once per cycle, at sub 2)
    always @(posedge clk) if (reset_n && running && sub_w == 2'd2) begin
        if (mem_addr >= 16'hC000)                            ppu_rom_reads  = ppu_rom_reads + 1;
        else if (mem_addr >= 16'h8100)                       ppu_cart_reads = ppu_cart_reads + 1;
        else if (mem_addr < 16'h8000)                        ppu_ram_reads  = ppu_ram_reads + 1;
    end

    task automatic write_frame(input string fname);
        integer ff;
        ff = $fopen(fname, "wb");
        $fwrite(ff, "P6\n400 200\n3\n");
        for (int i = 0; i < 80000; i++)
            $fwrite(ff, "%c%c%c", {6'd0, fbuf[i][5:4]}, {6'd0, fbuf[i][3:2]}, {6'd0, fbuf[i][1:0]});
        $fclose(ff);
    endtask

    // scripted pad: the byte for cycle N goes up in sub 1 of cycle N (cyc already counts N edges), well before edge N
    always @(posedge clk) if (reset_n && running && sub_w == 2'd0) begin
        while (pseq_i < pseq_n && pseq_cyc[pseq_i] <= cyc) begin
            pad_byte = pseq_val[pseq_i];
            pseq_i   = pseq_i + 1;
        end
    end

    always @(posedge clk) if (reset_n && running) begin
        // bus writes land at the clk edge that ends sub 1
        if (dut.wr_q)
            $fdisplay(f, "W %0d %04X %02X", cyc, dut.m_addr, dut.m_wdata);

        if (dut.ce) begin
            if (level >= 2)
                $fdisplay(f, "C %0d %0X %04X %04X %0d %02X %0d%0d%0d%0d %0d %0d", cyc,
                          int'(dut.u_cpu.state), dut.u_cpu.pc, dut.u_cpu.bus_addr, dut.u_cpu.bus_we,
                          dut.u_cpu.flags_pack, dut.u_cpu.irq_pending, dut.u_cpu.halted_wai, dut.u_cpu.halted,
                          dut.dma_active, dut.u_ppu.ly, dut.u_ppu.h_cnt);

            if (!dut.dma_active && int'(dut.u_cpu.state) == 0 && !dut.u_cpu.halted) begin
                if (dut.u_cpu.irq_pending && dut.u_cpu.flag_i)
                    $fdisplay(f, "Q %0d %04X %02X %02X", cyc, dut.u_cpu.pc, dut.u_cpu.flags_pack, dut.u_cpu.r[7]);
                else if (!dut.u_cpu.halted_wai || dut.u_cpu.irq_pending)
                    $fdisplay(f, "F %0d %04X %02X%02X%02X%02X%02X%02X%02X%02X %02X", cyc, dut.u_cpu.pc,
                              dut.u_cpu.r[0], dut.u_cpu.r[1], dut.u_cpu.r[2], dut.u_cpu.r[3],
                              dut.u_cpu.r[4], dut.u_cpu.r[5], dut.u_cpu.r[6], dut.u_cpu.r[7],
                              dut.u_cpu.flags_pack);
            end

            if (dut.ce_psg) begin
                aud_hash  = fnv_step(aud_hash, {7'd0, pwm_out});
                aud_ticks = aud_ticks + 1;
                if (pwm_out) aud_ones = aud_ones + 1;
            end

            if (blank_n) begin
                if (vis_count < 80000) fbuf[vis_count] = pix_out;
                vis_hash  = fnv_step(vis_hash, {2'b00, pix_out});
                vis_count = vis_count + 1;
            end
            if (dut.u_ppu.ly == 8'd224 && dut.u_ppu.h_cnt == dut.u_ppu.h_total - 10'd1) begin
                $fdisplay(f, "P %0d %0d %08X", frame_no, vis_count, vis_hash);
                if (have_frame_out) write_frame(framef);
                if (have_frame_dir) write_frame($sformatf("%s/f%04d.ppm", framedir, frame_no));
                frame_no  = frame_no + 1;
                vis_count = 0;
                vis_hash  = 32'h811C9DC5;
            end
            cyc = cyc + 1;
        end

        // final dump: first clk of the cycle after the last requested edge
        if (cyc == maxcyc && sub_w == 2'd0) begin
            logic [31:0] rh;
            rh = 32'h811C9DC5;
            for (int i = 0; i < 32768; i++) rh = fnv_step(rh, ram[i]);
            $fdisplay(f, "E CPU cyc=%0d pc=%04X fl=%02X r=%02X%02X%02X%02X%02X%02X%02X%02X st=%0X ip=%0d wai=%0d hlt=%0d",
                      cyc, dut.u_cpu.pc, dut.u_cpu.flags_pack,
                      dut.u_cpu.r[0], dut.u_cpu.r[1], dut.u_cpu.r[2], dut.u_cpu.r[3],
                      dut.u_cpu.r[4], dut.u_cpu.r[5], dut.u_cpu.r[6], dut.u_cpu.r[7],
                      int'(dut.u_cpu.state), dut.u_cpu.irq_pending, dut.u_cpu.halted_wai, dut.u_cpu.halted);
            $fdisplay(f, "E RAM fnv=%08X", rh);
            $fdisplay(f, "E PPU ctrl=%02X scx=%02X sx9=%0d scy=%02X ly=%0d lyc=%02X tile=%02X map=%02X oam=%02X h=%0d fl=%0d%0d%0d",
                      dut.u_ppu.ppu_ctrl, dut.u_ppu.scx, dut.u_ppu.scx_hi, dut.u_ppu.scy, dut.u_ppu.ly, dut.u_ppu.lyc,
                      dut.u_ppu.tile_base_hi, dut.u_ppu.map_base_hi, dut.u_ppu.oam_base_hi, dut.u_ppu.h_cnt,
                      dut.u_ppu.lyc_flag, dut.u_ppu.vblank_flag, dut.u_ppu.spr_overflow);
            $fwrite(f, "E PAL");
            for (int i = 0; i < 16; i++) $fwrite(f, " %02X", {2'b00, dut.u_ppu.pal[0][i]});
            $fwrite(f, "\n");
            $fwrite(f, "E PALB sel=%0d attr=%02X c2=%0d ovf=%02X", dut.u_ppu.pal_bank_sel, dut.u_ppu.attr_base_hi,
                    {dut.u_ppu.lyc_hb, dut.u_ppu.attr_en}, dut.u_ppu.ovf_ly);
            for (int b = 1; b < 4; b++) begin
                $fwrite(f, " |");
                for (int i = 0; i < 16; i++) $fwrite(f, " %02X", {2'b00, dut.u_ppu.pal[b][i]});
            end
            $fwrite(f, "\n");
            $fdisplay(f, "E DMA src=%04X dst=%04X len=%04X ctrl=%02X act=%0d",
                      dut.u_dma.src_ptr, dut.u_dma.dst_ptr, dut.u_dma.len,
                      {5'd0, dut.u_dma.irq_en, dut.u_dma.mode_fill, dut.u_dma.ctrl_en}, dut.u_dma.dma_active);
            $fdisplay(f, "E IO pad=%02X ltx=%02X lrx=%02X lcfg=%02X busy=%0d",
                      dut.u_io.pad_state, dut.u_io.link_tx_reg, dut.u_io.link_rx_reg,
                      {1'b0, dut.u_io.link_cfg}, dut.u_io.link_busy);
            $fdisplay(f, "E PAD2 s2=%02X s3=%02X s4=%02X", dut.u_io.pad_state2, dut.u_io.pad_state3, dut.u_io.pad_state4);
            $fdisplay(f, "E SYS cause=%02X", {2'b00, dut.u_sys.cause});
            $fdisplay(f, "E TMR cnt=%04X rel=%04X ctrl=%02X psc=%03X exp=%0d", dut.u_tmr.cnt, dut.u_tmr.reload,
                      {dut.u_tmr.en, dut.u_tmr.irq_en, dut.u_tmr.auto_rl, 3'b000, dut.u_tmr.psc_sel}, dut.u_tmr.psc,
                      dut.u_tmr.expired);
            $fdisplay(f, "E MUL a=%02X b=%02X ctrl=%02X res=%04X acc=%06X", dut.u_mul.op_a, dut.u_mul.op_b,
                      dut.u_mul.ctrl, dut.u_mul.res, dut.u_mul.acc);
            $fwrite(f, "E PSG");
            for (int i = 0; i < 16; i++) $fwrite(f, " %02X", dut.u_psg.ctrl_reg[i]);
            $fwrite(f, " |");
            for (int i = 0; i < 16; i++) $fwrite(f, " %02X", dut.u_psg.wave_ram[i]);
            $fwrite(f, "\n");
            $fdisplay(f, "E AUD ticks=%0d ones=%0d fnv=%08X", aud_ticks, aud_ones, aud_hash);
            $fclose(f);
            $display("info: frames=%0d ppu_slot_addr cart=%0d rom=%0d ram=%0d",
                     frame_no, ppu_cart_reads, ppu_rom_reads, ppu_ram_reads);
            $finish;
        end
    end

    initial begin
        if (!$value$plusargs("cycles=%d", maxcyc)) maxcyc = 1000;
        if (!$value$plusargs("level=%d", level))   level = 1;
        if (!$value$plusargs("pad=%h", pad_byte))  pad_byte = 8'hFF;
        if (!$value$plusargs("pad2=%h", pad_byte2)) pad_byte2 = 8'h00;
        if (!$value$plusargs("pad3=%h", pad_byte3)) pad_byte3 = 8'h00;
        if (!$value$plusargs("pad4=%h", pad_byte4)) pad_byte4 = 8'h00;
        if (!$value$plusargs("rom=%s", romf))      begin $display("tb_trace: +rom=<file.hex> required"); $finish; end
        if (!$value$plusargs("trace=%s", tracef))  tracef = "trace_rtl.txt";
        for (int i = 0; i < 16384; i++) rom[i] = 8'h00;
        $readmemh(romf, rom);
        for (int i = 0; i < 16384; i++) cart[i] = 8'hFF;
        if ($value$plusargs("cart=%s", cartf)) $readmemh(cartf, cart);
        have_frame_out = $value$plusargs("frame=%s", framef);
        have_frame_dir = $value$plusargs("framedir=%s", framedir);
        if ($value$plusargs("padseq=%s", padseqf)) begin
            integer pf, nread, c;
            logic [7:0] v;
            pf = $fopen(padseqf, "r");
            if (pf == 0) begin $display("tb_trace: cannot open %s", padseqf); $finish; end
            while (pseq_n < 4096) begin
                nread = $fscanf(pf, "%d %h\n", c, v);
                if (nread != 2) break;
                pseq_cyc[pseq_n] = c;
                pseq_val[pseq_n] = v;
                pseq_n = pseq_n + 1;
            end
            $fclose(pf);
        end
        for (int i = 0; i < 80000; i++) fbuf[i] = 6'd0;
        for (int i = 0; i < 32768; i++) ram[i] = 8'h00;
        f = $fopen(tracef, "w");
        $fdisplay(f, "# OQ85 trace v2");
        repeat (6) @(posedge clk);
        #1 reset_n = 1;
        running = 1;
    end
endmodule
`default_nettype wire
