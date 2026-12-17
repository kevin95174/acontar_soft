import os
from collections import OrderedDict
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, Paragraph, Spacer, KeepTogether, PageBreak
from reportlab.lib.styles import ParagraphStyle
from utils.pdf_utils import (
    PageNumCanvas,
    BN_NEGRO,
    BN_GRIS_OSCURO,
    BN_GRIS_TEXTO,
    BN_BORDE_EXT,
    BN_BORDE_INT,
    BN_HEADER_BG,
    BN_GROUP_BG,
    BN_SUBTOTAL_BG,
    BN_TOTAL_BG,
    BN_ZEBRA_BG,
    BN_BLANCO,
    pdf_escape,
    parse_monto,
    limpiar_detalles_tecnicos_bn,
    abreviar_estado_situacion,
    obtener_meta_institucional,
    obtener_margenes_editorial,
    obtener_paleta_pdf,
)


def _tabla_cuadro_mef(cuadro: dict, ancho_total: float, modo_color: str = "bn") -> list:
    """Construye un bloque KeepTogether con el título numerado y tabla oficial MEF (B/N o Color #E30613)."""
    pal = obtener_paleta_pdf(modo_color)
    st_tit = ParagraphStyle(
        name="MEF_CTit",
        fontName="Helvetica-Bold",
        fontSize=8.6,
        leading=10.5,
        textColor=pal["group_fg"],
    )
    st_th = ParagraphStyle(
        name="MEF_TH",
        fontName="Helvetica-Bold",
        fontSize=7.4,
        leading=8.8,
        alignment=1,
        textColor=pal["header_fg"],
    )
    st_td_l = ParagraphStyle(
        name="MEF_TDL",
        fontName="Helvetica",
        fontSize=7.6,
        leading=9.2,
        alignment=0,
        textColor=BN_NEGRO,
    )
    st_td_r = ParagraphStyle(
        name="MEF_TDR",
        fontName="Helvetica",
        fontSize=7.6,
        leading=9.2,
        alignment=2,
        textColor=BN_NEGRO,
    )
    st_tot_l = ParagraphStyle(
        name="MEF_TotL",
        fontName="Helvetica-Bold",
        fontSize=7.8,
        leading=9.4,
        alignment=0,
        textColor=pal["total_fg"],
    )
    st_tot_r = ParagraphStyle(
        name="MEF_TotR",
        fontName="Helvetica-Bold",
        fontSize=7.8,
        leading=9.4,
        alignment=2,
        textColor=pal["total_fg"],
    )
    st_nota = ParagraphStyle(
        name="MEF_Nota",
        fontName="Helvetica-Oblique",
        fontSize=6.5,
        leading=8.0,
        textColor=BN_GRIS_TEXTO,
    )

    encs = cuadro.get("encabezados", ["Descripción", "Cantidad"])
    filas_raw = cuadro.get("filas", [])
    n_cols = len(encs)

    if n_cols == 4:
        col_w = [
            round(ancho_total * 0.44, 1),
            round(ancho_total * 0.20, 1),
            round(ancho_total * 0.20, 1),
            round(ancho_total - round(ancho_total * 0.84, 1), 1),
        ]
    else:
        w_desc = round(ancho_total * 0.74, 1)
        col_w = [w_desc, round(ancho_total - w_desc, 1)]

    tabla_rows = [[Paragraph(pdf_escape(h).replace("\n", "<br/>"), st_th) for h in encs]]
    estilos = [
        ("BACKGROUND", (0, 0), (-1, 0), pal["header_bg"]),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BOX", (0, 0), (-1, -1), 0.75, pal["borde_ext"]),
        ("LINEABOVE", (0, 0), (-1, 0), 0.8, pal["borde_ext"]),
        ("LINEBELOW", (0, 0), (-1, 0), 1.4 if pal["es_color"] else 1.1, pal["header_line"]),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, pal["borde_int"]),
        ("TOPPADDING", (0, 0), (-1, -1), 3.0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.0),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]

    for idx_r, fila in enumerate(filas_raw, 1):
        es_tot = str(fila[0] or "").strip().lower() == "total"
        row_out = []
        for idx_c, val in enumerate(fila):
            if idx_c == 0:
                row_out.append(Paragraph(pdf_escape(val), st_tot_l if es_tot else st_td_l))
            else:
                txt_num = f"{int(val):,}" if isinstance(val, int) else pdf_escape(val)
                row_out.append(Paragraph(txt_num, st_tot_r if es_tot else st_td_r))
        tabla_rows.append(row_out)

        if es_tot:
            estilos.extend([
                ("BACKGROUND", (0, idx_r), (-1, idx_r), pal["total_bg"]),
                ("LINEABOVE", (0, idx_r), (-1, idx_r), 0.8, pal["total_line"]),
                ("LINEBELOW", (0, idx_r), (-1, idx_r), 1.3, pal["total_line"]),
            ])
        elif idx_r % 2 == 0:
            estilos.append(("BACKGROUND", (0, idx_r), (-1, idx_r), pal["zebra_bg"]))

    bloque = [
        Paragraph(f"{cuadro['num']}. {pdf_escape(cuadro['titulo'])}", st_tit),
        Spacer(1, 3),
        Table(tabla_rows, colWidths=col_w, style=estilos, hAlign="LEFT"),
    ]
    nota = str(cuadro.get("nota") or "").strip()
    if nota:
        bloque.append(Spacer(1, 2))
        bloque.append(Paragraph(pdf_escape(nota), st_nota))
    bloque.append(Spacer(1, 9))
    return [KeepTogether(bloque)]


