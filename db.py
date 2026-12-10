"""Couche base de donnees SQLite (module sqlite3 de la bibliotheque standard)."""
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = BASE_DIR / "cars.db"
SCHEMA_PATH = next(iter(sorted(BASE_DIR.glob("schema*.sql"))), BASE_DIR / "schema.sql")

COLUMNS = ["brand", "model", "year", "condition", "price", "mileage", "transmission",
           "fuel_type", "owner", "img_link", "vehicle_category", "category"]


def find_csv(include, exclude=()):
    """Trouve un CSV du projet par mots-cles dans son nom (peu importe la casse ou le dossier)."""
    for p in sorted(BASE_DIR.rglob("*.csv")):
        n = p.name.lower()
        if all(k in n for k in include) and not any(k in n for k in exclude):
            return p
    return DATA_DIR / "introuvable.csv"


# table -> fichier CSV nettoye (Selenium) utilise pour remplir la table au premier lancement
TABLES = {
    "dakar_auto": find_csv(["dakar", "clean"], ["gaaraas"]),
    "gaaraas": find_csv(["gaaraas", "clean"]),
}


def get_conn():
    return sqlite3.connect(DB_PATH)


def normalize(df):
    """Met un DataFrame (colonnes 'Fuel type', 'Image URL', 'veh_category'...) au schema commun."""
    df = df.copy()
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    df = df.rename(columns={"image_url": "img_link", "veh_category": "vehicle_category"})
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = None
    df = df[COLUMNS]
    df["year"] = pd.to_numeric(df["year"], errors="coerce").round().astype("Int64")
    for c in ("price", "mileage"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def init_db():
    """Cree les tables (schema.sql) et les remplit depuis les CSV nettoyes si elles sont vides."""
    with closing(get_conn()) as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        for table, csv_path in TABLES.items():
            n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if n == 0 and csv_path.exists():
                normalize(pd.read_csv(csv_path)).to_sql(table, conn, if_exists="append", index=False)
        conn.commit()


def table_counts():
    with closing(get_conn()) as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def read_table(table):
    if table not in TABLES:
        raise ValueError("Table inconnue")
    with closing(get_conn()) as conn:
        return pd.read_sql_query(f"SELECT * FROM {table}", conn)


def insert_df(table, df):
    """Ajoute des annonces scrapees dans la table."""
    if table not in TABLES:
        raise ValueError("Table inconnue")
    df = normalize(df)
    with closing(get_conn()) as conn:
        df.to_sql(table, conn, if_exists="append", index=False)
        conn.commit()
    return len(df)


def query_readonly(sql):
    """Execute une requete SELECT en lecture seule."""
    s = sql.strip().rstrip(";").strip()
    if not s.lower().startswith(("select", "with", "pragma table_info")):
        raise ValueError("Seules les requetes SELECT sont autorisees.")
    uri = f"file:{DB_PATH.as_posix()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        return pd.read_sql_query(s, conn)
