// ============================================================================
// OQ-TIMER: 16-bit down counter with prescaler and interrupt ($8090-$809F), REV3 R3-2
//
//   $8090 TIMER_CNT_L     RO   counter low byte
//   $8091 TIMER_CNT_H     RO   counter high byte (the counter can move between two reads: read H, L, H)
//   $8092 TIMER_RELOAD_L  RW
//   $8093 TIMER_RELOAD_H  RW
//   $8094 TIMER_CTRL      RW   [7] enable  [6] IRQ enable  [5] auto-reload (0 = one-shot)  [4:2] reserved (read 0)
//                              [1:0] prescale: /1, /8, /64, /1024 of the system cycle
//   $8095 TIMER_STAT      RW1C [0] expired
//   $8096-$809F                reserved, read 0, writes ignored
//
// A write that sets enable while the timer is stopped loads the counter from the reload value and clears the
// prescaler.  Every prescaled tick decrements the counter; the tick that brings it to 0 sets the expired flag, pulses
// the IRQ (if enabled) and then reloads (auto-reload) or stops with the counter at 0 and enable cleared (one-shot).
// So the period is RELOAD ticks, and RELOAD = 0 means 65536.  With /1 the first tick is in the cycle of the enabling
// write.  A clear of the flag that lands with a new expiry loses to the expiry.
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_timer (
    input  logic        clk,
    input  logic        ce,            // 1 system-cycle advance pulse
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [3:0]  mmio_addr,     // offset from $8090
    input  logic [7:0]  mmio_wdata,
    output logic [7:0]  mmio_rdata,
    input  logic        mmio_we,
    output logic        irq_timer      // one-clk pulse
);
    logic [15:0] cnt;
    logic [15:0] reload;
    logic        en, irq_en, auto_rl;
    logic [1:0]  psc_sel;
    logic [9:0]  psc;
    logic        expired;

    wire wr = mmio_sel & mmio_we;

    logic [9:0] psc_mask;
    always_comb begin
        case (psc_sel)
            2'd0:    psc_mask = 10'h000;
            2'd1:    psc_mask = 10'h007;
            2'd2:    psc_mask = 10'h03F;
            default: psc_mask = 10'h3FF;
        endcase
    end

    wire        tick    = ce & en & ((psc & psc_mask) == psc_mask);
    wire [15:0] cnt_dec = cnt - 16'd1;
    wire        expire  = tick & (cnt_dec == 16'd0);
    wire        clr_exp = wr & (mmio_addr == 4'h5) & mmio_wdata[0];

    always_comb begin
        mmio_rdata = 8'h00;
        if (mmio_sel) begin
            case (mmio_addr)
                4'h0: mmio_rdata = cnt[7:0];
                4'h1: mmio_rdata = cnt[15:8];
                4'h2: mmio_rdata = reload[7:0];
                4'h3: mmio_rdata = reload[15:8];
                4'h4: mmio_rdata = {en, irq_en, auto_rl, 3'b000, psc_sel};
                4'h5: mmio_rdata = {7'd0, expired};
                default: mmio_rdata = 8'h00;
            endcase
        end
    end

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            cnt       <= 16'h0000;
            reload    <= 16'h0000;
            en        <= 1'b0;
            irq_en    <= 1'b0;
            auto_rl   <= 1'b0;
            psc_sel   <= 2'd0;
            psc       <= 10'd0;
            expired   <= 1'b0;
            irq_timer <= 1'b0;
        end else begin
            irq_timer <= expire & irq_en;
            expired   <= (expired & ~clr_exp) | expire;

            // counting (system-cycle edge)
            if (ce && en) begin
                psc <= psc + 10'd1;
                if (tick) begin
                    if (expire) begin
                        if (auto_rl) cnt <= reload;
                        else begin   cnt <= 16'h0000; en <= 1'b0; end
                    end else begin
                        cnt <= cnt_dec;
                    end
                end
            end

            // register writes (in oq_top a write and a ce never share a clk)
            if (wr) begin
                case (mmio_addr)
                    4'h2: reload[7:0]  <= mmio_wdata;
                    4'h3: reload[15:8] <= mmio_wdata;
                    4'h4: begin
                        en      <= mmio_wdata[7];
                        irq_en  <= mmio_wdata[6];
                        auto_rl <= mmio_wdata[5];
                        psc_sel <= mmio_wdata[1:0];
                        if (mmio_wdata[7] && !en) begin
                            cnt <= reload;
                            psc <= 10'd0;
                        end
                    end
                    default: ;
                endcase
            end
        end
    end


endmodule
`default_nettype wire
