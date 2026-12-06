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
//     +board            the Platform Contract board (W6): rtl/board/oq_mapper.sv answers $FFE0-$FFEF and maps the cart
//                       window onto board ROM, the side card, the top card or device RAM; rtl/board/oq_rtc.sv is the
//                       clock chip.  Without +board the window is the flat +cart image above.  With it:
//       +brom=<hex> +brom_size=N        board ROM image and size in bytes (at most 256 KB)
//       +side=<hex> +side_size=N +side_ram=N   side card image, size, first RAM byte (N = size: all ROM)
//       +top=<hex>  +top_size=N  +top_ram=N    top card, the same;  +has_top=0 for a Pocket (no top slot)
//       +dram_size=N                    device RAM size (at most 64 KB, starts zeroed)
//       +rtc=<hex>                      the clock chip's 64 registers
//       +pins=<hex>                     card lines at reset: [0] side present [1] side WP [2] top present [3] top WP
//                                       [4] battery low
//       +boardseq=<file>                lines "cycle P hh" (card lines from that cycle on) and "cycle T" (one clock tick
//                                       before that cycle); both change in sub 3 of the cycle before, so the CPU and
//                                       the PPU see them first in that cycle, like emu/oq85_board.py
//
// Trace lines (pre-edge state, see emu/oq85_emu.py for the matching code):
//   F cyc pc regs flags      instruction fetch          Q cyc pc flags sp    interrupt entry
//   W cyc addr data          bus write (RAM or MMIO)    P n count hash       video frame pixel-stream hash
//   C ...                    per-cycle state (level 2)  E ...                final state (+board adds E MAP, E BRD)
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
    // ---------------- Platform Contract board (+board) ----------------
    logic        board = 0, has_top = 1;
    logic [7:0]  pins = 8'h00;
    logic        rtc_tick = 0;
    int          brom_size = 0, side_size = 0, side_ram = 0, top_size = 0, top_ram = 0, dram_size = 0;
    logic [7:0]  brom  [0:262143];
    logic [7:0]  sidec [0:262143];
    logic [7:0]  topc  [0:262143];
    logic [7:0]  dram  [0:65535];
    wire         reg_hit, win_hit, win_we, rtc_we;
    wire [7:0]   reg_rdata, rtc_rdata;
    wire [1:0]   win_src;
    wire [21:0]  win_addr;
    wire [5:0]   rtc_addr;

    oq_mapper u_map (.clk(clk), .reset_n(reset_n), .has_top(has_top),
                     .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_we(mem_we), .mem_en(mem_en),
                     .side_present(pins[0]), .side_wp(pins[1]), .top_present(pins[2]), .top_wp(pins[3]),
                     .batt_low(pins[4]),
                     .reg_hit(reg_hit), .reg_rdata(reg_rdata),
                     .win_hit(win_hit), .win_src(win_src), .win_addr(win_addr), .win_we(win_we),
                     .rtc_addr(rtc_addr), .rtc_we(rtc_we), .rtc_rdata(rtc_rdata));
    oq_rtc u_rtc (.clk(clk), .tick(rtc_tick), .addr(rtc_addr), .we(rtc_we), .wdata(mem_wdata), .rdata(rtc_rdata));

    function automatic logic [7:0] win_read(input logic [1:0] src, input logic [21:0] a);
        int ai;
        ai = int'(a);
        case (src)
            2'd0:    win_read = (ai < brom_size) ? brom[ai] : 8'hFF;
            2'd1:    win_read = (pins[0] && ai < side_size) ? sidec[ai] : 8'hFF;
            2'd2:    win_read = (has_top && pins[2] && ai < top_size) ? topc[ai] : 8'hFF;
            default: win_read = (ai < dram_size) ? dram[ai] : 8'hFF;
        endcase
    endfunction

    always_comb begin
        if (mem_addr < 16'h8000)        mem_rdata = ram[mem_addr[14:0]];
        else if (board && reg_hit)      mem_rdata = reg_rdata;
        else if (mem_addr >= 16'hC000)  mem_rdata = rom[mem_addr[13:0]];
        else if (board && win_hit)      mem_rdata = win_read(win_src, win_addr);
        else                            mem_rdata = cart[mem_addr[13:0]];
    end
    always @(posedge clk) if (mem_we && mem_addr < 16'h8000) ram[mem_addr[14:0]] <= mem_wdata;
    always @(posedge clk) if (board && win_we) begin
        int ai;
        ai = int'(win_addr);
        case (win_src)
            2'd1:    if (ai < side_size && ai >= side_ram) sidec[ai] <= mem_wdata;
            2'd2:    if (ai < top_size && ai >= top_ram)   topc[ai]  <= mem_wdata;
            2'd3:    if (ai < dram_size)                   dram[ai]  <= mem_wdata;
            default: ;
        endcase
    end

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

    // board events for cycle N: card lines and clock ticks change in sub 3 of cycle N-1 (cyc = N-1 there)
    int          bseq_cyc [0:4095];
    logic [8:0]  bseq_val [0:4095];      // bit 8 = clock tick, else the card lines
    int          bseq_n = 0, bseq_i = 0;
    always @(negedge clk) begin
        rtc_tick <= 1'b0;
        if (reset_n && running && sub_w == 2'd3) begin
            while (bseq_i < bseq_n && bseq_cyc[bseq_i] <= cyc + 1) begin
                if (bseq_val[bseq_i][8]) rtc_tick <= 1'b1;
                else                     pins = bseq_val[bseq_i][7:0];
                bseq_i = bseq_i + 1;
            end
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
            if (board) begin
                logic [31:0] hs, ht, hd, hr;
                $fwrite(f, "E MAP");
                for (int k = 0; k < 16; k++) begin
                    logic [7:0] v;
                    case (k)
                        0: v = {6'd0, u_map.src_a};   1: v = u_map.base_a;   2: v = u_map.page_a;
                        3: v = {6'd0, u_map.src_b};   4: v = u_map.base_b;   5: v = u_map.page_b;
                        6: v = {5'd0, u_map.shadow, u_map.we_b, u_map.we_a};
                        7: v = u_map.armed ? 8'h5A : 8'h00;
                        8: v = {1'b0, pins[4], has_top & u_map.chg_top, u_map.chg_side, has_top & pins[3],
                                has_top & pins[2], pins[1], pins[0]};
                        9: v = 8'h01;
                        12: v = {2'd0, u_map.rtc_addr};
                        13: v = (u_map.rtc_addr == 6'h0A) ? {1'b0, u_rtc.regs[10][6:0]} : (u_map.rtc_addr == 6'h0C) ? 8'h00 :
                                (u_map.rtc_addr == 6'h0D) ? 8'h80 : u_rtc.regs[u_map.rtc_addr];
                        default: v = 8'h00;
                    endcase
                    $fwrite(f, " %02X", v);
                end
                $fwrite(f, "\n");
                hs = 32'h811C9DC5; ht = 32'h811C9DC5; hd = 32'h811C9DC5; hr = 32'h811C9DC5;
                for (int i = 0; i < side_size; i++) hs = fnv_step(hs, sidec[i]);
                for (int i = 0; i < top_size; i++)  ht = fnv_step(ht, topc[i]);
                for (int i = 0; i < dram_size; i++) hd = fnv_step(hd, dram[i]);
                for (int i = 0; i < 64; i++)        hr = fnv_step(hr, u_rtc.regs[i]);
                if (side_size == 0) hs = 0;
                if (top_size == 0 || !has_top) ht = 0;
                $fdisplay(f, "E BRD side=%08X top=%08X dram=%08X rtc=%08X", hs, ht, hd, hr);
            end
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
        if ($test$plusargs("board")) begin
            string bf;
            int    hv;
            board = 1;
            if ($value$plusargs("has_top=%d", hv)) has_top = (hv != 0);
            if ($value$plusargs("pins=%h", hv)) pins = hv[7:0];
            for (int i = 0; i < 262144; i++) begin brom[i] = 8'hFF; sidec[i] = 8'hFF; topc[i] = 8'hFF; end
            for (int i = 0; i < 65536; i++) dram[i] = 8'h00;
            for (int i = 0; i < 64; i++) u_rtc.regs[i] = 8'h00;
            void'($value$plusargs("brom_size=%d", brom_size));
            void'($value$plusargs("side_size=%d", side_size));
            void'($value$plusargs("top_size=%d", top_size));
            void'($value$plusargs("dram_size=%d", dram_size));
            side_ram = side_size; top_ram = top_size;
            void'($value$plusargs("side_ram=%d", side_ram));
            void'($value$plusargs("top_ram=%d", top_ram));
            if ($value$plusargs("brom=%s", bf)) $readmemh(bf, brom);
            if ($value$plusargs("side=%s", bf)) $readmemh(bf, sidec);
            if ($value$plusargs("top=%s", bf))  $readmemh(bf, topc);
            if ($value$plusargs("rtc=%s", bf))  $readmemh(bf, u_rtc.regs);
            if ($value$plusargs("boardseq=%s", bf)) begin
                integer bfd, nread, c;
                string  kind;
                int     v;
                bfd = $fopen(bf, "r");
                if (bfd == 0) begin $display("tb_trace: cannot open %s", bf); $finish; end
                while (bseq_n < 4096) begin
                    nread = $fscanf(bfd, "%d %s %h\n", c, kind, v);
                    if (nread < 2) break;
                    bseq_cyc[bseq_n] = c;
                    bseq_val[bseq_n] = (kind == "T") ? 9'h100 : {1'b0, v[7:0]};
                    bseq_n = bseq_n + 1;
                end
                $fclose(bfd);
            end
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
