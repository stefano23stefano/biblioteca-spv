import base64
import io
import os
from datetime import date
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from supabase import create_client, Client
import barcode
from barcode.writer import ImageWriter
from PIL import Image, ImageDraw, ImageFont

# ============================================================================
# CONFIGURAZIONE PAGINA E IDENTITÀ VISIVA (SFV)
# ============================================================================
st.set_page_config(
    page_title="Situazione Fermentazione Visione | Archivio Cantina",
    page_icon="🍷",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;700&display=swap');

    html, body, [class*="css"] {
        font-family: 'DM Sans', sans-serif;
        color: #1C1B1A;
    }

    .stApp {
        background-color: #FAF9F6;
        color: #1C1B1A;
    }

    section[data-testid="stSidebar"] {
        background-color: #F3F0EA;
        border-right: 1px solid #E5E2DC;
    }

    section[data-testid="stSidebar"] * {
        color: #1C1B1A !important;
    }

    section[data-testid="stSidebar"] div[role="radiogroup"] label {
        padding: 6px 10px;
        border-radius: 6px;
        font-weight: 500;
    }

    section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
        background-color: #E8E3D9;
    }

    div[data-testid="stMetric"] {
        background-color: #FFFFFF;
        border: 1px solid #E5E2DC;
        padding: 16px 20px;
        border-radius: 6px;
    }

    div[data-testid="stMetric"] label {
        color: #5C5852 !important;
        font-size: 0.82rem !important;
        text-transform: uppercase;
        letter-spacing: 0.06em;
    }

    div[data-testid="stMetricValue"] {
        color: #1C1B1A !important;
        font-weight: 700 !important;
    }

    .sfv-header {
        border-bottom: 1px solid #D8D3C8;
        padding-bottom: 12px;
        margin-bottom: 24px;
    }

    .sfv-title {
        font-size: 1.55rem;
        font-weight: 700;
        letter-spacing: 0.12em;
        text-transform: uppercase;
        color: #1C1B1A;
        margin: 0;
    }

    .sfv-subtitle {
        font-size: 0.9rem;
        color: #6B665F;
        letter-spacing: 0.04em;
        margin-top: 4px;
    }

    .wine-card {
        background-color: #FFFFFF;
        border: 1px solid #E5E2DC;
        border-radius: 6px;
        padding: 16px;
        margin-bottom: 12px;
    }

    .badge-tipologia {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 12px;
        font-size: 0.75rem;
        font-weight: 600;
        color: #FFFFFF;
        letter-spacing: 0.03em;
    }

    .badge-seq {
        display: inline-block;
        padding: 2px 9px;
        border-radius: 4px;
        font-size: 0.78rem;
        font-weight: 700;
        background-color: #EFECE6;
        color: #1C1B1A;
        border: 1px solid #D8D3C8;
        margin-right: 6px;
    }

    .stButton > button[kind="primary"] {
        background-color: #5E2129 !important;
        border-color: #5E2129 !important;
        color: #FFFFFF !important;
    }

    .stButton > button[kind="primary"]:hover {
        background-color: #48181E !important;
        border-color: #48181E !important;
    }
