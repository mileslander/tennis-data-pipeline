"""Load Jeff Sackmann's historical ATP rankings (1973-2024) and give every
player in them exactly one pid.

Sackmann has his own player IDs. sackmann/player_map.csv pins the reviewed
links to TML pids. IDs that are not in the map are checked against TML's
Players on every build, so a player TML adds later moves to their TML pid
automatically. Anyone still unlinked gets a pid of 'S' + Sackmann ID. The
prefix is needed because WTAMatches uses the same number range (200001 is
Martina Hingis there).

See sackmann/README.md for the files, their origin and their license.
"""

import csv
import gzip
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from rankings_pdf import compact, ioc

DATA = Path(__file__).parent / "sackmann"

# A ranked player missing for this long is treated as retired when matching
# new ranking lists by name, so a newcomer can't inherit a namesake's pid.
ACTIVE_YEARS = 3


def own_pid(sackmann_id: str) -> str:
    return f"S{sackmann_id}"


def read_csv(name: str) -> list[dict]:
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def resolve_pids(conn: sqlite3.Connection, players: list[dict], pinned: dict[str, str]) -> dict[str, tuple[str, str]]:
    """sackmann_id -> (pid, method). Players must hold only TML players so far."""
    tml = {pid for (pid,) in conn.execute("select pid from Players")}
    by_name_dob = defaultdict(set)
    for pid, name, birthdate in conn.execute("""
        select p.pid, n.name, p.birthdate from (
            select pid, name from Players
            union select wid, wname from ATPMatches
            union select lid, lname from ATPMatches
        ) n join Players p on p.pid = n.pid
        where n.name is not null and p.birthdate is not null
    """):
        by_name_dob[compact(name), birthdate].add(pid)

    ids = {p["sackmann_id"] for p in players}
    claimed = {pid for pid in pinned.values() if pid in tml}
    result = {}
    replaced = {}  # pid TML no longer has -> the player's new TML pid

    for player in players:
        sid = player["sackmann_id"]
        pin = pinned.get(sid)
        if pin in tml:
            result[sid] = (pin, "map")
        if pin in tml or pin in ids:
            continue
        found = by_name_dob.get((compact(player["name"]), player["birthdate"]), set())
        # Another Sackmann ID already owning the pid means a person decides
        # (by adding a line to player_map.csv), not this rule.
        if len(found) == 1 and not found & claimed:
            (pid,) = found
            claimed.add(pid)
            if pin:
                replaced[pin] = pid
            else:
                result[sid] = (pid, "name+birthdate")
        elif not pin:
            result[sid] = (own_pid(sid), "sackmann")

    # Linked to a pid TML has since dropped: keep that pid, so the player's
    # history and later weeks stay together, unless TML gave them a new one.
    for sid, pin in pinned.items():
        if sid not in result and pin not in ids:
            if pin in replaced:
                result[sid] = (replaced[pin], "name+birthdate")
            else:
                result[sid] = (pin, "kept")

    # Duplicate Sackmann IDs point at another Sackmann ID: follow it
    for sid, target in pinned.items():
        if target in ids:
            result[sid] = result[target]

    kept = sorted({pid for pid, method in result.values() if method == "kept"})
    if kept:
        print(f"::warning title=Players kept::no longer in TML: {', '.join(kept[:20])}")
    return result


def load_sackmann(conn: sqlite3.Connection) -> int:
    """Fill PlayerIds, add unlinked players to Players and load the history.

    Call after the TML players and matches are loaded.
    """
    players = read_csv("players.csv")
    pinned = {r["sackmann_id"]: r["pid"] for r in read_csv("player_map.csv")}
    pids = resolve_pids(conn, players, pinned)

    conn.executemany("insert into PlayerIds (sackmann_id, pid, method) values (?, ?, ?)",
                     ((sid, pid, method) for sid, (pid, method) in pids.items()))
    added = conn.executemany(
        """insert or ignore into Players (pid, name, birthdate, height, dominant_hand, nationality)
           values (?, ?, ?, ?, ?, ?)""",
        [(pids[p["sackmann_id"]][0], p["name"], p["birthdate"] or None, p["height"] or None,
          p["hand"] or None, p["country"] or None)
         for p in players if pids[p["sackmann_id"]][1] in ("sackmann", "kept")]).rowcount

    # Rows are sorted by date and rank, so if two linked IDs share a week the
    # better rank is kept.
    with gzip.open(DATA / "atp_rankings.csv.gz", "rt", newline="", encoding="utf-8") as f:
        loaded = conn.executemany(
            "insert or ignore into Rankings (pid, rank, points, date) values (?, ?, ?, ?)",
            ((pids[r["sackmann_id"]][0], int(r["rank"]), r["points"] or None, r["date"])
             for r in csv.DictReader(f))).rowcount
    conn.commit()
    print(f"Loaded {loaded} historical ranking rows; {len(pids)} Sackmann IDs, {added} players not in TML")
    return loaded


