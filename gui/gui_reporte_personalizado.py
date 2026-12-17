import os
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox as mb
from db.query import (
    obtener_catalogos_filtros_reporte,
    consultar_reporte_personalizado,
)
from reportes.reporte_personalizado import (
    COLUMNAS_DISPONIBLES,
    generar_reporte_personalizado_pdf,
)
from data.exp_excel import exportar_excel
from utils.export_utils import (
    solicitar_ruta_guardado,
    abrir_archivo_generado,
    generar_nombre_estandar,
)
from utils.order_utils import sort_by
from utils.helpers import resource_path
from gui.gui_detalles import Window_detalles


OPCION_TODOS = "(Todos)"

PRESETS_COLUMNAS = {
    "tecnico": ["cod_pat", "denominacion", "marca", "modelo", "serie", "estado", "oficina", "responsable"],
    "ubicacion_usuario": ["cod_pat", "denominacion", "marca", "serie", "estado", "situacion", "local", "area", "oficina", "responsable"],
    "contable": ["cod_pat", "denominacion", "cuenta_contable", "val_adq", "valor_neto", "estado", "local", "oficina"],
    "minimo": ["cod_pat", "denominacion", "estado", "oficina", "responsable"],
}

CONDICIONES_UI = [
    ("Todos los bienes", "todos"),
    ("Solo Ubicados (Inventariados)", "ubicados"),
    ("Solo Faltantes", "faltantes"),
    ("Desplazados (otra oficina)", "desplazados"),
]

AGRUPACIONES_UI = [
    ("Sin agrupar (listado corrido)", ""),
    ("Agrupar por Local", "local"),
    ("Agrupar por Área", "area"),
    ("Agrupar por Oficina", "oficina"),
    ("Agrupar por Responsable (Usuario)", "responsable"),
    ("Agrupar por Inventariador", "inventariador"),
    ("Agrupar por Cuenta Contable", "cuenta_contable"),
    ("Agrupar por Estado", "estado"),
]

