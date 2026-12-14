import streamlit as st
import streamlit.components.v1 as components
import requests
import pandas as pd
import qrcode
import barcode
from barcode.writer import ImageWriter
import base64
from io import BytesIO
from supabase import create_client, Client

# --- CONFIGURAZIONE PAGINA ---
st.set_page_config(
    page_title="situazione parola visione — Catalogo",
    page_icon="📚",
    layout="wide"
)

# --- STILE EDITORIALE PERSONALIZZATO AD ALTO CONTRASTO ---
st.markdown("""
<style>
    .stApp {
        background-color: #F8F7F4 !important;
        color: #111111 !important;
    }
    label, p, span, div, .stMarkdown, .stSelectbox label, .stTextInput label, .stNumberInput label, .stTextArea label {
        color: #111111 !important;
    }
    div[data-baseweb="select"] > div {
        background-color: #FFFFFF !important;
        color: #111111 !important;
        border: 1px solid #999999 !important;
    }
    div[data-baseweb="select"] span {
        color: #111111 !important;
    }
    ul[role="listbox"] {
        background-color: #FFFFFF !important;
    }
    ul[role="listbox"] li {
        color: #111111 !important;
        background-color: #FFFFFF !important;
    }
    ul[role="listbox"] li:hover {
        background-color: #ECEAE4 !important;
        color: #000000 !important;
    }
    input, textarea {
        background-color: #FFFFFF !important;
        color: #111111 !important;
        border: 1px solid #999999 !important;
    }
    button[data-baseweb="tab"] {
        color: #111111 !important;
        font-weight: 600 !important;
    }
    button[data-baseweb="tab"][aria-selected="true"] {
        color: #9E2A2B !important;
        border-bottom-color: #9E2A2B !important;
    }
    button[kind="primary"] {
        background-color: #9E2A2B !important;
        color: #FFFFFF !important;
        border: none !important;
    }
    button[kind="primary"] p, button[kind="primary"] span {
        color: #FFFFFF !important;
    }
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

# --- INTESTAZIONE APPLICAZIONE ---
st.markdown("""
<div class="header-box">
    <div class="header-title">situazione parola visione</div>
    <div class="header-sub">inquieta, necessaria, sovversiva</div>
</div>
""", unsafe_allow_html=True)

# --- CONNESSIONE SUPABASE ---
@st.cache_resource
def init_supabase() -> Client:
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)

try:
    supabase = init_supabase()
except Exception:
    st.error("Errore di connessione a Supabase. Verifica i Secrets su Streamlit Cloud.")
    st.stop()

# --- CARICAMENTO DINAMICO TASSONOMIA DAL DATABASE ---
TASSONOMIA_FALLBACK = {
    "Letteratura & Altro": {"Altro": "ALT"}
}

def carica_tassonomia():
    try:
        res = supabase.table("categorie").select("*").order("macro_categoria", desc=False).order("sotto_categoria", desc=False).execute()
        if not res.data:
            return TASSONOMIA_FALLBACK, []
        tass = {}
        for row in res.data:
            m = row["macro_categoria"]
            s = row["sotto_categoria"]
            sig = row["sigla"]
            if m not in tass:
                tass[m] = {}
            tass[m][s] = sig
        return tass, res.data
    except Exception:
        return TASSONOMIA_FALLBACK, []

TASSONOMIA, RIGHE_CATEGORIE = carica_tassonomia()
STATI_LETTURA = ["Da leggere", "In lettura", "Letto", "Consultazione"]

# --- FUNZIONE AUTO-FOCUS JAVASCRIPT ---
def imposta_autofocus():
    components.html(
        """
        <script>
            const doc = window.parent.document;
            setTimeout(() => {
                const inputs = doc.querySelectorAll('input[type="text"]');
                for (let input of inputs) {
                    if (input.placeholder && input.placeholder.includes("Spara o digita ISBN")) {
                        input.focus();
                        input.select();
                        break;
                    }
                }
            }, 150);
        </script>
        """,
        height=0,
    )

# --- CALCOLO PROGRESSIVO CODICE COLLOCAZIONE (SIGLA-001) ---
def calcola_prossimo_codice(macro: str, sotto: str) -> str:
    sigla = TASSONOMIA.get(macro, {}).get(sotto)
    if not sigla:
        sigla = "".join([c for c in sotto.upper() if c.isalpha()])[:3] or "LIB"
    
    try:
        res = supabase.table("biblioteca").select("codice_collocazione").like("codice_collocazione", f"{sigla}-%").execute()
        numeri_usati = []
        for row in res.data:
            cod = row.get("codice_collocazione", "")
            parti = cod.split("-")
            if len(parti) == 2 and parti[1].isdigit():
                numeri_usati.append(int(parti[1]))
        prossimo_num = max(numeri_usati) + 1 if numeri_usati else 1
    except Exception:
        prossimo_num = 1

    return f"{sigla}-{prossimo_num:03d}"

# --- RICERCA METADATI DA ISBN O TESTO (TITOLO/AUTORE) ---
def cerca_libro_da_isbn(isbn: str):
    isbn_pulito = isbn.strip().replace("-", "")
    dati = {
        "isbn": isbn_pulito,
        "titolo": "",
        "autore": "",
        "editore": "",
        "anno": "",
        "pagine": 0,
        "prezzo": 0.0,
        "copertina_url": ""
    }

    # 1. Google Books API
    try:
        res = requests.get(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn_pulito}", timeout=5)
        if res.status_code == 200:
            json_data = res.json()
            if "items" in json_data and len(json_data["items"]) > 0:
                info = json_data["items"][0].get("volumeInfo", {})
                sale = json_data["items"][0].get("saleInfo", {})
                
                dati["titolo"] = info.get("title", "")
                dati["autore"] = ", ".join(info.get("authors", []))
                dati["editore"] = info.get("publisher", "")
                dati["anno"] = info.get("publishedDate", "")[:4]
                dati["pagine"] = info.get("pageCount", 0)
                
                if "imageLinks" in info:
                    dati["copertina_url"] = info["imageLinks"].get("thumbnail", "").replace("http://", "https://")
                
                if "retailPrice" in sale:
                    dati["prezzo"] = float(sale["retailPrice"].get("amount", 0.0))
                
                if dati["titolo"]:
                    return dati
    except Exception:
        pass

    # 2. Fallback OpenLibrary API
    try:
        res_ol = requests.get(f"https://openlibrary.org/api/books?bibkeys=ISBN:{isbn_pulito}&format=json&jscmd=data", timeout=5)
        if res_ol.status_code == 200:
            ol_data = res_ol.json().get(f"ISBN:{isbn_pulito}", {})
            if ol
