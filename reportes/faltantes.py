import os
from collections import Counter
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, Paragraph, Spacer
from reportlab.lib.styles import ParagraphStyle
from utils.export_utils import solicitar_ruta_guardado, sanitizar_nombre_archivo
from db.query import reporte_faltantes, mostrar_d_personal
from utils.pdf_utils import (
    PageNumCanvas,
    BN_NEGRO,
    BN_BORDE_EXT,
    BN_BORDE_INT,
    BN_TOTAL_BG,
    BN_BLANCO,
    pdf_escape,
    parse_monto,
    formatear_celda_bn,
    obtener_meta_institucional,
    obtener_margenes_editorial,
    crear_estilos_tabla_bn,
    construir_hoja_resumen_bn,
)


def iniciar_reporte(n_acta, direccion=None, parent=None):
    r = mostrar_d_personal(n_acta)
    if r and len(r) > 0:
        v1 = str(r[0][0] or n_acta).strip()
        v2 = str(r[0][1] or "").strip()
        v3 = str(r[0][2] or "").strip()
        v4 = str(r[0][3] or "").strip()
        v5 = str(r[0][4] or "").strip()
        v6 = str(r[0][5] or "").strip()
        j = f"Acta {v1} {v2} AREA {v3} OFICINA {v4}"
    else:
        v1, v2, v3, v4, v5, v6 = str(n_acta), "", "", "", "", ""
        j = f"Acta_{n_acta}"

    pdf_name = "Faltantes_" + sanitizar_nombre_archivo(str(j)) + ".pdf"

    if direccion:
        if str(direccion).lower().endswith(".pdf"):
            pathpdf = direccion
        else:
            pathpdf = os.path.join(direccion, pdf_name)
    else:
        pathpdf = solicitar_ruta_guardado(
            tipo="pdf",
            nombre_sugerido=pdf_name,
            carpeta_defecto="report_actas/reporte_faltantes",
            parent=parent,
            titulo="Guardar Reporte de Bienes Faltantes",
        )
        if not pathpdf:
            return None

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
    base_widths = [28, 42, 66, 154, 42, 58, 72, 72, 72, 48, 54, 54]
    factor = ancho_util / float(sum(base_widths))
    colWidths = [round(w * factor, 1) for w in base_widths]
    ancho_tabla = float(sum(colWidths))

    entidad, ruc, _fecha_inv, subtitulo = obtener_meta_institucional()

    x = reporte_faltantes(n_acta) or []

    # Acumular estadísticas para la Hoja Resumen (Página 1)
    valor_total_faltantes = 0.0
    conteo_estados = Counter()
    conteo_den = Counter()
    valor_den = Counter()

    for row in x:
        est = str(row[4] if len(row) > 4 else "").strip().upper() or "(Sin estado)"
        den = str(row[3] if len(row) > 3 else "").strip() or "(Sin denominación)"
        m = parse_monto(row[10] if len(row) > 10 else 0)
        valor_total_faltantes += m
        conteo_estados[est] += 1
        conteo_den[den] += 1
        valor_den[den] += m

    tot_x = len(x) or 1
    resumen_den = [
        (d_k, cnt_k, f"{(cnt_k * 100.0 / tot_x):.1f}%", valor_den[d_k])
        for d_k, cnt_k in conteo_den.most_common()
    ]

    filtros_acta = [
        ("Acta / Ficha", v1),
        ("Local", v2 or "—"),
        ("Área", v3 or "—"),
        ("Oficina", v4 or "—"),
        ("Responsable", f"{v6 or '—'}" + (f" (DNI: {v5})" if v5 else "")),
    ]

    kpi_items = [
        ("TOTAL FALTANTES", f"{len(x):,} bienes"),
        ("VALOR TOTAL FALTANTE (S/)", f"{valor_total_faltantes:,.2f}"),
        ("TIPOS DE BIEN DISTINTOS", f"{len(conteo_den):,}"),
        ("ACTA / FICHA", v1),
    ]

    # Página 1: Hoja Resumen Ejecutiva de Faltantes del Acta
    elements = construir_hoja_resumen_bn(
        titulo=f"REPORTE DE BIENES FALTANTES — ACTA N° {v1}",
        subtitulo=subtitulo,
        entidad=entidad,
        ruc=ruc,
        ancho_total=ancho_tabla,
        kpi_items=kpi_items,
        filtros_resumen=filtros_acta,
        dist_estado=conteo_estados.most_common() if conteo_estados else None,
        resumen_grupos=resumen_den,
        titulo_resumen_grupos="PRINCIPALES DENOMINACIONES FALTANTES EN ESTA OFICINA",
        encabezados_grupos=("N°", "Denominación del Bien", "Cant.", "%", "Valor (S/)"),
        nota_pie="A partir de la Página 2 se detalla la relación individual de bienes faltantes correspondientes a esta acta.",
        agregar_salto_pagina=True,
        hAlign="CENTER",
    )

    # Página 2+: Recuadro de ubicación + Tabla detallada (la cabecera fija la dibuja PageNumCanvas)
    st_meta = ParagraphStyle(name="Fal_Meta", fontName="Helvetica", fontSize=7.4, leading=9.2, textColor=BN_NEGRO)
    meta_rows = [
        [
            Paragraph(f"<b>Local:</b> {pdf_escape(v2 or '—')}", st_meta),
            Paragraph(f"<b>Área:</b> {pdf_escape(v3 or '—')}", st_meta),
            Paragraph(f"<b>Oficina:</b> {pdf_escape(v4 or '—')}", st_meta),
        ],
        [
            Paragraph(f"<b>Responsable:</b> {pdf_escape(v6 or '—')}", st_meta),
            Paragraph(f"<b>DNI:</b> {pdf_escape(v5 or '—')}", st_meta),
            Paragraph(f"<b>N° de Ficha / Acta:</b> {pdf_escape(v1)}", st_meta),
        ],
    ]
    w_tercio = round(ancho_tabla / 3.0, 1)
    elements.append(
        Table(
            meta_rows,
            colWidths=[w_tercio, w_tercio, round(ancho_tabla - 2 * w_tercio, 1)],
            hAlign="CENTER",
            style=[
                ("BACKGROUND", (0, 0), (-1, -1), BN_BLANCO),
                ("BOX", (0, 0), (-1, -1), 0.7, BN_BORDE_EXT),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, BN_BORDE_INT),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ],
        )
    )
    elements.append(Spacer(1, 7))

    st_hdr = ParagraphStyle(name="Fal_Hdr", fontName="Helvetica-Bold", fontSize=7.0, leading=8.2, alignment=1, textColor=BN_NEGRO)
    st_l = ParagraphStyle(name="Fal_L", fontName="Helvetica", fontSize=6.8, leading=8.0, alignment=0, textColor=BN_NEGRO)
    st_c = ParagraphStyle(name="Fal_C", fontName="Helvetica", fontSize=6.8, leading=8.0, alignment=1, textColor=BN_NEGRO)
    st_r = ParagraphStyle(name="Fal_R", fontName="Helvetica", fontSize=6.8, leading=8.0, alignment=2, textColor=BN_NEGRO)
    st_tot_r = ParagraphStyle(name="Fal_TR", fontName="Helvetica-Bold", fontSize=7.4, leading=8.8, alignment=2, textColor=BN_NEGRO)

    enc = (
        "Item", "Código\nInterno", "Código\nPatrimonial", "Denominación", "Estado", "Dimensión",
        "Marca", "Modelo", "Serie", "Color", "Valor (S/)", "Obs",
    )
    enc_par = [Paragraph(pdf_escape(h).replace("\n", "<br/>"), st_hdr) for h in enc]

    table_data = []
    for row in x:
        row_data = []
        for index in range(len(enc)):
            cell = row[index] if index < len(row) else ""
            if index in (0, 1, 2):
                row_data.append(Paragraph(pdf_escape(cell), st_c))
            elif index == 4:
                row_data.append(Paragraph(formatear_celda_bn(cell, resaltar_critico=True), st_c))
            elif index == 10:
                m = parse_monto(cell)
                row_data.append(Paragraph(f"{m:,.2f}", st_r))
            else:
                row_data.append(Paragraph(pdf_escape(cell), st_l))
        table_data.append(row_data)

    fila_tot = [""] * len(enc)
    fila_tot[0] = Paragraph(f"TOTAL FALTANTES ({len(x):,} bienes):", st_tot_r)
    fila_tot[10] = Paragraph(f"{valor_total_faltantes:,.2f}", st_tot_r)

    tabla = [enc_par] + table_data + [fila_tot]
    last_i = len(tabla) - 1

    estilos = crear_estilos_tabla_bn(
        header_row=0,
        total_rows=len(tabla),
        zebra=True,
        skip_last_row_zebra=True,
    )
    estilos.extend([
        ("SPAN", (0, last_i), (9, last_i)),
        ("BACKGROUND", (0, last_i), (-1, last_i), BN_TOTAL_BG),
        ("LINEABOVE", (0, last_i), (-1, last_i), 0.9, BN_NEGRO),
        ("LINEBELOW", (0, last_i), (-1, last_i), 1.4, BN_NEGRO),
        ("TOPPADDING", (0, last_i), (-1, last_i), 4),
        ("BOTTOMPADDING", (0, last_i), (-1, last_i), 4),
    ])

    t = Table(tabla, colWidths=colWidths, repeatRows=1, style=estilos, hAlign="CENTER")
    elements.append(t)

    footer_lbl = f"{entidad} — Faltantes Acta {v1}"
    header_info = {
        "titulo": f"REPORTE DE BIENES FALTANTES — ACTA N° {v1}",
        "subtitulo": subtitulo,
        "entidad": entidad,
        "ruc": ruc,
    }

    def create_canvas(*args, **kwargs):
        return PageNumCanvas(
            *args,
            orientacion=0,
            footer_style="editorial",
            footer_label=footer_lbl,
            header_info=header_info,
            **kwargs,
        )

    doc.build(elements, canvasmaker=create_canvas)
    return pathpdf
