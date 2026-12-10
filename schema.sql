-- Base de donnees SQLite : cars.db
-- Une table par source, meme structure pour les deux.

CREATE TABLE IF NOT EXISTS dakar_auto (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    brand            TEXT,
    model            TEXT,
    year             INTEGER,
    condition        TEXT,
    price            REAL,      -- en F CFA
    mileage          REAL,      -- en km
    transmission     TEXT,
    fuel_type        TEXT,
    owner            TEXT,
    img_link         TEXT,
    vehicle_category TEXT,
    category         TEXT
);

CREATE TABLE IF NOT EXISTS gaaraas (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    brand            TEXT,
    model            TEXT,
    year             INTEGER,
    condition        TEXT,
    price            REAL,
    mileage          REAL,
    transmission     TEXT,
    fuel_type        TEXT,
    owner            TEXT,
    img_link         TEXT,
    vehicle_category TEXT,
    category         TEXT
);
