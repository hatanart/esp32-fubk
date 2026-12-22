#!/usr/bin/env python3
"""Philips PM5644 colour circle pattern from its EPROM dumps (PAL G00, NTSC M00).

The dumps come from https://github.com/inaxeon/PTV_Preservation (PM5644/PM5644G00 and
PM5644M00, ROM_Dumps). They are not part of this repository: download() fetches the files
needed, at a fixed commit, into data/ptv_pm5644/ and checks the checksum in each file name.
The tables generated from them are checked in, so building the firmware does not need them.

How the data is stored (both units):
  - 4 luma EPROMs interleaved byte by byte = 512 luma samples per ROM row (13.5 MHz), and 2 + 2
    chroma EPROMs (U, V) interleaved = 256 samples per row each (6.75 MHz). 128 bytes per row
    per EPROM.
  - The video is stored inverted: PAL black 181, white 41; NTSC black 170, white 38. U and V
    are 0.493 (B - Y) and 0.877 (R - Y) on the same scale around 128 (NTSC V has the opposite
    sign).
  - A line is three parts: a left band from an "edge" row, the centre (the circle) from a
    "centre" row, and a right band from the same edge row. The control EPROM holds, per field,
    one record (ctrl, edge, v) per active line: centre row = 2 v + (ctrl bit 0), edge row =
    2 edge + (ctrl bit 1).
  - Line order: from the control EPROMs' own 8051 code. Per field a timer chain counts lines
    from the field interrupt and writes, line by line, constants, the two table header records
    and then the rest of the table as a stream. The chain that runs in a field was chosen in the
    field before, while the table is the current field's (corrected 2026-12-22, found in
    pico5644; before, records 0 and 1 were swapped between the fields). The flagged header
    records are half lines, with content in one half only: flag C0h right half, 80h left half;
    the pattern board blanks the other half, which holds a mid-line sync-level pulse (HALF:
    the ROM line positions, centre from 256, where the kept half ends / starts). fields()
    returns each field's picture lines top to bottom:
    PAL field 1 (lines 23..310): rec 0 (right half), rec 1, rec 2..287; field 2 (336..623):
    rec 0, rec 2..287, rec 1 (left half). NTSC field 1 (lines 21..263): rec 0, rec 2..242,
    rec 1 (left half); field 2 (283..525): rec 0 (right half), rec 1, rec 2..242. So the half
    lines fall on the standard's half lines (PAL 23 / 623, NTSC 263 / 283). Field interleave
    checked by smoothness. PAL is then centred (cross rows 287-288 of 576); NTSC sits half a
    line low (as the original). Not compared with a real PM5644 output (?).
  - PAL has 4 field tables (6E26h, 718Ch, 74F2h, 7858h for fields 1-4 of the 8-field
    sequence): fields 3-4 differ from 1-2 only in ctrl bit 1 (the edge row variant). The two
    variants differ only in the border castellations: V on the left border, U on the right,
    with opposite signs. Line by line they alternate (anti-PAL borders), and frame 2 swaps them,
    in step with the V-switch, which flips per frame on a given line (625 lines). So the
    transmitted border chroma is the same in every frame. (Found in pico5644, 2026-12-22.)
    NTSC has 2 tables (5E90h, 616Fh).
  - Chroma lead: the chroma EPROMs are 2 (PAL) / 3 (NTSC) luma samples ahead of luma, to make
    up for the PM5644's own analog chroma filters. CHROMA_LEAD is that, in 13.5 MHz samples;
    the pattern builder delays chroma by it.
  - On the 720-sample BT.601 line (sample 0 = 132 (PAL) / 122 (NTSC) samples after 0H at
    13.5 MHz): blank, edge cols, centre cols, edge cols, blank. PAL: 10 + 110 (edge 146..255)
    + 480 (centre 0..479) + 112 (edge 256..367) + 8; NTSC: 4 + 120 (136..255) + 512 + 80
    (256..335) + 4.
"""
import glob
import hashlib
import os
import re
import urllib.request

import numpy as np

here = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(here, '..', '..', 'data', 'ptv_pm5644')
REPO = 'https://raw.githubusercontent.com/inaxeon/PTV_Preservation'
COMMIT = '34f3dd33536b857185aa8939f69e02655c9c875d'

UNITS = {
    'PAL': dict(dir='PM5644G00', rows=512, nrec=288, black=181, white=41, vsign=1,
                y=('56191_CSUM_9A6A', '56201_CSUM_4E67', '56211_CSUM_3172', '56221_CSUM_7F95'),
                u=('56261_CSUM_2DA9', '56271_CSUM_2E0F'), v=('56241_CSUM_F0DF', '56251_CSUM_F397'),
                ctrl='59371_CSUM_A100', tables=(0x6E26, 0x718C, 0x74F2, 0x7858), half=(418, 578),
                t0=132, pad_l=10, edge_l=(146, 256), centre=480, edge_r=(256, 368), pad_r=8),
    'NTSC': dict(dir='PM5644M00', rows=410, nrec=243, black=170, white=38, vsign=-1,
                 y=('56741_CSUM_0D4A', '56751_CSUM_F7B6', '56761_CSUM_03DF', '56771_CSUM_1A71'),
                 u=('56811_CSUM_B3AC', '56821_CSUM_B3EC'), v=('56791_CSUM_C1EA', '56801_CSUM_C1D0'),
                 ctrl='59401_CSUM_7300', tables=(0x5E90, 0x616F), half=(388, 534),
                 t0=122, pad_l=4, edge_l=(136, 256), centre=512, edge_r=(256, 336), pad_r=4),
}
FS_SRC = 13.5e6
BLANK_CODE = 181                  # blanking level in the luma EPROMs (both units; NTSC black is 170)
CHROMA_LEAD = {'PAL': 2, 'NTSC': 3}     # chroma ahead of luma in the EPROMs (13.5 MHz samples)


