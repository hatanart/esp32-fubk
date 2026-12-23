// Data lines in the vertical blanking, 20 MS/s (see vbi20.c, esp32/tools/make_vbi20.py).
//   PAL : teletext page P100 on lines 20 and 333 (one packet per field: the 25-row page repeats
//         every 0.5 s), header clock = time since power-on; 288p page: line 20 of every field
//   NTSC: closed captions CC1 on line 21 (field 1), "NTSC TEST hh:mm:ss" (pop-on, every second)
// Everything follows from the field counter, so the two render states need no shared state.
#pragma once
#include <stdint.h>

enum { VBI20_NONE, VBI20_TTX, VBI20_CC };

#define VBI20_TTX_LINE1 20
#define VBI20_TTX_LINE2 333
#define VBI20_CC_LINE 21

// If `line` carries data for this kind, write samples [n0, n1) of it to out (blanking plus the
// data; n0 .. n1 must cover the line's data) and return 1; else return 0. fields: fields sent
// before this frame (interlaced: 2 per frame; 288p: 1 per field), so the clocks keep time.
// PAL 288p: teletext on line 20 of every field.
int vbi20_line(uint32_t kind, uint32_t line, uint32_t fields, uint8_t *out, uint32_t n0, uint32_t n1);

// the caption byte pair (with parity) sent in frame `frame` (for tests)
uint32_t vbi20_cc_pair(uint32_t frame);

// Macrovision-type copy protection test signal (build option FUBK_MACROVISION, off by default;
// 1 = AGC pulses at full level, 2 = AGC level cycling). Values from the TMC2491A encoder
// datasheet (Macrovision process rev. 6.1, power-up defaults). PAL / 288p: 6 pseudo-sync + AGC
// pulse pairs on lines 9-18 and 321-330. NTSC: 6 pairs on lines 12-19 and 275-282, plus
// colorstripe: burst inverted on 4 lines in every 20 from line 21 (field 2: 284), 10 groups.
// Not done: back porch pulses around vertical sync, raised VBI blanking / sync tip.
#define VBI20_MV_LINE1_PAL 9
#define VBI20_MV_LINE2_PAL 321
#define VBI20_MV_LINES_PAL 10
#define VBI20_MV_LINE1_NTSC 12
#define VBI20_MV_LINE2_NTSC 275
#define VBI20_MV_LINES_NTSC 8
// like vbi20_line, for the pulse pair lines (kind: VBI20_TTX = PAL, VBI20_CC = NTSC)
int vbi20_mv_line(uint32_t kind, uint32_t line, uint32_t fields, uint8_t *out, uint32_t n0, uint32_t n1);
// 1 if this line's burst is inverted (NTSC colorstripe)
int vbi20_mv_stripe(uint32_t kind, uint32_t line);
// AGC pulse height above blanking in DAC steps for this field count (mode 1: always 160)
uint32_t vbi20_mv_amp(uint32_t kind, uint32_t fields, uint32_t mode);

// SSAVI-style scrambling demo (build option FUBK_SSAVI, off by default; 1 = mode changes every
// 64 fields, 2 = always fully scrambled). Not real SSAVI: no subscriber / key data, only what a
// picture shows. Per field: bit 0 = active video inverted around mid grey (v -> k2 - v), bit 1 =
// horizontal sync suppressed (raised to blanking) on picture lines. Vertical blanking lines keep
// normal sync. Flag for a homemade decoder: PAL lines 22 / 335, NTSC lines 20 / 283 carry
// 700 mV from 12 to 52 us after 0H when that field is inverted, blanking when it is not.
#define VBI20_SSAVI_FLAG_PAL 22
#define VBI20_SSAVI_FLAG_NTSC 20
// mode bits for field number f (fields counted as in vbi20_line, + 1 in the second field)
uint32_t vbi20_ssavi_mode(uint32_t f, uint32_t opt);
// inversion constant k2 (DAC steps) for this standard
uint32_t vbi20_ssavi_k2(uint32_t kind);
// like vbi20_line, for the flag line; f as for vbi20_ssavi_mode; can_invert = 0: the pattern is
// never inverted (PAL PM5644), so the flag stays off
int vbi20_ssavi_line(uint32_t kind, uint32_t line, uint32_t f, int can_invert, uint8_t *out, uint32_t n0,
                     uint32_t n1);