</style>
""", unsafe_allow_html=True)

TIPOLOGIE_COLORI = {
    "Rosso": "#6B2737",
    "Bianco": "#B5943A",
    "Macerato (Orange)": "#C26D2D",
    "Rosato": "#C97A7E",
    "Bollicine Metodo Classico": "#4E6E81",
    "Bollicine Ancestrale": "#6A8D9B",
    "Dolce / Passito": "#8E5A2B",
    "Fortificato": "#5C3A21",
}

TIPOLOGIE_LISTA = list(TIPOLOGIE_COLORI.keys())
FORMATI_LISTA = ["0.375 L", "0.50 L", "0.75 L", "1.5 L (Magnum)", "3.0 L (Jeroboam)", "Altro"]
FINESTRE_BEVA = ["Pronto ora", "In evoluzione", "Da attendere", "Oltre l'apice"]
FILOSOFIE_LISTA = ["Artigianale", "Biodinamico", "Biologico", "Convenzionale", "Macerato / Orange", "Rifermentato / Ancestrale"]

# ============================================================================
# CONNESSIONE A SUPABASE
# ============================================================================
@st.cache_resource
def init_supabase() -> Client:
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)

try:
    supabase = init_supabase()
except Exception:
    st.error("Configurazione database mancante. Verifica i Secrets su Streamlit Cloud (`SUPABASE_URL` e `SUPABASE_KEY`).")
    st.stop()

# ============================================================================
# FUNZIONI DATI, ETICHETTE AD ALTO CONTRASTO E STAMPA DIRETTA (50x30 mm)
# ============================================================================
def calcola_codice_cifrato(prezzo: float, annata: str) -> str:
    """
    Codifica fascia prezzo + trattino + annata:
    - < 20€: A-2023 | 20..29.99€: B-2023 | ... | 90..99.99€: I-2023
    - 100..109.99€: A1-2023 | 110..119.99€: A2-2023 | ... | 190..199.99€: A10-2023
    - 200..209.99€: B1-2023 | ...
    """
    p = max(0.0, float(prezzo or 0.0))
    centinaia = int(p // 100)
    decine = int((p % 100) // 10)
    lettere = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    if centinaia == 0:
        idx = 0 if decine < 2 else decine - 1
        prefisso = lettere[idx]
    else:
        lettera_cent = lettere[min(centinaia - 1, len(lettere) - 1)]
        num_dec = decine + 1
        prefisso = f"{lettera_cent}{num_dec}"

    return f"{prefisso}-{str(annata).strip()}"

@st.cache_resource
def _trova_font_bold() -> str | None:
    """Individua automaticamente un font Sans-Serif Bold scalabile sul server."""
    candidati = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf",
    ]
    for p in candidati:
        if os.path.exists(p):
            return p

    # Cerca nel sistema o nella cartella del pacchetto python-barcode
    radici = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.dirname(barcode.__file__)]
    fallback_ttf = None
    for root in radici:
        if root and os.path.exists(root):
            for r, _, files in os.walk(root):
                for fn in files:
                    low = fn.lower()
                    if low.endswith((".ttf", ".otf")):
                        full = os.path.join(r, fn)
                        if "bold" in low and ("sans" in low or "dejavu" in low or "liberation" in low):
                            return full
                        if fallback_ttf is None:
                            fallback_ttf = full
    return fallback_ttf

def _carica_font(size: int):
    path = _trova_font_bold()
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()

def _adatta_testo(draw: ImageDraw.ImageDraw, testo: str, max_w: int, size_max: int, size_min: int, stroke_w: int = 1):
    """Restituisce il testo, il font più grande possibile che entra in max_w e le sue dimensioni."""
    t = str(testo or "").strip()
    if not t:
        fnt = _carica_font(size_max)
        return "", fnt, 0, 0
    for sz in range(size_max, size_min - 1, -2):
        fnt = _carica_font(sz)
        bbox = draw.textbbox((0, 0), t, font=fnt, stroke_width=stroke_w)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        if w <= max_w:
            return t, fnt, w, h
    fnt = _carica_font(size_min)
    while len(t) > 3:
        bbox = draw.textbbox((0, 0), t, font=fnt, stroke_width=stroke_w)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
        if w <= max_w:
            return t, fnt, w, h
        t = t[:-2] + "…"
    bbox = draw.textbbox((0, 0), t, font=fnt, stroke_width=stroke_w)
    return t, fnt, bbox[2] - bbox[0], bbox[3] - bbox[1]

def _disegna_centrato_y(draw: ImageDraw.ImageDraw, x: int, y_centro: int, testo: str, font, stroke_w: int = 1):
    """Disegna testo perfettamente centrato verticalmente rispetto a y_centro."""
    bbox = draw.textbbox((0, 0), testo, font=font, stroke_width=stroke_w)
    y_draw = y_centro - (bbox[1] + bbox[3]) // 2
    draw.text((x, y_draw), testo, fill="black", font=font, stroke_width=stroke_w, stroke_fill="black")

def genera_etichetta_niimbot(
    codice_sfv: str,
    num_seq: int | None,
    produttore: str,
    nome_vino: str,
    denominazione: str,
    annata: str,
    prezzo_acquisto: float,
    formato: str,
) -> bytes:
    """
    Genera etichetta termica ad altissimo contrasto 50x30 mm (800x480 px, bianco/nero puro):
    - Tutti i testi in grassetto rinforzato (stroke_width) per massima leggibilità su termica 203 DPI
    - Testata grande: situazione_fermentazione_visione / libera, spontanea, eversiva
    - Fascia vino: N° seq. + Cantina a sinistra, Denominazione a destra, Nome vino grande centrato
    - Centro: Barcode Code128 + testo SFV-XXXX grande e spesso
    - Base grande: Codice fascia-annata a sinistra, Formato bottiglia a destra
    """
    W, H = 800, 480
    PAD_X = 14
    canvas = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(canvas)

    # --- FASCIA 1 (TESTATA COLLEZIONE GRANDE E SPESSA: y 0..92) ---
    brand_txt, f_brand, w_b, _ = _adatta_testo(draw, "situazione_fermentazione_visione", W - 2 * PAD_X, 46, 30, stroke_w=1)
    _disegna_centrato_y(draw, (W - w_b) // 2, 26, brand_txt, f_brand, stroke_w=1)

    claim_txt, f_claim, w_c, _ = _adatta_testo(draw, "libera, spontanea, eversiva", W - 2 * PAD_X, 34, 24, stroke_w=1)
    _disegna_centrato_y(draw, (W - w_c) // 2, 68, claim_txt, f_claim, stroke_w=1)

    y_l1 = 92
    draw.line([(PAD_X, y_l1), (W - PAD_X, y_l1)], fill="black", width=5)

    # --- FASCIA 2 (DATI VINO: y 92..198) ---
    # Riga superiore (y_centro = 118): N° Seq. + Cantina (sx) | Denominazione (dx)
    seq_txt = f"N° {int(num_seq)}" if pd.notna(num_seq) and num_seq is not None else "N° -"
    f_seq = _carica_font(32)
    bbox_seq = draw.textbbox((0, 0), seq_txt, font=f_seq, stroke_width=1)
    w_seq = bbox_seq[2] - bbox_seq[0]
    _disegna_centrato_y(draw, PAD_X, 118, seq_txt, f_seq, stroke_w=1)

    x_sep = PAD_X + w_seq + 10
    x_cant = x_sep + 12
    draw.line([(x_sep, y_l1 + 6), (x_sep, y_l1 + 42)], fill="black", width=4)

    denom_raw = str(denominazione or "").strip()
    w_denom = 0
    if denom_raw:
        denom_txt, f_denom, w_denom, _ = _adatta_testo(draw, denom_raw, 260, 30, 22, stroke_w=1)
        _disegna_centrato_y(draw, W - PAD_X - w_denom, 118, denom_txt, f_denom, stroke_w=1)

    max_w_cant = (W - PAD_X - (w_denom + 16 if w_denom > 0 else 0)) - x_cant
    cant_txt, f_cant, _, _ = _adatta_testo(draw, produttore, max(120, max_w_cant), 32, 22, stroke_w=1)
    _disegna_centrato_y(draw, x_cant, 118, cant_txt, f_cant, stroke_w=1)

    # Riga inferiore (y_centro = 168): Nome Vino centrato, grande e spesso
    vino_txt, f_vino, w_vino, _ = _adatta_testo(draw, nome_vino, W - 2 * PAD_X, 44, 28, stroke_w=1)
    _disegna_centrato_y(draw, (W - w_vino) // 2, 168, vino_txt, f_vino, stroke_w=1)

    y_l2 = 198
    draw.line([(PAD_X, y_l2), (W - PAD_X, y_l2)], fill="black", width=5)

    # --- FASCIA 3 (CENTRO: BARCODE CODE128 + CODICE LEGGIBILE GRANDE: y 198..384) ---
    code128 = barcode.get("code128", codice_sfv, writer=ImageWriter())
    bc_buf = io.BytesIO()
    code128.write(
        bc_buf,
        options={
            "module_width": 0.55,
            "module_height": 12.0,
            "quiet_zone": 2.5,
            "write_text": False,
        },
    )
    bc_buf.seek(0)
    bc_img = Image.open(bc_buf).convert("L")
    bc_img = bc_img.point(lambda p: 255 if p > 128 else 0).convert("RGB")

    target_bc_w = 680
    target_bc_h = 128
    bc_img = bc_img.resize((target_bc_w, target_bc_h), Image.Resampling.NEAREST)
    canvas.paste(bc_img, ((W - target_bc_w) // 2, y_l2 + 8))

    # Codice testuale SFV-XXXX scritto direttamente col font bold grande e spesso
    sfv_txt, f_sfv, w_sfv, _ = _adatta_testo(draw, codice_sfv, W - 2 * PAD_X, 34, 26, stroke_w=1)
    _disegna_centrato_y(draw, (W - w_sfv) // 2, 358, sfv_txt, f_sfv, stroke_w=1)

    # --- FASCIA 4 (BASE GRANDE E SPESSA: y 384..480) ---
    y_l3 = 384
    draw.line([(PAD_X, y_l3), (W - PAD_X, y_l3)], fill="black", width=5)

    y_base_centro = (y_l3 + H) // 2
    cod_cifrato = calcola_codice_cifrato(prezzo_acquisto, annata)
    cod_txt, f_cod, _, _ = _adatta_testo(draw, cod_cifrato, 410, 64, 42, stroke_w=2)
    _disegna_centrato_y(draw, PAD_X, y_base_centro, cod_txt, f_cod, stroke_w=2)

    fmt_txt, f_fmt, w_fmt, _ = _adatta_testo(draw, formato, 340, 56, 34, stroke_w=2)
    _disegna_centrato_y(draw, W - PAD_X - w_fmt, y_base_centro, fmt_txt, f_fmt, stroke_w=2)

    # Conversione in bianco/nero puro ad alto contrasto (elimina grigi anti-aliasing sulla termica)
    canvas_bw = canvas.convert("L").point(lambda p: 255 if p > 180 else 0).convert("RGB")

    out_buf = io.BytesIO()
    canvas_bw.save(out_buf, format="PNG", dpi=(203, 203))
    out_buf.seek(0)
    return out_buf.getvalue()

def mostra_pulsante_stampa(lista_img_bytes: list[bytes], testo_pulsante: str = "Stampa Etichetta (50×30 mm)"):
    """
    Mostra un pulsante manuale che apre la finestra di stampa del browser/OS
    con le etichette impaginate esattamente a 50x30 mm (una per pagina).
    """
    pagine_html = ""
    for img_b in lista_img_bytes:
        b64 = base64.b64encode(img_b).decode("ascii")
        pagine_html += f'<div class="label-page"><img src="data:image/png;base64,{b64}" /></div>'

    html_doc = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8" />
        <style>
            @page {{
                size: 50mm 30mm;
                margin: 0;
            }}
            html, body {{
                margin: 0;
                padding: 0;
                background: transparent;
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            }}
            .no-print {{
                padding: 2px 0;
            }}
            .btn-stampa {{
                background-color: #5E2129;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 10px 18px;
                font-size: 14px;
                font-weight: 600;
                cursor: pointer;
                width: 100%;
                transition: background-color 0.15s ease;
            }}
            .btn-stampa:hover {{
                background-color: #48181E;
            }}
            .print-area {{
                display: none;
            }}
            @media print {{
                html, body {{
                    width: 50mm;
                    height: 30mm;
                    background: #FFFFFF;
                }}
                .no-print {{
                    display: none !important;
                }}
                .print-area {{
                    display: block !important;
                }}
                .label-page {{
                    width: 50mm;
                    height: 30mm;
                    margin: 0;
                    padding: 0;
                    overflow: hidden;
                    page-break-after: always;
                    break-after: page;
                }}
                .label-page:last-child {{
                    page-break-after: auto;
                    break-after: auto;
                }}
                .label-page img {{
                    width: 50mm;
                    height: 30mm;
                    display: block;
                    object-fit: contain;
                    image-rendering: crisp-edges;
                }}
            }}
        </style>
    </head>
    <body>
        <div class="no-print">
            <button class="btn-stampa" onclick="window.print()">🖨️ {testo_pulsante}</button>
        </div>
        <div class="print-area">
            {pagine_html}
        </div>
    </body>
    </html>
    """
    components.html(html_doc, height=48)

def carica_catalogo() -> pd.DataFrame:
    res = supabase.table("vista_catalogo_completo").select("*").order("numero_sequenziale", nullsfirst=False).order("produttore").execute()
    if not res.data:
        return pd.DataFrame()
    return pd.DataFrame(res.data)

def carica_produttori() -> pd.DataFrame:
    res = supabase.table("produttori").select("*").order("nome").execute()
    return pd.DataFrame(res.data) if res.data else pd.DataFrame()

def carica_etichette() -> pd.DataFrame:
    res = supabase.table("etichette").select("*, produttori(nome)").order("nome_vino").execute()
    if not res.data:
        return pd.DataFrame()
    righe = []
    for e in res.data:
        prod = e.get("produttori") or {}
        righe.append({
            "id": e["id"],
            "produttore_id": e["produttore_id"],
            "produttore": prod.get("nome", ""),
            "nome_vino": e["nome_vino"],
            "denominazione": e.get("denominazione") or "",
            "tipologia": e["tipologia"],
            "vitigni": e.get("vitigni") or "",
            "codice_ean": e.get("codice_ean") or "",
            "note_vinificazione": e.get("note_vinificazione") or "",
        })
    return pd.DataFrame(righe)

def carica_movimenti() -> pd.DataFrame:
    res = (
        supabase.table("movimenti")
        .select("*, lotti_cantina(numero_sequenziale, annata, formato, codice_interno, etichette(nome_vino, tipologia, produttori(nome)))")
        .order("data_movimento", desc=True)
        .order("id", desc=True)
        .execute()
    )
    if not res.data:
        return pd.DataFrame()
    righe = []
    for m in res.data:
        lotto = m.get("lotti_cantina") or {}
        etichetta = lotto.get("etichette") or {}
        produttore = etichetta.get("produttori") or {}
        righe.append({
            "id": m["id"],
            "lotto_id": m["lotto_id"],
            "Data": m["data_movimento"],
            "Tipo": m["tipo_movimento"],
            "Quantità": m["quantita"],
            "N° Seq.": lotto.get("numero_sequenziale"),
            "Produttore": produttore.get("nome", ""),
            "Vino": etichetta.get("nome_vino", ""),
            "Tipologia": etichetta.get("tipologia", ""),
            "Annata": lotto.get("annata", ""),
            "Codice SFV": lotto.get("codice_interno", ""),
            "Occasione": m.get("occasione") or "",
            "Valutazione": m.get("valutazione"),
            "Note": m.get("note_degustazione") or "",
        })
    return pd.DataFrame(righe)

