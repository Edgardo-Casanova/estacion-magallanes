"""
=============================================================================
PROYECTO   : Observatorio Automatizado Estación Magallanes
MÓDULO     : sanear_catalogo.py (Mantenimiento Histórico Interrumpible)
VERSIÓN    : 1.0 (FECHAS TNS, FALSOS FLARES, VIP REAL Y ESPECTROS EN VACÍO)
=============================================================================
Uso recomendado en la VM (con el cron pausado):
  1) Simulación sin escribir cambios:
       python sanear_catalogo.py --dry-run
  2) Saneamiento del catálogo (fechas TNS, falsos flares y bandera VIP):
       python sanear_catalogo.py
  3) Saneamiento completo + regeneración de todos los espectros SDSS en vacío:
       python sanear_catalogo.py --reprocesar-espectros
  4) Si deseas repetir desde cero ignorando el progreso guardado en /tmp:
       python sanear_catalogo.py --reprocesar-espectros --reiniciar-progreso
=============================================================================
"""

import os
import re
import sys
import json
import time
import shutil
import signal
import argparse
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from astropy.coordinates import SkyCoord
import astropy.units as u
from alerce.core import Alerce
import pyvo as vo

from laboratorio import (
    sanitizar_oid,
    guardar_ficha_json,
    calcular_distancia_hubble,
    analizar_espectroscopia_activa,
    ejecutar_pipeline_magallanes,
)
from hunter import (
    CATALOGO_JSON,
    cargar_catalogo_maestro,
    guardar_catalogo_maestro,
    parsear_fecha_tns_a_mjd,
    obtener_datos_astronomicos,
    obtener_detecciones_lsst,
    calcular_cinetica_intrabanda,
    graficar_curva,
)

ARCHIVO_PROGRESO = "/tmp/progreso_saneamiento_magallanes.json"
DETENER_SOLICITADO = False


def _manejar_interrupcion(signum, frame):
    global DETENER_SOLICITADO
    if not DETENER_SOLICITADO:
        DETENER_SOLICITADO = True
        print("\n[!] Interrupción recibida. Cerrando el objeto en curso y guardando progreso de forma segura...")
    else:
        print("\n[!] Segunda interrupción recibida. Saliendo de inmediato.")
        sys.exit(1)


