# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent report names and --skip compatibility."""

import shutil

import numpy
import pytest

from dr14meter import dr14_config as config
from helpers import ALBUM_DR, RATE, run_cli, write_wav


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    config_home = tmp_path / 'config'
    config_home.mkdir()
    monkeypatch.setenv('XDG_CONFIG_HOME', str(config_home))
    cfg_dir = config_home / 'dr14meter'
    cfg_dir.mkdir()
    cfg_file = cfg_dir / 'dr14.cfg'
    # An existing config, with no output section, must keep working unchanged.
    cfg_file.write_text('[database]\nenabled = False\npath = unused.db\ncollection_dir = /\n')
    return cfg_file


def set_prefix(config_file, prefix):
    with config_file.open('a') as f:
        f.write(f'\n[output]\nreport_prefix = {prefix}\n')


@pytest.fixture
def album(tmp_path, wav_album):
    album_dir = tmp_path / 'album'
    shutil.copytree(wav_album, album_dir)
    return album_dir


def test_old_config_keeps_default_name(config_file, album):
    original_config = config_file.read_bytes()
    r = run_cli(album)
    assert r.returncode == 0, r.stderr
    assert (album / f'dr14-DR{ALBUM_DR}.txt').is_file()
    assert config_file.read_bytes() == original_config


def test_missing_setting_keeps_default_prefix(config_file):
    with config_file.open('a') as f:
        f.write('\n[output]\n')
    assert config.get_report_prefix() == 'dr14-'


def test_new_config_contains_default_prefix(config_file):
    config_file.unlink()
    assert config.get_report_prefix() == 'dr14-'
    assert 'report_prefix = dr14-' in config_file.read_text()


@pytest.mark.parametrize('prefix', ['', 'archive-', '[live] 100%-'])
def test_configured_name_persists(config_file, album, prefix):
    set_prefix(config_file, prefix)
    for _ in range(2):
        r = run_cli('-t', 'a', album)
        assert r.returncode == 0, r.stderr
        report = album / f'{prefix}DR{ALBUM_DR}.txt'
        assert f'Official DR value:  DR{ALBUM_DR}' in report.read_text()
        assert {p.name for p in album.glob('*.txt')} == {
            report.name, 'dr14_bbcode.txt', 'dr14_mediawiki.txt'}
        assert (album / 'dr14.html').is_file()


@pytest.mark.parametrize(('prefix', 'name'), [
    ('', 'DR15.txt'),
    ('archive-', 'archive-DR15.txt'),
    ('[live] 100%-', '[live] 100%-DR15.txt'),
    ('', 'dr14-DR15.txt'),
    ('archive-', 'dr14_bbcode.txt'),
    ('', 'dr14_mediawiki.txt'),
])
def test_skip_recognizes_configured_and_legacy_reports(config_file, tmp_path, prefix, name):
    set_prefix(config_file, prefix)
    album_dir = tmp_path / 'album'
    album_dir.mkdir()
    report = album_dir / name
    report.write_text('existing report')
    r = run_cli('--skip', '-r', tmp_path)
    assert r.returncode == 0, r.stderr
    assert f'# Skipping "{album_dir}"' in r.stderr
    assert f'> Scan Dir: {album_dir}' not in r.stderr
    assert report.read_text() == 'existing report'


def test_skip_recognizes_generated_dr0(config_file, tmp_path):
    set_prefix(config_file, '')
    album_dir = tmp_path / 'album'
    album_dir.mkdir()
    # sqrt(2)-scaled RMS exceeds a flat signal's peak; the DR is clamped to 0, not negative
    write_wav(album_dir / 'flat.wav', numpy.full((20 * RATE, 1), 0.5))
    r = run_cli(album_dir)
    assert r.returncode == 0, r.stderr
    assert (album_dir / 'DR0.txt').is_file()
    r = run_cli('--skip', album_dir)
    assert r.returncode == 0, r.stderr
    assert f'# Skipping "{album_dir}"' in r.stderr
    assert f'> Scan Dir: {album_dir}' not in r.stderr


def test_skip_recognizes_legacy_negative_dr(config_file, album):
    # versions before the clamp to 0 could write negative DR values into the file name
    set_prefix(config_file, '')
    (album / 'DR-3.txt').write_text('old report')
    r = run_cli('--skip', album)
    assert r.returncode == 0, r.stderr
    assert f'# Skipping "{album}"' in r.stderr


