import os
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox as mb
from db.query import (
    reporte_01,
    obtener_catalogos_filtros_reporte,
    consultar_reporte_personalizado,
    obtener_anexo_mef,
)
from reportes.conciliacion import iniciar_conciliacion
from reportes.informe_mef import generar_pdf_anexo_mef
from reportes.reporte_personalizado import (
    COLUMNAS_DISPONIBLES,
    generar_reporte_personalizado_pdf,
)
from gui.gui_informe_mef import ESQUEMAS_ANEXO_MEF
from data.exp_excel import exportar_excel
from utils.export_utils import (
    solicitar_ruta_guardado,
    abrir_archivo_generado,
    generar_nombre_estandar,
)
from utils.pdf_utils import parse_monto
from gui.gui_detalles import Window_detalles
from utils.order_utils import sort_by
from utils.helpers import resource_path
from utils.brand_theme import BRAND_RED_DARK, BRAND_RED_SOFT, BRAND_RED_SELECT, BRAND_RED_BORDER, aplicar_estilos_opcion4
from gui.gui_report_designer import Window_report_designer


OPCION_TODOS = "(Todos)"

PRESETS_COLUMNAS = {
    "ubicacion_usuario": ["cod_pat", "denominacion", "marca", "serie", "estado", "situacion", "local", "area", "oficina", "responsable"],
    "tecnico": ["cod_pat", "denominacion", "marca", "modelo", "serie", "estado", "oficina", "responsable"],
    "contable": ["cod_pat", "denominacion", "cuenta_contable", "val_adq", "valor_neto", "estado", "local", "oficina"],
    "minimo": ["cod_pat", "denominacion", "estado", "oficina", "responsable"],
}

CONDICIONES_UI = [
    ("Todos los bienes", "todos"),
    ("Solo Ubicados (Inventariados)", "ubicados"),
    ("Solo Faltantes", "faltantes"),
    ("Desplazados (otra oficina)", "desplazados"),
]

AGRUPACIONES_PADRON_UI = [
    ("Sin agrupar (listado corrido)", ""),
    ("Agrupar por Local", "local"),
    ("Agrupar por Área", "area"),
    ("Agrupar por Oficina", "oficina"),
    ("Agrupar por Responsable (Usuario)", "responsable"),
    ("Agrupar por Inventariador", "inventariador"),
    ("Agrupar por Cuenta Contable", "cuenta_contable"),
    ("Agrupar por Estado", "estado"),
]

ORDENES_PADRON_UI = [
    ("Cód. Interno", "cod_int"),
    ("Cód. Patrimonial", "cod_pat"),
    ("Denominación (A-Z)", "denominacion"),
    ("Local / Área / Oficina", "ubicacion"),
    ("Responsable (Usuario)", "responsable"),
    ("Cuenta Contable", "cuenta_contable"),
    ("Estado", "estado"),
    ("Valor Adq. (Mayor a Menor)", "val_adq_desc"),
    ("Fecha Inventario (Recientes)", "fecha_inv"),
]

# Reportes que operan sobre el universo completo de bienes patrimoniales (25 columnas + 10 filtros en cascada)
REPORTES_PADRON = {
    1: {
        "titulo": "REPORTE DE BIENES UBICADOS",
        "subtitulo": "Relación general de bienes verificados y ubicados físicamente en el inventario",
        "condicion": "ubicados",
        "agrupar": "oficina",
        "orden": "ubicacion",
        "preset": "ubicacion_usuario",
        "modo_compacto": True,
    },
    4: {
        "titulo": "REPORTE DE BIENES PARA ACTUALIZACIÓN DE VALOR NETO",
        "subtitulo": "Relación valorizada de bienes ubicados con valor neto mínimo para actualización contable",
        "condicion": "ubicados",
        "agrupar": "cuenta_contable",
        "orden": "cuenta_contable",
        "preset": "contable",
        "modo_compacto": False,
        "filtro_valor_neto_uno": True,
    },
    5: {
        "titulo": "REPORTE DE BIENES EN DESUSO O DEPÓSITOS",
        "subtitulo": "Bienes ubicados identificados en condición de desuso o almacenados en depósitos",
        "condicion": "ubicados",
        "agrupar": "oficina",
        "orden": "ubicacion",
        "preset": "ubicacion_usuario",
        "modo_compacto": True,
        "prefiltro_desuso": True,
    },
    7: {
        "titulo": "REPORTE DE BIENES FALTANTES",
        "subtitulo": "Bienes registrados en el patrimonio que aún no han sido localizados (Faltantes)",
        "condicion": "faltantes",
        "agrupar": "oficina",
        "orden": "ubicacion",
        "preset": "ubicacion_usuario",
        "modo_compacto": True,
    },
    12: {
        "titulo": "REPORTE DE BIENES UBICADOS POR CUENTA",
        "subtitulo": "Detalle contable de bienes ubicados agrupados por cuenta patrimonial",
        "condicion": "ubicados",
        "agrupar": "cuenta_contable",
        "orden": "cuenta_contable",
        "preset": "contable",
        "modo_compacto": False,
    },
    13: {
        "titulo": "REPORTE DE BIENES FALTANTES POR CUENTA",
        "subtitulo": "Detalle contable de bienes faltantes agrupados por cuenta patrimonial",
        "condicion": "faltantes",
        "agrupar": "cuenta_contable",
        "orden": "cuenta_contable",
        "preset": "contable",
        "modo_compacto": False,
    },
}

