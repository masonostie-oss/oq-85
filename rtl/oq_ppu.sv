// ============================================================================
// OQ-PPU: 2:1 Landscape Tile & 32-Sprite Display Engine ($8000-$801F)
// Spec: OQ85-REV3 | one screen for the whole family: 400x200, 4bpp (32 B/tile)
// REV3 package 3: four palette banks of 16 (R3-5, shared by BG and sprites), the tile attribute map (R3-6: flips,
// bank, BG priority, 9th tile bit, enabled by PPU_CTRL2 bit 0); package 2: sprite edge wrap (R3-8).
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

// File scope, not inside the module, so Yosys can read the RTL as it is (Yosys rejects an import inside a module).
/* verilator lint_off IMPORTSTAR */
import oq85_pkg::*;
/* verilator lint_on IMPORTSTAR */

module oq_ppu (
    input  logic        clk,
    input  logic        ce,            // 1 dot advance pulse per system cycle
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [4:0]  mmio_addr,
    input  logic [7:0]  mmio_wdata,
    output logic [7:0]  mmio_rdata,
    input  logic        mmio_we,
    output logic [15:0] vram_addr,
    input  logic [7:0]  vram_rdata,
    output logic        vram_req,
    output logic        hsync,
    output logic        vsync,
    output logic        blank_n,
    output logic [5:0]  pix_out,       // 6-bit RGB222 palette-mapped pixel
    output logic        irq_vblank,
    output logic        irq_lyc
);

    // ------------------------------------------------------------------------
    // MMIO Registers ($8000-$801F)
    // ------------------------------------------------------------------------
    logic [7:0] ppu_ctrl;    // [7]En [6]VBlkIRQ [5]LYCIRQ [4]8x16 [3]SprEn [2]BGEn [1:0]reserved (read 0)
    logic       lyc_flag;    // PPU_STAT[2] W1C
    logic       vblank_flag; // PPU_STAT[1] W1C
    logic       spr_overflow;// PPU_STAT[0] RO (cleared on frame start)
    logic [7:0] scx;
    logic       scx_hi;      // PPU_SCX_HI[0] -> 9-bit horizontal scroll (0..511)
    logic [7:0] scy;
    logic [7:0] ly;          // Current scanline (0..224)
    logic [7:0] lyc;
    logic [7:0] tile_base_hi;
    logic [7:0] map_base_hi;
    logic [7:0] oam_base_hi;
    logic [5:0] pal [0:3][0:15];  // 4 banks x 16 entries x RGB222 (R3-5)
    logic [1:0] pal_bank_sel;     // PPU_PAL_BANK ($800A): the bank shown in the $8010-$801F window
    logic [7:0] attr_base_hi;     // PPU_ATTR_HI ($800B)
    logic       attr_en;          // PPU_CTRL2 ($800C) bit 0: tile attribute map on (R3-6)
    logic       lyc_hb;           // PPU_CTRL2 bit 1: LYC fires at the start of the blank of line LYC (h 400), not at h 0
    logic [7:0] ovf_ly;           // PPU_OVF_LY ($800D) RO: first line that dropped a sprite this frame, $FF = none

    wire disp_en    = ppu_ctrl[7];
    wire vblk_irq_e = ppu_ctrl[6];
    wire lyc_irq_e  = ppu_ctrl[5];
    wire spr_8x16   = ppu_ctrl[4];
    wire spr_en     = ppu_ctrl[3];
    wire bg_en      = ppu_ctrl[2];
    wire [9:0] active_w = VID_W;
    wire [7:0] active_h = VID_H;
    wire [9:0] h_total  = VID_H_TOTAL;

    // ------------------------------------------------------------------------
    // Timing Counters & Sync
    // ------------------------------------------------------------------------
    logic [9:0] h_cnt;
    wire [7:0]  next_ly   = (ly == (VID_V_TOTAL - 8'd1)) ? 8'd0 : (ly + 8'd1);
    wire        in_vblank = (ly >= active_h);
    wire        in_hblank = (h_cnt >= active_w);
    wire        visible   = disp_en && !in_vblank && !in_hblank;

    wire [9:0]  prefetch_start = h_total - 10'd16;
    wire [9:0]  prefetch1_start = h_total - 10'd8;
    wire        in_bg_prefetch = disp_en && (next_ly < active_h) && (h_cnt >= prefetch_start);
    wire        in_bg_active   = disp_en && !in_vblank && !in_hblank;
    wire        in_bg_fetch    = in_bg_active || in_bg_prefetch;

    // ------------------------------------------------------------------------
    // Background Tile Pipeline (Cur + Next 8-pixel buffers + Fetch buffer)
    // ------------------------------------------------------------------------
    logic [3:0] cur_tile_row   [0:7];
    logic [3:0] nxt_tile_row   [0:7];
    logic [3:0] fetch_tile_row [0:7];
    logic [7:0] bg_tile_id;
    logic [7:0] bg_attr;          // attribute byte of the tile being fetched
    logic [1:0] cur_bank, nxt_bank;
    logic       cur_bgpri, nxt_bgpri;
    // attribute: [7] BG over sprites [6] Y flip [5] X flip [3] tile bit 8 [1:0] palette bank; all 0 with ATTR_EN off
    wire  [7:0] bg_attr_eff = attr_en ? bg_attr : 8'h00;

    wire [8:0]  scx_full = {scx_hi, scx};
    wire [7:0]  bg_fetch_y = (in_bg_prefetch ? next_ly : ly) + scy;
    wire [4:0]  bg_tile_row_idx = bg_fetch_y[7:3];
    wire [2:0]  bg_fine_y       = bg_attr_eff[6] ? ~bg_fetch_y[2:0] : bg_fetch_y[2:0];
    wire [2:0]  bg_sub          = h_cnt[2:0];

    logic [5:0] bg_fetch_col;
    always_comb begin
        if (in_bg_prefetch) begin
            if (h_cnt < prefetch1_start)
                bg_fetch_col = scx_full[8:3];
            else
                bg_fetch_col = scx_full[8:3] + 6'd1;
        end else begin
            bg_fetch_col = scx_full[8:3] + h_cnt[8:3] + 6'd2;
        end
    end

    // Fetch slots per 8-dot tile.  ATTR_EN = 0: map, then the 4 tile bytes (subs 0-4), exactly as before REV3.
    // ATTR_EN = 1: map, attribute, then the 4 tile bytes (subs 0-5), because the flips and tile bit 8 change the
    // tile address.  Either way the buffers swap at sub 7, so the extra slot costs no pixel time.
    logic [1:0] bg_byte_off;
    logic       bg_need_fetch;
    logic       bg_tile_byte;          // this slot fetches a tile byte
    always_comb begin
        bg_byte_off   = 2'd0;
        bg_need_fetch = 1'b0;
        bg_tile_byte  = 1'b0;
        if (in_bg_fetch) begin
            if (!attr_en) begin
                bg_need_fetch = (bg_sub <= 3'd4);
                bg_tile_byte  = (bg_sub >= 3'd1) && (bg_sub <= 3'd4);
                bg_byte_off   = bg_tile_byte ? 2'(bg_sub - 3'd1) : 2'd0;
            end else begin
                bg_need_fetch = (bg_sub <= 3'd5);
                bg_tile_byte  = (bg_sub >= 3'd2) && (bg_sub <= 3'd5);
                bg_byte_off   = bg_tile_byte ? 2'(bg_sub - 3'd2) : 2'd0;
            end
        end
    end

    wire [15:0] map_base  = {map_base_hi,  8'h00};
    wire [15:0] tile_base = {tile_base_hi, 8'h00};
    wire [15:0] oam_base  = {oam_base_hi,  8'h00};

    wire [15:0] attr_base = {attr_base_hi, 8'h00};

    wire [15:0] bg_map_addr  = map_base + {5'd0, bg_tile_row_idx, bg_fetch_col};
    wire [15:0] bg_attr_addr = attr_base + {5'd0, bg_tile_row_idx, bg_fetch_col};

    wire [15:0] bg_tile_addr = tile_base + {2'd0, bg_attr_eff[3], bg_tile_id, bg_fine_y, bg_byte_off};

    // ------------------------------------------------------------------------
    // OAM Evaluation & 8-Sprite Line Buffer (Runs in HBlank before BG Prefetch)
    // ------------------------------------------------------------------------
    typedef enum logic [2:0] {
        OAM_IDLE,
        OAM_SCAN_Y,
        OAM_RD_X,
        OAM_RD_TILE,
        OAM_RD_ATTR,
        OAM_RD_PIX
    } oam_state_t;

    oam_state_t oam_state;
    logic [4:0] oam_idx;
    logic [3:0] spr_count;
    logic [3:0] cur_spr_y_off;
    logic [7:0] cur_spr_tile;
    logic       cur_spr_t8;      // OAM attribute bit 2: tile ID bit 8 (R3-5)
    logic       cur_spr_yflip;
    logic       cur_spr_xflip;
    logic [1:0] oam_byte_idx;

    logic [7:0] spr_valid;
    logic [8:0] spr_x    [0:7];
    logic [7:0] spr_prio;
    logic [1:0] spr_bank [0:7];  // OAM attribute bits 1:0: palette bank (R3-5)
    logic [3:0] spr_pix  [0:7][0:7];

    wire [2:0] spr_slot = spr_count[2:0];
    wire [7:0] spr_h    = spr_8x16 ? 8'd16 : 8'd8;

    wire [3:0] spr_eff_row = spr_8x16
        ? (cur_spr_yflip ? (4'd15 - cur_spr_y_off) : cur_spr_y_off)
        : {1'b0, (cur_spr_yflip ? (3'd7 - cur_spr_y_off[2:0]) : cur_spr_y_off[2:0])};

    wire [7:0] spr_eff_tile = spr_8x16 ? {cur_spr_tile[7:1], spr_eff_row[3]} : cur_spr_tile;

    wire [15:0] spr_tile_addr = tile_base + {2'd0, cur_spr_t8, spr_eff_tile, spr_eff_row[2:0], oam_byte_idx};

    // ------------------------------------------------------------------------
    // VRAM Fetch Address Arbiter (BG Active / Prefetch vs HBlank OAM/Sprite)
    // ------------------------------------------------------------------------
    always_comb begin
        vram_req  = 1'b0;
        vram_addr = 16'h0000;
        if (bg_need_fetch) begin
            vram_req  = 1'b1;
            vram_addr = (bg_sub == 3'd0) ? bg_map_addr : (bg_tile_byte ? bg_tile_addr : bg_attr_addr);
        end else if ((h_cnt >= active_w) && (h_cnt < prefetch_start)) begin
            case (oam_state)
                OAM_SCAN_Y:  begin vram_req = 1'b1; vram_addr = oam_base + {9'd0, oam_idx, 2'd0}; end
                OAM_RD_X:    begin vram_req = 1'b1; vram_addr = oam_base + {9'd0, oam_idx, 2'd1}; end
                OAM_RD_TILE: begin vram_req = 1'b1; vram_addr = oam_base + {9'd0, oam_idx, 2'd2}; end
                OAM_RD_ATTR: begin vram_req = 1'b1; vram_addr = oam_base + {9'd0, oam_idx, 2'd3}; end
                OAM_RD_PIX:  begin vram_req = 1'b1; vram_addr = spr_tile_addr; end
                default:     begin vram_req = 1'b0; vram_addr = 16'h0000; end
            endcase
        end
    end

    // ------------------------------------------------------------------------
    // Combinational Pixel Compositor + Palette Lookup
    // ------------------------------------------------------------------------
    wire [3:0] bg_pix_pos = {1'b0, h_cnt[2:0]} + {1'b0, scx_full[2:0]};
    wire [3:0] bg_px      = bg_en
        ? (bg_pix_pos[3] ? nxt_tile_row[bg_pix_pos[2:0]] : cur_tile_row[bg_pix_pos[2:0]])
        : 4'd0;
    wire [1:0] bg_bank    = bg_en ? (bg_pix_pos[3] ? nxt_bank  : cur_bank)  : 2'd0;
    wire       bg_pri     = bg_en & (bg_pix_pos[3] ? nxt_bgpri : cur_bgpri);

    logic       sp_hit;
    logic [3:0] sp_px;
    logic       sp_prio;
    logic [1:0] sp_bank;
    logic [3:0] final_idx;
    logic [1:0] final_bank;
    logic       hsync_c, vsync_c, blank_n_c;   // video outputs before the pin flops
    logic [5:0] pix_c;
    logic [8:0] spr_dx;
    logic [3:0] spr_cand;

    always_comb begin
        sp_hit   = 1'b0;
        sp_px    = 4'd0;
        sp_prio  = 1'b0;
        sp_bank  = 2'd0;
        spr_dx   = 9'd0;
        spr_cand = 4'd0;
        if (spr_en) begin
            // Reverse loop so lower OAM slot (0) wins highest priority.
            // R3-8: X compares modulo 512, so X 504-511 is 1-8 pixels off the left edge (decision 33)
            for (int k = 7; k >= 0; k--) begin
                if (spr_valid[k]) begin
                    spr_dx = h_cnt[8:0] - spr_x[k];
                    if (spr_dx < 9'd8) begin
                        spr_cand = spr_pix[k][spr_dx[2:0]];
                        if (spr_cand != 4'd0) begin
                            sp_hit  = 1'b1;
                            sp_px   = spr_cand;
                            sp_prio = spr_prio[k];
                            sp_bank = spr_bank[k];
                        end
                    end
                end
            end
        end

        // a sprite pixel shows over BG colour 0, or over any BG pixel when neither the sprite's priority bit nor
        // the tile's BG-priority attribute is set
        if (sp_hit && ((bg_px == 4'd0) || (!sp_prio && !bg_pri))) begin
            final_idx  = sp_px;
            final_bank = sp_bank;
        end else begin
            final_idx  = bg_px;
            final_bank = bg_bank;     // index 0 shows colour 0 of the tile's own bank (no global backdrop)
        end

        hsync_c   = (h_cnt >= (active_w + 10'd16)) && (h_cnt < (active_w + 10'd48));
        vsync_c   = (ly    >= (active_h + 8'd8))   && (ly    < (active_h + 8'd12));
        blank_n_c = visible;
        pix_c     = visible ? pal[final_bank][final_idx] : 6'd0;
    end

    // Video pins are registered (Phase 5, synthesis finding): the colour comes out of 8 sprite comparators and the
    // palette mux, so driven straight to the pins it glitched between pixels. One flop per pin, clocked every
    // sub-tick: the pins change one sub-tick (31.25 ns) after the dot, all together, and hold the dot's value
    // through sub-tick 3 where a sampler (and every testbench) reads it.
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            hsync   <= 1'b0;
            vsync   <= 1'b0;
            blank_n <= 1'b0;
            pix_out <= 6'd0;
        end else begin
            hsync   <= hsync_c;
            vsync   <= vsync_c;
            blank_n <= blank_n_c;
            pix_out <= pix_c;
        end
    end

    // ------------------------------------------------------------------------
    // MMIO Readback Mux ($8000-$801F)
    // ------------------------------------------------------------------------
    always_comb begin
        mmio_rdata = 8'h00;
        if (mmio_sel) begin
            if (mmio_addr[4]) begin
                mmio_rdata = {2'b00, pal[pal_bank_sel][mmio_addr[3:0]]};
            end else begin
                case (mmio_addr[3:0])
                    4'h0: mmio_rdata = ppu_ctrl;
                    4'h1: mmio_rdata = {in_vblank, in_hblank, 3'b000, lyc_flag, vblank_flag, spr_overflow};
                    4'h2: mmio_rdata = scx;
                    4'h3: mmio_rdata = scy;
                    4'h4: mmio_rdata = ly;
                    4'h5: mmio_rdata = lyc;
                    4'h6: mmio_rdata = tile_base_hi;
                    4'h7: mmio_rdata = map_base_hi;
                    4'h8: mmio_rdata = oam_base_hi;
                    4'h9: mmio_rdata = {7'd0, scx_hi};
                    4'hA: mmio_rdata = {6'd0, pal_bank_sel};
                    4'hB: mmio_rdata = attr_base_hi;
                    4'hC: mmio_rdata = {6'd0, lyc_hb, attr_en};
                    4'hD: mmio_rdata = ovf_ly;
                    default: mmio_rdata = 8'h00;
                endcase
            end
        end
    end

    // ------------------------------------------------------------------------
    // Sequential Logic: MMIO Writes + Dot / Fetch / OAM Sequencers
    // ------------------------------------------------------------------------
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            ppu_ctrl      <= 8'h00;
            lyc_flag      <= 1'b0;
            vblank_flag   <= 1'b0;
            spr_overflow  <= 1'b0;
            scx           <= 8'h00;
            scx_hi        <= 1'b0;
            scy           <= 8'h00;
            ly            <= 8'd0;
            lyc           <= 8'h00;
            tile_base_hi  <= 8'h60;
            map_base_hi   <= 8'h70;
            oam_base_hi   <= 8'h78;
            pal_bank_sel  <= 2'd0;
            attr_base_hi  <= 8'h00;
            attr_en       <= 1'b0;
            lyc_hb        <= 1'b0;
            ovf_ly        <= 8'hFF;
            bg_attr       <= 8'h00;
            cur_bank      <= 2'd0;
            nxt_bank      <= 2'd0;
            cur_bgpri     <= 1'b0;
            nxt_bgpri     <= 1'b0;
            cur_spr_t8    <= 1'b0;
            h_cnt         <= 10'd0;
            bg_tile_id    <= 8'h00;
            oam_state     <= OAM_IDLE;
            oam_idx       <= 5'd0;
            spr_count     <= 4'd0;
            cur_spr_y_off <= 4'd0;
            cur_spr_tile  <= 8'h00;
            cur_spr_yflip <= 1'b0;
            cur_spr_xflip <= 1'b0;
            oam_byte_idx  <= 2'd0;
            spr_valid     <= 8'h00;
            spr_prio      <= 8'h00;
            irq_vblank    <= 1'b0;
            irq_lyc       <= 1'b0;

            for (int i = 0; i < 8; i++) begin
                cur_tile_row[i]   <= 4'd0;
                nxt_tile_row[i]   <= 4'd0;
                fetch_tile_row[i] <= 4'd0;
                spr_x[i]          <= 9'd0;
                spr_bank[i]       <= 2'd0;
                for (int j = 0; j < 8; j++)
                    spr_pix[i][j] <= 4'd0;
            end

            // Default RGB222 palette in every bank: 0..3 = 4-shade green ramp; 4..15 = colors
            for (int b = 0; b < 4; b++) begin
                pal[b][0]  <= 6'b11_11_10; // Lightest sage-white
                pal[b][1]  <= 6'b10_11_01; // Light olive
                pal[b][2]  <= 6'b01_10_01; // Mid dark green
                pal[b][3]  <= 6'b00_01_00; // Darkest ink
                pal[b][4]  <= 6'b11_00_00; // Red
                pal[b][5]  <= 6'b00_11_00; // Green
                pal[b][6]  <= 6'b00_00_11; // Blue
                pal[b][7]  <= 6'b11_11_00; // Yellow
                pal[b][8]  <= 6'b00_11_11; // Cyan
                pal[b][9]  <= 6'b11_00_11; // Magenta
                pal[b][10] <= 6'b11_10_00; // Orange
                pal[b][11] <= 6'b10_00_11; // Violet
                pal[b][12] <= 6'b01_01_01; // Dark gray
                pal[b][13] <= 6'b10_10_10; // Light gray
                pal[b][14] <= 6'b11_11_11; // Pure white
                pal[b][15] <= 6'b00_00_00; // Pure black
            end
        end else begin
            irq_vblank <= 1'b0;
            irq_lyc    <= 1'b0;

            // MMIO Writes (independent of dot ce)
            if (mmio_sel && mmio_we) begin
                if (mmio_addr[4]) begin
                    pal[pal_bank_sel][mmio_addr[3:0]] <= mmio_wdata[5:0];
                end else begin
                    case (mmio_addr[3:0])
                        4'h0: ppu_ctrl     <= {mmio_wdata[7:2], 2'b00};
                        4'h1: begin
                            if (mmio_wdata[2]) lyc_flag    <= 1'b0;
                            if (mmio_wdata[1]) vblank_flag <= 1'b0;
                        end
                        4'h2: scx          <= mmio_wdata;
                        4'h3: scy          <= mmio_wdata;
                        4'h5: lyc          <= mmio_wdata;
                        4'h6: tile_base_hi <= mmio_wdata;
                        4'h7: map_base_hi  <= mmio_wdata;
                        4'h8: oam_base_hi  <= mmio_wdata;
                        4'h9: scx_hi       <= mmio_wdata[0];
                        4'hA: pal_bank_sel <= mmio_wdata[1:0];
                        4'hB: attr_base_hi <= mmio_wdata;
                        4'hC: begin
                            attr_en <= mmio_wdata[0];
                            lyc_hb  <= mmio_wdata[1];
                        end
                        default: ;
                    endcase
                end
            end

            // Dot / Scanline Engine
            if (ce) begin
                // 1. Capture BG Map & Tile Row Bytes
                if (in_bg_fetch) begin
                    if (bg_sub == 3'd0) bg_tile_id <= vram_rdata;
                    if (bg_sub == 3'd1 && attr_en) bg_attr <= vram_rdata;
                    if (bg_tile_byte) begin
                        // byte k holds pixels 2k (high nibble) and 2k+1; X flip mirrors them (R3-6)
                        if (!bg_attr_eff[5]) begin
                            fetch_tile_row[{bg_byte_off, 1'b0}] <= vram_rdata[7:4];
                            fetch_tile_row[{bg_byte_off, 1'b1}] <= vram_rdata[3:0];
                        end else begin
                            fetch_tile_row[3'd7 - {bg_byte_off, 1'b0}] <= vram_rdata[7:4];
                            fetch_tile_row[3'd7 - {bg_byte_off, 1'b1}] <= vram_rdata[3:0];
                        end
                    end
                    if (bg_sub == 3'd7) begin
                        for (int i = 0; i < 8; i++) begin
                            cur_tile_row[i] <= nxt_tile_row[i];
                            nxt_tile_row[i] <= fetch_tile_row[i];
                        end
                        cur_bank  <= nxt_bank;
                        nxt_bank  <= bg_attr_eff[1:0];
                        cur_bgpri <= nxt_bgpri;
                        nxt_bgpri <= bg_attr_eff[7];
                    end
                end

                // 2. HBlank OAM Evaluation & Sprite Row Fetch for next_ly
                if (h_cnt == (active_w - 10'd1)) begin
                    spr_valid <= 8'h00;
                    spr_count <= 4'd0;
                    oam_idx   <= 5'd0;
                    // a new frame's overflow starts with line 0's evaluation, in the blank of line 224 (decision 38)
                    if (ly == (VID_V_TOTAL - 8'd1)) begin
                        spr_overflow <= 1'b0;
                        ovf_ly       <= 8'hFF;
                    end
                    if (disp_en && spr_en && (next_ly < active_h))
                        oam_state <= OAM_SCAN_Y;
                    else
                        oam_state <= OAM_IDLE;
                end else if ((h_cnt >= active_w) && (h_cnt < prefetch_start)) begin
                    case (oam_state)
                        OAM_SCAN_Y: begin
                            // R3-8: Y compares modulo 256, so Y 248-255 is 1-8 lines off the top (decision 33)
                            logic [7:0] y_diff;
                            y_diff = next_ly - vram_rdata;
                            if (y_diff < spr_h) begin
                                if (spr_count < 4'd8) begin
                                    cur_spr_y_off <= y_diff[3:0];
                                    oam_state     <= OAM_RD_X;
                                end else begin
                                    spr_overflow <= 1'b1;
                                    if (!spr_overflow) ovf_ly <= next_ly;
                                    oam_state    <= OAM_IDLE;
                                end
                            end else if (oam_idx == 5'd31) begin
                                oam_state <= OAM_IDLE;
                            end else begin
                                oam_idx <= oam_idx + 5'd1;
                            end
                        end

                        OAM_RD_X: begin
                            spr_x[spr_slot][7:0] <= vram_rdata;
                            oam_state            <= OAM_RD_TILE;
                        end

                        OAM_RD_TILE: begin
                            cur_spr_tile <= vram_rdata;
                            oam_state    <= OAM_RD_ATTR;
                        end

                        OAM_RD_ATTR: begin
                            spr_prio[spr_slot] <= vram_rdata[7];
                            spr_bank[spr_slot] <= vram_rdata[1:0];
                            cur_spr_t8         <= vram_rdata[2];
                            cur_spr_yflip      <= vram_rdata[6];
                            cur_spr_xflip      <= vram_rdata[5];
                            spr_x[spr_slot][8] <= vram_rdata[4];
                            oam_byte_idx       <= 2'd0;
                            oam_state          <= OAM_RD_PIX;
                        end

                        OAM_RD_PIX: begin
                            logic [2:0] p_l, p_r;
                            p_l = {oam_byte_idx, 1'b0};
                            p_r = {oam_byte_idx, 1'b1};
                            if (!cur_spr_xflip) begin
                                spr_pix[spr_slot][p_l] <= vram_rdata[7:4];
                                spr_pix[spr_slot][p_r] <= vram_rdata[3:0];
                            end else begin
                                spr_pix[spr_slot][3'd7 - p_l] <= vram_rdata[7:4];
                                spr_pix[spr_slot][3'd7 - p_r] <= vram_rdata[3:0];
                            end
                            if (oam_byte_idx == 2'd3) begin
                                spr_valid[spr_slot] <= 1'b1;
                                spr_count           <= spr_count + 4'd1;
                                if (oam_idx == 5'd31) oam_state <= OAM_IDLE;
                                else begin oam_idx <= oam_idx + 5'd1; oam_state <= OAM_SCAN_Y; end
                            end else begin
                                oam_byte_idx <= oam_byte_idx + 2'd1;
                            end
                        end

                        default: oam_state <= OAM_IDLE;
                    endcase
                end else begin
                    oam_state <= OAM_IDLE;
                end

                // 3. Horizontal & Scanline Progression + Interrupts
                // LYC at the start of the blank (PPU_CTRL2 bit 1): the flag is set when h 400 of line LYC begins
                if (lyc_hb && (h_cnt == (active_w - 10'd1)) && (ly == lyc)) begin
                    lyc_flag <= 1'b1;
                    if (lyc_irq_e) irq_lyc <= 1'b1;
                end
                if (h_cnt == (h_total - 10'd1)) begin
                    h_cnt <= 10'd0;
                    if (ly == (VID_V_TOTAL - 8'd1)) begin
                        ly           <= 8'd0;
                        if (!lyc_hb && lyc == 8'd0) begin
                            lyc_flag <= 1'b1;
                            if (lyc_irq_e) irq_lyc <= 1'b1;
                        end
                    end else begin
                        ly <= ly + 8'd1;
                        if ((ly + 8'd1) == active_h) begin
                            vblank_flag <= 1'b1;
                            if (vblk_irq_e) irq_vblank <= 1'b1;
                        end
                        if (!lyc_hb && (ly + 8'd1) == lyc) begin
                            lyc_flag <= 1'b1;
                            if (lyc_irq_e) irq_lyc <= 1'b1;
                        end
                    end
                end else begin
                    h_cnt <= h_cnt + 10'd1;
                end
            end
        end
    end

    wire unused_ok = &{1'b0, bg_attr_eff[4], bg_attr_eff[2], 1'b0};   // attribute bits 4 and 2 are reserved

endmodule
`default_nettype wire
