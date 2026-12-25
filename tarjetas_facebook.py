"""Tarjetas 'Sabias que...' para Facebook del Monitor DERFE.

Lee derfe_web.db (solo lectura) y genera 6 JPG de 1080x1080 por corte en
tarjetas_facebook/<corte>/ junto con preview.html y cifras_<corte>.json.
Antes de cada corrida se borran las tarjetas anteriores de tarjetas_facebook/
para dejar solo las de la ultima consulta de entidad o distrito.

Uso:
    python tarjetas_facebook.py
    python tarjetas_facebook.py --corte 20261210 --base 20261203
    python tarjetas_facebook.py --entidad 20 --distrito 0   # toda la entidad
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import sqlite3
import tempfile
import webbrowser
import zipfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import FancyBboxPatch, Rectangle
from matplotlib.textpath import TextPath

BASE_DIR = Path(__file__).resolve().parent
DB = BASE_DIR / "derfe_web.db"
LOGO = BASE_DIR / "logo_ine.png"
FUENTES = Path("C:/Windows/Fonts")

# Paleta del Monitor DERFE
PURPURA = "#4A2E7A"
PURPURA_CLARO = "#8C62B6"
LAVANDA = "#EFEAF7"
AMBAR = "#F59E0B"
AMBAR_OSC = "#7A4400"
SLATE = "#334155"
MUTED = "#64748B"
LINEA = "#E2E8F0"
VERDE = "#059669"
ROJO = "#DC2626"
FONDO = "#F7F5FB"
BLANCO = "#FFFFFF"

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio",
         "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

def _fuente(archivos: list[str], peso: str) -> fm.FontProperties:
    for archivo in archivos:
        ruta = FUENTES / archivo
        if ruta.exists():
            return fm.FontProperties(fname=str(ruta))
    return fm.FontProperties(family="DejaVu Sans", weight=peso)


F_REG = _fuente(["segoeui.ttf", "SegoeUI.ttf"], "normal")
F_SEMI = _fuente(["seguisb.ttf", "SegoeUI-Semibold.ttf"], "normal")
F_BOLD = _fuente(["segoeuib.ttf", "SegoeUI-Bold.ttf"], "bold")

CORTE_PEF = "PEF_2024"

CATALOGO_ENTIDADES = {
    1: "Aguascalientes", 2: "Baja California", 3: "Baja California Sur",
    4: "Campeche", 5: "Coahuila de Zaragoza", 6: "Colima", 7: "Chiapas",
    8: "Chihuahua", 9: "Ciudad de México", 10: "Durango", 11: "Guanajuato",
    12: "Guerrero", 13: "Hidalgo", 14: "Jalisco", 15: "México",
    16: "Michoacán de Ocampo", 17: "Morelos", 18: "Nayarit",
    19: "Nuevo León", 20: "Oaxaca", 21: "Puebla", 22: "Querétaro",
    23: "Quintana Roo", 24: "San Luis Potosí", 25: "Sinaloa", 26: "Sonora",
    27: "Tabasco", 28: "Tamaulipas", 29: "Tlaxcala",
    30: "Veracruz de Ignacio de la Llave", 31: "Yucatán", 32: "Zacatecas",
    33: "Extranjero",
}


def ambito(entidad: int, distrito: int | None,
           incluir_extranjero: bool = False) -> dict:
    nombre = CATALOGO_ENTIDADES.get(entidad, f"Entidad {entidad}")
    if distrito:
        return {
            "entidad": entidad,
            "distrito": distrito,
            "nombre_ent": nombre,
            "sujeto": f"el Distrito {distrito:02d}",
            "lugar": f"el Distrito {distrito:02d} de {nombre}",
            "de_lugar": f"del Distrito {distrito:02d}",
            "derecha": f"Distrito {distrito:02d} \u00b7 {nombre}",
            "pie": f"entidad {entidad}, distrito {distrito:02d}",
            "titulo": f"Distrito {distrito:02d} de {nombre}",
        }
    pie_txt = f"entidad {entidad}, todos los distritos"
    titulo = f"Estado de {nombre} (entidad {entidad:02d}, todos los distritos)"
    if incluir_extranjero:
        pie_txt = f"entidad {entidad}, todos los distritos + extranjero (ID 0)"
        titulo = (f"Estado de {nombre} (entidad {entidad:02d}, todos los distritos "
                  "+ residentes en el extranjero ID 0)")
    return {
        "entidad": entidad,
        "distrito": None,
        "nombre_ent": nombre,
        "sujeto": nombre,
        "lugar": f"el estado de {nombre}",
        "de_lugar": f"de {nombre}",
        "derecha": f"Entidad {entidad:02d} \u00b7 {nombre}",
        "pie": pie_txt,
        "titulo": titulo,
    }


# ----------------------------------------------------------------- datos
def es_fecha(corte: str) -> bool:
    return len(corte) == 8 and corte.isdigit()


def normalizar_corte(corte: str) -> str:
    v = str(corte).strip()
    limpio = v.replace("-", "")
    if len(limpio) == 8 and limpio.isdigit():
        return limpio
    return v


def fecha_larga(corte: str) -> str:
    if corte == CORTE_PEF:
        return "el PEF 2024"
    if not es_fecha(corte):
        return corte
    return f"{int(corte[6:8])} de {MESES[int(corte[4:6]) - 1]} de {corte[:4]}"


def fecha_corta(corte: str) -> str:
    if not es_fecha(corte):
        return corte.replace("_", " ")
    return f"{corte[6:8]}/{corte[4:6]}/{corte[:4]}"


def fecha_corta_txt(corte: str) -> str:
    if not es_fecha(corte):
        return corte.replace("_", " ")
    return f"{int(corte[6:8])} {MESES[int(corte[4:6]) - 1][:3]} {corte[:4]}"


SOLO_FECHAS = "FECHA_CORTE GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'"


def ultimo_corte(conn: sqlite3.Connection) -> str:
    return conn.execute(
        f"SELECT MAX(FECHA_CORTE) FROM PE_SEX WHERE {SOLO_FECHAS}"
    ).fetchone()[0]


def corte_anterior(conn: sqlite3.Connection, corte: str) -> str:
    fila = conn.execute(
        f"SELECT MAX(FECHA_CORTE) FROM PE_SEX WHERE {SOLO_FECHAS} "
        "AND FECHA_CORTE < ?", (corte,)
    ).fetchone()
    return fila[0] if fila and fila[0] else None


def leer(conn: sqlite3.Connection, corte: str, entidad: int,
         distrito: int | None, incluir_extranjero: bool = False) -> dict:
    if distrito:
        filtro = "CLAVE_ENTIDAD = ? AND CLAVE_DISTRITO = ? AND FECHA_CORTE = ?"
        args = (entidad, distrito, corte)
        donde = f"entidad {entidad}, distrito {distrito:02d}"
    elif incluir_extranjero:
        filtro = "CLAVE_ENTIDAD = ? AND FECHA_CORTE = ?"
        args = (entidad, corte)
        donde = f"entidad {entidad} (incluye extranjero ID 0)"
    else:
        filtro = "CLAVE_ENTIDAD = ? AND CLAVE_DISTRITO != 0 AND FECHA_CORTE = ?"
        args = (entidad, corte)
        donde = f"entidad {entidad}"
    sex = conn.execute(
        "SELECT COALESCE(SUM(PADRON_ELECTORAL), 0), COALESCE(SUM(LISTA_NOMINAL), 0) "
        f"FROM PE_SEX WHERE {filtro}", args
    ).fetchone()
    if not conn.execute(
        f"SELECT 1 FROM PE_SEX WHERE {filtro} LIMIT 1", args
    ).fetchone():
        raise ValueError(f"No hay datos del corte {corte} para {donde}.")
    re = conn.execute(
        "SELECT COALESCE(SUM(PADRON_ELECTORAL), 0), COALESCE(SUM(LISTA_NOMINAL), 0), "
        "COALESCE(SUM(PE_JOVENES_18_19), 0), COALESCE(SUM(LNE_JOVENES_18_19), 0), "
        "COALESCE(SUM(PE_MAS_DE_65), 0), COALESCE(SUM(LNE_MAS_DE_65), 0) "
        f"FROM PE_RE WHERE {filtro}", args
    ).fetchone()
    eo = conn.execute(
        "SELECT COALESCE(SUM(PADRON_NATIVO), 0), COALESCE(SUM(PADRON_FORANEO), 0), "
        "COALESCE(SUM(PADRON_HIJO_DE_PADRES_MEXICANOS), 0), "
        "COALESCE(SUM(PADRON_NATURALIZADO), 0), "
        "COALESCE(SUM(LISTA_NATIVO), 0), COALESCE(SUM(LISTA_FORANEO), 0), "
        "COALESCE(SUM(LISTA_HIJO_DE_PADRES_MEXICANOS), 0), "
        "COALESCE(SUM(LISTA_NATURALIZADO), 0) "
        f"FROM PE_EO WHERE {filtro}", args
    ).fetchone()
    if sex[0] != re[0] or sex[0] != sum(eo[:4]):
        raise ValueError(f"Inconsistencia en el corte {corte}: "
                         f"PE_SEX={sex[0]:,}, PE_RE={re[0]:,}, PE_EO={sum(eo[:4]):,}")
    return {
        "corte": corte,
        "padron": int(sex[0]),
        "lista": int(sex[1]),
        "padron_re": int(re[0]),
        "lista_re": int(re[1]),
        "jov_padron": int(re[2]),
        "jov_lista": int(re[3]),
        "may_padron": int(re[4]),
        "may_lista": int(re[5]),
        "nat_padron": int(eo[0]),
        "for_padron": int(eo[1]),
        "hij_padron": int(eo[2]),
        "natural_padron": int(eo[3]),
        "nat_lista": int(eo[4]),
        "for_lista": int(eo[5]),
        "hij_lista": int(eo[6]),
        "natural_lista": int(eo[7]),
    }


# ------------------------------------------------------------ dibujo
def num(v: int) -> str:
    return f"{v:,}"


def pct(parte: float, total: float, decimales: int = 1) -> str:
    return f"{parte / total * 100 if total else 0:.{decimales}f} %"


def signo(v: float, decimales: int = 0, sufijo: str = "") -> str:
    texto = f"{abs(v):,.{decimales}f}{sufijo}"
    if v > 0:
        return f"+{texto}"
    if v < 0:
        return f"\u2212{texto}"
    return texto


def flecha(v: float) -> str:
    return "\u25b2" if v > 0 else ("\u25bc" if v < 0 else "\u25ac")


def color_cambio(v: float) -> str:
    return VERDE if v > 0 else (ROJO if v < 0 else MUTED)


def lienzo(sc: dict):
    fig = plt.figure(figsize=(10.8, 10.8), dpi=100, facecolor=FONDO)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1080)
    ax.set_ylim(1080, 0)
    ax.axis("off")
    ax.add_patch(Rectangle((0, 0), 1080, 14, facecolor=PURPURA, edgecolor="none"))
    logo_ax = fig.add_axes([56 / 1080, 1 - 104 / 1080, 196 / 1080, 52 / 1080])
    logo_ax.imshow(plt.imread(LOGO))
    logo_ax.axis("off")
    txt(ax, 1024, 46, "MONITOR DERFE", 29, PURPURA, bold=True, ha="right")
    txt(ax, 1024, 82, sc["derecha"], 22, MUTED, ha="right")
    ax.plot([56, 1024], [132, 132], color=LINEA, linewidth=2)
    return fig, ax


def txt(ax, x, y, s, px, color=SLATE, bold=False, semi=False, ha="left",
        va="top", zorder=5, **kw):
    fuente = F_BOLD if bold else (F_SEMI if semi else F_REG)
    return ax.text(x, y, s, fontproperties=fuente, fontsize=px * 0.72,
                   color=color, ha=ha, va=va, zorder=zorder, **kw)


def caja(ax, x, y, w, h, color, r=26, borde=None, lw=0, zorder=1):
    p = FancyBboxPatch((x, y), w, h,
                       boxstyle=f"round,pad=0,rounding_size={r}",
                       facecolor=color, edgecolor=borde if borde else color,
                       linewidth=lw, zorder=zorder)
    ax.add_patch(p)


def encabezado_sabias(ax, lineas: list[str]):
    txt(ax, 64, 162, "Sab\u00edas que...", 62, AMBAR, bold=True)
    y = 252
    for linea in lineas:
        px = 37
        ancho = ancho_texto(linea, px, F_SEMI)
        if ancho > 950:
            px = round(px * 950 / ancho, 1)
        txt(ax, 64, y, linea, px, SLATE, semi=True)
        y += 47
    return y


def ancho_texto(texto: str, px: float, fuente=None) -> float:
    tp = TextPath((0, 0), texto, size=px * 0.72, prop=fuente or F_REG)
    return tp.get_extents().width * 100 / 72


def txt_ajustado(ax, x, y, s, px, ancho_max=960, color=MUTED, ha="left"):
    ancho = ancho_texto(s, px)
    if ancho > ancho_max:
        px = round(px * ancho_max / ancho, 1)
    return txt(ax, x, y, s, px, color, ha=ha)


def pie(ax, corte: str, indice: int, fuente: str, sc: dict, total: int = 6):
    ax.plot([56, 1024], [986, 986], color=LINEA, linewidth=2)
    texto = (f"Fuente: INE \u00b7 Padr\u00f3n Electoral y Lista Nominal \u00b7 {sc['pie']} "
             f"\u00b7 corte {fecha_corta(corte)} \u00b7 {fuente}")
    px = 19
    ancho = ancho_texto(texto, px)
    if ancho > 900:
        px = round(px * 900 / ancho, 1)
    txt(ax, 56, 1000, texto, px, MUTED)
    txt(ax, 1024, 1000, f"{indice} / {total}", 19, MUTED, ha="right", semi=True)


def guardar(fig, carpeta: Path, nombre: str) -> Path:
    ruta = carpeta / nombre
    fig.savefig(ruta, dpi=100, facecolor=FONDO, format="jpg",
                pil_kwargs={"quality": 95, "subsampling": 0, "optimize": True})
    plt.close(fig)
    return ruta


def panel_comparacion(ax, y, etiqueta, color, antes, despues, antes_txt, despues_txt):
    """Panel de una comparación: antes -> despues con delta y porcentaje."""
    caja(ax, 64, y, 952, 240, BLANCO, r=26, borde=LINEA, lw=2)
    ax.add_patch(Rectangle((64, y + 24), 12, 192, facecolor=color, edgecolor="none"))
    txt(ax, 104, y + 26, etiqueta, 25, MUTED, bold=True)
    txt(ax, 104, y + 68, num(antes), 46, MUTED, semi=True)
    txt(ax, 104, y + 128, antes_txt, 20, MUTED)
    txt(ax, 400, y + 86, "\u2192", 52, color, bold=True, ha="center")
    txt(ax, 480, y + 54, num(despues), 60, color, bold=True)
    txt(ax, 480, y + 140, despues_txt, 20, MUTED)
    dif = despues - antes
    variacion = (dif / antes * 100) if antes else 0
    correcto = color_cambio(dif)
    txt(ax, 988, y + 42, f"{flecha(dif)} {signo(dif)}", 36, correcto, bold=True,
        ha="right")
    txt(ax, 988, y + 98, f"{signo(variacion, 2, ' %')}", 28, correcto, semi=True,
        ha="right")


def abrir_preview(carpeta: Path, corte: str, sc: dict):
    tarjetas = sorted(carpeta.glob("*.jpg"))
    secciones = "\n".join(
        f'<figure><img src="{p.name}" alt="{p.stem}"><figcaption>{p.stem}</figcaption></figure>'
        for p in tarjetas
    )
    html = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<title>Tarjetas Facebook · {sc['titulo']} · corte {corte}</title>
<style>
 body {{ margin:0; padding:28px; background:#e9e6f0; font-family:'Segoe UI',sans-serif; color:#334155; }}
 h1 {{ margin:0 0 18px; font-size:22px; }}
 .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(360px,1fr)); gap:22px; }}
 figure {{ margin:0; background:#fff; border-radius:14px; padding:12px; box-shadow:0 2px 10px rgba(0,0,0,.08); }}
 img {{ width:100%; height:auto; border-radius:8px; display:block; }}
 figcaption {{ font-size:13px; color:#64748b; padding-top:8px; }}
</style></head>
<body><h1>Tarjetas "Sabías que..." · {sc['titulo']} · corte {corte}</h1>
<div class="grid">{secciones}</div></body></html>"""
    ruta = carpeta / "preview.html"
    ruta.write_text(html, encoding="utf-8")
    return ruta


