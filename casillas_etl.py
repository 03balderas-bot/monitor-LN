"""Construye casillas.db: proyección de casillas por sección (distrito 03, Oaxaca).

Reglas (definidas por el usuario, 2026-11-19):
  - Toda sección recibe una casilla Básica (B1).
  - La cabecera de sección —donde se instala la B1— es la localidad con el
    PADRÓN ELECTORAL MÁS ALTO de la sección, sea urbana o rural.
    Desempate: primero la localidad URBANO(A); después la de menor clave.
  - Sin reporte de extraordinarias: total = max(1, ceil(padrón / 750));
    la B1 y las contiguas C1, C2, … se instalan en la cabecera.
  - Con reporte de extraordinarias vigente: cada fila del reporte 2024 es una
    familia de casillas (B o E) con sus localidades y manzanas asignadas.
    Cada familia recibe max(1, ceil(padrón de la familia / 750)) casillas:
      · familia B  → B1, C1, C2, …   (en el punto de instalación de la B)
      · familia Ek → Ek, EkC1, …     (en el punto de instalación de la Ek)
    La familia B es la que contiene la localidad de mayor padrón de la sección.
    Las contiguas de la B no vienen en el reporte 2024: se calculan con el
    padrón 2026.

Fuentes (carpeta CORTES CASILLA):
  1_Estadistico_pdln_edmslm_dtoloc_30092026.xlsx · hoja Corte utilizado (manzana)
  2.-BD03_Catálogo Mpios.xlsx · hoja Cat_Mpios
  3.-BD03_Catálogo de Localidades.xlsx · hoja 1 (CAT_Localidades)
  4.-Oaxaca_03_Catálogo de Secciones.xlsx · hoja 1
  seccionesConCasillasExtraordinarias 2024.xlsx · familias B/E vigentes 2024

Eventos de la conformación 2026 (informados por el usuario, 2026-11-19):
  - Reseccionamiento: 148 → 2624, 2625, 2626, 2627, 2628
  - Reseccionamiento: 2428 → 2605 … 2615 (11 secciones)
  - Integración: 2562 → 2561
El reporte 2024 también marca la 1720 como reseccionada; no figura en el
catálogo 2026 y no se conocen sus sucesoras, por lo que solo se documenta.
"""
from __future__ import annotations

import argparse
import hashlib
import math
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import openpyxl

CARPETA_DEFECTO = Path(
    r"C:/Users/angel.baez/OneDrive - Instituto Nacional Electoral/Escritorio/CORTES CASILLA"
)
ESTADISTICO = "1_Estadistico_pdln_edmslm_dtoloc_30092026.xlsx"
MUNICIPIOS = "2.-BD03_Catálogo Mpios.xlsx"
LOCALIDADES = "3.-BD03_Catálogo de Localidades.xlsx"
SECCIONES = "4.-Oaxaca_03_Catálogo de Secciones.xlsx"
REPORTE_2024 = "seccionesConCasillasExtraordinarias 2024.xlsx"
TOPE = 750

EVENTOS = [
    ("RESECCIONAMIENTO", 148, 2624, 2628, "La sección 148 se fraccionó en cinco secciones."),
    ("RESECCIONAMIENTO", 2428, 2605, 2615, "La sección 2428 se fraccionó en once secciones."),
    ("INTEGRACIÓN", 2562, 2561, 2561, "La sección 2562 se fusionó con la 2561."),
]

