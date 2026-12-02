from pathlib import Path
import sqlite3
from load_data import loader
from rankings_pdf import load_atp_singles_pdf
import os
from datetime import timezone, datetime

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

# Verify that old count < new count < 101% * old count
def compare_counts(old_conn: sqlite3.Connection, new_conn: sqlite3.Connection):
    old = dict(old_conn.execute("select table_name, row_count from TableCounts"))
    new = dict(new_conn.execute("select table_name, row_count from TableCounts"))

    for table, old_count in old.items():
        if table not in new:
            raise ValueError(f"{table} missing from new build")
        if new[table] < old_count:
            raise ValueError(f"{table} shrank: {old_count} -> {new[table]}")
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

    populate_metadata(new_conn)

    new_conn.close()
    os.replace(tmp, "tennis_data.db")
    
if __name__ == "__main__":
    load_tml()