# ------------------------------------------------------------ tarjetas
def tarjeta_cifras(datos: dict, sc: dict, carpeta: Path) -> Path:
    fig, ax = lienzo(sc)
    y = encabezado_sabias(ax, [
        f"al corte del {fecha_larga(datos['corte'])},",
        f"{sc['lugar']} tiene:",
    ])

    bloques = [
        ("PADR\u00d3N ELECTORAL", datos["padron"], PURPURA, "#D9CCF0", BLANCO),
        ("LISTA NOMINAL", datos["lista"], AMBAR, AMBAR_OSC, "#422006"),
    ]
    y0 = max(y + 30, 344)
    alto = 250
    for i, (etiqueta, valor, fondo, color_label, color_num) in enumerate(bloques):
        yy = y0 + i * (alto + 24)
        caja(ax, 64, yy, 952, alto, fondo, r=30)
        txt(ax, 104, yy + 32, etiqueta, 27, color_label, bold=True)
        txt(ax, 104, yy + 80, num(valor), 104, color_num, bold=True)
        txt(ax, 992, yy + 212, "personas", 23, color_label, ha="right")

    txt_ajustado(ax, 64, y0 + 2 * alto + 24 + 34,
        f"La Lista Nominal equivale al {pct(datos['lista'], datos['padron'])} "
        f"del Padr\u00f3n Electoral.", 24)
    pie(ax, datos["corte"], 1, "PE_SEX", sc)
    return guardar(fig, carpeta, "01_cifras_corte.jpg")


