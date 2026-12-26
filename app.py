"""
=============================================================================
PROYECTO   : Observatorio Automatizado Estación Magallanes
MÓDULO     : app.py (Centro de Operaciones, Ciencia Abierta y Telemetría)
VERSIÓN    : 28.0 (PLANIFICADOR NOCTURNO POR EQUIPO/MAGNITUD, GUÍA ASTROFOTOGRÁFICA, VENTANA SOLAR REAL Y R2 WEBP)
=============================================================================
"""

import streamlit as st
import streamlit.components.v1 as components
import os
import csv
import io
import json
import math
import re
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import plotly.graph_objects as go
from dotenv import load_dotenv

_BASE_DIR_REPO = Path(__file__).resolve().parent
load_dotenv(_BASE_DIR_REPO / ".env")
load_dotenv(_BASE_DIR_REPO.parent / ".env")

R2_PUBLIC_URL = (os.getenv("R2_PUBLIC_URL") or "https://media.estacionmagallanes.org").rstrip("/")

st.set_page_config(
    page_title="Estación Magallanes · Observatorio Automatizado",
    layout="wide",
    page_icon="🔭",
)

# =====================================================================
# ESTILO VISUAL INSTITUCIONAL + SELECTOR DINÁMICO DE TAMAÑO DE LETRA
# =====================================================================
if "cfg_fuente" not in st.session_state:
    st.session_state["cfg_fuente"] = "Normal"

ESCALA_FUENTE = {
    "Pequeña": {"html": "15px", "sidebar": "14px", "code": "13px", "metric": "1.55rem"},
    "Normal":  {"html": "18px", "sidebar": "16px", "code": "15.5px", "metric": "1.80rem"},
    "Grande":  {"html": "21px", "sidebar": "18px", "code": "18px", "metric": "2.00rem"},
}
_fs = ESCALA_FUENTE.get(st.session_state["cfg_fuente"], ESCALA_FUENTE["Normal"])

