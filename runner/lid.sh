#!/bin/bash
# Delays this Mac's sleep, lid closed, until the Claude sessions going are done: bugflow's, and the Claude desktop
# app's. Plugged in, for as long as they take; on battery, for a minute after the lid closes, to plug it in. `bugflow
# lid on` copies it to /Library/PrivilegedHelperTools and has launchd run that copy as root (bugflow.lid): only root may
# set pmset's disablesleep, and root never runs a file from the checkout, which the fixer and any session can write.
#
# The sessions' own caffeinate isn't enough: closing the lid sleeps the Mac whatever it says. disablesleep has to be on
# already when the lid closes, so it's on while a session works, lid open or not. Plugging in a Mac that's already
# asleep wakes it for a few seconds, and this has to act within them: hence a look every 2 seconds rather than a launchd
# interval.
#
#   lid.sh <Claude Code's sessions folder> [<seconds between looks>] [<seconds to stay awake after the last session>]
#          [<seconds to stay awake closed on battery>] [<seconds not to hold it once too hot>]
#          [<macOS's power logs folder>] [<seconds to stay awake after the last session, plugged in>]
# BUGFLOW_LID_PAUSED: a file that's there while it's paused (`bugflow lid pause`), when it never holds the Mac awake.
# Only looked for, never read: it's the owner's, not root's.
set -u
sessions=$1
pause=${2:-2}
# Over the gaps between a run's sessions (a fix, then its risk check).
linger=${3:-30}
grace=${4:-60}
cooldown=${5:-600}
powerlogs=${6:-/var/log/powermanagement}
# Awake with nothing to do, its fans cool it. Put to sleep hot, it's woken by the network moments later, and macOS, which
# allows a sleeping Mac less heat in those wakes, logs a thermal emergency.
airing=${7:-300}
paused=${BUGFLOW_LID_PAUSED:-}
low=10    # on battery with this % left or less, never held: whether disablesleep stops low-battery sleep too isn't known
held=""   # the disablesleep last set: 1, 0, or empty before the first
# Still set from a helper that was killed, and that launchd started this one after: this one's to let go of.
pmset -g 2>/dev/null | grep -qE 'SleepDisabled[[:space:]]+1' && held=1
last=""   # when a session was last seen, in this shell's SECONDS (which go on through sleep); empty before the first
opened="" # 1 if the Mac was held or had a session going at the last look with the lid open, and at each since it closed
closed="" # when the lid was first seen closed on battery, in SECONDS; empty while it's open or plugged in
cool=0    # until when, in SECONDS, a Mac that got too hot closed isn't held
heats=""  # the thermal emergencies in today's power log at the last look, while closed; empty before the first
dark=""   # 1 once the screen was turned off for this closing of the lid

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

# Whether this Mac is too hot to go on working closed: macOS rates its thermal pressure trapping (3) or sleeping (4), past
# the "heavy" (2) of a long build; or it logged a thermal emergency since the last look, which would have put it to
# sleep had it not been held. The log is read directly, as `pmset -g log` takes seconds; its format isn't documented, and
# without it only the pressure counts.
too_hot() {
    local level count before=$heats
    count=$(grep -aoi 'thermal emergency' "$powerlogs/$(date +%Y.%m.%d).asl" 2>/dev/null | wc -l)
    heats=$((count))
    level=$(notifyutil -g com.apple.system.thermalpressurelevel 2>/dev/null)
    case ${level##* } in 3|4) return 0 ;; esac
    [ -n "$before" ] && [ "$heats" -gt "$before" ]
}

# A stop (`bugflow lid off`, a shutdown) must not leave a Mac that never sleeps.
trap 'pmset -a disablesleep 0; exit 0' TERM INT HUP

while :; do
    if working; then busy=1; else busy=""; fi
    if lid_closed; then
        shut=1
        # A session let go of partway (unplugged past the grace, too hot) goes on when it's held again: still from then.
        [ "$held" = 1 ] || [ -n "$busy" ] || opened=""
    else
        shut="" opened=""
        # A session that just started isn't held yet, and the lid may close before the next look.
        if [ "$held" = 1 ] || [ -n "$busy" ]; then opened=1; fi
    fi
    if [ -n "$busy" ]; then last=$SECONDS; want=1
    elif [ -n "$last" ] && [ $((SECONDS - last)) -lt "$linger" ]; then want=1
    else want=0
    fi
    power=$(pmset -g batt 2>/dev/null)
    case "$power" in
        *"drawing from 'AC Power'"*)
            closed=""
            # Not after a session that started closed, in one of the brief wakes macOS makes: staying up only heats it.
            if [ -n "$opened" ] && [ -n "$last" ] && [ $((SECONDS - last)) -lt "$airing" ]; then want=1; fi ;;
        *"drawing from '"*)
            # Only for a Mac held as the lid closed (or was unplugged): once it's let go, a session that starts in one of
            # the brief wakes macOS makes doesn't keep it up, maybe in a bag.
            if [ -n "$shut" ]; then
                closed=${closed:-$SECONDS}
                if [ "$held" != 1 ] || [ $((SECONDS - closed)) -ge "$grace" ]; then want=0; fi
            else closed=""
            fi
            percent=$(grep -oE '[0-9]+%' <<<"$power" | head -1)
            percent=${percent:-100%}
            [ "${percent%\%}" -gt "$low" ] || want=0 ;;
        *) want=$held ;;   # an answer that names no source changes nothing
    esac
    if [ -n "$paused" ] && [ -e "$paused" ]; then want=0; fi
    # Too hot closed: let go, whatever is going, until it has had time to cool. Looked for when it isn't held too: a
    # session going in the next brief wake would hold it, still hot.
    if [ -n "$shut" ]; then
        if too_hot; then
            [ "$SECONDS" -lt "$cool" ] || echo "$(date '+%F %T') too hot: not held for ${cooldown}s"
            cool=$((SECONDS + cooldown))
        fi
        [ "$SECONDS" -ge "$cool" ] || want=0
    else heats=""
    fi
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
    # Held, macOS leaves the screen of a closed Mac on until it idles off: lit under the lid, and not locked.
    if [ "$held" = 1 ] && lid_closed; then
        if [ -z "$dark" ] && ! external_display && pmset displaysleepnow; then
            dark=1
            echo "$(date '+%F %T') lid closed: screen off"
        fi
    else dark=""
    fi
    sleep "$pause"
done