def tarjeta_comparativa(datos: dict, base: dict, sc: dict, carpeta: Path) -> Path:
    fig, ax = lienzo(sc)
    y = encabezado_sabias(ax, [
        f"entre el corte del {fecha_corta_txt(base['corte'])} y el del",
        f"{fecha_corta_txt(datos['corte'])}, {sc['sujeto']} cambi\u00f3 as\u00ed:",
    ])
    y0 = max(y + 34, 356)
    panel_comparacion(ax, y0, "PADR\u00d3N ELECTORAL", PURPURA,
                      base["padron"], datos["padron"],
                      f"Corte {fecha_corta(base['corte'])}",
                      f"Corte {fecha_corta(datos['corte'])}")
    panel_comparacion(ax, y0 + 264, "LISTA NOMINAL", AMBAR,
                      base["lista"], datos["lista"],
                      f"Corte {fecha_corta(base['corte'])}",
                      f"Corte {fecha_corta(datos['corte'])}")
    txt_ajustado(ax, 64, y0 + 2 * 264 + 24,
        "Variaci\u00f3n entre dos cortes de la misma serie del Padr\u00f3n Electoral "
        "y la Lista Nominal.", 22)
    pie(ax, datos["corte"], 2, "PE_SEX", sc)
    return guardar(fig, carpeta, "02_comparativo_cortes.jpg")


