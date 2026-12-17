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
import numpy
from dr14meter.audio_file_reader import WavFileReader, AudioFileReader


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

    def __init__(self):
        self.set_samples(numpy.array([]), 1)
        # e.g. 44100
        self.Fs = 0
        self.channels = 0
        self.sample_width = 0
        self._ext = -1

    def set_samples(self, samples, scale):
        """The decoded samples, an array (frames, channels) of integers whose full scale is
        scale."""
        self.samples = samples
        self.scale = scale
        self._y = None

    @property
    def Y(self):
        """The samples as floats with full scale 1, converted on first use: measuring the DR
        works on the integers and doesn't need them."""
        if self._y is None:
            self._y = self.samples / numpy.float32(self.scale)
        return self._y

    def time(self):
        return 1 / self.Fs * self.samples.shape[0]

    def get_file_ext_code(self):
        return self._ext

    def read_track_new(self, file_name, target, start=None, end=None):
        ext = file_name.suffix.lower()

        if ext not in AudioTrack.FORMATS:
            return False

        if ext == '.wav':
            af = WavFileReader()
        else:
            af = AudioFileReader()

        self._ext = AudioTrack.FORMATS.index(ext)
        ret_f = af.read_audio_file_new(file_name, target, start, end)
        return ret_f

    def open(self, file_name: pathlib.Path, start=None, end=None):
        """Read the whole file, or, if start/end (seconds) are given, only that
        time range -- used to carve a single track out of a cue-sheet image."""
        file_name = pathlib.Path(file_name)

        self.set_samples(numpy.array([]), 1)
        self.Fs = 0
        self.channels = 0

        if not file_name.exists():
            return False

        return self.read_track_new(file_name, self, start, end)


class StructDuration:

    def __init__(self):
        self.tm_min = 0
        self.tm_sec = 0

    def set_samples(self, samples, Fs):
        self.tm_min, self.tm_sec = divmod(int(samples * (1.0 / Fs)), 60)

    def to_str(self):
        return str(self.tm_min) + ":%02d" % int(self.tm_sec)
