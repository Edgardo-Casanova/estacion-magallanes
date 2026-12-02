"""
=============================================================================
PROYECTO   : Observatorio Automatizado Estación Magallanes
MÓDULO     : regenerar_curvas_sdss.py (Regeneración Completa de Curvas PNG)
VERSIÓN    : 1.0 (OPCIÓN 2 REANUDABLE - REUTILIZA graficar_curva DE hunter.py)
=============================================================================
"""

import os
import sys
import gc
import glob
import json
import time
import shutil
import signal
import argparse
import warnings
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pyvo as vo
from alerce.core import Alerce

from laboratorio import sanitizar_oid
from hunter import (
    graficar_curva,
    obtener_detecciones_lsst,
    TimeoutException,
    manejador_timeout,
)

warnings.filterwarnings("ignore")

CATALOGO_JSON = "catalogo_maestro.json"
DIR_ALERTAS = "alertas"
DIR_RESPALDO_EXTERNO = os.path.expanduser("~/proyecto_magallanes/respaldos_sdss")
DIR_BACKUP_PNG = os.path.join(DIR_RESPALDO_EXTERNO, "curvas_pre_regen")
ARCHIVO_PROGRESO = os.path.join(DIR_RESPALDO_EXTERNO, "progreso_curvas_sdss.json")
URL_TAP_ALERCE = "https://tap.alerce.online/tap"


