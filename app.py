import re
import time
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

import db
from config import GOOGLE_FORM_URL, KOBO_FORM_URL

st.set_page_config(page_title="Car Listings Dashboard", page_icon="🚗", layout="wide")
px.defaults.template = "plotly_white"
px.defaults.color_discrete_sequence = ["#0F766E", "#F59E0B", "#14B8A6", "#E11D48", "#6366F1", "#84CC16"]

st.markdown("""
<style>
.block-container {padding-top: 2rem;}
.hero {background: linear-gradient(120deg, #0F766E, #14B8A6); color: white;
       padding: 1.4rem 1.8rem; border-radius: 16px; margin-bottom: 1.2rem;}
.hero h1 {color: white; margin: 0; font-size: 2rem;}
.hero p {margin: .3rem 0 0; opacity: .9;}
div[data-testid="stMetric"] {background: #F0FDFA; border: 1px solid #CCFBF1;
       border-radius: 14px; padding: 14px 16px;}
section[data-testid="stSidebar"] {border-right: 1px solid #CCFBF1;}
.stButton > button, .stDownloadButton > button {border-radius: 10px;}
</style>
""", unsafe_allow_html=True)

DATA_DIR = Path(__file__).parent / "data"

SOURCES = {
    "Dakar-Auto": {
        "table": "dakar_auto",
        "url": "https://dakar-auto.com/senegal/voitures-4?&page={}",
        "card": "div.listing-card",
        "raw": db.find_csv(["dakar"], ["gaaraas", "clean"]),
    },
    "Gaaraas": {
        "table": "gaaraas",
        "url": "https://www.gaaraas.com/fr/users/dakar-auto?page={}",
        "card": "a.common-ad-card",
        "raw": db.find_csv(["gaaraas"], ["clean"]),
    },
}
TABLE_LABEL = {cfg["table"]: name for name, cfg in SOURCES.items()}
TWO_WORD_BRANDS = ["Land Rover", "Alfa Romeo", "Great Wall", "Aston Martin"]
FUELS = r"(Diesel|Essence|Hybride|Electrique|Électrique|GPL)"


@st.cache_resource
def setup_database():
    db.init_db()
    return True


# ------------------------------------------------------------------ SCRAPING (Selenium)
def clean_txt(s):
    return re.sub(r"\s+", " ", s or "").strip()


def to_int(s):
    digits = re.sub(r"[^\d]", "", s or "")
    return int(digits) if digits else None


def get_text(parent, css):
    try:
        return clean_txt(parent.find_element(By.CSS_SELECTOR, css).get_attribute("textContent"))
    except Exception:
        return None


def get_img(parent):
    try:
        return parent.find_element(By.CSS_SELECTOR, "img.img-fluid").get_attribute("src")
    except Exception:
        return None


def split_brand_model(rest):
    for b in TWO_WORD_BRANDS:
        if rest.lower().startswith(b.lower()):
            return b, rest[len(b):].strip() or None
    parts = rest.split(" ", 1)
    return parts[0], (parts[1] if len(parts) > 1 else None)


def parse_dakar_auto(card):
    title = get_text(card, "h2.listing-card__header__title a") or ""
    m = re.match(r"(.*?)\s+(\d{4})$", title)          # "Hyundai Tuckson 2013"
    rest, year = (m.group(1), m.group(2)) if m else (title, None)
    brand, model = split_brand_model(rest)
    attrs = get_text(card, "ul.listing-card__attribute-list") or ""
    km = re.search(r"([\d\s]+)\s*km", attrs, re.I)
    gb = re.search(r"(Automatique|Manuelle|Semi[- ]?automatique)", attrs, re.I)
    fuel = re.search(FUELS, attrs, re.I)
    return {
        "brand": brand, "model": model, "year": year,
        "price": to_int(get_text(card, "h3.listing-card__header__price")),
        "mileage": to_int(km.group(1)) if km else None,
        "transmission": gb.group(1).capitalize() if gb else None,
        "fuel_type": fuel.group(1).capitalize() if fuel else None,
        "img_link": get_img(card),
    }


def parse_gaaraas(card):
    title = clean_txt(card.find_element(By.CSS_SELECTOR, "div.ad-specification h4").get_attribute("title"))
    m = re.match(r"(\d{4})\s+(.*)", title)             # "2012 Peugeot 308"
    year, rest = (m.group(1), m.group(2)) if m else (None, title)
    brand, model = split_brand_model(rest)
    text = clean_txt(" ".join(
        s.get_attribute("textContent")
        for s in card.find_elements(By.CSS_SELECTOR, "div.specification-section")
    ))
    price = re.search(r"Prix\s*CFA\s*([\d\s]+?)\s*Kilom", text)
    km = re.search(r"Kilom[ée]trage\s*([\d\s]+?)\s*km", text, re.I)
    gb = re.search(r"(Automatique|Manuelle)", text, re.I)
    fuel = re.search(FUELS, text, re.I)
    return {
        "brand": brand, "model": model, "year": year,
        "price": to_int(price.group(1)) if price else None,
        "mileage": to_int(km.group(1)) if km else None,
        "transmission": gb.group(1).capitalize() if gb else None,
        "fuel_type": fuel.group(1).capitalize() if fuel else None,
        "img_link": get_img(card),
    }


