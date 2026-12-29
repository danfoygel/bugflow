#!/bin/bash
# Delays a plugged-in Mac's sleep, lid closed, until the Claude sessions going are done: bugflow's, and the Claude
# desktop app's. `bugflow lid on` copies it to /Library/PrivilegedHelperTools and has launchd run that copy as root
# (bugflow.lid): only root may set pmset's disablesleep, and root never runs a file from the checkout, which the fixer
# and any session can write.
#
# The sessions' own caffeinate isn't enough: the lid is mostly closed on battery and the Mac plugged in after, when it's
# already asleep. Plugging in wakes it for a few seconds, and this has to act within them: hence a look every 2 seconds
# rather than a launchd interval.
#
#   lid.sh <Claude Code's sessions folder> [<seconds between looks>] [<seconds to stay awake after the last session>]
set -u
sessions=$1
pause=${2:-2}
# Over the gaps between a run's sessions (a fix, then its risk check).
linger=${3:-30}
held=""   # the disablesleep last set here: 1, 0, or empty before the first
until=0   # when the last session seen stops counting, in this shell's SECONDS

# bin/bugflow runs each session under a `caffeinate -i -s` (KEEP_AWAKE). Anchored: a session's own command line may
# quote it.
fixing() { pgrep -f '^([^ ]*/)?caffeinate -i -s ' >/dev/null; }
# Claude Code keeps a <pid>.json per open session, whose status is "busy" during a turn ("idle" once it's done). Not
# documented: without it, only bugflow's sessions count. The process is checked too, as one that was killed leaves its
# file behind.
desktop_busy() {
    local file pid text
    for file in "$sessions"/[0-9]*.json; do
        [ -f "$file" ] || continue
        # Read once: it may be rewritten at any moment, and two reads could mix the old and the new.
        text=$(cat "$file" 2>/dev/null)
        grep -q '"entrypoint": *"claude-desktop"' <<<"$text" || continue
        grep -q '"status": *"busy"' <<<"$text" || continue
        pid=${file##*/}; pid=${pid%.json}
        case "$(ps -o command= -p "$pid" 2>/dev/null)" in claude|claude\ *|*/claude|*/claude\ *) return 0 ;; esac
    done
    return 1
}
working() { fixing || desktop_busy; }
lid_closed() { ioreg -r -k AppleClamshellState -d 1 | grep -q '"AppleClamshellState" = Yes'; }
# Someone may be using a closed Mac through one.
external_display() { ioreg -r -c DCPAVServiceProxy -w0 | grep -q '"Location" = "External"'; }

# A stop (`bugflow lid off`, a shutdown) must not leave a Mac that never sleeps.
trap 'pmset -a disablesleep 0; exit 0' TERM INT HUP

while :; do
    # An answer that names no source changes nothing.
    case "$(pmset -g batt 2>/dev/null)" in
        *"drawing from 'AC Power'"*)
            if working; then until=$((SECONDS + linger)); want=1
            elif [ "$SECONDS" -lt "$until" ]; then want=1
            else want=0
            fi ;;
        *"drawing from '"*) want=0 ;;
        *) want=$held ;;
    esac
    # Remembered only once it took, so one that failed is tried again.
    if [ "$want" != "$held" ] && pmset -a disablesleep "$want"; then
        was=$held; held=$want
        echo "$(date '+%F %T') disablesleep $want"
        # The lid closed while it was held: no lid event is coming to put it to sleep, and unplugged it may be in a bag.
        if [ "$was" = 1 ] && lid_closed && ! external_display; then
            echo "$(date '+%F %T') lid closed: sleeping"
            pmset sleepnow
        fi
    fi
    sleep "$pause"
done
