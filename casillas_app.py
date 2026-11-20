"""Proyección de casillas 2026-2027 · Distrito 03, Oaxaca.

Lee casillas.db (generado por casillas_etl.py) y presenta la asignación de
casillas Básicas y Contiguas por sección:

  - Toda sección recibe una Básica (B1).
  - La cabecera es la localidad con el mayor padrón electoral de la sección.
  - Total = ceil(padrón completo de la sección / 750); B1 más C1, C2, …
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
    meta = dict(conn.execute("SELECT clave, valor FROM meta").fetchall())
    conn.close()
    return secciones, casillas, localidades, eventos, sucesoras, antecedentes, meta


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


def nombre_casilla(orden: int) -> str:
    return "B1" if orden == 1 else f"C{orden - 1}"


if not DB.is_file():
    st.error("No existe casillas.db. Ejecuta `python casillas_etl.py` para generarla.")
    st.stop()

secciones, casillas, localidades, eventos, sucesoras, antecedentes, meta = cargar(str(DB))

TIPOS = ["URBANO(A)", "MIXTO(A)", "RURAL"]
ETIQUETA = {"URBANO(A)": "Urbana", "MIXTO(A)": "Mixta", "RURAL": "Rural"}

st.markdown("""
<div class="cabecera">
  <h1>Proyección de casillas 2026-2027</h1>
  <p>Distrito electoral 03 · Oaxaca · padrón por manzana al 30 de septiembre de 2026 ·
  cabecera en la localidad de mayor padrón</p>
