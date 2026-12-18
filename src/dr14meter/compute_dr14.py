# dr14meter: compute the DR14 value of the given audio files
# Copyright (C) 2024  pe7ro
#
# dr14_t.meter: compute the DR14 value of the given audiofiles
# Copyright (C) 2011  Simone Riva
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.


from dr14meter.audio_math import audio_min, max_dynamic, decibel_u
from dr14meter.out_messages import dr14_log_debug, dr14_log_info

import math
import numpy as np

import time

LOUDEST_SHARE = 0.2
# the DR specification's block: 3 s at 44.1 kHz plus 60 samples a second (3 * 44160)
BLOCK_SAMPLES_44100 = 132480


def block_length(Fs):
    """Samples in a block at the rate Fs: 132480 at 44.1 kHz, scaled to other rates
    (144196 at 48 kHz), as the DR meters of foobar2000 and the offline meter count them."""
    return (Fs * BLOCK_SAMPLES_44100 + 22050) // 44100


def to_float(y, scale):
    """Integer samples y with full scale scale as floats with full scale 1; floats (scale None)
    as they are."""
    return y if scale is None else y / np.float32(scale)


def sums_and_peaks(y):
    """Sums of squares (float64) and peaks of each channel of y, an array (samples, channels)
    of floats. One channel at a time, so each reduction runs along the samples."""
    ch = y.shape[1]
    sum_sq = np.empty(ch)
    peaks = np.empty(ch)
    for c in range(ch):
        x = y[:, c]
        sum_sq[c] = np.einsum('i,i->', x, x, dtype=np.float64)
        peaks[c] = max(x.max(), -x.min())
    return sum_sq, peaks


def round_dr(dr):
    """The integer DR shown for a track or an album: the nearest integer, halves rounded up
    (6.5 is DR7; Python's round() would take it to the even 6)."""
    return int(math.floor(dr + 0.5))


class DrMeasure:
    """The DR, peak and RMS of a track, from its samples given one block at a time: add_block()
    for each full block of block_samples frames, then add_last() for the rest, which may be
    empty. Only each block's sums of squares and peaks are kept."""

    def __init__(self, channels, Fs):
        self.channels = channels
        self.Fs = Fs
        self.block_samples = block_length(Fs)
        self.sum_sq = []
        self.peaks = []
        self.lengths = []
        self.total_sq = np.zeros(channels)
        self.n = 0
        self.done = False
        # each channel's DR, set by result()
        self.channel_dr = None

    def _add(self, y):
        sum_sq, peaks = sums_and_peaks(y) if len(y) else (np.zeros(self.channels), np.zeros(self.channels))
        self.sum_sq.append(sum_sq)
        self.peaks.append(peaks)
        self.lengths.append(len(y))
        self.total_sq += sum_sq

    def add_block(self, y, scale=None):
        """A full block: an array (block_samples, channels), of floats, or of integers whose
        full scale is scale."""
        y = to_float(y, scale)
        self._add(y)
        self.n += len(y)

    def add_last(self, y, scale=None):
        """The track's last frames, fewer than a block. The last block leaves out the track's
        last sample (it still counts towards the RMS); a track that fills its blocks exactly
        gets an empty last block."""
        y = to_float(y, scale)
        self._add(y[:-1])
        if len(y):
            self.total_sq += np.square(y[-1], dtype=np.float64)
        self.n += len(y)
        self.done = True

    def result(self, weight_channels=False):
        """DR (unrounded), peak and RMS (dB). Each channel's DR is the ratio of its second-highest
        block peak to the RMS of its loudest 20 % of blocks, at least 0; the track's DR is the
        mean of the channels' DR. With weight_channels, a track with more than two channels
        weights each channel's DR by the channel's power in those loudest blocks instead."""
        if self.n == 0:
            return 0.0, -100, -100
        ch = self.channels
        seg_cnt = len(self.sum_sq)
        lengths = np.array(self.lengths, dtype=np.float64)[:, np.newaxis]
        with np.errstate(divide='ignore', invalid='ignore'):
            rms = np.where(lengths > 0, np.sqrt(2.0 * np.array(self.sum_sq) / np.maximum(lengths, 1)), 0.0)
        peaks = np.sort(np.array(self.peaks), 0)
        rms = np.sort(rms, 0)

        n_blk = max(1, int(seg_cnt * LOUDEST_SHARE))
        rms_sum = np.sum(rms[seg_cnt - n_blk:] ** 2, 0)

        with np.errstate(divide='ignore', invalid='ignore'):
            ch_dr14 = -20.0 * np.log10(np.sqrt(rms_sum / n_blk) / peaks[seg_cnt - 2, :])
        err_i = np.logical_or(rms_sum < audio_min(), ~(np.abs(ch_dr14) <= max_dynamic(24)))
        ch_dr14[err_i] = 0.0
        # a loud block's RMS (scaled by sqrt(2)) above the peak, as in clipped audio, is DR 0
        ch_dr14 = np.maximum(ch_dr14, 0.0)
        self.channel_dr = ch_dr14

        if weight_channels and ch > 2 and rms_sum.sum() > 0:
            dr = float(np.sum(ch_dr14 * rms_sum) / np.sum(rms_sum))
        else:
            dr = float(np.mean(ch_dr14))

        with np.errstate(divide='ignore'):
            db_peak = decibel_u(np.max(peaks), 1.0)
            db_rms = decibel_u(np.mean(np.sqrt(2.0 * self.total_sq / self.n)), 1.0)
        return dr, db_peak, db_rms


def compute_dr14(Y, Fs, duration=None, weight_channels=False, scale=None):
    """compute_dr() with the DR rounded."""
    dr, db_peak, db_rms = compute_dr(Y, Fs, duration, weight_channels, scale)
    return round_dr(dr), db_peak, db_rms


def compute_dr(Y, Fs, duration=None, weight_channels=False, scale=None):
    """DR (unrounded), peak and RMS (dB) of the samples Y, an array (samples, channels) with full
    scale 1, or with scale, of integer samples whose full scale is scale. See DrMeasure."""
    if Y.ndim == 1:
        Y = Y[:, np.newaxis]
    n, ch = Y.shape
    if n == 0:
        return 0.0, -100, -100

    dr14_log_debug("compute_dr14: Y: Fs: %d ; ch: %d ; shape: %d " % (Fs, ch, n))
    time_a = time.time()

    measure = DrMeasure(ch, Fs)
    bs = measure.block_samples
    full = n // bs
    for i in range(full):
        measure.add_block(Y[i * bs:(i + 1) * bs], scale)
    measure.add_last(Y[full * bs:], scale)
    result = measure.result(weight_channels)

    if duration is not None:
        duration.set_samples(n, Fs)

    dr14_log_info("compute_dr14: Clock: %2.8f" % (time.time() - time_a))
    return result
