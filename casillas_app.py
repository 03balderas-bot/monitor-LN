"""Proyección de casillas 2026-2027 · Distrito 03, Oaxaca.

Lee casillas.db (generado por casillas_etl.py) y presenta la asignación de
casillas Básicas, Contiguas y Extraordinarias por sección:

  - Toda sección recibe una Básica (B1).
  - La cabecera es la localidad con el mayor padrón electoral de la sección.
  - Sin reporte 2024: total = ceil(padrón de la sección / 750); B1 + C1, C2, …
  - Con reporte 2024 vigente: cada familia B/E del reporte recibe
    ceil(padrón de la familia / 750); la familia con la localidad de mayor
    padrón recibe la B y las demás se rotulan E1, E2, …
"""
from __future__ import annotations

import io
import re
import sqlite3
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

DB = Path(__file__).with_name("casillas.db")
TOPE = 750

st.set_page_config(page_title="Proyección de casillas · D03 Oaxaca",
                   page_icon="🗳️", layout="wide")

st.markdown("""
<style>
  .block-container { padding-top: 1.6rem; }
  [data-testid="stMetric"] {
      background: #ffffff;
      border: 1px solid #e5e7eb;
      border-radius: 12px;
      padding: 14px 16px 10px 16px;
      box-shadow: 0 1px 2px rgba(16, 24, 40, .04);
  }
  [data-testid="stMetricLabel"] p { font-size: .82rem; color: #475467; }
  [data-testid="stMetricValue"] { font-size: 1.55rem; color: #101828; }
  .cabecera {
      background: linear-gradient(90deg, #7f1d1d 0%, #b91c1c 55%, #dc2626 100%);
      color: white; border-radius: 14px; padding: 20px 26px; margin-bottom: 6px;
  }
  .cabecera h1 { font-size: 1.35rem; margin: 0 0 4px 0; color: white; }
  .cabecera p { margin: 0; opacity: .9; font-size: .85rem; }
  .formula {
      background: #fef2f2; border-left: 4px solid #b91c1c; border-radius: 8px;
      padding: 12px 16px; font-size: .95rem; color: #7f1d1d;
  }
</style>
""", unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def cargar(ruta: str):
    conn = sqlite3.connect(ruta)
    secciones = pd.read_sql_query("SELECT * FROM secciones ORDER BY seccion", conn)
    casillas = pd.read_sql_query("SELECT * FROM casillas ORDER BY seccion, orden", conn)
    localidades = pd.read_sql_query(
        "SELECT * FROM localidades ORDER BY seccion, padron DESC", conn)
    eventos = pd.read_sql_query("SELECT * FROM eventos ORDER BY id", conn)
    sucesoras = pd.read_sql_query("SELECT * FROM sucesoras ORDER BY origen, seccion", conn)
    antecedentes = pd.read_sql_query("SELECT * FROM antecedente_2024", conn)
    familias = pd.read_sql_query("SELECT * FROM familias ORDER BY seccion, familia", conn)
    extraordinarias = pd.read_sql_query(
        "SELECT * FROM extraordinarias ORDER BY seccion, fila", conn)
    meta = dict(conn.execute("SELECT clave, valor FROM meta").fetchall())
    conn.close()
    return (secciones, casillas, localidades, eventos, sucesoras, antecedentes,
            familias, extraordinarias, meta)


@st.cache_data(show_spinner=False)
def construir_excel(datos: dict[str, pd.DataFrame]) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as escritor:
        for hoja, tabla in datos.items():
            tabla.to_excel(escritor, sheet_name=hoja[:31], index=False)
    return buffer.getvalue()


def miles(n) -> str:
    return f"{int(n):,}"


def localidades_de(texto: str) -> set[str]:
    return {re.sub(r"^\s*\d+\)\s*", "", x).strip().upper()
            for x in (texto or "").split("\n") if x.strip()}


if not DB.is_file():
    st.error("No existe casillas.db. Ejecuta `python casillas_etl.py` para generarla.")
    st.stop()

(secciones, casillas, localidades, eventos, sucesoras, antecedentes,
 familias, extraordinarias, meta) = cargar(str(DB))

TIPOS = ["URBANO(A)", "MIXTO(A)", "RURAL"]
ETIQUETA = {"URBANO(A)": "Urbana", "MIXTO(A)": "Mixta", "RURAL": "Rural"}
TIPO_CASILLA = {"B": "Básica", "C": "Contigua", "E": "Extraordinaria",
                "EC": "Contigua de extraordinaria"}
GRUPOS_CASILLA = {"B": {"B"}, "E": {"E", "EC"}, "C": {"C"}}
ETIQUETA_CASILLA = {"B": "Básica (B) · una por sección",
                    "E": "Extraordinaria (E) · incluye sus contiguas",
                    "C": "Contigua (C)"}

st.markdown("""
<div class="cabecera">
  <h1>Proyección de casillas 2026-2027</h1>
  <p>Distrito electoral 03 · Oaxaca · padrón por manzana al 30 de septiembre de 2026 ·
  cabecera en la localidad de mayor padrón · familias B/E del reporte 2024</p>
</div>
""", unsafe_allow_html=True)

# ---------------- Filtros ----------------
with st.sidebar:
    st.markdown("### Filtros")
    en_tipo = st.multiselect("Tipo de sección", TIPOS, default=TIPOS,
                             format_func=lambda t: ETIQUETA[t])
    en_casilla = st.multiselect(
        "Tipo de casilla", list(GRUPOS_CASILLA), default=list(GRUPOS_CASILLA),
        format_func=lambda t: ETIQUETA_CASILLA[t])
    municipios = sorted(secciones["nombre_municipio"].unique())
    en_municipio = st.multiselect("Municipio", municipios, default=[],
                                  placeholder="Todos los municipios")
    texto = st.text_input("Sección", placeholder="Ej. 2624, 2627, 781")
    tipos_casilla = (set().union(*(GRUPOS_CASILLA[t] for t in en_casilla))
                     if en_casilla else set())
    conteo_tipo = casillas[casillas["tipo_casilla"].isin(tipos_casilla)] \
        .groupby("seccion").size()
    max_casillas = max(1, int(conteo_tipo.max()) if len(conteo_tipo) else 1)
    if max_casillas > 1:
        rango = st.slider("Casillas por sección", 1, max_casillas, (1, max_casillas))
    else:
        rango = (1, 1)
        st.caption("Cada sección tiene una sola casilla del tipo seleccionado.")

    opciones_origen = {"Todas las secciones": None}
    for _, evento in eventos.iterrows():
        if evento["tipo"] == "RESECCIONAMIENTO":
            opciones_origen[f"Nuevas por reseccionamiento de la {evento['origen']}"] = \
                int(evento["origen"])
        else:
            opciones_origen[f"Sección que recibió a la {evento['origen']}"] = \
                int(evento["origen"])
    origen = opciones_origen[st.selectbox("Origen", list(opciones_origen))]
    st.divider()
    st.caption("El filtro de tipo de casilla restringe las secciones a las que tienen "
               "ese tipo y ajusta KPIs, tablas y descargas; Extraordinaria incluye sus "
               "contiguas (EC).")
    st.caption("Sin reporte 2024, el total divide el padrón de la sección entre "
               f"{TOPE}. Con reporte vigente, cada familia B/E se calcula por separado "
               "y la B1 va a la familia con la localidad de mayor padrón.")

busqueda = {t.strip().lstrip("0") for t in texto.replace(";", ",").split(",") if t.strip()}
filtro = (
    secciones["tipo"].isin(en_tipo)
    & secciones["seccion"].isin(conteo_tipo.index)
    & secciones["seccion"].map(conteo_tipo).fillna(0).between(rango[0], rango[1])
)
if en_municipio:
    filtro &= secciones["nombre_municipio"].isin(en_municipio)
if busqueda:
    filtro &= secciones["seccion"].astype(str).isin(busqueda)
if origen is not None:
    filtro &= secciones["origen"] == origen

vista = secciones[filtro].copy()
vista_casillas = casillas[
    casillas["seccion"].isin(vista["seccion"])
    & casillas["tipo_casilla"].isin(tipos_casilla)]
vista_localidades = localidades[localidades["seccion"].isin(vista["seccion"])]

if vista.empty:
    if not en_casilla:
        st.warning("Selecciona al menos un tipo de casilla.")
    else:
        st.warning("Ninguna sección cumple los filtros seleccionados.")
    st.stop()


def _casillas_por_tipo(simbolos: set[str]) -> pd.Series:
    serie = (vista_casillas[vista_casillas["tipo_casilla"].isin(simbolos)]
             .groupby("seccion").size())
    return vista["seccion"].map(serie).fillna(0).astype(int).to_numpy()


vista["n_basicas"] = _casillas_por_tipo(GRUPOS_CASILLA["B"])
vista["n_extraordinarias"] = _casillas_por_tipo(GRUPOS_CASILLA["E"])
vista["n_contiguas"] = _casillas_por_tipo(GRUPOS_CASILLA["C"])
vista["n_casillas"] = vista[["n_basicas", "n_extraordinarias", "n_contiguas"]].sum(axis=1)
vista["n_familias"] = (vista["seccion"]
                       .map(vista_casillas.groupby("seccion")["familia"].nunique())
                       .fillna(0).astype(int))
parcial = len(en_casilla) < len(GRUPOS_CASILLA)

# ---------------- Indicadores ----------------
total_b = int(vista["n_basicas"].sum())
total_c = int(vista["n_contiguas"].sum())
total_e = int(vista["n_extraordinarias"].sum())
columnas = st.columns(6)
columnas[0].metric("Secciones", miles(len(vista)))
columnas[1].metric("Padrón de las secciones" if parcial else "Padrón",
                   miles(vista["padron_seccion"].sum()))
columnas[2].metric("Casillas", miles(total_b + total_c + total_e))
columnas[3].metric("Básicas (B)", miles(total_b))
columnas[4].metric("Extraordinarias (E)", miles(total_e))
columnas[5].metric("Contiguas (C)", miles(total_c))

tab_resumen, tab_secciones, tab_ficha, tab_casillas, tab_extra, tab_localidades, \
    tab_eventos, tab_obs, tab_fuente = st.tabs([
        "📊 Resumen", "📋 Sección por sección", "🔍 Ficha de sección", "🗳️ Casillas",
        "📌 Extraordinarias", "🏘️ Localidades", "🔀 Reseccionamiento",
        "⚠️ Observaciones", "ℹ️ Fuente y método",
    ])

# ---------------- Resumen ----------------
with tab_resumen:
    por_tipo = (
        vista.groupby("tipo")
        .agg(Secciones=("seccion", "count"), Padrón=("padron_seccion", "sum"),
             B=("n_basicas", "sum"), E=("n_extraordinarias", "sum"),
             C=("n_contiguas", "sum"))
        .reindex(TIPOS).dropna(how="all")
    )
    por_tipo["Total"] = por_tipo["B"] + por_tipo["E"] + por_tipo["C"]
    por_tipo.index = [ETIQUETA[t] for t in por_tipo.index]
    por_tipo = por_tipo.reset_index().rename(columns={"index": "Tipo"})

    izquierda, derecha = st.columns([1.05, 1], gap="large")
    with izquierda:
        st.subheader("Por tipo de sección")
        st.dataframe(
            por_tipo, hide_index=True, width="stretch",
            column_config={
                "Secciones": st.column_config.NumberColumn(format="%d"),
                "Padrón": st.column_config.NumberColumn(format="%d"),
                "B": st.column_config.NumberColumn("Básicas", format="%d"),
                "E": st.column_config.NumberColumn("Extraordinarias", format="%d"),
                "C": st.column_config.NumberColumn("Contiguas", format="%d"),
                "Total": st.column_config.NumberColumn("Casillas", format="%d"),
            },
        )
        st.caption("Cifras del tipo de casilla seleccionado. Sin filtro: una Básica por "
                   "sección, Extraordinarias de las familias E vigentes del reporte "
                   f"2024 y Contiguas por ⌈padrón de cada familia / {TOPE}⌉ − 1.")

    distribucion = (
        vista["n_casillas"].value_counts().sort_index()
        .rename_axis("Casillas").reset_index(name="Secciones")
    )
    with derecha:
        st.subheader("Secciones según casillas que reciben")
        titulo_eje = ("Casillas en la sección" if not parcial
                      else "Casillas del tipo seleccionado")
        barras = alt.Chart(distribucion).mark_bar(
            color="#b91c1c", cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
            x=alt.X("Casillas:O", title=titulo_eje),
            y=alt.Y("Secciones:Q", title="Secciones"),
            tooltip=["Casillas", "Secciones"],
        ).properties(height=260)
        st.altair_chart(barras, width="stretch")

    st.subheader("Casillas por municipio")
    top = st.slider("Mostrar municipios con más casillas", 5, 30, 15, 5)
    por_municipio = (
        vista.groupby(["nombre_municipio", "tipo"])
        .agg(Casillas=("n_casillas", "sum"), Secciones=("seccion", "count"))
        .reset_index()
    )
    seleccionados = (
        por_municipio.groupby("nombre_municipio")["Casillas"].sum()
        .nlargest(top).index
    )
    por_municipio = por_municipio[por_municipio["nombre_municipio"].isin(seleccionados)]
    orden = (por_municipio.groupby("nombre_municipio")["Casillas"].sum()
             .sort_values(ascending=False).index.tolist())
    grafica = alt.Chart(por_municipio).mark_bar(cornerRadiusEnd=3).encode(
        y=alt.Y("nombre_municipio:N", sort=orden, title=None,
                axis=alt.Axis(labelLimit=230)),
        x=alt.X("Casillas:Q", title="Casillas"),
        color=alt.Color("tipo:N", title="Tipo", sort=TIPOS,
                        scale=alt.Scale(domain=TIPOS,
                                        range=["#b91c1c", "#f59e0b", "#0e7490"])),
        tooltip=[alt.Tooltip("nombre_municipio:N", title="Municipio"),
                 alt.Tooltip("tipo:N", title="Tipo"),
                 alt.Tooltip("Secciones:Q", title="Secciones"),
                 alt.Tooltip("Casillas:Q", title="Casillas")],
    ).properties(height=max(300, 26 * len(orden)))
    st.altair_chart(grafica, width="stretch")

# ---------------- Sección por sección ----------------
with tab_secciones:
    tabla = vista.rename(columns={
        "seccion": "Sección", "tipo": "Tipo", "nombre_municipio": "Municipio",
        "cabecera_nombre": "Cabecera", "cabecera_tipo": "Tipo cabecera",
        "cabecera_padron": "Padrón cabecera", "padron_seccion": "Padrón sección",
        "n_familias": "Familias", "n_basicas": "B", "n_extraordinarias": "E",
        "n_contiguas": "C", "n_casillas": "Total", "fuente": "Fuente",
        "n_localidades": "Localidades", "origen": "Origen", "observacion": "Observación",
    })
    tabla["Tipo"] = tabla["Tipo"].map(ETIQUETA)
    columnas_tabla = ["Sección", "Tipo", "Municipio", "Cabecera", "Tipo cabecera",
                      "Padrón cabecera", "Padrón sección", "Localidades", "Familias",
                      "B", "E", "C", "Total", "Fuente", "Origen", "Observación"]
    st.dataframe(
        tabla[columnas_tabla], hide_index=True, height=560, width="stretch",
        column_config={
            "Padrón cabecera": st.column_config.NumberColumn(format="%d"),
            "Padrón sección": st.column_config.NumberColumn(format="%d"),
            "Total": st.column_config.NumberColumn(format="%d"),
            "Origen": st.column_config.NumberColumn(
                "Origen", format="%d", help="Sección de 2024 que dio origen"),
            "Fuente": st.column_config.TextColumn(
                width="small",
                help="Regla 2026 o familias B/E del reporte 2024"),
            "Observación": st.column_config.TextColumn(width="large"),
        },
    )
    st.caption(f"{len(tabla)} secciones · {miles(total_b + total_c + total_e)} casillas "
               f"(B {miles(total_b)} · E {miles(total_e)} · C {miles(total_c)}) · "
               f"padrón {miles(vista['padron_seccion'].sum())}")

# ---------------- Ficha de sección ----------------
with tab_ficha:
    st.subheader("Auditoría de una sección")
    if parcial:
        st.info("Filtro de tipo de casilla activo: solo se listan las secciones que "
                "tienen el tipo elegido; la ficha muestra la sección completa para "
                "auditoría. Para ver solo ese tipo, usa la pestaña Casillas.")
    elegible = vista.sort_values("seccion")
    etiquetas = {
        f"{r.seccion} · {r.nombre_municipio} · {ETIQUETA[r.tipo]}": int(r.seccion)
        for r in elegible.itertuples()
    }
    elegida = etiquetas[st.selectbox("Sección", list(etiquetas))]
    fila = secciones[secciones["seccion"] == elegida].iloc[0]
    propias = casillas[casillas["seccion"] == elegida].copy()
    propias["Tipo"] = propias["tipo_casilla"].map(TIPO_CASILLA)
    fams = familias[familias["seccion"] == elegida].copy()
    fams["_orden"] = fams["familia"].map(
        lambda f: 0 if f == "B" else int(f[1:]))
    fams = fams.sort_values("_orden")
    detalle_casillas = ", ".join(propias.sort_values("orden_seccion")["etiqueta"])

    tarjetas = st.columns(4)
    tarjetas[0].metric("Padrón de la sección", miles(fila["padron_seccion"]))
    tarjetas[1].metric("Casillas", miles(fila["n_casillas"]))
    tarjetas[2].metric("Cabecera", fila["cabecera_nombre"])
    tarjetas[3].metric("Padrón de la cabecera", miles(fila["cabecera_padron"]))

    if fila["fuente"] == "Reporte 2024":
        lineas = []
        for f in fams.itertuples():
            razon = f.padron / TOPE
            punto = f.instalacion_nombre
            if pd.notna(f.instalacion_manzana):
                punto += f", manzana {int(f.instalacion_manzana):04d}"
            lineas.append(
                f"<b>{f.familia}</b> (origen 2024: {f.origen_2024}) · "
                f"{miles(f.padron)} ÷ {TOPE} = {razon:.2f} → "
                f"<b>{f.n_casillas} casilla(s)</b> en {punto}.")
        st.markdown(
            '<div class="formula">Familias del reporte 2024 con cartografía vigente:<br>'
            + "<br>".join(lineas)
            + f"<br>Total de la sección: <b>{fila['n_casillas']} casillas</b> "
            f"({detalle_casillas}).</div>",
            unsafe_allow_html=True,
        )
    else:
        razon = fila["padron_seccion"] / TOPE
        st.markdown(
            f'<div class="formula">{miles(fila["padron_seccion"])} ÷ {TOPE} = '
            f'{razon:.2f} → <b>{fila["n_casillas"]} casillas</b> ({detalle_casillas}), '
            f'instaladas en <b>{fila["cabecera_nombre"]}</b>.</div>',
            unsafe_allow_html=True,
        )
    if pd.notna(fila["origen"]):
        st.info(f"Esta sección proviene del {fila['origen']} (conformación 2026) y se "
                "calcula con la regla 2026.")
    if fila["observacion"]:
        st.warning(fila["observacion"])

    if fila["fuente"] == "Reporte 2024":
        st.markdown("**Familias de casillas**")
        fam_tabla = fams.rename(columns={
            "familia": "Familia", "origen_2024": "Origen 2024", "padron": "Padrón",
            "n_casillas": "Casillas", "instalacion_nombre": "Instalación",
            "instalacion_manzana": "Manzana", "atiende_nombres": "Localidades que atiende",
            "estado": "Vigencia", "nota": "Nota",
        })
        st.dataframe(
            fam_tabla[["Familia", "Origen 2024", "Padrón", "Casillas", "Instalación",
                       "Manzana", "Localidades que atiende", "Vigencia", "Nota"]],
            hide_index=True, width="stretch",
            column_config={
                "Padrón": st.column_config.NumberColumn(format="%d"),
                "Manzana": st.column_config.NumberColumn(format="%04d"),
                "Localidades que atiende": st.column_config.TextColumn(width="large"),
                "Nota": st.column_config.TextColumn(width="large"),
            },
        )

    st.markdown("**Localidades de la sección**")
    locales = localidades[localidades["seccion"] == elegida].copy()
    locales["Cabecera"] = locales["es_cabecera"].map({1: "Sí", 0: ""})
    locales = locales.rename(columns={
        "localidad": "Clave", "nombre": "Localidad", "tipo": "Tipo",
        "padron": "Padrón", "lista": "Lista nominal", "manzanas": "Manzanas",
    })
    st.dataframe(
        locales[["Clave", "Localidad", "Tipo", "Padrón", "Lista nominal",
                 "Manzanas", "Cabecera"]],
        hide_index=True, width="stretch",
        column_config={
            "Padrón": st.column_config.NumberColumn(format="%d"),
            "Lista nominal": st.column_config.NumberColumn(format="%d"),
            "Manzanas": st.column_config.NumberColumn(format="%d"),
        },
    )

    st.markdown("**Casillas asignadas**")
    propias = propias.rename(columns={
        "etiqueta": "Casilla", "familia": "Familia",
        "nombre_localidad": "Lugar de instalación", "manzana": "Manzana",
        "padron_familia": "Padrón de la familia",
    })
    st.dataframe(
        propias.sort_values("orden_seccion")[
            ["Casilla", "Tipo", "Familia", "Lugar de instalación", "Manzana",
             "Padrón de la familia"]],
        hide_index=True, width="stretch",
        column_config={
            "Manzana": st.column_config.NumberColumn(format="%04d"),
            "Padrón de la familia": st.column_config.NumberColumn(format="%d"),
        },
    )

# ---------------- Casillas ----------------
with tab_casillas:
    detalle = vista_casillas.rename(columns={
        "clave": "Clave", "seccion": "Sección", "tipo_casilla": "Tipo",
        "etiqueta": "Casilla", "familia": "Familia", "orden_seccion": "Orden",
        "nombre_localidad": "Lugar de instalación", "manzana": "Manzana",
        "nombre_municipio": "Municipio", "padron_familia": "Padrón de la familia",
    })
    detalle["Tipo"] = detalle["Tipo"].map(TIPO_CASILLA)
    columnas_detalle = ["Sección", "Orden", "Casilla", "Tipo", "Familia", "Municipio",
                        "Lugar de instalación", "Manzana", "Padrón de la familia"]
    st.dataframe(
        detalle[columnas_detalle], hide_index=True, height=560, width="stretch",
        column_config={
            "Orden": st.column_config.NumberColumn(
                "Orden", format="%d", help="Posición dentro de la sección"),
            "Manzana": st.column_config.NumberColumn(format="%04d"),
            "Padrón de la familia": st.column_config.NumberColumn(format="%d"),
        },
    )
    st.caption("La B1 y sus contiguas se instalan en la cabecera; cada familia E "
               "conserva el punto de instalación del reporte 2024."
               + (" Solo se muestran los tipos de casilla seleccionados." if parcial else ""))

# ---------------- Extraordinarias ----------------
with tab_extra:
    st.subheader("Casillas extraordinarias conforme al reporte 2024")
    st.caption(
        "El reporte seccionesConCasillasExtraordinarias 2024 define, por sección, "
        "un conjunto de familias de casillas (una B y una o más E). Una familia E se "
        "conserva cuando su cartografía sigue vigente en el catálogo 2026; su padrón "
        "se recalcula con el corte al 30/09/2026 y, si rebasa el tope, se le agregan "
        "contiguas (E1C1, E1C2, …). Las tarjetas y tablas respetan el filtro de tipo "
        "de casilla; la narrativa describe el universo completo del distrito.")

    con_reporte = secciones[secciones["fuente"] == "Reporte 2024"]
    vistas_reporte = con_reporte[con_reporte["seccion"].isin(vista["seccion"])]
    fams_vista = familias[(familias["seccion"].isin(vista["seccion"]))
                          & (familias["familia"] != "B")].copy()
    fams_vista["municipio"] = fams_vista["seccion"].map(
        secciones.set_index("seccion")["nombre_municipio"])
    ajustadas = extraordinarias[
        extraordinarias["seccion"].isin(vista["seccion"])
        & extraordinarias["estado"].isin(["Vigente con ajuste", "Descartada"])]

    tarjetas = st.columns(4)
    tarjetas[0].metric("Secciones con reporte 2024", miles(len(vistas_reporte)))
    tarjetas[1].metric("Familias E proyectadas", miles(len(fams_vista)))
    tarjetas[2].metric("Casillas E + EC", miles(int(vista["n_extraordinarias"].sum())))
    tarjetas[3].metric("Secciones con ajuste o baja",
                       miles(ajustadas["seccion"].nunique()))

    st.markdown(
        "De las **62 secciones** del reporte 2024, **59** siguen vigentes en el "
        "catálogo 2026. Las secciones **148** y **2428** fueron reseccionadas "
        "(sus sucesoras 2624–2628 y 2605–2615 se calculan con la regla 2026, porque "
        "el padrón de sus familias ya no se puede separar) y la **1720** no tiene "
        "equivalente identificado en el catálogo 2026. El reporte 2024 registró "
        "**108 casillas extraordinarias**; con el padrón 2026 se proyectan "
        "**68 familias E**, que suman **71 casillas** (68 bases y 3 contiguas).")

    if len(fams_vista):
        st.markdown("**Familias E del filtro**")
        fam_tabla = fams_vista.rename(columns={
            "seccion": "Sección", "municipio": "Municipio", "familia": "Familia",
            "origen_2024": "Origen 2024", "padron": "Padrón", "n_casillas": "Casillas",
            "instalacion_nombre": "Instalación", "instalacion_manzana": "Manzana",
            "atiende_nombres": "Localidades que atiende", "estado": "Vigencia",
            "nota": "Nota",
        })
        st.dataframe(
            fam_tabla[["Sección", "Municipio", "Familia", "Origen 2024", "Padrón",
                       "Casillas", "Instalación", "Manzana",
                       "Localidades que atiende", "Vigencia", "Nota"]],
            hide_index=True, height=420, width="stretch",
            column_config={
                "Padrón": st.column_config.NumberColumn(format="%d"),
                "Manzana": st.column_config.NumberColumn(format="%04d"),
                "Localidades que atiende": st.column_config.TextColumn(width="large"),
                "Nota": st.column_config.TextColumn(width="large"),
            },
        )
        st.caption("Origen 2024 indica el rótulo de la fila del reporte que dio lugar "
                   "a la familia; cuando difiere del actual, la B pasó a la familia de "
                   "la localidad con mayor padrón.")

        e_municipio = (
            casillas[casillas["seccion"].isin(vista["seccion"])
                     & casillas["tipo_casilla"].isin(["E", "EC"])]
            .groupby("nombre_municipio").size()
            .sort_values(ascending=False).rename("Casillas E").reset_index()
        )
        st.markdown("**Casillas extraordinarias por municipio**")
        grafica_e = alt.Chart(e_municipio).mark_bar(
            color="#0e7490", cornerRadiusEnd=3).encode(
            y=alt.Y("nombre_municipio:N", sort="-x", title=None,
                    axis=alt.Axis(labelLimit=230)),
            x=alt.X("Casillas E:Q", title="Casillas extraordinarias"),
            tooltip=[alt.Tooltip("nombre_municipio:N", title="Municipio"),
                     alt.Tooltip("Casillas E:Q", title="Casillas E")],
        ).properties(height=max(220, 24 * len(e_municipio)))
        st.altair_chart(grafica_e, width="stretch")
    elif "E" not in en_casilla:
        st.info("El filtro de tipo de casilla no incluye Extraordinarias: elige la "
                "opción Extraordinaria (E) para ver las familias y su ubicación.")
    else:
        st.info("Ninguna sección del filtro tiene casillas extraordinarias.")

    previas = extraordinarias[extraordinarias["seccion"].isin(vista["seccion"])].copy()
    previas["Municipio"] = previas["seccion"].map(
        secciones.set_index("seccion")["nombre_municipio"])
    with st.expander("Filas del reporte 2024 en el filtro (con su vigencia)"):
        st.dataframe(
            previas.rename(columns={
                "seccion": "Sección", "fila": "Fila", "casilla": "Casilla 2024",
                "instalacion": "Instalación 2024", "atiende": "Localidades",
                "manzanas": "Manzanas del reporte", "estado": "Vigencia",
                "nota": "Nota",
            })[["Sección", "Fila", "Casilla 2024", "Municipio", "Instalación 2024",
                "Localidades", "Manzanas del reporte", "Vigencia", "Nota"]],
            hide_index=True, width="stretch",
            column_config={
                "Manzanas del reporte": st.column_config.TextColumn(width="medium"),
                "Localidades": st.column_config.TextColumn(width="medium"),
                "Nota": st.column_config.TextColumn(width="large"),
            },
        )

    with st.expander("Secciones reseccionadas: filas 2024 conservadas"):
        res = extraordinarias[
            extraordinarias["estado"].isin(
                ["Sección reseccionada", "Sección sin equivalentes en 2026"])]
        st.dataframe(
            res.rename(columns={
                "seccion": "Sección", "fila": "Fila", "casilla": "Casilla 2024",
                "instalacion": "Instalación 2024", "atiende": "Localidades",
                "manzanas": "Manzanas del reporte", "estado": "Vigencia",
                "nota": "Nota",
            })[["Sección", "Fila", "Casilla 2024", "Instalación 2024",
                "Localidades", "Vigencia", "Nota"]],
            hide_index=True, width="stretch",
        )
        st.caption("Se conservan como antecedente documental: la 148 y la 2428 "
                   "quedaron representadas por las secciones nuevas, y la 1720 no "
                   "figura en el catálogo 2026. No generan casillas propias.")

# ---------------- Localidades ----------------
with tab_localidades:
    resumen_loc = st.columns(4)
    resumen_loc[0].metric("Localidades en el filtro", miles(len(vista_localidades)))
    resumen_loc[1].metric("Cabeceras", miles(int(vista_localidades["es_cabecera"].sum())))
    resumen_loc[2].metric("Sin electores al corte",
                          miles(int((vista_localidades["padron"] == 0).sum())))
    resumen_loc[3].metric("Sin catálogo",
                          miles(int((vista_localidades["tipo"] == "SIN CATÁLOGO").sum())))

    tabla_loc = vista_localidades.rename(columns={
        "seccion": "Sección", "nombre": "Localidad", "tipo": "Tipo",
        "padron": "Padrón", "lista": "Lista nominal", "manzanas": "Manzanas",
        "es_cabecera": "Cabecera",
    }).copy()
    tabla_loc["Cabecera"] = tabla_loc["Cabecera"].map({1: "Sí", 0: ""})
    st.dataframe(
        tabla_loc[["Sección", "Localidad", "Tipo", "Padrón", "Lista nominal",
                   "Manzanas", "Cabecera"]],
        hide_index=True, height=540, width="stretch",
        column_config={
            "Padrón": st.column_config.NumberColumn(format="%d"),
            "Lista nominal": st.column_config.NumberColumn(format="%d"),
            "Manzanas": st.column_config.NumberColumn(format="%d"),
        },
    )
    st.caption("Clasificación urbana o rural del catálogo del INE; la cabecera se "
               "elige por padrón, no por tipo.")

# ---------------- Reseccionamiento ----------------
with tab_eventos:
    st.subheader("Cambios de la conformación 2026")
    st.caption("Este apartado no se ve afectado por los filtros de la barra lateral.")
    for _, evento in eventos.iterrows():
        origen_evento = int(evento["origen"])
        nuevas = sucesoras[sucesoras["origen"] == origen_evento]["seccion"].tolist()
        grupo = secciones[secciones["seccion"].isin(nuevas)]
        st.markdown(f"#### {evento['tipo'].title()} · sección {origen_evento} → "
                    f"{', '.join(str(s) for s in nuevas)}")
        st.write(evento["detalle"])
        tarjetas = st.columns(4)
        tarjetas[0].metric("Secciones involucradas", miles(len(grupo)))
        tarjetas[1].metric("Padrón", miles(grupo["padron_seccion"].sum()))
        tarjetas[2].metric("Casillas", miles(int(grupo["n_casillas"].sum())))
        tarjetas[3].metric("Localidades cabecera", miles(grupo["cabecera_nombre"].nunique()))

        grupo_tabla = grupo.rename(columns={
            "seccion": "Sección", "tipo": "Tipo", "nombre_municipio": "Municipio",
            "padron_seccion": "Padrón", "cabecera_nombre": "Cabecera",
            "cabecera_padron": "Padrón cabecera", "n_casillas": "Casillas",
        })
        grupo_tabla["Tipo"] = grupo_tabla["Tipo"].map(ETIQUETA)
        st.dataframe(
            grupo_tabla[["Sección", "Tipo", "Municipio", "Padrón", "Cabecera",
                         "Padrón cabecera", "Casillas"]],
            hide_index=True, width="stretch",
            column_config={
                "Padrón": st.column_config.NumberColumn(format="%d"),
                "Padrón cabecera": st.column_config.NumberColumn(format="%d"),
                "Casillas": st.column_config.NumberColumn(format="%d"),
            },
        )

        previos = antecedentes[antecedentes["seccion"] == origen_evento]
        if len(previos):
            declaradas = set()
            for texto in previos["localidades"]:
                declaradas |= localidades_de(texto)
            actuales = set(grupo["cabecera_nombre"].str.upper())
            actuales |= set(
                localidades[localidades["seccion"].isin(nuevas)]["nombre"].str.upper())
            cubiertas = actuales & declaradas
            st.markdown(
                f"En el reporte 2024 la sección {origen_evento} atendía "
                f"**{len(declaradas)} localidades**; las secciones nuevas contienen "
                f"**{len(actuales)}**, de las cuales **{len(cubiertas)}** ya aparecían "
                "en 2024."
            )
            with st.expander(f"Filas de la sección {origen_evento} en el reporte 2024"):
                st.dataframe(
                    previos.rename(columns={
                        "seccion": "Sección", "casilla": "Casilla",
                        "instalacion": "Localidad de instalación",
                        "localidades": "Localidades a atender",
                        "manzanas": "Manzanas a atender"}),
                    hide_index=True, width="stretch")
            faltantes = sorted(actuales - declaradas)
            if faltantes:
                st.caption("Localidades de las secciones nuevas que no figuran en el "
                           "reporte 2024: " + ", ".join(faltantes) + ".")
        st.divider()

# ---------------- Observaciones ----------------
with tab_obs:
    st.subheader("Empates en el mayor padrón")
    empates = secciones[secciones["observacion"].str.contains("Empate", na=False)]
    if len(empates):
        st.dataframe(
            empates.rename(columns={
                "seccion": "Sección", "nombre_municipio": "Municipio",
                "padron_seccion": "Padrón", "cabecera_nombre": "Cabecera",
                "observacion": "Empate"})[
                ["Sección", "Municipio", "Padrón", "Cabecera", "Empate"]],
            hide_index=True, width="stretch",
            column_config={"Padrón": st.column_config.NumberColumn(format="%d")},
        )
        st.caption("Desempate: se prefiere la localidad urbana y, si persiste, la de "
                   "menor clave.")
    else:
        st.info("Ninguna sección empata en el mayor padrón.")

    st.subheader("Vigencia de la cartografía del reporte 2024")
    conteo = extraordinarias["estado"].value_counts()
    detalle_estados = ", ".join(f"{miles(n)} {e.lower()}" for e, n in conteo.items())
    st.markdown(
        f"De las **{miles(len(extraordinarias))} filas** del reporte 2024: "
        f"{detalle_estados}. Una fila se marca *con ajuste* cuando alguna localidad "
        "o manzana que atendía en 2024 no tiene padrón en el corte 2026; se conserva "
        "la casilla con el padrón disponible. Se *descarta* cuando su localidad "
        "completa desaparece del corte.")

    ajustes = secciones[secciones["observacion"].str.contains(
        "ajuste|queda sin casilla", na=False)]
    if len(ajustes):
        st.dataframe(
            ajustes.rename(columns={
                "seccion": "Sección", "nombre_municipio": "Municipio",
                "fuente": "Fuente", "n_familias": "Familias",
                "n_extraordinarias": "E", "observacion": "Detalle"})[
                ["Sección", "Municipio", "Fuente", "Familias", "E", "Detalle"]],
            hide_index=True, width="stretch",
        )

    st.subheader("Notas de la base")
    sin_electores = int((localidades["padron"] == 0).sum())
    sin_catalogo = localidades[localidades["tipo"] == "SIN CATÁLOGO"]
    notas = [
        f"**{sin_electores} localidades del catálogo sin electores** al 30/09/2026: "
        "se conservan en el listado y no afectan la cabecera.",
    ]
    if len(sin_catalogo):
        secciones_orfanas = ", ".join(str(s) for s in sin_catalogo["seccion"])
        notas.append(
            f"**{len(sin_catalogo)} localidad con electores fuera de CAT_Localidades** "
            f"(sección {secciones_orfanas}) con {miles(sin_catalogo['padron'].sum())} "
            "electores: se suma a su sección y se marca como “SIN CATÁLOGO”."
        )
    conexiones = ", ".join(f"{int(e['origen'])} → {int(e['desde'])}"
                           + (f"–{int(e['hasta'])}" if int(e["hasta"]) != int(e["desde"]) else "")
                           for _, e in eventos.iterrows())
    notas.append(f"**Secciones de 2024 sin equivalentes en el padrón 2026**: "
                 f"{conexiones}. Sus localidades ya están repartidas en las secciones "
                 "vigentes, por lo que no reciben casillas propias.")
    st.markdown("\n".join(f"- {n}" for n in notas))

# ---------------- Fuente ----------------
with tab_fuente:
    st.subheader("Procedencia de los datos")
    fuente = pd.DataFrame([
        ("Estadístico", meta.get("fuente_estadistico", "")),
        ("Catálogos", meta.get("fuente_catalogos", "")),
        ("Reporte 2024", meta.get("fuente_2024", "")),
        ("Encabezado del estadístico", meta.get("encabezados", "")),
        ("Distrito", meta.get("distrito", "")),
        ("Tope por casilla", meta.get("regla_tope", "")),
        ("Construcción", meta.get("construido", "")),
        ("SHA-256", meta.get("sha256", "")),
    ], columns=["Campo", "Valor"])
    st.dataframe(fuente, hide_index=True, width="stretch")

    st.subheader("Reglas aplicadas")
    st.markdown(
        "1. Toda sección recibe una casilla **Básica (B1)**.\n"
        "2. La **cabecera** es la localidad con el **mayor padrón electoral** de la "
        "sección, sea urbana o rural.\n"
        "3. **Sin reporte 2024 vigente**: total = ⌈padrón completo de la sección / "
        f"{TOPE}⌉, mínimo una; B1 y sus contiguas C1, C2, … se instalan en la "
        "cabecera.\n"
        "4. **Con reporte 2024 vigente**: cada familia de casillas del reporte (una B "
        f"y una o más E) recibe ⌈padrón de la familia en 2026 / {TOPE}⌉ casillas, "
        "mínimo una.\n"
        "5. La familia que contiene la localidad de mayor padrón recibe la **B1**; "
        "las demás se rotulan **E1, E2, …** y sus contiguas **E1C1, E2C1, …**.\n"
        "6. Cada familia E **conserva el punto de instalación y las localidades que "
        "atendía en 2024**, siempre que sigan en el catálogo 2026; la B se instala en "
        "la cabecera.\n"
        "7. Una familia E cuya localidad no tiene padrón al corte 2026 se **descarta** "
        "y queda documentada como antecedente.\n"
        "8. Las secciones **148** y **2428** fueron reseccionadas: sus sucesoras se "
        "calculan con la regla 2026 y las filas 2024 se conservan solo como "
        "antecedente. La **1720** no figura en el catálogo 2026.\n"
        "9. Desempate en el mayor padrón: localidad urbana y, si persiste, la de menor "
        "clave."
    )

    st.subheader("Controles de integridad")
    conn = sqlite3.connect(str(DB))
    controles = pd.DataFrame({
        "Control": [
            "Secciones (catálogo 2026)",
            "Padrón de las secciones",
            "Suma del padrón de las manzanas",
            "Suma del padrón de las localidades",
            "Suma del padrón de las familias",
            "Básicas",
            "Secciones con reporte 2024",
            "Familias E proyectadas",
            "Casillas extraordinarias (E + EC)",
            "Familias del reporte descartadas",
            "Filas del reporte 2024",
            "Secciones 2624–2628 (148)",
            "Secciones 2605–2615 (2428)",
        ],
        "Resultado": [
            miles(len(secciones)),
            miles(secciones["padron_seccion"].sum()),
            miles(conn.execute("SELECT SUM(padron) FROM manzanas").fetchone()[0]),
            miles(conn.execute("SELECT SUM(padron) FROM localidades").fetchone()[0]),
            miles(conn.execute("SELECT SUM(padron) FROM familias").fetchone()[0]),
            miles(int(secciones["n_basicas"].sum())),
            miles(int((secciones["fuente"] == "Reporte 2024").sum())),
            miles(int((familias["familia"] != "B").sum())),
            miles(int(secciones["n_extraordinarias"].sum())),
            miles(int((extraordinarias["estado"] == "Descartada").sum())),
            miles(len(extraordinarias)),
            ", ".join(f"{int(r.seccion)}={int(r.n_casillas)}"
                      for r in secciones[secciones["seccion"].between(2624, 2628)]
                      .itertuples()) + " casillas",
            f"{miles(int(secciones[secciones['seccion'].between(2605, 2615)]['n_casillas'].sum()))} casillas",
        ],
    })
    conn.close()
    st.dataframe(controles, hide_index=True, width="stretch")
    st.caption("El padrón de manzanas, de localidades y de familias cuadra con el de "
               "las secciones; hay una Básica por sección y toda familia E proyectada "
               "tiene padrón positivo.")

# ---------------- Descargas ----------------
st.sidebar.divider()
st.sidebar.markdown("### Descargar")
exportar = {
    "Resumen": por_tipo,
    "Secciones": tabla[columnas_tabla],
    "Casillas": detalle[columnas_detalle],
    "Familias": familias.rename(columns={
        "seccion": "Sección", "familia": "Familia", "origen_2024": "Origen 2024",
        "padron": "Padrón", "n_casillas": "Casillas",
        "instalacion_nombre": "Instalación", "instalacion_manzana": "Manzana",
        "atiende_nombres": "Localidades que atiende", "estado": "Vigencia",
        "nota": "Nota",
    })[["Sección", "Familia", "Origen 2024", "Padrón", "Casillas", "Instalación",
        "Manzana", "Localidades que atiende", "Vigencia", "Nota"]],
    "Extraordinarias 2024": extraordinarias.rename(columns={
        "seccion": "Sección", "fila": "Fila", "casilla": "Casilla 2024",
        "instalacion": "Instalación 2024", "atiende": "Localidades",
        "manzanas": "Manzanas del reporte", "estado": "Vigencia", "nota": "Nota",
    })[["Sección", "Fila", "Casilla 2024", "Instalación 2024", "Localidades",
        "Manzanas del reporte", "Vigencia", "Nota"]],
    "Localidades": tabla_loc[["Sección", "Localidad", "Tipo", "Padrón",
                              "Lista nominal", "Manzanas", "Cabecera"]],
    "Eventos": eventos.rename(columns={
        "tipo": "Tipo", "origen": "Origen", "desde": "Desde", "hasta": "Hasta",
        "detalle": "Detalle"})[["Tipo", "Origen", "Desde", "Hasta", "Detalle"]],
}
st.sidebar.download_button(
    "Excel con las hojas del filtro",
    construir_excel(exportar),
    file_name="proyeccion_casillas_d03.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    width="stretch",
)
st.sidebar.download_button(
    "CSV de casillas",
    detalle[columnas_detalle].to_csv(index=False).encode("utf-8-sig"),
    file_name="casillas_d03.csv",
    mime="text/csv",
    width="stretch",
)
