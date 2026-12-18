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
from typing import NamedTuple, Optional

import numpy

from dr14meter.dr14_global import get_ffmpeg_cmd
from dr14meter.loudness import Ebur128Log

try:
    import fcntl
    # Linux: the pipe from ffmpeg holds 1 MB instead of 64 kB (F_SETPIPE_SZ is in fcntl from
    # Python 3.10)
    PIPE_SIZE_FLAG = getattr(fcntl, 'F_SETPIPE_SZ', 1031 if sys.platform.startswith('linux') else None)
except ImportError:
    PIPE_SIZE_FLAG = None
PIPE_SIZE = 1 << 20


WAVE_FORMAT_PCM = 0x0001
WAVE_FORMAT_IEEE_FLOAT = 0x0003
WAVE_FORMAT_EXTENSIBLE = 0xFFFE
# the sub-formats of a WAVE_FORMAT_EXTENSIBLE header for integer PCM and floating-point samples
# (KSDATAFORMAT_SUBTYPE_PCM, KSDATAFORMAT_SUBTYPE_IEEE_FLOAT)
SUBTYPE_PCM = bytes.fromhex('0100000000001000800000aa00389b71')
SUBTYPE_FLOAT = bytes.fromhex('0300000000001000800000aa00389b71')
# what ffmpeg writes as the RIFF and data sizes when it can't seek back, as on a pipe
UNKNOWN_SIZE = 0xFFFFFFFF

FORMAT_NAMES = {0x0002: 'ADPCM', 0x0006: 'A-law', 0x0007: 'mu-law'}


class DecodeError(Exception):
    """A file that can't be read or decoded; the message says why."""


class WavFormatError(ValueError):
    """Not a WAV file, or a broken one."""


class WavUnsupported(WavFormatError):
    """A WAV file whose samples read_wav_header() doesn't read (RF64, ADPCM, A-law, ...); ffmpeg
    decodes most of them."""


class WavInfo(NamedTuple):
    channels: int
    rate: int
    sample_width: int           # bytes per sample of one channel
    data_offset: int            # where the first sample starts, in bytes
    data_size: Optional[int]    # bytes of samples, None when the header doesn't say
    is_float: bool = False      # floating-point samples, not integers


def skip(f, size):
    """Skip size bytes of f, which may be a pipe."""
    if f.seekable():
        f.seek(size, io.SEEK_CUR)
    else:
        while size > 0:
            data = f.read(min(size, 1 << 16))
            if not data:
                break
            size -= len(data)


def read_wav_header(f):
    """Read a RIFF/WAVE header from the binary file object f, up to the first sample.

    Accepts integer PCM and 32- or 64-bit floating-point samples, with a plain header or a
    WAVE_FORMAT_EXTENSIBLE one, which ffmpeg writes for more than two channels and the wave
    module reads only from Python 3.12. Other chunks (LIST, fact, bext, JUNK, ...) are skipped.
    f may be a pipe.
    """
    head = f.read(12)
    if head[:4] == b'RF64':
        raise WavUnsupported('RF64 files (WAV over 4 GB) are not supported')
    if len(head) < 12 or head[:4] != b'RIFF' or head[8:12] != b'WAVE':
        raise WavFormatError('not a WAV file')

    offset = 12
    fmt = None
    while True:
        chunk = f.read(8)
        if len(chunk) < 8:
            raise WavFormatError('no data chunk')
        offset += 8
        chunk_id, size = chunk[:4], struct.unpack('<I', chunk[4:])[0]
        if chunk_id == b'data':
            if fmt is None:
                raise WavFormatError('the data chunk comes before the fmt chunk')
            channels, rate, width, is_float = fmt
            return WavInfo(channels, rate, width, offset, None if size == UNKNOWN_SIZE else size, is_float)
        # chunks are padded to an even size
        if chunk_id == b'fmt ':
            fmt = parse_fmt_chunk(f.read(size))
            skip(f, size & 1)
        else:
            skip(f, size + (size & 1))
        offset += size + (size & 1)


def parse_fmt_chunk(body):
    """Channels, rate, bytes per sample and whether the samples are floating-point, from the
    body of a fmt chunk."""
    if len(body) < 16:
        raise WavFormatError('the fmt chunk is too short')
    tag, channels, rate, _, _, bits = struct.unpack('<HHIIHH', body[:16])
    if tag == WAVE_FORMAT_EXTENSIBLE:
        if len(body) < 40:
            raise WavFormatError('the fmt chunk is too short')
        subformat = body[24:40]
        tag = struct.unpack('<H', subformat[:2])[0]
        if subformat not in (SUBTYPE_PCM, SUBTYPE_FLOAT):
            raise WavUnsupported(f'{FORMAT_NAMES.get(tag, "non-PCM")} samples are not supported')
    if tag not in (WAVE_FORMAT_PCM, WAVE_FORMAT_IEEE_FLOAT):
        raise WavUnsupported(f'{FORMAT_NAMES.get(tag, f"format {tag}")} samples are not supported')
    is_float = tag == WAVE_FORMAT_IEEE_FLOAT
    # like the wave module: the container size, not the valid bits, sets the sample width
    width = (bits + 7) // 8
    if width not in ((4, 8) if is_float else (1, 2, 3, 4)):
        raise WavUnsupported(f'{bits}-bit {"floating-point " if is_float else ""}samples are not supported')
    if channels == 0 or rate == 0:
        raise WavFormatError('the fmt chunk has no channels or no sample rate')
    return channels, rate, width, is_float


