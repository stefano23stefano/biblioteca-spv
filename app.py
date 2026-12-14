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

st.set_page_config(page_title="situazione parola visione — Catalogo", page_icon="📚", layout="wide")

st.markdown("""
<style>
.stApp { background-color: #F8F7F4 !important; color: #111111 !important; }
label, p, span, div, .stMarkdown, .stSelectbox label, .stTextInput label, .stNumberInput label, .stTextArea label { color: #111111 !important; }
div[data-baseweb="select"] > div, input, textarea { background-color: #FFFFFF !important; color: #111111 !important; border: 1px solid #999999 !important; }
div[data-baseweb="select"] span, ul[role="listbox"], ul[role="listbox"] li { background-color: #FFFFFF !important; color: #111111 !important; }
ul[role="listbox"] li:hover { background-color: #ECEAE4 !important; color: #000000 !important; }
button[data-baseweb="tab"] { color: #111111 !important; font-weight: 600 !important; }
button[data-baseweb="tab"][aria-selected="true"] { color: #9E2A2B !important; border-bottom-color: #9E2A2B !important; }
button[kind="primary"] { background-color: #9E2A2B !important; color: #FFFFFF !important; border: none !important; }
button[kind="primary"] p, button[kind="primary"] span { color: #FFFFFF !important; }
button[kind="secondary"] { background-color: #FFFFFF !important; color: #111111 !important; border: 1px solid #111111 !important; }
.header-box { border-bottom: 2px solid #111111; padding-bottom: 10px; margin-bottom: 20px; }
.header-title { font-size: 2.1rem; font-weight: 800; letter-spacing: -0.5px; margin: 0; line-height: 1.1; color: #111111 !important; }
.header-sub { font-size: 1.05rem; font-style: italic; color: #9E2A2B !important; margin-top: 4px; }
.session-card { background-color: #FFFFFF; border: 1px solid #DCDAD3; border-left: 4px solid #9E2A2B; padding: 10px 12px; border-radius: 4px; margin-bottom: 8px; color: #111111 !important; }
</style>
""", unsafe_allow_html=True)

st.markdown('<div class="header-box"><div class="header-title">situazione parola visione</div><div class="header-sub">inquieta, necessaria, sovversiva</div></div>', unsafe_allow_html=True)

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

def carica_tassonomia():
    try:
        res = supabase.table("categorie").select("*").order("macro_categoria").order("sotto_categoria").execute()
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
    components.html("""<script>
        const doc = window.parent.document;
        setTimeout(() => {
            for (let inp of doc.querySelectorAll('input[type="text"]')) {
                if (inp.placeholder && inp.placeholder.includes("Spara")) { inp.focus(); break; }
            }
        }, 150);
    </script>""", height=0)

def calcola_prossimo_codice(macro: str, sotto: str) -> str:
    sigla = TASSONOMIA.get(macro, {}).get(sotto) or "".join([c for c in sotto.upper() if c.isalpha()])[:3] or "LIB"
    try:
        res = supabase.table("biblioteca").select("codice_collocazione").like("codice_collocazione", f"{sigla}-%").execute()
        numeri = [int(r["codice_collocazione"].split("-")[1]) for r in res.data if "-" in r.get("codice_collocazione", "") and r["codice_collocazione"].split("-")[1].isdigit()]
        prossimo = max(numeri) + 1 if numeri else 1
    except Exception:
        prossimo = 1
    return f"{sigla}-{prossimo:03d}"

