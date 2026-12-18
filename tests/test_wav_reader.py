# SPDX-License-Identifier: GPL-3.0-or-later
"""The WAV header parser, WAV files and decoding through ffmpeg's pipe."""

import io
import math
import struct
import subprocess
import sys
import tempfile

import numpy
import pytest

from dr14meter.audio_file_reader import (AudioFileReader, WavFormatError, WavInfo, pcm_to_float,
                                         read_output, read_wav_header)
from dr14meter.audio_track import AudioTrack
from dr14meter.compute_dr14 import compute_dr14
from helpers import RATE, SPIKE, TRACKS, requires_ffmpeg, spiky_sine, to_flac, write_wav

PCM = bytes.fromhex('0100000000001000800000aa00389b71')
FLOAT = bytes.fromhex('0300000000001000800000aa00389b71')
UNKNOWN = 0xFFFFFFFF


def chunk(chunk_id, payload, size=None):
    pad = b'\0' * (len(payload) % 2)
    return chunk_id + struct.pack('<I', len(payload) if size is None else size) + payload + pad


def fmt(channels=2, bits=16, tag=1, subformat=None):
    align = channels * bits // 8
    body = struct.pack('<HHIIHH', 0xFFFE if subformat else tag, channels, RATE, RATE * align, align, bits)
    if subformat:
        body += struct.pack('<HHI', 22, bits, 0) + subformat
    return chunk(b'fmt ', body)


def riff(*chunks, size=None):
    body = b'WAVE' + b''.join(chunks)
    return b'RIFF' + struct.pack('<I', len(body) if size is None else size) + body


def header(data):
    return read_wav_header(io.BytesIO(data))


SAMPLES = struct.pack('<8h', 0, 1, -1, 32767, -32768, 100, -100, 7)  # 4 stereo frames


def test_plain_pcm():
    data = riff(fmt(), chunk(b'data', SAMPLES))
    assert header(data) == WavInfo(2, RATE, 2, len(data) - len(SAMPLES), len(SAMPLES))


def test_extensible_pcm():
    data = riff(fmt(channels=6, bits=24, subformat=PCM), chunk(b'data', bytes(18)))
    assert header(data) == WavInfo(6, RATE, 3, len(data) - 18, 18)


def test_other_chunks_are_skipped():
    # an odd-sized chunk is followed by a pad byte that its size doesn't count
    data = riff(chunk(b'JUNK', b'abc'), fmt(), chunk(b'LIST', b'INFOISFT\x05\0\0\0ffmpe\0'),
                chunk(b'data', SAMPLES))
    assert header(data).data_offset == len(data) - len(SAMPLES)


def test_sizes_unknown_as_on_a_pipe():
    data = riff(fmt(), chunk(b'data', SAMPLES, size=UNKNOWN), size=UNKNOWN)
    info = header(data)
    assert info.data_size is None and info.data_offset == len(data) - len(SAMPLES)


@pytest.mark.parametrize('data, message', [
    (riff(fmt(bits=32, tag=3), chunk(b'data', SAMPLES)), 'floating-point samples are not supported'),
    (riff(fmt(bits=32, subformat=FLOAT), chunk(b'data', SAMPLES)), 'floating-point samples'),
    (riff(fmt(bits=4, tag=2), chunk(b'data', SAMPLES)), 'ADPCM samples'),
    (riff(fmt(bits=64), chunk(b'data', SAMPLES)), '64-bit samples are not supported'),
    (b'RF64' + bytes(40), 'RF64'),
    (b'fLaC' + bytes(40), 'not a WAV file'),
    (riff(fmt()), 'no data chunk'),
    (riff(chunk(b'data', SAMPLES), fmt()), 'before the fmt chunk'),
])
def test_refused(data, message):
    with pytest.raises(WavFormatError, match=message):
        header(data)


def test_24_bit_samples():
    values = [-2 ** 23, -1, 0, 1, 2 ** 23 - 1, 12345]
    raw = b''.join(v.to_bytes(3, 'little', signed=True) for v in values)
    y = pcm_to_float(raw, 3, 2, 3)
    numpy.testing.assert_array_equal(y, numpy.array(values).reshape(3, 2) / numpy.float32(2 ** 23 + 1))


