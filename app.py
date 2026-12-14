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

    if cerca_btn and query_input.strip():
        q_clean = query_input.strip()
        solo_cifre = q_clean.replace("-", "").replace(" ", "")
        # Riconosce automaticamente se è un codice ISBN (10 o 13 cifre) oppure una ricerca testuale
        is_isbn = (len(solo_cifre) in [10, 13]) and (solo_cifre[:-1].isdigit())

        if is_isbn:
            st.session_state.risultati_testo = []
            esistente = supabase.table("biblioteca").select("*").eq("isbn", solo_cifre).execute()
            if esistente.data:
                st.warning(f"Volume già presente in catalogo con codice **{esistente.data[0]['codice_collocazione']}**. Puoi modificarlo qui sotto.")
                st.session_state.libro_corrente = esistente.data[0]
                st.session_state.libro_corrente["prezzo"] = float(esistente.data[0].get("prezzo_copertina") or 0.0)
            else:
                with st.spinner("Ricerca ISBN in corso..."):
                    st.session_state.libro_corrente = cerca_libro_da_isbn(solo_cifre)
        else:
            with st.spinner("Ricerca per titolo/autore sui database online..."):
                st.session_state.risultati_testo = cerca_libri_da_testo(q_clean)
                if not st.session_state.risultati_testo:
                    st.warning("Nessun risultato trovato online. Puoi aprire una **Scheda Vuota Manuale**.")
        st.rerun()

    # Se ci sono risultati da ricerca testuale, mostra la lista di selezione rapida
    if st.session_state.risultati_testo:
        st.markdown("#### Risultati trovati online (scegli il volume corrispondente):")
        for idx, res_item in enumerate(st.session_state.risultati_testo):
            r_col1, r_col2 = st.columns([4, 1])
            desc = f"**{res_item['titolo']}** — {res_item['autore']} ({res_item['editore']}, {res_item['anno']}) · ISBN: `{res_item['isbn'] or 'N/D'}`"
            r_col1.markdown(desc)
            if r_col2.button("Seleziona", key=f"sel_res_{idx}", use_container_width=True):
                st.session_state.libro_corrente = res_item
                st.session_state.risultati_testo = []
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
                    anno = r2_c.text_input("Anno", value=str(libro.get("anno", "")))

                    r3_a, r3_b, r3_c = st.columns([1, 1, 1])
                    prezzo = r3_a.number_input("Prezzo copertina (€)", min_value=0.0, step=0.50, value=float(libro.get("prezzo", 0.0)), format="%.2f")
                    stato_default = libro.get("stato_lettura") if libro.get("stato_lettura") in STATI_LETTURA else "Da leggere"
                    stato_lettura = r3_b.selectbox("Stato lettura", options=STATI_LETTURA, index=STATI_LETTURA.index(stato_default))
                    scaffale = r3_c.text_input("Scaffale", value=libro.get("scaffale", ""), placeholder="Es. Studio A2")

                    isbn_campo = st.text_input("ISBN (lascia vuoto se assente)", value=libro.get("isbn", ""))
                    note = st.text_area("Note di lettura", value=libro.get("note_lettura", ""), height=80)

                    salva_btn = st.form_submit_button("💾 Salva in Archivio", type="primary", use_container_width=True)

                    if salva_btn:
                        if not titolo.strip() or not codice_collocazione.strip():
                            st.error("Titolo e Codice Collocazione sono obbligatori.")
                        else:
                            record = {
                                "codice_collocazione": codice_collocazione.strip().upper(),
                                "isbn": isbn_campo.strip() if isbn_campo.strip() else None,
                                "titolo": titolo.strip(),
                                "autore": autore.strip(),
                                "editore": editore.strip(),
                                "anno": anno.strip(),
                                "pagine": int(libro.get("pagine") or 0),
                                "macro_categoria": macro_sel,
                                "sotto_categoria": sotto_sel,
                                "prezzo_copertina": prezzo,
                                "stato_lettura": stato_lettura,
                                "scaffale": scaffale.strip(),
                                "note_lettura": note.strip(),
                                "copertina_url": libro.get("copertina_url", ""),
                                "etichetta_stampata": False
                            }
                            try:
                                if "id" in libro and libro["id"]:
                                    supabase.table("biblioteca").update(record).eq("id", libro["id"]).execute()
                                else:
                                    supabase.table("biblioteca").insert(record).execute()

                                st.session_state.coda_sessione = [
                                    x for x in st.session_state.coda_sessione if x["codice_collocazione"] != record["codice_collocazione"]
                                ]
                                st.session_state.coda_sessione.insert(0, record)
                                st.session_state.libro_corrente = None
                                st.rerun()
                            except Exception as e:
                                st.error(f"Errore salvataggio (verifica che il codice {record['codice_collocazione']} non sia già usato): {e}")
        else:
            st.info("Pronto. Spara un **ISBN** con il lettore, digita **Titolo/Autore** per cercare online, oppure clicca **Scheda Vuota Manuale**.")

    with col_dx:
        st.subheader("Coda di Sessione")
        if not st.session_state.coda_sessione:
            st.caption("Nessun volume registrato in questa sessione.")
        else:
            for item in st.session_state.coda_sessione[:10]:
                st.markdown(f"""
                <div class="session-card">
                    <strong>{item['codice_collocazione']}</strong> · <small>{item['sotto_categoria']}</small><br>
                    <span>{item['titolo']}</span><br>
                    <small style="color:#555;">{item['autore']} — € {item['prezzo_copertina']:.2f}</small>
                </div>
                """, unsafe_allow_html=True)

