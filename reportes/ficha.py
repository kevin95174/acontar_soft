import json
import os
import re
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, Paragraph, TableStyle
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from datetime import date
from utils.pdf_utils import PageNumCanvas, obtener_paleta_pdf, es_modo_color, pdf_escape
from db.conex import iniciar_conexion_sqlite
from db.query import (
    reportes,
    mostrar_d_personal,
    reportes_sobrantes,
    datos_iniciales,
    select_equipo,
    select_inventariador,
    obtener_inventariador_ficha,
    obtener_inventariadores_seleccionados,
    actualizar_dni_desde_ficha,
)

# ==============================================================================
# CONFIGURACIÓN RÁPIDA DE DNI DE USUARIOS / INVENTARIADORES
# Puede colocar aquí el nombre completo o usuario y su DNI para fijarlo o
# sobrescribirlo directamente en el reporte:
# Ejemplo:
# DNI_USUARIOS = {
#     "JHON MASIAS AZA": "71234567",
#     "CARLOS MENDOZA": "45678912",
# }
# ==============================================================================
DNI_USUARIOS = {
}


def _resolver_dni_configurado(nombre_o_usuario: str, dni_actual: str = "") -> str:
    """Devuelve el DNI configurado en `DNI_USUARIOS` si existe, o el `dni_actual`."""
    clave = str(nombre_o_usuario or "").strip().upper()
    if clave:
        mapa_upper = {str(k).strip().upper(): str(v).strip() for k, v in DNI_USUARIOS.items() if str(v).strip()}
        if clave in mapa_upper:
            return mapa_upper[clave]
    return str(dni_actual or "").strip()


def cargar_layout_firmas() -> dict:
    """
    Lee desde `app_config` ('ficha_firmas_layout_json') la configuración personalizada
    de posiciones (x, y en puntos PDF sobre hoja A4 horizontal 841.89 x 595.27) y opciones
    para las firmas al pie de la ficha.
    """
    conn = None
    try:
        conn = iniciar_conexion_sqlite()
        cur = conn.cursor()
        cur.execute("SELECT value FROM app_config WHERE key = 'ficha_firmas_layout_json' LIMIT 1")
        row = cur.fetchone()
        if row and row[0]:
            data = json.loads(row[0])
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    finally:
        if conn:
            conn.close()
    return {}


