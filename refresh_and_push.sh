#!/bin/bash
# Runs the data refresh, then commits and pushes any changed data files.
# Invoked by cron (see setup_cron.sh) instead of calling refresh_data.py directly.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$SCRIPT_DIR/logs"
mkdir -p "$LOG_DIR"
cd "$SCRIPT_DIR" || exit 1

if [ -x "$SCRIPT_DIR/.venv/bin/python3" ]; then
    PYTHON_PATH="$SCRIPT_DIR/.venv/bin/python3"
else
    PYTHON_PATH=$(which python3)
fi

# Files refresh_data.py generates - the only things this script will ever stage.
# Deliberately not `git add -A`, so unrelated local changes never get swept into
# an automated commit.
DATA_FILES=(
    nba_player_averages_2026.csv
    nba_player_averages_2027.csv
    nba_schedule_games.csv
    nba_schedule_weeks.csv
)

echo "=== $(date '+%Y-%m-%d %H:%M:%S') : Starting refresh + push ==="

"$PYTHON_PATH" "$SCRIPT_DIR/refresh_data.py"
REFRESH_EXIT=$?

if [ $REFRESH_EXIT -ne 0 ]; then
    echo "refresh_data.py failed (exit $REFRESH_EXIT) - skipping commit/push."
    exit $REFRESH_EXIT
fi

git add -- "${DATA_FILES[@]}"

if git diff --cached --quiet; then
    echo "No data changes to commit."
    exit 0
fi

git commit -m "Automated data refresh ($(date '+%Y-%m-%d'))"

# Fail fast instead of hanging if credentials aren't available non-interactively
# (cron jobs don't have access to an unlocked login keychain the way a Terminal does).
export GIT_TERMINAL_PROMPT=0

if ! git pull --rebase --autostash origin main; then
    echo "git pull --rebase failed - resolve manually. Local commit is preserved, not pushed."
    exit 1
fi

if ! git push origin main; then
    echo "git push failed (auth/network?) - local commit is preserved, retry manually with 'git push'."
    exit 1
fi

echo "=== $(date '+%Y-%m-%d %H:%M:%S') : Done - pushed to origin/main ==="
