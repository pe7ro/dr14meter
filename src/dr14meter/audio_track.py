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

import pathlib
import time

import numpy

from dr14meter.audio_file_reader import DecodeError, open_stream, read_all
from dr14meter.out_messages import dr14_log_info, print_msg


class AudioTrack:

    # Attention!!! do not modify the order of this list!!!!
    # It is used for computing the sha1 of the track. New extensions go at the end.
    FORMATS = ['.flac', '.mp3', '.ogg', '.opus', '.mp4',
               '.m4a', '.wav', '.wv', '.ape', '.ac3', '.wma', '.dsf', '.dff', '.oga',
               '.aac', '.mka', '.webm', '.aif', '.aiff', '.aifc', '.caf', '.w64', '.mp2', '.tta',
               '.mpc', '.spx', '.tak',
               '.mkv', '.mov', '.avi', '.m4v', '.wmv', '.mpg', '.mpeg', '.m2ts', '.mts', '.vob',
               '.ogv', '.flv', '.3gp']

    # Video containers: a folder scan takes them only with include_video. Files with other
    # extensions that turn out to hold a video (.mp4, .webm) are skipped after probing them.
    VIDEO_FORMATS = frozenset(['.mkv', '.mov', '.avi', '.m4v', '.wmv', '.mpg', '.mpeg', '.m2ts',
                               '.mts', '.vob', '.ogv', '.flv', '.3gp'])

    @staticmethod
    def is_scanned(path, include_video=False):
        """True if a folder scan or a files list measures the file, judged by its extension."""
        ext = pathlib.Path(path).suffix.lower()
        return ext in AudioTrack.FORMATS and (include_video or ext not in AudioTrack.VIDEO_FORMATS)

    @staticmethod
    def ext_code(path):
        """The extension's number, part of the track's hash in the local database; -1 if it isn't
        a known extension."""
        ext = pathlib.Path(path).suffix.lower()
        return AudioTrack.FORMATS.index(ext) if ext in AudioTrack.FORMATS else -1

    def __init__(self):
        self.set_samples(numpy.array([]), None)
        # e.g. 44100
        self.Fs = 0
        self.channels = 0
        self.sample_width = 0
        self._ext = -1

    def set_samples(self, samples, scale):
        """The decoded samples, an array (frames, channels): integers whose full scale is scale,
        or floats with full scale 1 if scale is None."""
        self.samples = samples
        self.scale = scale
        self._y = None

    @property
    def Y(self):
        """The samples as floats with full scale 1."""
        if self.scale is None:
            return self.samples
        if self._y is None:
            self._y = self.samples / numpy.float32(self.scale)
        return self._y

    def time(self):
        return 1 / self.Fs * self.samples.shape[0]

    def get_file_ext_code(self):
        return self._ext

    def open(self, file_name: pathlib.Path, start=None, end=None):
        """Read the whole file, or, if start/end (seconds) are given, only that
        time range -- used to carve a single track out of a cue-sheet image."""
        file_name = pathlib.Path(file_name)

        self.set_samples(numpy.array([]), None)
        self.Fs = 0
        self.channels = 0

        if not file_name.exists() or file_name.suffix.lower() not in AudioTrack.FORMATS:
            return False

        time_a = time.time_ns()
        try:
            with open_stream(file_name, start, end) as stream:
                samples = read_all(stream)
        except DecodeError as exc:
            print_msg(f'{file_name.name}: {exc}')
            return False
        self.channels, self.Fs, self.sample_width = stream.channels, stream.rate, stream.sample_width
        self.set_samples(samples, stream.scale)
        self._ext = AudioTrack.ext_code(file_name)
        dr14_log_info(f"AudioTrack.open: Clock: {(time.time_ns() - time_a) / 1e9:2.8f}s")
        return True


class StructDuration:

    def __init__(self):
        self.tm_min = 0
        self.tm_sec = 0

    def set_samples(self, samples, Fs):
        self.tm_min, self.tm_sec = divmod(int(samples * (1.0 / Fs)), 60)

    def to_str(self):
        return str(self.tm_min) + ":%02d" % int(self.tm_sec)