# Reportes de tablas especializadas (con filtros dinámicos, selector de columnas, agrupación y formato PDF B/N)
REPORTES_ESPECIALES = {
    2: {
        "titulo": "REPORTE DE BIENES DE OTRAS ENTIDADES",
        "subtitulo": "Bienes localizados que pertenecen o están registrados por otras instituciones",
        "filtros_cols": ["ubicacion", "estado", "entidad_afectante"],
        "agrupar_cols": ["entidad_afectante", "ubicacion", "estado"],
        "agrupar_defecto": "entidad_afectante",
        "soporta_compacto": False,
        "cols": [
            {"key": "cod_pat",           "label": "Código\nPatrimonial", "ui": "Cód. Patrimonial",  "peso": 70,  "align": "CENTER"},
            {"key": "denominacion",      "label": "Denominación",        "ui": "Denominación",      "peso": 170, "align": "LEFT"},
            {"key": "ubicacion",         "label": "Ubicación",           "ui": "Ubicación",         "peso": 210, "align": "LEFT"},
            {"key": "estado",            "label": "Estado",              "ui": "Estado",            "peso": 44,  "align": "CENTER"},
            {"key": "entidad_afectante", "label": "Entidad\nAfectante",  "ui": "Entidad Afectante", "peso": 180, "align": "LEFT"},
        ],
    },
    3: {
        "titulo": "REPORTE DE BIENES QUE NO COINCIDEN CON LA DESCRIPCIÓN",
        "subtitulo": "Bienes cuya descripción verificada en campo difiere de la denominación registrada originalmente",
        "filtros_cols": ["ubicacion", "estado"],
        "agrupar_cols": ["ubicacion", "estado"],
        "agrupar_defecto": "",
        "soporta_compacto": False,
        "cols": [
            {"key": "cod_int",        "label": "Código\nInterno",       "ui": "Cód. Interno",           "peso": 42,  "align": "CENTER"},
            {"key": "cod_pat",        "label": "Código\nPatrimonial",   "ui": "Cód. Patrimonial",       "peso": 68,  "align": "CENTER"},
            {"key": "den_registrada", "label": "Denominación\nRegistrada", "ui": "Denom. Registrada",   "peso": 165, "align": "LEFT"},
            {"key": "ubicacion",      "label": "Ubicación",             "ui": "Ubicación",              "peso": 180, "align": "LEFT"},
            {"key": "estado",         "label": "Estado",                "ui": "Estado",                 "peso": 42,  "align": "CENTER"},
            {"key": "den_corregida",  "label": "Denominación\nCorregida", "ui": "Denom. Corregida",     "peso": 165, "align": "LEFT"},
        ],
    },
    6: {
        "titulo": "REPORTE DE BIENES AFECTADOS EN USO O PRÉSTAMO",
        "subtitulo": "Bienes entregados o recibidos bajo modalidad de afectación en uso o préstamo",
        "filtros_cols": ["estado", "afectante"],
        "agrupar_cols": ["afectante", "estado"],
        "agrupar_defecto": "afectante",
        "soporta_compacto": True,
        "cols": [
            {"key": "cod_int",      "label": "Código\nInterno",         "ui": "Cód. Interno",            "peso": 40,  "align": "CENTER"},
            {"key": "cod_pat",      "label": "Código\nPatrimonial",     "ui": "Cód. Patrimonial",        "peso": 68,  "align": "CENTER"},
            {"key": "denominacion", "label": "Denominación",            "ui": "Denominación",            "peso": 160, "align": "LEFT"},
            {"key": "estado",       "label": "Estado",                  "ui": "Estado",                  "peso": 42,  "align": "CENTER"},
            {"key": "marca",        "label": "Marca",                   "ui": "Marca",                   "peso": 55,  "align": "LEFT"},
            {"key": "modelo",       "label": "Modelo",                  "ui": "Modelo",                  "peso": 55,  "align": "LEFT"},
            {"key": "serie",        "label": "Serie",                   "ui": "Serie",                   "peso": 58,  "align": "LEFT"},
            {"key": "color",        "label": "Tipo / Color",            "ui": "Tipo / Color",            "peso": 52,  "align": "LEFT"},
            {"key": "afectante",    "label": "Afectante o\nBeneficiario", "ui": "Afectante / Benef.",    "peso": 150, "align": "LEFT"},
        ],
    },
    8: {
        "titulo": "REPORTE DE BIENES SOBRANTES",
        "subtitulo": "Bienes encontrados físicamente sin código o registro patrimonial previo (Sobrantes)",
        "filtros_cols": ["ubicacion", "estado"],
        "agrupar_cols": ["ubicacion", "estado"],
        "agrupar_defecto": "estado",
        "soporta_compacto": True,
        "cols": [
            {"key": "ubicacion",    "label": "Ubicación",    "ui": "Ubicación",    "peso": 165, "align": "LEFT"},
            {"key": "denominacion", "label": "Denominación", "ui": "Denominación", "peso": 165, "align": "LEFT"},
            {"key": "estado",       "label": "Estado",       "ui": "Estado",       "peso": 44,  "align": "CENTER"},
            {"key": "marca",        "label": "Marca",        "ui": "Marca",        "peso": 55,  "align": "LEFT"},
            {"key": "modelo",       "label": "Modelo",       "ui": "Modelo",       "peso": 55,  "align": "LEFT"},
            {"key": "serie",        "label": "Serie",        "ui": "Serie",        "peso": 58,  "align": "LEFT"},
            {"key": "tipo",         "label": "Tipo",         "ui": "Tipo",         "peso": 50,  "align": "LEFT"},
            {"key": "color",        "label": "Color",        "ui": "Color",        "peso": 48,  "align": "LEFT"},
            {"key": "dimension",    "label": "Dimensión",    "ui": "Dimensión",    "peso": 56,  "align": "LEFT"},
        ],
    },
    9: {
        "titulo": "REPORTE DE BIENES DADOS DE BAJA SIN DISPOSICIÓN",
        "subtitulo": "Bienes dados de baja que aún permanecen físicamente sin disposición final",
        "filtros_cols": ["ubicacion", "estado", "resolucion"],
        "agrupar_cols": ["resolucion", "ubicacion", "estado"],
        "agrupar_defecto": "resolucion",
        "soporta_compacto": True,
        "cols": [
            {"key": "cod_int",      "label": "Código\nInterno",     "ui": "Cód. Interno",     "peso": 40,  "align": "CENTER"},
            {"key": "cod_pat",      "label": "Código\nPatrimonial", "ui": "Cód. Patrimonial", "peso": 64,  "align": "CENTER"},
            {"key": "denominacion", "label": "Denominación",        "ui": "Denominación",     "peso": 150, "align": "LEFT"},
            {"key": "ubicacion",    "label": "Ubicación",           "ui": "Ubicación",        "peso": 145, "align": "LEFT"},
            {"key": "estado",       "label": "Estado",              "ui": "Estado",           "peso": 42,  "align": "CENTER"},
            {"key": "marca",        "label": "Marca",               "ui": "Marca",            "peso": 52,  "align": "LEFT"},
            {"key": "modelo",       "label": "Modelo",              "ui": "Modelo",           "peso": 52,  "align": "LEFT"},
            {"key": "serie",        "label": "Serie",               "ui": "Serie",            "peso": 56,  "align": "LEFT"},
            {"key": "color",        "label": "Color",               "ui": "Color",            "peso": 48,  "align": "LEFT"},
            {"key": "tipo",         "label": "Tipo",                "ui": "Tipo",             "peso": 48,  "align": "LEFT"},
            {"key": "resolucion",   "label": "Resolución",          "ui": "Resolución",       "peso": 75,  "align": "CENTER"},
        ],
    },
    10: {
        "titulo": "CONCILIACIÓN DE INVENTARIO",
        "subtitulo": "Resumen contable comparativo entre el registro patrimonial y el inventario físico",
        "filtros_cols": ["cuenta", "subcuenta"],
        "agrupar_cols": ["cuenta"],
        "agrupar_defecto": "",
        "soporta_compacto": False,
        "es_conciliacion": True,
        "cols": [
            {"key": "cuenta",       "label": "Cuenta",                      "ui": "Cuenta",             "peso": 42,  "align": "CENTER"},
            {"key": "subcuenta",    "label": "SubCuenta",                   "ui": "SubCuenta",          "peso": 65,  "align": "CENTER"},
            {"key": "denominacion", "label": "Denominación",                "ui": "Denominación",       "peso": 195, "align": "LEFT"},
            {"key": "val_pat",      "label": "Registro\nPatrimonial\nValor", "ui": "Valor Reg.",        "peso": 68,  "align": "RIGHT"},
            {"key": "cant_pat",     "label": "Cantidad\nRegistrados",       "ui": "Cant. Reg.",         "peso": 52,  "align": "CENTER"},
            {"key": "val_inv",      "label": "Resultado\nInventario\nValor", "ui": "Valor Inv.",        "peso": 68,  "align": "RIGHT"},
            {"key": "cant_inv",     "label": "Cantidad\nInventariados",     "ui": "Cant. Inv.",         "peso": 52,  "align": "CENTER"},
            {"key": "val_falt",     "label": "Valor\nFaltantes",            "ui": "Valor Falt.",        "peso": 68,  "align": "RIGHT"},
            {"key": "cant_falt",    "label": "Cantidad\nFaltantes",         "ui": "Cant. Falt.",        "peso": 52,  "align": "CENTER"},
        ],
    },
    11: {
        "titulo": "REPORTE DE BIENES QUE REQUIEREN ACTUALIZACIÓN TÉCNICA",
        "subtitulo": "Comparativa de bienes cuyos datos técnicos verificados difieren del registro original",
        "filtros_cols": ["detalle", "estado"],
        "agrupar_cols": ["estado", "detalle"],
        "agrupar_defecto": "",
        "soporta_compacto": True,
        "cols": [
            {"key": "cod_int",      "label": "Código\nInterno",     "ui": "Cód. Interno",     "peso": 36,  "align": "CENTER"},
            {"key": "cod_pat",      "label": "Código\nPatrimonial", "ui": "Cód. Patrimonial", "peso": 60,  "align": "CENTER"},
            {"key": "denominacion", "label": "Denominación",        "ui": "Denominación",     "peso": 145, "align": "LEFT"},
            {"key": "detalle",      "label": "Detalle",             "ui": "Detalle",          "peso": 80,  "align": "LEFT"},
            {"key": "estado",       "label": "Estado",              "ui": "Estado",           "peso": 40,  "align": "CENTER"},
            {"key": "marca",        "label": "Marca",               "ui": "Marca",            "peso": 52,  "align": "LEFT"},
            {"key": "modelo",       "label": "Modelo",              "ui": "Modelo",           "peso": 52,  "align": "LEFT"},
            {"key": "tipo",         "label": "Tipo",                "ui": "Tipo",             "peso": 50,  "align": "LEFT"},
            {"key": "serie",        "label": "Serie",               "ui": "Serie",            "peso": 54,  "align": "LEFT"},
            {"key": "color",        "label": "Color",               "ui": "Color",            "peso": 48,  "align": "LEFT"},
            {"key": "dimension",    "label": "Dimensión",           "ui": "Dimensión",        "peso": 50,  "align": "LEFT"},
            {"key": "obs",          "label": "Observación",         "ui": "Observación",      "peso": 70,  "align": "LEFT"},
        ],
    },
}


