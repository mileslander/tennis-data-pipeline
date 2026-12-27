from pathlib import Path
import sqlite3
from load_data import loader
from rankings_pdf import load_atp_singles_pdf
import os
from datetime import timezone, datetime

MATCH_TABLES = ("ATPMatches", "WTAMatches")

# TML occasionally removes duplicate matches and tournaments, so a table may
# shrink slightly. 0.05% is ~184 ATP matches, less than the smallest season
# file (1967, 386 matches), so a missing season still fails the build.
MAX_SHRINK = 0.0005

# Expose loader.is_walkover to SQL so the cleanup, the check and the count
# comparison all use the same definition as the CSV loaders.
def register_functions(conn: sqlite3.Connection):
    conn.create_function("is_walkover", 1, loader.is_walkover, deterministic=True)

def count_walkovers(conn: sqlite3.Connection, table: str) -> int:
    if not conn.execute("select 1 from sqlite_schema where type='table' and name=?", (table,)).fetchone():
        return 0
    (count,) = conn.execute(f"select count(*) from {table} where is_walkover(score)").fetchone()
    return count

# Walkovers are skipped at load time; this also clears any that got in another way
def delete_walkovers(conn: sqlite3.Connection):
    for table in MATCH_TABLES:
        cur = conn.execute(f"delete from {table} where is_walkover(score)")
        if cur.rowcount:
            print(f"Deleted {cur.rowcount} walkover rows from {table}")
    conn.commit()

# Fail the build if any walkover match is left
def verify_no_walkovers(conn: sqlite3.Connection):
    for table in MATCH_TABLES:
        count = count_walkovers(conn, table)
        if count:
            raise ValueError(f"{table} still has {count} walkover rows")

# Get most recent tournament date from tennis_data.db
def get_last_tournament(conn: sqlite3.Connection) -> str:
    cursor = conn.execute("SELECT MAX(date) FROM Tournaments")

    return cursor.fetchone()[0]

# Get schema from tennis_data.db
def get_schema(conn: sqlite3.Connection) -> str:
    cursor = conn.execute("PRAGMA user_version;")

    return cursor.fetchone()[0]

# Get table counts from tennis_data.db
def populate_table_counts(conn: sqlite3.Connection):
    tables = [name for (name,) in conn.execute(
        "select name from sqlite_schema where type='table' "
        "and name not in ('Metadata', 'TableCounts')")]

    for name in tables:
        (count,) = conn.execute(f"select count(*) from {name}").fetchone()
        conn.execute("insert into TableCounts values (?, ?)", (name, count))

    conn.commit()

# Verify that 99.95% * old count <= new count <= 101% * old count.
# Rankings may not shrink at all: its history is copied from the old build.
def compare_counts(old_conn: sqlite3.Connection, new_conn: sqlite3.Connection):
    old = dict(old_conn.execute("select table_name, row_count from TableCounts"))
    new = dict(new_conn.execute("select table_name, row_count from TableCounts"))

    for table, old_count in old.items():
        # Builds before walkovers were dropped counted them; compare against
        # what the old build would have had without them.
        if table in MATCH_TABLES:
            old_count -= count_walkovers(old_conn, table)
        if table not in new:
            raise ValueError(f"{table} missing from new build")
        max_shrink = 0 if table == "Rankings" else MAX_SHRINK
        if new[table] < old_count * (1 - max_shrink):
            raise ValueError(f"{table} shrank: {old_count} -> {new[table]}")
        if new[table] < old_count:
            print(f"::warning title={table} shrank slightly::{old_count} -> {new[table]}")
        # Rankings grow by a whole week (~1,400 rows) at a time, so only the shrink check applies
        if table != "Rankings" and new[table] > old_count * 1.01:
            raise ValueError(f"{table} grew greater than 1%: {old_count} -> {new[table]}") 

def populate_metadata(new_conn):

    new_schema = get_schema(new_conn)
    populate_table_counts(new_conn)

    new_conn.execute(
        "insert into Metadata (built_at, schema_version, last_tournament_date) values (?, ?, ?)",
        (datetime.now(timezone.utc).isoformat(), new_schema, get_last_tournament(new_conn)))
    new_conn.commit()

    old_path = Path("tennis_data.db")
    if not old_path.exists():
        return
    
    old_conn = sqlite3.connect(f"file:{old_path}?mode=ro", uri=True)
    register_functions(old_conn)

    try:
        old_schema = get_schema(old_conn)

        has_counts = old_conn.execute(
            "select 1 from sqlite_schema where name='TableCounts'").fetchone()
        
        if new_schema < old_schema:
            raise ValueError(f"Schema version went backwards: {old_schema} -> {new_schema}")
        
        if new_schema == old_schema and has_counts:
            compare_counts(old_conn, new_conn)

    finally:
        old_conn.close()

def carry_forward_rankings(new_conn: sqlite3.Connection):
    old_path = Path("tennis_data.db")
    if not old_path.exists():
        return

    new_conn.execute("attach database ? as old", (str(old_path),))
    try:
        if new_conn.execute("select 1 from old.sqlite_schema where name = 'Rankings'").fetchone():
            cur = new_conn.execute("insert or ignore into Rankings select pid, rank, points, date from old.Rankings")
            print(f"Carried forward {cur.rowcount} ranking rows")
        new_conn.commit()
    finally:
        new_conn.execute("detach database old")

def load_tml():
    if not Path("./tml-data").exists():
        raise FileNotFoundError("tml-data directory does not exist")
    if not Path("./tml-data").is_dir():
        raise FileNotFoundError("tml-data directory does not exist")

    data_directory = Path("./tml-data")

    tmp = Path("tennis_data.db.tmp")
    tmp.unlink(missing_ok=True)

    new_conn = sqlite3.connect(tmp)
    register_functions(new_conn)
    new_conn.executescript(Path("tennis_schema.sql").read_text())

    loaded_count = 0

    for path in data_directory.iterdir():
        if path.suffix != ".csv":
            continue
        if "laver" in path.name:
            continue
        if "amateur" in path.name:
            continue
        elif "wta" in path.name:
            loaded_count += loader.wta_match_loader(path, new_conn)
        elif "Database" in path.name:
            loaded_count += loader.player_loader(path, new_conn)
        elif "rankings" in path.name:
            loaded_count += loader.ranking_loader(str(path), new_conn)
        else:
            loaded_count += loader.atp_match_loader(path, new_conn)

    print(f"Loaded {loaded_count} match and player records")

    # Rankings sources only publish the current week, so history lives in
    # the previous build: copy it forward, then add this week from the PDF.
    carry_forward_rankings(new_conn)
    try:
        load_atp_singles_pdf(data_directory / "atp_singles_rankings.pdf", new_conn)
    except Exception as e:
        # A rankings failure must not block publishing matches: skip this
        # week's rankings (the next daily run retries) and flag it in Actions.
        new_conn.rollback()
        print(f"::warning title=Rankings skipped::{type(e).__name__}: {e}")

    delete_walkovers(new_conn)
    verify_no_walkovers(new_conn)

    populate_metadata(new_conn)

    new_conn.close()
    os.replace(tmp, "tennis_data.db")
    
if __name__ == "__main__":
    load_tml()
