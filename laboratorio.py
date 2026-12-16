"""
=============================================================================
PROYECTO   : Observatorio Automatizado Estación Magallanes
MÓDULO     : laboratorio.py (Centro de Análisis Científico Profundo)
VERSIÓN    : 22.0 (CURACIÓN ESPECTROSCÓPICA SDSS + CLOUDFLARE R2 WEBP EN RAM)
=============================================================================
"""

import os
import io
import gc
import json
import time
import signal
import warnings
from pathlib import Path

os.environ.setdefault("AWS_REQUEST_CHECKSUM_CALCULATION", "when_required")
os.environ.setdefault("AWS_RESPONSE_CHECKSUM_VALIDATION", "when_required")

import requests
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image
from datetime import datetime, timezone
from astropy.io import fits
from astropy.coordinates import SkyCoord
import astropy.units as u
from astroquery.ipac.nexsci.nasa_exoplanet_archive import NasaExoplanetArchive
from astroquery.simbad import Simbad
from astroquery.ipac.ned import Ned
from dotenv import load_dotenv

try:
    import boto3
    from botocore.config import Config as BotoConfig
except ImportError:
    boto3 = None
    BotoConfig = None

warnings.filterwarnings("ignore")
_BASE_DIR_REPO = Path(__file__).resolve().parent
load_dotenv(_BASE_DIR_REPO / ".env")
load_dotenv(_BASE_DIR_REPO.parent / ".env")

R2_PUBLIC_URL_DEFAULT = "https://media.estacionmagallanes.org"
SDSS_SQL_URL = "https://skyserver.sdss.org/dr17/SkyServerWS/SearchTools/SqlSearch"
SDSS_SAS_BASE = "https://dr17.sdss.org/sas/dr17"
HTTP_HEADERS_MAGALLANES = {
    "User-Agent": "EstacionMagallanes/22.0 (Observatorio Automatizado Punta Arenas)"
}

# Parámetros de la regla conservadora de curación espectroscópica SDSS (Opción A)
SDSS_RECLAS_MAX_SEP_ARCSEC = 1.0
SDSS_RECLAS_MIN_LINEAS = 1
SDSS_RECLAS_MAX_ABS_Z_STAR = 0.002

_CLIENTE_R2 = None


class TimeoutLaboratorio(Exception):
    pass


def manejador_timeout_lab(signum, frame):
    raise TimeoutLaboratorio("Timeout de red en catálogo externo.")


def sanitizar_oid(oid):
    return str(oid).strip().replace(" ", "_").replace("/", "-")


def _integrar_trapecio(y, x):
    fn = getattr(np, "trapezoid", None)
    if fn is not None:
        return float(fn(y, x))
    return float(np.trapz(y, x))


def _decodificar_texto(val):
    if val is None or np.ma.is_masked(val):
        return ""
    if isinstance(val, (bytes, bytearray, np.bytes_)):
        return val.decode("utf-8", errors="ignore").strip()
    return str(val).strip()


def _obtener_columna_fits(tabla, nombre_objetivo):
    if tabla is None or not hasattr(tabla, "columns") or tabla.columns is None:
        return None
    objetivo = nombre_objetivo.lower()
    for col in tabla.columns.names:
        if col.lower() == objetivo:
            return tabla[col]
    return None


def _suavizar_mediana(arr, ventana=7):
    n = len(arr)
    if n < ventana or ventana < 3:
        return arr.copy()
    mitad = ventana // 2
    salida = np.empty(n, dtype=float)
    for i in range(n):
        ini = max(0, i - mitad)
        fin = min(n, i + mitad + 1)
        salida[i] = float(np.median(arr[ini:fin]))
    return salida


# =====================================================================
# REGLA CONSERVADORA DE CURACIÓN ESPECTROSCÓPICA SDSS (OPCIÓN A)
# =====================================================================
def evaluar_reclasificacion_sdss(tipo_evento, info_spec, es_tns=False):
    """
    Evalúa si un evento sin confirmación TNS debe ser reclasificado a partir
    de evidencia espectroscópica validada en SDSS DR17 (Opción A):
      - Inmunidad absoluta para confirmaciones / interceptaciones TNS.
      - ZWARNING == 0 y z_confiable == True.
      - Separación angular <= 1.0".
      - Al menos 1 línea espectral detectada (|SNR| >= 4).
      - Transiciones autorizadas:
          * QSO  sobre supernova/nova/flare/tde -> agn
          * STAR (|z| <= 0.002, subclase=CV) sobre supernova/agn/blazar/tde -> nova
          * STAR (|z| <= 0.002, otras subclases) sobre supernova/agn/blazar/tde -> flare
          * STAR sobre nova, GALAXY o lin == 0 -> sin cambios
    """
    tipo_actual = str(tipo_evento or "").strip().lower()
    resultado_base = {
        "reclasificado": False,
        "tipo_previo": tipo_actual,
        "tipo_final": tipo_actual,
        "analisis_nuevo": None,
        "regla_sdss": None,
        "motivo": None,
    }

    if es_tns or not isinstance(info_spec, dict):
        return resultado_base

    if not info_spec.get("disponible"):
        return resultado_base
    if str(info_spec.get("fuente") or "").strip().upper() != "SDSS":
        return resultado_base
    if info_spec.get("zwarning") != 0 or not info_spec.get("z_confiable"):
        return resultado_base

    sep = info_spec.get("separacion_arcsec")
    if sep is None:
        return resultado_base
    try:
        sep_f = float(sep)
    except (ValueError, TypeError):
        return resultado_base
    if not np.isfinite(sep_f) or sep_f > SDSS_RECLAS_MAX_SEP_ARCSEC:
        return resultado_base

    lineas_det = info_spec.get("lineas_detectadas") or []
    n_lineas = len(lineas_det)
    if n_lineas < SDSS_RECLAS_MIN_LINEAS:
        return resultado_base

    clase = str(info_spec.get("clase_sdss") or "").strip().upper()
    subclase = str(info_spec.get("subclase_sdss") or "").strip()
    z_sdss = info_spec.get("redshift_sdss")
    try:
        z_f = float(z_sdss) if z_sdss is not None else None
        if z_f is not None and not np.isfinite(z_f):
            z_f = None
    except (ValueError, TypeError):
        z_f = None

    if clase == "QSO" and tipo_actual in ("supernova", "nova", "flare", "tde"):
        sub_txt = f" ({subclase})" if subclase else ""
        z_txt = f"z={z_f:.4f}, " if z_f is not None else ""
        return {
            "reclasificado": True,
            "tipo_previo": tipo_actual,
            "tipo_final": "agn",
            "analisis_nuevo": "AGN / Cuásar (Reclasificado por espectroscopía SDSS)",
            "regla_sdss": (
                f"Reclasificación espectroscópica SDSS DR17: contraparte confirmada como "
                f"QSO{sub_txt} ({z_txt}ZWARNING=0, sep={sep_f:.2f}\", {n_lineas} líneas detectadas)"
            ),
            "motivo": f"SDSS QSO{sub_txt}, {z_txt}sep={sep_f:.2f}\", {n_lineas} líneas",
        }

    if clase == "STAR" and tipo_actual in ("supernova", "agn", "blazar", "tde"):
        if z_f is None or abs(z_f) > SDSS_RECLAS_MAX_ABS_Z_STAR:
            return resultado_base

        if subclase.upper() == "CV":
            return {
                "reclasificado": True,
                "tipo_previo": tipo_actual,
                "tipo_final": "nova",
                "analisis_nuevo": "Variable Cataclísmica / Nova (Reclasificada por espectroscopía SDSS)",
                "regla_sdss": (
                    f"Reclasificación espectroscópica SDSS DR17: contraparte confirmada como "
                    f"STAR (CV, z={z_f:+.5f}, ZWARNING=0, sep={sep_f:.2f}\", {n_lineas} líneas detectadas)"
                ),
                "motivo": f"SDSS STAR (CV), z={z_f:+.5f}, sep={sep_f:.2f}\", {n_lineas} líneas",
            }

        sub_txt = f" ({subclase})" if subclase else ""
        return {
            "reclasificado": True,
            "tipo_previo": tipo_actual,
            "tipo_final": "flare",
            "analisis_nuevo": "Estrella Variable / Flare Galáctico (Reclasificado por espectroscopía SDSS)",
            "regla_sdss": (
                f"Reclasificación espectroscópica SDSS DR17: contraparte confirmada como "
                f"STAR{sub_txt} (z={z_f:+.5f}, ZWARNING=0, sep={sep_f:.2f}\", {n_lineas} líneas detectadas)"
            ),
            "motivo": f"SDSS STAR{sub_txt}, z={z_f:+.5f}, sep={sep_f:.2f}\", {n_lineas} líneas",
        }

    return resultado_base


