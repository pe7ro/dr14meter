# SPDX-License-Identifier: GPL-3.0-or-later
"""Which files a scan measures: the extensions, and audio in video files."""

import subprocess

import pytest

from dr14meter.audio_track import AudioTrack
from dr14meter.dynamic_range_meter import DynamicRangeMeter
from helpers import requires_ffmpeg, run_cli, spiky_sine, write_wav

pytestmark = requires_ffmpeg

# DR of spiky_sine(0.1): 20*log10(8) = 18.06
DR = 18

# extension: ffmpeg's output options, and whether the codec is lossless
FORMATS = {
    '.aac': (['-c:a', 'aac'], False),
    '.mka': (['-c:a', 'flac'], True),
    '.webm': (['-c:a', 'libopus'], False),
    '.aif': (['-c:a', 'pcm_s16be'], True),
    '.aiff': (['-c:a', 'pcm_s16be'], True),
    '.aifc': (['-c:a', 'pcm_s16be'], True),
    '.caf': (['-c:a', 'alac'], True),
    '.w64': (['-c:a', 'pcm_s16le'], True),
    '.mp2': (['-c:a', 'mp2'], False),
    '.tta': (['-c:a', 'tta'], True),
    '.spx': (['-c:a', 'libspeex', '-ar', '32000'], False),
    '.FLAC': (['-f', 'flac'], True),
}


def ffmpeg(*args):
    """Run ffmpeg; skip the test if this build lacks an encoder or muxer it needs."""
    r = subprocess.run(['ffmpeg', '-v', 'error', '-y', *map(str, args)], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip(f'ffmpeg cannot write it: {r.stderr.strip()[-200:]}')


@pytest.fixture(scope='module')
def track(tmp_path_factory):
    return write_wav(tmp_path_factory.mktemp('src') / 'track.wav', spiky_sine(0.1, seconds=10))


def scan(folder, include_video=False):
    dr = DynamicRangeMeter(include_video=include_video)
    dr.scan_mp(folder, 2)
    return {x['file_name']: x['dr14'] for x in dr.res_list}


@pytest.mark.parametrize('ext', list(FORMATS))
def test_format_is_measured(tmp_path, track, ext):
    opts, lossless = FORMATS[ext]
    out = tmp_path / f'track{ext}'
    ffmpeg('-i', track, *opts, out)
    result = scan(tmp_path)
    assert list(result) == [out.name]
    # lossy codecs change the one-sample spikes that set the peak, and Speex, a speech codec,
    # distorts the tone, so only the lossless ones keep the DR
    if lossless:
        assert result[out.name] == DR


def test_every_extension_is_lowercase_and_listed_once():
    assert len(set(AudioTrack.FORMATS)) == len(AudioTrack.FORMATS)
    assert all(x == x.lower() for x in AudioTrack.FORMATS)
    assert AudioTrack.VIDEO_FORMATS <= set(AudioTrack.FORMATS)
    # the index of an extension is part of each track's sha1
    assert AudioTrack.FORMATS[:14] == ['.flac', '.mp3', '.ogg', '.opus', '.mp4', '.m4a', '.wav', '.wv',
                                       '.ape', '.ac3', '.wma', '.dsf', '.dff', '.oga']


def video(track, out):
    """A file with a short video stream and the track as its audio."""
    ffmpeg('-i', track, '-f', 'lavfi', '-i', 'color=c=blue:s=64x48:r=5', '-shortest',
           '-c:v', 'mpeg4', '-c:a', 'aac', out)
    return out


def test_video_files_are_skipped_by_default(tmp_path, track):
    video(track, tmp_path / 'clip.mp4')  # an extension that audio files use too
    video(track, tmp_path / 'film.mkv')  # a video container
    assert scan(tmp_path) == {}
    measured = scan(tmp_path, include_video=True)
    assert sorted(measured) == ['clip.mp4', 'film.mkv']
    assert all(dr > 0 for dr in measured.values())


def test_cover_art_is_not_a_video(tmp_path, track):
    cover = tmp_path.parent / 'cover.png'
    ffmpeg('-f', 'lavfi', '-i', 'color=c=red:s=32x32', '-frames:v', '1', cover)
    ffmpeg('-i', track, '-i', cover, '-map', '0:a', '-map', '1:v', '-c:v', 'copy',
           '-disposition:v:0', 'attached_pic', '-c:a', 'flac', tmp_path / 'track.flac')
    assert scan(tmp_path) == {'track.flac': DR}


def test_include_video_option_and_config(tmp_path, monkeypatch, track):
    album = tmp_path / 'album'
    album.mkdir()
    video(track, album / 'clip.mp4')
    config = tmp_path / 'config'
    (config / 'dr14meter').mkdir(parents=True)
    cfg = config / 'dr14meter' / 'dr14.cfg'
    cfg.write_text('[database]\nenabled = False\npath = x\ncollection_dir = /\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(config))

    r = run_cli('-n', album)
    assert 'clip.mp4: skipped, it has a video stream' in r.stderr
    assert 'No audio files found' in r.stderr

    assert 'DR = ' in run_cli('-n', '--include_video', album).stderr

    cfg.write_text(cfg.read_text() + '[input]\ninclude_video = yes\n')
    assert 'DR = ' in run_cli('-n', album).stderr

    cfg.write_text(cfg.read_text().replace('= yes', '= maybe'))
    r = run_cli('-n', album)
    assert r.returncode == 1
    assert f"[input] include_video in {cfg}: 'maybe' is not a yes/no value. Set it to yes or no." in r.stderr


def test_named_files_are_measured_even_if_video(tmp_path, track):
    clip = video(track, tmp_path / 'clip.mp4')
    film = video(track, tmp_path / 'film.mkv')
    listed = tmp_path / 'list.txt'
    listed.write_text(f'{clip}\n{film}\n')
    r = run_cli('-n', '--files_list', listed)
    assert r.returncode == 0, r.stderr
    assert 'skipped' not in r.stderr
    assert 'clip.mp4: \t DR' in r.stderr and 'film.mkv: \t DR' in r.stderr
    for f in (clip, film):
        r = run_cli('-f', f)
        assert r.returncode == 0 and 'DR      = ' in r.stdout, r.stderr
