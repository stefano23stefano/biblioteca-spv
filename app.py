import streamlit as st
import streamlit.components.v1 as components
import requests
import pandas as pd
import qrcode
import barcode
from barcode.writer import ImageWriter
from bs4 import BeautifulSoup
import base64
import re
from io import BytesIO
from supabase import create_client, Client

st.set_page_config(
    page_title="situazione parola visione — Catalogo",
    page_icon="📚",
    layout="wide"
)

st.markdown("""
<style>
.stApp { background-color: #F8F7F4 !important; color: #111111 !important; }
label, p, span, div, .stMarkdown,
.stSelectbox label, .stTextInput label,
.stNumberInput label, .stTextArea label { color: #111111 !important; }
div[data-baseweb="select"] > div, input, textarea {
    background-color: #FFFFFF !important;
    color: #111111 !important;
    border: 1px solid #999999 !important;
}
div[data-baseweb="select"] span,
ul[role="listbox"], ul[role="listbox"] li {
    background-color: #FFFFFF !important;
    color: #111111 !important;
}
ul[role="listbox"] li:hover {
    background-color: #ECEAE4 !important;
    color: #000000 !important;
}
button[data-baseweb="tab"] { color: #111111 !important; font-weight: 600 !important; }
button[data-baseweb="tab"][aria-selected="true"] {
    color: #9E2A2B !important;
    border-bottom-color: #9E2A2B !important;
}
button[kind="primary"] {
    background-color: #9E2A2B !important;
    color: #FFFFFF !important;
    border: none !important;
}
button[kind="primary"] p, button[kind="primary"] span { color: #FFFFFF !important; }
button[kind="secondary"] {
    background-color: #FFFFFF !important;
    color: #111111 !important;
    border: 1px solid #111111 !important;
}
.header-box {
    border-bottom: 2px solid #111111;
    padding-bottom: 10px;
    margin-bottom: 20px;
}
.header-title {
    font-size: 2.1rem;
    font-weight: 800;
    letter-spacing: -0.5px;
    margin: 0;
    line-height: 1.1;
    color: #111111 !important;
}
.header-sub {
    font-size: 1.05rem;
    font-style: italic;
    color: #9E2A2B !important;
    margin-top: 4px;
}
.session-card {
    background-color: #FFFFFF;
    border: 1px solid #DCDAD3;
    border-left: 4px solid #9E2A2B;
    padding: 10px 12px;
    border-radius: 4px;
    margin-bottom: 8px;
    color: #111111 !important;
}
</style>
""", unsafe_allow_html=True)

st.markdown(
    '<div class="header-box">'
    '<div class="header-title">situazione parola visione</div>'
    '<div class="header-sub">inquieta, necessaria, sovversiva</div>'
    '</div>',
    unsafe_allow_html=True
)


@st.cache_resource
def init_supabase() -> Client:
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])


try:
    supabase = init_supabase()
except Exception:
    st.error("Errore connessione Supabase. Verifica i Secrets.")
    st.stop()

TASSONOMIA_FALLBACK = {"Letteratura & Altro": {"Altro": "ALT"}}
STATI_LETTURA = ["Da leggere", "In lettura", "Letto", "Consultazione"]

HEADERS_WEB = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7"
}


def carica_tassonomia():
    try:
        res = (
            supabase.table("categorie")
            .select("*")
            .order("macro_categoria")
            .order("sotto_categoria")
            .execute()
        )
        if not res.data:
            return TASSONOMIA_FALLBACK, []
        tass = {}
        for r in res.data:
            tass.setdefault(r["macro_categoria"], {})[r["sotto_categoria"]] = r["sigla"]
        return tass, res.data
    except Exception:
        return TASSONOMIA_FALLBACK, []


TASSONOMIA, RIGHE_CATEGORIE = carica_tassonomia()


def imposta_autofocus():
    components.html(
        """<script>
        const doc = window.parent.document;
        setTimeout(() => {
            for (let inp of doc.querySelectorAll('input[type="text"]')) {
                if (inp.placeholder && inp.placeholder.includes("Spara")) {
                    inp.focus();
                    break;
                }
            }
        }, 150);
        </script>""",
        height=0
    )


