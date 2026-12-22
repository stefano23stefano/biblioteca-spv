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
        res = requests.get(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn_p}", timeout=5)
        if res.status_code == 200 and res.json().get("items"):
            item = res.json()["items"][0]
            info, sale = item.get("volumeInfo", {}), item.get("saleInfo", {})
            tit = info.get("title", "")
            if tit:
                dati["titolo"] = tit
                dati["autore"] = ", ".join(info.get("authors", []))
                dati["editore"] = info.get("publisher", "")
                dati["anno"] = info.get("publishedDate", "")[:4]
                dati["pagine"] = info.get("pageCount", 0)
                dati["copertina_url"] = info.get("imageLinks", {}).get("thumbnail", "").replace("http://", "https://")
                dati["prezzo"] = float(sale.get("retailPrice", {}).get("amount", 0.0))
                dati["fonte"] = "Google Books"
                return dati
    except Exception:
        pass

    # 2. OpenLibrary API
    try:
        res_ol = requests.get(f"https://openlibrary.org/api/books?bibkeys=ISBN:{isbn_p}&format=json&jscmd=data", timeout=5)
        if res_ol.status_code == 200:
            ol = res_ol.json().get(f"ISBN:{isbn_p}", {})
            if ol and ol.get("title"):
                dati["titolo"] = ol.get("title", "")
                dati["autore"] = ", ".join([a.get("name", "") for a in ol.get("authors", [])])
                dati["editore"] = ", ".join([p.get("name", "") for p in ol.get("publishers", [])])
                dati["anno"] = str(ol.get("publish_date", ""))[-4:]
                dati["pagine"] = ol.get("number_of_pages", 0)
                dati["copertina_url"] = ol.get("cover", {}).get("medium", "")
                dati["fonte"] = "OpenLibrary"
                return dati
    except Exception:
        pass

    # 3. OPAC SBN (Servizio Bibliotecario Nazionale)
    try:
        sbn_url = f"https://opac.sbn.it/o/opac-api/titles-search-post?core=sbn&item:5032:BID={isbn_p}&full-text-search={isbn_p}"
        res_sbn = requests.get(sbn_url, headers=HEADERS_WEB, timeout=6)
        if res_sbn.status_code == 200:
            records = res_sbn.json().get("briefRecords", [])
            if records:
                rec = records[0]
                tit_raw = rec.get("title", "").split("/")[0].strip()
                aut_raw = rec.get("author", "").strip()
                pub_raw = rec.get("publication", "")
                anno_m = re.search(r"\b(19\d{2}|20\d{2})\b", pub_raw)
                ed_clean = pub_raw.split(":")[-1].split(",")[0].strip() if ":" in pub_raw else pub_raw
                if tit_raw:
                    dati["titolo"] = tit_raw
                    dati["autore"] = aut_raw
                    dati["editore"] = ed_clean
                    dati["anno"] = anno_m.group(1) if anno_m else ""
                    dati["fonte"] = "OPAC SBN (Catalogo Nazionale)"
                    return dati
    except Exception:
        pass

    # 4. ISBNsearch.org
    try:
        res_is = requests.get(f"https://isbnsearch.org/isbn/{isbn_p}", headers=HEADERS_WEB, timeout=6)
        if res_is.status_code == 200:
            soup = BeautifulSoup(res_is.text, "html.parser")
            b_info = soup.find("div", class_="bookinfo")
            if b_info:
                h1 = b_info.find("h1")
                tit_is = h1.get_text(strip=True) if h1 else ""
                if tit_is:
                    dati["titolo"] = tit_is
                    dati["fonte"] = "ISBNsearch.org"
                    for p in b_info.find_all("p"):
                        txt = p.get_text(" ", strip=True)
                        if txt.startswith("Author:"):
                            dati["autore"] = txt.replace("Author:", "").strip()
                        elif txt.startswith("Publisher:"):
                            dati["editore"] = txt.replace("Publisher:", "").strip()
                        elif txt.startswith("Published:"):
                            dati["anno"] = txt.replace("Published:", "").strip()[:4]
                    img_div = soup.find("div", class_="thumbnail")
                    if img_div and img_div.find("img"):
                        dati["copertina_url"] = img_div.find("img").get("src", "")
                    return dati
    except Exception:
        pass

    return dati


