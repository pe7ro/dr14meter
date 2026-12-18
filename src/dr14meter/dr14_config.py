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


import os.path
import os
import re
import sys
import unicodedata

import configparser as ConfigParser

DEFAULT_REPORT_PREFIX = 'dr14-'
# '/' separates paths; the rest are forbidden in file names on Windows, exFAT drives and SMB shares.
FORBIDDEN_PREFIX_CHARS = '/\\:*?"<>|'
# Control characters, invisible format characters (such as bidi overrides) and line separators.
FORBIDDEN_PREFIX_CATEGORIES = ('Cc', 'Cf', 'Zl', 'Zp')
# File names may have 255 bytes; this leaves room for "DR<N>.txt" and filesystems with lower limits.
MAX_REPORT_PREFIX_BYTES = 100


def get_config_directory(create=True):

    p = os.environ.get('XDG_CONFIG_HOME')

    if p is None or not os.path.isabs(p):
        p = os.path.expanduser('~/.config')

    cfg_dir = os.path.join(p, 'dr14meter')

    if create:
        # with the parents: $XDG_CONFIG_HOME or ~/.config may not exist yet
        os.makedirs(cfg_dir, exist_ok=True)

    return cfg_dir


def get_config_file(create=True):
    cfg_dir = get_config_directory()
    cfg_file = os.path.join(cfg_dir, "dr14.cfg")

    if not os.path.isfile(cfg_file) and create:
        write_default_cfg(cfg_file)

    return cfg_file


def write_default_cfg(cfg_file):
    config = ConfigParser.ConfigParser()

    config.add_section('config_version')
    config.set('config_version', 'number', '1')

    config.add_section('database')

    config.set('database', 'enabled', 'False')
    config.set('database', 'path', os.path.join(get_config_directory(), "dr14.db"))
    config.set('database', 'collection_dir', '/')

    config.add_section('output')
    config.set('output', 'report_prefix', DEFAULT_REPORT_PREFIX)

    config.add_section('input')
    config.set('input', 'include_video', 'no')

    with open(cfg_file, 'w') as configfile:
        config.write(configfile)


def set_db_path(full_file_path):
    set_config_field('database', 'path', full_file_path)


def enable_db(flag=True):
    set_config_field('database', 'enabled', str(flag))


def database_exists():
    dbp = get_db_path()
    if os.path.isfile(dbp):
        return True
    else:
        return False


def set_collection_dir(path):
    set_config_field('database', 'collection_dir', path)


def set_config_field(section, field, value):
    cfg_file = get_config_file()
    config = ConfigParser.ConfigParser()
    config.read(cfg_file)
    config.set(section, field, value)
    with open(cfg_file, 'wt') as configfile:
        config.write(configfile)


def get_db_path():
    return get_config_filed('database', 'path')


def db_is_enabled():
    s = get_config_filed('database', 'enabled')
    return s.lower() in ["yes", "true", "t", "1", "ok", "yup"]


def get_collection_dir():
    return get_config_filed('database', 'collection_dir')


def get_report_prefix():
    cfg_file = get_config_file()
    config = ConfigParser.ConfigParser()
    config.read(cfg_file)
    # Older configs have no output section. Percent signs are literal filename text.
    value = config.get('output', 'report_prefix', raw=True, fallback=DEFAULT_REPORT_PREFIX)
    try:
        return parse_report_prefix(value)
    except ValueError as exc:
        raise ValueError(f'[output] report_prefix in {cfg_file}: {exc}') from None


def get_include_video():
    """[input] include_video: whether folder scans measure the audio of video files."""
    cfg_file = get_config_file()
    config = ConfigParser.ConfigParser()
    config.read(cfg_file)
    try:
        # older configs have no input section
        return config.getboolean('input', 'include_video', fallback=False)
    except ValueError:
        value = config.get('input', 'include_video', raw=True)
        raise ValueError(f'[input] include_video in {cfg_file}: {value!r} is not a yes/no value. '
                         f'Set it to yes or no.') from None


def parse_report_prefix(value):
    """Return the prefix a report_prefix value stands for; raise ValueError for an unusable one."""
    # ConfigParser drops the spaces around a value. Quotes keep them, and "" is an empty prefix.
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        value = value[1:-1]
    elif re.search(r'\s[;#]', value):
        # ConfigParser takes an inline comment as part of the value.
        raise ValueError('an unquoted value must not contain " ;" or " #". '
                         'Put comments on their own line, or quote the whole value.')
    for char in value:
        if char in FORBIDDEN_PREFIX_CHARS or unicodedata.category(char) in FORBIDDEN_PREFIX_CATEGORIES:
            raise ValueError(f'{char!r} is not allowed. '
                             f'Remove control characters and any of {" ".join(FORBIDDEN_PREFIX_CHARS)} from it.')
    size = len(value.encode('utf-8'))
    if size > MAX_REPORT_PREFIX_BYTES:
        raise ValueError(f'the prefix has {size} bytes in UTF-8. '
                         f'Shorten it to at most {MAX_REPORT_PREFIX_BYTES}.')
    return value


def get_config_filed(section, field):
    config = ConfigParser.ConfigParser()
    cfg_file = get_config_file()
    config.read(cfg_file)
    return config.get(section, field)
