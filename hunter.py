"""
=============================================================================
PROYECTO   : Observatorio Automatizado Estación Magallanes
MÓDULO     : hunter.py (El Cazador Multipropósito)
VERSIÓN    : 29.0 (4 COMPUERTAS FÍSICAS, INTRABANDA REAL, CURACIÓN SDSS, FICHA JSON Y R2 WEBP)
=============================================================================
"""

import os
import io
import csv
import time
import math
import signal
import zipfile
import itertools
from pathlib import Path
import pandas as pd
import numpy as np
import requests
import json
import re
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import matplotlib.image as mpimg
import matplotlib.patheffects as path_effects
from alerce.core import Alerce
from datetime import datetime, timedelta, timezone
from astropy.time import Time
from astropy.coordinates import SkyCoord, get_constellation
import astropy.units as u
from astroquery.simbad import Simbad
from astroquery.vizier import Vizier
import pyvo as vo
import warnings
from dotenv import load_dotenv

try:
    from PIL import Image
except ImportError:
    Image = None

from laboratorio import (
    ejecutar_pipeline_magallanes,
    guardar_ficha_json,
    guardar_grafico_memoria as _guardar_grafico_r2,
    sincronizar_pendientes_r2,
    calcular_distancia_hubble,
    sanitizar_oid,
)

warnings.filterwarnings("ignore")
_BASE_DIR_REPO = Path(__file__).resolve().parent
load_dotenv(_BASE_DIR_REPO / ".env")
load_dotenv(_BASE_DIR_REPO.parent / ".env")

# =====================================================================
# CONFIGURACIÓN DEL ENTORNO LOCAL Y CONTROL DE TIMEOUT
# =====================================================================
ARCHIVO_MJD = "tracker_mjd.txt"
ARCHIVO_BOLETIN = "boletin_tns.txt"
ARCHIVO_TRACKER_TNS = "tracker_tns.txt"
CATALOGO_JSON = "catalogo_maestro.json"
ARCHIVO_HISTORIAL = "historial_vistos.json"

TNS_PUBLIC_BASE_URL = "https://www.wis-tns.org/sites/default/files/tns_public_objects"
TNS_GUEST_HEADERS = {
    "User-Agent": 'tns_marker{"tns_id":0,"type":"user","name":"guest"}'
}
CORTE_INICIAL_TDE = "2026-10-20 13:02:00"
CORTE_INICIAL_GENERAL = "2026-11-05 20:30:00"
CORTE_DESCUBRIMIENTO_SN = "2025-01-01"

diccionario_categorias = {
    "ZTF": ["SNIa", "SNIbc", "SNII", "SLSN", "CV/Nova", "QSO", "Blazar", "TDE", "AGN"],
    "LSST": ["SN", "AGN", "VS"],  # Diccionario oficial Stamp Classifier Rubin Beta 20260421
}

for directorio in ["alertas", "data", "bitacoras"]:
    os.makedirs(directorio, exist_ok=True)


class TimeoutException(Exception):
    pass


def manejador_timeout(signum, frame):
    raise TimeoutException("Timeout crítico: El servidor externo no respondió a tiempo.")


