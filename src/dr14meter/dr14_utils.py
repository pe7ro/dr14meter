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


import collections
import concurrent.futures
import itertools
import multiprocessing
import os
import re
import tempfile
import fileinput
import time


from dr14meter import dr14_config as config
from dr14meter.dynamic_range_meter import DynamicRangeMeter #,
from dr14meter.table import TextTable, BBcodeTable, HtmlTable, MediaWikiTable
from dr14meter.out_messages import print_msg


def scan_files_list(input_file, options, out_dir):
    if out_dir is None:
        out_dir = tempfile.gettempdir()
    else:
        out_dir = str(out_dir)

    a = time.time()

    if input_file is None:
        input_file = '-'

    files_list = []

    for line in fileinput.input(input_file):
        files_list.append(os.path.abspath(line.rstrip()))

    # the files were named explicitly, so videos among them are measured too
    dr = DynamicRangeMeter(options.weight_album, options.weight_channels, include_video=True,
                           loudness=measures_loudness(options))
    dr.write_to_local_db(config.db_is_enabled())

    cpu = 1 if options.disable_multithread else get_thread_cnt()
    r = dr.scan_mp(files_list=files_list, thread_cnt=cpu)

    write_failed = False
    if r < 1:
        success = False
    else:
        success = True
        write_failed = not write_results(dr, options, out_dir, "")

    if options.tag:
        from dr14meter.tagger import Tagger
        tagger = Tagger()
        tagger.write_dr_tags(dr)


    clock = time.time() - a
    return success, clock, r, write_failed


def scan_dir_list(subdirlist, options, out_dir):
    a = time.time()

    success = False
    write_failed = False
    r = 0

    cpu = 1 if options.disable_multithread else get_thread_cnt()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=cpu)

    def queue(cur_dir):
        """The folder's skip message, or its DynamicRangeMeter and its tracks queued in pool."""
        if options.skip:
            x = find_report_files(cur_dir, options.report_prefix)
            if len(x) > 0:
                return cur_dir, f'# Skipping "{cur_dir}", because {[a.name for a in x]} found.', None, None
        dr = DynamicRangeMeter(options.weight_album, options.weight_channels, options.include_video,
                               measures_loudness(options))
        dr.write_to_local_db(config.db_is_enabled())
        return cur_dir, None, dr, dr.queue_scan(pool, cur_dir)

    # One pool for all folders: the next folders' tracks are queued while the current folder
    # finishes, a worker's worth ahead, so no thread waits at the end of a folder.
    upcoming = iter(subdirlist)
    queued = collections.deque()
    try:
        while True:
            while not queued or sum(q[3].jobs for q in itertools.islice(queued, 1, None) if q[3]) < cpu:
                cur_dir = next(upcoming, None)
                if cur_dir is None:
                    break
                queued.append(queue(cur_dir))
            if not queued:
                break
            cur_dir, skip_message, dr, scan = queued.popleft()

            print_msg("\n------------------------------------------------------------ ")
            if skip_message:
                print_msg(skip_message)
                continue

            print_msg(f"> Scan Dir: {cur_dir} \n")

            r = scan.finish()

            if options.tag:
                from dr14meter.tagger import Tagger
                tagger = Tagger()
                tagger.write_dr_tags(dr)

            if r < 1:
                continue
            else:
                success = True

            if not write_results(dr, options, out_dir, cur_dir):
                write_failed = True
    finally:
        # on Ctrl-C, don't wait for the queued tracks
        pool.shutdown(cancel_futures=True)

    clock = time.time() - a

    return success, clock, r, write_failed


def find_report_files(directory, prefix):
    pattern = re.compile(re.escape(prefix) + r'DR-?[0-9]+\.txt')
    # Keep recognizing legacy text reports after the configured prefix changes. A loudness
    # report (-t l) is not a DR report.
    loudness_reports = {f'{prefix}loudness.txt', 'dr14-loudness.txt'}
    return [p for p in directory.glob('*.txt')
            if p.is_file() and p.name not in loudness_reports
            and (p.name.startswith('dr14') or pattern.fullmatch(p.name))]


def measures_loudness(options):
    """--loudness, or -t l, which writes the loudness report."""
    return options.loudness or 'l' in options.out_tables


def get_thread_cnt():
    cpu = multiprocessing.cpu_count()
    cpu = max(2, int(round(cpu / 2)))
    return cpu


def write_results(dr, options, out_dir, cur_dir):
    """Write the report files and the local database; return False if one of them could not
    be written."""
    table_format = not options.basic_table

    full_out_dir = os.path.join(cur_dir) if out_dir is None else out_dir

    print_msg("DR = " + str(dr.dr14))
    if dr.album_loudness is not None:
        lufs, lra = dr.album_loudness
        print_msg(f"Loudness = {lufs:.1f} LUFS, LRA {lra:.1f} LU")

    if not (os.access(full_out_dir, os.W_OK)):
        print_msg("--------------------------------------------------------------- ")
        print_msg("- ATTENTION !")
        print_msg("- You do not have the write permission for the directory: %s " % full_out_dir)
        full_out_dir = tempfile.gettempdir()
        print_msg("- The result files will be written in the tmp dir: %s " % full_out_dir)
        print_msg("--------------------------------------------------------------- ")

    if options.print_std_out:
        dr.fwrite_dr("", TextTable(), table_format, std_out=True)

    if options.turn_off_out:
        return True

    all_tables = False
    if 'a' in options.out_tables:
        all_tables = True

    tables_list = {
        'b': ["dr14_bbcode.txt", BBcodeTable()],
        't': [f"{options.report_prefix}DR{dr.dr14}.txt", TextTable()],
        'h': ["dr14.html", HtmlTable()],
        'w': ["dr14_mediawiki.txt", MediaWikiTable()]
    }

    out_list = ""
    failed = not dr.write_to_local_database()

    for code, (file_name, table) in tables_list.items():
        if code in options.out_tables or all_tables:
            # fwrite_dr reports the error; list only the files that were written.
            if dr.fwrite_dr(os.path.join(full_out_dir, file_name), table, table_format,
                            append=options.append, dr_database=options.dr_database):
                out_list += " %s " % file_name
            else:
                failed = True

    if 'l' in options.out_tables:
        file_name = f"{options.report_prefix}loudness.txt"
        if dr.fwrite_dr(os.path.join(full_out_dir, file_name), TextTable(), append=options.append,
                        loudness_report=True):
            out_list += " %s " % file_name
        else:
            failed = True

    print_msg("")
    if out_list:
        print_msg("- The full result has been written in the files: %s" % out_list)
        print_msg("- located in the directory: ")
        print_msg(full_out_dir)
        print_msg("")
    return not failed


def test_path_validity(path):
    if path in ["/", ""]:
        return False
    if os.access(path, os.W_OK):
        return True
    else:
        (h, t) = os.path.split(path)
        return test_path_validity(h)


