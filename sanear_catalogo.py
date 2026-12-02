"""
=============================================================================
PROYECTO   : Observatorio Automatizado Estación Magallanes
MÓDULO     : sanear_catalogo.py (Mantenimiento Histórico Ultraliviano)
VERSIÓN    : 2.0 (LOTES SQL SDSS, SAS LITE, BAJA RAM Y PROGRESO HONESTO)
=============================================================================
Uso recomendado en la VM (con el cron pausado):
  1) Solo recalibrar todos los espectros SDSS desde cero (Fases 1 y 2 ya listas):
       python -u sanear_catalogo.py --solo-espectros --reiniciar-espectros
  2) Reanudar Fase 3 si se interrumpió con Ctrl+C:
       python -u sanear_catalogo.py --solo-espectros
  3) Saneamiento completo desde cero (Fases 1 + 2 + 3):
       python -u sanear_catalogo.py --reprocesar-espectros --reiniciar-progreso
=============================================================================
"""

import os
import re
import gc
import sys
import json
import time
import shutil
import signal
import argparse
import requests
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")

from laboratorio import (
    HTTP_HEADERS_MAGALLANES,
    sanitizar_oid,
    guardar_ficha_json,
    calcular_distancia_hubble,
    consultar_sdss_lote,
    analizar_espectroscopia_desde_meta,
)

CATALOGO_JSON = "catalogo_maestro.json"
ARCHIVO_PROGRESO = "/tmp/progreso_saneamiento_magallanes.json"
DETENER_SOLICITADO = False


def _manejar_interrupcion(signum, frame):
    global DETENER_SOLICITADO
    if not DETENER_SOLICITADO:
        DETENER_SOLICITADO = True
        print("\n[!] Interrupción recibida. Cerrando el objeto en curso y guardando progreso...")
    else:
        print("\n[!] Segunda interrupción recibida. Saliendo de inmediato.")
        sys.exit(1)


def cargar_catalogo_local():
    with open(CATALOGO_JSON, "r", encoding="utf-8") as f:
        lista = json.load(f)
    return {str(item["oid"]): item for item in lista}


def guardar_catalogo_local(catalogo_dict):
    with open(CATALOGO_JSON, "w", encoding="utf-8") as f:
        json.dump(list(catalogo_dict.values()), f, indent=4, ensure_ascii=False)


