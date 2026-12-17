import os
from collections import Counter, OrderedDict
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, Paragraph, Spacer, KeepTogether, PageBreak
from reportlab.lib.styles import ParagraphStyle
from utils.pdf_utils import (
    PageNumCanvas,
    BN_NEGRO,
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
    formatear_celda_bn,
    limpiar_detalles_tecnicos_bn,
    abreviar_estado_situacion,
    obtener_meta_institucional,
    obtener_margenes_editorial,
    construir_hoja_resumen_bn,
    obtener_paleta_pdf,
)


# Definición canónica de todas las columnas seleccionables en el reporte personalizado
COLUMNAS_DISPONIBLES = [
    {"key": "cod_int",         "label": "Cód.\nInterno",    "ui": "Cód. Interno",    "peso": 38,  "align": "CENTER"},
    {"key": "cod_pat",         "label": "Cód.\nPatrim.",    "ui": "Cód. Patrimonial","peso": 64,  "align": "CENTER"},
    {"key": "denominacion",    "label": "Denominación",     "ui": "Denominación",    "peso": 150, "align": "LEFT"},
    {"key": "marca",           "label": "Marca",            "ui": "Marca",           "peso": 55,  "align": "LEFT"},
    {"key": "modelo",          "label": "Modelo",           "ui": "Modelo",          "peso": 55,  "align": "LEFT"},
    {"key": "serie",           "label": "Serie",            "ui": "Serie",           "peso": 58,  "align": "LEFT"},
    {"key": "tipo",            "label": "Tipo",             "ui": "Tipo",            "peso": 46,  "align": "LEFT"},
    {"key": "color",           "label": "Color",            "ui": "Color",           "peso": 44,  "align": "LEFT"},
    {"key": "dimension",       "label": "Dimensión",        "ui": "Dimensión",       "peso": 50,  "align": "LEFT"},
    {"key": "estado",          "label": "Estado",           "ui": "Estado",          "peso": 42,  "align": "CENTER"},
    {"key": "situacion",       "label": "Situación",        "ui": "Situación",       "peso": 42,  "align": "CENTER"},
    {"key": "condicion",       "label": "Condición",        "ui": "Condición",       "peso": 48,  "align": "CENTER"},
    {"key": "acta",            "label": "Ficha",            "ui": "N° Ficha",        "peso": 34,  "align": "CENTER"},
    {"key": "local",           "label": "Local",            "ui": "Local",           "peso": 80,  "align": "LEFT"},
    {"key": "area",            "label": "Área",             "ui": "Área",            "peso": 80,  "align": "LEFT"},
    {"key": "oficina",         "label": "Oficina",          "ui": "Oficina",         "peso": 90,  "align": "LEFT"},
    {"key": "responsable",     "label": "Responsable",      "ui": "Responsable",     "peso": 95,  "align": "LEFT"},
    {"key": "dni",             "label": "DNI",              "ui": "DNI Resp.",       "peso": 48,  "align": "CENTER"},
    {"key": "cuenta_contable", "label": "Cuenta\nContable", "ui": "Cuenta Contable", "peso": 58,  "align": "CENTER"},
    {"key": "val_adq",         "label": "Valor\nAdq. (S/)", "ui": "Valor Adq.",      "peso": 58,  "align": "RIGHT"},
    {"key": "valor_neto",      "label": "Valor\nNeto (S/)", "ui": "Valor Neto",      "peso": 56,  "align": "RIGHT"},
    {"key": "fecha_inv",       "label": "Fecha\nInv.",      "ui": "Fecha Inv.",      "peso": 62,  "align": "CENTER"},
    {"key": "inventariador",   "label": "Inventariador",    "ui": "Inventariador",   "peso": 85,  "align": "LEFT"},
    {"key": "equipo",          "label": "Equipo",           "ui": "Equipo",          "peso": 44,  "align": "CENTER"},
    {"key": "obs",             "label": "Observaciones",    "ui": "Observaciones",   "peso": 78,  "align": "LEFT"},
]


