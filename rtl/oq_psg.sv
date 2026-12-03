// ============================================================================
// OQ-PSG: 4-Channel Hybrid Audio Engine (2 Pulse, 1 Wavetable, 1 Noise)
// ============================================================================
`default_nettype none

module oq_psg (
    input  logic        clk,
    input  logic        reset_n,
    input  logic        mmio_sel,
    input  logic [4:0]  mmio_addr,
    input  logic [7:0]  mmio_wdata,
    input  logic        mmio_we,
    output logic [15:0] pcm_addr,
    input  logic [7:0]  pcm_rdata,
    output logic        pcm_req,
    output logic        pwm_out
);

    logic [7:0]  psg_reg [0:31];   // $8020-$803F local register shadow
    logic [10:0] p1_cnt, p2_cnt;
    logic [2:0]  p1_step, p2_step;
    logic [10:0] wav_cnt;
    logic [4:0]  wav_idx;          // 32-sample wavetable index (0..31)
    logic [14:0] lfsr;             // 15-bit pseudo-random noise shift register
    logic [9:0]  noise_div;
    logic [7:0]  pwm_acc;

    wire master_en  = psg_reg[16][7]; // $8030 bit 7
    wire [2:0]   m_vol      = psg_reg[16][6:4];
    wire [3:0]   ch_mask    = psg_reg[16][3:0];

    wire [10:0]  p1_period  = {psg_reg[1][2:0], psg_reg[0]};
    wire [1:0]   p1_duty    = psg_reg[1][6:5];
    wire [10:0]  p2_period  = {psg_reg[5][2:0], psg_reg[4]};
    wire [1:0]   p2_duty    = psg_reg[5][6:5];
    wire [10:0]  wav_period = {psg_reg[9][2:0], psg_reg[8]};
    wire [7:0]   wav_base_h = psg_reg[11]; // $802B wavetable page

    // Wavetable fetch address during even clock phase when channel 2 enabled
    assign pcm_req  = master_en && ch_mask[2] && !clk;
    assign pcm_addr = {wav_base_h, 3'b000, wav_idx};

    function automatic logic duty_bit(input logic [1:0] d, input logic [2:0] s);
        case (d)
            2'd0:    duty_bit = (s == 3'd0);          // 12.5%
            2'd1:    duty_bit = (s <= 3'd1);          // 25%
            2'd2:    duty_bit = (s <= 3'd3);          // 50%
            default: duty_bit = (s <= 3'd5);          // 75%
        endcase
    endfunction

    logic [3:0] c0_amp, c1_amp, c2_amp, c3_amp;
    logic [5:0] mix_sum;
    logic [7:0] mix_scaled;

    always_comb begin
        c0_amp     = (master_en && ch_mask[0] && duty_bit(p1_duty, p1_step)) ? 4'd8 : 4'd0;
        c1_amp     = (master_en && ch_mask[1] && duty_bit(p2_duty, p2_step)) ? 4'd8 : 4'd0;
        c2_amp     = (master_en && ch_mask[2]) ? pcm_rdata[3:0] : 4'd0;
        c3_amp     = (master_en && ch_mask[3] && lfsr[0]) ? 4'd8 : 4'd0;
        mix_sum    = {2'b00, c0_amp} + {2'b00, c1_amp} + {2'b00, c2_amp} + {2'b00, c3_amp}; // 0..39
        mix_scaled = ({2'b00, mix_sum} * {5'd0, m_vol}) >> 2;
    end

    assign pwm_out = (pwm_acc < mix_scaled);

    always_ff @(posedge clk or negedge reset_n) begin
        if (!reset_n) begin
            p1_cnt    <= 11'd0;
            p2_cnt    <= 11'd0;
            p1_step   <= 3'd0;
            p2_step   <= 3'd0;
            wav_cnt   <= 11'd0;
            wav_idx   <= 5'd0;
            lfsr      <= 15'h7FFF;
            noise_div <= 10'd0;
            pwm_acc   <= 8'd0;
            for (int i = 0; i < 32; i++) psg_reg[i] <= 8'h00;
        end else begin
            pwm_acc <= pwm_acc + 8'd1;

            if (mmio_sel && mmio_we) begin
                psg_reg[mmio_addr] <= mmio_wdata;
                if (mmio_addr == 5'h01 && mmio_wdata[7]) p1_step <= 3'd0;
                if (mmio_addr == 5'h05 && mmio_wdata[7]) p2_step <= 3'd0;
                if (mmio_addr == 5'h09 && mmio_wdata[7]) wav_idx <= 5'd0;
            end

            // Pulse 1 divider
            if (p1_cnt == 11'd0) begin
                p1_cnt  <= (p1_period == 11'd0) ? 11'd1 : p1_period;
                p1_step <= p1_step + 3'd1;
            end else begin
                p1_cnt <= p1_cnt - 11'd1;
            end

            // Pulse 2 divider
            if (p2_cnt == 11'd0) begin
                p2_cnt  <= (p2_period == 11'd0) ? 11'd1 : p2_period;
                p2_step <= p2_step + 3'd1;
            end else begin
                p2_cnt <= p2_cnt - 11'd1;
            end

            // Wavetable 32-step divider
            if (wav_cnt == 11'd0) begin
                wav_cnt <= (wav_period == 11'd0) ? 11'd1 : wav_period;
                wav_idx <= wav_idx + 5'd1;
            end else begin
                wav_cnt <= wav_cnt - 11'd1;
            end

            // LFSR Noise divider
            if (noise_div == 10'd0) begin
                noise_div <= {2'b00, psg_reg[12]} + 10'd4;
                lfsr      <= {lfsr[1] ^ lfsr[0], lfsr[14:1]};
            end else begin
                noise_div <= noise_div - 10'd1;
            end
        end
    end

endmodule