PARSERS = {"Dakar-Auto": parse_dakar_auto, "Gaaraas": parse_gaaraas}


def make_driver():
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1280,1000")
    for binary in ("/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if Path(binary).exists():
            opts.binary_location = binary
            break
    return webdriver.Chrome(options=opts)


def scrape(source, first_page, last_page, progress=None):
    cfg, parse = SOURCES[source], PARSERS[source]
    driver, rows = make_driver(), []
    wait = WebDriverWait(driver, 15)
    try:
        total = last_page - first_page + 1
        for i, page in enumerate(range(first_page, last_page + 1), start=1):
            driver.get(cfg["url"].format(page))
            try:
                wait.until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, cfg["card"])))
            except Exception:
                break  # plus d'annonces
            for card in driver.find_elements(By.CSS_SELECTOR, cfg["card"]):
                try:
                    rows.append(parse(card))
                except Exception:
                    continue
            if progress:
                progress.progress(i / total, text=f"Page {page} ({len(rows)} annonces)")
            time.sleep(1)
    finally:
        driver.quit()
    return pd.DataFrame(rows).drop_duplicates().reset_index(drop=True)


# ------------------------------------------------------------------ DATA
@st.cache_data(show_spinner=False)
def load_all(_counts):
    frames = []
    for table in db.TABLES:
        d = db.read_table(table)
        d["source"] = TABLE_LABEL[table]
        frames.append(d)
    return pd.concat(frames, ignore_index=True)


def fmt(n):
    return f"{int(n):,}".replace(",", " ")


# ------------------------------------------------------------------ PAGES
def page_scrape():
    st.header("🔎 Scrape data across multiple pages")
    st.caption("Scraping avec Selenium. Maximum 20 pages par lancement.")
    source = st.selectbox("Source", list(SOURCES))
    c1, c2 = st.columns(2)
    first = c1.number_input("First page", min_value=1, value=1, step=1)
    last = c2.number_input("Last page", min_value=1, value=3, step=1)

    if st.button("Start scraping", type="primary"):
        if last < first:
            st.error("La dernière page doit être supérieure ou égale à la première.")
            return
        if last - first + 1 > 20:
            st.warning("Maximum 20 pages par lancement.")
            return
        bar = st.progress(0.0, text="Démarrage...")
        try:
            df = scrape(source, int(first), int(last), bar)
        except Exception as e:
            bar.empty()
            st.error(f"Erreur pendant le scraping : {e}")
            return
        bar.empty()
        if df.empty:
            st.warning("Aucune donnée récupérée.")
            return
        st.session_state["scraped"] = (source, df)

    if "scraped" in st.session_state:
        source, df = st.session_state["scraped"]
        st.success(f"{len(df)} annonces récupérées sur {source}.")
        st.dataframe(df.drop(columns=["img_link"], errors="ignore"), width="stretch")
        c1, c2 = st.columns(2)
        c1.download_button("Download scraped data (CSV)", df.to_csv(index=False).encode("utf-8-sig"),
                           f"{SOURCES[source]['table']}_scraped.csv", "text/csv")
        if c2.button("Save to SQL database"):
            n = db.insert_df(SOURCES[source]["table"], df)
            st.cache_data.clear()
            st.success(f"{n} annonces ajoutées à la table « {SOURCES[source]['table']} ».")


def page_raw():
    st.header("⬇️ Download raw data (Web Scraper)")
    st.caption("Données brutes, non nettoyées, collectées avec l'extension Chrome Web Scraper (no-code).")
    for name, cfg in SOURCES.items():
        path = cfg["raw"]
        if path.exists():
            size = path.stat().st_size / 1e6
            st.download_button(f"Download raw data — {name} ({size:.1f} Mo)", path.read_bytes(),
                               path.name, "text/csv", key=f"raw_{name}")
        else:
            st.warning(f"Fichier manquant : data/{path.name}")


