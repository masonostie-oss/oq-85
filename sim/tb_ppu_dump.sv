`timescale 1ns/1ps
`default_nettype none

module tb_ppu_dump;
    import oq85_pkg::*;

    logic        clk = 1'b0;
    logic        reset_n = 1'b0;
    logic        mmio_sel = 1'b0;
    logic [4:0]  mmio_addr = 5'd0;
    logic [7:0]  mmio_wdata = 8'd0;
    logic [7:0]  mmio_rdata;
    logic        mmio_we = 1'b0;
    logic [15:0] vram_addr;
    logic [7:0]  vram_rdata;
    logic        vram_req;
    logic        hsync, vsync, blank_n;
    logic [5:0]  pix_out;
    logic        irq_vblank, irq_lyc;

    logic [7:0] mem [0:65535];
    assign vram_rdata = vram_req ? mem[vram_addr] : 8'h00;

    oq_ppu dut (
        .clk(clk), .ce(1'b1), .reset_n(reset_n),
        .mmio_sel(mmio_sel), .mmio_addr(mmio_addr), .mmio_wdata(mmio_wdata),
        .mmio_rdata(mmio_rdata), .mmio_we(mmio_we),
        .vram_addr(vram_addr), .vram_rdata(vram_rdata), .vram_req(vram_req),
        .hsync(hsync), .vsync(vsync), .blank_n(blank_n), .pix_out(pix_out),
        .irq_vblank(irq_vblank), .irq_lyc(irq_lyc)
    );

    always #5 clk <= ~clk;

    task automatic mmio_wr(input logic [4:0] a, input logic [7:0] d);
        @(negedge clk);
        mmio_sel   = 1'b1;
        mmio_addr  = a;
        mmio_wdata = d;
        mmio_we    = 1'b1;
        @(posedge clk);
        @(negedge clk);
        mmio_sel   = 1'b0;
        mmio_we    = 1'b0;
    endtask

    task automatic mmio_rd(input logic [4:0] a, output logic [7:0] d);
        @(negedge clk);
        mmio_sel  = 1'b1;
        mmio_addr = a;
        mmio_we   = 1'b0;
        #1;
        d = mmio_rdata;
        @(negedge clk);
        mmio_sel  = 1'b0;
    endtask

    // Pack 8-bit 1bpp mask into 4 bytes of 4bpp (color 0..15) at base + id*32 + row*4
    task automatic put_tile4(input int base, input int id, input int row, input logic [7:0] mask, input logic [3:0] col, input logic [3:0] bgc);
        mem[base + id*32 + row*4 + 0] = { (mask[7]?col:bgc), (mask[6]?col:bgc) };
        mem[base + id*32 + row*4 + 1] = { (mask[5]?col:bgc), (mask[4]?col:bgc) };
        mem[base + id*32 + row*4 + 2] = { (mask[3]?col:bgc), (mask[2]?col:bgc) };
        mem[base + id*32 + row*4 + 3] = { (mask[1]?col:bgc), (mask[0]?col:bgc) };
    endtask

    task automatic capture_frame(input string path, input int w, input int h, input int total_clks, output int non_bg_px, output int lyc_cnt, output int vblk_cnt);
        int fd;
        int captured;
        int r8, g8, b8;
        int hs_cnt = 0, vs_cnt = 0;
        logic [5:0] bg_col;
        bg_col = 6'b11_11_10;
        non_bg_px = 0;
        lyc_cnt   = 0;
        vblk_cnt  = 0;
        captured  = 0;

        // Sync cleanly to the end of VSync so capture starts at (x=0, y=0)
        wait (vsync == 1'b1);
        wait (vsync == 1'b0);

        fd = $fopen(path, "w");
        $fwrite(fd, "P3\n%0d %0d\n255\n", w, h);

        repeat (total_clks) begin
            @(posedge clk);
            if (irq_lyc)    lyc_cnt++;
            if (irq_vblank) vblk_cnt++;
            if (hsync)      hs_cnt++;
            if (vsync)      vs_cnt++;
            if (blank_n && captured < (w * h)) begin
                if (pix_out != bg_col && pix_out != 6'd0) non_bg_px++;
                r8 = int'(pix_out[5:4]) * 85;
                g8 = int'(pix_out[3:2]) * 85;
                b8 = int'(pix_out[1:0]) * 85;
                $fwrite(fd, "%0d %0d %0d\n", r8, g8, b8);
                captured++;
            end
        end
        $fclose(fd);
        $display("[DUMP] %s : captured %0d/%0d pixels, non-bg=%0d, LYC_IRQs=%0d, VBLK_IRQs=%0d",
                 path, captured, w*h, non_bg_px, lyc_cnt, vblk_cnt);
        if (captured != w * h || non_bg_px == 0 || lyc_cnt == 0 || vblk_cnt == 0 || hs_cnt == 0 || vs_cnt == 0) begin
            $display("[FAIL] Frame validation failed for %s", path);
            $fatal(1);
        end
    endtask

    initial begin
        logic [7:0] rd_val;
        int non_bg, lyc_c, vblk_c;

        for (int i = 0; i < 65536; i++) mem[i] = 8'h00;

        reset_n  = 1'b0;
        repeat (4) @(posedge clk);
        reset_n  = 1'b1;

        // ---------------- 400x200 4bpp 16-colour screen ----------------
        reset_n  = 1'b0;
        repeat (4) @(posedge clk);
        reset_n  = 1'b1;

        // Station Tile 1: blue/cyan border; Tile 2: red '8'; Tile 3: yellow '5'; Tile 4: green sprite
        put_tile4(32'h4000, 1, 0, 8'b11111111, 4'd8, 4'd15);
        put_tile4(32'h4000, 1, 1, 8'b10000001, 4'd6, 4'd15);
        put_tile4(32'h4000, 1, 2, 8'b10111101, 4'd6, 4'd15);
        put_tile4(32'h4000, 1, 3, 8'b10111101, 4'd6, 4'd15);
        put_tile4(32'h4000, 1, 4, 8'b10111101, 4'd6, 4'd15);
        put_tile4(32'h4000, 1, 5, 8'b10111101, 4'd6, 4'd15);
        put_tile4(32'h4000, 1, 6, 8'b10000001, 4'd6, 4'd15);
        put_tile4(32'h4000, 1, 7, 8'b11111111, 4'd8, 4'd15);

        put_tile4(32'h4000, 2, 0, 8'b01111100, 4'd4, 4'd0); // Red '8'
        put_tile4(32'h4000, 2, 1, 8'b11000110, 4'd4, 4'd0);
        put_tile4(32'h4000, 2, 2, 8'b11000110, 4'd4, 4'd0);
        put_tile4(32'h4000, 2, 3, 8'b01111100, 4'd10, 4'd0);
        put_tile4(32'h4000, 2, 4, 8'b11000110, 4'd4, 4'd0);
        put_tile4(32'h4000, 2, 5, 8'b11000110, 4'd4, 4'd0);
        put_tile4(32'h4000, 2, 6, 8'b01111100, 4'd4, 4'd0);

        put_tile4(32'h4000, 3, 0, 8'b11111110, 4'd7, 4'd0); // Yellow '5'
        put_tile4(32'h4000, 3, 1, 8'b11000000, 4'd7, 4'd0);
        put_tile4(32'h4000, 3, 2, 8'b11111100, 4'd7, 4'd0);
        put_tile4(32'h4000, 3, 3, 8'b00000110, 4'd7, 4'd0);
        put_tile4(32'h4000, 3, 4, 8'b00000110, 4'd7, 4'd0);
        put_tile4(32'h4000, 3, 5, 8'b11000110, 4'd7, 4'd0);
        put_tile4(32'h4000, 3, 6, 8'b01111100, 4'd7, 4'd0);

        put_tile4(32'h4000, 4, 0, 8'b00111100, 4'd5, 4'd0); // Green diamond sprite
        put_tile4(32'h4000, 4, 1, 8'b01111110, 4'd5, 4'd0);
        put_tile4(32'h4000, 4, 2, 8'b11111111, 4'd8, 4'd0);
        put_tile4(32'h4000, 4, 3, 8'b11111111, 4'd8, 4'd0);
        put_tile4(32'h4000, 4, 4, 8'b01111110, 4'd5, 4'd0);
        put_tile4(32'h4000, 4, 5, 8'b00111100, 4'd5, 4'd0);

        // Station 64x32 map ($6000)
        for (int c = 0; c < 64; c++) begin
            mem[32'h6000 + 0*64 + c]  = 8'd1;
            mem[32'h6000 + 24*64 + c] = 8'd1;
        end
        mem[32'h6000 + 6*64 + 24] = 8'd2;
        mem[32'h6000 + 6*64 + 25] = 8'd3;

        // OAM ($7800): Sprite 0 at X=40, Sprite 1 at X=320 (256+64 -> Attr[4]=1!)
        mem[32'h7800] = 8'd96; mem[32'h7801] = 8'd40; mem[32'h7802] = 8'd4; mem[32'h7803] = 8'h00;
        mem[32'h7804] = 8'd96; mem[32'h7805] = 8'd64; mem[32'h7806] = 8'd4; mem[32'h7807] = 8'h10; // X=320!
        for (int s = 2; s < 32; s++) mem[32'h7800 + s*4] = 8'd240;

        // Set Station pal[0] to deep dark blue background
        mmio_wr(5'h10, 8'b0000_0001);
        mmio_wr(5'h06, 8'h40); // TILE_HI = $4000 (8 KB for 4bpp)
        mmio_wr(5'h07, 8'h60); // MAP_HI  = $6000 (2 KB for 64x32)
        mmio_wr(5'h08, 8'h78); // OAM_HI  = $7800
        mmio_wr(5'h02, 8'd4);  // SCX = 4
        mmio_wr(5'h05, 8'd100);// LYC = 100
        mmio_wr(5'h00, 8'hEF); // Disp + VBlank + LYC + Spr + BG, plus the two reserved bits (must be ignored)

        // MMIO readback; reserved PPU_CTRL bits 1:0 read 0
        mmio_rd(5'h00, rd_val);
        if (rd_val != 8'hEC) begin $display("[FAIL] PPU_CTRL readback %h (expected EC)", rd_val); $fatal(1); end
        mmio_rd(5'h06, rd_val);
        if (rd_val != 8'h40) begin $display("[FAIL] PPU_TILE_HI readback %h", rd_val); $fatal(1); end
        $display("[PASS] MMIO readback verified (PPU_CTRL=$EC with reserved bits ignored, PPU_TILE_HI=$40)");

        capture_frame("sim/ppu_station.ppm", 400, 200, 592*225, non_bg, lyc_c, vblk_c);
        $display("[PASS] Summary: non_bg=%0d lyc=%0d vblk=%0d", non_bg, lyc_c, vblk_c);
        $display("=== ALL PHASE 1A OQ-PPU RTL PIXEL TESTS PASSED ===");
        $finish;
    end
endmodule
`default_nettype wire