def registra_movimento(lotto_id: int, tipo: str, quantita: int, data_mov: date, occasione: str = "", valutazione: int = None, note: str = ""):
    payload = {
        "lotto_id": int(lotto_id),
        "tipo_movimento": tipo,
        "quantita": int(quantita),
        "data_movimento": data_mov.isoformat(),
        "occasione": occasione.strip() or None,
        "valutazione": int(valutazione) if valutazione and valutazione >= 50 else None,
        "note_degustazione": note.strip() or None,
    }
    supabase.table("movimenti").insert(payload).execute()

def aggiorna_movimento(mov_id: int, data_mov: date, occasione: str = "", valutazione: int = None, note: str = ""):
    payload = {
        "data_movimento": data_mov.isoformat(),
        "occasione": occasione.strip() or None,
        "valutazione": int(valutazione) if valutazione and valutazione >= 50 else None,
        "note_degustazione": note.strip() or None,
    }
    supabase.table("movimenti").update(payload).eq("id", int(mov_id)).execute()

def mostra_scheda_modificabile(row, key_prefix: str):
    """Form completo per aprire e modificare sempre sia la bottiglia (lotto) sia l'etichetta (vino)."""
    lid = int(row["lotto_id"])
    eid = int(row["etichetta_id"])
    cod_cifr = calcola_codice_cifrato(row["prezzo_acquisto"], row["annata"])
    st.caption(
        f"Barcode: **{row['codice_interno']}** · Codice Cifrato: **{cod_cifr}** · "
        f"Giacenza: **{int(row['quantita_attuale'])} bt.**"
    )

    with st.form(f"form_scheda_{key_prefix}_{lid}"):
        st.markdown("**Dati Vino / Etichetta**")
        e1, e2, e3 = st.columns([2, 1, 1])
        new_nome = e1.text_input("Nome del Vino *", value=str(row.get("nome_vino") or ""), key=f"nm_{key_prefix}_{lid}")
        idx_tip = TIPOLOGIE_LISTA.index(row["tipologia"]) if row.get("tipologia") in TIPOLOGIE_LISTA else 0
        new_tip = e2.selectbox("Tipologia *", TIPOLOGIE_LISTA, index=idx_tip, key=f"tp_{key_prefix}_{lid}")
        new_denom = e3.text_input("Denominazione", value=str(row.get("denominazione") or ""), key=f"dn_{key_prefix}_{lid}")

        e4, e5 = st.columns([2, 1])
        new_vit = e4.text_input("Vitigni", value=str(row.get("vitigni") or ""), key=f"vt_{key_prefix}_{lid}")
        new_ean = e5.text_input("Codice EAN Commerciale", value=str(row.get("codice_ean") or ""), key=f"ea_{key_prefix}_{lid}")

        st.markdown("**Dati Bottiglia / Lotto**")
        c0, c1, c2, c3, c4 = st.columns(5)
        val_seq = int(row["numero_sequenziale"]) if pd.notna(row.get("numero_sequenziale")) else 1
        new_seq = c0.number_input("N° Sequenziale", min_value=1, value=val_seq, step=1, key=f"sq_{key_prefix}_{lid}")
        new_annata = c1.text_input("Annata *", value=str(row.get("annata") or ""), key=f"an_{key_prefix}_{lid}")
        idx_fmt = FORMATI_LISTA.index(row["formato"]) if row.get("formato") in FORMATI_LISTA else 2
        new_formato = c2.selectbox("Formato", FORMATI_LISTA, index=idx_fmt, key=f"fm_{key_prefix}_{lid}")
        val_alcol = float(row["grado_alcolico"]) if pd.notna(row.get("grado_alcolico")) else 0.0
        new_alcol = c3.number_input("Alcol (% Vol.)", min_value=0.0, max_value=25.0, value=val_alcol, step=0.5, key=f"al_{key_prefix}_{lid}")
        idx_fin = FINESTRE_BEVA.index(row["finestra_beva"]) if row.get("finestra_beva") in FINESTRE_BEVA else 0
        new_finestra = c4.selectbox("Finestra di Beva", FINESTRE_BEVA, index=idx_fin, key=f"fn_{key_prefix}_{lid}")

        q1, q2, q3 = st.columns(3)
        new_qta = q1.number_input("Giacenza Attuale (bt.)", min_value=0, value=int(row["quantita_attuale"]), step=1, key=f"qt_{key_prefix}_{lid}")
        new_prezzo = q2.number_input("Prezzo Acquisto (€)", min_value=0.0, value=float(row["prezzo_acquisto"] or 0.0), step=1.0, key=f"pr_{key_prefix}_{lid}")
        new_prov = q3.text_input("Provenienza / Fornitore", value=str(row.get("provenienza") or ""), key=f"pv_{key_prefix}_{lid}")

        p1, p2, p3 = st.columns(3)
        new_stanza = p1.text_input("Stanza / Cantina", value=str(row.get("stanza") or ""), key=f"st_{key_prefix}_{lid}")
        new_scaffale = p2.text_input("Scaffale / Mobile", value=str(row.get("scaffale") or ""), key=f"sc_{key_prefix}_{lid}")
        new_ripiano = p3.text_input("Ripiano / Cassetta", value=str(row.get("ripiano") or ""), key=f"rp_{key_prefix}_{lid}")

        if st.form_submit_button("Salva Modifiche Scheda", type="primary"):
            if not new_nome.strip() or not new_annata.strip():
                st.error("Nome del vino e annata sono obbligatori.")
            else:
                try:
                    supabase.table("etichette").update({
                        "nome_vino": new_nome.strip(),
                        "tipologia": new_tip,
                        "denominazione": new_denom.strip() or None,
                        "vitigni": new_vit.strip() or None,
                        "codice_ean": new_ean.strip() or None,
                    }).eq("id", eid).execute()

                    supabase.table("lotti_cantina").update({
                        "numero_sequenziale": int(new_seq),
                        "annata": new_annata.strip(),
                        "formato": new_formato,
                        "grado_alcolico": float(new_alcol) if new_alcol > 0 else None,
                        "finestra_beva": new_finestra,
                        "quantita_attuale": int(new_qta),
                        "prezzo_acquisto": float(new_prezzo),
                        "provenienza": new_prov.strip() or None,
                        "stanza": new_stanza.strip() or "Cantina Principale",
                        "scaffale": new_scaffale.strip() or None,
                        "ripiano": new_ripiano.strip() or None,
                    }).eq("id", lid).execute()
                    st.success("Scheda aggiornata correttamente.")
                    st.rerun()
                except Exception as e:
                    st.error(f"Errore durante il salvataggio: {e}")

# ============================================================================
# SIDEBAR E TESTATA
# ============================================================================
with st.sidebar:
    st.markdown("### S · F · V")
    st.caption("Situazione Fermentazione Visione")
    st.divider()
    sezione = st.radio(
        "Navigazione",
        [
            "Panoramica Cantina",
            "Banco Laser",
            "Catalogo Cantina",
            "Nuovo Vino / Produttore",
            "Gestione & Modifica Schede",
            "Quaderno Degustazioni",
            "Esportazione & Backup",
        ],
        label_visibility="collapsed",
    )
    st.divider()
    st.caption("Legenda Fascia Cifrata:")
    st.caption("A <20€ · B <30€ ... I <100€")
    st.caption("A1 <110€ ... A10 <200€ · B1 <210€")

st.markdown("""
<div class="sfv-header">
    <div class="sfv-title">Situazione Fermentazione Visione</div>
    <div class="sfv-subtitle">libera, spontanea, eversiva — Archivio personale della collezione enologica</div>
</div>
""", unsafe_allow_html=True)

df_cat = carica_catalogo()

