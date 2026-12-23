// Data lines at 20 MS/s: PAL teletext and NTSC closed captions. See vbi20.h.
// Sample 16 of a line is 0H (the line buffer starts 0.8 us before it).
#ifdef ESP_PLATFORM
#include "esp_attr.h"
#define VBI_ATTR DRAM_ATTR
#define VBI_HOT IRAM_ATTR
#else
#define VBI_ATTR
#define VBI_HOT
#endif
#include <string.h>
#include "vbi20.h"
#include "vbi20_tables.h"

#define BLANK 64
#define S0H 16                           // sample of 0H

static VBI_HOT uint8_t odd_parity(uint32_t c)
{
    c &= 0x7F;
    return (uint8_t)(c | (__builtin_parity(c) ? 0 : 0x80));
}

// --- teletext ------------------------------------------------------------------------------------
// One bit = 320/111 samples (6.9375 Mbit/s). The first bit starts 10.3 us after 0H.
#define TTX_S0 (S0H + 206)
#define TTX_I0 (TTX_S0 - 6)              // from 2 bits before the first bit ...
#define TTX_I1 (TTX_S0 + 1044)           // ... to 2.5 bits after the last (360 bits)

static VBI_HOT void ttx_render(uint32_t fld, uint8_t *out)     // fld: this field's number
{
    uint8_t pk[47];                      // the packet, 2 zero bytes for the bits after the end
    uint32_t n = fld % TTX_PACKETS;
    memcpy(pk, ttx_page[n], 45);
    pk[45] = pk[46] = 0;
    if (n == 0 || n == TTX_PACKETS - 1) {  // P100 / P1FF header: clock hh:mm:ss since power-on
        uint32_t s = fld / 50, h = (s / 3600) % 24, m = (s / 60) % 60;
        s %= 60;
        uint8_t *c = pk + TTX_CLOCK_OFS;
        c[0] = odd_parity('0' + h / 10); c[1] = odd_parity('0' + h % 10);
        c[3] = odd_parity('0' + m / 10); c[4] = odd_parity('0' + m % 10);
        c[6] = odd_parity('0' + s / 10); c[7] = odd_parity('0' + s % 10);
    }
    // sample TTX_I0 is 6 samples = 666/320 bits before bit 0: in bit -3 at 294/320
    int32_t k = -3;                      // current bit
    uint32_t f = 294;                    // position in it, 1/320 bit
    uint32_t w = 0;                      // bits k-2 .. k+2 (bit 0 = k-2)
    for (uint32_t i = TTX_I0; i < TTX_I1; i++) {
        out[i] = (uint8_t)(BLANK + ttx_lut[f / 10][w]);
        f += 111;
        if (f >= 320) {
            f -= 320;
            k++;
            int32_t b = k + 2;
            uint32_t nb = b >= 0 ? (pk[b >> 3] >> (b & 7)) & 1 : 0;
            w = (w >> 1) | nb << 4;
        }
    }
}

// --- closed captions ---------------------------------------------------------------------------
// One bit = 1271/32 samples (32 fH). Run-in: 7 cycles of (1 - cos) from 10.5 us; start bit at
// 8.5 bits after that (27.38 us); then 16 data bits, LSB first.
#define CC_R (S0H + 210)
#define CC_I1 (CC_R + 1022)              // end of the last bit + the edge

static VBI_HOT uint32_t cc_byte_pair(uint32_t a, uint32_t b)
{
    return odd_parity(a) | (uint32_t)odd_parity(b) << 8;
}

// Each second: RCL, ENM, PAC row 15, 9 text pairs, EOC (control codes twice) = 17 frames,
// then null pairs.
VBI_HOT uint32_t vbi20_cc_pair(uint32_t frame)
{
    uint32_t sec = (uint32_t)((uint64_t)frame * 1001 / 30000);
    uint32_t first = (uint32_t)(((uint64_t)sec * 30000 + 1000) / 1001);
    uint32_t k = frame - first;
    if (k < 2) return cc_byte_pair(0x14, 0x20);           // RCL: resume caption loading (pop-on)
    if (k < 4) return cc_byte_pair(0x14, 0x2E);           // ENM: erase non-displayed memory
    if (k < 6) return cc_byte_pair(0x14, 0x60);           // PAC: row 15, white
    if (k < 15) {
        uint32_t h = (sec / 3600) % 24, m = (sec / 60) % 60, s = sec % 60;
        char t[18] = { 'N', 'T', 'S', 'C', ' ', 'T', 'E', 'S', 'T', ' ',
                       (char)('0' + h / 10), (char)('0' + h % 10), ':', (char)('0' + m / 10),
                       (char)('0' + m % 10), ':', (char)('0' + s / 10), (char)('0' + s % 10) };
        uint32_t j = 2 * (k - 6);
        return cc_byte_pair((uint8_t)t[j], (uint8_t)t[j + 1]);
    }
    if (k < 17) return cc_byte_pair(0x14, 0x2F);          // EOC: end of caption (show it)
    return cc_byte_pair(0, 0);                            // null pair
}

