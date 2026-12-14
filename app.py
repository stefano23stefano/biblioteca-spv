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

st.set_page_config(
    page_title="situazione parola visione — Catalogo",
    page_icon="📚",
    layout="wide"
)

st.markdown("""
<style>
    .stApp {
        background-color: #F8F7F4 !important;
        color: #111111 !important;
    }
    label, p, span, div, .stMarkdown,
    .stSelectbox label, .stTextInput label,
    .stNumberInput label, .stTextArea label {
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
    ul[role="listbox"], ul[role="listbox"] li {
        background-color: #FFFFFF !important;
        color: #111111 !important;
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

st.markdown("""
<div class="header-box">
    <div class="header-title">situazione parola visione</div>
    <div class="header-sub">inquieta, necessaria, sovversiva</div>
</div>
""", unsafe_allow_html=True)


@st.cache_resource
def init_supabase() -> Client:
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)


try:
    supabase = init_supabase()
except Exception:
    st.error("Errore connessione Supabase. Verifica i Secrets.")
    st.stop()

TASSONOMIA_FALLBACK = {"Letteratura & Altro": {"Altro": "ALT"}}
STATI_LETTURA = ["Da leggere", "In lettura", "Letto", "Consultazione"]


def carica_tassonomia():
    try:
        res = (
            supabase.table("categorie")
            .select("*")
            .order("macro_categoria", desc=False)
            .order("sotto_categoria", desc=False)
            .execute()
        )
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


def imposta_autofocus():
    components.html(
        """
        <script>
            const doc = window.parent.document;
            setTimeout(() => {
                const inputs = doc.querySelectorAll('input[type="text"]');
                for (let inp of inputs) {
                    if (inp.placeholder && inp.placeholder.includes("Spara")) {
                        inp.focus();
                        break;
                    }
                }
            }, 150);
        </script>
        """,
        height=0,
    )


def calcola_prossimo_codice(macro: str, sotto: str) -> str:
    sigla = TASSONOMIA.get(macro, {}).get(sotto)
    if not sigla:
        sigla = "".join([c for c in sotto.upper() if c.isalpha()])[:3] or "LIB"
    try:
        res = (
            supabase.table("biblioteca")
            .select("codice_collocazione")
            .like("codice_collocazione", f"{sigla}-%")
            .execute()
        )
        numeri = []
        for row in res.data:
            cod = row.get("codice_collocazione", "")
            parti = cod.split("-")
            if len(parti) == 2 and parti[1].isdigit():
                numeri.append(int(parti[1]))
        prossimo = max(numeri) + 1 if numeri else 1
    except Exception:
        prossimo = 1
    return f"{sigla}-{prossimo:03d}"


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

    # 1. Google Books
    try:
        url_gb = f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn_pulito}"
        res = requests.get(url_gb, timeout=6)
        if res.status_code == 200:
        j = res.json()
            if j.get("items"):
                info = j["items"][0].get("volumeInfo", {})
                sale = j["items"][0].get("saleInfo", {})
                dati["titolo"] = info.get("title", "")
                dati["autore"] = ", ".join(info.get("authors", []))
                dati["editore"] = info.get("publisher", "")
                dati["anno"] = info.get("publishedDate", "")[:4]
                dati["pagine"] = info.get("pageCount", 0)
                img = info.get("imageLinks", {}).get("thumbnail", "")
                dati["copertina_url"] = img.replace("http://", "https://")
                if "retailPrice" in sale:
                    dati["prezzo"] = float(sale["retailPrice"].get("amount", 0.0))
                if dati["titolo"]:
                    return dati
    except Exception:
        pass

    # 2. OpenLibrary Fallback
    try:
        url_ol = (
            f"https://openlibrary.org/api/books"
            f"?bibkeys=ISBN:{isbn_pulito}&format=json&jscmd=data"
        )
        res_ol = requests.get(url_ol, timeout=6)
        if res_ol.status_code == 200:
            ol = res_ol.json().get(f"ISBN:{isbn_pulito}", {})
            if ol:
                dati["titolo"] = ol.get("title", "")
                autori = [a.get("name", "") for a in ol.get("authors", [])]
                dati["autore"] = ", ".join(autori)
                editori = [p.get("name", "") for p in ol.get("publishers", [])]
                dati["editore"] = ", ".join(editori)
                dati["anno"] = str(ol.get("publish_date", ""))[-4:]
                dati["pagine"] = ol.get("number_of_pages", 0)
                dati["copertina_url"] = ol.get("cover", {}).get("medium", "")
    except Exception:
        pass

    return dati


def cerca_libri_da_testo(query: str):
    risultati = []
    q_enc = requests.utils.quote(query)

    # 1. Google Books
    try:
        url_gb = f"https://www.googleapis.com/books/v1/volumes?q={q_enc}&maxResults=6"
        res = requests.get(url_gb, timeout=6)
        if res.status_code == 200:
            for item in res.json().get("items", []):
                info = item.get("volumeInfo", {})
                sale = item.get("saleInfo", {})
                isbn_trovato = ""
                for id_obj in info.get("industryIdentifiers", []):
                    t = id_obj.get("type")
                    if t in ["ISBN_13", "ISBN_10"]:
                        isbn_trovato = id_obj.get("identifier", "")
                        if t == "ISBN_13":
                            break
                img = info.get("imageLinks", {}).get("thumbnail", "")
                risultati.append({
                    "isbn": isbn_trovato,
                    "titolo": info.get("title", ""),
                    "autore": ", ".join(info.get("authors", [])),
                    "editore": info.get("publisher", ""),
                    "anno": info.get("publishedDate", "")[:4],
                    "pagine": info.get("pageCount", 0),
                    "prezzo": float(sale.get("retailPrice", {}).get("amount", 0.0)),
                    "copertina_url": img.replace("http://", "https://")
                })
    except Exception:
        pass

    if risultati:
        return risultati

    # 2. OpenLibrary Search Fallback
    try:
        url_ol = f"https://openlibrary.org/search.json?q={q_enc}&limit=6"
        res_ol = requests.get(url_ol, timeout=6)
        if res_ol.status_code == 200:
            for doc in res_ol.json().get("docs", []):
                isbns = doc.get("isbn", [])
                isbn_13 = next(
                    (x for x in isbns if len(x) == 13),
                    isbns[0] if isbns else ""
                )
                cid = doc.get("cover_i")
                curl = f"https://covers.openlibrary.org/b/id/{cid}-M.jpg" if cid else ""
                risultati.append({
                    "isbn": isbn_13,
                    "titolo": doc.get("title", ""),
                    "autore": ", ".join(doc.get("author_name", [])),
                    "editore": ", ".join(doc.get("publisher", [])[:1]),
                    "anno": str(doc.get("first_publish_year", "")),
                    "pagine": doc.get("number_of_pages_median", 0) or 0,
                    "prezzo": 0.0,
                    "copertina_url": curl
                })
    except Exception:
        pass

    return risultati


def genera_barcode_b64(testo_codice: str) -> str:
    code128 = barcode.get_barcode_class("code128")
    cod_bar = code128(testo_codice, writer=ImageWriter())
    buf = BytesIO()
    cod_bar.write(buf, options={
        "module_width": 0.28,
        "module_height": 7.5,
        "quiet_zone": 1.5,
        "write_text": False
    })
    return base64.b64encode(buf.getvalue()).decode()


# --- INIZIALIZZAZIONE STATO SESSIONE ---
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
if "pulisci_ricerca" not in st.session_state:
    st.session_state.pulisci_ricerca = False


def esegui_ricerca():
    q_clean = st.session_state.campo_ricerca_val.strip()
    if not q_clean:
        st.session_state.messaggio_ricerca = "Inserisci un ISBN o un titolo/autore."
        return

    solo_cifre = q_clean.replace("-", "").replace(" ", "")
    is_isbn = (len(solo_cifre) in [10, 13]) and (solo_cifre[:-1].isdigit())

    if is_isbn:
        st.session_state.risultati_testo = []
        esistente = (
            supabase.table("biblioteca")
            .select("*")
            .eq("isbn", solo_cifre)
            .execute()
        )
        if esistente.data:
            cod_es = esistente.data[0]["codice_collocazione"]
            st.session_state.messaggio_ricerca = (
                f"Volume già presente in catalogo con codice **{cod_es}**."
            )
            st.session_state.libro_corrente = esistente.data[0]
            prezzo_es = esistente.data[0].get("prezzo_copertina") or 0.0
            st.session_state.libro_corrente["prezzo"] = float(prezzo_es)
        else:
            dati = cerca_libro_da_isbn(solo_cifre)
            st.session_state.libro_corrente = dati
            if dati.get("titolo"):
                st.session_state.messaggio_ricerca = f"Trovato: **{dati['titolo']}**"
            else:
                st.session_state.messaggio_ricerca = (
                    f"Nessun metadato online per ISBN `{solo_cifre}`: "
                    f"compila la scheda manualmente."
                )
        st.session_state.pulisci_ricerca = True
    else:
        st.session_state.libro_corrente = None
        risultati = cerca_libri_da_testo(q_clean)
        st.session_state.risultati_testo = risultati
        if risultati:
            st.session_state.messaggio_ricerca = (
                f"Trovati **{len(risultati)}** risultati per '{q_clean}'."
            )
        else:
            st.session_state.messaggio_ricerca = (
                f"Nessun libro trovato online per '{q_clean}'."
            )


tab_scan, tab_etichette, tab_archivio, tab_categorie = st.tabs([
    "🔫 Acquisizione Rapida",
    "🏷️ Stampa Etichette (50×30 mm)",
    "📖 Archivio & Analisi",
    "⚙️ Gestione Categorie"
])

# =========================================================
# TAB 1: ACQUISIZIONE RAPIDA
# =========================================================
with tab_scan:
    if st.session_state.pulisci_ricerca:
        st.session_state.campo_ricerca_val = ""
        st.session_state.pulisci_ricerca = False

    col_b1, col_b2, col_b3 = st.columns([2.6, 0.7, 1])
    with col_b1:
        st.text_input(
            "Scansione o Ricerca",
            key="campo_ricerca_val",
            placeholder="Spara o digita ISBN, oppure Titolo/Autore e Invio...",
            label_visibility="collapsed",
            on_change=esegui_ricerca
        )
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
            st.session_state.libro_corrente = {
                "isbn": "",
                "titolo": "",
                "autore": "",
                "editore": "",
                "anno": "",
                "pagine": 0,
                "prezzo": 0.0,
                "copertina_url": "",
                "macro_categoria": m0,
                "sotto_categoria": s0,
                "stato_lettura": "Da leggere",
                "scaffale": "",
                "note_lettura": ""
            }
            st.rerun()

    if st.session_state.messaggio_ricerca:
        st.info(st.session_state.messaggio_ricerca)

    if st.session_state.risultati_testo:
        st.markdown("#### Risultati trovati online:")
        for idx, item in enumerate(st.session_state.risultati_testo):
            rc1, rc2 = st.columns([4, 1])
            rc1.markdown(
                f"**{item['titolo']}** — {item['autore']} "
                f"({item['editore']}, {item['anno']}) · "
                f"ISBN: `{item['isbn'] or 'N/D'}`"
            )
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
                m_curr = libro.get("macro_categoria")
                def_m = m_curr if m_curr in macro_list else macro_list[0]

                mc1, mc2 = st.columns(2)
                macro_sel = mc1.selectbox(
                    "Macro-categoria *",
                    options=macro_list,
                    index=macro_list.index(def_m)
                )

                sotto_list = list(TASSONOMIA[macro_sel].keys())
                s_curr = libro.get("sotto_categoria")
                def_s = s_curr if s_curr in sotto_list else sotto_list[0]
                sotto_sel = mc2.selectbox(
                    "Sotto-categoria *",
                    options=sotto_list,
                    index=sotto_list.index(def_s)
                )

                cod_prop = libro.get("codice_collocazione") or calcola_prossimo_codice(
                    macro_sel, sotto_sel
                )

                with st.form("form_salva_volume"):
                    r1a, r1b = st.columns([2, 1])
                    titolo = r1a.text_input("Titolo *", value=libro.get("titolo", ""))
                    cod_col = r1b.text_input("Codice Collocazione *", value=cod_prop)

                    r2a, r2b, r2c = st.columns([2, 2, 1])
                    autore = r2a.text_input("Autore", value=libro.get("autore", ""))
                    editore = r2b.text_input("Editore", value=libro.get("editore", ""))
                    anno = r2c.text_input("Anno", value=str(libro.get("anno", "")))

                    r3a, r3b, r3c = st.columns([1, 1, 1])
                    prezzo = r3a.number_input(
                        "Prezzo (€)",
                        min_value=0.0,
                        step=0.50,
                        value=float(libro.get("prezzo", 0.0)),
                        format="%.2f"
                    )
                    st_curr = libro.get("stato_lettura")
                    def_st = st_curr if st_curr in STATI_LETTURA else "Da leggere"
                    stato_let = r3b.selectbox(
                        "Stato lettura",
                        options=STATI_LETTURA,
                        index=STATI_LETTURA.index(def_st)
                    )
                    scaffale = r3c.text_input(
                        "Scaffale",
                        value=libro.get("scaffale", ""),
                        placeholder="Es. Studio A2"
                    )

                    isbn_val = st.text_input(
                        "ISBN (opzionale)",
                        value=libro.get("isbn", "")
                    )
                    note = st.text_area(
                        "Note di lettura",
                        value=libro.get("note_lettura", ""),
                        height=80
                    )

                    salva_btn = st.form_submit_button(
                        "💾 Salva in Archivio",
                        type="primary",
                        use_container_width=True
                    )

                    if salva_btn:
                        if not titolo.strip() or not cod_col.strip():
                            st.error("Titolo e Codice Collocazione obbligatori.")
                        else:
                            rec = {
                                "codice_collocazione": cod_col.strip().upper(),
                                "isbn": isbn_val.strip() if isbn_val.strip() else None,
                                "titolo": titolo.strip(),
                                "autore": autore.strip(),
                                "editore": editore.strip(),
                                "anno": anno.strip(),
                                "pagine": int(libro.get("pagine") or 0),
                                "macro_categoria": macro_sel,
                                "sotto_categoria": sotto_sel,
                                "prezzo_copertina": prezzo,
                                "stato_lettura": stato_let,
                                "scaffale": scaffale.strip(),
                                "note_lettura": note.strip(),
                                "copertina_url": libro.get("copertina_url", ""),
                                "etichetta_stampata": False
                            }
                            try:
                                if libro.get("id"):
                                    (
                                        supabase.table("biblioteca")
                                        .update(rec)
                                        .eq("id", libro["id"])
                                        .execute()
                                    )
                                else:
                                    supabase.table("biblioteca").insert(rec).execute()

                                st.session_state.coda_sessione = [
                                    x for x in st.session_state.coda_sessione
                                    if x["codice_collocazione"] != rec["codice_collocazione"]
                                ]
                                st.session_state.coda_sessione.insert(0, rec)
                                st.session_state.libro_corrente = None
                                st.session_state.messaggio_ricerca = ""
                                st.rerun()
                            except Exception as e:
                                st.error(f"Errore salvataggio: {e}")
        else:
            st.info(
                "Spara un **ISBN** con il lettore, cerca **Titolo/Autore** "
                "nella barra in alto, oppure apri una **Scheda Vuota**."
            )

    with col_dx:
        st.subheader("Coda di Sessione")
        if not st.session_state.coda_sessione:
            st.caption("Nessun volume registrato in questa sessione.")
        else:
            for item in st.session_state.coda_sessione[:10]:
                st.markdown(f"""
                <div class="session-card">
                    <strong>{item['codice_collocazione']}</strong> ·
                    <small>{item['sotto_categoria']}</small><br>
                    <span>{item['titolo']}</span><br>
                    <small style="color:#555;">
                        {item['autore']} — € {item['prezzo_copertina']:.2f}
                    </small>
                </div>
                """, unsafe_allow_html=True)

# =========================================================
# TAB 2: STAMPA ETICHETTE DIFFERITA (50x30 mm)
# =========================================================
with tab_etichette:
    st.subheader("Centro Stampa Etichette Termiche (50 × 30 mm)")
    st.caption(
        "Seleziona i volumi da etichettare e scegli tra Codice a Barre o QR Code."
    )

    res_all = (
        supabase.table("biblioteca")
        .select("*")
        .order("created_at", desc=True)
        .execute()
    )
    df_et = pd.DataFrame(res_all.data)

    if df_et.empty:
        st.info("Nessun volume presente in archivio.")
    else:
        cf1, cf2, cf3 = st.columns([1, 1, 2])
        solo_non_stampate = cf1.checkbox("Solo da stampare", value=True)
        tipo_cod = cf2.radio(
            "Formato codice:",
            options=["Codice a Barre", "QR Code"],
            horizontal=True
        )

        df_filt = df_et[~df_et["etichetta_stampata"]] if solo_non_stampate else df_et

        if df_filt.empty:
            st.success("Tutte le etichette risultano già stampate.")
        else:
            df_filt = df_filt.copy()
            df_filt["label_sel"] = (
                df_filt["codice_collocazione"] + " | " +
                df_filt["sotto_categoria"] + " — " +
                df_filt["titolo"]
            )
            opzioni = df_filt["label_sel"].tolist()
            selezionati = cf3.multiselect(
                "Volumi da stampare:",
                options=opzioni,
                default=opzioni
            )

            if selezionati:
                righe_st = df_filt[df_filt["label_sel"].isin(selezionati)]
                ids_sel = righe_st["id"].tolist()

                if st.button("✅ Segna selezionate come GIÀ STAMPATE"):
                    (
                        supabase.table("biblioteca")
                        .update({"etichetta_stampata": True})
                        .in_("id", ids_sel)
                        .execute()
                    )
                    st.rerun()

                cards_html = ""
                for _, row in righe_st.iterrows():
                    codice = row["codice_collocazione"]
                    cat_band = f"{row['macro_categoria']} / {row['sotto_categoria']}".upper()
                    aut = row["autore"] or ""
                    aut_s = (aut[:28] + "..") if len(aut) > 30 else aut
                    tit = row["titolo"] or ""
                    tit_s = (tit[:48] + "..") if len(tit) > 50 else tit
                    anno_s = str(row["anno"] or "")
                    prz = row["prezzo_copertina"]
                    prz_s = f"€{float(prz):.2f}" if prz else ""
                    meta_b = " · ".join([x for x in [anno_s, prz_s] if x])

                    if tipo_cod == "Codice a Barre":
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
                                    <div class="author-line">{aut_s}</div>
                                    <div class="title-line">{tit_s}</div>
                                </div>
                            </div>
                            <div class="bottom-bar-row">
                                <img src="data:image/png;base64,{bar_b64}" class="barcode-img" />
                                <div class="bottom-meta">{meta_b}</div>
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
                                    <div class="author-line">{aut_s}</div>
                                    <div class="title-line">{tit_s}</div>
                                    <div class="bottom-meta">{meta_b}</div>
                                </div>
                            </div>
                        </div>
                        """

                html_stampa = f"""
                <!DOCTYPE html>
                <html>
                <head>
                <style>
                    @page {{ size: 50mm 30mm; margin: 0; }}
                    body {{
                        margin: 0;
                        padding: 10px;
                        font-family: Arial, sans-serif;
                        background: #eee;
                    }}
                    .toolbar {{ margin-bottom: 12px; }}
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
                    }}
                    .text-right {{ flex: 1; overflow: hidden; }}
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
                        body {{ background: none; padding: 0; }}
                        .toolbar {{ display: none; }}
                        .preview-container {{ display: block; }}
                        .label-50x30 {{ border: none; margin: 0; }}
                    }}
                </style>
                </head>
                <body>
                    <div class="toolbar">
                        <button class="btn-print" onclick="window.print()">
                            🖨️ Apri Finestra di Stampa (50×30 mm)
                        </button>
                    </div>
                    <div class="preview-container">{cards_html}</div>
                </body>
                </html>
                """
                components.html(html_stampa, height=450, scrolling=True)

# =========================================================
# TAB 3: ARCHIVIO & ANALISI
# =========================================================
with tab_archivio:
    res_cat = (
        supabase.table("biblioteca")
        .select("*")
        .order("codice_collocazione", desc=False)
        .execute()
    )
    df = pd.DataFrame(res_cat.data)

    if df.empty:
        st.info("L'archivio è vuoto.")
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Volumi Totali", len(df))
        val_tot = df["prezzo_copertina"].fillna(0).sum()
        m2.metric("Valore di Copertina", f"€ {val_tot:,.2f}")
        letti = len(df[df["stato_lettura"] == "Letto"])
        m3.metric("Volumi Letti", f"{letti} / {len(df)}")
        da_et = len(df[~df["etichetta_stampata"]])
        m4.metric("Da Etichettare", da_et)

        st.divider()

        f1, f2, f3, f4 = st.columns([2, 1.2, 1.2, 1])
        q_ric = f1.text_input("🔍 Cerca titolo, autore, codice, ISBN, scaffale o note")
        f_macro = f2.multiselect(
            "Macro-categoria",
            options=sorted(df["macro_categoria"].dropna().unique())
        )
        f_sotto = f3.multiselect(
            "Sotto-categoria",
            options=sorted(df["sotto_categoria"].dropna().unique())
        )
        f_stato = f4.multiselect("Stato lettura", options=STATI_LETTURA)

        df_view = df.copy()
        if q_ric:
            mask = (
                df_view["titolo"].str.contains(q_ric, case=False, na=False) |
                df_view["autore"].str.contains(q_ric, case=False, na=False) |
                df_view["codice_collocazione"].str.contains(q_ric, case=False, na=False) |
                df_view["isbn"].str.contains(q_ric, case=False, na=False) |
                df_view["scaffale"].str.contains(q_ric, case=False, na=False) |
                df_view["note_lettura"].str.contains(q_ric, case=False, na=False)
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
            cod_sel = a1.selectbox("Seleziona volume:", options=codici_disp)
            if a2.button("✏️ Carica in Modifica", use_container_width=True):
                riga = df[df["codice_collocazione"] == cod_sel].iloc[0].to_dict()
                riga["prezzo"] = float(riga.get("prezzo_copertina") or 0.0)
                st.session_state.libro_corrente = riga
                st.info("Volume caricato in **Acquisizione Rapida**.")
            if a3.button("🗑️ Elimina Volume", use_container_width=True):
                (
                    supabase.table("biblioteca")
                    .delete()
                    .eq("codice_collocazione", cod_sel)
                    .execute()
                )
                st.rerun()

        csv_data = df_view[colonne_tab].to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 Esporta Vista in CSV (Excel)",
            data=csv_data,
            file_name="situazione_parola_visione_catalogo.csv",
            mime="text/csv"
        )

# =========================================================
# TAB 4: GESTIONE CATEGORIE DINAMICA
# =========================================================
with tab_categorie:
    st.subheader("Aggiungi Nuova Categoria")
    col_add, col_list = st.columns([1, 1.3], gap="large")

    with col_add:
        with st.form("form_nuova_categoria", clear_on_submit=True):
            macro_esistenti = sorted(list(TASSONOMIA.keys()))
            macro_scelta = st.selectbox("Macro-categoria esistente", options=macro_esistenti)
            nuova_macro = st.text_input(
                "Oppure NUOVA Macro-categoria",
                placeholder="Lascia vuoto per usare quella sopra"
            )
            nuova_sotto = st.text_input(
                "Nome Sotto-categoria *",
                placeholder="Es. Musica, Fotografia..."
            )
            nuova_sigla = st.text_input(
                "Sigla (3 lettere) *",
                max_chars=4,
                placeholder="Es. MUS, FOT..."
            )

            add_btn = st.form_submit_button(
                "➕ Aggiungi Categoria",
                type="primary",
                use_container_width=True
            )

            if add_btn:
                m_fin = nuova_macro.strip() if nuova_macro.strip() else macro_scelta
                s_fin = nuova_sotto.strip()
                sig_fin = "".join([c for c in nuova_sigla.strip().upper() if c.isalpha()])

                if not s_fin or len(sig_fin) < 2:
                    st.error("Inserisci sotto-categoria e sigla (2-4 lettere).")
                else:
                    try:
                        supabase.table("categorie").insert({
                            "macro_categoria": m_fin,
                            "sotto_categoria": s_fin,
                            "sigla": sig_fin
                        }).execute()
                        st.success(f"Creata **{m_fin} → {s_fin}** (`{sig_fin}-001`).")
                        st.rerun()
                    except Exception:
                        st.error(f"Sigla `{sig_fin}` già esistente.")

    with col_list:
        st.markdown("#### Categorie Attive")
        if RIGHE_CATEGORIE:
            df_cat_att = pd.DataFrame(RIGHE_CATEGORIE)[
                ["macro_categoria", "sotto_categoria", "sigla"]
            ]
            st.dataframe(
                df_cat_att,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "macro_categoria": "Macro-categoria",
                    "sotto_categoria": "Sotto-categoria",
                    "sigla": "Sigla"
                }
            )
