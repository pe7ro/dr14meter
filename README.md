dr14meter is a command-line tool for computing the dynamic range of your music, following the procedure described by the Pleasurize Music Foundation. 

It is based on [simon-r/dr14_t.meter](https://github.com/simon-r/dr14_t.meter) which has not been updated for a while now.
The goal is to provide bugfixes and occasional updates to the tool.

For more info visit: <https://github.com/pe7ro/dr14meter>

Installation packages available at pypi: <https://pypi.org/project/dr14meter/>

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

### License ###

GPL-3.0-or-later, see [LICENSE](https://github.com/pe7ro/dr14meter/blob/master/LICENSE).
Based on [dr14_t.meter](https://github.com/simon-r/dr14_t.meter) by Simone Riva.

### Introduction to DR14 T.meter ###

DR14 T.meter is a free and open source command line tool for computing the Dynamic Range of your music 
according to the procedure used in the off-line meter released by the Pleasurize Music Foundation. 
[Link to the procedure's definition in PDF article](http://www.dynamicrange.de/sites/default/files/Measuring%20DR%20ENv3.pdf)
or
[from web archive](https://web.archive.org/web/20180917133436/http://www.dynamicrange.de/sites/default/files/Measuring%20DR%20ENv3.pdf)

This tool is very useful to measure how is loud your music and for understanding that a good quality album 
always has also a good dynamic, and it's also useful for understanding the effects of the so called loudness war.

Dr14 t.meter is released under the terms of the  GNU GPLv3 license and  is intended for the Linux users 
that can not use the Windows application released by the Pleasurize Music Foundation or the plugin for Foobar2000.

It is largely tested and has always returned results identical to those of the official off-line meter.

