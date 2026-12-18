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


import numpy
import hashlib


def dr_rms(y):
    n = y.shape
    return numpy.sqrt(2.0 * numpy.sum(y**2.0, 0) / float(n[0]))


def u_rms(y):
    n = y.shape
    return numpy.sqrt(numpy.sum(y**2.0, 0) / float(n[0]))


def decibel_u(y, ref):
    return 20.0 * numpy.log10(y / ref)


def decibel_p(y, ref):
    return 10.0 * numpy.log10(y / ref)


def audio_min():
    return 1.0 / (2.0**24)


def audio_min16():
    return 1.0 / (2.0**16)


def max_dynamic(bit):
    return 20.0 * numpy.log10(2.0**bit)


def normalize(y, ml=1.0):
    m = numpy.max(numpy.abs(y))
    return ml * (y * (1.0 / m))

# compute the sha1 fingerprint of the track
# Do not modify this function !!

# tracks of more frames than this are hashed from every 100th frame
SHA1_ALL_FRAMES = 44100 * 2


def sha1_track_v1(y, ext_code=0, scale=None):
    """The track's hash in the local database: of the samples as floats, every 100th frame of
    tracks over 2 s at 44.1 kHz (88200 frames). With scale, y holds integer samples, hashed as
    y / float32(scale)."""
    if y.shape[0] > SHA1_ALL_FRAMES:
        y = y[::100, :]
    if scale is not None:
        y = y / numpy.float32(scale)
    return hashlib.sha1(y + ext_code).hexdigest()


class Sha1Frames:
    """sha1_track_v1() of a track given block by block (floats with full scale 1), keeping only
    the frames the hash needs."""

    def __init__(self):
        self.every_100th = []
        self.all_frames = []
        self.n = 0

    def add(self, y):
        self.every_100th.append(numpy.array(y[(-self.n) % 100::100]))
        if self.all_frames is not None:
            self.all_frames.append(numpy.array(y))
        self.n += len(y)
        if self.n > SHA1_ALL_FRAMES:
            self.all_frames = None

    def hexdigest(self, ext_code=0):
        parts = self.all_frames if self.all_frames is not None else self.every_100th
        if not parts:
            return sha1_track_v1(numpy.zeros((0, 1), dtype=numpy.float32), ext_code)
        y = numpy.concatenate(parts)
        return hashlib.sha1(y + ext_code).hexdigest()