def cerca_libri_da_testo(query: str):
    risultati = []
    titoli_visti = set()
    q_enc = requests.utils.quote(query)

    # 1. Google Books
    try:
        res = requests.get(f"https://www.googleapis.com/books/v1/volumes?q={q_enc}&maxResults=5", timeout=5)
        if res.status_code == 200:
            for item in res.json().get("items", []):
                info, sale = item.get("volumeInfo", {}), item.get("saleInfo", {})
                tit = info.get("title", "").strip()
                if not tit:
                    continue
                ids = info.get("industryIdentifiers", [])
                isbn_13 = next((i["identifier"] for i in ids if i.get("type") == "ISBN_13"), "")
                isbn_10 = next((i["identifier"] for i in ids if i.get("type") == "ISBN_10"), "")
                isbn_t = isbn_13 or isbn_10
                chiave = (tit.lower(), isbn_t)
                if chiave not in titoli_visti:
                    titoli_visti.add(chiave)
                    risultati.append({
                        "isbn": isbn_t,
                        "titolo": tit,
                        "autore": ", ".join(info.get("authors", [])),
                        "editore": info.get("publisher", ""),
                        "anno": info.get("publishedDate", "")[:4],
                        "pagine": info.get("pageCount", 0),
                        "prezzo": float(sale.get("retailPrice", {}).get("amount", 0.0)),
                        "copertina_url": info.get("imageLinks", {}).get("thumbnail", "").replace("http://", "https://"),
                        "fonte": "Google Books"
                    })
    except Exception:
        pass

    # 2. OpenLibrary Search
    try:
        res_ol = requests.get(f"https://openlibrary.org/search.json?q={q_enc}&limit=5", timeout=5)
        if res_ol.status_code == 200:
            for doc in res_ol.json().get("docs", []):
                tit = doc.get("title", "").strip()
                if not tit:
                    continue
                isbns = doc.get("isbn", [])
                isbn_t = next((x for x in isbns if len(x) == 13), isbns[0] if isbns else "")
                chiave = (tit.lower(), isbn_t)
                if chiave not in titoli_visti:
                    titoli_visti.add(chiave)
                    cid = doc.get("cover_i")
                    risultati.append({
                        "isbn": isbn_t,
                        "titolo": tit,
                        "autore": ", ".join(doc.get("author_name", [])),
                        "editore": ", ".join(doc.get("publisher", [])[:1]),
                        "anno": str(doc.get("first_publish_year", "")),
                        "pagine": doc.get("number_of_pages_median", 0) or 0,
                        "prezzo": 0.0,
                        "copertina_url": f"https://covers.openlibrary.org/b/id/{cid}-M.jpg" if cid else "",
                        "fonte": "OpenLibrary"
                    })
    except Exception:
        pass

    return risultati[:8]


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


for k, v in [
    ("libro_corrente", None),
    ("risultati_testo", []),
    ("coda_sessione", []),
    ("messaggio_ricerca", ""),
    ("campo_ricerca_val", ""),
    ("pulisci_ricerca", False)
]:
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
            cod_es = esistente.data[0]["codice_collocazione"]
            st.session_state.messaggio_ricerca = f"Volume già in catalogo con codice **{cod_es}**."
            st.session_state.libro_corrente = esistente.data[0]
            st.session_state.libro_corrente["prezzo"] = float(esistente.data[0].get("prezzo_copertina") or 0.0)
        else:
            dati = cerca_libro_da_isbn(solo_cifre)
            st.session_state.libro_corrente = dati
            if dati.get("titolo"):
                st.session_state.messaggio_ricerca = f"Trovato su **{dati['fonte']}**: **{dati['titolo']}**"
            else:
                st.session_state.messaggio_ricerca = f"Nessun dato online per ISBN `{solo_cifre}`: compila manualmente."
        st.session_state.pulisci_ricerca = True
    else:
        st.session_state.libro_corrente = None
        risultati = cerca_libri_da_testo(q_clean)
        st.session_state.risultati_testo = risultati
        st.session_state.messaggio_ricerca = f"Trovati **{len(risultati)}** risultati per '{q_clean}'." if risultati else f"Nessun libro trovato per '{q_clean}'."


