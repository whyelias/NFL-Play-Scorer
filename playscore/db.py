"""Store scored plays in SQLite so later phases and the app read one table."""
import sqlite3
from pathlib import Path

import pandas as pd

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "plays.db"


def save(df: pd.DataFrame, season: int, db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS plays (play_key TEXT PRIMARY KEY, season INTEGER)"
        )
        # Rebuild the season's rows: percentiles shift every week as plays are added.
        existing = pd.read_sql("SELECT * FROM plays WHERE 0", con).columns
        if set(df.columns) - set(existing):
            # Schema grew (new columns): rebuild the table from scratch.
            con.execute("DROP TABLE plays")
            df.to_sql("plays", con, index=False)
        else:
            con.execute("DELETE FROM plays WHERE season = ?", (season,))
            df.to_sql("plays", con, index=False, if_exists="append")
        con.execute("CREATE INDEX IF NOT EXISTS idx_week ON plays(season, week)")


def top_plays(season: int, week: int | None = None, n: int = 10,
              db_path: Path = DB_PATH, order_by: str = "play_score",
              ascending: bool = False) -> pd.DataFrame:
    params: list = [season]
    if order_by not in ("play_score", "process_raw", "result_raw", "execution_raw"):
        raise ValueError(order_by)
    # Without the null check, ascending order would put unscored plays first.
    q = f"SELECT * FROM plays WHERE season = ? AND {order_by} IS NOT NULL"
    if week is not None:
        q += " AND week = ?"
        params.append(week)
    q += f" ORDER BY {order_by} {'ASC' if ascending else 'DESC'} LIMIT ?"
    params.append(n)
    with sqlite3.connect(db_path) as con:
        return pd.read_sql(q, con, params=params)