ORDENES_UI = [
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


class Window_reporte_personalizado(tk.Toplevel):
    """Ventana interactiva para crear reportes personalizados por Local, Área, Oficina, Usuario, Estado y más."""

    def __init__(self, root=None):
        super().__init__(root)
        self.root = root
        self.registros_actuales = []
        self.catalogos = {}
        self._cols_activas = []
        self._col_vars = {}
        self._titulo_editado_manual = False

        self.title("Generador de Reportes Personalizados — AcontarSoft")
        self.configure(bg="#f8fafc")
        self.resizable(True, True)

        self._cargar_favicon()
        self._centrar_ventana(1260, 740)
        self.minsize(960, 560)
        self._configurar_estilos()

        self._init_variables()
        self._construir_ui()
        self._cargar_catalogos()
        self._aplicar_preset("ubicacion_usuario", refrescar=False)
        self.aplicar_filtros()
        self.lift()
        self.focus_set()

    def _cargar_favicon(self):
        try:
            self.iconbitmap(resource_path("img/favicon.ico"))
        except Exception:
            pass

    def _centrar_ventana(self, w, h):
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        tw = min(w, max(960, sw - 40))
        th = min(h, max(560, sh - 70))
        x = max(0, (sw - tw) // 2)
        y = max(0, (sh - th) // 2)
        self.geometry(f"{tw}x{th}+{x}+{y}")

    def _configurar_estilos(self):
        style = ttk.Style(self)
        style.configure(
            "Pers.TLabelframe",
            background="#ffffff",
            relief="solid",
            borderwidth=1,
            bordercolor="#e2e8f0",
        )
        style.configure(
            "Pers.TLabelframe.Label",
            background="#ffffff",
            foreground="#0f172a",
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "Pers.Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#0f172a",
            font=("Segoe UI", 8),
            rowheight=23,
        )
        style.configure(
            "Pers.Treeview.Heading",
            background="#f1f5f9",
            foreground="#334155",
            font=("Segoe UI", 8, "bold"),
            padding=(4, 5),
        )
        style.map(
            "Pers.Treeview",
            background=[("selected", "#2563eb")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure("PersCheck.TCheckbutton", background="#ffffff", font=("Segoe UI", 8))

    def _init_variables(self):
        self.var_condicion = tk.StringVar(value=CONDICIONES_UI[0][0])
        self.var_local = tk.StringVar(value=OPCION_TODOS)
        self.var_area = tk.StringVar(value=OPCION_TODOS)
        self.var_oficina = tk.StringVar(value=OPCION_TODOS)
        self.var_responsable = tk.StringVar(value=OPCION_TODOS)
        self.var_inventariador = tk.StringVar(value=OPCION_TODOS)
        self.var_estado = tk.StringVar(value=OPCION_TODOS)
        self.var_situacion = tk.StringVar(value=OPCION_TODOS)
        self.var_cuenta = tk.StringVar(value=OPCION_TODOS)
        self.var_equipo = tk.StringVar(value=OPCION_TODOS)
        self.var_texto = tk.StringVar(value="")

        self.var_titulo = tk.StringVar(value="REPORTE PERSONALIZADO DE INVENTARIO")
        self.var_agrupar = tk.StringVar(value=AGRUPACIONES_UI[0][0])
        self.var_orden = tk.StringVar(value=ORDENES_UI[0][0])
        self.var_orientacion = tk.StringVar(value="Horizontal (A4 Paisaje)")
        self.var_firmas = tk.BooleanVar(value=False)
        self.var_hoja_resumen = tk.BooleanVar(value=True)
        self.var_solo_resumen = tk.BooleanVar(value=False)
        self.var_modo_compacto = tk.BooleanVar(value=True)
        self.var_salto_grupo = tk.BooleanVar(value=False)
        self.var_col_verif = tk.BooleanVar(value=False)

        for col in COLUMNAS_DISPONIBLES:
            self._col_vars[col["key"]] = tk.BooleanVar(value=False)

    # -------------------------------------------------------------------------
    # CONSTRUCCIÓN DE INTERFAZ
    # -------------------------------------------------------------------------
    def _construir_ui(self):
        cont = tk.Frame(self, bg="#f8fafc")
        cont.pack(fill="both", expand=True, padx=12, pady=8)

        # 1. Cabecera con KPIs en vivo
        header = tk.Frame(cont, bg="#ffffff", bd=1, relief="solid", padx=12, pady=8)
        header.pack(fill="x", pady=(0, 6))

        f_tit = tk.Frame(header, bg="#ffffff")
        f_tit.pack(side="left", fill="x", expand=True)
        tk.Label(
            f_tit,
            text="Generador de Reportes Personalizados",
            font=("Segoe UI", 11, "bold"),
            bg="#ffffff",
            fg="#0f172a",
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            f_tit,
            text="Combine filtros por Local, Área, Oficina, Responsable, Inventariador, Estado o Cuenta y exporte en PDF (B/N) o Excel.",
            font=("Segoe UI", 8),
            bg="#ffffff",
            fg="#64748b",
            anchor="w",
        ).pack(fill="x")

        self.lbl_kpi = tk.Label(
            header,
            text="0 bienes   |   S/ 0.00",
            bg="#eff6ff",
            fg="#1d4ed8",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=5,
            bd=1,
            relief="solid",
        )
        self.lbl_kpi.pack(side="right", padx=(8, 0))

        # 2. Barra inferior fija (empaquetada primero con side='bottom' para nunca ocultarse en 1366x768)
        footer = tk.Frame(cont, bg="#f8fafc")
        footer.pack(side="bottom", fill="x", pady=(6, 0))

        tk.Label(
            footer,
            text="Clic en encabezado para ordenar  |  Doble clic en una fila para editar detalles del bien",
            bg="#f8fafc",
            fg="#64748b",
            font=("Segoe UI", 8, "italic"),
        ).pack(side="left")

        ttk.Button(
            footer,
            text="Exportar PDF (B/N)",
            style="Primary.TButton",
            command=self.exportar_pdf,
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            footer,
            text="Exportar Excel",
            command=self.exportar_excel_datos,
        ).pack(side="right", padx=(6, 0))

        # 3. Panel de Filtros y Opciones en Notebook compacto (2 pestañas)
        nb = ttk.Notebook(cont)
        nb.pack(fill="x", pady=(0, 6))

        # --- Pestaña 1: Filtros ---
        tab_filtros = tk.Frame(nb, bg="#ffffff", padx=10, pady=8)
        nb.add(tab_filtros, text="  1. Filtros (Local, Usuario, Estado...)  ")

        for c in (1, 3, 5, 7):
            tab_filtros.columnconfigure(c, weight=1)

        # Fila 0: Condición | Local | Área | Oficina
        tk.Label(tab_filtros, text="Condición:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 4), pady=3)
        self.cbx_cond = ttk.Combobox(tab_filtros, textvariable=self.var_condicion, values=[x[0] for x in CONDICIONES_UI], state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_cond.grid(row=0, column=1, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_cond.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(tab_filtros, text="Local / Sede:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=0, column=2, sticky="w", padx=(0, 4), pady=3)
        self.cbx_local = ttk.Combobox(tab_filtros, textvariable=self.var_local, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_local.grid(row=0, column=3, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_local.bind("<<ComboboxSelected>>", self._on_local_change)

        tk.Label(tab_filtros, text="Área:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=0, column=4, sticky="w", padx=(0, 4), pady=3)
        self.cbx_area = ttk.Combobox(tab_filtros, textvariable=self.var_area, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_area.grid(row=0, column=5, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_area.bind("<<ComboboxSelected>>", self._on_area_change)

        tk.Label(tab_filtros, text="Oficina:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=0, column=6, sticky="w", padx=(0, 4), pady=3)
        self.cbx_oficina = ttk.Combobox(tab_filtros, textvariable=self.var_oficina, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_oficina.grid(row=0, column=7, sticky="ew", pady=3)
        self.cbx_oficina.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        # Fila 1: Responsable (Usuario) | Inventariador | Estado | Situación
        tk.Label(tab_filtros, text="Responsable (Usuario):", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 4), pady=3)
        self.cbx_resp = ttk.Combobox(tab_filtros, textvariable=self.var_responsable, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_resp.grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_resp.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(tab_filtros, text="Inventariador:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=1, column=2, sticky="w", padx=(0, 4), pady=3)
        self.cbx_inv = ttk.Combobox(tab_filtros, textvariable=self.var_inventariador, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_inv.grid(row=1, column=3, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_inv.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(tab_filtros, text="Estado:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=1, column=4, sticky="w", padx=(0, 4), pady=3)
        self.cbx_est = ttk.Combobox(tab_filtros, textvariable=self.var_estado, state="readonly", width=18, font=("Segoe UI", 8))
        self.cbx_est.grid(row=1, column=5, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_est.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(tab_filtros, text="Situación:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=1, column=6, sticky="w", padx=(0, 4), pady=3)
        self.cbx_sit = ttk.Combobox(tab_filtros, textvariable=self.var_situacion, state="readonly", width=18, font=("Segoe UI", 8))
        self.cbx_sit.grid(row=1, column=7, sticky="ew", pady=3)
        self.cbx_sit.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        # Fila 2: Cuenta Contable | Equipo | Búsqueda libre | Botones
        tk.Label(tab_filtros, text="Cuenta Contable:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=2, column=0, sticky="w", padx=(0, 4), pady=3)
        self.cbx_cta = ttk.Combobox(tab_filtros, textvariable=self.var_cuenta, state="readonly", width=22, font=("Segoe UI", 8))
        self.cbx_cta.grid(row=2, column=1, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_cta.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(tab_filtros, text="Equipo:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=2, column=2, sticky="w", padx=(0, 4), pady=3)
        self.cbx_eq = ttk.Combobox(tab_filtros, textvariable=self.var_equipo, state="readonly", width=18, font=("Segoe UI", 8))
        self.cbx_eq.grid(row=2, column=3, sticky="ew", padx=(0, 10), pady=3)
        self.cbx_eq.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Label(tab_filtros, text="Buscar texto:", bg="#ffffff", font=("Segoe UI", 8, "bold")).grid(row=2, column=4, sticky="w", padx=(0, 4), pady=3)
        etr_txt = ttk.Entry(tab_filtros, textvariable=self.var_texto, font=("Segoe UI", 8))
        etr_txt.grid(row=2, column=5, sticky="ew", padx=(0, 10), pady=3)
        etr_txt.bind("<Return>", lambda _e: self.aplicar_filtros())

        f_btns_f = tk.Frame(tab_filtros, bg="#ffffff")
        f_btns_f.grid(row=2, column=6, columnspan=2, sticky="e", pady=3)
        ttk.Button(f_btns_f, text="Aplicar", style="Primary.TButton", command=self.aplicar_filtros).pack(side="left", padx=(0, 6))
        ttk.Button(f_btns_f, text="Limpiar", command=self.limpiar_filtros).pack(side="left")

        # --- Pestaña 2: Estructura, Columnas, Agrupación y Formato PDF ---
        tab_diseno = tk.Frame(nb, bg="#ffffff", padx=10, pady=8)
        nb.add(tab_diseno, text="  2. Columnas, Agrupación y Formato PDF  ")

        f_cfg_top = tk.Frame(tab_diseno, bg="#ffffff")
        f_cfg_top.pack(fill="x", pady=(0, 6))

        tk.Label(f_cfg_top, text="Título PDF:", bg="#ffffff", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        etr_tit = ttk.Entry(f_cfg_top, textvariable=self.var_titulo, width=38, font=("Segoe UI", 8, "bold"))
        etr_tit.pack(side="left", fill="x", expand=True, padx=(0, 4))
        etr_tit.bind("<KeyRelease>", lambda _e: setattr(self, "_titulo_editado_manual", True))

        ttk.Button(f_cfg_top, text="Auto", width=6, command=self._autosugerir_titulo).pack(side="left", padx=(0, 10))

        tk.Label(f_cfg_top, text="Agrupar:", bg="#ffffff", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        cbx_agr = ttk.Combobox(f_cfg_top, textvariable=self.var_agrupar, values=[x[0] for x in AGRUPACIONES_UI], state="readonly", width=26, font=("Segoe UI", 8))
        cbx_agr.pack(side="left", padx=(0, 10))

        tk.Label(f_cfg_top, text="Ordenar:", bg="#ffffff", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        cbx_ord = ttk.Combobox(f_cfg_top, textvariable=self.var_orden, values=[x[0] for x in ORDENES_UI], state="readonly", width=22, font=("Segoe UI", 8))
        cbx_ord.pack(side="left", padx=(0, 10))
        cbx_ord.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        cbx_ori = ttk.Combobox(
            f_cfg_top,
            textvariable=self.var_orientacion,
            values=["Horizontal (A4 Paisaje)", "Vertical (A4 Retrato)"],
            state="readonly",
            width=21,
            font=("Segoe UI", 8),
        )
        cbx_ori.pack(side="left", padx=(0, 4))

        # Opciones rápidas de organización de PDF B/N (Hoja Resumen, Modo Compacto, Salto por Grupo, Verif., Firmas)
        f_opts_pdf = tk.Frame(tab_diseno, bg="#ffffff")
        f_opts_pdf.pack(fill="x", pady=(0, 5))

        ttk.Checkbutton(f_opts_pdf, text="Hoja Resumen (Pág. 1)", variable=self.var_hoja_resumen, style="PersCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts_pdf, text="Solo Resumen (sin detalle)", variable=self.var_solo_resumen, style="PersCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts_pdf, text="Modo Compacto (sin S/M-S/S + oculta redundantes)", variable=self.var_modo_compacto, style="PersCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts_pdf, text="Nueva pág. por grupo", variable=self.var_salto_grupo, style="PersCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts_pdf, text="Col. Verif. [ ]", variable=self.var_col_verif, style="PersCheck.TCheckbutton").pack(side="left", padx=(0, 10))
        ttk.Checkbutton(f_opts_pdf, text="Incluir Firmas", variable=self.var_firmas, style="PersCheck.TCheckbutton").pack(side="left")

        # Presets rápidos de columnas
        f_presets = tk.Frame(tab_diseno, bg="#f8fafc", padx=6, pady=4, bd=1, relief="solid")
        f_presets.pack(fill="x", pady=(0, 5))
        tk.Label(f_presets, text="Perfiles de columnas:", bg="#f8fafc", fg="#334155", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 8))
        ttk.Button(f_presets, text="Ubicación y Usuario", command=lambda: self._aplicar_preset("ubicacion_usuario")).pack(side="left", padx=2)
        ttk.Button(f_presets, text="Técnico", command=lambda: self._aplicar_preset("tecnico")).pack(side="left", padx=2)
        ttk.Button(f_presets, text="Contable", command=lambda: self._aplicar_preset("contable")).pack(side="left", padx=2)
        ttk.Button(f_presets, text="Mínimo", command=lambda: self._aplicar_preset("minimo")).pack(side="left", padx=2)
        ttk.Button(f_presets, text="Todas", command=self._marcar_todas_columnas).pack(side="left", padx=2)

        # Cuadrícula de checkboxes de columnas (4 filas x 7 cols)
        f_cols = tk.Frame(tab_diseno, bg="#ffffff")
        f_cols.pack(fill="x")
        cols_por_fila = 7
        for idx, col in enumerate(COLUMNAS_DISPONIBLES):
            r_i = idx // cols_por_fila
            c_i = idx % cols_por_fila
            chk = ttk.Checkbutton(
                f_cols,
                text=col["ui"],
                variable=self._col_vars[col["key"]],
                style="PersCheck.TCheckbutton",
                command=self._reconstruir_tabla_vista,
            )
            chk.grid(row=r_i, column=c_i, sticky="w", padx=5, pady=1)

        # 4. Card de Vista Previa (Treeview)
        self.frame_tabla = ttk.LabelFrame(
            cont,
            text=" Vista Previa del Reporte Personalizado ",
            style="Pers.TLabelframe",
            padding=6,
        )
        self.frame_tabla.pack(fill="both", expand=True)
        self.frame_tabla.rowconfigure(0, weight=1)
        self.frame_tabla.columnconfigure(0, weight=1)

        self.tree = None

    # -------------------------------------------------------------------------
    # CATÁLOGOS Y FILTROS ENCADENADOS
    # -------------------------------------------------------------------------
    def _cargar_catalogos(self):
        self.catalogos = obtener_catalogos_filtros_reporte()
        self.cbx_local["values"] = [OPCION_TODOS] + self.catalogos.get("locales", [])
        self.cbx_resp["values"] = [OPCION_TODOS] + self.catalogos.get("responsables", [])
        self.cbx_inv["values"] = [OPCION_TODOS] + self.catalogos.get("inventariadores", [])
        self.cbx_est["values"] = [OPCION_TODOS] + self.catalogos.get("estados", [])
        self.cbx_sit["values"] = [OPCION_TODOS] + self.catalogos.get("situaciones", [])
        self.cbx_cta["values"] = [OPCION_TODOS] + self.catalogos.get("cuentas", [])
        self.cbx_eq["values"] = [OPCION_TODOS] + self.catalogos.get("equipos", [])
        self._refrescar_areas_y_oficinas()

    def _refrescar_areas_y_oficinas(self):
        loc_sel = self.var_local.get()
        area_sel = self.var_area.get()
        ubis = self.catalogos.get("ubicaciones", [])

        areas_set = set()
        for u in ubis:
            if loc_sel != OPCION_TODOS and u["local"] != loc_sel:
                continue
            if u["area"]:
                areas_set.add(u["area"])
        areas_list = [OPCION_TODOS] + sorted(areas_set, key=lambda x: x.upper())
        self.cbx_area["values"] = areas_list
        if area_sel not in areas_list:
            self.var_area.set(OPCION_TODOS)
            area_sel = OPCION_TODOS

        ofis_set = set()
        for u in ubis:
            if loc_sel != OPCION_TODOS and u["local"] != loc_sel:
                continue
            if area_sel != OPCION_TODOS and u["area"] != area_sel:
                continue
            if u["oficina"]:
                ofis_set.add(u["oficina"])
        ofis_list = [OPCION_TODOS] + sorted(ofis_set, key=lambda x: x.upper())
        self.cbx_oficina["values"] = ofis_list
        if self.var_oficina.get() not in ofis_list:
            self.var_oficina.set(OPCION_TODOS)

    def _on_local_change(self, _event=None):
        self.var_area.set(OPCION_TODOS)
        self.var_oficina.set(OPCION_TODOS)
        self._refrescar_areas_y_oficinas()
        self.aplicar_filtros()

    def _on_area_change(self, _event=None):
        self.var_oficina.set(OPCION_TODOS)
        self._refrescar_areas_y_oficinas()
        self.aplicar_filtros()

    def _aplicar_preset(self, nombre_preset, refrescar=True):
        claves = set(PRESETS_COLUMNAS.get(nombre_preset, []))
        for col in COLUMNAS_DISPONIBLES:
            self._col_vars[col["key"]].set(col["key"] in claves)
        if refrescar:
            self._reconstruir_tabla_vista()

    def _marcar_todas_columnas(self):
        for col in COLUMNAS_DISPONIBLES:
            self._col_vars[col["key"]].set(True)
        self._reconstruir_tabla_vista()

    def _obtener_columnas_seleccionadas(self) -> list[dict]:
        sel = [col for col in COLUMNAS_DISPONIBLES if self._col_vars[col["key"]].get()]
        if not sel:
            sel = [c for c in COLUMNAS_DISPONIBLES if c["key"] in ("cod_pat", "denominacion", "estado")]
        return sel

    def _recoger_filtros(self) -> tuple[dict, list[tuple[str, str]]]:
        cond_label = self.var_condicion.get()
        cond_key = dict(CONDICIONES_UI).get(cond_label, "todos")
        ord_key = dict(ORDENES_UI).get(self.var_orden.get(), "cod_int")

        filtros = {
            "condicion": cond_key,
            "orden": ord_key,
        }
        resumen = []
        if cond_key != "todos":
            resumen.append(("Condición", cond_label))

        pares = [
            ("local", "Local", self.var_local.get()),
            ("area", "Área", self.var_area.get()),
            ("oficina", "Oficina", self.var_oficina.get()),
            ("responsable", "Responsable", self.var_responsable.get()),
            ("inventariador", "Inventariador", self.var_inventariador.get()),
            ("estado", "Estado", self.var_estado.get()),
            ("situacion", "Situación", self.var_situacion.get()),
            ("cuenta", "Cuenta Contable", self.var_cuenta.get()),
            ("equipo", "Equipo", self.var_equipo.get()),
        ]
        for clave, etq, val in pares:
            if val and val != OPCION_TODOS:
                filtros[clave] = val
                resumen.append((etq, val))

        txt = self.var_texto.get().strip()
        if txt:
            filtros["texto"] = txt
            resumen.append(("Búsqueda", txt))

        return filtros, resumen

    def _autosugerir_titulo(self):
        self._titulo_editado_manual = False
        filtros, _ = self._recoger_filtros()
        cond = filtros.get("condicion", "todos")
        base_map = {
            "todos": "REPORTE DE BIENES PATRIMONIALES",
            "ubicados": "REPORTE DE BIENES UBICADOS",
            "faltantes": "REPORTE DE BIENES FALTANTES",
            "desplazados": "REPORTE DE BIENES DESPLAZADOS",
        }
        titulo = base_map.get(cond, "REPORTE PERSONALIZADO DE INVENTARIO")
        partes_suf = []
        if filtros.get("oficina"):
            partes_suf.append(f"OFICINA: {filtros['oficina']}")
        elif filtros.get("area"):
            partes_suf.append(f"ÁREA: {filtros['area']}")
        elif filtros.get("local"):
            partes_suf.append(f"LOCAL: {filtros['local']}")
        if filtros.get("responsable"):
            partes_suf.append(f"USUARIO: {filtros['responsable']}")
        if filtros.get("estado"):
            partes_suf.append(f"ESTADO: {filtros['estado']}")
        if partes_suf:
            titulo = f"{titulo} — {' / '.join(partes_suf[:2])}"
        self.var_titulo.set(titulo)

    def limpiar_filtros(self):
        self.var_condicion.set(CONDICIONES_UI[0][0])
        self.var_local.set(OPCION_TODOS)
        self.var_area.set(OPCION_TODOS)
        self.var_oficina.set(OPCION_TODOS)
        self.var_responsable.set(OPCION_TODOS)
        self.var_inventariador.set(OPCION_TODOS)
        self.var_estado.set(OPCION_TODOS)
        self.var_situacion.set(OPCION_TODOS)
        self.var_cuenta.set(OPCION_TODOS)
        self.var_equipo.set(OPCION_TODOS)
        self.var_texto.set("")
        self._titulo_editado_manual = False
        self._refrescar_areas_y_oficinas()
        self.aplicar_filtros()

    # -------------------------------------------------------------------------
    # CONSULTA Y VISTA PREVIA EN TREEVIEW
    # -------------------------------------------------------------------------
    def aplicar_filtros(self):
        filtros, _ = self._recoger_filtros()
        if not self._titulo_editado_manual:
            self._autosugerir_titulo()

        self.registros_actuales = consultar_reporte_personalizado(filtros)
        self._reconstruir_tabla_vista()

    def _reconstruir_tabla_vista(self):
        for w in self.frame_tabla.winfo_children():
            w.destroy()

        cols_sel = self._obtener_columnas_seleccionadas()
        self._cols_activas = [{"key": "item", "ui": "N°", "peso": 30, "align": "CENTER"}] + cols_sel

        cab_ids = [c["key"] for c in self._cols_activas]
        self.tree = ttk.Treeview(
            self.frame_tabla,
            columns=cab_ids,
            show="headings",
            style="Pers.Treeview",
        )
        self.tree.tag_configure("odd", background="#ffffff")
        self.tree.tag_configure("even", background="#f8fafc")

        for col in self._cols_activas:
            cid = col["key"]
            al = col.get("align", "LEFT")
            anc = "center" if al == "CENTER" else ("e" if al == "RIGHT" else "w")
            w_px = max(55, int(col.get("peso", 60) * 1.45))
            self.tree.heading(cid, text=col["ui"], anchor="center", command=lambda c=cid: sort_by(self.tree, c, False))
            self.tree.column(cid, width=w_px, minwidth=45, stretch=(cid == "denominacion"), anchor=anc)

        sb_v = ttk.Scrollbar(self.frame_tabla, orient=tk.VERTICAL, command=self.tree.yview)
        sb_h = ttk.Scrollbar(self.frame_tabla, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=sb_v.set, xscrollcommand=sb_h.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        sb_v.grid(row=0, column=1, sticky="ns")
        sb_h.grid(row=1, column=0, sticky="ew")
        self.tree.bind("<Double-Button-1>", self._abrir_detalle_seleccionado)

        total_val = 0.0
        n_ubic = 0
        n_falt = 0
        limite_preview = 1000
        for idx, rec in enumerate(self.registros_actuales, 1):
            total_val += float(rec.get("val_adq_num", 0.0))
            if rec.get("condicion") == "UBICADO":
                n_ubic += 1
            else:
                n_falt += 1
            if idx <= limite_preview:
                vals = [str(idx) if c["key"] == "item" else str(rec.get(c["key"], "")) for c in self._cols_activas]
                tag = "odd" if idx % 2 == 1 else "even"
                self.tree.insert("", tk.END, values=vals, tags=(tag,))

        n = len(self.registros_actuales)
        if n > limite_preview:
            self.frame_tabla.config(
                text=f" Vista Previa (mostrando {limite_preview:,} de {n:,} bienes — PDF y Excel exportan los {n:,} completos) "
            )
        else:
            self.frame_tabla.config(text=f" Vista Previa del Reporte Personalizado ({n:,} bienes) ")
        self.lbl_kpi.config(
            text=f"{n:,} bienes   |   {n_ubic:,} ubic.   |   {n_falt:,} falt.   |   S/ {total_val:,.2f}"
        )

    def _abrir_detalle_seleccionado(self, _event=None):
        if not self.tree:
            return
        sel = self.tree.focus()
        if not sel:
            return
        idx_pos = self.tree.index(sel)
        if 0 <= idx_pos < len(self.registros_actuales):
            cod = self.registros_actuales[idx_pos].get("cod_int") or self.registros_actuales[idx_pos].get("cod_pat")
            if cod:
                win = Window_detalles(root=self, codigo=str(cod), mostrar_aviso_exito=True)
                self.wait_window(win)
                self.aplicar_filtros()

    # -------------------------------------------------------------------------
    # EXPORTACIÓN PDF B/N Y EXCEL
    # -------------------------------------------------------------------------
    def exportar_pdf(self):
        if not self.registros_actuales:
            mb.showwarning("Sin datos", "No hay bienes que coincidan con los filtros seleccionados.", parent=self)
            return

        cols_sel = self._obtener_columnas_seleccionadas()
        titulo = self.var_titulo.get().strip() or "REPORTE PERSONALIZADO DE INVENTARIO"
        filtros_dict, filtros_resumen = self._recoger_filtros()
        filtros_claves = {k for k in ("local", "area", "oficina", "responsable", "inventariador", "cuenta", "equipo") if filtros_dict.get(k)}
        if "cuenta" in filtros_claves:
            filtros_claves.add("cuenta_contable")

        agr_label = self.var_agrupar.get()
        agr_key = dict(AGRUPACIONES_UI).get(agr_label, "")
        agr_etq = agr_label.replace("Agrupar por ", "").strip() if agr_key else ""
        orientacion = 1 if "Vertical" in self.var_orientacion.get() else 0

        sugerido = generar_nombre_estandar(titulo[:50], extension="pdf")
        file_path = solicitar_ruta_guardado(
            tipo="pdf",
            nombre_sugerido=sugerido,
            carpeta_defecto="report_actas/reportes_personalizados",
            parent=self,
            titulo="Guardar Reporte Personalizado en PDF",
        )
        if not file_path:
            return

        try:
            pdf_gen = generar_reporte_personalizado_pdf(
                registros=self.registros_actuales,
                columnas_sel=cols_sel,
                direccion=file_path,
                titulo=titulo,
                filtros_resumen=filtros_resumen,
                agrupar_por=agr_key,
                agrupar_etiqueta=agr_etq,
                orientacion=orientacion,
                incluir_firmas=bool(self.var_firmas.get()),
                incluir_hoja_resumen=bool(self.var_hoja_resumen.get()),
                solo_resumen=bool(self.var_solo_resumen.get()),
                modo_compacto=bool(self.var_modo_compacto.get()),
                salto_pagina_grupo=bool(self.var_salto_grupo.get()),
                incluir_col_verificacion=bool(self.var_col_verif.get()),
                filtros_claves=filtros_claves,
            )
            abrir_archivo_generado(
                pdf_gen or file_path,
                parent=self,
                mensaje_exito=f"Reporte PDF personalizado generado con éxito ({len(self.registros_actuales):,} bienes).",
            )
        except Exception as e:
            mb.showerror("Error al generar PDF", f"No se pudo generar el PDF:\n{e}", parent=self)

    def exportar_excel_datos(self):
        if not self.registros_actuales:
            mb.showwarning("Sin datos", "No hay bienes para exportar a Excel.", parent=self)
            return

        encabezados = [c["ui"] for c in self._cols_activas]
        datos_xls = [
            [str(idx) if c["key"] == "item" else str(rec.get(c["key"], "")) for c in self._cols_activas]
            for idx, rec in enumerate(self.registros_actuales, 1)
        ]
        titulo = self.var_titulo.get().strip() or "Reporte_Personalizado"
        try:
            exportar_excel(titulo[:45], encabezados, datos_xls, parent=self)
        except Exception as e:
            mb.showerror("Error al exportar Excel", f"No se pudo exportar a Excel:\n{e}", parent=self)
