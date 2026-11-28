#!/bin/zsh
# Backup trigger for the daily run, started by launchd on this Mac every morning
# (~/Library/LaunchAgents/com.audio-curator.trigger.plist). If the Mac was asleep at that
# time, launchd runs it on wake. Uses the Mac's existing `gh` sign-in.
# The workflow skips itself if today's picks are already in.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
echo "$(date '+%F %T') triggering daily run"
gh workflow run daily.yml -R griff414/audio-curator -f only_once_a_day=true