def _name(part):
    return f'EPROM_4008_102_{part}.bin'


def _check(path):
    want = int(re.search(r'CSUM_([0-9A-F]{4})', path).group(1), 16)
    return sum(open(path, 'rb').read()) & 0xFFFF == want


def download():
    """Fetch the EPROM dumps that are missing (or damaged) into data/ptv_pm5644/."""
    for u in UNITS.values():
        d = os.path.join(DATA, u['dir'])
        os.makedirs(d, exist_ok=True)
        for part in u['y'] + u['u'] + u['v'] + (u['ctrl'],):
            path = os.path.join(d, _name(part))
            if os.path.exists(path) and _check(path):
                continue
            url = f'{REPO}/{COMMIT}/PM5644/{u["dir"]}/ROM_Dumps/{_name(part)}'
            print('  downloading', url)
            urllib.request.urlretrieve(url, path)
            if not _check(path):
                raise SystemExit(f'{path}: checksum does not match its name')


def _rom(u, part, n):
    path = os.path.join(DATA, u['dir'], _name(part))
    if not os.path.exists(path):
        raise SystemExit(f'{path} missing: run tools/pm5644.py once to download the PM5644 dumps')
    return np.frombuffer(open(path, 'rb').read()[:n], np.uint8)


def _field_lines(std_name, ctrl, tables):
    """Per field the records of its picture lines, top to bottom (see the module docstring).
    tables: one pair (field 1, field 2) per frame. Records (ctrl, edge, v, half): half 'R' / 'L'
    = only the right / left half (the half lines), else ''."""
    r = lambda t, k, h='': tuple(int(x) for x in ctrl[t + 3 * k:t + 3 * k + 3]) + (h,)
    last = 288 if std_name == 'PAL' else 243
    right = lambda t: [r(t, 0, 'R'), r(t, 1)] + [r(t, k) for k in range(2, last)]   # starts with a half line
    left = lambda t: [r(t, 0)] + [r(t, k) for k in range(2, last)] + [r(t, 1, 'L')]  # ends with one
    out = []
    for a, b in zip(tables[0::2], tables[1::2]):
        out += [right(a), left(b)] if std_name == 'PAL' else [left(a), right(b)]
    return out


def fields(std_name):
    """The fields as BT.601 lines, top to bottom (PAL from line 23 / 336, NTSC from 21 / 283):
    (Y, U, V), each (fields, nrec, 720) in units of the white; PAL 4 fields (2 frames), NTSC 2
    level (Y 0 = black .. 1 = white; U = 0.493 (B - Y), V = 0.877 (R - Y)). Chroma repeated per
    luma sample pair."""
    u = UNITS[std_name]
    n = u['rows'] * 128
    Y = np.stack([_rom(u, p, n) for p in u['y']], -1).reshape(u['rows'], 512).astype(float)
    U = np.stack([_rom(u, p, n) for p in u['u']], -1).reshape(u['rows'], 256).astype(float)
    V = np.stack([_rom(u, p, n) for p in u['v']], -1).reshape(u['rows'], 256).astype(float)
    ctrl = _rom(u, u['ctrl'], 65536)
    sc = u['black'] - u['white']
    Y = (u['black'] - Y) / sc
    U = np.repeat((128 - U) / sc, 2, axis=1)                 # to luma sample positions
    V = np.repeat(u['vsign'] * (128 - V) / sc, 2, axis=1)
    fl = _field_lines(std_name, ctrl, u['tables'])
    out = np.zeros((3, len(fl), u['nrec'], 720))
    x = np.arange(720) + u['edge_l'][0] - u['pad_l']          # ROM line position (centre from 256)
    hb = (u['black'] - BLANK_CODE) / sc                       # blanking level
    for f, recs in enumerate(fl):
        assert len(recs) == u['nrec']
        for i, (c, e, v, half) in enumerate(recs):
            cr, er = 2 * v + (c & 1), 2 * e + ((c >> 1) & 1)
            for k, a in enumerate((Y, U, V)):
                blank = 0.0
                line = np.concatenate([np.full(u['pad_l'], blank), a[er, u['edge_l'][0]:u['edge_l'][1]],
                                       a[cr, :u['centre']], a[er, u['edge_r'][0]:u['edge_r'][1]],
                                       np.full(u['pad_r'], blank)])
                assert line.size == 720
                if half:                                     # half line: the other half blanked
                    line[x < u['half'][1] if half == 'R' else x >= u['half'][0]] = hb if k == 0 else 0
                out[k, f, i] = line
    return out


if __name__ == '__main__':
    download()
    for s in UNITS:
        y, _, _ = fields(s)
        print(f'{s}: {y.shape[0]} fields x {y.shape[1]} lines, luma {y.min():.2f} .. {y.max():.2f} (0 = black, 1 = white)')
