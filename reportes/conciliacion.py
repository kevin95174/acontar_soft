import os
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
    obtener_paleta_pdf,
)


def iniciar_conciliacion(reporte, encabezados, datos, colWidths, direccion, modo_color="bn"):
    pal = obtener_paleta_pdf(modo_color)
    if str(direccion).lower().endswith(".pdf"):
        pathpdf = direccion
    else:
        pdf_name = str(reporte).strip() + ".pdf"
        pathpdf = os.path.join(direccion, pdf_name)

    os.makedirs(os.path.dirname(os.path.abspath(pathpdf)), exist_ok=True)

    m = obtener_margenes_editorial(0)
    doc = SimpleDocTemplate(
        pathpdf,
        pagesize=landscape(A4),
        rightMargin=m["right"],
        leftMargin=m["left"],
        topMargin=m["top"],
        bottomMargin=m["bottom"],
    )

    ancho_util = float(landscape(A4)[0]) - m["left"] - m["right"]
    if colWidths and sum(colWidths) > 0:
        factor = ancho_util / float(sum(colWidths))
        col_widths_final = [round(w * factor, 1) for w in colWidths]
    else:
        col_widths_final = colWidths
    ancho_tabla = float(sum(col_widths_final)) if col_widths_final else ancho_util

    entidad, ruc, _fecha_inv, subtitulo = obtener_meta_institucional()

    # Detectar si la última fila corresponde a TOTALES
    tiene_totales = bool(datos) and str(datos[-1][0] or "").strip().upper().startswith("TOTAL")
    filas_detalle = datos[:-1] if tiene_totales else list(datos)

    if tiene_totales and len(datos[-1]) >= 9:
        fila_tot = datos[-1]
        val_pat = parse_monto(fila_tot[3])
        cant_pat = int(round(parse_monto(fila_tot[4])))
        val_inv = parse_monto(fila_tot[5])
        cant_inv = int(round(parse_monto(fila_tot[6])))
        val_fal = parse_monto(fila_tot[7])
        cant_fal = int(round(parse_monto(fila_tot[8])))
    else:
        val_pat = sum(parse_monto(r[3]) for r in filas_detalle if len(r) > 3)
        cant_pat = sum(int(round(parse_monto(r[4]))) for r in filas_detalle if len(r) > 4)
        val_inv = sum(parse_monto(r[5]) for r in filas_detalle if len(r) > 5)
        cant_inv = sum(int(round(parse_monto(r[6]))) for r in filas_detalle if len(r) > 6)
        val_fal = sum(parse_monto(r[7]) for r in filas_detalle if len(r) > 7)
        cant_fal = sum(int(round(parse_monto(r[8]))) for r in filas_detalle if len(r) > 8)

    pct_fis = (cant_inv * 100.0 / cant_pat) if cant_pat > 0 else 0.0
    pct_val = (val_inv * 100.0 / val_pat) if val_pat > 0 else 0.0

    kpi_items = [
        ("CUENTAS CONTABLES", f"{len(filas_detalle):,}"),
        ("REG. PATRIMONIAL", f"{cant_pat:,} bienes | S/ {val_pat:,.2f}"),
        ("INVENTARIADO", f"{cant_inv:,} bienes | S/ {val_inv:,.2f}"),
        ("FALTANTES", f"{cant_fal:,} bienes | S/ {val_fal:,.2f}"),
        ("AVANCE FÍS. / VAL.", f"{pct_fis:.1f}%  /  {pct_val:.1f}%"),
    ]

    # Resumen por cuenta (ordenado por mayor valor patrimonial) para Página 1
    cuentas_res = []
    tot_cant_ref = cant_pat or 1
    for r in filas_detalle:
        cta_nom = f"{str(r[1] if len(r) > 1 else r[0]).strip()} — {str(r[2] if len(r) > 2 else '').strip()}"
        c_p = int(round(parse_monto(r[4] if len(r) > 4 else 0)))
        v_p = parse_monto(r[3] if len(r) > 3 else 0)
        cuentas_res.append((cta_nom, c_p, f"{(c_p * 100.0 / tot_cant_ref):.1f}%", v_p))
    cuentas_res.sort(key=lambda x: x[3], reverse=True)

    elements = construir_hoja_resumen_bn(
        titulo=str(reporte or "CONCILIACIÓN DE INVENTARIO"),
        subtitulo=subtitulo,
        entidad=entidad,
        ruc=ruc,
        ancho_total=ancho_tabla,
        kpi_items=kpi_items,
        dist_estado=[("Bienes Inventariados (Ubicados)", cant_inv), ("Bienes Faltantes", cant_fal)],
        dist_secundaria=[("Valor Inventariado (S/)", int(round(val_inv))), ("Valor Faltante (S/)", int(round(val_fal)))],
        titulo_dist_secundaria="AVANCE VALORIZADO (SOLES REDONDEADOS)",
        resumen_grupos=cuentas_res,
        titulo_resumen_grupos="PRINCIPALES CUENTAS CONTABLES POR VALOR PATRIMONIAL",
        encabezados_grupos=("N°", "SubCuenta — Denominación", "Bienes Reg.", "%", "Valor Patrim. (S/)"),
        nota_pie="Página 2 en adelante muestra el cuadro completo de conciliación contable y físico por cuenta y subcuenta.",
        agregar_salto_pagina=True,
        hAlign="CENTER",
        modo_color=modo_color,
    )

    # Página 2+: Cuadro detallado completo (la cabecera fija la dibuja PageNumCanvas)
    st_hdr = ParagraphStyle(name="Con_Hdr", fontName="Helvetica-Bold", fontSize=7.2, leading=8.6, alignment=1, textColor=pal["header_fg"])
    st_left = ParagraphStyle(name="Con_L", fontName="Helvetica", fontSize=7.0, leading=8.5, alignment=0, textColor=BN_NEGRO)
    st_right = ParagraphStyle(name="Con_R", fontName="Helvetica", fontSize=7.0, leading=8.5, alignment=2, textColor=BN_NEGRO)
    st_center = ParagraphStyle(name="Con_C", fontName="Helvetica", fontSize=7.0, leading=8.5, alignment=1, textColor=BN_NEGRO)
    st_tot_c = ParagraphStyle(name="Con_TC", fontName="Helvetica-Bold", fontSize=7.4, leading=9.0, alignment=1, textColor=pal["total_fg"])
    st_tot_r = ParagraphStyle(name="Con_TR", fontName="Helvetica-Bold", fontSize=7.4, leading=9.0, alignment=2, textColor=pal["total_fg"])

    enc_par = [Paragraph(pdf_escape(str(h or "")).replace("\n", "<br/>"), st_hdr) for h in encabezados]

    table_data = []
    for row_idx, row in enumerate(datos):
        es_tot = tiene_totales and (row_idx == len(datos) - 1)
        row_data = []
        for index, cell in enumerate(row):
            txt = pdf_escape(cell)
            if es_tot:
                row_data.append(Paragraph(txt, st_tot_r if index in (3, 5, 7) else st_tot_c))
            else:
                if index in (0, 1):
                    row_data.append(Paragraph(txt, st_center))
                elif index == 2:
                    row_data.append(Paragraph(txt, st_left))
                elif index in (3, 5, 7):
                    row_data.append(Paragraph(txt, st_right))
                else:
                    row_data.append(Paragraph(txt, st_center))
        table_data.append(row_data)

    tabla = [enc_par] + table_data

    estilos = crear_estilos_tabla_bn(
        header_row=0,
        total_rows=len(tabla),
        zebra=True,
        skip_last_row_zebra=tiene_totales,
        modo_color=modo_color,
    )

    if tiene_totales and len(tabla) > 1:
        last_i = len(tabla) - 1
        estilos.extend([
            ("SPAN", (0, last_i), (2, last_i)),
            ("BACKGROUND", (0, last_i), (-1, last_i), pal["total_bg"]),
            ("LINEABOVE", (0, last_i), (-1, last_i), 0.9, pal["total_line"]),
            ("LINEBELOW", (0, last_i), (-1, last_i), 1.4, pal["total_line"]),
            ("TOPPADDING", (0, last_i), (-1, last_i), 4),
            ("BOTTOMPADDING", (0, last_i), (-1, last_i), 4),
        ])

    t = Table(tabla, colWidths=col_widths_final, repeatRows=1, style=estilos, hAlign="CENTER")
    elements.append(t)

    footer_lbl = f"{entidad} — {str(reporte or 'Conciliación de Inventario').strip()}"
    header_info = {
        "titulo": str(reporte or "CONCILIACIÓN DE INVENTARIO").strip(),
        "subtitulo": subtitulo,
        "entidad": entidad,
        "ruc": ruc,
    }

    def make_canvas(*args, **kwargs):
        return PageNumCanvas(
            *args,
            orientacion=0,
            footer_style="editorial",
            footer_label=footer_lbl,
            header_info=header_info,
            modo_color=modo_color,
            **kwargs,
        )

    doc.build(elements, canvasmaker=make_canvas)
    return pathpdf
