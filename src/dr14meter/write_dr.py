# dr14meter: compute the DR14 value of the given audio files
# Copyright (C) 2024  pe7ro
#
# dr14_t.meter: compute the DR14 value of the given audiofiles
# Copyright (C) 2011 - 2012  Simone Riva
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

import os
import pathlib

import dr14meter.dr14_global as dr14
import dr14meter.table as table

from dr14meter.database.database import dr_database_singletone


def loudness_cells(element):
    """The LUFS and LRA cells of a track's row."""
    lufs, lra = element.get('lufs'), element.get('lra')
    return [" -" if lufs is None else f" {lufs:.1f} LUFS", " -" if lra is None else f" {lra:.1f} LU"]


def loudness_line(drm):
    """The foot's line with the loudness of all tracks, None if it wasn't measured."""
    if drm.album_loudness is None:
        return None
    lufs, lra = drm.album_loudness
    return f" Loudness:  {lufs:.1f} LUFS, LRA {lra:.1f} LU"


def track_title(drm, i, element):
    """A track's title in the extended reports: "01 - Title \t [codec]" from its tags, or its
    file name."""
    curr_file_name = element['file_name']
    tr_title = drm.meta_data.get_value(curr_file_name, 'title')
    if tr_title is None:
        return element['file_name']
    nr = drm.meta_data.get_value(curr_file_name, 'track_nr')
    codec = drm.meta_data.get_value(curr_file_name, 'codec')
    if nr is None:
        nr = i + 1
    return f"{nr:02d} - {tr_title} \t [{codec}]"


class WriteDr:

    def __init__(self):
        self.__dr_database_compatible = True

    def set_loudness_war_db_compatible(self, f):
        self.__dr_database_compatible = f

    def get_loudness_war_db_compatible(self):
        return self.__dr_database_compatible

    def write_to_local_dr_database(self, drm):
        db = dr_database_singletone().get()
        db.open_insert_session()

        album_title = drm.meta_data.get_album_title()

        if album_title is None:
            album_title = pathlib.Path(drm.dir_name).name

        album_sha1 = drm.meta_data.get_album_sha1()
        album_artist = drm.meta_data.get_album_artist()

        db.insert_album(album_sha1, album_title,
                        int(drm.dr14),
                        disk_nr=drm.meta_data.get_disk_nr(), artist=album_artist[0])

        for element in drm.res_list:

            curr_file_name = element['file_name']

            if drm.meta_data.track_unreadable_failure(curr_file_name):
                continue

            track_sha1 = element['sha1']
            title = drm.meta_data.get_value(curr_file_name, 'title')
            dr = element['dr14']
            rms = element['dB_rms']
            peak = element['dB_peak']
            duration = drm.meta_data.get_value(curr_file_name, 'duration')
            size = drm.meta_data.get_value(curr_file_name, 'size')
            bit = drm.meta_data.get_value(curr_file_name, 'bit')
            bitrate = drm.meta_data.get_value(curr_file_name, 'bitrate')
            sampling_rate = drm.meta_data.get_value(curr_file_name, 'sampling_rate')
            codec = drm.meta_data.get_value(curr_file_name, 'codec')
            artist = drm.meta_data.get_value(curr_file_name, 'artist')
            genre = drm.meta_data.get_value(curr_file_name, 'genre')
            date = drm.meta_data.get_value(curr_file_name, 'date')
            track_nr = drm.meta_data.get_value(curr_file_name, 'track_nr')

            if title == None:
                title = curr_file_name

            db.insert_track(track_sha1, title,
                            dr, rms, peak, duration,
                            codec,  bit, bitrate, sampling_rate,
                            album_sha1, artist,
                            genre, date, track_nr, size)

        db.commit_insert_session()

    def write_query_result(self, res_dl, tm, table_title, desired_keys=None, desired_keys_titles=None):

        if len(res_dl) == 0:
            return ""

        if desired_keys is not None:
            keys = desired_keys
        else:
            keys = res_dl[0].keys()

        if len(keys) == 0:
            return ""

        tm.new_table()
        tm.col_cnt = len(keys)

        tm.append_separator_line()

        tm.add_title(table_title)

        tm.new_tbody()

        tm.append_separator_line()
        tm.append_row(keys, 'h')
        tm.append_separator_line()

        for row in res_dl:
            tm.append_row([row[k] for k in keys])

        tm.end_tbody()

        tm.end_table()

        return tm.write_table()

    def write_dr(self, drm, tm):

        album_dir = pathlib.Path(drm.dir_name)
        # (head, album_dir) = os.path.split(drm.dir_name)

        tm.new_table()
        # --loudness adds two columns; without it the layout stays as it was
        loudness = drm.loudness
        if loudness:
            tm.col_cnt = 7

        tm.new_head()

        tm.append_separator_line()
        tm.add_title(" Analyzed folder:  " + album_dir.name)

        tm.end_head()

        tm.new_tbody()

        tm.append_separator_line()
        tm.append_row([" DR", "Peak", "RMS"] + (["LUFS", "LRA"] if loudness else []) + ["Duration", "File name"], 'h')
        tm.append_separator_line()

        for element in drm.res_list:
            if element['dr14'] > dr14.min_dr():
                row = []
                row.append(f" DR{element['dr14']}")
                row.append(f" {element['dB_peak']:.2f} dB")
                row.append(f" {element['dB_rms']:.2f} dB")
                if loudness:
                    row += loudness_cells(element)
                row.append(f" {element['duration']}")
                row.append(f" {element['file_name']}")
                tm.append_row(row)

        tm.end_tbody()

        tm.new_foot()
        tm.append_separator_line()

        tm.add_title("Number of files:    " + str(len(drm.res_list)))
        tm.add_title("%s:  DR%d" % (drm.dr_label(), int(drm.dr14)))
        if loudness_line(drm):
            tm.add_title(loudness_line(drm).lstrip())

        tm.append_empty_line()
        tm.add_title(dr14.get_name_version())

        tm.append_closing_line()
        tm.end_foot()

        tm.end_table()

        return tm.write_table()