tab_scan, tab_etichette, tab_archivio, tab_categorie = st.tabs([
    "🔫 Acquisizione Rapida",
    "🏷️ Stampa Etichette (50×30 mm)",
    "📖 Archivio & Analisi",
    "⚙️ Gestione Categorie"
])

with tab_scan:
    if st.session_state.pulisci_ricerca:
        st.session_state.campo_ricerca_val = ""
        st.session_state.pulisci_ricerca = False

    col_b1, col_b2, col_b3 = st.columns([2.6, 0.7, 1])
    with col_b1:
        st.text_input(
            "Ricerca",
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
                "isbn": "", "titolo": "", "autore": "", "editore": "",
                "anno": "", "pagine": 0, "prezzo": 0.0, "copertina_url": "",
                "macro_categoria": m0, "sotto_categoria": s0,
                "stato_lettura": "Da leggere", "scaffale": "", "note_lettura": ""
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
                f"ISBN: `{item['isbn'] or 'N/D'}` · *[{item.get('fonte', '')}]*"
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
                def_m = libro.get("macro_categoria") if libro.get("macro_categoria") in macro_list else macro_list[0]
                mc1, mc2 = st.columns(2)
                macro_sel = mc1.selectbox("Macro-categoria *", options=macro_list, index=macro_list.index(def_m))
                sotto_list = list(TASSONOMIA[macro_sel].keys())
                def_s = libro.get("sotto_categoria") if libro.get("sotto_categoria") in sotto_list else sotto_list[0]
                sotto_sel = mc2.selectbox("Sotto-categoria *", options=sotto_list, index=sotto_list.index(def_s))
                cod_prop = libro.get("codice_collocazione") or calcola_prossimo_codice(macro_sel, sotto_sel)

                with st.form("form_salva_volume"):
                    r1a, r1b = st.columns([2, 1])
                    titolo = r1a.text_input("Titolo *", value=libro.get("titolo", ""))
                    cod_col = r1b.text_input("Codice Collocazione *", value=cod_prop)
                    r2a, r2b, r2c = st.columns([2, 2, 1])
                    autore = r2a.text_input("Autore", value=libro.get("autore", ""))
                    editore = r2b.text_input("Editore", value=libro.get("editore", ""))
                    anno = r2c.text_input("Anno", value=str(libro.get("anno", "")))
                    r3a, r3b, r3c = st.columns([1, 1, 1])
                    prezzo = r3a.number_input("Prezzo (€)", min_value=0.0, step=0.50, value=float(libro.get("prezzo", 0.0)), format="%.2f")
                    def_st = libro.get("stato_lettura") if libro.get("stato_lettura") in STATI_LETTURA else "Da leggere"
                    stato_let = r3b.selectbox("Stato lettura", options=STATI_LETTURA, index=STATI_LETTURA.index(def_st))
                    scaffale = r3c.text_input("Scaffale", value=libro.get("scaffale", ""), placeholder="Es. Studio A2")
                    isbn_val = st.text_input("ISBN (opzionale)", value=libro.get("isbn", ""))
                    note = st.text_area("Note di lettura", value=libro.get("note_lettura", ""), height=80)

                    if st.form_submit_button("💾 Salva in Archivio", type="primary", use_container_width=True):
                        if not titolo.strip() or not cod_col.strip():
                            st.error("Titolo e Codice Collocazione obbligatori.")
                        else:
                            rec = {
                                "codice_collocazione": cod_col.strip().upper(),
                                "isbn": isbn_val.strip() or None,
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
                                    supabase.table("biblioteca").update(rec).eq("id", libro["id"]).execute()
                                else:
                                    supabase.table("biblioteca").insert(rec).execute()
                                st.session_state.coda_sessione = [rec] + [
                                    x for x in st.session_state.coda_sessione
                                    if x["codice_collocazione"] != rec["codice_collocazione"]
                                ]
                                st.session_state.libro_corrente = None
                                st.session_state.messaggio_ricerca = ""
                                st.rerun()
                            except Exception as e:
                                st.error(f"Errore salvataggio: {e}")
        else:
            st.info("Spara un **ISBN** con il lettore (cerca su Google Books, OpenLibrary, OPAC SBN e ISBNsearch), digita **Titolo/Autore**, oppure apri una **Scheda Vuota**.")

    with col_dx:
        st.subheader("Coda di Sessione")
        if not st.session_state.coda_sessione:
            st.caption("Nessun volume registrato in questa sessione.")
        else:
            for item in st.session_state.coda_sessione[:10]:
                st.markdown(
                    f'<div class="session-card">'
                    f'<strong>{item["codice_collocazione"]}</strong> · <small>{item["sotto_categoria"]}</small><br>'
                    f'<span>{item["titolo"]}</span><br>'
                    f'<small style="color:#555;">{item["autore"]} — € {item["prezzo_copertina"]:.2f}</small>'
                    f'</div>',
                    unsafe_allow_html=True
                )

with tab_etichette:
    st.subheader("Centro Stampa Etichette Termiche (50 × 30 mm)")
    df_et = pd.DataFrame(supabase.table("biblioteca").select("*").order("created_at", desc=True).execute().data)
    if df_et.empty:
        st.info("Nessun volume presente in archivio.")
    else:
        cf1, cf2, cf3 = st.columns([1, 1, 2])
        solo_non_stampate = cf1.checkbox("Solo da stampare", value=True)
        tipo_cod = cf2.radio("Formato codice:", options=["Codice a Barre", "QR Code"], horizontal=True)
        df_filt = df_et[~df_et["etichetta_stampata"]] if solo_non_stampate else df_et

        if df_filt.empty:
            st.success("Tutte le etichette risultano già stampate.")
        else:
            df_filt = df_filt.copy()
            df_filt["label_sel"] = df_filt["codice_collocazione"] + " | " + df_filt["sotto_categoria"] + " — " + df_filt["titolo"]
            opzioni = df_filt["label_sel"].tolist()
            selezionati = cf3.multiselect("Volumi da stampare:", options=opzioni, default=opzioni)

            if selezionati:
                righe_st = df_filt[df_filt["label_sel"].isin(selezionati)]
                if st.button("✅ Segna selezionate come GIÀ STAMPATE"):
                    supabase.table("biblioteca").update({"etichetta_stampata": True}).in_("id", righe_st["id"].tolist()).execute()
                    st.rerun()

                cards = []
                for _, row in righe_st.iterrows():
                    cod = row["codice_collocazione"]
                    cat_b = f"{row['macro_categoria']} · {row['sotto_categoria']}".upper()
                    aut = row["autore"] or ""
                    aut_s = (aut[:24] + "..") if len(aut) > 26 else aut
                    tit = row["titolo"] or ""
                    tit_s = (tit[:42] + "..") if len(tit) > 44 else tit
                    prz = row["prezzo_copertina"]
                    prz_s = f"€{float(prz):.2f}" if prz else ""
                    meta_b = " · ".join([x for x in [str(row["anno"] or ""), prz_s] if x])

                    if tipo_cod == "Codice a Barre":
                        b64 = genera_barcode_b64(cod)
                        cards.append(
                            f'<div class="label-50x30"><div class="top-header">'
                            f'<div class="coll-title">situazione parola visione</div>'
                            f'<div class="coll-sub">inquieta, necessaria, sovversiva</div></div>'
                            f'<div class="cat-bar">{cat_b}</div><div class="mid-row-bar">'
                            f'<div class="code-left">{cod}</div><div class="text-right">'
                            f'<div class="author-line">{aut_s}</div><div class="title-line">{tit_s}</div></div></div>'
                            f'<div class="bottom-bar-row"><img src="data:image/png;base64,{b64}" class="barcode-img"/>'
                            f'<div class="bottom-meta">{meta_b}</div></div></div>'
                        )
                    else:
                        q64 = genera_qr_b64(cod)
                        cards.append(
                            f'<div class="label-50x30"><div class="top-header">'
                            f'<div class="coll-title">situazione parola visione</div>'
                            f'<div class="coll-sub">inquieta, necessaria, sovversiva</div></div>'
                            f'<div class="main-body"><div class="left-qr"><img src="data:image/png;base64,{q64}"/></div>'
                            f'<div class="right-info"><div class="cat-bar-qr">{cat_b}</div>'
                            f'<div class="code-big">{cod}</div><div class="author-line">{aut_s}</div>'
                            f'<div class="title-line">{tit_s}</div><div class="bottom-meta">{meta_b}</div></div></div></div>'
                        )

                css_lines = [
                    "@page { size: 50mm 30mm; margin: 0; }",
                    "* { color: #000000 !important; -webkit-font-smoothing: none !important; }",
                    "body { margin: 0; padding: 10px; font-family: Arial, sans-serif; background: #eee; }",
                    ".toolbar { margin-bottom: 12px; }",
                    ".btn-print { background: #9E2A2B; color: #fff !important; border: none; padding: 8px 16px; font-size: 13px; font-weight: bold; border-radius: 4px; cursor: pointer; }",
                    ".preview-container { display: flex; flex-wrap: wrap; gap: 8px; }",
                    ".label-50x30 { width: 50mm; height: 30mm; background: #fff; border: 1px solid #000; box-sizing: border-box; padding: 1mm 1.5mm; display: flex; flex-direction: column; justify-content: space-between; page-break-after: always; overflow: hidden; }",
                    ".top-header { text-align: center; border-bottom: 0.4mm solid #000; padding-bottom: 0.4mm; }",
                    ".coll-title { font-size: 8.4pt; font-weight: 900; line-height: 1.05; letter-spacing: 0.1px; }",
                    ".coll-sub { font-size: 5.6pt; font-weight: 700; line-height: 1.1; margin-top: 0.2mm; }",
                    ".cat-bar { border-bottom: 0.35mm solid #000; font-size: 5.4pt; font-weight: 900; padding: 0.3mm 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-align: center; }",
                    ".cat-bar-qr { border-bottom: 0.35mm solid #000; font-size: 5.2pt; font-weight: 900; padding-bottom: 0.2mm; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }",
                    ".mid-row-bar { display: flex; align-items: center; justify-content: space-between; gap: 1.5mm; flex: 1; padding: 0.3mm 0; }",
                    ".code-left { font-size: 11.5pt; font-weight: 900; white-space: nowrap; }",
                    ".text-right { flex: 1; overflow: hidden; }",
                    ".bottom-bar-row { display: flex; align-items: flex-end; justify-content: space-between; gap: 1mm; }",
                    ".barcode-img { height: 5.6mm; max-width: 30mm; object-fit: contain; image-rendering: pixelated; }",
                    ".main-body { display: flex; flex: 1; align-items: stretch; margin-top: 0.4mm; }",
                    ".left-qr { width: 16mm; display: flex; align-items: center; justify-content: center; padding-right: 1.2mm; }",
                    ".left-qr img { width: 15mm; height: 15mm; image-rendering: pixelated; }",
                    ".right-info { flex: 1; display: flex; flex-direction: column; justify-content: space-between; overflow: hidden; }",
                    ".code-big { font-size: 11.5pt; font-weight: 900; line-height: 1.05; }",
                    ".author-line { font-size: 6.4pt; font-weight: 900; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; line-height: 1.1; }",
                    ".title-line { font-size: 6pt; font-weight: 600; line-height: 1.1; max-height: 6.6mm; overflow: hidden; }",
                    ".bottom-meta { font-size: 5.8pt; text-align: right; font-weight: 900; white-space: nowrap; }",
                    "@media print { body { background: none; padding: 0; } .toolbar { display: none; } .preview-container { display: block; } .label-50x30 { border: none; margin: 0; } }"
                ]
                css_stampa = "\n".join(css_lines)
                html_stampa = f'<!DOCTYPE html><html><head><style>{css_stampa}</style></head><body><div class="toolbar"><button class="btn-print" onclick="window.print()">🖨️ Apri Finestra di Stampa (50×30 mm)</button></div><div class="preview-container">{"".join(cards)}</div></body></html>'
                components.html(html_stampa, height=450, scrolling=True)

with tab_archivio:
    df = pd.DataFrame(supabase.table("biblioteca").select("*").order("codice_collocazione").execute().data)
    if df.empty:
        st.info("L'archivio è vuoto.")
    else:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Volumi Totali", len(df))
        m2.metric("Valore di Copertina", f"€ {df['prezzo_copertina'].fillna(0).sum():,.2f}")
        m3.metric("Volumi Letti", f"{len(df[df['stato_lettura'] == 'Letto'])} / {len(df)}")
        m4.metric("Da Etichettare", len(df[~df["etichetta_stampata"]]))
        st.divider()

        f1, f2, f3, f4 = st.columns([2, 1.2, 1.2, 1])
        q_ric = f1.text_input("🔍 Cerca titolo, autore, codice, ISBN, scaffale o note")
        f_macro = f2.multiselect("Macro-categoria", options=sorted(df["macro_categoria"].dropna().unique()))
        f_sotto = f3.multiselect("Sotto-categoria", options=sorted(df["sotto_categoria"].dropna().unique()))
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

        colonne_tab = ["codice_collocazione", "macro_categoria", "sotto_categoria", "titolo", "autore", "editore", "anno", "prezzo_copertina", "stato_lettura", "scaffale", "note_lettura", "isbn"]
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
                supabase.table("biblioteca").delete().eq("codice_collocazione", cod_sel).execute()
                st.rerun()

        st.download_button(
            "📥 Esporta Vista in CSV (Excel)",
            data=df_view[colonne_tab].to_csv(index=False).encode("utf-8-sig"),
            file_name="situazione_parola_visione_catalogo.csv",
            mime="text/csv"
        )

with tab_categorie:
    st.subheader("Aggiungi Nuova Categoria")
    col_add, col_list = st.columns([1, 1.3], gap="large")
    with col_add:
        with st.form("form_nuova_categoria", clear_on_submit=True):
            macro_scelta = st.selectbox("Macro-categoria esistente", options=sorted(list(TASSONOMIA.keys())))
            nuova_macro = st.text_input("Oppure NUOVA Macro-categoria", placeholder="Lascia vuoto per usare quella sopra")
            nuova_sotto = st.text_input("Nome Sotto-categoria *", placeholder="Es. Musica, Fotografia...")
            nuova_sigla = st.text_input("Sigla (3 lettere) *", max_chars=4, placeholder="Es. MUS, FOT...")
            if st.form_submit_button("➕ Aggiungi Categoria", type="primary", use_container_width=True):
                m_fin = nuova_macro.strip() or macro_scelta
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
            st.dataframe(
                pd.DataFrame(RIGHE_CATEGORIE)[["macro_categoria", "sotto_categoria", "sigla"]],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "macro_categoria": "Macro-categoria",
                    "sotto_categoria": "Sotto-categoria",
                    "sigla": "Sigla"
                }
            )
