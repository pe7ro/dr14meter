# SPDX-License-Identifier: GPL-3.0-or-later
"""DR values, decoding and folder scans."""

import math
import subprocess

import numpy
import pytest

from dr14meter.audio_track import AudioTrack
from dr14meter.audio_math import sha1_track_v1
from dr14meter.compute_dr14 import block_length, compute_dr, compute_dr14, round_dr
from dr14meter.dynamic_range_meter import DynamicRangeMeter, measure_track
from helpers import ALBUM_DR, BLOCK, RATE, SPIKE, TRACKS, requires_ffmpeg, spiky_sine, to_flac, write_wav


def test_sine_has_dr0():
    # the sqrt(2) RMS scaling makes a pure sine's RMS equal to its peak
    y = 0.5 * numpy.sin(2 * numpy.pi * 1000.0 * numpy.arange(20 * RATE) / RATE)
    dr, peak, rms = compute_dr14(numpy.stack([y, y], axis=1), RATE)
    assert dr == 0
    assert peak == pytest.approx(20 * math.log10(0.5), abs=0.01)
    assert rms == pytest.approx(20 * math.log10(0.5), abs=0.01)


@pytest.mark.parametrize('channels', [1, 2])
@pytest.mark.parametrize('title, amplitude, expected_dr', TRACKS)
def test_known_dr(title, amplitude, expected_dr, channels):
    dr, peak, rms = compute_dr14(spiky_sine(amplitude, channels), RATE)
    assert dr == expected_dr
    assert peak == pytest.approx(20 * math.log10(SPIKE), abs=0.01)
    assert rms == pytest.approx(20 * math.log10(amplitude), abs=0.01)


@requires_ffmpeg
@pytest.mark.parametrize('channels', [1, 2, 6])
def test_wav_and_flac_decode_to_same_samples(tmp_path, channels):
    y = spiky_sine(0.1, channels)
    wav = write_wav(tmp_path / 'track.wav', y)
    flac = to_flac(wav, tmp_path / 'track.flac')

    direct, via_ffmpeg = AudioTrack(), AudioTrack()
    assert direct.open(wav) and via_ffmpeg.open(flac)
    assert direct.Fs == via_ffmpeg.Fs == RATE
    assert direct.Y.shape == via_ffmpeg.Y.shape == (len(y), channels)
    numpy.testing.assert_array_equal(direct.Y, via_ffmpeg.Y)


@pytest.mark.parametrize('album', ['wav_album', pytest.param('flac_album', marks=requires_ffmpeg)])
def test_scan_folder(album, request):
    dr = DynamicRangeMeter()
    assert dr.scan_mp(request.getfixturevalue(album), 2) == len(TRACKS)
    assert [x['dr14'] for x in dr.res_list] == [expected for _, _, expected in TRACKS]
    assert dr.dr14 == ALBUM_DR


def test_clipped_audio_has_dr0_not_negative():
    # a square wave's sqrt(2)-scaled RMS lies 3 dB above its peak
    square = 0.5 * numpy.sign(numpy.sin(2 * numpy.pi * 100.0 * numpy.arange(20 * RATE) / RATE))
    dr, peak, rms = compute_dr14(numpy.stack([square, square], axis=1), RATE)
    assert dr == 0


def test_rms_is_exact_on_long_tracks():
    # float32 sums along the time axis used to read low on long tracks
    y = spiky_sine(0.1, seconds=300).astype(numpy.float32)
    dr, peak, rms = compute_dr14(y, RATE)
    exact = 20 * math.log10(math.sqrt(2 * numpy.mean(y.astype(numpy.float64) ** 2)))
    assert rms == pytest.approx(exact, abs=1e-6)


def test_weight_channels_by_loudness():
    # three loud channels (DR 4) and three quiet ones (DR 18): the weights are the channels'
    # power in their loudest blocks, 0.25 and 0.01
    y = numpy.concatenate([spiky_sine(0.5, 3), spiky_sine(0.1, 3)], axis=1)
    assert compute_dr14(y, RATE)[0] == round((3 * 4.08 + 3 * 18.06) / 6)  # 11
    assert compute_dr14(y, RATE, weight_channels=True)[0] == 5  # (3*4.08*0.25 + 3*18.06*0.01) / 0.78
    # stereo stays official
    stereo = numpy.concatenate([spiky_sine(0.5, 1), spiky_sine(0.1, 1)], axis=1)
    assert compute_dr14(stereo, RATE, weight_channels=True)[0] == compute_dr14(stereo, RATE)[0]