def cerca_libro_da_isbn(isbn: str):
    isbn_p = isbn.strip().replace("-", "")
    dati = {"isbn": isbn_p, "titolo": "", "autore": "", "editore": "", "anno": "", "pagine": 0, "prezzo": 0.0, "copertina_url": ""}
    try:
        res = requests.get(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn_p}", timeout=6)
        if res.status_code == 200 and res.json().get("items"):
            item = res.json()["items"][0]
            info, sale = item.get("volumeInfo", {}), item.get("saleInfo", {})
            dati.update({
                "titolo": info.get("title", ""),
                "autore": ", ".join(info.get("authors", [])),
                "editore": info.get("publisher", ""),
                "anno": info.get("publishedDate", "")[:4],
                "pagine": info.get("pageCount", 0),
                "copertina_url": info.get("imageLinks", {}).get("thumbnail", "").replace("http://", "https://"),
                "prezzo": float(sale.get("retailPrice", {}).get("amount", 0.0))
            })
            if dati["titolo"]:
                return dati
    except Exception:
        pass

    try:
        res_ol = requests.get(f"https://openlibrary.org/api/books?bibkeys=ISBN:{isbn_p}&format=json&jscmd=data", timeout=6)
        if res_ol.status_code == 200:
            ol = res_ol.json().get(f"ISBN:{isbn_p}", {})
            if ol:
                dati.update({
                    "titolo": ol.get("title", ""),
                    "autore": ", ".join([a.get("name", "") for a in ol.get("authors", [])]),
                    "editore": ", ".join([p.get("name", "") for p in ol.get("publishers", [])]),
                    "anno": str(ol.get("publish_date", ""))[-4:],
                    "pagine": ol.get("number_of_pages", 0),
                    "copertina_url": ol.get("cover", {}).get("medium", "")
                })
    except Exception:
        pass
    return dati