static VBI_HOT void cc_render(uint32_t frame, uint8_t *out)
{
    // cells from the start bit: 0 = start (1), 1..16 = data, others 0
    uint32_t bits = 1u | vbi20_cc_pair(frame) << 1;
    // u: position in 1/1271 bit from 10.5 us, 32 per sample. The run-in index (u % 1271) * 64 /
    // 1271 and, after it, the cell and the place in it (y / 2542, y % 2542, y = 2 u - 17 * 1271 +
    // 256) are kept as counters that step per sample: no division per sample (they cost about
    // a third of the line pair's time).
    uint32_t u = 0, p = 0, idx = 0, r = 0;                  // p = u % 1271; idx, r: p * 64 / 1271
    uint32_t i = CC_R;
    for (; i < CC_I1 && u < 7 * 1271; i++, u += 32) {
        out[i] = (uint8_t)(BLANK + cc_runin[idx]);
        p += 32;
        r += 32 * 64;
        while (r >= 1271) {
            r -= 1271;
            idx++;
        }
        if (p >= 1271) {
            p -= 1271;
            idx -= 64;
        }
    }
    int32_t y = (int32_t)(2 * u) - 17 * 1271 + 256;
    for (; i < CC_I1 && y < 0; i++, y += 64)
        out[i] = BLANK;
    uint32_t c = (uint32_t)y / 2542, g = (uint32_t)y % 2542;   // once
    for (; i < CC_I1; i++) {
        uint32_t v;
        uint32_t cur = c < 17 ? (bits >> c) & 1 : 0;
        uint32_t prev = c > 0 && c <= 17 ? (bits >> (c - 1)) & 1 : 0;
        if (g < 64 * CC_RAMP && cur != prev)
            v = cur ? cc_edge[g >> 6] : CC_A - cc_edge[g >> 6];
        else
            v = cur ? CC_A : 0;
        out[i] = (uint8_t)(BLANK + v);
        g += 64;
        if (g >= 2542) {
            g -= 2542;
            c++;
        }
    }
}

VBI_HOT int vbi20_line(uint32_t kind, uint32_t line, uint32_t fields, uint8_t *out, uint32_t n0, uint32_t n1)
{
    if (kind == VBI20_TTX && (line == VBI20_TTX_LINE1 || line == VBI20_TTX_LINE2)) {
        if (n0 > TTX_I0 || n1 < TTX_I1)
            return 0;
        memset(out + n0, BLANK, n1 - n0);
        ttx_render(fields + (line == VBI20_TTX_LINE2), out);
        return 1;
    }
    if (kind == VBI20_CC && line == VBI20_CC_LINE) {
        if (n0 > CC_R || n1 < CC_I1)
            return 0;
        memset(out + n0, BLANK, n1 - n0);
        cc_render(fields / 2, out);
        return 1;
    }
    return 0;
}

// --- Macrovision-type test signal ----------------------------------------------------------------
// TMC2491A datasheet (Macrovision rev. 6.1 defaults), times in 13.5 MHz clocks from 0H:
//   NTSC: first pair at 96 + 8 * 2 = 112, spacing 88 + 8 * 3 = 112, p-sync 24 + 2 * 3 = 30
//   PAL : first pair at 96 + 8 * 3 = 120, spacing 56 + 8 * 3 = 80, p-sync 16 + 2 * 4 = 24,
//         pattern FCh = pairs 3-8 of 8
//   AGC pulse 2.7 us after each p-sync; p-sync to -240 mV, AGC pulse to +800 mV (117 IRE).
// NTSC uses the first 6 pairs (a 7th would run past the end of the line).
// Edges: raised cosine over 5 samples (10-90 % about 170 ns), centred on the given times.
#define MV_CLK(c) (S0H + ((c) * 200 + 67) / 135)      // 13.5 MHz clocks -> sample (rounded)
#define MV_PS (BLANK - 48)                             // -240 mV
#define MV_AGC 160                                     // +800 mV above blanking
#define MV_AGC_W 54                                    // 2.7 us
#define MV_CYCLE_S 16                                  // mode 2: AGC level up and down in 16 s (own choice)
#ifndef FUBK_MACROVISION
#define FUBK_MACROVISION 1
#endif

static const uint8_t VBI_ATTR mv_edge[5] = {17, 64, 128, 192, 239};

static VBI_HOT void mv_step(uint8_t *out, uint32_t pos, int32_t from, int32_t to)
{
    for (uint32_t i = 0; i < 5; i++)
        out[pos - 2 + i] = (uint8_t)(from + ((to - from) * (int32_t)mv_edge[i] + 128) / 256);
}