def tarjeta_pef(datos: dict, pef: dict, sc: dict, carpeta: Path) -> Path:
    fig, ax = lienzo(sc)
    y = encabezado_sabias(ax, [
        f"del PEF 2024 al corte del {fecha_larga(datos['corte'])},",
        f"{sc['sujeto']} creci\u00f3:",
    ])
    y0 = max(y + 34, 356)
    panel_comparacion(ax, y0, "PADR\u00d3N ELECTORAL", PURPURA,
                      pef["padron"], datos["padron"],
                      "PEF 2024 (2 de junio de 2024)",
                      f"Corte {fecha_corta(datos['corte'])}")
    panel_comparacion(ax, y0 + 264, "LISTA NOMINAL", AMBAR,
                      pef["lista"], datos["lista"],
                      "PEF 2024 (2 de junio de 2024)",
                      f"Corte {fecha_corta(datos['corte'])}")
    txt_ajustado(ax, 64, y0 + 2 * 264 + 24,
        "Crecimiento acumulado desde el corte del Proceso Electoral Federal 2024.",
        22)
    pie(ax, datos["corte"], 3, "PE_SEX", sc)
    return guardar(fig, carpeta, "03_crecimiento_pef2024.jpg")


def panel_grupo_etario(ax, y, etiqueta, color, valor, total, pef_valor, pef_etiqueta):
    caja(ax, 64, y, 952, 232, BLANCO, r=26, borde=LINEA, lw=2)
    ax.add_patch(Rectangle((64, y + 24), 12, 184, facecolor=color, edgecolor="none"))
    txt(ax, 104, y + 24, etiqueta, 25, MUTED, bold=True)
    txt(ax, 104, y + 64, num(valor), 74, color, bold=True)
    txt(ax, 104, y + 164, f"{pct(valor, total)} del total", 24, SLATE, semi=True)
    dif = valor - pef_valor
    variacion = (dif / pef_valor * 100) if pef_valor else 0
    correcto = color_cambio(dif)
    txt(ax, 988, y + 44, f"{flecha(dif)} {signo(dif)}", 42, correcto, bold=True,
        ha="right")
    txt(ax, 988, y + 102, f"{signo(variacion, 2, ' %')}", 32, correcto, semi=True,
        ha="right")
    txt(ax, 988, y + 152, f"vs PEF 2024: {num(pef_valor)}", 20, MUTED, ha="right",
        semi=True)
    txt(ax, 988, y + 182, pef_etiqueta, 19, MUTED, ha="right")


