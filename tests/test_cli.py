# SPDX-License-Identifier: GPL-3.0-or-later
"""The dr14meter command end to end."""

import os
import shutil

import numpy
import pytest

from helpers import ALBUM_DR, TRACKS, requires_ffmpeg, run_cli, spiky_sine, write_wav


def test_report_for_cue_album(tmp_path, wav_image):
    for f in wav_image.iterdir():
        shutil.copy(f, tmp_path)

    r = run_cli(tmp_path)
    assert r.returncode == 0, r.stderr

    lines = (tmp_path / f'dr14-DR{ALBUM_DR}.txt').read_text().splitlines()
    assert any(f'Official DR value:  DR{ALBUM_DR}' in line for line in lines)
    for title, _, dr in TRACKS:
        assert any(title in line and f'DR{dr}' in line for line in lines), title


@requires_ffmpeg
def test_undecodable_file_does_not_stop_the_scan(tmp_path, flac_album):
    album = tmp_path / 'album'
    shutil.copytree(flac_album, album)
    # random bytes: ffprobe sees "Audio: flac, 0 channels", ffmpeg fails
    (album / '03 - Garbage.flac').write_bytes(numpy.random.default_rng(0).bytes(50000))
    r = run_cli(album)
    assert r.returncode == 0, r.stderr
    assert 'Traceback' not in r.stderr
    assert '03 - Garbage.flac: ffmpeg could not decode it' in r.stderr
    assert (album / f'dr14-DR{ALBUM_DR}.txt').is_file()


def test_missing_path_exit_code(tmp_path):
    assert run_cli(tmp_path / 'missing').returncode == 1



@pytest.mark.parametrize(('db_exists', 'query', 'message'), [
    (False, ['top'], 'Error: The local database does not exist. Enable it with: dr14meter --enable_database'),
    (True, ['bogus'], "Error: -q: invalid query 'bogus'. Type dr14meter -q for the list of queries."),
    (True, ['top', 'ten'], "Error: -q top: 'ten' is not a number."),
])
def test_query_errors(tmp_path, monkeypatch, db_exists, query, message):
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    (tmp_path / 'dr14meter').mkdir()
    db = tmp_path / 'dr14.db'
    if db_exists:
        db.touch()
    (tmp_path / 'dr14meter' / 'dr14.cfg').write_text(
        f'[database]\nenabled = False\npath = {db}\ncollection_dir = /\n')
    r = run_cli('-q', *query)
    assert r.returncode == 1
    assert message in r.stderr
    assert 'Traceback' not in r.stderr
    # it printed "Error: Error:" and the repr of the get_exe_name function
    assert 'Error: Error' not in r.stderr and '<function' not in r.stderr


@pytest.mark.parametrize('quiet', [False, True])
def test_report_write_failure(tmp_path, wav_album, quiet):
    album = tmp_path / 'album'
    shutil.copytree(wav_album, album)
    report = album / f'dr14-DR{ALBUM_DR}.txt'
    report.mkdir()  # a folder in the way: the text report can't be written
    r = run_cli(*(['--quiet'] if quiet else []), '-t', 'a', album)
    assert r.returncode == 1, r.stderr
    # --quiet silences messages, not this error
    assert f'Could not write the report {report}' in r.stderr
    assert 'Some results could not be written' in r.stderr
    assert 'Success!' not in r.stderr
    assert (album / 'dr14_bbcode.txt').is_file()
    if not quiet:
        written = next(line for line in r.stderr.splitlines() if 'has been written in the files' in line)
        assert 'dr14_bbcode.txt' in written and report.name not in written


def test_write_failure_does_not_stop_recursive_scan(tmp_path, wav_album):
    first, second = tmp_path / 'a', tmp_path / 'b'
    shutil.copytree(wav_album, first)
    shutil.copytree(wav_album, second)
    (first / f'dr14-DR{ALBUM_DR}.txt').mkdir()
    r = run_cli('-r', tmp_path)
    assert r.returncode == 1, r.stderr
    assert (second / f'dr14-DR{ALBUM_DR}.txt').is_file()


@pytest.mark.skipif(os.name == 'nt', reason="chmod doesn't make a folder read-only on Windows")
@pytest.mark.skipif(hasattr(os, 'geteuid') and os.geteuid() == 0, reason='root can write anywhere')
def test_unwritable_folder_notice(tmp_path, wav_album, monkeypatch):
    album = tmp_path / 'album'
    shutil.copytree(wav_album, album)
    spill = tmp_path / 'spill'
    spill.mkdir()
    monkeypatch.setenv('TMPDIR', str(spill))  # the reports go to the temp dir instead
    album.chmod(0o555)
    try:
        r = run_cli(album)
    finally:
        album.chmod(0o755)
    assert r.returncode == 0, r.stderr
    # The notice named the temp dir instead of the folder that isn't writable.
    assert f'write permission for the directory: {album} ' in r.stderr
    assert (spill / f'dr14-DR{ALBUM_DR}.txt').is_file()