def _construir_bloque_firmas_bn(ancho_total: float, etiqueta_usuario: str = "") -> Table:
    """Crea un bloque sobrio de 3 líneas de firma listo para impresión B/N."""
    st_f = ParagraphStyle(
        name="Pers_Firma",
        fontName="Helvetica",
        fontSize=7.2,
        leading=9.2,
        alignment=1,
        textColor=BN_NEGRO,
    )
    usu_extra = f"<br/>{pdf_escape(etiqueta_usuario)}" if etiqueta_usuario else "<br/>Nombre y DNI"
    w = round(ancho_total / 3.0, 1)
    fila = [
        Paragraph(f"________________________________________<br/><b>Responsable / Usuario</b>{usu_extra}", st_f),
        Paragraph("________________________________________<br/><b>Comisión de Inventario / Inventariador</b><br/>Nombre y DNI", st_f),
        Paragraph("________________________________________<br/><b>Control Patrimonial / V° B°</b><br/>Nombre y Cargo", st_f),
    ]
    return Table(
        [fila],
        colWidths=[w, w, round(ancho_total - 2 * w, 1)],
        hAlign="CENTER",
        style=[
            ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 22),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ],
    )


def _resolver_columnas_compactas(
    columnas_sel: list[dict],
    agrupar_por: str,
    filtros_claves: set[str],
    incluir_verif: bool,
) -> list[dict]:
    """
    Construye el esquema de columnas compuestas inteligentes (Modo Compacto):
    - Fusiona Cód. Patrimonial + Interno, Detalles Técnicos (sin S/M-S/S),
      Ubicación 2 líneas, Responsable + DNI y Est./Sit.
    - Oculta automáticamente la columna redundante cuando se filtra o agrupa por ella.
    """
    keys_sel = {c["key"] for c in (columnas_sel or [])}
    ocultar = set(filtros_claves or set())
    if agrupar_por:
        ocultar.add(agrupar_por)

    cols = [{"key": "item", "label": "N°", "peso": 24, "align": "CENTER"}]
    if keys_sel & {"cod_pat", "cod_int"}:
        cols.append({"key": "_comp_codigo", "label": "Código\nPatrim. / Int.", "peso": 74, "align": "CENTER"})
    if "denominacion" in keys_sel:
        cols.append({"key": "denominacion", "label": "Denominación", "peso": 165, "align": "LEFT"})

    if keys_sel & {"marca", "modelo", "serie", "tipo", "color", "dimension"}:
        cols.append({"key": "_comp_detalles", "label": "Especificaciones\n(sin S/M ni S/S)", "peso": 190, "align": "LEFT"})

    if keys_sel & {"estado", "situacion"}:
        if agrupar_por != "estado":
            cols.append({"key": "_comp_est_sit", "label": "Est. /\nSit.", "peso": 42, "align": "CENTER"})

    if "condicion" in keys_sel:
        cols.append({"key": "condicion", "label": "Condición", "peso": 48, "align": "CENTER"})

    # Mostrar ubicación compuesta solo si no está ya fijada por oficina o agrupada por oficina
    if (keys_sel & {"local", "area", "oficina", "acta"}) and ("oficina" not in ocultar):
        cols.append({"key": "_comp_ubicacion", "label": "Ubicación\n(Oficina / Sede)", "peso": 135, "align": "LEFT"})

    if (keys_sel & {"responsable", "dni"}) and ("responsable" not in ocultar):
        cols.append({"key": "_comp_responsable", "label": "Responsable /\nDNI", "peso": 110, "align": "LEFT"})

    if "cuenta_contable" in keys_sel and ("cuenta_contable" not in ocultar):
        cols.append({"key": "cuenta_contable", "label": "Cuenta\nContable", "peso": 58, "align": "CENTER"})

    if "val_adq" in keys_sel:
        cols.append({"key": "val_adq", "label": "Valor\nAdq. (S/)", "peso": 58, "align": "RIGHT"})

    if "valor_neto" in keys_sel:
        cols.append({"key": "valor_neto", "label": "Valor\nNeto (S/)", "peso": 56, "align": "RIGHT"})

    if "fecha_inv" in keys_sel:
        cols.append({"key": "fecha_inv", "label": "Fecha\nInv.", "peso": 60, "align": "CENTER"})

    if "inventariador" in keys_sel and ("inventariador" not in ocultar):
        cols.append({"key": "inventariador", "label": "Inventariador", "peso": 80, "align": "LEFT"})

    if "equipo" in keys_sel and ("equipo" not in ocultar):
        cols.append({"key": "equipo", "label": "Equipo", "peso": 42, "align": "CENTER"})

    if "obs" in keys_sel:
        cols.append({"key": "_comp_obs", "label": "Obs. / Mov.", "peso": 90, "align": "LEFT"})

    # Preservar cualquier columna especial/extra de reportes específicos (p. ej. ubicacion, entidad_afectante, resolucion, detalle)
    claves_std = {
        "item", "cod_int", "cod_pat", "denominacion", "marca", "modelo", "serie", "tipo",
        "color", "dimension", "estado", "situacion", "condicion", "acta", "local", "area",
        "oficina", "responsable", "dni", "cuenta_contable", "val_adq", "valor_neto",
        "fecha_inv", "inventariador", "equipo", "obs",
    }
    for col in (columnas_sel or []):
        k = col["key"]
        if k not in claves_std and k not in ocultar:
            cols.append(col)

    if incluir_verif:
        cols.append({"key": "_verif_box", "label": "Verif.\n[ ]", "peso": 34, "align": "CENTER"})

    return cols


