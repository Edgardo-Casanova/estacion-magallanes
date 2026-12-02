"""
=============================================================================
PROYECTO   : Observatorio Automatizado Estación Magallanes
MÓDULO     : reclasificar_sdss.py (Saneamiento Retroactivo Local - Opción A)
VERSIÓN    : 1.0 (SOLO LECTURA POR DEFECTO / ESCRITURA CON --aplicar)
=============================================================================
"""

import os
import sys
import glob
import json
import shutil
import argparse
from collections import Counter
from datetime import datetime, timezone

from laboratorio import (
    evaluar_reclasificacion_sdss,
    calcular_distancia_hubble,
)

CATALOGO_JSON = "catalogo_maestro.json"
DIR_ALERTAS = "alertas"
DIR_RESPALDO_EXTERNO = os.path.expanduser("~/proyecto_magallanes/respaldos_sdss")


def es_registro_tns(ficha, item_cat):
    survey = (item_cat.get("survey") if item_cat else ficha.get("red_origen")) or ""
    escudo = ficha.get("escudo_tns") or {}
    return (
        str(survey).strip() == "TNS_GLOBAL"
        or bool(escudo.get("interceptado"))
        or bool(escudo.get("nombre_oficial"))
    )


def aplicar_ajuste_en_ficha(ficha, eval_sdss):
    """
    Actualiza una copia de la ficha JSON aplicando la regla Opción A,
    preservando fechas, fotometría y clasificación IA original, y
    garantizando coherencia entre entorno cosmológico y entorno estelar.
    """
    nueva = json.loads(json.dumps(ficha))
    tipo_previo = eval_sdss["tipo_previo"]
    tipo_nuevo = eval_sdss["tipo_final"]

    ia = nueva.setdefault("clasificacion_ia", {})
    analisis_previo = nueva.get("clasificacion_detalle", "")
    regla_previa = ia.get("regla_aplicada")

    nueva["categoria_final"] = tipo_nuevo
    nueva["clasificacion_detalle"] = eval_sdss["analisis_nuevo"]
    nueva["vip_exoplanetas"] = False
    ia["regla_aplicada"] = eval_sdss["regla_sdss"]

    if not (nueva.get("reclasificacion_sdss") or {}).get("aplicada"):
        nueva["reclasificacion_sdss"] = {
            "aplicada": True,
            "categoria_previa": tipo_previo,
            "categoria_nueva": tipo_nuevo,
            "analisis_previo": analisis_previo,
            "regla_previa": regla_previa,
            "motivo": eval_sdss["motivo"],
            "fecha_saneamiento_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        }

    spec = nueva.get("espectroscopia") or {}
    z_sdss = spec.get("redshift_sdss")
    cosmo = nueva.setdefault("entorno_cosmologico", {})
    est = nueva.setdefault("entorno_estelar", {})

    if tipo_nuevo == "agn":
        # Pasa a rama extragaláctica: limpiar bloque estelar y completar cosmología desde SDSS
        est["distancia_estelar"] = "Desconocida"
        est["tiene_exoplanetas"] = None
        est["exoplanetas"] = []
        est["sed_enana_roja"] = None
        est["sed_estado"] = "No aplica (rama extragaláctica)"

        gal_actual = str(cosmo.get("galaxia_anfitriona") or "").strip()
        if not gal_actual or "no aplica" in gal_actual.lower():
            cosmo["galaxia_anfitriona"] = "Contraparte espectroscópica SDSS (QSO)"

        try:
            z_f = float(z_sdss) if z_sdss is not None else None
        except (ValueError, TypeError):
            z_f = None

        if z_f is not None and z_f > 0.001:
            rango_mpc, rango_mly = calcular_distancia_hubble(z_f)
            cosmo["redshift"] = round(z_f, 5)
            cosmo["fuente_redshift"] = "SDSS (espectroscópico, ZWARNING=0)"
            cosmo["distancia_hubble_mpc"] = rango_mpc
            cosmo["distancia_hubble_mly"] = rango_mly

    elif tipo_nuevo in ("flare", "nova"):
        # Pasa a rama galáctica: limpiar bloque cosmológico para evitar distancias extragalácticas en estrellas
        cosmo["galaxia_anfitriona"] = "No aplica (rama estelar)"
        cosmo["separacion_galaxia_arcsec"] = None
        cosmo["redshift"] = None
        cosmo["fuente_redshift"] = None
        cosmo["distancia_hubble_mpc"] = None
        cosmo["distancia_hubble_mly"] = None

        sed_actual = str(est.get("sed_estado") or "").strip()
        if not sed_actual or "extragaláctica" in sed_actual.lower():
            est["sed_estado"] = "No evaluada (curado retroactivamente por espectroscopía SDSS)"
        if not est.get("distancia_estelar"):
            est["distancia_estelar"] = "Desconocida"

    return nueva


def main():
    parser = argparse.ArgumentParser(
        description="Saneamiento retroactivo local del catálogo de Estación Magallanes con evidencia SDSS (Opción A)."
    )
    parser.add_argument(
        "--aplicar",
        action="store_true",
        help="Aplica los cambios definitivos en catalogo_maestro.json y alertas/FICHA_*.json (crea respaldo previo).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Modo simulación de solo lectura (activo por defecto si no se indica --aplicar).",
    )
    args = parser.parse_args()

    modo_escritura = bool(args.aplicar) and not bool(args.dry_run)
    etiqueta_modo = "ESCRITURA DEFINITIVA (--aplicar)" if modo_escritura else "SIMULACIÓN SOLO LECTURA (--dry-run)"

    print("=" * 78)
    print(f" ESTACIÓN MAGALLANES · SANEAMIENTO RETROACTIVO SDSS (OPCIÓN A)")
    print(f" Modo activo: {etiqueta_modo}")
    print("=" * 78)

    if not os.path.exists(CATALOGO_JSON):
        print(f"[!] No se encontró {CATALOGO_JSON} en el directorio actual.")
        sys.exit(1)

    with open(CATALOGO_JSON, "r", encoding="utf-8") as f:
        catalogo_lista = json.load(f)

    cat_by_oid = {str(item.get("oid")): item for item in catalogo_lista}
    rutas_fichas = sorted(glob.glob(os.path.join(DIR_ALERTAS, "FICHA_*.json")))

    cambios = []
    conteo_transiciones = Counter()
    stats = Counter()

    for ruta_ficha in rutas_fichas:
        with open(ruta_ficha, "r", encoding="utf-8") as f:
            ficha = json.load(f)

        esp = ficha.get("espectroscopia") or {}
        if not esp.get("disponible") or str(esp.get("fuente") or "").strip().upper() != "SDSS":
            continue
        stats["fichas_con_sdss"] += 1

        oid = str(ficha.get("oid") or "").strip()
        item_cat = cat_by_oid.get(oid)
        tipo_actual = str(
            (item_cat.get("tipo") if item_cat else ficha.get("categoria_final")) or ""
        ).lower().strip()
        es_tns = es_registro_tns(ficha, item_cat)

        if es_tns:
            stats["protegidos_tns"] += 1
            continue

        if esp.get("zwarning") != 0 or not esp.get("z_confiable"):
            stats["omitidos_zwarning"] += 1
            continue

        eval_sdss = evaluar_reclasificacion_sdss(tipo_actual, esp, es_tns=False)
        if not eval_sdss["reclasificado"]:
            stats["sin_cambios"] += 1
            continue

        clave_trans = f"{eval_sdss['tipo_previo']} -> {eval_sdss['tipo_final']} ({esp.get('clase_sdss')})"
        conteo_transiciones[clave_trans] += 1

        cambios.append(
            {
                "oid": oid,
                "ruta_ficha": ruta_ficha,
                "ficha_original": ficha,
                "item_cat": item_cat,
                "eval_sdss": eval_sdss,
                "survey": (item_cat.get("survey") if item_cat else ficha.get("red_origen")) or "",
                "ia_clase": (ficha.get("clasificacion_ia") or {}).get("clase_alerce"),
                "ia_prob": (ficha.get("clasificacion_ia") or {}).get("probabilidad"),
                "clase_sdss": esp.get("clase_sdss"),
                "subclase_sdss": esp.get("subclase_sdss"),
                "z_sdss": esp.get("redshift_sdss"),
                "sep_arcsec": esp.get("separacion_arcsec"),
                "n_lineas": len(esp.get("lineas_detectadas") or []),
            }
        )

    print(f"Fichas JSON inspeccionadas : {len(rutas_fichas)}")
    print(f"Con espectro SDSS          : {stats['fichas_con_sdss']}")
    print(f"Protegidos por TNS         : {stats['protegidos_tns']}")
    print(f"Omitidos por ZWARNING!=0   : {stats['omitidos_zwarning']}")
    print(f"Sin cambios requeridos     : {stats['sin_cambios']}")
    print(f"TOTAL A RECLASIFICAR       : {len(cambios)}")

    if conteo_transiciones:
        print("\nResumen por transición:")
        for tr, n in sorted(conteo_transiciones.items()):
            print(f"  - {tr:32s}: {n}")

        print("\nDetalle de objetos afectados:")
        for idx, ch in enumerate(
            sorted(cambios, key=lambda x: (x["eval_sdss"]["tipo_final"], x["eval_sdss"]["tipo_previo"], x["oid"])),
            start=1,
        ):
            ev_s = ch["eval_sdss"]
            z_txt = f"{ch['z_sdss']:+.5f}" if isinstance(ch["z_sdss"], (int, float)) else "None"
            sub_txt = ch["subclase_sdss"] or "-"
            print(
                f"  {idx:3d}. {ch['oid']:20s} | {ch['survey']:4s} | "
                f"{ev_s['tipo_previo']:9s} -> {ev_s['tipo_final']:5s} | "
                f"IA:{str(ch['ia_clase']):8s} | SDSS:{str(ch['clase_sdss']):4s} ({sub_txt:16s}) | "
                f"z={z_txt} | sep={ch['sep_arcsec']:.2f}\" | lin={ch['n_lineas']}"
            )

    if not modo_escritura:
        print("\n[SIMULACIÓN COMPLETADA] Ningún archivo fue modificado.")
        if cambios:
            print("Para aplicar estos cambios de forma definitiva, ejecuta:")
            print("  python3 reclasificar_sdss.py --aplicar")
        return

    if not cambios:
        print("\n[OK] El catálogo ya se encuentra completamente saneado (0 cambios por aplicar).")
        return

    # Respaldo previo fuera del repositorio Git
    sello = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    os.makedirs(DIR_RESPALDO_EXTERNO, exist_ok=True)
    ruta_backup_cat = os.path.join(DIR_RESPALDO_EXTERNO, f"catalogo_maestro_pre_sdss_{sello}.json")
    shutil.copy2(CATALOGO_JSON, ruta_backup_cat)

    registro_auditoria = []
    fichas_actualizadas = 0
    catalogo_actualizado = 0

    for ch in cambios:
        ev_s = ch["eval_sdss"]
        ficha_nueva = aplicar_ajuste_en_ficha(ch["ficha_original"], ev_s)

        with open(ch["ruta_ficha"], "w", encoding="utf-8") as f:
            json.dump(ficha_nueva, f, indent=2, ensure_ascii=False)
        fichas_actualizadas += 1

        if ch["item_cat"] is not None:
            ch["item_cat"]["tipo"] = ev_s["tipo_final"]
            ch["item_cat"]["analisis"] = ev_s["analisis_nuevo"]
            ch["item_cat"]["vip"] = False
            catalogo_actualizado += 1

        registro_auditoria.append(
            {
                "oid": ch["oid"],
                "survey": ch["survey"],
                "tipo_previo": ev_s["tipo_previo"],
                "tipo_nuevo": ev_s["tipo_final"],
                "analisis_nuevo": ev_s["analisis_nuevo"],
                "ia_clase": ch["ia_clase"],
                "ia_probabilidad": ch["ia_prob"],
                "clase_sdss": ch["clase_sdss"],
                "subclase_sdss": ch["subclase_sdss"],
                "redshift_sdss": ch["z_sdss"],
                "separacion_arcsec": ch["sep_arcsec"],
                "n_lineas": ch["n_lineas"],
                "motivo": ev_s["motivo"],
            }
        )

    with open(CATALOGO_JSON, "w", encoding="utf-8") as f:
        json.dump(catalogo_lista, f, indent=4, ensure_ascii=False)

    ruta_auditoria = os.path.join(DIR_RESPALDO_EXTERNO, f"auditoria_reclasificacion_sdss_{sello}.json")
    with open(ruta_auditoria, "w", encoding="utf-8") as f:
        json.dump(registro_auditoria, f, indent=2, ensure_ascii=False)

    print("\n" + "=" * 78)
    print("[OK] SANEAMIENTO RETROACTIVO APLICADO CON ÉXITO")
    print(f"  - Fichas JSON actualizadas     : {fichas_actualizadas}")
    print(f"  - Entradas en catálogo maestro : {catalogo_actualizado}")
    print(f"  - Respaldo catálogo maestro    : {ruta_backup_cat}")
    print(f"  - Bitácora auditable de cambios: {ruta_auditoria}")
    print("=" * 78)


if __name__ == "__main__":
    main()
