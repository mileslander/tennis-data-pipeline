"""Parse the ATP singles rankings PDF (protennislive "Numerical Order" report)
and match each player to a TML player id.

The PDF has names but no ids, e.g.
    16 Davidovich Fokina, Alejandro (ESP) 2500 350 1210 940 23 0 0
    2320T Vasser, Oren (USA) 1 0 0 1 10 0 0
    5 Medvedev, Daniil 4220 510 1680 2030 25 0 0      <- no country
"""

import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path

import pdfplumber

DATE_RE = re.compile(r"Rankings Date:\s*([A-Z][a-z]{2} \d{1,2}, \d{4})")
ROW_RE = re.compile(
    r"^(?P<rank>\d+)T?\s+"
    r"(?P<last>[^,]+),\s*(?P<first>.+?)\s*"
    r"(?:\((?P<nat>[A-Z]{3})\)\s+)?"
    r"(?P<points>\d+)(?:\s+\d+){6}$"
)

# A full ATP singles list is ~2,300 players. Fewer than this means the PDF
# layout changed or the download is truncated, so fail rather than load junk.
MIN_ROWS = 1500

# Players.nationality mixes IOC codes (as the ATP PDF uses) with ISO 3166
# alpha-3 ("POR" and "PRT"). Map ISO to IOC so the comparison is like for like.
ISO_TO_IOC = {
    "AGO": "ANG", "ARE": "UAE", "BGD": "BAN", "BGR": "BUL", "BHR": "BRN",
    "BHS": "BAH", "BRB": "BAR", "BWA": "BOT", "CHE": "SUI", "CHL": "CHI",
    "CRI": "CRC", "DEU": "GER", "DNK": "DEN", "DZA": "ALG", "GRC": "GRE",
    "GTM": "GUA", "HND": "HON", "HRV": "CRO", "HTI": "HAI", "IDN": "INA",
    "IRN": "IRI", "KWT": "KUW", "LBN": "LIB", "LBY": "LBA", "LKA": "SRI",
    "LVA": "LAT", "MCO": "MON", "MDG": "MAD", "MNG": "MGL", "MYS": "MAS",
    "NGA": "NGR", "NIC": "NCA", "NLD": "NED", "NPL": "NEP", "OMN": "OMA",
    "PHL": "PHI", "PRI": "PUR", "PRT": "POR", "PRY": "PAR", "SAU": "KSA",
    "SGP": "SIN", "SLV": "ESA", "SVN": "SLO", "TGO": "TOG", "TWN": "TPE",
    "URY": "URU", "VNM": "VIE", "ZAF": "RSA", "ZMB": "ZAM", "ZWE": "ZIM",
}


def ioc(code: str | None) -> str | None:
    return ISO_TO_IOC.get(code, code)


# The PDF may use umlauts where TML spells them out ("Schwärzler" vs
# "Schwaerzler"). normalize() alone gives "schwarzler", which matches neither.
UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})


def expand_umlauts(name: str) -> str:
    return unicodedata.normalize("NFC", name).translate(UMLAUTS)