# =====================================================================
# CATÁLOGO DE REFERENCIA ESPECTRAL (LONGITUDES DE ONDA EN VACÍO - SDSS)
# =====================================================================
def obtener_catalogo_lineas_vacio(clase_sdss, tipo_evento="desconocido"):
    """
    Devuelve el conjunto de líneas espectrales de referencia en vacío (Å)
    acorde a la clase del objeto base observado en el archivo SDSS
    (QSO, GALAXY o STAR).
    """
    clase = (clase_sdss or "").strip().upper()
    if clase not in ("QSO", "GALAXY", "STAR"):
        if tipo_evento in ("agn", "blazar"):
            clase = "QSO"
        elif tipo_evento in ("flare", "nova"):
            clase = "STAR"
        else:
            clase = "GALAXY"

    if clase == "QSO":
        return [
            {"nombre": "Lyα",     "rest_wl": 1215.67, "hw_rest": 45.0, "c_izq": (-160.0, -80.0), "c_der": (80.0, 160.0)},
            {"nombre": "C IV",    "rest_wl": 1549.48, "hw_rest": 45.0, "c_izq": (-160.0, -80.0), "c_der": (80.0, 160.0)},
            {"nombre": "C III]",  "rest_wl": 1908.73, "hw_rest": 40.0, "c_izq": (-150.0, -75.0), "c_der": (75.0, 150.0)},
            {"nombre": "Mg II",   "rest_wl": 2799.12, "hw_rest": 45.0, "c_izq": (-160.0, -80.0), "c_der": (80.0, 160.0)},
            {"nombre": "[O II]",  "rest_wl": 3728.48, "hw_rest": 12.0, "c_izq": (-55.0, -25.0),  "c_der": (25.0, 55.0)},
            {"nombre": "Hγ",      "rest_wl": 4341.68, "hw_rest": 35.0, "c_izq": (-130.0, -65.0), "c_der": (65.0, 130.0)},
            {"nombre": "Hβ",      "rest_wl": 4862.68, "hw_rest": 45.0, "c_izq": (-150.0, -75.0), "c_der": (180.0, 240.0)},
            {"nombre": "[O III]", "rest_wl": 5008.24, "hw_rest": 12.0, "c_izq": (-95.0, -68.0),  "c_der": (25.0, 60.0)},
            {"nombre": "Hα",      "rest_wl": 6564.61, "hw_rest": 45.0, "c_izq": (-160.0, -85.0), "c_der": (85.0, 160.0)},
        ]

    if clase == "STAR":
        return [
            {"nombre": "Ca II K", "rest_wl": 3934.78, "hw_rest": 8.0, "c_izq": (-50.0, -22.0), "c_der": (55.0, 85.0)},
            {"nombre": "Ca II H", "rest_wl": 3969.59, "hw_rest": 8.0, "c_izq": (-85.0, -55.0), "c_der": (22.0, 50.0)},
            {"nombre": "Hδ",      "rest_wl": 4102.89, "hw_rest": 8.0, "c_izq": (-50.0, -22.0), "c_der": (22.0, 50.0)},
            {"nombre": "Hγ",      "rest_wl": 4341.68, "hw_rest": 8.0, "c_izq": (-50.0, -22.0), "c_der": (22.0, 50.0)},
            {"nombre": "Hβ",      "rest_wl": 4862.68, "hw_rest": 8.0, "c_izq": (-50.0, -22.0), "c_der": (22.0, 50.0)},
            {"nombre": "Mg b",    "rest_wl": 5176.70, "hw_rest": 9.0, "c_izq": (-50.0, -22.0), "c_der": (22.0, 50.0)},
            {"nombre": "Na D",    "rest_wl": 5894.57, "hw_rest": 8.0, "c_izq": (-50.0, -22.0), "c_der": (22.0, 50.0)},
            {"nombre": "Hα",      "rest_wl": 6564.61, "hw_rest": 8.0, "c_izq": (-50.0, -22.0), "c_der": (22.0, 50.0)},
        ]

    return [
        {"nombre": "[O II]",  "rest_wl": 3728.48, "hw_rest": 10.0, "c_izq": (-55.0, -22.0), "c_der": (22.0, 55.0)},
        {"nombre": "Ca II K", "rest_wl": 3934.78, "hw_rest": 10.0, "c_izq": (-55.0, -25.0), "c_der": (55.0, 85.0)},
        {"nombre": "Ca II H", "rest_wl": 3969.59, "hw_rest": 10.0, "c_izq": (-90.0, -60.0), "c_der": (25.0, 55.0)},
        {"nombre": "Hδ",      "rest_wl": 4102.89, "hw_rest": 10.0, "c_izq": (-55.0, -22.0), "c_der": (22.0, 55.0)},
        {"nombre": "Hγ",      "rest_wl": 4341.68, "hw_rest": 10.0, "c_izq": (-55.0, -22.0), "c_der": (22.0, 55.0)},
        {"nombre": "Hβ",      "rest_wl": 4862.68, "hw_rest": 10.0, "c_izq": (-55.0, -22.0), "c_der": (22.0, 55.0)},
        {"nombre": "[O III]", "rest_wl": 5008.24, "hw_rest": 10.0, "c_izq": (-95.0, -68.0), "c_der": (25.0, 60.0)},
        {"nombre": "Mg b",    "rest_wl": 5176.70, "hw_rest": 10.0, "c_izq": (-55.0, -22.0), "c_der": (22.0, 55.0)},
        {"nombre": "Na D",    "rest_wl": 5894.57, "hw_rest": 10.0, "c_izq": (-55.0, -22.0), "c_der": (22.0, 55.0)},
        {"nombre": "Hα",      "rest_wl": 6564.61, "hw_rest": 8.0,  "c_izq": (-65.0, -35.0), "c_der": (45.0, 75.0)},
        {"nombre": "[N II]",  "rest_wl": 6585.27, "hw_rest": 8.0,  "c_izq": (-85.0, -55.0), "c_der": (25.0, 55.0)},
        {"nombre": "[S II]",  "rest_wl": 6725.50, "hw_rest": 12.0, "c_izq": (-55.0, -25.0), "c_der": (25.0, 55.0)},
    ]


# =====================================================================
# ALMACENAMIENTO ESTRUCTURADO, MOTOR R2 WEBP Y UTILIDADES FÍSICAS
# =====================================================================
def guardar_ficha_json(ficha_dict, id_evento):
    id_limpio = sanitizar_oid(id_evento)
    ruta = f"alertas/FICHA_{id_limpio}.json"
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    try:
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(ficha_dict, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"   [!] Error al guardar ficha JSON {ruta}: {e}")
    return ruta


