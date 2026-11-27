#!/usr/bin/env python3
"""
Weekly fantasy matchup forecaster.

Reads your team and your opponent's team from a YAML config (default:
matchup_config.yaml) - each team is a {player: games_this_week_override} dict,
where the override is optional (null/blank = auto-detect from the schedule and
injury report) - projects category totals for the current (or configured)
fantasy week using this season's per-game averages and the NBA schedule, and
writes the result as a markdown table.

Usage:
    python3 weekly_forecast.py
    python3 weekly_forecast.py --config matchup_config.yaml --output weekly_forecast.md
    python3 weekly_forecast.py --no-file   # print only, don't write a file
"""

import argparse
import os
import unicodedata
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import requests
import yaml

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CURRENT_SEASON_CSV = os.path.join(SCRIPT_DIR, 'nba_player_averages_2027.csv')
SCHEDULE_GAMES_CSV = os.path.join(SCRIPT_DIR, 'nba_schedule_games.csv')
SCHEDULE_WEEKS_CSV = os.path.join(SCRIPT_DIR, 'nba_schedule_weeks.csv')

# Statuses whose default suggestion is "won't play any games this week" - still override-able
OUT_STATUSES = {'Out', 'Suspended'}

COUNTING_STATS = ['PTS', 'AST', 'TRB', 'STL', 'BLK', '3P', 'TOV', 'FG', 'FGA', 'FT', 'FTA']

CATEGORY_LABELS = {
    'Games This Week': 'Games This Week',
    'PTS': 'Points',
    'AST': 'Assists',
    'TRB': 'Rebounds',
    'STL': 'Steals',
    'BLK': 'Blocks',
    '3P': '3 Pointers',
    'FG%': 'Field Goal %',
    'FT%': 'Free Throw %',
    'TOV': 'Turnovers',
    'DD': 'Double-Doubles',
    'TD': 'Triple-Doubles',
}


def load_config(path):
    with open(path, 'r') as f:
        config = yaml.safe_load(f) or {}
    config.setdefault('my_team', {})
    config.setdefault('opponent_team', {})
    config.setdefault('week_start', None)
    config.setdefault('week_end', None)
    # Each team is {player_name: games_this_week_override_or_None}, so there's a single
    # place to list a roster and override specific players - no need to repeat names.
    config['my_team'] = config['my_team'] or {}
    config['opponent_team'] = config['opponent_team'] or {}
    return config


def load_player_data():
    if not os.path.exists(CURRENT_SEASON_CSV):
        raise FileNotFoundError(f"{CURRENT_SEASON_CSV} not found. Run refresh_data.py first.")
    return pd.read_csv(CURRENT_SEASON_CSV)


def normalize_name(name):
    """Strip accents/diacritics and casing so e.g. 'Nikola Jokic' matches 'Nikola Jokić'."""
    return unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode('ascii').strip().lower()


def resolve_player_name(name, df_data):
    """Find the exact CSV 'Player' value for a (possibly accent-less) config name, or None."""
    if (df_data['Player'] == name).any():
        return name
    normalized = normalize_name(name)
    matches = df_data['Player'][df_data['Player'].apply(normalize_name) == normalized]
    if len(matches) == 1:
        return matches.iloc[0]
    return None


def load_schedule():
    if not os.path.exists(SCHEDULE_GAMES_CSV) or not os.path.exists(SCHEDULE_WEEKS_CSV):
        raise FileNotFoundError(
            "nba_schedule_games.csv / nba_schedule_weeks.csv not found. Run refresh_data.py first."
        )
    games = pd.read_csv(SCHEDULE_GAMES_CSV, parse_dates=['gameDate'])
    games['gameDate'] = games['gameDate'].dt.date
    weeks = pd.read_csv(SCHEDULE_WEEKS_CSV, parse_dates=['startDate', 'endDate'])
    weeks['startDate'] = weeks['startDate'].dt.date
    weeks['endDate'] = weeks['endDate'].dt.date
    return games, weeks


def default_week_range(weeks):
    """Find the NBA week containing today, falling back to the Monday-Sunday week containing today."""
    today = date.today()
    if not weeks.empty:
        current = weeks[(weeks['startDate'] <= today) & (weeks['endDate'] >= today)]
        if len(current) > 0:
            return current.iloc[0]['startDate'], current.iloc[0]['endDate']
        upcoming = weeks[weeks['startDate'] >= today].sort_values('startDate')
        if len(upcoming) > 0:
            return upcoming.iloc[0]['startDate'], upcoming.iloc[0]['endDate']
    monday = today - timedelta(days=today.weekday())
    return monday, monday + timedelta(days=6)


def resolve_week_range(config, weeks):
    week_start = config.get('week_start')
    week_end = config.get('week_end')
    if week_start and week_end:
        return (
            datetime.strptime(str(week_start), '%Y-%m-%d').date(),
            datetime.strptime(str(week_end), '%Y-%m-%d').date(),
        )
    return default_week_range(weeks)


def games_per_team(schedule_df, start_date, end_date):
    """Count how many games each team plays between start_date and end_date (inclusive)."""
    if schedule_df.empty:
        return pd.Series(dtype=int)
    window = schedule_df[(schedule_df['gameDate'] >= start_date) & (schedule_df['gameDate'] <= end_date)]
    home_counts = window['homeTeam_teamTricode'].value_counts()
    away_counts = window['awayTeam_teamTricode'].value_counts()
    return home_counts.add(away_counts, fill_value=0).astype(int)