# ============================================================================
# 1. PANORAMICA CANTINA
# ============================================================================
if sezione == "Panoramica Cantina":
    if df_cat.empty:
        st.info("L'archivio è attualmente vuoto. Vai su **Nuovo Vino / Produttore** per registrare la tua prima bottiglia.")
    else:
        df_giac = df_cat[df_cat["quantita_attuale"] > 0]

        tot_bottiglie = int(df_giac["quantita_attuale"].sum())
        tot_etichette = int(df_giac["etichetta_id"].nunique())
        tot_produttori = int(df_giac["produttore_id"].nunique())
        pronte_bere = int(df_giac[df_giac["finestra_beva"] == "Pronto ora"]["quantita_attuale"].sum())

        valore_attuale_cantina = float(df_giac["valore_giacenza_attuale"].sum())
        valore_totale_acquisto = float(df_cat["valore_totale_acquistato"].sum())
        valore_medio_bottiglia = (valore_attuale_cantina / tot_bottiglie) if tot_bottiglie > 0 else 0.0

        st.subheader("Consistenza Fisica")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Bottiglie in Cantina", f"{tot_bottiglie}")
        c2.metric("Etichette Presenti", f"{tot_etichette}")
        c3.metric("Produttori", f"{tot_produttori}")
        c4.metric("Pronte da Bere", f"{pronte_bere}")

        st.subheader("Valorizzazione (su Prezzo di Acquisto)")
        e1, e2, e3 = st.columns(3)
        e1.metric("Valore Attuale della Cantina", f"€ {valore_attuale_cantina:,.2f}")
        e2.metric("Valore Totale di Acquisto Storico", f"€ {valore_totale_acquisto:,.2f}")
        e3.metric("Valore Medio per Bottiglia", f"€ {valore_medio_bottiglia:,.2f}")

        st.divider()
        g1, g2 = st.columns(2)
        with g1:
            st.markdown("**Distribuzione per Tipologia (bottiglie)**")
            if not df_giac.empty:
                by_tip = df_giac.groupby("tipologia")["quantita_attuale"].sum().sort_values(ascending=False)
                st.bar_chart(by_tip, color="#5E2129")
        with g2:
            st.markdown("**Distribuzione per Regione (bottiglie)**")
            if not df_giac.empty:
                df_reg = df_giac.copy()
                df_reg["regione"] = df_reg["regione"].fillna("Non specificata")
                by_reg = df_reg.groupby("regione")["quantita_attuale"].sum().sort_values(ascending=False).head(10)
                st.bar_chart(by_reg, color="#7A5C43")

        st.markdown("**Ultimi Movimenti Registrati**")
        df_mov = carica_movimenti()
        if not df_mov.empty:
            st.dataframe(
                df_mov[["Data", "Tipo", "Quantità", "N° Seq.", "Produttore", "Vino", "Annata", "Occasione"]].head(8),
                use_container_width=True,
                hide_index=True,
            )

# ============================================================================
# 2. BANCO LASER (CARICO / SCARICO RAPIDO + STAMPA ETICHETTE IN DIFFERITA)
# ============================================================================
elif sezione == "Banco Laser":
    st.subheader("Banco Laser — Scansione Rapida")
    st.caption("Posiziona il cursore nel campo sottostante e leggi il codice interno SFV-XXXX, il Numero Sequenziale oppure il codice EAN commerciale.")

    codice_letto = st.text_input(
        "Codice a barre (SFV-XXXX, Numero Sequenziale o EAN)",
        placeholder="Spara con il lettore NETUM C750 oppure digita il codice/numero e premi Invio...",
        key="input_laser",
    ).strip()

    if codice_letto:
        if df_cat.empty:
            st.warning("Nessun vino in archivio. Registra prima una bottiglia nella sezione Nuovo Vino.")
        else:
            match_sfv = df_cat[df_cat["codice_interno"].str.upper() == codice_letto.upper()]
            match_ean = df_cat[df_cat["codice_ean"].fillna("") == codice_letto]
            match_seq = pd.DataFrame()
            if codice_letto.isdigit():
                match_seq = df_cat[df_cat["numero_sequenziale"].fillna(-1).astype(int) == int(codice_letto)]

            if not match_sfv.empty:
                risultati = match_sfv
            elif not match_seq.empty:
                risultati = match_seq
            else:
                risultati = match_ean

            if risultati.empty:
                st.warning(f"Codice o numero **{codice_letto}** non trovato in archivio.")
                st.info("Vai nella sezione **Nuovo Vino / Produttore** (oppure in **Gestione & Modifica Schede**) per associarlo a un vino.")
            else:
                if len(risultati) > 1:
                    st.info(f"Trovate **{len(risultati)} bottiglie/annate** collegate a questo codice:")

                for _, row in risultati.iterrows():
                    with st.container(border=True):
                        col_info, col_azioni = st.columns([2, 1])
                        with col_info:
                            colore = TIPOLOGIE_COLORI.get(row["tipologia"], "#5E2129")
                            seq_badge = f'<span class="badge-seq">N° {int(row["numero_sequenziale"])}</span>' if pd.notna(row["numero_sequenziale"]) else ""
                            cod_cifr = calcola_codice_cifrato(row["prezzo_acquisto"], row["annata"])
                            st.markdown(
                                f'{seq_badge}'
                                f'<span class="badge-seq">{cod_cifr}</span>'
                                f'<span class="badge-tipologia" style="background-color:{colore};">{row["tipologia"]}</span> '
                                f'**{row["codice_interno"]}**',
                                unsafe_allow_html=True,
                            )
                            st.markdown(f"### {row['produttore']} — {row['nome_vino']} ({row['annata']})")
                            alc_txt = f"{row['grado_alcolico']}% Vol." if pd.notna(row["grado_alcolico"]) else "Grado n.d."
                            pos_txt = " / ".join(filter(None, [row["stanza"], row["scaffale"], row["ripiano"]]))
                            st.write(f"**Formato:** {row['formato']} · **Alcol:** {alc_txt} · **Prezzo acquisto:** € {row['prezzo_acquisto']:.2f}")
                            st.write(f"**Collocazione:** {pos_txt or 'Non assegnata'}")

                        with col_azioni:
                            st.metric("Giacenza Attuale", f"{int(row['quantita_attuale'])} bt.")
                            b1, b2 = st.columns(2)
                            with b1:
                                if st.button("−1 Stappa", key=f"stappa_{row['lotto_id']}", type="primary", disabled=row["quantita_attuale"] <= 0, use_container_width=True):
                                    registra_movimento(row["lotto_id"], "STAPPATA", 1, date.today(), "Scarico rapido Banco Laser")
                                    st.success("Bottiglia stappata registrata.")
                                    st.rerun()
                            with b2:
                                if st.button("+1 Carica", key=f"carica_{row['lotto_id']}", use_container_width=True):
                                    registra_movimento(row["lotto_id"], "CARICO", 1, date.today(), "Carico rapido Banco Laser")
                                    st.success("Bottiglia aggiunta.")
                                    st.rerun()

                        if int(row["quantita_attuale"]) <= 0:
                            with st.expander("Aggiungi / Modifica Note di Degustazione (bottiglia già stappata)", expanded=True):
                                res_st = (
                                    supabase.table("movimenti")
                                    .select("*")
                                    .eq("lotto_id", int(row["lotto_id"]))
                                    .eq("tipo_movimento", "STAPPATA")
                                    .order("id", desc=True)
                                    .limit(1)
                                    .execute()
                                )
                                if res_st.data:
                                    mov_st = res_st.data[0]
                                    with st.form(f"form_note_stappata_{row['lotto_id']}"):
                                        d_init = date.fromisoformat(mov_st["data_movimento"]) if mov_st.get("data_movimento") else date.today()
                                        f1, f2, f3 = st.columns([1, 2, 1])
                                        data_s = f1.date_input("Data degustazione", value=d_init, key=f"ds_{row['lotto_id']}")
                                        occ_s = f2.text_input("Occasione / Compagnia", value=mov_st.get("occasione") or "", key=f"os_{row['lotto_id']}")
                                        val_init = int(mov_st["valutazione"]) if mov_st.get("valutazione") else 0
                                        val_s = f3.number_input("Valutazione (50-100, 0 = nessuna)", min_value=0, max_value=100, value=val_init, key=f"vs_{row['lotto_id']}")
                                        note_s = st.text_area("Note di degustazione", value=mov_st.get("note_degustazione") or "", key=f"ns_{row['lotto_id']}")
                                        if st.form_submit_button("Salva Note Degustazione", type="primary"):
                                            aggiorna_movimento(mov_st["id"], data_s, occ_s, val_s if val_s >= 50 else None, note_s)
                                            st.success("Note di degustazione salvate nel Quaderno Degustazioni.")
                                            st.rerun()
                                else:
                                    st.info("Questa bottiglia ha giacenza 0 senza un movimento di stappatura registrato. Usa **+1 Carica** e poi registra la degustazione.")
                        else:
                            with st.expander("Stappa con note di degustazione (o registra movimento)"):
                                with st.form(f"form_mov_{row['lotto_id']}"):
                                    f1, f2, f3 = st.columns(3)
                                    tipo_m = f1.selectbox("Movimento", ["STAPPATA", "CARICO", "CESSIONE"], key=f"tm_{row['lotto_id']}")
                                    qta_m = f2.number_input("Quantità", min_value=1, value=1, step=1, key=f"qm_{row['lotto_id']}")
                                    data_m = f3.date_input("Data", value=date.today(), key=f"dm_{row['lotto_id']}")
                                    f4, f5 = st.columns([2, 1])
                                    occ_m = f4.text_input("Occasione / Compagnia", key=f"oc_{row['lotto_id']}")
                                    val_m = f5.number_input("Valutazione (50-100, 0 = nessuna)", min_value=0, max_value=100, value=0, key=f"vl_{row['lotto_id']}")
                                    note_m = st.text_area("Note di degustazione", key=f"nt_{row['lotto_id']}")
                                    if st.form_submit_button("Salva Movimento", type="primary"):
                                        if tipo_m in ["STAPPATA", "CESSIONE"] and qta_m > row["quantita_attuale"]:
                                            st.error("Quantità superiore alla giacenza disponibile.")
                                        else:
                                            registra_movimento(row["lotto_id"], tipo_m, qta_m, data_m, occ_m, val_m if val_m >= 50 else None, note_m)
                                            st.success("Movimento e note salvati.")
                                            st.rerun()

                        with st.expander("Apri / Modifica Scheda Bottiglia e Vino"):
                            mostra_scheda_modificabile(row, f"laser_{row['lotto_id']}")

    st.divider()
    st.subheader("Stampa Etichette (50×30 mm) — In Differita / Ristampa")
    st.caption("Seleziona una singola bottiglia o un blocco di bottiglie e invia direttamente alla finestra di stampa del sistema (1 etichetta per pagina 50×30 mm).")
    if not df_cat.empty:
        tab_et_singola, tab_et_blocco = st.tabs(["Stampa Singola Bottiglia", "Stampa Blocco Etichette"])

        with tab_et_singola:
            opzioni_etichette = {}
            for _, r in df_cat.iterrows():
                seq_s = int(r["numero_sequenziale"]) if pd.notna(r["numero_sequenziale"]) else "-"
                cifr_s = calcola_codice_cifrato(r["prezzo_acquisto"], r["annata"])
                chiave = f"N° {seq_s} | {cifr_s} | {r['codice_interno']} | {r['produttore']} — {r['nome_vino']} ({r['formato']})"
                opzioni_etichette[chiave] = r

            scelta_et = st.selectbox("Seleziona la bottiglia da stampare", list(opzioni_etichette.keys()))
            riga_et = opzioni_etichette[scelta_et]
            img_bytes = genera_etichetta_niimbot(
                codice_sfv=riga_et["codice_interno"],
                num_seq=riga_et["numero_sequenziale"],
                produttore=riga_et["produttore"],
                nome_vino=riga_et["nome_vino"],
                denominazione=riga_et.get("denominazione") or "",
                annata=riga_et["annata"],
                prezzo_acquisto=riga_et["prezzo_acquisto"],
                formato=riga_et["formato"],
            )
            col_img, col_prn = st.columns([1.1, 1])
            with col_img:
                st.image(img_bytes, caption="Anteprima Etichetta (50×30 mm)")
            with col_prn:
                mostra_pulsante_stampa([img_bytes], "Stampa Etichetta (50×30 mm)")

        with tab_et_blocco:
            df_presenti = df_cat[df_cat["quantita_attuale"] > 0]
            if df_presenti.empty:
                st.info("Nessuna bottiglia presente in cantina.")
            else:
                opzioni_multi = {}
                for _, r in df_presenti.iterrows():
                    seq_s = int(r["numero_sequenziale"]) if pd.notna(r["numero_sequenziale"]) else "-"
                    cifr_s = calcola_codice_cifrato(r["prezzo_acquisto"], r["annata"])
                    lbl = f"N° {seq_s} | {cifr_s} | {r['produttore']} — {r['nome_vino']}"
                    opzioni_multi[lbl] = r

                selezionate = st.multiselect(
                    "Seleziona le bottiglie da stampare in blocco",
                    list(opzioni_multi.keys()),
                )
                tutte_presenti = st.checkbox("Seleziona tutte le bottiglie attualmente presenti in cantina")

                righe_da_stampare = list(opzioni_multi.values()) if tutte_presenti else [opzioni_multi[k] for k in selezionate]
                if righe_da_stampare:
                    lista_imgs = [
                        genera_etichetta_niimbot(
                            codice_sfv=r["codice_interno"],
                            num_seq=r["numero_sequenziale"],
                            produttore=r["produttore"],
                            nome_vino=r["nome_vino"],
                            denominazione=r.get("denominazione") or "",
                            annata=r["annata"],
                            prezzo_acquisto=r["prezzo_acquisto"],
                            formato=r["formato"],
                        )
                        for r in righe_da_stampare
                    ]
                    st.caption(f"Pronte **{len(lista_imgs)}** etichette da inviare in stampa.")
                    mostra_pulsante_stampa(lista_imgs, f"Stampa {len(lista_imgs)} Etichette (50×30 mm)")