def frame_range(total_frames, rate, start=None, end=None):
    """The first frame and the number of frames from start to end (seconds)."""
    start_frame = 0 if start is None else max(0, int(round(start * rate)))
    end_frame = total_frames if end is None else min(total_frames, int(round(end * rate)))
    start_frame = min(start_frame, total_frames)
    return start_frame, max(0, end_frame - start_frame)


def pcm_samples(buf, nframes, channels, width, offset=0, is_float=False):
    """Samples from little-endian PCM bytes, as an array of shape (nframes, channels), and their
    full scale: the value that is 1 as a float, None for floating-point samples."""
    count = nframes * channels
    if is_float:
        dtype = {4: '<f4', 8: '<f8'}[width]
        return numpy.frombuffer(buf, dtype=dtype, count=count, offset=offset).reshape(nframes, channels), None
    if width == 3:
        # into the upper three bytes of an int32, then shifted back down, keeping the sign
        padded = numpy.zeros((count, 4), dtype=numpy.uint8)
        padded[:, 1:] = numpy.frombuffer(buf, dtype=numpy.uint8, count=3 * count,
                                         offset=offset).reshape(count, 3)
        y = padded.view('<i4').reshape(nframes, channels) >> 8
    elif width == 1:
        # 8-bit WAV is unsigned, with silence at 128: -128..127
        y = numpy.frombuffer(buf, dtype=numpy.uint8, count=count,
                             offset=offset).reshape(nframes, channels).astype(numpy.int16) - 128
    else:
        dtype = {2: '<i2', 4: '<i4'}[width]
        y = numpy.frombuffer(buf, dtype=dtype, count=count, offset=offset).reshape(nframes, channels)
    return y, 2 ** (8 * width - 1)


def pcm_to_float(buf, nframes, channels, width, offset=0, is_float=False):
    """Samples from little-endian PCM bytes, as an array of shape (nframes, channels) with full
    scale 1."""
    y, scale = pcm_samples(buf, nframes, channels, width, offset, is_float)
    return y if scale is None else y / numpy.float32(scale)


class PcmStream:
    """The decoded samples of a file, read a number of frames at a time, so a track is measured
    without holding all of it.

    channels and rate are the file's own, scale is the full scale of the samples read() returns
    (None: floating point with full scale 1). Use it in a with statement; at the end of a
    successful one the stream checks that the whole file was decoded and raises DecodeError if
    not."""

    channels = 0
    rate = 0
    sample_width = 0
    scale = None

    def read(self, nframes):
        """Up to nframes frames, as an array (frames, channels); fewer only at the end."""
        raise NotImplementedError

    def close(self):
        pass

    def abort(self):
        self.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.close()
        else:
            self.abort()


