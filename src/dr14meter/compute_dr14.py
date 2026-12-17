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

BLOCK_SECONDS = 3
LOUDEST_SHARE = 0.2


def sums_and_peaks(y, scale=None):
    """Sums of squares (float64) and peaks of each channel of y, an array (blocks, samples,
    channels). One channel at a time, so each reduction runs along the samples.

    With scale, y holds 8- or 16-bit integer samples whose full scale is scale: the sums are
    summed exactly as integers, and the peaks are the float32 values that y / float32(scale)
    would give, so no float copy of the samples is needed."""
    sum_sq = np.empty((y.shape[0], y.shape[2]))
    peaks = np.empty((y.shape[0], y.shape[2]))
    for c in range(y.shape[2]):
        x = y[:, :, c]
        if scale is None:
            sum_sq[:, c] = np.einsum('ij,ij->i', x, x, dtype=np.float64)
            peaks[:, c] = np.maximum(x.max(axis=1), -x.min(axis=1))
        else:
            # below 2**53, so exact as float64, for blocks of up to 8 million 16-bit samples
            sum_sq[:, c] = np.einsum('ij,ij->i', x, x, dtype=np.int64) / float(scale) ** 2
            peak = np.maximum(x.max(axis=1).astype(np.int64), -x.min(axis=1).astype(np.int64))
            peaks[:, c] = peak.astype(np.float32) / np.float32(scale)
    return sum_sq, peaks


def round_dr(dr):
    """The integer DR shown for a track or an album: the nearest integer, halves rounded up
    (6.5 is DR7; Python's round() would take it to the even 6)."""
    return int(math.floor(dr + 0.5))


def compute_dr14(Y, Fs, duration=None, weight_channels=False, scale=None):
    """compute_dr() with the DR rounded."""
    dr, db_peak, db_rms = compute_dr(Y, Fs, duration, weight_channels, scale)
    return round_dr(dr), db_peak, db_rms


def compute_dr(Y, Fs, duration=None, weight_channels=False, scale=None):
    """DR (unrounded), peak and RMS (dB) of the samples Y, an array (samples, channels) with full
    scale 1, or with scale, of integer samples whose full scale is scale.

    Each channel is cut into blocks of 3 s; a channel's DR is the ratio of its second-highest
    block peak to the RMS of its loudest 20 % of blocks, at least 0. The track's DR is the mean
    of the channels' DR. With weight_channels, a track with more than two channels weights each
    channel's DR by the channel's power in those loudest blocks instead.
    """
    if Y.ndim == 1:
        Y = Y[:, np.newaxis]
    if scale is not None and Y.dtype.itemsize > 2:
        # the integer sums of 24- and 32-bit samples could overflow
        Y, scale = Y / np.float32(scale), None
    n, ch = Y.shape
    if n == 0:
        return 0.0, -100, -100

    dr14_log_debug("compute_dr14: Y: Fs: %d ; ch: %d ; shape: %d " % (Fs, ch, n))
    time_a = time.time()

    # at 44.1 kHz a block has 132480 samples (3 * 44160), as the DR specification gives it
    block_samples = BLOCK_SECONDS * (Fs + (60 if Fs == 44100 else 0))
    full = n // block_samples
    seg_cnt = full + 1

    rms = np.zeros((seg_cnt, ch))
    peaks = np.zeros((seg_cnt, ch))
    sum_sq = np.zeros((seg_cnt, ch))
    if full:
        sum_sq[:full], peaks[:full] = sums_and_peaks(Y[:full * block_samples].reshape(full, block_samples, ch),
                                                     scale)
        rms[:full] = np.sqrt(2.0 * sum_sq[:full] / block_samples)

    # the last, partial block leaves out the track's last sample
    rest = Y[full * block_samples:n - 1]
    if len(rest):
        sum_sq[full], peaks[full] = (x[0] for x in sums_and_peaks(rest[np.newaxis], scale))
        rms[full] = np.sqrt(2.0 * sum_sq[full] / len(rest))
    total_sq = sum_sq.sum(axis=0)
    if full * block_samples < n:
        total_sq += np.square(Y[n - 1], dtype=np.float64) / (1.0 if scale is None else float(scale) ** 2)

    peaks = np.sort(peaks, 0)
    rms = np.sort(rms, 0)

    n_blk = max(1, int(seg_cnt * LOUDEST_SHARE))
    rms_sum = np.sum(rms[seg_cnt - n_blk:] ** 2, 0)

    with np.errstate(divide='ignore', invalid='ignore'):
        ch_dr14 = -20.0 * np.log10(np.sqrt(rms_sum / n_blk) / peaks[seg_cnt - 2, :])
    err_i = np.logical_or(rms_sum < audio_min(), ~(np.abs(ch_dr14) <= max_dynamic(24)))
    ch_dr14[err_i] = 0.0
    # a loud block's RMS (scaled by sqrt(2)) above the peak, as in clipped audio, is DR 0
    ch_dr14 = np.maximum(ch_dr14, 0.0)

    if weight_channels and ch > 2 and rms_sum.sum() > 0:
        dr = float(np.sum(ch_dr14 * rms_sum) / np.sum(rms_sum))
    else:
        dr = float(np.mean(ch_dr14))

    db_peak = decibel_u(np.max(peaks), 1.0)
    db_rms = decibel_u(np.mean(np.sqrt(2.0 * total_sq / n)), 1.0)

    if duration is not None:
        duration.set_samples(n, Fs)

    time_b = time.time()
    dr14_log_info("compute_dr14: Clock: %2.8f" % (time_b - time_a))

    return dr, db_peak, db_rms