def calcola_prossimo_codice(macro: str, sotto: str) -> str:
    sigla = (
        TASSONOMIA.get(macro, {}).get(sotto)
        or "".join([c for c in sotto.upper() if c.isalpha()])[:3]
        or "LIB"
    )
    try:
        res = (
            supabase.table("biblioteca")
            .select("codice_collocazione")
            .like("codice_collocazione", f"{sigla}-%")
            .execute()
        )
        numeri = [
            int(r["codice_collocazione"].split("-")[1])
            for r in res.data
            if "-" in r.get("codice_collocazione", "")
            and r["codice_collocazione"].split("-")[1].isdigit()
        ]
        prossimo = max(numeri) + 1 if numeri else 1
    except Exception:
        prossimo = 1
    return f"{sigla}-{prossimo:03d}"


def cerca_libro_da_isbn(isbn: str):
    isbn_p = isbn.strip().replace("-", "").replace(" ", "")
    dati = {
        "isbn": isbn_p,
        "titolo": "",
        "autore": "",
        "editore": "",
        "anno": "",
        "pagine": 0,
        "prezzo": 0.0,
        "copertina_url": "",
        "fonte": ""
    }

    # 1. Google Books API
    try:
        url_gb = f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn_p}"
        res = requests.get(url_gb, timeout=5)
        if res.status_code == 200 and res.json().get("items"):
            item = res.json()["items"][0]
            info = item.get("volumeInfo", {})
            sale = item.get("saleInfo", {})
            tit = info.get("title", "")
            if tit:
                img = info.get("imageLinks", {}).get("thumbnail", "")
                dati.update({
                    "titolo": tit,
                    "autore": ", ".join(info.get("authors", [])),
                    "editore": info.get("publisher", ""),
                    "anno": info.get("publishedDate", "")[:4],
                    "pagine": info.get("pageCount", 0),
                    "copertina_url": img.replace("http://", "https://"),
                    "prezzo": float(sale.get("retailPrice", {}).get("amount", 0.0)),
                    "fonte": "Google Books"
                })
                return dati
    except Exception:
        pass

    # 2. OpenLibrary API
    try:
        url_ol = (
            f"https://openlibrary.org/api/books"
            f"?bibkeys=ISBN:{isbn_p}&format=json&jscmd=data"
        )
        res_ol = requests.get(url_ol, timeout=5)
        if res_ol.status_code == 200:
            ol = res_ol.json().get(f"ISBN:{isbn_p}", {})
            if ol and ol.get("title"):
                autori = [a.get("name", "") for a in ol.get("authors", [])]
                editori = [p.get("name", "") for p in ol.get("publishers", [])]
                dati.update({
                    "titolo": ol.get("title", ""),
                    "autore": ", ".join(autori),
                    "editore": ", ".join(editori),
                    "anno": str(ol.get("publish_date", ""))[-4:],
                    "pagine": ol.get("number_of_pages", 0),
                    "copertina_url": ol.get("cover", {}).get("medium", ""),
                    "fonte": "OpenLibrary"
                })
                return dati
    except Exception:
        pass

    # 3. OPAC SBN (Servizio Bibliotecario Nazionale)
    try:
        sbn_url = (
            f"https://opac.sbn.it/o/opac-api/titles-search-post"
            f"?core=sbn&item:5032:BID={isbn_p}&full-text-search={isbn_p}"
        )
        res_sbn = requests.get(sbn_url, headers=HEADERS_WEB, timeout=6)
        if res_sbn.status_code == 200:
            records = res_sbn.json().get("briefRecords", [])
            if records:
                rec = records[0]
                tit_raw = rec.get("title", "").split("/")[0].strip()
                aut_raw = rec.get("author", "").strip()
                pub_raw = rec.get("publication", "")
                anno_m = re.search(r"\b(19\d{2}|20\d{2})\b", pub_raw)
                ed_clean = (
                    pub_raw.split(":")[-1].split(",")[0].strip