class WriteDrExtended(WriteDr):

    def __init__(self):
        WriteDr.__init__(self)

    def write_dr(self, drm, tm):

        album_dir = pathlib.Path(drm.dir_name)

        tm.new_table()
        # --loudness adds two columns; without it the layout stays as it was
        loudness = drm.loudness
        if loudness:
            tm.col_cnt = 7

        tm.new_head()
        tm.append_separator_line()

        album_t = drm.meta_data.get_album_title()
        artist = drm.meta_data.get_album_artist()[0]

        if not isinstance(tm, table.TextTable):
            self.set_loudness_war_db_compatible(False)

        if self.get_loudness_war_db_compatible():
            if album_t is None:
                title = " Analyzed folder:  " + album_dir.name
            else:
                title = " Analyzed: " + album_t
                if artist is not None:
                    title = title + " /  Artist: " + artist
            tm.add_title(title)
        else:
            if album_t is None:
                tm.add_title(" Analyzed folder:  " + album_dir.name)
            else:
                tm.add_title(" Album: " + album_t)
                if artist is not None:
                    tm.add_title(" Artist: " + artist)

        tm.end_head()

        tm.new_tbody()

        tm.append_separator_line()
        tm.append_row(["DR", "Peak", "RMS"] + (["LUFS", "LRA"] if loudness else []) + ["Duration", "Title [codec]"], 'h')
        tm.append_separator_line()

        list_bit = []
        sampl_rate = []

        sum_kbs = 0
        cnt = 0

        for i, element in enumerate(drm.res_list):

            if element['dr14'] > dr14.min_dr():
                row = [
                    f" DR{element['dr14']}",
                    f" {element['dB_peak']:.2f} dB",
                    f" {element['dB_rms']:.2f} dB",
                ]
                if loudness:
                    row += loudness_cells(element)
                row.append(element['duration'])

                curr_file_name = element['file_name']
                row.append(track_title(drm, i, element))

                # bitrate = drm.meta_data.get_value(curr_file_name, 'bitrate')
                bit = drm.meta_data.get_value(curr_file_name, 'bit')
                s_rate = drm.meta_data.get_value(curr_file_name, 'sampling_rate')

                kbs = drm.meta_data.get_value(curr_file_name, 'bitrate')

                if kbs is not None:
                    sum_kbs += int(kbs)
                    cnt = cnt + 1

                list_bit.append(bit)
                sampl_rate.append(s_rate)

                tm.append_row(row)

        tm.end_tbody()

        tm.new_foot()
        tm.append_separator_line()

        tm.add_title(" Number of files:    " + str(len(drm.res_list)))
        tm.add_title(f" {drm.dr_label()}:  DR{int(drm.dr14)}")
        if loudness_line(drm):
            tm.add_title(loudness_line(drm))

        tm.append_empty_line()

        t = set(sampl_rate)
        if len(t) > 1:
            tm.add_title(f" Sampling rate: \t\t various - {sorted(t)} Hz")
        else:
            tm.add_title(f" Sampling rate: \t\t {t.pop()} Hz")

        if cnt > 0:
            tm.add_title(" Average bitrate: \t\t %d kbs " %
                         ((sum_kbs / 1000) / cnt))

        t = set(list_bit)
        if len(t) > 1:
            tm.add_title(f" Bits per sample: \t\t various - {sorted(t)} bit")
        else:
            tm.add_title(f" Bits per sample: \t\t {t.pop()} bit")

        tm.append_empty_line()
        tm.add_title(dr14.get_name_version())

        tm.append_closing_line()
        tm.end_foot()

        tm.end_table()

        return tm.write_table()


class WriteLoudness(WriteDr):
    """The loudness report (-t l): each track's integrated loudness and loudness range, and
    those of all tracks together. The DR reports are left as they are."""

    def write_dr(self, drm, tm):
        album_dir = pathlib.Path(drm.dir_name)

        tm.new_table()
        tm.col_cnt = 4

        tm.new_head()
        tm.append_separator_line()
        album_t = drm.meta_data.get_album_title()
        artist = drm.meta_data.get_album_artist()[0]
        if album_t is None:
            tm.add_title(" Analyzed folder:  " + album_dir.name)
        else:
            tm.add_title(" Album: " + album_t)
            if artist is not None:
                tm.add_title(" Artist: " + artist)
        tm.end_head()

        tm.new_tbody()
        tm.append_separator_line()
        tm.append_row(["LUFS", "LRA", "Duration", "Title [codec]"], 'h')
        tm.append_separator_line()
        for i, element in enumerate(drm.res_list):
            if element['dr14'] > dr14.min_dr():
                tm.append_row(loudness_cells(element) + [element['duration'], track_title(drm, i, element)])
        tm.end_tbody()

        tm.new_foot()
        tm.append_separator_line()
        tm.add_title(" Number of files:    " + str(len(drm.res_list)))
        tm.add_title(loudness_line(drm) or " Loudness:  -")
        tm.append_empty_line()
        tm.add_title(dr14.get_name_version())
        tm.append_closing_line()
        tm.end_foot()

        tm.end_table()

        return tm.write_table()
