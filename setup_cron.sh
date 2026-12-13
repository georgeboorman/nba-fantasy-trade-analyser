#!/bin/bash
# Setup script for daily cron job to refresh NBA data
# This script adds a cron job to run refresh_and_push.sh daily, which refreshes
# per-game stats for both the current (2026-27) and previous (2025-26) seasons,
# plus the current season's game schedule used by the Weekly Matchup forecast,
# then commits and pushes any changed data files to origin/main.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WRAPPER_SCRIPT="$SCRIPT_DIR/refresh_and_push.sh"
LOG_DIR="$SCRIPT_DIR/logs"

# Create logs directory if it doesn't exist
mkdir -p "$LOG_DIR"

# Make scripts executable
chmod +x "$WRAPPER_SCRIPT" "$SCRIPT_DIR/refresh_data.py"

# Create cron job entry (runs daily at 5:30 AM)
CRON_TIME="30 5 * * *"
CRON_JOB="$CRON_TIME $WRAPPER_SCRIPT >> $LOG_DIR/cron.log 2>&1"

# Check if cron job already exists (match on either the old or new entry point,
# so re-running this script after upgrading from the old setup replaces it cleanly)
if crontab -l 2>/dev/null | grep -qE "refresh_data\.py|refresh_and_push\.sh"; then
    echo "Cron job already exists. Removing old entry..."
    crontab -l 2>/dev/null | grep -vE "refresh_data\.py|refresh_and_push\.sh" | crontab -
fi

# Add new cron job
(crontab -l 2>/dev/null; echo "$CRON_JOB") | crontab -

echo "✓ Cron job successfully added!"
echo ""
echo "Cron job details:"
echo "  Schedule: Daily at 5:30 AM"
echo "  Script: $WRAPPER_SCRIPT (refreshes data, then commits + pushes to origin/main)"
echo "  Logs: $LOG_DIR/cron.log"
echo ""
echo "⚠️  This pushes to GitHub using your existing git credentials (osxkeychain)."
echo "   cron jobs don't always have the same keychain access as an interactive"
echo "   terminal session - check $LOG_DIR/cron.log after the first run to confirm"
echo "   the push actually succeeded, not just the data refresh."
echo ""
echo "To view your current cron jobs, run: crontab -l"
echo "To remove this cron job, run: crontab -e (then delete the line)"