def cargar_progreso(reiniciar=False):
    estado_base = {
        "tns_revisados": [],
        "flares_revisados": [],
        "espectros_revisados": [],
    }
    if reiniciar or not os.path.exists(ARCHIVO_PROGRESO):
        return estado_base
    try:
        with open(ARCHIVO_PROGRESO, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k in estado_base:
                if k not in data or not isinstance(data[k], list):
                    data[k] = []
            return data
    except Exception:
        pass
    return estado_base


def guardar_progreso(progreso_dict):
    try:
        with open(ARCHIVO_PROGRESO, "w", encoding="utf-8") as f:
            json.dump(progreso_dict, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[!] No se pudo guardar el progreso en {ARCHIVO_PROGRESO}: {e}")


def leer_texto(ruta):
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            pass
    return None


def leer_json(ruta):
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return None


def _buscar_campo(texto, patron):
    if not texto:
        return None
    m = re.search(patron, texto, re.MULTILINE)
    return m.group(1).strip() if m else None


def _parsear_float(texto):
    if texto is None:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", str(texto))
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def detectar_exoplanetas_en_archivos(oid_limpio):
    """
    Revisa si existe confirmación real de exoplanetas para el objeto en su
    ficha JSON o en su circular histórica TXT.
    """
    ficha = leer_json(f"alertas/FICHA_{oid_limpio}.json")
    if isinstance(ficha, dict):
        if ficha.get("vip_exoplanetas") is True:
            return True
        est = ficha.get("entorno_estelar", {})
        if est.get("tiene_exoplanetas") is True or len(est.get("exoplanetas") or []) > 0:
            return True

    circ = leer_texto(f"alertas/CIRCULAR_{oid_limpio}.txt")
    if circ:
        if "SISTEMA IMPACTADO:" in circ:
            return True
        if re.search(r"\*\s*[^|\n]+\|\s*Masa:\s*[^|\n]+\|\s*Órbita:", circ):
            return True

    return False


# =====================================================================
# FASE 1: CORRECCIÓN DE FECHAS OFICIALES TNS Y GENERACIÓN DE FICHAS TNS
# =====================================================================
def sanear_eventos_tns(catalogo_dict, progreso, dry_run=False):
    print("\n============================================================")
    print("[FASE 1] SANEAMIENTO DE FECHAS OFICIALES TNS")
    print("============================================================")
    revisados = set(progreso["tns_revisados"])
    corregidos_fecha = 0
    fichas_creadas = 0
    evaluados = 0

    for oid, ev in catalogo_dict.items():
        if DETENER_SOLICITADO:
            break
        if ev.get("survey") != "TNS_GLOBAL":
            continue
        if oid in revisados:
            continue

        evaluados += 1
        oid_limpio = sanitizar_oid(oid)
        ruta_ficha = f"alertas/FICHA_{oid_limpio}.json"
        ruta_circ = f"alertas/CIRCULAR_{oid_limpio}.txt"

        ficha_existente = leer_json(ruta_ficha)
        circ_txt = leer_texto(ruta_circ)

        fecha_mod = None
        fecha_desc = None
        descubridor = None
        z_float = None

        if isinstance(ficha_existente, dict):
            fechas_f = ficha_existente.get("fechas", {})
            if fechas_f.get("actualizacion_tns_utc"):
                fecha_mod = str(fechas_f["actualizacion_tns_utc"]).replace("UTC", "").strip()
            if fechas_f.get("descubrimiento_utc"):
                fecha_desc = str(fechas_f["descubrimiento_utc"]).replace("UTC", "").strip()
            descubridor = ficha_existente.get("red_descubrimiento")
            z_float = ficha_existente.get("entorno_cosmologico", {}).get("redshift")

        if circ_txt:
            if not fecha_mod:
                raw_mod = _buscar_campo(circ_txt, r"Actualización TNS\s*:\s*(.*)")
                if raw_mod:
                    fecha_mod = raw_mod.replace("UTC", "").strip()
            if not fecha_desc:
                raw_desc = _buscar_campo(circ_txt, r"Fecha Descubrimiento\s*:\s*(.*)")
                if raw_desc:
                    fecha_desc = raw_desc.replace("UTC", "").strip()
            if not descubridor:
                raw_red = _buscar_campo(circ_txt, r"Red de Descubrimiento\s*:\s*(.*)")
                if raw_red and raw_red != "None":
                    descubridor = raw_red
            if z_float is None:
                m_z = re.search(r"z = ([^\)]+)\)", circ_txt)
                if m_z and "desconocido" not in m_z.group(1).lower() and "none" not in m_z.group(1).lower():
                    z_float = _parsear_float(m_z.group(1))

        mjd_anterior = float(ev.get("mjd_deteccion") or 0.0)
        mjd_mod = parsear_fecha_tns_a_mjd(fecha_mod) if fecha_mod else None
        mjd_nuevo = mjd_anterior
        cambio_fecha = False

        if mjd_mod is not None and abs(mjd_mod - mjd_anterior) > 0.005:
            mjd_nuevo = float(mjd_mod)
            cambio_fecha = True
            corregidos_fecha += 1
            print(f"  [*] Fecha TNS corregida: {oid} | MJD {mjd_anterior:.4f} -> {mjd_nuevo:.4f} ({fecha_mod} UTC)")
            if not dry_run:
                ev["mjd_deteccion"] = mjd_nuevo

        # Garantizar vip=False en confirmaciones TNS
        if ev.get("vip", False) and not dry_run:
            ev["vip"] = False

        # Crear o actualizar FICHA_{oid}.json preservando el MJD fotométrico original
        necesita_ficha = (ficha_existente is None) or cambio_fecha
        if necesita_ficha and not dry_run:
            cod_tns = str(oid).strip().split()[-1]
            rango_mpc, rango_mly = calcular_distancia_hubble(z_float)
            mjd_fot = mjd_anterior if (cambio_fecha and mjd_anterior > 0) else (
                ficha_existente.get("fechas", {}).get("mjd_ultima_fotometria")
                if isinstance(ficha_existente, dict)
                else mjd_anterior
            )

            ficha_tns = ficha_existente if isinstance(ficha_existente, dict) else {
                "version_ficha": "2.0",
                "oid": str(oid),
                "red_origen": "TNS_GLOBAL",
                "red_descubrimiento": descubridor or "No reportada",
                "categoria_final": str(ev.get("tipo", "supernova")).lower().strip(),
                "clasificacion_detalle": str(ev.get("analisis", "")),
                "vip_exoplanetas": False,
                "coordenadas": {
                    "ra_deg": round(float(ev.get("ra", 0.0)), 6),
                    "dec_deg": round(float(ev.get("dec", 0.0)), 6),
                },
                "fechas": {},
                "clasificacion_ia": {
                    "clase_alerce": None,
                    "probabilidad": None,
                    "regla_aplicada": "Confirmación espectroscópica oficial IAU / TNS",
                },
                "cinetica": {
                    "n_detecciones_reales": None,
                    "banda_evaluada": None,
                    "edad_historica_dias": None,
                    "salto_magnitud": None,
                    "tasa_historica_mag_dia": None,
                    "tasa_reciente_mag_dia": None,
                    "decaimiento_rapido_detectado": False,
                    "mag_pico": None,
                },
                "escudo_tns": {
                    "interceptado": False,
                    "nombre_oficial": str(oid),
                    "url_tns": f"https://www.wis-tns.org/object/{cod_tns}",
                },
                "entorno_cosmologico": {
                    "galaxia_anfitriona": "Ver registro TNS" if ev.get("tipo") != "nova" else "Vía Láctea (entorno local)",
                    "separacion_galaxia_arcsec": None,
                    "redshift": round(float(z_float), 5) if z_float is not None else None,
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
                    "disponible": os.path.exists(f"data/quimica_halfa_{oid_limpio}.png"),
                    "fuente": "TNS / IAU",
                    "nota": "Clasificación espectroscópica confirmada en el Transient Name Server.",
                    "lineas_detectadas": [],
                    "lineas_esperadas_sin_senal": [],
                },
            }

            ficha_tns["fechas"].update(
                {
                    "emision_ficha_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                    "descubrimiento_utc": f"{fecha_desc} UTC" if fecha_desc else ficha_tns["fechas"].get("descubrimiento_utc"),
                    "actualizacion_tns_utc": f"{fecha_mod} UTC" if fecha_mod else ficha_tns["fechas"].get("actualizacion_tns_utc"),
                    "mjd_ultima_fotometria": mjd_fot,
                    "mjd_catalogo": float(mjd_nuevo),
                }
            )
            guardar_ficha_json(ficha_tns, oid_limpio)
            fichas_creadas += 1

        revisados.add(oid)
        if not dry_run and (evaluados % 50 == 0):
            progreso["tns_revisados"] = sorted(revisados)
            guardar_catalogo_maestro(catalogo_dict)
            guardar_progreso(progreso)

    if not dry_run:
        progreso["tns_revisados"] = sorted(revisados)
        guardar_catalogo_maestro(catalogo_dict)
        guardar_progreso(progreso)

    print(
        f"[FASE 1 COMPLETA] Evaluados: {evaluados} | Fechas TNS corregidas: {corregidos_fecha} | Fichas JSON creadas/actualizadas: {fichas_creadas}"
    )


# =====================================================================
# FASE 2: SANEAMIENTO DE FALSOS FLARES Y CRITERIO ESTRICTO DE VIP
# =====================================================================
def _obtener_fotometria_real_objeto(oid, survey, client, servicio_tap):
    try:
        if survey == "ZTF":
            det = client.query_detections(oid=oid, format="pandas")
            if det is not None and not det.empty:
                return det.dropna(subset=["magpsf", "mjd"])
        elif survey == "LSST" and str(oid).isdigit():
            q = f"""
            SELECT TOP 1
                oid, ra AS meanra, dec AS meandec,
                firstdiasourcemjdtai AS firstmjd, lastdiasourcemjdtai AS lastmjd,
                u_psffluxmax, g_psffluxmax, r_psffluxmax, i_psffluxmax, z_psffluxmax, y_psffluxmax
            FROM alerce_tap.lsst_dia_object
            WHERE oid = {oid}
            """
            df_obj = servicio_tap.search(q).to_table().to_pandas()
            if not df_obj.empty:
                return obtener_detecciones_lsst(servicio_tap, oid, df_obj.iloc[0])
    except Exception as e:
        print(f"    [-] No se pudo reconsultar fotometría para {oid} ({survey}): {e}")
    return None


def sanear_flares_y_vip(catalogo_dict, progreso, dry_run=False):
    print("\n============================================================")
    print("[FASE 2] AUDITORÍA DE FLARES HISTÓRICOS Y BANDERA VIP")
    print("============================================================")

    # 2A. Limpiar VIP en cualquier evento no-flare
    vip_removidos_no_flare = 0
    for oid, ev in catalogo_dict.items():
        if str(ev.get("tipo", "")).lower().strip() != "flare" and ev.get("vip", False):
            vip_removidos_no_flare += 1
            print(f"  [*] VIP retirado en evento no-flare: {oid} ({ev.get('tipo')})")
            if not dry_run:
                ev["vip"] = False

    revisados = set(progreso["flares_revisados"])
    flares_pendientes = [
        (oid, ev)
        for oid, ev in catalogo_dict.items()
        if str(ev.get("tipo", "")).lower().strip() == "flare" and oid not in revisados
    ]
    print(f"  Flares pendientes de auditoría física: {len(flares_pendientes)}")

    client = Alerce() if (flares_pendientes and not dry_run) else None
    servicio_tap = vo.dal.TAPService("https://tap.alerce.online/tap") if (flares_pendientes and not dry_run) else None

    reclasificados_sn = 0
    flares_confirmados = 0
    vip_ajustados = 0

    for idx, (oid, ev) in enumerate(flares_pendientes, start=1):
        if DETENER_SOLICITADO:
            break

        oid_limpio = sanitizar_oid(oid)
        survey = str(ev.get("survey", ""))
        ra_v = float(ev.get("ra", 0.0))
        dec_v = float(ev.get("dec", 0.0))
        mjd_v = float(ev.get("mjd_deteccion") or 0.0)

        circ_txt = leer_texto(f"alertas/CIRCULAR_{oid_limpio}.txt")
        clase_ia = None
        prob_ia = None
        raw_ia = _buscar_campo(circ_txt, r"CLASE IA \(ALeRCE\)\s*:\s*(.*)")
        if raw_ia:
            m_ia = re.match(r"([^\(]+?)(?:\s*\(Confianza:\s*([0-9.]+)%\))?$", raw_ia)
            if m_ia:
                clase_ia = m_ia.group(1).strip()
                if m_ia.group(2):
                    prob_ia = float(m_ia.group(2)) / 100.0

        coordenadas = SkyCoord(ra=ra_v * u.degree, dec=dec_v * u.degree, frame="icrs")
        (
            nombre_real,
            distancia_real,
            tipo_real,
            _,
            _,
            es_estrella_cat,
            _,
            es_enana_m_simbad,
            redshift_cazado,
        ) = obtener_datos_astronomicos(coordenadas, mjd_v)

        clase_u = (clase_ia or "").upper()
        era_ia_sn = ("SN" in clase_u) or (survey == "LSST" and clase_u in ("", "SN"))
        es_falso_flare_sn = (not es_estrella_cat) and era_ia_sn

        if es_falso_flare_sn:
            reclasificados_sn += 1
            nuevo_analisis = (
                "Candidata temprana LSST (Reclasificada tras saneamiento físico)"
                if survey == "LSST"
                else "Candidata a Supernova (Reclasificada tras saneamiento físico)"
            )
            print(
                f"  [{idx}/{len(flares_pendientes)}] RECLASIFICANDO FALSO FLARE -> SUPERNOVA: "
                f"{oid} [{survey}] | IA: {clase_ia or 'N/D'} | Contraparte estelar: No"
            )

            if not dry_run:
                ev["tipo"] = "supernova"
                ev["vip"] = False
                ev["analisis"] = nuevo_analisis

                det = _obtener_fotometria_real_objeto(oid, survey, client, servicio_tap)
                cin = calcular_cinetica_intrabanda(det) if (det is not None and not det.empty) else None

                extra_lab = {
                    "red_origen": survey,
                    "clase_ia": clase_ia or "SN",
                    "probabilidad_ia": prob_ia,
                    "analisis_magallanes": nuevo_analisis,
                    "regla_aplicada": "Saneamiento histórico (Compuertas 2-4: sin contraparte estelar SIMBAD/Gaia)",
                    "n_detecciones_reales": cin["n_detecciones_reales"] if cin else None,
                    "banda_evaluada": cin["banda_evaluada"] if cin else None,
                    "edad_dias": cin["edad_dias"] if cin else None,
                    "salto_luminosidad": cin["salto_luminosidad"] if (cin and cin["bandas_con_multiples"] > 0) else None,
                    "tasa_acel_historica": cin["tasa_acel_historica"] if (cin and cin["bandas_con_multiples"] > 0) else None,
                    "tasa_acel_reciente": cin["tasa_acel_reciente"] if (cin and cin["bandas_con_multiples"] > 0) else None,
                    "decaimiento_rapido": cin["decaimiento_rapido"] if cin else False,
                    "mag_pico": float(det["magpsf"].min()) if (det is not None and not det.empty) else None,
                    "escudo_tns_hit": None,
                    "redshift_cazado": redshift_cazado,
                    "contraparte_catalogo": f"{nombre_real} ({tipo_real})" if nombre_real != "No catalogada" else None,
                }

                ejecutar_pipeline_magallanes(
                    ra_v,
                    dec_v,
                    oid,
                    "supernova",
                    "Desconocida",
                    mjd_v,
                    extra_datos_hunter=extra_lab,
                )

                if det is not None and not det.empty:
                    graficar_curva(det, oid, survey, ra_v, dec_v, tipo_evento_final="supernova", es_vip=False)
        else:
            flares_confirmados += 1
            vip_real = detectar_exoplanetas_en_archivos(oid_limpio)
            vip_previo = bool(ev.get("vip", False))
            if vip_real != vip_previo:
                vip_ajustados += 1
                print(
                    f"  [{idx}/{len(flares_pendientes)}] FLARE CONSERVADO ({oid}): "
                    f"ajuste VIP {vip_previo} -> {vip_real} (exoplanetas confirmados={vip_real})"
                )
                if not dry_run:
                    ev["vip"] = vip_real
            else:
                print(
                    f"  [{idx}/{len(flares_pendientes)}] FLARE CONSERVADO ({oid}): "
                    f"estrella={es_estrella_cat}, enana_m={es_enana_m_simbad}, vip={vip_real}"
                )

        revisados.add(oid)
        if not dry_run:
            progreso["flares_revisados"] = sorted(revisados)
            guardar_catalogo_maestro(catalogo_dict)
            guardar_progreso(progreso)

        time.sleep(0.25)

    if not dry_run:
        guardar_catalogo_maestro(catalogo_dict)
        guardar_progreso(progreso)

    print(
        f"[FASE 2 COMPLETA] VIP retirados (no-flare): {vip_removidos_no_flare} | "
        f"Falsos flares -> SN: {reclasificados_sn} | Flares conservados: {flares_confirmados} | VIP ajustados: {vip_ajustados}"
    )


# =====================================================================
# FASE 3 (OPCIONAL): REGENERACIÓN DE ESPECTROS SDSS CALIBRADOS EN VACÍO
# =====================================================================
def reprocesar_espectros_historicos(catalogo_dict, progreso, dry_run=False):
    print("\n============================================================")
    print("[FASE 3] REGENERACIÓN DE ESPECTROS SDSS (CALIBRACIÓN EN VACÍO)")
    print("============================================================")
    revisados = set(progreso["espectros_revisados"])

    objetivos = []
    for oid, ev in catalogo_dict.items():
        if oid in revisados:
            continue
        oid_limpio = sanitizar_oid(oid)
        if os.path.exists(f"data/quimica_halfa_{oid_limpio}.png"):
            objetivos.append((oid, ev))

    print(f"  Espectros históricos pendientes de recalibración: {len(objetivos)}")
    actualizados = 0
    sin_datos = 0

    for idx, (oid, ev) in enumerate(objetivos, start=1):
        if DETENER_SOLICITADO:
            break

        oid_limpio = sanitizar_oid(oid)
        ra_v = float(ev.get("ra", 0.0))
        dec_v = float(ev.get("dec", 0.0))
        tipo_v = str(ev.get("tipo", "supernova")).lower().strip()

        print(f"  [{idx}/{len(objetivos)}] Recalibrando espectro SDSS para {oid} ({tipo_v})...")
        if dry_run:
            continue

        coordenadas = SkyCoord(ra=ra_v * u.degree, dec=dec_v * u.degree, frame="icrs")
        info_spec = analizar_espectroscopia_activa(coordenadas, oid_limpio, tipo_v)

        if info_spec.get("disponible"):
            actualizados += 1
            ruta_ficha = f"alertas/FICHA_{oid_limpio}.json"
            ficha = leer_json(ruta_ficha)
            if isinstance(ficha, dict):
                ficha["espectroscopia"] = info_spec
                if (
                    info_spec.get("z_confiable")
                    and info_spec.get("redshift_sdss") is not None
                    and info_spec["redshift_sdss"] > 0.001
                    and (info_spec.get("clase_sdss") or "").upper() != "STAR"
                    and tipo_v not in ("flare", "nova")
                ):
                    z_ok = float(info_spec["redshift_sdss"])
                    r_mpc, r_mly = calcular_distancia_hubble(z_ok)
                    ficha.setdefault("entorno_cosmologico", {}).update(
                        {
                            "redshift": round(z_ok, 5),
                            "fuente_redshift": "SDSS (espectroscópico, ZWARNING=0)",
                            "distancia_hubble_mpc": r_mpc,
                            "distancia_hubble_mly": r_mly,
                        }
                    )
                guardar_ficha_json(ficha, oid_limpio)
        else:
            sin_datos += 1

        revisados.add(oid)
        progreso["espectros_revisados"] = sorted(revisados)
        guardar_progreso(progreso)
        time.sleep(0.35)

    print(
        f"[FASE 3 COMPLETA] Espectros recalibrados: {actualizados} | Sin respuesta / fuera de SDSS: {sin_datos}"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Saneamiento histórico interrumpible del catálogo de Estación Magallanes."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Muestra qué registros cambiarían sin modificar archivos ni ejecutar escrituras.",
    )
    parser.add_argument(
        "--reprocesar-espectros",
        action="store_true",
        help="Además del catálogo, regenera los espectros SDSS existentes en vacío con líneas detectadas vs. esperadas.",
    )
    parser.add_argument(
        "--reiniciar-progreso",
        action="store_true",
        help="Ignora el checkpoint en /tmp y revisa todo el catálogo desde el principio.",
    )
    args = parser.parse_args()

    signal.signal(signal.SIGINT, _manejar_interrupcion)
    signal.signal(signal.SIGTERM, _manejar_interrupcion)

    if not os.path.exists(CATALOGO_JSON):
        print(f"[!] No se encontró {CATALOGO_JSON} en el directorio actual.")
        sys.exit(1)

    if not args.dry_run:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        ruta_backup = f"/tmp/catalogo_maestro_backup_{ts}.json"
        shutil.copy2(CATALOGO_JSON, ruta_backup)
        print(f"[+] Respaldo de seguridad guardado en: {ruta_backup}")
    else:
        print("[*] MODO SIMULACIÓN (--dry-run): no se escribirán cambios.")

    catalogo_dict = cargar_catalogo_maestro()
    progreso = cargar_progreso(reiniciar=args.reiniciar_progreso)
    print(f"[+] Catálogo cargado: {len(catalogo_dict)} eventos registrados.")

    sanear_eventos_tns(catalogo_dict, progreso, dry_run=args.dry_run)

    if not DETENER_SOLICITADO:
        sanear_flares_y_vip(catalogo_dict, progreso, dry_run=args.dry_run)

    if args.reprocesar_espectros and not DETENER_SOLICITADO:
        reprocesar_espectros_historicos(catalogo_dict, progreso, dry_run=args.dry_run)

    if DETENER_SOLICITADO:
        print("\n[!] Proceso pausado limpiamente. Vuelve a ejecutar el mismo comando para continuar desde donde quedó.")
    else:
        print("\n=== SANEAMIENTO COMPLETADO CON ÉXITO ===")


if __name__ == "__main__":
    main()