@pytest.mark.parametrize('weight_album, expected, label', [
    (False, 11, 'Official DR value'),  # round((18 + 4) / 2)
    (True, 15, 'Weighted DR value'),   # round((18 * 40 + 4 * 10) / 50) = round(15.2)
])
def test_weight_album_by_length(tmp_path, weight_album, expected, label):
    write_wav(tmp_path / '01 long.wav', spiky_sine(0.1, seconds=40))
    write_wav(tmp_path / '02 short.wav', spiky_sine(0.5, seconds=10))
    dr = DynamicRangeMeter(weight_album=weight_album)
    assert dr.scan_mp(tmp_path, 2) == 2
    assert sorted(x['dr14'] for x in dr.res_list) == [4, 18]
    assert dr.dr14 == expected and dr.dr_label() == label


def test_album_dr_is_the_mean_of_unrounded_track_drs(tmp_path):
    # tracks of DR 6.4, 6.4 and 7.4 (spike 0.8 over sines of 0.8 / 10**(DR/20)): the mean of the
    # unrounded values is 6.73, DR7; the mean of the rounded ones would be 6.33, DR6
    for i, dr in enumerate([6.4, 6.4, 7.4]):
        write_wav(tmp_path / f'{i}.wav', spiky_sine(SPIKE / 10 ** (dr / 20)))
    dr = DynamicRangeMeter()
    assert dr.scan_mp(tmp_path, 2) == 3
    assert sorted(x['dr14'] for x in dr.res_list) == [6, 6, 7]
    assert dr.dr14 == 7


@pytest.mark.parametrize('value, expected', [(6.5, 7), (7.5, 8), (8.5, 9), (6.4999, 6), (0.0, 0), (0.5, 1)])
def test_halves_round_up(value, expected):
    assert round_dr(value) == expected


def test_album_mean_on_a_half_rounds_up():
    dr = DynamicRangeMeter()
    dr.res_list = [{'dr14': 6, 'dr_unrounded': 6.25, 'duration_sec': 60},
                   {'dr14': 7, 'dr_unrounded': 6.75, 'duration_sec': 60}]
    assert dr.compute_album_dr() == 2
    assert dr.dr14 == 7


@pytest.mark.parametrize('dtype, scale', [(numpy.int16, 2 ** 15 + 1), (numpy.int8, 2 ** 8 + 1)])
def test_integer_samples_measure_like_floats(dtype, scale):
    # integer samples are measured block by block as floats: the same values as the whole
    # track's floats, and the same hash
    rng = numpy.random.default_rng(1)
    info = numpy.iinfo(dtype)
    samples = rng.integers(info.min, info.max, (25 * RATE + 7, 2), endpoint=True).astype(dtype)
    samples[: 5 * RATE] //= 8
    samples[BLOCK + 3, 1] = info.min  # the most negative sample has no positive counterpart
    floats = samples / numpy.float32(scale)
    dr_i, peak_i, rms_i = compute_dr(samples, RATE, scale=scale)
    dr_f, peak_f, rms_f = compute_dr(floats, RATE)
    assert peak_i == peak_f
    assert dr_i == pytest.approx(dr_f, abs=1e-6) and rms_i == pytest.approx(rms_f, abs=1e-6)
    assert sha1_track_v1(samples, 3, scale) == sha1_track_v1(floats, 3)
    short = samples[:RATE]
    assert sha1_track_v1(short, 3, scale) == sha1_track_v1(short / numpy.float32(scale), 3)


def test_wide_integer_samples_measure_like_floats():
    # 24- and 32-bit samples go through floats, so their sums can't overflow
    samples = (spiky_sine(0.5) * 2 ** 31 * 0.99).astype(numpy.int32)
    scale = 2 ** 31 + 1
    assert compute_dr(samples, RATE, scale=scale) == compute_dr(samples / numpy.float32(scale), RATE)


@pytest.mark.parametrize('rate, samples', [(44100, 132480), (48000, 144196), (88200, 264960),
                                           (96000, 288392), (192000, 576784), (8000, 24033)])
def test_block_length_scales_with_the_rate(rate, samples):
    # 3 s at 44.1 kHz plus 60 samples a second, scaled to the rate
    assert block_length(rate) == samples


