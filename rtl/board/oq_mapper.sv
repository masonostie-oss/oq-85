// ============================================================================
// OQ-MAP: the board mapper of the Platform Contract v0 (W6, decision D1: two 8 KB slots)
//
//   A board chip, not part of the SoC: it watches the external memory bus of oq_top and answers $FFE0-$FFEF in place
//   of the system ROM.  emu/oq85_board.py is the matching model; the rules are written out there.
//
//   $FFE0 SRC_A  $FFE1 BASE_A  $FFE2 PAGE_A  $FFE3 SRC_B  $FFE4 BASE_B  $FFE5 PAGE_B
//   $FFE6 CTRL [0] WE slot A [1] WE slot B [2] SHADOW      $FFE7 UNLOCK ($5A arms; reads $5A while armed)
//   $FFE8 STATUS (RO, bits 4/5 W1C)   $FFE9 MAP_ID $01   $FFEC RTC_ADDR   $FFED RTC_DATA   others read $00
//
//   Slot A $8100-$9FFF shows page bytes $0100-$1FFF (SHADOW: $8100-$81FF shows bytes $0000-$00FF).
//   Slot B $A000-$BFFF shows page bytes $0000-$1FFF.
//   win_addr = (BASE x 16 KB + PAGE x 8 KB + offset) mod 4 MB.
//
//   Timing: registers load at the clk edge where mem_we is high (the end of sub 1 of a CPU or DMA write), so the
//   PPU's fetch in sub 2-3 of the same cycle and every later access see the new mapping, while the CPU's read of
//   that cycle (latched at the same edge) sees the old one.  The translation is combinational: on a real board it
//   must fit in the 62.5 ns memory budget with the memory chip's own access time (ROADMAP open item 4).
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_mapper (
    input  logic        clk,
    input  logic        reset_n,
    input  logic        has_top,           // board strap: 1 Station (top slot), 0 Pocket (STATUS 2/3/5 read 0)

    // the SoC's external memory port
    input  logic [15:0] mem_addr,
    input  logic [7:0]  mem_wdata,
    input  logic        mem_we,
    input  logic        mem_en,

    // card detect and write-protect lines
    input  logic        side_present,
    input  logic        side_wp,
    input  logic        top_present,
    input  logic        top_wp,
    input  logic        batt_low,

    // register block: when reg_hit, the board puts reg_rdata on the bus instead of the system ROM
    output logic        reg_hit,
    output logic [7:0]  reg_rdata,

    // cart window: when win_hit, the board reads source win_src at win_addr (a missing source reads $FF);
    // win_we is the write strobe for that byte (already gated by WE, write-protect, presence and board ROM)
    output logic        win_hit,
    output logic [1:0]  win_src,
    output logic [21:0] win_addr,
    output logic        win_we,

    // clock chip
    output logic [5:0]  rtc_addr,
    output logic        rtc_we,
    input  logic [7:0]  rtc_rdata
);

    logic [1:0] src_a, src_b;
    logic [7:0] base_a, base_b, page_a, page_b;
    logic       we_a, we_b, shadow, armed;
    logic       chg_side, chg_top, side_q, top_q, started;

    // ---------------- decode ----------------
    assign reg_hit = mem_en & (mem_addr[15:4] == 12'hFFE);
    assign win_hit = mem_en & (mem_addr >= 16'h8100) & (mem_addr < 16'hC000);
    wire   slot_b  = mem_addr[13];                          // $A000-$BFFF
    wire   tag_view = ~slot_b & shadow & (mem_addr[15:8] == 8'h81);
    wire [12:0] off = tag_view ? {5'd0, mem_addr[7:0]} : mem_addr[12:0];

    wire [7:0] base = slot_b ? base_b : base_a;
    wire [7:0] page = slot_b ? page_b : page_a;
    assign win_src  = slot_b ? src_b : src_a;
    assign win_addr = {base, 14'd0} + {1'b0, page, 13'd0} + {9'd0, off};

    wire top_ok  = has_top & top_present & ~top_wp;
    wire src_wok = (win_src == 2'd3) | ((win_src == 2'd1) & side_present & ~side_wp) | ((win_src == 2'd2) & top_ok);
    assign win_we = mem_we & win_hit & (slot_b ? we_b : we_a) & src_wok;

    // ---------------- register reads ----------------
    wire [7:0] status = {1'b0, batt_low, has_top & chg_top, chg_side, has_top & top_wp, has_top & top_present,
                         side_wp, side_present};
    always_comb begin
        case (mem_addr[3:0])
            4'h0:    reg_rdata = {6'd0, src_a};
            4'h1:    reg_rdata = base_a;
            4'h2:    reg_rdata = page_a;
            4'h3:    reg_rdata = {6'd0, src_b};
            4'h4:    reg_rdata = base_b;
            4'h5:    reg_rdata = page_b;
            4'h6:    reg_rdata = {5'd0, shadow, we_b, we_a};
            4'h7:    reg_rdata = armed ? 8'h5A : 8'h00;
            4'h8:    reg_rdata = status;
            4'h9:    reg_rdata = 8'h01;                     // MAP_ID: mapper revision for contract v0
            4'hC:    reg_rdata = {2'd0, rtc_addr};
            4'hD:    reg_rdata = rtc_rdata;
            default: reg_rdata = 8'h00;
        endcase
    end

    wire reg_wr = mem_we & reg_hit;
    assign rtc_we = reg_wr & (mem_addr[3:0] == 4'hD);

    // ---------------- register writes ----------------
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            src_a <= 2'd0; src_b <= 2'd0;
            base_a <= 8'd0; base_b <= 8'd0;
            page_a <= 8'd0; page_b <= 8'd1;
            we_a <= 1'b0; we_b <= 1'b0; shadow <= 1'b0; armed <= 1'b0;
            chg_side <= 1'b0; chg_top <= 1'b0; side_q <= 1'b0; top_q <= 1'b0; started <= 1'b0;
            rtc_addr <= 6'd0;
        end else begin
            // card detect: a change of a present line after reset sets its changed bit (set wins over a clear)
            side_q  <= side_present;
            top_q   <= top_present;
            started <= 1'b1;
            if (reg_wr && mem_addr[3:0] == 4'h8) begin
                if (mem_wdata[4]) chg_side <= 1'b0;
                if (mem_wdata[5]) chg_top  <= 1'b0;
            end
            if (started && side_present != side_q) chg_side <= 1'b1;
            if (started && top_present  != top_q)  chg_top  <= 1'b1;

            if (reg_wr) begin
                armed <= 1'b0;                              // any mapper write disarms ...
                case (mem_addr[3:0])
                    4'h0: src_a  <= mem_wdata[1:0];
                    4'h1: base_a <= mem_wdata;
                    4'h2: page_a <= mem_wdata;
                    4'h3: src_b  <= mem_wdata[1:0];
                    4'h4: base_b <= mem_wdata;
                    4'h5: page_b <= mem_wdata;
                    4'h6: begin                             // write-enable bits set only right after the unlock
                        we_a   <= mem_wdata[0] & (armed | we_a);
                        we_b   <= mem_wdata[1] & (armed | we_b);
                        shadow <= mem_wdata[2];
                    end
                    4'h7: armed <= (mem_wdata == 8'h5A);    // ... except the unlock key itself
                    4'hC: rtc_addr <= mem_wdata[5:0];
                    default: ;
                endcase
            end
        end
    end

    wire unused_ok = &{1'b0, mem_wdata[7:6] & 2'b00, 1'b0};
endmodule
`default_nettype wire