def generar_reporte_personalizado_pdf(
    registros: list[dict],
    columnas_sel: list[dict],
    direccion: str,
    titulo: str = "REPORTE PERSONALIZADO DE INVENTARIO",
    filtros_resumen: list[tuple[str, str]] | None = None,
    agrupar_por: str = "",
    agrupar_etiqueta: str = "",
    orientacion: int = 0,
    incluir_firmas: bool = False,
    incluir_hoja_resumen: bool = True,
    solo_resumen: bool = False,
    modo_compacto: bool = False,
    salto_pagina_grupo: bool = False,
    incluir_col_verificacion: bool = False,
    filtros_claves: set[str] | None = None,
    logo_path: str | None = None,
    mostrar_logo: bool = True,
    modo_color: str = "bn",
) -> str:
    """
    Genera un reporte PDF editorial en B/N o Color Corporativo (#E30613).
    """
    pal = obtener_paleta_pdf(modo_color)
    if str(direccion).lower().endswith(".pdf"):
        pathpdf = direccion
    else:
        pathpdf = os.path.join(direccion, "Reporte_Personalizado.pdf")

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
    entidad, ruc, _fecha_inv, subtitulo = obtener_meta_institucional()
    header_info = {
        "titulo": str(titulo or "REPORTE PERSONALIZADO DE INVENTARIO").strip(),
        "subtitulo": subtitulo,
        "entidad": entidad,
        "ruc": ruc,
    }

    # Calcular KPIs y distribuciones globales para la Hoja Resumen (Página 1)
    total_bienes = len(registros)
    total_val_adq = 0.0
    total_val_neto = 0.0
    n_ubic = 0
    n_falt = 0
    conteo_estados = Counter()
    conteo_situaciones = Counter()

    # Detectar si los registros traen condición estándar y/o valores monetarios
    tiene_condicion = any(str(rec.get("condicion", "")).strip() for rec in registros)
    tiene_local = any(str(rec.get("local", "")).strip() for rec in registros)
    tiene_ubicacion = any(str(rec.get("ubicacion", "")).strip() for rec in registros)

    if agrupar_por:
        clave_resumen_grp = agrupar_por
        etq_resumen_grp = agrupar_etiqueta or agrupar_por.replace("_", " ").title()
    elif tiene_local:
        clave_resumen_grp = "local"
        etq_resumen_grp = "Local / Sede"
    elif tiene_ubicacion:
        clave_resumen_grp = "ubicacion"
        etq_resumen_grp = "Ubicación"
    else:
        clave_resumen_grp = "estado"
        etq_resumen_grp = "Estado"

    conteo_grp = Counter()
    valor_grp = Counter()

    for rec in registros:
        va = float(rec.get("val_adq_num", parse_monto(rec.get("val_adq"))))
        vn = float(rec.get("valor_neto_num", parse_monto(rec.get("valor_neto"))))
        total_val_adq += va
        total_val_neto += vn
        if str(rec.get("condicion", "")).upper() == "UBICADO":
            n_ubic += 1
        elif tiene_condicion:
            n_falt += 1
        est_u = str(rec.get("estado") or "").strip().upper() or "(Sin estado)"
        sit_u = str(rec.get("situacion") or "").strip().upper() or "(Sin situación)"
        conteo_estados[est_u] += 1
        conteo_situaciones[sit_u] += 1
        g_k = str(rec.get(clave_resumen_grp) or "").strip() or "(Sin asignar)"
        conteo_grp[g_k] += 1
        valor_grp[g_k] += va

    tiene_valor_monetario = (total_val_adq > 0.0) or any(c.get("key") in ("val_adq", "valor_neto") for c in (columnas_sel or []))
    pct_ubic = (n_ubic * 100.0 / total_bienes) if total_bienes > 0 else 0.0
    if tiene_condicion:
        kpi_3 = ("UBICADOS / FALTANTES", f"{n_ubic:,}  /  {n_falt:,} ({pct_ubic:.1f}%)")
    else:
        kpi_3 = ("ESTADOS DISTINTOS", f"{len([k for k in conteo_estados if k != '(Sin estado)']):,}")
    kpi_items = [
        ("TOTAL REGISTROS", f"{total_bienes:,}"),
        ("VALOR ADQ. TOTAL (S/)" if tiene_valor_monetario else "GRUPOS DETECTADOS",
         f"{total_val_adq:,.2f}" if tiene_valor_monetario else f"{len(conteo_grp):,}"),
        kpi_3,
        (f"{etq_resumen_grp.upper()}", f"{len(conteo_grp):,}"),
    ]

    tot_n = total_bienes or 1
    resumen_grupos_p1 = [
        (gk, cnt_k, f"{(cnt_k * 100.0 / tot_n):.1f}%", valor_grp[gk])
        for gk, cnt_k in conteo_grp.most_common()
    ]

    elements = []

    # Página 1: Hoja Resumen Ejecutiva B/N (o único contenido si solo_resumen=True)
    if incluir_hoja_resumen or solo_resumen:
        elements.extend(
            construir_hoja_resumen_bn(
                titulo=titulo or "REPORTE PERSONALIZADO DE INVENTARIO",
                subtitulo=subtitulo,
                entidad=entidad,
                ruc=ruc,
                ancho_total=ancho_util,
                kpi_items=kpi_items,
                filtros_resumen=filtros_resumen,
                dist_estado=conteo_estados.most_common(),
                dist_secundaria=conteo_situaciones.most_common(),
                titulo_dist_secundaria="DISTRIBUCIÓN POR SITUACIÓN (USO / DESUSO)",
                resumen_grupos=resumen_grupos_p1,
                titulo_resumen_grupos=f"RESUMEN CONSOLIDADO POR {etq_resumen_grp.upper()}",
                encabezados_grupos=("N°", etq_resumen_grp, "Bienes", "%", "Valor Adq. (S/)"),
                nota_pie=(
                    "Reporte consolidado (modo Solo Resumen)."
                    if solo_resumen
                    else "Leyenda: Est. B=Bueno, R=Regular, M=Malo, N=Nuevo, C=Chatarra, A=RAEE | Sit. U=Uso, D=Desuso | Detalle desde Página 2."
                ),
                agregar_salto_pagina=(not solo_resumen),
                hAlign="CENTER",
                modo_color=modo_color,
            )
        )
        if solo_resumen:
            if incluir_firmas:
                elements.append(KeepTogether([Spacer(1, 12), _construir_bloque_firmas_bn(ancho_util)]))
            footer_lbl = f"{entidad} — {str(titulo or 'Reporte Personalizado').strip()}"

            def make_canvas_res(*args, **kwargs):
                return PageNumCanvas(
                    *args,
                    orientacion=orientacion,
                    logo_path=logo_path,
                    mostrar_logo=mostrar_logo,
                    footer_style="editorial",
                    footer_label=footer_lbl,
                    header_info=header_info,
                    modo_color=modo_color,
                    **kwargs,
                )

            doc.build(elements, canvasmaker=make_canvas_res)
            return pathpdf

    # Resolver columnas finales (Modo Compacto vs. Columnas Individuales)
    if modo_compacto:
        cols_finales = _resolver_columnas_compactas(
            columnas_sel=columnas_sel,
            agrupar_por=agrupar_por,
            filtros_claves=filtros_claves or set(),
            incluir_verif=incluir_col_verificacion,
        )
    else:
        ocultar_auto = set()
        if agrupar_por:
            ocultar_auto.add(agrupar_por)
        cols_base = [c for c in (columnas_sel or []) if c["key"] not in ocultar_auto]
        if not cols_base:
            cols_base = list(columnas_sel or [])
        cols_finales = [{"key": "item", "label": "N°", "peso": 24, "align": "CENTER"}] + cols_base
        if incluir_col_verificacion:
            cols_finales.append({"key": "_verif_box", "label": "Verif.\n[ ]", "peso": 34, "align": "CENTER"})

    suma_pesos = float(sum(c.get("peso", 50) for c in cols_finales)) or 1.0
    colWidths = [round(ancho_util * float(c.get("peso", 50)) / suma_pesos, 1) for c in cols_finales]
    colWidths[-1] = round(ancho_util - sum(colWidths[:-1]), 1)
    ancho_tabla = float(sum(colWidths))

    num_cols = len(cols_finales)
    if num_cols <= 9:
        fs_body = 6.9
    elif num_cols <= 13:
        fs_body = 6.2
    else:
        fs_body = 5.6
    fs_hdr = min(7.0, fs_body + 0.3)

    st_hdr = ParagraphStyle(name="Pers_Hdr", fontName="Helvetica-Bold", fontSize=fs_hdr, leading=fs_hdr + 1.4, alignment=1, textColor=pal["header_fg"])
    st_grp = ParagraphStyle(name="Pers_Grp", fontName="Helvetica-Bold", fontSize=fs_body + 0.5, leading=fs_body + 2.0, alignment=0, textColor=pal["group_fg"])
    st_sub_r = ParagraphStyle(name="Pers_SubR", fontName="Helvetica-Bold", fontSize=fs_body + 0.2, leading=fs_body + 1.8, alignment=2, textColor=BN_NEGRO)
    st_tot_r = ParagraphStyle(name="Pers_TotR", fontName="Helvetica-Bold", fontSize=fs_body + 0.6, leading=fs_body + 2.2, alignment=2, textColor=pal["total_fg"])

    col_styles = []
    idx_val_adq = None
    idx_val_neto = None
    for idx_c, col in enumerate(cols_finales):
        al = str(col.get("align", "LEFT")).upper()
        al_num = 1 if al == "CENTER" else (2 if al == "RIGHT" else 0)
        col_styles.append(
            ParagraphStyle(
                name=f"Pers_C_{idx_c}",
                fontName="Helvetica",
                fontSize=fs_body,
                leading=fs_body + 1.4,
                alignment=al_num,
                textColor=BN_NEGRO,
            )
        )
        if col["key"] == "val_adq":
            idx_val_adq = idx_c
        elif col["key"] == "valor_neto":
            idx_val_neto = idx_c

    enc_par = [Paragraph(pdf_escape(col["label"]).replace("\n", "<br/>"), st_hdr) for col in cols_finales]
    idx_col_monto_sub = idx_val_adq if idx_val_adq is not None else idx_val_neto

    if idx_col_monto_sub is not None and idx_col_monto_sub > 0:
        primera_col_monto = min([c for c in (idx_val_adq, idx_val_neto) if c is not None])
        span_fin_sub = max(0, primera_col_monto - 1)
    else:
        span_fin_sub = num_cols - 1

    def _construir_fila_datos(idx_item, rec):
        row_out = []
        for idx_c, col in enumerate(cols_finales):
            k = col["key"]
            if k == "item":
                row_out.append(Paragraph(str(idx_item), col_styles[idx_c]))
            elif k == "_comp_codigo":
                cp = str(rec.get("cod_pat") or "").strip()
                ci = str(rec.get("cod_int") or "").strip()
                html = f"<b>{pdf_escape(cp)}</b><br/><font size=5.6 color='#4B5563'>Int: {pdf_escape(ci)}</font>" if (cp and ci) else f"<b>{pdf_escape(cp or ci or '—')}</b>"
                row_out.append(Paragraph(html, col_styles[idx_c]))
            elif k == "_comp_detalles":
                det = limpiar_detalles_tecnicos_bn(
                    marca=rec.get("marca", ""),
                    modelo=rec.get("modelo", ""),
                    serie=rec.get("serie", ""),
                    color=rec.get("color", ""),
                    tipo=rec.get("tipo", ""),
                    dimension=rec.get("dimension", ""),
                )
                row_out.append(Paragraph(pdf_escape(det), col_styles[idx_c]))
            elif k == "_comp_est_sit":
                es_txt, es_crit = abreviar_estado_situacion(rec.get("estado", ""), rec.get("situacion", ""))
                html = f"<b>{pdf_escape(es_txt)}</b>" if es_crit else pdf_escape(es_txt)
                row_out.append(Paragraph(html, col_styles[idx_c]))
            elif k == "_comp_ubicacion":
                ofi = str(rec.get("oficina") or "").strip()
                loc = str(rec.get("local") or "").strip()
                area = str(rec.get("area") or "").strip()
                acta = str(rec.get("acta") or "").strip()
                sub_u = " · ".join([x for x in (loc, area) if x])
                head_u = f"{ofi}" + (f" [F-{acta}]" if acta else "") if ofi else (f"Ficha {acta}" if acta else "—")
                html = f"<b>{pdf_escape(head_u)}</b>" + (f"<br/><font size=5.6 color='#4B5563'>{pdf_escape(sub_u)}</font>" if sub_u else "")
                row_out.append(Paragraph(html, col_styles[idx_c]))
            elif k == "_comp_responsable":
                resp = str(rec.get("responsable") or "").strip()
                dni = str(rec.get("dni") or "").strip()
                html = f"<b>{pdf_escape(resp or '—')}</b>" + (f"<br/><font size=5.6 color='#4B5563'>DNI: {pdf_escape(dni)}</font>" if dni else "")
                row_out.append(Paragraph(html, col_styles[idx_c]))
            elif k == "_comp_obs":
                partes_o = []
                a_act = str(rec.get("acta") or "").strip()
                a_ant = str(rec.get("acta_ant") or "").strip()
                if str(rec.get("condicion", "")).upper() == "UBICADO" and a_act and a_ant and a_act != a_ant:
                    partes_o.append(f"<b>[Mov: F-{pdf_escape(a_ant)}→F-{pdf_escape(a_act)}]</b>")
                obs_v = str(rec.get("obs") or "").strip()
                if obs_v and obs_v.upper() not in ("N/A", "NONE", "-"):
                    partes_o.append(pdf_escape(obs_v))
                row_out.append(Paragraph(" · ".join(partes_o), col_styles[idx_c]))
            elif k == "_verif_box":
                row_out.append(Paragraph("☐", col_styles[idx_c]))
            elif k in ("estado", "situacion"):
                row_out.append(Paragraph(formatear_celda_bn(rec.get(k, ""), resaltar_critico=True, modo_color=modo_color), col_styles[idx_c]))
            else:
                row_out.append(Paragraph(pdf_escape(rec.get(k, "")), col_styles[idx_c]))
        return row_out

    def _estilo_base_tabla():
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
            ("TOPPADDING", (0, 1), (-1, -1), 2.2),
            ("BOTTOMPADDING", (0, 1), (-1, -1), 2.2),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.0),
        ]

    # CASO A: Agrupado con Salto de Página por cada Grupo (ideal para entregas de cargo por Oficina / Usuario)
    if agrupar_por and salto_pagina_grupo:
        grupos = OrderedDict()
        for rec in registros:
            g_val = str(rec.get(agrupar_por) or "").strip() or "(Sin asignar)"
            grupos.setdefault(g_val, []).append(rec)

        etq_grp = agrupar_etiqueta or agrupar_por.replace("_", " ").title()
        total_grps = len(grupos)
        for idx_g, (g_nombre, g_filas) in enumerate(grupos.items(), 1):
            if idx_g > 1:
                elements.append(PageBreak())

            elements.append(
                Table(
                    [[Paragraph(f"{pdf_escape(etq_grp.upper())}: {pdf_escape(g_nombre)}   ({len(g_filas):,} {'bien' if len(g_filas) == 1 else 'bienes'})", st_grp)]],
                    colWidths=[ancho_tabla],
                    hAlign="CENTER",
                    style=[
                        ("BACKGROUND", (0, 0), (-1, -1), pal["group_bg"]),
                        ("BOX", (0, 0), (-1, -1), 0.7, pal["borde_ext"]),
                        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ],
                )
            )
            elements.append(Spacer(1, 5))

            tabla_g = [enc_par]
            sub_adq = 0.0
            sub_neto = 0.0
            est_g = _estilo_base_tabla()
            for local_i, rec in enumerate(g_filas, 1):
                sub_adq += float(rec.get("val_adq_num", parse_monto(rec.get("val_adq"))))
                sub_neto += float(rec.get("valor_neto_num", parse_monto(rec.get("valor_neto"))))
                if local_i % 2 == 0:
                    est_g.append(("BACKGROUND", (0, len(tabla_g)), (-1, len(tabla_g)), pal["zebra_bg"]))
                tabla_g.append(_construir_fila_datos(local_i, rec))

            idx_tg = len(tabla_g)
            fila_tg = [""] * num_cols
            if idx_col_monto_sub is not None and idx_col_monto_sub > 0:
                fila_tg[0] = Paragraph(f"TOTAL {pdf_escape(g_nombre)} ({len(g_filas):,} bienes):", st_tot_r)
                if idx_val_adq is not None:
                    fila_tg[idx_val_adq] = Paragraph(f"S/ {sub_adq:,.2f}", st_tot_r)
                if idx_val_neto is not None:
                    fila_tg[idx_val_neto] = Paragraph(f"S/ {sub_neto:,.2f}", st_tot_r)
            else:
                fila_tg[0] = Paragraph(
                    f"TOTAL {pdf_escape(g_nombre)}: {len(g_filas):,} bienes   |   Valor Adq.: S/ {sub_adq:,.2f}",
                    st_tot_r,
                )
            tabla_g.append(fila_tg)
            est_g.extend([
                ("SPAN", (0, idx_tg), (span_fin_sub, idx_tg)),
                ("BACKGROUND", (0, idx_tg), (-1, idx_tg), pal["total_bg"]),
                ("LINEABOVE", (0, idx_tg), (-1, idx_tg), 1.0, pal["total_line"]),
                ("LINEBELOW", (0, idx_tg), (-1, idx_tg), 1.4, pal["total_line"]),
                ("TOPPADDING", (0, idx_tg), (-1, idx_tg), 4),
                ("BOTTOMPADDING", (0, idx_tg), (-1, idx_tg), 4),
            ])
            elements.append(Table(tabla_g, colWidths=colWidths, repeatRows=1, style=est_g, hAlign="CENTER"))

            if incluir_firmas:
                etq_usu = g_nombre if agrupar_por == "responsable" else ""
                elements.append(KeepTogether([Spacer(1, 12), _construir_bloque_firmas_bn(ancho_tabla, etiqueta_usuario=etq_usu)]))

    # CASO B: Tabla continua (la cabecera fija la dibuja PageNumCanvas)
    else:
        tabla = [enc_par]
        filas_grupo = []
        filas_subtotal = []
        filas_zebra = []

        if agrupar_por:
            grupos = OrderedDict()
            for rec in registros:
                g_val = str(rec.get(agrupar_por) or "").strip() or "(Sin asignar)"
                grupos.setdefault(g_val, []).append(rec)

            etq_grp = agrupar_etiqueta or agrupar_por.replace("_", " ").title()
            item_corr = 0
            for g_nombre, g_filas in grupos.items():
                filas_grupo.append(len(tabla))
                hdr_txt = f"{pdf_escape(etq_grp)}: {pdf_escape(g_nombre)}   ({len(g_filas):,} {'bien' if len(g_filas) == 1 else 'bienes'})"
                tabla.append([Paragraph(hdr_txt, st_grp)] + [""] * (num_cols - 1))

                sub_adq = 0.0
                sub_neto = 0.0
                for local_i, rec in enumerate(g_filas):
                    item_corr += 1
                    sub_adq += float(rec.get("val_adq_num", parse_monto(rec.get("val_adq"))))
                    sub_neto += float(rec.get("valor_neto_num", parse_monto(rec.get("valor_neto"))))
                    if local_i % 2 == 1:
                        filas_zebra.append(len(tabla))
                    tabla.append(_construir_fila_datos(item_corr, rec))

                filas_subtotal.append(len(tabla))
                fila_sub = [""] * num_cols
                if idx_col_monto_sub is not None and idx_col_monto_sub > 0:
                    fila_sub[0] = Paragraph(f"Subtotal {pdf_escape(g_nombre)} ({len(g_filas):,} bienes):", st_sub_r)
                    if idx_val_adq is not None:
                        fila_sub[idx_val_adq] = Paragraph(f"{sub_adq:,.2f}", st_sub_r)
                    if idx_val_neto is not None:
                        fila_sub[idx_val_neto] = Paragraph(f"{sub_neto:,.2f}", st_sub_r)
                else:
                    txt_sub = f"Subtotal {pdf_escape(g_nombre)}: {len(g_filas):,} registros"
                    if tiene_valor_monetario:
                        txt_sub += f"   |   Valor Adq.: S/ {sub_adq:,.2f}"
                    fila_sub[0] = Paragraph(txt_sub, st_sub_r)
                tabla.append(fila_sub)
        else:
            for idx_i, rec in enumerate(registros, 1):
                if idx_i % 2 == 0:
                    filas_zebra.append(len(tabla))
                tabla.append(_construir_fila_datos(idx_i, rec))

        idx_total_general = len(tabla)
        fila_tot = [""] * num_cols
        if idx_col_monto_sub is not None and idx_col_monto_sub > 0:
            fila_tot[0] = Paragraph(f"TOTAL GENERAL ({total_bienes:,} bienes):", st_tot_r)
            if idx_val_adq is not None:
                fila_tot[idx_val_adq] = Paragraph(f"S/ {total_val_adq:,.2f}", st_tot_r)
            if idx_val_neto is not None:
                fila_tot[idx_val_neto] = Paragraph(f"S/ {total_val_neto:,.2f}", st_tot_r)
        else:
            txt_tg = f"TOTAL GENERAL: {total_bienes:,} registros"
            if tiene_valor_monetario:
                txt_tg += f"   |   Valor Adq. Total: S/ {total_val_adq:,.2f}"
            fila_tot[0] = Paragraph(txt_tg, st_tot_r)
        tabla.append(fila_tot)

        estilo = _estilo_base_tabla()
        for r_z in filas_zebra:
            estilo.append(("BACKGROUND", (0, r_z), (-1, r_z), pal["zebra_bg"]))
        for r_g in filas_grupo:
            estilo.extend([
                ("SPAN", (0, r_g), (-1, r_g)),
                ("BACKGROUND", (0, r_g), (-1, r_g), pal["group_bg"]),
                ("LINEABOVE", (0, r_g), (-1, r_g), 0.8, pal["group_line"]),
                ("LINEBELOW", (0, r_g), (-1, r_g), 0.5, pal["borde_ext"]),
                ("TOPPADDING", (0, r_g), (-1, r_g), 3.5),
                ("BOTTOMPADDING", (0, r_g), (-1, r_g), 3.5),
            ])
        for r_s in filas_subtotal:
            estilo.extend([
                ("SPAN", (0, r_s), (span_fin_sub, r_s)),
                ("BACKGROUND", (0, r_s), (-1, r_s), pal["subtotal_bg"]),
                ("LINEABOVE", (0, r_s), (-1, r_s), 0.6, pal["borde_ext"]),
                ("LINEBELOW", (0, r_s), (-1, r_s), 0.7, pal["borde_ext"]),
                ("TOPPADDING", (0, r_s), (-1, r_s), 3),
                ("BOTTOMPADDING", (0, r_s), (-1, r_s), 3),
            ])
        estilo.extend([
            ("SPAN", (0, idx_total_general), (span_fin_sub, idx_total_general)),
            ("BACKGROUND", (0, idx_total_general), (-1, idx_total_general), pal["total_bg"]),
            ("LINEABOVE", (0, idx_total_general), (-1, idx_total_general), 1.0, pal["total_line"]),
            ("LINEBELOW", (0, idx_total_general), (-1, idx_total_general), 1.5, pal["total_line"]),
            ("TOPPADDING", (0, idx_total_general), (-1, idx_total_general), 4.5),
            ("BOTTOMPADDING", (0, idx_total_general), (-1, idx_total_general), 4.5),
        ])

        elements.append(Table(tabla, colWidths=colWidths, repeatRows=1, style=estilo, hAlign="CENTER"))
        if modo_compacto:
            elements.append(Spacer(1, 5))
            st_ley = ParagraphStyle(name="Pers_Ley", fontName="Helvetica-Oblique", fontSize=6.3, leading=7.8, textColor=BN_GRIS_TEXTO)
            elements.append(
                Paragraph(
                    "Leyenda: Est. B=Bueno, R=Regular, M=Malo, N=Nuevo, C=Chatarra, A=RAEE  |  Sit. U=Uso, D=Desuso  |  [Mov] = Desplazado de oficina.",
                    st_ley,
                )
            )
        if incluir_firmas:
            elements.append(KeepTogether([Spacer(1, 14), _construir_bloque_firmas_bn(ancho_tabla)]))

    footer_lbl = f"{entidad} — {str(titulo or 'Reporte Personalizado').strip()}"

    def make_canvas(*args, **kwargs):
        return PageNumCanvas(
            *args,
            orientacion=orientacion,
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