def tarjeta_jovenes(datos: dict, pef: dict, sc: dict, carpeta: Path) -> Path:
    fig, ax = lienzo(sc)
    y = encabezado_sabias(ax, [
        f"al corte del {fecha_larga(datos['corte'])},",
        f"{sc['sujeto']} tiene esta cantidad de j\u00f3venes",
        "de 18 y 19 a\u00f1os y su crecimiento vs el PEF 2024:",
    ])
    y0 = max(y + 24, 356)
    panel_grupo_etario(ax, y0, "PADR\u00d3N ELECTORAL \u00b7 18 Y 19 A\u00d1OS", PURPURA,
                       datos["jov_padron"], datos["padron"], pef["jov_padron"],
                       "personas en el Padr\u00f3n")
    panel_grupo_etario(ax, y0 + 254, "LISTA NOMINAL \u00b7 18 Y 19 A\u00d1OS", AMBAR,
                       datos["jov_lista"], datos["lista"], pef["jov_lista"],
                       "personas en la Lista Nominal")
    txt_ajustado(ax, 64, y0 + 2 * 254 + 22,
        "J\u00f3venes de 18 y 19 a\u00f1os registrados en el Padr\u00f3n Electoral y la "
        "Lista Nominal.", 22)
    pie(ax, datos["corte"], 4, "PE_RE y PE_SEX", sc)
    return guardar(fig, carpeta, "04_jovenes_18_19.jpg")