def _obtener_cliente_r2():
    global _CLIENTE_R2
    if _CLIENTE_R2 is not None:
        return _CLIENTE_R2
    if boto3 is None:
        return None
    acc = os.getenv("R2_ACCOUNT_ID", "").strip()
    ak = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    sk = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket = os.getenv("R2_BUCKET", "").strip()
    if not (acc and ak and sk and bucket):
        return None
    _CLIENTE_R2 = boto3.client(
        "s3",
        endpoint_url=f"https://{acc}.r2.cloudflarestorage.com",
        aws_access_key_id=ak,
        aws_secret_access_key=sk,
        region_name="auto",
        config=BotoConfig(
            signature_version="s3v4",
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )
    return _CLIENTE_R2


def sincronizar_pendientes_r2():
    """
    Reintenta subir a Cloudflare R2 cualquier gráfico .webp que haya quedado
    en data/ como respaldo local ante una caída temporal de red, y lo elimina
    del disco local únicamente tras confirmar la subida.
    """
    s3 = _obtener_cliente_r2()
    bucket = os.getenv("R2_BUCKET", "").strip()
    if s3 is None or not bucket:
        return 0
    carpeta_data = _BASE_DIR_REPO / "data"
    if not carpeta_data.exists():
        return 0
    subidos = 0
    for ruta_webp in sorted(carpeta_data.glob("*.webp")):
        try:
            s3.put_object(
                Bucket=bucket,
                Key=ruta_webp.name,
                Body=ruta_webp.read_bytes(),
                ContentType="image/webp",
                CacheControl="public, max-age=3600",
            )
            ruta_webp.unlink()
            subidos += 1
        except Exception as e:
            print(f"   [!] Pendiente R2 aún sin conexión ({ruta_webp.name}): {e}")
            break
    if subidos > 0:
        print(f"   [☁️ R2] {subidos} gráfico(s) WebP pendiente(s) sincronizado(s) y limpiado(s) de disco.")
    return subidos


def guardar_grafico_memoria(fig, ruta_relativa, dpi=140):
    """
    Renderiza la figura Matplotlib en memoria RAM, la convierte a WebP
    (lossless=True para quimica_halfa_* y espectro_sed_*, quality=90 para
    curva_luz_*) y la sube directamente a Cloudflare R2 retornando su URL
    pública. Solo escribe un respaldo .webp en data/ si la subida remota falla.
    """
    nombre_base = os.path.basename(str(ruta_relativa))
    nombre_webp = os.path.splitext(nombre_base)[0] + ".webp"
    es_lossless = nombre_webp.startswith(("quimica_halfa_", "espectro_sed_"))
    public_url = (os.getenv("R2_PUBLIC_URL") or R2_PUBLIC_URL_DEFAULT).rstrip("/")

    with io.BytesIO() as buf_png:
        try:
            fig.savefig(buf_png, format="png", dpi=dpi, bbox_inches="tight")
        finally:
            fig.clf()
            plt.close(fig)
            plt.close("all")

        buf_png.seek(0)
        with io.BytesIO() as buf_webp:
            with Image.open(buf_png) as img:
                if es_lossless:
                    img.save(buf_webp, format="WEBP", lossless=True, method=6)
                else:
                    img.save(buf_webp, format="WEBP", quality=90, method=6)
            webp_bytes = buf_webp.getvalue()

    s3 = _obtener_cliente_r2()
    bucket = os.getenv("R2_BUCKET", "").strip()
    ruta_respaldo_abs = _BASE_DIR_REPO / "data" / nombre_webp
    ruta_respaldo_rel = f"data/{nombre_webp}"

    if s3 is not None and bucket:
        try:
            s3.put_object(
                Bucket=bucket,
                Key=nombre_webp,
                Body=webp_bytes,
                ContentType="image/webp",
                CacheControl="public, max-age=3600",
            )
            if ruta_respaldo_abs.exists():
                try:
                    ruta_respaldo_abs.unlink()
                except OSError:
                    pass
            return f"{public_url}/{nombre_webp}"
        except Exception as e:
            print(f"   [!] Error subiendo {nombre_webp} a R2 ({e}). Guardando respaldo local WebP.")

    ruta_respaldo_abs.parent.mkdir(parents=True, exist_ok=True)
    ruta_respaldo_abs.write_bytes(webp_bytes)
    return ruta_respaldo_rel


def extraer_valor(dato):
    if np.ma.is_masked(dato) or str(dato) == "--":
        return "Desconocido"
    numero = dato.value if hasattr(dato, "value") else dato
    try:
        if np.isnan(float(numero)):
            return "Desconocido"
        return f"{float(numero):.2f}"
    except (ValueError, TypeError):
        return "Desconocido"


def calcular_distancia_hubble(z):
    try:
        if z is None or str(z).strip() == "" or str(z) == "Desconocido":
            return None, None
        z_float = float(z)
        if not np.isfinite(z_float) or z_float <= 0.001:
            return None, None
        c = 299792.458
        H0_local, H0_temprano = 73.0, 67.4
        dist_min_mpc, dist_max_mpc = (c * z_float) / H0_local, (c * z_float) / H0_temprano
        dist_min_mly, dist_max_mly = dist_min_mpc * 3.26156, dist_max_mpc * 3.26156
        return (
            f"Entre {dist_min_mpc:.2f} y {dist_max_mpc:.2f} Mpc",
            f"{dist_min_mly:.2f} a {dist_max_mly:.2f} M Años luz",
        )
    except (ValueError, TypeError):
        return None, None


# =====================================================================
# MÓDULO 1: EXOPLANETAS Y SED QUIESCENTE (ENTORNO ESTELAR)
# =====================================================================
def buscar_exoplanetas(coordenadas, tipo_evento="desconocido", radio_arcsec=60):
    print(f"\n[Estelar 1/2] 📡 Consultando NASA Exoplanet Archive (Radio de {radio_arcsec}\")...")
    tiene_planetas, planetas_info = False, []
    NasaExoplanetArchive.TIMEOUT = 8
    try:
        signal.signal(signal.SIGALRM, manejador_timeout_lab)
        signal.alarm(10)
        resultado = NasaExoplanetArchive.query_region(
            table="ps", coordinates=coordenadas, radius=radio_arcsec * u.arcsec
        )
        if resultado is not None and len(resultado) > 0:
            if "default_flag" in resultado.colnames:
                resultado = resultado[resultado["default_flag"] == 1]
            if len(resultado) > 0:
                tiene_planetas = True
                print(f"   [!!!] Confirmados {len(resultado)} exoplaneta(s) en un radio de {radio_arcsec}\".")
                for planeta in resultado:
                    nombre = _decodificar_texto(planeta["pl_name"])
                    masa = extraer_valor(planeta["pl_bmasse"])
                    periodo = extraer_valor(planeta["pl_orbper"])
                    planetas_info.append({"nombre": nombre, "masa_m_tierra": masa, "periodo_dias": periodo})
            else:
                print("   [-] Sin exoplanetas confirmados con bandera predeterminada.")
        else:
            print("   [-] Sistema aislado: no se registran exoplanetas confirmados.")
    except Exception as e:
        print(f"   [-] Error en catálogo NASA Exoplanet Archive: {e}")
        tiene_planetas = None
    finally:
        signal.alarm(0)
    return tiene_planetas, planetas_info


def buscar_espectro_y_fotometria(coordenadas, id_evento):
    print("\n[Estelar 2/2] 🌈 Evaluando distribución espectral de energía (SED quiescente)...")
    magnitudes_finales, l_validas, e_validas = [], [], []
    es_enana_roja = None

    try:
        signal.signal(signal.SIGALRM, manejador_timeout_lab)
        signal.alarm(10)
        custom_simbad = Simbad()
        custom_simbad.TIMEOUT = 8
        try:
            custom_simbad.add_votable_fields("flux(V)", "flux(R)", "flux(J)", "flux(H)", "flux(K)")
        except Exception:
            custom_simbad.add_votable_fields("V", "R", "J", "H", "K")
        resultado = custom_simbad.query_region(coordenadas, radius=5 * u.arcsec)

        if resultado is not None and len(resultado) > 0:
            bandas_simbad = ["V", "J", "H", "K"]
            long_onda_simbad = [5500, 12200, 16300, 21900]
            cols_posibles = [
                ("FLUX_V", "V"),
                ("FLUX_J", "J"),
                ("FLUX_H", "H"),
                ("FLUX_K", "K"),
            ]
            cols_upper = {c.upper(): c for c in resultado.colnames}

            for i, par_col in enumerate(cols_posibles):
                col_encontrada = next((cols_upper[c] for c in par_col if c in cols_upper), None)
                if col_encontrada is not None:
                    mag_raw = resultado[0][col_encontrada]
                    if not np.ma.is_masked(mag_raw):
                        try:
                            mag_float = float(mag_raw.value if hasattr(mag_raw, "value") else mag_raw)
                            if np.isfinite(mag_float):
                                magnitudes_finales.append(mag_float)
                                l_validas.append(long_onda_simbad[i])
                                e_validas.append(bandas_simbad[i])
                        except Exception:
                            pass
    except Exception:
        print("   [-] Sin fotometría multibanda histórica suficiente en Simbad.")
    finally:
        signal.alarm(0)

    if len(magnitudes_finales) < 2:
        return None, "Datos insuficientes para evaluación térmica SED"

    flujo_relativo = 10.0 ** (-0.4 * np.array(magnitudes_finales, dtype=float))
    flujo_relativo /= np.max(flujo_relativo)
    flujos_ir = [f for l, f in zip(l_validas, flujo_relativo) if l > 10000]
    flujos_vis = [f for l, f in zip(l_validas, flujo_relativo) if l < 7000]
    es_enana_roja = bool(
        (flujos_ir and flujos_vis and max(flujos_ir) > (max(flujos_vis) * 2.0))
        or (flujos_ir and not flujos_vis)
    )

    plt.style.use("dark_background")
    fig = plt.figure(figsize=(11, 5.2))
    fig.patch.set_facecolor("#0f0f0f")
    ax = fig.gca()
    ax.set_facecolor("#141923")
    ax.plot(l_validas, flujo_relativo, color="#ff7700", marker="o", linestyle="-", linewidth=2, markersize=8)
    for i, txt in enumerate(e_validas):
        ax.annotate(txt, (l_validas[i], flujo_relativo[i]), textcoords="offset points", xytext=(0, 10), ha="center", color="cyan", fontsize=10)
    ax.set_title(f"Distribución de Energía Quiescente (Archivo) — {id_evento}", color="white", pad=16)
    ax.set_xlabel(r"Longitud de Onda ($\AA$)", color="lightgray")
    ax.set_ylabel("Flujo Relativo Normalizado", color="lightgray")
    ax.grid(True, color="#2a3444", linestyle=":", alpha=0.6)
    guardar_grafico_memoria(fig, f"data/espectro_sed_{sanitizar_oid(id_evento)}.webp")

    estado = (
        "Emisión infrarroja dominante en reposo (compatible con estrella fría / Enana M)"
        if es_enana_roja
        else "Emisión óptica dominante en reposo"
    )
    return es_enana_roja, estado


# =====================================================================
# MÓDULO 2: GALAXIA ANFITRIONA (NASA NED ACOTADO Y ORDENADO POR CERCANÍA)
# =====================================================================
def buscar_galaxia_anfitriona(coordenadas, radio_arcsec=30):
    print(f"\n[Extragaláctico] 🌌 Buscando galaxia anfitriona en NASA NED (radio {radio_arcsec}\")...")
    galaxia = "Desconocida"
    redshift = None
    sep_min_arcsec = None

    try:
        signal.signal(signal.SIGALRM, manejador_timeout_lab)
        signal.alarm(10)
        Ned.TIMEOUT = 8
        resultado = Ned.query_region(coordenadas, radius=radio_arcsec * u.arcsec)

        if resultado is not None and len(resultado) > 0:
            candidatos_ned = []
            cols_upper = {c.upper(): c for c in resultado.colnames}
            col_name = cols_upper.get("OBJECT NAME")
            col_type = cols_upper.get("TYPE")
            col_z = cols_upper.get("REDSHIFT")
            col_ra = cols_upper.get("RA")
            col_dec = cols_upper.get("DEC")
            col_sep = cols_upper.get("SEPARATION")

            codigos_extragal = ("G", "GALAXY", "QSO", "AGN", "BLAZAR", "SY1", "SY2", "GPAIR", "GTRPL")
            prefijos_gal = ("NGC ", "IC ", "UGC ", "ESO ", "MCG ", "2MASX", "WISEA", "LEDA", "PGC ", "SDSS ")

            for fila in resultado:
                nombre_obj = _decodificar_texto(fila[col_name]) if col_name else ""
                otype = _decodificar_texto(fila[col_type]) if col_type else ""
                tipo_u = otype.upper()

                es_extragal = (
                    tipo_u in codigos_extragal
                    or any(c in tipo_u for c in ("GALAXY", "QSO", "AGN", "BLAZAR", "SY1", "SY2"))
                    or any(nombre_obj.upper().startswith(p) for p in prefijos_gal)
                )
                if not es_extragal:
                    continue

                sep_arcsec = None
                if col_ra and col_dec:
                    try:
                        ra_v = float(fila[col_ra])
                        dec_v = float(fila[col_dec])
                        if np.isfinite(ra_v) and np.isfinite(dec_v):
                            sep_arcsec = float(
                                coordenadas.separation(SkyCoord(ra=ra_v * u.deg, dec=dec_v * u.deg, frame="icrs")).arcsec
                            )
                    except Exception:
                        pass
                if sep_arcsec is None and col_sep is not None:
                    try:
                        sep_arcsec = float(fila[col_sep]) * 60.0
                    except Exception:
                        sep_arcsec = float(radio_arcsec)

                z_val = None
                if col_z is not None and not np.ma.is_masked(fila[col_z]):
                    try:
                        zf = float(fila[col_z])
                        if np.isfinite(zf) and zf > 0.0005:
                            z_val = zf
                    except Exception:
                        pass

                candidatos_ned.append((sep_arcsec if sep_arcsec is not None else 999.0, nombre_obj, otype, z_val))

            if candidatos_ned:
                candidatos_ned.sort(key=lambda item: item[0])
                sep_min_arcsec, galaxia, otype_sel, redshift = candidatos_ned[0]
                print(
                    f"   [+] Entidad más cercana en NED: {galaxia} (Tipo: {otype_sel} | Sep: {sep_min_arcsec:.2f}\" | z: {redshift})"
                )
    except Exception as e:
        print(f"   [-] Sin coincidencia o timeout en NASA NED: {e}")
    finally:
        signal.alarm(0)

    return galaxia, redshift, (round(sep_min_arcsec, 2) if sep_min_arcsec is not None else None)


# =====================================================================
# MÓDULO 3: CLIENTE DIRECTO SDSS DR17 (SQL GET POR SUBLOTES + SAS LITE)
# =====================================================================
def _ejecutar_sql_sdss_get(sub_coords, radio_arcmin, sesion, timeout=25, max_reintentos=3):
    """
    Ejecuta una consulta compacta vía HTTP GET contra SkyServer DR17 SqlSearch.
    """
    selects = []
    for pos, (idx, ra_v, dec_v) in enumerate(sub_coords):
        if pos == 0:
            selects.append(
                f"SELECT {int(idx)} AS idx,n.distance*60.0 AS sep_arcsec,"
                f"s.plate,s.mjd,s.fiberID AS fiberid,s.run2d,s.survey,s.instrument,"
                f"s.sciencePrimary AS science_primary,s.z,s.zErr AS z_err,"
                f"s.zWarning AS zwarning,s.class AS sdss_class,s.subClass AS sdss_subclass "
                f"FROM dbo.fGetNearbySpecObjEq({float(ra_v):.6f},{float(dec_v):.6f},{radio_arcmin}) n "
                f"JOIN SpecObjAll s ON s.specObjID=n.specObjID"
            )
        else:
            selects.append(
                f"SELECT {int(idx)},n.distance*60.0,"
                f"s.plate,s.mjd,s.fiberID,s.run2d,s.survey,s.instrument,"
                f"s.sciencePrimary,s.z,s.zErr,s.zWarning,s.class,s.subClass "
                f"FROM dbo.fGetNearbySpecObjEq({float(ra_v):.6f},{float(dec_v):.6f},{radio_arcmin}) n "
                f"JOIN SpecObjAll s ON s.specObjID=n.specObjID"
            )

    sql = " UNION ALL ".join(selects)
    ultimo_error = None

    for intento in range(max_reintentos):
        try:
            resp = sesion.get(
                SDSS_SQL_URL,
                params={"cmd": sql, "format": "json"},
                timeout=timeout,
            )
            if resp.status_code == 200:
                try:
                    payload = resp.json()
                except Exception:
                    ultimo_error = "Respuesta no JSON desde SkyServer"
                    time.sleep(2.0 * (intento + 1))
                    continue

                if isinstance(payload, dict) and payload.get("error"):
                    ultimo_error = f"Error SQL SkyServer: {payload.get('error')}"
                    time.sleep(2.0 * (intento + 1))
                    continue

                filas = []
                if isinstance(payload, list) and len(payload) > 0 and isinstance(payload[0], dict):
                    filas = payload[0].get("Rows") or []
                return filas, None

            if resp.status_code in (429, 500, 502, 503, 504):
                ultimo_error = f"HTTP {resp.status_code} en SkyServer"
                time.sleep(2.5 * (intento + 1))
                continue

            ultimo_error = f"HTTP {resp.status_code} en SkyServer"
            break
        except Exception as e:
            ultimo_error = f"Excepción SkyServer: {e}"
            time.sleep(2.0 * (intento + 1))

    return None, (ultimo_error or "Error desconocido en SkyServer")


def consultar_sdss_lote(lista_coords, radio_arcsec=5.0, sesion=None, timeout=25, max_reintentos=3, tamano_sublote=4):
    """
    Consulta SkyServer DR17 SQL vía HTTP GET en sublotes seguros (máx. 4
    coordenadas por URL para mantenerse bajo el límite de query string de IIS).
    Si un sublote múltiple falla, reintenta individualmente antes de reportar error.
    Devuelve: (dict_mejor_por_idx, error_str_o_None).
    """
    validas = [
        (int(idx), float(ra_v), float(dec_v))
        for idx, ra_v, dec_v in (lista_coords or [])
        if ra_v is not None and dec_v is not None and np.isfinite(ra_v) and np.isfinite(dec_v)
    ]
    if not validas:
        return {}, None

    radio_arcmin = round(float(radio_arcsec) / 60.0, 6)
    sesion_propia = sesion is None
    if sesion_propia:
        sesion = requests.Session()
        sesion.headers.update(HTTP_HEADERS_MAGALLANES)

    agrupados = {}
    try:
        for ini in range(0, len(validas), tamano_sublote):
            sub = validas[ini : ini + tamano_sublote]
            filas, err = _ejecutar_sql_sdss_get(
                sub, radio_arcmin, sesion, timeout=timeout, max_reintentos=max_reintentos
            )

            if err is not None and len(sub) > 1:
                filas_rec = []
                for item_unico in sub:
                    f_u, err_u = _ejecutar_sql_sdss_get(
                        [item_unico], radio_arcmin, sesion, timeout=timeout, max_reintentos=2
                    )
                    if err_u is not None:
                        return {}, err_u
                    if f_u:
                        filas_rec.extend(f_u)
                    time.sleep(0.15)
                filas = filas_rec
            elif err is not None:
                return {}, err

            for r in (filas or []):
                try:
                    idx_k = int(r["idx"])
                except Exception:
                    continue
                agrupados.setdefault(idx_k, []).append(r)

            if ini + tamano_sublote < len(validas):
                time.sleep(0.20)
    finally:
        if sesion_propia:
            sesion.close()

    mejores = {}
    for idx_k, cand_list in agrupados.items():
        cand_list.sort(
            key=lambda x: (
                0 if int(x.get("science_primary") or 0) == 1 else 1,
                float(x.get("sep_arcsec") if x.get("sep_arcsec") is not None else 999.0),
            )
        )
        mejores[idx_k] = cand_list[0]

    return mejores, None


def _construir_urls_fits_sdss(meta):
    """
    Construye en orden de prioridad las URLs directas al archivo reducido
    spectra/lite en el servidor estático SAS de SDSS DR17.
    """
    plate = int(meta["plate"])
    mjd = int(meta["mjd"])
    fiberid = int(meta["fiberid"])
    run2d = str(meta.get("run2d") or "").strip()
    survey = str(meta.get("survey") or "").strip().lower()
    instrument = str(meta.get("instrument") or "").strip().upper()

    plate_dir = f"{plate:04d}"
    nombre_fits = f"spec-{plate_dir}-{mjd:05d}-{fiberid:04d}.fits"

    es_eboss = (
        instrument == "BOSS"
        or survey in ("boss", "eboss")
        or run2d.lower().startswith("v5")
    )

    urls = []
    if es_eboss:
        if run2d:
            urls.append(f"{SDSS_SAS_BASE}/eboss/spectro/redux/{run2d}/spectra/lite/{plate_dir}/{nombre_fits}")
        if run2d != "v5_13_2":
            urls.append(f"{SDSS_SAS_BASE}/eboss/spectro/redux/v5_13_2/spectra/lite/{plate_dir}/{nombre_fits}")
        if run2d:
            urls.append(f"{SDSS_SAS_BASE}/sdss/spectro/redux/{run2d}/spectra/lite/{plate_dir}/{nombre_fits}")
    else:
        if run2d:
            urls.append(f"{SDSS_SAS_BASE}/sdss/spectro/redux/{run2d}/spectra/lite/{plate_dir}/{nombre_fits}")
        for r_alt in ("26", "103", "104"):
            if r_alt != run2d:
                urls.append(f"{SDSS_SAS_BASE}/sdss/spectro/redux/{r_alt}/spectra/lite/{plate_dir}/{nombre_fits}")
        if run2d:
            urls.append(f"{SDSS_SAS_BASE}/eboss/spectro/redux/{run2d}/spectra/lite/{plate_dir}/{nombre_fits}")

    unicas = []
    for u_item in urls:
        if u_item not in unicas:
            unicas.append(u_item)
    return unicas


def descargar_fits_sdss_lite(meta, sesion=None, timeout=18, max_reintentos=3):
    """
    Descarga directamente en RAM el FITS spectra/lite (~150-350 KB) desde
    dr17.sdss.org sin pasar por astroquery ni llenar caché en disco.
    """
    urls = _construir_urls_fits_sdss(meta)
    sesion_propia = sesion is None
    if sesion_propia:
        sesion = requests.Session()
        sesion.headers.update(HTTP_HEADERS_MAGALLANES)

    hubo_error_red = False
    try:
        for url in urls:
            for intento in range(max_reintentos):
                try:
                    resp = sesion.get(url, timeout=timeout)
                    if resp.status_code == 200 and len(resp.content) > 2880:
                        return resp.content, "ok"
                    if resp.status_code == 404:
                        break
                    if resp.status_code in (429, 500, 502, 503, 504):
                        hubo_error_red = True
                        time.sleep(2.0 * (intento + 1))
                        continue
                    break
                except Exception:
                    hubo_error_red = True
                    time.sleep(2.0 * (intento + 1))
    finally:
        if sesion_propia:
            sesion.close()

    return None, ("error_red" if hubo_error_red else "no_encontrado")


def _evaluar_linea_espectral(lam_v, flujo_v, sigma_v, modelo_v, linea_cfg, z_sdss):
    factor = 1.0 + z_sdss
    lam_obs = linea_cfg["rest_wl"] * factor
    hw_obs = linea_cfg["hw_rest"] * factor

    mask_win = (lam_v >= lam_obs - hw_obs) & (lam_v <= lam_obs + hw_obs)
    if int(np.sum(mask_win)) < 3:
        return None

    c_izq_0, c_izq_1 = linea_cfg["c_izq"][0] * factor, linea_cfg["c_izq"][1] * factor
    c_der_0, c_der_1 = linea_cfg["c_der"][0] * factor, linea_cfg["c_der"][1] * factor
    mask_izq = (lam_v >= lam_obs + c_izq_0) & (lam_v <= lam_obs + c_izq_1)
    mask_der = (lam_v >= lam_obs + c_der_0) & (lam_v <= lam_obs + c_der_1)

    tiene_izq = int(np.sum(mask_izq)) >= 3
    tiene_der = int(np.sum(mask_der)) >= 3
    if not tiene_izq and not tiene_der:
        return {
            "nombre": linea_cfg["nombre"],
            "rest_wl": linea_cfg["rest_wl"],
            "lam_obs": round(lam_obs, 2),
            "estado": "esperada",
            "snr": None,
            "ew_rest": None,
        }

    lam_win = lam_v[mask_win]
    flujo_win = flujo_v[mask_win]
    sigma_win = sigma_v[mask_win]
    mod_win = modelo_v[mask_win]

    if tiene_izq and tiene_der:
        x1 = float(np.median(lam_v[mask_izq]))
        x2 = float(np.median(lam_v[mask_der]))
        y1_obs, y2_obs = float(np.median(flujo_v[mask_izq])), float(np.median(flujo_v[mask_der]))
        y1_mod, y2_mod = float(np.median(modelo_v[mask_izq])), float(np.median(modelo_v[mask_der]))
        if abs(x2 - x1) > 1e-6:
            pend_obs = (y2_obs - y1_obs) / (x2 - x1)
            pend_mod = (y2_mod - y1_mod) / (x2 - x1)
            cont_obs = y1_obs + pend_obs * (lam_win - x1)
            cont_mod = y1_mod + pend_mod * (lam_win - x1)
        else:
            cont_obs = np.full_like(lam_win, 0.5 * (y1_obs + y2_obs))
            cont_mod = np.full_like(lam_win, 0.5 * (y1_mod + y2_mod))
    elif tiene_izq:
        cont_obs = np.full_like(lam_win, float(np.median(flujo_v[mask_izq])))
        cont_mod = np.full_like(lam_win, float(np.median(modelo_v[mask_izq])))
    else:
        cont_obs = np.full_like(lam_win, float(np.median(flujo_v[mask_der])))
        cont_mod = np.full_like(lam_win, float(np.median(modelo_v[mask_der])))

    dlam = np.gradient(lam_win)
    s_obs = float(np.sum((flujo_win - cont_obs) * dlam))
    s_mod = float(np.sum((mod_win - cont_mod) * dlam))
    sigma_s = float(np.sqrt(np.sum((sigma_win * dlam) ** 2)))

    if sigma_s <= 0.0 or not np.isfinite(sigma_s):
        snr_obs, snr_mod = 0.0, 0.0
    else:
        snr_obs = s_obs / sigma_s
        snr_mod = s_mod / sigma_s

    if snr_obs >= 4.0 and snr_mod >= 2.5:
        estado = "emision"
    elif snr_obs <= -4.0 and snr_mod <= -2.5:
        estado = "absorcion"
    else:
        estado = "esperada"

    ew_rest = None
    if linea_cfg["nombre"] == "Hα":
        cont_med = float(np.median(cont_obs))
        if cont_med > 0.0 and np.all(cont_obs > 0.0):
            ew_obs = _integrar_trapecio(1.0 - (flujo_win / cont_obs), lam_win)
            ew_rest = round(ew_obs / factor, 2)

    return {
        "nombre": linea_cfg["nombre"],
        "rest_wl": linea_cfg["rest_wl"],
        "lam_obs": round(lam_obs, 2),
        "estado": estado,
        "snr": round(snr_obs, 2),
        "ew_rest": ew_rest,
    }


def _dibujar_espectro_sdss(
    lam_v, flujo_v, modelo_v, tiene_modelo_sdss,
    id_evento, clase_sdss, subclase_sdss, z_sdss, z_err, zwarning,
    z_confiable, sep_arcsec, lineas_detectadas, lineas_esperadas, ruta_salida
):
    plt.style.use("dark_background")
    fig, ax = plt.subplots(figsize=(13.5, 6.2))
    fig.patch.set_facecolor("#0f0f0f")
    ax.set_facecolor("#121822")

    ax.plot(
        lam_v, flujo_v,
        color="#38bdf8", linewidth=0.75, alpha=0.38,
        label="Flujo observado SDSS (píxeles válidos)", zorder=2
    )
    etiqueta_mod = "Modelo espectral SDSS" if tiene_modelo_sdss else "Referencia suavizada"
    ax.plot(
        lam_v, modelo_v,
        color="#e6f4ff", linewidth=1.25, alpha=0.92,
        label=etiqueta_mod, zorder=3
    )

    f_ref = modelo_v if tiene_modelo_sdss else flujo_v
    p_low = float(np.percentile(np.concatenate([flujo_v, f_ref]), 1.5))
    p_high = float(np.percentile(np.concatenate([flujo_v, f_ref]), 99.0))
    amplitud = max(p_high - p_low, 1.0)
    ax.set_ylim(p_low - 0.18 * amplitud, p_high + 0.28 * amplitud)

    lam_min, lam_max = float(lam_v.min()), float(lam_v.max())
    ax.set_xlim(lam_min, lam_max)
    min_dx = (lam_max - lam_min) * 0.068
    trans_x = ax.get_xaxis_transform()

    if z_confiable:
        niveles_inf = [0.03, 0.095]
        ult_x_inf = [-1e9 for _ in niveles_inf]
        dibujo_esp = False
        for item in sorted(lineas_esperadas, key=lambda d: d["lam_obs"]):
            lx = item["lam_obs"]
            ax.axvline(
                x=lx, color="#94a3b8", linestyle=":", linewidth=0.95, alpha=0.28,
                label="Referencia esperada (sin señal clara)" if not dibujo_esp else None,
                zorder=1,
            )
            dibujo_esp = True
            nivel_elegido = 0
            for idx_n, ux in enumerate(ult_x_inf):
                if lx - ux >= min_dx:
                    nivel_elegido = idx_n
                    break
            else:
                nivel_elegido = int(np.argmin(ult_x_inf))
            ult_x_inf[nivel_elegido] = lx
            ax.text(
                lx, niveles_inf[nivel_elegido], item["nombre"],
                transform=trans_x, color="#94a3b8", alpha=0.65,
                fontsize=8.2, ha="center", va="bottom", zorder=4,
            )

        niveles_sup = [0.96, 0.89, 0.82]
        ult_x_sup = [-1e9 for _ in niveles_sup]
        dibujo_em = False
        dibujo_abs = False

        for item in sorted(lineas_detectadas, key=lambda d: d["lam_obs"]):
            lx = item["lam_obs"]
            es_em = item["estado"] == "emision"
            color_l = "#ff5c5c" if es_em else "#f5b041"
            ls_l = "--" if es_em else "-."
            sufijo = "Em." if es_em else "Abs."
            etiqueta_leg = None
            if es_em and not dibujo_em:
                etiqueta_leg = "Línea detectada (Emisión, SNR ≥ 4)"
                dibujo_em = True
            elif (not es_em) and not dibujo_abs:
                etiqueta_leg = "Línea detectada (Absorción, SNR ≤ -4)"
                dibujo_abs = True

            ax.axvline(
                x=lx, color=color_l, linestyle=ls_l, linewidth=1.35, alpha=0.88,
                label=etiqueta_leg, zorder=4,
            )

            nivel_elegido = 0
            for idx_n, ux in enumerate(ult_x_sup):
                if lx - ux >= min_dx:
                    nivel_elegido = idx_n
                    break
            else:
                nivel_elegido = int(np.argmin(ult_x_sup))
            ult_x_sup[nivel_elegido] = lx

            ax.text(
                lx, niveles_sup[nivel_elegido], f"{item['nombre']} ({sufijo})",
                transform=trans_x, color=color_l, fontsize=8.8, fontweight="bold",
                ha="center", va="top", zorder=5,
                bbox=dict(boxstyle="round,pad=0.18", facecolor="#0f141e", edgecolor=color_l, alpha=0.82, lw=0.7),
            )
    else:
        ax.text(
            0.5, 0.93,
            f"Redshift no confiable en SDSS (ZWARNING = {zwarning}) — Se omiten marcas de líneas espectrales",
            transform=ax.transAxes, color="#fbbf24", fontsize=10, fontweight="bold",
            ha="center", va="top",
            bbox=dict(boxstyle="round,pad=0.35", facecolor="#1f1a0d", edgecolor="#f59e0b", alpha=0.9),
        )

    clase_txt = clase_sdss or "Sin clase"
    if subclase_sdss:
        clase_txt = f"{clase_txt} ({subclase_sdss})"
    sep_txt = f" | Sep. {sep_arcsec:.2f}\"" if sep_arcsec is not None else ""
    if z_confiable and z_sdss is not None:
        z_err_txt = f" ± {z_err:.5f}" if (z_err is not None and np.isfinite(z_err)) else ""
        subtitulo = f"Objeto base SDSS: {clase_txt} | z = {z_sdss:.5f}{z_err_txt} (vacío, ZWARNING=0){sep_txt}"
    else:
        subtitulo = f"Objeto base SDSS: {clase_txt} | Redshift sin validación confiable{sep_txt}"

    ax.set_title(f"Análisis Espectroscópico (Archivo SDSS) — {id_evento}\n{subtitulo}", color="white", fontsize=12.5, pad=14)
    ax.set_xlabel("Longitud de Onda Observada en Vacío (Å)", color="#cbd5e1", fontsize=11)
    ax.set_ylabel(r"Flujo ($10^{-17}\ \mathrm{erg\ s^{-1}\ cm^{-2}\ \AA^{-1}}$)", color="#cbd5e1", fontsize=11)
    ax.grid(True, color="#253245", linestyle=":", alpha=0.55)
    ax.legend(loc="lower right", facecolor="#0d131d", edgecolor="#334155", fontsize=9, framealpha=0.92)
    plt.tight_layout()

    return guardar_grafico_memoria(fig, ruta_salida)


def _plantilla_spec_vacio(estado_consulta="sin_espectro", nota="Sin datos espectroscópicos públicos en SDSS"):
    return {
        "disponible": False,
        "estado_consulta": estado_consulta,
        "fuente": "Ninguna",
        "separacion_arcsec": None,
        "clase_sdss": None,
        "subclase_sdss": None,
        "redshift_sdss": None,
        "z_err_sdss": None,
        "zwarning": None,
        "z_confiable": False,
        "ew_halfa_rest": None,
        "emision_halfa_activa": False,
        "lineas_detectadas": [],
        "lineas_esperadas_sin_senal": [],
        "nota": nota,
        "ruta_grafico": None,
    }


def analizar_espectroscopia_desde_meta(meta_sdss, id_evento, tipo_evento="desconocido", sesion=None):
    """
    Descarga el FITS spectra/lite desde SAS a partir de los metadatos SQL de SDSS,
    extrae HDU 1 y HDU 2 con consumo mínimo de RAM y genera el gráfico calibrado en vacío.
    """
    id_limpio = sanitizar_oid(id_evento)
    sep_arcsec = round(float(meta_sdss["sep_arcsec"]), 2) if meta_sdss.get("sep_arcsec") is not None else None

    contenido_fits, estado_dl = descargar_fits_sdss_lite(meta_sdss, sesion=sesion)
    if estado_dl == "error_red":
        return _plantilla_spec_vacio("error_red", "Error temporal de red al descargar FITS lite desde SAS SDSS")
    if contenido_fits is None:
        return _plantilla_spec_vacio("no_encontrado", "Metadato en SDSS sin archivo spectra/lite público en SAS DR17")

    try:
        with fits.open(io.BytesIO(contenido_fits), memmap=False) as hdul:
            datos = hdul[1].data
            col_flux = _obtener_columna_fits(datos, "flux")
            col_loglam = _obtener_columna_fits(datos, "loglam")
            col_ivar = _obtener_columna_fits(datos, "ivar")
            col_model = _obtener_columna_fits(datos, "model")

            if col_flux is None or col_loglam is None:
                return _plantilla_spec_vacio("sin_datos", "FITS SDSS sin columnas de flujo/longitud de onda")

            long_onda = 10.0 ** np.array(col_loglam, dtype=np.float64, copy=True)
            flujo = np.array(col_flux, dtype=np.float64, copy=True)
            ivar = np.array(col_ivar, dtype=np.float64, copy=True) if col_ivar is not None else np.ones_like(flujo)
            mod_arr = np.array(col_model, dtype=np.float64, copy=True) if col_model is not None else None

            z_sdss, z_err, zwarning, clase_sdss, subclase_sdss = None, None, None, "", ""
            if len(hdul) > 2 and hdul[2].data is not None and len(hdul[2].data) > 0:
                meta_hdu = hdul[2].data
                c_z = _obtener_columna_fits(meta_hdu, "Z")
                c_zerr = _obtener_columna_fits(meta_hdu, "Z_ERR")
                c_zwarn = _obtener_columna_fits(meta_hdu, "ZWARNING")
                c_cls = _obtener_columna_fits(meta_hdu, "CLASS")
                c_sub = _obtener_columna_fits(meta_hdu, "SUBCLASS")

                if c_z is not None:
                    try:
                        z_sdss = float(c_z[0])
                    except Exception:
                        z_sdss = None
                if c_zerr is not None:
                    try:
                        z_err = float(c_zerr[0])
                    except Exception:
                        z_err = None
                if c_zwarn is not None:
                    try:
                        zwarning = int(c_zwarn[0])
                    except Exception:
                        zwarning = None
                if c_cls is not None:
                    clase_sdss = _decodificar_texto(c_cls[0])
                if c_sub is not None:
                    subclase_sdss = _decodificar_texto(c_sub[0])
    except Exception as e:
        return _plantilla_spec_vacio("sin_datos", f"Error leyendo FITS SDSS lite: {e}")
    finally:
        del contenido_fits

    if z_sdss is None and meta_sdss.get("z") is not None:
        try:
            z_sdss = float(meta_sdss["z"])
        except Exception:
            pass
    if z_err is None and meta_sdss.get("z_err") is not None:
        try:
            z_err = float(meta_sdss["z_err"])
        except Exception:
            pass
    if zwarning is None and meta_sdss.get("zwarning") is not None:
        try:
            zwarning = int(meta_sdss["zwarning"])
        except Exception:
            pass
    if not clase_sdss and meta_sdss.get("sdss_class"):
        clase_sdss = str(meta_sdss["sdss_class"]).strip()
    if not subclase_sdss and meta_sdss.get("sdss_subclass"):
        subclase_sdss = str(meta_sdss["sdss_subclass"]).strip()

    mascara_valida = np.isfinite(long_onda) & np.isfinite(flujo) & np.isfinite(ivar) & (ivar > 0.0)
    if int(np.sum(mascara_valida)) < 50:
        return _plantilla_spec_vacio("sin_datos", "Espectro SDSS sin suficientes píxeles válidos (ivar > 0)")

    lam_v = long_onda[mascara_valida]
    flujo_v = flujo[mascara_valida]
    sigma_v = 1.0 / np.sqrt(ivar[mascara_valida])

    tiene_modelo_sdss = False
    if mod_arr is not None:
        mod_raw = mod_arr[mascara_valida]
        if np.all(np.isfinite(mod_raw)) and np.any(mod_raw != 0.0):
            modelo_v = mod_raw
            tiene_modelo_sdss = True
        else:
            modelo_v = _suavizar_mediana(flujo_v, ventana=7)
    else:
        modelo_v = _suavizar_mediana(flujo_v, ventana=7)

    z_confiable = (
        zwarning == 0
        and z_sdss is not None
        and np.isfinite(z_sdss)
        and z_sdss > -0.01
    )

    lineas_detectadas = []
    lineas_esperadas = []
    ew_halfa_rest = None
    emision_halfa_activa = False

    if z_confiable:
        catalogo_lineas = obtener_catalogo_lineas_vacio(clase_sdss, tipo_evento)
        lam_min, lam_max = float(lam_v.min()), float(lam_v.max())

        for linea_cfg in catalogo_lineas:
            lam_obs = linea_cfg["rest_wl"] * (1.0 + z_sdss)
            if not (lam_min + 25.0 <= lam_obs <= lam_max - 25.0):
                continue
            ev_linea = _evaluar_linea_espectral(lam_v, flujo_v, sigma_v, modelo_v, linea_cfg, z_sdss)
            if ev_linea is None:
                continue
            if ev_linea["nombre"] == "Hα" and ev_linea["ew_rest"] is not None:
                ew_halfa_rest = ev_linea["ew_rest"]
                emision_halfa_activa = (ev_linea["estado"] == "emision" and ew_halfa_rest < -1.0)

            if ev_linea["estado"] in ("emision", "absorcion"):
                lineas_detectadas.append(ev_linea)
            else:
                lineas_esperadas.append(ev_linea)

    ruta_graf = f"data/quimica_halfa_{id_limpio}.webp"
    ruta_graf = _dibujar_espectro_sdss(
        lam_v, flujo_v, modelo_v, tiene_modelo_sdss,
        id_evento, clase_sdss, subclase_sdss, z_sdss, z_err, zwarning,
        z_confiable, sep_arcsec, lineas_detectadas, lineas_esperadas, ruta_graf
    )

    nota_final = (
        f"Espectro de archivo SDSS ({clase_sdss or 'Sin clase'}): "
        f"{len(lineas_detectadas)} línea(s) detectada(s), {len(lineas_esperadas)} referencia(s) esperada(s) sin señal clara."
        if z_confiable
        else f"Espectro de archivo SDSS con ZWARNING={zwarning}: redshift no confiable para identificación de líneas."
    )

    return {
        "disponible": True,
        "estado_consulta": "ok",
        "fuente": "SDSS",
        "separacion_arcsec": sep_arcsec,
        "clase_sdss": clase_sdss or None,
        "subclase_sdss": subclase_sdss or None,
        "redshift_sdss": round(z_sdss, 5) if (z_sdss is not None and np.isfinite(z_sdss)) else None,
        "z_err_sdss": round(z_err, 5) if (z_err is not None and np.isfinite(z_err)) else None,
        "zwarning": zwarning,
        "z_confiable": z_confiable,
        "ew_halfa_rest": ew_halfa_rest,
        "emision_halfa_activa": emision_halfa_activa,
        "lineas_detectadas": lineas_detectadas,
        "lineas_esperadas_sin_senal": lineas_esperadas,
        "nota": nota_final,
        "ruta_grafico": ruta_graf,
    }


def analizar_espectroscopia_activa(coordenadas, id_evento, tipo_evento="desconocido", sesion=None):
    """
    Consulta un único objeto contra SkyServer DR17 JSON vía GET + SAS lite (usado por hunter.py).
    """
    print(f"\n[Espectroscopía] 🔬 Consultando archivo SDSS DR17 para {id_evento}...")
    if coordenadas.dec.degree <= -20.0:
        print("   [-] Coordenada austral (Dec <= -20°): fuera de cobertura SDSS.")
        return _plantilla_spec_vacio("fuera_cobertura", "Coordenada austral (Dec <= -20°): fuera de cobertura SDSS")

    matches, err_sql = consultar_sdss_lote(
        [(0, float(coordenadas.ra.degree), float(coordenadas.dec.degree))],
        radio_arcsec=5.0,
        sesion=sesion,
        timeout=15,
        max_reintentos=2,
    )
    if err_sql:
        print(f"   [-] Error temporal en SkyServer SDSS: {err_sql}")
        return _plantilla_spec_vacio("error_red", f"Error temporal en SkyServer SDSS: {err_sql}")

    if 0 not in matches:
        print("   [-] SDSS no registra espectro de archivo para esta coordenada.")
        return _plantilla_spec_vacio("sin_espectro", "Sin datos espectroscópicos públicos en SDSS")

    res = analizar_espectroscopia_desde_meta(matches[0], id_evento, tipo_evento, sesion=sesion)
    if res["disponible"]:
        print(f"   [+] {res['nota']}")
    else:
        print(f"   [-] {res['nota']}")
    return res


# =====================================================================
# PIPELINE PRINCIPAL DE LABORATORIO (GENERA Y RETORNA FICHA JSON)
# =====================================================================
def ejecutar_pipeline_magallanes(
    ra_deg,
    dec_deg,
    id_evento="Desconocido",
    tipo_evento="supernova",
    distancia_real="Desconocida",
    mjd_deteccion=None,
    reporte_matematico="",
    extra_datos_hunter=None,
):
    extra = dict(extra_datos_hunter) if isinstance(extra_datos_hunter, dict) else {}
    id_limpio = sanitizar_oid(id_evento)
    coordenadas = SkyCoord(ra=float(ra_deg) * u.degree, dec=float(dec_deg) * u.degree, frame="icrs")

    tipo_inicial = str(tipo_evento or "supernova").lower().strip()
    print(f"\n[ESTACIÓN MAGALLANES] Iniciando análisis científico para: {id_evento} ({tipo_inicial.upper()})")

    escudo_hit = extra.get("escudo_tns_hit")
    red_origen = extra.get("red_origen", "Desconocida")
    es_tns = (str(red_origen).strip() == "TNS_GLOBAL") or bool(escudo_hit)

    url_tns = None
    if escudo_hit:
        cod_tns = str(escudo_hit).strip().split()[-1]
        url_tns = f"https://www.wis-tns.org/object/{cod_tns}"

    redshift_simbad = extra.get("redshift_cazado")
    try:
        z_simbad_val = float(redshift_simbad) if (redshift_simbad not in (None, "", "Desconocido")) else None
        if z_simbad_val is not None and (not np.isfinite(z_simbad_val) or z_simbad_val <= 0.001):
            z_simbad_val = None
    except (ValueError, TypeError):
        z_simbad_val = None

    entorno_estelar = {
        "distancia_estelar": distancia_real if distancia_real else "Desconocida",
        "contraparte_catalogo": extra.get("contraparte_catalogo"),
        "tiene_exoplanetas": None,
        "exoplanetas": [],
        "sed_enana_roja": None,
        "sed_estado": "No aplica (rama extragaláctica)",
    }

    entorno_cosmologico = {
        "galaxia_anfitriona": "No aplica (rama estelar)",
        "separacion_galaxia_arcsec": None,
        "redshift": None,
        "fuente_redshift": None,
        "distancia_hubble_mpc": None,
        "distancia_hubble_mly": None,
    }

    vip_exoplanetas = False

    try:
        # Paso 1: Evaluar espectroscopía SDSS antes de bifurcar entre rama estelar y extragaláctica
        info_spec = analizar_espectroscopia_activa(coordenadas, id_limpio, tipo_inicial)

        # Paso 2: Evaluar regla conservadora de curación espectroscópica (Opción A)
        eval_sdss = evaluar_reclasificacion_sdss(tipo_inicial, info_spec, es_tns=es_tns)
        tipo_final = eval_sdss["tipo_final"]
        analisis_previo = extra.get("analisis_magallanes", "")
        regla_previa = extra.get("regla_aplicada")

        if eval_sdss["reclasificado"]:
            analisis_final = eval_sdss["analisis_nuevo"]
            regla_final = eval_sdss["regla_sdss"]
            print(
                f"   [★] CURACIÓN ESPECTROSCÓPICA SDSS (Opción A): "
                f"{tipo_inicial.upper()} -> {tipo_final.upper()} ({eval_sdss['motivo']})"
            )
        else:
            analisis_final = analisis_previo
            regla_final = regla_previa

        # Paso 3: Ejecutar análisis de entorno acorde a la categoría definitiva
        if tipo_final in ("flare", "nova"):
            tiene_planetas, planetas_info = buscar_exoplanetas(coordenadas, tipo_final)
            es_enana_roja, estado_sed = buscar_espectro_y_fotometria(coordenadas, id_limpio)

            vip_exoplanetas = bool(tipo_final == "flare" and tiene_planetas is True)
            entorno_estelar.update(
                {
                    "tiene_exoplanetas": tiene_planetas,
                    "exoplanetas": planetas_info,
                    "sed_enana_roja": es_enana_roja,
                    "sed_estado": estado_sed,
                }
            )
        else:
            galaxia, z_ned, sep_gal = buscar_galaxia_anfitriona(coordenadas, radio_arcsec=30)

            z_final = None
            fuente_z = None
            if (
                info_spec["z_confiable"]
                and info_spec["redshift_sdss"] is not None
                and info_spec["redshift_sdss"] > 0.001
                and (info_spec["clase_sdss"] or "").upper() != "STAR"
            ):
                z_final = float(info_spec["redshift_sdss"])
                fuente_z = "SDSS (espectroscópico, ZWARNING=0)"
            elif z_ned is not None and z_ned > 0.001:
                z_final = float(z_ned)
                fuente_z = "NASA NED"
            elif z_simbad_val is not None:
                z_final = float(z_simbad_val)
                fuente_z = "SIMBAD"

            rango_mpc, rango_mly = calcular_distancia_hubble(z_final)
            entorno_cosmologico.update(
                {
                    "galaxia_anfitriona": galaxia,
                    "separacion_galaxia_arcsec": sep_gal,
                    "redshift": round(z_final, 5) if z_final is not None else None,
                    "fuente_redshift": fuente_z,
                    "distancia_hubble_mpc": rango_mpc,
                    "distancia_hubble_mly": rango_mly,
                }
            )

        ficha = {
            "version_ficha": "2.0",
            "oid": str(id_evento),
            "red_origen": red_origen,
            "categoria_final": tipo_final,
            "clasificacion_detalle": analisis_final,
            "vip_exoplanetas": vip_exoplanetas,
            "coordenadas": {
                "ra_deg": round(float(ra_deg), 6),
                "dec_deg": round(float(dec_deg), 6),
            },
            "fechas": {
                "emision_ficha_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "descubrimiento_utc": extra.get("fecha_descubrimiento_utc"),
                "actualizacion_tns_utc": extra.get("fecha_actualizacion_tns_utc"),
                "mjd_ultima_fotometria": float(mjd_deteccion) if mjd_deteccion is not None else None,
                "mjd_catalogo": float(mjd_deteccion) if mjd_deteccion is not None else None,
            },
            "clasificacion_ia": {
                "clase_alerce": extra.get("clase_ia"),
                "probabilidad": round(float(extra["probabilidad_ia"]), 4)
                if extra.get("probabilidad_ia") is not None
                else None,
                "regla_aplicada": regla_final,
            },
            "reclasificacion_sdss": {
                "aplicada": bool(eval_sdss["reclasificado"]),
                "categoria_previa": tipo_inicial if eval_sdss["reclasificado"] else None,
                "categoria_nueva": tipo_final if eval_sdss["reclasificado"] else None,
                "analisis_previo": analisis_previo if eval_sdss["reclasificado"] else None,
                "regla_previa": regla_previa if eval_sdss["reclasificado"] else None,
                "motivo": eval_sdss["motivo"],
            },
            "cinetica": {
                "n_detecciones_reales": extra.get("n_detecciones_reales"),
                "banda_evaluada": extra.get("banda_evaluada"),
                "edad_historica_dias": round(float(extra["edad_dias"]), 2)
                if extra.get("edad_dias") is not None
                else None,
                "salto_magnitud": round(float(extra["salto_luminosidad"]), 3)
                if extra.get("salto_luminosidad") is not None
                else None,
                "tasa_historica_mag_dia": round(float(extra["tasa_acel_historica"]), 4)
                if extra.get("tasa_acel_historica") is not None
                else None,
                "tasa_reciente_mag_dia": round(float(extra["tasa_acel_reciente"]), 4)
                if extra.get("tasa_acel_reciente") is not None
                else None,
                "decaimiento_rapido_detectado": bool(extra.get("decaimiento_rapido", False)),
                "mag_pico": round(float(extra["mag_pico"]), 2)
                if extra.get("mag_pico") is not None
                else None,
            },
            "escudo_tns": {
                "interceptado": bool(escudo_hit),
                "nombre_oficial": escudo_hit,
                "url_tns": url_tns,
            },
            "entorno_cosmologico": entorno_cosmologico,
            "entorno_estelar": entorno_estelar,
            "espectroscopia": info_spec,
        }

        guardar_ficha_json(ficha, id_limpio)
        print("=== ANÁLISIS DE LABORATORIO COMPLETADO (FICHA JSON GENERADA) ===")
        return ficha

    except Exception as e:
        print(f"\n[!] Error crítico en laboratorio para {id_evento}: {e}")
        return None
    finally:
        gc.collect()


if __name__ == "__main__":
    print("=====================================================")
    print(" ESTACIÓN MAGALLANES - LABORATORIO (MODO LOCAL v22.0)")
    print("=====================================================")
    try:
        ra_input = float(input("\n➤ Ascensión Recta (RA) : "))
        dec_input = float(input("➤ Declinación (Dec)    : "))
        tipo_input = input("➤ Tipo (flare/nova/supernova/agn/blazar/tde): ").strip().lower()
        if tipo_input not in ("flare", "nova", "supernova", "agn", "blazar", "tde"):
            tipo_input = "supernova"
        ejecutar_pipeline_magallanes(ra_input, dec_input, f"Manual_{tipo_input.upper()}", tipo_evento=tipo_input)
    except ValueError:
        print("\n[!] Error: Formato numérico inválido.")
