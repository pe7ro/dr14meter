# SPDX-License-Identifier: GPL-3.0-or-later
"""--tag and the local database."""

import shutil
import sqlite3
import subprocess

import pytest

from helpers import ALBUM_DR, TRACKS, requires_ffmpeg, run_cli, to_flac


def dr_tag(path):
    import mutagen
    tags = mutagen.File(path).tags
    for key in ('TXXX:DR', '----:com.apple.iTunes:DR', 'DR'):
        if key in tags:
            value = tags[key]
            value = value.text if hasattr(value, 'text') else value
            return str(value[0] if isinstance(value, list) else value)
    return None


def test_tag_wav(tmp_path, wav_album):
    pytest.importorskip('mutagen')
    album = tmp_path / 'album'
    shutil.copytree(wav_album, album)
    r = run_cli('--tag', '-n', album)
    assert r.returncode == 0, r.stderr
    assert 'Traceback' not in r.stderr
    for (title, _, dr), wav in zip(TRACKS, sorted(album.glob('*.wav'))):
        assert dr_tag(wav) == str(dr), title


@requires_ffmpeg
def test_tag_skips_formats_without_tags(tmp_path, wav_album):
    pytest.importorskip('mutagen')
    album = tmp_path / 'album'
    album.mkdir()
    wavs = sorted(wav_album.glob('*.wav'))
    # AC3 has no tags: a notice, and the other files are still tagged
    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(wavs[0]), '-c:a', 'ac3', str(album / '1.ac3')], check=True)
    for ext, codec in [('m4a', 'aac'), ('wma', 'wmav2')]:
        subprocess.run(['ffmpeg', '-v', 'error', '-i', str(wavs[1]), '-c:a', codec, str(album / f'2.{ext}')],
                       check=True)
    r = run_cli('--tag', '-n', album)
    assert r.returncode == 0, r.stderr
    assert 'Traceback' not in r.stderr
    assert '1.ac3: the DR tag was not written' in r.stderr
    assert dr_tag(album / '2.m4a') is not None and dr_tag(album / '2.wma') is not None


def test_tag_files_list(tmp_path, wav_album):
    # the files of a list keep their own folders
    pytest.importorskip('mutagen')
    a, b = tmp_path / 'a', tmp_path / 'b'
    wavs = sorted(wav_album.glob('*.wav'))
    a.mkdir()
    b.mkdir()
    shutil.copy(wavs[0], a / 'x.wav')
    shutil.copy(wavs[1], b / 'y.wav')
    files = tmp_path / 'files.txt'
    files.write_text(f"{a / 'x.wav'}\n{b / 'y.wav'}\n")
    r = run_cli('--tag', '-n', '--files_list', files)
    assert r.returncode == 0, r.stderr
    assert dr_tag(a / 'x.wav') == str(TRACKS[0][2]) and dr_tag(b / 'y.wav') == str(TRACKS[1][2])


def local_db(tmp_path, monkeypatch):
    """A new local database, switched on, in a config of its own; its path."""
    config = tmp_path / 'config' / 'dr14meter'
    config.mkdir(parents=True)
    monkeypatch.setenv('XDG_CONFIG_HOME', str(config.parent))
    db = tmp_path / 'db' / 'dr14_database.db'
    (config / 'dr14.cfg').write_text(f'[database]\nenabled = False\npath = {db}\ncollection_dir = /\n')
    from dr14meter.database.database_utils import enable_database
    enable_database(prompt=False)
    assert db.is_file()
    return db


@requires_ffmpeg
def test_local_database(tmp_path, monkeypatch, wav_album):
    # the tracks' tags come from ffprobe
    db = local_db(tmp_path, monkeypatch)

    # tagged: the queries list only tracks with an artist
    album = tmp_path / 'album'
    album.mkdir()
    for (title, _, _), wav in zip(TRACKS, sorted(wav_album.glob('*.wav'))):
        to_flac(wav, album / f'{title}.flac', title=title, artist='Test Artist', album='Test Album')
    r = run_cli(album)
    assert r.returncode == 0, r.stderr
    assert 'Traceback' not in r.stderr
    with sqlite3.connect(db) as conn:
        drs = sorted(dr for dr, in conn.execute('select DR.DR from DR_Track join DR on DR.Id = DR_Track.IdDr'))
    assert drs == sorted(dr for _, _, dr in TRACKS)

    r = run_cli('-q', 'top')
    assert r.returncode == 0, r.stderr
    for title, _, dr in TRACKS:
        assert any(line.split()[:1] == [str(dr)] and title in line for line in r.stdout.splitlines()), title
    assert f'DR{ALBUM_DR}' in (album / f'dr14-DR{ALBUM_DR}.txt').read_text()


@requires_ffmpeg
def test_local_database_cue_full_date(tmp_path, monkeypatch, wav_image):
    # a full date in REM DATE stopped the whole scan with a traceback; the year is stored
    db = local_db(tmp_path, monkeypatch)
    album = tmp_path / 'image'
    shutil.copytree(wav_image, album)
    cue = album / 'Album.cue'
    cue.write_text(cue.read_text().replace('REM DATE 1999', 'REM DATE 1999-05-12'))
    r = run_cli(album)
    assert r.returncode == 0, r.stderr
    assert 'Traceback' not in r.stderr
    with sqlite3.connect(db) as conn:
        dates = [d for d, in conn.execute('select Date.Date from Date_Track join Date on Date.Id = Date_Track.IdDate')]
    assert dates == [1999] * len(TRACKS)


def test_local_database_write_failure(tmp_path, monkeypatch, wav_album):
    # a failed write is reported and the scan goes on: the next folder is measured, written
    # to the database (here failing again, not "session already opened") and reported
    db = local_db(tmp_path, monkeypatch)
    with sqlite3.connect(db) as conn:
        conn.execute('drop table Track')
    music = tmp_path / 'music'
    for name in ('a', 'b'):
        shutil.copytree(wav_album, music / name)
    r = run_cli('-r', music)
    assert r.returncode == 1, r.stderr
    assert 'Traceback' not in r.stderr
    for name in ('a', 'b'):
        assert (f'Could not write the results of "{music / name}" to the local database {db}: '
                'OperationalError: no such table: track') in r.stderr
        assert (music / name / f'dr14-DR{ALBUM_DR}.txt').is_file()
    assert 'Some results could not be written' in r.stderr
    assert 'Success!' not in r.stderr


@pytest.mark.parametrize('coll_dir', ['/', 'any', ''])
def test_collection_dir_any(tmp_path, coll_dir):
    # "/" is what the setup stores for "any"; on Windows it is only the current drive's root
    from dr14meter.dynamic_range_meter import in_collection_dir
    assert in_collection_dir(str(tmp_path), coll_dir)


def test_collection_dir_is_a_folder_not_a_prefix(tmp_path):
    from dr14meter.dynamic_range_meter import in_collection_dir
    music = tmp_path / 'music'
    (music / 'album').mkdir(parents=True)
    (tmp_path / 'music2').mkdir()
    assert in_collection_dir(str(music), str(music))
    assert in_collection_dir(str(music / 'album'), str(music))
    assert not in_collection_dir(str(tmp_path / 'music2'), str(music))
    assert not in_collection_dir(str(tmp_path), str(music))