VBI_HOT uint32_t vbi20_mv_amp(uint32_t kind, uint32_t fields, uint32_t mode)
{
    if (mode != 2)
        return MV_AGC;
    uint32_t per = (kind == VBI20_CC ? 60u : 50u) * MV_CYCLE_S;   // fields per cycle
    uint32_t p = fields % per, h = per / 2;
    return (p < h ? p : per - p) * MV_AGC / h;                        // triangle 0 .. 160 .. 0
}

VBI_HOT int vbi20_mv_line(uint32_t kind, uint32_t line, uint32_t fields, uint8_t *out, uint32_t n0, uint32_t n1)
{
    uint32_t first, spacing, ps_w, k0, k1;
    if (kind == VBI20_TTX) {
        if (!((line >= VBI20_MV_LINE1_PAL && line < VBI20_MV_LINE1_PAL + VBI20_MV_LINES_PAL) ||
              (line >= VBI20_MV_LINE2_PAL && line < VBI20_MV_LINE2_PAL + VBI20_MV_LINES_PAL)))
            return 0;
        first = 120; spacing = 80; ps_w = 24; k0 = 2; k1 = 8;
    } else if (kind == VBI20_CC) {
        if (!((line >= VBI20_MV_LINE1_NTSC && line < VBI20_MV_LINE1_NTSC + VBI20_MV_LINES_NTSC) ||
              (line >= VBI20_MV_LINE2_NTSC && line < VBI20_MV_LINE2_NTSC + VBI20_MV_LINES_NTSC)))
            return 0;
        first = 112; spacing = 112; ps_w = 30; k0 = 0; k1 = 6;
    } else {
        return 0;
    }
    if (n0 + 2 > MV_CLK(first + k0 * spacing) ||
        n1 < MV_CLK(first + (k1 - 1) * spacing + ps_w) + MV_AGC_W + 3)
        return 0;
    int32_t agc = BLANK + (int32_t)vbi20_mv_amp(kind, fields + (line > 300), FUBK_MACROVISION);
    memset(out + n0, BLANK, n1 - n0);
    for (uint32_t k = k0; k < k1; k++) {
        uint32_t p = MV_CLK(first + k * spacing), e1 = MV_CLK(first + k * spacing + ps_w);
        uint32_t e2 = e1 + MV_AGC_W;
        mv_step(out, p, BLANK, MV_PS);
        memset(out + p + 3, MV_PS, e1 - p - 5);
        mv_step(out, e1, MV_PS, agc);
        memset(out + e1 + 3, (uint8_t)agc, e2 - e1 - 5);
        mv_step(out, e2, agc, BLANK);
    }
    return 1;
}

VBI_HOT int vbi20_mv_stripe(uint32_t kind, uint32_t line)
{
    if (kind != VBI20_CC)
        return 0;
    uint32_t l0 = line >= 284 ? 284u : 21u;
    return line >= l0 && line < l0 + 200 && (line - l0) % 20 < 4;
}

// --- SSAVI-style scrambling demo ---------------------------------------------------------------
#define SSAVI_SEG 64                    // fields per scrambling mode (mode 1)
#define SSAVI_X0 (S0H + 240)            // flag window 12 .. 52 us after 0H
#define SSAVI_X1 (S0H + 1040)
#define SSAVI_FLAG 140                  // 700 mV above blanking
#ifndef FUBK_SSAVI
#define FUBK_SSAVI 1
#endif

VBI_HOT uint32_t vbi20_ssavi_mode(uint32_t f, uint32_t opt)
{
    if (opt == 2)
        return 3;
    return ((f / SSAVI_SEG) * 2654435761u) >> 30;    // a fixed scrambled sequence of the 4 modes
}

VBI_HOT uint32_t vbi20_ssavi_k2(uint32_t kind)
{
    // mirror black and white: PAL blanking 64 <-> white 204 (-1: keeps chroma dips above 12
    // in range); NTSC blanking 64 <-> white 207
    return kind == VBI20_CC ? 271u : 267u;
}

VBI_HOT int vbi20_ssavi_line(uint32_t kind, uint32_t line, uint32_t f, int can_invert, uint8_t *out, uint32_t n0,
                             uint32_t n1)
{
    uint32_t l1 = kind == VBI20_CC ? VBI20_SSAVI_FLAG_NTSC : VBI20_SSAVI_FLAG_PAL;
    uint32_t l2 = l1 + (kind == VBI20_CC ? 263u : 313u);
    if ((line != l1 && line != l2) || n0 > SSAVI_X0 || n1 < SSAVI_X1)
        return 0;
    memset(out + n0, BLANK, n1 - n0);
    if (can_invert && (vbi20_ssavi_mode(f, FUBK_SSAVI) & 1)) {
        mv_step(out, SSAVI_X0, BLANK, BLANK + SSAVI_FLAG);
        memset(out + SSAVI_X0 + 3, BLANK + SSAVI_FLAG, SSAVI_X1 - SSAVI_X0 - 5);
        mv_step(out, SSAVI_X1, BLANK + SSAVI_FLAG, BLANK);
    }
    return 1;
}
