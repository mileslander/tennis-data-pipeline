# Historical ATP rankings

Weekly ATP singles rankings from 1973-08-27 to 2024-12-30, from
[tennis_atp](https://github.com/JeffSackmann/tennis_atp) by
[Jeff Sackmann / Tennis Abstract](http://www.tennisabstract.com/), licensed under
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
Attribution is required and commercial use is not allowed. This applies to the
files here and to the same data in `tennis_data.db`.

| File | Contents |
|---|---|
| `atp_rankings.csv.gz` | date, rank, sackmann_id, points |
| `players.csv` | every player in the rankings |
| `player_map.csv` | reviewed links from Sackmann ID to TML pid |

`sackmann_rankings.py` loads these on every build.

## Changes from the original

- Files merged, dates written as YYYY-MM-DD, repeated rows for the same player
  and week reduced to the best rank.
- Some Sackmann IDs cover two people with the same name, such as Martin Damm
  and his son. The earlier person's weeks are stored under `<id>-1`.

## Fixing a link

Add or edit a line in `player_map.csv`; the next build applies it to the whole
history. `pid` can also be another Sackmann ID, for a player he lists twice.

## Coverage

1973-1983 is patchy and often only the top 100. There is nothing between
2024-12-30 and 2026-08-31.