@pytest.mark.parametrize(('prefix', 'name', 'directory'), [
    ('', 'notes.txt', False),
    ('', 'DRnotes.txt', False),
    ('', 'DR15.txt.bak', False),
    ('', 'DR１５.txt', False),
    ('', 'DR15.txt', True),
    ('[live]-', 'l-DR15.txt', False),
    ('custom-', 'other-DR15.txt', False),
    # The whole name must match, not only its start or a part of it.
    ('', 'DR15.txt-old.txt', False),
    ('', 'old-DR15.txt', False),
])
def test_skip_ignores_unrelated_names(config_file, tmp_path, prefix, name, directory):
    set_prefix(config_file, prefix)
    album_dir = tmp_path / 'album'
    album_dir.mkdir()
    candidate = album_dir / name
    if directory:
        candidate.mkdir()
    else:
        candidate.write_text('not a matching report')
    r = run_cli('--skip', album_dir)
    assert r.returncode == 0, r.stderr
    assert '# Skipping' not in r.stderr
    assert f'> Scan Dir: {album_dir}' in r.stderr


@pytest.mark.parametrize('option', ['-a', '-n', '-o'])
def test_skip_stays_disabled_for_output_options(config_file, album, tmp_path, option):
    set_prefix(config_file, '')
    (album / 'DR15.txt').write_text('existing report')
    args = [option, str(tmp_path)] if option == '-o' else [option]
    r = run_cli('--skip', *args, album)
    assert r.returncode == 0, r.stderr
    assert '# Skipping' not in r.stderr
    assert f'> Scan Dir: {album}' in r.stderr


@pytest.mark.parametrize(('value', 'prefix'), [
    ('', ''),
    ('archive-', 'archive-'),
    ('""', ''),
    ("''", ''),
    ('"Album - "', 'Album - '),
    ("' x '", ' x '),
    ('"Vol #1 ; live - "', 'Vol #1 ; live - '),
    ("Rock'n'roll-", "Rock'n'roll-"),
    ("'90s-", "'90s-"),
    ('Vol#1;live-', 'Vol#1;live-'),
    ('[live] 100%-', '[live] 100%-'),
    ('Réédition 日本 -', 'Réédition 日本 -'),
    ('x' * 100, 'x' * 100),
    ('é' * 50, 'é' * 50),
])
def test_parse_prefix(value, prefix):
    assert config.parse_report_prefix(value) == prefix


@pytest.mark.parametrize('value', [
    'a\nb', 'tab\there', 'bell\x07', 'del\x7f', 'rlo\u202e', 'line\u2028', 'para\u2029', 'zw\u200b',
    'a:b', 'a*', 'a?', 'a"b', '"a', 'a<', 'a>', 'a|b',
    'x- ; note', 'x- # note', 'x-\t;note', '"x-" ; note',
    'x' * 101, 'é' * 51,
])
def test_parse_prefix_rejects(value):
    with pytest.raises(ValueError):
        config.parse_report_prefix(value)


@pytest.mark.parametrize(('prefix', 'name'), [
    ('""', f'DR{ALBUM_DR}.txt'),
    ('"Album - "', f'Album - DR{ALBUM_DR}.txt'),
    ('  Album -  ', f'Album -DR{ALBUM_DR}.txt'),
])
def test_quoted_and_spaced_values(config_file, album, prefix, name):
    set_prefix(config_file, prefix)
    r = run_cli(album)
    assert r.returncode == 0, r.stderr
    assert [p.name for p in album.glob('*.txt')] == [name]


@pytest.mark.parametrize('prefix', [
    '../', 'subdir/', 'subdir\\', 'bad\x00',
    'a\n  b',  # an indented line continues the value: a newline in the file name
    'x- ; note', 'a:b', 'x' * 101,
])
def test_invalid_prefix_fails_before_scanning(config_file, tmp_path, prefix):
    set_prefix(config_file, prefix)
    r = run_cli(tmp_path)
    assert r.returncode == 1
    # The error says which setting in which file is wrong.
    assert f'[output] report_prefix in {config_file}: ' in r.stderr
    assert 'Traceback' not in r.stderr
    assert '> Scan Dir:' not in r.stderr