def tarjeta_mayores(datos: dict, pef: dict, sc: dict, carpeta: Path) -> Path:
    fig, ax = lienzo(sc)
    y = encabezado_sabias(ax, [
        f"al corte del {fecha_larga(datos['corte'])},",
        f"{sc['sujeto']} tiene esta cantidad de personas",
        "mayores de 64 a\u00f1os y su crecimiento vs el PEF 2024:",
    ])
    y0 = max(y + 24, 356)
    panel_grupo_etario(ax, y0, "PADR\u00d3N ELECTORAL \u00b7 65 Y M\u00c1S", PURPURA,
                       datos["may_padron"], datos["padron"], pef["may_padron"],
                       "personas en el Padr\u00f3n")
    panel_grupo_etario(ax, y0 + 254, "LISTA NOMINAL \u00b7 65 Y M\u00c1S", AMBAR,
                       datos["may_lista"], datos["lista"], pef["may_lista"],
                       "personas en la Lista Nominal")
    txt_ajustado(ax, 64, y0 + 2 * 254 + 22,
        "Poblaci\u00f3n de 65 a\u00f1os y m\u00e1s registrada en el Padr\u00f3n Electoral y "
        "la Lista Nominal.", 22)
    pie(ax, datos["corte"], 5, "PE_RE y PE_SEX", sc)
    return guardar(fig, carpeta, "05_mayores_64.jpg")


def barra_origen(ax, x, y, ancho, alto, datos, prefijo, etiqueta, total, nombre_ent):
    caja(ax, x, y, ancho, alto, BLANCO, r=26, borde=LINEA, lw=2)
    txt(ax, x + 34, y + 22, etiqueta, 25, MUTED, bold=True)
    nativo = datos[f"nat_{prefijo}"]
    foraneo = datos[f"for_{prefijo}"]
    otros = datos[f"hij_{prefijo}"] + datos[f"natural_{prefijo}"]
    # barra apilada 100 %
    bx, by, bw, bh = x + 34, y + 68, ancho - 68, 42
    partes = [(nativo, PURPURA), (foraneo, AMBAR), (otros, "#94A3B8")]
    acc = bx
    for valor, color in partes:
        w = bw * valor / total if total else 0
        if w > 0:
            ax.add_patch(Rectangle((acc, by), w, bh, facecolor=color, edgecolor="none"))
        acc += w
    ax.add_patch(FancyBboxPatch((bx, by), bw, bh,
                                boxstyle="round,pad=0,rounding_size=6",
                                facecolor="none", edgecolor=LINEA, linewidth=2))
    # filas de detalle
    renglones = [
        (f"Nativas ({nombre_ent})", nativo, PURPURA),
        ("For\u00e1neas (otra entidad)", foraneo, AMBAR),
        ("Otros (hijo de padres mexicanos / naturalizado)", otros, "#94A3B8"),
    ]
    yy = y + 142
    for nombre, valor, color in renglones:
        ax.add_patch(Rectangle((x + 34, yy + 10), 18, 18, facecolor=color, edgecolor="none"))
        txt(ax, x + 64, yy, nombre, 19 if "Otros" not in nombre else 17, SLATE,
            semi=True)
        txt(ax, x + ancho - 34, yy, f"{pct(valor, total)}  \u00b7  {num(valor)}", 20,
            SLATE, bold=True, ha="right")
        yy += 36