st.markdown(
    f"""
    <style>
    html {{
        font-size: {_fs['html']} !important;
    }}
    .stApp {{
        background-color: #090c12;
        color: #dbe4ee;
        font-size: 1rem;
    }}
    .stMarkdown p, .stMarkdown li {{
        font-size: 1rem !important;
        line-height: 1.55;
    }}
    section[data-testid="stSidebar"] {{
        background-color: #0d121b;
        border-right: 1px solid #1e293b;
        font-size: {_fs['sidebar']} !important;
    }}
    section[data-testid="stSidebar"] p,
    section[data-testid="stSidebar"] label {{
        font-size: {_fs['sidebar']} !important;
    }}
    div[data-testid="stCodeBlock"] pre,
    div[data-testid="stCodeBlock"] code,
    .stCode pre, .stCode code {{
        font-size: {_fs['code']} !important;
        line-height: 1.5 !important;
    }}
    h1, h2, h3, h4 {{
        color: #f1f5f9 !important;
        letter-spacing: -0.01em;
    }}
    div[data-testid="stMetric"] {{
        background: linear-gradient(180deg, #111827 0%, #0d1320 100%);
        border: 1px solid #1f2d42;
        border-radius: 10px;
        padding: 12px 14px;
    }}
    div[data-testid="stMetricLabel"] {{
        font-size: 0.92rem !important;
        color: #94a3b8 !important;
    }}
    div[data-testid="stMetricValue"] {{
        font-size: {_fs['metric']} !important;
        color: #f8fafc !important;
    }}
    .em-hero {{
        background: radial-gradient(circle at 12% 18%, rgba(0, 229, 255, 0.12), transparent 45%),
                    radial-gradient(circle at 88% 20%, rgba(255, 42, 157, 0.12), transparent 45%),
                    #0f1623;
        border: 1px solid #223047;
        border-radius: 12px;
        padding: 18px 22px;
        margin-bottom: 16px;
    }}
    .em-hero-top {{
        display: flex;
        flex-wrap: wrap;
        justify-content: space-between;
        align-items: center;
        gap: 12px;
    }}
    .em-hero-title {{
        font-size: 1.65rem;
        font-weight: 800;
        color: #f8fafc;
        margin: 0;
        line-height: 1.2;
    }}
    .em-hero-sub {{
        font-size: 1rem;
        color: #9fb0c7;
        margin: 6px 0 0 0;
        max-width: 820px;
        line-height: 1.48;
    }}
    .em-pills {{
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        align-items: center;
    }}
    .em-pill {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: #131c2c;
        border: 1px solid #263650;
        border-radius: 999px;
        padding: 5px 12px;
        font-size: 0.88rem;
        font-weight: 600;
        color: #e2e8f0;
    }}
    .em-pill-ok {{ border-color: rgba(34, 197, 94, 0.55); color: #86efac; }}
    .em-pill-err {{ border-color: rgba(239, 68, 68, 0.65); color: #fca5a5; }}
    .em-pill-vip {{ border-color: rgba(255, 42, 157, 0.65); color: #ff85c8; background: rgba(255, 42, 157, 0.12); }}
    .em-pill-warn {{ border-color: rgba(250, 204, 21, 0.55); color: #fde047; }}
    .em-pill-time {{
        border-color: rgba(0, 229, 255, 0.45);
        color: #7eeeff;
    }}
    .em-card {{
        background: #101724;
        border: 1px solid #223047;
        border-top: 3px solid #00e5ff;
        border-radius: 10px;
        padding: 14px 16px;
        min-height: 158px;
        margin-bottom: 10px;
    }}
    .em-card-magenta {{ border-top-color: #ff2a9d; }}
    .em-card-green {{ border-top-color: #22c55e; }}
    .em-card-kicker {{
        font-size: 0.8rem;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: #7eeeff;
        font-weight: 700;
        margin-bottom: 5px;
    }}
    .em-card-magenta .em-card-kicker {{ color: #ff7ec3; }}
    .em-card-green .em-card-kicker {{ color: #6ee7b7; }}
    .em-card-title {{
        font-size: 1.15rem;
        font-weight: 700;
        color: #ffffff;
        margin-bottom: 6px;
    }}
    .em-card-body {{
        font-size: 0.94rem;
        color: #cbd5e1;
        line-height: 1.48;
    }}
    .em-summary-box {{
        background: linear-gradient(90deg, rgba(0, 229, 255, 0.09) 0%, rgba(16, 23, 36, 0.96) 100%);
        border: 1px solid #1f3b52;
        border-left: 4px solid #00e5ff;
        border-radius: 10px;
        padding: 14px 18px;
        margin: 10px 0 14px 0;
        font-size: 1rem;
        line-height: 1.58;
        color: #e6f0fa;
    }}
    .em-summary-title {{
        font-size: 0.82rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        color: #67e8f9;
        margin-bottom: 4px;
    }}
    .em-ficha-panel {{
        background: #0f1623;
        border: 1px solid #223047;
        border-radius: 10px;
        padding: 15px 18px;
        height: 100%;
        margin-bottom: 12px;
    }}
    .em-ficha-panel h4 {{
        margin: 0 0 10px 0;
        font-size: 1rem !important;
        color: #7eeeff !important;
        border-bottom: 1px solid #1e2d44;
        padding-bottom: 6px;
    }}
    .em-kv-grid {{
        display: grid;
        grid-template-columns: minmax(135px, 42%) 1fr;
        gap: 6px 12px;
        font-size: 0.92rem;
        line-height: 1.42;
    }}
    .em-kv-k {{
        color: #94a3b8;
        font-weight: 600;
    }}
    .em-kv-v {{
        color: #f1f5f9;
        overflow-wrap: anywhere;
    }}
    .em-tag-row {{
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-top: 6px;
    }}
    .em-tag-em {{
        display: inline-block;
        padding: 3px 9px;
        border-radius: 6px;
        font-size: 0.84rem;
        font-weight: 600;
        background: rgba(255, 92, 92, 0.14);
        border: 1px solid rgba(255, 92, 92, 0.55);
        color: #ff9999;
    }}
    .em-tag-abs {{
        display: inline-block;
        padding: 3px 9px;
        border-radius: 6px;
        font-size: 0.84rem;
        font-weight: 600;
        background: rgba(245, 176, 65, 0.14);
        border: 1px solid rgba(245, 176, 65, 0.55);
        color: #fcd34d;
    }}
    .em-tag-exp {{
        display: inline-block;
        padding: 3px 9px;
        border-radius: 6px;
        font-size: 0.84rem;
        background: rgba(148, 163, 184, 0.10);
        border: 1px solid rgba(148, 163, 184, 0.32);
        color: #94a3b8;
    }}
    .em-pipeline {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
        gap: 12px;
        margin: 14px 0 20px 0;
    }}
    .em-stage {{
        background: #101724;
        border: 1px solid #24334b;
        border-radius: 10px;
        padding: 14px;
        position: relative;
    }}
    .em-stage-num {{
        display: inline-block;
        background: rgba(0, 229, 255, 0.14);
        color: #67e8f9;
        border: 1px solid rgba(0, 229, 255, 0.35);
        border-radius: 6px;
        font-size: 0.78rem;
        font-weight: 700;
        padding: 2px 8px;
        margin-bottom: 8px;
    }}
    .em-stage-title {{
        font-size: 1rem;
        font-weight: 700;
        color: #f8fafc;
        margin-bottom: 6px;
    }}
    .em-stage-desc {{
        font-size: 0.9rem;
        color: #9fb0c7;
        line-height: 1.45;
    }}
    .em-cat-card {{
        background: #101724;
        border: 1px solid #223047;
        border-radius: 10px;
        padding: 16px 18px;
        height: 100%;
    }}
    .em-cat-card h4 {{
        margin-top: 0;
        color: #7eeeff !important;
        border-bottom: 1px solid #1e2d44;
        padding-bottom: 8px;
        margin-bottom: 10px;
    }}
    .em-utc-box {{
        background: rgba(15, 23, 42, 0.85);
        border: 1px solid #263650;
        border-left: 3px solid #38bdf8;
        border-radius: 8px;
        padding: 12px 15px;
        margin-top: 10px;
        font-size: 0.92rem;
        line-height: 1.52;
        color: #cbd5e1;
    }}
    .em-capture-box {{
        background: linear-gradient(90deg, rgba(34, 197, 94, 0.08) 0%, rgba(15, 22, 35, 0.96) 100%);
        border: 1px solid #223047;
        border-left: 4px solid #22c55e;
        border-radius: 10px;
        padding: 14px 18px;
        margin: 10px 0 12px 0;
        font-size: 0.95rem;
        line-height: 1.55;
        color: #e2e8f0;
    }}
    .em-capture-box.warn {{
        background: linear-gradient(90deg, rgba(250, 204, 21, 0.08) 0%, rgba(15, 22, 35, 0.96) 100%);
        border-left-color: #eab308;
    }}
    .em-capture-box.deep {{
        background: linear-gradient(90deg, rgba(255, 42, 157, 0.09) 0%, rgba(15, 22, 35, 0.96) 100%);
        border-left-color: #ff2a9d;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

# =====================================================================
# CONSTANTES ASTROFÍSICAS, GEOGRÁFICAS Y CLASIFICACIÓN CANÓNICA ÚNICA
# =====================================================================
EPOCA_MJD = datetime(1858, 11, 17, tzinfo=timezone.utc)
LAT_PUNTA_ARENAS = -53.1500   # 53° 09' S
LON_PUNTA_ARENAS = -70.9000   # 70° 54' W
UTC_PUNTA_ARENAS = -3.0       # UTC-3 permanente en Magallanes
NOMBRE_OBS_DEFAULT = "Punta Arenas, Chile (Estación Magallanes)"
DEC_LIMITE_NORTE_PA = 90.0 + LAT_PUNTA_ARENAS  # +36.85°

HIPS_MELLINGER = "https://alasky.cds.unistra.fr/MellingerRGB"
HIPS_DSS2 = "https://alasky.cds.unistra.fr/DSS/DSSColor"
HIPS_2MASS = "https://alasky.cds.unistra.fr/2MASS/Color"
HIPS_LEGACY = "https://alasky.cds.unistra.fr/DESI-legacy-surveys/DR10/CDS_P_DESI-Legacy-Surveys_DR10_color"
HIPS_PANSTARRS = "https://alasky.cds.unistra.fr/Pan-STARRS/DR1/color-z-zg-g"

VISTAS = [
    "Centro de Operaciones",
    "Alertas y Expedientes",
    "Planificador Nocturno",
    "Bitácoras del Sistema",
    "Arquitectura y Ciencia Abierta",
]

VISTAS_CON_FILTROS = {
    "Centro de Operaciones",
    "Alertas y Expedientes",
    "Bitácoras del Sistema",
}

MODOS_TEMPORALES = ["Día específico", "Rango de fechas", "Todo el historial"]

# Fuente única de verdad para tarjetas, selectores y capas del mapa
DEFINICION_CATEGORIAS = {
    "SN_TNS": {
        "ui": "✅ Supernovas Confirmadas (TNS)",
        "mapa": "Confirmada TNS",
        "color": "#00FF00",
        "symbol": "star-diamond",
        "aladin_shape": "rhomb",
        "aladin_size": 13,
    },
    "CANDIDATA": {
        "ui": "🚨 Supernovas Candidatas (ZTF/LSST)",
        "mapa": "Candidata",
        "color": "#FF3333",
        "symbol": "cross",
        "aladin_shape": "plus",
        "aladin_size": 15,
    },
    "TDE": {
        "ui": "🌀 Agujeros Negros (TDE)",
        "mapa": "Agujero Negro (TDE)",
        "color": "#FFD700",
        "symbol": "x",
        "aladin_shape": "cross",
        "aladin_size": 15,
    },
    "NOVA": {
        "ui": "💥 Novas / Cataclísmicas",
        "mapa": "Nova / Cataclísmica",
        "color": "#00BFFF",
        "symbol": "star",
        "aladin_shape": "circle",
        "aladin_size": 10,
    },
    "BLAZAR": {
        "ui": "🚀 Blazares",
        "mapa": "Blazar (Chorro)",
        "color": "#FF00FF",
        "symbol": "triangle-down",
        "aladin_shape": "triangle",
        "aladin_size": 12,
    },
    "AGN": {
        "ui": "🕳️ AGN (Cuásar)",
        "mapa": "AGN (Cuásar)",
        "color": "#FF9900",
        "symbol": "triangle-up",
        "aladin_shape": "square",
        "aladin_size": 10,
    },
    "FLARE": {
        "ui": "🔥 Flares Estelares",
        "mapa": "Flare Estelar",
        "color": "#FF0055",
        "symbol": "hexagon",
        "aladin_shape": "rhomb",
        "aladin_size": 14,
    },
    "OTROS": {
        "ui": "⚠️ Otros / Revisar",
        "mapa": "Otros / Revisar",
        "color": "#94A3B8",
        "symbol": "circle-open",
        "aladin_shape": "circle",
        "aladin_size": 10,
    },
}

ORDEN_CAPAS_MAPA = [
    "SN_TNS",
    "CANDIDATA",
    "BLAZAR",
    "AGN",
    "TDE",
    "NOVA",
    "FLARE",
    "OTROS",
]

OPCIONES_TIPO = [
    "👁️ Todos los tipos",
    DEFINICION_CATEGORIAS["SN_TNS"]["ui"],
    DEFINICION_CATEGORIAS["CANDIDATA"]["ui"],
    DEFINICION_CATEGORIAS["TDE"]["ui"],
    DEFINICION_CATEGORIAS["NOVA"]["ui"],
    DEFINICION_CATEGORIAS["BLAZAR"]["ui"],
    DEFINICION_CATEGORIAS["AGN"]["ui"],
    DEFINICION_CATEGORIAS["FLARE"]["ui"],
]

OPCIONES_RED = [
    "🌐 Todas las redes",
    "TNS_GLOBAL",
    "LSST",
    "ZTF",
]


def clasificar_evento_canonico(ev):
    """
    Fuente única de verdad: asigna a cada evento exactamente una categoría
    canónica. Garantiza prioridad de TDE antes de Supernovas TNS y agrupa
    todos los eventos flare en FLARE (Opción A).
    """
    t = str(ev.get("tipo", "")).lower().strip()
    survey = str(ev.get("survey", "")).strip()

    if t == "tde":
        return "TDE"
    if t == "nova":
        return "NOVA"
    if t == "blazar":
        return "BLAZAR"
    if t == "agn":
        return "AGN"
    if t == "flare":
        return "FLARE"
    if t == "supernova" and survey == "TNS_GLOBAL":
        return "SN_TNS"
    if t == "supernova":
        return "CANDIDATA"
    return "OTROS"


# =====================================================================
# GEOMETRÍA ASTRONÓMICA, COORDENADAS J2000, EFEMÉRIDES SOLARES Y ALADIN
# =====================================================================
def azimut_a_cardinal(az_deg):
    direcciones = ["N", "NE", "E", "SE", "S", "SO", "O", "NO"]
    idx = int((az_deg + 22.5) // 45) % 8
    return direcciones[idx]


def formatear_utc_offset(offset_h):
    val = float(offset_h)
    signo = "+" if val >= 0 else "-"
    abs_min = int(round(abs(val) * 60))
    hh, mm = divmod(abs_min, 60)
    if mm == 0:
        return f"UTC{signo}{hh}"
    return f"UTC{signo}{hh}:{mm:02d}"


def formatear_coordenadas_j2000(ra_deg, dec_deg):
    """
    Convierte coordenadas ecuatoriales J2000 (ICRS) de grados decimales a
    formato sexagesimal estándar (HH:MM:SS.ss / ±DD:MM:SS.s) cuidando el
    acarreo exacto de redondeo en 60 segundos y 60 minutos.
    """
    ra = float(ra_deg) % 360.0
    dec = max(-90.0, min(90.0, float(dec_deg)))

    total_ra_cs = int(round((ra / 15.0) * 360000.0)) % (24 * 360000)
    ra_h, rem_ra = divmod(total_ra_cs, 360000)
    ra_m, ra_cs = divmod(rem_ra, 6000)
    ra_s = ra_cs / 100.0

    signo_dec = "+" if dec >= 0.0 else "-"
    total_dec_ds = min(int(round(abs(dec) * 36000.0)), 90 * 36000)
    dec_d, rem_dec = divmod(total_dec_ds, 36000)
    dec_m, dec_ds = divmod(rem_dec, 600)
    dec_s = dec_ds / 10.0

    ra_colon = f"{ra_h:02d}:{ra_m:02d}:{ra_s:05.2f}"
    dec_colon = f"{signo_dec}{dec_d:02d}:{dec_m:02d}:{dec_s:04.1f}"
    ra_unit = f"{ra_h:02d}h {ra_m:02d}m {ra_s:05.2f}s"
    dec_unit = f"{signo_dec}{dec_d:02d}° {dec_m:02d}' {dec_s:04.1f}\""

    return {
        "sexagesimal": f"{ra_colon} {dec_colon}",
        "sexagesimal_etiqueta": f"RA {ra_unit}  ·  Dec {dec_unit}",
        "decimal": f"{ra:.6f}, {dec:+.6f}",
        "ra_hms": ra_colon,
        "dec_dms": dec_colon,
    }


def _alt_az_ecuatorial(ra_deg, dec_deg, lat_deg, lon_deg, mjd):
    dias_j2000 = mjd - 51544.5
    gmst_deg = (280.46061837 + 360.98564736629 * dias_j2000) % 360.0
    lst_deg = (gmst_deg + lon_deg) % 360.0
    ha_deg = ((lst_deg - ra_deg + 180.0) % 360.0) - 180.0

    phi = math.radians(lat_deg)
    dec = math.radians(dec_deg)
    ha = math.radians(ha_deg)

    sin_h = math.sin(phi) * math.sin(dec) + math.cos(phi) * math.cos(dec) * math.cos(ha)
    sin_h = max(-1.0, min(1.0, sin_h))
    alt_deg = math.degrees(math.asin(sin_h))

    cos_h = math.cos(math.radians(alt_deg))
    if cos_h > 1e-6 and abs(math.cos(phi)) > 1e-6:
        cos_az = (math.sin(dec) - sin_h * math.sin(phi)) / (cos_h * math.cos(phi))
        cos_az = max(-1.0, min(1.0, cos_az))
        az_deg = math.degrees(math.acos(cos_az))
        if math.sin(ha) > 0:
            az_deg = 360.0 - az_deg
    else:
        az_deg = 0.0

    return alt_deg, az_deg, ha_deg


def _posicion_sol_ecuatorial(mjd):
    """
    Coordenadas ecuatoriales aparentes del Sol (RA, Dec en grados) con
    precisión aproximada de ~1 arcmin para cálculo de crepúsculos y noche.
    """
    n = mjd - 51544.5
    lon_media = (280.460 + 0.9856474 * n) % 360.0
    anom_media = math.radians((357.528 + 0.9856003 * n) % 360.0)
    lam = math.radians((lon_media + 1.915 * math.sin(anom_media) + 0.020 * math.sin(2.0 * anom_media)) % 360.0)
    eps = math.radians(23.439 - 0.0000004 * n)

    ra_sol = math.degrees(math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))) % 360.0
    sin_dec = max(-1.0, min(1.0, math.sin(eps) * math.sin(lam)))
    dec_sol = math.degrees(math.asin(sin_dec))
    return ra_sol, dec_sol


def _altura_sol(lat_deg, lon_deg, mjd):
    ra_s, dec_s = _posicion_sol_ecuatorial(mjd)
    alt_s, _, _ = _alt_az_ecuatorial(ra_s, dec_s, lat_deg, lon_deg, mjd)
    return alt_s


def _masa_aire_kasten_young(alt_deg):
    if alt_deg is None or alt_deg <= 2.0:
        return None
    denom = math.sin(math.radians(alt_deg)) + 0.50572 * ((alt_deg + 6.07995) ** -1.6364)
    return (1.0 / denom) if denom > 0 else None


@st.cache_data
def calcular_curva_galactica(b_deg, paso=2):
    """
    Proyecta una línea de latitud galáctica constante b (en grados) a coordenadas
    ecuatoriales J2000 (RA, Dec) usando trigonometría esférica pura.
    """
    ra_ngp = math.radians(192.85948)
    dec_ngp = math.radians(27.12825)
    l_ncp = math.radians(122.93192)
    b = math.radians(b_deg)

    ras, decs = [], []
    prev_ra = None
    for l_deg in range(0, 361, paso):
        l_rad = math.radians(l_deg)
        dl = l_ncp - l_rad
        sin_dec = math.sin(b) * math.sin(dec_ngp) + math.cos(b) * math.cos(dec_ngp) * math.cos(dl)
        sin_dec = max(-1.0, min(1.0, sin_dec))
        dec_deg = math.degrees(math.asin(sin_dec))

        y = math.cos(b) * math.sin(dl)
        x = math.sin(b) * math.cos(dec_ngp) - math.cos(b) * math.sin(dec_ngp) * math.cos(dl)
        ra_deg = (math.degrees(ra_ngp + math.atan2(y, x))) % 360.0

        if prev_ra is not None and abs(ra_deg - prev_ra) > 180.0:
            ras.append(None)
            decs.append(None)

        ras.append(round(ra_deg, 3))
        decs.append(round(dec_deg, 3))
        prev_ra = ra_deg

    return ras, decs


def calcular_observabilidad_magallanes(ra_deg, dec_deg, ahora_utc=None):
    """
    Calcula en tiempo real la geometría rápida de observación desde Punta Arenas
    (53° 09' S, 70° 54' W, UTC-3) para tablas y mapas generales.
    """
    if ahora_utc is None:
        ahora_utc = datetime.now(timezone.utc)
    ahora_local = (ahora_utc - timedelta(hours=3)).replace(tzinfo=None)
    mjd_ahora = (ahora_utc - EPOCA_MJD).total_seconds() / 86400.0

    alt_deg, az_deg, ha_deg = _alt_az_ecuatorial(ra_deg, dec_deg, LAT_PUNTA_ARENAS, LON_PUNTA_ARENAS, mjd_ahora)

    cardinal = azimut_a_cardinal(az_deg)
    sobre_horizonte = alt_deg > 0.0
    estado_alt = "Sobre horizonte" if sobre_horizonte else "Bajo horizonte"

    phi = math.radians(LAT_PUNTA_ARENAS)
    dec = math.radians(dec_deg)
    alt_max = 90.0 - abs(LAT_PUNTA_ARENAS - dec_deg)
    alt_min = math.degrees(math.asin(max(-1.0, min(1.0, -math.cos(phi + dec)))))

    es_observable = alt_max > 0.0
    es_circumpolar = es_observable and (alt_min > 0.0)
    masa_aire_num = None

    if not es_observable:
        condicion = "⛔ Inobservable"
        detalle_cond = "Solo hemisferio Norte"
        transito_str = "No visible"
        transito_detalle = "Bajo horizonte local"
        alt_max_str = f"{alt_max:.1f}°"
        masa_aire = "No culmina"
    else:
        if es_circumpolar:
            condicion = "♾️ Circumpolar"
            detalle_cond = "Visible todo el año"
        else:
            condicion = "🌓 Estacional"
            detalle_cond = "Sale y se pone"

        delta_ha_deg = (-ha_deg) % 360.0
        horas_solares = (delta_ha_deg / 15.0) / 1.00273790935
        dt_transito = ahora_local + timedelta(hours=horas_solares)
        prefijo_dia = "Hoy" if dt_transito.date() == ahora_local.date() else "Mañana"
        transito_str = f"{prefijo_dia} {dt_transito.strftime('%H:%M')}"

        if abs(dec_deg - LAT_PUNTA_ARENAS) < 0.5:
            dir_culm = "Cenit"
        elif dec_deg > LAT_PUNTA_ARENAS:
            dir_culm = "Norte"
        else:
            dir_culm = "Sur"

        transito_detalle = f"Hora local · Hacia el {dir_culm}"
        alt_max_str = f"{alt_max:.1f}°"
        if alt_max > 5.0:
            masa_aire_num = 1.0 / math.sin(math.radians(alt_max))
            masa_aire = f"Masa de aire X = {masa_aire_num:.2f}"
        else:
            masa_aire = "Muy baja (<5°)"

    return {
        "condicion": condicion,
        "detalle_cond": detalle_cond,
        "alt_actual_str": f"{alt_deg:+.1f}°",
        "alt_actual_num": alt_deg,
        "az_deg": az_deg,
        "cardinal": cardinal,
        "alt_actual_detalle": f"{estado_alt} · Az {az_deg:.0f}° ({cardinal})",
        "transito_str": transito_str,
        "transito_detalle": transito_detalle,
        "alt_max_str": alt_max_str,
        "alt_max_num": alt_max,
        "masa_aire": masa_aire,
        "masa_aire_num": masa_aire_num,
        "es_observable": es_observable,
        "es_circumpolar": es_circumpolar,
        "sobre_horizonte": sobre_horizonte,
    }


def calcular_ventana_nocturna_observador(lat_deg, lon_deg, utc_offset_h, ahora_utc=None):
    """
    Precalcula una sola vez por ubicación el perfil solar de las próximas 24 horas
    (pasos de 5 minutos) y los tiempos sidéreos locales (LST) de la ventana oscura.
    Permite evaluar cientos de objetos en el Planificador Nocturno en pocos milisegundos.
    """
    if ahora_utc is None:
        ahora_utc = datetime.now(timezone.utc)

    tz_delta = timedelta(hours=float(utc_offset_h))
    ahora_local = (ahora_utc + tz_delta).replace(tzinfo=None)
    mjd_ahora = (ahora_utc - EPOCA_MJD).total_seconds() / 86400.0
    paso_dias = 5.0 / 1440.0

    alturas_sol_24h = [_altura_sol(lat_deg, lon_deg, mjd_ahora + i * paso_dias) for i in range(289)]
    alt_sol_ahora = alturas_sol_24h[0]
    min_sol_24h = min(alturas_sol_24h)

    if min_sol_24h <= -18.0:
        umbral_sol = -18.0
        regimen_noche = "Noche astronómica (Sol ≤ -18°)"
        aviso_crepusculo = None
    elif min_sol_24h <= -12.0:
        umbral_sol = -12.0
        regimen_noche = "Oscuridad náutica (Sol ≤ -12°)"
        aviso_crepusculo = (
            f"En esta fecha y latitud el Sol desciende hasta {min_sol_24h:.1f}° (sin alcanzar -18° de noche astronómica estricta); "
            "puede apreciarse un leve resplandor crepuscular hacia el horizonte polar."
        )
    elif min_sol_24h <= -6.0:
        umbral_sol = -6.0
        regimen_noche = "Crepúsculo náutico claro (Sol ≤ -6°)"
        aviso_crepusculo = (
            f"Sin oscuridad profunda en esta fecha (mínimo solar {min_sol_24h:.1f}°); el fondo de cielo permanecerá parcialmente iluminado."
        )
    else:
        umbral_sol = None
        regimen_noche = "Día continuo / Sol de medianoche"
        aviso_crepusculo = "No existe ventana nocturna en las próximas 24 horas para esta latitud."

    ventana_noche_str = "Sin noche"
    ventana_noche_detalle = regimen_noche
    en_oscuridad_ahora = False
    pasos_oscuros = []

    if umbral_sol is not None:
        if alt_sol_ahora <= umbral_sol:
            en_oscuridad_ahora = True
            idx_ini = 0
            while idx_ini > -288 and _altura_sol(lat_deg, lon_deg, mjd_ahora + (idx_ini - 1) * paso_dias) <= umbral_sol:
                idx_ini -= 1
            idx_fin = 0
            while idx_fin < 288 and _altura_sol(lat_deg, lon_deg, mjd_ahora + (idx_fin + 1) * paso_dias) <= umbral_sol:
                idx_fin += 1
        else:
            idx_ini = next((i for i, h_s in enumerate(alturas_sol_24h) if h_s <= umbral_sol), None)
            idx_fin = idx_ini
            if idx_ini is not None:
                while (idx_fin - idx_ini) < 288 and _altura_sol(lat_deg, lon_deg, mjd_ahora + (idx_fin + 1) * paso_dias) <= umbral_sol:
                    idx_fin += 1

        if idx_ini is not None and idx_fin is not None:
            noche_continua = (idx_fin - idx_ini) >= 287
            dt_ini_loc = (ahora_utc + timedelta(minutes=5 * idx_ini) + tz_delta).replace(tzinfo=None)
            dt_fin_loc = (ahora_utc + timedelta(minutes=5 * idx_fin) + tz_delta).replace(tzinfo=None)
            dur_min = max(5, (idx_fin - idx_ini) * 5)
            dur_h, dur_m = divmod(dur_min, 60)

            if noche_continua:
                ventana_noche_str = "24 h (Continua)"
                ventana_noche_detalle = regimen_noche
            else:
                pref_noche = "En curso · " if en_oscuridad_ahora else ""
                ventana_noche_str = f"{dt_ini_loc.strftime('%H:%M')} – {dt_fin_loc.strftime('%H:%M')}"
                ventana_noche_detalle = f"{pref_noche}{dur_h}h {dur_m:02d}m · {regimen_noche.split('(')[0].strip()}"

            idx_eval_desde = max(0, idx_ini) if en_oscuridad_ahora else idx_ini
            for k in range(idx_eval_desde, idx_fin + 1):
                mjd_k = mjd_ahora + k * paso_dias
                dias_j2000_k = mjd_k - 51544.5
                gmst_k = (280.46061837 + 360.98564736629 * dias_j2000_k) % 360.0
                lst_k = (gmst_k + lon_deg) % 360.0
                dt_loc_k = (ahora_utc + timedelta(minutes=5 * k) + tz_delta).replace(tzinfo=None)
                pasos_oscuros.append((k, mjd_k, lst_k, dt_loc_k))

    phi_rad = math.radians(lat_deg)
    return {
        "ahora_utc": ahora_utc,
        "ahora_local": ahora_local,
        "hora_local_obs": ahora_local.strftime("%H:%M"),
        "mjd_ahora": mjd_ahora,
        "tz_delta": tz_delta,
        "lat_deg": float(lat_deg),
        "lon_deg": float(lon_deg),
        "sin_phi": math.sin(phi_rad),
        "cos_phi": math.cos(phi_rad),
        "umbral_sol": umbral_sol,
        "regimen_noche": regimen_noche,
        "aviso_crepusculo": aviso_crepusculo,
        "ventana_noche_str": ventana_noche_str,
        "ventana_noche_detalle": ventana_noche_detalle,
        "en_oscuridad_ahora": en_oscuridad_ahora,
        "pasos_oscuros": pasos_oscuros,
    }


def evaluar_objeto_en_ventana_oscura(ra_deg, dec_deg, ventana_obs, incluir_traza=False):
    """
    Evalúa rápidamente la trayectoria nocturna de un objeto usando los pasos
    sidéreos precalculados en `ventana_obs`.
    """
    lat_deg = ventana_obs["lat_deg"]
    sin_phi = ventana_obs["sin_phi"]
    cos_phi = ventana_obs["cos_phi"]
    dec_rad = math.radians(dec_deg)
    sin_dec = math.sin(dec_rad)
    cos_dec = math.cos(dec_rad)

    alt_max_teorica = 90.0 - abs(lat_deg - dec_deg)
    es_observable = alt_max_teorica > 0.0
    pasos = ventana_obs["pasos_oscuros"]

    if not pasos or not es_observable:
        return {
            "alt_oscura_max": None,
            "az_mejor": None,
            "card_mejor": None,
            "dt_mejor_loc": None,
            "k_mejor": None,
            "masa_aire_oscura": None,
            "minutos_utiles_20": 0,
            "mejor_oscura_str": "Inobservable" if not es_observable else "No disponible",
            "mejor_oscura_detalle": "Nunca supera el horizonte local" if not es_observable else "Sin oscuridad útil",
            "traza_tiempos": [],
            "traza_alturas": [],
        }

    mejor_h = -999.0
    mejor_lst = 0.0
    mejor_dt = None
    mejor_k = 0
    minutos_utiles_20 = 0
    traza_t = []
    traza_h = []

    for k, _, lst_k, dt_loc_k in pasos:
        ha_deg = ((lst_k - ra_deg + 180.0) % 360.0) - 180.0
        ha_rad = math.radians(ha_deg)
        sin_h = max(-1.0, min(1.0, sin_phi * sin_dec + cos_phi * cos_dec * math.cos(ha_rad)))
        h_deg = math.degrees(math.asin(sin_h))
        if h_deg >= 20.0:
            minutos_utiles_20 += 5
        if h_deg > mejor_h:
            mejor_h = h_deg
            mejor_lst = lst_k
            mejor_dt = dt_loc_k
            mejor_k = k
        if incluir_traza:
            traza_t.append(dt_loc_k.strftime("%Y-%m-%d %H:%M"))
            traza_h.append(round(h_deg, 2))

    # Azimut solo en el instante de máxima altura nocturna
    ha_best_rad = math.radians(((mejor_lst - ra_deg + 180.0) % 360.0) - 180.0)
    sin_h_best = math.sin(math.radians(mejor_h))
    cos_h_best = math.cos(math.radians(mejor_h))
    if cos_h_best > 1e-6 and abs(cos_phi) > 1e-6:
        cos_az = max(-1.0, min(1.0, (sin_dec - sin_h_best * sin_phi) / (cos_h_best * cos_phi)))
        az_mejor = math.degrees(math.acos(cos_az))
        if math.sin(ha_best_rad) > 0:
            az_mejor = 360.0 - az_mejor
    else:
        az_mejor = 0.0

    card_mejor = azimut_a_cardinal(az_mejor)
    masa_aire_oscura = _masa_aire_kasten_young(mejor_h)

    if mejor_h <= 0.0:
        mejor_oscura_str = "Bajo horizonte"
        mejor_oscura_detalle = f"Máx. nocturna {mejor_h:+.1f}° (inaccesible esta noche)"
    else:
        mejor_oscura_str = f"{mejor_h:.1f}° ({mejor_dt.strftime('%H:%M')})"
        txt_x = f"X = {masa_aire_oscura:.2f}" if masa_aire_oscura is not None else "Horizonte muy bajo"
        mejor_oscura_detalle = f"Az {az_mejor:.0f}° ({card_mejor}) · {txt_x}"

    return {
        "alt_oscura_max": mejor_h,
        "az_mejor": az_mejor,
        "card_mejor": card_mejor,
        "dt_mejor_loc": mejor_dt,
        "k_mejor": mejor_k,
        "masa_aire_oscura": masa_aire_oscura,
        "minutos_utiles_20": minutos_utiles_20,
        "mejor_oscura_str": mejor_oscura_str,
        "mejor_oscura_detalle": mejor_oscura_detalle,
        "traza_tiempos": traza_t,
        "traza_alturas": traza_h,
    }


def calcular_observabilidad_completa(ra_deg, dec_deg, lat_deg, lon_deg, utc_offset_h, ahora_utc=None, ventana_obs=None):
    """
    Calcula efemérides completas para cualquier ubicación terrestre (Lat, Lon, UTC),
    incluyendo ventana real de oscuridad nocturna (posición del Sol), altura máxima
    durante la noche y verificación de culminaciones diurnas.
    """
    if ventana_obs is None:
        ventana_obs = calcular_ventana_nocturna_observador(lat_deg, lon_deg, utc_offset_h, ahora_utc=ahora_utc)

    ahora_utc = ventana_obs["ahora_utc"]
    ahora_local = ventana_obs["ahora_local"]
    tz_delta = ventana_obs["tz_delta"]
    mjd_ahora = ventana_obs["mjd_ahora"]

    alt_deg, az_deg, ha_deg = _alt_az_ecuatorial(ra_deg, dec_deg, lat_deg, lon_deg, mjd_ahora)
    cardinal = azimut_a_cardinal(az_deg)
    sobre_horizonte = alt_deg > 0.0
    estado_alt = "Sobre horizonte" if sobre_horizonte else "Bajo horizonte"

    phi = math.radians(lat_deg)
    dec = math.radians(dec_deg)
    alt_max = 90.0 - abs(lat_deg - dec_deg)
    alt_min = math.degrees(math.asin(max(-1.0, min(1.0, -math.cos(phi + dec)))))

    es_observable = alt_max > 0.0
    es_circumpolar = es_observable and (alt_min > 0.0)
    culmina_de_dia = False

    if not es_observable:
        condicion = "⛔ Inobservable"
        if lat_deg < 0 and dec_deg > 0:
            detalle_cond = "Bajo horizonte (cielo boreal)"
        elif lat_deg > 0 and dec_deg < 0:
            detalle_cond = "Bajo horizonte (cielo austral)"
        else:
            detalle_cond = "Bajo horizonte local"
        transito_str = "No visible"
        transito_detalle = "No supera el horizonte"
        alt_max_str = f"{alt_max:.1f}°"
    else:
        if es_circumpolar:
            condicion = "♾️ Circumpolar"
            detalle_cond = "Sobre horizonte todo el año"
        else:
            condicion = "🌓 Estacional"
            detalle_cond = "Sale y se pone"

        delta_ha_deg = (-ha_deg) % 360.0
        horas_solares = (delta_ha_deg / 15.0) / 1.00273790935
        dt_transito_utc = ahora_utc + timedelta(hours=horas_solares)
        dt_transito_loc = (dt_transito_utc + tz_delta).replace(tzinfo=None)
        mjd_transito = mjd_ahora + (horas_solares / 24.0)
        alt_sol_transito = _altura_sol(lat_deg, lon_deg, mjd_transito)
        culmina_de_dia = alt_sol_transito > -6.0

        prefijo_dia = "Hoy" if dt_transito_loc.date() == ahora_local.date() else "Mañana"
        transito_str = f"{prefijo_dia} {dt_transito_loc.strftime('%H:%M')}"

        if abs(dec_deg - lat_deg) < 0.5:
            dir_culm = "Cenit"
        elif dec_deg > lat_deg:
            dir_culm = "Norte"
        else:
            dir_culm = "Sur"

        estado_luz_culm = "☀️ Con luz diurna" if culmina_de_dia else "🌙 Cielo oscuro"
        transito_detalle = f"{estado_luz_culm} · Máx. {alt_max:.1f}° ({dir_culm})"
        alt_max_str = f"{alt_max:.1f}°"

    eval_noche = evaluar_objeto_en_ventana_oscura(ra_deg, dec_deg, ventana_obs, incluir_traza=False)

    return {
        "condicion": condicion,
        "detalle_cond": detalle_cond,
        "alt_actual_str": f"{alt_deg:+.1f}°",
        "alt_actual_num": alt_deg,
        "az_deg": az_deg,
        "cardinal": cardinal,
        "alt_actual_detalle": f"{estado_alt} · Az {az_deg:.0f}° ({cardinal})",
        "transito_str": transito_str,
        "transito_detalle": transito_detalle,
        "culmina_de_dia": culmina_de_dia,
        "alt_max_str": alt_max_str,
        "alt_max_num": alt_max,
        "ventana_noche_str": ventana_obs["ventana_noche_str"],
        "ventana_noche_detalle": ventana_obs["ventana_noche_detalle"],
        "regimen_noche": ventana_obs["regimen_noche"],
        "aviso_crepusculo": ventana_obs["aviso_crepusculo"],
        "mejor_oscura_str": eval_noche["mejor_oscura_str"],
        "mejor_oscura_detalle": eval_noche["mejor_oscura_detalle"],
        "alt_oscura_max": eval_noche["alt_oscura_max"],
        "masa_aire_oscura": eval_noche["masa_aire_oscura"],
        "minutos_utiles_20": eval_noche["minutos_utiles_20"],
        "es_observable": es_observable,
        "es_circumpolar": es_circumpolar,
        "sobre_horizonte": sobre_horizonte,
        "hora_local_obs": ventana_obs["hora_local_obs"],
    }


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_localidades_mundo(consulta):
    """
    Geocodifica cualquier ciudad o localidad usando el servicio abierto de
    Open-Meteo (sin llave de API) y calcula su huso UTC vigente hoy mediante zoneinfo.
    """
    q = str(consulta or "").strip()
    if len(q) < 2:
        return []

    url = (
        "https://geocoding-api.open-meteo.com/v1/search?"
        f"name={urllib.parse.quote(q)}&count=6&language=es&format=json"
    )
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "EstacionMagallanes/28.0 (https://www.estacionmagallanes.org)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []

    resultados = []
    ahora_utc = datetime.now(timezone.utc)
    for item in data.get("results") or []:
        lat = item.get("latitude")
        lon = item.get("longitude")
        if lat is None or lon is None:
            continue

        tz_name = item.get("timezone") or ""
        utc_h = round(float(lon) / 15.0)
        if tz_name:
            try:
                off = ZoneInfo(tz_name).utcoffset(ahora_utc)
                if off is not None:
                    utc_h = round((off.total_seconds() / 3600.0) * 2.0) / 2.0
            except Exception:
                pass

        partes_nom = [p for p in [item.get("name"), item.get("admin1"), item.get("country")] if p]
        nombre_legible = ", ".join(dict.fromkeys(partes_nom))
        resultados.append(
            {
                "nombre": nombre_legible,
                "lat": round(float(lat), 4),
                "lon": round(float(lon), 4),
                "utc": float(utc_h),
                "tz": tz_name,
            }
        )
    return resultados


def clasificar_nivel_instrumental(mag_val):
    """
    Fuente única para clasificar el requerimiento instrumental según magnitud pico/actual.
    """
    if not isinstance(mag_val, (int, float)):
        return {
            "nivel_num": 0,
            "etiqueta_tabla": "🔎 Verificar en TNS",
            "nivel_titulo": "Referencia fotométrica pendiente de verificación externa",
            "clase_box": "em-capture-box warn",
            "equipo": (
                "Este expediente proviene de un reporte sin curva fotométrica asociada en ALeRCE. "
                "Se recomienda consultar la magnitud de descubrimiento en el enlace oficial de TNS antes de planificar el tiempo de exposición."
            ),
        }

    m = float(mag_val)
    if m <= 14.5:
        return {
            "nivel_num": 1,
            "etiqueta_tabla": "🔭 Nivel 1 (50–80 mm)",
            "nivel_titulo": "Nivel 1 · Alcance amplio (equipos compactos y teleobjetivos)",
            "clase_box": "em-capture-box",
            "equipo": (
                "Suele ser abordable con refractores pequeños (60–80 mm), teleobjetivos luminosos o telescopios "
                "inteligentes compactos (50 mm) apilando entre 5 y 15 minutos totales."
            ),
        }
    if m <= 17.5:
        return {
            "nivel_num": 2,
            "etiqueta_tabla": "📷 Nivel 2 (80–150 mm)",
            "nivel_titulo": "Nivel 2 · Seguimiento aficionado intermedio (80–150 mm)",
            "clase_box": "em-capture-box",
            "equipo": (
                "Suele capturarse con telescopios de 80–150 mm y cámara CMOS astronómica dedicada "
                "(o equipos inteligentes compactos con integraciones de 25–45 minutos bajo cielo oscuro)."
            ),
        }
    if m <= 19.5:
        return {
            "nivel_num": 3,
            "etiqueta_tabla": "🌌 Nivel 3 (150–280 mm)",
            "nivel_titulo": "Nivel 3 · Astrofotografía profunda (150–280 mm con guiado)",
            "clase_box": "em-capture-box warn",
            "equipo": (
                "Suele requerir aperturas de 150–280 mm sobre montura ecuatorial con autoguiado, cámara CMOS/CCD "
                "refrigerada y apilado prolongado (45–90+ minutos) bajo cielo con baja contaminación lumínica."
            ),
        }
    return {
        "nivel_num": 4,
        "etiqueta_tabla": "🏛️ Nivel 4 (≥ 300 mm)",
        "nivel_titulo": "Nivel 4 · Límite profundo / Nivel observatorio (≥ 300 mm)",
        "clase_box": "em-capture-box deep",
        "equipo": (
            "Fuente muy débil para equipos aficionados convencionales; habitualmente exige aberturas de 300–400 mm "
            "o superiores bajo cielo oscuro profesional (rango típico de alertas profundas de Vera C. Rubin / LSST)."
        ),
    }


def evaluar_alcance_instrumental(ev, ficha, obs_comp):
    """
    Traduce los parámetros fotométricos y geométricos del expediente en una
    orientación práctica de equipamiento y tiempo de integración para quien
    desee fotografiar el campo y hacer seguimiento del fenómeno.
    """
    cin = ficha.get("cinetica") or {}
    fechas = ficha.get("fechas") or {}

    mag_pico = cin.get("mag_pico")
    banda = cin.get("banda_evaluada")
    n_det = cin.get("n_detecciones_reales")
    dec_rapido = bool(cin.get("decaimiento_rapido_detectado"))
    mjd_fot = fechas.get("mjd_ultima_fotometria")
    desc_utc = fechas.get("descubrimiento_utc")

    mjd_hoy = (datetime.now(timezone.utc) - EPOCA_MJD).total_seconds() / 86400.0
    dias_sin_fot = None
    if isinstance(mjd_fot, (int, float)):
        dias_sin_fot = max(0.0, mjd_hoy - float(mjd_fot))

    dias_desde_desc = None
    if desc_utc:
        m_f = re.search(r"(\d{4}-\d{2}-\d{2})", str(desc_utc))
        if m_f:
            try:
                dt_d = datetime.strptime(m_f.group(1), "%Y-%m-%d").date()
                dias_desde_desc = max(0, (datetime.now(timezone.utc).date() - dt_d).days)
            except Exception:
                pass

    info_niv = clasificar_nivel_instrumental(mag_pico)
    clase_box = info_niv["clase_box"]
    nivel = info_niv["nivel_titulo"]
    equipo = info_niv["equipo"]
    notas = []

    if isinstance(mag_pico, (int, float)):
        m_val = float(mag_pico)
        banda_txt = f" (banda {banda})" if banda else " (AB)"
        ref_mag = f"Magnitud pico registrada: <strong>{m_val:.2f} mag{banda_txt}</strong>"

        if n_det == 1:
            notas.append(
                "Detección temprana única: si corresponde a la fase inicial de ascenso de una explosión, el objeto podría ganar brillo en los próximos días."
            )
        elif dec_rapido or (dias_sin_fot is not None and dias_sin_fot > 14) or (dias_desde_desc is not None and dias_desde_desc > 25):
            detalle_t = []
            if dias_desde_desc is not None and dias_desde_desc > 25:
                detalle_t.append(f"descubierto hace ~{dias_desde_desc} días")
            if dias_sin_fot is not None:
                detalle_t.append(f"última fotometría hace {dias_sin_fot:.1f} días")
            suf_t = f" ({', '.join(detalle_t)})" if detalle_t else ""
            notas.append(
                f"Evolución temporal{suf_t}: la cifra indicada corresponde al pico histórico de brillo, por lo que actualmente es probable que el objeto se encuentre más débil."
            )
    else:
        ref_mag = "Magnitud fotométrica directa: <strong>No registrada en ficha local</strong>"

    if obs_comp is not None:
        h_noche = obs_comp.get("alt_oscura_max")
        if not obs_comp["es_observable"]:
            clase_box = "em-capture-box deep"
            notas.append("Geometría local: desde la latitud seleccionada este objeto permanece siempre bajo el horizonte.")
        elif h_noche is None or h_noche <= 5.0:
            clase_box = "em-capture-box warn"
            notas.append(
                "Geometría de esta noche: el objeto transita durante horas diurnas o no supera 5° de altura con cielo oscuro en las próximas 24 horas."
            )
        elif h_noche < 20.0:
            notas.append(
                f"Extinción atmosférica alta: su altura nocturna máxima hoy es baja ({h_noche:.1f}°), lo que exige horizonte despejado y mayor tiempo de integración."
            )
        else:
            min_20 = obs_comp.get("minutos_utiles_20", 0)
            if min_20 >= 30:
                h_u, m_u = divmod(min_20, 60)
                t_util = f"{h_u}h {m_u:02d}m" if h_u > 0 else f"{m_u} min"
                notas.append(
                    f"Ventana útil de captura (altura ≥ 20° en oscuridad): aproximadamente <strong>{t_util}</strong> durante la próxima noche."
                )

    return {
        "clase_box": clase_box,
        "nivel": nivel,
        "ref_mag": ref_mag,
        "equipo": equipo,
        "notas": notas,
    }


def renderizar_mapa_universo_aladin(capas_aladin, altura_px=640):
    """
    Mapa interactivo de todo el cielo en Aladin Lite v3 con URLs HiPS directas,
    leyenda interactiva por categoría y ficha flotante en modo oscuro.
    """
    capas_json = json.dumps(capas_aladin, ensure_ascii=False).replace("</", "<\\/")
    altura_mapa = altura_px - 96

    plantilla_html = """
    <!DOCTYPE html>
    <html lang="es">
    <head>
      <meta charset="utf-8" />
      <style>
        * { box-sizing: border-box; }
        html, body {
          margin: 0;
          padding: 0;
          background-color: #090c12;
          color: #dbe4ee;
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
          overflow: hidden;
        }
        .aladin-popup-container {
          display: none !important;
        }
        .toolbar {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
          align-items: center;
          padding: 8px 10px;
          background: #101724;
          border: 1px solid #223047;
          border-bottom: none;
          border-radius: 10px 10px 0 0;
        }
        .sep {
          width: 1px;
          height: 18px;
          background: #24334b;
          margin: 0 3px;
        }
        .btn {
          background: #162033;
          color: #dbe4ee;
          border: 1px solid #263650;
          border-radius: 6px;
          padding: 4px 10px;
          font-size: 12.5px;
          cursor: pointer;
          transition: all 0.15s ease;
        }
        .btn:hover:not(:disabled) {
          background: #22314a;
          color: #ffffff;
        }
        .btn.active {
          background: #0b4a6f;
          border-color: #00e5ff;
          color: #ffffff;
          font-weight: 600;
        }
        .hint-toolbar {
          margin-left: auto;
          font-size: 12px;
          color: #94a3b8;
        }
        .legend-bar {
          display: flex;
          flex-wrap: wrap;
          gap: 8px 14px;
          align-items: center;
          padding: 7px 12px;
          background: #0d131f;
          border-left: 1px solid #223047;
          border-right: 1px solid #223047;
          font-size: 12.5px;
          color: #dbe4ee;
        }
        .legend-item {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          cursor: pointer;
          user-select: none;
          padding: 2px 6px;
          border-radius: 5px;
          border: 1px solid transparent;
          transition: opacity 0.15s ease, background 0.15s ease;
        }
        .legend-item:hover {
          background: #172234;
          border-color: #263650;
        }
        .legend-item.hidden-layer {
          opacity: 0.35;
          text-decoration: line-through;
        }
        .legend-svg {
          display: inline-block;
          vertical-align: middle;
          flex-shrink: 0;
        }
        .map-wrapper {
          position: relative;
          width: 100%;
          height: __ALTURA_DIV__px;
        }
        #aladin-allsky {
          width: 100%;
          height: 100%;
          border: 1px solid #223047;
          border-radius: 0 0 10px 10px;
          background: #000000;
        }
        .info-card {
          display: none;
          position: absolute;
          bottom: 40px;
          left: 14px;
          z-index: 30;
          width: 370px;
          max-width: calc(100% - 28px);
          background: rgba(13, 19, 31, 0.96);
          border: 1px solid #263650;
          border-left: 4px solid #00e5ff;
          border-radius: 10px;
          box-shadow: 0 10px 28px rgba(0, 0, 0, 0.78);
          padding: 13px 15px;
          color: #e6edf3;
          backdrop-filter: blur(6px);
        }
        .info-card.visible {
          display: block;
        }
        .card-header {
          display: flex;
          align-items: center;
          gap: 8px;
          padding-bottom: 8px;
          margin-bottom: 8px;
          border-bottom: 1px solid #223047;
        }
        .card-title {
          font-size: 15px;
          font-weight: 700;
          color: #ffffff;
          word-break: break-word;
        }
        .card-badge {
          font-size: 11px;
          font-weight: 600;
          padding: 2px 8px;
          border-radius: 999px;
          background: #162033;
          border: 1px solid #334663;
          color: #cbd5e1;
          white-space: nowrap;
        }
        .card-close {
          margin-left: auto;
          background: transparent;
          border: none;
          color: #94a3b8;
          font-size: 16px;
          line-height: 1;
          cursor: pointer;
          padding: 2px 6px;
          border-radius: 4px;
        }
        .card-close:hover {
          background: #1f2d42;
          color: #ffffff;
        }
        .card-grid {
          display: grid;
          grid-template-columns: 98px 1fr;
          gap: 5px 10px;
          font-size: 12.8px;
          line-height: 1.4;
        }
        .card-label {
          color: #94a3b8;
          font-weight: 600;
        }
        .card-val {
          color: #f1f5f9;
          overflow-wrap: anywhere;
        }
        .card-val.escudo {
          color: #ff6b6b;
          font-weight: 600;
        }
        .card-actions {
          display: flex;
          gap: 8px;
          margin-top: 11px;
          padding-top: 9px;
          border-top: 1px solid #223047;
        }
        .btn-card-primary {
          flex: 1;
          background: #0d3a4d;
          border: 1px solid #00e5ff;
          color: #d8faff;
          border-radius: 6px;
          padding: 6px 10px;
          font-size: 12.5px;
          font-weight: 600;
          cursor: pointer;
        }
        .btn-card-primary:hover {
          background: #12526d;
          color: #ffffff;
        }
        .btn-card-sec {
          background: #162033;
          border: 1px solid #263650;
          color: #cbd5e1;
          border-radius: 6px;
          padding: 6px 10px;
          font-size: 12.5px;
          cursor: pointer;
        }
        .btn-card-sec:hover {
          background: #22314a;
          color: #ffffff;
        }
      </style>
    </head>
    <body>
      <div class="toolbar">
        <button class="btn btn-survey active" id="btn-mel" title="Panorama óptico real de toda la Vía Láctea" onclick="cambiarSurvey('__HIPS_MELLINGER__', 'btn-mel')">Vía Láctea (Mellinger)</button>
        <button class="btn btn-survey" id="btn-dss2" title="Cielo profundo óptico (ideal al acercar zoom)" onclick="cambiarSurvey('__HIPS_DSS2__', 'btn-dss2')">DSS2 Color</button>
        <button class="btn btn-survey" id="btn-2mass" title="Estructura infrarroja del disco galáctico" onclick="cambiarSurvey('__HIPS_2MASS__', 'btn-2mass')">2MASS IR</button>
        <span class="sep"></span>
        <button class="btn btn-proj active" id="btn-ait" title="Proyección elíptica de cielo completo" onclick="cambiarProyeccion('AIT', 360, 'btn-ait')">🌌 Aitoff</button>
        <button class="btn btn-proj" id="btn-sin" title="Globo celeste 3D interactivo" onclick="cambiarProyeccion('SIN', 180, 'btn-sin')">🌐 Esfera 3D</button>
        <span class="sep"></span>
        <button class="btn btn-frame active" id="btn-icrs" title="Coordenadas Ecuatoriales (RA/Dec)" onclick="cambiarMarco('ICRS', 'btn-icrs')">Ecuatorial</button>
        <button class="btn btn-frame" id="btn-gal" title="Coordenadas Galácticas (Vía Láctea horizontal)" onclick="cambiarMarco('galactic', 'btn-gal')">Galáctico</button>
        <button class="btn" title="Restaurar vista de cielo completo" onclick="vistaCompleta()">🔄 Cielo Completo</button>
        <span class="hint-toolbar">Clic en un marcador para ver su ficha · clic en la leyenda para filtrar</span>
      </div>
      <div class="legend-bar" id="legend-bar"></div>
      <div class="map-wrapper">
        <div id="aladin-allsky"></div>
        <div class="info-card" id="info-card">
          <div class="card-header">
            <span id="card-icon"></span>
            <span class="card-title" id="card-title"></span>
            <span class="card-badge" id="card-survey"></span>
            <button class="card-close" title="Cerrar ficha" onclick="cerrarFicha()">✕</button>
          </div>
          <div class="card-grid" id="card-grid"></div>
          <div class="card-actions">
            <button class="btn-card-primary" onclick="acercarSeleccionado()">🎯 Acercar en DSS2 (7')</button>
            <button class="btn-card-sec" onclick="vistaCompleta()">🌌 Volver</button>
          </div>
        </div>
      </div>

      <script src="https://aladin.cds.unistra.fr/AladinLite/api/v3/latest/aladin.js" charset="utf-8"></script>
      <script>
        const capasData = __CAPAS_JSON__;
        const URL_MELLINGER = '__HIPS_MELLINGER__';
        const URL_DSS2 = '__HIPS_DSS2__';
        let aladinAllSky = null;
        let ultimoObjeto = null;
        const catalogosPorNombre = {};

        function escapeHtml(txt) {
          return String(txt || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
        }

        function crearIconoSvg(shape, color, sizePx) {
          const s = sizePx || 14;
          let figura = '';
          if (shape === 'rhomb') {
            figura = '<polygon points="8,1.5 14.5,8 8,14.5 1.5,8" fill="none" stroke="' + color + '" stroke-width="2"/>';
          } else if (shape === 'plus') {
            figura = '<line x1="8" y1="2" x2="8" y2="14" stroke="' + color + '" stroke-width="2.2"/>' +
                     '<line x1="2" y1="8" x2="14" y2="8" stroke="' + color + '" stroke-width="2.2"/>';
          } else if (shape === 'triangle') {
            figura = '<polygon points="8,2 14.5,13.5 1.5,13.5" fill="none" stroke="' + color + '" stroke-width="2"/>';
          } else if (shape === 'square') {
            figura = '<rect x="2.5" y="2.5" width="11" height="11" fill="none" stroke="' + color + '" stroke-width="2"/>';
          } else if (shape === 'cross') {
            figura = '<line x1="3" y1="3" x2="13" y2="13" stroke="' + color + '" stroke-width="2.2"/>' +
                     '<line x1="13" y1="3" x2="3" y2="13" stroke="' + color + '" stroke-width="2.2"/>';
          } else {
            figura = '<circle cx="8" cy="8" r="5.5" fill="none" stroke="' + color + '" stroke-width="2"/>';
          }
          return '<svg class="legend-svg" width="' + s + '" height="' + s + '" viewBox="0 0 16 16">' + figura + '</svg>';
        }

        const legendBar = document.getElementById('legend-bar');
        capasData.forEach(capa => {
          if (!capa.eventos || capa.eventos.length === 0) return;
          const item = document.createElement('span');
          item.className = 'legend-item';
          item.title = 'Clic para ocultar/mostrar esta categoría';
          item.innerHTML = crearIconoSvg(capa.shape, capa.color, 15) +
            '<span>' + escapeHtml(capa.nombre) + ' (' + capa.eventos.length + ')</span>';
          item.onclick = function() {
            const catObj = catalogosPorNombre[capa.nombre];
            if (!catObj) return;
            const oculto = item.classList.toggle('hidden-layer');
            try {
              if (oculto) { catObj.hide(); } else { catObj.show(); }
            } catch (e) {}
          };
          legendBar.appendChild(item);
        });

        function marcarActivo(selector, btnId) {
          document.querySelectorAll(selector).forEach(b => b.classList.remove('active'));
          const el = document.getElementById(btnId);
          if (el) el.classList.add('active');
        }

        function cerrarFicha() {
          const card = document.getElementById('info-card');
          if (card) card.classList.remove('visible');
        }

        function mostrarFicha(obj) {
          if (!obj || !obj.data) return;
          const d = obj.data;
          ultimoObjeto = {
            ra: obj.ra,
            dec: obj.dec,
            nombre: d.oid || 'Evento'
          };

          const card = document.getElementById('info-card');
          card.style.borderLeftColor = d.color || '#00e5ff';
          document.getElementById('card-icon').innerHTML = crearIconoSvg(d.shape || 'circle', d.color || '#00e5ff', 17);
          document.getElementById('card-title').textContent = d.oid || 'Evento';
          document.getElementById('card-survey').textContent = d.survey || '';

          const filas = [
            ['Categoría', d.categoria, ''],
            ['Análisis', d.analisis, ''],
            ['Fecha', d.fecha, ''],
            ['Coordenadas', d.coords, '']
          ];
          if (d.escudo) filas.push(['Escudo TNS', d.escudo, 'escudo']);
          if (d.z) filas.push(['Redshift (z)', d.z, '']);
          if (d.dist) filas.push(['Distancia', d.dist, '']);

          const grid = document.getElementById('card-grid');
          grid.innerHTML = filas.map(f =>
            '<div class="card-label">' + escapeHtml(f[0]) + '</div>' +
            '<div class="card-val ' + f[2] + '">' + escapeHtml(f[1]) + '</div>'
          ).join('');

          card.classList.add('visible');
        }

        if (typeof A !== 'undefined' && A.init) {
          A.init.then(() => {
            aladinAllSky = A.aladin('#aladin-allsky', {
              survey: URL_MELLINGER,
              projection: 'AIT',
              fov: 360,
              cooFrame: 'ICRS',
              showCooGrid: true,
              showCooGridControl: true,
              showProjectionControl: true,
              showLayersControl: true,
              showFullscreenControl: true,
              showZoomControl: true,
              showReticle: false,
              showGotoControl: false,
              showShareControl: false
            });

            capasData.forEach(capa => {
              if (!capa.eventos || capa.eventos.length === 0) return;
              const cat = A.catalog({
                name: capa.nombre + ' (' + capa.eventos.length + ')',
                color: capa.color,
                sourceSize: capa.size,
                shape: capa.shape,
                onClick: function(source) {
                  if (source) mostrarFicha(source);
                }
              });
              aladinAllSky.addCatalog(cat);
              catalogosPorNombre[capa.nombre] = cat;

              const fuentes = capa.eventos.map(ev => A.source(ev.ra, ev.dec, {
                oid: ev.oid,
                survey: ev.survey,
                categoria: capa.nombre + (ev.vip ? ' · VIP (Exoplanetas)' : ''),
                color: capa.color,
                shape: capa.shape,
                analisis: ev.analisis,
                fecha: ev.fecha,
                coords: ev.coords,
                escudo: ev.escudo || '',
                z: ev.z || '',
                dist: ev.dist || ''
              }));
              cat.addSources(fuentes);
            });

            aladinAllSky.on('objectClicked', function(obj) {
              if (obj && obj.data && obj.data.oid) {
                mostrarFicha(obj);
              } else {
                cerrarFicha();
              }
            });
          });
        } else {
          document.getElementById('aladin-allsky').innerHTML =
            '<div style="padding:24px;color:#94a3b8;text-align:center;">No se pudo cargar el mapa del universo desde el CDS. Usa la vista "Grilla Analítica".</div>';
        }

        function cambiarSurvey(hipsUrl, btnId) {
          if (!aladinAllSky) return;
          try { aladinAllSky.setImageSurvey(hipsUrl); } catch (e) {}
          marcarActivo('.btn-survey', btnId);
        }

        function cambiarProyeccion(proj, fovDeg, btnId) {
          if (!aladinAllSky) return;
          try {
            aladinAllSky.setProjection(proj);
            aladinAllSky.setFoV(fovDeg);
          } catch (e) {}
          marcarActivo('.btn-proj', btnId);
        }

        function cambiarMarco(frame, btnId) {
          if (!aladinAllSky) return;
          try { aladinAllSky.setFrame(frame); } catch (e) {}
          marcarActivo('.btn-frame', btnId);
        }

        function vistaCompleta() {
          if (!aladinAllSky) return;
          try {
            aladinAllSky.setProjection('AIT');
            aladinAllSky.setFrame('ICRS');
            aladinAllSky.setImageSurvey(URL_MELLINGER);
            aladinAllSky.gotoRaDec(180, 0);
            aladinAllSky.setFoV(360);
          } catch (e) {}
          marcarActivo('.btn-survey', 'btn-mel');
          marcarActivo('.btn-proj', 'btn-ait');
          marcarActivo('.btn-frame', 'btn-icrs');
        }

        function acercarSeleccionado() {
          if (!aladinAllSky || !ultimoObjeto) return;
          try {
            aladinAllSky.setProjection('SIN');
            aladinAllSky.setImageSurvey(URL_DSS2);
            aladinAllSky.gotoRaDec(ultimoObjeto.ra, ultimoObjeto.dec);
            aladinAllSky.setFoV(0.1167);
          } catch (e) {}
          marcarActivo('.btn-survey', 'btn-dss2');
          marcarActivo('.btn-proj', 'btn-sin');
        }
      </script>
    </body>
    </html>
    """

    html_final = (
        plantilla_html
        .replace("__CAPAS_JSON__", capas_json)
        .replace("__ALTURA_DIV__", str(altura_mapa))
        .replace("__HIPS_MELLINGER__", HIPS_MELLINGER)
        .replace("__HIPS_DSS2__", HIPS_DSS2)
        .replace("__HIPS_2MASS__", HIPS_2MASS)
    )
    components.html(html_final, height=altura_px)


def renderizar_visor_aladin(ra_deg, dec_deg, oid_str, altura_px=560):
    """
    Carta celeste interactiva en Aladin Lite v3 para un objeto individual
    con encuadres astrofotográficos (30', 15', 5', 1.5'), orientación Norte/Este,
    retícula cian y círculo hueco de 15" sobre el cielo previo al evento.
    """
    oid_js = json.dumps(str(oid_str))
    coords_fmt = formatear_coordenadas_j2000(ra_deg, dec_deg)
    etiqueta_coords = f"Norte ↑ · Este ←  |  {coords_fmt['sexagesimal']}  ({float(ra_deg):.5f}°, {float(dec_deg):+.5f}°)"
    etiqueta_coords_html = (
        etiqueta_coords.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )

    html_aladin = f"""
    <!DOCTYPE html>
    <html lang="es">
    <head>
      <meta charset="utf-8" />
      <style>
        html, body {{
          margin: 0;
          padding: 0;
          background-color: #090c12;
          color: #dbe4ee;
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
          overflow: hidden;
        }}
        .toolbar {{
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
          align-items: center;
          padding: 8px 10px;
          background: #101724;
          border: 1px solid #223047;
          border-bottom: none;
          border-radius: 10px 10px 0 0;
        }}
        .sep {{
          width: 1px;
          height: 18px;
          background: #24334b;
          margin: 0 2px;
        }}
        .btn-tool {{
          background: #162033;
          color: #dbe4ee;
          border: 1px solid #263650;
          border-radius: 6px;
          padding: 4px 9px;
          font-size: 12.2px;
          cursor: pointer;
          transition: all 0.15s ease;
        }}
        .btn-tool:hover {{
          background: #22314a;
          color: #ffffff;
        }}
        .btn-tool.active {{
          background: #0b4a6f;
          border-color: #00e5ff;
          color: #ffffff;
          font-weight: 600;
        }}
        .coords-badge {{
          margin-left: auto;
          font-size: 11.8px;
          color: #94a3b8;
          font-family: monospace;
        }}
        #aladin-lite-div {{
          width: 100%;
          height: {altura_px - 50}px;
          border: 1px solid #223047;
          border-radius: 0 0 10px 10px;
          background: #000000;
        }}
      </style>
    </head>
    <body>
      <div class="toolbar">
        <button class="btn-tool btn-survey active" id="btn-dss2" title="Cobertura óptica completa Norte y Sur" onclick="setSurvey('{HIPS_DSS2}', 'btn-dss2')">DSS2 Color</button>
        <button class="btn-tool btn-survey" id="btn-legacy" title="Óptico profundo DECam/BASS (ideal para galaxias débiles)" onclick="setSurvey('{HIPS_LEGACY}', 'btn-legacy')">Legacy DR10</button>
        <button class="btn-tool btn-survey" id="btn-ps1" title="Óptico profundo (cobertura Dec > -30°)" onclick="setSurvey('{HIPS_PANSTARRS}', 'btn-ps1')">Pan-STARRS</button>
        <button class="btn-tool btn-survey" id="btn-2mass" title="Infrarrojo cercano todo el cielo" onclick="setSurvey('{HIPS_2MASS}', 'btn-2mass')">2MASS IR</button>
        <span class="sep"></span>
        <button class="btn-tool btn-fov" id="fov-30" title="Campo ancho (30 arcmin): reconocer patrones de estrellas vecinas" onclick="setZoom(0.5, 'fov-30')">📷 30'</button>
        <button class="btn-tool btn-fov" id="fov-15" title="Campo medio de cámara astronómica (15 arcmin)" onclick="setZoom(0.25, 'fov-15')">🔭 15'</button>
        <button class="btn-tool btn-fov active" id="fov-5" title="Campo cercano al objetivo (5 arcmin)" onclick="setZoom(0.08333, 'fov-5')">🎯 5'</button>
        <button class="btn-tool btn-fov" id="fov-15m" title="Detalle de galaxia anfitriona (1.5 arcmin)" onclick="setZoom(0.025, 'fov-15m')">🔍 1.5'</button>
        <span class="coords-badge">{etiqueta_coords_html}</span>
      </div>
      <div id="aladin-lite-div"></div>

      <script src="https://aladin.cds.unistra.fr/AladinLite/api/v3/latest/aladin.js" charset="utf-8"></script>
      <script>
        let aladinInstance = null;
        const targetRa = {float(ra_deg)};
        const targetDec = {float(dec_deg)};
        const objName = {oid_js};

        if (typeof A !== 'undefined' && A.init) {{
          A.init.then(() => {{
            aladinInstance = A.aladin('#aladin-lite-div', {{
              survey: '{HIPS_DSS2}',
              fov: 0.08333,
              target: targetRa + ' ' + targetDec,
              cooFrame: 'ICRS',
              showReticle: true,
              reticleColor: '#00ffff',
              reticleSize: 26,
              showCooGridControl: true,
              showFullscreenControl: true,
              showLayersControl: true,
              showZoomControl: true,
              showGotoControl: false,
              showShareControl: false
            }});

            const overlay = A.graphicOverlay({{
              name: objName,
              color: '#00ffff',
              lineWidth: 2
            }});
            aladinInstance.addOverlay(overlay);
            overlay.add(A.circle(targetRa, targetDec, 0.00417));
          }});
        }} else {{
          document.getElementById('aladin-lite-div').innerHTML =
            '<div style="padding:20px;color:#94a3b8;text-align:center;">No se pudo cargar Aladin Lite desde el servidor del CDS.</div>';
        }}

        function setSurvey(hipsUrl, btnId) {{
          if (!aladinInstance) return;
          aladinInstance.setImageSurvey(hipsUrl);
          document.querySelectorAll('.btn-survey').forEach(b => b.classList.remove('active'));
          const activeBtn = document.getElementById(btnId);
          if (activeBtn) activeBtn.classList.add('active');
        }}

        function setZoom(fovDeg, btnId) {{
          if (!aladinInstance) return;
          aladinInstance.gotoRaDec(targetRa, targetDec);
          aladinInstance.setFoV(fovDeg);
          document.querySelectorAll('.btn-fov').forEach(b => b.classList.remove('active'));
          if (btnId) {{
            const activeFov = document.getElementById(btnId);
            if (activeFov) activeFov.classList.add('active');
          }}
        }}
      </script>
    </body>
    </html>
    """
    components.html(html_aladin, height=altura_px)


# =====================================================================
# LECTURA DE CATÁLOGO, CLOUDFLARE R2 WEBP Y FICHAS JSON / RETRO (.TXT)
# =====================================================================
def sanitizar_oid(oid):
    return str(oid).strip().replace(" ", "_").replace("/", "-")


def mjd_a_local(mjd_val):
    if mjd_val is None:
        return None
    try:
        dt_utc = EPOCA_MJD + timedelta(days=float(mjd_val))
        return (dt_utc - timedelta(hours=3)).replace(tzinfo=None)
    except Exception:
        return None


def mjd_a_utc_str(mjd_val):
    if mjd_val is None:
        return None
    try:
        dt_utc = EPOCA_MJD + timedelta(days=float(mjd_val))
        return dt_utc.strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return None


def limpiar_analisis_evento(ev):
    raw = str(ev.get("analisis", "")).strip()
    if str(ev.get("survey", "")) == "TNS_GLOBAL" and str(ev.get("tipo", "")).lower().strip() == "supernova":
        low = raw.lower()
        if not raw or "esperando confirmación" in low or "interceptado por tns" in low or low.startswith("candidata"):
            return "Confirmada espectroscópicamente en TNS (IAU)"
    return raw


@st.cache_data(ttl=300)
def leer_archivo_texto(ruta):
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            pass
    return None


@st.cache_data(ttl=300)
def leer_archivo_json(ruta):
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return None


@st.cache_data(ttl=900, show_spinner=False)
def _estado_url_remota(url):
    """
    Verifica de forma liviana y cacheada la disponibilidad de un gráfico WebP
    en Cloudflare R2. Retorna 'ok', 'no_existe' o 'error_red'.
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
    }
    for metodo in ("HEAD", "GET"):
        hdrs = dict(headers)
        if metodo == "GET":
            hdrs["Range"] = "bytes=0-0"
        req = urllib.request.Request(url, method=metodo, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                if resp.status in (200, 206):
                    return "ok"
            return "no_existe"
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return "no_existe"
            if metodo == "HEAD" and e.code in (403, 405):
                continue
            return "error_red"
        except Exception:
            return "error_red"
    return "error_red"


def _extraer_url_r2_webp(nombre_sin_ext, url_preferida=None):
    if url_preferida:
        u = str(url_preferida).strip()
        if u.startswith(("http://", "https://")):
            if u.lower().endswith(".png"):
                return u[:-4] + ".webp"
            return u
        base = os.path.splitext(os.path.basename(u))[0]
        if base:
            return f"{R2_PUBLIC_URL}/{base}.webp"
    return f"{R2_PUBLIC_URL}/{nombre_sin_ext}.webp"


def resolver_recurso_imagen(nombre_sin_ext, url_preferida=None, confirmado_en_meta=False):
    """
    Prioriza la imagen WebP servida desde Cloudflare R2 y mantiene respaldo
    automático (fallback) hacia archivos locales .webp o .png en data/.
    """
    url_r2 = _extraer_url_r2_webp(nombre_sin_ext, url_preferida=url_preferida)
    estado_r2 = _estado_url_remota(url_r2)
    if estado_r2 == "ok":
        return url_r2

    for ext in (".webp", ".png"):
        ruta_local = f"data/{nombre_sin_ext}{ext}"
        if os.path.exists(ruta_local):
            return ruta_local

    if estado_r2 == "error_red" and confirmado_en_meta:
        return url_r2
    return None


def _tiene_espectro_registrado(ev, permitir_lectura_ficha=False):
    """
    Determina en memoria (sin llamadas HTTP) si un evento cuenta con espectro
    SDSS para etiquetarlo en selectores y reconstrucciones históricas.
    """
    if isinstance(ev, dict) and ev.get("tiene_espectro") is not None:
        return bool(ev.get("tiene_espectro"))
    oid_limpio = sanitizar_oid(ev.get("oid", "") if isinstance(ev, dict) else ev)
    if os.path.exists(f"data/quimica_halfa_{oid_limpio}.webp") or os.path.exists(f"data/quimica_halfa_{oid_limpio}.png"):
        return True
    if permitir_lectura_ficha:
        ficha_j = leer_archivo_json(f"alertas/FICHA_{oid_limpio}.json")
        if isinstance(ficha_j, dict):
            return bool((ficha_j.get("espectroscopia") or {}).get("disponible", False))
    return False


def _parsear_float_seguro(texto):
    if texto is None:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", str(texto))
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _construir_ficha_desde_txt(ev, cont_circ):
    """
    Reconstruye una Ficha Técnica estructurada a partir de una circular
    histórica (.txt) para ofrecer una interfaz unificada y limpia sin
    necesidad de mostrar bloques de texto plano.
    """
    oid = str(ev.get("oid", ""))
    survey = str(ev.get("survey", ""))
    tipo = str(ev.get("tipo", "")).lower().strip()

    def buscar_campo(patron):
        m = re.search(patron, cont_circ, re.MULTILINE)
        return m.group(1).strip() if m else None

    escudo_nom = buscar_campo(r"Nombre Oficial Asignado\s*:\s*(.*)")
    url_tns = buscar_campo(r"(https://www\.wis-tns\.org/object/[^\s]+)")
    if not url_tns and survey == "TNS_GLOBAL":
        cod = oid.strip().split()[-1]
        url_tns = f"https://www.wis-tns.org/object/{cod}"

    fecha_desc = buscar_campo(r"Fecha Descubrimiento\s*:\s*(.*)")
    fecha_mod = buscar_campo(r"Actualización TNS\s*:\s*(.*)")
    mjd_txt = _parsear_float_seguro(buscar_campo(r"MJD ÚLTIMA DETEC\.\s*:\s*(.*)"))

    clase_ia_raw = buscar_campo(r"CLASE IA \(ALeRCE\)\s*:\s*(.*)")
    clase_ia, prob_ia = None, None
    if clase_ia_raw:
        m_ia = re.match(r"([^\(]+?)(?:\s*\(Confianza:\s*([0-9.]+)%\))?$", clase_ia_raw)
        if m_ia:
            clase_ia = m_ia.group(1).strip()
            if m_ia.group(2):
                prob_ia = round(float(m_ia.group(2)) / 100.0, 4)

    reclasif = buscar_campo(r"RECLASIFICACIÓN\s*:\s*(.*)")
    edad_dias = _parsear_float_seguro(buscar_campo(r"EDAD HISTÓRICA\s*:\s*(.*)"))
    salto_mag = _parsear_float_seguro(buscar_campo(r"SALTO LUMINOSIDAD\s*:\s*(.*)"))
    tasa_hist = _parsear_float_seguro(buscar_campo(r"TASA ACEL\. HISTÓRICA\s*:\s*(.*)"))
    tasa_rec = _parsear_float_seguro(buscar_campo(r"TASA ACEL\. RECIENTE\s*:\s*(.*)"))
    red_desc = buscar_campo(r"Red de Descubrimiento\s*:\s*(.*)")

    galaxia = buscar_campo(r"OBJETO CENTRAL / ANFITRIONA\s*:\s*(.*)")
    z_raw = buscar_campo(r"REDSHIFT \(z\)\s*:\s*(.*)")
    if not z_raw:
        m_zt = re.search(r"z = ([^\)]+)\)", cont_circ)
        if m_zt:
            z_raw = m_zt.group(1).strip()
    z_val = None
    if z_raw and "desconocido" not in z_raw.lower() and "none" not in z_raw.lower():
        z_val = _parsear_float_seguro(z_raw)

    m_mpc = re.search(r"(Entre \d+\.\d+ y \d+\.\d+ Megaparsecs)", cont_circ)
    dist_mpc = m_mpc.group(1).replace("Megaparsecs", "Mpc") if m_mpc else None
    m_mly = re.search(r"\(Aprox\.\s*([0-9.,]+\s*a\s*[0-9.,]+\s*M\s*Años luz)\)", cont_circ, re.IGNORECASE)
    dist_mly = m_mly.group(1).strip() if m_mly else None

    dist_est = buscar_campo(r"^DISTANCIA\s*:\s*(.*)")
    sed_est = buscar_campo(r"FIRMA TÉRMICA\s*:\s*(.*)")
    quim_est = buscar_campo(r"ESTADO QUÍMICO\s*:\s*(.*)")
    planetas_lista = []
    for m_pl in re.finditer(r"\*\s*([^|]+)\|\s*Masa:\s*([^|]+)\|\s*Órbita:\s*([^\n]+)", cont_circ):
        planetas_lista.append(
            {
                "nombre": m_pl.group(1).strip(),
                "masa_m_tierra": m_pl.group(2).replace("M_Tierra", "").strip(),
                "periodo_dias": m_pl.group(3).replace("días", "").strip(),
            }
        )
    tiene_planetas = True if planetas_lista else (False if "SISTEMA AISLADO" in cont_circ else None)
    tiene_spec_hist = _tiene_espectro_registrado(ev, permitir_lectura_ficha=False)

    return {
        "version_ficha": "1.0-retro",
        "oid": oid,
        "red_origen": survey,
        "red_descubrimiento": red_desc if (red_desc and red_desc != "None") else None,
        "categoria_final": tipo,
        "clasificacion_detalle": ev.get("_analisis_limpio") or reclasif or ev.get("analisis", ""),
        "vip_exoplanetas": bool(ev.get("vip", False)),
        "coordenadas": {
            "ra_deg": round(float(ev["ra"]), 6) if ev.get("ra") is not None else None,
            "dec_deg": round(float(ev["dec"]), 6) if ev.get("dec") is not None else None,
        },
        "fechas": {
            "emision_ficha_utc": buscar_campo(r"FECHA DE EMISIÓN\s*:\s*(.*)"),
            "descubrimiento_utc": fecha_desc,
            "actualizacion_tns_utc": fecha_mod,
            "mjd_ultima_fotometria": mjd_txt if mjd_txt is not None else ev.get("mjd_deteccion"),
            "mjd_catalogo": ev.get("mjd_deteccion"),
        },
        "clasificacion_ia": {
            "clase_alerce": clase_ia,
            "probabilidad": prob_ia,
            "regla_aplicada": reclasif if reclasif else ("Confirmación oficial TNS" if survey == "TNS_GLOBAL" else None),
        },
        "cinetica": {
            "n_detecciones_reales": None,
            "banda_evaluada": None,
            "edad_historica_dias": edad_dias,
            "salto_magnitud": salto_mag,
            "tasa_historica_mag_dia": tasa_hist,
            "tasa_reciente_mag_dia": tasa_rec,
            "decaimiento_rapido_detectado": False,
            "mag_pico": None,
        },
        "escudo_tns": {
            "interceptado": bool(escudo_nom),
            "nombre_oficial": escudo_nom or (oid if survey == "TNS_GLOBAL" else None),
            "url_tns": url_tns,
        },
        "entorno_cosmologico": {
            "galaxia_anfitriona": galaxia or ("Ver registro TNS" if survey == "TNS_GLOBAL" else "Desconocida"),
            "separacion_galaxia_arcsec": None,
            "redshift": z_val,
            "fuente_redshift": "TNS / Archivo histórico" if z_val is not None else None,
            "distancia_hubble_mpc": dist_mpc,
            "distancia_hubble_mly": dist_mly,
        },
        "entorno_estelar": {
            "distancia_estelar": dist_est or "Desconocida",
            "contraparte_catalogo": None,
            "tiene_exoplanetas": tiene_planetas,
            "exoplanetas": planetas_lista,
            "sed_enana_roja": True if (sed_est and "Infrarroja" in sed_est) else None,
            "sed_estado": sed_est or "Sin evaluación SED",
        },
        "espectroscopia": {
            "disponible": tiene_spec_hist,
            "fuente": "SDSS (registro histórico)" if tiene_spec_hist else "Ninguna",
            "nota": quim_est or "Sin detalle espectroscópico estructurado en registro histórico.",
            "lineas_detectadas": [],
            "lineas_esperadas_sin_senal": [],
        },
    }


def cargar_ficha_evento(ev):
    """
    Carga la Ficha Técnica del evento priorizando alertas/FICHA_{oid}.json
    y cayendo de forma transparente en el archivo histórico alertas/CIRCULAR_{oid}.txt
    si el registro es anterior a la versión 2.0.
    """
    oid_limpio = sanitizar_oid(ev.get("oid", ""))
    ficha_json = leer_archivo_json(f"alertas/FICHA_{oid_limpio}.json")
    if isinstance(ficha_json, dict):
        return ficha_json

    cont_circ = leer_archivo_texto(f"alertas/CIRCULAR_{oid_limpio}.txt")
    if cont_circ:
        return _construir_ficha_desde_txt(ev, cont_circ)

    return _construir_ficha_desde_txt(ev, "")


def extraer_resumen_ficha(ev):
    """
    Devuelve (escudo, z_str, dist_val, dist_mly) leyendo FICHA JSON o CIRCULAR TXT
    de forma liviana para tooltips del mapa y síntesis ciudadana.
    """
    ficha = cargar_ficha_evento(ev)
    esc = ficha.get("escudo_tns", {})
    escudo = esc.get("nombre_oficial", "") if esc.get("interceptado") else ""

    cosmo = ficha.get("entorno_cosmologico", {})
    est = ficha.get("entorno_estelar", {})

    z_num = cosmo.get("redshift")
    z_str = f"{z_num:.5f}" if isinstance(z_num, (int, float)) else (str(z_num) if z_num else "")

    dist_mpc = cosmo.get("distancia_hubble_mpc") or ""
    dist_mly = cosmo.get("distancia_hubble_mly") or ""
    dist_est = est.get("distancia_estelar") or ""
    dist_val = dist_mpc if dist_mpc else (dist_est if dist_est and "desconocida" not in dist_est.lower() else "")

    return escudo, z_str, dist_val, dist_mly


@st.cache_data(ttl=300, show_spinner=False)
def obtener_fotometria_planificador(oid_limpio):
    """
    Extrae de forma liviana y cacheada la magnitud pico, banda y número de detecciones
    desde alertas/FICHA_{oid}.json para alimentar el Planificador Nocturno sin recargar disco.
    """
    ficha_j = leer_archivo_json(f"alertas/FICHA_{oid_limpio}.json")
    if isinstance(ficha_j, dict):
        cin = ficha_j.get("cinetica") or {}
        fechas = ficha_j.get("fechas") or {}
        esc = ficha_j.get("escudo_tns") or {}
        mag = cin.get("mag_pico")
        return {
            "mag_pico": float(mag) if isinstance(mag, (int, float)) else None,
            "banda": cin.get("banda_evaluada"),
            "n_det": cin.get("n_detecciones_reales"),
            "mjd_fot": fechas.get("mjd_ultima_fotometria"),
            "dec_rapido": bool(cin.get("decaimiento_rapido_detectado")),
            "escudo": esc.get("nombre_oficial") or "",
        }
    return {
        "mag_pico": None,
        "banda": None,
        "n_det": None,
        "mjd_fot": None,
        "dec_rapido": False,
        "escudo": "",
    }


@st.cache_data(ttl=300)
def leer_catalogo_maestro():
    if os.path.exists("catalogo_maestro.json"):
        try:
            with open("catalogo_maestro.json", "r", encoding="utf-8") as f:
                datos = json.load(f)
            preparados = []
            for ev in datos:
                item = dict(ev)
                dt_local = mjd_a_local(item.get("mjd_deteccion"))
                cat_key = clasificar_evento_canonico(item)
                cfg_cat = DEFINICION_CATEGORIAS[cat_key]
                item["_dt_local"] = dt_local
                item["_fecha_local"] = dt_local.date() if dt_local else None
                item["_cat_key"] = cat_key
                item["_cat_ui"] = cfg_cat["ui"]
                item["_cat_mapa"] = cfg_cat["mapa"]
                item["_analisis_limpio"] = limpiar_analisis_evento(item)
                oid_txt = str(item.get("oid", ""))
                texto_busqueda = " ".join(
                    [
                        oid_txt,
                        oid_txt.replace(" ", ""),
                        str(item.get("analisis", "")),
                        str(item.get("tipo", "")),
                        str(item.get("survey", "")),
                        str(item["_cat_ui"]),
                        "vip exoplaneta" if item.get("vip") else "",
                    ]
                ).lower()
                item["_search_blob"] = texto_busqueda
                preparados.append(item)
            return preparados
        except Exception:
            pass
    return []


def obtener_estado_red(ruta_log):
    contenido = leer_archivo_texto(ruta_log)
    if not contenido:
        return "Desconocido", "⚪", None

    lineas = contenido.split("\n")
    sesion_actual = []
    ultima_hora_local = None

    for linea in reversed(lineas):
        if not linea.strip():
            continue
        if ultima_hora_local is None and linea.startswith("[") and len(linea) >= 20:
            try:
                dt_utc = datetime.strptime(linea[1:20], "%Y-%m-%d %H:%M:%S")
                ultima_hora_local = dt_utc - timedelta(hours=3)
            except Exception:
                pass
        sesion_actual.insert(0, linea)
        if "APUNTANDO TELESCOPIO" in linea:
            break

    texto_final = "\n".join(sesion_actual)
    if "Error" in texto_final or "Timeout" in texto_final:
        return "Error / Caída", "🔴", ultima_hora_local
    elif any(
        x in texto_final
        for x in [
            "Procesadas",
            "Conexión exitosa",
            "Patrullaje",
            "Procesando evento",
            "Sincronización TNS",
            "Procesamiento TNS finalizado",
        ]
    ):
        return "Operativa", "🟢", ultima_hora_local
    return "En reposo", "🟡", ultima_hora_local


def generar_sintesis_ciudadana(ev, obs_pa, escudo, z_val, dist_val, dist_mly):
    """
    Traduce los parámetros técnicos del evento en 2-3 líneas claras para
    investigadores y divulgación pública sin perder rigor astrofísico.
    """
    oid = str(ev.get("oid", "Objeto"))
    cat_key = ev.get("_cat_key") or clasificar_evento_canonico(ev)
    survey = str(ev.get("survey", "")).strip()
    analisis_limpio = ev.get("_analisis_limpio") or limpiar_analisis_evento(ev)

    if cat_key == "SN_TNS":
        es_generico = "confirmada espectroscópicamente" in analisis_limpio.lower()
        sub = f" ({analisis_limpio})" if (analisis_limpio and not es_generico) else ""
        desc_fenomeno = (
            f"<strong>{oid}</strong> es una <strong>supernova confirmada oficialmente por la Unión Astronómica Internacional</strong>{sub}: "
            "la explosión terminal de una estrella en otra galaxia."
        )
    elif cat_key == "CANDIDATA":
        desc_fenomeno = (
            f"<strong>{oid}</strong> es una <strong>candidata a supernova</strong> detectada por la red {survey} "
            "y clasificada mediante el motor de inteligencia artificial ALeRCE; permanece en seguimiento a la espera de confirmación espectroscópica."
        )
    elif cat_key == "TDE":
        origen_tde = "confirmado oficialmente en TNS" if survey == "TNS_GLOBAL" else f"candidato detectado en {survey}"
        desc_fenomeno = (
            f"<strong>{oid}</strong> corresponde a un <strong>evento de disrupción de marea (TDE)</strong> ({origen_tde}), "
            "un fenómeno poco frecuente en el que un agujero negro supermasivo desgarra una estrella que se aproxima demasiado."
        )
    elif cat_key == "BLAZAR":
        desc_fenomeno = (
            f"<strong>{oid}</strong> es un <strong>blazar</strong>, un núcleo galáctico activo cuyo chorro de plasma relativista "
            "apunta casi directamente hacia la Tierra, produciendo variaciones bruscas de brillo."
        )
    elif cat_key == "AGN":
        desc_fenomeno = (
            f"<strong>{oid}</strong> es un <strong>núcleo galáctico activo (AGN / cuásar)</strong> alimentado por la acreción "
            "de materia en torno a un agujero negro supermasivo en el centro de su galaxia."
        )
    elif cat_key == "NOVA":
        desc_fenomeno = (
            f"<strong>{oid}</strong> es una <strong>nova o variable cataclísmica</strong>: un sistema binario cercano donde "
            "una enana blanca acumula gas de su compañera y genera erupciones periódicas sin destruirse."
        )
    elif cat_key == "FLARE":
        extra_vip = (
            " con <strong>exoplanetas confirmados en su sistema (Flare VIP)</strong>"
            if ev.get("vip", False)
            else ""
        )
        desc_fenomeno = (
            f"<strong>{oid}</strong> registra una <strong>llamarada magnética intensa (flare estelar)</strong>{extra_vip}, "
            "relevante para estudiar la actividad cromosférica de estrellas de baja masa y su entorno de radiación."
        )
    else:
        desc_fenomeno = f"<strong>{oid}</strong> es un evento astronómico transitorio monitoreado por la Estación Magallanes desde la red {survey}."

    partes_extra = []
    if dist_mly:
        z_txt = f" (corrimiento al rojo z = {z_val})" if z_val else ""
        partes_extra.append(f"Se estima a una distancia de <strong>{dist_mly}</strong>{z_txt}.")
    elif dist_val:
        z_txt = f" (z = {z_val})" if z_val else ""
        partes_extra.append(f"Distancia estimada: <strong>{dist_val}</strong>{z_txt}.")
    elif z_val:
        partes_extra.append(f"Registra un corrimiento al rojo cosmológico de <strong>z = {z_val}</strong>.")

    if obs_pa is not None:
        if not obs_pa["es_observable"]:
            partes_extra.append(
                "Por su declinación boreal, permanece <strong>bajo el horizonte de Punta Arenas</strong> (observable únicamente desde latitudes más al norte)."
            )
        elif obs_pa["es_circumpolar"]:
            partes_extra.append(
                f"Desde Punta Arenas es <strong>circumpolar</strong> (visible todo el año), con altura actual de {obs_pa['alt_actual_str']} y culminación máxima a {obs_pa['alt_max_str']}."
            )
        else:
            estado_ahora = "actualmente sobre el horizonte" if obs_pa["sobre_horizonte"] else "actualmente bajo el horizonte"
            partes_extra.append(
                f"Es <strong>observable estacionalmente desde Magallanes</strong> ({estado_ahora}; culmina {obs_pa['transito_str'].lower()} a {obs_pa['alt_max_str']} de altura)."
            )

    if escudo:
        partes_extra.append(f"El Escudo TNS vinculó este objeto con la designación oficial <strong>{escudo}</strong>.")

    return " ".join([desc_fenomeno] + partes_extra)


def _html_kv(filas):
    bloques = []
    for k, v in filas:
        val_txt = "—" if (v is None or str(v).strip() == "") else str(v)
        bloques.append(f"<div class='em-kv-k'>{k}</div><div class='em-kv-v'>{val_txt}</div>")
    return f"<div class='em-kv-grid'>{''.join(bloques)}</div>"


# =====================================================================
# ESTADO PERSISTENTE, ENLACE DIRECTO (?oid=) Y CALLBACKS DE NAVEGACIÓN
# =====================================================================
hora_magallanes = (datetime.now(timezone.utc) - timedelta(hours=3)).replace(tzinfo=None)
hoy_local = hora_magallanes.date()

if "cfg_vista" not in st.session_state or st.session_state["cfg_vista"] not in VISTAS:
    st.session_state["cfg_vista"] = VISTAS[0]
if "cfg_modo" not in st.session_state:
    st.session_state["cfg_modo"] = "Día específico"
if "cfg_fecha" not in st.session_state:
    st.session_state["cfg_fecha"] = hoy_local
if "cfg_inicio" not in st.session_state:
    st.session_state["cfg_inicio"] = hoy_local - timedelta(days=7)
if "cfg_fin" not in st.session_state:
    st.session_state["cfg_fin"] = hoy_local
if "cfg_busqueda" not in st.session_state:
    st.session_state["cfg_busqueda"] = ""
if "cfg_tipo" not in st.session_state or st.session_state["cfg_tipo"] not in OPCIONES_TIPO:
    st.session_state["cfg_tipo"] = OPCIONES_TIPO[0]
if "cfg_red" not in st.session_state:
    st.session_state["cfg_red"] = OPCIONES_RED[0]
if "ultimo_oid_url" not in st.session_state:
    st.session_state["ultimo_oid_url"] = ""

try:
    _oid_raw = st.query_params.get("oid", "")
    if isinstance(_oid_raw, list):
        _oid_url = str(_oid_raw[0]).strip() if _oid_raw else ""
    else:
        _oid_url = str(_oid_raw).strip()
except Exception:
    _oid_url = ""

if _oid_url and _oid_url != st.session_state["ultimo_oid_url"]:
    st.session_state["ultimo_oid_url"] = _oid_url
    st.session_state["cfg_vista"] = "Alertas y Expedientes"
    st.session_state["cfg_busqueda"] = _oid_url
    st.session_state["w_busqueda"] = _oid_url
    st.session_state["cfg_tipo"] = OPCIONES_TIPO[0]
    st.session_state["w_tipo"] = OPCIONES_TIPO[0]
    st.session_state["cfg_red"] = OPCIONES_RED[0]
    st.session_state["w_red"] = OPCIONES_RED[0]


def _actualizar_filtro(clave_corta):
    st.session_state[f"cfg_{clave_corta}"] = st.session_state[f"w_{clave_corta}"]


def _aplicar_valores_filtro(modo=None, fecha=None, inicio=None, fin=None, busqueda=None, tipo=None, red=None):
    cambios = {
        "modo": modo,
        "fecha": fecha,
        "inicio": inicio,
        "fin": fin,
        "busqueda": busqueda,
        "tipo": tipo,
        "red": red,
    }
    for k, v in cambios.items():
        if v is not None:
            st.session_state[f"cfg_{k}"] = v
            st.session_state[f"w_{k}"] = v


def _limpiar_parametro_url():
    try:
        if "oid" in st.query_params:
            del st.query_params["oid"]
    except Exception:
        pass
    st.session_state["ultimo_oid_url"] = ""


def cb_preset_hoy():
    _limpiar_parametro_url()
    _aplicar_valores_filtro(
        modo="Día específico",
        fecha=hoy_local,
        busqueda="",
        tipo=OPCIONES_TIPO[0],
        red=OPCIONES_RED[0],
    )


def cb_preset_7dias():
    _limpiar_parametro_url()
    _aplicar_valores_filtro(
        modo="Rango de fechas",
        inicio=hoy_local - timedelta(days=7),
        fin=hoy_local,
        busqueda="",
        tipo=OPCIONES_TIPO[0],
        red=OPCIONES_RED[0],
    )


def cb_preset_tns():
    _limpiar_parametro_url()
    _aplicar_valores_filtro(
        modo="Rango de fechas",
        inicio=hoy_local - timedelta(days=7),
        fin=hoy_local,
        busqueda="",
        tipo=DEFINICION_CATEGORIAS["SN_TNS"]["ui"],
        red=OPCIONES_RED[0],
    )


def cb_preset_limpiar():
    cb_preset_hoy()


# Estado persistente de la ubicación del observador (compartido por Expedientes y Planificador Nocturno)
if "obs_nombre" not in st.session_state:
    st.session_state["obs_nombre"] = NOMBRE_OBS_DEFAULT
if "obs_lat" not in st.session_state:
    st.session_state["obs_lat"] = LAT_PUNTA_ARENAS
if "obs_lon" not in st.session_state:
    st.session_state["obs_lon"] = LON_PUNTA_ARENAS
if "obs_utc" not in st.session_state:
    st.session_state["obs_utc"] = UTC_PUNTA_ARENAS
if "obs_resultados_geo" not in st.session_state:
    st.session_state["obs_resultados_geo"] = []
if "obs_aviso_geo" not in st.session_state:
    st.session_state["obs_aviso_geo"] = ""


def cb_ir_a_expediente(oid_objetivo):
    st.session_state["cfg_vista"] = "Alertas y Expedientes"
    _aplicar_valores_filtro(
        busqueda=str(oid_objetivo),
        tipo=OPCIONES_TIPO[0],
        red=OPCIONES_RED[0],
    )


def _fijar_observador(nombre, lat, lon, utc_h):
    st.session_state["obs_nombre"] = nombre
    st.session_state["obs_lat"] = float(lat)
    st.session_state["obs_lon"] = float(lon)
    st.session_state["obs_utc"] = float(utc_h)
    st.session_state["w_obs_lat"] = float(lat)
    st.session_state["w_obs_lon"] = float(lon)
    st.session_state["w_obs_utc"] = float(utc_h)


def cb_obs_manual():
    st.session_state["obs_lat"] = float(st.session_state["w_obs_lat"])
    st.session_state["obs_lon"] = float(st.session_state["w_obs_lon"])
    st.session_state["obs_utc"] = float(st.session_state["w_obs_utc"])
    es_pa = (
        abs(st.session_state["obs_lat"] - LAT_PUNTA_ARENAS) < 0.01
        and abs(st.session_state["obs_lon"] - LON_PUNTA_ARENAS) < 0.01
        and abs(st.session_state["obs_utc"] - UTC_PUNTA_ARENAS) < 0.01
    )
    st.session_state["obs_nombre"] = NOMBRE_OBS_DEFAULT if es_pa else "Ubicación personalizada"
    st.session_state["obs_aviso_geo"] = ""


def cb_obs_reset_pa():
    _fijar_observador(NOMBRE_OBS_DEFAULT, LAT_PUNTA_ARENAS, LON_PUNTA_ARENAS, UTC_PUNTA_ARENAS)
    st.session_state["obs_resultados_geo"] = []
    st.session_state["obs_aviso_geo"] = ""


def cb_obs_buscar_ciudad():
    q = str(st.session_state.get("w_obs_ciudad", "")).strip()
    if len(q) < 2:
        st.session_state["obs_resultados_geo"] = []
        st.session_state["obs_aviso_geo"] = "Escribe al menos 2 letras para buscar una localidad."
        return
    hallados = buscar_localidades_mundo(q)
    st.session_state["obs_resultados_geo"] = hallados
    if hallados:
        primero = hallados[0]
        _fijar_observador(primero["nombre"], primero["lat"], primero["lon"], primero["utc"])
        st.session_state["w_obs_sel_geo"] = 0
        st.session_state["obs_aviso_geo"] = ""
    else:
        st.session_state["obs_aviso_geo"] = (
            "No se encontraron coincidencias o el buscador externo no respondió. Puedes ingresar Latitud, Longitud y UTC manualmente."
        )


def cb_obs_elegir_resultado():
    hallados = st.session_state.get("obs_resultados_geo") or []
    idx = st.session_state.get("w_obs_sel_geo", 0)
    if isinstance(idx, int) and 0 <= idx < len(hallados):
        elegido = hallados[idx]
        _fijar_observador(elegido["nombre"], elegido["lat"], elegido["lon"], elegido["utc"])


def renderizar_panel_ubicacion_observador(expandido=False):
    """
    Panel reutilizable para configurar la ubicación del observador (buscador mundial
    de ciudades + coordenadas manuales + explicación educativa de la hora UTC).
    Retorna (obs_nom_act, obs_lat_act, obs_lon_act, obs_utc_act, utc_etiq).
    """
    if "w_obs_lat" not in st.session_state:
        st.session_state["w_obs_lat"] = float(st.session_state["obs_lat"])
    if "w_obs_lon" not in st.session_state:
        st.session_state["w_obs_lon"] = float(st.session_state["obs_lon"])
    if "w_obs_utc" not in st.session_state:
        st.session_state["w_obs_utc"] = float(st.session_state["obs_utc"])

    obs_lat_act = float(st.session_state["obs_lat"])
    obs_lon_act = float(st.session_state["obs_lon"])
    obs_utc_act = float(st.session_state["obs_utc"])
    obs_nom_act = str(st.session_state["obs_nombre"])
    utc_etiq = formatear_utc_offset(obs_utc_act)

    with st.expander(
        f"🌍 Ubicación del observador y referencia UTC — Activa: {obs_nom_act} "
        f"(Lat {obs_lat_act:+.4f}°, Lon {obs_lon_act:+.4f}° · {utc_etiq})",
        expanded=expandido,
    ):
        b_col1, b_col2, b_col3 = st.columns([2.3, 1.0, 1.1])
        b_col1.text_input(
            "Buscar ciudad o localidad en cualquier país:",
            key="w_obs_ciudad",
            placeholder="Ej: Valdivia, San Pedro de Atacama, Ushuaia, Madrid, Ciudad de México...",
        )
        b_col2.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
        b_col2.button("🔎 Buscar localidad", on_click=cb_obs_buscar_ciudad, use_container_width=True)
        b_col3.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
        b_col3.button("↺ Punta Arenas", on_click=cb_obs_reset_pa, use_container_width=True)

        if st.session_state.get("obs_aviso_geo"):
            st.warning(st.session_state["obs_aviso_geo"])

        resultados_geo = st.session_state.get("obs_resultados_geo") or []
        if len(resultados_geo) > 1:
            etiquetas_geo = [
                f"{r['nombre']} (Lat {r['lat']:+.3f}°, Lon {r['lon']:+.3f}° · {formatear_utc_offset(r['utc'])})"
                for r in resultados_geo
            ]
            st.selectbox(
                "Coincidencias encontradas (selecciona otra si corresponde):",
                options=list(range(len(resultados_geo))),
                format_func=lambda i: etiquetas_geo[i],
                key="w_obs_sel_geo",
                on_change=cb_obs_elegir_resultado,
            )

        m_col1, m_col2, m_col3 = st.columns(3)
        m_col1.number_input(
            "Latitud (° · Sur es negativo):",
            min_value=-90.0,
            max_value=90.0,
            step=0.05,
            format="%.4f",
            key="w_obs_lat",
            on_change=cb_obs_manual,
        )
        m_col2.number_input(
            "Longitud (° · Oeste es negativo):",
            min_value=-180.0,
            max_value=180.0,
            step=0.05,
            format="%.4f",
            key="w_obs_lon",
            on_change=cb_obs_manual,
        )
        m_col3.number_input(
            "Huso horario local (UTC):",
            min_value=-12.0,
            max_value=14.0,
            step=0.5,
            format="%+.1f",
            key="w_obs_utc",
            on_change=cb_obs_manual,
        )

        st.markdown(
            """
            <div class="em-utc-box">
              <strong>🕒 ¿Qué es la hora UTC y cómo usarla?</strong><br>
              <strong>UTC</strong> (<em>Tiempo Universal Coordinado</em>) es el reloj único de referencia planetaria —sin cambios de horario
              de verano ni de invierno— que utiliza la astronomía mundial para registrar cualquier fenómeno en el mismo instante sin importar el país.
              <strong>Estación Magallanes (Punta Arenas)</strong> opera todo el año en <strong>UTC-3</strong> (tres horas menos que el reloj UTC;
              por ejemplo, las <code>03:00 UTC</code> corresponden a las <code>00:00</code> en Magallanes). Si observas desde otra región, el buscador
              superior detecta tu huso UTC vigente de forma automática, o bien puedes ajustarlo manualmente (por ejemplo: Chile continental en invierno
              <code>-4.0</code> y en verano <code>-3.0</code>; Argentina <code>-3.0</code>; México central <code>-6.0</code>; España peninsular
              <code>+1.0</code> en invierno y <code>+2.0</code> en verano).
            </div>
            """,
            unsafe_allow_html=True,
        )

    return obs_nom_act, obs_lat_act, obs_lon_act, obs_utc_act, utc_etiq


# =====================================================================
# BARRA LATERAL: IDENTIDAD, TAMAÑO DE LETRA, NAVEGACIÓN Y FILTROS
# =====================================================================
try:
    st.sidebar.image("logo.jpeg", width="stretch")
except Exception:
    pass

st.sidebar.markdown(
    "<div style='text-align:center;font-size:0.9rem;color:#94a3b8;margin-bottom:8px;'>"
    "Punta Arenas · 53°09' S, 70°54' W</div>",
    unsafe_allow_html=True,
)
st.sidebar.markdown("[⬅️ Portada Estación Magallanes](https://www.estacionmagallanes.org)")

if st.sidebar.button("🔄 Sincronizar Radar", width="stretch"):
    st.cache_data.clear()
    st.rerun()

st.sidebar.markdown("**🔤 Tamaño de letra**")
st.sidebar.radio(
    "Tamaño de letra:",
    ["Pequeña", "Normal", "Grande"],
    key="cfg_fuente",
    horizontal=True,
    label_visibility="collapsed",
)

st.sidebar.divider()
st.sidebar.markdown("### 🧭 Navegación")
vista = st.sidebar.radio(
    "Sección activa:",
    VISTAS,
    key="cfg_vista",
    label_visibility="collapsed",
)

if vista in VISTAS_CON_FILTROS:
    for sufijo in ["modo", "fecha", "inicio", "fin", "busqueda", "tipo", "red"]:
        if f"w_{sufijo}" not in st.session_state:
            st.session_state[f"w_{sufijo}"] = st.session_state[f"cfg_{sufijo}"]
    if st.session_state.get("w_tipo") not in OPCIONES_TIPO:
        st.session_state["w_tipo"] = OPCIONES_TIPO[0]

    st.sidebar.divider()
    st.sidebar.markdown("### ⚡ Atajos Rápidos")
    c_p1, c_p2 = st.sidebar.columns(2)
    c_p1.button("Hoy", on_click=cb_preset_hoy, use_container_width=True)
    c_p2.button("7 días", on_click=cb_preset_7dias, use_container_width=True)
    c_p3, c_p4 = st.sidebar.columns(2)
    c_p3.button("TNS (7d)", on_click=cb_preset_tns, use_container_width=True)
    c_p4.button("Limpiar", on_click=cb_preset_limpiar, use_container_width=True)

    st.sidebar.markdown("### 🔎 Búsqueda y Filtros")
    st.sidebar.text_input(
        "Buscar objeto, subtipo o red:",
        key="w_busqueda",
        on_change=_actualizar_filtro,
        args=("busqueda",),
        placeholder="Ej: 2026aesr, TDE, SN Ia, ZTF18...",
        help="Al escribir un término, busca en todo el historial ignorando el filtro de fecha.",
    )

    st.sidebar.radio(
        "📅 Alcance Temporal (Hora Magallanes):",
        MODOS_TEMPORALES,
        key="w_modo",
        on_change=_actualizar_filtro,
        args=("modo",),
    )

    if st.session_state["cfg_modo"] == "Día específico":
        st.sidebar.date_input(
            "Fecha:",
            key="w_fecha",
            on_change=_actualizar_filtro,
            args=("fecha",),
        )
    elif st.session_state["cfg_modo"] == "Rango de fechas":
        st.sidebar.date_input(
            "Desde:",
            key="w_inicio",
            on_change=_actualizar_filtro,
            args=("inicio",),
        )
        st.sidebar.date_input(
            "Hasta:",
            key="w_fin",
            on_change=_actualizar_filtro,
            args=("fin",),
        )

    if st.session_state["cfg_busqueda"].strip():
        st.sidebar.caption("🌐 Búsqueda global activa sobre todo el historial.")

    st.sidebar.selectbox(
        "Clasificación Astrofísica:",
        OPCIONES_TIPO,
        key="w_tipo",
        on_change=_actualizar_filtro,
        args=("tipo",),
    )
    st.sidebar.selectbox(
        "Red de Origen:",
        OPCIONES_RED,
        key="w_red",
        on_change=_actualizar_filtro,
        args=("red",),
    )
else:
    st.sidebar.divider()
    st.sidebar.info(
        "Esta vista utiliza controles propios o estadísticas globales de todo el catálogo acumulado."
    )

# =====================================================================
# LECTURA GLOBAL DEL CATÁLOGO Y FILTRADO UNIFICADO EN RAM
# =====================================================================
catalogo_datos = leer_catalogo_maestro()

busqueda_global = st.session_state["cfg_busqueda"].strip()
modo_temporal = st.session_state["cfg_modo"]
fecha_seleccionada = st.session_state["cfg_fecha"]
fecha_inicio = st.session_state["cfg_inicio"]
fecha_fin = st.session_state["cfg_fin"]
if fecha_inicio > fecha_fin:
    fecha_inicio, fecha_fin = fecha_fin, fecha_inicio
filtro_tipo_global = st.session_state["cfg_tipo"]
filtro_red_global = st.session_state["cfg_red"]

tokens_busqueda = [tok for tok in busqueda_global.lower().split() if tok]
catalogo_filtrado = []

for ev in catalogo_datos:
    if not tokens_busqueda:
        fecha_ev = ev.get("_fecha_local")
        if modo_temporal == "Día específico":
            if fecha_ev != fecha_seleccionada:
                continue
        elif modo_temporal == "Rango de fechas":
            if not fecha_ev or not (fecha_inicio <= fecha_ev <= fecha_fin):
                continue

    if tokens_busqueda:
        blob = ev.get("_search_blob", "")
        if not all(tok in blob for tok in tokens_busqueda):
            continue

    if filtro_tipo_global != "👁️ Todos los tipos":
        if ev.get("_cat_ui") != filtro_tipo_global:
            continue

    if filtro_red_global != "🌐 Todas las redes":
        if ev.get("survey") != filtro_red_global:
            continue

    catalogo_filtrado.append(ev)

if busqueda_global:
    q_exact = busqueda_global.lower()
    catalogo_filtrado.sort(
        key=lambda x: (
            1 if str(x.get("oid", "")).strip().lower() == q_exact else 0,
            float(x.get("mjd_deteccion") or 0.0),
        ),
        reverse=True,
    )
else:
    catalogo_filtrado.sort(key=lambda x: float(x.get("mjd_deteccion") or 0.0), reverse=True)

if busqueda_global:
    etiqueta_alcance = f'Búsqueda global: "{busqueda_global}"'
elif modo_temporal == "Día específico":
    etiqueta_alcance = fecha_seleccionada.strftime("%Y-%m-%d")
elif modo_temporal == "Rango de fechas":
    etiqueta_alcance = f"{fecha_inicio.strftime('%Y-%m-%d')} al {fecha_fin.strftime('%Y-%m-%d')}"
else:
    etiqueta_alcance = "Historial Completo"

filtros_extra = []
if filtro_tipo_global != "👁️ Todos los tipos":
    filtros_extra.append(filtro_tipo_global)
if filtro_red_global != "🌐 Todas las redes":
    filtros_extra.append(f"Red: {filtro_red_global}")
sufijo_filtros = f" | {' · '.join(filtros_extra)}" if filtros_extra else ""


# =====================================================================
# VISTA 1: CENTRO DE OPERACIONES
# =====================================================================
if vista == "Centro de Operaciones":
    estado_ztf, icono_ztf, t_ztf = obtener_estado_red("bitacoras/bitacora_ZTF.log")
    estado_lsst, icono_lsst, t_lsst = obtener_estado_red("bitacoras/bitacora_LSST.log")
    estado_tns, icono_tns, t_tns = obtener_estado_red("bitacoras/bitacora_TNS_GLOBAL.log")

    tiempos_validos = [t for t in [t_ztf, t_lsst, t_tns] if t is not None]
    ultimo_pulso = max(tiempos_validos).strftime("%Y-%m-%d %H:%M Local") if tiempos_validos else "Sin registro"

    def clase_pill(est):
        if est == "Operativa":
            return "em-pill em-pill-ok"
        if "Error" in est:
            return "em-pill em-pill-err"
        return "em-pill"

    st.markdown(
        f"""
        <div class="em-hero">
          <div class="em-hero-top">
            <div>
              <div class="em-hero-title">🛰️ Estación Magallanes · Centro de Operaciones</div>
              <p class="em-hero-sub">
                Broker astrofísico independiente y ciencia abierta desde Punta Arenas. Monitoreo automatizado
                de supernovas, núcleos galácticos activos y eventos extremos en las redes ZTF, Vera C. Rubin (LSST) y TNS.
              </p>
            </div>
            <div class="em-pills">
              <span class="{clase_pill(estado_ztf)}">{icono_ztf} ZTF: {estado_ztf}</span>
              <span class="{clase_pill(estado_lsst)}">{icono_lsst} LSST: {estado_lsst}</span>
              <span class="{clase_pill(estado_tns)}">{icono_tns} TNS: {estado_tns}</span>
              <span class="em-pill em-pill-time">🕒 Último ciclo: {ultimo_pulso}</span>
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Conteo único derivado exclusivamente de la categoría canónica (_cat_key)
    conteo_canonico = {k: 0 for k in DEFINICION_CATEGORIAS}
    flares_vip_count = 0
    for e in catalogo_filtrado:
        k = e.get("_cat_key") or clasificar_evento_canonico(e)
        conteo_canonico[k] = conteo_canonico.get(k, 0) + 1
        if k == "FLARE" and e.get("vip", False):
            flares_vip_count += 1

    total_tns = conteo_canonico["SN_TNS"]
    total_cand = conteo_canonico["CANDIDATA"]
    total_novas = conteo_canonico["NOVA"]
    total_agn_blazar = conteo_canonico["AGN"] + conteo_canonico["BLAZAR"]
    total_tdes = conteo_canonico["TDE"]
    total_flares = conteo_canonico["FLARE"]
    total_otros = conteo_canonico["OTROS"]

    nota_otros = f" · Incluye {total_otros} registro(s) en Otros / Revisar" if total_otros > 0 else ""
    st.caption(
        f"Catálogo activo: **{etiqueta_alcance}{sufijo_filtros}** — **{len(catalogo_filtrado)}** evento(s) en vista{nota_otros}."
    )

    sub_flares = f"{flares_vip_count} VIP (exoplanetas)" if flares_vip_count > 0 else "Actividad estelar"
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("✅ Supernovas TNS", str(total_tns), "Confirmadas", delta_color="off")
    c2.metric("🚨 Candidatas", str(total_cand), "ZTF / LSST", delta_color="off")
    c3.metric("💥 Novas", str(total_novas), "Erupción", delta_color="off")
    c4.metric("🕳️ AGN / Blazar", str(total_agn_blazar), "Extragaláctico", delta_color="off")
    c5.metric("🌀 Agujeros Negros", str(total_tdes), "Disrupción TDE", delta_color="off")
    c6.metric("🔥 Flares Estelares", str(total_flares), sub_flares, delta_color="off")

    st.subheader(f"🌌 Mapa Celeste de Detecciones ({len(catalogo_filtrado)} eventos en vista)")

    if catalogo_filtrado:
        modo_mapa = st.radio(
            "Modo de visualización:",
            [
                "🌌 Universo Interactivo (Aladin Todo-Cielo)",
                "📈 Grilla Analítica (Plano Galáctico y Horizonte)",
            ],
            horizontal=True,
            label_visibility="collapsed",
        )

        if modo_mapa.startswith("🌌"):
            limite_aladin = 1500
            eventos_para_aladin = catalogo_filtrado[:limite_aladin]
            if len(catalogo_filtrado) > limite_aladin:
                st.caption(
                    f"Mostrando los {limite_aladin} eventos más recientes en el mapa interactivo del universo para preservar fluidez. "
                    "Cambia a **📈 Grilla Analítica** para inspeccionar el historial completo con WebGL."
                )

            enriquecer = len(eventos_para_aladin) <= 600
            agrupados_aladin = {k: [] for k in ORDEN_CAPAS_MAPA}

            for ev in eventos_para_aladin:
                cat_key = ev.get("_cat_key") or clasificar_evento_canonico(ev)
                ra_v, dec_v = ev.get("ra"), ev.get("dec")
                if ra_v is None or dec_v is None:
                    continue

                dt_local = ev.get("_dt_local")
                fecha_txt = dt_local.strftime("%Y-%m-%d %H:%M Local") if dt_local else "Fecha no disp."
                escudo, z_val, dist_val, _ = extraer_resumen_ficha(ev) if enriquecer else ("", "", "", "")

                agrupados_aladin[cat_key].append(
                    {
                        "ra": round(float(ra_v), 5),
                        "dec": round(float(dec_v), 5),
                        "oid": str(ev.get("oid", "")),
                        "survey": str(ev.get("survey", "")),
                        "vip": bool(ev.get("vip", False)),
                        "analisis": str(ev.get("_analisis_limpio") or ev.get("analisis", "")),
                        "fecha": fecha_txt,
                        "coords": f"RA {float(ra_v):.4f}° | Dec {float(dec_v):.4f}°",
                        "escudo": escudo,
                        "z": z_val,
                        "dist": dist_val,
                    }
                )

            capas_aladin = []
            for cat_key in ORDEN_CAPAS_MAPA:
                if agrupados_aladin[cat_key]:
                    cfg = DEFINICION_CATEGORIAS[cat_key]
                    capas_aladin.append(
                        {
                            "nombre": cfg["mapa"],
                            "color": cfg["color"],
                            "shape": cfg["aladin_shape"],
                            "size": cfg["aladin_size"],
                            "eventos": agrupados_aladin[cat_key],
                        }
                    )

            renderizar_mapa_universo_aladin(capas_aladin, altura_px=640)

        else:
            datos_plotly = {
                cat_key: {
                    "nombre": DEFINICION_CATEGORIAS[cat_key]["mapa"],
                    "ra": [],
                    "dec": [],
                    "text": [],
                    "color": DEFINICION_CATEGORIAS[cat_key]["color"],
                    "symbol": DEFINICION_CATEGORIAS[cat_key]["symbol"],
                }
                for cat_key in ORDEN_CAPAS_MAPA
            }

            enriquecer_con_fichas = len(catalogo_filtrado) <= 600

            for ev in catalogo_filtrado:
                cat_key = ev.get("_cat_key") or clasificar_evento_canonico(ev)
                ra_v, dec_v = ev.get("ra"), ev.get("dec")
                if ra_v is None or dec_v is None:
                    continue

                survey = ev.get("survey", "")
                dt_local = ev.get("_dt_local")
                fecha_txt = dt_local.strftime("%Y-%m-%d %H:%M Local") if dt_local else "Fecha no disp."
                mjd_val = ev.get("mjd_deteccion")
                mjd_str = f"MJD: {float(mjd_val):.4f}" if mjd_val else "MJD: No disp."

                extra_info = ""
                if ev.get("vip", False):
                    extra_info += "<br><b style='color:#ff85c8;'>🌟 Flare VIP (Exoplanetas confirmados)</b>"
                if enriquecer_con_fichas:
                    escudo, z_val, dist_val, _ = extraer_resumen_ficha(ev)
                    if escudo:
                        extra_info += f"<br><b style='color:#ff3333;'>🛡️ Escudo TNS: {escudo}</b>"
                    if z_val:
                        extra_info += f"<br><b>z:</b> {z_val}"
                    if dist_val:
                        extra_info += f"<br><b>D:</b> {dist_val}"

                hover_txt = (
                    f"<b>{ev.get('oid')}</b> [{survey}]<br>"
                    f"{ev.get('_analisis_limpio') or ev.get('analisis')}<br>"
                    f"Fecha: {fecha_txt} | {mjd_str}<br>"
                    f"RA: {float(ra_v):.4f}° | Dec: {float(dec_v):.4f}°{extra_info}"
                )

                datos_plotly[cat_key]["ra"].append(float(ra_v))
                datos_plotly[cat_key]["dec"].append(float(dec_v))
                datos_plotly[cat_key]["text"].append(hover_txt)

            total_puntos_mapa = sum(len(d["ra"]) for d in datos_plotly.values())
            clase_traza = go.Scattergl if total_puntos_mapa > 1000 else go.Scatter
            fig = go.Figure()

            ra_g0, dec_g0 = calcular_curva_galactica(0.0)
            ra_gp, dec_gp = calcular_curva_galactica(10.0)
            ra_gm, dec_gm = calcular_curva_galactica(-10.0)

            fig.add_trace(
                go.Scatter(
                    x=ra_g0,
                    y=dec_g0,
                    mode="lines",
                    name="Plano Galáctico (b=0°, ±10°)",
                    legendgroup="plano_galactico",
                    hoverinfo="skip",
                    line=dict(color="rgba(0, 229, 255, 0.5)", width=1.6, dash="dash"),
                )
            )
            for rx, dy in [(ra_gp, dec_gp), (ra_gm, dec_gm)]:
                fig.add_trace(
                    go.Scatter(
                        x=rx,
                        y=dy,
                        mode="lines",
                        legendgroup="plano_galactico",
                        showlegend=False,
                        hoverinfo="skip",
                        line=dict(color="rgba(0, 229, 255, 0.22)", width=1.0, dash="dot"),
                    )
                )

            fig.add_hrect(y0=DEC_LIMITE_NORTE_PA, y1=90, fillcolor="rgba(255, 190, 0, 0.05)", line_width=0)
            fig.add_hline(
                y=DEC_LIMITE_NORTE_PA,
                line_dash="dot",
                line_color="rgba(255, 204, 0, 0.65)",
                annotation_text="Horizonte Norte Punta Arenas (+36.85°) · Superior no visible desde Magallanes",
                annotation_position="top left",
                annotation_font_color="rgba(255, 214, 102, 0.9)",
                annotation_font_size=12,
            )

            for cat_key in ORDEN_CAPAS_MAPA:
                datos = datos_plotly[cat_key]
                if len(datos["ra"]) > 0:
                    fig.add_trace(
                        clase_traza(
                            x=datos["ra"],
                            y=datos["dec"],
                            mode="markers",
                            name=f"{datos['nombre']} ({len(datos['ra'])})",
                            text=datos["text"],
                            hoverinfo="text",
                            marker=dict(
                                symbol=datos["symbol"],
                                size=14 if cat_key in ("CANDIDATA", "TDE") else 11,
                                color=datos["color"],
                                opacity=0.84,
                                line=dict(width=1, color="white"),
                            ),
                        )
                    )

            fig.update_layout(
                plot_bgcolor="#090c12",
                paper_bgcolor="#090c12",
                font=dict(color="#cbd5e1", size=13),
                height=600,
                xaxis=dict(title="Ascensión Recta (Grados)", range=[0, 360], gridcolor="rgba(255,255,255,0.09)"),
                yaxis=dict(title="Declinación (Grados)", range=[-90, 90], gridcolor="rgba(255,255,255,0.09)"),
                legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="left", x=0),
                margin=dict(l=40, r=40, t=58, b=40),
                hovermode="closest",
            )
            st.plotly_chart(fig, use_container_width=True)

        # ----- BLOQUE DE DESTACADOS DEL PERÍODO -----
        st.divider()
        st.subheader("✨ Destacados de la Selección Activa")

        usados = set()
        tarjetas = []

        sn_tns = next(
            (e for e in catalogo_filtrado if e.get("_cat_key") in ("SN_TNS", "TDE") and e.get("survey") == "TNS_GLOBAL"),
            None,
        )
        if sn_tns:
            usados.add(sn_tns.get("oid"))
            _, z_v, _, d_mly = extraer_resumen_ficha(sn_tns)
            info_dist = f"Distancia aprox.: {d_mly}" if d_mly else (f"z = {z_v}" if z_v else "Confirmación oficial IAU")
            dt_t = sn_tns.get("_dt_local")
            f_txt = dt_t.strftime("%Y-%m-%d %H:%M Local") if dt_t else ""
            tarjetas.append(
                {
                    "clase_css": "em-card em-card-green",
                    "kicker": "Confirmación Oficial TNS",
                    "oid": sn_tns.get("oid"),
                    "cuerpo": f"<strong>{sn_tns.get('_analisis_limpio') or sn_tns.get('_cat_mapa')}</strong><br>{info_dist}<br><span style='color:#94a3b8;'>{f_txt}</span>",
                }
            )

        prioridad = None
        for crit in [
            lambda e: e.get("_cat_key") == "TDE",
            lambda e: e.get("_cat_key") == "FLARE" and e.get("vip", False),
            lambda e: e.get("_cat_key") == "CANDIDATA",
            lambda e: e.get("_cat_key") == "FLARE",
            lambda e: e.get("_cat_key") == "BLAZAR",
        ]:
            prioridad = next((e for e in catalogo_filtrado if e.get("oid") not in usados and crit(e)), None)
            if prioridad:
                break

        if prioridad:
            usados.add(prioridad.get("oid"))
            dt_p = prioridad.get("_dt_local")
            f_txt = dt_p.strftime("%Y-%m-%d %H:%M Local") if dt_p else ""
            etiqueta_vip = " · VIP" if prioridad.get("vip", False) else ""
            tarjetas.append(
                {
                    "clase_css": "em-card em-card-magenta",
                    "kicker": f"Seguimiento Prioritario · {prioridad.get('survey')}{etiqueta_vip}",
                    "oid": prioridad.get("oid"),
                    "cuerpo": f"<strong>{prioridad.get('_cat_mapa')}</strong> — {prioridad.get('_analisis_limpio') or 'Alerta activa'}<br><span style='color:#94a3b8;'>{f_txt}</span>",
                }
            )

        ahora_utc_ref = datetime.now(timezone.utc)
        mejor_sur = None
        mejor_score = (-1, -999.0)
        for e in catalogo_filtrado[:500]:
            if e.get("oid") in usados:
                continue
            ra_e, dec_e = e.get("ra"), e.get("dec")
            if ra_e is None or dec_e is None:
                continue
            obs = calcular_observabilidad_magallanes(float(ra_e), float(dec_e), ahora_utc_ref)
            if not obs["es_observable"]:
                continue
            score = (1 if obs["sobre_horizonte"] else 0, obs["alt_actual_num"] if obs["sobre_horizonte"] else obs["alt_max_num"])
            if score > mejor_score:
                mejor_score = score
                mejor_sur = (e, obs)

        if mejor_sur:
            ev_s, obs_s = mejor_sur
            usados.add(ev_s.get("oid"))
            tarjetas.append(
                {
                    "clase_css": "em-card",
                    "kicker": "Mejor Blanco desde Punta Arenas",
                    "oid": ev_s.get("oid"),
                    "cuerpo": (
                        f"<strong>{ev_s.get('_cat_mapa')}</strong> [{ev_s.get('survey')}]<br>"
                        f"{obs_s['condicion']} · Altura actual: <strong>{obs_s['alt_actual_str']}</strong><br>"
                        f"Culminación: {obs_s['transito_str']} (Máx. {obs_s['alt_max_str']} · {obs_s['masa_aire']})"
                    ),
                }
            )

        if tarjetas:
            cols_t = st.columns(len(tarjetas))
            for idx, (col_t, t_info) in enumerate(zip(cols_t, tarjetas)):
                with col_t:
                    st.markdown(
                        f"""
                        <div class="{t_info['clase_css']}">
                          <div class="em-card-kicker">{t_info['kicker']}</div>
                          <div class="em-card-title">{t_info['oid']}</div>
                          <div class="em-card-body">{t_info['cuerpo']}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    st.button(
                        f"Abrir expediente de {t_info['oid']} →",
                        key=f"btn_dest_{idx}_{t_info['oid']}",
                        on_click=cb_ir_a_expediente,
                        args=(t_info["oid"],),
                        use_container_width=True,
                    )
    else:
        st.info(f"No hay eventos astronómicos registrados para la selección actual ({etiqueta_alcance}{sufijo_filtros}).")


# =====================================================================
# VISTA 2: ALERTAS Y EXPEDIENTES (ANCHO COMPLETO + FICHA TÉCNICA JSON)
# =====================================================================
elif vista == "Alertas y Expedientes":
    st.title("📋 Alertas y Expedientes de Detecciones")
    st.caption(f"Consulta activa: **{etiqueta_alcance}{sufijo_filtros}** — **{len(catalogo_filtrado)}** evento(s) coincidente(s).")

    if catalogo_filtrado:
        with st.expander(f"📑 Tabla rápida de resultados ({len(catalogo_filtrado)} eventos)"):
            filas_tabla = []
            for e in catalogo_filtrado:
                dt_loc = e.get("_dt_local")
                filas_tabla.append(
                    {
                        "Fecha Local": dt_loc.strftime("%Y-%m-%d %H:%M") if dt_loc else "Desconocida",
                        "Objeto": e.get("oid"),
                        "Red": e.get("survey"),
                        "Categoría": e.get("_cat_mapa"),
                        "VIP": "Sí" if e.get("vip") else "No",
                        "Clasificación / Análisis": e.get("_analisis_limpio") or e.get("analisis"),
                        "RA (°)": round(float(e["ra"]), 4) if e.get("ra") is not None else None,
                        "Dec (°)": round(float(e["dec"]), 4) if e.get("dec") is not None else None,
                    }
                )
            st.dataframe(filas_tabla, use_container_width=True, hide_index=True)

        opciones = {}
        permitir_lectura_fichas_sel = len(catalogo_filtrado) <= 600
        for e in catalogo_filtrado:
            survey_origen = e.get("survey", "Desconocido")
            oid_str = str(e.get("oid", ""))
            dt_local = e.get("_dt_local")
            fecha_hora_str = dt_local.strftime("%Y-%m-%d %H:%M Local") if dt_local else "Fecha desc."

            if survey_origen == "TNS_GLOBAL":
                prefijo = "✅ [TNS]"
            elif survey_origen == "ZTF":
                prefijo = "🚨 [ZTF]"
            elif survey_origen == "LSST":
                prefijo = "🚨 [LSST]"
            else:
                prefijo = f"🚨 [{survey_origen}]"

            indicador_espectro = (
                " 🌈 [Espectro]"
                if _tiene_espectro_registrado(e, permitir_lectura_ficha=permitir_lectura_fichas_sel)
                else ""
            )
            indicador_vip = " 🌟 [VIP]" if e.get("vip", False) else ""
            analisis_corto = str(e.get("_analisis_limpio") or "").strip()
            etiqueta_clase = analisis_corto if survey_origen == "TNS_GLOBAL" and analisis_corto else e.get("_cat_mapa")

            clave = f"[{fecha_hora_str}] {prefijo} {oid_str} — {etiqueta_clase}{indicador_vip}{indicador_espectro}"
            opciones[clave] = e

        seleccion = st.selectbox(f"Selecciona un evento ({len(opciones)} encontrados):", list(opciones.keys()))
        evento_actual = opciones[seleccion]

        oid_actual = str(evento_actual.get("oid", ""))
        oid_limpio = sanitizar_oid(oid_actual)
        survey = str(evento_actual.get("survey", ""))
        ra_obj = evento_actual.get("ra")
        dec_obj = evento_actual.get("dec")

        ficha = cargar_ficha_evento(evento_actual)
        obs_pa = (
            calcular_observabilidad_magallanes(float(ra_obj), float(dec_obj))
            if (ra_obj is not None and dec_obj is not None)
            else None
        )
        escudo, z_val, dist_val, dist_mly = extraer_resumen_ficha(evento_actual)
        texto_sintesis = generar_sintesis_ciudadana(evento_actual, obs_pa, escudo, z_val, dist_val, dist_mly)

        # ----- BLOQUE 1: INSIGNIAS, ENLACES EXTERNOS Y SÍNTESIS -----
        insignias_html = [
            f"<span class='em-pill em-pill-time'>{evento_actual.get('_cat_mapa')}</span>",
            f"<span class='em-pill'>Red: {survey}</span>",
        ]
        if survey == "TNS_GLOBAL":
            insignias_html.append("<span class='em-pill em-pill-ok'>✅ Confirmado IAU / TNS</span>")
        if evento_actual.get("vip", False):
            insignias_html.append("<span class='em-pill em-pill-vip'>🌟 Flare VIP · Exoplanetas Confirmados</span>")
        if ficha.get("escudo_tns", {}).get("interceptado"):
            insignias_html.append(
                f"<span class='em-pill em-pill-warn'>🛡️ Escudo TNS: {ficha['escudo_tns'].get('nombre_oficial')}</span>"
            )

        url_tns = ficha.get("escudo_tns", {}).get("url_tns")
        url_alerce = None
        if survey == "ZTF" and oid_actual.startswith("ZTF"):
            url_alerce = f"https://alerce.online/object/{oid_actual}"
        elif survey == "LSST" and oid_actual.isdigit():
            url_alerce = f"https://lsst.alerce.online/object/{oid_actual}?oid={oid_actual}&survey=lsst"

        col_ins, col_links = st.columns([2.4, 1.2])
        with col_ins:
            st.markdown(f"<div class='em-pills' style='margin:6px 0 8px 0;'>{''.join(insignias_html)}</div>", unsafe_allow_html=True)
        with col_links:
            l_cols = st.columns(2 if (url_tns and url_alerce) else 1)
            idx_l = 0
            if url_tns:
                l_cols[idx_l].link_button("🔗 Registro Oficial TNS", url_tns, use_container_width=True)
                idx_l += 1
            if url_alerce:
                l_cols[idx_l].link_button("🔭 Explorador ALeRCE", url_alerce, use_container_width=True)

        st.markdown(
            f"""
            <div class="em-summary-box">
              <div class="em-summary-title">🔭 Síntesis del Evento</div>
              {texto_sintesis}
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.caption(
            "💡 Nota temporal: En eventos confirmados por TNS la fecha de catálogo refleja el reporte oficial TNS; "
            "la fecha de descubrimiento y la última detección fotométrica se detallan en la Ficha Técnica."
        )

        # ----- BLOQUE 2: GUÍA DE APUNTADO, OBSERVABILIDAD Y CAPTURA ASTROFOTOGRÁFICA -----
        if ra_obj is not None and dec_obj is not None:
            st.divider()
            st.subheader("🧭 Guía de Apuntado, Observabilidad y Captura Astrofotográfica")

            coords_j2000 = formatear_coordenadas_j2000(float(ra_obj), float(dec_obj))
            c_coo1, c_coo2 = st.columns(2)
            with c_coo1:
                st.markdown(
                    "**🎯 Coordenadas J2000 · Formato Sexagesimal** "
                    "<span style='color:#94a3b8;font-size:0.88rem;'>(Monturas GoTo, ASIAIR, N.I.N.A., KStars, Stellarium)</span>",
                    unsafe_allow_html=True,
                )
                st.code(coords_j2000["sexagesimal"], language="text")
                st.caption(coords_j2000["sexagesimal_etiqueta"])
            with c_coo2:
                st.markdown(
                    "**📐 Coordenadas J2000 · Grados Decimales** "
                    "<span style='color:#94a3b8;font-size:0.88rem;'>(Plate-Solving, ASTAP, Astrometry.net, catálogos)</span>",
                    unsafe_allow_html=True,
                )
                st.code(coords_j2000["decimal"], language="text")
                st.caption("Usa el ícono de copiado a la derecha de cada recuadro para llevar la posición exacta a tu software.")

            obs_nom_act, obs_lat_act, obs_lon_act, obs_utc_act, utc_etiq = renderizar_panel_ubicacion_observador()

            obs_usr = calcular_observabilidad_completa(
                float(ra_obj),
                float(dec_obj),
                obs_lat_act,
                obs_lon_act,
                obs_utc_act,
            )

            st.caption(
                f"📍 Efemérides calculadas en vivo para **{obs_nom_act}** (`{utc_etiq}` · reloj local del observador: **{obs_usr['hora_local_obs']}**)."
            )

            e1, e2, e3, e4 = st.columns(4)
            e1.metric("Visibilidad Local", obs_usr["condicion"], obs_usr["detalle_cond"], delta_color="off")
            e2.metric("Altura Actual", obs_usr["alt_actual_str"], obs_usr["alt_actual_detalle"], delta_color="off")
            e3.metric("Ventana Oscura Hoy", obs_usr["ventana_noche_str"], obs_usr["ventana_noche_detalle"], delta_color="off")
            e4.metric("Mejor Altura Nocturna", obs_usr["mejor_oscura_str"], obs_usr["mejor_oscura_detalle"], delta_color="off")

            if obs_usr["es_observable"] and obs_usr["culmina_de_dia"]:
                st.caption(
                    f"☀️ **Nota de tránsito:** la culminación teórica ({obs_usr['alt_max_str']} a las {obs_usr['transito_str'].lower()}) "
                    f"ocurre con luz diurna; guía tu sesión por la tarjeta **Mejor Altura Nocturna** ({obs_usr['mejor_oscura_str']})."
                )
            if obs_usr.get("aviso_crepusculo"):
                st.caption(f"🌆 **Condición solar estacional:** {obs_usr['aviso_crepusculo']}")

            guia_inst = evaluar_alcance_instrumental(evento_actual, ficha, obs_usr)
            notas_inst_html = (
                "<ul style='margin:8px 0 0 0;padding-left:18px;'>"
                + "".join(f"<li>{n}</li>" for n in guia_inst["notas"])
                + "</ul>"
                if guia_inst["notas"]
                else ""
            )
            st.markdown(
                f"""
                <div class="{guia_inst['clase_box']}">
                  <div style="font-size:0.82rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#7eeeff;margin-bottom:4px;">
                    📷 Orientación Instrumental y de Captura (Referencia práctica)
                  </div>
                  <div style="margin-bottom:4px;"><strong>{guia_inst['nivel']}</strong> · {guia_inst['ref_mag']}</div>
                  <div>{guia_inst['equipo']}</div>
                  {notas_inst_html}
                  <div style="margin-top:6px;font-size:0.84rem;color:#94a3b8;">
                    El alcance real depende de la oscuridad de cielo (escala Bortle / fase lunar), estabilidad atmosférica (seeing) y tiempo total apilado.
                  </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        # ----- BLOQUE 3: EVIDENCIA OBSERVACIONAL A ANCHO COMPLETO -----
        st.divider()
        st.subheader("📊 Evidencia Fotométrica, Espectroscópica y Celeste")

        spec_ficha = ficha.get("espectroscopia") or {}
        est_ficha = ficha.get("entorno_estelar") or {}

        recurso_grafico = resolver_recurso_imagen(
            f"curva_luz_{oid_limpio}",
            url_preferida=evento_actual.get("img_url"),
            confirmado_en_meta=bool(evento_actual.get("img_url")),
        )
        recurso_halfa = resolver_recurso_imagen(
            f"quimica_halfa_{oid_limpio}",
            url_preferida=spec_ficha.get("ruta_grafico"),
            confirmado_en_meta=bool(evento_actual.get("tiene_espectro") or spec_ficha.get("disponible")),
        )
        recurso_sed = resolver_recurso_imagen(
            f"espectro_sed_{oid_limpio}",
            confirmado_en_meta=(est_ficha.get("sed_enana_roja") is not None),
        )

        if recurso_grafico:
            st.image(recurso_grafico, use_container_width=True)
        else:
            st.info("Curva de luz y carta DSS2 no disponibles para este objeto.")

        if recurso_halfa:
            st.markdown("#### 🌈 Análisis Espectroscópico (Archivo SDSS)")
            st.image(recurso_halfa, use_container_width=True)

            lineas_det = spec_ficha.get("lineas_detectadas") or []
            lineas_esp = spec_ficha.get("lineas_esperadas_sin_senal") or []
            if lineas_det or lineas_esp or spec_ficha.get("clase_sdss"):
                sp_c1, sp_c2 = st.columns(2)
                with sp_c1:
                    tags_det = []
                    for lin in lineas_det:
                        cls_tag = "em-tag-em" if lin.get("estado") == "emision" else "em-tag-abs"
                        etiq = "Emisión" if lin.get("estado") == "emision" else "Absorción"
                        snr_txt = f" · SNR {lin['snr']:+.1f}" if lin.get("snr") is not None else ""
                        tags_det.append(
                            f"<span class='{cls_tag}'>{lin.get('nombre')} ({etiq}{snr_txt})</span>"
                        )
                    cuerpo_det = (
                        f"<div class='em-tag-row'>{''.join(tags_det)}</div>"
                        if tags_det
                        else "<span style='color:#94a3b8;'>No se detectaron líneas con significancia |SNR| ≥ 4 en el ajuste.</span>"
                    )
                    st.markdown(
                        f"<div class='em-ficha-panel'><h4>Líneas Detectadas (Señal Real)</h4>{cuerpo_det}</div>",
                        unsafe_allow_html=True,
                    )
                with sp_c2:
                    tags_esp = [
                        f"<span class='em-tag-exp'>{lin.get('nombre')} ({lin.get('lam_obs')} Å)</span>"
                        for lin in lineas_esp
                    ]
                    cuerpo_esp = (
                        f"<div class='em-tag-row'>{''.join(tags_esp)}</div>"
                        if tags_esp
                        else "<span style='color:#94a3b8;'>Todas las referencias cubiertas presentaron señal o el redshift no está validado.</span>"
                    )
                    st.markdown(
                        f"<div class='em-ficha-panel'><h4>Referencias Esperadas (Sin Señal Clara)</h4>{cuerpo_esp}</div>",
                        unsafe_allow_html=True,
                    )

        if recurso_sed:
            with st.expander("📈 Distribución Espectral de Energía Quiescente (SED histórica)"):
                st.image(recurso_sed, use_container_width=True)

        if ra_obj is not None and dec_obj is not None:
            st.markdown("#### 🌌 Carta de Identificación Celeste Pre-Evento (Aladin Lite)")
            st.caption(
                "🔎 **Cómo reconocer el objeto en tu fotografía:** los mosaicos de archivo (DSS2, Legacy DR10, Pan-STARRS) muestran el cielo "
                "**antes** de la explosión. Compara tu captura apilada usando los encuadres **📷 30'** o **🔭 15'** para ubicar las estrellas vecinas "
                "y luego acerca a **🎯 5'** o **🔍 1.5'**: una supernova o nova aparecerá como un **punto de luz nuevo** dentro del círculo cian central de 15\"."
            )
            renderizar_visor_aladin(
                float(ra_obj),
                float(dec_obj),
                oid_actual,
                altura_px=560,
            )

        # ----- BLOQUE 4: FICHA TÉCNICA DEL EVENTO ANALIZADO -----
        st.divider()
        col_ft_tit, col_ft_btn = st.columns([3, 1])
        with col_ft_tit:
            st.subheader("🗂️ Ficha Técnica del Evento Analizado")
        with col_ft_btn:
            st.download_button(
                "⬇️ Descargar Ficha (JSON)",
                data=json.dumps(ficha, indent=2, ensure_ascii=False),
                file_name=f"FICHA_{oid_limpio}.json",
                mime="application/json",
                use_container_width=True,
            )

        fechas = ficha.get("fechas", {})
        ia = ficha.get("clasificacion_ia", {})
        cin = ficha.get("cinetica", {})
        cosmo = ficha.get("entorno_cosmologico", {})
        est = ficha.get("entorno_estelar", {})
        spec = ficha.get("espectroscopia", {})
        esc_info = ficha.get("escudo_tns", {})

        mjd_cat = fechas.get("mjd_catalogo") or evento_actual.get("mjd_deteccion")
        mjd_fot = fechas.get("mjd_ultima_fotometria")
        dt_cat_loc = mjd_a_local(mjd_cat)
        dt_fot_loc = mjd_a_local(mjd_fot)

        prob_str = f"{ia['probabilidad'] * 100:.1f}%" if isinstance(ia.get("probabilidad"), (int, float)) else None
        clase_ia_str = (
            f"{ia.get('clase_alerce')} ({prob_str})"
            if ia.get("clase_alerce") and prob_str
            else (ia.get("clase_alerce") or "No aplica (confirmación directa)")
        )

        coords_ficha_sex = (
            formatear_coordenadas_j2000(float(ra_obj), float(dec_obj))["sexagesimal"]
            if (ra_obj is not None and dec_obj is not None)
            else None
        )

        f_col1, f_col2 = st.columns(2)

        with f_col1:
            filas_id = [
                ("Identificador", oid_actual),
                ("Categoría Magallanes", evento_actual.get("_cat_mapa")),
                ("Detalle de clasificación", ficha.get("clasificacion_detalle") or evento_actual.get("_analisis_limpio")),
                ("Red de origen", survey),
                ("Red descubridora", ficha.get("red_descubrimiento")),
                ("Coordenadas J2000 (HMS/DMS)", coords_ficha_sex),
                ("Coordenadas J2000 (Grados)", f"RA {float(ra_obj):.5f}° | Dec {float(dec_obj):.5f}°" if (ra_obj is not None and dec_obj is not None) else None),
                ("Clasificación IA (ALeRCE)", clase_ia_str),
                ("Regla física aplicada", ia.get("regla_aplicada")),
                ("Designación TNS", esc_info.get("nombre_oficial") if esc_info.get("nombre_oficial") else "Sin registro IAU"),
            ]
            st.markdown(
                f"<div class='em-ficha-panel'><h4>Identificación y Clasificación</h4>{_html_kv(filas_id)}</div>",
                unsafe_allow_html=True,
            )

            filas_cin = [
                ("Detecciones reales", cin.get("n_detecciones_reales")),
                ("Banda evaluada (intrabanda)", cin.get("banda_evaluada")),
                ("Magnitud pico (AB)", f"{cin['mag_pico']:.2f} mag" if isinstance(cin.get("mag_pico"), (int, float)) else None),
                ("Edad histórica", f"{cin['edad_historica_dias']:.2f} días" if isinstance(cin.get("edad_historica_dias"), (int, float)) else None),
                ("Salto de luminosidad", f"{cin['salto_magnitud']:.2f} mag" if isinstance(cin.get("salto_magnitud"), (int, float)) else None),
                ("Tasa histórica intrabanda", f"{cin['tasa_historica_mag_dia']:.3f} mag/día" if isinstance(cin.get("tasa_historica_mag_dia"), (int, float)) else None),
                ("Tasa reciente intrabanda", f"{cin['tasa_reciente_mag_dia']:.3f} mag/día" if isinstance(cin.get("tasa_reciente_mag_dia"), (int, float)) else None),
                ("Decaimiento rápido (<2 d)", "Sí" if cin.get("decaimiento_rapido_detectado") else "No detectado"),
            ]
            st.markdown(
                f"<div class='em-ficha-panel'><h4>Cinética Fotométrica</h4>{_html_kv(filas_cin)}</div>",
                unsafe_allow_html=True,
            )

        with f_col2:
            filas_crono = [
                ("Fecha de catálogo (Local)", dt_cat_loc.strftime("%Y-%m-%d %H:%M Local") if dt_cat_loc else None),
                ("Actualización oficial TNS", fechas.get("actualizacion_tns_utc")),
                ("Fecha de descubrimiento", fechas.get("descubrimiento_utc")),
                (
                    "Última detección fotométrica",
                    f"{dt_fot_loc.strftime('%Y-%m-%d %H:%M Local')} ({mjd_a_utc_str(mjd_fot)} · MJD {float(mjd_fot):.4f})"
                    if (dt_fot_loc and mjd_fot is not None)
                    else "Sin curva fotométrica en ALeRCE",
                ),
                ("Emisión de ficha", fechas.get("emision_ficha_utc")),
            ]
            st.markdown(
                f"<div class='em-ficha-panel'><h4>Cronología del Evento</h4>{_html_kv(filas_crono)}</div>",
                unsafe_allow_html=True,
            )

            es_estelar = evento_actual.get("_cat_key") in ("FLARE", "NOVA")
            if es_estelar:
                planetas = est.get("exoplanetas") or []
                if planetas:
                    txt_planetas = "; ".join(
                        f"{p.get('nombre')} ({p.get('masa_m_tierra')} M⊕, P={p.get('periodo_dias')} d)"
                        for p in planetas
                    )
                elif est.get("tiene_exoplanetas") is False:
                    txt_planetas = "Sin exoplanetas confirmados (radio 60\")"
                else:
                    txt_planetas = "No evaluado o catálogo NASA sin respuesta"

                filas_ent = [
                    ("Contraparte en catálogo", est.get("contraparte_catalogo") or "Sin coincidencia SIMBAD"),
                    ("Distancia estelar", est.get("distancia_estelar")),
                    ("Sistema planetario (NASA)", txt_planetas),
                    ("Distinción VIP", "Sí — Flare con exoplanetas confirmados" if evento_actual.get("vip") else "No"),
                    ("Evaluación SED quiescente", est.get("sed_estado")),
                ]
                titulo_ent = "Contexto Estelar y Planetario"
            else:
                z_show = f"{cosmo['redshift']:.5f}" if isinstance(cosmo.get("redshift"), (int, float)) else "Desconocido"
                sep_gal = (
                    f" ({cosmo['separacion_galaxia_arcsec']:.2f}\")"
                    if isinstance(cosmo.get("separacion_galaxia_arcsec"), (int, float))
                    else ""
                )
                filas_ent = [
                    ("Galaxia anfitriona", f"{cosmo.get('galaxia_anfitriona') or 'Desconocida'}{sep_gal}"),
                    ("Corrimiento al rojo (z)", z_show),
                    ("Fuente de redshift", cosmo.get("fuente_redshift")),
                    ("Distancia Hubble (Mpc)", cosmo.get("distancia_hubble_mpc")),
                    ("Distancia Hubble (Años luz)", cosmo.get("distancia_hubble_mly")),
                ]
                titulo_ent = "Contexto Extragaláctico y Cosmológico"

            if spec.get("disponible"):
                clase_sp = spec.get("clase_sdss") or "Sin clase"
                if spec.get("subclase_sdss"):
                    clase_sp = f"{clase_sp} ({spec['subclase_sdss']})"
                z_sp = (
                    f"{spec['redshift_sdss']:.5f} ± {spec['z_err_sdss']:.5f}"
                    if (isinstance(spec.get("redshift_sdss"), (int, float)) and isinstance(spec.get("z_err_sdss"), (int, float)))
                    else (f"{spec['redshift_sdss']:.5f}" if isinstance(spec.get("redshift_sdss"), (int, float)) else "No validado")
                )
                ew_sp = f"{spec['ew_halfa_rest']:.2f} Å (reposo)" if isinstance(spec.get("ew_halfa_rest"), (int, float)) else "Fuera de cobertura / N/A"
                filas_ent.extend(
                    [
                        ("Espectro archivo SDSS", f"{clase_sp} · ZWARNING={spec.get('zwarning')}"),
                        ("Redshift SDSS (vacío)", z_sp),
                        ("EW H-alfa (reposo)", ew_sp),
                    ]
                )
            elif spec.get("nota"):
                filas_ent.append(("Espectroscopía", spec.get("nota")))

            st.markdown(
                f"<div class='em-ficha-panel'><h4>{titulo_ent}</h4>{_html_kv(filas_ent)}</div>",
                unsafe_allow_html=True,
            )
    else:
        st.info(f"No hay alertas registradas para la selección actual ({etiqueta_alcance}{sufijo_filtros}).")


# =====================================================================
# VISTA 3: PLANIFICADOR NOCTURNO DE CAPTURA (FILTRADO POR EQUIPO Y OSCURIDAD)
# =====================================================================
elif vista == "Planificador Nocturno":
    st.title("🔭 Planificador Nocturno de Captura")
    st.markdown(
        "Agenda práctica para responder **¿a qué fenómenos transitorios puedo apuntar mi telescopio esta noche?**. "
        "A diferencia del archivo general de *Alertas y Expedientes*, esta vista evalúa la **ventana real de oscuridad solar** "
        "de tu ubicación y filtra los blancos según la **capacidad fotométrica de tu equipo**, descartando objetos diurnos o "
        "fuentes demasiado débiles para tu apertura."
    )

    obs_nom_pl, obs_lat_pl, obs_lon_pl, obs_utc_pl, utc_etiq_pl = renderizar_panel_ubicacion_observador()

    PERFILES_EQUIPO = {
        "🔭 Nivel 1 (≤ 14.5 mag) · Compactos / Teleobjetivos (50–80 mm)": 14.5,
        "📷 Nivel 2 (≤ 17.5 mag) · Aficionado medio (80–150 mm)": 17.5,
        "🌌 Nivel 3 (≤ 19.5 mag) · Astrofotografía profunda (150–280 mm)": 19.5,
        "🏛️ Nivel 4 (Sin límite) · Incluye cielo profundo (> 19.5 mag / LSST)": 99.0,
    }
    VENTANAS_PLAN = {
        "Últimas 48 horas": 2,
        "Últimos 7 días": 7,
        "Últimos 15 días (recomendado)": 15,
        "Últimos 30 días": 30,
        "Últimos 60 días": 60,
    }
    ALTURAS_MIN_PLAN = {
        "≥ 30° (Óptima · Masa de aire X ≤ 2.0)": 30.0,
        "≥ 20° (Recomendada · Masa de aire X ≤ 2.9)": 20.0,
        "≥ 10° (Horizonte bajo despejado)": 10.0,
        "> 0° (Cualquier altura en oscuridad)": 0.1,
    }

    p_c1, p_c2, p_c3, p_c4 = st.columns([1.45, 1.05, 1.2, 1.1])
    perfil_sel = p_c1.selectbox(
        "Capacidad de equipo / Límite de brillo:",
        list(PERFILES_EQUIPO.keys()),
        index=2,
    )
    ventana_sel = p_c2.selectbox(
        "Actividad reciente del evento:",
        list(VENTANAS_PLAN.keys()),
        index=2,
    )
    alt_min_sel = p_c3.selectbox(
        "Altura mínima durante la noche:",
        list(ALTURAS_MIN_PLAN.keys()),
        index=1,
    )
    clase_pl = p_c4.selectbox("Tipo de fenómeno:", OPCIONES_TIPO, index=0)

    o_c1, o_c2 = st.columns([1.4, 2.0])
    orden_pl = o_c1.radio(
        "Ordenar agenda por:",
        ["Más brillantes primero", "Mayor altura nocturna", "Cronológico en la noche"],
        horizontal=True,
    )
    incluir_sin_mag = o_c2.checkbox(
        "Incluir confirmaciones TNS sin magnitud local registrada (verificar brillo en enlace TNS)",
        value=True,
    )

    mag_limite = PERFILES_EQUIPO[perfil_sel]
    dias_ventana = VENTANAS_PLAN[ventana_sel]
    alt_min_req = ALTURAS_MIN_PLAN[alt_min_sel]

    ventana_obs_pl = calcular_ventana_nocturna_observador(obs_lat_pl, obs_lon_pl, obs_utc_pl)
    fecha_corte_pl = hora_magallanes - timedelta(days=dias_ventana)

    st.caption(
        f"📍 Sesión calculada para **{obs_nom_pl}** (`{utc_etiq_pl}` · hora local del observador: **{ventana_obs_pl['hora_local_obs']}**)."
    )
    if ventana_obs_pl.get("aviso_crepusculo"):
        st.caption(f"🌆 **Condición solar estacional:** {ventana_obs_pl['aviso_crepusculo']}")

    candidatos_plan = []
    descartados_por_brillo = 0
    evaluados_ficha = 0
    MAX_EVAL_FICHAS = 1000

    if ventana_obs_pl["pasos_oscuros"]:
        for ev in catalogo_datos:
            ra_e, dec_e = ev.get("ra"), ev.get("dec")
            if ra_e is None or dec_e is None:
                continue
            dt_ev = ev.get("_dt_local")
            if not dt_ev or dt_ev < fecha_corte_pl:
                continue
            if clase_pl != "👁️ Todos los tipos" and ev.get("_cat_ui") != clase_pl:
                continue

            ra_f = float(ra_e)
            dec_f = float(dec_e)
            # Descarte geométrico instantáneo antes de evaluar pasos horarios o leer JSON
            alt_max_teo = 90.0 - abs(obs_lat_pl - dec_f)
            if alt_max_teo < alt_min_req:
                continue

            eval_noc = evaluar_objeto_en_ventana_oscura(ra_f, dec_f, ventana_obs_pl, incluir_traza=False)
            h_noc = eval_noc["alt_oscura_max"]
            if h_noc is None or h_noc < alt_min_req:
                continue

            if evaluados_ficha >= MAX_EVAL_FICHAS:
                break
            evaluados_ficha += 1

            oid_str = str(ev.get("oid", ""))
            oid_l = sanitizar_oid(oid_str)
            fot = obtener_fotometria_planificador(oid_l)
            mag_p = fot["mag_pico"]
            es_tns = str(ev.get("survey", "")) == "TNS_GLOBAL"

            if isinstance(mag_p, (int, float)):
                if mag_p > mag_limite:
                    descartados_por_brillo += 1
                    continue
            else:
                if mag_limite < 90.0 and not (incluir_sin_mag and es_tns):
                    descartados_por_brillo += 1
                    continue

            niv_info = clasificar_nivel_instrumental(mag_p)
            coords_j = formatear_coordenadas_j2000(ra_f, dec_f)
            candidatos_plan.append(
                {
                    "ev": ev,
                    "oid": oid_str,
                    "ra": ra_f,
                    "dec": dec_f,
                    "coords": coords_j,
                    "mag_pico": mag_p,
                    "banda": fot["banda"],
                    "n_det": fot["n_det"],
                    "eval_noc": eval_noc,
                    "niv_info": niv_info,
                }
            )

    if orden_pl == "Más brillantes primero":
        candidatos_plan.sort(
            key=lambda item: (
                0 if isinstance(item["mag_pico"], (int, float)) else 1,
                item["mag_pico"] if isinstance(item["mag_pico"], (int, float)) else 99.9,
                -(item["eval_noc"]["alt_oscura_max"] or 0.0),
            )
        )
    elif orden_pl == "Mayor altura nocturna":
        candidatos_plan.sort(
            key=lambda item: (
                -(item["eval_noc"]["alt_oscura_max"] or 0.0),
                item["mag_pico"] if isinstance(item["mag_pico"], (int, float)) else 99.9,
            )
        )
    else:
        candidatos_plan.sort(
            key=lambda item: (
                item["eval_noc"]["k_mejor"] if item["eval_noc"]["k_mejor"] is not None else 9999,
                item["mag_pico"] if isinstance(item["mag_pico"], (int, float)) else 99.9,
            )
        )

    n_capturables = len(candidatos_plan)
    con_mag = [c for c in candidatos_plan if isinstance(c["mag_pico"], (int, float))]
    if con_mag:
        mas_brillante = min(con_mag, key=lambda c: c["mag_pico"])
        kpi_brillo_val = f"{mas_brillante['mag_pico']:.2f} mag"
        kpi_brillo_sub = mas_brillante["oid"]
    else:
        kpi_brillo_val = "—"
        kpi_brillo_sub = "Sin magnitud local"

    if candidatos_plan:
        mejor_alt_item = max(candidatos_plan, key=lambda c: c["eval_noc"]["alt_oscura_max"] or 0.0)
        h_top = mejor_alt_item["eval_noc"]["alt_oscura_max"]
        x_top = mejor_alt_item["eval_noc"]["masa_aire_oscura"]
        kpi_alt_val = f"{h_top:.1f}°"
        kpi_alt_sub = f"{mejor_alt_item['oid']} · X = {x_top:.2f}" if x_top else mejor_alt_item["oid"]
    else:
        kpi_alt_val = "—"
        kpi_alt_sub = "Sin blancos en rango"

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("🌙 Ventana Oscura Hoy", ventana_obs_pl["ventana_noche_str"], ventana_obs_pl["ventana_noche_detalle"], delta_color="off")
    k2.metric("🎯 Blancos en Rango", str(n_capturables), f"{descartados_por_brillo} filtrados por brillo débil", delta_color="off")
    k3.metric("⭐ Blanco Más Brillante", kpi_brillo_val, kpi_brillo_sub, delta_color="off")
    k4.metric("🏔️ Mejor Altura Nocturna", kpi_alt_val, kpi_alt_sub, delta_color="off")

    st.divider()

    if not ventana_obs_pl["pasos_oscuros"]:
        st.warning(
            "En las próximas 24 horas no se registra una ventana de oscuridad solar suficiente para la latitud seleccionada (régimen de sol de medianoche)."
        )
    elif candidatos_plan:
        # ----- GRÁFICO DE TRAYECTORIAS NOCTURNAS DE LOS BLANCOS PRIORITARIOS -----
        top_trazas = candidatos_plan[:8]
        fig_noc = go.Figure()
        paleta_trazas = ["#00e5ff", "#22c55e", "#ff2a9d", "#eab308", "#a855f7", "#38bdf8", "#fb923c", "#f43f5e"]

        for idx_t, item in enumerate(top_trazas):
            tr = evaluar_objeto_en_ventana_oscura(item["ra"], item["dec"], ventana_obs_pl, incluir_traza=True)
            mag_lbl = f"{item['mag_pico']:.1f}m" if isinstance(item["mag_pico"], (int, float)) else "TNS"
            fig_noc.add_trace(
                go.Scatter(
                    x=tr["traza_tiempos"],
                    y=tr["traza_alturas"],
                    mode="lines",
                    name=f"{item['oid']} ({mag_lbl})",
                    line=dict(color=paleta_trazas[idx_t % len(paleta_trazas)], width=2.3),
                    hovertemplate=(
                        f"<b>{item['oid']}</b> ({item['ev'].get('_cat_mapa')})<br>"
                        "Hora local: %{x}<br>Altura: %{y:.1f}°<extra></extra>"
                    ),
                )
            )

        fig_noc.add_hline(
            y=alt_min_req,
            line_dash="dot",
            line_color="rgba(250, 204, 21, 0.7)",
            annotation_text=f"Altura mínima seleccionada ({alt_min_req:.0f}°)",
            annotation_position="top left",
            annotation_font_color="#fde047",
            annotation_font_size=12,
        )
        fig_noc.update_layout(
            title=f"📈 Curvas de Altura durante la Ventana Oscura (Top {len(top_trazas)} blancos de la agenda)",
            plot_bgcolor="#0e1420",
            paper_bgcolor="#0e1420",
            font=dict(color="#dbe4ee", size=12.5),
            height=360,
            margin=dict(l=40, r=30, t=48, b=36),
            xaxis=dict(title=f"Hora Local del Observador ({utc_etiq_pl})", gridcolor="rgba(255,255,255,0.08)"),
            yaxis=dict(title="Altura sobre el horizonte (°)", range=[0, 92], gridcolor="rgba(255,255,255,0.08)"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
            hovermode="x unified",
        )
        st.plotly_chart(fig_noc, use_container_width=True)

        # ----- TABLA DE APUNTADO J2000 + EXPORTACIÓN CSV -----
        limite_agenda = 200
        if len(candidatos_plan) > limite_agenda:
            st.caption(f"Mostrando los primeros {limite_agenda} blancos de {len(candidatos_plan)} en rango.")

        filas_agenda = []
        for item in candidatos_plan[:limite_agenda]:
            ev_i = item["ev"]
            en_i = item["eval_noc"]
            mag_p = item["mag_pico"]
            banda_i = f" ({item['banda']})" if item["banda"] else ""
            mag_str = f"{mag_p:.2f}{banda_i}" if isinstance(mag_p, (int, float)) else "Ver TNS"
            min_20 = en_i["minutos_utiles_20"]
            h_u, m_u = divmod(min_20, 60)
            tiempo_20_str = f"{h_u}h {m_u:02d}m" if min_20 > 0 else "—"
            dt_opt = en_i["dt_mejor_loc"].strftime("%H:%M") if en_i["dt_mejor_loc"] else "—"
            x_str = f"{en_i['masa_aire_oscura']:.2f}" if en_i["masa_aire_oscura"] is not None else "—"

            filas_agenda.append(
                {
                    "Objeto": item["oid"],
                    "Fenómeno": ev_i.get("_cat_mapa"),
                    "Red": ev_i.get("survey"),
                    "Mag. Pico": mag_str,
                    "Equipo Sugerido": item["niv_info"]["etiqueta_tabla"],
                    "Hora Óptima": dt_opt,
                    "Alt. Nocturna Máx.": f"{en_i['alt_oscura_max']:.1f}° ({en_i['card_mejor']})",
                    "Masa Aire (X)": x_str,
                    "Tiempo ≥ 20°": tiempo_20_str,
                    "RA J2000 (HMS)": item["coords"]["ra_hms"],
                    "Dec J2000 (DMS)": item["coords"]["dec_dms"],
                }
            )

        col_ag_tit, col_ag_csv = st.columns([2.8, 1.2])
        with col_ag_tit:
            st.subheader(f"📋 Agenda de Apuntado J2000 ({len(filas_agenda)} blancos)")
        with col_ag_csv:
            buf_csv = io.StringIO()
            if filas_agenda:
                writer = csv.DictWriter(buf_csv, fieldnames=list(filas_agenda[0].keys()))
                writer.writeheader()
                writer.writerows(filas_agenda)
            st.download_button(
                "⬇️ Descargar Plan Nocturno (.csv)",
                data=buf_csv.getvalue().encode("utf-8-sig"),
                file_name=f"plan_nocturno_magallanes_{hoy_local.strftime('%Y%m%d')}.csv",
                mime="text/csv",
                use_container_width=True,
            )

        st.dataframe(filas_agenda, use_container_width=True, hide_index=True)

        st.subheader("🔎 Abrir Carta Pre-Evento y Expediente Completo")
        opciones_salto_pl = {}
        for item in candidatos_plan[:150]:
            mag_et = f"{item['mag_pico']:.2f} mag" if isinstance(item["mag_pico"], (int, float)) else "Mag. en TNS"
            en_i = item["eval_noc"]
            hr_et = en_i["dt_mejor_loc"].strftime("%H:%M") if en_i["dt_mejor_loc"] else "—"
            et = (
                f"{item['oid']} — {item['ev'].get('_cat_mapa')} · {mag_et} | "
                f"Mejor hora: {hr_et} (Alt. {en_i['alt_oscura_max']:.1f}°) | {item['coords']['sexagesimal']}"
            )
            opciones_salto_pl[et] = item["oid"]

        col_s1, col_s2 = st.columns([3.1, 1.0])
        et_elegida = col_s1.selectbox("Selecciona un objetivo de tu plan nocturno:", list(opciones_salto_pl.keys()))
        oid_elegido = opciones_salto_pl[et_elegida]
        col_s2.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
        col_s2.button(
            "Abrir expediente y Aladin →",
            on_click=cb_ir_a_expediente,
            args=(oid_elegido,),
            use_container_width=True,
        )
    else:
        msg_base = (
            f"No se encontraron blancos dentro del límite fotométrico seleccionado (**{perfil_sel}**) "
            f"que superen **{alt_min_req:.0f}°** de altura en oscuridad durante **{ventana_sel.lower()}**."
        )
        if descartados_por_brillo > 0:
            msg_base += (
                f" Se filtraron **{descartados_por_brillo} fuente(s) más débiles** (por ejemplo, detecciones profundas > 19.5 mag "
                "del Observatorio Vera C. Rubin / LSST). Puedes ampliar la ventana temporal a **30 o 60 días** para buscar "
                "supernovas recientes aún brillantes, o cambiar el selector a **Nivel 4 (Sin límite)** si deseas explorar cielo profundo."
            )
        st.info(msg_base)


# =====================================================================
# VISTA 4: BITÁCORAS DEL SISTEMA
# =====================================================================
elif vista == "Bitácoras del Sistema":
    st.title("📜 Bitácoras y Salud del Sistema")
    st.caption(
        "El motor de patrullaje opera en tiempo universal (UTC). Esta vista convierte automáticamente cada registro a hora local de Punta Arenas (UTC-3)."
    )

    def parse_logs_con_timezone(ruta_log, red_name, red_code):
        parsed = []
        contenido = leer_archivo_texto(ruta_log)
        if not contenido:
            return parsed

        for linea in contenido.split("\n"):
            if "-> Procesadas" in linea or "===" in linea or not linea.strip():
                continue
            try:
                if linea.startswith("["):
                    fecha_hora_str = linea[1:20]
                    mensaje = linea[22:].strip()
                    dt_utc = datetime.strptime(fecha_hora_str, "%Y-%m-%d %H:%M:%S")
                    dt_local = dt_utc - timedelta(hours=3)

                    parsed.append(
                        {
                            "timestamp_sort": dt_local,
                            "fecha_date": dt_local.date(),
                            "fecha_local": dt_local.strftime("%Y-%m-%d"),
                            "hora_local": dt_local.strftime("%H:%M"),
                            "hora_utc": dt_utc.strftime("%H:%M"),
                            "msg": mensaje,
                            "red": red_name,
                            "red_code": red_code,
                        }
                    )
            except Exception:
                pass
        return parsed

    logs_ztf = parse_logs_con_timezone("bitacoras/bitacora_ZTF.log", "ZTF (Norte)", "ZTF")
    logs_lsst = parse_logs_con_timezone("bitacoras/bitacora_LSST.log", "LSST / Rubin (Sur)", "LSST")
    logs_tns = parse_logs_con_timezone("bitacoras/bitacora_TNS_GLOBAL.log", "TNS Global (Confirmaciones)", "TNS_GLOBAL")

    def agrupar_en_ciclos(logs):
        ciclos_agrupados = []
        ciclo_actual = None
        for log in logs:
            if "APUNTANDO TELESCOPIO" in log["msg"]:
                if ciclo_actual is not None:
                    ciclos_agrupados.append(ciclo_actual)
                ciclo_actual = {
                    "red": log["red"],
                    "red_code": log["red_code"],
                    "fecha_date": log["fecha_date"],
                    "fecha_local": log["fecha_local"],
                    "inicio_local": log["hora_local"],
                    "inicio_utc": log["hora_utc"],
                    "timestamp_sort": log["timestamp_sort"],
                    "logs": [log],
                    "candidatos": 0,
                    "errores": 0,
                }
            else:
                if ciclo_actual is None:
                    ciclo_actual = {
                        "red": log["red"],
                        "red_code": log["red_code"],
                        "fecha_date": log["fecha_date"],
                        "fecha_local": log["fecha_local"],
                        "inicio_local": log["hora_local"],
                        "inicio_utc": log["hora_utc"],
                        "timestamp_sort": log["timestamp_sort"],
                        "logs": [],
                        "candidatos": 0,
                        "errores": 0,
                    }
                ciclo_actual["logs"].append(log)

            msg_low = log["msg"].lower()
            if "procesando evento de interés" in msg_low or "descargando ficha" in msg_low or "reclasificado" in msg_low:
                ciclo_actual["candidatos"] += 1
            if "error" in msg_low or "denegado" in msg_low or "timeout" in msg_low:
                ciclo_actual["errores"] += 1

        if ciclo_actual is not None:
            ciclos_agrupados.append(ciclo_actual)
        return ciclos_agrupados

    todos_los_ciclos = agrupar_en_ciclos(logs_ztf) + agrupar_en_ciclos(logs_lsst) + agrupar_en_ciclos(logs_tns)
    todos_los_ciclos.sort(key=lambda x: x["timestamp_sort"], reverse=True)

    ciclos_filtrados = []
    for c in todos_los_ciclos:
        if filtro_red_global != "🌐 Todas las redes" and c["red_code"] != filtro_red_global:
            continue

        if tokens_busqueda:
            texto_ciclo = (c["red"] + " " + " ".join(l["msg"] for l in c["logs"])).lower()
            if not all(tok in texto_ciclo for tok in tokens_busqueda):
                continue
        else:
            if modo_temporal == "Día específico" and c["fecha_date"] != fecha_seleccionada:
                continue
            if modo_temporal == "Rango de fechas" and not (fecha_inicio <= c["fecha_date"] <= fecha_fin):
                continue

        ciclos_filtrados.append(c)

    total_patrullajes = len(ciclos_filtrados)
    total_candidatos = sum(c["candidatos"] for c in ciclos_filtrados)
    total_errores = sum(c["errores"] for c in ciclos_filtrados)

    st.subheader(f"📊 Métricas de Patrullaje ({etiqueta_alcance})")
    col1, col2, col3 = st.columns(3)
    col1.metric("📡 Ciclos de Patrullaje", str(total_patrullajes))
    col2.metric("🌌 Alertas Analizadas", str(total_candidatos))
    col3.metric("🚨 Incidentes de Red", str(total_errores))
    st.divider()

    st.subheader("⏱️ Secuencia Operativa")
    limite_visualizacion = 80
    if len(ciclos_filtrados) > limite_visualizacion:
        st.caption(f"Mostrando los {limite_visualizacion} ciclos más recientes de {len(ciclos_filtrados)} encontrados.")

    if ciclos_filtrados:
        for ciclo in ciclos_filtrados[:limite_visualizacion]:
            with st.container():
                color_red = "🔵" if "ZTF" in ciclo["red"] else ("🟠" if "LSST" in ciclo["red"] else "🟣")
                st.markdown(
                    f"#### {color_red} [{ciclo['fecha_local']} · {ciclo['inicio_local']} Local | {ciclo['inicio_utc']} UTC] {ciclo['red']}"
                )

                if ciclo["errores"] > 0:
                    st.error(
                        f"⚠️ **Incidentes detectados:** {ciclo['errores']} aviso(s) de conexión | ⚡ {ciclo['candidatos']} alertas evaluadas."
                    )
                elif ciclo["candidatos"] > 0:
                    st.success(
                        f"✅ Ciclo operativo sin errores | ⚡ **{ciclo['candidatos']} eventos procesados**."
                    )
                else:
                    st.info("💤 Ciclo completado sin nuevos eventos ni errores.")

                with st.expander("👨‍💻 Auditar Registro Técnico (Modo Terminal)"):
                    log_text = "".join(
                        f"[{log['hora_local']} Local | {log['hora_utc']} UTC] {log['msg']}\n"
                        for log in ciclo["logs"]
                    )
                    st.code(log_text, language="text")
                st.write("---")
    else:
        st.warning(f"El observatorio no registró patrullajes para la selección actual ({etiqueta_alcance}).")


# =====================================================================
# VISTA 5: ARQUITECTURA Y CIENCIA ABIERTA (RADIOGRAFÍA VIVA)
# =====================================================================
elif vista == "Arquitectura y Ciencia Abierta":
    st.title("🔭 Arquitectura y Ciencia Abierta")
    st.markdown(
        "**Estación Magallanes** es un nodo independiente de monitoreo astrofísico y ciencia ciudadana que opera de manera "
        "automatizada desde **Punta Arenas, Chile (53° 09' S, 70° 54' W)**. Su propósito es transformar corrientes de alertas "
        "de grandes sondeos internacionales en expedientes verificados, fichas técnicas abiertas, cartas ópticas y telemetría "
        "para investigadores, observadores aficionados y público general."
    )

    st.subheader("📊 Radiografía Viva del Catálogo Histórico")

    total_hist = len(catalogo_datos)
    total_tns_hist = sum(1 for e in catalogo_datos if e.get("_cat_key") == "SN_TNS")
    total_obs_sur = sum(
        1
        for e in catalogo_datos
        if e.get("dec") is not None and float(e["dec"]) <= DEC_LIMITE_NORTE_PA
    )
    pct_sur = (100.0 * total_obs_sur / total_hist) if total_hist > 0 else 0.0

    fechas_validas = [e["_fecha_local"] for e in catalogo_datos if e.get("_fecha_local") is not None]
    rango_hist = (
        f"{min(fechas_validas).strftime('%Y-%m-%d')} → {max(fechas_validas).strftime('%Y-%m-%d')}"
        if fechas_validas
        else "Sin datos"
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Eventos Registrados", f"{total_hist:,}".replace(",", "."), "Catálogo maestro acumulado", delta_color="off")
    m2.metric("Supernovas Confirmadas", f"{total_tns_hist:,}".replace(",", "."), "Validadas en TNS / IAU", delta_color="off")
    m3.metric("Observables desde Magallanes", f"{pct_sur:.1f}%", f"{total_obs_sur:,} eventos (Dec ≤ +36.85°)".replace(",", "."), delta_color="off")
    m4.metric("Cobertura Temporal", f"{len(set(fechas_validas))} días", rango_hist, delta_color="off")

    if total_hist > 0:
        col_g1, col_g2 = st.columns([1.25, 1])

        conteo_clases = {}
        color_por_etiqueta = {}
        for e in catalogo_datos:
            k = e.get("_cat_key") or clasificar_evento_canonico(e)
            cfg = DEFINICION_CATEGORIAS[k]
            et = cfg["mapa"]
            conteo_clases[et] = conteo_clases.get(et, 0) + 1
            color_por_etiqueta[et] = cfg["color"]
        clases_ord = sorted(conteo_clases.items(), key=lambda x: x[1])

        fig_clases = go.Figure(
            go.Bar(
                x=[v for _, v in clases_ord],
                y=[k for k, _ in clases_ord],
                orientation="h",
                marker=dict(
                    color=[color_por_etiqueta.get(k, "#38bdf8") for k, _ in clases_ord],
                    line=dict(color="#090c12", width=1),
                ),
                text=[f"{v:,}".replace(",", ".") for _, v in clases_ord],
                textposition="outside",
            )
        )
        fig_clases.update_layout(
            title="Distribución Acumulada por Categoría",
            plot_bgcolor="#0e1420",
            paper_bgcolor="#0e1420",
            font=dict(color="#dbe4ee", size=13),
            height=330,
            margin=dict(l=20, r=45, t=48, b=30),
            xaxis=dict(gridcolor="rgba(255,255,255,0.08)", title="Cantidad de eventos"),
            yaxis=dict(gridcolor="rgba(255,255,255,0.04)"),
        )
        col_g1.plotly_chart(fig_clases, use_container_width=True)

        conteo_redes = {}
        for e in catalogo_datos:
            r = str(e.get("survey", "OTRA"))
            conteo_redes[r] = conteo_redes.get(r, 0) + 1
        redes_ord = sorted(conteo_redes.items(), key=lambda x: x[1], reverse=True)
        colores_redes = {"ZTF": "#00e5ff", "LSST": "#ff2a9d", "TNS_GLOBAL": "#22c55e"}

        fig_redes = go.Figure(
            go.Pie(
                labels=[k for k, _ in redes_ord],
                values=[v for _, v in redes_ord],
                hole=0.52,
                marker=dict(colors=[colores_redes.get(k, "#94a3b8") for k, _ in redes_ord]),
                textinfo="label+percent",
            )
        )
        fig_redes.update_layout(
            title="Participación por Red de Origen",
            plot_bgcolor="#0e1420",
            paper_bgcolor="#0e1420",
            font=dict(color="#dbe4ee", size=13),
            height=330,
            margin=dict(l=20, r=20, t=48, b=20),
            showlegend=False,
        )
        col_g2.plotly_chart(fig_redes, use_container_width=True)

    st.divider()

    st.subheader("⚙️ Arquitectura del Flujo Operativo")
    st.markdown(
        """
        <div class="em-pipeline">
          <div class="em-stage">
            <div class="em-stage-num">ETAPA 1</div>
            <div class="em-stage-title">Sondeos Globales</div>
            <div class="em-stage-desc">Consulta automatizada hora a hora sobre alertas de <strong>ZTF</strong> (hemisferio norte), <strong>Vera C. Rubin / LSST</strong> (hemisferio sur) y confirmaciones oficiales <strong>TNS / IAU</strong>.</div>
          </div>
          <div class="em-stage">
            <div class="em-stage-num">ETAPA 2</div>
            <div class="em-stage-title">Filtrado en Memoria</div>
            <div class="em-stage-desc">El motor <code>hunter.py</code> descarta en memoria los objetos ya evaluados para procesar únicamente eventos nuevos o reclasificados sin sobrecargar las redes externas.</div>
          </div>
          <div class="em-stage">
            <div class="em-stage-num">ETAPA 3</div>
            <div class="em-stage-title">IA, Cinética y Espectroscopía</div>
            <div class="em-stage-desc">Integración con <strong>ALeRCE</strong>, evaluación cinética intrabanda con cuatro compuertas físicas, cruce con SIMBAD/Gaia/NED y análisis espectroscópico calibrado en vacío sobre archivo SDSS.</div>
          </div>
          <div class="em-stage">
            <div class="em-stage-num">ETAPA 4</div>
            <div class="em-stage-title">Escudo TNS</div>
            <div class="em-stage-desc">Verificación cruzada automática contra el <strong>Transient Name Server (IAU)</strong> para evitar duplicidades, vincular designaciones oficiales y registrar confirmaciones en su fecha oficial de reporte.</div>
          </div>
          <div class="em-stage">
            <div class="em-stage-num">ETAPA 5</div>
            <div class="em-stage-title">Fichas Abiertas y Difusión</div>
            <div class="em-stage-desc">Publicación continua de <strong>Fichas Técnicas en JSON</strong>, gráficos WebP servidos desde <strong>Cloudflare R2</strong>, <strong>Planificador Nocturno</strong> por apertura instrumental y exploración en <strong>Aladin Lite v3</strong>.</div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.divider()

    st.subheader("📖 Clasificación de Eventos Monitoreados")
    t1, t2, t3 = st.columns(3)

    with t1:
        st.markdown(
            """
            <div class="em-cat-card">
              <h4>🌟 Eventos Estelares</h4>
              <p><strong>Nova / Variable Cataclísmica (CV):</strong> Sistema binario donde una enana blanca acumula gas de su compañera y produce erupciones termonucleares periódicas en su superficie sin destruirse.</p>
              <p><strong>Flare Estelar (Enana Roja):</strong> Llamarada magnética rápida confirmada en una estrella local de baja masa. Recibe la distinción <strong>VIP</strong> cuando existen exoplanetas confirmados en el sistema.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with t2:
        st.markdown(
            """
            <div class="em-cat-card">
              <h4>💥 Explosiones Extragalácticas</h4>
              <p><strong>Supernova (SN Ia / SN II / SN Ibc):</strong> Destrucción explosiva de una estrella por detonación termonuclear de una enana blanca o por colapso gravitacional de una estrella masiva.</p>
              <p><strong>Disrupción de Marea (TDE):</strong> Destrucción de una estrella al cruzar demasiado cerca del horizonte de eventos de un agujero negro supermasivo.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with t3:
        st.markdown(
            """
            <div class="em-cat-card">
              <h4>🕳️ Núcleos Galácticos Activos</h4>
              <p><strong>AGN / Cuásar:</strong> Región central extremadamente luminosa de una galaxia alimentada por la caída de materia hacia un agujero negro supermasivo.</p>
              <p><strong>Blazar:</strong> Núcleo galáctico activo cuyo chorro relativista apunta casi en dirección a la Tierra, generando variaciones rápidas y energéticas.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.divider()

    col_foot1, col_foot2 = st.columns([1.4, 1])
    with col_foot1:
        st.markdown("**Estación Magallanes · Punta Arenas, Chile** (`53° 09' S, 70° 54' W`)")
        st.markdown("Contacto científico y divulgación: `contacto@estacionmagallanes.org`")
    with col_foot2:
        st.link_button(
            "💻 Repositorio Abierto en GitHub",
            "https://github.com/Edgardo-Casanova/estacion-magallanes",
            use_container_width=True,
        )
        st.link_button(
            "🌐 Portal Web Estación Magallanes",
            "https://www.estacionmagallanes.org",
            use_container_width=True,
        )