# =========================================================
# TAB 2: STAMPA ETICHETTE DIFFERITA (50x30 mm)
# =========================================================
with tab_etichette:
    st.subheader("Centro Stampa Etichette Termiche (50 × 30 mm)")
    st.caption("La stampa non parte mai in automatico: seleziona qui i volumi da etichettare e scegli il formato di codice preferito.")

    res_all = supabase.table("biblioteca").select("*").order("created_at", desc=True).execute()
    df_et = pd.DataFrame(res_all.data)

    if df_et.empty:
        st.info("Nessun volume presente in archivio.")
    else:
        col_f1, col_f2, col_f3 = st.columns([1, 1, 2])
        solo_non_stampate = col_f1.checkbox("Solo etichette da stampare", value=True)
        tipo_codice_et = col_f2.radio("Tipo codice:", options=["Codice a Barre", "QR Code"], horizontal=True)
        
        df_filtrato_et = df_et[~df_et["etichetta_stampata"]] if solo_non_stampate else df_et

        if df_filtrato_et.empty:
            st.success("Tutte le etichette risultano già stampate. Deseleziona il filtro per ristampare.")
        else:
            df_filtrato_et = df_filtrato_et.copy()
            df_filtrato_et["label_sel"] = (
                df_filtrato_et["codice_collocazione"] + " | " +
                df_filtrato_et["sotto_categoria"] + " — " +
                df_filtrato_et["titolo"]
            )

            opzioni_et = df_filtrato_et["label_sel"].tolist()
            selezionati_et = col_f3.multiselect(
                "Volumi selezionati per la stampa:",
                options=opzioni_et,
                default=opzioni_et
            )

            if selezionati_et:
                righe_da_stampare = df_filtrato_et[df_filtrato_et["label_sel"].isin(selezionati_et)]
                ids_selezionati = righe_da_stampare["id"].tolist()

                if st.button("✅ Segna selezionate come GIÀ STAMPATE", type="secondary"):
                    supabase.table("biblioteca").update({"etichetta_stampata": True}).in_("id", ids_selezionati).execute()
                    st.success("Stato aggiornato!")
                    st.rerun()

                cards_html = ""
                for _, row in righe_da_stampare.iterrows():
                    codice = row["codice_collocazione"]
                    cat_band = f"{row['macro_categoria']} / {row['sotto_categoria']}".upper()
                    autore_str = (row["autore"][:28] + "..") if row["autore"] and len(row["autore"]) > 30 else (row["autore"] or "")
                    titolo_str = (row["titolo"][:48] + "..") if len(row["titolo"]) > 50 else row["titolo"]
                    anno_str = str(row["anno"] or "")
                    prezzo_str = f"€{float(row['prezzo_copertina']):.2f}" if row["prezzo_copertina"] else ""
                    meta_bottom = " · ".join([x for x in [anno_str, prezzo_str] if x])

                    if tipo_codice_et == "Codice a Barre":
                        bar_b64 = genera_barcode_b64(codice)
                        cards_html += f"""
                        <div class="label-50x30">
                            <div class="top-header">
                                <div class="coll-title">situazione parola visione</div>
                                <div class="coll-sub">inquieta, necessaria, sovversiva</div>
                            </div>
                            <div class="cat-bar">{cat_band}</div>
                            <div class="mid-row-bar">
                                <div class="code-left">{codice}</div>
                                <div class="text-right">
                                    <div class="author-line">{autore_str}</div>
                                    <div class="title-line">{titolo_str}</div>
                                </div>
                            </div>
                            <div class="bottom-bar-row">
                                <img src="data:image/png;base64,{bar_b64}" class="barcode-img" />
                                <div class="bottom-meta">{meta_bottom}</div>
                            </div>
                        </div>
                        """
                    else:
                        qr = qrcode.QRCode(box_size=4, border=0)
                        qr.add_data(codice)
                        qr.make(fit=True)
                        img_qr = qr.make_image(fill_color="black", back_color="white")
                        buf = BytesIO()
                        img_qr.save(buf, format="PNG")
                        qr_b64 = base64.b64encode(buf.getvalue()).decode()

                        cards_html += f"""
                        <div class="label-50x30">
                            <div class="top-header">
                                <div class="coll-title">situazione parola visione</div>
                                <div class="coll-sub">inquieta, necessaria, sovversiva</div>
                            </div>
                            <div class="main-body">
                                <div class="left-qr">
                                    <img src="data:image/png;base64,{qr_b64}" />
                                </div>
                                <div class="right-info">
                                    <div class="cat-bar">{cat_band}</div>
                                    <div class="code-big">{codice}</div>
                                    <div class="author-line">{autore_str}</div>
                                    <div class="title-line">{titolo_str}</div>
                                    <div class="bottom-meta">{meta_bottom}</div>
                                </div>
                            </div>
                        </div>
                        """

                html_stampa = f"""
                <!DOCTYPE html>
                <html>
                <head>
                <style>
                    @page {{
                        size: 50mm 30mm;
                        margin: 0;
                    }}
                    body {{
                        margin: 0;
                        padding: 10px;
                        font-family: 'Helvetica Neue', Arial, sans-serif;
                        background: #eee;
                    }}
                    .toolbar {{
                        margin-bottom: 12px;
                    }}
                    .btn-print {{
                        background: #9E2A2B;
                        color: white;
                        border: none;
                        padding: 8px 16px;
                        font-size: 13px;
                        font-weight: bold;
                        border-radius: 4px;
                        cursor: pointer;
                    }}
                    .preview-container {{
                        display: flex;
                        flex-wrap: wrap;
                        gap: 8px;
                    }}
                    .label-50x30 {{
                        width: 50mm;
                        height: 30mm;
                        background: #FFFFFF;
                        border: 1px solid #000000;
                        box-sizing: border-box;
                        padding: 1.1mm 1.5mm;
                        display: flex;
                        flex-direction: column;
                        justify-content: space-between;
                        page-break-after: always;
                        overflow: hidden;
                    }}
                    .top-header {{
                        text-align: center;
                        border-bottom: 0.3mm solid #000000;
                        padding-bottom: 0.4mm;
                    }}
                    .coll-title {{
                        font-size: 7.4pt;
                        font-weight: 900;
                        letter-spacing: 0.2px;
                        line-height: 1.05;
                        color: #000;
                    }}
                    .coll-sub {{
                        font-size: 4.5pt;
                        font-style: italic;
                        line-height: 1.05;
                        color: #000;
                    }}
                    .cat-bar {{
                        background: #000000;
                        color: #FFFFFF;
                        font-size: 4.2pt;
                        font-weight: bold;
                        padding: 0.35mm 1mm;
                        white-space: nowrap;
                        overflow: hidden;
                        text-overflow: ellipsis;
                    }}
                    /* Layout Codice a Barre */
                    .mid-row-bar {{
                        display: flex;
                        align-items: center;
                        justify-content: space-between;
                        gap: 1.5mm;
                        flex: 1;
                    }}
                    .code-left {{
                        font-size: 11pt;
                        font-weight: 900;
                        white-space: nowrap;
                        letter-spacing: 0.2px;
                    }}
                    .text-right {{
                        flex: 1;
                        overflow: hidden;
                    }}
                    .bottom-bar-row {{
                        display: flex;
                        align-items: flex-end;
                        justify-content: space-between;
                        gap: 1mm;
                    }}
                    .barcode-img {{
                        height: 6.2mm;
                        max-width: 33mm;
                        object-fit: contain;
                        image-rendering: pixelated;
                    }}
                    /* Layout QR Code */
                    .main-body {{
                        display: flex;
                        flex: 1;
                        align-items: stretch;
                        margin-top: 0.5mm;
                    }}
                    .left-qr {{
                        width: 16.5mm;
                        display: flex;
                        align-items: center;
                        justify-content: center;
                        padding-right: 1.2mm;
                    }}
                    .left-qr img {{
                        width: 15.5mm;
                        height: 15.5mm;
                        image-rendering: pixelated;
                    }}
                    .right-info {{
                        flex: 1;
                        display: flex;
                        flex-direction: column;
                        justify-content: space-between;
                        overflow: hidden;
                    }}
                    .code-big {{
                        font-size: 11.5pt;
                        font-weight: 900;
                        line-height: 1.05;
                        letter-spacing: 0.3px;
                        margin-top: 0.4mm;
                    }}
                    .author-line {{
                        font-size: 5.5pt;
                        font-weight: bold;
                        white-space: nowrap;
                        overflow: hidden;
                        text-overflow: ellipsis;
                    }}
                    .title-line {{
                        font-size: 5pt;
                        line-height: 1.1;
                        max-height: 5.5mm;
                        overflow: hidden;
                    }}
                    .bottom-meta {{
                        font-size: 4.5pt;
                        text-align: right;
                        font-weight: bold;
                        white-space: nowrap;
                    }}
                    @media print {{
                        body {{
                            background: none;
                            padding: 0;
                        }}
                        .toolbar {{
                            display: none;
                        }}
                        .preview-container {{
                            display: block;
                        }}
                        .label-50x30 {{
                            border: none;
                            margin: 0;
                        }}
                    }}
                </style>
                </head>
                <body>
                    <div class="toolbar">
                        <button class="btn-print" onclick="window.print()">🖨️ Apri Finestra di Stampa (50×30 mm)</button>
                    </div>
                    <div class="preview-container">
                        {cards_html}
                    </div>
                </body>
                </html>
                """
                components.html(html_stampa, height=450, scrolling=True)