ESQUEMA = """
DROP TABLE IF EXISTS meta;
DROP TABLE IF EXISTS secciones;
DROP TABLE IF EXISTS casillas;
DROP TABLE IF EXISTS localidades;
DROP TABLE IF EXISTS manzanas;
DROP TABLE IF EXISTS eventos;
DROP TABLE IF EXISTS sucesoras;
DROP TABLE IF EXISTS antecedente_2024;
DROP TABLE IF EXISTS familias;
DROP TABLE IF EXISTS extraordinarias;

CREATE TABLE meta (clave TEXT PRIMARY KEY, valor TEXT);

CREATE TABLE secciones (
    seccion            INTEGER PRIMARY KEY,
    entidad            INTEGER,
    distrito           INTEGER,
    municipio          INTEGER,
    nombre_municipio   TEXT,
    tipo               TEXT,
    padron_seccion     INTEGER,
    lista_seccion      INTEGER,
    n_localidades      INTEGER,
    cabecera_localidad INTEGER,
    cabecera_nombre    TEXT,
    cabecera_tipo      TEXT,
    cabecera_padron    INTEGER,
    n_casillas         INTEGER,
    n_basicas          INTEGER,
    n_contiguas        INTEGER,
    n_extraordinarias  INTEGER,
    n_familias         INTEGER,
    fuente             TEXT,
    origen             INTEGER,
    observacion        TEXT
);

CREATE TABLE casillas (
    clave            TEXT PRIMARY KEY,
    seccion          INTEGER NOT NULL REFERENCES secciones(seccion),
    municipio        INTEGER,
    nombre_municipio TEXT,
    etiqueta         TEXT NOT NULL,
    tipo_casilla     TEXT NOT NULL,
    familia          TEXT NOT NULL,
    orden            INTEGER NOT NULL,
    orden_seccion    INTEGER NOT NULL,
    localidad        INTEGER,
    nombre_localidad TEXT,
    manzana          INTEGER,
    padron_familia   INTEGER,
    padron_localidad INTEGER
);
CREATE INDEX idx_casillas_seccion ON casillas(seccion);

CREATE TABLE familias (
    seccion              INTEGER NOT NULL,
    familia              TEXT NOT NULL,
    origen_2024          TEXT,
    padron               INTEGER,
    n_casillas           INTEGER,
    instalacion_localidad INTEGER,
    instalacion_nombre   TEXT,
    instalacion_manzana  INTEGER,
    atiende_codigos      TEXT,
    atiende_nombres      TEXT,
    estado               TEXT,
    nota                 TEXT,
    PRIMARY KEY (seccion, familia)
);

CREATE TABLE extraordinarias (
    seccion    INTEGER NOT NULL,
    fila       INTEGER,
    casilla    TEXT,
    instalacion TEXT,
    atiende    TEXT,
    manzanas   TEXT,
    estado     TEXT,
    nota       TEXT
);

CREATE TABLE localidades (
    seccion    INTEGER NOT NULL,
    municipio  INTEGER NOT NULL,
    localidad  INTEGER NOT NULL,
    nombre     TEXT,
    tipo       TEXT,
    padron     INTEGER,
    lista      INTEGER,
    manzanas   INTEGER,
    es_cabecera INTEGER,
    PRIMARY KEY (seccion, localidad)
);

CREATE TABLE manzanas (
    seccion   INTEGER NOT NULL,
    localidad INTEGER NOT NULL,
    manzana   INTEGER NOT NULL,
    padron    INTEGER,
    lista     INTEGER
);
CREATE INDEX idx_manzanas_loc ON manzanas(seccion, localidad);

CREATE TABLE eventos (
    id      INTEGER PRIMARY KEY,
    tipo    TEXT,
    origen  INTEGER,
    desde   INTEGER,
    hasta   INTEGER,
    detalle TEXT
);

CREATE TABLE sucesoras (
    origen  INTEGER NOT NULL,
    seccion INTEGER NOT NULL,
    PRIMARY KEY (origen, seccion)
);

CREATE TABLE antecedente_2024 (
    seccion      INTEGER NOT NULL,
    casilla      TEXT,
    instalacion  TEXT,
    localidades  TEXT,
    manzanas     TEXT
);
"""


def _hoja(libro, nombre):
    filas = libro[nombre].iter_rows(values_only=True)
    encabezado = next(filas)
    return encabezado, [r for r in filas if r[0] is not None]


def _sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def _limpiar_localidad(texto: str) -> str:
    return re.sub(r"^\s*\d+\)\s*", "", texto or "").strip().upper()


# ---------------- Reporte de casillas extraordinarias 2024 ----------------

def _instalacion(texto: str) -> tuple[int | None, int | None, str]:
    """'1) CUILAPAM DE GUERRERO 0018' → (1, 18, 'CUILAPAM DE GUERRERO')."""
    limpio = re.sub(r"\s+", " ", (texto or "").strip())
    manzana = None
    m = re.search(r"\s(\d{4})$", limpio)
    if m:
        manzana = int(m.group(1))
        limpio = limpio[:m.start()].strip()
    clave = re.match(r"^(\d+)\)\s*(.*)$", limpio)
    if not clave:
        return None, manzana, limpio
    return int(clave.group(1)), manzana, clave.group(2).strip()


def _codigos(texto: str) -> list[int]:
    return [int(x) for x in re.findall(r"(\d+)\)", texto or "")]


def _nombres_atiende(texto: str) -> dict[int, str]:
    """'1) CUILAPAM\\n2) CARRIZAL' → {1: 'CUILAPAM', 2: 'CARRIZAL'}."""
    nombres = {}
    for linea in (texto or "").split("\n"):
        m = re.match(r"\s*(\d+)\)\s*(.+)", linea)
        if m:
            nombres[int(m.group(1))] = m.group(2).strip()
    return nombres