# ============================================================================
# 3. CATALOGO CANTINA
# ============================================================================
elif sezione == "Catalogo Cantina":
    st.subheader("Esplorazione Catalogo")
    if df_cat.empty:
        st.info("Nessun vino presente in archivio.")
    else:
        f1, f2, f3, f4 = st.columns([2, 1, 1, 1])
        cerca = f1.text_input("Cerca N° seq., produttore, vino, vitigno o codice")
        filtro_tip = f2.multiselect("Tipologia", sorted(df_cat["tipologia"].dropna().unique()))
        filtro_reg = f3.multiselect("Regione", sorted(df_cat["regione"].dropna().unique()))
        solo_disp = f4.checkbox("Solo bottiglie presenti (> 0)", value=True)

        df_view = df_cat.copy()
        if solo_disp:
            df_view = df_view[df_view["quantita_attuale"] > 0]
        if filtro_tip:
            df_view = df_view[df_view["tipologia"].isin(filtro_tip)]
        if filtro_reg:
            df_view = df_view[df_view["regione"].isin(filtro_reg)]
        if cerca:
            q = cerca.lower()
            mask = (
                df_view["produttore"].str.lower().str.contains(q, na=False)
                | df_view["nome_vino"].str.lower().str.contains(q, na=False)
                | df_view["vitigni"].str.lower().str.contains(q, na=False)
                | df_view["codice_interno"].str.lower().str.contains(q, na=False)
                | df_view["codice_ean"].str.lower().str.contains(q, na=False)
                | df_view["numero_sequenziale"].fillna(-1).astype(int).astype(str).str.contains(q, na=False)
            )
            df_view = df_view[mask]

        df_view["codice_cifrato"] = df_view.apply(lambda r: calcola_codice_cifrato(r["prezzo_acquisto"], r["annata"]), axis=1)

        vista_tipo = st.radio("Visualizzazione", ["Tabella Compatta", "Schede Dettaglio"], horizontal=True)
        tot_bt_view = int(df_view["quantita_attuale"].sum())
        val_view = float(df_view["valore_giacenza_attuale"].sum())
        st.caption(f"Visualizzate **{len(df_view)}** schede · **{tot_bt_view}** bottiglie · Valore giacenza: **€ {val_view:,.2f}**")

        if vista_tipo == "Tabella Compatta":
            colonne_mostra = [
                "numero_sequenziale", "codice_cifrato", "codice_interno", "produttore", "nome_vino", "annata", "tipologia",
                "grado_alcolico", "formato", "quantita_attuale", "prezzo_acquisto",
                "valore_giacenza_attuale", "stanza", "scaffale", "ripiano", "finestra_beva"
            ]
            df_tab = df_view[colonne_mostra].rename(columns={
                "numero_sequenziale": "N° Seq.",
                "codice_cifrato": "Cod. Fascia",
                "codice_interno": "Barcode",
                "produttore": "Produttore",
                "nome_vino": "Vino",
                "annata": "Annata",
                "tipologia": "Tipologia",
                "grado_alcolico": "Alcol %",
                "formato": "Formato",
                "quantita_attuale": "Giacenza",
                "prezzo_acquisto": "Prezzo Acq. €",
                "valore_giacenza_attuale": "Valore Giac. €",
                "stanza": "Cantina",
                "scaffale": "Scaffale",
                "ripiano": "Ripiano",
                "finestra_beva": "Stato Beva",
            })
            df_view_reset = df_view.reset_index(drop=True)
            st.dataframe(
                df_tab.reset_index(drop=True),
                use_container_width=True,
                hide_index=True,
            )
            st.divider()
            st.markdown("### ✏️ Apri e Modifica una Scheda dal Catalogo")
            opzioni_cat = {"— Seleziona una bottiglia da aprire e modificare —": None}
            for idx_r, r_c in df_view_reset.iterrows():
                seq_s = int(r_c["numero_sequenziale"]) if pd.notna(r_c["numero_sequenziale"]) else "-"
                stato_s = "IN CANTINA" if int(r_c["quantita_attuale"]) > 0 else "BEVUTA / USCITA"
                lbl_c = f"N° {seq_s} | {r_c['codice_interno']} | {r_c['produttore']} — {r_c['nome_vino']} ({r_c['annata']}) [{stato_s}]"
                opzioni_cat[lbl_c] = idx_r

            scelta_cat = st.selectbox("Scegli la bottiglia", list(opzioni_cat.keys()), key="sel_cat_mod")
            if opzioni_cat[scelta_cat] is not None:
                riga_aperta = df_view_reset.iloc[opzioni_cat[scelta_cat]]
                with st.container(border=True):
                    mostra_scheda_modificabile(riga_aperta, f"cat_tab_{int(riga_aperta['lotto_id'])}")
        else:
            for _, r in df_view.iterrows():
                colore = TIPOLOGIE_COLORI.get(r["tipologia"], "#5E2129")
                seq_html = f'<span class="badge-seq">N° {int(r["numero_sequenziale"])}</span>' if pd.notna(r["numero_sequenziale"]) else ""
                cifr_html = f'<span class="badge-seq">{r["codice_cifrato"]}</span>'
                alc_s = f"{r['grado_alcolico']}% Vol." if pd.notna(r["grado_alcolico"]) else "Alcol n.d."
                pos_s = " · ".join(filter(None, [r["stanza"], r["scaffale"], r["ripiano"]]))
                st.markdown(f"""
                <div class="wine-card">
                    {seq_html}
                    {cifr_html}
                    <span class="badge-tipologia" style="background-color:{colore};">{r['tipologia']}</span>
                    <span style="font-size:0.8rem; color:#6B665F; margin-left:8px;">{r['codice_interno']} · {r['formato']} · {alc_s}</span>
                    <h4 style="margin:6px 0 2px 0;">{r['produttore']} — {r['nome_vino']} ({r['annata']})</h4>
                    <div style="font-size:0.88rem; color:#4A4640;">
                        {r['denominazione'] or ''} {('· ' + r['vitigni']) if r['vitigni'] else ''}
                    </div>
                    <div style="margin-top:8px; font-size:0.85rem;">
                        <strong>Giacenza:</strong> {int(r['quantita_attuale'])} bt. &nbsp;|&nbsp;
                        <strong>Prezzo acquisto:</strong> € {r['prezzo_acquisto']:.2f} &nbsp;|&nbsp;
                        <strong>Valore:</strong> € {r['valore_giacenza_attuale']:.2f} &nbsp;|&nbsp;
                        <strong>Posizione:</strong> {pos_s or 'n.d.'}
                    </div>
                </div>
                """, unsafe_allow_html=True)
                with st.expander(f"Apri / Modifica Scheda — N° {int(r['numero_sequenziale']) if pd.notna(r['numero_sequenziale']) else '-'} ({r['codice_interno']})"):
                    mostra_scheda_modificabile(r, f"cat_card_{r['lotto_id']}")

