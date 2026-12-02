#!/usr/bin/env bash

set -euo pipefail

rm -rf tml-data && mkdir -p tml-data

curl -fsS 'https://stats.tennismylife.org/api/data-files' | jq -r '.files[] | select(.name | contains("/") | not) | "\(.url)\t\(.name)"' | while IFS=$'\t' read -r url name; do curl -fsSL "$url" -o "tml-data/$name"; done

# ATP singles rankings: TML stopped publishing them, so take the current week
# from the ATP PDF. Past weeks carry forward from the previous DB (load_tml.py).
# Not fatal: without it load_tml.py skips this week's rankings and still publishes matches.
curl -fsSL https://www.protennislive.com/posting/ramr/singles_entry_numerical.pdf -o tml-data/atp_singles_rankings.pdf \
    || echo "warning: ATP singles rankings PDF not available"

# Last ranking CSV TML published. No longer listed by the API but still hosted;
# fetched so the build can backfill it. Not fatal if it disappears.
curl -fsSL https://stats.tennismylife.org/data/atp_rankings_2026-08-31.csv -o tml-data/atp_rankings_2026-08-31.csv \
    || echo "warning: atp_rankings_2026-08-31.csv not available"

# Not loaded yet (need schema changes: tour column, WTA player ids):
#   https://www.protennislive.com/posting/ramr/doubles_numerical_entry.pdf
#   https://wtafiles.wtatennis.com/pdf/rankings/Singles_Numeric.pdf
#   https://wtafiles.wtatennis.com/pdf/rankings/Doubles_Numeric.pdf

python3 load_tml.py