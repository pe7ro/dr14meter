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

import pathlib
import sys

from dr14meter import dr14_global
from dr14meter.out_messages import print_msg

# the freeform MP4 atom of the DR tag (custom MP4 tags have a "mean" and a "name")
MP4_DR_KEY = '----:com.apple.iTunes:DR'


class Tagger:
    """Writes each track's DR into its file's tags, as "DR" (TXXX:DR in ID3 tags)."""

    def write_dr_tags(self, dr):

        if not dr14_global.test_mutagen("Tagging"):
            sys.exit(1)

        for item in dr.res_list:
            if 'path' in item:  # the tracks of a cue album are no files of their own
                self.update_track_tags(item)

    def update_track_tags(self, item):
        """Write item's DR into the tags of its file; False with a message if it can't."""
        import mutagen
        from mutagen.id3 import ID3, TXXX
        from mutagen.mp4 import MP4FreeForm, MP4Tags

        path = pathlib.Path(item['path'])
        value = str(item['dr14'])
        try:
            audio = mutagen.File(path)
            if audio is None:
                print_msg(f"{path.name}: the DR tag was not written: tags of this format are not supported")
                return False
            if audio.tags is None:
                audio.add_tags()
            if isinstance(audio.tags, ID3):
                audio.tags.add(TXXX(encoding=3, desc='DR', text=[value]))
            elif isinstance(audio.tags, MP4Tags):
                audio.tags[MP4_DR_KEY] = [MP4FreeForm(value.encode('ascii'))]
            else:
                audio.tags['DR'] = [value]
            audio.save()
        except (mutagen.MutagenError, OSError, ValueError, TypeError) as exc:
            print_msg(f"{path.name}: the DR tag was not written: {exc}")
            return False
        return True
