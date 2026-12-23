#!/usr/bin/env python3
"""Check the SSAVI-style scrambling demo (build option FUBK_SSAVI) in the 20 MS/s output.

usage: check_ssavi20.py pal|ntsc <with .u8> <without .u8> <first frame> <option 1|2> [pattern]
(PAL pattern 1, PM5644: never inverted and its flag lines stay off, see fubk_synth20.c)

Per field the mode (vbi20.c vbi20_ssavi_mode) says: bit 0 = active video inverted (sample ->
k2 - sample, PAL k2 = 267, NTSC 271), bit 1 = sync raised to blanking on picture lines. Checks:
- picture lines: active samples exactly k2 - normal when inverted (so nothing wrapped), else
  unchanged; sync tip at blanking when suppressed, everything up to the burst's end at or above
  the normal samples, unchanged otherwise
- flag lines (PAL 22 / 335, NTSC 20 / 283): 700 mV from 12 to 52 us when inverted, else blanking
- every other line unchanged. A PAL 288p file (313-line fields) and NTSC 240p (no data lines: must
  be unchanged) are recognised by their size.
"""
import os
import sys

import numpy as np

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from check_vbi20 import fail, fields_288p  # noqa: E402

BLANK, S0H = 64, 16


def mode(f, opt):
    return 3 if opt == 2 else ((f // 64) * 2654435761 % 2**32) >> 30


def main():
    std, f_on, f_off, first, opt = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
    spl, nl = (1280, 625) if std == 'pal' else (1271, 525)
    a0, nb, bend = (216, 33, 192) if std == 'pal' else (180, 34, 180)
    n_end = a0 + 32 * nb
    k2 = 267 if std == 'pal' else 271
    size = os.path.getsize(f_on)
    if size % (spl * nl) == 0:
        on = np.fromfile(f_on, np.uint8).reshape(-1, nl, spl).astype(int)
        off = np.fromfile(f_off, np.uint8).reshape(-1, nl, spl).astype(int)
        half = nl // 2 + 1
        pic = (list(range(23, 311)) + list(range(336, 624))) if std == 'pal' else \
            (list(range(22, 262)) + list(range(285, 525)))
        flags = (22, 335) if std == 'pal' else (20, 283)
        fld = lambda i, l: 2 * (first + i) + (l > half)
        kind = 'frames'
    elif std == 'pal':
        on, off = fields_288p(f_on).astype(int), fields_288p(f_off).astype(int)
        pic, flags = list(range(23, 311)), (22,)
        fld = lambda i, l: 2 * first + i
        kind = '288p fields'
    else:
        a, b = np.fromfile(f_on, np.uint8), np.fromfile(f_off, np.uint8)
        if not np.array_equal(a, b):
            fail('NTSC 240p (no data lines) changed')
        print('  NTSC 240p: unchanged, as expected')
        return
    counts = [0, 0, 0, 0]
    noinv = std == 'pal' and len(sys.argv) > 6 and sys.argv[6] == '1'
    for i in range(on.shape[0]):
        for l in range(1, on.shape[1] + 1):
            x, y = on[i, l - 1], off[i, l - 1]
            m = mode(fld(i, l), opt)
            if noinv and (l in pic or l in flags):
                m &= 2
            where = f'{kind[:-1]} {i} line {l}'
            if l in pic:
                mid = spl // 2 + 24
                inv = np.zeros(y.size, bool)
                inv[a0:n_end] = True
                if std == 'pal' and l == 623 and kind == 'frames':
                    inv[mid - 16:] = False                  # half line: up to the mid-line pulse
                elif y[mid] < 20 and y[mid + 2] < 20 and y[mid + 20] < 20:
                    inv[mid - 16:mid + 48] = False          # a pulse in the picture data stays
                exp = np.where(inv, k2 - y, y)[a0:n_end] if m & 1 else y[a0:n_end]
                if not np.array_equal(x[a0:n_end], exp):
                    fail(f'{where}: active video wrong (mode {m})')
                if m & 2:
                    if (x[S0H + 5:S0H + 85] != BLANK).any():
                        fail(f'{where}: sync not raised to blanking')
                    if (x[:bend] < y[:bend]).any():
                        fail(f'{where}: samples below the normal ones before the burst end')
                    if not np.array_equal(x[bend:a0], y[bend:a0]):
                        fail(f'{where}: changed after the burst')
                elif not np.array_equal(x[:a0], y[:a0]):
                    fail(f'{where}: sync / burst changed (mode {m})')
                if not np.array_equal(x[n_end:spl], y[n_end:spl]):
                    fail(f'{where}: front porch changed')
                counts[m] += 1
            elif l in flags:
                if not np.array_equal(x[:a0], y[:a0]) or not np.array_equal(x[n_end:spl], y[n_end:spl]):
                    fail(f'{where}: flag line changed outside the data area')
                lvl = BLANK + 140 if m & 1 else BLANK
                if (x[S0H + 243:S0H + 1037] != lvl).any() or (x[a0:S0H + 236] != BLANK).any():
                    fail(f'{where}: flag wrong (mode {m})')
            elif not np.array_equal(x, y):
                fail(f'{where}: line changed')
    print(f'  {on.shape[0]} {kind}: picture lines per mode (none / inverted / sync off / both): '
          f'{counts}; flag lines and all other lines as expected')


if __name__ == '__main__':
    print(f'{sys.argv[1].upper()} SSAVI-style demo, option {sys.argv[5]}, from frame {sys.argv[4]}:')
    main()
    print('  OK')
