# Changelog

Notable changes in each release. Versions up to 1.0.16 were released as
[dr14_t.meter](https://github.com/simon-r/dr14_t.meter) by Simone Riva.

## 1.4.1 — 2026-12-19

- With the local database on, a cue sheet whose `REM DATE` is a full date (`2003-05-12`)
  stopped the whole scan with a traceback, before that folder's reports. The database now
  stores its year, as it does for audio files' date tags.
- A folder whose results can't be written to the local database no longer stops the scan: the
  error names the folder and the database, the reports are written, the scan goes on, and the
  run exits with 1. The closing message says "Some results could not be written" (it said
  "reports").
- On Windows, `--enable_database` wrote the database's path into `dr14.cfg` and printed it
  with a `/` before the file name (`C:\…\db/dr14_database.db`).
- The tests pass with ffmpeg 9.1. Three of them failed in their setup: its FLAC encoder refuses
  a 1-sample block, and its AAC encoder no longer overshoots full scale on a square wave.

## 1.4.0 — 2026-12-18

Values change in this version: the DR of most lossy files of loud masters goes up, and files
that aren't at 44.1 kHz can move by one. See
[Decoding audio](https://github.com/pe7ro/dr14meter/wiki/Decoding).

- ffmpeg decodes files to 32-bit floating point at their own sample rate (`.wav` files are
  still read directly). It decoded them to 16 bit at 44.1 kHz: lossy files of loud masters
  decode to samples above full scale, which 16 bit clipped, so their DR read low, often by 1
  or 2 and up to 3, and their peak showed 0 dB; files at other rates were resampled, which
  moved channel values by up to 0.5 dB. The peak of a lossy file can now be above 0 dB.
  16-bit lossless files at 44.1 kHz keep their DR.
- A block is 132480 samples at 44.1 kHz, as before, and that length scaled to the rate at other
  rates (144196 at 48 kHz), so blocks last equally long at every rate. `.wav` files at other
  rates had blocks of exactly 3 s.
- Integer samples are divided by 2^(bits−1) (32768 at 16 bit), the full scale of floating-point
  samples; they were divided by 2^(bits−1)+1. Peak and RMS move by 0.0003 dB, DR doesn't change.
- Tracks are measured block by block while they are decoded, instead of after decoding the
  whole track: a worker needs about 65 MB at any track length and sample rate, less than
  before. The analysis options (`--hist`, `--compress`, ...) still read the whole track.
- `--loudness` measures each track's integrated loudness (LUFS) and loudness range (LRA)
  after EBU R128 and adds them as two columns to the reports, with a line for all tracks
  together below the DR value. `-t l` writes them into a report of their own,
  `dr14-loudness.txt`, and leaves the DR reports as they are. Without these options the reports
  keep their layout.
- `-t` takes several letters: `-t tl` writes the text report and the loudness report.
- 32- and 64-bit floating-point `.wav` files are read; RF64 files (WAV over 4 GB) and WAV files
  with ADPCM, A-law or mu-law samples are decoded through ffmpeg. They were refused.
- The local database identifies a track by a hash of its decoded samples, which changed with
  the decoding: a track measured again is stored as a new track.
- `--compress` clips samples above full scale when it writes the 16-bit result; they wrapped
  around.
- numpy 1.19 or later is required, the oldest version the tests run with.
- Results are written to the local database on Windows with the default collection folder
  ("any", stored as `/`): on Windows `/` was taken as the current drive's root, so no folder
  was in it. A collection folder is now compared as a folder, not as the start of a path:
  `/music` no longer takes in `/music2`.

## 1.3.1 — 2026-12-18

Tagged on GitHub only, not released on PyPI; 1.4.0 includes its fixes.

- The config folder is created with its parents: the first run stopped with an error when
  `$XDG_CONFIG_HOME` (or `~/.config`, on Windows `%USERPROFILE%\.config`) didn't exist yet.
- 8-bit `.wav` files are read as the unsigned samples they are, with full scale 2^7; they were
  read as signed and gave DR0. Their DR, peak and RMS change, and so does their hash in the
  local database.
- `--tag` no longer aborts the run on `.wav`, `.wma` or `.ac3` files. It writes the DR into
  every format whose tags mutagen can write: WAV, AIFF, WMA, WavPack and `.oga` files are
  tagged too. A file whose format has no tags (AC3, WebM, Matroska, ...) gets a message, and the
  run goes on.
- `--tag` on `.m4a` and `.mp4` files writes the DR as a freeform `----:com.apple.iTunes:DR`
  item, the usual form of a custom MP4 tag. It was written as an item named `DR\0\0`, which
  tag readers don't recognize.
- `--tag` with `--files_list` tags each file in its own folder; it looked for the files in the
  root folder.
- Without mutagen, `--tag` says that mutagen is needed instead of stopping with an ImportError.
- Writing to the local database no longer crashes.
- `-q` errors exit with 1: no database, an unknown query, and a limit that isn't a number
  (`-q top ten`, which raised a traceback). They exited with 0.
- `-q` tables: the separator lines fit the title instead of widening the columns, and queries
  with more than five columns no longer fail.
- Report files are written in UTF-8 on every system. On Windows they used the locale's code
  page, so a title outside it failed with "Could not write the report".
- Reports and console tables end their lines with `\r\n` on Windows; they ended with `\r\n\r`.
- `--compress` writes its result into the temporary folder, as intended; it wrote next to the
  input file.
- `--hist`, `--compress` and the other analysis options work without ffprobe, or with a file
  ffprobe can't read; they only lack the track title then.

## 1.3.0 — 2026-12-17

- Fixed files with more than two channels, and `.wav` files with a `WAVE_FORMAT_EXTENSIBLE`
  header (multichannel, 24- and 32-bit files from ffmpeg and many DAWs), failing on
  Python 3.9–3.11 with "unknown format: 65534". dr14meter reads WAV headers itself now,
  instead of with the `wave` module.
- 24-bit `.wav` files are read; they failed ("data type 'int24' not understood").
- Decoding writes no temporary WAV file per track any more: ffmpeg's output is read through a
  pipe. The DR values are unchanged.
- A file that ffmpeg can't decode, or whose stream ffprobe can't describe, fails alone with a
  message; it used to abort the whole run, including `-r`.
- A `.wav` file whose header claims more data than the file holds is read up to its end.
  Floating-point, ADPCM and RF64 `.wav` files are refused with a message that says why.
- Removed `compute_drv.py`, an experimental measure nothing called.
- The DR computation is about ten times faster, and ffprobe reads several files' tags at once;
  a folder scan takes a little over half the time it did.
- The DR is computed on the decoded integer samples, without a floating-point copy of the
  track, and ffmpeg's output is read in a few large reads. A scan needs about half the memory
  it did. The reports are unchanged.
- A recursive scan (`-r`) measures all folders with one set of threads: the next folders'
  tracks start while the current folder finishes, so no thread waits at the end of a folder.
  Each folder's console lines stay together, and its tracks are listed in file order. With the
  changes above, a recursive scan of album folders takes about 15 % less time.
- A recursive scan goes through the folders in sorted order, each folder right before its
  subfolders; it took them in the order the file system listed them.
- The RMS column is exact: it read low on long tracks, by up to 0.16 dB on four-minute tracks,
  because of float32 rounding. DR values are unchanged.
- DR is never negative: a channel whose loudest blocks' RMS (scaled by √2) exceeds its peak, as
  in heavily clipped audio, now counts as DR 0, and a track or album can't show `DR-3`.
- New unofficial options `--weight_album_by_length` and `--weight_channels_by_loudness`; with
  them the reports say "Weighted DR value".
- A track whose last block is a single sample no longer fails.
- The album DR is the mean of the tracks' unrounded DR values, rounded once. It was the mean of
  the rounded track values, which can differ by 1 when that mean lies near .5: tracks of DR 6.4,
  6.4 and 7.4 now give DR7 instead of DR6. `--weight_album_by_length` uses the unrounded values
  too.
- Halves round up: a value of exactly 6.5 is DR7. Python's rounding took halves to the even
  neighbour (6.5 to DR6, 7.5 to DR8). With unrounded values exact halves are rare.
- More file types: AIFF (`.aif`, `.aiff`, `.aifc`), `.aac`, `.mka`, `.webm`, `.caf`, `.w64`,
  `.mp2`, `.tta`, `.mpc`, `.spx` and `.tak`. Extensions match in any letter case; files such as
  `.FLAC` were skipped.
- A folder scan skips files with a video stream, with a notice; cover art doesn't count. So an
  `.mp4` music video in a scanned folder, measured until now, is skipped by default.
  `--include_video`, or `[input] include_video = yes` in `dr14.cfg`, measures the audio of
  video files, including video containers such as `.mkv`, `.mov` and `.avi`. Files named
  explicitly, with `-f` or in a `--files_list`, are always measured.

## 1.2.0 — 2026-12-17

The first release on PyPI since 1.1.5. It includes the changes of 1.1.6, which was only
tagged on GitHub.

- Added a persistent `[output] report_prefix` setting in `dr14.cfg` for the text report's
  filename (#10). An empty value writes `DR<N>.txt`; the default `dr14-DR<N>.txt` is
  unchanged. A quoted value keeps its spaces. Control characters, characters forbidden in
  Windows file names and prefixes over 100 bytes are refused with an error that names the
  config file. `--skip` recognizes the configured names and legacy `dr14*.txt` reports.
- A report file that can't be written is now an error: it is no longer listed as written,
  the error shows with `--quiet` too, the scan goes on with the next folder, and the exit
  code is 1.
- The exit code is 1 when the input path or the `-o` directory doesn't exist, and
  `python -m dr14meter` now returns the exit code too.
- Fixed `--compress` crashing with numpy 2 (`ndarray.tostring` was removed). It no longer
  prints debug values to stdout.
- Fixed `--plot_track_dst` crashing on mono files and drawing the second channel in every plot.
- Fixed the local database: two albums by a new artist in one run crashed the insert, and an
  error during a write left a lock held so later writes hung. Connections are now closed.
- Fixed the notice for a folder without write permission: it named the temp dir instead of
  the folder.
- Fixed the `-q` error messages: they printed "Error: Error:" and a Python function's repr
  instead of the command name. Without a database, `-q` now points to `--enable_database`.
- `--plot_track` and `--spectrogram` no longer use the deprecated `pylab` module.
- Added automated tests (`python -m pytest`, see `INSTALL.md`).
- README: short installation, usage and license sections.
- Removed the man page (`man/`). It was outdated and wasn't installed by pip or pipx;
  `dr14meter --help` lists all options.

## 1.1.6 — 2026-09-30 (tagged on GitHub, not published on PyPI)

- Added support for single-file albums with a cue sheet: a folder with exactly one audio file
  and one `.cue` is measured per track, as the cue sheet describes (#9, thanks arigit).
- Added `ROADMAP.md`: planned changes, conventions and known issues.
- Removed the Debian packaging (`debian/`). It was outdated and could no longer be built;
  install with `pipx install dr14meter` (see `INSTALL.md`). Its release history is kept below.

## 1.1.5 — 2025-11-29

- Added `--skip`: ignore folders that already contain a `dr14*` report.
- Tracks are scanned in threads instead of processes, so the report no longer misses
  tracks shown in the console (#6).
- Ogg files are decoded with ffmpeg; `oggdec` is no longer needed.
- Fixed a crash with numpy 2.3+, which removed `numpy.fromstring` (#7, thanks tnpapa).
- mutagen is only imported when `--tag` is used.
- The exit code is 0 on success (it used to be the number of scanned files).
- Code cleanup and documentation updates.

## 1.1.4 — 2025-02-10

- Fixed ffmpeg not being found in PATH on Windows (#5).
- Removed avconv/avprobe support and Python 2 code.

## 1.1.3 — 2025-01-30

- Fixed ffmpeg not being found on Windows (#4).
- Minor metadata fix; fixed links in the README.

## 1.1.2 — 2024-12-19

- Fixed the "unsupported encoder" error with mp3 files (#3).
- Fixed an exception in `--plot_track` (#2).
- Moved the database and plotting code into subpackages; removed duplicate code.

## 1.1.1 — 2024-12-05

- Fixed `--spectrogram`, `--plot_track_dst`, `--lev_hist` and `--dyn_vivacity`.

## 1.1.0 — 2024-12-04

First release as dr14meter.

- Renamed the package to `dr14meter` and published it on PyPI; switched from `setup.py`
  to `pyproject.toml`; removed the online version check.
- The report states explicitly when tracks have different sample rates or bit depths.
- Fixed `--hist` (#1).
- Includes the dr14_t.meter work that was never released after 1.0.16: a local DR database
  with queries (`--enable_database`, `-q`, `--dump_database`), Opus, WavPack and DSD
  (`.dsf`, `.dff`) support, the `--tag` option, correct bit depth for 24-bit FLAC, a fix for
  the inverted `-d/--dr_database` flag, XDG config directory support, and Python 3 as the
  default interpreter.

## 1.0.16 — 2015-01-02

- Bug fix.

## 1.0.15 — 2014-11-25

- Added avconv and AC3 support.

## 1.0.14 — 2013-11-17

- Fixed a problem on macOS.

## 1.0.13 — 2013-04-27

- Use the Linux-style command on every non-Windows platform.

## 1.0.12 — 2012-11-26

- Fixed an encoding problem in quiet mode and a problem with unusual tracks
  (dr14_t.meter issues 9 and 10).

## 1.0.11 — 2012-10-28

- Fix for Python 3.3.

## 1.0.10 — 2012-09-23

- Added the track plot with zoom and scroll.

## 1.0.5 — 2012-09-12

- Much faster computation; fixed UTF-8 file names with Python 2.

## 1.0.0 — 2012-09-07

- 24-bit audio support.
- New features: dynamic compressor, spectrogram, level histogram, dynamic vivacity graph,
  file list scanning, quiet mode.

## 0.9.5 — 2012-08-20

- scipy is no longer required; added the dynamic histogram (beta).

## 0.9.0 — 2012-08-10

- Output compatible with the DR database, multi-core computing by default, MediaWiki table.

## 0.8.5 — 2012-02-17

- Bug fix.

## 0.8.4 — 2012-02-16

- Bug fix.

## 0.8.3 — 2012-02-13

- Options to skip writing the output file and to print the result on the console.

## 0.8.2 — 2012-02-09

- Fixed the extended table output and the track number layout.

## 0.8.1 — 2012-02-02

- Recursive scan; fixes.

## 0.8.0 — 2012-01-20

- ALAC support; extended table format.

## 0.7.3 — 2012-01-02

- Track duration, online test version, improved output tables.

## 0.6.0 — 2011-12-16

- Initial release.