def cargar_progreso(reiniciar_todo=False, reiniciar_espectros=False):
    estado_base = {
        "tns_revisados": [],
        "flares_revisados": [],
        "espectros_revisados": [],
    }
    if reiniciar_todo or not os.path.exists(ARCHIVO_PROGRESO):
        return estado_base
    try:
        with open(ARCHIVO_PROGRESO, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k in estado_base:
                if k not in data or not isinstance(data[k], list):
                    data[k] = []
            if reiniciar_espectros:
                data["espectros_revisados"] = []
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


def _construir_ficha_base_desde_historico(ev, circ_txt):
    """
    Crea una ficha estructurada v2.0 a partir del catálogo y la circular
    histórica (.txt) para poder adjuntar el nuevo análisis espectroscópico
    sin perder los metadatos previos del objeto.
    """
    oid = str(ev.get("oid", ""))
    survey = str(ev.get("survey", ""))
    tipo = str(ev.get("tipo", "supernova")).lower().strip()

    escudo_nom = _buscar_campo(circ_txt, r"Nombre Oficial Asignado\s*:\s*(.*)")
    url_tns = _buscar_campo(circ_txt, r"(https://www\.wis-tns\.org/object/[^\s]+)")
    if not url_tns and survey == "TNS_GLOBAL":
        url_tns = f"https://www.wis-tns.org/object/{oid.strip().split()[-1]}"

    clase_ia_raw = _buscar_campo(circ_txt, r"CLASE IA \(ALeRCE\)\s*:\s*(.*)")
    clase_ia, prob_ia = None, None
    if clase_ia_raw:
        m_ia = re.match(r"([^\(]+?)(?:\s*\(Confianza:\s*([0-9.]+)%\))?$", clase_ia_raw)
        if m_ia:
            clase_ia = m_ia.group(1).strip()
            if m_ia.group(2):
                prob_ia = round(float(m_ia.group(2)) / 100.0, 4)

    galaxia = _buscar_campo(circ_txt, r"OBJETO CENTRAL / ANFITRIONA\s*:\s*(.*)")
    z_raw = _buscar_campo(circ_txt, r"REDSHIFT \(z\)\s*:\s*(.*)")
    if not z_raw and circ_txt:
        m_zt = re.search(r"z = ([^\)]+)\)", circ_txt)
        if m_zt:
            z_raw = m_zt.group(1).strip()
    z_val = None
    if z_raw and "desconocido" not in z_raw.lower() and "none" not in z_raw.lower():
        z_val = _parsear_float(z_raw)
    r_mpc, r_mly = calcular_distancia_hubble(z_val)

    dist_est = _buscar_campo(circ_txt, r"^DISTANCIA\s*:\s*(.*)")
    sed_est = _buscar_campo(circ_txt, r"FIRMA TÉRMICA\s*:\s*(.*)")
    planetas = []
    if circ_txt:
        for m_pl in re.finditer(r"\*\s*([^|]+)\|\s*Masa:\s*([^|]+)\|\s*Órbita:\s*([^\n]+)", circ_txt):
            planetas.append(
                {
                    "nombre": m_pl.group(1).strip(),
                    "masa_m_tierra": m_pl.group(2).replace("M_Tierra", "").strip(),
                    "periodo_dias": m_pl.group(3).replace("días", "").strip(),
                }
            )
    tiene_planetas = True if planetas else (False if (circ_txt and "SISTEMA AISLADO" in circ_txt) else None)

    return {
        "version_ficha": "2.0",
        "oid": oid,
        "red_origen": survey,
        "red_descubrimiento": _buscar_campo(circ_txt, r"Red de Descubrimiento\s*:\s*(.*)"),
        "categoria_final": tipo,
        "clasificacion_detalle": str(ev.get("analisis", "")),
        "vip_exoplanetas": bool(ev.get("vip", False)),
        "coordenadas": {
            "ra_deg": round(float(ev["ra"]), 6) if ev.get("ra") is not None else None,
            "dec_deg": round(float(ev["dec"]), 6) if ev.get("dec") is not None else None,
        },
        "fechas": {
            "emision_ficha_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "descubrimiento_utc": _buscar_campo(circ_txt, r"Fecha Descubrimiento\s*:\s*(.*)"),
            "actualizacion_tns_utc": _buscar_campo(circ_txt, r"Actualización TNS\s*:\s*(.*)"),
            "mjd_ultima_fotometria": _parsear_float(_buscar_campo(circ_txt, r"MJD ÚLTIMA DETEC\.\s*:\s*(.*)")) or ev.get("mjd_deteccion"),
            "mjd_catalogo": ev.get("mjd_deteccion"),
        },
        "clasificacion_ia": {
            "clase_alerce": clase_ia,
            "probabilidad": prob_ia,
            "regla_aplicada": _buscar_campo(circ_txt, r"RECLASIFICACIÓN\s*:\s*(.*)"),
        },
        "cinetica": {
            "n_detecciones_reales": None,
            "banda_evaluada": None,
            "edad_historica_dias": _parsear_float(_buscar_campo(circ_txt, r"EDAD HISTÓRICA\s*:\s*(.*)")),
            "salto_magnitud": _parsear_float(_buscar_campo(circ_txt, r"SALTO LUMINOSIDAD\s*:\s*(.*)")),
            "tasa_historica_mag_dia": _parsear_float(_buscar_campo(circ_txt, r"TASA ACEL\. HISTÓRICA\s*:\s*(.*)")),
            "tasa_reciente_mag_dia": _parsear_float(_buscar_campo(circ_txt, r"TASA ACEL\. RECIENTE\s*:\s*(.*)")),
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
            "fuente_redshift": "Archivo histórico" if z_val is not None else None,
            "distancia_hubble_mpc": r_mpc,
            "distancia_hubble_mly": r_mly,
        },
        "entorno_estelar": {
            "distancia_estelar": dist_est or "Desconocida",
            "contraparte_catalogo": None,
            "tiene_exoplanetas": tiene_planetas,
            "exoplanetas": planetas,
            "sed_enana_roja": True if (sed_est and "Infrarroja" in sed_est) else None,
            "sed_estado": sed_est or "Sin evaluación SED",
        },
        "espectroscopia": {},
    }


def detectar_exoplanetas_en_archivos(oid_limpio):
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
# FASE 1: CORRECCIÓN DE FECHAS OFICIALES TNS
# =====================================================================
def sanear_eventos_tns(catalogo_dict, progreso, dry_run=False):
    from hunter import parsear_fecha_tns_a_mjd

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
        if ev.get("survey") != "TNS_GLOBAL" or oid in revisados:
            continue

        evaluados += 1
        oid_limpio = sanitizar_oid(oid)
        ruta_ficha = f"alertas/FICHA_{oid_limpio}.json"
        ruta_circ = f"alertas/CIRCULAR_{oid_limpio}.txt"

        ficha_existente = leer_json(ruta_ficha)
        circ_txt = leer_texto(ruta_circ)

        fecha_mod = None
        fecha_desc = None
        if isinstance(ficha_existente, dict):
            fechas_f = ficha_existente.get("fechas", {})
            if fechas_f.get("actualizacion_tns_utc"):
                fecha_mod = str(fechas_f["actualizacion_tns_utc"]).replace("UTC", "").strip()
            if fechas_f.get("descubrimiento_utc"):
                fecha_desc = str(fechas_f["descubrimiento_utc"]).replace("UTC", "").strip()

        if circ_txt:
            if not fecha_mod:
                raw_mod = _buscar_campo(circ_txt, r"Actualización TNS\s*:\s*(.*)")
                if raw_mod:
                    fecha_mod = raw_mod.replace("UTC", "").strip()
            if not fecha_desc:
                raw_desc = _buscar_campo(circ_txt, r"Fecha Descubrimiento\s*:\s*(.*)")
                if raw_desc:
                    fecha_desc = raw_desc.replace("UTC", "").strip()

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

        if ev.get("vip", False) and not dry_run:
            ev["vip"] = False

        if ((ficha_existente is None) or cambio_fecha) and not dry_run:
            ficha_tns = ficha_existente if isinstance(ficha_existente, dict) else _construir_ficha_base_desde_historico(ev, circ_txt)
            ficha_tns["fechas"].update(
                {
                    "emision_ficha_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                    "descubrimiento_utc": f"{fecha_desc} UTC" if fecha_desc else ficha_tns["fechas"].get("descubrimiento_utc"),
                    "actualizacion_tns_utc": f"{fecha_mod} UTC" if fecha_mod else ficha_tns["fechas"].get("actualizacion_tns_utc"),
                    "mjd_ultima_fotometria": mjd_anterior if (cambio_fecha and mjd_anterior > 0) else ficha_tns["fechas"].get("mjd_ultima_fotometria"),
                    "mjd_catalogo": float(mjd_nuevo),
                }
            )
            guardar_ficha_json(ficha_tns, oid_limpio)
            fichas_creadas += 1

        revisados.add(oid)
        if not dry_run and (evaluados % 50 == 0):
            progreso["tns_revisados"] = sorted(revisados)
            guardar_catalogo_local(catalogo_dict)
            guardar_progreso(progreso)

    if not dry_run:
        progreso["tns_revisados"] = sorted(revisados)
        guardar_catalogo_local(catalogo_dict)
        guardar_progreso(progreso)

    print(
        f"[FASE 1 COMPLETA] Evaluados: {evaluados} | Fechas TNS corregidas: {corregidos_fecha} | Fichas JSON: {fichas_creadas}"
    )


# =====================================================================
# FASE 2: AUDITORÍA DE FLARES HISTÓRICOS Y BANDERA VIP
# =====================================================================
def sanear_flares_y_vip(catalogo_dict, progreso, dry_run=False):
    from astropy.coordinates import SkyCoord
    import astropy.units as u
    from alerce.core import Alerce
    import pyvo as vo
    from laboratorio import ejecutar_pipeline_magallanes
    from hunter import (
        obtener_datos_astronomicos,
        obtener_detecciones_lsst,
        calcular_cinetica_intrabanda,
        graficar_curva,
    )

    print("\n============================================================")
    print("[FASE 2] AUDITORÍA DE FLARES HISTÓRICOS Y BANDERA VIP")
    print("============================================================")

    vip_removidos_no_flare = 0
    for oid, ev in catalogo_dict.items():
        if str(ev.get("tipo", "")).lower().strip() != "flare" and ev.get("vip", False):
            vip_removidos_no_flare += 1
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
        clase_ia, prob_ia = None, None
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
            _,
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
            print(f"  [{idx}/{len(flares_pendientes)}] FALSO FLARE -> SN: {oid} [{survey}]")
            if not dry_run:
                ev["tipo"] = "supernova"
                ev["vip"] = False
                ev["analisis"] = nuevo_analisis

                det = None
                try:
                    if survey == "ZTF":
                        det = client.query_detections(oid=oid, format="pandas")
                        if det is not None and not det.empty:
                            det = det.dropna(subset=["magpsf", "mjd"])
                    elif survey == "LSST" and str(oid).isdigit():
                        q = (
                            "SELECT TOP 1 oid, ra AS meanra, dec AS meandec, "
                            "firstdiasourcemjdtai AS firstmjd, lastdiasourcemjdtai AS lastmjd, "
                            "u_psffluxmax, g_psffluxmax, r_psffluxmax, i_psffluxmax, z_psffluxmax, y_psffluxmax "
                            f"FROM alerce_tap.lsst_dia_object WHERE oid = {oid}"
                        )
                        df_obj = servicio_tap.search(q).to_table().to_pandas()
                        if not df_obj.empty:
                            det = obtener_detecciones_lsst(servicio_tap, oid, df_obj.iloc[0])
                except Exception:
                    det = None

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
                ejecutar_pipeline_magallanes(ra_v, dec_v, oid, "supernova", "Desconocida", mjd_v, extra_datos_hunter=extra_lab)
                if det is not None and not det.empty:
                    graficar_curva(det, oid, survey, ra_v, dec_v, tipo_evento_final="supernova", es_vip=False)
        else:
            flares_confirmados += 1
            vip_real = detectar_exoplanetas_en_archivos(oid_limpio)
            if vip_real != bool(ev.get("vip", False)):
                vip_ajustados += 1
                if not dry_run:
                    ev["vip"] = vip_real

        revisados.add(oid)
        if not dry_run:
            progreso["flares_revisados"] = sorted(revisados)
            guardar_catalogo_local(catalogo_dict)
            guardar_progreso(progreso)
        gc.collect()

    print(
        f"[FASE 2 COMPLETA] VIP retirados: {vip_removidos_no_flare} | "
        f"Falsos flares -> SN: {reclasificados_sn} | Flares conservados: {flares_confirmados} | VIP ajustados: {vip_ajustados}"
    )


# =====================================================================
# FASE 3: REGENERACIÓN RÁPIDA DE ESPECTROS SDSS (SQL LOTES + SAS LITE)
# =====================================================================
def reprocesar_espectros_historicos(catalogo_dict, progreso, dry_run=False, tamano_lote=20):
    print("\n============================================================")
    print("[FASE 3] REGENERACIÓN RÁPIDA DE ESPECTROS SDSS (LOTES + SAS LITE)")
    print("============================================================")
    revisados = set(progreso["espectros_revisados"])

    objetivos = []
    for oid, ev in catalogo_dict.items():
        if oid in revisados:
            continue
        oid_limpio = sanitizar_oid(oid)
        if os.path.exists(f"data/quimica_halfa_{oid_limpio}.png"):
            objetivos.append((oid, ev))

    total_obj = len(objetivos)
    total_lotes = (total_obj + tamano_lote - 1) // tamano_lote if total_obj > 0 else 0
    print(f"  Espectros históricos pendientes: {total_obj} (en {total_lotes} lotes de {tamano_lote})")
    if total_obj == 0:
        return

    actualizados = 0
    sin_espectro_sql = 0
    errores_red = 0
    t_inicio = time.time()

    sesion = requests.Session()
    sesion.headers.update(HTTP_HEADERS_MAGALLANES)

    try:
        for num_lote, ini in enumerate(range(0, total_obj, tamano_lote), start=1):
            if DETENER_SOLICITADO:
                break

            lote = objetivos[ini : ini + tamano_lote]
            coords_lote = [
                (idx_local, float(ev["ra"]), float(ev["dec"]))
                for idx_local, (_, ev) in enumerate(lote)
                if ev.get("ra") is not None and ev.get("dec") is not None and float(ev["dec"]) > -20.0
            ]

            print(
                f"\n[Lote {num_lote}/{total_lotes}] Consultando SkyServer JSON para {len(coords_lote)} objetos..."
            )
            if dry_run:
                continue

            matches_lote, err_sql = consultar_sdss_lote(
                coords_lote, radio_arcsec=5.0, sesion=sesion, timeout=30, max_reintentos=3
            )
            if err_sql:
                errores_red += len(lote)
                print(f"  [!] Lote {num_lote} diferido por error temporal de SkyServer: {err_sql}")
                print("      (Los objetos de este lote NO se marcan como revisados; se reintentarán al reanudar).")
                time.sleep(5.0)
                continue

            print(f"  [+] SkyServer devolvió {len(matches_lote)} coincidencias SDSS. Descargando FITS lite desde SAS...")

            for idx_local, (oid, ev) in enumerate(lote):
                if DETENER_SOLICITADO:
                    break

                oid_limpio = sanitizar_oid(oid)
                tipo_v = str(ev.get("tipo", "supernova")).lower().strip()

                if idx_local not in matches_lote:
                    sin_espectro_sql += 1
                    revisados.add(oid)
                    continue

                meta = matches_lote[idx_local]
                info_spec = analizar_espectroscopia_desde_meta(meta, oid_limpio, tipo_v, sesion=sesion)
                estado_c = info_spec.get("estado_consulta")

                if estado_c == "error_red":
                    errores_red += 1
                    print(f"    [!] Error temporal SAS para {oid}: queda pendiente para reintento.")
                    continue

                if info_spec.get("disponible"):
                    actualizados += 1
                    ruta_ficha = f"alertas/FICHA_{oid_limpio}.json"
                    ficha = leer_json(ruta_ficha)
                    if not isinstance(ficha, dict):
                        circ_txt = leer_texto(f"alertas/CIRCULAR_{oid_limpio}.txt")
                        ficha = _construir_ficha_base_desde_historico(ev, circ_txt)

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
                    sin_espectro_sql += 1

                revisados.add(oid)

            progreso["espectros_revisados"] = sorted(revisados)
            guardar_progreso(progreso)
            gc.collect()

            procesados_ahora = actualizados + sin_espectro_sql
            transcurrido = max(time.time() - t_inicio, 1.0)
            velocidad = procesados_ahora / transcurrido
            restantes = max(total_obj - (ini + len(lote)), 0)
            eta_min = (restantes / velocidad / 60.0) if velocidad > 0 else 0.0
            print(
                f"  [Resumen Lote {num_lote}/{total_lotes}] Recalibrados: {actualizados} | "
                f"Sin espectro/404: {sin_espectro_sql} | Errores red: {errores_red} | "
                f"Vel: {velocidad:.2f} obj/s | ETA aprox: {eta_min:.1f} min"
            )
            time.sleep(0.8)
    finally:
        sesion.close()
        gc.collect()

    print(
        f"\n[FASE 3 COMPLETA] Recalibrados: {actualizados} | Sin espectro/404: {sin_espectro_sql} | "
        f"Errores red (pendientes): {errores_red}"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Saneamiento histórico ultraliviano del catálogo de Estación Magallanes."
    )
    parser.add_argument("--dry-run", action="store_true", help="Simula sin escribir archivos.")
    parser.add_argument("--reprocesar-espectros", action="store_true", help="Ejecuta también Fase 3 (espectros SDSS).")
    parser.add_argument("--solo-espectros", action="store_true", help="Ejecuta únicamente Fase 3 (salta Fases 1 y 2).")
    parser.add_argument("--reiniciar-progreso", action="store_true", help="Reinicia todo el progreso guardado en /tmp.")
    parser.add_argument("--reiniciar-espectros", action="store_true", help="Reinicia solo el progreso de Fase 3.")
    parser.add_argument("--lote-sdss", type=int, default=20, help="Cantidad de coordenadas por consulta SQL a SkyServer (default: 20).")
    args = parser.parse_args()

    signal.signal(signal.SIGINT, _manejar_interrupcion)
    signal.signal(signal.SIGTERM, _manejar_interrupcion)

    if not os.path.exists(CATALOGO_JSON):
        print(f"[!] No se encontró {CATALOGO_JSON} en el directorio actual.")
        sys.exit(1)

    if not args.dry_run and not args.solo_espectros:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        ruta_backup = f"/tmp/catalogo_maestro_backup_{ts}.json"
        shutil.copy2(CATALOGO_JSON, ruta_backup)
        print(f"[+] Respaldo de seguridad guardado en: {ruta_backup}")

    catalogo_dict = cargar_catalogo_local()
    progreso = cargar_progreso(
        reiniciar_todo=args.reiniciar_progreso,
        reiniciar_espectros=args.reiniciar_espectros,
    )
    print(f"[+] Catálogo cargado: {len(catalogo_dict)} eventos registrados.")

    if not args.solo_espectros:
        sanear_eventos_tns(catalogo_dict, progreso, dry_run=args.dry_run)
        if not DETENER_SOLICITADO:
            sanear_flares_y_vip(catalogo_dict, progreso, dry_run=args.dry_run)

    if (args.reprocesar_espectros or args.solo_espectros) and not DETENER_SOLICITADO:
        reprocesar_espectros_historicos(
            catalogo_dict,
            progreso,
            dry_run=args.dry_run,
            tamano_lote=max(5, min(args.lote_sdss, 40)),
        )

    if DETENER_SOLICITADO:
        print("\n[!] Proceso pausado limpiamente. Ejecuta el mismo comando (sin --reiniciar-espectros) para continuar.")
    else:
        print("\n=== SANEAMIENTO COMPLETADO CON ÉXITO ===")


if __name__ == "__main__":
    main()