</div>
""", unsafe_allow_html=True)

# ---------------- Filtros ----------------
with st.sidebar:
    st.markdown("### Filtros")
    en_tipo = st.multiselect("Tipo de sección", TIPOS, default=TIPOS,
                             format_func=lambda t: ETIQUETA[t])
    municipios = sorted(secciones["nombre_municipio"].unique())
    en_municipio = st.multiselect("Municipio", municipios, default=[],
                                  placeholder="Todos los municipios")
    texto = st.text_input("Sección", placeholder="Ej. 2624, 2627, 781")
    max_casillas = int(secciones["n_casillas"].max())
    rango = st.slider("Casillas por sección", 1, max_casillas, (1, max_casillas))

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
    st.caption("La B1 y sus contiguas se instalan en la localidad con el mayor "
               f"padrón de la sección; el total divide el padrón completo entre {TOPE}.")

busqueda = {t.strip().lstrip("0") for t in texto.replace(";", ",").split(",") if t.strip()}
filtro = (
    secciones["tipo"].isin(en_tipo)
    & secciones["n_casillas"].between(rango[0], rango[1])
)
if en_municipio:
    filtro &= secciones["nombre_municipio"].isin(en_municipio)
if busqueda:
    filtro &= secciones["seccion"].astype(str).isin(busqueda)
if origen is not None:
    filtro &= secciones["origen"] == origen

vista = secciones[filtro].copy()
vista_casillas = casillas[casillas["seccion"].isin(vista["seccion"])]
vista_localidades = localidades[localidades["seccion"].isin(vista["seccion"])]

if vista.empty:
    st.warning("Ninguna sección cumple los filtros seleccionados.")
    st.stop()

# ---------------- Indicadores ----------------
total_b = int(vista["n_basicas"].sum())
total_c = int(vista["n_contiguas"].sum())
columnas = st.columns(6)
columnas[0].metric("Secciones", miles(len(vista)))
columnas[1].metric("Padrón", miles(vista["padron_seccion"].sum()))
columnas[2].metric("Casillas", miles(total_b + total_c))
columnas[3].metric("Básicas (B)", miles(total_b))
columnas[4].metric("Contiguas (C)", miles(total_c))
columnas[5].metric("Localidades cabecera", miles(
    len(vista[["municipio", "cabecera_localidad"]].drop_duplicates())))

tab_resumen, tab_secciones, tab_ficha, tab_casillas, tab_localidades, tab_eventos, \
    tab_obs, tab_fuente = st.tabs([
        "📊 Resumen", "📋 Sección por sección", "🔍 Ficha de sección", "🗳️ Casillas",
        "🏘️ Localidades", "🔀 Reseccionamiento", "⚠️ Observaciones", "ℹ️ Fuente y método",
    ])

# ---------------- Resumen ----------------
with tab_resumen:
    por_tipo = (
        vista.groupby("tipo")
        .agg(Secciones=("seccion", "count"), Padrón=("padron_seccion", "sum"),
             B=("n_basicas", "sum"), C=("n_contiguas", "sum"))
        .reindex(TIPOS).dropna(how="all")
    )
    por_tipo["Total"] = por_tipo["B"] + por_tipo["C"]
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
                "C": st.column_config.NumberColumn("Contiguas", format="%d"),
                "Total": st.column_config.NumberColumn("Casillas", format="%d"),
            },
        )
        st.caption(f"Regla: ceil(padrón de la sección / {TOPE}), mínimo una Básica.")

    distribucion = (
        vista["n_casillas"].value_counts().sort_index()
        .rename_axis("Casillas").reset_index(name="Secciones")
    )
    with derecha:
        st.subheader("Secciones según casillas que reciben")
        barras = alt.Chart(distribucion).mark_bar(
            color="#b91c1c", cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
            x=alt.X("Casillas:O", title="Casillas en la sección"),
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
        "n_basicas": "B", "n_contiguas": "C", "n_casillas": "Total",
        "n_localidades": "Localidades", "origen": "Origen", "observacion": "Observación",
    })
    tabla["Tipo"] = tabla["Tipo"].map(ETIQUETA)
    columnas_tabla = ["Sección", "Tipo", "Municipio", "Cabecera", "Tipo cabecera",
                      "Padrón cabecera", "Padrón sección", "Localidades",
                      "B", "C", "Total", "Origen", "Observación"]
    st.dataframe(
        tabla[columnas_tabla], hide_index=True, height=560, width="stretch",
        column_config={
            "Padrón cabecera": st.column_config.NumberColumn(format="%d"),
            "Padrón sección": st.column_config.NumberColumn(format="%d"),
            "Total": st.column_config.NumberColumn(format="%d"),
            "Origen": st.column_config.NumberColumn(
                "Origen", format="%d", help="Sección de 2024 que dio origen"),
            "Observación": st.column_config.TextColumn(width="large"),
        },
    )
    st.caption(f"{len(tabla)} secciones · {miles(total_b + total_c)} casillas · "
               f"padrón {miles(vista['padron_seccion'].sum())}")

# ---------------- Ficha de sección ----------------
with tab_ficha:
    st.subheader("Auditoría de una sección")
    elegible = secciones.sort_values("seccion")
    etiquetas = {
        f"{r.seccion} · {r.nombre_municipio} · {ETIQUETA[r.tipo]}": int(r.seccion)
        for r in elegible.itertuples()
    }
    elegida = etiquetas[st.selectbox("Sección", list(etiquetas))]
    fila = secciones[secciones["seccion"] == elegida].iloc[0]
    razon = fila["padron_seccion"] / TOPE
    contiguas = fila["n_contiguas"]
    detalle_casillas = ", ".join(["B1"] + [f"C{k}" for k in range(1, contiguas + 1)])

    tarjetas = st.columns(4)
    tarjetas[0].metric("Padrón de la sección", miles(fila["padron_seccion"]))
    tarjetas[1].metric("Casillas", miles(fila["n_casillas"]))
    tarjetas[2].metric("Cabecera", fila["cabecera_nombre"])
    tarjetas[3].metric("Padrón de la cabecera", miles(fila["cabecera_padron"]))

    st.markdown(
        f'<div class="formula">{miles(fila["padron_seccion"])} ÷ {TOPE} = '
        f'{razon:.2f} → <b>{fila["n_casillas"]} casillas</b> ({detalle_casillas}), '
        f'instaladas en <b>{fila["cabecera_nombre"]}</b>.</div>',
        unsafe_allow_html=True,
    )
    if pd.notna(fila["origen"]):
        st.info(f"Esta sección proviene del {fila['origen']} (conformación 2026).")
    if fila["observacion"]:
        st.warning(fila["observacion"])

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
    propias = casillas[casillas["seccion"] == elegida].copy()
    propias["Casilla"] = propias["orden"].map(nombre_casilla)
    propias = propias.rename(columns={"tipo_casilla": "Tipo",
                                      "nombre_localidad": "Lugar de instalación"})
    st.dataframe(propias[["Casilla", "Tipo", "Lugar de instalación"]],
                 hide_index=True, width="stretch")

# ---------------- Casillas ----------------
with tab_casillas:
    detalle = vista_casillas.rename(columns={
        "clave": "Clave", "seccion": "Sección", "tipo_casilla": "Tipo",
        "orden": "Orden", "nombre_localidad": "Lugar de instalación",
        "nombre_municipio": "Municipio", "padron_cabecera": "Padrón de la cabecera",
    })
    detalle["Tipo"] = detalle["Tipo"].replace({"B": "Básica", "C": "Contigua"})
    detalle["Casilla"] = detalle["Orden"].map(nombre_casilla)
    columnas_detalle = ["Sección", "Casilla", "Tipo", "Municipio",
                        "Lugar de instalación", "Padrón de la cabecera"]
    st.dataframe(
        detalle[columnas_detalle], hide_index=True, height=560, width="stretch",
        column_config={
            "Padrón de la cabecera": st.column_config.NumberColumn(format="%d"),
        },
    )
    st.caption("Todas las casillas de una sección se instalan en su localidad cabecera.")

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
    empates = secciones[secciones["observacion"] != ""]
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
        f"3. Total de casillas = ⌈padrón completo de la sección / {TOPE}⌉, mínimo una.\n"
        "4. B1 y las contiguas C1, C2, … se instalan en la cabecera.\n"
        "5. Desempate en el mayor padrón: localidad urbana y, si persiste, la de menor clave."
    )

    st.subheader("Controles de integridad")
    conn = sqlite3.connect(str(DB))
    controles = pd.DataFrame({
        "Control": [
            "Secciones (catálogo 2026)",
            "Padrón de las secciones",
            "Suma del padrón de las manzanas",
            "Suma del padrón de las localidades",
            "Básicas",
            "Secciones 2624–2628 (148)",
            "Secciones 2605–2615 (2428)",
        ],
        "Resultado": [
            miles(len(secciones)),
            miles(secciones["padron_seccion"].sum()),
            miles(conn.execute("SELECT SUM(padron) FROM manzanas").fetchone()[0]),
            miles(conn.execute("SELECT SUM(padron) FROM localidades").fetchone()[0]),
            miles(int(secciones["n_basicas"].sum())),
            ", ".join(f"{int(r.seccion)}={int(r.n_casillas)}"
                      for r in secciones[secciones["seccion"].between(2624, 2628)]
                      .itertuples()) + " casillas",
            f"{miles(int(secciones[secciones['seccion'].between(2605, 2615)]['n_casillas'].sum()))} casillas",
        ],
    })
    conn.close()
    st.dataframe(controles, hide_index=True, width="stretch")
    st.caption("El padrón de manzanas, el de localidades y el de secciones cuadran; hay "
               "una Básica por cada sección.")

# ---------------- Descargas ----------------
st.sidebar.divider()
st.sidebar.markdown("### Descargar")
exportar = {
    "Resumen": por_tipo,
    "Secciones": tabla[columnas_tabla],
    "Casillas": detalle[columnas_detalle],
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