def page_dashboard():
    st.header("📊 Dashboard — cleaned data (Selenium)")
    df = load_all(tuple(db.table_counts().values()))

    with st.sidebar:
        st.subheader("Filters")
        srcs = st.multiselect("Source", sorted(df["source"].unique()), default=sorted(df["source"].unique()))
        clip = st.checkbox("Exclude implausible values", value=True,
                           help="Année 1990-2026, prix 100 000 à 300 000 000 F CFA, kilométrage ≤ 1 000 000 km.")
        brands = st.multiselect("Brand", sorted(df["brand"].dropna().unique()))
        trans = st.multiselect("Transmission", sorted(df["transmission"].dropna().unique()))
        fuels = st.multiselect("Fuel type", sorted(df["fuel_type"].dropna().unique()))
        cats = st.multiselect("Vehicle category", sorted(df["vehicle_category"].dropna().unique()))

    f = df[df["source"].isin(srcs)]
    if clip:
        f = f[f["year"].between(1990, 2026) & f["price"].between(100_000, 300_000_000)]
        f = f[f["mileage"].isna() | (f["mileage"] <= 1_000_000)]
    if brands:
        f = f[f["brand"].isin(brands)]
    if trans:
        f = f[f["transmission"].isin(trans)]
    if fuels:
        f = f[f["fuel_type"].isin(fuels)]
    if cats:
        f = f[f["vehicle_category"].isin(cats)]

    if f.empty:
        st.warning("Aucune annonce avec ces filtres.")
        return

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Listings", fmt(len(f)))
    k2.metric("Median price (F CFA)", fmt(f["price"].median()) if f["price"].notna().any() else "-")
    k3.metric("Median mileage (km)", fmt(f["mileage"].median()) if f["mileage"].notna().any() else "-")
    k4.metric("Brands", f["brand"].nunique())

    a, b = st.columns(2)
    top = f["brand"].value_counts().head(10).reset_index()
    top.columns = ["brand", "count"]
    a.plotly_chart(px.bar(top, x="brand", y="count", title="Top 10 brands"), width="stretch")
    b.plotly_chart(px.histogram(f.dropna(subset=["price"]), x="price", nbins=50, title="Price distribution (F CFA)"),
                   width="stretch")

    c, d = st.columns(2)
    by_year = f.dropna(subset=["year", "price"]).groupby("year", as_index=False)["price"].median()
    c.plotly_chart(px.line(by_year, x="year", y="price", markers=True, title="Median price by year"),
                   width="stretch")
    tr = f["transmission"].value_counts().reset_index()
    tr.columns = ["transmission", "count"]
    d.plotly_chart(px.pie(tr, names="transmission", values="count", title="Transmission"), width="stretch")

    e, g = st.columns(2)
    fu = f["fuel_type"].value_counts().reset_index()
    fu.columns = ["fuel_type", "count"]
    e.plotly_chart(px.pie(fu, names="fuel_type", values="count", title="Fuel type"), width="stretch")
    vc = f["vehicle_category"].value_counts().head(12).reset_index()
    vc.columns = ["vehicle_category", "count"]
    g.plotly_chart(px.bar(vc, x="count", y="vehicle_category", orientation="h", title="Vehicle category"),
                   width="stretch")

    h, i = st.columns(2)
    models = (f.dropna(subset=["model"]).assign(vehicle=lambda x: x["brand"] + " " + x["model"].astype(str))
              ["vehicle"].value_counts().head(10).reset_index())
    models.columns = ["vehicle", "count"]
    h.plotly_chart(px.bar(models, x="count", y="vehicle", orientation="h", title="Top 10 models"),
                   width="stretch")
    sc = f.dropna(subset=["mileage", "price"])
    sc = sc.sample(min(3000, len(sc)), random_state=1) if len(sc) else sc
    i.plotly_chart(px.scatter(sc, x="mileage", y="price", color="source", opacity=0.6,
                              title="Price vs mileage (sample)"), width="stretch")

    with st.expander("Show data"):
        st.dataframe(f.drop(columns=["img_link"]).head(1000), width="stretch")


def page_database():
    st.header("🗄️ SQL database (SQLite)")
    st.caption("Une table par source, même structure. Les données nettoyées alimentent le dashboard.")
    counts = db.table_counts()
    cols = st.columns(len(counts))
    for col, (table, n) in zip(cols, counts.items()):
        col.metric(f"Table {table}", fmt(n) + " rows")

    with st.expander("Schema (schema.sql)"):
        st.code(db.SCHEMA_PATH.read_text(encoding="utf-8"), language="sql")

    st.subheader("Run a SQL query (read-only)")
    default = ("SELECT brand, COUNT(*) AS listings, ROUND(AVG(price)) AS avg_price\n"
               "FROM dakar_auto\nWHERE price BETWEEN 100000 AND 300000000\n"
               "GROUP BY brand\nORDER BY listings DESC\nLIMIT 10;")
    sql = st.text_area("SQL", default, height=150)
    if st.button("Run query"):
        try:
            res = db.query_readonly(sql)
            st.dataframe(res, width="stretch")
        except Exception as e:
            st.error(f"Erreur : {e}")


def page_forms():
    st.header("📝 Evaluation forms")
    st.write("Merci d'évaluer l'application via l'un des deux formulaires (5 à 10 minutes).")
    c1, c2 = st.columns(2)
    c1.link_button("Open Kobo form", KOBO_FORM_URL, width="stretch")
    c2.link_button("Open Google Form", GOOGLE_FORM_URL, width="stretch")


# ------------------------------------------------------------------ MAIN
setup_database()
st.markdown(
    '<div class="hero"><h1>🚗 Car Listings — Dakar-Auto &amp; Gaaraas</h1>'
    '<p>Scraping, nettoyage et analyse des annonces automobiles au Sénégal</p></div>',
    unsafe_allow_html=True,
)
PAGES = {
    "Scrape data": page_scrape,
    "Raw data (Web Scraper)": page_raw,
    "Dashboard": page_dashboard,
    "SQL database": page_database,
    "Evaluation forms": page_forms,
}
PAGES[st.sidebar.radio("Navigation", list(PAGES))]()