def generar_pdf_resumen_11_cuadros_mef(
    resultados: dict,
    direccion: str,
    logo_path: str | None = None,
    mostrar_logo: bool = True,
    modo_color: str = "bn",
) -> str:
    """
    Genera el PDF Consolidado Editorial B/N (A4 Vertical con margen de archivado izquierdo
    y franja inferior de sellos V°B°) con los 11 cuadros oficiales de resultados MEF
    (Directiva N° 0006-2021-EF/54.01).
    """
    if str(direccion).lower().endswith(".pdf"):
        pathpdf = direccion
    else:
        pathpdf = os.path.join(direccion, "00_RESUMEN_RESULTADOS_MEF_11_CUADROS.pdf")

    os.makedirs(os.path.dirname(os.path.abspath(pathpdf)), exist_ok=True)

    m = obtener_margenes_editorial(1)  # Vertical A4 (anillado izquierdo 58pt + V°B° 78pt)
    doc = SimpleDocTemplate(
        pathpdf,
        pagesize=A4,
        rightMargin=m["right"],
        leftMargin=m["left"],
        topMargin=m["top"],
        bottomMargin=m["bottom"],
    )

    ancho_util = float(A4[0]) - m["left"] - m["right"]
    entidad, ruc, _fecha_db, subtitulo = obtener_meta_institucional()

    st_intro = ParagraphStyle(
        name="MEF_Intro",
        fontName="Helvetica",
        fontSize=7.8,
        leading=9.8,
        textColor=BN_GRIS_OSCURO,
    )

    elements = [
        Paragraph(
            "<b>CUADROS RESUMEN DE RESULTADOS DEL INVENTARIO DE BIENES MUEBLES PATRIMONIALES</b><br/>"
            "Consignación de cantidades por cada resultado conforme a la Directiva N° 0006-2021-EF/54.01 (MEF / DGA). "
            "Los listados detallados se adjuntan en los anexos correspondientes.",
            st_intro,
        ),
        Spacer(1, 8),
    ]

    for cuadro in resultados.get("cuadros", []):
        elements.extend(_tabla_cuadro_mef(cuadro, ancho_util, modo_color=modo_color))

    # Bloque de firmas de la Comisión de Inventario al cierre
    st_f = ParagraphStyle(
        name="MEF_Firma",
        fontName="Helvetica",
        fontSize=7.2,
        leading=9.2,
        alignment=1,
        textColor=BN_NEGRO,
    )
    w_f = round(ancho_util / 3.0, 1)
    tbl_firmas = Table(
        [[
            Paragraph("______________________________<br/><b>Presidente Comisión de Inventario</b><br/>Nombre y DNI", st_f),
            Paragraph("______________________________<br/><b>Miembro — Contabilidad</b><br/>Nombre y DNI", st_f),
            Paragraph("______________________________<br/><b>Miembro — Control Patrimonial</b><br/>Nombre y DNI", st_f),
        ]],
        colWidths=[w_f, w_f, round(ancho_util - 2 * w_f, 1)],
        hAlign="LEFT",
        style=[
            ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 26),
        ],
    )
    elements.append(KeepTogether([Spacer(1, 10), tbl_firmas]))

    titulo_hdr = "RESULTADOS DEL INVENTARIO PATRIMONIAL (11 CUADROS MEF)"
    header_info = {
        "titulo": titulo_hdr,
        "subtitulo": subtitulo,
        "entidad": entidad,
        "ruc": ruc,
    }

    def make_canvas(*args, **kwargs):
        return PageNumCanvas(
            *args,
            orientacion=1,
            logo_path=logo_path,
            mostrar_logo=mostrar_logo,
            footer_style="editorial",
            footer_label=f"{entidad} — Resultados de Inventario (Directiva 0006-2021-EF/54.01)",
            header_info=header_info,
            modo_color=modo_color,
            **kwargs,
        )

    doc.build(elements, canvasmaker=make_canvas)
    return pathpdf