# =====================================================================
# 🛰️ ADAPTADORES QUIRÚRGICOS LSST (IA HTMX + FOTOMETRÍA TAP INTRABANDA)
# =====================================================================
def infiltrar_ia_lsst(oid_puro):
    """
    Extrae la clasificación de IA del clúster beta de LSST leyendo el bloque
    JSON embebido en el microservicio HTMX.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    url_htmx = f"https://api-lsst.alerce.online/probability_api/htmx/probabilities/{oid_puro}?survey=lsst"

    try:
        resp = requests.get(url_htmx, headers=headers, timeout=6)
        if resp.status_code == 200:
            match = re.search(
                r'<script id="probabilities-data" type="application/json">(.*?)</script>',
                resp.text,
                re.DOTALL,
            )
            if match:
                datos_crudos = json.loads(match.group(1).strip())
                diccionarios = datos_crudos.get("group_prob_dict", {})
                llave_rubin = next((k for k in diccionarios.keys() if "stamp_classifier_rubin" in k), None)
                if llave_rubin and diccionarios[llave_rubin]:
                    clases = diccionarios[llave_rubin]
                    mejor = max(clases, key=lambda x: x.get("probability", 0))
                    return mejor.get("class_name", None), float(mejor.get("probability", 0.0))
    except Exception:
        pass
    return None, 0.0


def _inferir_banda_lsst_objeto(fila_obj):
    """
    Respaldo cuando la tabla de detecciones no informa la banda individual:
    identifica la banda más brillante reportada en lsst_dia_object.
    """
    mejor_b, mejor_flujo = "r", -1.0
    for b in ("r", "g", "i", "z", "u", "y"):
        col = f"{b}_psffluxmax"
        if col in fila_obj and pd.notna(fila_obj[col]):
            try:
                val = float(fila_obj[col])
                if val > mejor_flujo:
                    mejor_flujo = val
                    mejor_b = b
            except (ValueError, TypeError):
                pass
    return mejor_b


def _banda_a_fid(banda_str):
    b = str(banda_str or "").strip().lower()
    if b in ("u", "g", "1"):
        return 1
    return 2


def obtener_detecciones_lsst(servicio_tap, oid_puro, fila_obj):
    """
    Descarga exclusivamente las detecciones REALES de LSST vía TAP,
    convierte flujos (nJy) a magnitudes AB y preserva la banda fotométrica
    de cada época sin inyectar puntos sintéticos artificiales.
    """
    consulta_con_banda = f"""
    SELECT psfflux, psffluxerr, timeprocessedmjdtai, band
    FROM alerce_tap.lsst_detection
    WHERE oid = {oid_puro}
    ORDER BY timeprocessedmjdtai ASC
    """
    consulta_basica = f"""
    SELECT psfflux, psffluxerr, timeprocessedmjdtai
    FROM alerce_tap.lsst_detection
    WHERE oid = {oid_puro}
    ORDER BY timeprocessedmjdtai ASC
    """
    filas_validas = []
    banda_respaldo = _inferir_banda_lsst_objeto(fila_obj)
    mjd_obj_last = float(fila_obj["lastmjd"]) if pd.notna(fila_obj["lastmjd"]) else Time(datetime.now(timezone.utc)).mjd

    tabla_det = None
    try:
        tabla_det = servicio_tap.search(consulta_con_banda).to_table()
    except Exception:
        try:
            tabla_det = servicio_tap.search(consulta_basica).to_table()
        except Exception:
            tabla_det = None

    if tabla_det is not None and len(tabla_det) > 0:
        tiene_col_band = "band" in [c.lower() for c in tabla_det.colnames]
        col_band_real = next((c for c in tabla_det.colnames if c.lower() == "band"), None) if tiene_col_band else None

        for r in tabla_det:
            flujo = r["psfflux"]
            flujo_err = r["psffluxerr"]
            mjd_det = r["timeprocessedmjdtai"]

            if np.ma.is_masked(flujo) or not np.isfinite(flujo) or float(flujo) <= 0:
                continue
            flujo_f = float(flujo)
            err_f = (
                float(flujo_err)
                if (not np.ma.is_masked(flujo_err) and np.isfinite(flujo_err) and float(flujo_err) > 0)
                else (flujo_f * 0.1)
            )
            mjd_f = float(mjd_det) if (not np.ma.is_masked(mjd_det) and np.isfinite(mjd_det)) else mjd_obj_last

            banda_det = banda_respaldo
            if col_band_real is not None:
                raw_b = r[col_band_real]
                if not np.ma.is_masked(raw_b) and raw_b is not None:
                    b_txt = raw_b.decode("utf-8").strip().lower() if isinstance(raw_b, (bytes, bytearray)) else str(raw_b).strip().lower()
                    if b_txt:
                        banda_det = b_txt

            mag = -2.5 * math.log10(flujo_f) + 31.4
            sigma = (2.5 / math.log(10.0)) * (err_f / flujo_f)

            filas_validas.append(
                {
                    "mjd": mjd_f,
                    "magpsf": mag,
                    "sigmapsf": max(sigma, 0.01),
                    "fid": _banda_a_fid(banda_det),
                    "banda": banda_det,
                }
            )

    if not filas_validas:
        for b in ("r", "g", "i", "z", "u", "y"):
            col_f = f"{b}_psffluxmax"
            if col_f in fila_obj and pd.notna(fila_obj[col_f]) and float(fila_obj[col_f]) > 0:
                flujo_f = float(fila_obj[col_f])
                mag = -2.5 * math.log10(flujo_f) + 31.4
                filas_validas.append(
                    {
                        "mjd": mjd_obj_last,
                        "magpsf": mag,
                        "sigmapsf": 0.05,
                        "fid": _banda_a_fid(b),
                        "banda": b,
                    }
                )
                break

    if not filas_validas:
        return pd.DataFrame()

    df_out = pd.DataFrame(filas_validas).sort_values("mjd").reset_index(drop=True)
    return df_out[["mjd", "magpsf", "sigmapsf", "fid", "banda"]]


# =====================================================================
# ⚙️ MOTOR CINÉTICO ESTRICTAMENTE INTRABANDA (COMPUERTAS 1 Y 2)
# =====================================================================
def calcular_cinetica_intrabanda(det, firstmjd_obj=None):
    """
    Calcula salto de luminosidad, tasas de variación y evidencia de decaimiento
    rápido estrictamente dentro de cada banda fotométrica individual (nunca
    mezclando filtros distintos).
    """
    det_work = det.copy()
    if "banda" not in det_work.columns:
        mapa_ztf = {1: "g", 2: "r", 3: "i"}
        det_work["banda"] = det_work["fid"].apply(lambda f: mapa_ztf.get(int(f), str(f)) if pd.notna(f) else "r")

    n_reales = len(det_work)
    mjd_min_fot = float(det_work["mjd"].min())
    mjd_max_fot = float(det_work["mjd"].max())
    mjd_hist = float(firstmjd_obj) if (firstmjd_obj is not None and pd.notna(firstmjd_obj)) else mjd_min_fot
    edad_dias = max(0.0, mjd_max_fot - mjd_hist)

    mejor_salto = 0.0
    mejor_tasa = 0.0
    mejor_tasa_reciente = 0.0
    banda_evaluada = None
    decaimiento_rapido = False
    bandas_con_multiples = 0

    for banda, df_b in det_work.groupby("banda"):
        df_b = df_b.sort_values("mjd").reset_index(drop=True)
        if len(df_b) < 2:
            continue

        dt_total = float(df_b["mjd"].max() - df_b["mjd"].min())
        if dt_total <= 1e-4:
            continue

        bandas_con_multiples += 1
        idx_pico = int(df_b["magpsf"].idxmin())
        mag_pico_b = float(df_b.loc[idx_pico, "magpsf"])
        mjd_pico_b = float(df_b.loc[idx_pico, "mjd"])
        amp_b = float(df_b["magpsf"].max() - mag_pico_b)

        # Tasa histórica intrabanda
        dias_al_pico = mjd_pico_b - float(df_b["mjd"].min())
        if dias_al_pico > 0.02:
            tasa_b = amp_b / dias_al_pico
        else:
            tasa_b = amp_b / max(dt_total, 0.25)

        # Tasa reciente intrabanda (ventana de 30 días cuando el objeto tiene historial largo)
        tasa_rec_b = tasa_b
        if dt_total > 30.0:
            corte_rec = float(df_b["mjd"].max()) - 30.0
            df_rec = df_b[df_b["mjd"] >= corte_rec]
            df_ant = df_b[df_b["mjd"] < corte_rec]
            if not df_rec.empty and not df_ant.empty:
                salto_rec = float(df_ant["magpsf"].median() - df_rec["magpsf"].min())
                mjd_p_rec = float(df_rec.loc[df_rec["magpsf"].idxmin(), "mjd"])
                dias_p_rec = mjd_p_rec - float(df_rec["mjd"].min())
                if dias_p_rec <= 0.05:
                    dias_p_rec = max(float(df_rec["mjd"].max() - df_rec["mjd"].min()), 0.5)
                tasa_rec_b = (salto_rec / dias_p_rec) if salto_rec > 0 else 0.0

        # Compuerta 2: detección de perfil de llamarada (decaimiento rápido tras el pico en la misma banda)
        df_post = df_b[df_b["mjd"] > mjd_pico_b]
        if not df_post.empty:
            for _, row_p in df_post.iterrows():
                dt_post = float(row_p["mjd"]) - mjd_pico_b
                dmag_caida = float(row_p["magpsf"]) - mag_pico_b
                if dt_post > 0.005 and dt_post <= 2.0 and dmag_caida >= 0.40:
                    if (dmag_caida / dt_post) >= 0.50:
                        decaimiento_rapido = True
                        break

        if amp_b >= mejor_salto:
            mejor_salto = amp_b
            mejor_tasa = tasa_b
            mejor_tasa_reciente = tasa_rec_b
            banda_evaluada = str(banda)

    return {
        "n_detecciones_reales": n_reales,
        "bandas_con_multiples": bandas_con_multiples,
        "banda_evaluada": banda_evaluada,
        "edad_dias": edad_dias,
        "salto_luminosidad": mejor_salto,
        "tasa_acel_historica": mejor_tasa,
        "tasa_acel_reciente": mejor_tasa_reciente,
        "decaimiento_rapido": decaimiento_rapido,
        "mjd_max": mjd_max_fot,
        "mjd_min": mjd_min_fot,
    }


# =====================================================================
# 🛡️ ESCUDO TNS (VERIFICACIÓN DE REGISTRO OFICIAL IAU)
# =====================================================================
def consultar_escudo_tns(nombre_interno):
    TNS_BOT_ID = os.getenv("TNS_BOT_ID")
    TNS_API_KEY = os.getenv("TNS_API_KEY")
    if not TNS_BOT_ID or not TNS_API_KEY:
        return None, None

    headers = {"User-Agent": f'tns_marker{{"tns_id":{TNS_BOT_ID}, "type":"bot", "name":"Magallanes_Bot"}}'}
    payload = {"api_key": TNS_API_KEY, "data": json.dumps({"internal_name": nombre_interno})}

    try:
        respuesta = requests.post("https://www.wis-tns.org/api/get/search", headers=headers, data=payload, timeout=8)
        if respuesta.status_code == 200:
            datos = respuesta.json().get("data", {})
            resultados = datos.get("reply", []) if isinstance(datos, dict) else (datos if isinstance(datos, list) else [])

            if resultados and isinstance(resultados, list) and isinstance(resultados[0], dict):
                hit = resultados[0]
                prefijo = hit.get("prefix", "AT")
                nombre_oficial = hit.get("objname", "")
                return prefijo, f"{prefijo} {nombre_oficial}".strip()
    except Exception:
        pass
    return None, None


# =====================================================================
# FUNCIONES DE ALMACENAMIENTO, R2 WEBP Y MEMORIA DE TAMIZ
# =====================================================================
def guardar_grafico_memoria(fig, ruta_relativa, dpi=150):
    return _guardar_grafico_r2(fig, ruta_relativa, dpi=dpi)


def cargar_catalogo_maestro():
    if os.path.exists(CATALOGO_JSON):
        try:
            with open(CATALOGO_JSON, "r", encoding="utf-8") as f:
                lista = json.load(f)
                return {str(item["oid"]): item for item in lista}
        except Exception:
            pass
    return {}


def guardar_catalogo_maestro(catalogo_dict):
    with open(CATALOGO_JSON, "w", encoding="utf-8") as f:
        json.dump(list(catalogo_dict.values()), f, indent=4, ensure_ascii=False)


def cargar_historial_vistos(mjd_actual, catalogo_dict):
    """
    Carga el registro de objetos ya evaluados (descartados o validados),
    limpia entradas con más de 60 horas (2.5 días) de antigüedad y sincroniza
    con el catálogo maestro actual para evitar reprocesamientos.
    """
    historial = {}
    limite_antiguedad = mjd_actual - 2.5
    if os.path.exists(ARCHIVO_HISTORIAL):
        try:
            with open(ARCHIVO_HISTORIAL, "r", encoding="utf-8") as f:
                datos = json.load(f)
                if isinstance(datos, dict):
                    for k, v in datos.items():
                        try:
                            mjd_val = float(v)
                            if mjd_val >= limite_antiguedad:
                                historial[str(k).strip()] = mjd_val
                        except (ValueError, TypeError):
                            pass
        except Exception:
            pass

    for oid_cat, info_cat in catalogo_dict.items():
        try:
            mjd_det = float(info_cat.get("mjd_deteccion", 0.0))
            if mjd_det >= limite_antiguedad:
                oid_str = str(oid_cat).strip()
                if oid_str not in historial or mjd_det > historial[oid_str]:
                    historial[oid_str] = mjd_det
        except (ValueError, TypeError):
            pass

    return historial


def guardar_historial_vistos(historial_dict):
    try:
        with open(ARCHIVO_HISTORIAL, "w", encoding="utf-8") as f:
            json.dump(historial_dict, f, ensure_ascii=False)
    except Exception:
        pass


def obtener_mjd_rastreo():
    if not os.path.exists(ARCHIVO_MJD):
        return round(Time(datetime.now(timezone.utc) - timedelta(days=2)).mjd, 4)
    with open(ARCHIVO_MJD, "r", encoding="utf-8") as f:
        return round(float(f.read().strip()), 4)


def guardar_mjd_rastreo(mjd):
    with open(ARCHIVO_MJD, "w", encoding="utf-8") as f:
        f.write(str(round(float(mjd), 4)))


def obtener_tracker_tns():
    if not os.path.exists(ARCHIVO_TRACKER_TNS):
        return None
    try:
        with open(ARCHIVO_TRACKER_TNS, "r", encoding="utf-8") as f:
            txt = f.read().strip()
            if len(txt) >= 19:
                return txt[:19]
    except Exception:
        pass
    return None


def guardar_tracker_tns(fecha_utc_str):
    try:
        with open(ARCHIVO_TRACKER_TNS, "w", encoding="utf-8") as f:
            f.write(str(fecha_utc_str).strip())
    except Exception:
        pass


def registrar_log(mensaje, log_file):
    print(mensaje)
    fecha_hora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(f"[{fecha_hora}] {mensaje}\n")


def propagar_epoca_gaia(ra_gaia, dec_gaia, pm_ra, pm_dec, paralaje_mas, mjd_alerta):
    if paralaje_mas is None or paralaje_mas <= 0 or pm_ra is None or pm_dec is None:
        return ra_gaia, dec_gaia
    try:
        dist_pc = 1000.0 / paralaje_mas
        c_gaia = SkyCoord(
            ra=ra_gaia * u.deg,
            dec=dec_gaia * u.deg,
            distance=dist_pc * u.pc,
            pm_ra_cosdec=pm_ra * u.mas / u.yr,
            pm_dec=pm_dec * u.mas / u.yr,
            obstime=Time("2016.0", format="jyear"),
            frame="icrs",
        )
        t_alerta = Time(mjd_alerta, format="mjd")
        c_alerta = c_gaia.apply_space_motion(new_obstime=t_alerta)
        return c_alerta.ra.deg, c_alerta.dec.deg
    except Exception:
        return ra_gaia, dec_gaia


def obtener_datos_astronomicos(coordenadas, mjd_alerta):
    """
    Consulta SIMBAD y astrometría Gaia DR3 proyectada para confirmar contraparte
    estelar, galáctica o cuásar antes de aplicar las compuertas físicas.
    """
    nombre, distancia, tipo, metalicidad = "No catalogada", "Desconocida", "Desconocido", "Desconocida"
    es_cuasar, es_estrella, es_galaxia, es_enana_m_simbad = False, False, False, False
    redshift_simbad = 0.0

    try:
        signal.signal(signal.SIGALRM, manejador_timeout)
        signal.alarm(10)
        custom_simbad = Simbad()
        custom_simbad.TIMEOUT = 8
        custom_simbad.add_votable_fields("plx", "sp", "fe_h", "otype", "rvz_redshift")
        resultado = custom_simbad.query_region(coordenadas, radius=3 * u.arcsec)

        if resultado is not None and len(resultado) > 0:
            raw_name = resultado["MAIN_ID"][0]
            nombre = raw_name.decode("utf-8") if hasattr(raw_name, "decode") else str(raw_name)

            if "OTYPE" in resultado.colnames:
                raw_otype = resultado["OTYPE"][0]
                if not np.ma.is_masked(raw_otype):
                    tipo = raw_otype.decode("utf-8") if hasattr(raw_otype, "decode") else str(raw_otype)
            if "PLX_VALUE" in resultado.colnames:
                plx = resultado["PLX_VALUE"][0]
                if not np.ma.is_masked(plx) and not np.isnan(plx) and float(plx) > 0:
                    distancia = f"~{(1000.0 / float(plx)) * 3.26156:.1f} Años Luz"

            if "RVZ_REDSHIFT" in resultado.colnames:
                raw_z = resultado["RVZ_REDSHIFT"][0]
                if not np.ma.is_masked(raw_z) and not np.isnan(float(raw_z)):
                    redshift_simbad = float(raw_z)

            tipo_upper = str(tipo).upper()
            es_cuasar = any(x in tipo_upper for x in ["QSO", "AGN", "BLAZAR", "BLLAC", "SEYFERT"])
            es_estrella = any(x in tipo_upper for x in ["STAR", "FLARE", "CV", "NOVA", "WHITE DWARF", "V*", "DWARF"])
            es_galaxia = any(x in tipo_upper for x in ["GALAXY", "GLS", "LSB"])
            if any(x in tipo_upper for x in ["M DWARF", "DM", "FLARE STAR", "UV CETI", "ERUPTIVE"]):
                es_enana_m_simbad = True
                es_estrella = True
    except Exception:
        pass
    finally:
        signal.alarm(0)

    if not es_cuasar and not es_estrella and not es_galaxia:
        try:
            signal.signal(signal.SIGALRM, manejador_timeout)
            signal.alarm(12)
            v = Vizier(columns=["RA_ICRS", "DE_ICRS", "pmRA", "pmDE", "Plx", "e_Plx"], catalog="I/355/gaiadr3")
            v.TIMEOUT = 10
            resultado_gaia = v.query_region(coordenadas, radius=15.0 * u.arcsec)
            if len(resultado_gaia) > 0:
                for fila in resultado_gaia[0]:
                    plx_gaia = fila["Plx"]
                    e_plx_gaia = fila["e_Plx"]
                    if not np.ma.is_masked(plx_gaia) and not np.isnan(plx_gaia) and plx_gaia > (3 * e_plx_gaia):
                        ra_futuro, dec_futuro = propagar_epoca_gaia(
                            fila["RA_ICRS"], fila["DE_ICRS"], fila["pmRA"], fila["pmDE"], plx_gaia, mjd_alerta
                        )
                        c_futuro = SkyCoord(ra=ra_futuro * u.deg, dec=dec_futuro * u.deg)
                        if coordenadas.separation(c_futuro) <= 2.0 * u.arcsec:
                            es_estrella = True
                            tipo = "Estrella (Confirmada por Astrometría Gaia DR3 Proyectada)"
                            distancia = f"~{(1000.0 / plx_gaia) * 3.26156:.1f} Años Luz"
                            break
        except Exception:
            pass
        finally:
            signal.alarm(0)

    return (
        nombre,
        distancia,
        tipo,
        metalicidad,
        es_cuasar,
        es_estrella,
        es_galaxia,
        es_enana_m_simbad,
        redshift_simbad,
    )


def obtener_carta_dss2_ram(ra_float, dec_float, fov_arcmin=5.0):
    """
    Descarga directamente en RAM un recorte óptico real en DSS2 Color desde
    CDS HiPS2FITS (Norte arriba, Este a la izquierda) para la carta de búsqueda.
    """
    if ra_float == 0.0 and dec_float == 0.0:
        return None
    url = "https://alasky.cds.unistra.fr/hips-image-services/hips2fits"
    params = {
        "hips": "CDS/P/DSS2/color",
        "width": 500,
        "height": 500,
        "fov": round(fov_arcmin / 60.0, 6),
        "projection": "TAN",
        "coordsys": "icrs",
        "ra": f"{float(ra_float):.6f}",
        "dec": f"{float(dec_float):.6f}",
        "format": "jpg",
    }
    try:
        resp = requests.get(url, params=params, timeout=6)
        if resp.status_code == 200 and len(resp.content) > 2000:
            if Image is not None:
                with Image.open(io.BytesIO(resp.content)) as im:
                    return np.asarray(im.convert("RGB"))
            return mpimg.imread(io.BytesIO(resp.content), format="jpeg")
    except Exception:
        pass
    return None


def graficar_curva(det, id_evento, red_descubridora, ra_float, dec_float, tipo_evento_final="supernova", es_vip=False):
    plt.style.use("dark_background")
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(16, 6.8), gridspec_kw={"width_ratios": [1.2, 1.0]}
    )
    fig.patch.set_facecolor("#0f0f0f")
    ax1.set_facecolor("#1a1a1a")
    ax2.set_facecolor("#1a1a1a")

    color_destaque = (
        "#ff00ff"
        if es_vip
        else ("cyan" if tipo_evento_final in ["supernova", "agn", "blazar", "tde"] else "yellow")
    )

    if det is not None and not det.empty:
        det_plot = det.copy()
        if "fecha_humana" not in det_plot.columns:
            det_plot["fecha_humana"] = Time(det_plot["mjd"].values, format="mjd").to_datetime()
        banda_g, banda_r = det_plot[det_plot["fid"] == 1], det_plot[det_plot["fid"] == 2]
        if not banda_g.empty:
            ax1.errorbar(
                banda_g["fecha_humana"],
                banda_g["magpsf"],
                yerr=banda_g["sigmapsf"],
                fmt="o",
                color="#39ff14",
                alpha=0.7,
                markersize=6,
                label="Banda g / u",
            )
        if not banda_r.empty:
            ax1.errorbar(
                banda_r["fecha_humana"],
                banda_r["magpsf"],
                yerr=banda_r["sigmapsf"],
                fmt="o",
                color="#ff3333",
                alpha=0.7,
                markersize=6,
                label="Banda r / i / z / y",
            )
        det_sorted = det_plot.sort_values(by="mjd")
        etiqueta_ultima = "Detección inicial única" if len(det_sorted) == 1 else "Última detección"
        ax1.scatter(
            det_sorted.iloc[-1]["fecha_humana"],
            det_sorted.iloc[-1]["magpsf"],
            color=color_destaque,
            marker="*",
            s=360,
            edgecolor="white",
            zorder=5,
            label=etiqueta_ultima,
        )
        if len(det_sorted) == 1:
            dt_unica = det_sorted.iloc[0]["fecha_humana"]
            mag_unica = float(det_sorted.iloc[0]["magpsf"])
            ax1.set_xlim(dt_unica - timedelta(days=1), dt_unica + timedelta(days=1))
            ax1.set_ylim(mag_unica + 0.9, mag_unica - 0.9)
            ax1.text(
                0.5,
                0.08,
                "Primera época detectada — Sin segunda detección aún",
                transform=ax1.transAxes,
                color="#cbd5e1",
                fontsize=9.5,
                ha="center",
                bbox=dict(boxstyle="round,pad=0.3", facecolor="#0f141e", edgecolor="#334155", alpha=0.85),
            )
        else:
            ax1.invert_yaxis()

        ax1.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
        ax1.tick_params(axis="x", rotation=45)
        ax1.set_xlabel("Fecha de Observación (UTC)", color="lightgray")
        ax1.set_ylabel("Magnitud Aparente (AB)", color="lightgray")
        ax1.legend(facecolor="#0f0f0f", edgecolor="gray")
    else:
        ax1.text(
            0.5,
            0.62,
            "FOTOMETRÍA NO DISPONIBLE EN ALERCE",
            color="#ffcc00",
            fontsize=17,
            ha="center",
            va="center",
            fontweight="bold",
        )
        ax1.text(
            0.5,
            0.44,
            "Registro confirmado en el Transient Name Server (TNS).",
            color="lightgray",
            fontsize=11.5,
            ha="center",
            va="center",
        )
        ax1.set_xticks([])
        ax1.set_yticks([])

    ax1.set_title(f"Telemetría Fotométrica: {id_evento}", color="white", pad=14)
    ax1.grid(True, linestyle="-", color="#333333", alpha=0.7)

    try:
        coordenadas = SkyCoord(ra=ra_float * u.degree, dec=dec_float * u.degree, frame="icrs")
        constelacion = get_constellation(coordenadas)
    except Exception:
        constelacion = "Desconocida"

    fov_arcmin = 5.0
    mitad_fov = fov_arcmin / 2.0
    imagen_dss2 = obtener_carta_dss2_ram(ra_float, dec_float, fov_arcmin=fov_arcmin)
    sombra_texto = [path_effects.withStroke(linewidth=2.5, foreground="black")]

    if imagen_dss2 is not None:
        ax2.imshow(imagen_dss2, extent=[-mitad_fov, mitad_fov, -mitad_fov, mitad_fov], origin="upper")
        ax2.set_xlim(-mitad_fov, mitad_fov)
        ax2.set_ylim(-mitad_fov, mitad_fov)
        ax2.set_aspect("equal", adjustable="box")

        gap, largo = 0.20, 0.68
        for x0, x1, y0, y1 in [(-largo, -gap, 0, 0), (gap, largo, 0, 0), (0, 0, -largo, -gap), (0, 0, gap, largo)]:
            ax2.plot([x0, x1], [y0, y1], color="black", linewidth=3.2, zorder=6)
            ax2.plot([x0, x1], [y0, y1], color=color_destaque, linewidth=1.8, zorder=7)

        ax2.plot([-2.25, -1.25], [-2.18, -2.18], color="black", linewidth=4.0, zorder=6)
        ax2.plot([-2.25, -1.25], [-2.18, -2.18], color="white", linewidth=2.2, zorder=7)
        t_esc = ax2.text(-1.75, -1.98, "1' (60\")", color="white", fontsize=9, fontweight="bold", ha="center", zorder=8)
        t_esc.set_path_effects(sombra_texto)

        cx, cy = 2.15, -2.18
        ax2.annotate("", xy=(cx, cy + 0.56), xytext=(cx, cy), arrowprops=dict(arrowstyle="->", color="white", lw=1.8), zorder=8)
        ax2.annotate("", xy=(cx - 0.56, cy), xytext=(cx, cy), arrowprops=dict(arrowstyle="->", color="white", lw=1.8), zorder=8)
        tn = ax2.text(cx, cy + 0.64, "N", color="white", fontsize=9, fontweight="bold", ha="center", va="bottom", zorder=8)
        te = ax2.text(cx - 0.65, cy, "E", color="white", fontsize=9, fontweight="bold", ha="center", va="center", zorder=8)
        tn.set_path_effects(sombra_texto)
        te.set_path_effects(sombra_texto)

        ax2.text(
            2.34,
            2.30,
            f"DSS2 Color · {red_descubridora}",
            color="#f0f0f0",
            fontsize=8.5,
            ha="right",
            va="top",
            zorder=8,
            bbox=dict(boxstyle="round,pad=0.25", facecolor="#000000", alpha=0.68, edgecolor="#555555"),
        )
        ax2.set_xticks([-2, -1, 0, 1, 2])
        ax2.set_yticks([-2, -1, 0, 1, 2])
        ax2.set_xticklabels(["+2'", "+1'", "0'", "-1'", "-2'"])
        ax2.set_yticklabels(["-2'", "-1'", "0'", "+1'", "+2'"])
        ax2.set_title(f"Carta de Búsqueda en {constelacion} (5' × 5')", color="white", pad=14)
        ax2.set_xlabel(f"RA {ra_float:.5f}° | Dec {dec_float:.5f}° (N↑ E←)", color="lightgray")
        ax2.set_ylabel("Desplazamiento Angular (arcmin)", color="lightgray")
        ax2.grid(True, linestyle=":", color="white", alpha=0.22)
    else:
        ax2.scatter(ra_float, dec_float, color=color_destaque, marker="+", s=450, linewidths=2.5, label=f"Posición {red_descubridora}")
        ax2.set_xlim(ra_float + 0.15, ra_float - 0.15)
        ax2.set_ylim(dec_float - 0.15, dec_float + 0.15)
        ax2.set_aspect("equal", adjustable="box")
        ax2.set_title(f"Coordenadas en {constelacion}", color="white", pad=14)
        ax2.set_xlabel("Ascensión Recta (RA)", color="lightgray")
        ax2.set_ylabel("Declinación (Dec)", color="lightgray")
        ax2.legend(facecolor="#0f0f0f", edgecolor="gray", loc="upper right")
        ax2.grid(True, linestyle=":", color="#444444")

    titulo_vip = (
        "[FLARE VIP · SISTEMA CON EXOPLANETAS]"
        if es_vip
        else f"Reporte Astronómico: {tipo_evento_final.upper()}"
    )
    plt.tight_layout(rect=[0, 0.02, 1.0, 0.92])
    plt.suptitle(titulo_vip, fontsize=19, color=color_destaque, fontweight="bold", y=0.98)

    ruta_grafico = f"data/curva_luz_{sanitizar_oid(id_evento)}.webp"
    return guardar_grafico_memoria(fig, ruta_grafico, dpi=150)


# =====================================================================
# 📡 SINCRONIZACIÓN AUTOMÁTICA TNS EN RAM (CSV PÚBLICOS + RESPALDO MANUAL)
# =====================================================================
def clasificar_tipo_tns(clasificacion_str):
    """
    Filtra las clases objetivo confirmadas en TNS:
    - TDE -> "tde"
    - CV / Nova -> "nova"
    - SN / SLSN (excluyendo Impostor-SN) -> "supernova"
    """
    tu = str(clasificacion_str or "").strip().upper()
    if not tu:
        return None
    if "TDE" in tu:
        return "tde"
    if "CV" in tu or "NOVA" in tu:
        return "nova"
    if (tu.startswith("SN") or tu.startswith("SLSN")) and "IMPOSTOR" not in tu:
        return "supernova"
    return None


def parsear_fecha_tns_a_mjd(fecha_str):
    try:
        txt = str(fecha_str or "").strip()
        if len(txt) >= 19:
            dt = datetime.strptime(txt[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            return float(Time(dt).mjd)
    except Exception:
        pass
    return None


def iterar_zip_tns_en_ram(contenido_bytes):
    """
    Descomprime en RAM un ZIP de TNS y entrega fila por fila como diccionario,
    omitiendo de forma segura la línea de rango horario y los bloques vacíos.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(contenido_bytes)) as zf:
            nombres = zf.namelist()
            if not nombres:
                return
            with zf.open(nombres[0]) as raw_f:
                texto = io.TextIOWrapper(raw_f, encoding="utf-8", errors="ignore")
                primera = texto.readline()
                if not primera:
                    return
                if "objid" in primera.lower():
                    flujo = itertools.chain([primera], texto)
                else:
                    segunda = texto.readline()
                    if not segunda or "objid" not in segunda.lower():
                        return
                    flujo = itertools.chain([segunda], texto)
                for fila in csv.DictReader(flujo):
                    yield fila
    except Exception:
        return