# ============================================================================
# 4. INSERIMENTO NUOVO VINO / PRODUTTORE (SINGOLA BOTTIGLIA PER NUMERO SEQ.)
# ============================================================================
elif sezione == "Nuovo Vino / Produttore":
    st.subheader("Registrazione in Archivio")
    tab_vino, tab_prod = st.tabs(["1. Nuove Bottiglie in Cantina", "2. Nuovo Produttore"])

    with tab_prod:
        with st.form("form_nuovo_produttore", clear_on_submit=True):
            p_nome = st.text_input("Nome Produttore *")
            c1, c2, c3 = st.columns(3)
            p_paese = c1.text_input("Paese", value="Italia")
            p_regione = c2.text_input("Regione / Zona")
            p_comune = c3.text_input("Comune")
            p_filosofia = st.multiselect("Approccio produttivo", FILOSOFIE_LISTA)
            p_sito = st.text_input("Sito Web")
            p_note = st.text_area("Note sul produttore")
            if st.form_submit_button("Salva Produttore", type="primary"):
                if not p_nome.strip():
                    st.error("Il nome del produttore è obbligatorio.")
                else:
                    try:
                        supabase.table("produttori").insert({
                            "nome": p_nome.strip(),
                            "paese": p_paese.strip() or "Italia",
                            "regione": p_regione.strip() or None,
                            "comune": p_comune.strip() or None,
                            "filosofia": p_filosofia or None,
                            "sito_web": p_sito.strip() or None,
                            "note": p_note.strip() or None,
                        }).execute()
                        st.success(f"Produttore **{p_nome}** salvato correttamente.")
                        st.rerun()
                    except Exception as e:
                        if "23505" in str(e) or "produttori_nome_key" in str(e):
                            st.warning(f"Il produttore **{p_nome}** è già presente in archivio. Selezionalo direttamente nella scheda **1. Nuove Bottiglie in Cantina**.")
                        else:
                            st.error(f"Errore durante il salvataggio: {e}")

    with tab_vino:
        df_prod = carica_produttori()
        if df_prod.empty:
            st.warning("Prima di inserire un vino, registra almeno un produttore nella scheda **2. Nuovo Produttore**.")
        else:
            prossimo_seq = 1
            if not df_cat.empty and df_cat["numero_sequenziale"].notna().any():
                prossimo_seq = int(df_cat["numero_sequenziale"].max()) + 1

            mappa_prod = {f"{r['nome']} ({r['regione'] or r['paese']})": r for _, r in df_prod.iterrows()}
            with st.form("form_nuovo_vino", clear_on_submit=True):
                st.markdown("**Dati dell'Etichetta**")
                v_prod_label = st.selectbox("Produttore *", list(mappa_prod.keys()))
                c1, c2, c3 = st.columns([2, 1, 1])
                v_nome = c1.text_input("Nome del Vino *")
                v_tipologia = c2.selectbox("Tipologia *", TIPOLOGIE_LISTA)
                v_denom = c3.text_input("Denominazione (DOC, IGT...)")

                c4, c5 = st.columns([2, 1])
                v_vitigni = c4.text_input("Vitigni e percentuali")
                v_ean = c5.text_input("Codice EAN Commerciale (opzionale)")
                v_note_vin = st.text_input("Note di vinificazione / affinamento")

                st.divider()
                st.markdown("**Dati delle Bottiglie (ogni bottiglia riceverà numero progressivo e barcode dedicato)**")
                l0, l1, l2, l3, l4 = st.columns(5)
                v_seq = l0.number_input("N° Sequenziale Iniziale *", min_value=1, value=prossimo_seq, step=1)
                v_annata = l1.text_input("Annata * (es. 2021 o S.A.)", value="2022")
                v_formato = l2.selectbox("Formato", FORMATI_LISTA, index=2)
                v_alcol = l3.number_input("Grado Alcolico (% Vol.)", min_value=0.0, max_value=25.0, value=13.0, step=0.5)
                v_finestra = l4.selectbox("Finestra di Beva", FINESTRE_BEVA)

                q1, q2, q3 = st.columns(3)
                v_qta = q1.number_input("Numero Bottiglie Uguali *", min_value=1, value=1, step=1, help="Es. inserendo 6 partendo dal N° 1, verranno create 6 bottiglie singole numerate da 1 a 6.")
                v_prezzo = q2.number_input("Prezzo di Acquisto Unitario (€) *", min_value=0.0, value=0.0, step=1.0)
                v_prov = q3.text_input("Provenienza / Fornitore")

                p1, p2, p3 = st.columns(3)
                v_stanza = p1.text_input("Stanza / Cantina", value="Cantina Principale")
                v_scaffale = p2.text_input("Scaffale / Mobile")
                v_ripiano = p3.text_input("Ripiano / Cassetta")

                if st.form_submit_button("Registra Bottiglie Singole in Cantina", type="primary"):
                    if not v_nome.strip() or not v_annata.strip():
                        st.error("Nome del vino e annata sono obbligatori.")
                    else:
                        try:
                            prod_row = mappa_prod[v_prod_label]
                            prod_id = int(prod_row["id"])
                            esistente = (
                                supabase.table("etichette")
                                .select("id, denominazione")
                                .eq("produttore_id", prod_id)
                                .eq("nome_vino", v_nome.strip())
                                .execute()
                            )
                            if esistente.data:
                                etichetta_id = esistente.data[0]["id"]
                                denom_effettiva = v_denom.strip() or esistente.data[0].get("denominazione") or ""
                            else:
                                ins_et = supabase.table("etichette").insert({
                                    "produttore_id": prod_id,
                                    "nome_vino": v_nome.strip(),
                                    "denominazione": v_denom.strip() or None,
                                    "tipologia": v_tipologia,
                                    "vitigni": v_vitigni.strip() or None,
                                    "codice_ean": v_ean.strip() or None,
                                    "note_vinificazione": v_note_vin.strip() or None,
                                }).execute()
                                etichetta_id = ins_et.data[0]["id"]
                                denom_effettiva = v_denom.strip()

                            cod_cifrato_nuovo = calcola_codice_cifrato(v_prezzo, v_annata)
                            etichette_create = []

                            for i in range(int(v_qta)):
                                seq_corrente = int(v_seq) + i
                                ins_lotto = supabase.table("lotti_cantina").insert({
                                    "etichetta_id": etichetta_id,
                                    "numero_sequenziale": seq_corrente,
                                    "annata": v_annata.strip(),
                                    "formato": v_formato,
                                    "grado_alcolico": float(v_alcol) if v_alcol > 0 else None,
                                    "stanza": v_stanza.strip() or "Cantina Principale",
                                    "scaffale": v_scaffale.strip() or None,
                                    "ripiano": v_ripiano.strip() or None,
                                    "quantita_attuale": 0,
                                    "prezzo_acquisto": float(v_prezzo),
                                    "provenienza": v_prov.strip() or None,
                                    "finestra_beva": v_finestra,
                                }).execute()
                                lotto_id = ins_lotto.data[0]["id"]
                                cod_generato = ins_lotto.data[0]["codice_interno"]

                                registra_movimento(lotto_id, "CARICO", 1, date.today(), f"Carico iniziale ({v_prov or 'archivio'})")
                                etichette_create.append({
                                    "codice_sfv": cod_generato,
                                    "num_seq": seq_corrente,
                                    "produttore": prod_row["nome"],
                                    "nome_vino": v_nome.strip(),
                                    "denominazione": denom_effettiva,
                                    "annata": v_annata.strip(),
                                    "prezzo_acquisto": float(v_prezzo),
                                    "formato": v_formato,
                                    "cod_cifrato": cod_cifrato_nuovo,
                                })

                            st.session_state["ultime_etichette"] = etichette_create
                            if len(etichette_create) == 1:
                                item0 = etichette_create[0]
                                st.success(
                                    f"Registrata bottiglia **N° {item0['num_seq']} — {v_nome} ({v_annata})** · "
                                    f"Codice Cifrato: **{cod_cifrato_nuovo}** · Barcode: **{item0['codice_sfv']}**"
                                )
                            else:
                                seq_inizio = etichette_create[0]["num_seq"]
                                seq_fine = etichette_create[-1]["num_seq"]
                                st.success(
                                    f"Registrate **{len(etichette_create)} bottiglie singole** (dal **N° {seq_inizio}** al **N° {seq_fine}**) "
                                    f"di **{v_nome} ({v_annata})** · Codice Cifrato: **{cod_cifrato_nuovo}**"
                                )
                        except Exception as e:
                            st.error(f"Errore durante la registrazione: {e}")

            if "ultime_etichette" in st.session_state and st.session_state["ultime_etichette"]:
                lista_ue = st.session_state["ultime_etichette"]
                imgs_nuove = [
                    genera_etichetta_niimbot(
                        codice_sfv=ue["codice_sfv"],
                        num_seq=ue["num_seq"],
                        produttore=ue["produttore"],
                        nome_vino=ue["nome_vino"],
                        denominazione=ue.get("denominazione", ""),
                        annata=ue["annata"],
                        prezzo_acquisto=ue["prezzo_acquisto"],
                        formato=ue["formato"],
                    )
                    for ue in lista_ue
                ]

                st.divider()
                st.markdown(f"**Stampa Etichette ({len(lista_ue)}) — Scegli se stampare subito o in differita**")
                col_s1, col_s2 = st.columns([2, 1])
                with col_s1:
                    label_btn = (
                        f"Stampa subito tutte le {len(lista_ue)} Etichette (50×30 mm)"
                        if len(lista_ue) > 1
                        else "Stampa subito l'Etichetta (50×30 mm)"
                    )
                    mostra_pulsante_stampa(imgs_nuove, label_btn)
                with col_s2:
                    if st.button("Rimanda a dopo (Stampa in differita)", use_container_width=True):
                        st.session_state.pop("ultime_etichette", None)
                        st.info("Etichette salvate in archivio: potrai stamparle quando vuoi in **Banco Laser → Stampa Etichette**.")
                        st.rerun()

                cols_grid = st.columns(min(3, len(lista_ue)))
                for idx, (ue, img_nuova) in enumerate(zip(lista_ue, imgs_nuove)):
                    with cols_grid[idx % 3]:
                        st.image(img_nuova, caption=f"N° {ue['num_seq']} · {ue['codice_sfv']}")
                        if len(lista_ue) > 1:
                            mostra_pulsante_stampa([img_nuova], f"Stampa solo N° {ue['num_seq']}")

