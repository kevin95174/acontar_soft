import os
from datetime import date, datetime
from xml.sax.saxutils import escape as _xml_escape
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, Spacer, PageBreak
from reportlab.graphics.shapes import Drawing, Rect
from utils.config_utils import ConfigUtils


# ==============================================================================
# PALETA EDITORIAL B/N (ALTA LEGIBILIDAD EN PANTALLA, LÁSER B/N Y FOTOCOPIA)
# ==============================================================================
BN_NEGRO = colors.HexColor("#111827")
BN_GRIS_OSCURO = colors.HexColor("#374151")
BN_GRIS_TEXTO = colors.HexColor("#4B5563")
BN_BORDE_EXT = colors.HexColor("#1F2937")
BN_BORDE_INT = colors.HexColor("#9CA3AF")
BN_BORDE_SUAVE = colors.HexColor("#B8BFC9")
BN_HEADER_BG = colors.HexColor("#E6E8EB")
BN_GROUP_BG = colors.HexColor("#ECEEF1")
BN_SUBTOTAL_BG = colors.HexColor("#F2F4F6")
BN_TOTAL_BG = colors.HexColor("#DFE3E8")
BN_ZEBRA_BG = colors.HexColor("#F7F8F9")
BN_BLANCO = colors.white

# ==============================================================================
# PALETA CORPORATIVA A COLOR (#E30613) — SOBRIA, EJECUTIVA Y DE ALTO CONTRASTE
# ==============================================================================
COLOR_BRAND_RED = colors.HexColor("#E30613")
COLOR_BRAND_DARK = colors.HexColor("#B90510")
COLOR_BRAND_TEXT = colors.HexColor("#991B1B")
COLOR_BRAND_SOFT = colors.HexColor("#FFF5F5")
COLOR_BRAND_GROUP = colors.HexColor("#FEF2F2")
COLOR_BRAND_SUBTOTAL = colors.HexColor("#FDF2F2")
COLOR_BRAND_TOTAL = colors.HexColor("#FDE8E8")
COLOR_BRAND_ZEBRA = colors.HexColor("#FAF7F7")
COLOR_BRAND_BORDER = colors.HexColor("#C81E1E")
COLOR_BRAND_GRID = colors.HexColor("#E5D0D0")


def es_modo_color(modo_color: str = "bn") -> bool:
    """Retorna True cuando se solicita generación en modo color corporativo (#E30613)."""
    return str(modo_color or "bn").strip().lower() in ("color", "corporativo", "rojo", "brand", "true", "1")


def obtener_paleta_pdf(modo_color: str = "bn") -> dict:
    """
    Devuelve la paleta unificada de colores ReportLab para generación PDF en:
    - `'bn'` (por defecto): escala de grises editorial para impresión láser B/N.
    - `'color'` (Estilo A — Editorial Suizo): lienzo limpio blanco/gris perla con
      el color corporativo #E30613 usado solo como acento estructural (líneas guía,
      filete izquierdo de sección, barras de proporción y numeración), evitando
      bloques rojos sólidos o connotación de alerta/peligro.
    """
    if es_modo_color(modo_color):
        return {
            "es_color": True,
            "accent": COLOR_BRAND_RED,
            "accent_dark": COLOR_BRAND_DARK,
            "text": BN_NEGRO,
            "text_muted": BN_GRIS_TEXTO,
            "header_bg": colors.HexColor("#F1F5F9"),
            "header_fg": BN_NEGRO,
            "header_line": COLOR_BRAND_RED,
            "group_bg": colors.HexColor("#F8FAFC"),
            "group_fg": BN_NEGRO,
            "group_line": BN_BORDE_EXT,
            "subtotal_bg": colors.HexColor("#F8FAFC"),
            "total_bg": colors.HexColor("#F1F5F9"),
            "total_fg": BN_NEGRO,
            "total_line": COLOR_BRAND_RED,
            "zebra_bg": colors.HexColor("#F9FAFB"),
            "borde_ext": colors.HexColor("#6B7280"),
            "borde_int": colors.HexColor("#D1D5DB"),
            "kpi_bg": BN_BLANCO,
            "kpi_val_hex": "#111827",
            "kpi_lbl_hex": "#4B5563",
            "kpi_top_line": COLOR_BRAND_RED,
            "bar_fill": COLOR_BRAND_RED,
            "bar_stroke": colors.HexColor("#9CA3AF"),
            "crit_hex": "#111827",
            "page_num_color": COLOR_BRAND_RED,
            "header_divider": COLOR_BRAND_RED,
        }
    return {
        "es_color": False,
        "accent": BN_NEGRO,
        "accent_dark": BN_NEGRO,
        "text": BN_NEGRO,
        "text_muted": BN_GRIS_TEXTO,
        "header_bg": BN_HEADER_BG,
        "header_fg": BN_NEGRO,
        "header_line": BN_NEGRO,
        "group_bg": BN_GROUP_BG,
        "group_fg": BN_NEGRO,
        "group_line": BN_NEGRO,
        "subtotal_bg": BN_SUBTOTAL_BG,
        "total_bg": BN_TOTAL_BG,
        "total_fg": BN_NEGRO,
        "total_line": BN_NEGRO,
        "zebra_bg": BN_ZEBRA_BG,
        "borde_ext": BN_BORDE_EXT,
        "borde_int": BN_BORDE_INT,
        "kpi_bg": BN_BLANCO,
        "kpi_val_hex": "#111827",
        "kpi_lbl_hex": "#4B5563",
        "kpi_top_line": BN_BORDE_EXT,
        "bar_fill": BN_GRIS_OSCURO,
        "bar_stroke": BN_GRIS_OSCURO,
        "crit_hex": "#111827",
        "page_num_color": BN_NEGRO,
        "header_divider": BN_NEGRO,
    }

