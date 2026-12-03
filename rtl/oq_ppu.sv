// ============================================================================
// OQ-PPU: 2:1 Aspect Tile & 32-Sprite Display Engine ($8000-$801F)
// ============================================================================
`default_nettype none

module oq_ppu (
    input  logic        clk,
    input  logic        reset_n,
    input  logic        bin_mode,      // 0 = Pocket 85 (200x100), 1 = Station 85 (400x200)
    input  logic        mmio_sel,
    input  logic [4:0]  mmio_addr,
    input  logic [7:0]  mmio_wdata,
    input  logic        mmio_we,
    output logic [15:0] vram_addr,
    input  logic [7:0]  vram_rdata,
    output logic        vram_req,
    output logic        hsync,
    output logic        vsync,
    output logic        blank_n,
    output logic [3:0]  pix_out,
    output logic        irq_vblank,
    output logic        irq_lyc
);

    // Control & status registers
    logic [7:0] ppu_ctrl;    // [7] En, [6] VBlank IRQ, [5] LYC IRQ, [4] 8x16 Spr, [3] Spr En, [2] BG En, [1:0] Mode
    logic [7:0] ppu_stat;    // [2] LYC flag (W1C), [1] VBlank flag (W1C)
    logic [7:0] scx;
    logic [7:0] scy;
    logic [8:0] ly;          // Current scanline (0..261)
    logic [7:0] lyc;         // Scanline IRQ target
    logic [7:0] tile_base_hi;
    logic [7:0] map_base_hi;
    logic [7:0] oam_base_hi;
    logic [5:0] pal [0:15];

    // Timing counters (simplified horizontal dot & scanline sequencer)
    logic [9:0] h_cnt;
    logic [7:0] latched_tile_id;
    logic [7:0] latched_tile_row;
    logic [3:0] active_pix;

    wire disp_en    = ppu_ctrl[7];
    wire vblk_irq_e = ppu_ctrl[6];
    wire lyc_irq_e  = ppu_ctrl[5];
    wire bg_en      = ppu_ctrl[2];
    wire is_station = bin_mode || (ppu_ctrl[1:0] == 2'b01);

    wire [9:0] active_w = is_station ? 10'd400 : 10'd200;
    wire [8:0] active_h = is_station ? 9'd200  : 9'd100;
    wire [9:0] h_total  = 10'd456;
    wire [8:0] v_total  = 9'd262;

    wire in_vblank = (ly >= active_h);
    wire in_hblank = (h_cnt >= active_w);
    wire visible   = disp_en && !in_vblank && !in_hblank;

    // During even phase (clk == 0), PPU fetches tilemap byte then 8x8 tile row byte
    wire [7:0] eff_y      = ly[7:0] + scy;
    wire [7:0] eff_x      = h_cnt[7:0] + scx;
    wire [15:0] map_addr  = {map_base_hi, eff_y[7:3], eff_x[7:3]};
    wire [15:0] tile_addr = {tile_base_hi, latched_tile_id, eff_y[2:0]};

    always_comb begin
        vram_req  = 1'b0;
        vram_addr = 16'h0000;
        if (disp_en && !in_vblank && (h_cnt < active_w)) begin
            vram_req = 1'b1;
            if (h_cnt[0] == 1'b0)
                vram_addr = map_addr;
            else
                vram_addr = tile_addr;
        end
    end

    // Pixel output: Station uses 4-bit palette index; Pocket uses 2-bit shade in [1:0]
    always_comb begin
        hsync   = (h_cnt >= (active_w + 10'd8)) && (h_cnt < (active_w + 10'd24));
        vsync   = (ly    >= (active_h + 9'd4))  && (ly    < (active_h + 9'd8));
        blank_n = visible;
        if (!visible) begin
            pix_out = 4'h0;
        end else if (is_station) begin
            pix_out = active_pix;
        end else begin
            pix_out = {2'b00, active_pix[1:0]};
        end
    end

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            ppu_ctrl         <= 8'h00;
            ppu_stat         <= 8'h00;
            scx              <= 8'h00;
            scy              <= 8'h00;
            ly               <= 9'd0;
            lyc              <= 8'h00;
            tile_base_hi     <= 8'h60;
            map_base_hi      <= 8'h70;
            oam_base_hi      <= 8'h78;
            h_cnt            <= 10'd0;
            latched_tile_id  <= 8'h00;
            latched_tile_row <= 8'h00;
            active_pix       <= 4'h0;
            irq_vblank       <= 1'b0;
            irq_lyc          <= 1'b0;
            for (int i = 0; i < 16; i++) pal[i] <= 6'(i * 4);
        end else begin
            irq_vblank <= 1'b0;
            irq_lyc    <= 1'b0;

            // Capture VRAM reads during even clock phase (~clk)
            if (!clk && disp_en && !in_vblank && (h_cnt < active_w)) begin
                if (h_cnt[0] == 1'b0)
                    latched_tile_id <= vram_rdata;
                else
                    latched_tile_row <= vram_rdata;
            end

            // Select pixel from 2bpp tile row or simple fallback pattern when BG disabled
            if (bg_en) begin
                case (eff_x[2:1])
                    2'd0: active_pix = {2'b00, latched_tile_row[7:6]};
                    2'd1: active_pix = {2'b00, latched_tile_row[5:4]};
                    2'd2: active_pix = {2'b00, latched_tile_row[3:2]};
                    2'd3: active_pix = {2'b00, latched_tile_row[1:0]};
                endcase
            end else begin
                active_pix = 4'h0;
            end

            // MMIO register writes ($8000-$801F)
            if (mmio_sel && mmio_we) begin
                case (mmio_addr)
                    5'h00: ppu_ctrl     <= mmio_wdata;
                    5'h01: begin // Write-1-to-clear status flags
                        if (mmio_wdata[2]) ppu_stat[2] <= 1'b0;
                        if (mmio_wdata[1]) ppu_stat[1] <= 1'b0;
                    end
                    5'h02: scx          <= mmio_wdata;
                    5'h03: scy          <= mmio_wdata;
                    5'h05: lyc          <= mmio_wdata;
                    5'h06: tile_base_hi <= mmio_wdata;
                    5'h07: map_base_hi  <= mmio_wdata;
                    5'h08: oam_base_hi  <= mmio_wdata;
                    default: begin
                        if (mmio_addr[4] == 1'b1) // $8010-$801F palette table
                            pal[mmio_addr[3:0]] <= mmio_wdata[5:0];
                    end
                endcase
            end

            // Horizontal & scanline progression
            if (h_cnt == (h_total - 10'd1)) begin
                h_cnt <= 10'd0;
                if (ly == (v_total - 9'd1)) begin
                    ly <= 9'd0;
                end else begin
                    ly <= ly + 9'd1;
                    // Trigger VBlank IRQ at start of vertical blanking
                    if ((ly + 9'd1) == active_h) begin
                        ppu_stat[1] <= 1'b1;
                        if (vblk_irq_e) irq_vblank <= 1'b1;
                    end
                    // Trigger LYC scanline IRQ when LY matches LYC
                    if ({1'b0, ly + 9'd1} == {1'b0, lyc}) begin
                        ppu_stat[2] <= 1'b1;
                        if (lyc_irq_e) irq_lyc <= 1'b1;
                    end
                end
            end else begin
                h_cnt <= h_cnt + 10'd1;
            end
        end
    end

endmodule