# SPDX-License-Identifier: GPL-3.0-or-later
"""The tables of the reports and of the database queries."""

from dr14meter.table import ExtendedTextTable, TextTable
from dr14meter.write_dr import WriteDr

ROW = {'DR': 12, 'Title': 'Song', 'Artist': 'Band', 'Album': 'Record', 'Codec': 'flac', 'Year': 1999}


def query_table(title, keys):
    return WriteDr().write_query_result([ROW], ExtendedTextTable(), title, keys).splitlines()


def test_query_table_columns_fit_their_content():
    # a title shorter than the rows doesn't widen the columns
    lines = query_table('Top', ['DR', 'Title', 'Artist', 'Album'])
    assert lines[3] == '  DR  Title  Artist  Album  '
    assert lines[5] == '  12  Song   Band    Record '
    assert len(lines[0]) == len(lines[2]) == len(lines[4])


def test_query_table_columns_widen_to_a_long_title():
    title = 'A title longer than all of the columns together'
    lines = query_table(title, ['DR', 'Title'])
    assert lines[1] == ' ' + title
    assert len(lines[0]) == len(lines[1]) == len(lines[2])


def test_query_table_with_more_than_five_columns():
    lines = query_table('Six', list(ROW))
    assert lines[3].split() == list(ROW)
    assert lines[5].split() == [str(v) for v in ROW.values()]


def test_line_ending_is_a_newline():
    # files and the console are opened in text mode, which adds the platform's '\r'
    assert TextTable().nl() == '\n' and ExtendedTextTable().nl() == '\n'