def guardar_layout_firmas(layout_cfg: dict) -> bool:
    """Guarda en `app_config` ('ficha_firmas_layout_json') las posiciones personalizadas de las firmas."""
    conn = None
    try:
        conn = iniciar_conexion_sqlite()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS app_config (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        payload = json.dumps(layout_cfg or {}, ensure_ascii=False)
        cur.execute(
            "INSERT OR REPLACE INTO app_config (key, value) VALUES ('ficha_firmas_layout_json', ?)",
            (payload,),
        )
        conn.commit()
        return True
    except Exception as e:
        print(f"Error al guardar layout de firmas: {e}")
        return False
    finally:
        if conn:
            conn.close()


def calcular_posiciones_defecto_firmas(total_bloques: int, ancho_pag: float = 841.89) -> list[tuple[float, float]]:
    """
    Calcula las coordenadas (x_centro_pt, y_linea_pt) por defecto en puntos PDF (origen abajo-izquierda)
    para `total_bloques` firmas distribuidas simétricamente en la parte inferior de la hoja A4 horizontal.
    """
    if total_bloques <= 0:
        return []
    max_cols = 4
    num_cols = min(total_bloques, max_cols)
    num_filas = (total_bloques + max_cols - 1) // max_cols

    margen_x = 60.0
    ancho_util = ancho_pag - 2 * margen_x
    paso_x = ancho_util / num_cols

    posiciones = []
    for idx in range(total_bloques):
        fila = idx // max_cols
        col = idx % max_cols
        cols_en_esta_fila = min(max_cols, total_bloques - fila * max_cols)
        paso_fila = ancho_util / cols_en_esta_fila
        x_c = margen_x + paso_fila * (col + 0.5)
        # Si hay 1 sola fila de firmas, la línea va en y=58 pt; si hay 2 filas, la superior en y=102 y la inferior en y=54
        if num_filas == 1:
            y_l = 58.0
        else:
            y_l = 54.0 + (num_filas - 1 - fila) * 48.0
        posiciones.append((round(x_c, 1), round(y_l, 1)))
    return posiciones


def construir_items_firma(
    responsable: str = "",
    dni_resp: str = "",
    lista_inventariadores: list | None = None,
    layout_cfg: dict | None = None,
) -> list[dict]:
    """
    Construye la lista de bloques de firma (Usuario + Inventariadores + Firmas extra opcionales)
    con sus líneas de texto y sus coordenadas `(x, y)` en puntos PDF.
    """
    cfg = layout_cfg if isinstance(layout_cfg, dict) else cargar_layout_firmas()
    pos_guardadas = cfg.get("positions") if isinstance(cfg.get("positions"), dict) else {}
    incluir_datos_usu = bool(cfg.get("incluir_datos_usuario", False))
    ancho_linea = float(cfg.get("line_width", 145.0) or 145.0)
    mostrar_emp_firma = bool(cfg.get("mostrar_empresa_firma", True))
    nombre_emp = str(cfg.get("nombre_empresa", "ACONTAR S.A.C.") or "").strip()

    titulo_inv_firma = (
        f"Personal Inventariador - {nombre_emp}"
        if (mostrar_emp_firma and nombre_emp)
        else "Personal Inventariador"
    )

    items_crudos = []
    lineas_usu = ["Usuario"]
    if incluir_datos_usu:
        if str(responsable or "").strip():
            lineas_usu.append(str(responsable).strip())
        if str(dni_resp or "").strip():
            lineas_usu.append(f"DNI: {str(dni_resp).strip()}")
    items_crudos.append({
        "key": "usuario",
        "etiqueta": "Usuario",
        "lineas": lineas_usu,
    })

    invs = lista_inventariadores or []
    if invs:
        for idx, inv_item in enumerate(invs):
            lineas_inv = [titulo_inv_firma]
            nom = str(inv_item.get("nombre") or "").strip()
            dni_i = str(inv_item.get("dni") or "").strip()
            if nom:
                lineas_inv.append(nom)
            if dni_i:
                lineas_inv.append(f"DNI: {dni_i}")
            items_crudos.append({
                "key": f"inv_{idx}",
                "etiqueta": f"Inventariador {idx + 1}",
                "lineas": lineas_inv,
            })
    else:
        items_crudos.append({
            "key": "inv_0",
            "etiqueta": "Inventariador 1",
            "lineas": [titulo_inv_firma],
        })

    ancho_pag, _ = landscape(A4)
    pos_defecto = calcular_posiciones_defecto_firmas(len(items_crudos), ancho_pag=ancho_pag)

    resultado = []
    for idx, item in enumerate(items_crudos):
        k = item["key"]
        def_x, def_y = pos_defecto[idx]
        guardado = pos_guardadas.get(k)
        if isinstance(guardado, dict) and "x" in guardado and "y" in guardado:
            try:
                x_val = float(guardado["x"])
                y_val = float(guardado["y"])
            except (ValueError, TypeError):
                x_val, y_val = def_x, def_y
        else:
            x_val, y_val = def_x, def_y

        resultado.append({
            "key": k,
            "etiqueta": item["etiqueta"],
            "lineas": item["lineas"],
            "x": max(65.0, min(ancho_pag - 65.0, x_val)),
            "y": max(32.0, min(260.0, y_val)),
            "line_width": ancho_linea,
        })
    return resultado


OPCIONES_DESUSO_OCP = (
    "Propuesto para baja",
    "Propuesto para mantenimiento",
    "Sobrantes",
    "Disponibles para asignación en uso",
)

_RE_TAG_DESUSO_OCP = re.compile(r"\[OCP_DESUSO:([^\]]+)\]", re.IGNORECASE)
_KEYWORDS_AMBIENTE_OCP = (
    "OCP",
    "UFCP",
    "CONTROL PATRIMONIAL",
    "ALMACEN PATRIMONIAL",
    "ALMACÉN PATRIMONIAL",
)


def es_ambiente_custodia_ocp(local="", area="", oficina="") -> bool:
    """Detecta si la ubicación corresponde a un ambiente bajo custodia de la OCP."""
    txt = f"{local or ''} {area or ''} {oficina or ''}".upper()
    return any(k in txt for k in _KEYWORDS_AMBIENTE_OCP)


def extraer_desuso_ocp_de_texto(texto: str) -> str:
    """
    Extrae el valor oficial de 'Situación del bien en desuso (4)' si fue consignado
    explícitamente mediante etiqueta `[OCP_DESUSO:...]` o texto en Nota/Observaciones.
    """
    raw = str(texto or "").strip()
    if not raw:
        return ""
    m = _RE_TAG_DESUSO_OCP.search(raw)
    if m:
        val = m.group(1).strip()
        v_low = val.lower()
        if "baja" in v_low:
            return "Propuesto para baja"
        if "mantenimiento" in v_low:
            return "Propuesto para mantenimiento"
        if "sobrante" in v_low:
            return "Sobrantes"
        if "disponible" in v_low:
            return "Disponibles para asignación en uso"
        return val
    u = raw.upper()
    if "PROPUESTO PARA BAJA" in u or "PARA BAJA" in u:
        return "Propuesto para baja"
    if "PROPUESTO PARA MANTENIMIENTO" in u or "PARA MANTENIMIENTO" in u:
        return "Propuesto para mantenimiento"
    if "SOBRANTE" in u:
        return "Sobrantes"
    if "DISPONIBLE PARA ASIGNACION" in u or "DISPONIBLE PARA ASIGNACIÓN" in u or "DISPONIBLES PARA ASIGNACION" in u or "DISPONIBLES PARA ASIGNACIÓN" in u:
        return "Disponibles para asignación en uso"
    return ""


def limpiar_tag_desuso_ocp(nota: str) -> str:
    """Devuelve la nota sin la etiqueta interna `[OCP_DESUSO:...]` para edición limpia en UI."""
    s = _RE_TAG_DESUSO_OCP.sub("", str(nota or ""))
    return re.sub(r"\s{2,}", " ", s).strip()


def inyectar_tag_desuso_ocp(nota_libre: str, valor_ocp: str) -> str:
    """Combina la nota libre del usuario con la etiqueta `[OCP_DESUSO:...]` si se eligió una opción."""
    limpia = limpiar_tag_desuso_ocp(nota_libre)
    val = str(valor_ocp or "").strip()
    if not val:
        return limpia
    tag = f"[OCP_DESUSO:{val}]"
    return f"{tag} {limpia}".strip() if limpia else tag


def resolver_situacion_desuso_ocp(
    es_ocp: bool,
    situacion="",
    estado="",
    obs="",
    nota="",
    es_sobrante: bool = False,
) -> str:
    """
    Determina el contenido de la columna 'Situación del bien en desuso (4)':
    - Solo aplica en ambientes bajo custodia de la OCP (`es_ocp=True`).
    - Prioriza el valor explícito registrado en `nota` u `obs`.
    - Para bienes sobrantes en custodia OCP consigna 'Sobrante'.
    - Para bienes en uso explícito ('U' / 'USO') sin valor manual deja la celda vacía.
    - Para bienes en desuso (o sin situación en almacén OCP) clasifica según estado/observación:
      Malo/Chatarra/RAEE -> 'Propuesto para baja'; Mantenimiento -> 'Propuesto para mantenimiento';
      resto -> 'Disponible para asignación en uso'.
    """
    if not es_ocp:
        return ""

    explicito = extraer_desuso_ocp_de_texto(nota) or extraer_desuso_ocp_de_texto(obs)
    if explicito:
        return explicito

    if es_sobrante:
        return "Sobrantes"

    sit_u = str(situacion or "").strip().upper()
    if sit_u in ("U", "USO", "EN USO"):
        return ""

    est_u = str(estado or "").strip().upper()
    obs_u = f"{obs or ''} {nota or ''}".upper()
    if est_u in ("M", "MALO", "C", "X", "CHATARRA", "A", "Y", "RAEE") or "BAJA" in obs_u:
        return "Propuesto para baja"
    if "MANTENIMIENTO" in obs_u or "REPARACION" in obs_u or "REPARACIÓN" in obs_u:
        return "Propuesto para mantenimiento"
    return "Disponibles para asignación en uso"


def iniciar_reporte(
    n_acta,
    direccion=None,
    pinv="",
    Ndni="",
    equi="",
    valor="",
    fecha=None,
    ndeacta=None,
    inventariadores=None,
    usuario_resp="",
    dni_resp="",
    custodia_ocp=None,
    modo_color="bn",
    incluir_sobrantes=True,
    mostrar_logo=None,
    incluir_datos_usuario=None,
    incluir_consideraciones=True,
    titulo_personalizado="",
    ordenar_por="",
    tipo_verificacion="FISICA",
    teletrabajo=False,
    filtro_estado="",
    filtro_situacion="",
):
        fecha = str(fecha).strip() if fecha else date.today().strftime("%d/%m/%Y")
        ndeacta = ndeacta if ndeacta is not None else n_acta
        pal = obtener_paleta_pdf(modo_color)
        datos_ini = datos_iniciales()
        # print(datos_ini)

        if not direccion:
            direccion = "fichas_inventario"

        r = mostrar_d_personal(n_acta)
        if r and len(r) > 0:
            v1 = r[0][0]
            v2 = r[0][1]
            v3 = r[0][2]
            v4 = r[0][3]
            v5 = r[0][4]
            v6 = r[0][5]
            j = str(v1) + " " + str(v2) + " " + "AREA " + str(v3) + " " + "OFICINA " + str(v4)
            es_ocp_auto = es_ambiente_custodia_ocp(v2, v3, v4)
        else:
            j = f"Acta_{n_acta}"
            es_ocp_auto = False

        es_custodia_ocp = es_ocp_auto if custodia_ocp is None else bool(custodia_ocp)

        if str(direccion).lower().endswith('.pdf'):
            pathpdf = direccion
        else:
            pdf_name = "FICHA " + str(j).strip() + ".pdf"
            pathpdf = os.path.join(direccion, pdf_name)

        os.makedirs(os.path.dirname(os.path.abspath(pathpdf)), exist_ok=True)

        elements = []

        layout_cfg = dict(cargar_layout_firmas() or {})
        if incluir_datos_usuario is not None:
            layout_cfg["incluir_datos_usuario"] = bool(incluir_datos_usuario)
        if mostrar_logo is not None:
            layout_cfg["mostrar_logo"] = bool(mostrar_logo)
        ancho_pag_pdf, _ = landscape(A4)
        def_mx = float(layout_cfg.get("margin_x", 32.0) if layout_cfg.get("margin_x") is not None else 32.0)
        margin_left = float(layout_cfg.get("margin_left", def_mx) if layout_cfg.get("margin_left") is not None else def_mx)
        margin_right = float(layout_cfg.get("margin_right", def_mx) if layout_cfg.get("margin_right") is not None else def_mx)
        margin_left = max(14.0, min(85.0, margin_left))
        margin_right = max(14.0, min(85.0, margin_right))
        margin_top = float(layout_cfg.get("margin_top", 24.0) if layout_cfg.get("margin_top") is not None else 24.0)
        margin_top = max(12.0, min(85.0, margin_top))

        base_widths = [22, 60, 152, 56, 56, 41, 45, 56, 54, 44, 33, 45, 47, 65]
        ancho_disponible_tabla = max(620.0, ancho_pag_pdf - (margin_left + margin_right) - 2.0)
        factor_w = ancho_disponible_tabla / float(sum(base_widths))
        colWidths = [round(w * factor_w, 1) for w in base_widths]
        ancho_total_tabla = float(sum(colWidths))

        # ==============================================================================
        # 1. SECCIÓN DE TÍTULOS INDEPENDIENTE (3 columnas simétricas: Izq | Centro | Der)
        # ==============================================================================
        h1_titulo = ParagraphStyle(
            name='Heading1_Center',
            fontSize=10,
            leading=12.5,
            alignment=1,
            fontName='HELVETICA-BOLD',
        )
        h2_subtitulo = ParagraphStyle(
            name='Heading2_Center',
            fontSize=9,
            leading=11.5,
            alignment=1,
            fontName='HELVETICA-BOLD',
        )
        h_nro_ficha = ParagraphStyle(
            name='NroFicha_Right',
            fontSize=11.5,
            leading=13,
            alignment=2,
            fontName='HELVETICA-BOLD',
            textColor=pal["accent"] if pal["es_color"] else colors.black,
        )

        tit_ficha_txt = str(titulo_personalizado or "").strip().upper() or "FICHA DE LEVANTAMIENTO DE INFORMACIÓN"
        fecha_ini_txt = datos_ini[3] if (datos_ini and len(datos_ini) > 3 and datos_ini[3]) else ""
        bloque_titulo_central = Paragraph(
            f"{pdf_escape(tit_ficha_txt)}<br/>"
            f"<font size=9>INVENTARIO PATRIMONIAL AL {pdf_escape(fecha_ini_txt)}</font>",
            h1_titulo,
        )
        acta_str = "FICHA  " + str(ndeacta).zfill(4)
        ancho_lateral_titulo = 145.0
        ancho_central_titulo = max(300.0, ancho_total_tabla - (2.0 * ancho_lateral_titulo))

        estilo_tit = [
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('ALIGN', (1, 0), (1, 0), 'CENTER'),
            ('ALIGN', (2, 0), (2, 0), 'RIGHT'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 2),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]
        if pal["es_color"]:
            estilo_tit.append(('LINEBELOW', (0, 0), (-1, 0), 1.3, pal["accent"]))

        tabla_titulos = Table(
            [[Paragraph("", h2_subtitulo), bloque_titulo_central, Paragraph(acta_str, h_nro_ficha)]],
            colWidths=[ancho_lateral_titulo, ancho_central_titulo, ancho_lateral_titulo],
            style=estilo_tit,
        )

        x = list(reportes(n_acta, 2) or [])
        sob = list(reportes_sobrantes(n_acta) or []) if incluir_sobrantes else []

        # Filtros opcionales de estado / situación
        f_est_u = str(filtro_estado or "").strip().upper()
        f_sit_u = str(filtro_situacion or "").strip().upper()
        if f_est_u and f_est_u != "(TODOS)":
            def _match_est(val):
                u = str(val or "").strip().upper()
                if f_est_u in ("BUENO", "B"):
                    return u in ("BUENO", "B")
                if f_est_u in ("REGULAR", "R"):
                    return u in ("REGULAR", "R")
                if f_est_u in ("MALO", "M"):
                    return u in ("MALO", "M")
                if f_est_u in ("NUEVO", "N"):
                    return u in ("NUEVO", "N")
                if f_est_u in ("CHATARRA", "C", "X"):
                    return u in ("CHATARRA", "C", "X")
                if f_est_u in ("RAEE", "A", "Y"):
                    return u in ("RAEE", "A", "Y")
                return u == f_est_u
            x = [row for row in x if _match_est(row[11] if len(row) > 11 else "")]
            sob = [row for row in sob if _match_est(row[11] if len(row) > 11 else "")]
        if f_sit_u and f_sit_u != "(TODOS)":
            def _match_sit(val):
                u = str(val or "").strip().upper()
                if f_sit_u in ("USO", "U", "EN USO"):
                    return u in ("USO", "U", "EN USO")
                if f_sit_u in ("DESUSO", "D", "EN DESUSO"):
                    return u in ("DESUSO", "D", "EN DESUSO")
                return u == f_sit_u
            x = [row for row in x if _match_sit(row[10] if len(row) > 10 else "")]
            sob = [row for row in sob if _match_sit(row[10] if len(row) > 10 else "")]

        # Ordenamiento opcional de bienes y renumeración correlativa
        ord_key = str(ordenar_por or "").strip().lower()
        if ord_key in ("cod_pat", "denominacion", "estado", "situacion"):
            col_ord = {"cod_pat": 1, "denominacion": 2, "situacion": 10, "estado": 11}[ord_key]
            x.sort(key=lambda r: str(r[col_ord] if len(r) > col_ord else "").upper())
            sob.sort(key=lambda r: str(r[col_ord] if len(r) > col_ord else "").upper())

        # Re-numerar correlativamente cuando hubo filtro u ordenamiento
        if (f_est_u and f_est_u != "(TODOS)") or (f_sit_u and f_sit_u != "(TODOS)") or ord_key in ("cod_pat", "denominacion", "estado", "situacion"):
            x = [tuple([idx_i] + list(r[1:])) for idx_i, r in enumerate(x, 1)]
            sob = [tuple([idx_i] + list(r[1:])) for idx_i, r in enumerate(sob, 1)]

        p1 = ParagraphStyle(name='Normal', fontSize=6.6, leading=7.5)
        p2 = ParagraphStyle(name='Normal', fontSize=6.6, leading=7.5, alignment=1)
        p_desuso = ParagraphStyle(
            name='DesusoOCP',
            fontSize=6.1,
            leading=7.1,
            alignment=1,
            textColor=colors.HexColor("#1F2937") if pal["es_color"] else colors.black,
        )
        p_notas = ParagraphStyle(name='NotasPie', fontSize=6.2, leading=7.2)
        
        # Crear una lista para almacenar los datos de la tabla
        table_data = []
        idx_fila_sobrantes_hdr = None
        crit_vals = {"M", "MALO", "C", "X", "CHATARRA", "A", "Y", "RAEE", "D", "DESUSO"}

        # Iterar sobre las filas de la consulta (columnas 0..12 visibles + columna 13 = Nota para col. 4)
        for row in x:
            row_data = []
            nota_val = row[13] if len(row) > 13 else ""
            sit_val = row[10] if len(row) > 10 else ""
            est_val = row[11] if len(row) > 11 else ""
            obs_val = row[12] if len(row) > 12 else ""

            for index in range(min(len(row), 13)):
                cell = row[index]
                txt_c = pdf_escape(str(cell or ""))
                if index == 10 or index == 11:
                    if pal["es_color"] and str(cell or "").strip().upper() in crit_vals:
                        txt_c = f"<b>{txt_c}</b>"
                    row_data.append(Paragraph(txt_c, p2))
                else:
                    row_data.append(Paragraph(txt_c, p1))
            while len(row_data) < 13:
                row_data.append(Paragraph("", p1))

            desuso_txt = resolver_situacion_desuso_ocp(
                es_ocp=es_custodia_ocp,
                situacion=sit_val,
                estado=est_val,
                obs=obs_val,
                nota=nota_val,
                es_sobrante=False,
            )
            row_data.append(Paragraph(pdf_escape(desuso_txt), p_desuso))
            table_data.append(row_data)

        if sob:
            idx_fila_sobrantes_hdr = 4 + len(table_data)
            title_row = [Paragraph("", p1) for _ in range(14)]
            sob_lbl = "<b>SOBRANTES</b>"
            title_row[1] = Paragraph(sob_lbl, p1)
            table_data.append(title_row)

            for row in sob:
                row_data = []
                nota_val = row[13] if len(row) > 13 else ""
                sit_val = row[10] if len(row) > 10 else ""
                est_val = row[11] if len(row) > 11 else ""
                obs_val = row[12] if len(row) > 12 else ""

                for index in range(min(len(row), 13)):
                    cell = row[index]
                    txt_c = pdf_escape(str(cell or ""))
                    if index == 10 or index == 11:
                        if pal["es_color"] and str(cell or "").strip().upper() in crit_vals:
                            txt_c = f"<font color='#B91C1C'><b>{txt_c}</b></font>"
                        row_data.append(Paragraph(txt_c, p2))
                    else:
                        row_data.append(Paragraph(txt_c, p1))
                while len(row_data) < 13:
                    row_data.append(Paragraph("", p1))

                desuso_txt = resolver_situacion_desuso_ocp(
                    es_ocp=es_custodia_ocp,
                    situacion=sit_val,
                    estado=est_val,
                    obs=obs_val,
                    nota=nota_val,
                    es_sobrante=True,
                )
                row_data.append(Paragraph(pdf_escape(desuso_txt), p_desuso))
                table_data.append(row_data)

        if incluir_consideraciones:
            title_row1 = [Paragraph(
                """<b>(1)</b> Uso(U), Desuso(D) &nbsp;&nbsp;|&nbsp;&nbsp; <b>(2)</b> Estado: Bueno, Regular, Malo, Chatarra y RAEE &nbsp;&nbsp;|&nbsp;&nbsp; <b>(3)</b> En caso de semovientes, utilizar escala de acuerdo a su naturaleza.<br/>
                <b>(4)</b> Se aplica cuando se verifiquen bienes muebles patrimoniales en desuso en ambientes bajo custodia de la OCP (consignar: propuesto para baja o mantenimiento, sobrantes o disponibles para asignación en uso).<br/>
                <b><u>CONSIDERACIONES:</u></b>
                - El usuario declara haber mostrado todos los bienes muebles que se encuentran bajo su responsabilidad y no contar con más bienes muebles materia de inventario.<br/>
                - El usuario es responsable de la permanencia y conservación de cada uno de los muebles descritos, recomendándose tomar las precauciones del caso para evitar sustracciones, deterioros, etc. Cualquier necesidad de traslado del bien mueble dentro o fuera del local de la Entidad es previamente comunicado al encargado de la OCP.""",
                p_notas,
            )]
            table_data.append(title_row1)
        else:
            table_data.append([Paragraph(
                "<b>(1)</b> Uso(U), Desuso(D) &nbsp;&nbsp;|&nbsp;&nbsp; <b>(2)</b> Estado: Bueno, Regular, Malo, Chatarra y RAEE &nbsp;&nbsp;|&nbsp;&nbsp; <b>(4)</b> Situación del bien en desuso (custodia OCP).",
                p_notas,
            )])

        entidad = datos_ini[1]
        ruc = "20608662902"
        pinv_clean = str(pinv or "").strip()
        ndni_clean = str(Ndni or "").strip()
        equi_clean = str(equi or "").strip()

        # Resolver lista de inventariadores (1, 2, 3 o más según selección en tabla users; estándar = 2)
        lista_inventariadores = []
        if isinstance(inventariadores, list) and len(inventariadores) > 0:
            for item in inventariadores:
                if isinstance(item, dict) and str(item.get("nombre") or "").strip():
                    nom_i = str(item.get("nombre") or "").strip()
                    dni_i = str(item.get("dni") or "").strip()
                    eq_i = str(item.get("equipo") or "").strip()
                    if not dni_i or not eq_i:
                        info_i = select_inventariador(nom_i)
                        if info_i and len(info_i) >= 2:
                            dni_i = dni_i or str(info_i[0] or "").strip()
                            eq_i = eq_i or str(info_i[1] or "").strip()
                    lista_inventariadores.append({"nombre": nom_i, "dni": dni_i, "equipo": eq_i})

        if not lista_inventariadores and "/" in pinv_clean:
            nombres_split = [p.strip() for p in pinv_clean.split("/") if p.strip()]
            dnis_split = [d.strip() for d in ndni_clean.split("/")] if "/" in ndni_clean else [ndni_clean]
            for idx_p, nom_i in enumerate(nombres_split):
                dni_i = dnis_split[idx_p] if idx_p < len(dnis_split) else ""
                eq_i = equi_clean
                if not dni_i or not eq_i:
                    info_i = select_inventariador(nom_i)
                    if info_i and len(info_i) >= 2:
                        dni_i = dni_i or str(info_i[0] or "").strip()
                        eq_i = eq_i or str(info_i[1] or "").strip()
                lista_inventariadores.append({"nombre": nom_i, "dni": dni_i, "equipo": eq_i})

        if not lista_inventariadores:
            guardados_o_estandar = obtener_inventariadores_seleccionados(n_acta, default_count=2)
            if guardados_o_estandar:
                lista_inventariadores = guardados_o_estandar

        if not lista_inventariadores and pinv_clean:
            if not ndni_clean or not equi_clean:
                info_inv = select_inventariador(pinv_clean)
                if info_inv and len(info_inv) >= 2:
                    ndni_clean = ndni_clean or str(info_inv[0] or "").strip()
                    equi_clean = equi_clean or str(info_inv[1] or "").strip()
            lista_inventariadores = [{"nombre": pinv_clean, "dni": ndni_clean, "equipo": equi_clean}]

        if not lista_inventariadores:
            inv_ficha = obtener_inventariador_ficha(n_acta)
            if inv_ficha and len(inv_ficha) >= 3 and str(inv_ficha[0] or "").strip():
                lista_inventariadores = [{
                    "nombre": str(inv_ficha[0] or "").strip(),
                    "dni": str(inv_ficha[1] or "").strip(),
                    "equipo": str(inv_ficha[2] or "").strip(),
                }]

        # Garantizar que cada inventariador tenga su DNI desde el campo `usuario` de la tabla `users`
        for inv_item in lista_inventariadores:
            nom_inv = str(inv_item.get("nombre") or "").strip()
            dni_inv = str(inv_item.get("dni") or "").strip()
            eq_inv = str(inv_item.get("equipo") or "").strip()
            info_db = select_inventariador(nom_inv)
            if info_db and len(info_db) >= 2:
                dni_db = str(info_db[0] or "").strip()
                eq_db = str(info_db[1] or "").strip()
                if dni_db:
                    dni_inv = dni_db
                if eq_db and not eq_inv:
                    eq_inv = eq_db
            inv_item["dni"] = _resolver_dni_configurado(nom_inv, dni_inv)
            inv_item["equipo"] = eq_inv

        if not equi_clean and lista_inventariadores:
            equi_clean = next((x.get("equipo", "") for x in lista_inventariadores if x.get("equipo")), "")

        partes_encabezado_inv = []
        for inv_item in lista_inventariadores:
            n_txt = inv_item.get("nombre", "")
            d_txt = inv_item.get("dni", "")
            partes_encabezado_inv.append(f"{n_txt} - {d_txt}" if d_txt else n_txt)
        texto_encabezado_inv = "<br/>".join(partes_encabezado_inv)

        mostrar_emp_equipo = bool(layout_cfg.get("mostrar_empresa_equipo", True))
        nombre_emp_cfg = str(layout_cfg.get("nombre_empresa", "ACONTAR S.A.C.") or "").strip()
        mostrar_emp_pie = bool(layout_cfg.get("mostrar_empresa_pie", True))
        texto_pie_cfg = str(
            layout_cfg.get(
                "texto_pie_empresa",
                "Servicio de Toma de Inventario Físico — ACONTAR ESPECIALISTAS CONTABLES S.A.C.",
            )
            or ""
        ).strip()

        local = str(v2)
        area = str(v3)
        oficina = str(v4)
        responsable = str(usuario_resp or "").strip() or str(v6)
        dni = _resolver_dni_configurado(responsable, str(dni_resp or "").strip() or str(v5))
        ufisica = local + " - " + oficina
        if mostrar_emp_equipo and nombre_emp_cfg:
            if equi_clean and nombre_emp_cfg.upper() not in equi_clean.upper():
                equipo = f"{equi_clean} - {nombre_emp_cfg}"
            else:
                equipo = equi_clean or nombre_emp_cfg
        else:
            equipo = equi_clean

        # Persistir automáticamente en BD cualquier edición de DNI de usuario o inventariador
        try:
            actualizar_dni_desde_ficha(
                n_acta=n_acta,
                dni_resp=dni,
                nombre_resp=responsable,
                lista_inventariadores=lista_inventariadores,
            )
        except Exception:
            pass

        # ==============================================================================
        # 2. SECCIÓN DE USUARIO Y PERSONAL INVENTARIADOR 100% INDEPENDIENTE DE LAS 14 COLUMNAS
        #    Puede ajustar libremente la proporción de ancho entre izquierda y derecha
        #    y el espaciado entre líneas (`INTERLINEADO_CABECERA`).
        # ==============================================================================
        PROPORCION_COL_USUARIO = 0.54       # 54% del ancho para Usuario (izq) y 46% para Inventariador (der)
        INTERLINEADO_CABECERA = 10.2        # Espacio vertical entre líneas (leading) dentro del bloque

        h_cab = ParagraphStyle(
            name='CabeceraInfo',
            fontSize=7.0,
            leading=INTERLINEADO_CABECERA,
        )
        h_entidad = ParagraphStyle(
            name='CabeceraEntidad',
            fontSize=7.2,
            leading=INTERLINEADO_CABECERA,
            fontName='HELVETICA-BOLD',
        )
        h2 = ParagraphStyle(name='normal_center', fontSize=6.8, alignment=1, leading=7.5)

        texto_col_usuario = (
            f"<b><u>USUARIO</u></b><br/>"
            f"{responsable} - {dni}<br/>"
            f"ÓRGANO O UNIDAD ORGÁNICA: {area}<br/>"
            f"UBICACIÓN FÍSICA: {ufisica}"
        )

        lineas_col_inv = ["<b><u>PERSONAL INVENTARIADOR</u></b>"]
        if texto_encabezado_inv:
            lineas_col_inv.append(texto_encabezado_inv)
        texto_col_inv = "<br/>".join(lineas_col_inv)

        ancho_col_izq = round(ancho_total_tabla * PROPORCION_COL_USUARIO, 1)
        ancho_col_der = round(ancho_total_tabla - ancho_col_izq, 1)

        verif_es_dig = str(tipo_verificacion or "FISICA").strip().upper().startswith("DIG")
        txt_verif = (
            "<b>TIPO DE VERIFICACIÓN: FÍSICA  (___)   DIGITAL  ( X )</b>"
            if verif_es_dig
            else "<b>TIPO DE VERIFICACIÓN: FÍSICA  ( X )   DIGITAL  (___)</b>"
        )
        txt_tele = (
            "<b>ASIGNADO PARA TELETRABAJO: SI  ( X )   NO  (  )</b>"
            if bool(teletrabajo)
            else "<b>ASIGNADO PARA TELETRABAJO: SI  (  )   NO  ( X )</b>"
        )

        tabla_datos_cabecera = Table(
            [
                [Paragraph(str(entidad), h_entidad), Paragraph(f"<b>FECHA:</b> {fecha}", h_cab)],
                [Paragraph(texto_col_usuario, h_cab), Paragraph(texto_col_inv, h_cab)],
                [
                    Paragraph(txt_verif, h_cab),
                    Paragraph(txt_tele, h_cab),
                ],
            ],
            colWidths=[ancho_col_izq, ancho_col_der],
            style=[
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                ('LEFTPADDING', (0, 0), (0, -1), 2),
                ('LEFTPADDING', (1, 0), (1, -1), 14),
                ('RIGHTPADDING', (0, 0), (-1, -1), 4),
                ('TOPPADDING', (0, 0), (-1, 1), 2),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 3),
                ('BOTTOMPADDING', (0, 1), (-1, 1), 2),
                # Separación vertical adicional para la fila en negrita de TIPO DE VERIFICACIÓN y TELETRABAJO
                ('TOPPADDING', (0, 2), (-1, 2), 5),
                ('BOTTOMPADDING', (0, 2), (-1, 2), 5),
            ],
        )

        h_hdr_top = ParagraphStyle(
            name='FichaHdrTop',
            fontName='Helvetica-Bold',
            fontSize=6.8,
            leading=7.8,
            alignment=1,
            textColor=pal["header_fg"] if pal["es_color"] else colors.black,
        )
        h_hdr_ord = ParagraphStyle(
            name='FichaHdrOrd',
            fontName='Helvetica-Bold',
            fontSize=5.8,
            leading=6.8,
            alignment=1,
            textColor=pal["header_fg"] if pal["es_color"] else colors.black,
        )
        fila_titulos_indep = [tabla_titulos] + [""] * 13
        fila_cabecera_indep = [tabla_datos_cabecera] + [""] * 13
        t6 = (Paragraph("N° de<br/>ord.", h_hdr_ord), Paragraph("DESCRIPCIÓN", h_hdr_top),)

        enc = ('N°', 'Código\nPatrimonial', 'Denominación', 'Marca', 'Modelo', 'Tipo', 'Color', 'Serie', 'Dimensiones', 'Otros', 'Situa\nción(1)', 'Estado de\nconserv. (2)', 'Observa-\nciones', 'Situación del\nbien en\ndesuso (4)')
        
        table_data.insert(0, enc)
        table_data.insert(0, t6)
        table_data.insert(0, fila_cabecera_indep)
        table_data.insert(0, fila_titulos_indep)
        
        tabla = list(table_data)

        hdr_bg = pal["header_bg"] if pal["es_color"] else '#DBDBDB'
        hdr_fg = pal["header_fg"] if pal["es_color"] else colors.black
        grid_col = pal["borde_int"] if pal["es_color"] else colors.black
        box_col = pal["borde_ext"] if pal["es_color"] else colors.black

        estilo_tabla = [
            # Las filas 0 y 1 contienen las sub-tablas independientes de Títulos y Usuario/Inventariador
            ('SPAN', (0, 0), (-1, 0)),
            ('SPAN', (0, 1), (-1, 1)),
            ('LEFTPADDING', (0, 0), (-1, 1), 0),
            ('RIGHTPADDING', (0, 0), (-1, 1), 0),
            ('TOPPADDING', (0, 0), (-1, 1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, 1), 0),

            # Relleno moderado para encabezados de tabla (filas 2 y 3) y filas de datos (fila 4 en adelante)
            ('TOPPADDING', (0, 2), (-1, 3), 2.5),
            ('BOTTOMPADDING', (0, 2), (-1, 3), 2.5),
            ('TOPPADDING', (0, 4), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 4), (-1, -1), 2),
            ('LEFTPADDING', (0, 2), (-1, -1), 3),
            ('RIGHTPADDING', (0, 2), (-1, -1), 3),

            # Encabezado de columnas de bienes (filas 2 y 3)
            ('SPAN', (1, 2), (13, 2)),
            ('SPAN', (0, 2), (0, 3)),

            # Agrupar para detalles técnicos en filas de datos
            *[
                ('SPAN', (3, i), (9, i)) for i in range(4, len(table_data)-1)
            ],

            # Bordes y fondo del encabezado de la tabla de bienes
            ('GRID', (0, 2), (-1, -2), 0.5, grid_col),
            ('BOX', (0, 2), (-1, -2), 0.75, box_col),
            ('BACKGROUND', (0, 2), (-1, 2), hdr_bg),
            ('BACKGROUND', (0, 3), (-1, 3), hdr_bg),
            ('TEXTCOLOR', (0, 2), (-1, 3), hdr_fg),
            ('FONTNAME', (0, 3), (-1, 3), 'Helvetica-Bold' if pal["es_color"] else 'Helvetica'),
            ('VALIGN', (0, 2), (-1, 2), 'MIDDLE'),
            ('ALIGN', (0, 3), (-1, 3), 'CENTER'),
            ('FONTSIZE', (0, 2), (-1, 3), 7),
            ('VALIGN', (0, 3), (-1, -1), 'MIDDLE'),
            ('SPAN', (0, len(table_data)-1), (-1, len(table_data)-1)),
        ]
        if pal["es_color"]:
            estilo_tabla.append(('LINEBELOW', (0, 3), (-1, 3), 1.5, pal["accent"]))
            for r_z in range(5, len(table_data) - 1, 2):
                if r_z != idx_fila_sobrantes_hdr:
                    estilo_tabla.append(('BACKGROUND', (0, r_z), (-1, r_z), pal["zebra_bg"]))
            if idx_fila_sobrantes_hdr is not None and idx_fila_sobrantes_hdr < len(table_data) - 1:
                estilo_tabla.append(('BACKGROUND', (0, idx_fila_sobrantes_hdr), (-1, idx_fila_sobrantes_hdr), pal["group_bg"]))
                estilo_tabla.append(('LINEBEFORE', (0, idx_fila_sobrantes_hdr), (0, idx_fila_sobrantes_hdr), 2.5, pal["accent"]))

        t = Table(tabla, colWidths, repeatRows=4, style=estilo_tabla)

        elements.append(t)

        # Insertar firmas al final de CADA página usando las coordenadas personalizadas (drag & drop)
        items_firma = construir_items_firma(
            responsable=responsable,
            dni_resp=dni,
            lista_inventariadores=lista_inventariadores,
            layout_cfg=layout_cfg,
        )
        font_size_firma = int(layout_cfg.get("font_size", 8) or 8)

        max_y_firma = max((it["y"] for it in items_firma), default=58.0)
        margin_bottom_cfg = int(float(layout_cfg.get("margin_bottom", 88) or 88))
        margen_inferior = max(margin_bottom_cfg, int(max_y_firma) + 24)

        mostrar_logo_cfg = bool(layout_cfg.get("mostrar_logo", True))
        logo_x_cfg = float(layout_cfg.get("logo_x", 34.0) if layout_cfg.get("logo_x") is not None else 34.0)
        logo_y_cfg = float(layout_cfg.get("logo_y", 536.0) if layout_cfg.get("logo_y") is not None else 536.0)
        logo_h_cfg = float(layout_cfg.get("logo_height", 46.0) or 46.0)
        logo_path_cfg = str(layout_cfg.get("logo_path", "") or "").strip() or None

        doc = SimpleDocTemplate(
            pathpdf,
            pagesize=landscape(A4),
            rightMargin=margin_right,
            leftMargin=margin_left,
            topMargin=margin_top,
            bottomMargin=margen_inferior,
        )

        def dibujar_firmas_en_pagina(canvas_obj, doc_obj):
            canvas_obj.saveState()
            canvas_obj.setStrokeColor(colors.black)
            canvas_obj.setFillColor(colors.black)
            canvas_obj.setLineWidth(0.75)

            for item in items_firma:
                cx = float(item["x"])
                ly = float(item["y"])
                half_w = float(item.get("line_width", 145.0)) / 2.0

                # Línea horizontal de firma
                canvas_obj.line(cx - half_w, ly, cx + half_w, ly)

                # Líneas de texto centradas debajo de la línea de firma
                lineas = item.get("lineas") or []
                for idx_l, texto_linea in enumerate(lineas):
                    if idx_l == 0:
                        canvas_obj.setFont("Helvetica-Bold", font_size_firma)
                    else:
                        canvas_obj.setFont("Helvetica", max(6, font_size_firma - 1))
                    ty = ly - 10 - (idx_l * (font_size_firma + 1.5))
                    canvas_obj.drawCentredString(cx, ty, str(texto_linea))

            # Opción A: Leyenda discreta de la empresa consultora en el centro del pie de página (y=20)
            if mostrar_emp_pie and texto_pie_cfg:
                canvas_obj.setFillColor(colors.HexColor("#475569"))
                canvas_obj.setFont("Helvetica-Oblique", 7)
                canvas_obj.drawCentredString(ancho_pag_pdf / 2.0, 20, texto_pie_cfg)

            canvas_obj.restoreState()

        def create_canvas(*args, **kwargs):
            return PageNumCanvas(
                *args,
                fecha=fecha,
                logo_path=logo_path_cfg,
                mostrar_logo=mostrar_logo_cfg,
                logo_x=logo_x_cfg,
                logo_y=logo_y_cfg,
                logo_height=logo_h_cfg,
                modo_color=modo_color,
                **kwargs,
            )

        doc.build(
            elements,
            onFirstPage=dibujar_firmas_en_pagina,
            onLaterPages=dibujar_firmas_en_pagina,
            canvasmaker=create_canvas,
        )
        return pathpdf