# =========================================================
# TAB 3: ARCHIVIO & ANALISI
# =========================================================
with tab_archivio:
    res_cat = supabase.table("biblioteca").select("*").order("codice_collocazione", desc=False).execute()
    df = pd.DataFrame(res_cat.data)

    if df.empty:
        st.info("L'archivio è vuoto.")
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Volumi Totali", len(df))
        valore_tot = df["prezzo_copertina"].fillna(0).sum()
        m2.metric("Valore di Copertina", f"€ {valore_tot:,.2f}")
        letti = len(df[df["stato_lettura"] == "Letto"])
        m3.metric("Volumi Letti", f"{letti} / {len(df)}")
        da_etichettare = len(df[~df["etichetta_stampata"]])
        m4.metric("Da Etichettare", da_etichettare)

        st.divider()

        f1, f2, f3, f4 = st.columns([2, 1.2, 1.2, 1])
        q_ricerca = f1.text_input("🔍 Cerca titolo, autore, codice (es. EVE-001), ISBN, scaffale o note")
        f_macro = f2.multiselect("Macro-categoria", options=sorted(df["macro_categoria"].dropna().unique()))
        f_sotto = f3.multiselect("Sotto-categoria", options=sorted(df["sotto_categoria"].dropna().unique()))
        f_stato = f4.multiselect("Stato lettura", options=STATI_LETTURA)

        df_view = df.copy()
        if q_ricerca:
            mask = (
                df_view["titolo"].str.contains(q_ricerca, case=False, na=False) |
                df_view["autore"].str.contains(q_ricerca, case=False, na=False) |
                df_view["codice_collocazione"].str.contains(q_ricerca, case=False, na=False) |
                df_view["isbn"].str.contains(q_ricerca, case=False, na=False) |
                df_view["scaffale"].str.contains(q_ricerca, case=False, na=False) |
                df_view["note_lettura"].str.contains(q_ricerca, case=False, na=False)
            )
            df_view = df_view[mask]
        if f_macro:
            df_view = df_view[df_view["macro_categoria"].isin(f_macro)]
        if f_sotto:
            df_view = df_view[df_view["sotto_categoria"].isin(f_sotto)]
        if f_stato:
            df_view = df_view[df_view["stato_lettura"].isin(f_stato)]

        colonne_tab = [
            "codice_collocazione", "macro_categoria", "sotto_categoria",
            "titolo", "autore", "editore", "anno",
            "prezzo_copertina", "stato_lettura", "scaffale", "note_lettura", "isbn"
        ]

        st.dataframe(
            df_view[colonne_tab],
            use_container_width=True,
            hide_index=True,
            column_config={
                "codice_collocazione": "Codice",
                "macro_categoria": "Macro",
                "sotto_categoria": "Categoria",
                "titolo": "Titolo",
                "autore": "Autore",
                "editore": "Editore",
                "anno": "Anno",
                "prezzo_copertina": st.column_config.NumberColumn("Prezzo", format="€ %.2f"),
                "stato_lettura": "Stato",
                "scaffale": "Scaffale",
                "note_lettura": "Note",
                "isbn": "ISBN"
            }
        )

        st.divider()
        a1, a2, a3 = st.columns([2, 1, 1])
        codici_disp = df_view["codice_collocazione"].tolist()
        if codici_disp:
            cod_sel = a1.selectbox("Seleziona un volume per modificarlo o eliminarlo:", options=codici_disp)
            if a2.button("✏️ Carica in Modifica", use_container_width=True):
                riga = df[df["codice_collocazione"] == cod_sel].iloc[0].to_dict()
                riga["prezzo"] = float(riga.get("prezzo_copertina") or 0.0)
                st.session_state.libro_corrente = riga
                st.info("Volume caricato nella scheda **Acquisizione Rapida**.")
            if a3.button("🗑️ Elimina Volume", use_container_width=True):
                supabase.table("biblioteca").delete().eq("codice_collocazione", cod_sel).execute()
                st.warning(f"Volume {cod_sel} eliminato.")
                st.rerun()

        csv_data = df_view[colonne_tab].to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 Esporta Vista Corrente in CSV (Excel)",
            data=csv_data,
            file_name="situazione_parola_visione_catalogo.csv",
            mime="text/csv"
        )