def _manzanas(texto: str) -> dict[int, list[int]]:
    """'1 [0009, 0010]' → {1: [9, 10]}; '1) 38' no se interpreta como lista."""
    return {int(m.group(1)): [int(x) for x in re.findall(r"\d+", m.group(2))]
            for m in re.finditer(r"(\d+)\s*\[([^\]]+)\]", texto or "")}


def _leer_reporte(ruta: Path) -> list[dict]:
    if not ruta.is_file():
        return []
    libro = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    filas = []
    try:
        hoja = libro[libro.sheetnames[0]]
        for numero, r in enumerate(hoja.iter_rows(values_only=True), start=1):
            if r[0] is None:
                continue
            texto = str(r[0]).strip()
            if texto.startswith(("Total", "*")):
                continue
            try:
                seccion = int(re.sub(r"\D", "", texto))
            except ValueError:
                continue
            casillas = [c.strip() for c in (r[1] or "").split(",") if c.strip()]
            if not casillas:
                continue
            filas.append({
                "seccion": seccion,
                "fila": numero,
                "tokens": casillas,
                "instalacion": _instalacion(r[2]),
                "atiende": _codigos(r[3]),
                "manzanas": _manzanas(r[4]),
                "texto_atiende": str(r[3] or "").strip(),
                "texto_manzanas": str(r[4] or "").strip(),
            })
    finally:
        libro.close()
    return filas


def _antecedentes(ruta: Path, secciones: set[int]) -> list[tuple]:
    filas = []
    for r in _leer_reporte(ruta):
        if r["seccion"] not in secciones:
            continue
        filas.append((r["seccion"], ", ".join(r["tokens"]),
                      "{} {} {}".format(*r["instalacion"]).strip(),
                      r["texto_atiende"], r["texto_manzanas"]))
    return filas


# ---------------- Construcción ----------------