ESTADOS_CRITICOS_BN = {"MALO", "CHATARRA", "RAEE", "M", "C", "A", "DESUSO", "D"}

VALORES_GENERICOS_OMITIR = {
    "", "NONE", "NULL", "S/M", "S/S", "S/T", "S/D", "S/C", "S/N",
    "N/A", "NA", "-", "--", ".", "0",
    "SIN MARCA", "SIN MODELO", "SIN SERIE", "SIN TIPO", "SIN COLOR", "SIN DIMENSION", "SIN DIMENSIÓN",
}

_MAP_EST_CORTO = {
    "BUENO": "B", "B": "B",
    "REGULAR": "R", "R": "R",
    "MALO": "M", "M": "M",
    "NUEVO": "N", "N": "N",
    "CHATARRA": "C", "C": "C",
    "RAEE": "A", "A": "A",
}

_MAP_SIT_CORTO = {
    "USO": "U", "EN USO": "U", "U": "U",
    "DESUSO": "D", "EN DESUSO": "D", "D": "D",
}


def limpiar_detalles_tecnicos_bn(
    marca="",
    modelo="",
    serie="",
    color="",
    tipo="",
    dimension="",
    vacio_texto="—",
) -> str:
    """
    Construye una cadena compacta de especificaciones técnicas omitiendo valores vacíos
    o genéricos (S/M, S/S, S/T, S/D, S/C, N/A) para ahorrar espacio y hojas al imprimir.
    """
    pares = [
        ("Mar", marca),
        ("Mod", modelo),
        ("Ser", serie),
        ("Tip", tipo),
        ("Col", color),
        ("Dim", dimension),
    ]
    partes = []
    for pref, val in pares:
        txt = str(val if val is not None else "").strip()
        if txt.upper() in VALORES_GENERICOS_OMITIR:
            continue
        partes.append(f"{pref}: {txt}")
    return " · ".join(partes) if partes else vacio_texto


def abreviar_estado_situacion(estado="", situacion="") -> tuple[str, bool]:
    """
    Compacta Estado y Situación a formato breve (ej. 'B / U', 'M / D') y retorna
    (texto_compacto, es_critico) para resaltar excepciones en negrita B/N.
    """
    est_raw = str(estado or "").strip().upper()
    sit_raw = str(situacion or "").strip().upper()
    est_c = _MAP_EST_CORTO.get(est_raw, est_raw[:4] if est_raw else "")
    sit_c = _MAP_SIT_CORTO.get(sit_raw, sit_raw[:1] if sit_raw else "")
    es_critico = (est_c in ("M", "C", "A")) or (sit_c == "D")
    if est_c and sit_c:
        return f"{est_c} / {sit_c}", es_critico
    if est_c:
        return est_c, es_critico
    if sit_c:
        return sit_c, es_critico
    return "—", False


def obtener_margenes_editorial(orientacion: int = 0) -> dict:
    """
    Márgenes calibrados para impresión B/N, anillado/archivado y sellos V°B°:
    - Horizontal (orientacion=0): anillado en el BORDE SUPERIOR
        * anillado_top: 42 pt (~15 mm) libres desde el borde superior antes del logo/título
        * top:         108 pt (~38 mm) = 15 mm anillado + 19 mm cabecera fija + 4 mm respiro
        * left/right:   36 pt (~12.7 mm) simétricos
        * bottom:       72 pt (~25.4 mm) = pie de página + franja limpia para sellos V°B°
    - Vertical (orientacion=1): anillado/archivado en el BORDE IZQUIERDO
        * left:         58 pt (~20.5 mm) zona de anillado/perforado izquierdo
        * right:        34 pt (~12 mm)
        * anillado_top: 14 pt (~5 mm)
        * top:          84 pt (~29.6 mm) cabecera fija
        * bottom:       78 pt (~27.5 mm) pie + zona sellos V°B°
    """
    if orientacion == 1:
        return {"left": 58.0, "right": 34.0, "top": 84.0, "bottom": 78.0, "anillado_top": 14.0}
    return {"left": 36.0, "right": 36.0, "top": 108.0, "bottom": 72.0, "anillado_top": 42.0}


