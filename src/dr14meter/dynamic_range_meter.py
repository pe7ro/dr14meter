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
import concurrent.futures
import os
import pathlib

from dr14meter.compute_dr14 import DrMeasure, round_dr, to_float
from dr14meter.audio_file_reader import DecodeError, open_stream
from dr14meter.audio_track import AudioTrack, StructDuration
from dr14meter.read_metadata import RetrieveMetadata, has_video_stream
from dr14meter.write_dr import WriteDr, WriteDrExtended, WriteLoudness
from dr14meter.audio_math import Sha1Frames
from dr14meter.cue_sheet import CueSheet, CueParseError
from dr14meter.database.database import dr_database_singletone
from dr14meter.dr14_config import get_collection_dir, get_db_path
from dr14meter.dr14_global import min_dr
from dr14meter.loudness import album_loudness
from dr14meter.out_messages import captured_msgs, print_err, print_msg, print_out, flush_msg


def in_collection_dir(folder, coll_dir):
    """True when folder is the local database's collection folder or inside it.

    "/" (what the setup stores for "any"), "any" and an empty value mean every folder, on
    Windows too, where "/" is only the current drive's root.
    """
    if coll_dir.strip() in ('', '/', 'any'):
        return True
    coll = os.path.normcase(os.path.realpath(coll_dir))
    folder = os.path.normcase(os.path.realpath(folder))
    try:
        return os.path.commonpath([coll, folder]) == coll
    except ValueError:  # different drives on Windows
        return False