def _nombre_archivo_ficha_seguro(n_acta, oficina: str = "", sufijo: str = "") -> str:
    """Construye un nombre de archivo PDF limpio y seguro para guardar fichas en lote."""
    ofi_clean = re.sub(r'[\\/:*?"<>|]+', " ", str(oficina or "")).strip()
    ofi_clean = re.sub(r"\s{2,}", " ", ofi_clean)[:55]
    acta_pad = str(n_acta).strip().zfill(4) if str(n_acta).strip().isdigit() else str(n_acta).strip()
    base = f"FICHA_{acta_pad}" + (f"_{ofi_clean}" if ofi_clean else "") + (sufijo or "")
    return f"{base}.pdf"


def generar_fichas_lote_carpeta(
    lista_fichas: list[dict],
    carpeta_destino: str,
    opciones_pdf: dict | None = None,
    on_progress=None,
) -> list[str]:
    """
    Genera un archivo PDF individual por cada ficha en `lista_fichas` dentro de `carpeta_destino`.
    Cada elemento de `lista_fichas` debe incluir al menos `acta` (y opcionalmente `oficina`, `es_ocp`).
    """
    os.makedirs(carpeta_destino, exist_ok=True)
    opts = dict(opciones_pdf or {})
    modo_color = opts.get("modo_color", "bn")
    sufijo = "_COLOR" if es_modo_color(modo_color) else "_BN"
    forzar_ocp = opts.pop("forzar_ocp", None)

    generados = []
    total = len(lista_fichas)
    for idx, item in enumerate(lista_fichas, 1):
        acta = str(item.get("acta") or "").strip()
        if not acta:
            continue
        if on_progress:
            on_progress(idx, total, acta, item.get("oficina", ""))

        custodia_ocp = True if forzar_ocp is True else (False if forzar_ocp is False else bool(item.get("es_ocp", False)))
        nombre_pdf = _nombre_archivo_ficha_seguro(acta, item.get("oficina", ""), sufijo=sufijo)
        ruta_out = os.path.join(carpeta_destino, nombre_pdf)

        pdf_path = iniciar_reporte(
            n_acta=acta,
            direccion=ruta_out,
            ndeacta=acta,
            custodia_ocp=custodia_ocp,
            **opts,
        )
        if pdf_path and os.path.exists(pdf_path):
            generados.append(pdf_path)

    return generados