# ============================================================================
# 5. GESTIONE & MODIFICA SCHEDE
# ============================================================================
elif sezione == "Gestione & Modifica Schede":
    st.subheader("Modifica o Eliminazione Schede Esistenti")
    tab_mod_lotto, tab_mod_et, tab_mod_prod = st.tabs([
        "1. Bottiglie / Lotti in Cantina",
        "2. Etichette / Vini",
        "3. Produttori",
    ])

    with tab_mod_lotto:
        if df_cat.empty:
            st.info("Nessuna bottiglia registrata.")
        else:
            opzioni_lotti = {}
            for _, r in df_cat.iterrows():
                seq_s = int(r["numero_sequenziale"]) if pd.notna(r["numero_sequenziale"]) else "-"
                cifr_s = calcola_codice_cifrato(r["prezzo_acquisto"], r["annata"])
                chiave = f"N° {seq_s} | {cifr_s} | {r['codice_interno']} | {r['produttore']} — {r['nome_vino']} [{r['formato']}]"
                opzioni_lotti[chiave] = r

            scelta_l = st.selectbox("Seleziona la bottiglia/lotto da modificare", list(opzioni_lotti.keys()))
            lotto_sel = opzioni_lotti[scelta_l]
            lid = int(lotto_sel["lotto_id"])

            with st.form(f"edit_lotto_{lid}"):
                st.caption(f"Barcode: **{lotto_sel['codice_interno']}** · Codice Cifrato attuale: **{calcola_codice_cifrato(lotto_sel['prezzo_acquisto'], lotto_sel['annata'])}** · Giacenza: **{int(lotto_sel['quantita_attuale'])} bt.**")
                c0, c1, c2, c3, c4 = st.columns(5)
                val_seq = int(lotto_sel["numero_sequenziale"]) if pd.notna(lotto_sel["numero_sequenziale"]) else 1
                new_seq = c0.number_input("Numero Sequenziale", min_value=1, value=val_seq, step=1)
                new_annata = c1.text_input("Annata *", value=str(lotto_sel["annata"]))
                idx_fmt = FORMATI_LISTA.index(lotto_sel["formato"]) if lotto_sel["formato"] in FORMATI_LISTA else 2
                new_formato = c2.selectbox("Formato", FORMATI_LISTA, index=idx_fmt)
                val_alcol = float(lotto_sel["grado_alcolico"]) if pd.notna(lotto_sel["grado_alcolico"]) else 0.0
                new_alcol = c3.number_input("Grado Alcolico (% Vol.)", min_value=0.0, max_value=25.0, value=val_alcol, step=0.5)
                idx_fin = FINESTRE_BEVA.index(lotto_sel["finestra_beva"]) if lotto_sel["finestra_beva"] in FINESTRE_BEVA else 0
                new_finestra = c4.selectbox("Finestra di Beva", FINESTRE_BEVA, index=idx_fin)

                q1, q2, q3 = st.columns(3)
                new_qta = q1.number_input("Correggi Giacenza Attuale (bt.)", min_value=0, value=int(lotto_sel["quantita_attuale"]), step=1)
                new_prezzo = q2.number_input("Prezzo Acquisto Unitario (€)", min_value=0.0, value=float(lotto_sel["prezzo_acquisto"]), step=1.0)
                new_prov = q3.text_input("Provenienza / Fornitore", value=lotto_sel["provenienza"] or "")

                p1, p2, p3 = st.columns(3)
                new_stanza = p1.text_input("Stanza / Cantina", value=lotto_sel["stanza"] or "")
                new_scaffale = p2.text_input("Scaffale / Mobile", value=lotto_sel["scaffale"] or "")
                new_ripiano = p3.text_input("Ripiano / Cassetta", value=lotto_sel["ripiano"] or "")

                if st.form_submit_button("Salva Modifiche", type="primary"):
                    if not new_annata.strip():
                        st.error("L'annata è obbligatoria.")
                    else:
                        try:
                            supabase.table("lotti_cantina").update({
                                "numero_sequenziale": int(new_seq),
                                "annata": new_annata.strip(),
                                "formato": new_formato,
                                "grado_alcolico": float(new_alcol) if new_alcol > 0 else None,
                                "finestra_beva": new_finestra,
                                "quantita_attuale": int(new_qta),
                                "prezzo_acquisto": float(new_prezzo),
                                "provenienza": new_prov.strip() or None,
                                "stanza": new_stanza.strip() or "Cantina Principale",
                                "scaffale": new_scaffale.strip() or None,
                                "ripiano": new_ripiano.strip() or None,
                            }).eq("id", lid).execute()
                            st.success("Modifiche salvate correttamente.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Errore durante l'aggiornamento: {e}")

            with st.expander("Zona pericolosa — Elimina questa scheda"):
                st.warning("L'eliminazione rimuoverà definitivamente questa bottiglia e tutti i suoi movimenti storici.")
                conferma_del_l = st.checkbox("Confermo di voler eliminare definitivamente questa scheda", key=f"chk_del_l_{lid}")
                if st.button("Elimina Scheda", key=f"btn_del_l_{lid}", disabled=not conferma_del_l):
                    try:
                        supabase.table("movimenti").delete().eq("lotto_id", lid).execute()
                        supabase.table("lotti_cantina").delete().eq("id", lid).execute()
                        st.success("Scheda eliminata.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Impossibile eliminare la scheda: {e}")

    with tab_mod_et:
        df_et = carica_etichette()
        if df_et.empty:
            st.info("Nessuna etichetta registrata.")
        else:
            opzioni_et = {
                f"{r['produttore']} — {r['nome_vino']} ({r['tipologia']})": r
                for _, r in df_et.iterrows()
            }
            scelta_e = st.selectbox("Seleziona l'etichetta da modificare", list(opzioni_et.keys()))
            et_sel = opzioni_et[scelta_e]
            eid = int(et_sel["id"])

            with st.form(f"edit_et_{eid}"):
                c1, c2, c3 = st.columns([2, 1, 1])
                e_nome = c1.text_input("Nome del Vino *", value=et_sel["nome_vino"])
                idx_tip = TIPOLOGIE_LISTA.index(et_sel["tipologia"]) if et_sel["tipologia"] in TIPOLOGIE_LISTA else 0
                e_tip = c2.selectbox("Tipologia *", TIPOLOGIE_LISTA, index=idx_tip)
                e_denom = c3.text_input("Denominazione", value=et_sel["denominazione"])

                c4, c5 = st.columns([2, 1])
                e_vit = c4.text_input("Vitigni e percentuali", value=et_sel["vitigni"])
                e_ean = c5.text_input("Codice EAN Commerciale (puoi sparare col laser qui)", value=et_sel["codice_ean"])
                e_note = st.text_input("Note di vinificazione / affinamento", value=et_sel["note_vinificazione"])

                if st.form_submit_button("Salva Modifiche Etichetta", type="primary"):
                    if not e_nome.strip():
                        st.error("Il nome del vino è obbligatorio.")
                    else:
                        try:
                            supabase.table("etichette").update({
                                "nome_vino": e_nome.strip(),
                                "tipologia": e_tip,
                                "denominazione": e_denom.strip() or None,
                                "vitigni": e_vit.strip() or None,
                                "codice_ean": e_ean.strip() or None,
                                "note_vinificazione": e_note.strip() or None,
                            }).eq("id", eid).execute()
                            st.success("Etichetta aggiornata correttamente.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Errore durante l'aggiornamento: {e}")

            with st.expander("Zona pericolosa — Elimina questa etichetta"):
                st.caption("Nota: puoi eliminare un'etichetta solo se non ha più bottiglie/lotti collegati.")
                conferma_del_e = st.checkbox("Confermo di voler eliminare questa etichetta", key=f"chk_del_e_{eid}")
                if st.button("Elimina Etichetta", key=f"btn_del_e_{eid}", disabled=not conferma_del_e):
                    try:
                        supabase.table("etichette").delete().eq("id", eid).execute()
                        st.success("Etichetta eliminata.")
                        st.rerun()
                    except Exception:
                        st.error("Impossibile eliminare: esistono ancora bottiglie collegate a questo vino. Elimina prima le relative schede.")

    with tab_mod_prod:
        df_pr = carica_produttori()
        if df_pr.empty:
            st.info("Nessun produttore registrato.")
        else:
            opzioni_pr = {
                f"{r['nome']} ({r['regione'] or r['paese'] or 'n.d.'})": r
                for _, r in df_pr.iterrows()
            }
            scelta_p = st.selectbox("Seleziona il produttore da modificare", list(opzioni_pr.keys()))
            pr_sel = opzioni_pr[scelta_p]
            pid = int(pr_sel["id"])

            with st.form(f"edit_prod_{pid}"):
                pr_nome = st.text_input("Nome Produttore *", value=pr_sel["nome"])
                c1, c2, c3 = st.columns(3)
                pr_paese = c1.text_input("Paese", value=pr_sel["paese"] or "")
                pr_regione = c2.text_input("Regione / Zona", value=pr_sel["regione"] or "")
                pr_comune = c3.text_input("Comune", value=pr_sel["comune"] or "")
                fil_corrente = [f for f in (pr_sel["filosofia"] or []) if f in FILOSOFIE_LISTA]
                pr_fil = st.multiselect("Approccio produttivo", FILOSOFIE_LISTA, default=fil_corrente)
                pr_sito = st.text_input("Sito Web", value=pr_sel["sito_web"] or "")
                pr_note = st.text_area("Note sul produttore", value=pr_sel["note"] or "")

                if st.form_submit_button("Salva Modifiche Produttore", type="primary"):
                    if not pr_nome.strip():
                        st.error("Il nome del produttore è obbligatorio.")
                    else:
                        try:
                            supabase.table("produttori").update({
                                "nome": pr_nome.strip(),
                                "paese": pr_paese.strip() or "Italia",
                                "regione": pr_regione.strip() or None,
                                "comune": pr_comune.strip() or None,
                                "filosofia": pr_fil or None,
                                "sito_web": pr_sito.strip() or None,
                                "note": pr_note.strip() or None,
                            }).eq("id", pid).execute()
                            st.success("Produttore aggiornato correttamente.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Errore durante l'aggiornamento: {e}")

            with st.expander("Zona pericolosa — Elimina questo produttore"):
                st.caption("Nota: puoi eliminare un produttore solo se non ha più etichette collegate.")
                conferma_del_p = st.checkbox("Confermo di voler eliminare questo produttore", key=f"chk_del_p_{pid}")
                if st.button("Elimina Produttore", key=f"btn_del_p_{pid}", disabled=not conferma_del_p):
                    try:
                        supabase.table("produttori").delete().eq("id", pid).execute()
                        st.success("Produttore eliminato.")
                        st.rerun()
                    except Exception:
                        st.error("Impossibile eliminare: esistono ancora vini collegati a questo produttore.")