class DynamicRangeMeter:

    def __init__(self, weight_album=False, weight_channels=False, include_video=False, loudness=False):
        self.res_list = []
        self.dir_name = ''
        self.dr14 = 0
        # unofficial options: the album DR weighted by track length, and the DR of a track with
        # more than two channels weighted by the channels' loudness
        self.weight_album = weight_album
        self.weight_channels = weight_channels
        # measure the audio of video files too (.mkv, .mp4 with a video stream, ...)
        self.include_video = include_video
        # True when a weighting changed something, so the reports don't call the value official
        self.weighted = False
        # measure the loudness (LUFS, LRA) too; the album's is set by compute_album_dr()
        self.loudness = loudness
        self.album_loudness = None
        self.meta_data = RetrieveMetadata()
        self.__write_to_local_db = False
        self.coll_dir = get_collection_dir()

    def write_to_local_db(self, f=False):
        self.__write_to_local_db = f

    def scan_file(self, file_name):
        file_name = pathlib.Path(file_name)
        res = run_mp(file_name, weight_channels=self.weight_channels, loudness=self.loudness)
        if not res['fail']:
            self.dr14 = self.dr14 + res['dr14']
            self.res_list.append(res)
            self.weighted = self.weight_channels and res['channels'] > 2
        return not res['fail']

    def dr_label(self):
        return "Weighted DR value" if self.weighted else "Official DR value"

    def compute_album_dr(self):
        """Set self.dr14 to the album DR of self.res_list and return the number of tracks
        counted: the mean of the tracks' unrounded DRs, rounded; with weight_album each track
        counts by its length."""
        counted = [d for d in self.res_list if d['dr14'] > min_dr()]
        self.weighted = ((self.weight_album and len(counted) > 1)
                         or (self.weight_channels and any(d['channels'] > 2 for d in counted)))
        loudness = [d['loudness'] for d in counted if d.get('loudness') is not None]
        self.album_loudness = album_loudness(loudness) if loudness else None
        if not counted:
            self.dr14 = 0
            return 0
        total = sum(d['duration_sec'] for d in counted)
        if self.weight_album and total > 0:
            dr = sum(d['dr_unrounded'] * d['duration_sec'] for d in counted) / total
        else:
            dr = sum(d['dr_unrounded'] for d in counted) / len(counted)
        self.dr14 = round_dr(dr)
        return len(counted)

    def write_to_local_database(self):
        """Store the results in the local database, if it is on and the folder is in the
        collection folder; False if that failed (the error is printed)."""
        if not (self.__write_to_local_db and in_collection_dir(self.dir_name, self.coll_dir)):
            return True
        try:
            WriteDr().write_to_local_dr_database(self)
        except Exception as e:
            # one folder's failed write doesn't stop the scan; the next folder needs the
            # insert session closed
            dr_database_singletone().get().abort_insert_session()
            where = f'"{self.dir_name}"' if self.dir_name else 'the listed files'
            print_err(f'Could not write the results of {where} to the local database '
                      f'{get_db_path()}: {type(e).__name__}: {e}')
            return False
        return True

    def fwrite_dr(self, file_name, tm, ext_table=False, std_out=False, append=False, dr_database=True,
                  loudness_report=False):
        """Write the DR report, or with loudness_report the loudness report, as the table tm
        into file_name or to the standard output; False if the file could not be written."""

        if loudness_report:
            wr = WriteLoudness()
        else:
            wr = WriteDrExtended() if ext_table else WriteDr()
        wr.set_loudness_war_db_compatible(dr_database)

        self.table_txt = wr.write_dr(self, tm)

        if std_out:
            print_out(self.table_txt)
            return

        file_mode = "a" if append else "w"
        file_name = pathlib.Path(file_name)

        try:
            with file_name.open(file_mode, encoding='utf-8') as f:
                f.write(self.table_txt)
            return True
        except Exception as exc:
            # print_err: --quiet silences print_msg, and a lost report must not go unnoticed.
            print_err(f"Could not write the report {file_name}: {exc}")
            return False


    def scan_mp(self, dir_name=None, thread_cnt=None, files_list=None):
        """Measure the tracks of the folder dir_name (or of its cue album), or the files of
        files_list, with thread_cnt threads, and the album DR; return the number of tracks
        measured, or -1 if dir_name is not a folder."""
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, thread_cnt or 1)) as pool:
            return self.queue_scan(pool, dir_name, files_list).finish()

    def queue_scan(self, pool, dir_name=None, files_list=None):
        """scan_mp() in two steps: queue the tracks in pool, a ThreadPoolExecutor, and return a
        QueuedScan whose finish() does the rest. Nothing is printed until finish(), so a
        recursive scan can queue the next folders while it finishes this one."""
        self.dr14 = 0

        if not files_list:
            dir_name = pathlib.Path(dir_name)
            if not dir_name.is_dir():
                return QueuedScan(0, lambda: -1)

            cue_files = sorted(p for p in dir_name.glob('*') if p.suffix.lower() == '.cue')
            audio_files = sorted(p for p in dir_name.glob('*') if AudioTrack.is_scanned(p, self.include_video))

            if len(cue_files) == 1 and len(audio_files) == 1:
                return self.queue_cue(pool, dir_name, cue_files[0], audio_files[0])

            files_list = sorted(dir_name.glob('*'))
            self.dir_name = str(dir_name)
        else:
            files_list = sorted(pathlib.Path(x) for x in files_list)

        job_queue = [x for x in files_list if AudioTrack.is_scanned(x, self.include_video)]
        # #6 DR14 Report File Missing Tracks That Appear in Console Output: threads, not processes
        futures = [pool.submit(with_captured_msgs, self.probe_and_measure, x) for x in job_queue]

        def finish():
            results = []
            for future in futures:
                res, lines = future.result()
                for line in lines:
                    print_msg(line)
                flush_msg()
                results.append(res)

            self.res_list = [x for x in results if not x['fail']]
            succ = self.compute_album_dr()

            self.meta_data.read_dir_metadata([(path, res.pop('probe')) for path, res in zip(job_queue, results)
                                              if not res.get('skipped')])
            return succ

        return QueuedScan(len(futures), finish)

    def probe_and_measure(self, path: pathlib.Path):
        """run_mp() for a file of a folder scan or files list, after reading its tags with
        ffprobe (kept in 'probe'). Without include_video a file with a video stream is skipped."""
        probe = self.meta_data.probe_file(path)
        if not self.include_video and has_video_stream(probe):
            print_msg(f"{path.name}: skipped, it has a video stream (--include_video measures it)")
            flush_msg()
            return {'file_name': path.name, 'fail': True, 'skipped': True, 'probe': probe}
        res = run_mp(path, weight_channels=self.weight_channels, loudness=self.loudness)
        res['probe'] = probe
        return res

    def queue_cue(self, pool, dir_name, cue_path: pathlib.Path, audio_path: pathlib.Path):
        """queue_scan() for a folder with a single audio file and a cue sheet: each track of the
        cue sheet is cut from the file and measured."""

        self.dr14 = 0
        self.dir_name = str(dir_name)

        try:
            cue = CueSheet(cue_path)
        except CueParseError as e:
            message = f"- fail - invalid cue sheet [{cue_path.name}]: {e}"

            def fail():
                print_msg(message)
                return 0
            return QueuedScan(0, fail)

        jobs = []
        for tr, start, end in cue.track_ranges():
            virtual_name = f"{tr['track_nr']:02d} - {tr['title'] or audio_path.stem}"
            jobs.append((audio_path, start, end, virtual_name))

        futures = [pool.submit(with_captured_msgs, run_mp_cue, j, weight_channels=self.weight_channels,
                               loudness=self.loudness)
                   for j in jobs]

        def finish():
            print_msg(f"> Scan Cue: {cue_path.name}  ({audio_path.name}, {len(jobs)} tracks) \n")

            results = []
            for future in futures:
                res, lines = future.result()
                for line in lines:
                    print_msg(line)
                results.append(res)

            # the tracks, in track order, aligned to this album's longest title
            name_width = max((len(x['file_name']) for x in results if not x['fail']), default=0)
            for x in results:
                if x['fail']:
                    print_msg(f"- fail - {x['file_name']}")
                else:
                    print_msg(f"{x['file_name']:<{name_width}s}   DR {int(x['dr14'])}")
            flush_msg()

            self.res_list = [x for x in results if not x['fail']]

            succ = self.compute_album_dr()

            durations_sec = {x['file_name']: x.get('duration_sec') for x in self.res_list}
            self.meta_data.scan_cue_metadata(cue, audio_path, [j[3] for j in jobs], durations_sec)

            return succ

        return QueuedScan(len(futures), finish)