def construir(carpeta: Path, salida: Path, distrito: int) -> dict:
    rutas = {n: carpeta / n for n in (ESTADISTICO, MUNICIPIOS, LOCALIDADES, SECCIONES)}
    faltan = [str(r) for r in rutas.values() if not r.is_file()]
    if faltan:
        raise SystemExit("Faltan archivos: " + ", ".join(faltan))

    libro = openpyxl.load_workbook(rutas[SECCIONES], read_only=True, data_only=True)
    try:
        _, filas_secc = _hoja(libro, libro.sheetnames[0])
    finally:
        libro.close()
    tipos = {int(r[0]): r[1] for r in filas_secc if int(r[0]) is not None}

    libro = openpyxl.load_workbook(rutas[MUNICIPIOS], read_only=True, data_only=True)
    try:
        _, filas_mpio = _hoja(libro, libro.sheetnames[0])
    finally:
        libro.close()
    nombres_mpio = {int(r[0]): r[1] for r in filas_mpio}

    libro = openpyxl.load_workbook(rutas[LOCALIDADES], read_only=True, data_only=True)
    try:
        _, filas_loc = _hoja(libro, libro.sheetnames[0])
    finally:
        libro.close()
    catalogo = {}
    localidades = defaultdict(list)
    for r in filas_loc:
        s, l = int(r[0]), int(r[1])
        if s not in tipos:
            continue
        catalogo[(s, l)] = {"nombre": r[2], "tipo": r[3]}
        localidades[s].append(l)

    libro = openpyxl.load_workbook(rutas[ESTADISTICO], read_only=True, data_only=True)
    try:
        encabezado, filas_est = _hoja(libro, "Corte utilizado")
    finally:
        libro.close()
    columnas = {str(c).strip(): i for i, c in enumerate(encabezado)}

    manzanas = []
    padron_loc = Counter()
    lista_loc = Counter()
    padron_sec = Counter()
    lista_sec = Counter()
    padron_manzana = Counter()
    manzanas_loc = defaultdict(set)
    entidad = {}
    mpio_seccion = {}
    distritos = set()
    for r in filas_est:
        if int(r[columnas["DISTRITO"]]) != distrito:
            continue
        s = int(r[columnas["SECCION"]])
        if s not in tipos:
            continue
        l = int(r[columnas["LOCALIDAD"]])
        m = int(r[columnas["MANZANA"]])
        padron = int(r[columnas["PADRON"]] or 0)
        lista = int(r[columnas["LISTA"]] or 0)
        manzanas.append((s, l, m, padron, lista))
        padron_loc[(s, l)] += padron
        lista_loc[(s, l)] += lista
        padron_sec[s] += padron
        lista_sec[s] += lista
        padron_manzana[(s, l, m)] = padron
        manzanas_loc[(s, l)].add(m)
        entidad[s] = int(r[columnas["ENTIDAD"]])
        mpio = int(r[columnas["MUNICIPIO"]])
        anterior = mpio_seccion.setdefault(s, mpio)
        if anterior != mpio:
            raise SystemExit(f"Sección {s} aparece en dos municipios: {anterior} y {mpio}")
        distritos.add(int(r[columnas["DISTRITO"]]))

    # Localidades con electores que no están en CAT_Localidades
    huerfanas = []
    for (s, l), padron in padron_loc.items():
        if (s, l) not in catalogo:
            localidades[s].append(l)
            catalogo[(s, l)] = {"nombre": f"Localidad {l} (sin catálogo)",
                                "tipo": "SIN CATÁLOGO"}
            huerfanas.append((s, l, padron))

    salida.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(salida)
    conn.executescript(ESQUEMA)

    fuentes = [ESTADISTICO, MUNICIPIOS, LOCALIDADES, SECCIONES, REPORTE_2024]
    meta = {
        "fuente_estadistico": str(rutas[ESTADISTICO]),
        "fuente_catalogos": f"{rutas[MUNICIPIOS]} | {rutas[LOCALIDADES]} | {rutas[SECCIONES]}",
        "fuente_2024": str(carpeta / REPORTE_2024),
        "sha256": "; ".join(
            f"{n}={_sha256(carpeta / n)}" for n in fuentes if (carpeta / n).is_file()),
        "encabezados": " | ".join(str(c) for c in encabezado),
        "regla_tope": str(TOPE),
        "distrito": str(distrito),
        "construido": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "criterio": (
            "Sin reporte 2024: total = ceil(padrón de la sección / 750), mínimo una "
            "Básica en la localidad de mayor padrón. Con reporte 2024 vigente: cada "
            "familia B/E recibe ceil(padrón de la familia / 750), la familia con la "
            "localidad de mayor padrón recibe la B1 y las demás se rotulan E1, E2…"
        ),
    }

    # Eventos y secciones sucesoras
    sucesoras = {}
    filas_eventos = []
    for i, (tipo, origen, desde, hasta, detalle) in enumerate(EVENTOS, start=1):
        filas_eventos.append((i, tipo, origen, desde, hasta, detalle))
        if tipo == "INTEGRACIÓN":
            sucesoras[origen] = [desde]
        else:
            sucesoras[origen] = list(range(desde, hasta + 1))
    origen_de = {s: origen for origen, nuevas in sucesoras.items() for s in nuevas}

    # Familias del reporte 2024 por sección
    reporte = defaultdict(list)
    for r in _leer_reporte(carpeta / REPORTE_2024):
        reporte[r["seccion"]].append(r)

    filas_secciones = []
    filas_casillas = []
    filas_localidades = []
    filas_familias = []
    filas_extra = []
    empates = []
    totales = Counter()
    ajustes = []

    for s in sorted(tipos):
        if s not in padron_sec:
            raise SystemExit(f"Sección {s} del catálogo sin manzanas en el estadístico")
        mpio = mpio_seccion[s]
        lista_localidades = sorted(localidades[s])
        pares = [(l, padron_loc[(s, l)]) for l in lista_localidades]
        mayor = max(p for _, p in pares)
        candidatas = [(l, p) for l, p in pares if p == mayor]
        if len(candidatas) > 1:
            candidatas.sort(key=lambda x: (catalogo[(s, x[0])]["tipo"] != "URBANO(A)", x[0]))
            empates.append((s, [(catalogo[(s, l)]["nombre"], p) for l, p in candidatas]))
        cab_localidad, cab_padron = candidatas[0]
        cab_nombre = catalogo[(s, cab_localidad)]["nombre"]
        cab_tipo = catalogo[(s, cab_localidad)]["tipo"]

        observaciones = []
        if len(candidatas) > 1:
            observaciones.append(
                "Empate en el mayor padrón: "
                + ", ".join(f"{catalogo[(s, l)]['nombre']} ({p})" for l, p in candidatas[:3])
                + ". Se eligió la urbana o la de menor clave.")

        familias = []
        filas_reporte = reporte.get(s, [])
        # Una localidad se reparte por manzana solo si dos filas la comparten
        compartidas = {l for l, n in Counter(
            l for r in filas_reporte for l in r["atiende"]).items() if n > 1}
        for r in filas_reporte:
            # Familia 2024: la localidad es la unidad de asignación; el reporte
            # solo detalla manzanas cuando dos filas comparten una localidad.
            elementos = []
            for l in r["atiende"]:
                if l in compartidas and l in r["manzanas"]:
                    elementos += [(l, m) for m in r["manzanas"][l]]
                else:
                    elementos.append((l, None))
            padron = 0
            for l, m in elementos:
                if m is None:
                    padron += sum(padron_manzana[(s, l, x)] for x in manzanas_loc[(s, l)])
                else:
                    padron += padron_manzana[(s, l, m)]
            faltan_loc = [l for l in r["atiende"] if (s, l) not in catalogo]
            faltan_mz = [m for l in r["manzanas"] for m in r["manzanas"][l]
                         if (s, l, m) not in padron_manzana]
            nombres_atiende = _nombres_atiende(r["texto_atiende"])
            nombres_faltan = ", ".join(
                f"{nombres_atiende[l]} ({l})" if l in nombres_atiende else str(l)
                for l in faltan_loc) or "sin localidades identificadas"
            if padron == 0:
                estado = "Descartada"
                nota = ("Sin padrón al corte 2026: localidad(es) "
                        + nombres_faltan
                        + " ausente(s) del catálogo. No se proyecta casilla.")
            elif faltan_loc:
                estado = "Vigente con ajuste"
                nota = ("Localidad(es) del reporte 2024 sin padrón 2026: "
                        + nombres_faltan + ".")
            else:
                estado = "Vigente"
                nota = ""
            if faltan_mz and padron > 0:
                nota = (nota + " " if nota else "") + (
                    f"{len(faltan_mz)} manzana(s) del reporte sin padrón 2026.")
                estado = "Vigente con ajuste"
            familias.append({
                "origen": r["tokens"][0],
                "tokens": r["tokens"],
                "padron": padron,
                "inst_loc": r["instalacion"][0],
                "inst_manzana": r["instalacion"][1],
                "inst_nombre": r["instalacion"][2],
                "atiende": r["atiende"],
                "elementos": elementos,
                "estado": estado,
                "nota": nota,
                "fila": r["fila"],
                "texto_atiende": r["texto_atiende"],
                "texto_manzanas": r["texto_manzanas"],
                "instalacion_texto": "{} {} {}".format(*r["instalacion"]).strip(),
                "casilla_texto": ", ".join(r["tokens"]),
            })

        for f in familias:
            filas_extra.append((
                s, f["fila"], f["casilla_texto"], f["instalacion_texto"],
                f["texto_atiende"], f["texto_manzanas"],
                f["estado"] if f["estado"] != "Descartada" else "Descartada",
                f["nota"]))

        # Familias descartadas (sin padrón 2026) no reciben casillas
        familias_validas = [f for f in familias if f["padron"] > 0]
        for f in familias:
            if f["padron"] == 0:
                observaciones.append(
                    f"Familia {f['origen']} del reporte 2024 ({f['inst_nombre']}) "
                    "queda sin casilla: su localidad no tiene padrón al corte 2026.")

        def aporte(f, l):
            if any(ll == l and m is None for ll, m in f["elementos"]):
                return padron_loc[(s, l)]
            return sum(padron_manzana[(s, l, m)]
                       for ll, m in f["elementos"] if ll == l and m is not None)

        if familias_validas:
            # La familia que contiene la localidad de mayor padrón recibe la B;
            # si dos filas comparten esa localidad, se prefiere la fila B de 2024.
            candidatas_b = [f for f in familias_validas if cab_localidad in f["atiende"]]
            if candidatas_b:
                familia_b = next((f for f in candidatas_b if f["origen"] == "B"),
                                 max(candidatas_b, key=lambda f: aporte(f, cab_localidad)))
            else:
                familia_b = None
            if familia_b is None:
                # La cabecera quedó fuera del reporte: se compone una familia B
                # con la cabecera para no perder la Básica.
                familia_b = {
                    "origen": "B", "tokens": ["B"], "padron": cab_padron,
                    "inst_loc": cab_localidad, "inst_manzana": None,
                    "inst_nombre": cab_nombre, "atiende": [cab_localidad],
                    "elementos": [(cab_localidad, None)],
                    "estado": "Vigente con ajuste",
                    "nota": "La cabecera no figuraba en el reporte 2024.",
                    "fila": None, "texto_atiende": "", "texto_manzanas": "",
                    "instalacion_texto": "", "casilla_texto": "",
                }
                familias_validas.append(familia_b)
                observaciones.append(
                    f"La cabecera {cab_nombre} no figuraba en el reporte 2024: "
                    "se le asigna la Básica.")

            # Localidades sin familia en el reporte: se suman a la B
            cubiertas = {l for f in familias_validas for l in f["atiende"]}
            sobrantes = [l for l in lista_localidades if l not in cubiertas]
            if sobrantes:
                for l in sobrantes:
                    familia_b["atiende"].append(l)
                    familia_b["elementos"].append((l, None))
                    familia_b["padron"] += padron_loc[(s, l)]
                con_padron = [l for l in sobrantes if padron_loc[(s, l)] > 0]
                observaciones.append(
                    "Localidad(es) del corte 2026 sin casilla en el reporte 2024: "
                    + ", ".join(catalogo[(s, l)]["nombre"] for l in sobrantes)
                    + (" (sin padrón)." if not con_padron else " (se suman a la B)."))

            # Manzanas de localidades compartidas que el reporte no detalla:
            # se suman a la B (sus contiguas las atendían en 2024).
            for l in sorted(compartidas):
                elementos_l = [m for f in familias_validas for ll, m in f["elementos"] if ll == l]
                if any(m is None for m in elementos_l):
                    continue
                resto_mz = manzanas_loc[(s, l)] - set(elementos_l)
                for m in sorted(resto_mz):
                    familia_b["elementos"].append((l, m))
                    familia_b["padron"] += padron_manzana[(s, l, m)]
                if resto_mz:
                    observaciones.append(
                        f"{len(resto_mz)} manzana(s) de {catalogo[(s, l)]['nombre']} sin "
                        "detalle en el reporte 2024 se suman a la B.")

            # Punto de instalación de la B: la localidad de mayor padrón
            punto_b = (familia_b["inst_loc"], familia_b["inst_manzana"])
            if familia_b["inst_loc"] != cab_localidad:
                punto_b = (cab_localidad, None)
                observaciones.append(
                    "La B se instala en la localidad de mayor padrón 2026 "
                    f"({cab_nombre}); en 2024 el punto era {familia_b['inst_nombre']}.")

            resto = [f for f in familias_validas if f is not familia_b]
            asignadas = [("B", familia_b, punto_b)] + [
                (f"E{i}", f, (f["inst_loc"], f["inst_manzana"]))
                for i, f in enumerate(resto, start=1)]

            n_casillas = 0
            orden_seccion = 0
            etiquetas = []
            for rotulo, f, (punto_loc, punto_manzana) in asignadas:
                n = max(1, math.ceil(f["padron"] / TOPE))
                if punto_loc is None or (s, punto_loc) not in catalogo:
                    punto_loc = max(f["atiende"], key=lambda l: padron_loc[(s, l)])
                    punto_manzana = None
                    observaciones.append(
                        f"El punto de instalación de la familia {rotulo} no existe en "
                        "2026: se usa su localidad de mayor padrón.")
                punto_nombre = catalogo[(s, punto_loc)]["nombre"]
                nombre_familia = "B" if rotulo == "B" else rotulo
                base = "B1" if rotulo == "B" else rotulo
                for k in range(1, n + 1):
                    if rotulo == "B":
                        etiqueta = "B1" if k == 1 else f"C{k - 1}"
                        tipo = "B" if k == 1 else "C"
                    else:
                        etiqueta = rotulo if k == 1 else f"{rotulo}C{k - 1}"
                        tipo = "E" if k == 1 else "EC"
                    orden_seccion += 1
                    filas_casillas.append((
                        f"{s:04d}-{etiqueta}", s, mpio, nombres_mpio.get(mpio, str(mpio)),
                        etiqueta, tipo, nombre_familia, k, orden_seccion,
                        punto_loc, punto_nombre, punto_manzana,
                        f["padron"], padron_loc[(s, punto_loc)],
                    ))
                etiquetas.append(base if n == 1 else f"{base}…{etiqueta}")
                n_casillas += n
                filas_familias.append((
                    s, nombre_familia, f["origen"], f["padron"], n,
                    punto_loc, punto_nombre, punto_manzana,
                    " ".join(str(l) for l in f["atiende"]),
                    " | ".join(
                        catalogo[(s, l)]["nombre"] if (s, l) in catalogo
                        else f"Localidad {l} (no vigente)" for l in f["atiende"]),
                    f["estado"],
                    (f["nota"] + " " if f["nota"] else "")
                    + ("Punto de instalación ajustado a la cabecera 2026."
                       if f is familia_b and punto_b[0] == cab_localidad
                       and familia_b["inst_loc"] != cab_localidad else ""),
                ))
            fuente = "Reporte 2024"
            # contiguas de familias E cuentan como extraordinarias (convención del reporte)
            n_extra = sum(
                max(1, math.ceil(f["padron"] / TOPE)) for _, f, _ in asignadas[1:])
            n_contiguas = sum(
                1 for x in filas_casillas
                if x[1] == s and x[5] == "C")
            n_familias = len(asignadas)
            observacion = " ".join(observaciones)
            if any(f["estado"] != "Vigente" for f in familias):
                observacion = (observacion + " " if observacion else "") + (
                    "Cartografía 2024 con ajustes: ver pestaña Extraordinarias.")
        else:
            n = max(1, math.ceil(padron_sec[s] / TOPE))
            n_casillas = n
            n_extra = 0
            n_contiguas = n - 1
            n_familias = 1
            fuente = "Regla 2026"
            for k in range(1, n + 1):
                etiqueta = "B1" if k == 1 else f"C{k - 1}"
                tipo = "B" if k == 1 else "C"
                filas_casillas.append((
                    f"{s:04d}-{etiqueta}", s, mpio, nombres_mpio.get(mpio, str(mpio)),
                    etiqueta, tipo, "B", k, k,
                    cab_localidad, cab_nombre, None,
                    padron_sec[s], cab_padron,
                ))
            filas_familias.append((
                s, "B", "Regla 2026", padron_sec[s], n,
                cab_localidad, cab_nombre, None,
                " ".join(str(l) for l in lista_localidades),
                " | ".join(catalogo[(s, l)]["nombre"] for l in lista_localidades),
                "Regla 2026", "",
            ))
            observacion = " ".join(observaciones)

        filas_secciones.append((
            s, entidad[s], distrito, mpio, nombres_mpio.get(mpio, str(mpio)), tipos[s],
            padron_sec[s], lista_sec[s], len(lista_localidades),
            cab_localidad, cab_nombre, cab_tipo, cab_padron,
            n_casillas, 1, n_contiguas, n_extra, n_familias, fuente,
            origen_de.get(s), observacion,
        ))

        for l in lista_localidades:
            filas_localidades.append((
                s, mpio, l, catalogo[(s, l)]["nombre"], catalogo[(s, l)]["tipo"],
                padron_loc[(s, l)], lista_loc[(s, l)], len(manzanas_loc[(s, l)]),
                int(l == cab_localidad),
            ))

        totales[tipos[s]] += n_casillas
        totales["secciones"] += 1
        totales["padron"] += padron_sec[s]

    # Secciones del reporte que ya no existen en 2026
    for s in sorted(reporte):
        if s in tipos:
            continue
        motivo = ("Sección reseccionada" if s in sucesoras
                  else "Sección sin equivalentes en 2026")
        for r in reporte[s]:
            filas_extra.append((
                s, r["fila"], ", ".join(r["tokens"]),
                "{} {} {}".format(*r["instalacion"]).strip(),
                r["texto_atiende"], r["texto_manzanas"], motivo,
                "La sección no figura en el catálogo 2026."))

    conn.executemany("INSERT INTO meta VALUES (?, ?)", meta.items())
    columnas_secciones = (
        "seccion, entidad, distrito, municipio, nombre_municipio, tipo, padron_seccion, "
        "lista_seccion, n_localidades, cabecera_localidad, cabecera_nombre, cabecera_tipo, "
        "cabecera_padron, n_casillas, n_basicas, n_contiguas, n_extraordinarias, "
        "n_familias, fuente, origen, observacion")
    conn.executemany(
        f"INSERT INTO secciones ({columnas_secciones}) VALUES (" + ",".join("?" * 21) + ")",
        filas_secciones)
    conn.executemany(
        "INSERT INTO casillas VALUES (" + ",".join("?" * 14) + ")", filas_casillas)
    conn.executemany(
        "INSERT INTO familias VALUES (" + ",".join("?" * 12) + ")", filas_familias)
    conn.executemany(
        "INSERT INTO extraordinarias VALUES (" + ",".join("?" * 8) + ")", filas_extra)
    conn.executemany(
        "INSERT INTO localidades VALUES (" + ",".join("?" * 9) + ")", filas_localidades)
    conn.executemany("INSERT INTO manzanas VALUES (?,?,?,?,?)", manzanas)
    conn.executemany("INSERT INTO eventos VALUES (?,?,?,?,?,?)", filas_eventos)
    conn.executemany("INSERT INTO sucesoras VALUES (?,?)",
                     [(o, s) for o, nuevas in sucesoras.items() for s in nuevas])

    antecedentes = _antecedentes(carpeta / REPORTE_2024, set(sucesoras))
    conn.executemany("INSERT INTO antecedente_2024 VALUES (?,?,?,?,?)", antecedentes)
    conn.commit()

    resumen = {
        "secciones": len(filas_secciones),
        "padron": sum(padron_sec.values()),
        "casillas": len(filas_casillas),
        "basicas": sum(1 for f in filas_casillas if f[5] == "B"),
        "contiguas": sum(1 for f in filas_casillas if f[5] == "C"),
        "extraordinarias": sum(1 for f in filas_casillas if f[5] in ("E", "EC")),
        "por_tipo": {k: v for k, v in totales.items()
                     if k in ("URBANO(A)", "MIXTO(A)", "RURAL")},
        "empates": empates,
        "huerfanas": huerfanas,
        "localidades": len(filas_localidades),
        "manzanas": len(manzanas),
        "antecedentes": len(antecedentes),
        "con_reporte": int((conn.execute(
            "SELECT COUNT(*) FROM secciones WHERE fuente='Reporte 2024'").fetchone()[0])),
        "familias_e": int(conn.execute(
            "SELECT COUNT(*) FROM familias WHERE familia LIKE 'E%'").fetchone()[0]),
        "extra_descartadas": int(conn.execute(
            "SELECT COUNT(*) FROM extraordinarias WHERE estado='Descartada'").fetchone()[0]),
    }

    # Verificaciones
    assert resumen["basicas"] == resumen["secciones"], "Debe haber una Básica por sección"
    assert conn.execute(
        "SELECT COUNT(*) FROM (SELECT seccion, COUNT(*) c FROM casillas "
        "WHERE tipo_casilla='B' GROUP BY seccion HAVING c<>1)").fetchone()[0] == 0
    assert conn.execute("SELECT SUM(padron) FROM manzanas").fetchone()[0] == resumen["padron"]
    for s, padron, suma in conn.execute(
        "SELECT s.seccion, s.padron_seccion, SUM(l.padron) FROM secciones s "
        "JOIN localidades l USING (seccion) GROUP BY s.seccion"
    ):
        assert padron == suma, f"Sección {s}: padrón {padron} != suma localidades {suma}"
    assert conn.execute(
        "SELECT COUNT(*) FROM secciones WHERE cabecera_padron < 1").fetchone()[0] == 0
    for s, padron, suma in conn.execute(
        "SELECT s.seccion, s.padron_seccion, SUM(f.padron) FROM secciones s "
        "JOIN familias f USING (seccion) GROUP BY s.seccion"
    ):
        assert padron == suma, f"Sección {s}: familias {suma} != padrón {padron}"
    for s, familia, padron, n in conn.execute(
            "SELECT seccion, familia, padron, n_casillas FROM familias"):
        assert n == max(1, math.ceil(padron / TOPE)), (
            f"Sección {s} familia {familia}: {n} casillas para padrón {padron}")
    assert conn.execute(
        "SELECT COUNT(*) FROM familias WHERE padron <= 0").fetchone()[0] == 0

    ejemplos = [2624, 2625, 2626, 2627, 2628, 781, 1315, 126, 147, 220, 1366, 2137, 2323]
    resumen["ejemplos"] = {
        s: conn.execute(
            "SELECT padron_seccion, n_casillas, n_extraordinarias, cabecera_nombre, "
            "fuente FROM secciones WHERE seccion=?", (s,)).fetchone()
        for s in ejemplos
    }
    conn.close()
    return resumen


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Construye casillas.db")
    ap.add_argument("--carpeta", type=Path, default=CARPETA_DEFECTO)
    ap.add_argument("--salida", type=Path, default=Path(__file__).with_name("casillas.db"))
    ap.add_argument("--distrito", type=int, default=3)
    args = ap.parse_args()

    r = construir(args.carpeta, args.salida, args.distrito)
    print(f"Base: {args.salida} ({args.salida.stat().st_size/1024:.0f} KB)")
    print(f"Secciones {r['secciones']} · padrón {r['padron']:,} · "
          f"casillas {r['casillas']} (B {r['basicas']} + C {r['contiguas']} + "
          f"E {r['extraordinarias']})")
    print(f"Por tipo: {r['por_tipo']}")
    print(f"Localidades {r['localidades']:,} · manzanas {r['manzanas']:,} · "
          f"antecedentes 2024 {r['antecedentes']}")
    print(f"Secciones con reporte 2024: {r['con_reporte']} · familias E: {r['familias_e']} · "
          f"filas descartadas: {r['extra_descartadas']}")
    print(f"Empates de padrón: {len(r['empates'])} {r['empates']}")
    print(f"Localidades sin catálogo: {r['huerfanas']}")
    for s, (padron, n, ne, cab, fuente) in sorted(r["ejemplos"].items()):
        razon = padron / TOPE
        print(f"  Sección {s}: {padron:,} / {TOPE} = {razon:.2f} -> {n} casillas "
              f"(E {ne}) | cabecera {cab} | {fuente}")


if __name__ == "__main__":
    main()
