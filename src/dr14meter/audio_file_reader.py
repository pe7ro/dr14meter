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

import io
import pathlib
import struct
import subprocess
import sys
import threading
import time
from typing import NamedTuple, Optional

import numpy

from dr14meter.out_messages import print_msg, dr14_log_info
from dr14meter.dr14_global import get_ffmpeg_cmd

try:
    import fcntl
    # Linux: the pipe from ffmpeg holds 1 MB instead of 64 kB (F_SETPIPE_SZ is in fcntl from
    # Python 3.10)
    PIPE_SIZE_FLAG = getattr(fcntl, 'F_SETPIPE_SZ', 1031 if sys.platform.startswith('linux') else None)
except ImportError:
    PIPE_SIZE_FLAG = None
PIPE_SIZE = 1 << 20


WAVE_FORMAT_PCM = 0x0001
WAVE_FORMAT_EXTENSIBLE = 0xFFFE
# the sub-format of a WAVE_FORMAT_EXTENSIBLE header for integer PCM (KSDATAFORMAT_SUBTYPE_PCM)
SUBTYPE_PCM = bytes.fromhex('0100000000001000800000aa00389b71')
# what ffmpeg writes as the RIFF and data sizes when it can't seek back, as on a pipe
UNKNOWN_SIZE = 0xFFFFFFFF

FORMAT_NAMES = {0x0002: 'ADPCM', 0x0003: 'floating-point', 0x0006: 'A-law', 0x0007: 'mu-law'}


class WavFormatError(ValueError):
    """Not a WAV file, or one whose samples aren't integer PCM."""


class WavInfo(NamedTuple):
    channels: int
    rate: int
    sample_width: int           # bytes per sample of one channel
    data_offset: int            # where the first sample starts, in bytes
    data_size: Optional[int]    # bytes of samples, None when the header doesn't say


def read_wav_header(f):
    """Read a RIFF/WAVE header from the binary file object f, up to the first sample.

    Accepts integer PCM with a plain header (format tag 1) or a WAVE_FORMAT_EXTENSIBLE one,
    which ffmpeg writes for more than two channels and the wave module reads only from
    Python 3.12. Other chunks (LIST, fact, bext, JUNK, ...) are skipped.
    """
    head = f.read(12)
    if head[:4] == b'RF64':
        raise WavFormatError('RF64 files (WAV over 4 GB) are not supported')
    if len(head) < 12 or head[:4] != b'RIFF' or head[8:12] != b'WAVE':
        raise WavFormatError('not a WAV file')

    fmt = None
    while True:
        chunk = f.read(8)
        if len(chunk) < 8:
            raise WavFormatError('no data chunk')
        chunk_id, size = chunk[:4], struct.unpack('<I', chunk[4:])[0]
        if chunk_id == b'data':
            if fmt is None:
                raise WavFormatError('the data chunk comes before the fmt chunk')
            return WavInfo(*fmt, f.tell(), None if size == UNKNOWN_SIZE else size)
        # chunks are padded to an even size
        if chunk_id == b'fmt ':
            fmt = parse_fmt_chunk(f.read(size))
            f.seek(size & 1, io.SEEK_CUR)
        else:
            f.seek(size + (size & 1), io.SEEK_CUR)


def parse_fmt_chunk(body):
    """Channels, rate and bytes per sample from the body of a fmt chunk."""
    if len(body) < 16:
        raise WavFormatError('the fmt chunk is too short')
    tag, channels, rate, _, _, bits = struct.unpack('<HHIIHH', body[:16])
    if tag == WAVE_FORMAT_EXTENSIBLE:
        if len(body) < 40:
            raise WavFormatError('the fmt chunk is too short')
        if body[24:40] != SUBTYPE_PCM:
            tag = struct.unpack('<H', body[24:26])[0]
            raise WavFormatError(f'{FORMAT_NAMES.get(tag, "non-PCM")} samples are not supported')
    elif tag != WAVE_FORMAT_PCM:
        raise WavFormatError(f'{FORMAT_NAMES.get(tag, f"format {tag}")} samples are not supported')
    # like the wave module: the container size, not the valid bits, sets the sample width
    width = (bits + 7) // 8
    if not 1 <= width <= 4:
        raise WavFormatError(f'{bits}-bit samples are not supported')
    if channels == 0 or rate == 0:
        raise WavFormatError('the fmt chunk has no channels or no sample rate')
    return channels, rate, width


def frame_range(total_frames, rate, start=None, end=None):
    """The first frame and the number of frames from start to end (seconds)."""
    start_frame = 0 if start is None else max(0, int(round(start * rate)))
    end_frame = total_frames if end is None else min(total_frames, int(round(end * rate)))
    start_frame = min(start_frame, total_frames)
    return start_frame, max(0, end_frame - start_frame)