def generar_pdf_anexo_mef(
    anexo_data: dict,
    direccion: str,
    salto_pagina_grupo: bool = False,
    logo_path: str | None = None,
    mostrar_logo: bool = True,
    titulo_personalizado: str = "",
    columnas_sel: list[dict] | None = None,
    agrupar_por: str | None = None,
    orientacion: int = 0,
    incluir_hoja_resumen: bool = True,
    solo_resumen: bool = False,
    modo_compacto: bool = True,
    incluir_col_verificacion: bool = False,
    incluir_firmas: bool = False,
    modo_color: str = "bn",
) -> str:
    """
    Genera el PDF del Anexo MEF en B/N o Color Corporativo (#E30613).
    """
    pal = obtener_paleta_pdf(modo_color)
    num = int(anexo_data.get("num", 1))
    cuadro = anexo_data.get("cuadro") or {"num": num, "titulo": f"Anexo {num}", "encabezados": ["Descripción", "Cantidad"], "filas": [], "total": 0}
    registros = anexo_data.get("registros") or []
    tipo = anexo_data.get("tipo", "bienes_std")
    agrupar_efectivo = anexo_data.get("agrupar_por", "") if agrupar_por is None else str(agrupar_por or "")

    if str(direccion).lower().endswith(".pdf"):
        pathpdf = direccion
    else:
        pathpdf = os.path.join(direccion, f"Anexo_{num:02d}_MEF.pdf")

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
    entidad, ruc, _fecha_db, subtitulo = obtener_meta_institucional()
    titulo_anexo = str(titulo_personalizado or "").strip() or f"ANEXO N° {num:02d} — {str(cuadro.get('titulo', '')).upper()}"

    def _bloque_firmas_anexo():
        st_f = ParagraphStyle(name="Anx_Firma", fontName="Helvetica", fontSize=7.2, leading=9.2, alignment=1, textColor=BN_NEGRO)
        wf = round(ancho_util / 3.0, 1)
        return Table(
            [[
                Paragraph("______________________________<br/><b>Presidente Comisión de Inventario</b><br/>Nombre y DNI", st_f),
                Paragraph("______________________________<br/><b>Miembro — Contabilidad</b><br/>Nombre y DNI", st_f),
                Paragraph("______________________________<br/><b>Miembro — Control Patrimonial</b><br/>Nombre y DNI", st_f),
            ]],
            colWidths=[wf, wf, round(ancho_util - 2 * wf, 1)],
            hAlign="CENTER",
            style=[
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 22),
            ],
        )

    elements = []
    if incluir_hoja_resumen or solo_resumen:
        elements.extend(_tabla_cuadro_mef(cuadro, ancho_util, modo_color=modo_color))

    if solo_resumen:
        if incluir_firmas:
            elements.append(KeepTogether([Spacer(1, 12), _bloque_firmas_anexo()]))
    elif not registros:
        st_vacio = ParagraphStyle(name="MEF_Vacio", fontName="Helvetica-Oblique", fontSize=8.5, leading=11, textColor=BN_GRIS_OSCURO)
        elements.append(Spacer(1, 10))
        elements.append(Paragraph("No se registran bienes muebles patrimoniales en esta categoría para el presente periodo.", st_vacio))
        if incluir_firmas:
            elements.append(KeepTogether([Spacer(1, 12), _bloque_firmas_anexo()]))
    else:
        if incluir_hoja_resumen:
            elements.append(PageBreak())

        # Esquema de columnas: si se pasan columnas_sel explícitas y modo_compacto=False, usarlas exactamente;
        # si modo_compacto=True o no se pasan columnas_sel, usar esquema editorial compacto del anexo.
        if columnas_sel and not modo_compacto:
            cols_def = [("item", "N°", 26, "CENTER")] + [
                (c["key"], c.get("label") or c.get("ui") or c["key"], int(c.get("peso", 65)), str(c.get("align", "LEFT")).upper())
                for c in columnas_sel
                if c.get("key") != "item"
            ]
        elif tipo == "actos":
            cols_def = [
                ("item", "N°", 26, "CENTER"),
                ("cod_pat", "Código\nPatrimonial", 74, "CENTER"),
                ("denominacion", "Denominación", 180, "LEFT"),
                ("detalles", "Especificaciones\n(sin S/M)", 140, "LEFT"),
                ("estado", "Est.", 38, "CENTER"),
                ("ubicacion", "Ubicación", 140, "LEFT"),
                ("afectante", "Afectante /\nBeneficiario", 150, "LEFT"),
            ]
        elif tipo == "baja":
            cols_def = [
                ("item", "N°", 26, "CENTER"),
                ("cod_pat", "Código\nPatrimonial", 74, "CENTER"),
                ("denominacion", "Denominación", 190, "LEFT"),
                ("detalles", "Especificaciones\n(sin S/M)", 160, "LEFT"),
                ("estado", "Est.", 38, "CENTER"),
                ("condicion_baja", "Condición", 66, "CENTER"),
                ("resolucion", "Resolución\nde Baja", 110, "CENTER"),
                ("obs", "Observaciones", 90, "LEFT"),
            ]
        elif tipo == "errores":
            cols_def = [
                ("item", "N°", 26, "CENTER"),
                ("cod_pat", "Código\nPatrimonial", 74, "CENTER"),
                ("den_registrada", "Denominación Registrada\n(Original)", 190, "LEFT"),
                ("den_corregida", "Denominación Corregida\n(Inventario)", 190, "LEFT"),
                ("estado", "Est.", 38, "CENTER"),
                ("ubicacion", "Ubicación", 170, "LEFT"),
            ]
        elif tipo == "depreciados":
            cols_def = [
                ("item", "N°", 26, "CENTER"),
                ("cod_pat", "Código\nPatrimonial", 74, "CENTER"),
                ("denominacion", "Denominación", 220, "LEFT"),
                ("cuenta_contable", "Cuenta\nContable", 70, "CENTER"),
                ("fech_adq", "Fecha\nAdq.", 62, "CENTER"),
                ("val_adq", "Valor\nAdq. (S/)", 72, "RIGHT"),
                ("dep_acum", "Depreciación\nAcum. (S/)", 76, "RIGHT"),
                ("valor_neto", "Valor\nNeto (S/)", 68, "RIGHT"),
                ("estado", "Est.", 42, "CENTER"),
            ]
        else:
            cols_def = [
                ("item", "N°", 26, "CENTER"),
                ("cod_pat_int", "Código\nPatrim. / Int.", 74, "CENTER"),
                ("denominacion", "Denominación", 175, "LEFT"),
                ("detalles", "Especificaciones\n(sin S/M ni S/S)", 185, "LEFT"),
                ("est_sit", "Est. /\nSit.", 42, "CENTER"),
                ("ubicacion", "Ubicación\n(Local / Oficina)", 135, "LEFT"),
                ("responsable", "Responsable", 115, "LEFT"),
            ]
            # Si el usuario seleccionó columnas explícitas en modo compacto, filtrar secciones desmarcadas
            if columnas_sel:
                ks = {c["key"] for c in columnas_sel}
                cols_filtr = [cols_def[0]]
                if ks & {"cod_pat", "cod_int"}:
                    cols_filtr.append(cols_def[1])
                if "denominacion" in ks:
                    cols_filtr.append(cols_def[2])
                if ks & {"marca", "modelo", "serie", "color", "tipo", "dimension"}:
                    cols_filtr.append(cols_def[3])
                if ks & {"estado", "situacion"}:
                    cols_filtr.append(cols_def[4])
                if ks & {"local", "area", "oficina", "ubicacion"}:
                    cols_filtr.append(cols_def[5])
                if "responsable" in ks:
                    cols_filtr.append(cols_def[6])
                if "cuenta_contable" in ks:
                    cols_filtr.append(("cuenta_contable", "Cuenta\nContable", 60, "CENTER"))
                if "val_adq" in ks:
                    cols_filtr.append(("val_adq", "Valor\nAdq. (S/)", 62, "RIGHT"))
                if "destino_ocp" in ks:
                    cols_filtr.append(("destino_ocp", "Destino OCP", 95, "LEFT"))
                if "obs" in ks:
                    cols_filtr.append(("obs", "Observación", 85, "LEFT"))
                if len(cols_filtr) > 1:
                    cols_def = cols_filtr

        if incluir_col_verificacion:
            cols_def.append(("_verif_box", "Verif.\n[ ]", 34, "CENTER"))

        suma_p = float(sum(c[2] for c in cols_def)) or 1.0
        col_w = [round(ancho_util * c[2] / suma_p, 1) for c in cols_def]
        col_w[-1] = round(ancho_util - sum(col_w[:-1]), 1)

        fs_b = 6.8 if len(cols_def) <= 9 else (6.1 if len(cols_def) <= 12 else 5.5)
        st_hdr = ParagraphStyle(name="Anx_Hdr", fontName="Helvetica-Bold", fontSize=min(7.0, fs_b + 0.2), leading=fs_b + 1.4, alignment=1, textColor=pal["header_fg"])
        st_grp = ParagraphStyle(name="Anx_Grp", fontName="Helvetica-Bold", fontSize=fs_b + 0.4, leading=fs_b + 1.8, alignment=0, textColor=pal["group_fg"])
        st_sub = ParagraphStyle(name="Anx_Sub", fontName="Helvetica-Bold", fontSize=fs_b + 0.2, leading=fs_b + 1.6, alignment=2, textColor=BN_NEGRO)
        st_tot = ParagraphStyle(name="Anx_Tot", fontName="Helvetica-Bold", fontSize=fs_b + 0.6, leading=fs_b + 2.0, alignment=2, textColor=pal["total_fg"])

        st_cols = []
        for idx_c, c in enumerate(cols_def):
            al = 1 if c[3] == "CENTER" else (2 if c[3] == "RIGHT" else 0)
            st_cols.append(ParagraphStyle(name=f"Anx_C_{idx_c}", fontName="Helvetica", fontSize=fs_b, leading=fs_b + 1.3, alignment=al, textColor=BN_NEGRO))

        enc_par = [Paragraph(pdf_escape(c[1]).replace("\n", "<br/>"), st_hdr) for c in cols_def]

        def _row_cells(idx_i, rec):
            out = []
            for idx_c, (k, _, _, _) in enumerate(cols_def):
                if k == "item":
                    out.append(Paragraph(str(idx_i), st_cols[idx_c]))
                elif k == "_verif_box":
                    out.append(Paragraph("[   ]", st_cols[idx_c]))
                elif k == "cod_pat_int":
                    cp = str(rec.get("cod_pat") or "").strip()
                    ci = str(rec.get("cod_int") or "").strip()
                    html = f"<b>{pdf_escape(cp)}</b><br/><font size=5.6 color='#4B5563'>Int: {pdf_escape(ci)}</font>" if (cp and ci) else f"<b>{pdf_escape(cp or ci or '—')}</b>"
                    out.append(Paragraph(html, st_cols[idx_c]))
                elif k == "detalles":
                    det = limpiar_detalles_tecnicos_bn(
                        marca=rec.get("marca", ""),
                        modelo=rec.get("modelo", ""),
                        serie=rec.get("serie", ""),
                        color=rec.get("color", ""),
                        tipo=rec.get("tipo", ""),
                        dimension=rec.get("dimension", ""),
                    )
                    out.append(Paragraph(pdf_escape(det), st_cols[idx_c]))
                elif k == "est_sit":
                    t_es, crit = abreviar_estado_situacion(rec.get("estado", ""), rec.get("situacion", ""))
                    out.append(Paragraph(f"<b>{pdf_escape(t_es)}</b>" if crit else pdf_escape(t_es), st_cols[idx_c]))
                elif k == "ubicacion":
                    if rec.get("ubicacion"):
                        out.append(Paragraph(pdf_escape(rec["ubicacion"]), st_cols[idx_c]))
                    else:
                        ofi = str(rec.get("oficina") or "").strip()
                        loc = str(rec.get("local") or "").strip()
                        area = str(rec.get("area") or "").strip()
                        sub_u = " · ".join([x for x in (loc, area) if x])
                        html = f"<b>{pdf_escape(ofi or '—')}</b>" + (f"<br/><font size=5.6 color='#4B5563'>{pdf_escape(sub_u)}</font>" if sub_u else "")
                        out.append(Paragraph(html, st_cols[idx_c]))
                else:
                    out.append(Paragraph(pdf_escape(rec.get(k, "")), st_cols[idx_c]))
            return out

        def _est_base():
            return [
                ("BACKGROUND", (0, 0), (-1, 0), pal["header_bg"]),
                ("ALIGN", (0, 0), (-1, 0), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("BOX", (0, 0), (-1, -1), 0.8, pal["borde_ext"]),
                ("LINEABOVE", (0, 0), (-1, 0), 0.8, pal["borde_ext"]),
                ("LINEBELOW", (0, 0), (-1, 0), 1.5 if pal["es_color"] else 1.2, pal["header_line"]),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, pal["borde_int"]),
                ("TOPPADDING", (0, 0), (-1, 0), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 3.5),
                ("TOPPADDING", (0, 1), (-1, -1), 2.2),
                ("BOTTOMPADDING", (0, 1), (-1, -1), 2.2),
                ("LEFTPADDING", (0, 0), (-1, -1), 3.2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3.2),
            ]

        n_cols = len(cols_def)
        grupos = OrderedDict()
        for rec in registros:
            gv = str(rec.get(agrupar_efectivo) or "").strip() if agrupar_efectivo else "GENERAL"
            grupos.setdefault(gv or "(Sin especificar)", []).append(rec)

        if salto_pagina_grupo and agrupar_efectivo and len(grupos) > 1:
            total_grps = len(grupos)
            for idx_g, (gnom, gfilas) in enumerate(grupos.items(), 1):
                if idx_g > 1:
                    elements.append(PageBreak())
                t_g = [enc_par, [Paragraph(f"{pdf_escape(gnom)}   ({len(gfilas):,} bienes)", st_grp)] + [""] * (n_cols - 1)]
                est_g = _est_base()
                est_g.extend([
                    ("SPAN", (0, 1), (-1, 1)),
                    ("BACKGROUND", (0, 1), (-1, 1), pal["group_bg"]),
                    ("LINEBELOW", (0, 1), (-1, 1), 0.5, pal["borde_ext"]),
                ])
                for li, rec in enumerate(gfilas, 1):
                    if li % 2 == 0:
                        est_g.append(("BACKGROUND", (0, len(t_g)), (-1, len(t_g)), pal["zebra_bg"]))
                    t_g.append(_row_cells(li, rec))
                idx_sg = len(t_g)
                t_g.append([Paragraph(f"Subtotal {pdf_escape(gnom)}: {len(gfilas):,} bienes", st_sub)] + [""] * (n_cols - 1))
                est_g.extend([
                    ("SPAN", (0, idx_sg), (-1, idx_sg)),
                    ("BACKGROUND", (0, idx_sg), (-1, idx_sg), pal["subtotal_bg"]),
                    ("LINEABOVE", (0, idx_sg), (-1, idx_sg), 0.6, pal["borde_ext"]),
                    ("LINEBELOW", (0, idx_sg), (-1, idx_sg), 1.0, pal["total_line"]),
                ])
                if idx_g == total_grps:
                    idx_tg = len(t_g)
                    t_g.append([Paragraph(f"TOTAL ANEXO N° {num:02d}: {len(registros):,} bienes", st_tot)] + [""] * (n_cols - 1))
                    est_g.extend([
                        ("SPAN", (0, idx_tg), (-1, idx_tg)),
                        ("BACKGROUND", (0, idx_tg), (-1, idx_tg), pal["total_bg"]),
                        ("LINEABOVE", (0, idx_tg), (-1, idx_tg), 1.0, pal["total_line"]),
                        ("LINEBELOW", (0, idx_tg), (-1, idx_tg), 1.4, pal["total_line"]),
                    ])
                elements.append(Table(t_g, colWidths=col_w, repeatRows=1, style=est_g, hAlign="CENTER"))
                if incluir_firmas:
                    elements.append(KeepTogether([Spacer(1, 10), _bloque_firmas_anexo()]))
        else:
            t_all = [enc_par]
            est_a = _est_base()
            item_n = 0
            for gnom, gfilas in grupos.items():
                if agrupar_efectivo:
                    rg = len(t_all)
                    t_all.append([Paragraph(f"{pdf_escape(gnom)}   ({len(gfilas):,} bienes)", st_grp)] + [""] * (n_cols - 1))
                    est_a.extend([
                        ("SPAN", (0, rg), (-1, rg)),
                        ("BACKGROUND", (0, rg), (-1, rg), pal["group_bg"]),
                        ("LINEABOVE", (0, rg), (-1, rg), 0.7, pal["group_line"]),
                        ("LINEBELOW", (0, rg), (-1, rg), 0.5, pal["borde_ext"]),
                    ])
                for li, rec in enumerate(gfilas, 1):
                    item_n += 1
                    if li % 2 == 0:
                        est_a.append(("BACKGROUND", (0, len(t_all)), (-1, len(t_all)), pal["zebra_bg"]))
                    t_all.append(_row_cells(item_n, rec))
                if agrupar_efectivo:
                    rs = len(t_all)
                    t_all.append([Paragraph(f"Subtotal {pdf_escape(gnom)}: {len(gfilas):,} bienes", st_sub)] + [""] * (n_cols - 1))
                    est_a.extend([
                        ("SPAN", (0, rs), (-1, rs)),
                        ("BACKGROUND", (0, rs), (-1, rs), pal["subtotal_bg"]),
                        ("LINEABOVE", (0, rs), (-1, rs), 0.5, pal["borde_ext"]),
                    ])

            idx_tg = len(t_all)
            t_all.append([Paragraph(f"TOTAL ANEXO N° {num:02d}: {len(registros):,} bienes", st_tot)] + [""] * (n_cols - 1))
            est_a.extend([
                ("SPAN", (0, idx_tg), (-1, idx_tg)),
                ("BACKGROUND", (0, idx_tg), (-1, idx_tg), pal["total_bg"]),
                ("LINEABOVE", (0, idx_tg), (-1, idx_tg), 1.0, pal["total_line"]),
                ("LINEBELOW", (0, idx_tg), (-1, idx_tg), 1.4, pal["total_line"]),
                ("TOPPADDING", (0, idx_tg), (-1, idx_tg), 4),
                ("BOTTOMPADDING", (0, idx_tg), (-1, idx_tg), 4),
            ])
            elements.append(Table(t_all, colWidths=col_w, repeatRows=1, style=est_a, hAlign="CENTER"))
            if incluir_firmas:
                elements.append(KeepTogether([Spacer(1, 12), _bloque_firmas_anexo()]))

    header_info = {
        "titulo": titulo_anexo,
        "subtitulo": subtitulo,
        "entidad": entidad,
        "ruc": ruc,
    }

    def make_canvas(*args, **kwargs):
        return PageNumCanvas(
            *args,
            orientacion=orientacion,
            logo_path=logo_path,
            mostrar_logo=mostrar_logo,
            footer_style="editorial",
            footer_label=f"{entidad} — Anexo N° {num:02d} (Directiva 0006-2021-EF/54.01)",
            header_info=header_info,
            modo_color=modo_color,
            **kwargs,
        )

    doc.build(elements, canvasmaker=make_canvas)
    return pathpdf