def cerca_libri_da_testo(query: str):
    risultati = []
    q_enc = requests.utils.quote(query)
    try:
        res = requests.get(f"https://www.googleapis.com/books/v1/volumes?q={q_enc}&maxResults=6", timeout=6)
        if res.status_code == 200:
            for item in res.json().get("items", []):
                info, sale = item.get("volumeInfo", {}), item.get("saleInfo", {})
                ids = info.get("industryIdentifiers", [])
                isbn_t = next((i["identifier"] for i in ids if i.get("type") == "ISBN_13"), next((i["identifier"] for i in ids if i.get("type") == "ISBN_10"), ""))
                risultati.append({
                    "isbn": isbn_t,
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

    try:
        res_ol = requests.get(f"https://openlibrary.org/search.json?q={q_enc}&limit=6", timeout=6)
        if res_ol.status_code == 200:
            for doc in res_ol.json().get("docs", []):
                isbns = doc.get("isbn", [])
                cid = doc.get("cover_i")
                risultati.append({
                    "isbn": next((x for x in isbns if len(x) == 13), isbns[0] if isbns else ""),
                    "titolo": doc.get("title", ""),
                    "autore": ", ".join(doc.get("author_name", [])),
                    "editore": ", ".join(doc.get("publisher", [])[:1]),
                    "anno": str(doc.get("first_publish_year", "")),
                    "pagine": doc.get("number_of_pages_median", 0) or 0,
                    "prezzo": 0.0,
                    "copertina_url": f"https://covers.openlibrary.org/b/id/{cid}-M.jpg" if cid else ""
                })
    except Exception:
        pass
    return risultati

def genera_barcode_b64(codice: str) -> str:
    cod_bar = barcode.get_barcode_class("code128")(codice, writer=ImageWriter())
    buf = BytesIO()
    cod_bar.write(buf, options={"module_width": 0.28, "module_height": 7.5, "quiet_zone": 1.5, "write_text": False})
    return base64.b64encode(buf.getvalue()).decode()

def genera_qr_b64(codice: str) -> str:
    qr = qrcode.QRCode(box_size=4, border=0)
    qr.add_data(codice)
    qr.make(fit=True)
    buf = BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()

for k, v in [("libro_corrente", None), ("risultati_testo", []), ("coda_sessione", []), ("messaggio_ricerca", ""), ("campo_ricerca_val", ""), ("pulisci_ricerca", False)]:
    if k not in st.session_state:
        st.session_state[k] = v

def esegui_ricerca():
    q_clean = st.session_state.campo_ricerca_val.strip()
    if not q_clean:
        st.session_state.messaggio_ricerca = "Inserisci un ISBN o un titolo/autore."
        return
    solo_cifre = q_clean.replace("-", "").replace(" ", "")
    if len(solo_cifre) in [10, 13] and solo_cifre[:-1].isdigit():
        st.session_state.risultati_testo = []
        esistente = supabase.table("biblioteca").select("*").eq("isbn", solo_cifre).execute()
        if esistente.data:
            st.session_state.messaggio_ricerca = f"Volume già in catalogo con codice **{esistente.data[0]['codice_collocazione']}**."
            st.session_state.libro_corrente = esistente.data[0]
            st.session_state.libro_corrente["prezzo"] = float(esistente.data[0].get("prezzo_copertina") or 0.0)
        else:
            dati = cerca_libro_da_isbn(solo_cifre)
            st.session_state.libro_corrente = dati
            st.session_state.messaggio_ricerca = f"Trovato: **{dati['titolo']}**" if dati.get("titolo") else f"Nessun dato online per ISBN `{solo_cifre}`: compila manualmente."
        st.session_state.pulisci_ricerca = True
    else:
        st.session_state.libro_corrente = None
        risultati = cerca_libri_da_testo(q_clean)
        st.session_state.risultati_testo = risultati
        st.session_state.messaggio_ricerca = f"Trovati **{len(risultati)}** risultati per '{q_clean}'." if risultati else f"Nessun libro trovato per '{q_clean}'."

tab_scan, tab_etichette, tab_archivio, tab_categorie = st.tabs(["🔫 Acquisizione Rapida", "🏷️ Stampa Etichette (50×30 mm)", "📖 Archivio & Analisi", "⚙️ Gestione Categorie"])

with tab_scan:
    if st.session_state.pulisci_ricerca:
        st.session_state.campo_ricerca_val = ""
        st.session_state.pulisci_ricerca = False

    col_b1, col_b2, col_b3 = st.columns([2.6, 0.7, 1])
    with col_b1:
        st.text_input("Ricerca", key="campo_ricerca_val", placeholder="Spara o digita ISBN, oppure Titolo/Autore e Invio...", label_visibility="collapsed", on_change=esegui_ricerca)
    with col_b2:
        if st.button("🔍 Cerca", use_container_width=True):
            esegui_ricerca()
            st.rerun()
    with col_b3:
        if st.button("✍️ Scheda Vuota", use_container_width=True):
            m0 = list(TASSONOMIA.keys())[0]
            s0 = list(TASSONOMIA[m0].keys())[0]
            st.session_state.risultati_testo = []
            st.session_state.messaggio_ricerca = ""
            st.session_state.pulisci_ricerca = True
            st.session_state.libro_corrente = {"isbn": "", "titolo": "", "autore": "", "editore": "", "anno": "", "pagine": 0, "prezzo": 0.0, "copertina_url": "", "macro_categoria": m0, "sotto_categoria": s0, "stato_lettura": "Da leggere", "scaffale": "", "note_lettura": ""}
            st.rerun()

    if st.session_state.messaggio_ricerca:
        st.info(st.session_state.messaggio_ricerca)

    if st.session_state.risultati_testo:
        st.markdown("#### Risultati trovati online:")
        for idx, item in enumerate(st.session_state.risultati_testo):
            rc1, rc2 = st.columns([4, 1])
            rc1.markdown(f"**{item['titolo']}** — {item['autore']} ({item['editore']}, {item['anno']}) · ISBN: `{item['isbn'] or 'N/D'}`")
            if rc2.button("Seleziona", key=f"sel_{idx}", use_container_width=True):
                st.session_state.libro_corrente = item
                st.session_state.risultati_testo = []
                st.session_state.messaggio_ricerca = ""
                st.session_state.pulisci_ricerca = True
                st.rerun()
        st.divider()

    if not st.session_state.libro_corrente and not st.session_state.risultati_testo:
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
                def_m = libro.get("macro_categoria") if libro.get("macro_categoria") in macro_list else macro_list[0]
                mc1, mc2 = st.columns(2)
                macro_sel = mc1.selectbox("Macro-categoria *", options=macro_list, index=macro_list.index(def_m))
                sotto_list = list(TASSONOMIA[macro_sel].keys())
                def_s = libro.get("sotto_categoria") if libro.get("sotto_categoria") in sotto_list else sotto_list[0]
                sotto_sel = mc2.selectbox("Sotto-categoria *", options=sotto_list, index=sotto_list.index(def_s))
                cod_prop = libro.get("codice_collocazione") or calcola_prossimo_codice(macro_sel, sotto_sel)
