# SPDX-License-Identifier: GPL-3.0-or-later
"""Loudness (LUFS, LRA): ffmpeg's ebur128 log, album values, --loudness and -t l."""

import math
import re

import numpy
import pytest

from dr14meter.dynamic_range_meter import measure_track
from dr14meter.loudness import Ebur128Log, TrackLoudness, album_loudness
from helpers import ALBUM_DR, RATE, TRACKS, requires_ffmpeg, run_cli, spiky_sine, write_wav

LOG = '''Input #0, wav, from 't.wav':
  Duration: 00:00:04.00, bitrate: 1536 kb/s
[Parsed_ebur128_0 @ 0x7f2d84003080] t: 0.0999792  TARGET:-23 LUFS    M:-120.7 S:-120.7     I: -70.0 LUFS       LRA:   0.0 LU
[Parsed_ebur128_0 @ 0x7f2d84003080] t: 0.399979   TARGET:-23 LUFS    M: -21.1 S:-120.7     I: -21.1 LUFS       LRA:   0.0 LU
[Parsed_ebur128_0 @ 0x7f2d84003080] t: 2.999979   TARGET:-23 LUFS    M: -21.0 S: -21.1     I: -21.1 LUFS       LRA:  20.0 LU
[Parsed_ebur128_0 @ 0x7f2d84003080] Summary:

  Integrated loudness:
    I:         -21.1 LUFS
    Threshold: -31.1 LUFS

  Loudness range:
    LRA:         0.4 LU
    Threshold: -41.1 LUFS
    LRA low:   -21.2 LUFS
    LRA high:  -20.8 LUFS
[out#0/wav @ 0x55673914d900] video:0KiB audio:750KiB subtitle:0KiB other streams:0KiB
'''


def test_ebur128_log():
    log = Ebur128Log()
    other = [line for line in LOG.splitlines() if not log.add_line(line)]
    assert other == LOG.splitlines()[:2] + LOG.splitlines()[-1:]
    t = log.result()
    assert (t.integrated, t.lra) == (-21.1, 0.4)
    numpy.testing.assert_array_equal(t.momentary, [-120.7, -21.1, -21.0])
    numpy.testing.assert_array_equal(t.short_term, [-120.7, -120.7, -21.1])


def track(level, seconds, lra=0.0):
    """A track at a constant loudness: its 400 ms and 3 s values every 100 ms."""
    n = 10 * seconds
    values = numpy.full(n, float(level))
    return TrackLoudness(float(level), lra, values, numpy.concatenate([numpy.full(29, -120.7), values[29:]]))


def test_album_of_two_levels():
    # gated together: the power mean of the blocks, the spread of the 3 s values
    i, lra = album_loudness([track(-30, 60), track(-20, 60)])
    assert i == pytest.approx(-0.691 + 10 * math.log10((10 ** ((-30 + 0.691) / 10) + 10 ** ((-20 + 0.691) / 10)) / 2))
    assert lra == pytest.approx(10.0)


def test_quiet_track_below_the_relative_gate_doesnt_count():
    i, _ = album_loudness([track(-40, 60), track(-20, 60)])
    assert i == pytest.approx(-20.0)


def test_single_track_keeps_ffmpegs_values():
    assert album_loudness([track(-20, 60, lra=3.3)]) == (-20.0, 3.3)


def test_silent_album():
    assert album_loudness([track(-120.7, 10), track(-120.7, 10)]) == (-70.0, 0.0)


def sine_wav(path, amplitude, seconds=10):
    y = amplitude * numpy.sin(2 * numpy.pi * 1000.0 * numpy.arange(seconds * RATE) / RATE)
    return write_wav(path, numpy.repeat(y[:, None], 2, axis=1))


@requires_ffmpeg
def test_track_loudness(tmp_path):
    # a stereo 1 kHz sine of amplitude A reads 20*log10(A) LUFS (EBU Tech 3341, case 1)
    res = measure_track(sine_wav(tmp_path / 't.wav', 10 ** (-23 / 20)), loudness=True)
    assert res['lufs'] == pytest.approx(-23.0, abs=0.1)
    assert res['lra'] == pytest.approx(0.0, abs=0.1)


@requires_ffmpeg
def test_loudness_leaves_the_dr_values(tmp_path):
    # with loudness a WAV goes through ffmpeg: the same samples, so the same values and hash
    path = write_wav(tmp_path / 't.wav', spiky_sine(0.3))
    plain, loud = measure_track(path), measure_track(path, loudness=True)
    for key in ('dr_unrounded', 'dB_peak', 'dB_rms', 'sha1', 'duration_sec'):
        assert plain[key] == loud[key], key
    assert 'lufs' not in plain