@requires_ffmpeg  # the analysis commands read the title with ffprobe (see ROADMAP known issues)
@pytest.mark.parametrize('option', ['--hist', '--lev_hist', '--spectrogram', '--plot_track',
                                    '--plot_track_dst', '--dyn_vivacity', '--compress=soft'])
def test_analysis_options(tmp_path, option):
    pytest.importorskip('matplotlib')
    if option.startswith('--compress'):
        pytest.importorskip('scipy')

    # mono: --plot_track_dst used to crash on it
    track = write_wav(tmp_path / 'mono.wav', spiky_sine(0.1, channels=1, seconds=10))
    r = run_cli(option, track)
    assert r.returncode == 0 and 'Traceback' not in r.stderr, r.stderr


def test_weighted_options_mark_the_report(tmp_path):
    write_wav(tmp_path / '01 long.wav', spiky_sine(0.1, seconds=40))
    write_wav(tmp_path / '02 short.wav', spiky_sine(0.5, seconds=10))
    r = run_cli('--weight_album_by_length', tmp_path)
    assert r.returncode == 0, r.stderr
    text = (tmp_path / 'dr14-DR15.txt').read_text()
    assert 'Weighted DR value:  DR15' in text and 'Official' not in text


def test_recursive_scan_keeps_each_folders_output_together(tmp_path):
    # one pool measures all folders, the next folders' tracks while the current one finishes;
    # each folder's lines still come between its header and its result, in file order, and the
    # folders come sorted, each right before its subfolders
    folders = {'a': [0.1, 0.5, 0.1], 'a/x': [0.5], 'a b': [], 'b': [0.1, 0.5]}
    for name in reversed(list(folders)):
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
        for i, amplitude in enumerate(folders[name], 1):
            write_wav(tmp_path / name / f'{name[-1]}{i}.wav', spiky_sine(amplitude))
    r = run_cli('-r', tmp_path)
    assert r.returncode == 0, r.stderr
    lines = r.stderr.splitlines()
    headers = [i for i, line in enumerate(lines) if line.startswith('> Scan Dir: ')]
    assert [lines[i] for i in headers] == ([f'> Scan Dir: {tmp_path} ']
                                           + [f'> Scan Dir: {tmp_path / name} ' for name in folders])

    expected = {'a': 13, 'a/x': 4, 'b': 11}  # round((18 + 4 + 18) / 3), 4, round((18 + 4) / 2)
    for name, start, end in zip(folders, headers[1:], headers[2:] + [len(lines)]):
        section = lines[start:end]
        tracks = [line.split(':')[0] for line in section if ': \t DR ' in line]
        assert tracks == [f'{name[-1]}{i}.wav' for i in range(1, len(folders[name]) + 1)], section
        if name in expected:
            assert f'DR = {expected[name]}' in section, section
            assert (tmp_path / name / f'dr14-DR{expected[name]}.txt').is_file()


def test_config_folder_is_made_with_its_parents(tmp_path, monkeypatch, wav_album):
    config_home = tmp_path / 'not' / 'there' / 'yet'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(config_home))
    # matplotlib would make its own folder there first, parents included
    monkeypatch.setenv('MPLCONFIGDIR', str(tmp_path / 'matplotlib'))
    r = run_cli('-n', wav_album)
    assert r.returncode == 0, r.stderr
    assert (config_home / 'dr14meter' / 'dr14.cfg').is_file()



def test_default_config_folder_is_made_in_the_home_folder(tmp_path, monkeypatch, wav_album):
    # without XDG_CONFIG_HOME: ~/.config/dr14meter, which on Windows is under USERPROFILE and
    # often doesn't exist yet
    monkeypatch.delenv('XDG_CONFIG_HOME')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    monkeypatch.setenv('MPLCONFIGDIR', str(tmp_path / 'matplotlib'))
    r = run_cli('-n', wav_album)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / '.config' / 'dr14meter' / 'dr14.cfg').is_file()

def test_compress_writes_into_the_temp_folder_without_ffprobe(tmp_path, monkeypatch, wav_album):
    # a WAV file is read without ffmpeg; ffprobe would only give the title
    pytest.importorskip('scipy')
    track = tmp_path / 'in' / 'track.wav'
    track.parent.mkdir()
    shutil.copy(next(wav_album.glob('*.wav')), track)
    temp = tmp_path / 'temp'
    temp.mkdir()
    monkeypatch.setenv('TMPDIR', str(temp))
    monkeypatch.setenv('PATH', str(tmp_path / 'no-tools'))
    r = run_cli('--compress', 's', track)
    assert r.returncode == 0, r.stderr
    assert 'Traceback' not in r.stderr
    assert (temp / 'track.wav-compressed-.wav').is_file()
    assert sorted(p.name for p in track.parent.iterdir()) == ['track.wav']