def normalize(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = re.sub(r"[-.']", " ", name.lower())
    return " ".join(name.split())


def parse_atp_singles(pdf_path) -> tuple[str, list[dict]]:
    """Return (ranking date as YYYY-MM-DD, rows)."""
    date = None
    rows = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            for line in (page.extract_text() or "").splitlines():
                line = line.strip()
                if date is None and (m := DATE_RE.search(line)):
                    date = datetime.strptime(m.group(1), "%b %d, %Y").date().isoformat()
                    continue
                if m := ROW_RE.match(line):
                    rows.append({
                        "rank": int(m["rank"]),
                        "name": f"{m['first']} {m['last']}",
                        "nat": m["nat"],
                        "points": int(m["points"]),
                    })

    if date is None:
        raise ValueError(f"{pdf_path}: no 'Rankings Date' found")
    if len(rows) < MIN_ROWS:
        raise ValueError(f"{pdf_path}: only parsed {len(rows)} rows, expected >= {MIN_ROWS}")
    return date, rows


def compact(name: str) -> str:
    return normalize(name).replace(" ", "")


def build_name_index(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    """name key -> [(pid, nationality, last match date)], most recent first.

    Names come from Players plus every spelling used in ATPMatches
    ("Aleksandr" vs "Alexander" Shevchenko), each keyed both normalized and
    with spaces removed ("Digvijay Pratap Singh" vs "Digvijaypratap Singh").
    """
    last_played = dict(conn.execute("""
        select pid, max(t.date) from (
            select wid as pid, tourney_id from ATPMatches
            union all
            select lid, tourney_id from ATPMatches
        ) m join Tournaments t on t.tid = m.tourney_id and t.tour = 'atp'
        group by pid
    """))

    names = conn.execute("""
        select p.pid, n.name, p.nationality from (
            select pid, name from Players
            union select wid, wname from ATPMatches
            union select lid, lname from ATPMatches
        ) n join Players p on p.pid = n.pid
        where n.name is not null
    """)

    index: dict[str, list[tuple]] = {}
    for pid, name, nat in names:
        for key in {normalize(name), compact(name)}:
            candidates = index.setdefault(key, [])
            if all(c[0] != pid for c in candidates):
                candidates.append((pid, ioc(nat), last_played.get(pid) or ""))
    for candidates in index.values():
        candidates.sort(key=lambda c: c[2], reverse=True)
    return index


def match_pid(row: dict, index: dict) -> str | None:
    candidates = None
    for name in (row["name"], expand_umlauts(row["name"])):
        candidates = index.get(normalize(name)) or index.get(compact(name))
        if candidates:
            break
    if not candidates:
        return None
    if len(candidates) > 1 and row["nat"]:
        same_nat = [c for c in candidates if c[1] == row["nat"]]
        if same_nat:
            candidates = same_nat
    return candidates[0][0]


def load_atp_singles_pdf(pdf_path, conn: sqlite3.Connection, index: dict, fallback) -> int:
    """Insert the PDF's week into Rankings.

    index is build_name_index() of the TML players. Rows it can't match are
    looked up in fallback(date), {(name key, country): [pid]}, which holds
    the players who are not in TML.
    """
    print(f"loading rankings from {pdf_path}")
    date, rows = parse_atp_singles(pdf_path)
    others = fallback(date)

    matched, unmatched = [], []
    used = set()
    for row in rows:
        pid = match_pid(row, index)
        if pid is None:
            # The PDF leaves the country blank for Russia and Belarus
            countries = [row["nat"]] if row["nat"] else ["RUS", "BLR"]
            found = [p for nat in countries for p in others.get((compact(row["name"]), nat), [])]
            if len(found) == 1 and found[0] not in used:
                pid = found[0]
                used.add(pid)
        (matched if pid else unmatched).append((pid, row))

    print(f"  {date}: {len(rows)} parsed, {len(matched)} matched, {len(unmatched)} unmatched "
          f"({len(used)} matched to players not in TML)")
    for _, row in unmatched[:20]:
        print(f"  unmatched: #{row['rank']} {row['name']} ({row['nat']})")

    # Unmatched players are almost all low-ranked; a miss in the top 200
    # means matching broke (or a name changed) and needs a look. Checked
    # before inserting so a bad week never lands in the table.
    top_misses = [r for _, r in unmatched if r["rank"] <= 200]
    if top_misses:
        raise ValueError(f"unmatched players in top 200: {[r['name'] for r in top_misses]}")

    loaded = 0
    for pid, row in matched:
        cur = conn.execute(
            "insert or ignore into Rankings (pid, rank, points, date) values (?, ?, ?, ?)",
            (pid, row["rank"], row["points"], date))
        loaded += cur.rowcount
    conn.commit()
    return loaded


if __name__ == "__main__":
    import sys
    date, rows = parse_atp_singles(Path(sys.argv[1]))
    print(date, len(rows), rows[:3])
