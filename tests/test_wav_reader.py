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

from dr14meter import audio_file_reader
from dr14meter.audio_file_reader import (DecodeError, FfmpegStream, WavFormatError, WavInfo, WavUnsupported,
                                         open_stream, pcm_to_float, read_all, read_wav_header)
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


@pytest.mark.parametrize('bits', [32, 64])
@pytest.mark.parametrize('subformat', [None, FLOAT])
def test_floating_point(bits, subformat):
    data = riff(fmt(bits=bits, tag=3, subformat=subformat), chunk(b'data', SAMPLES))
    assert header(data) == WavInfo(2, RATE, bits // 8, len(data) - len(SAMPLES), len(SAMPLES), True)


# what ffmpeg can decode goes to ffmpeg (WavUnsupported), the rest is an error of the file
@pytest.mark.parametrize('data, message, unsupported', [
    (riff(fmt(bits=16, tag=3), chunk(b'data', SAMPLES)), '16-bit floating-point samples are not supported', True),
    (riff(fmt(bits=4, tag=2), chunk(b'data', SAMPLES)), 'ADPCM samples', True),
    (riff(fmt(bits=64), chunk(b'data', SAMPLES)), '64-bit samples are not supported', True),
    (b'RF64' + bytes(40), 'RF64', True),
    (b'fLaC' + bytes(40), 'not a WAV file', False),
    (riff(fmt()), 'no data chunk', False),
    (riff(chunk(b'data', SAMPLES), fmt()), 'before the fmt chunk', False),
])
def test_refused(data, message, unsupported):
    with pytest.raises(WavFormatError, match=message) as exc:
        header(data)
    assert isinstance(exc.value, WavUnsupported) == unsupported


def test_header_from_a_pipe():
    # ffmpeg's output can't seek: chunks before the data are skipped by reading them
    data = riff(chunk(b'JUNK', b'abc'), fmt(), chunk(b'data', SAMPLES, size=UNKNOWN), size=UNKNOWN)

    class Pipe(io.BytesIO):
        def seekable(self):
            return False

        def seek(self, *args):
            raise io.UnsupportedOperation('seek')

    f = Pipe(data)
    assert read_wav_header(f) == WavInfo(2, RATE, 2, len(data) - len(SAMPLES), None)
    assert f.read() == SAMPLES


def test_24_bit_samples():
    values = [-2 ** 23, -1, 0, 1, 2 ** 23 - 1, 12345]
    raw = b''.join(v.to_bytes(3, 'little', signed=True) for v in values)
    y = pcm_to_float(raw, 3, 2, 3)
    numpy.testing.assert_array_equal(y, numpy.array(values).reshape(3, 2) / numpy.float32(2 ** 23))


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


@pytest.mark.parametrize('channels', [2, 6])
@pytest.mark.parametrize('bits', [32, 64])
def test_float_wav_reads_like_integer(tmp_path, channels, bits):
    # read directly, without ffmpeg
    y = spiky_sine(0.1, channels)
    pcm = AudioTrack()
    assert pcm.open(write_wav(tmp_path / 'pcm.wav', y))
    path = tmp_path / 'float.wav'
    path.write_bytes(riff(fmt(channels, bits, tag=3, subformat=FLOAT if channels > 2 else None),
                          chunk(b'data', pcm.Y.astype(f'<f{bits // 8}').tobytes())))
    track = AudioTrack()
    assert track.open(path)
    assert track.scale is None and track.sample_width == bits // 8
    numpy.testing.assert_array_equal(track.Y, pcm.Y)


@requires_ffmpeg
def test_rf64_wav_is_decoded_by_ffmpeg(tmp_path):
    wav = write_wav(tmp_path / 'pcm.wav', spiky_sine(0.1))
    rf64 = tmp_path / 'rf64.wav'
    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(wav), '-c:a', 'pcm_s16le', '-rf64', 'always', str(rf64)],
                   check=True)
    assert rf64.read_bytes()[:4] == b'RF64'
    pcm, track = AudioTrack(), AudioTrack()
    assert pcm.open(wav) and track.open(rf64)
    numpy.testing.assert_array_equal(track.Y, pcm.Y)