class QueuedScan:
    """The tracks of a scan, queued in a pool: jobs is their number, finish() waits for them,
    prints their messages in order and returns what scan_mp() returns."""

    def __init__(self, jobs, finish):
        self.jobs = jobs
        self.finish = finish


def with_captured_msgs(fn, *args, **kwargs):
    """fn(*args, **kwargs) and the lines it printed with print_msg(), which aren't printed."""
    with captured_msgs() as lines:
        return fn(*args, **kwargs), lines


def measure_track(file_name, start=None, end=None, weight_channels=False, loudness=False):
    """Decode the file, or its part from start to end (seconds), and measure it block by block,
    without holding the whole track: the result's fields, or None if it can't be decoded (the
    reason printed with print_msg). With loudness, ffmpeg measures the loudness on the way:
    'lufs' and 'lra' (None if ffmpeg gave none) and 'loudness', a TrackLoudness."""
    file_name = pathlib.Path(file_name)
    if file_name.suffix.lower() not in AudioTrack.FORMATS:
        return None
    hash_frames = Sha1Frames()
    try:
        with open_stream(file_name, start, end, loudness) as stream:
            measure = DrMeasure(stream.channels, stream.rate)
            while True:
                y = to_float(stream.read(measure.block_samples), stream.scale)
                hash_frames.add(y)
                if len(y) < measure.block_samples:
                    measure.add_last(y)
                    break
                measure.add_block(y)
    except DecodeError as exc:
        print_msg(f'{file_name.name}: {exc}')
        return None

    dr, dB_peak, dB_rms = measure.result(weight_channels)
    duration = StructDuration()
    duration.set_samples(measure.n, stream.rate)
    res = {
        'dr14': round_dr(dr),
        'dr_unrounded': dr,
        'dB_peak': dB_peak,
        'dB_rms': dB_rms,
        'duration': duration.to_str(),
        'duration_sec': measure.n / stream.rate,
        'channels': stream.channels,
        'sha1': hash_frames.hexdigest(AudioTrack.ext_code(file_name)),
        'fail': False,
    }
    if loudness:
        res['loudness'] = stream.loudness
        res['lufs'] = stream.loudness.integrated
        res['lra'] = stream.loudness.lra
    return res


def run_mp(full_file: pathlib.Path, weight_channels=False, loudness=False):
    res = measure_track(full_file, weight_channels=weight_channels, loudness=loudness)
    if res is None:
        print_msg(f"- fail - {full_file}")
        return {
            'file_name': full_file.name,
            'fail': True,
        }

    print_msg(full_file.name + ": \t DR " + str(int(res['dr14'])))
    flush_msg()
    return {'file_name': full_file.name, 'path': str(full_file), **res}


def run_mp_cue(job, weight_channels=False, loudness=False):
    full_file, start, end, virtual_name = job

    # printed by the caller, once all tracks are back, so the console
    # output can stay in track order instead of thread-completion order
    res = measure_track(full_file, start, end, weight_channels, loudness)
    if res is None:
        return {
            'file_name': f"{virtual_name} [{full_file.name} {start}-{end}]",
            'fail': True,
        }
    return {'file_name': virtual_name, **res}