def spiky_sine_at(rate, amplitude, frames, channels=2):
    """spiky_sine() at another rate: the spikes in the 2nd and 4th block."""
    block = block_length(rate)
    y = amplitude * numpy.sin(2 * numpy.pi * 1000.0 * numpy.arange(frames) / rate)
    y[block + 1000] = SPIKE
    y[3 * block + 1000] = SPIKE
    return numpy.repeat(y[:, None], channels, axis=1)


@pytest.mark.parametrize('ext', ['.wav', pytest.param('.flac', marks=requires_ffmpeg)])
@pytest.mark.parametrize('rate', [44100, 48000])
@pytest.mark.parametrize('blocks, extra', [(5, 0), (5, 1), (5, 777), (0, 50000), (0, 1)])
def test_streamed_measure_equals_the_whole_track(tmp_path, ext, rate, blocks, extra):
    # block by block: the same DR, peak, RMS and hash as measuring the whole decoded track,
    # also when the track fills its blocks exactly or is shorter than one
    frames = blocks * block_length(rate) + extra
    if ext == '.flac' and frames < 16:
        pytest.skip("ffmpeg 9's FLAC encoder refuses blocks of fewer than 16 samples")
    rng = numpy.random.default_rng(blocks + extra)
    y = rng.uniform(-0.3, 0.3, (frames, 2)) * numpy.linspace(0.1, 1, frames)[:, None]
    if blocks:
        y[block_length(rate) + 5] = 0.9
    path = write_wav(tmp_path / 't.wav', y, rate=rate)
    if ext == '.flac':
        path = to_flac(path, tmp_path / 't.flac')

    track = AudioTrack()
    assert track.open(path)
    assert track.Fs == rate and len(track.samples) == frames
    dr, peak, rms = compute_dr(track.samples, track.Fs, scale=track.scale)
    res = measure_track(path)
    assert (res['dr_unrounded'], res['dB_peak'], res['dB_rms']) == (dr, peak, rms)
    assert res['sha1'] == sha1_track_v1(track.samples, track.get_file_ext_code(), track.scale)
    assert res['duration_sec'] == frames / rate and res['channels'] == 2


@requires_ffmpeg
@pytest.mark.parametrize('title, amplitude, expected_dr', TRACKS)
def test_flac_is_measured_at_its_own_rate(tmp_path, title, amplitude, expected_dr):
    # 48 kHz isn't resampled to 44.1 kHz, and its blocks are 144196 samples long
    y = spiky_sine_at(48000, amplitude, 20 * 48000)
    flac = to_flac(write_wav(tmp_path / 't.wav', y, rate=48000), tmp_path / 't.flac')
    track = AudioTrack()
    assert track.open(flac) and track.Fs == 48000
    res = measure_track(flac)
    assert res['dr14'] == expected_dr
    assert res['dB_peak'] == pytest.approx(20 * math.log10(SPIKE), abs=0.01)
    assert res['duration_sec'] == 20


@requires_ffmpeg
def test_samples_above_full_scale_are_kept(tmp_path):
    # lossy decoders give samples above full scale for loud masters; 16-bit decoding clipped
    # them at 0 dB. Floating-point samples of 1.5 in a format that goes through ffmpeg, so the
    # test doesn't depend on how far an encoder overshoots.
    y = spiky_sine(0.5)
    y[BLOCK + 1000] = y[3 * BLOCK + 1000] = 1.5
    wav = tmp_path / 'float.wav'
    wav.write_bytes(float_wav_bytes(y))
    w64 = tmp_path / 'float.w64'
    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(wav), '-c:a', 'pcm_f32le', str(w64)], check=True)
    res = measure_track(w64)
    assert res['dB_peak'] == pytest.approx(20 * math.log10(1.5), abs=1e-4)
    assert res['dr14'] == round_dr(20 * math.log10(1.5 / 0.5))


def float_wav_bytes(y):
    """A WAV file of 32-bit floating-point samples y, an array (frames, channels)."""
    import struct
    data = y.astype('<f4').tobytes()
    channels = y.shape[1]
    fmt = struct.pack('<HHIIHH', 3, channels, RATE, RATE * 4 * channels, 4 * channels, 32)
    body = b'WAVE' + b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(data)) + data
    return b'RIFF' + struct.pack('<I', len(body)) + body