def tarjeta_origen(datos: dict, sc: dict, carpeta: Path) -> Path:
    fig, ax = lienzo(sc)
    y = encabezado_sabias(ax, [
        f"as\u00ed se reparten las personas {sc['de_lugar']}",
        "entre nativas y for\u00e1neas, en Padr\u00f3n y Lista Nominal:",
    ])
    y0 = max(y + 24, 344)
    barra_origen(ax, 64, y0, 952, 266, datos, "padron",
                 "PADR\u00d3N ELECTORAL", datos["padron"], sc["nombre_ent"])
    barra_origen(ax, 64, y0 + 284, 952, 266, datos, "lista",
                 "LISTA NOMINAL", datos["lista"], sc["nombre_ent"])
    txt_ajustado(ax, 64, y0 + 570,
        f"Nativa = nacida en {sc['nombre_ent']}; for\u00e1nea = nacida en otra entidad. "
        "\u201cOtros\u201d = hijo de padres mexicanos y naturalizado.",
        20)
    pie(ax, datos["corte"], 6, "PE_EO y PE_SEX", sc)
    return guardar(fig, carpeta, "06_nativos_foraneos.jpg")


# ------------------------------------------------------------ principal
def limpiar_carpeta_tarjetas(raiz: Path):
    if not raiz.exists():
        return
    for elemento in raiz.iterdir():
        if elemento.is_dir():
            shutil.rmtree(elemento)
        else:
            elemento.unlink()


def validar_secciones(conn: sqlite3.Connection, corte: str, entidad: int,
                      distrito: int | None, incluir_extranjero: bool,
                      datos: dict):
    tabla = f"padron_{corte[:4]}_{corte[4:6]}_{corte[6:8]}" if es_fecha(corte) else None
    if not (tabla and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (tabla,)).fetchone()):
        return
    if distrito:
        cond, args = "CLAVE_ENTIDAD=? AND CLAVE_DISTRITO=?", (entidad, distrito)
    elif incluir_extranjero:
        cond, args = "CLAVE_ENTIDAD=?", (entidad,)
    else:
        cond, args = "CLAVE_ENTIDAD=? AND CLAVE_DISTRITO != 0", (entidad,)
    secc = conn.execute(
        f"SELECT COALESCE(SUM(PADRON_ELECTORAL),0), COALESCE(SUM(LISTA_NOMINAL),0) "
        f"FROM {tabla} WHERE {cond}", args).fetchone()
    if tuple(secc) != (datos["padron"], datos["lista"]):
        raise ValueError(f"El corte {corte} no cuadra con {tabla}: "
                         f"{tuple(secc)} vs ({datos['padron']}, {datos['lista']})")


def obtener_datos(conn: sqlite3.Connection, corte: str, base: str, entidad: int,
                  distrito: int | None = None, incluir_extranjero: bool = False):
    corte = normalizar_corte(corte)
    base = normalizar_corte(base)
    datos = leer(conn, corte, entidad, distrito, incluir_extranjero)
    datos_base = leer(conn, base, entidad, distrito, incluir_extranjero)
    pef = leer(conn, CORTE_PEF, entidad, distrito, incluir_extranjero)
    validar_secciones(conn, corte, entidad, distrito, incluir_extranjero, datos)
    return corte, datos, datos_base, pef


def construir(datos: dict, datos_base: dict, pef: dict, entidad: int,
              distrito: int | None, incluir_extranjero: bool, carpeta: Path):
    sc = ambito(entidad, distrito, incluir_extranjero)
    rutas = [
        tarjeta_cifras(datos, sc, carpeta),
        tarjeta_comparativa(datos, datos_base, sc, carpeta),
        tarjeta_pef(datos, pef, sc, carpeta),
        tarjeta_jovenes(datos, pef, sc, carpeta),
        tarjeta_mayores(datos, pef, sc, carpeta),
        tarjeta_origen(datos, sc, carpeta),
    ]
    return sc, rutas


