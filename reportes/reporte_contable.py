import os
from collections import defaultdict
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, Paragraph, Spacer, PageBreak
from reportlab.lib.styles import ParagraphStyle
from utils.pdf_utils import (
    PageNumCanvas,
    BN_NEGRO,
    BN_BORDE_EXT,
    BN_BORDE_INT,
    BN_HEADER_BG,
    BN_GROUP_BG,
    BN_SUBTOTAL_BG,
    BN_TOTAL_BG,
    BN_ZEBRA_BG,
    pdf_escape,
    parse_monto,
    obtener_meta_institucional,
    obtener_margenes_editorial,
    construir_hoja_resumen_bn,
)


def iniciar_reporte_contable(reporte, encabezados, datos, colWidths, direccion, salto_pagina_grupo=False):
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

    # Agrupar datos por cuenta contable (índice 4) preservando orden de aparición
    num_cols = len(encabezados)
    idx_cuenta = 4 if num_cols > 4 else 0
    idx_den_cuenta = 5 if num_cols > 5 else None
    idx_valor = 8 if num_cols > 8 else (num_cols - 1)

    datos_por_cuenta = defaultdict(list)
    desc_por_cuenta = {}
    monto_por_cuenta = defaultdict(float)
    total_bienes = 0
    total_general = 0.0

    for row in datos:
        cuenta = str(row[idx_cuenta] if idx_cuenta < len(row) else "").strip() or "SIN CUENTA"
        datos_por_cuenta[cuenta].append(row)
        if idx_den_cuenta is not None and idx_den_cuenta < len(row) and cuenta not in desc_por_cuenta:
            d_cta = str(row[idx_den_cuenta] or "").strip()
            if d_cta:
                desc_por_cuenta[cuenta] = d_cta
        total_bienes += 1
        m = parse_monto(row[idx_valor]) if idx_valor < len(row) else 0.0
        monto_por_cuenta[cuenta] += m
        total_general += m

    kpi_items = [
        ("CUENTAS CONTABLES", f"{len(datos_por_cuenta):,}"),
        ("TOTAL BIENES", f"{total_bienes:,}"),
        ("VALOR ADQUISICIÓN TOTAL (S/)", f"{total_general:,.2f}"),
        ("PROMEDIO POR BIEN (S/)", f"{(total_general / total_bienes):,.2f}" if total_bienes > 0 else "0.00"),
    ]

    tot_b_ref = total_bienes or 1
    resumen_cuentas = []
    for cta, filas_c in datos_por_cuenta.items():
        d_c = desc_por_cuenta.get(cta, "")
        nom_c = f"{cta} — {d_c}" if d_c else cta
        resumen_cuentas.append((nom_c, len(filas_c), f"{(len(filas_c) * 100.0 / tot_b_ref):.1f}%", monto_por_cuenta[cta]))
    resumen_cuentas.sort(key=lambda x: x[3], reverse=True)

    # Página 1: Hoja Resumen Ejecutiva Contable
    elements = construir_hoja_resumen_bn(
        titulo=str(reporte or "REPORTE CONTABLE"),
        subtitulo=subtitulo,
        entidad=entidad,
        ruc=ruc,
        ancho_total=ancho_tabla,
        kpi_items=kpi_items,
        resumen_grupos=resumen_cuentas,
        titulo_resumen_grupos="RESUMEN CONSOLIDADO POR CUENTA CONTABLE (ORDENADO POR VALOR)",
        encabezados_grupos=("N°", "Cuenta Contable — Denominación", "Bienes", "%", "Valor Adq. (S/)"),
        nota_pie="A partir de la Página 2 se presenta el detalle de bienes agrupado por cuenta contable con subtotales.",
        agregar_salto_pagina=True,
        hAlign="CENTER",
    )

    # Página 2+: Detalle por Cuenta Contable (la cabecera fija la dibuja PageNumCanvas)
    st_hdr = ParagraphStyle(name="Cont_Hdr", fontName="Helvetica-Bold", fontSize=7.0, leading=8.4, alignment=1, textColor=BN_NEGRO)
    st_left = ParagraphStyle(name="Cont_L", fontName="Helvetica", fontSize=6.8, leading=8.2, alignment=0, textColor=BN_NEGRO)
    st_center = ParagraphStyle(name="Cont_C", fontName="Helvetica", fontSize=6.8, leading=8.2, alignment=1, textColor=BN_NEGRO)
    st_right = ParagraphStyle(name="Cont_R", fontName="Helvetica", fontSize=6.8, leading=8.2, alignment=2, textColor=BN_NEGRO)
    st_group = ParagraphStyle(name="Cont_Grp", fontName="Helvetica-Bold", fontSize=7.2, leading=8.8, alignment=0, textColor=BN_NEGRO)
    st_sub_r = ParagraphStyle(name="Cont_SubR", fontName="Helvetica-Bold", fontSize=7.0, leading=8.5, alignment=2, textColor=BN_NEGRO)
    st_tot_r = ParagraphStyle(name="Cont_TotR", fontName="Helvetica-Bold", fontSize=7.8, leading=9.5, alignment=2, textColor=BN_NEGRO)

    enc_par = [Paragraph(pdf_escape(str(h or "")).replace("\n", "<br/>"), st_hdr) for h in encabezados]

    span_fin_sub = max(0, idx_valor - 1)

    def _estilo_base_cont():
        return [
            ("BACKGROUND", (0, 0), (-1, 0), BN_HEADER_BG),
            ("ALIGN", (0, 0), (-1, 0), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOX", (0, 0), (-1, -1), 0.8, BN_BORDE_EXT),
            ("LINEABOVE", (0, 0), (-1, 0), 0.9, BN_NEGRO),
            ("LINEBELOW", (0, 0), (-1, 0), 1.2, BN_NEGRO),
            ("INNERGRID", (0, 0), (-1, -1), 0.35, BN_BORDE_INT),
            ("TOPPADDING", (0, 0), (-1, 0), 4),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
            ("TOPPADDING", (0, 1), (-1, -1), 2.3),
            ("BOTTOMPADDING", (0, 1), (-1, -1), 2.3),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ]

    if salto_pagina_grupo:
        total_ctas = len(datos_por_cuenta)
        for idx_cta, (cuenta, filas) in enumerate(datos_por_cuenta.items(), 1):
            if idx_cta > 1:
                elements.append(PageBreak())

            desc_cta = desc_por_cuenta.get(cuenta, "")
            etiqueta_cta = f"Cuenta Contable: {pdf_escape(cuenta)}"
            if desc_cta:
                etiqueta_cta += f" — {pdf_escape(desc_cta)}"
            etiqueta_cta += f"   ({len(filas):,} {'bien' if len(filas) == 1 else 'bienes'})"

            tabla_c = [enc_par, [Paragraph(etiqueta_cta, st_group)] + [""] * (num_cols - 1)]
            est_c = _estilo_base_cont()
            est_c.extend([
                ("SPAN", (0, 1), (-1, 1)),
                ("BACKGROUND", (0, 1), (-1, 1), BN_GROUP_BG),
                ("LINEABOVE", (0, 1), (-1, 1), 0.8, BN_NEGRO),
                ("LINEBELOW", (0, 1), (-1, 1), 0.5, BN_BORDE_EXT),
                ("TOPPADDING", (0, 1), (-1, 1), 3.5),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 3.5),
            ])

            subtotal = 0.0
            for idx_f, row in enumerate(filas):
                row_data = []
                for index in range(num_cols):
                    cell = row[index] if index < len(row) else ""
                    if index == idx_valor:
                        monto = parse_monto(cell)
                        subtotal += monto
                        row_data.append(Paragraph(f"{monto:,.2f}", st_right))
                    elif index in (0, 1, 2, 4, 7):
                        row_data.append(Paragraph(pdf_escape(cell), st_center))
                    else:
                        row_data.append(Paragraph(pdf_escape(cell), st_left))
                if idx_f % 2 == 1:
                    est_c.append(("BACKGROUND", (0, len(tabla_c)), (-1, len(tabla_c)), BN_ZEBRA_BG))
                tabla_c.append(row_data)

            idx_s = len(tabla_c)
            fila_sub = [""] * num_cols
            fila_sub[0] = Paragraph(f"Subtotal Cuenta {pdf_escape(cuenta)} ({len(filas):,} bienes):", st_sub_r)
            fila_sub[idx_valor] = Paragraph(f"{subtotal:,.2f}", st_sub_r)
            tabla_c.append(fila_sub)
            est_c.extend([
                ("SPAN", (0, idx_s), (span_fin_sub, idx_s)),
                ("BACKGROUND", (0, idx_s), (-1, idx_s), BN_SUBTOTAL_BG),
                ("LINEABOVE", (0, idx_s), (-1, idx_s), 0.6, BN_BORDE_EXT),
                ("LINEBELOW", (0, idx_s), (-1, idx_s), 0.8, BN_NEGRO),
                ("TOPPADDING", (0, idx_s), (-1, idx_s), 3),
                ("BOTTOMPADDING", (0, idx_s), (-1, idx_s), 3),
            ])

            if idx_cta == total_ctas:
                idx_tg = len(tabla_c)
                fila_tot = [""] * num_cols
                fila_tot[0] = Paragraph(f"TOTAL GENERAL ({total_bienes:,} bienes):", st_tot_r)
                fila_tot[idx_valor] = Paragraph(f"S/ {total_general:,.2f}", st_tot_r)
                tabla_c.append(fila_tot)
                est_c.extend([
                    ("SPAN", (0, idx_tg), (span_fin_sub, idx_tg)),
                    ("BACKGROUND", (0, idx_tg), (-1, idx_tg), BN_TOTAL_BG),
                    ("LINEABOVE", (0, idx_tg), (-1, idx_tg), 1.0, BN_NEGRO),
                    ("LINEBELOW", (0, idx_tg), (-1, idx_tg), 1.5, BN_NEGRO),
                    ("TOPPADDING", (0, idx_tg), (-1, idx_tg), 4.5),
                    ("BOTTOMPADDING", (0, idx_tg), (-1, idx_tg), 4.5),
                ])

            elements.append(Table(tabla_c, colWidths=col_widths_final, repeatRows=1, style=est_c, hAlign="CENTER"))
    else:
        tabla = [enc_par]
        filas_grupo = []
        filas_subtotal = []
        filas_zebra = []

        for cuenta, filas in datos_por_cuenta.items():
            desc_cta = desc_por_cuenta.get(cuenta, "")
            etiqueta_cta = f"Cuenta Contable: {pdf_escape(cuenta)}"
            if desc_cta:
                etiqueta_cta += f" — {pdf_escape(desc_cta)}"
            etiqueta_cta += f"   ({len(filas):,} {'bien' if len(filas) == 1 else 'bienes'})"

            filas_grupo.append(len(tabla))
            tabla.append([Paragraph(etiqueta_cta, st_group)] + [""] * (num_cols - 1))

            subtotal = 0.0
            for idx_f, row in enumerate(filas):
                row_data = []
                for index in range(num_cols):
                    cell = row[index] if index < len(row) else ""
                    if index == idx_valor:
                        monto = parse_monto(cell)
                        subtotal += monto
                        row_data.append(Paragraph(f"{monto:,.2f}", st_right))
                    elif index in (0, 1, 2, 4, 7):
                        row_data.append(Paragraph(pdf_escape(cell), st_center))
                    else:
                        row_data.append(Paragraph(pdf_escape(cell), st_left))
                if idx_f % 2 == 1:
                    filas_zebra.append(len(tabla))
                tabla.append(row_data)

            filas_subtotal.append(len(tabla))
            fila_sub = [""] * num_cols
            fila_sub[0] = Paragraph(f"Subtotal Cuenta {pdf_escape(cuenta)} ({len(filas):,} bienes):", st_sub_r)
            fila_sub[idx_valor] = Paragraph(f"{subtotal:,.2f}", st_sub_r)
            tabla.append(fila_sub)

        idx_total_general = len(tabla)
        fila_tot = [""] * num_cols
        fila_tot[0] = Paragraph(f"TOTAL GENERAL ({total_bienes:,} bienes):", st_tot_r)
        fila_tot[idx_valor] = Paragraph(f"S/ {total_general:,.2f}", st_tot_r)
        tabla.append(fila_tot)

        estilo = _estilo_base_cont()

        for r_z in filas_zebra:
            estilo.append(("BACKGROUND", (0, r_z), (-1, r_z), BN_ZEBRA_BG))

        for r_g in filas_grupo:
            estilo.extend([
                ("SPAN", (0, r_g), (-1, r_g)),
                ("BACKGROUND", (0, r_g), (-1, r_g), BN_GROUP_BG),
                ("LINEABOVE", (0, r_g), (-1, r_g), 0.8, BN_NEGRO),
                ("LINEBELOW", (0, r_g), (-1, r_g), 0.5, BN_BORDE_EXT),
                ("TOPPADDING", (0, r_g), (-1, r_g), 3.5),
                ("BOTTOMPADDING", (0, r_g), (-1, r_g), 3.5),
            ])

        for r_s in filas_subtotal:
            estilo.extend([
                ("SPAN", (0, r_s), (span_fin_sub, r_s)),
                ("BACKGROUND", (0, r_s), (-1, r_s), BN_SUBTOTAL_BG),
                ("LINEABOVE", (0, r_s), (-1, r_s), 0.6, BN_BORDE_EXT),
                ("LINEBELOW", (0, r_s), (-1, r_s), 0.7, BN_BORDE_EXT),
                ("TOPPADDING", (0, r_s), (-1, r_s), 3),
                ("BOTTOMPADDING", (0, r_s), (-1, r_s), 3),
            ])

        estilo.extend([
            ("SPAN", (0, idx_total_general), (span_fin_sub, idx_total_general)),
            ("BACKGROUND", (0, idx_total_general), (-1, idx_total_general), BN_TOTAL_BG),
            ("LINEABOVE", (0, idx_total_general), (-1, idx_total_general), 1.0, BN_NEGRO),
            ("LINEBELOW", (0, idx_total_general), (-1, idx_total_general), 1.5, BN_NEGRO),
            ("TOPPADDING", (0, idx_total_general), (-1, idx_total_general), 4.5),
            ("BOTTOMPADDING", (0, idx_total_general), (-1, idx_total_general), 4.5),
        ])

        t = Table(tabla, colWidths=col_widths_final, repeatRows=1, style=estilo, hAlign="CENTER")
        elements.append(t)

    footer_lbl = f"{entidad} — {str(reporte or 'Reporte Contable').strip()}"
    header_info = {
        "titulo": str(reporte or "REPORTE CONTABLE").strip(),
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
            **kwargs,
        )

    doc.build(elements, canvasmaker=make_canvas)
    return pathpdf