# =========================================================
# TAB 4: GESTIONE CATEGORIE DINAMICA
# =========================================================
with tab_categorie:
    st.subheader("Aggiungi Nuova Categoria")
    st.caption("Puoi associare una nuova sotto-categoria a una macro-categoria esistente oppure crearne una nuova da zero.")

    col_add, col_list = st.columns([1, 1.3], gap="large")

    with col_add:
        with st.form("form_nuova_categoria", clear_on_submit=True):
            macro_esistenti = sorted(list(TASSONOMIA.keys()))
            macro_scelta = st.selectbox("Scegli Macro-categoria esistente", options=macro_esistenti)
            nuova_macro = st.text_input("Oppure scrivi una NUOVA Macro-categoria", placeholder="Lascia vuoto per usare quella sopra")
            
            nuova_sotto = st.text_input("Nome Sotto-categoria *", placeholder="Es. Musica, Fotografia, Cinema...")
            nuova_sigla = st.text_input("Sigla Codice (3 lettere) *", max_chars=4, placeholder="Es. MUS, FOT, CIN...")

            aggiungi_cat_btn = st.form_submit_button("➕ Aggiungi Categoria", type="primary", use_container_width=True)

            if aggiungi_cat_btn:
                macro_finale = nuova_macro.strip() if nuova_macro.strip() else macro_scelta
                sotto_finale = nuova_sotto.strip()
                sigla_finale = "".join([c for c in nuova_sigla.strip().upper() if c.isalpha()])

                if not sotto_finale or len(sigla_finale) < 2:
                    st.error("Inserisci sia il nome della sotto-categoria sia una sigla di 2-4 lettere.")
                else:
                    try:
                        supabase.table("categorie").insert({
                            "macro_categoria": macro_finale,
                            "sotto_categoria": sotto_finale,
                            "sigla": sigla_finale
                        }).execute()
                        st.success(f"Categoria **{macro_finale} → {sotto_finale}** (`{sigla_finale}-001`) creata!")
                        st.rerun()
                    except Exception:
                        st.error(f"Errore: la sigla `{sigla_finale}` è probabilmente già in uso. Scegli una sigla diversa.")

    with col_list:
        st.markdown("#### Categorie Attive")
        if RIGHE_CATEGORIE:
            df_cat_attive = pd.DataFrame(RIGHE_CATEGORIE)[["macro_categoria", "sotto_categoria", "sigla"]]
            st.dataframe(
                df_cat_attive,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "macro_categoria": "Macro-categoria",
                    "sotto_categoria": "Sotto-categoria",
                    "sigla": "Sigla"
                }
            )
