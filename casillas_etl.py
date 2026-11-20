"""Construye casillas.db: proyección de casillas por sección (distrito 03, Oaxaca).

Reglas (definidas por el usuario, 2026-11-19):
  - Toda sección recibe una casilla Básica (B1).
  - La cabecera de sección —donde se instala la B1— es la localidad con el
    PADRÓN ELECTORAL MÁS ALTO de la sección, sea urbana o rural.
    Desempate: primero la localidad URBANO(A); después la de menor clave.
  - Total de casillas = max(1, ceil(padrón completo de la sección / 750)).
    La Básica más las Contiguas C1, C2, …, todas en la cabecera.

Fuentes (carpeta CORTES CASILLA):
  1_Estadistico_pdln_edmslm_dtoloc_30092026.xlsx · hoja Corte utilizado (manzana)
  2.-BD03_Catálogo Mpios.xlsx · hoja Cat_Mpios
  3.-BD03_Catálogo de Localidades.xlsx · hoja 1 (CAT_Localidades)
  4.-Oaxaca_03_Catálogo de Secciones.xlsx · hoja 1
  seccionesConCasillasExtraordinarias 2024.xlsx · antecedentes del reseccionamiento

Eventos de la conformación 2026 (informados por el usuario, 2026-11-19):
  - Reseccionamiento: 148 → 2624, 2625, 2626, 2627, 2628
  - Reseccionamiento: 2428 → 2605 … 2615 (11 secciones)
  - Integración: 2562 → 2561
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
    origen             INTEGER,
    observacion        TEXT
);

CREATE TABLE casillas (
    clave            TEXT PRIMARY KEY,
    seccion          INTEGER NOT NULL REFERENCES secciones(seccion),
    municipio        INTEGER,
    nombre_municipio TEXT,
    tipo_casilla     TEXT NOT NULL,
    orden            INTEGER NOT NULL,
    localidad        INTEGER,
    nombre_localidad TEXT,
    padron_cabecera  INTEGER
);
CREATE INDEX idx_casillas_seccion ON casillas(seccion);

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


def _antecedentes(ruta: Path, secciones: set[int]) -> list[tuple]:
    filas = []
    if not ruta.is_file():
        return filas
    libro = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    try:
        hoja = libro[libro.sheetnames[0]]
        for r in hoja.iter_rows(values_only=True):
            if r[0] is None:
                continue
            try:
                s = int(str(r[0]).strip())
            except ValueError:
                continue
            if s not in secciones:
                continue
            filas.append((s, str(r[1] or "").strip(), str(r[2] or "").strip(),
                          str(r[3] or "").strip(), str(r[4] or "").strip()))
    finally:
        libro.close()
    return filas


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
            "Total = ceil(padrón completo de la sección / 750), mínimo una Básica. "
            "Cabecera = localidad con el mayor padrón electoral de la sección "
            "(desempate: urbana, luego menor clave). B1 y contiguas se instalan en la cabecera."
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

    filas_secciones = []
    filas_casillas = []
    filas_localidades = []
    empates = []
    totales = Counter()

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

        n = max(1, math.ceil(padron_sec[s] / TOPE))
        observacion = ""
        if len(candidatas) > 1:
            observacion = ("Empate en el mayor padrón: "
                           + ", ".join(f"{catalogo[(s, l)]['nombre']} ({p})"
                                       for l, p in candidatas[:3])
                           + ". Se eligió la urbana o la de menor clave.")

        filas_secciones.append((
            s, entidad[s], distrito, mpio, nombres_mpio.get(mpio, str(mpio)), tipos[s],
            padron_sec[s], lista_sec[s], len(lista_localidades),
            cab_localidad, cab_nombre, cab_tipo, cab_padron,
            n, 1, n - 1, origen_de.get(s), observacion,
        ))

        for k in range(1, n + 1):
            nombre_casilla = "B" if k == 1 else f"C{k - 1}"
            filas_casillas.append((
                f"{s:04d}-{nombre_casilla}", s, mpio,
                nombres_mpio.get(mpio, str(mpio)),
                "B" if k == 1 else "C", k, cab_localidad, cab_nombre, cab_padron,
            ))

        for l in lista_localidades:
            filas_localidades.append((
                s, mpio, l, catalogo[(s, l)]["nombre"], catalogo[(s, l)]["tipo"],
                padron_loc[(s, l)], lista_loc[(s, l)], loc_manzanas(manzanas, s, l),
                int(l == cab_localidad),
            ))

        totales[tipos[s]] += n
        totales["secciones"] += 1
        totales["padron"] += padron_sec[s]

    conn.executemany("INSERT INTO meta VALUES (?, ?)", meta.items())
    conn.executemany("INSERT INTO secciones VALUES (" + ",".join("?" * 18) + ")",
                     filas_secciones)
    conn.executemany("INSERT INTO casillas VALUES (" + ",".join("?" * 9) + ")",
                     filas_casillas)
    conn.executemany("INSERT INTO localidades VALUES (" + ",".join("?" * 9) + ")",
                     filas_localidades)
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
        "basicas": sum(1 for f in filas_casillas if f[4] == "B"),
        "contiguas": sum(1 for f in filas_casillas if f[4] == "C"),
        "por_tipo": {k: v for k, v in totales.items()
                     if k in ("URBANO(A)", "MIXTO(A)", "RURAL")},
        "empates": empates,
        "huerfanas": huerfanas,
        "localidades": len(filas_localidades),
        "manzanas": len(manzanas),
        "antecedentes": len(antecedentes),
    }

    # Verificaciones
    assert resumen["basicas"] == resumen["secciones"], "Debe haber una Básica por sección"
    assert conn.execute("SELECT SUM(padron) FROM manzanas").fetchone()[0] == resumen["padron"]
    for s, padron, suma in conn.execute(
        "SELECT s.seccion, s.padron_seccion, SUM(l.padron) FROM secciones s "
        "JOIN localidades l USING (seccion) GROUP BY s.seccion"
    ):
        assert padron == suma, f"Sección {s}: padrón {padron} != suma localidades {suma}"
    assert conn.execute(
        "SELECT COUNT(*) FROM secciones WHERE cabecera_padron < 1").fetchone()[0] == 0

    ejemplos = [2624, 2625, 2626, 2627, 2628, 781, 1315]
    resumen["ejemplos"] = {
        s: conn.execute(
            "SELECT padron_seccion, n_casillas, cabecera_nombre, cabecera_padron "
            "FROM secciones WHERE seccion=?", (s,)).fetchone()
        for s in ejemplos
    }
    conn.close()
    return resumen


def loc_manzanas(manzanas, s, l):
    return sum(1 for m in manzanas if m[0] == s and m[1] == l)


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
          f"casillas {r['casillas']} (B {r['basicas']} + C {r['contiguas']})")
    print(f"Por tipo: {r['por_tipo']}")
    print(f"Localidades {r['localidades']:,} · manzanas {r['manzanas']:,} · "
          f"antecedentes 2024 {r['antecedentes']}")
    print(f"Empates de padrón: {len(r['empates'])} {r['empates']}")
    print(f"Localidades sin catálogo: {r['huerfanas']}")
    for s, (padron, n, cab, p_cab) in sorted(r["ejemplos"].items()):
        razon = padron / TOPE
        print(f"  Sección {s}: {padron:,} / {TOPE} = {razon:.2f} -> {n} casillas | "
              f"cabecera {cab} ({p_cab:,})")


if __name__ == "__main__":
    main()