def generar_infografias(corte: str, base: str, entidad: int,
                        distrito: int | None = None,
                        incluir_extranjero: bool = False):
    """Devuelve (tarjetas, sc, datos) con tarjetas = [(nombre, bytes_jpg), ...]."""
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        corte, datos, datos_base, pef = obtener_datos(
            conn, corte, base, entidad, distrito, incluir_extranjero)
    finally:
        conn.close()
    with tempfile.TemporaryDirectory(prefix="tarjetas_derfe_") as tmp:
        sc, rutas = construir(datos, datos_base, pef, entidad, distrito,
                              incluir_extranjero, Path(tmp))
        tarjetas = [(ruta.name, ruta.read_bytes()) for ruta in rutas]
    return tarjetas, sc, datos


def empaquetar_zip(tarjetas):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nombre, contenido in tarjetas:
            zf.writestr(nombre, contenido)
    return buf.getvalue()


def main():
    p = argparse.ArgumentParser(description="Genera tarjetas para Facebook del Monitor DERFE")
    p.add_argument("--corte", default=None, help="Corte principal; por omision el ultimo semanal")
    p.add_argument("--base", default=None, help="Corte base para la comparativa; por omision el anterior")
    p.add_argument("--entidad", type=int, default=20)
    p.add_argument("--distrito", default="3",
                   help="Distrito (por omision 3); usa 0 o 'todos' para toda la entidad")
    p.add_argument("--incluir-extranjero", action="store_true",
                   help="Con toda la entidad, incluir residentes en el extranjero (ID 0)")
    p.add_argument("--salida", default=None)
    p.add_argument("--sin-abrir", action="store_true")
    args = p.parse_args()

    texto_distrito = str(args.distrito).strip().lower()
    distrito = None if texto_distrito in ("0", "todos", "all") else int(texto_distrito)
    incluir_extranjero = bool(args.incluir_extranjero and not distrito)

    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    corte = normalizar_corte(args.corte) if args.corte else ultimo_corte(conn)
    base = normalizar_corte(args.base) if args.base else corte_anterior(conn, corte)
    if not base:
        raise SystemExit("No se pudo determinar el corte base; usa --base.")
    if not (BASE_DIR / "logo_ine.png").exists():
        raise SystemExit("Falta logo_ine.png")

    try:
        corte, datos, datos_base, pef = obtener_datos(
            conn, corte, base, args.entidad, distrito, incluir_extranjero)
    except ValueError as error:
        raise SystemExit(str(error))

    raiz = BASE_DIR / "tarjetas_facebook"
    if args.salida:
        carpeta = Path(args.salida)
        carpeta.mkdir(parents=True, exist_ok=True)
    else:
        limpiar_carpeta_tarjetas(raiz)
        carpeta = raiz / corte
        carpeta.mkdir(parents=True, exist_ok=True)

    sc, rutas = construir(datos, datos_base, pef, args.entidad, distrito,
                          incluir_extranjero, carpeta)
    (carpeta / f"cifras_{corte}.json").write_text(
        json.dumps({"corte": datos, "base": datos_base, "pef_2024": pef,
                    "alcance": {"entidad": args.entidad, "distrito": distrito,
                                "incluye_extranjero": incluir_extranjero},
                    "tablas": {"padron_lista": "PE_SEX.PADRON_ELECTORAL/LISTA_NOMINAL",
                               "edades": "PE_RE.PE_JOVENES_18_19/LNE_JOVENES_18_19/PE_MAS_DE_65/LNE_MAS_DE_65",
                               "origen": "PE_EO.PADRON_*/LISTA_*"}},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    preview = abrir_preview(carpeta, corte, sc)

    print(f"Corte {corte} (base {base}) · {sc['pie']}")
    print(f"  Padrón {num(datos['padron'])} · Lista {num(datos['lista'])}")
    print(f"  Jóvenes 18-19: padrón {num(datos['jov_padron'])}, lista {num(datos['jov_lista'])}")
    print(f"  Mayores 64 (65+): padrón {num(datos['may_padron'])}, lista {num(datos['may_lista'])}")
    print(f"  Nativos/foráneos padrón: {pct(datos['nat_padron'], datos['padron'])} / "
          f"{pct(datos['for_padron'], datos['padron'])}")
    print(f"  Nativos/foráneos lista: {pct(datos['nat_lista'], datos['lista'])} / "
          f"{pct(datos['for_lista'], datos['lista'])}")
    for ruta in rutas:
        print("  ", ruta)
    print("  ", preview)
    if not args.sin_abrir:
        try:
            webbrowser.open(preview.as_uri())
        except Exception as error:
            print("  No se pudo abrir el navegador:", error)


if __name__ == "__main__":
    main()
