import os
from datetime import date
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, Paragraph, Spacer
from reportlab.lib.styles import ParagraphStyle
from utils.pdf_utils import (
    PageNumCanvas,
    BN_NEGRO,
    BN_TOTAL_BG,
    pdf_escape,
    parse_monto,
    obtener_meta_institucional,
    obtener_margenes_editorial,
    crear_estilos_tabla_bn,
    construir_hoja_resumen_bn,
)


def iniciar_reporte(datos, direccion, colWidths, nombre, encabezados, orientacion, columna):
    if str(direccion).lower().endswith(".pdf"):
        pathpdf = direccion
    else:
        today = date.today()
        pdf_name = str(nombre).strip() + "_" + today.strftime("%d_%m_%Y") + ".pdf"
        pathpdf = os.path.join(direccion, pdf_name)

    os.makedirs(os.path.dirname(os.path.abspath(pathpdf)), exist_ok=True)

    page_size = A4 if orientacion == 1 else landscape(A4)
    m = obtener_margenes_editorial(orientacion)
    doc = SimpleDocTemplate(
        pathpdf,
        pagesize=page_size,
        rightMargin=m["right"],
        leftMargin=m["left"],
        topMargin=m["top"],
        bottomMargin=m["bottom"],
    )

    ancho_util = float(page_size[0]) - m["left"] - m["right"]
    if colWidths and sum(colWidths) > 0:
        factor = ancho_util / float(sum(colWidths))
        col_widths_final = [round(w * factor, 1) for w in colWidths]
    else:
        col_widths_final = colWidths
    ancho_tabla = float(sum(col_widths_final)) if col_widths_final else ancho_util

    entidad, ruc, _fecha_inv, subtitulo = obtener_meta_institucional()

    col_num_inicio = int(columna or 1)
    tiene_totales = bool(datos) and str(datos[-1][0] or "").strip().upper().startswith("TOTAL")
    filas_detalle = datos[:-1] if tiene_totales else list(datos)

    kpi_items = [("GRUPOS / FILAS", f"{len(filas_detalle):,}")]
    if tiene_totales:
        fila_tot = datos[-1]
        for idx_c in range(col_num_inicio, min(len(encabezados), len(fila_tot))):
            if len(kpi_items) >= 5:
                break
            etq = str(encabezados[idx_c] or "").replace("\n", " ").strip().upper()
            val = str(fila_tot[idx_c] if fila_tot[idx_c] is not None else "").strip()
            if etq and val:
                kpi_items.append((etq, val))

    # Top elementos por primera columna numérica para la Hoja Resumen (Página 1)
    resumen_top = []
    if filas_detalle and col_num_inicio < len(encabezados):
        total_prim = sum(parse_monto(r[col_num_inicio]) for r in filas_detalle if len(r) > col_num_inicio) or 1.0
        for r in filas_detalle:
            nom_r = " — ".join(
                str(r[i] or "").strip() for i in range(min(col_num_inicio, len(r))) if str(r[i] or "").strip()
            ) or "(Sin descripción)"
            v_prim = parse_monto(r[col_num_inicio] if len(r) > col_num_inicio else 0)
            pct_r = f"{(v_prim * 100.0 / total_prim):.1f}%"
            resumen_top.append((nom_r, int(round(v_prim)), pct_r))
        resumen_top.sort(key=lambda x: x[1], reverse=True)

    etq_col_prim = str(encabezados[col_num_inicio] if col_num_inicio < len(encabezados) else "Total").replace("\n", " ").strip()

    elements = construir_hoja_resumen_bn(
        titulo=str(nombre or "ANÁLISIS DE INVENTARIO").strip(),
        subtitulo=subtitulo,
        entidad=entidad,
        ruc=ruc,
        ancho_total=ancho_tabla,
        kpi_items=kpi_items,
        resumen_grupos=resumen_top,
        titulo_resumen_grupos=f"PRINCIPALES GRUPOS POR {etq_col_prim.upper()}",
        encabezados_grupos=("N°", "Grupo / Descripción", etq_col_prim, "%"),
        nota_pie="A partir de la Página 2 se presenta la tabla analítica completa con todos los indicadores.",
        agregar_salto_pagina=True,
        hAlign="CENTER",
    )

    # Página 2+: Tabla analítica completa (la cabecera fija la dibuja PageNumCanvas)
    st_hdr = ParagraphStyle(name="An_Hdr", fontName="Helvetica-Bold", fontSize=7.4, leading=8.8, alignment=1, textColor=BN_NEGRO)
    st_left = ParagraphStyle(name="An_L", fontName="Helvetica", fontSize=7.5, leading=8.8, alignment=0, textColor=BN_NEGRO)
    st_right = ParagraphStyle(name="An_R", fontName="Helvetica", fontSize=7.5, leading=8.8, alignment=2, textColor=BN_NEGRO)
    st_tot_c = ParagraphStyle(name="An_TC", fontName="Helvetica-Bold", fontSize=7.8, leading=9.2, alignment=1, textColor=BN_NEGRO)
    st_tot_r = ParagraphStyle(name="An_TR", fontName="Helvetica-Bold", fontSize=7.8, leading=9.2, alignment=2, textColor=BN_NEGRO)

    enc_par = [Paragraph(pdf_escape(str(h or "")).replace("\n", "<br/>"), st_hdr) for h in encabezados]

    table_data = []
    for row_idx, row in enumerate(datos):
        es_tot = tiene_totales and (row_idx == len(datos) - 1)
        row_data = []
        for index, cell in enumerate(row):
            txt = pdf_escape(cell)
            if es_tot:
                row_data.append(Paragraph(txt, st_tot_c if index < col_num_inicio else st_tot_r))
            else:
                row_data.append(Paragraph(txt, st_left if index < col_num_inicio else st_right))
        table_data.append(row_data)

    tabla = [enc_par] + table_data

    estilos = crear_estilos_tabla_bn(
        header_row=0,
        total_rows=len(tabla),
        zebra=True,
        skip_last_row_zebra=tiene_totales,
    )

    if tiene_totales and len(tabla) > 1:
        last_i = len(tabla) - 1
        span_end = max(0, col_num_inicio - 1)
        estilos.extend([
            ("SPAN", (0, last_i), (span_end, last_i)),
            ("BACKGROUND", (0, last_i), (-1, last_i), BN_TOTAL_BG),
            ("LINEABOVE", (0, last_i), (-1, last_i), 0.9, BN_NEGRO),
            ("LINEBELOW", (0, last_i), (-1, last_i), 1.4, BN_NEGRO),
            ("TOPPADDING", (0, last_i), (-1, last_i), 4),
            ("BOTTOMPADDING", (0, last_i), (-1, last_i), 4),
        ])

    t = Table(tabla, colWidths=col_widths_final, repeatRows=1, style=estilos, hAlign="CENTER")
    elements.append(t)

    footer_lbl = f"{entidad} — {str(nombre or 'Análisis de Inventario').strip()}"
    header_info = {
        "titulo": str(nombre or "ANÁLISIS DE INVENTARIO").strip(),
        "subtitulo": subtitulo,
        "entidad": entidad,
        "ruc": ruc,
    }

    def create_canvas(*args, **kwargs):
        return PageNumCanvas(
            *args,
            orientacion=orientacion,
            footer_style="editorial",
            footer_label=footer_lbl,
            header_info=header_info,
            **kwargs,
        )

    doc.build(elements, canvasmaker=create_canvas)
    return pathpdf