def cargar_progreso():
    if os.path.exists(ARCHIVO_PROGRESO):
        try:
            with open(ARCHIVO_PROGRESO, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("completados", {})
                    data.setdefault("fallidos", {})
                    return data
        except Exception:
            pass
    return {"completados": {}, "fallidos": {}}


def guardar_progreso(progreso):
    os.makedirs(DIR_RESPALDO_EXTERNO, exist_ok=True)
    with open(ARCHIVO_PROGRESO, "w", encoding="utf-8") as f:
        json.dump(progreso, f, indent=2, ensure_ascii=False)


def recolectar_eventos_reclasificados():
    """
    Identifica todos los eventos con reclasificacion_sdss.aplicada == True
    leyendo alertas/FICHA_*.json y cruzando con catalogo_maestro.json.
    """
    cat_by_oid = {}
    if os.path.exists(CATALOGO_JSON):
        with open(CATALOGO_JSON, "r", encoding="utf-8") as f:
            for item in json.load(f):
                cat_by_oid[str(item.get("oid")).strip()] = item

    objetivos = []
    for ruta_ficha in sorted(glob.glob(os.path.join(DIR_ALERTAS, "FICHA_*.json"))):
        try:
            with open(ruta_ficha, "r", encoding="utf-8") as f:
                ficha = json.load(f)
        except Exception:
            continue

        reclas = ficha.get("reclasificacion_sdss") or {}
        if not reclas.get("aplicada"):
            continue

        oid = str(ficha.get("oid") or "").strip()
        if not oid:
            continue

        item_cat = cat_by_oid.get(oid) or {}
        coords = ficha.get("coordenadas") or {}
        fechas = ficha.get("fechas") or {}

        ra = coords.get("ra_deg") if coords.get("ra_deg") is not None else item_cat.get("ra")
        dec = coords.get("dec_deg") if coords.get("dec_deg") is not None else item_cat.get("dec")
        if ra is None or dec is None:
            continue

        tipo_final = str(item_cat.get("tipo") or ficha.get("categoria_final") or "").lower().strip()
        survey = str(item_cat.get("survey") or ficha.get("red_origen") or "").strip().upper()
        vip = bool(item_cat.get("vip", ficha.get("vip_exoplanetas", False)))
        mjd_ref = (
            item_cat.get("mjd_deteccion")
            or fechas.get("mjd_ultima_fotometria")
            or fechas.get("mjd_catalogo")
        )

        objetivos.append(
            {
                "oid": oid,
                "survey": survey,
                "tipo": tipo_final,
                "tipo_previo": str(reclas.get("categoria_previa") or "").lower().strip(),
                "ra": float(ra),
                "dec": float(dec),
                "vip": vip,
                "mjd": float(mjd_ref) if mjd_ref is not None else None,
                "ruta_png": f"data/curva_luz_{sanitizar_oid(oid)}.png",
            }
        )

    objetivos.sort(key=lambda x: (x["survey"], x["tipo"], x["oid"]))
    return objetivos


def descargar_fotometria(client, servicio_tap, ev, max_reintentos=2):
    """
    Descarga las detecciones reales del evento desde ALeRCE (ZTF) o TAP (LSST)
    con timeout de seguridad y reintento acotado.
    """
    oid = ev["oid"]
    survey = ev["survey"]
    ultimo_error = None

    for intento in range(1, max_reintentos + 1):
        try:
            signal.signal(signal.SIGALRM, manejador_timeout)
            signal.alarm(22)

            if survey == "ZTF":
                det = client.query_detections(oid=oid, format="pandas")
                if det is not None and not det.empty:
                    det = det.dropna(subset=["magpsf", "mjd"])
            elif survey == "LSST":
                fila_min = {"lastmjd": ev["mjd"]}
                det = obtener_detecciones_lsst(servicio_tap, oid, fila_min)
            else:
                return None, f"Red no soportada para fotometría directa: {survey}"

            signal.alarm(0)

            if det is not None and not det.empty:
                return det, None
            ultimo_error = "Sin detecciones devueltas por el servidor"
        except TimeoutException:
            signal.alarm(0)
            ultimo_error = f"Timeout en intento {intento}"
        except Exception as e:
            signal.alarm(0)
            ultimo_error = f"{type(e).__name__}: {e}"
        finally:
            signal.alarm(0)

        if intento < max_reintentos:
            time.sleep(2.0 * intento)

    return None, (ultimo_error or "Error desconocido descargando fotometría")


def main():
    parser = argparse.ArgumentParser(
        description="Regenera completamente los gráficos data/curva_luz_*.png de los eventos curados por SDSS."
    )
    parser.add_argument(
        "--aplicar",
        action="store_true",
        help="Descarga fotometría y regenera los PNG (respalda originales y guarda avance reanudable).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Modo simulación solo lectura (activo por defecto).",
    )
    parser.add_argument(
        "--reiniciar",
        action="store_true",
        help="Ignora y limpia el progreso previo para regenerar todos desde cero.",
    )
    parser.add_argument(
        "--oid",
        type=str,
        default=None,
        help="Regenera únicamente un OID puntual (útil para pruebas o reintento específico).",
    )
    args = parser.parse_args()

    modo_escritura = bool(args.aplicar) and not bool(args.dry_run)
    etiqueta_modo = "REGENERACIÓN ACTIVA (--aplicar)" if modo_escritura else "SIMULACIÓN SOLO LECTURA (--dry-run)"

    print("=" * 78)
    print(" ESTACIÓN MAGALLANES · REGENERACIÓN DE CURVAS PNG (CURACIÓN SDSS)")
    print(f" Modo activo: {etiqueta_modo}")
    print("=" * 78)

    objetivos = recolectar_eventos_reclasificados()
    if args.oid:
        oid_filtro = args.oid.strip()
        objetivos = [o for o in objetivos if o["oid"] == oid_filtro]

    progreso = {"completados": {}, "fallidos": {}} if args.reiniciar else cargar_progreso()
    completados = progreso["completados"]

    pendientes = [o for o in objetivos if o["oid"] not in completados]
    n_ztf = sum(1 for o in pendientes if o["survey"] == "ZTF")
    n_lsst = sum(1 for o in pendientes if o["survey"] == "LSST")

    print(f"Eventos curados detectados : {len(objetivos)}")
    print(f"Ya regenerados (checkpoint): {len(objetivos) - len(pendientes)}")
    print(f"Pendientes por regenerar   : {len(pendientes)} (ZTF: {n_ztf} | LSST: {n_lsst})")
    print(f"Archivo de avance          : {ARCHIVO_PROGRESO}")
    print(f"Respaldo de PNG originales : {DIR_BACKUP_PNG}")

    if not modo_escritura:
        if pendientes:
            print("\nPrimeros 10 pendientes (muestra):")
            for idx, ev in enumerate(pendientes[:10], start=1):
                existe = "OK" if os.path.exists(ev["ruta_png"]) else "NO EXISTE"
                print(
                    f"  {idx:2d}. {ev['oid']:20s} | {ev['survey']:4s} | "
                    f"{ev['tipo_previo']:9s} -> {ev['tipo']:5s} | PNG actual: {existe}"
                )
        print("\n[SIMULACIÓN COMPLETADA] Ningún archivo fue modificado.")
        if pendientes:
            print("Para ejecutar la regeneración, corre:")
            print("  /home/contacto/proyecto_magallanes/entorno/bin/python3 regenerar_curvas_sdss.py --aplicar")
        return

    if not pendientes:
        print("\n[OK] Todas las curvas de los eventos curados ya fueron regeneradas.")
        return

    os.makedirs(DIR_BACKUP_PNG, exist_ok=True)
    client = Alerce()
    servicio_tap = vo.dal.TAPService(URL_TAP_ALERCE)

    ok_sesion = 0
    err_sesion = 0
    inicio = time.time()

    try:
        for idx, ev in enumerate(pendientes, start=1):
            oid = ev["oid"]
            ruta_png = ev["ruta_png"]
            ruta_backup = os.path.join(DIR_BACKUP_PNG, os.path.basename(ruta_png))

            print(
                f"[{idx:3d}/{len(pendientes)}] {oid:20s} | {ev['survey']:4s} | "
                f"{ev['tipo_previo']} -> {ev['tipo'].upper()} ... ",
                end="",
                flush=True,
            )

            det, err_det = descargar_fotometria(client, servicio_tap, ev, max_reintentos=2)
            if err_det is not None or det is None or det.empty:
                err_sesion += 1
                progreso["fallidos"][oid] = {
                    "error": err_det or "Fotometría vacía",
                    "fecha_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                }
                guardar_progreso(progreso)
                print(f"OMITIDO ({err_det}) — PNG previo intacto")
                continue

            if os.path.exists(ruta_png) and not os.path.exists(ruta_backup):
                shutil.copy2(ruta_png, ruta_backup)

            try:
                signal.signal(signal.SIGALRM, manejador_timeout)
                signal.alarm(20)
                graficar_curva(
                    det,
                    oid,
                    ev["survey"],
                    ev["ra"],
                    ev["dec"],
                    tipo_evento_final=ev["tipo"],
                    es_vip=ev["vip"],
                )
                signal.alarm(0)

                progreso["completados"][oid] = {
                    "tipo": ev["tipo"],
                    "n_det": int(len(det)),
                    "fecha_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                }
                progreso["fallidos"].pop(oid, None)
                guardar_progreso(progreso)
                ok_sesion += 1
                print(f"OK ({len(det)} det.)")
            except Exception as e:
                signal.alarm(0)
                if os.path.exists(ruta_backup):
                    shutil.copy2(ruta_backup, ruta_png)
                err_sesion += 1
                progreso["fallidos"][oid] = {
                    "error": f"Error al graficar: {e}",
                    "fecha_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                }
                guardar_progreso(progreso)
                print(f"ERROR ({e}) — PNG restaurado")
            finally:
                signal.alarm(0)
                plt.close("all")

            if idx % 10 == 0:
                gc.collect()

            time.sleep(0.35)

    except KeyboardInterrupt:
        print("\n\n[!] Proceso interrumpido por el usuario. El avance quedó guardado.")
        print("    Vuelve a ejecutar el mismo comando para reanudar exactamente donde quedó.")
    finally:
        guardar_progreso(progreso)
        gc.collect()

    duracion = time.time() - inicio
    pendientes_restantes = sum(1 for o in objetivos if o["oid"] not in progreso["completados"])

    print("\n" + "=" * 78)
    print(f"[RESUMEN] Regenerados en esta sesión : {ok_sesion}")
    print(f"          Fallidos en esta sesión    : {err_sesion}")
    print(f"          Pendientes totales         : {pendientes_restantes}")
    print(f"          Tiempo transcurrido        : {duracion:.1f} s")
    print("=" * 78)
    if pendientes_restantes > 0:
        print("Re-ejecuta el comando --aplicar para reintentar únicamente los pendientes.")


if __name__ == "__main__":
    main()