@pytest.mark.parametrize('channels', [1, 2, 6])
def test_extensible_wav_reads_like_plain(tmp_path, channels):
    # extensible headers failed on Python 3.9-3.11, where the wave module doesn't know them
    y = spiky_sine(0.1, channels)
    plain = AudioTrack()
    extensible = AudioTrack()
    assert plain.open(write_wav(tmp_path / 'plain.wav', y))
    assert extensible.open(write_wav(tmp_path / 'ext.wav', y, extensible=True))
    assert extensible.channels == channels and extensible.Fs == RATE and extensible.sample_width == 2
    numpy.testing.assert_array_equal(plain.Y, extensible.Y)


@pytest.mark.parametrize('extensible', [False, True])
@pytest.mark.parametrize('title, amplitude, expected_dr', TRACKS)
def test_24_bit_wav(tmp_path, title, amplitude, expected_dr, extensible):
    track = AudioTrack()
    assert track.open(write_wav(tmp_path / 't.wav', spiky_sine(amplitude), 3, extensible))
    assert track.sample_width == 3 and track.Y.shape == (len(spiky_sine(amplitude)), 2)
    dr, peak, rms = compute_dr14(track.Y, track.Fs)
    assert dr == expected_dr
    assert peak == pytest.approx(20 * math.log10(SPIKE), abs=0.01)


def test_8_bit_wav_is_unsigned(tmp_path):
    # 128 is silence; 0 is full scale negative, 255 one step below full scale positive
    path = tmp_path / 'u8.wav'
    path.write_bytes(riff(fmt(channels=1, bits=8), chunk(b'data', bytes([0, 64, 128, 192, 255]))))
    track = AudioTrack()
    assert track.open(path)
    assert track.sample_width == 1
    numpy.testing.assert_array_equal(track.Y[:, 0], [-1.0, -0.5, 0.0, 0.5, 127 / 128])


@pytest.mark.parametrize('title, amplitude, expected_dr', TRACKS)
def test_8_bit_wav(tmp_path, title, amplitude, expected_dr):
    y = spiky_sine(amplitude)
    data = (numpy.round(y * 127) + 128).astype(numpy.uint8).tobytes()
    path = tmp_path / 'u8.wav'
    path.write_bytes(riff(fmt(bits=8), chunk(b'data', data)))
    track = AudioTrack()
    assert track.open(path)
    dr, peak, rms = compute_dr14(track.samples, track.Fs, scale=track.scale)
    assert dr == expected_dr
    # the spikes, rounded to 8 bits: 102/128
    assert peak == pytest.approx(20 * math.log10(102 / 128), abs=0.01)


def test_wav_with_short_data_reads_what_is_there(tmp_path):
    # a data size larger than the file, as in a file cut off while it was written
    path = tmp_path / 'cut.wav'
    path.write_bytes(riff(fmt(), chunk(b'data', SAMPLES, size=1000)))
    track = AudioTrack()
    assert track.open(path)
    assert track.Y.shape == (4, 2)


def test_float_wav_fails_alone(tmp_path):
    path = tmp_path / 'float.wav'
    path.write_bytes(riff(fmt(bits=32, tag=3), chunk(b'data', SAMPLES)))
    assert not AudioTrack().open(path)


@requires_ffmpeg
def test_decoding_needs_no_temp_files(tmp_path, monkeypatch):
    flac = to_flac(write_wav(tmp_path / 't.wav', spiky_sine(0.1, 6)), tmp_path / 't.flac')
    # any temporary file now fails: the temp dir doesn't exist
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'missing'))
    track = AudioTrack()
    assert track.open(flac)
    assert track.Y.shape == (len(spiky_sine(0.1)), 6)


def test_missing_ffmpeg_fails_the_file(tmp_path):
    reader = AudioFileReader()
    reader._AudioFileReader__ffmpeg_cmd = str(tmp_path / 'no-ffmpeg')
    assert not reader.read_audio_file_new(tmp_path / 'x.flac', AudioTrack())


@requires_ffmpeg
def test_undecodable_file_fails_alone(tmp_path):
    path = tmp_path / 'garbage.flac'
    path.write_bytes(numpy.random.default_rng(0).bytes(50000))
    assert not AudioTrack().open(path)


def test_read_output_with_much_on_stderr():
    # more than a pipe holds on stderr before any stdout: a reader that only read stdout would
    # wait for ffmpeg, and ffmpeg for it
    code = "import sys; sys.stderr.write('e' * 300000); sys.stderr.flush(); sys.stdout.buffer.write(b'x' * 3000000)"
    proc = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with proc:
        out, err = read_output(proc)
    assert proc.returncode == 0
    assert out == b'x' * 3000000 and err == b'e' * 300000
