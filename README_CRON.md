# Daily Data Refresh Setup

This project includes automated daily data refresh via cron job to keep NBA player statistics and schedule data up to date, and to automatically commit + push the refreshed files to GitHub.

## Quick Setup

### Option 1: Automated Setup (Recommended)

Run the setup script to automatically configure the cron job:

```bash
chmod +x setup_cron.sh
./setup_cron.sh
```

This will:
- Make `refresh_and_push.sh` and `refresh_data.py` executable
- Add a daily cron job that runs at 5:30 AM
- Create a logs directory for tracking refresh operations

### Option 2: Manual Setup

1. Make the scripts executable:
   ```bash
   chmod +x refresh_and_push.sh refresh_data.py
   ```

2. Add a cron job manually:
   ```bash
   crontab -e
   ```

3. Add this line (runs daily at 5:30 AM):
   ```
   30 5 * * * /path/to/nba-fantasy-trade-analyser/refresh_and_push.sh >> /path/to/nba-fantasy-trade-analyser/logs/cron.log 2>&1
   ```

   Replace `/path/to/nba-fantasy-trade-analyser` with your actual project path.

## How It Works

`refresh_and_push.sh`:
1. Runs `refresh_data.py`, which scrapes the current (2026-27) and previous (2025-26) season's per-game stats, plus the current season's schedule, overwriting the CSVs in place.
2. If `refresh_data.py` fails, stops here - nothing is committed.
3. Stages only the known generated data files (never a blanket `git add -A`).
4. If nothing changed, exits quietly without an empty commit.
5. Otherwise commits, `git pull --rebase --autostash` (to avoid a rejected push if something else updated `main` first), then `git push origin main`.
6. If the pull/rebase or push fails, the commit stays local and un-pushed - nothing is lost, but it won't be on GitHub until you push manually (`git push`) or the next successful run.

**Heads up:** the push relies on whatever git credentials are already configured locally (this repo uses the macOS `osxkeychain` credential helper over HTTPS). cron jobs don't always have the same keychain access as an interactive terminal session, which can make the push silently hang or fail even though the data refresh succeeds. After the first scheduled run, check `logs/cron.log` for the final `Done - pushed to origin/main` line, not just that the script ran.

## Manual Refresh

You can manually refresh the data (without committing/pushing) at any time by running:

```bash
python3 refresh_data.py
```

To run the full refresh + commit + push manually:

```bash
./refresh_and_push.sh
```

## Viewing Logs

- Daily refresh logs: `logs/refresh_YYYYMMDD.log`
- Cron execution logs: `logs/cron.log`

## Cron Job Management

- View current cron jobs: `crontab -l`
- Edit cron jobs: `crontab -e`
- Remove all cron jobs: `crontab -r` (use with caution!)

## Changing Schedule

To change when the refresh runs, edit the cron job:

```bash
crontab -e
```

Cron format: `minute hour day month weekday`

Examples:
- `30 5 * * *` - Daily at 5:30 AM (current)
- `0 */6 * * *` - Every 6 hours
- `0 0 * * 0` - Weekly on Sunday at midnight
- `30 3 * * 1-5` - Weekdays at 3:30 AM

## Troubleshooting

1. **Check if cron is running**: The cron service should be active. On macOS, check with `sudo launchctl list | grep cron`

2. **Verify Python path**: Make sure the Python path in the cron job is correct:
   ```bash
   which python3
   ```

3. **Check permissions**: Ensure the scripts are executable:
   ```bash
   chmod +x refresh_and_push.sh refresh_data.py
   ```

4. **View recent logs**: Check the log files in the `logs/` directory for any errors

5. **Test manually**: Run `./refresh_and_push.sh` manually to verify the full refresh + commit + push works

6. **Push failing but data refresh succeeding**: Most likely a credential-access issue specific to cron's environment. Try running `./refresh_and_push.sh` directly from a Terminal (not via cron) - if that works but the cron-triggered run doesn't, it's the keychain-access gap described above, and you may need an SSH-based remote with an `ssh-agent`-loaded key instead of HTTPS + `osxkeychain` for unattended pushes to be reliable.

