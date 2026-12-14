#!/usr/bin/env bash
# W5PL FT-897D network radio - voice with your headset (Linux). Untested on real Linux.
# Pick your headset as the default output and input in the sound settings first. Opens the web panel; hold PTT (or Space) to talk.
# Radio: use DIG mode (USER-U) - the 897 only takes rear DATA-jack audio in DIG/PKT modes.
# (The panel's Start/Stop voice client buttons are not set up on Linux: start and stop it here.)
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$HERE/ft897.sh" --voice --open-panel "$@"