# Reportes Oficiales MEF (Directiva N° 0006-2021-EF/54.01) mapeados a valor = 101..111
REPORTES_MEF = {
    101: ("BIENES UBICADOS POR TIPO DE VERIFICACIÓN", "Directiva N° 0006-2021-EF/54.01 — Verificación física y digital", "bienes_std", "oficina"),
    102: ("BIENES UBICADOS POR ESTADO DE CONSERVACIÓN", "Directiva N° 0006-2021-EF/54.01 — Bueno, Regular, Malo, Chatarra y RAEE", "bienes_std", "estado"),
    103: ("BIENES POR SITUACIÓN DE USO", "Directiva N° 0006-2021-EF/54.01 — Uso y Desuso", "bienes_std", "situacion"),
    104: ("BIENES MUEBLES PATRIMONIALES FALTANTES", "Directiva N° 0006-2021-EF/54.01 — Bienes del padrón no ubicados", "bienes_std", "oficina"),
    105: ("BIENES SOBRANTES POR ESTADO DE CONSERVACIÓN", "Directiva N° 0006-2021-EF/54.01 — Sobrantes activos clasificados por estado", "bienes_std", "estado"),
    106: ("BIENES ASIGNADOS EN TELETRABAJO", "Directiva N° 0006-2021-EF/54.01 — Bienes asignados bajo modalidad teletrabajo", "bienes_std", "responsable"),
    107: ("BIENES CON ACTOS DE ADMINISTRACIÓN", "Directiva N° 0006-2021-EF/54.01 — Afectación y cesión en uso (afectante/beneficiario)", "actos", "tipo_acto"),
    108: ("BIENES DADOS DE BAJA SIN DISPOSICIÓN", "Directiva N° 0006-2021-EF/54.01 — Bajas ubicadas y no ubicadas", "baja", "condicion_baja"),
    109: ("BIENES ERRÓNEAMENTE REGISTRADOS", "Directiva N° 0006-2021-EF/54.01 — Denominación incorrecta, terceros y otros", "errores", "tipo_error"),
    110: ("BIENES TOTALMENTE DEPRECIADOS", "Directiva N° 0006-2021-EF/54.01 — Bienes con valor neto mínimo y depreciación acumulada", "depreciados", "cuenta_contable"),
    111: ("BIENES EN AMBIENTES BAJO CUSTODIA DE LA OCP", "Directiva N° 0006-2021-EF/54.01 — Propuestos para baja, mantenimiento, disponibles y sobrantes", "bienes_std", "destino_ocp"),
}


