import os
from collections import Counter, OrderedDict
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, Paragraph, Spacer, PageBreak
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
    pdf_escape,
    parse_monto,
    formatear_celda_bn,
    limpiar_detalles_tecnicos_bn,
    abreviar_estado_situacion,
    obtener_meta_institucional,
    obtener_margenes_editorial,
    crear_bloque_kpi_bn,
    construir_hoja_resumen_bn,
    obtener_paleta_pdf,
)


def _es_col_estado(titulo_col: str) -> bool:
    t = str(titulo_col or "").strip().lower()
    return "estado" in t or t in ("est", "est.", "est.(2)")


def _es_col_situacion(titulo_col: str) -> bool:
    t = str(titulo_col or "").strip().lower()
    return "situac" in t or t in ("sit", "sit.", "sit.(1)")


def _es_col_valor(titulo_col: str) -> bool:
    t = str(titulo_col or "").strip().lower()
    return any(k in t for k in ("valor", "val.", "valadq", "valneto", "neto", "deprec"))


def _es_col_ubicacion(titulo_col: str) -> bool:
    t = str(titulo_col or "").strip().lower()
    return "ubicac" in t or "local" in t


def iniciar_reporte(
    reporte,
    encabezados,
    datos,
    colWidths,
    direccion,
    subtitulo=None,
    entidad=None,
    logo_path=None,
    mostrar_logo=True,
    cols_metadata=None,
    incluir_hoja_resumen=True,
    modo_color="bn",
):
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
        factor_cw = ancho_util / float(sum(colWidths))
        col_widths_final = [round(w * factor_cw, 1) for w in colWidths]
        col_widths_final[-1] = round(ancho_util - sum(col_widths_final[:-1]), 1)
    else:
        col_widths_final = colWidths

    elements = []

    entidad_final, ruc_db, _fecha_db, texto_inventario = obtener_meta_institucional(
        entidad=entidad,
        subtitulo=subtitulo,
    )

    st_hdr = ParagraphStyle(
        name="Rep_Hdr",
        fontSize=7.2,
        leading=8.5,
        alignment=1,
        fontName="Helvetica-Bold",
        textColor=pal["header_fg"],
    )

    # Pre-construir encabezados estilizados y 1 ParagraphStyle por columna
    num_cols = len(encabezados)
    encabezados_par = [
        Paragraph(pdf_escape(str(h or "")).replace("\n", "<br/>"), st_hdr)
        for h in encabezados
    ]

    col_styles = []
    idx_estado = None
    idx_situacion = None
    idx_ubicacion = None
    idxs_valor = []

    for index in range(num_cols):
        hdr_txt = str(encabezados[index] or "")
        if idx_estado is None and _es_col_estado(hdr_txt):
            idx_estado = index
        if idx_situacion is None and _es_col_situacion(hdr_txt):
            idx_situacion = index
        if idx_ubicacion is None and _es_col_ubicacion(hdr_txt):
            idx_ubicacion = index
        if _es_col_valor(hdr_txt):
            idxs_valor.append(index)

        meta = cols_metadata[index] if (cols_metadata and index < len(cols_metadata)) else {}
        fn = meta.get("font_name", "Helvetica")
        try:
            fs = float(meta.get("font_size", 6.8))
        except Exception:
            fs = 6.8
        align_str = str(meta.get("align", "LEFT")).upper()
        align_val = 1 if align_str == "CENTER" else (2 if align_str == "RIGHT" else 0)
        col_styles.append(
            ParagraphStyle(
                name=f"Rep_Col_{index}",
                fontName=fn,
                fontSize=fs,
                leading=fs + 1.5,
                alignment=align_val,
                textColor=BN_NEGRO,
            )
        )

    # Construir filas de datos y acumular estadísticas para Hoja Resumen en una sola pasada
    table_data = []
    tot_bueno = 0
    tot_regular = 0
    tot_critico = 0
    tot_uso = 0
    tot_desuso = 0
    conteo_estados = Counter()
    conteo_situaciones = Counter()
    conteo_locales = Counter()
    valor_locales = Counter()
    sumas_valor = {i: 0.0 for i in idxs_valor}

    for row in datos:
        row_data = []
        val_fila = parse_monto(row[idxs_valor[0]]) if (idxs_valor and idxs_valor[0] < len(row)) else 0.0
        for index in range(num_cols):
            cell = row[index] if index < len(row) else ""
            es_est = (index == idx_estado)
            txt_celda = formatear_celda_bn(cell, resaltar_critico=es_est, modo_color=modo_color)
            row_data.append(Paragraph(txt_celda, col_styles[index]))

            if es_est:
                v_up = str(cell or "").strip().upper()
                conteo_estados[v_up or "(Sin estado)"] += 1
                if v_up in ("BUENO", "B", "NUEVO", "N"):
                    tot_bueno += 1
                elif v_up in ("REGULAR", "R"):
                    tot_regular += 1
                elif v_up:
                    tot_critico += 1
            elif index == idx_situacion:
                s_up = str(cell or "").strip().upper()
                conteo_situaciones[s_up or "(Sin situación)"] += 1
                if s_up in ("USO", "U"):
                    tot_uso += 1
                elif s_up in ("DESUSO", "D"):
                    tot_desuso += 1
            elif index == idx_ubicacion:
                u_txt = str(cell or "").strip()
                loc_clave = u_txt.split(" - ")[0].strip() if " - " in u_txt else (u_txt or "(Sin ubicación)")
                conteo_locales[loc_clave] += 1
                if idxs_valor:
                    valor_locales[loc_clave] += val_fila
            if index in sumas_valor:
                sumas_valor[index] += parse_monto(cell)

        table_data.append(row_data)

    ancho_tabla = float(sum(col_widths_final)) if col_widths_final else ancho_util

    # KPIs globales
    kpi_items = [("TOTAL REGISTROS", f"{len(datos):,}")]
    if idxs_valor:
        col_v_principal = idxs_valor[0]
        lbl_v = str(encabezados[col_v_principal] or "VALOR").replace("\n", " ").strip().upper()
        kpi_items.append((f"TOTAL {lbl_v} (S/)", f"{sumas_valor[col_v_principal]:,.2f}"))
        if len(idxs_valor) > 1:
            col_v_ult = idxs_valor[-1]
            lbl_v2 = str(encabezados[col_v_ult] or "VALOR NETO").replace("\n", " ").strip().upper()
            kpi_items.append((f"TOTAL {lbl_v2} (S/)", f"{sumas_valor[col_v_ult]:,.2f}"))
    if idx_estado is not None and (tot_bueno + tot_regular + tot_critico) > 0:
        kpi_items.append(("BUENO / NUEVO", f"{tot_bueno:,}"))
        kpi_items.append(("REGULAR", f"{tot_regular:,}"))
        kpi_items.append(("MALO / OTROS", f"{tot_critico:,}"))
    if idx_situacion is not None and (tot_uso + tot_desuso) > 0:
        kpi_items.append(("EN USO / DESUSO", f"{tot_uso:,}  /  {tot_desuso:,}"))

    # Página 1: Hoja Resumen Ejecutiva B/N
    if incluir_hoja_resumen and len(datos) > 0:
        dist_est = conteo_estados.most_common() if conteo_estados else None
        dist_sit = conteo_situaciones.most_common() if conteo_situaciones else None

        resumen_grupos = None
        enc_g = None
        if conteo_locales:
            tot_n = len(datos) or 1
            resumen_grupos = []
            for loc_k, cnt_k in conteo_locales.most_common():
                pct_k = f"{(cnt_k * 100.0 / tot_n):.1f}%"
                if idxs_valor:
                    resumen_grupos.append((loc_k, cnt_k, pct_k, valor_locales[loc_k]))
                else:
                    resumen_grupos.append((loc_k, cnt_k, pct_k))
            enc_g = (
                ("N°", "Local / Ubicación", "Bienes", "%", "Valor (S/)")
                if idxs_valor
                else ("N°", "Local / Ubicación", "Bienes", "%")
            )

        elements.extend(
            construir_hoja_resumen_bn(
                titulo=str(reporte or "REPORTE DE INVENTARIO"),
                subtitulo=texto_inventario,
                entidad=entidad_final,
                ruc=ruc_db,
                ancho_total=ancho_tabla,
                kpi_items=kpi_items,
                dist_estado=dist_est,
                dist_secundaria=dist_sit,
                titulo_dist_secundaria="DISTRIBUCIÓN POR SITUACIÓN",
                resumen_grupos=resumen_grupos,
                titulo_resumen_grupos="RESUMEN CONSOLIDADO POR LOCAL / UBICACIÓN",
                encabezados_grupos=enc_g,
                nota_pie="Nota: Los estados críticos (MALO, CHATARRA, RAEE, DESUSO) se resaltan en negrita para lectura clara.",
                agregar_salto_pagina=True,
                hAlign="LEFT",
                modo_color=modo_color,
            )
        )

    tabla = [encabezados_par] + table_data

    estilos_comunes = [
        ("BACKGROUND", (0, 0), (-1, 0), pal["header_bg"]),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BOX", (0, 0), (-1, -1), 0.8, pal["borde_ext"]),
        ("LINEABOVE", (0, 0), (-1, 0), 0.8, pal["borde_ext"]),
        ("LINEBELOW", (0, 0), (-1, 0), 1.5 if pal["es_color"] else 1.2, pal["header_line"]),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, pal["borde_int"]),
        ("TOPPADDING", (0, 0), (-1, 0), 3.8),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 3.8),
        ("TOPPADDING", (0, 1), (-1, -1), 2.4),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 2.4),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
    ]

    for r_idx in range(2, len(tabla), 2):
        estilos_comunes.append(("BACKGROUND", (0, r_idx), (-1, r_idx), pal["zebra_bg"]))

    if cols_metadata:
        for idx_col, meta in enumerate(cols_metadata):
            bg = str(meta.get("header_bg") or "").strip()
            if bg and bg.upper() not in ("#DBDBDB", "#E6E8EB"):
                try:
                    estilos_comunes.append(("BACKGROUND", (idx_col, 0), (idx_col, 0), colors.HexColor(bg)))
                except Exception:
                    pass

    if str(reporte) == "CONCILIACIÓN DE INVENTARIO":
        estilos_comunes.extend([
            ("ALIGN", (2, 1), (2, -1), "RIGHT"),
            ("ALIGN", (4, 1), (4, -1), "RIGHT"),
            ("ALIGN", (6, 1), (6, -1), "RIGHT"),
            ("ALIGN", (3, 1), (3, -1), "CENTER"),
            ("ALIGN", (5, 1), (5, -1), "CENTER"),
            ("ALIGN", (7, 1), (7, -1), "CENTER"),
        ])

    t = Table(tabla, col_widths_final, repeatRows=1, style=estilos_comunes, hAlign="LEFT")
    elements.append(t)

    elements.append(Spacer(1, 8))
    elements.append(crear_bloque_kpi_bn(kpi_items, ancho_total=ancho_tabla, hAlign="LEFT", modo_color=modo_color))

    footer_lbl = f"{entidad_final} — {str(reporte or '').strip()}"
    header_info = {
        "titulo": str(reporte or "REPORTE DE INVENTARIO").strip(),
        "subtitulo": texto_inventario,
        "entidad": entidad_final,
        "ruc": ruc_db,
    }

    def make_canvas(*args, **kwargs):
        return PageNumCanvas(
            *args,
            orientacion=0,
            logo_path=logo_path,
            mostrar_logo=mostrar_logo,
            footer_style="editorial",
            footer_label=footer_lbl,
            header_info=header_info,
            modo_color=modo_color,
            **kwargs,
        )

    doc.build(elements, canvasmaker=make_canvas)
    return pathpdf