@requires_ffmpeg
def test_loudness_columns(tmp_path, wav_album):
    r = run_cli('--loudness', '-t', 'tb', '-o', tmp_path, wav_album)
    assert r.returncode == 0, r.stderr
    text = (tmp_path / f'dr14-DR{ALBUM_DR}.txt').read_text()
    assert 'DR\tPeak\tRMS\tLUFS\tLRA\tDuration\t' in text
    rows = [line.split('\t') for line in text.splitlines() if line.startswith(' DR')]
    # the tracks' sines with two spikes: 20*log10(amplitude) LUFS
    for row, (_, amplitude, dr) in zip(rows, TRACKS):
        assert row[0] == f' DR{dr}'
        assert float(row[3].split()[0]) == pytest.approx(20 * math.log10(amplitude), abs=0.2)
        assert row[4].endswith(' LU')
    assert ' Loudness:  ' in text and 'Loudness = ' in r.stdout + r.stderr
    assert 'colspan=7' in (tmp_path / 'dr14_bbcode.txt').read_text()
    assert not (tmp_path / 'dr14-loudness.txt').exists()


@requires_ffmpeg
def test_loudness_report_alone(tmp_path, wav_album):
    r = run_cli('-t', 'l', '-o', tmp_path, wav_album)
    assert r.returncode == 0, r.stderr
    assert [p.name for p in tmp_path.iterdir()] == ['dr14-loudness.txt']
    text = (tmp_path / 'dr14-loudness.txt').read_text()
    assert 'LUFS\tLRA\tDuration\t' in text
    assert text.count(' LUFS\t') == len(TRACKS)
    assert ' Loudness:  ' in text and 'DR' not in text.replace('dr14meter', '')


def test_reports_without_loudness_keep_their_layout(tmp_path, wav_album):
    r = run_cli('-t', 'ta', '-o', tmp_path, wav_album)
    assert r.returncode == 0, r.stderr
    for report in tmp_path.iterdir():
        assert 'LUFS' not in report.read_text() and 'colspan=7' not in report.read_text()
    assert 'DR\tPeak\tRMS\tDuration\tTitle [codec]\t' in (tmp_path / f'dr14-DR{ALBUM_DR}.txt').read_text()


@pytest.mark.parametrize('letters', ['x', 'tx', ''])
def test_unknown_table_letters(tmp_path, letters):
    r = run_cli('-t', letters, tmp_path)
    assert r.returncode == 2 and 'invalid choice' in r.stderr


@requires_ffmpeg
def test_single_file_loudness(tmp_path):
    r = run_cli('-f', '--loudness', sine_wav(tmp_path / 't.wav', 0.1))
    assert r.returncode == 0, r.stderr
    lines = dict(line.split(' = ') for line in r.stdout.splitlines() if ' = ' in line)
    assert float(lines['LUFS   ']) == pytest.approx(-20.0, abs=0.1)
    assert float(lines['LRA LU ']) == pytest.approx(0.0, abs=0.1)


@requires_ffmpeg
def test_cue_album_loudness(tmp_path, wav_image):
    r = run_cli('-t', 'l', '-o', tmp_path, wav_image)
    assert r.returncode == 0, r.stderr
    values = [float(m.group(1)) for line in (tmp_path / 'dr14-loudness.txt').read_text().splitlines()
              if (m := re.match(r' (-?[\d.]+) LUFS\t', line))]
    assert values == pytest.approx([20 * math.log10(a) for _, a, _ in TRACKS], abs=0.2)


def test_skip_ignores_a_loudness_report(tmp_path):
    from dr14meter.dr14_utils import find_report_files
    (tmp_path / 'dr14-loudness.txt').write_text('x')
    (tmp_path / 'album-loudness.txt').write_text('x')
    assert find_report_files(tmp_path, 'album-') == []
    (tmp_path / 'album-DR7.txt').write_text('x')
    assert [p.name for p in find_report_files(tmp_path, 'album-')] == ['album-DR7.txt']


@pytest.mark.parametrize('loudness', [False, pytest.param(True, marks=requires_ffmpeg)])
def test_basic_table(tmp_path, wav_album, loudness):
    r = run_cli('-b', *(['--loudness'] if loudness else []), '-o', tmp_path, wav_album)
    assert r.returncode == 0, r.stderr
    text = (tmp_path / f'dr14-DR{ALBUM_DR}.txt').read_text()
    columns = ' DR\tPeak\tRMS\tLUFS\tLRA\tDuration\tFile name\t' if loudness else ' DR\tPeak\tRMS\tDuration\tFile name\t'
    assert columns in text
    rows = [line.split('\t') for line in text.splitlines() if line.startswith(' DR') and 'Peak' not in line]
    assert [row[0] for row in rows] == [f' DR{dr}' for _, _, dr in TRACKS]
    assert ('\nLoudness:  ' in text) == loudness
    assert f'Official DR value:  DR{ALBUM_DR}' in text


def test_dr_database_header(tmp_path, wav_album):
    r = run_cli('-d', '-o', tmp_path, wav_album)
    assert r.returncode == 0, r.stderr
    assert f' Analyzed folder:  {wav_album.name}' in (tmp_path / f'dr14-DR{ALBUM_DR}.txt').read_text()