def test_unsupported_wav_without_ffmpeg_fails_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_file_reader, 'get_ffmpeg_cmd', lambda: str(tmp_path / 'no-ffmpeg'))
    path = tmp_path / 'adpcm.wav'
    path.write_bytes(riff(fmt(bits=4, tag=2), chunk(b'data', SAMPLES)))
    with pytest.raises(DecodeError, match='cannot run'):
        open_stream(path)
    assert not AudioTrack().open(path)


@requires_ffmpeg
def test_decoding_needs_no_temp_files(tmp_path, monkeypatch):
    flac = to_flac(write_wav(tmp_path / 't.wav', spiky_sine(0.1, 6)), tmp_path / 't.flac')
    # any temporary file now fails: the temp dir doesn't exist
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'missing'))
    track = AudioTrack()
    assert track.open(flac)
    assert track.Y.shape == (len(spiky_sine(0.1)), 6)


def test_missing_ffmpeg_fails_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_file_reader, 'get_ffmpeg_cmd', lambda: str(tmp_path / 'no-ffmpeg'))
    path = tmp_path / 'x.flac'
    path.write_bytes(b'fLaC')
    assert not AudioTrack().open(path)


@requires_ffmpeg
def test_undecodable_file_fails_alone(tmp_path):
    path = tmp_path / 'garbage.flac'
    path.write_bytes(numpy.random.default_rng(0).bytes(50000))
    assert not AudioTrack().open(path)


def python_decoder(tmp_path, wav_bytes, stderr=0, exit_code=0):
    """A command that writes stderr bytes to its error output, then wav_bytes to its standard
    output, then exits with exit_code: ffmpeg's part, as FfmpegStream sees it."""
    out = tmp_path / 'out.wav'
    out.write_bytes(wav_bytes)
    code = (f"import sys; sys.stderr.write('e' * {stderr} + '\\nboom'); sys.stderr.flush(); "
            f"sys.stdout.buffer.write(open({str(out)!r}, 'rb').read()); sys.exit({exit_code})")
    return [sys.executable, '-c', code]


FLOATS = numpy.arange(-1, 1, 1 / 2 ** 19, dtype='<f4').reshape(-1, 2)  # 4 MB


def float_wav(y):
    return riff(fmt(y.shape[1], 32, tag=3), chunk(b'data', y.tobytes(), size=UNKNOWN), size=UNKNOWN)


def test_stream_with_much_on_stderr(tmp_path):
    # more than a pipe holds on stderr before any stdout: a reader that only read stdout would
    # wait for ffmpeg, and ffmpeg for it
    with FfmpegStream(python_decoder(tmp_path, float_wav(FLOATS), stderr=300000)) as stream:
        assert (stream.channels, stream.rate, stream.scale) == (2, RATE, None)
        y = read_all(stream, 100000)
    numpy.testing.assert_array_equal(y, FLOATS)


def test_stream_reads_blocks(tmp_path):
    with FfmpegStream(python_decoder(tmp_path, float_wav(FLOATS))) as stream:
        sizes = []
        while True:
            y = stream.read(200000)
            sizes.append(len(y))
            if len(y) < 200000:
                break
    assert sizes == [200000, 200000, len(FLOATS) - 400000]


def test_decoder_failing_after_its_output_fails_the_track(tmp_path):
    with pytest.raises(DecodeError, match='could not decode it: boom'):
        with FfmpegStream(python_decoder(tmp_path, float_wav(FLOATS), exit_code=1)) as stream:
            read_all(stream)


def test_decoder_failing_before_its_output(tmp_path):
    with pytest.raises(DecodeError, match='could not decode it: boom'):
        FfmpegStream(python_decoder(tmp_path, b'', exit_code=1))


def test_decoder_writing_integers_is_refused(tmp_path):
    with pytest.raises(DecodeError, match='unexpected output.*16-bit samples instead of 32-bit floats'):
        FfmpegStream(python_decoder(tmp_path, riff(fmt(), chunk(b'data', SAMPLES))))


def test_stream_left_early_stops_the_decoder(tmp_path):
    with FfmpegStream(python_decoder(tmp_path, float_wav(FLOATS), exit_code=1)) as stream:
        stream.read(10)
        proc = stream._proc
    assert proc.returncode is not None
