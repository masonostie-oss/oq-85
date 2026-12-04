// ============================================================================
// OQ-PSG: 4-Channel Hybrid Audio Synthesizer ($8020-$803F)
// Spec: OQ85-REV2 | 2x Pulse (Env+Sweep), 1x Internal 16B Wave RAM, 1x Noise
// ============================================================================
`timescale 1ns/1ps
`default_nettype none

module oq_psg (
    input  logic        clk,
    input  logic        ce,            // 1 system-cycle advance pulse (4/8 MHz)
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [4:0]  mmio_addr,     // Offset from $8020 ($00-$1F)
    input  logic [7:0]  mmio_wdata,
    output logic [7:0]  mmio_rdata,
    input  logic        mmio_we,
    output logic        pwm_out        // 1-bit delta-sigma PDM audio output
);

    // ------------------------------------------------------------------------
    // MMIO Registers ($8020-$802F) & Internal 16-Byte Wave RAM ($8030-$803F)
    // ------------------------------------------------------------------------
    logic [7:0] ctrl_reg [0:15];
    logic [7:0] wave_ram [0:15];

    wire        master_en  = ctrl_reg[15][7];      // $802F PSG_MASTER[7]
    wire [2:0]  m_vol      = ctrl_reg[15][6:4];    // $802F PSG_MASTER[6:4]
    wire [3:0]  ch_mask    = ctrl_reg[15][3:0];    // $802F PSG_MASTER[3:0]

    wire [1:0]  p1_duty    = ctrl_reg[1][6:5];
    wire        p1_env_dir = ctrl_reg[2][3];
    wire [2:0]  p1_env_pc  = ctrl_reg[2][2:0];
    wire [2:0]  p1_swp_pc  = ctrl_reg[3][6:4];
    wire        p1_swp_dir = ctrl_reg[3][3];
    wire [2:0]  p1_swp_sh  = ctrl_reg[3][2:0];

    wire [10:0] p2_period  = {ctrl_reg[5][2:0], ctrl_reg[4]};
    wire [1:0]  p2_duty    = ctrl_reg[5][6:5];
    wire        p2_env_dir = ctrl_reg[6][3];
    wire [2:0]  p2_env_pc  = ctrl_reg[6][2:0];

    wire [10:0] wav_period = {ctrl_reg[9][2:0], ctrl_reg[8]};
    wire [1:0]  wav_vol    = ctrl_reg[10][1:0];    // 0=mute, 1=100%, 2=50%, 3=25%

    wire        noi_short  = ctrl_reg[11][7];      // 1 = 7-bit metallic LFSR
    wire [6:0]  noi_rate   = ctrl_reg[11][6:0];
    wire        noi_env_dr = ctrl_reg[12][3];
    wire [2:0]  noi_env_pc = ctrl_reg[12][2:0];

    // ------------------------------------------------------------------------
    // Channel State, Envelopes, Sweep & Frame Sequencer
    // ------------------------------------------------------------------------
    logic [10:0] p1_period_cur;
    logic [10:0] p1_cnt, p2_cnt, wav_cnt;
    logic [2:0]  p1_step, p2_step;
    logic [4:0]  wav_idx;
    logic [14:0] lfsr;
    logic [9:0]  noise_div;

    logic [3:0]  p1_vol, p2_vol, noi_vol;
    logic [2:0]  p1_env_cnt, p2_env_cnt, noi_env_cnt;
    logic [2:0]  p1_swp_cnt;

    // 128 Hz sweep tick & 64 Hz envelope tick (at 4 MHz: 31,250 cycles/tick)
    logic [14:0] frame_div;
    logic        frame_half;

    // 1st-order delta-sigma PDM accumulator
    logic [9:0]  dsm_acc;

    // Sweep target preview for Pulse 1
    wire [10:0] p1_swp_delta = p1_period_cur >> p1_swp_sh;
    wire [11:0] p1_swp_next  = p1_swp_dir
        ? ({1'b0, p1_period_cur} - {1'b0, p1_swp_delta})
        : ({1'b0, p1_period_cur} + {1'b0, p1_swp_delta});

    function automatic logic duty_bit(input logic [1:0] d, input logic [2:0] s);
        case (d)
            2'd0:    duty_bit = (s == 3'd0);       // 12.5%
            2'd1:    duty_bit = (s <= 3'd1);       // 25%
            2'd2:    duty_bit = (s <= 3'd3);       // 50%
            default: duty_bit = (s <= 3'd5);       // 75%
        endcase
    endfunction

    // Wave RAM sample lookup (high nibble for even index, low nibble for odd)
    wire [7:0] wav_byte = wave_ram[wav_idx[4:1]];
    wire [3:0] wav_raw  = wav_idx[0] ? wav_byte[3:0] : wav_byte[7:4];

    logic [3:0] c0_amp, c1_amp, c2_amp, c3_amp;
    logic [5:0] mix_sum;
    logic [8:0] mix_prod;

    always_comb begin
        c0_amp = (master_en && ch_mask[0] && duty_bit(p1_duty, p1_step)) ? p1_vol : 4'd0;
        c1_amp = (master_en && ch_mask[1] && duty_bit(p2_duty, p2_step)) ? p2_vol : 4'd0;

        if (master_en && ch_mask[2]) begin
            case (wav_vol)
                2'd1:    c2_amp = wav_raw;
                2'd2:    c2_amp = {1'b0, wav_raw[3:1]};
                2'd3:    c2_amp = {2'b00, wav_raw[3:2]};
                default: c2_amp = 4'd0;
            endcase
        end else begin
            c2_amp = 4'd0;
        end

        c3_amp   = (master_en && ch_mask[3] && lfsr[0]) ? noi_vol : 4'd0;
        mix_sum  = {2'b00, c0_amp} + {2'b00, c1_amp} + {2'b00, c2_amp} + {2'b00, c3_amp}; // 0..60
        mix_prod = {3'd0, mix_sum} * {6'd0, m_vol}; // 0..420
    end

    assign pwm_out = dsm_acc[9];

    // MMIO Readback ($8020-$803F)
    always_comb begin
        mmio_rdata = 8'h00;
        if (mmio_sel) begin
            if (mmio_addr[4])
                mmio_rdata = wave_ram[mmio_addr[3:0]];
            else
                mmio_rdata = ctrl_reg[mmio_addr[3:0]];
        end
    end

    // ------------------------------------------------------------------------
    // Sequential Logic: MMIO Writes + Oscillators + Envelopes/Sweep + PDM
    // ------------------------------------------------------------------------
    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            p1_period_cur <= 11'd0;
            p1_cnt        <= 11'd0;
            p2_cnt        <= 11'd0;
            wav_cnt       <= 11'd0;
            p1_step       <= 3'd0;
            p2_step       <= 3'd0;
            wav_idx       <= 5'd0;
            lfsr          <= 15'h7FFF;
            noise_div     <= 10'd0;
            p1_vol        <= 4'd0;
            p2_vol        <= 4'd0;
            noi_vol       <= 4'd0;
            p1_env_cnt    <= 3'd0;
            p2_env_cnt    <= 3'd0;
            noi_env_cnt   <= 3'd0;
            p1_swp_cnt    <= 3'd0;
            frame_div     <= 15'd0;
            frame_half    <= 1'b0;
            dsm_acc       <= 10'd0;
            for (int i = 0; i < 16; i++) begin
                ctrl_reg[i] <= 8'h00;
                wave_ram[i] <= 8'h88;
            end
        end else begin
            // MMIO Writes
            if (mmio_sel && mmio_we) begin
                if (mmio_addr[4]) begin
                    wave_ram[mmio_addr[3:0]] <= mmio_wdata;
                end else begin
                    ctrl_reg[mmio_addr[3:0]] <= mmio_wdata;
                    case (mmio_addr[3:0])
                        4'h0: p1_period_cur[7:0] <= mmio_wdata;
                        4'h1: begin
                            p1_period_cur[10:8] <= mmio_wdata[2:0];
                            if (mmio_wdata[7]) begin
                                p1_step    <= 3'd0;
                                p1_vol     <= ctrl_reg[2][7:4];
                                p1_env_cnt <= ctrl_reg[2][2:0];
                                p1_swp_cnt <= ctrl_reg[3][6:4];
                            end
                        end
                        4'h5: begin
                            if (mmio_wdata[7]) begin
                                p2_step    <= 3'd0;
                                p2_vol     <= ctrl_reg[6][7:4];
                                p2_env_cnt <= ctrl_reg[6][2:0];
                            end
                        end
                        4'h9: begin
                            if (mmio_wdata[7])
                                wav_idx <= 5'd0;
                        end
                        4'hD: begin
                            if (mmio_wdata[7]) begin
                                lfsr        <= 15'h7FFF;
                                noi_vol     <= ctrl_reg[12][7:4];
                                noi_env_cnt <= ctrl_reg[12][2:0];
                            end
                        end
                        default: ;
                    endcase
                end
            end

            // Audio Synthesis Engine (gated by ce)
            if (ce) begin
                dsm_acc <= {1'b0, dsm_acc[8:0]} + {1'b0, mix_prod};

                // Pulse 1 oscillator
                if (p1_cnt == 11'd0) begin
                    p1_cnt  <= (p1_period_cur == 11'd0) ? 11'd1 : p1_period_cur;
                    p1_step <= p1_step + 3'd1;
                end else begin
                    p1_cnt <= p1_cnt - 11'd1;
                end

                // Pulse 2 oscillator
                if (p2_cnt == 11'd0) begin
                    p2_cnt  <= (p2_period == 11'd0) ? 11'd1 : p2_period;
                    p2_step <= p2_step + 3'd1;
                end else begin
                    p2_cnt <= p2_cnt - 11'd1;
                end

                // Wavetable oscillator (32 samples from internal Wave RAM)
                if (wav_cnt == 11'd0) begin
                    wav_cnt <= (wav_period == 11'd0) ? 11'd1 : wav_period;
                    wav_idx <= wav_idx + 5'd1;
                end else begin
                    wav_cnt <= wav_cnt - 11'd1;
                end

                // LFSR Noise oscillator (15-bit or 7-bit metallic mode)
                if (noise_div == 10'd0) begin
                    logic fb;
                    noise_div <= {3'b000, noi_rate} + 10'd4;
                    fb = lfsr[1] ^ lfsr[0];
                    if (noi_short)
                        lfsr <= {fb, lfsr[14:8], fb, lfsr[6:1]};
                    else
                        lfsr <= {fb, lfsr[14:1]};
                end else begin
                    noise_div <= noise_div - 10'd1;
                end

                // Frame Sequencer: 128 Hz Sweep + 64 Hz Envelopes
                if (frame_div == 15'd31249) begin
                    frame_div  <= 15'd0;
                    frame_half <= ~frame_half;

                    // Pulse 1 Frequency Sweep (128 Hz)
                    if (p1_swp_pc != 3'd0) begin
                        if (p1_swp_cnt <= 3'd1) begin
                            p1_swp_cnt <= p1_swp_pc;
                            if (!p1_swp_next[11])
                                p1_period_cur <= p1_swp_next[10:0];
                        end else begin
                            p1_swp_cnt <= p1_swp_cnt - 3'd1;
                        end
                    end

                    // Volume Envelopes (64 Hz)
                    if (frame_half) begin
                        if (p1_env_pc != 3'd0) begin
                            if (p1_env_cnt <= 3'd1) begin
                                p1_env_cnt <= p1_env_pc;
                                if (p1_env_dir && (p1_vol < 4'd15))      p1_vol <= p1_vol + 4'd1;
                                else if (!p1_env_dir && (p1_vol > 4'd0)) p1_vol <= p1_vol - 4'd1;
                            end else begin
                                p1_env_cnt <= p1_env_cnt - 3'd1;
                            end
                        end

                        if (p2_env_pc != 3'd0) begin
                            if (p2_env_cnt <= 3'd1) begin
                                p2_env_cnt <= p2_env_pc;
                                if (p2_env_dir && (p2_vol < 4'd15))      p2_vol <= p2_vol + 4'd1;
                                else if (!p2_env_dir && (p2_vol > 4'd0)) p2_vol <= p2_vol - 4'd1;
                            end else begin
                                p2_env_cnt <= p2_env_cnt - 3'd1;
                            end
                        end

                        if (noi_env_pc != 3'd0) begin
                            if (noi_env_cnt <= 3'd1) begin
                                noi_env_cnt <= noi_env_pc;
                                if (noi_env_dr && (noi_vol < 4'd15))      noi_vol <= noi_vol + 4'd1;
                                else if (!noi_env_dr && (noi_vol > 4'd0)) noi_vol <= noi_vol - 4'd1;
                            end else begin
                                noi_env_cnt <= noi_env_cnt - 3'd1;
                            end
                        end
                    end
                end else begin
                    frame_div <= frame_div + 15'd1;
                end
            end
        end
    end

endmodule
`default_nettype wire