def generar_fichas_lote_consolidado(
    lista_fichas: list[dict],
    ruta_pdf_final: str,
    opciones_pdf: dict | None = None,
    on_progress=None,
) -> str:
    """
    Genera todas las fichas de `lista_fichas` y las une en un único archivo PDF consolidado
    preservando intactos encabezados, logos, firmas y numeración propia de cada ficha.
    """
    import tempfile
    import fitz

    os.makedirs(os.path.dirname(os.path.abspath(ruta_pdf_final)), exist_ok=True)
    opts = dict(opciones_pdf or {})
    forzar_ocp = opts.pop("forzar_ocp", None)

    merged = fitz.open()
    total = len(lista_fichas)
    with tempfile.TemporaryDirectory(prefix="aec_fichas_lote_") as tmp_dir:
        for idx, item in enumerate(lista_fichas, 1):
            acta = str(item.get("acta") or "").strip()
            if not acta:
                continue
            if on_progress:
                on_progress(idx, total, acta, item.get("oficina", ""))

            custodia_ocp = True if forzar_ocp is True else (False if forzar_ocp is False else bool(item.get("es_ocp", False)))
            tmp_pdf = os.path.join(tmp_dir, f"ficha_{idx:04d}_{acta}.pdf")
            iniciar_reporte(
                n_acta=acta,
                direccion=tmp_pdf,
                ndeacta=acta,
                custodia_ocp=custodia_ocp,
                **opts,
            )
            if os.path.exists(tmp_pdf):
                src = fitz.open(tmp_pdf)
                merged.insert_pdf(src)
                src.close()

    if len(merged) == 0:
        merged.close()
        raise RuntimeError("No se generó ninguna página para el lote seleccionado.")

    merged.save(ruta_pdf_final)
    merged.close()
    return ruta_pdf_final