def generar_reporte_ubicados_faltantes_agrupado(
    registros: list[dict],
    direccion: str,
    titulo: str = "REPORTE DE BIENES UBICADOS",
    subtitulo: str = None,
    entidad: str = None,
    logo_path: str = None,
    mostrar_logo: bool = True,
    es_faltantes: bool = False,
    filtros_resumen: list[tuple[str, str]] | None = None,
    salto_pagina_grupo: bool = False,
    modo_color: str = "bn",
) -> str:
    """
    Generador optimizado (B/N o Color Corporativo #E30613) para Reporte de Bienes Ubicados y Faltantes.
    """
    pal = obtener_paleta_pdf(modo_color)
    if str(direccion).lower().endswith(".pdf"):
        pathpdf = direccion
    else:
        pathpdf = os.path.join(direccion, f"{str(titulo).strip()}.pdf")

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
    entidad_final, ruc_db, _fecha_db, texto_inventario = obtener_meta_institucional(
        entidad=entidad,
        subtitulo=subtitulo,
    )

    # Estadísticas para Página 1 (Hoja Resumen)
    total_bienes = len(registros)
    total_val_adq = 0.0
    n_en_origen = 0
    n_desplazados = 0
    conteo_estados = Counter()
    conteo_situaciones = Counter()
    conteo_locales = Counter()
    valor_locales = Counter()

    for rec in registros:
        val_n = float(rec.get("val_adq_num", parse_monto(rec.get("val_adq"))))
        total_val_adq += val_n
        est_u = str(rec.get("estado") or "").strip().upper() or "(Sin estado)"
        sit_u = str(rec.get("situacion") or "").strip().upper() or "(Sin situación)"
        loc_k = str(rec.get("local") or "").strip() or "(Sin local)"
        conteo_estados[est_u] += 1
        conteo_situaciones[sit_u] += 1
        conteo_locales[loc_k] += 1
        valor_locales[loc_k] += val_n

        acta_act = str(rec.get("acta") or "").strip()
        acta_ant = str(rec.get("acta_ant") or "").strip()
        if not es_faltantes and acta_act and acta_ant and acta_act != acta_ant:
            n_desplazados += 1
        else:
            n_en_origen += 1

    kpi_items = [
        ("TOTAL BIENES", f"{total_bienes:,}"),
        ("VALOR ADQ. TOTAL (S/)", f"{total_val_adq:,.2f}"),
        ("LOCALES / SEDES", f"{len(conteo_locales):,}"),
    ]
    if not es_faltantes:
        kpi_items.append(("EN SU OFICINA / DESPLAZADOS", f"{n_en_origen:,}  /  {n_desplazados:,}"))
    else:
        kpi_items.append(("CONDICIÓN", "NO LOCALIZADOS"))

    tot_n = total_bienes or 1
    resumen_loc = [
        (loc_k, cnt_k, f"{(cnt_k * 100.0 / tot_n):.1f}%", valor_locales[loc_k])
        for loc_k, cnt_k in conteo_locales.most_common()
    ]

    dist_sec = conteo_situaciones.most_common() if conteo_situaciones else None
    tit_sec = "DISTRIBUCIÓN POR SITUACIÓN (USO / DESUSO)"
    if not es_faltantes and n_desplazados > 0:
        dist_sec = [
            ("En su oficina original", n_en_origen),
            ("Desplazados (otra oficina)", n_desplazados),
        ]
        tit_sec = "UBICACIÓN FÍSICA VS. INVENTARIO ANTERIOR"

    elements = construir_hoja_resumen_bn(
        titulo=titulo,
        subtitulo=texto_inventario,
        entidad=entidad_final,
        ruc=ruc_db,
        ancho_total=ancho_util,
        kpi_items=kpi_items,
        filtros_resumen=filtros_resumen,
        dist_estado=conteo_estados.most_common(),
        dist_secundaria=dist_sec,
        titulo_dist_secundaria=tit_sec,
        resumen_grupos=resumen_loc,
        titulo_resumen_grupos="RESUMEN CONSOLIDADO POR LOCAL / SEDE",
        encabezados_grupos=("N°", "Local / Sede", "Bienes", "%", "Valor Adq. (S/)"),
        nota_pie="Leyenda: Est. B=Bueno, R=Regular, M=Malo, N=Nuevo, C=Chatarra, A=RAEE | Sit. U=Uso, D=Desuso | [Mov: F-Ant→F-Act] = Bien desplazado de oficina.",
        agregar_salto_pagina=True,
        hAlign="CENTER",
        modo_color=modo_color,
    )

    # Página 2+: Tabla Agrupada por Local / Área / Oficina (la cabecera fija la dibuja PageNumCanvas)
    pesos = [26, 76, 185, 228, 44, 62, 148]
    factor = ancho_util / float(sum(pesos))
    colWidths = [round(p * factor, 1) for p in pesos]
    colWidths[-1] = round(ancho_util - sum(colWidths[:-1]), 1)

    st_hdr = ParagraphStyle(name="Ubi_Hdr", fontName="Helvetica-Bold", fontSize=7.0, leading=8.4, alignment=1, textColor=pal["header_fg"])
    st_cod = ParagraphStyle(name="Ubi_Cod", fontName="Helvetica", fontSize=6.8, leading=8.2, alignment=1, textColor=BN_NEGRO)
    st_l = ParagraphStyle(name="Ubi_L", fontName="Helvetica", fontSize=6.9, leading=8.3, alignment=0, textColor=BN_NEGRO)
    st_c = ParagraphStyle(name="Ubi_C", fontName="Helvetica", fontSize=6.9, leading=8.3, alignment=1, textColor=BN_NEGRO)
    st_r = ParagraphStyle(name="Ubi_R", fontName="Helvetica", fontSize=6.9, leading=8.3, alignment=2, textColor=BN_NEGRO)
    st_grp = ParagraphStyle(name="Ubi_Grp", fontName="Helvetica-Bold", fontSize=7.2, leading=8.8, alignment=0, textColor=pal["group_fg"])
    st_sub = ParagraphStyle(name="Ubi_Sub", fontName="Helvetica-Bold", fontSize=7.0, leading=8.5, alignment=2, textColor=BN_NEGRO)
    st_tot = ParagraphStyle(name="Ubi_Tot", fontName="Helvetica-Bold", fontSize=7.6, leading=9.2, alignment=2, textColor=pal["total_fg"])

    enc_par = [
        Paragraph("N°", st_hdr),
        Paragraph("Código<br/>Patrim. / Int.", st_hdr),
        Paragraph("Denominación", st_hdr),
        Paragraph("Especificaciones Técnicas<br/>(sin vacíos ni S/M)", st_hdr),
        Paragraph("Est. /<br/>Sit.", st_hdr),
        Paragraph("Valor<br/>Adq. (S/)", st_hdr),
        Paragraph("Observaciones /<br/>Movimiento", st_hdr),
    ]

    # Agrupar ordenadamente por (local, area, oficina, acta, responsable)
    grupos = OrderedDict()
    for rec in registros:
        clave = (
            str(rec.get("local") or "").strip(),
            str(rec.get("area") or "").strip(),
            str(rec.get("oficina") or "").strip(),
            str(rec.get("acta") or "").strip(),
            str(rec.get("responsable") or "").strip(),
        )
        grupos.setdefault(clave, []).append(rec)

    def _estilo_base_ubi():
        return [
            ("BACKGROUND", (0, 0), (-1, 0), pal["header_bg"]),
            ("ALIGN", (0, 0), (-1, 0), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOX", (0, 0), (-1, -1), 0.8, pal["borde_ext"]),
            ("LINEABOVE", (0, 0), (-1, 0), 0.8, pal["borde_ext"]),
            ("LINEBELOW", (0, 0), (-1, 0), 1.5 if pal["es_color"] else 1.2, pal["header_line"]),
            ("INNERGRID", (0, 0), (-1, -1), 0.35, pal["borde_int"]),
            ("TOPPADDING", (0, 0), (-1, 0), 3.8),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 3.8),
            ("TOPPADDING", (0, 1), (-1, -1), 2.3),
            ("BOTTOMPADDING", (0, 1), (-1, -1), 2.3),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ]

    def _fila_bien_ubi(num_item, rec):
        cod_pat = str(rec.get("cod_pat") or "").strip()
        cod_int = str(rec.get("cod_int") or "").strip()
        if cod_pat and cod_int:
            cod_html = f"<b>{pdf_escape(cod_pat)}</b><br/><font size=5.8 color='#4B5563'>Int: {pdf_escape(cod_int)}</font>"
        else:
            cod_html = f"<b>{pdf_escape(cod_pat or cod_int or '—')}</b>"

        det_limpio = limpiar_detalles_tecnicos_bn(
            marca=rec.get("marca", ""),
            modelo=rec.get("modelo", ""),
            serie=rec.get("serie", ""),
            color=rec.get("color", ""),
            tipo=rec.get("tipo", ""),
            dimension=rec.get("dimension", ""),
        )

        est_sit_txt, es_crit = abreviar_estado_situacion(rec.get("estado", ""), rec.get("situacion", ""))
        est_sit_html = f"<b>{pdf_escape(est_sit_txt)}</b>" if es_crit else pdf_escape(est_sit_txt)

        val_n = float(rec.get("val_adq_num", parse_monto(rec.get("val_adq"))))

        obs_parts = []
        acta_act = str(rec.get("acta") or "").strip()
        acta_ant = str(rec.get("acta_ant") or "").strip()
        if not es_faltantes and acta_act and acta_ant and acta_act != acta_ant:
            obs_parts.append(f"<b>[Mov: F-{pdf_escape(acta_ant)}→F-{pdf_escape(acta_act)}]</b>")
        obs_txt = str(rec.get("obs") or "").strip()
        if obs_txt and obs_txt.upper() not in ("N/A", "NONE", "-"):
            obs_parts.append(pdf_escape(obs_txt))
        obs_html = " · ".join(obs_parts) if obs_parts else ""

        return [
            Paragraph(str(num_item), st_c),
            Paragraph(cod_html, st_cod),
            Paragraph(pdf_escape(rec.get("denominacion", "")), st_l),
            Paragraph(pdf_escape(det_limpio), st_l),
            Paragraph(est_sit_html, st_c),
            Paragraph(f"{val_n:,.2f}", st_r),
            Paragraph(obs_html, st_l),
        ], val_n

    if salto_pagina_grupo:
        total_grps = len(grupos)
        for idx_g, ((loc, area, ofi, acta, resp), g_filas) in enumerate(grupos.items(), 1):
            if idx_g > 1:
                elements.append(PageBreak())

            partes_ubi = [p for p in (loc, area, ofi) if p]
            ubi_txt = " — ".join(partes_ubi) if partes_ubi else "(Sin ubicación asignada)"
            meta_extras = []
            if acta:
                meta_extras.append(f"Ficha {acta}")
            if resp:
                meta_extras.append(f"Resp: {resp}")
            extra_str = f"  [{' | '.join(meta_extras)}]" if meta_extras else ""

            tabla_g = [enc_par]
            tabla_g.append([
                Paragraph(
                    f"{pdf_escape(ubi_txt)}{pdf_escape(extra_str)}   ({len(g_filas):,} {'bien' if len(g_filas) == 1 else 'bienes'})",
                    st_grp,
                ),
                "", "", "", "", "", "",
            ])

            est_g = _estilo_base_ubi()
            est_g.extend([
                ("SPAN", (0, 1), (-1, 1)),
                ("BACKGROUND", (0, 1), (-1, 1), pal["group_bg"]),
                ("LINEABOVE", (0, 1), (-1, 1), 0.8, pal["group_line"]),
                ("LINEBELOW", (0, 1), (-1, 1), 0.5, pal["borde_ext"]),
                ("TOPPADDING", (0, 1), (-1, 1), 3.5),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 3.5),
            ])

            sub_val = 0.0
            for local_i, rec in enumerate(g_filas, 1):
                fila_b, vn = _fila_bien_ubi(local_i, rec)
                sub_val += vn
                if local_i % 2 == 0:
                    est_g.append(("BACKGROUND", (0, len(tabla_g)), (-1, len(tabla_g)), pal["zebra_bg"]))
                tabla_g.append(fila_b)

            idx_sub_g = len(tabla_g)
            etq_sub_ubi = ofi or area or loc or "Ubicación"
            tabla_g.append([
                Paragraph(f"Subtotal {pdf_escape(etq_sub_ubi)} ({len(g_filas):,} bienes):", st_sub),
                "", "", "", "",
                Paragraph(f"{sub_val:,.2f}", st_sub),
                "",
            ])
            est_g.extend([
                ("SPAN", (0, idx_sub_g), (4, idx_sub_g)),
                ("BACKGROUND", (0, idx_sub_g), (-1, idx_sub_g), pal["subtotal_bg"]),
                ("LINEABOVE", (0, idx_sub_g), (-1, idx_sub_g), 0.6, pal["borde_ext"]),
                ("LINEBELOW", (0, idx_sub_g), (-1, idx_sub_g), 0.9, pal["total_line"]),
                ("TOPPADDING", (0, idx_sub_g), (-1, idx_sub_g), 3.2),
                ("BOTTOMPADDING", (0, idx_sub_g), (-1, idx_sub_g), 3.2),
            ])

            if idx_g == total_grps:
                idx_tot_g = len(tabla_g)
                tabla_g.append([
                    Paragraph(f"TOTAL GENERAL ({total_bienes:,} bienes):", st_tot),
                    "", "", "", "",
                    Paragraph(f"S/ {total_val_adq:,.2f}", st_tot),
                    "",
                ])
                est_g.extend([
                    ("SPAN", (0, idx_tot_g), (4, idx_tot_g)),
                    ("BACKGROUND", (0, idx_tot_g), (-1, idx_tot_g), pal["total_bg"]),
                    ("LINEABOVE", (0, idx_tot_g), (-1, idx_tot_g), 1.0, pal["total_line"]),
                    ("LINEBELOW", (0, idx_tot_g), (-1, idx_tot_g), 1.5, pal["total_line"]),
                    ("TOPPADDING", (0, idx_tot_g), (-1, idx_tot_g), 4.5),
                    ("BOTTOMPADDING", (0, idx_tot_g), (-1, idx_tot_g), 4.5),
                ])

            elements.append(Table(tabla_g, colWidths=colWidths, repeatRows=1, style=est_g, hAlign="CENTER"))
    else:
        tabla = [enc_par]
        filas_grupo = []
        filas_subtotal = []
        filas_zebra = []
        item_num = 0

        for (loc, area, ofi, acta, resp), g_filas in grupos.items():
            partes_ubi = [p for p in (loc, area, ofi) if p]
            ubi_txt = " — ".join(partes_ubi) if partes_ubi else "(Sin ubicación asignada)"
            meta_extras = []
            if acta:
                meta_extras.append(f"Ficha {acta}")
            if resp:
                meta_extras.append(f"Resp: {resp}")
            extra_str = f"  [{' | '.join(meta_extras)}]" if meta_extras else ""

            filas_grupo.append(len(tabla))
            tabla.append([
                Paragraph(
                    f"{pdf_escape(ubi_txt)}{pdf_escape(extra_str)}   ({len(g_filas):,} {'bien' if len(g_filas) == 1 else 'bienes'})",
                    st_grp,
                ),
                "", "", "", "", "", "",
            ])

            sub_val = 0.0
            for local_i, rec in enumerate(g_filas):
                item_num += 1
                fila_b, vn = _fila_bien_ubi(item_num, rec)
                sub_val += vn
                if local_i % 2 == 1:
                    filas_zebra.append(len(tabla))
                tabla.append(fila_b)

            filas_subtotal.append(len(tabla))
            etq_sub_ubi = ofi or area or loc or "Ubicación"
            tabla.append([
                Paragraph(f"Subtotal {pdf_escape(etq_sub_ubi)} ({len(g_filas):,} bienes):", st_sub),
                "", "", "", "",
                Paragraph(f"{sub_val:,.2f}", st_sub),
                "",
            ])

        idx_tot = len(tabla)
        tabla.append([
            Paragraph(f"TOTAL GENERAL ({total_bienes:,} bienes):", st_tot),
            "", "", "", "",
            Paragraph(f"S/ {total_val_adq:,.2f}", st_tot),
            "",
        ])

        estilo = _estilo_base_ubi()

        for rz in filas_zebra:
            estilo.append(("BACKGROUND", (0, rz), (-1, rz), pal["zebra_bg"]))

        for rg in filas_grupo:
            estilo.extend([
                ("SPAN", (0, rg), (-1, rg)),
                ("BACKGROUND", (0, rg), (-1, rg), pal["group_bg"]),
                ("LINEABOVE", (0, rg), (-1, rg), 0.8, pal["group_line"]),
                ("LINEBELOW", (0, rg), (-1, rg), 0.5, pal["borde_ext"]),
                ("TOPPADDING", (0, rg), (-1, rg), 3.5),
                ("BOTTOMPADDING", (0, rg), (-1, rg), 3.5),
            ])

        for rs in filas_subtotal:
            estilo.extend([
                ("SPAN", (0, rs), (4, rs)),
                ("BACKGROUND", (0, rs), (-1, rs), pal["subtotal_bg"]),
                ("LINEABOVE", (0, rs), (-1, rs), 0.6, pal["borde_ext"]),
                ("LINEBELOW", (0, rs), (-1, rs), 0.7, pal["borde_ext"]),
                ("TOPPADDING", (0, rs), (-1, rs), 2.8),
                ("BOTTOMPADDING", (0, rs), (-1, rs), 2.8),
            ])

        estilo.extend([
            ("SPAN", (0, idx_tot), (4, idx_tot)),
            ("BACKGROUND", (0, idx_tot), (-1, idx_tot), pal["total_bg"]),
            ("LINEABOVE", (0, idx_tot), (-1, idx_tot), 1.0, pal["total_line"]),
            ("LINEBELOW", (0, idx_tot), (-1, idx_tot), 1.5, pal["total_line"]),
            ("TOPPADDING", (0, idx_tot), (-1, idx_tot), 4.5),
            ("BOTTOMPADDING", (0, idx_tot), (-1, idx_tot), 4.5),
        ])

        elements.append(Table(tabla, colWidths=colWidths, repeatRows=1, style=estilo, hAlign="CENTER"))
    elements.append(Spacer(1, 5))
    st_ley = ParagraphStyle(name="Ubi_Ley", fontName="Helvetica-Oblique", fontSize=6.4, leading=7.8, textColor=BN_GRIS_TEXTO)
    elements.append(
        Paragraph(
            "Leyenda: Est. B=Bueno, R=Regular, M=Malo, N=Nuevo, C=Chatarra, A=RAEE  |  Sit. U=Uso, D=Desuso  |  [Mov: F-Ant→F-Act] = Bien ubicado en oficina distinta al inventario anterior.",
            st_ley,
        )
    )

    footer_lbl = f"{entidad_final} — {str(titulo or '').strip()}"
    header_info = {
        "titulo": str(titulo or "REPORTE DE BIENES").strip(),
        "subtitulo": texto_inventario,
        "entidad": entidad_final,
        "ruc": ruc_db,
    }

    def make_canvas(*args, **kwargs):
        return PageNumCanvas(
            *args,
            orientacion=0,
            logo_path=logo_path,
            mostrar_logo=mostrar_logo,
            footer_style="editorial",
            footer_label=footer_lbl,
            header_info=header_info,
            modo_color=modo_color,
            **kwargs,
        )

    doc.build(elements, canvasmaker=make_canvas)
    return pathpdf