def descargar_bloque_tns_con_reintento(sesion, url, timeout=12, max_reintentos=3):
    """
    Descarga un archivo público de TNS tolerando límites de ráfaga (HTTP 429)
    y fallos transitorios de servidor (HTTP 5xx).
    """
    ultimo_codigo = None
    for intento in range(max_reintentos):
        try:
            resp = sesion.get(url, timeout=timeout)
            ultimo_codigo = resp.status_code
            if resp.status_code == 200:
                return resp.content, 200
            if resp.status_code == 429 or resp.status_code >= 500:
                espera_hdr = resp.headers.get("Retry-After")
                try:
                    espera = float(espera_hdr) if espera_hdr else (2.5 * (intento + 1))
                except (ValueError, TypeError):
                    espera = 2.5 * (intento + 1)
                time.sleep(min(max(espera, 1.5), 15.0))
                continue
            return None, resp.status_code
        except Exception:
            ultimo_codigo = "EXC"
            time.sleep(2.0 * (intento + 1))
    return None, ultimo_codigo


def registrar_evento_tns_en_catalogo(
    client,
    catalogo_dict,
    indice_por_codigo,
    log_file,
    prefijo,
    objname,
    ra_float,
    dec_float,
    redshift,
    clasificacion,
    tipo_evento_tns,
    descubridor,
    fecha_desc="",
    fecha_mod="",
    nombres_internos_str="",
):
    """
    Registra una confirmación oficial IAU/TNS:
    - Descarga fotometría ALeRCE si existe para graficar la curva de luz.
    - Asigna como fecha de catálogo (mjd_deteccion) la fecha de actualización
      oficial en TNS (fecha_mod), preservando la fecha de descubrimiento y la
      última detección fotométrica dentro de alertas/FICHA_{oid}.json.
    """
    prefijo_limpio = str(prefijo or "").strip()
    if not prefijo_limpio:
        if tipo_evento_tns == "tde":
            prefijo_limpio = "TDE"
        elif tipo_evento_tns == "supernova":
            prefijo_limpio = "SN"
        else:
            prefijo_limpio = "AT"

    id_evento = f"{prefijo_limpio} {objname}".strip()
    oid_archivo = sanitizar_oid(id_evento)
    codigo_lower = str(objname).strip().lower()

    clave_previa = indice_por_codigo.get(codigo_lower)
    if clave_previa and clave_previa in catalogo_dict:
        if catalogo_dict[clave_previa].get("survey") == "TNS_GLOBAL":
            registrar_log(
                f"[*] {id_evento} ya existe ({clave_previa}). Actualizando reclasificación a {clasificacion}...",
                log_file,
            )
        else:
            registrar_log(
                f"[*] {id_evento} detectado previamente como {clave_previa}. Promoviendo a Confirmado TNS.",
                log_file,
            )

    registrar_log(f"Descargando ficha técnica oficial para {id_evento} ({clasificacion})...", log_file)
    print(f"    [+] Procesando confirmación oficial IAU: {id_evento} | {clasificacion}")

    try:
        z_float = float(redshift) if (redshift is not None and str(redshift).strip() != "") else None
        if z_float is not None and (not np.isfinite(z_float) or z_float <= 0.0):
            z_float = None
    except (ValueError, TypeError):
        z_float = None

    rango_mpc, rango_mly = calcular_distancia_hubble(z_float)

    det = None
    mjd_ultima_fot = None
    try:
        if ra_float != 0.0 or dec_float != 0.0:
            signal.signal(signal.SIGALRM, manejador_timeout)
            signal.alarm(15)

            candidatos_alerce = client.query_objects(ra=ra_float, dec=dec_float, radius=10, format="pandas")
            if candidatos_alerce is not None and not candidatos_alerce.empty:
                if "lastmjd" in candidatos_alerce.columns:
                    candidatos_alerce = candidatos_alerce.sort_values(by="lastmjd", ascending=False)

                oid_tns = candidatos_alerce.iloc[0]["oid"]
                oid_tns = oid_tns.decode("utf-8") if isinstance(oid_tns, bytes) else str(oid_tns)
                det = client.query_detections(oid=oid_tns, format="pandas")
                if det is not None and not det.empty:
                    det = det.dropna(subset=["magpsf", "mjd"])
                    if not det.empty:
                        mjd_ultima_fot = float(det["mjd"].max())

            signal.alarm(0)
    except TimeoutException:
        registrar_log(f"   [-] Aviso: ALeRCE no entregó fotometría para {id_evento} a tiempo. Omitiendo curva.", log_file)
    except Exception as e:
        registrar_log(f"   [-] Fallo menor en extracción fotométrica para {id_evento}: {e}", log_file)
    finally:
        signal.alarm(0)

    url_img_tns = None
    try:
        url_img_tns = graficar_curva(det, id_evento, descubridor, ra_float, dec_float, tipo_evento_final=tipo_evento_tns)
    except Exception:
        pass

    # Regla temporal oficial TNS: fecha de catálogo = actualización/reporte TNS
    mjd_catalogo = (
        parsear_fecha_tns_a_mjd(fecha_mod)
        or parsear_fecha_tns_a_mjd(fecha_desc)
        or mjd_ultima_fot
        or float(Time(datetime.now(timezone.utc)).mjd)
    )

    url_tns = f"https://www.wis-tns.org/object/{objname}"
    ficha_tns = {
        "version_ficha": "2.0",
        "oid": id_evento,
        "red_origen": "TNS_GLOBAL",
        "red_descubrimiento": descubridor if (descubridor and descubridor != "None") else "No reportada",
        "categoria_final": tipo_evento_tns,
        "clasificacion_detalle": clasificacion,
        "vip_exoplanetas": False,
        "coordenadas": {
            "ra_deg": round(float(ra_float), 6),
            "dec_deg": round(float(dec_float), 6),
        },
        "fechas": {
            "emision_ficha_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "descubrimiento_utc": f"{fecha_desc} UTC" if fecha_desc else None,
            "actualizacion_tns_utc": f"{fecha_mod} UTC" if fecha_mod else None,
            "mjd_ultima_fotometria": mjd_ultima_fot,
            "mjd_catalogo": float(mjd_catalogo),
        },
        "clasificacion_ia": {
            "clase_alerce": None,
            "probabilidad": None,
            "regla_aplicada": "Confirmación espectroscópica oficial IAU / TNS",
        },
        "cinetica": {
            "n_detecciones_reales": int(len(det)) if (det is not None and not det.empty) else 0,
            "banda_evaluada": None,
            "edad_historica_dias": None,
            "salto_magnitud": None,
            "tasa_historica_mag_dia": None,
            "tasa_reciente_mag_dia": None,
            "decaimiento_rapido_detectado": False,
            "mag_pico": round(float(det["magpsf"].min()), 2) if (det is not None and not det.empty) else None,
        },
        "escudo_tns": {
            "interceptado": False,
            "nombre_oficial": id_evento,
            "url_tns": url_tns,
        },
        "entorno_cosmologico": {
            "galaxia_anfitriona": "Ver registro TNS" if tipo_evento_tns != "nova" else "Vía Láctea (entorno local)",
            "separacion_galaxia_arcsec": None,
            "redshift": round(z_float, 5) if z_float is not None else None,
            "fuente_redshift": "TNS / IAU" if z_float is not None else None,
            "distancia_hubble_mpc": rango_mpc,
            "distancia_hubble_mly": rango_mly,
        },
        "entorno_estelar": {
            "distancia_estelar": "Desconocida",
            "contraparte_catalogo": None,
            "tiene_exoplanetas": None,
            "exoplanetas": [],
            "sed_enana_roja": None,
            "sed_estado": "No aplica",
        },
        "espectroscopia": {
            "disponible": False,
            "fuente": "TNS / IAU",
            "nota": "Clasificación espectroscópica confirmada en el Transient Name Server.",
            "lineas_detectadas": [],
            "lineas_esperadas_sin_senal": [],
        },
    }
    guardar_ficha_json(ficha_tns, oid_archivo)

    try:
        tiene_espectro_prev = bool(catalogo_dict.get(id_evento, {}).get("tiene_espectro", False))

        if clave_previa and clave_previa != id_evento:
            catalogo_dict.pop(clave_previa, None)

        if nombres_internos_str:
            for nom_int in str(nombres_internos_str).split(","):
                nom_limpio = nom_int.strip()
                if nom_limpio and nom_limpio != id_evento and nom_limpio in catalogo_dict:
                    if catalogo_dict[nom_limpio].get("survey") != "TNS_GLOBAL":
                        catalogo_dict.pop(nom_limpio, None)

        catalogo_dict[id_evento] = {
            "oid": id_evento,
            "ra": float(ra_float),
            "dec": float(dec_float),
            "tipo": tipo_evento_tns,
            "survey": "TNS_GLOBAL",
            "analisis": clasificacion,
            "vip": False,
            "tiene_espectro": tiene_espectro_prev,
            "mjd_deteccion": float(mjd_catalogo),
            "img_url": url_img_tns,
        }
        indice_por_codigo[codigo_lower] = id_evento
        return True
    except Exception as e:
        registrar_log(f"[!] Error al inyectar {id_evento} al catálogo JSON: {e}", log_file)
        return False


