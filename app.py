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

# --- RICERCA METADATI DA ISBN ---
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
        res = requests.get(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn_pulito}", timeout=6)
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
        res_ol = requests.get(f"https://openlibrary.org/api/books?bibkeys=ISBN:{isbn_pulito}&format=json&jscmd=data", timeout=6)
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

# --- RICERCA METADATI DA TESTO (TITOLO / AUTORE) CON FALLBACK OPENLIBRARY ---
def cerca_libri_da_testo(query: str):
    risultati = []
    # 1. Google Books API
    try:
        res = requests.get(f"https://www.googleapis.com/books/v1/volumes?q={requests.utils.quote(query)}&maxResults=6", timeout=6)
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

    if risultati:
        return risultati

    # 2. Fallback OpenLibrary Search API (se Google Books non risponde o è limitato)
    try:
        res_ol = requests.get(f"https://openlibrary.org/search.json?q={requests.utils.quote(query)}&limit=6", timeout=6)
        if res_ol.status_code == 200:
            docs = res_ol.json().get("docs", [])
            for doc in docs:
                isbns = doc.get("isbn", [])
                isbn_13 = next((x for x in isbns if len(x) == 13), isbns[0] if isbns else "")
                cover_id = doc.get("cover_i")
                cover_url = f"https://covers.openlibrary.org/b/id/{cover_id}-M.jpg" if cover_id else ""
                risultati.append({
                    "isbn": isbn_13,
                    "titolo": doc.get("title", ""),
                    "autore": ", ".join(doc.get("author_name", [])),
                    "editore": ", ".join(doc.get("publisher", [])[:1]),
                    "anno": str(doc.get("first_publish_year", "")),
                    "pagine": doc.get("number_of_pages_median", 0) or 0,
                    "prezzo": 0.0,
                    "copertina_url": cover_url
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
if "messaggio_ricerca" not in st.session_state:
    st.session_state.messaggio_ricerca = ""
if "campo_ricerca_val" not in st.session_state:
    st.session_state.campo_ricerca_val = ""

def esegui_ricerca():
    q_clean = st.session_state.campo_ricerca_val.strip()
    if not q_clean:
        st.session_state.messaggio_ricerca = "⚠️ Inserisci un codice ISBN oppure un titolo/autore prima di cercare."
        return

    solo_cifre = q_clean.replace("-", "").replace(" ", "")
    is_isbn = (len(solo_cifre) in [10, 13]) and (solo_cifre[:-1].isdigit())

    if is_isbn:
        st.session_state.risultati_testo = []
        esistente = supabase.table("biblioteca").select("*").eq("isbn", solo_cifre).execute()
        if esistente.data:
            st.session_state.messaggio_ricerca = f"⚠️ Volume già presente in catalogo con codice **{esistente.data[0]['codice_collocazione']}**. Puoi modificarlo qui sotto."
            st.session_state.libro_corrente = esistente.data[0]
            st.session_state.libro_corrente["prezzo"] = float(esistente.data[0].get("prezzo_copertina") or 0.0)
        else:
            dati_trovati = cerca_libro_da_isbn(solo_cifre)
            st.session_state.libro_corrente = dati_trovati
            if dati_trovati.get("titolo"):
                st.session_state.messaggio_ricerca = f"✅ Trovato: **{dati_trovati['titolo']}**"
            else:
                st.session_state.messaggio_ricerca = f"ℹ️ Nessun metadato automatico trovato per ISBN `{solo_cifre}`: compila i campi manualmente qui sotto."
        st.session_state.campo_ricerca_val = ""
    else:
        st.session_state.libro_corrente = None
        risultati = cerca_libri_da_testo(q_clean)
        st.session_state.risultati_testo = risultati
        if risultati:
            st.session_state.messaggio_ricerca = f"✅ Trovati **{len(risultati)}** risultati per '{q_clean}'."
        else:
            st.session_state.messaggio_ricerca = f"⚠️ Nessun libro trovato online per '{q_clean}'. Usa **Scheda Vuota Manuale**."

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
    col_bar1, col_bar2, col_bar3 = st.columns([2.6, 0.7, 1])
    with col_bar1:
        st.text_input(
            "Scansione o Ricerca",
            key="campo_ricerca_val",
            placeholder="Spara o digita ISBN, oppure scrivi Titolo e Autore e premi Invio...",
            label_visibility="collapsed",
            on_change=esegui_ricerca
        )
    with col_bar2:
        if st.button("🔍 Cerca", use_container_width=True):
            esegui_ricerca()
            st.rerun()

    with col_bar3:
        if st.button("✍️ Scheda Vuota Manuale", use_container_width=True):
            prima_macro = list(TASSONOMIA.keys())[0]
            prima_sotto = list(TASSONOMIA[prima_macro].keys())[0]
            st.session_state.risultati_testo = []
            st.session_state.messaggio_ricerca = ""
            st.session_state.libro_corrente = {
                "isbn": "",
                "titolo": "",
                "autore": "",
                "editore": "",
                "anno": "",
                "pagine": 0,
                "prezzo": 0.0,
                "copertina_url": "",
                "macro_categoria": prima_macro,
                "sotto_categoria": prima_sotto,
                "stato_lettura": "Da leggere",
                "scaffale": "",
                "note_lettura": ""
            }
            st.rerun()

    if st.session_state.messaggio_ricerca:
        st.info(st.session_state.messaggio_ricerca)

    if st.session_state.risultati_testo:
        st.markdown("#### Risultati trovati online (scegli il volume corrispondente):")
        for idx, res_item in enumerate(st.session_state.risultati_testo):
            r_col1, r_col2 = st.columns([4, 1])
            desc = f"**{res_item['titolo']}** — {res_item['autore']} ({res_item['editore']}, {res_item['anno']}) · ISBN: `{res_item['isbn'] or 'N/D'}`"
            r_col1.markdown(desc)
            if r_col2.button("Seleziona", key=f"sel_res_{idx}", use_container_width=True):
                st.session_state.libro_corrente = res_item
                st.session_state.risultati_testo = []
                st.session_state.messaggio_ricerca = ""
                st.session_state.campo_ricerca_val = ""
                st.rerun()
        st.divider()

    if st.session_state.libro_corrente is None and not st.session_state.risultati_testo:
        imposta_autofocus()

    col_sx, col_dx = st.columns([0.65, 0.35], gap="large")

    with col_sx:
        if st.session_state.libro_corrente is not None:
            libro = st.session_state.libro_corrente
            st.subheader("Scheda Volume")

            c_img, c_meta = st.columns([1, 3])
            with c_img:
                if libro.get("copertina_url"):
                    st.image(libro["copertina_url"], width=120)
                else:
                    st.caption("Nessuna copertina")
                if st.button("❌ Annulla", use_container_width=True):
                    st.session_state.libro_corrente = None
                    st.session_state.messaggio_ricerca = ""
                    st.rerun()

            with c_meta:
                macro_list = list(TASSONOMIA.keys())
                default_macro = libro.get("macro_categoria") if libro.get("macro_categoria") in macro_list else macro_list[0]
                
                m_col1, m_col2 = st.columns(2)
                macro_sel = m_col1.selectbox("Macro-categoria *", options=macro_list, index=macro_list.index(default_macro))
                
                sotto_list = list(TASSONOMIA[macro_sel].keys())
                default_sotto = libro.get("sotto_categoria") if libro.get("sotto_categoria") in sotto_list else sotto_list[0]
                sotto_sel = m_col2.selectbox("Sotto-categoria *", options=sotto_list, index=sotto_list.index(default_sotto))

                codice_proposto = libro.get("codice_collocazione") or calcola_prossimo_codice(macro_sel, sotto_sel)

                with st.form("form_salva_volume"):
                    r1_a, r1_b = st.columns([2, 1])
                    titolo = r1_a.text_input("Titolo *", value=libro.get("titolo", ""))
                    codice_collocazione = r1_b.text_input("Codice Collocazione *", value=codice_proposto)

                    r2_a, r2_b, r2_c = st.columns([2, 2, 1])
                    autore = r2_a.text_input("Autore", value=libro.get("autore", ""))
                    editore = r2_b.text_input("Editore", value=libro.get("editore", ""))
