# SPDX-License-Identifier: GPL-3.0-or-later
"""Integrated loudness (LUFS) and loudness range (LRA, LU) after EBU R128, from the log of
ffmpeg's ebur128 filter: the summary gives a track's values, the 400 ms and 3 s loudness it logs
every 100 ms give an album's, gated over all of its tracks."""

import re
from typing import NamedTuple, Optional

import numpy

# a framelog line: "[Parsed_ebur128_0 @ 0x...] t: 2.39998 TARGET:-23 LUFS M: -21.1 S:-120.7 ..."
FRAME = re.compile(r'\bM:\s*(\S+)\s+S:\s*(\S+)')
SUMMARY_I = re.compile(r'^\s+I:\s+(\S+) LUFS')
SUMMARY_LRA = re.compile(r'^\s+LRA:\s+(\S+) LU\b')

# EBU R128 / BS.1770 gates: absolute in LUFS, relative in LU below the gated mean
ABSOLUTE_GATE = -70.0
RELATIVE_GATE_I = -10.0
RELATIVE_GATE_LRA = -20.0


class TrackLoudness(NamedTuple):
    integrated: Optional[float]   # LUFS, from ffmpeg's summary
    lra: Optional[float]          # LU, from ffmpeg's summary
    momentary: numpy.ndarray      # the 400 ms loudness every 100 ms (LUFS)
    short_term: numpy.ndarray     # the 3 s loudness every 100 ms (LUFS)


def to_float(text):
    try:
        return float(text)
    except ValueError:
        return float('nan')


class Ebur128Log:
    """Collects what ebur128 logs, line by line (framelog=info, ffmpeg at -v info)."""

    def __init__(self):
        self.momentary = []
        self.short_term = []
        self.integrated = None
        self.lra = None
        self.in_summary = False

    def add_line(self, line):
        """Take a line of ffmpeg's error output; return False if it isn't ebur128's."""
        if line.startswith('[Parsed_ebur128'):
            m = FRAME.search(line)
            if m:
                self.momentary.append(to_float(m.group(1)))
                self.short_term.append(to_float(m.group(2)))
            elif line.rstrip().endswith('Summary:'):
                self.in_summary = True
            return True
        if self.in_summary and (not line.strip() or line.startswith(' ')):
            m = SUMMARY_I.match(line)
            if m and self.integrated is None:
                self.integrated = to_float(m.group(1))
            m = SUMMARY_LRA.match(line)
            if m and self.lra is None:
                self.lra = to_float(m.group(1))
            return True
        self.in_summary = False
        return False

    def result(self):
        return TrackLoudness(self.integrated, self.lra, numpy.array(self.momentary),
                             numpy.array(self.short_term))


def power(lufs):
    return 10.0 ** ((lufs + 0.691) / 10.0)


def loudness(p):
    return -0.691 + 10.0 * numpy.log10(p)


def gated(values, relative_gate):
    """The loudness values (LUFS) above the absolute gate and above the relative gate below the
    mean power of those."""
    values = values[numpy.isfinite(values) & (values > ABSOLUTE_GATE)]
    if not len(values):
        return values
    return values[values > loudness(power(values).mean()) + relative_gate]


def album_loudness(tracks):
    """Integrated loudness (LUFS) and loudness range (LU) of several tracks played one after the
    other, from their 400 ms and 3 s loudness: the album's blocks gated together, as for one
    track. A single track keeps ffmpeg's own values. -70 LUFS and 0 LU when nothing is above
    the gates, as ffmpeg gives them."""
    tracks = list(tracks)
    if len(tracks) == 1 and tracks[0].integrated is not None:
        return tracks[0].integrated, tracks[0].lra
    m = gated(numpy.concatenate([t.momentary for t in tracks] or [numpy.array([])]), RELATIVE_GATE_I)
    integrated = float(loudness(power(m).mean())) if len(m) else ABSOLUTE_GATE
    s = gated(numpy.concatenate([t.short_term for t in tracks] or [numpy.array([])]), RELATIVE_GATE_LRA)
    if len(s) < 2:
        return integrated, 0.0
    # EBU Tech 3342: the spread between the 10th and the 95th percentile
    low, high = numpy.percentile(s, [10, 95])
    return integrated, float(high - low)
