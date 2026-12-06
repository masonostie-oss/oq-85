`timescale 1ns/1ps
`default_nettype none
// Two OQ 85 chips joined by the link cable (W6, roadmap A7): chip A and chip B, each with its own RAM, system ROM and
// flat cart, on one 32 MHz clock and one reset.  Wires: A.link_tx -> B.link_rx, B.link_tx -> A.link_rx, link_clk shared
// with the board's pull-down.  Each chip writes the same trace as sim/tb_trace.sv (F, Q, W, P and E lines), so
// tools/link2.py can compare each one with its own emulator (two emulators in lockstep, the link wired between them).
//
//   plusargs: +cycles=N   +a_rom= +a_cart= +a_trace= +a_pad=   +b_rom= +b_cart= +b_trace= +b_pad=
//
// Chip B in slave mode sees chip A's master clock through its 2-flop synchroniser: A changes link_clk at its ce edge,
// B acts on it in sub 2 of the next cycle and raises its link IRQ in sub 3, which the CPU captures at the ce edge.
module tb_link2;
    localparam real HALF_NS = 15.625;
    logic clk = 0, reset_n = 0;
    always #(HALF_NS) clk = ~clk;

    tri0  link_clk;
    wire  a_tx, b_tx;
    int   maxcyc = 1000;
    logic a_done, b_done;

    oq_link_node #(.ID(0)) na (.clk(clk), .reset_n(reset_n), .link_tx(a_tx), .link_rx(b_tx), .link_clk(link_clk),
                               .maxcyc(maxcyc), .done(a_done));
    oq_link_node #(.ID(1)) nb (.clk(clk), .reset_n(reset_n), .link_tx(b_tx), .link_rx(a_tx), .link_clk(link_clk),
                               .maxcyc(maxcyc), .done(b_done));

    always @(posedge clk) if (a_done && b_done) $finish;

    initial begin
        if (!$value$plusargs("cycles=%d", maxcyc)) maxcyc = 1000;
        repeat (6) @(posedge clk);
        #1 reset_n = 1;
    end
endmodule

// One chip with its memories and the trace writer (a trimmed copy of sim/tb_trace.sv: no board, no frame files)
module oq_link_node #(parameter int ID = 0) (
    input  logic clk,
    input  logic reset_n,
    output wire  link_tx,
    input  wire  link_rx,
    inout  wire  link_clk,
    input  int   maxcyc,
    output logic done
);
    wire [15:0] mem_addr;
    wire [7:0]  mem_wdata;
    wire        mem_we, mem_en;
    logic [7:0] mem_rdata;
    wire        hsync, vsync, blank_n, pwm_out, pad_clk, halted;
    wire [5:0]  pix_out;
    logic       pad_data, pad_data2;
    logic [7:0] pad_byte;

    oq_top dut (.clk(clk), .reset_n(reset_n),
                .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_we(mem_we), .mem_en(mem_en), .mem_rdata(mem_rdata),
                .hsync(hsync), .vsync(vsync), .blank_n(blank_n), .pix_out(pix_out), .pwm_out(pwm_out),
                .pad_clk(pad_clk), .pad_data(pad_data), .pad_data2(pad_data2), .link_tx(link_tx), .link_rx(link_rx),
                .link_clk(link_clk), .halted(halted));

    wire [15:0] pad_word = {pad_byte, 8'h00};
    always_comb pad_data  = (dut.u_io.pad_bit_cnt != 5'd0) ? pad_word[dut.u_io.pad_bit_cnt - 5'd1] : 1'b1;
    always_comb pad_data2 = (dut.u_io.pad_bit_cnt != 5'd0) ? 1'b0 : 1'b1;

    logic [7:0] ram  [0:32767];
    logic [7:0] rom  [0:16383];
    logic [7:0] cart [0:16383];
    always_comb begin
        if (mem_addr < 16'h8000)       mem_rdata = ram[mem_addr[14:0]];
        else if (mem_addr >= 16'hC000) mem_rdata = rom[mem_addr[13:0]];
        else                           mem_rdata = cart[mem_addr[13:0]];
    end
    always @(posedge clk) if (mem_we && mem_addr < 16'h8000) ram[mem_addr[14:0]] <= mem_wdata;

    integer f;
    int     cyc = 0, frame_no = 0, vis_count = 0, aud_ticks = 0, aud_ones = 0;
    logic [31:0] vis_hash = 32'h811C9DC5, aud_hash = 32'h811C9DC5;
    string  pfx, romf, tracef, cartf;

    function automatic logic [31:0] fnv_step(input logic [31:0] h, input logic [7:0] b);
        fnv_step = (h ^ {24'd0, b}) * 32'h01000193;
    endfunction

    wire [1:0] sub_w = dut.sub;

    always @(posedge clk) if (reset_n && !done) begin
        if (dut.wr_q)
            $fdisplay(f, "W %0d %04X %02X", cyc, dut.m_addr, dut.m_wdata);
        if (dut.ce) begin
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
                vis_hash  = fnv_step(vis_hash, {2'b00, pix_out});
                vis_count = vis_count + 1;
            end
            if (dut.u_ppu.ly == 8'd224 && dut.u_ppu.h_cnt == dut.u_ppu.h_total - 10'd1) begin
                $fdisplay(f, "P %0d %0d %08X", frame_no, vis_count, vis_hash);
                frame_no  = frame_no + 1;
                vis_count = 0;
                vis_hash  = 32'h811C9DC5;
            end
            cyc = cyc + 1;
        end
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
            $fdisplay(f, "E IO pad=%02X ltx=%02X lrx=%02X lcfg=%02X busy=%0d",
                      dut.u_io.pad_state, dut.u_io.link_tx_reg, dut.u_io.link_rx_reg,
                      {1'b0, dut.u_io.link_cfg}, dut.u_io.link_busy);
            $fdisplay(f, "E SYS cause=%02X", {2'b00, dut.u_sys.cause});
            $fdisplay(f, "E TMR cnt=%04X rel=%04X ctrl=%02X psc=%03X exp=%0d", dut.u_tmr.cnt, dut.u_tmr.reload,
                      {dut.u_tmr.en, dut.u_tmr.irq_en, dut.u_tmr.auto_rl, 3'b000, dut.u_tmr.psc_sel}, dut.u_tmr.psc,
                      dut.u_tmr.expired);
            $fdisplay(f, "E AUD ticks=%0d ones=%0d fnv=%08X", aud_ticks, aud_ones, aud_hash);
            $fclose(f);
            done <= 1'b1;
        end
    end

    initial begin
        done = 0;
        pfx = (ID == 0) ? "a_" : "b_";
        if (!$value$plusargs({pfx, "pad=%h"}, pad_byte)) pad_byte = 8'hFF;
        if (!$value$plusargs({pfx, "rom=%s"}, romf)) begin $display("tb_link2: +%srom= required", pfx); $finish; end
        if (!$value$plusargs({pfx, "trace=%s"}, tracef)) tracef = {pfx, "trace.txt"};
        for (int i = 0; i < 16384; i++) rom[i] = 8'h00;
        $readmemh(romf, rom);
        for (int i = 0; i < 16384; i++) cart[i] = 8'hFF;
        if ($value$plusargs({pfx, "cart=%s"}, cartf)) $readmemh(cartf, cart);
        for (int i = 0; i < 32768; i++) ram[i] = 8'h00;
        f = $fopen(tracef, "w");
        $fdisplay(f, "# OQ85 trace v2 (link node %0d)", ID);
    end
endmodule
`default_nettype wire