def consultar_tns_sur(client, catalogo_dict):
    log_file = "bitacoras/bitacora_TNS_GLOBAL.log"
    ahora_utc = datetime.now(timezone.utc)
    ahora_utc_str = ahora_utc.strftime("%Y-%m-%d %H:%M:%S")

    indice_por_codigo = {}
    for k_oid in list(catalogo_dict.keys()):
        codigo_base = str(k_oid).strip().split()[-1].lower()
        if codigo_base:
            if codigo_base not in indice_por_codigo or catalogo_dict[k_oid].get("survey") == "TNS_GLOBAL":
                indice_por_codigo[codigo_base] = k_oid

    def ya_confirmado_sin_cambios(objname, clasificacion):
        clave = indice_por_codigo.get(str(objname).strip().lower())
        if not clave or clave not in catalogo_dict:
            return False
        info = catalogo_dict[clave]
        if info.get("survey") != "TNS_GLOBAL":
            return False
        return str(info.get("analisis", "")).strip().upper() == str(clasificacion).strip().upper()

    ultimo_tracker = obtener_tracker_tns()
    requiere_volcado_completo = False
    corte_tde = CORTE_INICIAL_TDE
    corte_general = CORTE_INICIAL_GENERAL

    if not ultimo_tracker:
        requiere_volcado_completo = True
        registrar_log(
            f"[*] Primera sincronización TNS en RAM: recuperando TDE (>= {corte_tde}) y SN/CV/Nova (>= {corte_general}).",
            log_file,
        )
    else:
        try:
            dt_ultimo = datetime.strptime(ultimo_tracker, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            horas_sin_sync = (ahora_utc - dt_ultimo).total_seconds() / 3600.0
            if horas_sin_sync > 20.0:
                requiere_volcado_completo = True
                margen_str = (dt_ultimo - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
                corte_tde = margen_str
                corte_general = margen_str
                registrar_log(
                    f"[*] Desfase detectado ({horas_sin_sync:.1f} h desde {ultimo_tracker}). Activando volcado diario completo TNS.",
                    log_file,
                )
        except Exception:
            requiere_volcado_completo = True

    candidatos_csv = {}
    sesion = requests.Session()
    sesion.headers.update(TNS_GUEST_HEADERS)
    volcado_completo_ok = not requiere_volcado_completo

    def evaluar_y_acumular_fila(fila, aplicar_cortes_temporales=False):
        clasificacion = (fila.get("type") or "").strip()
        tipo_evento = clasificar_tipo_tns(clasificacion)
        if not tipo_evento:
            return

        objname = (fila.get("name") or "").strip()
        if not objname:
            return

        fecha_mod = (fila.get("lastmodified") or "").strip()
        fecha_desc = (fila.get("discoverydate") or "").strip()

        if tipo_evento == "supernova" and fecha_desc and fecha_desc < CORTE_DESCUBRIMIENTO_SN:
            return

        if aplicar_cortes_temporales:
            if tipo_evento == "tde":
                if fecha_mod < corte_tde:
                    return
            else:
                if fecha_mod < corte_general:
                    return

        if ya_confirmado_sin_cambios(objname, clasificacion):
            return

        clave_cod = objname.lower()
        previo = candidatos_csv.get(clave_cod)
        if not previo or fecha_mod >= (previo.get("lastmodified") or ""):
            candidatos_csv[clave_cod] = fila

    # 1A. Volcado diario completo (solo en rescate inicial o tras > 20 h sin sincronizar)
    if requiere_volcado_completo:
        url_completo = f"{TNS_PUBLIC_BASE_URL}/tns_public_objects.csv.zip"
        print("    Descargando volcado completo TNS en RAM...")
        contenido_full, codigo_full = descargar_bloque_tns_con_reintento(
            sesion, url_completo, timeout=45, max_reintentos=3
        )
        if contenido_full is not None:
            volcado_completo_ok = True
            for fila in iterar_zip_tns_en_ram(contenido_full):
                evaluar_y_acumular_fila(fila, aplicar_cortes_temporales=True)
            print(f"    [TNS Completo] {len(candidatos_csv)} eventos nuevos o reclasificados detectados.")
        else:
            registrar_log(f"[!] Error al descargar volcado completo TNS (HTTP {codigo_full}).", log_file)

    # 1B. Barrido del anillo de 24 deltas horarios (desde la hora UTC actual hacia atrás)
    bloques_ok = 0
    bloques_fallidos = []
    horas_ordenadas = [(ahora_utc.hour - k) % 24 for k in range(24)]

    for idx_h, hora in enumerate(horas_ordenadas):
        url_delta = f"{TNS_PUBLIC_BASE_URL}/tns_public_objects_{hora:02d}.csv.zip"
        contenido_h, codigo_h = descargar_bloque_tns_con_reintento(sesion, url_delta, timeout=12, max_reintentos=3)
        if contenido_h is not None:
            bloques_ok += 1
            for fila in iterar_zip_tns_en_ram(contenido_h):
                evaluar_y_acumular_fila(fila, aplicar_cortes_temporales=False)
        else:
            bloques_fallidos.append(f"_{hora:02d}({codigo_h})")
        if idx_h < 23:
            time.sleep(0.35)

    sesion.close()
    print(f"    [TNS Deltas RAM] {bloques_ok}/24 bloques horarios leídos | {len(candidatos_csv)} eventos por incorporar.")
    if bloques_ok == 0:
        registrar_log(
            f"[!] Error de conexión: 0/24 bloques horarios de TNS leídos ({', '.join(bloques_fallidos[:6])}).",
            log_file,
        )
    elif bloques_fallidos:
        registrar_log(f"[*] Aviso TNS: {bloques_ok}/24 bloques leídos; omitidos: {', '.join(bloques_fallidos)}.", log_file)

    lista_eventos_csv = sorted(
        candidatos_csv.values(),
        key=lambda x: (x.get("lastmodified") or x.get("discoverydate") or ""),
    )

    procesados_csv = 0
    if lista_eventos_csv:
        registrar_log(
            f"[+] Sincronización TNS en RAM: {len(lista_eventos_csv)} confirmaciones nuevas/reclasificadas por procesar.",
            log_file,
        )
        for fila in lista_eventos_csv:
            try:
                objname = (fila.get("name") or "").strip()
                prefijo = (fila.get("name_prefix") or "").strip()
                clasificacion = (fila.get("type") or "").strip()
                tipo_evento_tns = clasificar_tipo_tns(clasificacion)
                ra_float = float(fila.get("ra") or 0.0)
                dec_float = float(fila.get("declination") or 0.0)
                redshift = (fila.get("redshift") or "").strip()
                descubridor = (fila.get("reporting_group") or fila.get("source_group") or "Desconocido").strip()
                fecha_desc = (fila.get("discoverydate") or "").strip()
                fecha_mod = (fila.get("lastmodified") or "").strip()
                nombres_internos = (fila.get("internal_names") or "").strip()

                ok = registrar_evento_tns_en_catalogo(
                    client,
                    catalogo_dict,
                    indice_por_codigo,
                    log_file,
                    prefijo,
                    objname,
                    ra_float,
                    dec_float,
                    redshift,
                    clasificacion,
                    tipo_evento_tns,
                    descubridor,
                    fecha_desc=fecha_desc,
                    fecha_mod=fecha_mod,
                    nombres_internos_str=nombres_internos,
                )
                if ok:
                    procesados_csv += 1
                    if procesados_csv % 10 == 0:
                        guardar_catalogo_maestro(catalogo_dict)
            except Exception as e:
                registrar_log(f"[!] Error al procesar fila CSV TNS ({fila.get('name', 'desconocido')}): {e}", log_file)

        guardar_catalogo_maestro(catalogo_dict)

    if volcado_completo_ok and bloques_ok > 0:
        guardar_tracker_tns(ahora_utc_str)

    # 2. Respaldo manual opcional (boletin_tns.txt si contiene códigos desde línea 3)
    if os.path.exists(ARCHIVO_BOLETIN):
        try:
            with open(ARCHIVO_BOLETIN, "r", encoding="utf-8") as f:
                lineas = f.read().split("\n")
        except Exception:
            lineas = []

        texto_a_analizar = "\n".join(lineas[2:]) if len(lineas) > 2 else ""
        if texto_a_analizar.strip():
            patron = r"\b202\d[a-zA-Z]{1,4}\b"
            extraccion = re.findall(patron, texto_a_analizar.lower())
            supernovas_a_buscar = list(set([obj.lower() for obj in extraccion]))

            if supernovas_a_buscar:
                registrar_log(
                    f"[+] Boletín manual leído. Se encontraron {len(supernovas_a_buscar)} eventos adicionales: {supernovas_a_buscar}",
                    log_file,
                )
                TNS_BOT_ID = os.getenv("TNS_BOT_ID")
                TNS_API_KEY = os.getenv("TNS_API_KEY")
                headers_api = {"User-Agent": f'tns_marker{{"tns_id":{TNS_BOT_ID}, "type":"bot", "name":"Magallanes_Bot"}}'}

                for objname in supernovas_a_buscar:
                    try:
                        resp_obj = requests.post(
                            "https://www.wis-tns.org/api/get/object",
                            headers=headers_api,
                            data={"api_key": TNS_API_KEY, "data": json.dumps({"objname": objname})},
                            timeout=10,
                        )
                        if resp_obj.status_code == 200:
                            datos_obj = resp_obj.json().get("data", {}).get("reply", {})
                            if not datos_obj:
                                datos_obj = resp_obj.json().get("data", {})

                            prefijo = str(datos_obj.get("name_prefix") or "SN").strip()
                            ra_float = float(datos_obj.get("radeg") or 0.0)
                            dec_float = float(datos_obj.get("decdeg") or 0.0)
                            redshift = datos_obj.get("redshift")

                            obj_type_dict = datos_obj.get("object_type", {})
                            clasificacion = (
                                obj_type_dict.get("name", "SUPERNOVA")
                                if isinstance(obj_type_dict, dict)
                                else "SUPERNOVA"
                            )
                            tipo_evento_tns = clasificar_tipo_tns(clasificacion) or "supernova"

                            disc_dict = datos_obj.get("discovery_data_source", {})
                            descubridor = (
                                str(disc_dict.get("group_name", "Desconocido"))
                                if isinstance(disc_dict, dict)
                                else "Desconocido"
                            )

                            fecha_mod_manual = str(
                                datos_obj.get("lastmodified")
                                or datos_obj.get("reporting_date")
                                or ahora_utc_str
                            ).strip()

                            registrar_evento_tns_en_catalogo(
                                client,
                                catalogo_dict,
                                indice_por_codigo,
                                log_file,
                                prefijo,
                                objname,
                                ra_float,
                                dec_float,
                                redshift,
                                clasificacion,
                                tipo_evento_tns,
                                descubridor,
                                fecha_desc=str(datos_obj.get("discoverydate") or "").strip(),
                                fecha_mod=fecha_mod_manual,
                                nombres_internos_str=str(datos_obj.get("internal_names") or "").strip(),
                            )
                        else:
                            registrar_log(
                                f"[!] Error interno de TNS al pedir objeto {objname}: HTTP {resp_obj.status_code}",
                                log_file,
                            )
                    except Exception as e:
                        registrar_log(f"[!] Excepción al pedir objeto {objname}: {e}", log_file)
                    time.sleep(2.5)

            with open(ARCHIVO_BOLETIN, "w", encoding="utf-8") as f:
                f.write("Listado de confirmaciones oficiales TNS\n\n")

    if procesados_csv == 0:
        registrar_log("[-] Sin nuevas confirmaciones TNS en este ciclo. Patrullaje completado.", log_file)
    else:
        registrar_log(
            f"[+] Procesamiento TNS finalizado ({procesados_csv} confirmaciones integradas). Patrullaje completado.",
            log_file,
        )


def main():
    print("=== INICIANDO CAZADOR MULTIPROPÓSITO (29.0 - 4 COMPUERTAS FÍSICAS, INTRABANDA REAL, CURACIÓN SDSS, FICHA JSON Y R2 WEBP) ===")
    sincronizar_pendientes_r2()
    client = Alerce()
    mjd_reciente = obtener_mjd_rastreo()
    mjd_inicio_patrullaje = round(Time(datetime.now(timezone.utc)).mjd, 4)

    url_tap = "https://tap.alerce.online/tap"
    servicio_tap = vo.dal.TAPService(url_tap)

    catalogo_dict = cargar_catalogo_maestro()
    historial_vistos = cargar_historial_vistos(mjd_inicio_patrullaje, catalogo_dict)

    for current_survey in ["ZTF", "LSST", "TNS_GLOBAL"]:
        log_file = f"bitacoras/bitacora_{current_survey}.log"
        print("==================================================")
        print(f"APUNTANDO TELESCOPIO A RED: {current_survey}")
        registrar_log("==================================================", log_file)
        registrar_log(f"APUNTANDO TELESCOPIO A RED: {current_survey}", log_file)

        if current_survey == "TNS_GLOBAL":
            consultar_tns_sur(client, catalogo_dict)
            continue

        target_classes = diccionario_categorias.get(current_survey, [])
        margen_dias = 0.2 if current_survey == "ZTF" else 1.0
        limite_mjd = round(mjd_reciente - margen_dias, 4)

        if current_survey == "ZTF":
            consulta_adql = f"""
            SELECT TOP 1500 oid, meanra, meandec, firstmjd, lastmjd
            FROM ztf.object
            WHERE lastmjd >= {limite_mjd}
            ORDER BY lastmjd DESC
            """
        else:
            consulta_adql = f"""
            SELECT TOP 1500
                oid,
                ra AS meanra,
                dec AS meandec,
                firstdiasourcemjdtai AS firstmjd,
                lastdiasourcemjdtai AS lastmjd,
                u_psffluxmax,
                g_psffluxmax,
                r_psffluxmax,
                i_psffluxmax,
                z_psffluxmax,
                y_psffluxmax
            FROM alerce_tap.lsst_dia_object
            WHERE lastdiasourcemjdtai >= {limite_mjd}
              AND lastdiasourcemjdtai IS NOT NULL
            ORDER BY lastdiasourcemjdtai DESC
            """

        try:
            print(f"   Extrayendo catálogo masivo de {current_survey} vía TAP ADQL (desde MJD {limite_mjd})...")
            resultados = servicio_tap.search(consulta_adql)

            tabla_astropy = resultados.to_table()
            if "oid" in tabla_astropy.colnames:
                tabla_astropy["oid"] = [
                    x.decode("utf-8").strip() if isinstance(x, bytes) else str(x).strip()
                    for x in tabla_astropy["oid"]
                ]
            candidatos = tabla_astropy.to_pandas()

            if "lastmjd" in candidatos.columns:
                candidatos["lastmjd"] = pd.to_numeric(candidatos["lastmjd"], errors="coerce")
                candidatos = candidatos.dropna(subset=["lastmjd"])

            if candidatos.empty:
                print(f"   (0 candidatos encontrados desde MJD {limite_mjd})")
                registrar_log(f"[+] Patrullaje completado en {current_survey} (0 candidatos nuevos).", log_file)
                continue

            total_descargados = len(candidatos)
            mascara_nuevos = [
                (str(r_oid).strip() not in historial_vistos)
                or (float(r_mjd) > (historial_vistos[str(r_oid).strip()] + 1e-4))
                for r_oid, r_mjd in zip(candidatos["oid"], candidatos["lastmjd"])
            ]
            candidatos = candidatos[mascara_nuevos].reset_index(drop=True)
            ya_vistos_omitidos = total_descargados - len(candidatos)

            print(
                f"   [Tamiz RAM] {total_descargados} descargados | {ya_vistos_omitidos} omitidos (ya evaluados) | {len(candidatos)} NUEVOS a procesar."
            )

            if candidatos.empty:
                registrar_log(f"[+] Patrullaje completado en {current_survey} (0 objetos nuevos tras tamiz RAM).", log_file)
                continue

            print(f"   ({len(candidatos)} objetos nuevos. Iniciando análisis por paquetes de a 50 para proteger RAM...)")

            tamano_paquete = 50
            for i in range(0, len(candidatos), tamano_paquete):
                paquete = candidatos.iloc[i : i + tamano_paquete]
                print(
                    f"   [Paquete {(i // tamano_paquete) + 1}/{(len(candidatos) // tamano_paquete) + 1}] Procesando lote de {len(paquete)} objetos..."
                )

                for _, fila in paquete.iterrows():
                    oid = str(fila["oid"]).strip()
                    mjd_fila = float(fila["lastmjd"])

                    try:
                        signal.signal(signal.SIGALRM, manejador_timeout)
                        signal.alarm(15)

                        if current_survey == "ZTF":
                            probs = client.query_probabilities(oid=oid, format="pandas")
                            if probs.empty:
                                signal.alarm(0)
                                historial_vistos[oid] = mjd_fila
                                continue
                            mejor_prediccion = probs.loc[probs["probability"].idxmax()]
                            clase_ia_final, probabilidad = (
                                str(mejor_prediccion["class_name"]),
                                float(mejor_prediccion["probability"]),
                            )
                        else:
                            clase_ia_final, probabilidad = infiltrar_ia_lsst(oid)
                            if not clase_ia_final:
                                signal.alarm(0)
                                historial_vistos[oid] = mjd_fila
                                continue

                        if clase_ia_final in target_classes and probabilidad > 0.60:
                            print(
                                f"      [!] ALERTA AISLADA ({current_survey}): {oid} | IA: {clase_ia_final} ({probabilidad * 100:.1f}%)"
                            )

                            if current_survey == "ZTF":
                                det = client.query_detections(oid=oid, format="pandas")
                                det = det.dropna(subset=["magpsf", "mjd"])
                            else:
                                det = obtener_detecciones_lsst(servicio_tap, oid, fila)

                            signal.alarm(0)
                            historial_vistos[oid] = mjd_fila

                            if det is None or det.empty:
                                continue

                            n_reales = len(det)
                            es_deteccion_unica_sn_lsst = (
                                current_survey == "LSST"
                                and n_reales == 1
                                and "SN" in clase_ia_final.upper()
                            )
                            if n_reales < 2 and not es_deteccion_unica_sn_lsst:
                                continue

                            limite_mag = 18.5 if current_survey == "ZTF" else 23.5
                            mag_pico_absoluto = float(det["magpsf"].min())
                            if mag_pico_absoluto > limite_mag:
                                print(
                                    f"      [-] Purgado: {oid} demasiado tenue para {current_survey} (Pico mag {mag_pico_absoluto:.2f} > {limite_mag})"
                                )
                                continue

                            cinetica = calcular_cinetica_intrabanda(
                                det, fila["firstmjd"] if pd.notna(fila["firstmjd"]) else None
                            )
                            edad_dias = cinetica["edad_dias"]
                            salto_luminosidad_delta = cinetica["salto_luminosidad"]
                            tasa_acel = cinetica["tasa_acel_historica"]
                            tasa_acel_reciente = cinetica["tasa_acel_reciente"]
                            decaimiento_rapido = cinetica["decaimiento_rapido"]
                            mjd_alerta_actual = cinetica["mjd_max"]

                            # Filtro de amplitud mínima intrabanda (excepto detección única SN de LSST)
                            if not es_deteccion_unica_sn_lsst:
                                if cinetica["bandas_con_multiples"] == 0:
                                    continue
                                if salto_luminosidad_delta < 0.5 and not (
                                    edad_dias < 3.0 and tasa_acel_reciente > 1.0 and decaimiento_rapido
                                ):
                                    continue

                            coordenadas = SkyCoord(
                                ra=float(fila["meanra"]) * u.degree,
                                dec=float(fila["meandec"]) * u.degree,
                                frame="icrs",
                            )
                            (
                                nombre_real,
                                distancia_real,
                                tipo_real,
                                _,
                                es_cuasar_cat,
                                es_estrella_cat,
                                es_galaxia_cat,
                                es_enana_m_simbad,
                                redshift_cazado,
                            ) = obtener_datos_astronomicos(coordenadas, mjd_alerta_actual)

                            en_plano = abs(coordenadas.galactic.b.degree) <= 10.0
                            es_viejo = edad_dias > 150.0
                            clase_u = clase_ia_final.upper()

                            veto_ia_cv = ("CV" in clase_u or "NOVA" in clase_u or "VS" in clase_u) and probabilidad > 0.90
                            veto_ia_qso = any(x in clase_u for x in ["QSO", "AGN", "BLAZAR"]) and probabilidad > 0.60
                            es_lsst_profundo = (current_survey == "LSST" and mag_pico_absoluto > 21.0)

                            analisis_magallanes = "DESCONOCIDO"
                            tipo_evento_final = "descarte"
                            regla_aplicada = ""

                            # =========================================================
                            # MOTOR DE DECISIÓN CON LAS 4 COMPUERTAS FÍSICAS
                            # =========================================================
                            if es_cuasar_cat or veto_ia_qso or (es_viejo and not en_plano and not veto_ia_cv and not es_estrella_cat):
                                if salto_luminosidad_delta > 0.5:
                                    if tasa_acel_reciente > 0.05:
                                        analisis_magallanes = "Blazar (Chorro relativista - Alta aceleración)"
                                        tipo_evento_final = "blazar"
                                        regla_aplicada = "Rama AGN/Blazar (tasa intrabanda reciente > 0.05 mag/día)"
                                    else:
                                        analisis_magallanes = "AGN / Cuásar (Acreción térmica - Lenta)"
                                        tipo_evento_final = "agn"
                                        regla_aplicada = "Rama AGN/Blazar (variabilidad intrabanda > 0.5 mag)"
                                else:
                                    analisis_magallanes, tipo_evento_final = "Variabilidad rutinaria", "descarte"

                            elif es_estrella_cat or (en_plano and not es_galaxia_cat) or veto_ia_cv:
                                # Compuertas 2 y 3: Flare solo con contraparte estelar confirmada + perfil rápido
                                if es_estrella_cat and (
                                    (decaimiento_rapido and edad_dias < 3.0 and tasa_acel_reciente > 1.0)
                                    or (es_enana_m_simbad and salto_luminosidad_delta >= 0.5 and edad_dias < 3.0)
                                ):
                                    analisis_magallanes = "Flare Estelar (Llamarada rápida con contraparte estelar)"
                                    tipo_evento_final = "flare"
                                    regla_aplicada = "Compuertas 2-3: Contraparte estelar SIMBAD/Gaia + perfil rápido intrabanda"
                                elif salto_luminosidad_delta > 0.5:
                                    analisis_magallanes = "Variable Cataclísmica / Nova (Erupción activa)"
                                    tipo_evento_final = "nova"
                                    regla_aplicada = "Rama estelar local (salto intrabanda > 0.5 mag)"
                                else:
                                    analisis_magallanes, tipo_evento_final = "Variabilidad rutinaria", "descarte"

                            elif clase_u == "TDE":
                                if salto_luminosidad_delta > 0.5:
                                    analisis_magallanes = "Disrupción de Marea (Agujero Negro activo)"
                                    tipo_evento_final = "tde"
                                    regla_aplicada = "Rama TDE (salto intrabanda > 0.5 mag)"
                                else:
                                    analisis_magallanes, tipo_evento_final = "Variabilidad rutinaria", "descarte"

                            else:
                                # Rama extragaláctica (SN): Compuertas 2, 3 y 4 prohíben reclasificar a Flare
                                if es_deteccion_unica_sn_lsst:
                                    analisis_magallanes = "Candidata temprana LSST (Primera detección - Esperando seguimiento)"
                                    tipo_evento_final = "supernova"
                                    regla_aplicada = "Compuerta 4: Detección temprana única LSST preservada en rama SN"
                                elif es_lsst_profundo and "SN" in clase_u and salto_luminosidad_delta >= 0.5:
                                    analisis_magallanes = "Candidata temprana LSST (Ascenso extragaláctico profundo)"
                                    tipo_evento_final = "supernova"
                                    regla_aplicada = "Compuerta 4: Régimen profundo LSST (m > 21) sin contraparte estelar"
                                elif edad_dias < 3.0 and tasa_acel_reciente > 1.0 and salto_luminosidad_delta >= 0.5:
                                    analisis_magallanes = "Candidata temprana (Ascenso rápido - Esperando confirmación TNS)"
                                    tipo_evento_final = "supernova"
                                    regla_aplicada = "Compuertas 2-3: Ascenso rápido extragaláctico preservado como SN temprana"
                                elif salto_luminosidad_delta >= 0.5:
                                    analisis_magallanes = "Candidata (Esperando confirmación TNS)"
                                    tipo_evento_final = "supernova"
                                    regla_aplicada = "Rama SN extragaláctica (salto intrabanda >= 0.5 mag)"
                                else:
                                    analisis_magallanes, tipo_evento_final = "Ruido / Artefacto", "descarte"

                            if tipo_evento_final == "descarte":
                                continue

                            prefijo_tns, nombre_oficial_tns = consultar_escudo_tns(str(oid))

                            if nombre_oficial_tns:
                                registrar_log(
                                    f"      [🛡️] ALERTA TNS: {oid} interceptado. Ya es {nombre_oficial_tns}.",
                                    log_file,
                                )
                                oid_para_laboratorio = nombre_oficial_tns

                                if prefijo_tns == "SN":
                                    survey_para_laboratorio = "TNS_GLOBAL"
                                    if tipo_evento_final in ["supernova", "descarte"]:
                                        tipo_evento_final = "supernova"
                                        registrar_log("      -> [!] TNS Confirma: Magallanes acata la clasificación IAU.", log_file)
                                    else:
                                        registrar_log(
                                            f"      -> [!] VETO ACTIVO: TNS dice SN, pero la física impone {tipo_evento_final.upper()}.",
                                            log_file,
                                        )
                                elif prefijo_tns == "TDE":
                                    survey_para_laboratorio = "TNS_GLOBAL"
                                    tipo_evento_final = "tde"
                                    registrar_log("      -> [!] TNS Confirma TDE: Magallanes acata la clasificación IAU.", log_file)
                                else:
                                    survey_para_laboratorio = current_survey
                                    registrar_log(
                                        f"      -> [i] TNS sin espectroscopía ({prefijo_tns}). Se preserva clasificación: {tipo_evento_final}.",
                                        log_file,
                                    )
                            else:
                                oid_para_laboratorio = str(oid)
                                survey_para_laboratorio = current_survey

                            registrar_log(
                                f"-> Procesando evento de interés: {oid_para_laboratorio} ({tipo_evento_final})",
                                log_file,
                            )

                            extra_datos_laboratorio = {
                                "red_origen": survey_para_laboratorio,
                                "clase_ia": clase_ia_final,
                                "probabilidad_ia": probabilidad,
                                "analisis_magallanes": analisis_magallanes,
                                "regla_aplicada": regla_aplicada,
                                "n_detecciones_reales": n_reales,
                                "banda_evaluada": cinetica["banda_evaluada"],
                                "edad_dias": edad_dias,
                                "salto_luminosidad": salto_luminosidad_delta if cinetica["bandas_con_multiples"] > 0 else None,
                                "tasa_acel_historica": tasa_acel if cinetica["bandas_con_multiples"] > 0 else None,
                                "tasa_acel_reciente": tasa_acel_reciente if cinetica["bandas_con_multiples"] > 0 else None,
                                "decaimiento_rapido": decaimiento_rapido,
                                "mag_pico": mag_pico_absoluto,
                                "escudo_tns_hit": nombre_oficial_tns,
                                "redshift_cazado": redshift_cazado,
                                "contraparte_catalogo": f"{nombre_real} ({tipo_real})" if nombre_real != "No catalogada" else None,
                            }

                            ficha_generada = ejecutar_pipeline_magallanes(
                                coordenadas.ra.deg,
                                coordenadas.dec.deg,
                                oid_para_laboratorio,
                                tipo_evento_final,
                                distancia_real,
                                mjd_alerta_actual,
                                extra_datos_hunter=extra_datos_laboratorio,
                            )

                            # Sincronizar categoría y detalle si el laboratorio aplicó curación espectroscópica SDSS
                            if isinstance(ficha_generada, dict):
                                reclas_sdss = ficha_generada.get("reclasificacion_sdss") or {}
                                if reclas_sdss.get("aplicada"):
                                    tipo_previo_sdss = tipo_evento_final
                                    tipo_evento_final = str(
                                        ficha_generada.get("categoria_final") or tipo_evento_final
                                    ).lower().strip()
                                    analisis_magallanes = (
                                        ficha_generada.get("clasificacion_detalle") or analisis_magallanes
                                    )
                                    registrar_log(
                                        f"      [★] CURACIÓN ESPECTROSCÓPICA SDSS: {oid_para_laboratorio} | "
                                        f"{tipo_previo_sdss.upper()} -> {tipo_evento_final.upper()} "
                                        f"({reclas_sdss.get('motivo') or ''})",
                                        log_file,
                                    )

                            # Opción A: VIP exclusivamente cuando es Flare con exoplanetas confirmados
                            vip_final = bool(
                                tipo_evento_final == "flare"
                                and isinstance(ficha_generada, dict)
                                and ficha_generada.get("vip_exoplanetas", False)
                            )

                            url_img_cand = None
                            try:
                                url_img_cand = graficar_curva(
                                    det,
                                    oid_para_laboratorio,
                                    survey_para_laboratorio,
                                    coordenadas.ra.deg,
                                    coordenadas.dec.deg,
                                    tipo_evento_final,
                                    vip_final,
                                )
                            except Exception as e_graf:
                                registrar_log(
                                    f"      [-] Aviso al graficar curva para {oid_para_laboratorio}: {e_graf}",
                                    log_file,
                                )

                            tiene_espectro_ev = bool(
                                isinstance(ficha_generada, dict)
                                and (ficha_generada.get("espectroscopia") or {}).get("disponible", False)
                            )

                            try:
                                catalogo_dict[str(oid_para_laboratorio)] = {
                                    "oid": str(oid_para_laboratorio),
                                    "ra": float(coordenadas.ra.deg),
                                    "dec": float(coordenadas.dec.deg),
                                    "tipo": tipo_evento_final,
                                    "survey": survey_para_laboratorio,
                                    "analisis": analisis_magallanes + (" [Registrado en TNS]" if nombre_oficial_tns else ""),
                                    "vip": vip_final,
                                    "tiene_espectro": tiene_espectro_ev,
                                    "mjd_deteccion": float(mjd_alerta_actual),
                                    "img_url": url_img_cand,
                                }
                            except Exception as e:
                                registrar_log(f"[!] Error al inyectar {oid_para_laboratorio} al catálogo JSON: {e}", log_file)
                        else:
                            signal.alarm(0)
                            historial_vistos[oid] = mjd_fila

                    except TimeoutException:
                        signal.alarm(0)
                        print(f"      [!] Timeout: Servidor no respondió para {oid}. Omitiendo objeto por seguridad.")
                        registrar_log(f"Timeout: El objeto {oid} provocó un atasco de red y fue omitido.", log_file)
                    except Exception as e:
                        signal.alarm(0)
                        print(f"      [!] Error interno al analizar {oid}: {e}")

                guardar_historial_vistos(historial_vistos)

            registrar_log(f"[+] Patrullaje completado exitosamente en {current_survey}.", log_file)

        except Exception as e:
            print(f"   [!] Error en exploración TAP: {e}")
            registrar_log(f"Error TAP ADQL: {e}", log_file)

    guardar_catalogo_maestro(catalogo_dict)
    guardar_historial_vistos(historial_vistos)
    sincronizar_pendientes_r2()
    print("=== CATÁLOGO MAESTRO E HISTORIAL ACTUALIZADOS Y GUARDADOS ===")

    guardar_mjd_rastreo(mjd_inicio_patrullaje)
    print("=== PATRULLAJE COMPLETADO ===")


if __name__ == "__main__":
    main()
