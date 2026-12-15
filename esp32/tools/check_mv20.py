#!/usr/bin/env python3
"""Check the Macrovision-type test signal (build option FUBK_MACROVISION=2) in the 20 MS/s output.

usage: check_mv20.py pal|ntsc|pal288 <with pulses .u8> <without .u8> <first frame>

Expected (TMC2491A datasheet defaults, see vbi20.c): pseudo-sync pulses to -240 mV and AGC pulses
2.7 us wide; PAL 6 pairs from 20.74 us, every 5.93 us, p-sync 1.78 us, lines 9-18 / 321-330;
NTSC 6 pairs from 8.30 us, every 8.30 us, p-sync 2.22 us, lines 12-19 / 275-282. AGC level:
triangle 0 .. 800 mV .. 0 over 16 s of fields. NTSC colorstripe: the burst inverted on lines
21-24, 41-44, .. 201-204 and 284-287, .. 464-467. Everything else must be unchanged.
"""
import os
import sys

import numpy as np

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from check_vbi20 import fail, lines_of, fields_288p  # noqa: E402

FS = 20e6
S0H = 16
BLANK = 64
LSB_MV = 5.0
CLK = 13.5e6
STD = {   # first pair, spacing, p-sync width (13.5 MHz clocks), pairs used, lines, fields/s
    'pal': (120, 80, 24, range(2, 8), list(range(9, 19)) + list(range(321, 331)), 50),
    'ntsc': (112, 112, 30, range(0, 6), list(range(12, 20)) + list(range(275, 283)), 60),
}


def amp_steps(fields, fps):
    per = fps * 16
    p, h = fields % per, per // 2
    return (p if p < h else per - p) * 160 // h


def crossings(x, level):
    """times (s after 0H) where x crosses level, falling and rising, linearly interpolated"""
    above = x > level
    idx = np.nonzero(above[:-1] != above[1:])[0]
    t = [(i + (level - x[i]) / (x[i + 1] - x[i]) - S0H) / FS for i in idx]
    return t, [bool(above[i + 1]) for i in idx]


def check_line(x, std, amp, where):
    first, spacing, psw, pairs, _, _ = STD[std]
    x = x[:1268].astype(float)                        # up to the front porch (288p lines are padded)
    b = 180 if std == 'ntsc' else 192                   # end of the burst
    t, up = crossings(x[b:], BLANK - 24)                # p-sync start: half depth
    starts = [v + b / FS for v, u in zip(t, up) if not u]
    if len(starts) != len(pairs):
        fail(f'{where}: {len(starts)} p-sync pulses, expected {len(pairs)}')
    mid = BLANK - 24 + amp / 2                          # p-sync end: half way to the AGC level
    res = []
    for j, k in enumerate(pairs):
        t0 = starts[j]
        i = int(t0 * FS) + S0H
        tr, upr = crossings(x[i:i + 60], mid)
        t1 = [v + i / FS for v, u in zip(tr, upr) if u][0]
        e0, e1 = (first + k * spacing) / CLK, (first + k * spacing + psw) / CLK
        if abs(t0 - e0) > 30e-9 or abs(t1 - e1) > 30e-9:
            fail(f'{where}: pair {k + 1} p-sync {t0 * 1e6:.3f}..{t1 * 1e6:.3f} us, '
                  f'expected {e0 * 1e6:.3f}..{e1 * 1e6:.3f}')
        i0, i1 = int(round(t0 * FS)) + S0H, int(round(t1 * FS)) + S0H
        tip = x[i0 + 3:i1 - 2]
        if not (tip == BLANK - 48).all():
            fail(f'{where}: p-sync level {tip.min()}..{tip.max()}, expected {BLANK - 48}')
        a = x[i1 + 3:i1 + 54 - 2]
        if not (a == BLANK + amp).all():
            fail(f'{where}: AGC level {a.min()}..{a.max()}, expected {BLANK + amp}')
        if amp >= 20:
            ta, _ = crossings(x[i1 - 2:i1 + 60], BLANK + amp / 2)
            w = ta[-1] + (i1 - 2) / FS - t1
            if abs(w - 2.7e-6) > 30e-9:
                fail(f'{where}: AGC pulse {w * 1e6:.3f} us wide, expected 2.7')
        res.append((t0, t1))
    if not (x[i1 + 60:] == BLANK).all():
        fail(f'{where}: not blanking after the last pulse')
    return res


def main():
    std, f_on, f_off, first = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    if std == 'pal288':
        on, off = fields_288p(f_on), fields_288p(f_off)
        lines = list(range(9, 19))
        fields = [2 * first + i for i in range(on.shape[0])]
        key, fl = 'pal', [(i, l, fields[i]) for i in range(on.shape[0]) for l in lines]
    else:
        spl, n = (1280, 625) if std == 'pal' else (1271, 525)
        on, off = lines_of(f_on, spl, n), lines_of(f_off, spl, n)
        key = std
        lines = STD[std][4]
        fl = [(i, l, 2 * (first + i) + (l > 300)) for i in range(on.shape[0]) for l in lines]
    print(f'{std.upper()} Macrovision-type signal, {on.shape[0]} {"fields" if std == "pal288" else "frames"} '
          f'from {first}:')
    stripe = []
    if std == 'ntsc':
        stripe = [l0 + 20 * g + i for l0 in (21, 284) for g in range(10) for i in range(4)]
    # every other line unchanged
    diff = np.nonzero((on != off).any(axis=2))
    bad = sorted({l + 1 for f, l in zip(*diff) if l + 1 not in lines and l + 1 not in stripe})
    if bad:
        fail(f'other lines differ: {bad[:10]}')
    amps = []
    for i, l, fields in fl:
        amp = amp_steps(fields, STD[key][5])
        check_line(on[i, l - 1], key, amp, f'frame/field {i} line {l}')
        amps.append(amp)
    first_pairs = check_line(on[0, lines[0] - 1], key, amps[0], 'first line')
    print(f'  {len(fl)} pulse lines (lines {lines[0]}..), {len(first_pairs)} pairs each; '
          f'p-sync {first_pairs[0][0] * 1e6:.2f}..{first_pairs[0][1] * 1e6:.2f} us (1st pair), '
          f'AGC level {min(amps) * LSB_MV:.0f}..{max(amps) * LSB_MV:.0f} mV over this run')
    if stripe:
        n = 0
        for i in range(on.shape[0]):
            for l in stripe:
                a, b = on[i, l - 1].astype(int), off[i, l - 1].astype(int)
                d = np.nonzero(a != b)[0]
                if d.size == 0:
                    fail(f'frame {i} line {l}: burst not inverted')
                if d.min() < 104 or d.max() >= 180:
                    fail(f'frame {i} line {l}: differs outside the burst ({d.min()}..{d.max()})')
                if np.abs((a[d] - BLANK) + (b[d] - BLANK)).max() > 1:
                    fail(f'frame {i} line {l}: burst not the negative of the normal one')
                n += 1
        print(f'  colorstripe: burst inverted on {n} lines (40 per frame), nothing else changed there')
    print('  OK')


if __name__ == '__main__':
    main()
