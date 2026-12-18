# dr14meter roadmap

Where dr14meter is heading: planned changes, ideas for future versions, and known issues.
Nothing here is a promise; items move into a release once someone works on them.

## Direction

- **Correct numbers first.** Results must stay identical to the official offline meter.
  Any change to decoding or measurement is checked against reference results before release.
- **New output format, old one kept.** A future major version gets a new default report
  format; today's format stays available behind a command-line flag.
- **Work with common library layouts** without preprocessing, starting with single-file
  albums + cue sheets.
- **Fail loudly, not wrongly.** Missing tools and unsupported input are reported; one bad
  file or folder does not abort a recursive scan.

## Output format

### Current format (becomes "legacy")

- Text report `dr14-DR<N>.txt` (`-t t`, the default), plus BBCode, HTML and MediaWiki
  (`-t b|h|w`); extended layout by default, basic with `-b`.
- Modelled on the DR logs of the foobar2000 DR meter and the offline meter, so reports could
  be submitted to the DR database at dr.loudness-war.info. `-d/--dr_database` switches the
  header to `Analyzed: <album> / Artist: <artist>`.
- Columns separated by tabs; the console prints `DR = <N>`.

### Plan

- Make the new format the default in 2.0. A flag (name to decide, e.g. `--legacy-format`)
  reproduces the 1.x output byte for byte, so existing scripts keep working.
- Candidate changes, several already prototyped in the arigit fork (see issue #9):
  - columns padded with spaces instead of tabs
  - footer in foobar2000's order: Samplerate, Channels, Bits per sample, Average bitrate, Codec
  - `kbs` → `kbps`
  - console prints `Official DR value: DR<N>` instead of `DR = <N>`
- Machine-readable output (JSON or CSV) for scripts and library tools.

### Open questions

- Does the DR database still accept submissions, and in which format? If not, who still
  depends on the legacy format?
- Does the legacy flag cover all table types, or only the text report?
- Switch the default in 2.0 directly, or ship the new format as opt-in first?

## Planned features

### Single-file album + cue sheet (issue #9)

Merged from arigit/dr14meter (commit `8defcef`), with fixes on top: the image's own tags no
longer override the cue's album/artist, invalid cue sheets fail only their folder, UTF-16 and
cp1252 cue sheets are read, and parallel tracks get unique temp files.

Follow-ups:

- warn when a folder has several cue or audio files (multi-disc) instead of measuring each
  disc as one track; pair cue and audio via the `FILE` line
- `--tag` on cue albums does nothing: skip with a notice, or tag the album DR on the image
- tracks without a `TITLE` show up as `01 - 01 - Album` in the extended report
- cue sheets embedded in FLAC files
- `-f album.cue`: measure that cue album and print the result, without a report file (a folder
  may hold several cue sheets); a path without `-f` stays a folder

### Multichannel files

Files with more than two channels are measured like stereo ones: a DR value per channel, and
the track's DR is the mean over all channels, LFE included, rounded, as the DR specification
says. It stays the default, so values remain comparable. Quiet channels skew it: a silent
channel counts as DR0 and pulls the mean down, a near-silent one can have a very high DR and
push it up. Details: [Multichannel DR](https://github.com/pe7ro/dr14meter/wiki/Multichannel-DR).

`--weight_channels_by_loudness` weights each channel's DR by the channel's power in its
loudest blocks instead (unofficial; the reports then say "Weighted DR value").

Later:

- per-channel DR and RMS in the extended report
- a notice when a channel is silent or near-silent, since it skews the mean

### Automated tests

`tests/test_*.py` (pytest) check DR values on synthetic audio whose DR follows from the
definition, decoding, folder scans, cue sheets, the command line, `--tag` and the local
database. Still missing: reference files with values from the official meter.

## Ideas

- EBU R128 / LUFS loudness next to DR (e.g. via `pyloudnorm` or ffmpeg's `ebur128` filter)
- floating-point and RF64 (over 4 GB) `.wav` files: refused with an error now; read them
  directly, or decode them through ffmpeg like the other formats
- distinct exit codes: no audio found, ffmpeg missing, invalid path, …
- TOML config instead of the INI `dr14.cfg`
- replace `out_messages.py` with the `logging` module

## Conventions

- New source files start with a one-line license header:
  `# SPDX-License-Identifier: GPL-3.0-or-later`.
  Authors may add their own `# SPDX-FileCopyrightText: <year> <name>` line.
- Existing headers stay as they are; the copyright lines of Simone Riva (dr14_t.meter) and
  other authors are never removed.
- Contributors are credited through git history: merged or cherry-picked commits keep their
  original author, and squashed or reworked code gets a `Co-authored-by:` trailer.

## Known issues

Bugs in the current `master`.

| Problem | Where |
|---|---|
| Non-WAV input is always decoded to 16-bit at 44.1 kHz, while WAV is read at its native format. Lossy files of loud masters decode to samples above full scale, which 16 bit clips: their DR reads low, often by 1 or 2, and their peak shows 0 dB. Resampling moves channel values by about 0.07 dB on average and up to 0.5 dB, which changes a track's DR now and then. See [Decoding audio](https://github.com/pe7ro/dr14meter/wiki/Decoding) | `audio_file_reader.py` `get_cmd_options` |
| `--skip` may miss reports whose `report_prefix` has non-ASCII letters on HFS+ ("Mac OS Extended") drives: they list names decomposed (NFD), while the config is usually composed (NFC), and the match compares them as they are. The matching was probed with an NFD name on Linux; not tested on HFS+ | `dr14_utils.py` `find_report_files` |
| `--tag` and the local database store a weighted DR (`--weight_album_by_length`, `--weight_channels_by_loudness`) like an official one, without saying it was weighted | `tagger.py`, `write_dr.py` |
| The last block of a track leaves out the track's last sample. A track whose length is a multiple of the block length, or one sample more, gets an empty last block that still counts towards the loudest 20 %. Both change a result only in rare cases | `compute_dr14.py` `compute_dr` |
| `-q` queries list only tracks and albums that have an artist (inner joins on the artist tables) | `database/query.py` |
| The local database's default collection folder ("any") is stored as `/`; on Windows no folder starts with it, so nothing is written to the database | `database_utils.py` `local_dr_database_configure`, `dynamic_range_meter.py` `write_to_local_database` |