class WavFileStream(PcmStream):
    """A WAV file of integer or floating-point PCM, read directly, from start to end (seconds)."""

    def __init__(self, path, start=None, end=None):
        self._f = open(path, 'rb')
        try:
            info = read_wav_header(self._f)
            self._frame_size = info.channels * info.sample_width
            size = self._f.seek(0, io.SEEK_END) - info.data_offset
            if info.data_size is not None:
                size = min(size, info.data_size)
            start_frame, self._left = frame_range(max(0, size) // self._frame_size, info.rate, start, end)
            self._f.seek(info.data_offset + start_frame * self._frame_size)
        except BaseException:
            self._f.close()
            raise
        self._info = info
        self.channels, self.rate, self.sample_width = info.channels, info.rate, info.sample_width
        self.scale = None if info.is_float else 2 ** (8 * info.sample_width - 1)

    def read(self, nframes):
        buf = self._f.read(min(nframes, self._left) * self._frame_size)
        nframes = len(buf) // self._frame_size
        self._left = self._left - nframes if nframes else 0
        return pcm_samples(buf, nframes, self.channels, self.sample_width, is_float=self._info.is_float)[0]

    def close(self):
        self._f.close()


def ffmpeg_options(file_name, start=None, end=None, loudness=False):
    """ffmpeg's arguments for decoding file_name, from start to end (seconds), to 32-bit
    floating-point samples at the file's own rate, as WAV on its standard output. With loudness
    the ebur128 filter measures the loudness on the way, logging it every 100 ms and in a
    summary at the end (at -v info, so ffmpeg's other information comes along)."""
    opts = ['-nostdin', '-hide_banner', '-nostats', '-v', 'info'] if loudness else ['-nostdin', '-v', 'error']

    # -ss/-to as *input* options (before -i) seek/trim the source file itself,
    # which is what we need to carve a single track out of a cue-sheet image.
    if start is not None:
        opts += ['-ss', f'{start:.6f}']
    if end is not None:
        opts += ['-to', f'{end:.6f}']

    # floating point, so samples of lossy files above full scale aren't clipped. +bitexact and
    # -map_metadata -1 keep the encoder name and tags out of the header.
    opts += ['-i', str(file_name), '-map_metadata', '-1']
    if loudness:
        # it passes the samples through unchanged
        opts += ['-af', 'ebur128=framelog=info']
    opts += ['-c:a', 'pcm_f32le', '-fflags', '+bitexact', '-f', 'wav', 'pipe:1']
    return opts


class FfmpegStream(PcmStream):
    """The floating-point samples a decoder writes as WAV to its standard output: ffmpeg, run as
    cmd (a list), with ffmpeg_options(). Its error output is read in a thread, so a full stderr
    pipe can't stop it; with loudness, the ebur128 filter's lines in it are collected, and
    self.loudness is a TrackLoudness after a successful close()."""

    def __init__(self, cmd, loudness=False):
        self._cmd = cmd[0]
        self._ebur128 = Ebur128Log() if loudness else None
        self.loudness = None
        try:
            self._proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE)
        except OSError as exc:
            raise DecodeError(f'cannot run {self._cmd}: {exc}') from None
        if PIPE_SIZE_FLAG is not None:
            try:
                fcntl.fcntl(self._proc.stdout.fileno(), PIPE_SIZE_FLAG, PIPE_SIZE)
            except OSError:
                pass
        self._err = []
        self._reader = threading.Thread(target=self._read_stderr)
        self._reader.start()
        self._eof = False
        try:
            info = read_wav_header(self._proc.stdout)
            if not (info.is_float and info.sample_width == 4):
                raise WavFormatError(f'{8 * info.sample_width}-bit samples instead of 32-bit floats')
        except WavFormatError as exc:
            # ffmpeg failed before writing a header, or wrote something unexpected
            self._eof = True
            self._wait()
            raise DecodeError(self._failure() or f'unexpected output from {self._cmd}: {exc}') from None
        self.channels, self.rate, self.sample_width = info.channels, info.rate, info.sample_width
        self._frame_size = 4 * info.channels

    def read(self, nframes):
        buf = bytearray(nframes * self._frame_size)
        view = memoryview(buf)
        got = 0
        while got < len(buf):
            k = self._proc.stdout.readinto(view[got:])
            if not k:
                self._eof = True
                break
            got += k
        view.release()
        nframes = got // self._frame_size
        return numpy.frombuffer(buf, dtype='<f4', count=nframes * self.channels).reshape(nframes, self.channels)

    def _read_stderr(self):
        """Keep the lines of ffmpeg's error output that aren't the ebur128 filter's."""
        for raw in self._proc.stderr:
            line = raw.decode(errors='replace').rstrip('\r\n')
            if self._ebur128 is None or not self._ebur128.add_line(line):
                self._err.append(line)

    def _wait(self):
        """Close the pipe and wait for ffmpeg; killed first if its output wasn't read to the end."""
        if not self._eof:
            self._proc.kill()
        self._proc.stdout.close()
        self._proc.wait()
        self._reader.join()
        self._proc.stderr.close()

    def _failure(self):
        """What went wrong, if ffmpeg failed."""
        if self._proc.returncode == 0:
            return None
        lines = [line for line in self._err if line.strip()]
        return f'{self._cmd} could not decode it' + (f': {lines[-1]}' if lines else
                                                     f' (exit code {self._proc.returncode})')

    def close(self):
        if not self._eof:
            # the caller stopped early: whatever is left doesn't matter
            self.abort()
            return
        self._wait()
        failure = self._failure()
        if failure:
            raise DecodeError(failure)
        if self._ebur128 is not None:
            self.loudness = self._ebur128.result()

    def abort(self):
        self._eof = self._eof or self._proc.poll() is not None
        self._wait()


def open_stream(file_name, start=None, end=None, loudness=False):
    """A PcmStream of the file, or of the part from start to end (seconds). WAV files are read
    directly, unless they hold samples only ffmpeg reads (RF64, ADPCM, ...); every other file
    is decoded by ffmpeg. With loudness every file goes through ffmpeg, which measures it on the
    way: the stream's loudness (a TrackLoudness) after it closed. Raises DecodeError."""
    file_name = pathlib.Path(file_name)
    if file_name.suffix.lower() == '.wav' and not loudness:
        try:
            return WavFileStream(file_name, start, end)
        except WavUnsupported:
            pass
        except (OSError, WavFormatError) as exc:
            raise DecodeError(f'cannot read the WAV file: {exc}') from None
    return FfmpegStream([get_ffmpeg_cmd()] + ffmpeg_options(file_name, start, end, loudness), loudness)


def read_all(stream, chunk_frames=1 << 20):
    """All of a stream's samples, an array (frames, channels)."""
    parts = []
    while True:
        y = stream.read(chunk_frames)
        parts.append(y)
        if len(y) < chunk_frames:
            break
    return parts[0] if len(parts) == 1 else numpy.concatenate(parts)