def generar_excel_resumen_11_cuadros_mef(
    resultados: dict,
    direccion: str,
) -> str:
    """
    Genera un archivo Excel (.xlsx) limpio y listo para copiar y pegar directamente
    en Microsoft Word con los 11 cuadros oficiales de resultados del inventario
    (Directiva N° 0006-2021-EF/54.01 — MEF / DGA), incluyendo fórmulas =SUM(...)
    en las filas Total, bordes nítidos y formato numérico estándar.
    """
    if str(direccion).lower().endswith(".xlsx"):
        pathxlsx = direccion
    else:
        pathxlsx = os.path.join(direccion, "00_RESUMEN_RESULTADOS_MEF_11_CUADROS.xlsx")

    os.makedirs(os.path.dirname(os.path.abspath(pathxlsx)), exist_ok=True)

    entidad, ruc, _fecha_db, subtitulo = obtener_meta_institucional()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "11 Cuadros MEF"
    ws.views.sheetView[0].showGridLines = True

    # Estilos limpios B/N ideales para copiar directo a Word
    font_ent = Font(name="Calibri", size=12, bold=True, color="111827")
    font_sub = Font(name="Calibri", size=10, bold=False, color="374151")
    font_tit_cuadro = Font(name="Calibri", size=10, bold=True, color="111827")
    font_hdr = Font(name="Calibri", size=9.5, bold=True, color="111827")
    font_body = Font(name="Calibri", size=9.5, bold=False, color="111827")
    font_total = Font(name="Calibri", size=9.5, bold=True, color="111827")
    font_nota = Font(name="Calibri", size=8.5, italic=True, color="4B5563")

    fill_hdr = PatternFill(start_color="E5E7EB", end_color="E5E7EB", fill_type="solid")
    fill_total = PatternFill(start_color="F3F4F6", end_color="F3F4F6", fill_type="solid")

    thin = Side(border_style="thin", color="374151")
    med = Side(border_style="medium", color="111827")
    borde_celda = Border(left=thin, right=thin, top=thin, bottom=thin)
    borde_hdr = Border(left=thin, right=thin, top=med, bottom=med)
    borde_tot = Border(left=thin, right=thin, top=thin, bottom=med)

    al_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    al_right = Alignment(horizontal="right", vertical="center")
    al_center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Cabecera institucional
    ws.merge_cells("A1:D1")
    ws["A1"] = entidad
    ws["A1"].font = font_ent
    ws["A1"].alignment = al_left

    ws.merge_cells("A2:D2")
    ws["A2"] = f"{subtitulo} — Resultados del Inventario Patrimonial (Directiva N° 0006-2021-EF/54.01)"
    ws["A2"].font = font_sub
    ws["A2"].alignment = al_left

    fila_actual = 4

    for cuadro in resultados.get("cuadros", []):
        num = cuadro.get("num", "")
        titulo = cuadro.get("titulo", "")
        encs = cuadro.get("encabezados", ["Descripción", "Cantidad"])
        filas = cuadro.get("filas", [])
        n_cols = len(encs)

        # Título del cuadro
        ws.cell(row=fila_actual, column=1, value=f"{num}. {titulo}").font = font_tit_cuadro
        ws.row_dimensions[fila_actual].height = 19
        fila_actual += 1

        # Encabezados de tabla
        for c_idx, enc in enumerate(encs, 1):
            cel = ws.cell(row=fila_actual, column=c_idx, value=str(enc))
            cel.font = font_hdr
            cel.fill = fill_hdr
            cel.border = borde_hdr
            cel.alignment = al_center
        ws.row_dimensions[fila_actual].height = 26 if any("\n" in str(e) for e in encs) else 20
        fila_actual += 1

        fila_inicio_datos = fila_actual
        for fila_vals in filas:
            es_total = str(fila_vals[0]).strip().lower() == "total"
            for c_idx, val in enumerate(fila_vals, 1):
                cel = ws.cell(row=fila_actual, column=c_idx)
                if es_total and c_idx > 1 and fila_actual > fila_inicio_datos:
                    col_let = get_column_letter(c_idx)
                    cel.value = f"=SUM({col_let}{fila_inicio_datos}:{col_let}{fila_actual - 1})"
                elif not es_total and n_cols == 4 and c_idx == 4:
                    cel.value = f"=SUM(B{fila_actual}:C{fila_actual})"
                else:
                    cel.value = val

                cel.font = font_total if es_total else font_body
                if es_total:
                    cel.fill = fill_total
                    cel.border = borde_tot
                else:
                    cel.border = borde_celda

                if c_idx == 1:
                    cel.alignment = al_left
                else:
                    cel.alignment = al_right
                    cel.number_format = "#,##0"
            ws.row_dimensions[fila_actual].height = 19
            fila_actual += 1

        nota = str(cuadro.get("nota") or "").strip()
        if nota:
            ws.cell(row=fila_actual, column=1, value=nota).font = font_nota
            ws.row_dimensions[fila_actual].height = 16
            fila_actual += 1

        # Dos filas en blanco entre cuadros para facilitar selección y pegado en Word
        fila_actual += 2

    # Anchos óptimos para lectura y copiado limpio a Word
    ws.column_dimensions["A"].width = 48
    ws.column_dimensions["B"].width = 24
    ws.column_dimensions["C"].width = 24
    ws.column_dimensions["D"].width = 16

    ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    wb.save(pathxlsx)
    return pathxlsx