def load_injury_report():
    """Fetch current NBA injury statuses (ESPN's public injuries feed, no key required)."""
    try:
        resp = requests.get(
            "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries",
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        report = {}
        for team in data.get('injuries', []):
            for inj in team.get('injuries', []):
                name = inj.get('athlete', {}).get('displayName')
                if name:
                    report[name] = inj.get('status', '')
        return report
    except Exception as e:
        print(f"Warning: couldn't fetch injury report ({e}); assuming everyone healthy.")
        return {}


def build_player_week_table(team, df_data, team_games, injury_report):
    """team is {player_name: games_this_week_override_or_None}."""
    rows = []
    for player, override in team.items():
        canonical_name = resolve_player_name(player, df_data)
        if canonical_name is None:
            print(f"Warning: '{player}' not found in {CURRENT_SEASON_CSV} - skipping.")
            continue
        if canonical_name != player:
            print(f"Note: matched '{player}' in config to '{canonical_name}' in the data.")

        prow = df_data[df_data['Player'] == canonical_name]
        team_tricode = prow.iloc[0]['Team']
        auto_games = int(team_games.get(team_tricode, 0))
        status = injury_report.get(canonical_name, 'Healthy')
        games_this_week = 0 if status in OUT_STATUSES else auto_games
        if override is not None:
            games_this_week = int(override)
        rows.append({
            'Player': canonical_name,
            'Team': team_tricode,
            'Status': status,
            'Team Games': auto_games,
            'Games This Week': games_this_week,
        })
    return pd.DataFrame(rows)


def project_weekly_totals(week_table, df_data):
    if week_table is None or len(week_table) == 0:
        return {}, week_table

    merged = week_table.merge(df_data, on=['Player', 'Team'], how='left')
    merged['Games This Week'] = merged['Games This Week'].fillna(0).astype(int)

    totals = {'Games This Week': merged['Games This Week'].sum()}
    for stat in COUNTING_STATS:
        if stat in merged.columns:
            totals[stat] = (merged[stat] * merged['Games This Week']).sum()

    totals['FG%'] = (totals['FG'] / totals['FGA'] * 100) if totals.get('FGA', 0) > 0 else 0
    totals['FT%'] = (totals['FT'] / totals['FTA'] * 100) if totals.get('FTA', 0) > 0 else 0

    for season_count_col, expected_col in [('DD', 'Expected DD'), ('TD', 'Expected TD')]:
        if season_count_col in merged.columns and 'G' in merged.columns:
            rate = merged[season_count_col] / merged['G'].replace(0, np.nan)
            merged[expected_col] = (rate.fillna(0) * merged['Games This Week']).round(2)
            totals[season_count_col] = merged[expected_col].sum()

    return totals, merged


def markdown_table(headers, rows):
    lines = ['| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join(['---'] * len(headers)) + ' |']
    for row in rows:
        lines.append('| ' + ' | '.join(str(c) for c in row) + ' |')
    return '\n'.join(lines)


def build_markdown(config, week_start, week_end, my_totals, opp_totals, my_table, opp_table):
    out = []
    out.append(f"# Weekly Matchup Forecast ({week_start} to {week_end})\n")

    rows = []
    for stat_key, label in CATEGORY_LABELS.items():
        my_val = my_totals.get(stat_key, 0)
        opp_val = opp_totals.get(stat_key, 0)
        diff = my_val - opp_val
        is_pct = stat_key in ['FG%', 'FT%']
        fmt = (lambda v: f"{v:.2f}") if is_pct else (lambda v: f"{v:.1f}")
        rows.append([label, fmt(my_val), fmt(opp_val), f"{diff:+.2f}" if is_pct else f"{diff:+.1f}"])
    out.append("## Projected Totals\n")
    out.append(markdown_table(['Category', 'My Team', 'Opponent', 'Difference (Mine - Theirs)'], rows))
    out.append("")

    for label, table in [('My Team', my_table), ('Opponent', opp_table)]:
        out.append(f"## {label} - Games This Week\n")
        if table is None or len(table) == 0:
            out.append("_No players configured._\n")
            continue
        cols = ['Player', 'Team', 'Status', 'Games This Week']
        rows = table[cols].values.tolist()
        out.append(markdown_table(cols, rows))
        out.append("")

    return '\n'.join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=os.path.join(SCRIPT_DIR, 'matchup_config.yaml'))
    parser.add_argument('--output', default=os.path.join(SCRIPT_DIR, 'weekly_forecast.md'))
    parser.add_argument('--no-file', action='store_true', help="Print only, don't write a markdown file")
    args = parser.parse_args()

    config = load_config(args.config)
    if not config['my_team'] or not config['opponent_team']:
        print("Set both 'my_team' and 'opponent_team' in the config before running this script.")
        return 1

    df_data = load_player_data()
    games, weeks = load_schedule()
    week_start, week_end = resolve_week_range(config, weeks)
    team_games = games_per_team(games, week_start, week_end)
    injury_report = load_injury_report()

    my_table = build_player_week_table(config['my_team'], df_data, team_games, injury_report)
    opp_table = build_player_week_table(config['opponent_team'], df_data, team_games, injury_report)

    my_totals, my_table = project_weekly_totals(my_table, df_data)
    opp_totals, opp_table = project_weekly_totals(opp_table, df_data)

    markdown = build_markdown(config, week_start, week_end, my_totals, opp_totals, my_table, opp_table)

    print(markdown)
    if not args.no_file:
        with open(args.output, 'w') as f:
            f.write(markdown + '\n')
        print(f"\nSaved to {args.output}")

    return 0


if __name__ == "__main__":
    exit(main())