# ============================================================================
# 6. QUADERNO DEGUSTAZIONI
# ============================================================================
elif sezione == "Quaderno Degustazioni":
    st.subheader("Quaderno delle Degustazioni e Storico Movimenti (Ingresso / Uscita)")
    df_mov = carica_movimenti()
    if df_mov.empty:
        st.info("Nessun movimento o degustazione ancora registrato.")
    else:
        filtro_mov = st.radio(
            "Filtra movimenti",
            ["Tutti (Ingresso + Uscita)", "Solo Uscita (Stappate / Cessioni)", "Solo Ingresso (Carichi)"],
            horizontal=True,
        )
        if filtro_mov == "Solo Uscita (Stappate / Cessioni)":
            df_m_view = df_mov[df_mov["Tipo"].isin(["STAPPATA", "CESSIONE"])].reset_index(drop=True)
        elif filtro_mov == "Solo Ingresso (Carichi)":
            df_m_view = df_mov[df_mov["Tipo"] == "CARICO"].reset_index(drop=True)
        else:
            df_m_view = df_mov.reset_index(drop=True)

        cols_drop = [c for c in ["id", "lotto_id"] if c in df_m_view.columns]
        st.dataframe(
            df_m_view.drop(columns=cols_drop),
            use_container_width=True,
            hide_index=True,
        )

        st.divider()
        st.markdown("### ✏️ Apri e Modifica Movimento, Note o Scheda Vino")
        opzioni_mov = {"— Seleziona un movimento (ingresso o uscita) da aprire —": None}
        for idx_m, r_m in df_m_view.iterrows():
            seq_s = int(r_m["N° Seq."]) if pd.notna(r_m["N° Seq."]) else "-"
            lbl_m = f"{r_m['Data']} | {r_m['Tipo']} | N° {seq_s} | {r_m['Codice SFV']} | {r_m['Produttore']} — {r_m['Vino']} ({r_m['Annata']})"
            opzioni_mov[lbl_m] = idx_m

        scelta_mov = st.selectbox("Scegli la bottiglia / movimento", list(opzioni_mov.keys()), key="sel_quad_mod")
        if opzioni_mov[scelta_mov] is not None:
            row_deg = df_m_view.iloc[opzioni_mov[scelta_mov]]
            mid = int(row_deg["id"])
            lid_mov = int(row_deg["lotto_id"])

            tab_m_note, tab_m_scheda = st.tabs(["1. Modifica Movimento / Note Degustazione", "2. Apri / Modifica Scheda Bottiglia e Vino"])
            with tab_m_note:
                with st.form(f"edit_deg_{mid}"):
                    st.caption(f"Movimento: **{row_deg['Tipo']}** · {row_deg['Produttore']} — {row_deg['Vino']} ({row_deg['Annata']})")
                    d_init = date.fromisoformat(str(row_deg["Data"])) if row_deg["Data"] else date.today()
                    c1, c2, c3 = st.columns([1, 2, 1])
                    e_data = c1.date_input("Data", value=d_init)
                    e_occ = c2.text_input("Occasione / Compagnia / Nota carico", value=row_deg["Occasione"] or "")
                    v_init = int(row_deg["Valutazione"]) if pd.notna(row_deg["Valutazione"]) else 0
                    e_val = c3.number_input("Valutazione (50-100, 0 = nessuna)", min_value=0, max_value=100, value=v_init)
                    e_note = st.text_area("Note di degustazione / osservazioni", value=row_deg["Note"] or "")
                    if st.form_submit_button("Salva Movimento e Note", type="primary"):
                        aggiorna_movimento(mid, e_data, e_occ, e_val if e_val >= 50 else None, e_note)
                        st.success("Movimento e note aggiornati.")
                        st.rerun()

            with tab_m_scheda:
                if not df_cat.empty:
                    match_lot = df_cat[df_cat["lotto_id"] == lid_mov]
                    if not match_lot.empty:
                        mostra_scheda_modificabile(match_lot.iloc[0], f"quad_{mid}")
                    else:
                        st.info("Scheda bottiglia non più presente in archivio.")

# ============================================================================
# 7. ESPORTAZIONE & BACKUP
# ============================================================================
elif sezione == "Esportazione & Backup":
    st.subheader("Esportazione Dati e Backup")
    st.write("Scarica in qualsiasi momento una copia completa dell'archivio in formato Excel o CSV.")

    if not df_cat.empty:
        df_exp = df_cat.copy()
        df_exp["codice_cifrato"] = df_exp.apply(lambda r: calcola_codice_cifrato(r["prezzo_acquisto"], r["annata"]), axis=1)
        c1, c2 = st.columns(2)
        with c1:
            csv_data = df_exp.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="Scarica Catalogo Completo (CSV)",
                data=csv_data,
                file_name=f"SFV_Catalogo_{date.today().isoformat()}.csv",
                mime="text/csv",
                use_container_width=True,
            )
        with c2:
            excel_buffer = io.BytesIO()
            df_mov = carica_movimenti()
            with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
                df_exp.to_excel(writer, sheet_name="Catalogo_Cantina", index=False)
                if not df_mov.empty:
                    df_mov.to_excel(writer, sheet_name="Movimenti_Degustazioni", index=False)
            excel_buffer.seek(0)
            st.download_button(
                label="Scarica Archivio Completo Multi-Foglio (Excel .xlsx)",
                data=excel_buffer.getvalue(),
                file_name=f"SFV_Archivio_{date.today().isoformat()}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
    else:
        st.info("Nessun dato disponibile per l'esportazione.")