def construir_hoja_resumen_bn(
    titulo: str,
    subtitulo: str,
    entidad: str,
    ancho_total: float,
    kpi_items: list[tuple[str, str]],
    ruc: str = "",
    filtros_resumen: list[tuple[str, str]] | None = None,
    dist_estado: list[tuple[str, int]] | None = None,
    dist_secundaria: list[tuple[str, int]] | None = None,
    titulo_dist_secundaria: str = "DISTRIBUCIÓN POR SITUACIÓN",
    resumen_grupos: list[tuple] | None = None,
    titulo_resumen_grupos: str = "RESUMEN CONSOLIDADO POR GRUPO",
    encabezados_grupos: tuple | None = None,
    nota_pie: str = "",
    agregar_salto_pagina: bool = True,
    hAlign: str = "CENTER",
    incluir_encabezado_interno: bool = False,
    modo_color: str = "bn",
) -> list:
    """
    Construye una Página 1 completa de Hoja de Resumen Ejecutivo en estilo Editorial B/N
    o Color Corporativo (#E30613) según `modo_color`.
    Cuando `incluir_encabezado_interno=False` (por defecto con cabecera fija en PageNumCanvas),
    el Logo + Título + Entidad los dibuja PageNumCanvas en la banda superior reservada sin solaparse jamás.
    """
    pal = obtener_paleta_pdf(modo_color)
    flujo = []

    if incluir_encabezado_interno:
        flujo.append(
            crear_encabezado_editorial_bn(
                titulo=titulo,
                subtitulo=f"{subtitulo}  —  RESUMEN EJECUTIVO",
                entidad=entidad,
                ruc=ruc,
                ancho_total=ancho_total,
                hAlign=hAlign,
                modo_color=modo_color,
            )
        )
        flujo.append(Spacer(1, 6))
    else:
        # Sub-banda discreta identificando que la Página 1 es el Resumen Ejecutivo
        st_tag_res = ParagraphStyle(
            name="Res_BannerTag",
            fontName="Helvetica-Bold",
            fontSize=8.0,
            leading=10.0,
            alignment=0,
            textColor=pal["group_fg"],
        )
        tag_style = [
            ("BACKGROUND", (0, 0), (-1, -1), pal["group_bg"]),
            ("BOX", (0, 0), (-1, -1), 0.6, pal["borde_ext"]),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ]
        if pal["es_color"]:
            tag_style.append(("LINEBEFORE", (0, 0), (0, -1), 2.5, pal["accent"]))
        flujo.append(
            Table(
                [[Paragraph("RESUMEN EJECUTIVO DEL REPORTE", st_tag_res)]],
                colWidths=[ancho_total],
                hAlign=hAlign,
                style=tag_style,
            )
        )
        flujo.append(Spacer(1, 6))

    # Banda opcional de filtros aplicados
    if filtros_resumen:
        partes = [f"<b>{pdf_escape(k)}:</b> {pdf_escape(v)}" for k, v in filtros_resumen if v]
        if partes:
            st_flt = ParagraphStyle(
                name="Res_Filtros",
                fontName="Helvetica",
                fontSize=7.4,
                leading=9.2,
                textColor=BN_NEGRO,
            )
            flujo.append(
                Table(
                    [[Paragraph("<b>Filtros aplicados:</b>  " + "  |  ".join(partes), st_flt)]],
                    colWidths=[ancho_total],
                    hAlign=hAlign,
                    style=[
                        ("BACKGROUND", (0, 0), (-1, -1), BN_BLANCO),
                        ("BOX", (0, 0), (-1, -1), 0.6, pal["borde_int"]),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ],
                )
            )
            flujo.append(Spacer(1, 8))

    # Tarjetas KPI principales
    if kpi_items:
        flujo.append(crear_bloque_kpi_bn(kpi_items, ancho_total=ancho_total, hAlign=hAlign, modo_color=modo_color))
        flujo.append(Spacer(1, 10))

    st_sec = ParagraphStyle(name="Res_Sec", fontName="Helvetica-Bold", fontSize=8.0, leading=9.8, textColor=pal["group_fg"])
    st_th = ParagraphStyle(name="Res_TH", fontName="Helvetica-Bold", fontSize=7.2, leading=8.6, alignment=1, textColor=pal["header_fg"])
    st_td_l = ParagraphStyle(name="Res_TDL", fontName="Helvetica", fontSize=7.2, leading=8.6, alignment=0, textColor=BN_NEGRO)
    st_td_c = ParagraphStyle(name="Res_TDC", fontName="Helvetica", fontSize=7.2, leading=8.6, alignment=1, textColor=BN_NEGRO)
    st_td_r = ParagraphStyle(name="Res_TDR", fontName="Helvetica", fontSize=7.2, leading=8.6, alignment=2, textColor=BN_NEGRO)
    st_tot_l = ParagraphStyle(name="Res_TotL", fontName="Helvetica-Bold", fontSize=7.4, leading=8.8, alignment=0, textColor=pal["total_fg"])
    st_tot_r = ParagraphStyle(name="Res_TotR", fontName="Helvetica-Bold", fontSize=7.4, leading=8.8, alignment=2, textColor=pal["total_fg"])

    def _tabla_dist(titulo_box: str, pares: list[tuple[str, int]], ancho_box: float) -> Table:
        total_d = sum(int(v or 0) for _, v in pares) or 1
        w_nom = round(ancho_box * 0.44, 1)
        w_cnt = round(ancho_box * 0.16, 1)
        w_pct = round(ancho_box * 0.16, 1)
        w_bar = round(ancho_box - w_nom - w_cnt - w_pct, 1)

        filas_d = [
            [Paragraph(pdf_escape(titulo_box), st_sec), "", "", ""],
            [
                Paragraph("Categoría", st_th),
                Paragraph("Cant.", st_th),
                Paragraph("%", st_th),
                Paragraph("Proporción", st_th),
            ],
        ]
        bar_w = max(36.0, w_bar - 10.0)
        bar_h = 6.5

        def _barra_vectorial_bn(pct_val: float) -> Drawing:
            d = Drawing(bar_w, bar_h)
            d.add(Rect(0, 0, bar_w, bar_h, fillColor=BN_BLANCO, strokeColor=pal["bar_stroke"], strokeWidth=0.5))
            fill_w = max(0.0, min(bar_w, bar_w * (pct_val / 100.0)))
            if fill_w > 0.4:
                d.add(Rect(0, 0, fill_w, bar_h, fillColor=pal["bar_fill"], strokeColor=None, strokeWidth=0))
            return d

        for cat, cnt in pares:
            c_int = int(cnt or 0)
            pct = (c_int * 100.0 / total_d) if total_d > 0 else 0.0
            filas_d.append([
                Paragraph(formatear_celda_bn(cat, resaltar_critico=True, modo_color=modo_color), st_td_l),
                Paragraph(f"{c_int:,}", st_td_r),
                Paragraph(f"{pct:.1f}%", st_td_r),
                _barra_vectorial_bn(pct),
            ])
        tot_real = sum(int(v or 0) for _, v in pares)
        filas_d.append([
            Paragraph("TOTAL", st_tot_l),
            Paragraph(f"{tot_real:,}", st_tot_r),
            Paragraph("100.0%" if tot_real > 0 else "0.0%", st_tot_r),
            Paragraph("", st_td_c),
        ])
        last_d = len(filas_d) - 1
        est_d = [
            ("SPAN", (0, 0), (-1, 0)),
            ("BACKGROUND", (0, 0), (-1, 0), pal["group_bg"]),
            ("BACKGROUND", (0, 1), (-1, 1), pal["header_bg"]),
            ("BACKGROUND", (0, last_d), (-1, last_d), pal["total_bg"]),
            ("BOX", (0, 0), (-1, -1), 0.7, pal["borde_ext"]),
            ("LINEBELOW", (0, 1), (-1, 1), 1.3 if pal["es_color"] else 1.0, pal["header_line"]),
            ("LINEABOVE", (0, last_d), (-1, last_d), 0.7, pal["borde_ext"]),
            ("LINEBELOW", (0, last_d), (-1, last_d), 1.4 if pal["es_color"] else 1.2, pal["total_line"]),
            ("INNERGRID", (0, 1), (-1, -1), 0.35, pal["borde_int"]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]
        if pal["es_color"]:
            est_d.append(("LINEBEFORE", (0, 0), (0, 0), 2.5, pal["accent"]))
        for rz in range(3, last_d, 2):
            est_d.append(("BACKGROUND", (0, rz), (-1, rz), pal["zebra_bg"]))
        return Table(filas_d, colWidths=[w_nom, w_cnt, w_pct, w_bar], style=est_d, hAlign="LEFT")

    # Bloque de distribuciones (2 tablas lado a lado o 1 centrada)
    tiene_d1 = bool(dist_estado)
    tiene_d2 = bool(dist_secundaria)
    if tiene_d1 and tiene_d2:
        gap = 12.0
        w_col = round((ancho_total - gap) / 2.0, 1)
        t1 = _tabla_dist("DISTRIBUCIÓN POR ESTADO DE CONSERVACIÓN", dist_estado, w_col)
        t2 = _tabla_dist(titulo_dist_secundaria, dist_secundaria, round(ancho_total - gap - w_col, 1))
        flujo.append(
            Table(
                [[t1, "", t2]],
                colWidths=[w_col, gap, round(ancho_total - gap - w_col, 1)],
                hAlign=hAlign,
                style=[
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ],
            )
        )
        flujo.append(Spacer(1, 10))
    elif tiene_d1:
        flujo.append(_tabla_dist("DISTRIBUCIÓN POR ESTADO DE CONSERVACIÓN", dist_estado, ancho_total))
        flujo.append(Spacer(1, 10))
    elif tiene_d2:
        flujo.append(_tabla_dist(titulo_dist_secundaria, dist_secundaria, ancho_total))
        flujo.append(Spacer(1, 10))

    # Tabla Consolidada por Grupo (ej. por Local, por Cuenta Contable, Top ubicaciones)
    if resumen_grupos:
        # Cada fila en resumen_grupos puede tener 3 elementos (nombre, cant, pct) o 4 (nombre, cant, pct, monto_str)
        n_cols_g = len(resumen_grupos[0])
        if encabezados_grupos and len(encabezados_grupos) == n_cols_g:
            hdr_g = encabezados_grupos
        elif n_cols_g == 4:
            hdr_g = ("N°", "Grupo / Concepto", "Cantidad", "Valor (S/)")
        else:
            hdr_g = ("N°", "Grupo / Concepto", "Cantidad", "%")

        # Si el caller pasó tuplas de (nombre, cant, pct) o (nombre, cant, pct, monto), normalizamos con N°
        filas_g = [
            [Paragraph(pdf_escape(titulo_resumen_grupos), st_sec)] + [""] * (n_cols_g)
        ]
        # Encabezados de tabla consolidada
        if encabezados_grupos and len(encabezados_grupos) == n_cols_g + 1:
            hdr_final = list(encabezados_grupos)
        elif n_cols_g == 4:
            hdr_final = ["N°", "Grupo / Concepto", "Cantidad", "%", "Valor (S/)"]
        elif n_cols_g == 3:
            hdr_final = ["N°", "Grupo / Concepto", "Cantidad", "%"]
        else:
            hdr_final = ["N°"] + [f"Col {i}" for i in range(1, n_cols_g + 1)]

        total_cols_tbl = len(hdr_final)
        filas_g[0] = [Paragraph(pdf_escape(titulo_resumen_grupos), st_sec)] + [""] * (total_cols_tbl - 1)
        filas_g.append([Paragraph(pdf_escape(h), st_th) for h in hdr_final])

        # Limitar visualmente a las 14 filas principales en la Hoja 1 para respetar el margen V°B° inferior
        max_filas_resumen = 14
        mostrados = list(resumen_grupos[:max_filas_resumen])
        ocultos = list(resumen_grupos[max_filas_resumen:])

        tot_cant_g = 0
        tot_monto_g = 0.0
        for idx_g, item in enumerate(mostrados, 1):
            nom_g = str(item[0] or "(Sin especificar)")
            cant_g = int(item[1] or 0)
            tot_cant_g += cant_g
            fila_out = [
                Paragraph(str(idx_g), st_td_c),
                Paragraph(pdf_escape(nom_g), st_td_l),
                Paragraph(f"{cant_g:,}", st_td_r),
            ]
            if n_cols_g >= 3:
                fila_out.append(Paragraph(pdf_escape(item[2]), st_td_r))
            if n_cols_g >= 4:
                m_val = parse_monto(item[3])
                tot_monto_g += m_val
                fila_out.append(Paragraph(f"{m_val:,.2f}", st_td_r))
            filas_g.append(fila_out)

        if ocultos:
            c_otros = sum(int(it[1] or 0) for it in ocultos)
            tot_cant_g += c_otros
            fila_ot = [
                Paragraph("—", st_td_c),
                Paragraph(f"<i>Otros ({len(ocultos):,} grupos adicionales)</i>", st_td_l),
                Paragraph(f"{c_otros:,}", st_td_r),
            ]
            if n_cols_g >= 3:
                tot_all_c = tot_cant_g or 1
                fila_ot.append(Paragraph(f"{(c_otros * 100.0 / tot_all_c):.1f}%", st_td_r))
            if n_cols_g >= 4:
                m_otros = sum(parse_monto(it[3]) for it in ocultos)
                tot_monto_g += m_otros
                fila_ot.append(Paragraph(f"{m_otros:,.2f}", st_td_r))
            filas_g.append(fila_ot)

        # Fila TOTAL de la tabla consolidada
        fila_tg = [
            Paragraph("", st_tot_l),
            Paragraph(f"TOTAL CONSOLIDADO ({len(resumen_grupos):,} grupos)", st_tot_l),
            Paragraph(f"{tot_cant_g:,}", st_tot_r),
        ]
        if n_cols_g >= 3:
            fila_tg.append(Paragraph("100.0%" if tot_cant_g > 0 else "0.0%", st_tot_r))
        if n_cols_g >= 4:
            fila_tg.append(Paragraph(f"S/ {tot_monto_g:,.2f}", st_tot_r))
        filas_g.append(fila_tg)

        if total_cols_tbl == 5:
            w_g = [30.0, round(ancho_total - 250.0, 1), 65.0, 55.0, 100.0]
        elif total_cols_tbl == 4:
            w_g = [30.0, round(ancho_total - 165.0, 1), 75.0, 60.0]
        else:
            w_each = round(ancho_total / total_cols_tbl, 1)
            w_g = [w_each] * total_cols_tbl
            w_g[-1] = round(ancho_total - sum(w_g[:-1]), 1)

        last_g = len(filas_g) - 1
        est_g = [
            ("SPAN", (0, 0), (-1, 0)),
            ("BACKGROUND", (0, 0), (-1, 0), pal["group_bg"]),
            ("BACKGROUND", (0, 1), (-1, 1), pal["header_bg"]),
            ("BACKGROUND", (0, last_g), (-1, last_g), pal["total_bg"]),
            ("BOX", (0, 0), (-1, -1), 0.8, pal["borde_ext"]),
            ("LINEBELOW", (0, 1), (-1, 1), 1.3 if pal["es_color"] else 1.1, pal["header_line"]),
            ("LINEABOVE", (0, last_g), (-1, last_g), 0.8, pal["borde_ext"]),
            ("LINEBELOW", (0, last_g), (-1, last_g), 1.4, pal["total_line"]),
            ("INNERGRID", (0, 1), (-1, -1), 0.35, pal["borde_int"]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]
        if pal["es_color"]:
            est_g.append(("LINEBEFORE", (0, 0), (0, 0), 2.5, pal["accent"]))
        for rz in range(3, last_g, 2):
            est_g.append(("BACKGROUND", (0, rz), (-1, rz), pal["zebra_bg"]))

        flujo.append(Table(filas_g, colWidths=w_g, style=est_g, hAlign=hAlign))
        flujo.append(Spacer(1, 8))

    if nota_pie:
        st_nota = ParagraphStyle(
            name="Res_Nota",
            fontName="Helvetica-Oblique",
            fontSize=6.8,
            leading=8.4,
            textColor=BN_GRIS_TEXTO,
        )
        flujo.append(Paragraph(pdf_escape(nota_pie), st_nota))

    if agregar_salto_pagina:
        flujo.append(PageBreak())

    return flujo


def pdf_escape(valor) -> str:
    """Escapa de forma segura &, < y > para ReportLab Paragraph evitando errores XML."""
    if valor is None:
        return ""
    return _xml_escape(str(valor))


def parse_monto(valor) -> float:
    """Convierte montos con comas, espacios o prefijo 'S/' a float sin lanzar excepción."""
    if valor is None:
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)
    txt = str(valor).strip()
    if not txt:
        return 0.0
    txt = txt.replace("S/", "").replace("s/", "").replace(",", "").replace(" ", "").strip()
    try:
        return float(txt)
    except Exception:
        return 0.0


def formatear_celda_bn(valor, resaltar_critico: bool = False, modo_color: str = "bn") -> str:
    """Escapa el texto y resalta estados en negrita sobria (evitando rojo de alarma en el cuerpo de datos)."""
    txt = str(valor if valor is not None else "").strip()
    esc = pdf_escape(txt)
    if resaltar_critico and txt.upper() in ESTADOS_CRITICOS_BN:
        return f"<b>{esc}</b>"
    return esc


def obtener_meta_institucional(entidad: str = None, subtitulo: str = None) -> tuple[str, str, str, str]:
    """
    Resuelve dinámicamente (entidad, ruc, fecha_inv, subtitulo_final) desde `datos_iniciales()`
    en la base de datos / configuración activa.
    """
    datos_ini = None
    try:
        from db.query import datos_iniciales
        datos_ini = datos_iniciales()
    except Exception:
        datos_ini = None

    ent_db = str(datos_ini[1]).strip() if (datos_ini and len(datos_ini) > 1 and datos_ini[1]) else ""
    campo2 = str(datos_ini[2]).strip() if (datos_ini and len(datos_ini) > 2 and datos_ini[2]) else ""
    fecha_db = str(datos_ini[3]).strip() if (datos_ini and len(datos_ini) > 3 and datos_ini[3]) else ""

    # Solo tratar campo2 como RUC si tiene 11 dígitos; si es año (ej. '2026'), usarlo como periodo
    ruc_db = campo2 if (campo2.isdigit() and len(campo2) == 11) else ""
    anio_db = campo2 if (campo2.isdigit() and len(campo2) == 4) else ""

    ent_final = str(entidad or "").strip() or ent_db or "ENTIDAD"
    if str(subtitulo or "").strip():
        sub_final = str(subtitulo).strip()
    elif fecha_db:
        sub_final = f"INVENTARIO PATRIMONIAL AL {fecha_db}"
    elif anio_db:
        sub_final = f"INVENTARIO PATRIMONIAL {anio_db}"
    else:
        sub_final = "INVENTARIO PATRIMONIAL"

    return ent_final, ruc_db, fecha_db, sub_final


def crear_encabezado_editorial_bn(
    titulo: str,
    subtitulo: str,
    entidad: str,
    ancho_total: float,
    ruc: str = "",
    hAlign: str = "CENTER",
    modo_color: str = "bn",
) -> Table:
    """
    Crea una cabecera institucional sobria apta para B/N o Color Corporativo (#E30613).
    """
    pal = obtener_paleta_pdf(modo_color)
    st_titulo = ParagraphStyle(
        name="BN_TitMain",
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=13.5,
        alignment=1,
        textColor=BN_NEGRO,
    )
    st_sub = ParagraphStyle(
        name="BN_TitSub",
        fontName="Helvetica",
        fontSize=8.5,
        leading=10.5,
        alignment=1,
        textColor=BN_GRIS_OSCURO,
    )
    st_ent = ParagraphStyle(
        name="BN_TitEnt",
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=10.5,
        alignment=1,
        textColor=BN_NEGRO,
    )

    ent_linea = f"{pdf_escape(entidad)}"
    if ruc:
        ent_linea += f"   |   RUC: {pdf_escape(ruc)}"

    filas = [
        [Paragraph(pdf_escape(str(titulo or "").strip().upper()), st_titulo)],
        [Paragraph(pdf_escape(subtitulo), st_sub)],
        [Paragraph(ent_linea, st_ent)],
    ]
    tbl = Table(
        filas,
        colWidths=[ancho_total],
        rowHeights=[18, 12, 14],
        hAlign=hAlign,
        style=[
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ("LEFTPADDING", (0, 0), (-1, -1), 85),
            ("RIGHTPADDING", (0, 0), (-1, -1), 85),
            ("LINEBELOW", (0, 2), (-1, 2), 1.4 if pal["es_color"] else 1.0, pal["header_divider"]),
            ("BOTTOMPADDING", (0, 2), (-1, 2), 4),
        ],
    )
    return tbl


def crear_bloque_kpi_bn(
    items: list[tuple[str, str]],
    ancho_total: float,
    hAlign: str = "CENTER",
    modo_color: str = "bn",
) -> Table:
    """
    Genera una tira horizontal compacta de tarjetas KPI en B/N o con acento corporativo #E30613.
    """
    if not items:
        return Table([[""]], colWidths=[ancho_total], hAlign=hAlign)

    pal = obtener_paleta_pdf(modo_color)
    st_val = ParagraphStyle(
        name="BN_KpiVal",
        fontName="Helvetica-Bold",
        fontSize=8.8,
        leading=10.5,
        alignment=1,
        textColor=BN_NEGRO,
    )

    n = len(items)
    col_w = [round(ancho_total / float(n), 2)] * n
    col_w[-1] = round(ancho_total - sum(col_w[:-1]), 2)

    lbl_hex = pal["kpi_lbl_hex"]
    val_hex = pal["kpi_val_hex"]
    fila_celdas = [
        Paragraph(
            f"<font size=6 color='{lbl_hex}'>{pdf_escape(etq)}</font><br/>"
            f"<font size=9 color='{val_hex}'><b>{pdf_escape(val)}</b></font>",
            st_val,
        )
        for etq, val in items
    ]
    kpi_style = [
        ("BACKGROUND", (0, 0), (-1, -1), pal["kpi_bg"]),
        ("BOX", (0, 0), (-1, -1), 0.7, pal["borde_ext"]),
        ("LINEBEFORE", (1, 0), (-1, -1), 0.4, pal["borde_int"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if pal["es_color"]:
        kpi_style.append(("LINEABOVE", (0, 0), (-1, 0), 1.6, pal["kpi_top_line"]))
    tbl = Table(
        [fila_celdas],
        colWidths=col_w,
        hAlign=hAlign,
        style=kpi_style,
    )
    return tbl


def crear_estilos_tabla_bn(
    header_row: int,
    total_rows: int,
    zebra: bool = True,
    skip_last_row_zebra: bool = False,
    modo_color: str = "bn",
) -> list:
    """
    Retorna comandos TableStyle estándar para tablas editoriales en B/N o Color Corporativo (#E30613).
    """
    pal = obtener_paleta_pdf(modo_color)
    estilos = [
        ("BACKGROUND", (0, header_row), (-1, header_row), pal["header_bg"]),
        ("TEXTCOLOR", (0, header_row), (-1, header_row), pal["header_fg"]),
        ("FONTNAME", (0, header_row), (-1, header_row), "Helvetica-Bold"),
        ("ALIGN", (0, header_row), (-1, header_row), "CENTER"),
        ("VALIGN", (0, header_row), (-1, -1), "MIDDLE"),
        ("BOX", (0, header_row), (-1, -1), 0.8, pal["borde_ext"]),
        ("LINEABOVE", (0, header_row), (-1, header_row), 0.8, pal["borde_ext"]),
        ("LINEBELOW", (0, header_row), (-1, header_row), 1.5 if pal["es_color"] else 1.2, pal["header_line"]),
        ("INNERGRID", (0, header_row), (-1, -1), 0.35, pal["borde_int"]),
        ("TOPPADDING", (0, header_row), (-1, header_row), 4),
        ("BOTTOMPADDING", (0, header_row), (-1, header_row), 4),
        ("TOPPADDING", (0, header_row + 1), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, header_row + 1), (-1, -1), 2.5),
        ("LEFTPADDING", (0, header_row), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, header_row), (-1, -1), 3.5),
    ]

    if zebra:
        limite = total_rows - 1 if skip_last_row_zebra else total_rows
        for r_idx in range(header_row + 2, limite, 2):
            estilos.append(("BACKGROUND", (0, r_idx), (-1, r_idx), pal["zebra_bg"]))

    return estilos


class PageNumCanvas(canvas.Canvas):

    def __init__(
        self,
        *args,
        fecha=None,
        orientacion=0,
        logo_path=None,
        mostrar_logo=True,
        logo_x=None,
        logo_y=None,
        logo_height=None,
        footer_style="classic",
        footer_label=None,
        mostrar_hora=False,
        header_info=None,
        modo_color="bn",
        **kwargs,
    ):
        canvas.Canvas.__init__(self, *args, **kwargs)
        self.pages = []
        self.fecha = fecha
        self.orientacion = orientacion
        self.logo_path = logo_path
        self.mostrar_logo = mostrar_logo
        self.logo_x = logo_x
        self.logo_y = logo_y
        self.logo_height = logo_height
        self.footer_style = footer_style
        self.footer_label = footer_label
        self.mostrar_hora = mostrar_hora
        self.header_info = header_info if isinstance(header_info, dict) else None
        self.modo_color = modo_color
        self._logo_cache_ready = False
        self._logo_imagen = None
        self._logo_w = 0.0
        self._logo_h = 46.0
        self._emitido_str = datetime.now().strftime("%d/%m/%Y %H:%M")

    def _preparar_logo_cache(self):
        """Carga el logo una única vez por documento (evita abrir config.ini y disco en cada página)."""
        if self._logo_cache_ready:
            return
        self._logo_cache_ready = True

        es_editorial = (self.footer_style == "editorial")
        default_h = 36.0 if es_editorial else 46.0
        try:
            h_pdf = float(self.logo_height) if self.logo_height is not None else default_h
        except (ValueError, TypeError):
            h_pdf = default_h
        self._logo_h = max(16.0, min(42.0 if es_editorial else 140.0, h_pdf))

        if not self.mostrar_logo:
            return

        image_path = self.logo_path
        if not image_path:
            try:
                config_instance = ConfigUtils()
                direccion = config_instance.load_config()
                image_path = direccion[1] if (direccion and len(direccion) > 1) else None
            except Exception:
                image_path = None

        if image_path and os.path.exists(image_path):
            try:
                with Image.open(image_path) as image:
                    aspect_ratio = image.width / float(image.height or 1)
                w_calc = self._logo_h * aspect_ratio
                # En modo editorial limitar ancho máximo para que un logo panorámico nunca invada el título
                if es_editorial:
                    max_logo_w = 105.0 if self.orientacion == 1 else 125.0
                    if w_calc > max_logo_w:
                        w_calc = max_logo_w
                        self._logo_h = w_calc / aspect_ratio
                self._logo_w = w_calc
                self._logo_imagen = ImageReader(image_path)
            except Exception:
                self._logo_imagen = None

    def showPage(self):
        self.pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        self._preparar_logo_cache()
        page_count = len(self.pages)
        logo_img = self._logo_imagen
        logo_w = self._logo_w
        logo_h = self._logo_h
        for page in self.pages:
            self.__dict__.update(page)
            self._logo_cache_ready = True
            self._logo_imagen = logo_img
            self._logo_w = logo_w
            self._logo_h = logo_h
            self.draw_page_number(page_count)
            canvas.Canvas.showPage(self)
        canvas.Canvas.save(self)

    def _dibujar_texto_ajustado(self, texto, x_centro, y, font_name, font_size, max_ancho, color):
        """Dibuja texto centrado ajustando ligeramente el tamaño o truncando si excede max_ancho."""
        txt = str(texto or "").strip()
        if not txt:
            return
        fs = float(font_size)
        while fs > 6.5 and self.stringWidth(txt, font_name, fs) > max_ancho:
            fs -= 0.5
        if self.stringWidth(txt, font_name, fs) > max_ancho:
            while len(txt) > 10 and self.stringWidth(txt + "...", font_name, fs) > max_ancho:
                txt = txt[:-1]
            txt = txt.rstrip() + "..."
        self.setFillColor(color)
        self.setFont(font_name, fs)
        self.drawCentredString(x_centro, y, txt)

    def draw_page_number(self, page_count):
        self._preparar_logo_cache()
        page_txt = f"Página {self._pageNumber} de {page_count}"
        page_w = float(self._pagesize[0])
        page_h = float(self._pagesize[1])

        if self.footer_style == "editorial":
            m = obtener_margenes_editorial(self.orientacion)
            left_m = m["left"]
            right_m = m["right"]
            usable_w = page_w - left_m - right_m

            self.saveState()

            # ---- 1. CABECERA FIJA RESERVADA DEBAJO DE LA ZONA DE ANILLADO SUPERIOR ----
            anill_top = float(m.get("anillado_top", 14.0))
            banda_top = page_h - anill_top
            y_linea_hdr = banda_top - 54.0
            logo_ocupado = 0.0
            if self._logo_imagen:
                lx = float(self.logo_x) if self.logo_x is not None else left_m
                # Centrar logo verticalmente dentro de la banda de cabecera (y_linea_hdr + 5 .. banda_top - 2)
                banda_bot = y_linea_hdr + 5.0
                ly_def = banda_bot + max(0.0, ((banda_top - 2.0) - banda_bot - self._logo_h) / 2.0)
                ly = float(self.logo_y) if self.logo_y is not None else ly_def
                self.drawImage(
                    self._logo_imagen,
                    lx,
                    ly,
                    width=self._logo_w,
                    height=self._logo_h,
                    mask="auto",
                )
                logo_ocupado = (lx - left_m) + self._logo_w + 10.0

            if self.header_info:
                titulo_h = str(self.header_info.get("titulo") or "").strip().upper()
                sub_h = str(self.header_info.get("subtitulo") or "").strip()
                ent_h = str(self.header_info.get("entidad") or "").strip()
                ruc_h = str(self.header_info.get("ruc") or "").strip()
                ent_linea = f"{ent_h}   |   RUC: {ruc_h}" if ruc_h else ent_h

                # Área libre real para centrar el texto sin jamás tocar el logo
                x_txt_izq = left_m + logo_ocupado
                x_txt_der = page_w - right_m
                ancho_sim = usable_w - 2.0 * logo_ocupado
                x_centro_hoja = left_m + (usable_w / 2.0)
                if ancho_sim >= 260.0:
                    x_centro = x_centro_hoja
                    max_ancho_txt = ancho_sim
                else:
                    x_centro = (x_txt_izq + x_txt_der) / 2.0
                    max_ancho_txt = max(180.0, x_txt_der - x_txt_izq - 8.0)

                self._dibujar_texto_ajustado(titulo_h, x_centro, banda_top - 18.0, "Helvetica-Bold", 10.5, max_ancho_txt, BN_NEGRO)
                self._dibujar_texto_ajustado(sub_h, x_centro, banda_top - 32.0, "Helvetica", 8.2, max_ancho_txt, BN_GRIS_OSCURO)
                self._dibujar_texto_ajustado(ent_linea, x_centro, banda_top - 45.0, "Helvetica-Bold", 8.2, max_ancho_txt, BN_NEGRO)

                # Línea divisoria inferior de la cabecera fija
                pal_c = obtener_paleta_pdf(getattr(self, "modo_color", "bn"))
                self.setStrokeColor(pal_c["header_divider"])
                self.setLineWidth(1.4 if pal_c["es_color"] else 1.0)
                self.line(left_m, y_linea_hdr, page_w - right_m, y_linea_hdr)

            # ---- 2. PIE DE PÁGINA + ZONA LIBRE DE SELLOS V°B° (y = 30 .. bottomMargin) ----
            y_linea_pie = 30.0
            y_texto_pie = 18.0
            pal_p = obtener_paleta_pdf(getattr(self, "modo_color", "bn"))

            self.setStrokeColor(pal_p["borde_int"])
            self.setLineWidth(0.5)
            self.line(left_m, y_linea_pie, page_w - right_m, y_linea_pie)

            fecha_txt = (
                f"Fecha: {self.fecha}"
                if self.fecha
                else f"Emitido: {self._emitido_str}"
            )
            self.setFillColor(BN_GRIS_OSCURO)
            self.setFont("Helvetica", 7.5)
            self.drawString(left_m, y_texto_pie, fecha_txt)

            if self.footer_label:
                lbl_c = str(self.footer_label).strip()
                max_lbl_w = max(120.0, usable_w - 220.0)
                while len(lbl_c) > 12 and self.stringWidth(lbl_c, "Helvetica", 7.3) > max_lbl_w:
                    lbl_c = lbl_c[:-1]
                if lbl_c != str(self.footer_label).strip():
                    lbl_c = lbl_c.rstrip() + "..."
                self.setFillColor(BN_GRIS_TEXTO)
                self.setFont("Helvetica", 7.3)
                self.drawCentredString(left_m + usable_w / 2.0, y_texto_pie, lbl_c)

            self.setFillColor(pal_p["page_num_color"])
            self.setFont("Helvetica-Bold", 8.0)
            self.drawRightString(page_w - right_m, y_texto_pie, page_txt)
            self.restoreState()
            return

        # Modo clásico (preservado 100% para ficha.py, ficha_vehicular.py y diseñador)
        if self._logo_imagen:
            if self.orientacion == 1:
                lx = float(self.logo_x) if self.logo_x is not None else 40.0
                ly = float(self.logo_y) if self.logo_y is not None else 780.0
            else:
                lx = float(self.logo_x) if self.logo_x is not None else 36.0
                ly = float(self.logo_y) if self.logo_y is not None else 536.0
            self.drawImage(
                self._logo_imagen,
                lx,
                ly,
                width=self._logo_w,
                height=self._logo_h,
                mask="auto",
            )

        if self.fecha:
            today = "Fecha: " + str(self.fecha)
        else:
            today = "Fecha: " + date.today().strftime("%d/%m/%Y")

        self.setFont("Helvetica", 9)
        if self.orientacion == 1:
            self.drawRightString(530, 20, page_txt)
            self.drawRightString(120, 20, today)
        else:
            self.drawRightString(800, 20, page_txt)
            self.drawRightString(120, 20, today)
