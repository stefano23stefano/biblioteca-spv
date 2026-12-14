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
            if ol_data:
                dati["titolo"] = ol_data.get("title", "")
                dati["autore"] = ", ".join([a.get("name") for a in ol_data.get("authors", [])])
                dati["editore"] = ", ".join([p.get("name") for p in ol_data.get("publishers", [])])
                dati["anno"] = str(ol_data.get("publish_date", ""))[-4:]
                dati["pagine"] = ol_data.get("number_of_pages", 0)
                if "cover" in ol_data:
                    dati["copertina_url"] = ol_data["cover"].get("medium", "")
    except Exception:
        pass

    return dati

def cerca_libri_da_testo(query: str):
    risultati = []
    try:
        res = requests.get(f"https://www.googleapis.com/books/v1/volumes?q={requests.utils.quote(query)}&maxResults=6", timeout=5)
        if res.status_code == 200:
            items = res.json().get("items", [])
            for item in items:
                info = item.get("volumeInfo", {})
                sale = item.get("saleInfo", {})
                isbn_trovato = ""
                for id_obj in info.get("industryIdentifiers", []):
                    if id_obj.get("type") in ["ISBN_13", "ISBN_10"]:
                        isbn_trovato = id_obj.get("identifier", "")
                        if id_obj.get("type") == "ISBN_13":
                            break
                risultati.append({
                    "isbn": isbn_trovato,
                    "titolo": info.get("title", ""),
                    "autore": ", ".join(info.get("authors", [])),
                    "editore": info.get("publisher", ""),
                    "anno": info.get("publishedDate", "")[:4],
                    "pagine": info.get("pageCount", 0),
                    "prezzo": float(sale.get("retailPrice", {}).get("amount", 0.0)),
                    "copertina_url": info.get("imageLinks", {}).get("thumbnail", "").replace("http://", "https://")
                })
    except Exception:
        pass
    return risultati

# --- GENERATORE CODICE A BARRE CODE 128 IN BASE64 ---
def genera_barcode_b64(testo_codice: str) -> str:
    CODE128 = barcode.get_barcode_class("code128")
    writer = ImageWriter()
    cod_bar = CODE128(testo_codice, writer=writer)
    buf = BytesIO()
    cod_bar.write(buf, options={
        "module_width": 0.28,
        "module_height": 7.5,
        "quiet_zone": 1.5,
        "write_text": False
    })
    return base64.b64encode(buf.getvalue()).decode()

# --- STATO SESSIONE ---
if "libro_corrente" not in st.session_state:
    st.session_state.libro_corrente = None
if "risultati_testo" not in st.session_state:
    st.session_state.risultati_testo = []
if "coda_sessione" not in st.session_state:
    st.session_state.coda_sessione = []

# --- NAVIGAZIONE PRINCIPALE ---
tab_scan, tab_etichette, tab_archivio, tab_categorie = st.tabs([
    "🔫 Acquisizione Rapida",
    "🏷️ Stampa Etichette (50×30 mm)",
    "📖 Archivio & Analisi",
    "⚙️ Gestione Categorie"
])

# =========================================================
# TAB 1: ACQUISIZIONE RAPIDA (SPLIT-VIEW)
# =========================================================
with tab_scan:
    col_bar1, col_bar2 = st.columns([3, 1])
    with col_bar1:
        with st.form("form_scansione", clear_on_submit=True):
            query_input = st.text_input(
                "Scansione o Ricerca",
                placeholder="Spara o digita ISBN, oppure scrivi Titolo e Autore...",
                label_visibility="collapsed"
            )
            cerca_btn = st.form_submit_button("🔍 Cerca su Database Online", use_container_width=True)

    with col_bar2:
        if st.button("✍️ Scheda Vuota Manuale", use_container_width=True):
            prima_macro = list(TASSONOMIA.keys())[0]
            prima_sotto = list(TASSONOMIA[prima_macro].keys())[0]
            st.session_state.risultati_testo = []
