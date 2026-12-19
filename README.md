# dr14meter

dr14meter measures the dynamic range (DR) of music from the command line: the DR value of each
track and album, as the Pleasurize Music Foundation's DR specification defines it
([PDF](http://www.dynamicrange.de/sites/default/files/Measuring%20DR%20ENv3.pdf),
[web archive copy](https://web.archive.org/web/20180917133436/http://www.dynamicrange.de/sites/default/files/Measuring%20DR%20ENv3.pdf)).
The higher the value, the more the loud and the quiet parts of the music differ; heavily
compressed masters of the "loudness war" score low.

- Measures a folder, a whole library (`-r`), single files, and albums kept as one file with a
  `.cue` sheet, in the common lossless and lossy formats (FLAC, WAV, ALAC, MP3, AAC, Opus, ...).
- Decodes every file in 32-bit floating point at its own sample rate, so lossy and
  high-resolution files are measured as they are, without clipping or resampling.
- Writes a report per album (`dr14-DR<N>.txt`, and BBCode, HTML and MediaWiki tables) in the
  usual DR log layout; on request also the EBU R128 loudness (LUFS and LRA).
- Can write the DR into the files' tags and keep all results in a local database.
- Results are checked against reference results on real albums before every release that
  changes how files are decoded or measured.

Packages: <https://pypi.org/project/dr14meter/>. Source, issues and the wiki, which explains how
dr14meter decodes and measures: <https://github.com/pe7ro/dr14meter>.

### Installation ###

dr14meter needs [ffmpeg](https://ffmpeg.org/) (with `ffprobe`) in your PATH.

```bash
pipx install dr14meter
# with the optional plots (--hist, --spectrogram, ...) and tagging (--tag):
pipx install "dr14meter[plot,tagging]"
```

Installing from source: see [INSTALL.md](https://github.com/pe7ro/dr14meter/blob/master/INSTALL.md).

### Usage ###

```bash
dr14meter /path/to/album          # scan a folder; writes dr14-DR<N>.txt into it
dr14meter -r /path/to/music       # scan all subfolders too
dr14meter -f /path/to/track.flac  # a single file
dr14meter --help                  # all options
```

A folder with a single audio file and a `.cue` sheet is measured per track, as the cue sheet describes.

A scan measures files with these extensions, in any letter case: `.flac`, `.wav`, `.aif`, `.aiff`,
`.aifc`, `.w64`, `.caf`, `.wv`, `.ape`, `.tta`, `.tak`, `.dsf`, `.dff`, `.mp3`, `.mp2`, `.ogg`,
`.oga`, `.opus`, `.spx`, `.m4a`, `.mp4`, `.aac`, `.mka`, `.webm`, `.mpc`, `.ac3` and `.wma`.
A file with a video stream is skipped with a notice (cover art doesn't count), and video
containers (`.mkv`, `.mov`, `.avi`, `.m4v`, `.wmv`, `.mpg`, `.mpeg`, `.m2ts`, `.mts`, `.vob`,
`.ogv`, `.flv`, `.3gp`) are left out. `--include_video` measures the audio of video files too;
of several audio streams, ffmpeg takes the one with the most channels. Files named explicitly,
with `-f` or in a `--files_list`, are measured either way.

Two unofficial options change how values are combined; the reports then say "Weighted DR value"
instead of "Official DR value":

- `--weight_album_by_length`: each track's DR counts by the track's length in the album DR.
- `--weight_channels_by_loudness`: in a track with more than two channels, each channel's DR counts
  by the channel's power in its loudest blocks, so a quiet or empty channel counts less.

`-t` chooses the reports, one or more letters: `t` text (the default), `b` BBCode, `h` HTML,
`w` MediaWiki, `a` all four, and `l` a loudness report; `-t tl` writes the text and the loudness
report.

Loudness, after EBU R128, is measured only on request:

- `--loudness`: each track's integrated loudness (LUFS) and loudness range (LRA, in LU) as two
  more columns of the reports, and those of all tracks together in a line below the DR value.
- `-t l`: writes them into `dr14-loudness.txt` instead, and leaves the DR reports as they are.

ffmpeg's `ebur128` filter measures them while it decodes, so `.wav` files go through ffmpeg too.
The values of all tracks together are gated over all of them, as if they were one track. A file
whose header sets a playback gain, as Opus files can, is measured with the gain applied.

The text report filename prefix is saved in `~/.config/dr14meter/dr14.cfg`
(or `$XDG_CONFIG_HOME/dr14meter/dr14.cfg` when `XDG_CONFIG_HOME` is an absolute path).
After the first run, add this section to omit the default `dr14-` prefix:

```ini
[output]
report_prefix =
```

If the section already exists, edit its `report_prefix` value instead. An empty value
writes `DR15.txt` for a DR 15 album; `report_prefix = album-` writes `album-DR15.txt`.
Omitting the setting keeps the default `dr14-DR15.txt`. The loudness report takes the same
prefix (`album-loudness.txt`); other output formats keep their filenames.

The value is literal text (`%` included), and spaces around it are dropped. To keep them,
quote the whole value: `report_prefix = "Album - "` writes `Album - DR15.txt`, and `""` is
an empty prefix. Comments go on their own line: an unquoted value containing ` ;` or ` #`
is refused. A prefix may have at most 100 bytes in UTF-8 and must not contain control
characters or any of `/ \ : * ? " < > |`, which Windows, exFAT drives and SMB shares
forbid in file names.
`--skip` recognizes reports using the configured prefix as well as legacy `dr14*.txt`
reports; a loudness report doesn't count. Changing the prefix does not rename or delete existing
reports.

To measure video files in every scan without `--include_video`, add this to the same file:

```ini
[input]
include_video = yes
```

### License and history ###

GPL-3.0-or-later, see [LICENSE](https://github.com/pe7ro/dr14meter/blob/master/LICENSE).

dr14meter began in December 2024 as a fork of [dr14_t.meter](https://github.com/simon-r/dr14_t.meter)
by Simone Riva: its first release, 1.1.0, followed dr14_t.meter 1.0.16, whose versions
[CHANGELOG.md](https://github.com/pe7ro/dr14meter/blob/master/CHANGELOG.md) lists too. It has
been developed independently since. Its main changes since dr14_t.meter 1.0.16:

- Measuring: every file is decoded in 32-bit floating point at its own sample rate, so lossy
  files of loud masters no longer read low and files at other rates are no longer resampled;
  the album DR is the mean of the tracks' unrounded values, and a value of exactly .5 rounds
  up.
- Albums kept as one file with a `.cue` sheet are measured per track; more formats (AIFF, W64,
  TTA, TAK, AAC, Musepack, ...), and floating-point and RF64 WAV files.
- Loudness after EBU R128 (LUFS, LRA) on request, a configurable report file name, `--skip` for
  folders already measured, and video files left out of scans unless asked for.
- A file or folder that fails no longer stops a recursive scan.
- Faster and leaner: tracks are measured block by block while they are decoded, and the
  folders of a recursive scan share one set of threads.
- Windows support, Python 3.9 to 3.15 and numpy 2, with automated tests on Linux and Windows.
- Its own command and package name, `dr14meter`, and its own settings folder, so it can be
  installed beside dr14_t.meter.