def carry_forward_rankings(conn: sqlite3.Connection, old_path: Path):
    """Copy the weeks after the Sackmann history from the previous build.

    The history itself is reloaded from sackmann/ every time, so fixes to the
    map apply to all of it. Weeks stored under a pid that is no longer used,
    such as a Sackmann ID whose player TML has now added, move to the new pid.
    """
    if not old_path.exists():
        return
    conn.execute("attach database ? as old", (str(old_path),))
    try:
        tables = {name for (name,) in conn.execute("select name from old.sqlite_schema where type = 'table'")}
        if "Rankings" not in tables:
            return
        conn.execute("create temp table Moved (old_pid text primary key, new_pid text)")
        if "PlayerIds" in tables:
            conn.execute("""
                insert or ignore into Moved select o.pid, n.pid
                from old.PlayerIds o join main.PlayerIds n using (sackmann_id)
                where n.pid <> o.pid and o.pid not in (select pid from main.Players)""")
        moved = conn.execute("select old_pid, new_pid from Moved").fetchall()
        for old_pid, new_pid in moved:
            print(f"Player {old_pid} is now {new_pid}")

        (last_seed,) = conn.execute("select coalesce(max(date), '') from main.Rankings").fetchone()
        cur = conn.execute("""
            insert or ignore into main.Rankings (pid, rank, points, date)
            select coalesce(m.new_pid, r.pid), r.rank, r.points, r.date
            from old.Rankings r left join Moved m on m.old_pid = r.pid
            where r.date > ?""", (last_seed,))
        print(f"Carried forward {cur.rowcount} ranking rows")

        # The same for dropped players who are not in Sackmann's data
        kept = conn.execute("""
            insert into main.Players select * from old.Players
            where pid in (select pid from main.Rankings except select pid from main.Players)""").rowcount
        if kept:
            print(f"::warning title=Players kept::{kept} ranked players are no longer in TML")
        conn.execute("drop table Moved")
        conn.commit()
    finally:
        conn.rollback()
        conn.execute("detach database old")


def active_name_index(conn: sqlite3.Connection, on: str) -> dict[tuple, list[str]]:
    """(name key, country) -> pids, for players not in TML who were ranked recently."""
    cutoff = (date.fromisoformat(on) - timedelta(days=365 * ACTIVE_YEARS)).isoformat()
    index = defaultdict(list)
    for pid, name, nat in conn.execute("""
        select p.pid, p.name, p.nationality from Players p
        where p.pid in (select pid from PlayerIds where method in ('sackmann', 'kept'))
          and p.pid in (select pid from Rankings where date >= ?)""", (cutoff,)):
        index[compact(name), ioc(nat)].append(pid)
    return index


def verify_player_links(conn: sqlite3.Connection, old_path: Path):
    """Fail the build if a ranking or a Sackmann ID points to a missing player."""
    (bad,) = conn.execute("select count(*) from PlayerIds where pid not in (select pid from Players)").fetchone()
    if bad:
        raise ValueError(f"{bad} PlayerIds rows point to a missing player")

    orphans = "select distinct pid from Rankings where pid not in (select pid from Players)"
    new = {pid for (pid,) in conn.execute(orphans)}
    known = set()
    if new and old_path.exists():
        old = sqlite3.connect(f"file:{old_path}?mode=ro", uri=True)
        try:
            known = {pid for (pid,) in old.execute(orphans)}
        finally:
            old.close()
    # The 2026-08-31 TML list has 828 pids TML never published a player for
    if new - known:
        raise ValueError(f"rankings without a player: {sorted(new - known)[:10]}")
    if new:
        print(f"{len(new)} ranked pids have no Players row (already so in the previous build)")