def pcm_samples(buf, nframes, channels, width, offset=0):
    """Integer samples from little-endian PCM bytes, as an array of shape (nframes, channels),
    and their full scale: the value that is 1 as a float."""
    count = nframes * channels
    if width == 3:
        # into the upper three bytes of an int32, then shifted back down, keeping the sign
        padded = numpy.zeros((count, 4), dtype=numpy.uint8)
        padded[:, 1:] = numpy.frombuffer(buf, dtype=numpy.uint8, count=3 * count,
                                         offset=offset).reshape(count, 3)
        y = padded.view('<i4').reshape(nframes, channels) >> 8
    elif width == 1:
        # 8-bit WAV is unsigned, with silence at 128: -128..127 with full scale 2**7
        y = numpy.frombuffer(buf, dtype=numpy.uint8, count=count,
                             offset=offset).reshape(nframes, channels).astype(numpy.int16) - 128
        return y, 2 ** 7
    else:
        dtype = {2: '<i2', 4: '<i4'}[width]
        y = numpy.frombuffer(buf, dtype=dtype, count=count, offset=offset).reshape(nframes, channels)
    return y, 2 ** (8 * width - 1) + 1


def pcm_to_float(buf, nframes, channels, width, offset=0):
    """Samples from little-endian PCM bytes, as an array of shape (nframes, channels) with full
    scale 1."""
    y, scale = pcm_samples(buf, nframes, channels, width, offset)
    return y / numpy.float32(scale)


def read_output(proc):
    """All of the output of proc, a Popen with stdout and stderr pipes: stdout in a few large
    reads (communicate() reads 32 kB at a time and keeps every piece until the end), stderr in a
    thread, so that a full stderr pipe can't stop ffmpeg."""
    if PIPE_SIZE_FLAG is not None:
        try:
            fcntl.fcntl(proc.stdout.fileno(), PIPE_SIZE_FLAG, PIPE_SIZE)
        except OSError:
            pass
    err = []
    reader = threading.Thread(target=lambda: err.append(proc.stderr.read()))
    reader.start()
    out = proc.stdout.read()
    reader.join()
    return out, err[0]


def set_track(target, info, samples):
    target.channels = info.channels
    target.Fs = info.rate
    target.sample_width = info.sample_width
    target.set_samples(*samples)


class AudioFileReader:
    """Decodes through ffmpeg, which writes 16-bit PCM at 44.1 kHz as WAV to a pipe."""

    def __init__(self):
        self.__ffmpeg_cmd = get_ffmpeg_cmd()

    def get_cmd_options(self, file_name, start=None, end=None):
        opts = ['-nostdin', '-v', 'error']

        # -ss/-to as *input* options (before -i) seek/trim the source file itself,
        # which is what we need to carve a single track out of a cue-sheet image.
        if start is not None:
            opts += ['-ss', f'{start:.6f}']
        if end is not None:
            opts += ['-to', f'{end:.6f}']

        # Resampling every file to 44.1 kHz is a known issue (ROADMAP.md), kept so results stay
        # the same. +bitexact and -map_metadata -1 keep the encoder name and tags out of the header.
        opts += ['-i', str(file_name), '-map_metadata', '-1', '-c:a', 'pcm_s16le', '-ar', '44100',
                 '-fflags', '+bitexact', '-f', 'wav', 'pipe:1']
        return opts

    def read_audio_file_new(self, file_name, target, start=None, end=None):
        file_name = pathlib.Path(file_name)

        time_a = time.time_ns()

        cmd = [self.__ffmpeg_cmd] + self.get_cmd_options(file_name, start, end)
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE)
        except OSError as exc:
            print_msg(f'{file_name.name}: cannot run {self.__ffmpeg_cmd}: {exc}')
            return False
        with proc:
            data, err = read_output(proc)
        if proc.returncode != 0:
            lines = err.decode(errors='replace').strip().splitlines()
            print_msg(f'{file_name.name}: ffmpeg could not decode it'
                      + (f': {lines[-1]}' if lines else f' (exit code {proc.returncode})'))
            return False
        try:
            info = read_wav_header(io.BytesIO(data))
            frame_size = info.channels * info.sample_width
            size = len(data) - info.data_offset
            if info.data_size is not None:
                size = min(size, info.data_size)
            nframes = size // frame_size
            set_track(target, info,
                      pcm_samples(data, nframes, info.channels, info.sample_width, info.data_offset))
        except WavFormatError as exc:
            print_msg(f'{file_name.name}: unexpected output from ffmpeg: {exc}')
            return False

        time_a = time.time_ns() - time_a
        dr14_log_info(f"AudioFileReader.read_audio_file_new: Clock: {time_a / 1000_000_000:2.8f}")

        return True

    def read_wav(self, file_name, target, start=None, end=None):
        file_name = pathlib.Path(file_name)

        time_a = time.time_ns()

        try:
            with open(file_name, 'rb') as f:
                info = read_wav_header(f)
                frame_size = info.channels * info.sample_width
                size = f.seek(0, io.SEEK_END) - info.data_offset
                if info.data_size is not None:
                    size = min(size, info.data_size)
                start_frame, nframes = frame_range(size // frame_size, info.rate, start, end)
                f.seek(info.data_offset + start_frame * frame_size)
                buf = f.read(nframes * frame_size)
            set_track(target, info, pcm_samples(buf, nframes, info.channels, info.sample_width))
        except Exception as exc:
            print_msg(f"{file_name.name}: cannot read the WAV file: {exc}")
            return False

        time_a = time.time_ns() - time_a
        dr14_log_info(f"AudioFileReader.read_wav: Clock: {time_a / 1000_000_000:2.8f}s")

        return True


class WavFileReader(AudioFileReader):

    def read_audio_file_new(self, file_name, target, start=None, end=None):
        return self.read_wav(file_name, target, start, end)