class Window_reporte(tk.Toplevel):
    """
    Ventana unificada de reportes del inventario con todas las opciones de
    Reporte Personalizado (filtros múltiples, agrupación, orden, selector de columnas,
    Hoja Resumen, Modo Compacto, Salto de página por grupo, Col. Verificación y Firmas).
    """

    def __init__(self, root=None, valor=None, user=None, team=None):
        super().__init__(root)
        self.root = root
        self.user = user
        self.team = team
        self.valor = valor if valor is not None else 1
        self._es_mef = self.valor in REPORTES_MEF
        self._mef_num = (self.valor - 100) if self._es_mef else None
        self._anexo_mef = None
        self._es_padron = (not self._es_mef) and (self.valor in REPORTES_PADRON)

        if self._es_mef:
            tit_m, sub_m, tipo_m, agr_m = REPORTES_MEF[self.valor]
            esq_m = ESQUEMAS_ANEXO_MEF.get(tipo_m, ESQUEMAS_ANEXO_MEF["bienes_std"])
            cols_m = list(COLUMNAS_DISPONIBLES) if tipo_m == "bienes_std" else list(esq_m["cols"])
            if self._mef_num == 11 and not any(c["key"] == "destino_ocp" for c in cols_m):
                cols_m.append({"key": "destino_ocp", "label": "Destino OCP", "ui": "Destino OCP", "peso": 95, "align": "LEFT"})
            cond_mef = "faltantes" if self._mef_num == 4 else ("ubicados" if self._mef_num in (1, 2, 3, 6, 11) else "todos")
            self._cfg = {
                "titulo": tit_m,
                "subtitulo": sub_m,
                "tipo_mef": tipo_m,
                "condicion": cond_mef,
                "filtros_cols": list(esq_m["filtros"]),
                "agrupar_cols": [k for _lbl, k in esq_m["agrupar"] if k],
                "agrupar": agr_m,
                "agrupar_defecto": agr_m,
                "orden": "ubicacion",
                "preset": "ubicacion_usuario",
                "soporta_compacto": True,
                "modo_compacto": True,
                "cols": cols_m,
            }
        elif self._es_padron:
            self._cfg = REPORTES_PADRON[self.valor]
        else:
            self._cfg = REPORTES_ESPECIALES.get(self.valor, REPORTES_ESPECIALES[8])

        self._es_mef_padron = self._es_mef and (self._cfg.get("tipo_mef") == "bienes_std")
        self._usa_panel_completo = self._es_padron or self._es_mef_padron

        self.registros_base = []       # Datos sin filtrar (modo especial)
        self.registros_actuales = []   # Datos visibles tras filtros
        self.catalogos = {}            # Catálogos cascada (modo padrón)
        self._col_vars = {}
        self._cols_activas = []
        self._filtros_esp_vars = {}    # {col_key: StringVar}
        self._filtros_esp_cbx = {}     # {col_key: Combobox}
        self._titulo_editado_manual = False
        self._filtro_job = None
        self.fila_totales_10 = None

        self.arc = self._cfg["titulo"]
        self.title(f"{self.arc.title()} — AcontarSoft")
        self.configure(bg="#f8fafc")
        self.resizable(True, True)

        self._cargar_favicon()
        self._centrar_ventana(1260, 740)
        self.minsize(980, 580)
        self._configurar_estilos()

        self._init_variables()
        self._construir_ui()
        self._cargar_datos_iniciales()
        self.lift()
        self.focus_set()

    # -------------------------------------------------------------------------
    # CONFIGURACIÓN DE VENTANA Y ESTILOS
    # -------------------------------------------------------------------------
    def _cargar_favicon(self):
        try:
            self.iconbitmap(resource_path("img/favicon.ico"))
        except Exception:
            pass

    def _centrar_ventana(self, w, h):
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        tw = min(w, max(980, sw - 40))
        th = min(h, max(580, sh - 70))
        x = max(0, (sw - tw) // 2)
        y = max(0, (sh - th) // 2)
        self.geometry(f"{tw}x{th}+{x}+{y}")

    def _configurar_estilos(self):
        style = ttk.Style(self)
        style.configure(
            "Reporte.TLabelframe",
            background="#ffffff",
            relief="solid",
            borderwidth=1,
            bordercolor="#e2e8f0",
        )
        style.configure(
            "Reporte.TLabelframe.Label",
            background="#ffffff",
            foreground="#0f172a",
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "Reporte.Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#0f172a",
            font=("Segoe UI", 8),
            rowheight=23,
        )
        style.configure(
            "Reporte.Treeview.Heading",
            background="#f1f5f9",
            foreground="#334155",
            font=("Segoe UI", 8, "bold"),
            padding=(4, 5),
        )
        style.map(
            "Reporte.Treeview",
            background=[("selected", BRAND_RED_SELECT)],
            foreground=[("selected", "#0f172a")],
        )
        style.configure("RepCheck.TCheckbutton", background="#ffffff", font=("Segoe UI", 8))
        aplicar_estilos_opcion4(self)

    def _columnas_catalogo(self) -> list[dict]:
        return list(COLUMNAS_DISPONIBLES) if self._es_padron else list(self._cfg["cols"])

    def _agrupaciones_activas(self) -> list[tuple[str, str]]:
        if self._usa_panel_completo:
            base = list(AGRUPACIONES_PADRON_UI)
            if self._mef_num == 11:
                base.append(("Agrupar por Destino OCP", "destino_ocp"))
            return base
        return list(self._agrup_esp_ui)

    def _ordenes_activos(self) -> list[tuple[str, str]]:
        return list(ORDENES_PADRON_UI) if self._usa_panel_completo else list(self._orden_esp_ui)

    def _init_variables(self):
        # Variables comunes de diseño y exportación PDF
        self.var_texto = tk.StringVar(value="")
        self.var_titulo = tk.StringVar(value=self._cfg["titulo"])
        self.var_orientacion = tk.StringVar(value="Horizontal (A4 Paisaje)")
        self.var_hoja_resumen = tk.BooleanVar(value=(not self._cfg.get("es_conciliacion", False)))
        self.var_solo_resumen = tk.BooleanVar(value=False)
        self.var_modo_compacto = tk.BooleanVar(value=bool(self._cfg.get("modo_compacto", False)))
        self.var_salto_grupo = tk.BooleanVar(value=False)
        self.var_col_verif = tk.BooleanVar(value=False)
        self.var_firmas = tk.BooleanVar(value=False)

        if self._usa_panel_completo:
            cond_key = self._cfg.get("condicion", "todos")
            cond_lbl = next((lbl for lbl, k in CONDICIONES_UI if k == cond_key), CONDICIONES_UI[0][0])
            self.var_condicion = tk.StringVar(value=cond_lbl)
            self.var_local = tk.StringVar(value=OPCION_TODOS)
            self.var_area = tk.StringVar(value=OPCION_TODOS)
            self.var_oficina = tk.StringVar(value=OPCION_TODOS)
            self.var_responsable = tk.StringVar(value=OPCION_TODOS)
            self.var_inventariador = tk.StringVar(value=OPCION_TODOS)
            self.var_estado = tk.StringVar(value=OPCION_TODOS)
            self.var_situacion = tk.StringVar(value=OPCION_TODOS)
            self.var_cuenta = tk.StringVar(value=OPCION_TODOS)
            self.var_equipo = tk.StringVar(value=OPCION_TODOS)

            agr_ui = self._agrupaciones_activas()
            agr_key = self._cfg.get("agrupar", "")
            agr_lbl = next((lbl for lbl, k in agr_ui if k == agr_key), agr_ui[0][0])
            self.var_agrupar = tk.StringVar(value=agr_lbl)

            ord_key = self._cfg.get("orden", "cod_int")
            ord_lbl = next((lbl for lbl, k in ORDENES_PADRON_UI if k == ord_key), ORDENES_PADRON_UI[0][0])
            self.var_orden = tk.StringVar(value=ord_lbl)
        else:
            for fk in self._cfg.get("filtros_cols", []):
                self._filtros_esp_vars[fk] = tk.StringVar(value=OPCION_TODOS)

            cols_map = {c["key"]: c["ui"] for c in self._cfg["cols"]}
            self._agrup_esp_ui = [("Sin agrupar (listado corrido)", "")] + [
                (f"Agrupar por {cols_map[k]}", k)
                for k in self._cfg.get("agrupar_cols", [])
                if k in cols_map
            ]
            agr_def = self._cfg.get("agrupar_defecto", "")
            agr_lbl = next((lbl for lbl, k in self._agrup_esp_ui if k == agr_def), self._agrup_esp_ui[0][0])
            self.var_agrupar = tk.StringVar(value=agr_lbl)

            self._orden_esp_ui = [(c["ui"], c["key"]) for c in self._cfg["cols"]]
            self.var_orden = tk.StringVar(value=self._orden_esp_ui[0][0] if self._orden_esp_ui else "")

        for col in self._columnas_catalogo():
            if self._usa_panel_completo:
                self._col_vars[col["key"]] = tk.BooleanVar(value=False)
            elif self._es_mef:
                self._col_vars[col["key"]] = tk.BooleanVar(value=bool(col.get("def", True)))
            else:
                self._col_vars[col["key"]] = tk.BooleanVar(value=True)

    # -------------------------------------------------------------------------
    # CONSTRUCCIÓN DE INTERFAZ (IDÉNTICA A REPORTE PERSONALIZADO, SIN EMOJIS)
    # -------------------------------------------------------------------------
    def _construir_ui(self):
        cont = tk.Frame(self, bg="#f8fafc")
        cont.pack(fill="both", expand=True, padx=12, pady=8)

        # 1. Cabecera con título, subtítulo y KPIs en vivo
        header = tk.Frame(cont, bg="#ffffff", bd=1, relief="solid", padx=12, pady=8)
        header.pack(fill="x", pady=(0, 6))

        f_tit = tk.Frame(header, bg="#ffffff")
        f_tit.pack(side="left", fill="x", expand=True)

        self.lblTit = tk.Label(
            f_tit,
            text=self._cfg["titulo"],
            font=("Segoe UI", 11, "bold"),
            bg="#ffffff",
            fg="#0f172a",
            anchor="w",
        )
        self.lblTit.pack(fill="x")

        self.lblSub = tk.Label(
            f_tit,
            text=self._cfg["subtitulo"],
            font=("Segoe UI", 8),
            bg="#ffffff",
            fg="#64748b",
            anchor="w",
        )
        self.lblSub.pack(fill="x")

        self.lbl_kpi = tk.Label(
            header,
            text="0 registros",
            bg=BRAND_RED_SOFT,
            fg=BRAND_RED_DARK,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=5,
            bd=0,
            highlightbackground=BRAND_RED_BORDER,
            highlightthickness=1,
        )
        self.lbl_kpi.pack(side="right", padx=(8, 0))

        # 2. Barra inferior fija (empaquetada primero con side='bottom' para ser siempre visible)
        footer = tk.Frame(cont, bg="#f8fafc")
        footer.pack(side="bottom", fill="x", pady=(6, 0))

        tk.Label(
            footer,
            text="Clic en encabezado para ordenar  |  Doble clic en una fila para ver detalles del bien",
            bg="#f8fafc",
            fg="#64748b",
            font=("Segoe UI", 8, "italic"),
        ).pack(side="left")

        ttk.Button(
            footer,
            text="Exportar PDF (Color)",
            style="Primary.TButton",
            command=lambda: self.exportar_pdf(modo_color="color"),
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            footer,
            text="Exportar PDF (B/N)",
            command=lambda: self.exportar_pdf(modo_color="bn"),
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            footer,
            text="Exportar Excel",
            command=self.exportar_datos,
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            footer,
            text="Plantilla / Logo",
            command=self.abrir_personalizador,
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            footer,
            text="Recargar",
            command=self._cargar_datos_iniciales,
        ).pack(side="right", padx=(6, 0))

        # 3. Panel de 2 Pestañas (1. Filtros | 2. Columnas, Agrupación y Formato PDF)
        nb = ttk.Notebook(cont)
        nb.pack(fill="x", pady=(0, 6))

        tab_filtros = tk.Frame(nb, bg="#ffffff", padx=10, pady=8)
        nb.add(tab_filtros, text="  1. Filtros  ")
        if self._usa_panel_completo:
            self._construir_tab_filtros_padron(tab_filtros)
        else:
            self._construir_tab_filtros_especial(tab_filtros)

        tab_diseno = tk.Frame(nb, bg="#ffffff", padx=10, pady=8)
        nb.add(tab_diseno, text="  2. Columnas, Agrupación y Formato PDF  ")
        self._construir_tab_diseno(tab_diseno)

        # 4. Tabla de Vista Previa (Treeview)
        self.frame_tabla = ttk.LabelFrame(
            cont,
            text=" Vista Previa del Reporte ",
            style="Reporte.TLabelframe",
            padding=6,
        )
        self.frame_tabla.pack(fill="both", expand=True)
        self.frame_tabla.rowconfigure(0, weight=1)
        self.frame_tabla.columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(self.frame_tabla, show="headings", style="Reporte.Treeview")
        self.tree.tag_configure("odd", background="#ffffff")
        self.tree.tag_configure("even", background="#f8fafc")
        self.tree.tag_configure("totales", background="#e2e8f0", foreground="#0f172a", font=("Segoe UI", 8, "bold"))

        sb_v = ttk.Scrollbar(self.frame_tabla, orient="vertical", command=self.tree.yview)
        sb_h = ttk.Scrollbar(self.frame_tabla, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=sb_v.set, xscrollcommand=sb_h.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        sb_v.grid(row=0, column=1, sticky="ns")
        sb_h.grid(row=1, column=0, sticky="ew")
        self.tree.bind("<Double-Button-1>", self.abrir_detalle_bien)

    def _construir_tab_filtros_padron(self, parent):
        for c in (1, 3, 5, 7):
            parent.columnconfigure(c, weight=1)

        # Fila 0: Condición | Local | Área | Oficina
        tk.Label(parent, text="Condición:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 4), pady=3)
        estado_cond = "disabled" if self._es_mef_padron else "readonly"
        self.cbx_cond = ttk.Combobox(parent, textvariable=self.var_condicion, values=[x[0] for x in CONDICIONES_UI], state=estado_cond, width=22, font=("Segoe UI", 8))
        self.cbx_cond.grid(row=0, column=1, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_cond.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(parent, text="Local / Sede:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=0, column=2, sticky="w", padx=(0, 4), pady=3)
        self.cbx_local = ttk.Combobox(parent, textvariable=self.var_local, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_local.grid(row=0, column=3, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_local.bind("<<ComboboxSelected>>", self._on_local_change)

        tk.Label(parent, text="Área:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=0, column=4, sticky="w", padx=(0, 4), pady=3)
        self.cbx_area = ttk.Combobox(parent, textvariable=self.var_area, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_area.grid(row=0, column=5, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_area.bind("<<ComboboxSelected>>", self._on_area_change)

        tk.Label(parent, text="Oficina:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=0, column=6, sticky="w", padx=(0, 4), pady=3)
        self.cbx_oficina = ttk.Combobox(parent, textvariable=self.var_oficina, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_oficina.grid(row=0, column=7, sticky="ew", pady=3)
        self.cbx_oficina.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        # Fila 1: Responsable | Inventariador | Estado | Situación
        tk.Label(parent, text="Responsable:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 4), pady=3)
        self.cbx_resp = ttk.Combobox(parent, textvariable=self.var_responsable, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_resp.grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_resp.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(parent, text="Inventariador:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=1, column=2, sticky="w", padx=(0, 4), pady=3)
        self.cbx_inv = ttk.Combobox(parent, textvariable=self.var_inventariador, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_inv.grid(row=1, column=3, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_inv.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(parent, text="Estado:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=1, column=4, sticky="w", padx=(0, 4), pady=3)
        self.cbx_est = ttk.Combobox(parent, textvariable=self.var_estado, state="readonly", width=18, font=("Segoe UI", 8))
        self.cbx_est.grid(row=1, column=5, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_est.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(parent, text="Situación:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=1, column=6, sticky="w", padx=(0, 4), pady=3)
        self.cbx_sit = ttk.Combobox(parent, textvariable=self.var_situacion, state="readonly", width=18, font=("Segoe UI", 8))
        self.cbx_sit.grid(row=1, column=7, sticky="ew", pady=3)
        self.cbx_sit.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        # Fila 2: Cuenta Contable | Equipo | Buscar texto | Botones
        tk.Label(parent, text="Cuenta Contable:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=2, column=0, sticky="w", padx=(0, 4), pady=3)
        self.cbx_cta = ttk.Combobox(parent, textvariable=self.var_cuenta, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_cta.grid(row=2, column=1, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_cta.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(parent, text="Equipo:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=2, column=2, sticky="w", padx=(0, 4), pady=3)
        self.cbx_eq = ttk.Combobox(parent, textvariable=self.var_equipo, state="readonly", width=18, font=("Segoe UI", 8))
        self.cbx_eq.grid(row=2, column=3, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_eq.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(parent, text="Buscar texto:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=2, column=4, sticky="w", padx=(0, 4), pady=3)
        etr_txt = ttk.Entry(parent, textvariable=self.var_texto, font=("Segoe UI", 8))
        etr_txt.grid(row=2, column=5, sticky="ew", padx=(0, 10), pady=3)
        etr_txt.bind("<Return>", lambda _e: self.aplicar_filtros())
        etr_txt.bind("<KeyRelease>", self._programar_filtro)

        f_btns = tk.Frame(parent, bg="#ffffff")
        f_btns.grid(row=2, column=6, columnspan=2, sticky="e", pady=3)
        ttk.Button(f_btns, text="Aplicar", style="Primary.TButton", command=self.aplicar_filtros).pack(side="left", padx=(0, 6))
        ttk.Button(f_btns, text="Limpiar", command=self.limpiar_filtros).pack(side="left")

    def _construir_tab_filtros_especial(self, parent):
        cols_map = {c["key"]: c["ui"] for c in self._cfg["cols"]}
        f_cols = [k for k in self._cfg.get("filtros_cols", []) if k in cols_map]

        for c in (1, 3, 5, 7):
            parent.columnconfigure(c, weight=1)

        col_pos = 0
        for fk in f_cols:
            lbl_txt = f"{cols_map[fk]}:"
            tk.Label(parent, text=lbl_txt, bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(
                row=0, column=col_pos, sticky="w", padx=(0, 4), pady=4
            )
            cbx = ttk.Combobox(parent, textvariable=self._filtros_esp_vars[fk], state="readonly", width=24, font=("Segoe UI", 8))
            cbx.grid(row=0, column=col_pos + 1, sticky="ew", padx=(0, 10), pady=4)
            cbx.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())
            self._filtros_esp_cbx[fk] = cbx
            col_pos += 2

        # Fila 1: Búsqueda global en todos los campos + Botones
        tk.Label(parent, text="Buscar texto (todos los campos):", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(
            row=1, column=0, columnspan=2, sticky="w", padx=(0, 4), pady=4
        )
        etr_txt = ttk.Entry(parent, textvariable=self.var_texto, font=("Segoe UI", 8))
        etr_txt.grid(row=1, column=2, columnspan=4, sticky="ew", padx=(0, 10), pady=4)
        etr_txt.bind("<Return>", lambda _e: self.aplicar_filtros())
        etr_txt.bind("<KeyRelease>", self._programar_filtro)

        f_btns = tk.Frame(parent, bg="#ffffff")
        f_btns.grid(row=1, column=6, columnspan=2, sticky="e", pady=4)
        ttk.Button(f_btns, text="Aplicar", style="Primary.TButton", command=self.aplicar_filtros).pack(side="left", padx=(0, 6))
        ttk.Button(f_btns, text="Limpiar", command=self.limpiar_filtros).pack(side="left")

    def _construir_tab_diseno(self, parent):
        f_top = tk.Frame(parent, bg="#ffffff")
        f_top.pack(fill="x", pady=(0, 6))

        tk.Label(f_top, text="Título PDF:", bg="#ffffff", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        etr_tit = ttk.Entry(f_top, textvariable=self.var_titulo, width=36, font=("Segoe UI", 8, "bold"))
        etr_tit.pack(side="left", fill="x", expand=True, padx=(0, 4))
        etr_tit.bind("<KeyRelease>", lambda _e: setattr(self, "_titulo_editado_manual", True))

        ttk.Button(f_top, text="Auto", width=6, command=self._autosugerir_titulo).pack(side="left", padx=(0, 10))

        agr_vals = [x[0] for x in self._agrupaciones_activas()]
        tk.Label(f_top, text="Agrupar:", bg="#ffffff", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        ttk.Combobox(f_top, textvariable=self.var_agrupar, values=agr_vals, state="readonly", width=26, font=("Segoe UI", 8)).pack(side="left", padx=(0, 10))

        ord_vals = [x[0] for x in self._ordenes_activos()]
        tk.Label(f_top, text="Ordenar:", bg="#ffffff", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        cbx_ord = ttk.Combobox(f_top, textvariable=self.var_orden, values=ord_vals, state="readonly", width=22, font=("Segoe UI", 8))
        cbx_ord.pack(side="left", padx=(0, 10))
        cbx_ord.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        ttk.Combobox(
            f_top,
            textvariable=self.var_orientacion,
            values=["Horizontal (A4 Paisaje)", "Vertical (A4 Retrato)"],
            state="readonly",
            width=21,
            font=("Segoe UI", 8),
        ).pack(side="left", padx=(0, 4))

        # Opciones de formato PDF editorial B/N (siempre presentes en todos los reportes)
        f_opts = tk.Frame(parent, bg="#ffffff")
        f_opts.pack(fill="x", pady=(0, 5))

        ttk.Checkbutton(f_opts, text="Hoja Resumen (Pág. 1)", variable=self.var_hoja_resumen, style="RepCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts, text="Solo Resumen (sin detalle)", variable=self.var_solo_resumen, style="RepCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(
            f_opts,
            text="Modo Compacto (sin S/M-S/S + oculta redundantes)",
            variable=self.var_modo_compacto,
            style="RepCheck.TCheckbutton",
        ).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts, text="Nueva pág. por grupo", variable=self.var_salto_grupo, style="RepCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts, text="Col. Verif. [ ]", variable=self.var_col_verif, style="RepCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts, text="Incluir Firmas", variable=self.var_firmas, style="RepCheck.TCheckbutton").pack(side="left")

        # Perfiles rápidos de columnas + Restablecer
        f_presets = tk.Frame(parent, bg="#f8fafc", padx=6, pady=4, bd=1, relief="solid")
        f_presets.pack(fill="x", pady=(0, 5))
        tk.Label(f_presets, text="Perfiles de columnas:", bg="#f8fafc", fg="#334155", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 8))
        if self._usa_panel_completo:
            ttk.Button(f_presets, text="Ubicación y Usuario", command=lambda: self._aplicar_preset("ubicacion_usuario")).pack(side="left", padx=2)
            ttk.Button(f_presets, text="Técnico", command=lambda: self._aplicar_preset("tecnico")).pack(side="left", padx=2)
            ttk.Button(f_presets, text="Contable", command=lambda: self._aplicar_preset("contable")).pack(side="left", padx=2)
            ttk.Button(f_presets, text="Mínimo", command=lambda: self._aplicar_preset("minimo")).pack(side="left", padx=2)
            ttk.Button(f_presets, text="Todas", command=self._marcar_todas_columnas).pack(side="left", padx=2)
        else:
            ttk.Button(f_presets, text="Todas las columnas", command=self._marcar_todas_columnas).pack(side="left", padx=2)
        ttk.Button(f_presets, text="Restablecer opciones", command=self.restablecer_opciones).pack(side="right", padx=2)

        # Cuadrícula de checkboxes de columnas
        f_cols = tk.Frame(parent, bg="#ffffff")
        f_cols.pack(fill="x")
        cols_por_fila = 7
        for idx, col in enumerate(self._columnas_catalogo()):
            chk = ttk.Checkbutton(
                f_cols,
                text=col["ui"],
                variable=self._col_vars[col["key"]],
                style="RepCheck.TCheckbutton",
                command=self._reconstruir_tabla_vista,
            )
            chk.grid(row=idx // cols_por_fila, column=idx % cols_por_fila, sticky="w", padx=5, pady=1)

    # -------------------------------------------------------------------------
    # CARGA DE DATOS, CATÁLOGOS Y FILTROS
    # -------------------------------------------------------------------------
    def _cargar_datos_iniciales(self):
        if self._es_padron:
            self.catalogos = obtener_catalogos_filtros_reporte() or {}
            self.cbx_local["values"] = [OPCION_TODOS] + self.catalogos.get("locales", [])
            self.cbx_area["values"] = [OPCION_TODOS] + self.catalogos.get("areas", [])
            self.cbx_oficina["values"] = [OPCION_TODOS] + self.catalogos.get("oficinas", [])
            self.cbx_resp["values"] = [OPCION_TODOS] + self.catalogos.get("responsables", [])
            self.cbx_inv["values"] = [OPCION_TODOS] + self.catalogos.get("inventariadores", [])
            self.cbx_est["values"] = [OPCION_TODOS] + self.catalogos.get("estados", [])
            situaciones = self.catalogos.get("situaciones", [])
            self.cbx_sit["values"] = [OPCION_TODOS] + situaciones
            self.cbx_cta["values"] = [OPCION_TODOS] + self.catalogos.get("cuentas", [])
            self.cbx_eq["values"] = [OPCION_TODOS] + self.catalogos.get("equipos", [])

            # Prefiltro automático para Reporte 5 (Bienes en Desuso o Depósitos)
            if self._cfg.get("prefiltro_desuso") and self.var_situacion.get() == OPCION_TODOS:
                for s in situaciones:
                    if str(s).strip().upper() in ("DESUSO", "D", "EN DESUSO"):
                        self.var_situacion.set(s)
                        break

            self._aplicar_preset(self._cfg.get("preset", "ubicacion_usuario"), refrescar=False)
            self.aplicar_filtros()
        else:
            self._cargar_datos_especiales()
            self.aplicar_filtros()

    def _cargar_datos_especiales(self):
        if self._es_mef:
            self._anexo_mef = obtener_anexo_mef(self._mef_num)
            self.registros_base = list((self._anexo_mef or {}).get("registros") or [])
            # Actualizar subtítulo con resumen compacto del cuadro MEF oficial
            cuadro = (self._anexo_mef or {}).get("cuadro") or {}
            filas_c = cuadro.get("filas") or []
            if filas_c:
                resumen_parts = []
                for f in filas_c:
                    if str(f[0]).strip().lower() != "total":
                        val_f = f[-1] if len(f) >= 2 else ""
                        resumen_parts.append(f"{f[0]}: {val_f:,}" if isinstance(val_f, int) else f"{f[0]}: {val_f}")
                if resumen_parts:
                    self.lblSub.config(text=f"{self._cfg['subtitulo']}  |  " + " · ".join(resumen_parts))
            if self._es_mef_padron:
                # Construir catálogos en cascada desde los registros reales del anexo MEF
                regs_m = self.registros_base
                jer = sorted({
                    (str(r.get("local") or "").strip(), str(r.get("area") or "").strip(), str(r.get("oficina") or "").strip())
                    for r in regs_m
                    if r.get("local") or r.get("area") or r.get("oficina")
                })
                self.catalogos = {
                    "locales": sorted({str(r.get("local") or "").strip() for r in regs_m if str(r.get("local") or "").strip()}),
                    "areas": sorted({str(r.get("area") or "").strip() for r in regs_m if str(r.get("area") or "").strip()}),
                    "oficinas": sorted({str(r.get("oficina") or "").strip() for r in regs_m if str(r.get("oficina") or "").strip()}),
                    "responsables": sorted({str(r.get("responsable") or "").strip() for r in regs_m if str(r.get("responsable") or "").strip()}),
                    "inventariadores": sorted({str(r.get("inventariador") or "").strip() for r in regs_m if str(r.get("inventariador") or "").strip()}),
                    "estados": sorted({str(r.get("estado") or "").strip() for r in regs_m if str(r.get("estado") or "").strip()}),
                    "situaciones": sorted({str(r.get("situacion") or "").strip() for r in regs_m if str(r.get("situacion") or "").strip()}),
                    "cuentas": sorted({str(r.get("cuenta_contable") or "").strip() for r in regs_m if str(r.get("cuenta_contable") or "").strip()}),
                    "equipos": sorted({str(r.get("equipo") or "").strip() for r in regs_m if str(r.get("equipo") or "").strip()}),
                    "jerarquia": jer,
                }
                self.cbx_local["values"] = [OPCION_TODOS] + self.catalogos["locales"]
                self.cbx_area["values"] = [OPCION_TODOS] + self.catalogos["areas"]
                self.cbx_oficina["values"] = [OPCION_TODOS] + self.catalogos["oficinas"]
                self.cbx_resp["values"] = [OPCION_TODOS] + self.catalogos["responsables"]
                self.cbx_inv["values"] = [OPCION_TODOS] + self.catalogos["inventariadores"]
                self.cbx_est["values"] = [OPCION_TODOS] + self.catalogos["estados"]
                self.cbx_sit["values"] = [OPCION_TODOS] + self.catalogos["situaciones"]
                self.cbx_cta["values"] = [OPCION_TODOS] + self.catalogos["cuentas"]
                self.cbx_eq["values"] = [OPCION_TODOS] + self.catalogos["equipos"]
                self._aplicar_preset(self._cfg.get("preset", "ubicacion_usuario"), refrescar=False)
                if self._mef_num == 11 and "destino_ocp" in self._col_vars:
                    self._col_vars["destino_ocp"].set(True)
            else:
                for fk, cbx in self._filtros_esp_cbx.items():
                    vals = sorted({str(r.get(fk, "")).strip() for r in self.registros_base if str(r.get(fk, "")).strip()})
                    cbx["values"] = [OPCION_TODOS] + vals
            return

        filas_raw = reporte_01(self.valor) or []
        cols = self._cfg["cols"]
        es_conc = bool(self._cfg.get("es_conciliacion", False))
        self.registros_base = []

        for row in filas_raw:
            rec = {}
            for i, col in enumerate(cols):
                val = row[i] if i < len(row) else ""
                if es_conc and col["key"] in ("val_pat", "val_inv", "val_falt"):
                    num = parse_monto(val)
                    rec[col["key"]] = f"{num:,.2f}"
                    rec[f"{col['key']}_num"] = num
                else:
                    rec[col["key"]] = "" if val is None else str(val).strip()
            if es_conc:
                rec["val_adq"] = rec.get("val_pat", "0.00")
                rec["val_adq_num"] = float(rec.get("val_pat_num", 0.0))
            self.registros_base.append(rec)

        # Poblar desplegables de filtro dinámico
        for fk, cbx in self._filtros_esp_cbx.items():
            vals = sorted({str(r.get(fk, "")).strip() for r in self.registros_base if str(r.get(fk, "")).strip()})
            cbx["values"] = [OPCION_TODOS] + vals

    def _on_local_change(self, _event=None):
        loc = self.var_local.get()
        jer = self.catalogos.get("jerarquia", [])
        if loc == OPCION_TODOS:
            areas = self.catalogos.get("areas", [])
            oficinas = self.catalogos.get("oficinas", [])
        else:
            areas = sorted({a for l, a, _o in jer if l == loc and a})
            oficinas = sorted({o for l, _a, o in jer if l == loc and o})
        self.cbx_area["values"] = [OPCION_TODOS] + areas
        self.cbx_oficina["values"] = [OPCION_TODOS] + oficinas
        if self.var_area.get() not in self.cbx_area["values"]:
            self.var_area.set(OPCION_TODOS)
        if self.var_oficina.get() not in self.cbx_oficina["values"]:
            self.var_oficina.set(OPCION_TODOS)
        self.aplicar_filtros()

    def _on_area_change(self, _event=None):
        loc = self.var_local.get()
        area = self.var_area.get()
        jer = self.catalogos.get("jerarquia", [])
        if area == OPCION_TODOS:
            oficinas = sorted({o for l, _a, o in jer if (loc == OPCION_TODOS or l == loc) and o})
        else:
            oficinas = sorted({o for l, a, o in jer if (loc == OPCION_TODOS or l == loc) and a == area and o})
        self.cbx_oficina["values"] = [OPCION_TODOS] + oficinas
        if self.var_oficina.get() not in self.cbx_oficina["values"]:
            self.var_oficina.set(OPCION_TODOS)
        self.aplicar_filtros()

    def _obtener_filtros_padron_dict(self) -> dict:
        cond_key = dict(CONDICIONES_UI).get(self.var_condicion.get(), "todos")
        ord_key = dict(ORDENES_PADRON_UI).get(self.var_orden.get(), "cod_int")

        def _val(var):
            v = var.get().strip()
            return "" if (not v or v == OPCION_TODOS) else v

        return {
            "condicion": cond_key,
            "local": _val(self.var_local),
            "area": _val(self.var_area),
            "oficina": _val(self.var_oficina),
            "responsable": _val(self.var_responsable),
            "inventariador": _val(self.var_inventariador),
            "estado": _val(self.var_estado),
            "situacion": _val(self.var_situacion),
            "cuenta_contable": _val(self.var_cuenta),
            "equipo": _val(self.var_equipo),
            "texto": self.var_texto.get().strip(),
            "orden": ord_key,
        }

    def _resumen_filtros_activos(self) -> tuple[list[tuple[str, str]], set[str]]:
        res = []
        claves = set()
        if self._usa_panel_completo:
            f = self._obtener_filtros_padron_dict()
            if self._es_padron and f["condicion"] != "todos":
                res.append(("Condición", self.var_condicion.get()))
            for k, etq in (
                ("local", "Local"),
                ("area", "Área"),
                ("oficina", "Oficina"),
                ("responsable", "Responsable"),
                ("inventariador", "Inventariador"),
                ("estado", "Estado"),
                ("situacion", "Situación"),
                ("cuenta_contable", "Cuenta Contable"),
                ("equipo", "Equipo"),
                ("texto", "Búsqueda"),
            ):
                if f[k]:
                    res.append((etq, f[k]))
                    claves.add(k)
            if self._cfg.get("filtro_valor_neto_uno"):
                res.append(("Criterio Valor Neto", "Valor Neto = S/ 1.00"))
        else:
            cols_map = {c["key"]: c["ui"] for c in self._cfg["cols"]}
            for fk, var in self._filtros_esp_vars.items():
                v = var.get().strip()
                if v and v != OPCION_TODOS:
                    res.append((cols_map.get(fk, fk), v))
                    claves.add(fk)
            txt = self.var_texto.get().strip()
            if txt:
                res.append(("Búsqueda", txt))
        return res, claves

    def _programar_filtro(self, _event=None):
        if self._filtro_job is not None:
            try:
                self.after_cancel(self._filtro_job)
            except Exception:
                pass
        self._filtro_job = self.after(200, self.aplicar_filtros)

    def aplicar_filtros(self):
        if self._filtro_job is not None:
            try:
                self.after_cancel(self._filtro_job)
            except Exception:
                pass
            self._filtro_job = None

        if self._es_padron:
            f = self._obtener_filtros_padron_dict()
            regs = consultar_reporte_personalizado(f)
            if self._cfg.get("filtro_valor_neto_uno"):
                regs = [r for r in regs if abs(float(r.get("valor_neto_num", parse_monto(r.get("valor_neto")))) - 1.0) < 0.01]
            self.registros_actuales = regs
        elif self._es_mef_padron:
            f = self._obtener_filtros_padron_dict()
            txt = f["texto"].lower()
            filtrados = []
            for rec in self.registros_base:
                ok = True
                for fk in ("local", "area", "oficina", "responsable", "inventariador", "estado", "situacion", "cuenta_contable", "equipo"):
                    fv = f[fk]
                    if fv and str(rec.get(fk, "")).strip() != fv:
                        ok = False
                        break
                if ok and txt:
                    if not any(txt in str(v).lower() for v in rec.values()):
                        ok = False
                if ok:
                    filtrados.append(rec)
            ord_key = f["orden"]
            if ord_key == "val_adq_desc":
                filtrados.sort(key=lambda r: float(r.get("val_adq_num", parse_monto(r.get("val_adq")))), reverse=True)
            elif ord_key == "ubicacion":
                filtrados.sort(key=lambda r: (str(r.get("local", "")), str(r.get("area", "")), str(r.get("oficina", ""))))
            elif ord_key == "cod_int":
                filtrados.sort(key=lambda r: int(r["cod_int"]) if str(r.get("cod_int", "")).isdigit() else 999999999)
            elif ord_key:
                filtrados.sort(key=lambda r: str(r.get(ord_key, "")).upper())
            self.registros_actuales = filtrados
        else:
            txt = self.var_texto.get().strip().lower()
            activos = {
                fk: var.get().strip()
                for fk, var in self._filtros_esp_vars.items()
                if var.get().strip() and var.get().strip() != OPCION_TODOS
            }
            filtrados = []
            for rec in self.registros_base:
                ok = True
                for fk, fv in activos.items():
                    if str(rec.get(fk, "")).strip() != fv:
                        ok = False
                        break
                if ok and txt:
                    if not any(txt in str(v).lower() for v in rec.values()):
                        ok = False
                if ok:
                    filtrados.append(rec)

            # Ordenar según selección
            ord_key = dict(self._orden_esp_ui).get(self.var_orden.get(), "")
            if ord_key:
                filtrados.sort(key=lambda r: str(r.get(ord_key, "")).upper())
            self.registros_actuales = filtrados

        if not self._titulo_editado_manual:
            self._autosugerir_titulo()

        self._reconstruir_tabla_vista()

    def limpiar_filtros(self):
        self.var_texto.set("")
        if self._usa_panel_completo:
            cond_key = self._cfg.get("condicion", "todos")
            cond_lbl = next((lbl for lbl, k in CONDICIONES_UI if k == cond_key), CONDICIONES_UI[0][0])
            self.var_condicion.set(cond_lbl)
            self.var_local.set(OPCION_TODOS)
            self.var_area.set(OPCION_TODOS)
            self.var_oficina.set(OPCION_TODOS)
            self.var_responsable.set(OPCION_TODOS)
            self.var_inventariador.set(OPCION_TODOS)
            self.var_estado.set(OPCION_TODOS)
            self.var_situacion.set(OPCION_TODOS)
            self.var_cuenta.set(OPCION_TODOS)
            self.var_equipo.set(OPCION_TODOS)
            self.cbx_area["values"] = [OPCION_TODOS] + self.catalogos.get("areas", [])
            self.cbx_oficina["values"] = [OPCION_TODOS] + self.catalogos.get("oficinas", [])
        else:
            for var in self._filtros_esp_vars.values():
                var.set(OPCION_TODOS)
        self._titulo_editado_manual = False
        self.aplicar_filtros()

    def restablecer_opciones(self):
        """Restablece filtros, título, agrupación, orden, opciones PDF y columnas predeterminadas."""
        self.var_orientacion.set("Horizontal (A4 Paisaje)")
        self.var_hoja_resumen.set(not self._cfg.get("es_conciliacion", False))
        self.var_solo_resumen.set(False)
        self.var_modo_compacto.set(bool(self._cfg.get("modo_compacto", False)))
        self.var_salto_grupo.set(False)
        self.var_col_verif.set(False)
        self.var_firmas.set(False)

        agr_ui = self._agrupaciones_activas()
        agr_def = self._cfg.get("agrupar", self._cfg.get("agrupar_defecto", ""))
        self.var_agrupar.set(next((lbl for lbl, k in agr_ui if k == agr_def), agr_ui[0][0]))

        ord_ui = self._ordenes_activos()
        ord_def = self._cfg.get("orden", ord_ui[0][1] if ord_ui else "")
        self.var_orden.set(next((lbl for lbl, k in ord_ui if k == ord_def), ord_ui[0][0] if ord_ui else ""))

        if self._usa_panel_completo:
            self._aplicar_preset(self._cfg.get("preset", "ubicacion_usuario"), refrescar=False)
            if self._mef_num == 11 and "destino_ocp" in self._col_vars:
                self._col_vars["destino_ocp"].set(True)
        else:
            for col in self._columnas_catalogo():
                self._col_vars[col["key"]].set(bool(col.get("def", True)))

        self.limpiar_filtros()

    def _autosugerir_titulo(self):
        base = self._cfg["titulo"]
        partes = [base]
        res, _ = self._resumen_filtros_activos()
        for etq, val in res:
            if etq in ("Local", "Oficina", "Responsable", "Entidad Afectante", "Resolución"):
                partes.append(f"{etq.upper()}: {val}")
                break
        self.var_titulo.set(" — ".join(partes))
        self._titulo_editado_manual = False

    # -------------------------------------------------------------------------
    # COLUMNAS Y TABLA DE VISTA PREVIA
    # -------------------------------------------------------------------------
    def _aplicar_preset(self, nombre: str, refrescar: bool = True):
        claves = set(PRESETS_COLUMNAS.get(nombre, []))
        for k, var in self._col_vars.items():
            var.set(k in claves)
        if refrescar:
            self._reconstruir_tabla_vista()

    def _marcar_todas_columnas(self):
        for var in self._col_vars.values():
            var.set(True)
        self._reconstruir_tabla_vista()

    def _obtener_columnas_seleccionadas(self) -> list[dict]:
        cols = [c for c in self._columnas_catalogo() if self._col_vars[c["key"]].get()]
        if not cols:
            cols = self._columnas_catalogo()[:5]
        return cols

    def _reconstruir_tabla_vista(self):
        self._cols_activas = self._obtener_columnas_seleccionadas()
        es_conc = bool(self._cfg.get("es_conciliacion", False))

        if es_conc:
            col_ids = [c["key"] for c in self._cols_activas]
        else:
            col_ids = ["item"] + [c["key"] for c in self._cols_activas]

        self.tree.delete(*self.tree.get_children())
        self.tree["columns"] = col_ids

        if not es_conc:
            self.tree.heading("item", text="N°", anchor="center", command=lambda: sort_by(self.tree, "item", False))
            self.tree.column("item", width=44, minwidth=36, anchor="center", stretch=False)

        for col in self._cols_activas:
            k = col["key"]
            al = "center" if col["align"] == "CENTER" else ("e" if col["align"] == "RIGHT" else "w")
            w_px = max(72, min(280, int(col["peso"] * 1.55)))
            self.tree.heading(k, text=col["ui"], anchor="center", command=lambda ck=k: sort_by(self.tree, ck, False))
            self.tree.column(k, width=w_px, minwidth=55, anchor=al, stretch=(k == "denominacion"))

        total_val = 0.0
        limite_preview = 1000
        for idx, rec in enumerate(self.registros_actuales, 1):
            total_val += float(rec.get("val_adq_num", parse_monto(rec.get("val_adq"))))
            if idx <= limite_preview:
                if es_conc:
                    vals = [rec.get(c["key"], "") for c in self._cols_activas]
                else:
                    vals = [str(idx)] + [rec.get(c["key"], "") for c in self._cols_activas]
                tag = "odd" if idx % 2 == 1 else "even"
                self.tree.insert("", tk.END, values=vals, tags=(tag,))

        # Fila de totales al pie del Treeview en Conciliación
        self.fila_totales_10 = None
        if es_conc and self.registros_actuales:
            t_vp = sum(float(r.get("val_pat_num", 0.0)) for r in self.registros_actuales)
            t_cp = sum(int(parse_monto(r.get("cant_pat", 0))) for r in self.registros_actuales)
            t_vi = sum(float(r.get("val_inv_num", 0.0)) for r in self.registros_actuales)
            t_ci = sum(int(parse_monto(r.get("cant_inv", 0))) for r in self.registros_actuales)
            t_vf = sum(float(r.get("val_falt_num", 0.0)) for r in self.registros_actuales)
            t_cf = sum(int(parse_monto(r.get("cant_falt", 0))) for r in self.registros_actuales)
            tot_map = {
                "cuenta": "TOTALES",
                "subcuenta": "",
                "denominacion": "",
                "val_pat": f"{t_vp:,.2f}",
                "cant_pat": str(t_cp),
                "val_inv": f"{t_vi:,.2f}",
                "cant_inv": str(t_ci),
                "val_falt": f"{t_vf:,.2f}",
                "cant_falt": str(t_cf),
            }
            self.fila_totales_10 = [tot_map.get(c["key"], "") for c in self._cols_activas]
            self.tree.insert("", tk.END, values=self.fila_totales_10, tags=("totales",))

        n = len(self.registros_actuales)
        if n > limite_preview:
            self.frame_tabla.config(
                text=f" Vista Previa (mostrando {limite_preview:,} de {n:,} registros — PDF y Excel exportan los {n:,} completos) "
            )
        else:
            self.frame_tabla.config(text=f" Vista Previa del Reporte ({n:,} registros) ")

        if total_val > 0.0:
            self.lbl_kpi.config(text=f"{n:,} {'registro' if n == 1 else 'registros'}   |   S/ {total_val:,.2f}")
        else:
            self.lbl_kpi.config(text=f"{n:,} {'registro' if n == 1 else 'registros'}")

    # -------------------------------------------------------------------------
    # EXPORTACIÓN EXCEL / PDF B/N / PERSONALIZADOR / DETALLE
    # -------------------------------------------------------------------------
    def exportar_datos(self):
        if not self.registros_actuales:
            mb.showwarning("Sin datos", "No hay registros para exportar a Excel.", parent=self)
            return

        cols = self._obtener_columnas_seleccionadas()
        es_conc = bool(self._cfg.get("es_conciliacion", False))
        encabezados = [c["ui"] for c in cols] if es_conc else (["N°"] + [c["ui"] for c in cols])
        filas = []
        for idx, rec in enumerate(self.registros_actuales, 1):
            if es_conc:
                filas.append([rec.get(c["key"], "") for c in cols])
            else:
                filas.append([str(idx)] + [rec.get(c["key"], "") for c in cols])
        if es_conc and self.fila_totales_10:
            filas.append(self.fila_totales_10)

        titulo = self.var_titulo.get().strip() or self._cfg["titulo"]
        exportar_excel(titulo, encabezados, filas, parent=self)
        self.focus_set()

    def exportar_pdf(self, modo_color: str = "bn"):
        if not self.registros_actuales:
            mb.showwarning("Sin datos", "No hay registros para exportar a PDF.", parent=self)
            return

        cols = self._obtener_columnas_seleccionadas()
        titulo = self.var_titulo.get().strip() or self._cfg["titulo"]
        es_conc = bool(self._cfg.get("es_conciliacion", False))

        agr_map = dict(self._agrupaciones_activas())
        agrupar_por = agr_map.get(self.var_agrupar.get(), "")
        agrupar_etq = self.var_agrupar.get().replace("Agrupar por ", "") if agrupar_por else ""

        orientacion = 1 if "Vertical" in self.var_orientacion.get() else 0
        filtros_res, filtros_claves = self._resumen_filtros_activos()

        sufijo_modo = "_COLOR" if modo_color == "color" else "_BN"
        sugerido = generar_nombre_estandar(f"{titulo[:40]}{sufijo_modo}", extension="pdf")
        etiq_modo = "Color Corporativo" if modo_color == "color" else "Blanco y Negro"
        file_path = solicitar_ruta_guardado(
            tipo="pdf",
            nombre_sugerido=sugerido,
            carpeta_defecto="report_actas/reportes_inventario",
            parent=self,
            titulo=f"Guardar {titulo} en PDF ({etiq_modo})",
        )
        if not file_path:
            return

        try:
            if self._es_mef and self._anexo_mef:
                anx_exp = dict(self._anexo_mef)
                anx_exp["registros"] = list(self.registros_actuales)
                pdf_gen = generar_pdf_anexo_mef(
                    anx_exp,
                    file_path,
                    titulo_personalizado=titulo,
                    columnas_sel=cols,
                    agrupar_por=agrupar_por,
                    orientacion=orientacion,
                    incluir_hoja_resumen=bool(self.var_hoja_resumen.get()),
                    solo_resumen=bool(self.var_solo_resumen.get()),
                    modo_compacto=bool(self.var_modo_compacto.get()),
                    salto_pagina_grupo=bool(self.var_salto_grupo.get()),
                    incluir_col_verificacion=bool(self.var_col_verif.get()),
                    incluir_firmas=bool(self.var_firmas.get()),
                    modo_color=modo_color,
                )
            else:
                # Conciliación estándar (sin personalización de columnas/agrupación/solo resumen) conserva su formato oficial
                usa_conc_oficial = (
                    es_conc
                    and len(cols) == len(self._cfg["cols"])
                    and not agrupar_por
                    and not self.var_solo_resumen.get()
                    and not self.var_col_verif.get()
                    and orientacion == 0
                )
                if usa_conc_oficial:
                    lista_c = [c["label"] for c in cols]
                    widths_c = [c["peso"] for c in cols]
                    datos_c = [[r.get(c["key"], "") for c in cols] for r in self.registros_actuales]
                    if self.fila_totales_10:
                        datos_c.append(self.fila_totales_10)
                    pdf_gen = iniciar_conciliacion(titulo, lista_c, datos_c, widths_c, file_path, modo_color=modo_color)
                else:
                    pdf_gen = generar_reporte_personalizado_pdf(
                        registros=self.registros_actuales,
                        columnas_sel=cols,
                        direccion=file_path,
                        titulo=titulo,
                        filtros_resumen=filtros_res,
                        agrupar_por=agrupar_por,
                        agrupar_etiqueta=agrupar_etq,
                        orientacion=orientacion,
                        incluir_firmas=bool(self.var_firmas.get()),
                        incluir_hoja_resumen=bool(self.var_hoja_resumen.get()),
                        solo_resumen=bool(self.var_solo_resumen.get()),
                        modo_compacto=bool(self.var_modo_compacto.get()) if (self._es_padron or self._cfg.get("soporta_compacto", False)) else False,
                        salto_pagina_grupo=bool(self.var_salto_grupo.get()),
                        incluir_col_verificacion=bool(self.var_col_verif.get()),
                        filtros_claves=filtros_claves,
                        modo_color=modo_color,
                    )

            abrir_archivo_generado(
                pdf_gen or file_path,
                parent=self,
                mensaje_exito=f"Reporte PDF ({etiq_modo}) '{titulo}' generado con éxito.",
            )
            self.focus_set()
        except Exception as e:
            mb.showerror("Error al generar PDF", f"No se pudo generar el reporte PDF:\n{e}", parent=self)
            self.focus_set()

    def abrir_personalizador(self):
        """Abre la ventana de plantilla/logo para ajustar cabecera institucional."""
        Window_report_designer(self, self.valor, on_save_callback=self._al_guardar_personalizacion)

    def _al_guardar_personalizacion(self, nueva_plantilla):
        if nueva_plantilla.get("titulo"):
            self.arc = nueva_plantilla["titulo"]
            self.lblTit.config(text=self.arc)
            self.var_titulo.set(self.arc)
            self.title(f"{self.arc.title()} — AcontarSoft")
        if nueva_plantilla.get("subtitulo"):
            self.lblSub.config(text=nueva_plantilla["subtitulo"])

    def abrir_detalle_bien(self, _event=None):
        """Abre la ficha detallada del bien al hacer doble clic (en reportes de bienes individuales)."""
        if self.valor in (8, 10, 105, 107, 108):
            return
        sel = self.tree.focus()
        if not sel:
            return
        idx = self.tree.index(sel)
        if 0 <= idx < len(self.registros_actuales):
            rec = self.registros_actuales[idx]
            cod = str(rec.get("cod_int") or rec.get("cod_pat") or "").strip()
            if cod and cod.upper() != "TOTALES":
                win = Window_detalles(codigo=cod)
                win.wait_window(win)
                self.focus_set()
                self._cargar_datos_iniciales()
