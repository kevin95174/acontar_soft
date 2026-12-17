import os
import threading
import urllib.request
import tkinter as tk
from datetime import datetime
from tkinter import ttk, filedialog, messagebox as mb
from PIL import Image, ImageTk

from utils.order_utils import sort_by
from utils.api_client import ApiManagerAcontarSacClient
from data.exp_excel import exportar_excel
from utils.helpers import resource_path
from utils.brand_theme import (
    BRAND_RED,
    BRAND_RED_DARK,
    BRAND_RED_SOFT,
    BRAND_RED_SELECT,
    BRAND_RED_BORDER,
    BRAND_SLATE_BTN,
    BRAND_SLATE_BTN_HOVER,
    aplicar_estilos_opcion4,
)
from db.query import (
    buscar_data,
    buscar_bien_d,
    actualizar_detalles,
    actualizar_registro,
    cambio_detalles,
    insertar_tabla2,
    obtener_fotos_bien,
    agregar_foto_bien,
    eliminar_foto_bien,
    obtener_ultima_ficha_inventariada,
    mostrar_d_personal,
)

_RENDER_CHUNK_SIZE = 400

CRITERIOS_BUSQUEDA_UI = [
    ("Todos los campos", "TODOS"),
    ("Serie", "Serie"),
    ("Cód. Patrimonial", "CodPat"),
    ("Cód. Interno", "CodInt"),
    ("Denominación", "DenBien"),
    ("Marca", "Marca"),
    ("Modelo", "Modelo"),
    ("Color", "Color"),
    ("Dimensión", "Dimension"),
    ("Tipo", "Tipo"),
    ("Ficha Inv. Actual", "Inv"),
    ("Ubicación Anterior", "ActaAnt"),
    ("Ubicación / Oficina", "Ubicacion"),
    ("Cuenta Contable", "CtaCont"),
    ("Estado", "Estado"),
    ("Observación / Nota", "Obs"),
    ("Valor Adquisición", "ValAdq"),
]


class Window_buscar(tk.Toplevel):
    """
    Buscador Global, Identificador Técnico y Gestión de Bienes Patrimoniales (Opción 1: Maestro-Detalle).
    - Búsqueda multipalabra en toda la BD (Serie, Marca, Modelo, Denominación, Color, Códigos, Ubicación, etc.).
    - Filtros rápidos de estado de inventario (Todos / Pendientes / Inventariados) y fotografías.
    - Inspector lateral con resumen patrimonial en chips, asignación/inventario directo en Acta, edición y galería.
    """

    def __init__(self, root=None, user=None, team=None):
        super().__init__(root)
        self.root = root
        self.user = user
        self.team = team
        self.title("Búsqueda Global, Identificación y Gestión de Bienes — AcontarSoft")

        self.configure(bg="#f8fafc")
        self.minsize(1060, 640)
        self.resizable(True, True)

        # Directorio local de fotografías y cliente API
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.photos_dir = os.path.normpath(os.path.join(base_dir, "..", "photos"))
        os.makedirs(self.photos_dir, exist_ok=True)
        self.api_client = getattr(self.root, "api_client", None) or ApiManagerAcontarSacClient()

        # Estado de galería, búsqueda y caché
        self.fotos_bien_actual = []
        self.foto_idx_actual = 0
        self._tk_preview_img = None
        self._current_preview_path = None
        self._render_token = 0
        self._select_debounce_job = None
        self._search_debounce_job = None
        self._copy_reset_job = None
        self._status_reset_job = None
        self._raw_rows_cache = []
        self._ultima_ficha_mem = ""

        # Icono de ventana
        icon_path = resource_path(os.path.join("img", "favicon.ico"))
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        # Variables y estilos corporativos (Opción 4)
        self.variables()
        self._configurar_estilos()
        self._centrar_ventana(1320, 780)

        # Construcción de la UI Maestro-Detalle
        self._construir_ui()

        # Cargar última ficha inventariada para sugerencia de 1 clic
        self._refrescar_sugerencia_ultima_ficha()

        # Carga inicial de resultados
        self.buscar()

        # Enlaces de teclado
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select_debounced)
        self.tree.bind("<Double-Button-1>", self._on_tree_double_click)
        self.etrBien.bind("<Return>", lambda _e: self.buscar())
        self.etrBien.bind("<KeyRelease>", self._on_search_keyrelease)
        self.etrInve.bind("<Return>", lambda _e: self.actualizar_cod())

        self.lift()
        self.etrBien.focus_set()

    # -------------------------------------------------------------------------
    # ESTILOS, GEOMETRÍA Y VARIABLES
    # -------------------------------------------------------------------------
    def _centrar_ventana(self, w, h):
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        tw = min(w, max(1060, sw - 40))
        th = min(h, max(640, sh - 70))
        x = max(0, (sw - tw) // 2)
        y = max(0, (sh - th) // 2)
        self.geometry(f"{tw}x{th}+{x}+{y}")

    def _configurar_estilos(self):
        style = ttk.Style(self)
        style.configure(
            "Buscar.TLabelframe",
            background="#ffffff",
            relief="solid",
            borderwidth=1,
            bordercolor="#e2e8f0",
        )
        style.configure(
            "Buscar.TLabelframe.Label",
            background="#ffffff",
            foreground="#0f172a",
            font=("Segoe UI", 9, "bold"),
        )
        style.configure("BuscarField.TLabel", background="#ffffff", foreground="#475569", font=("Segoe UI", 8, "bold"))
        style.configure("BuscarBold.TLabel", background="#ffffff", foreground="#0f172a", font=("Segoe UI", 8, "bold"))
        style.configure(
            "Buscar.Treeview",
            font=("Segoe UI", 8),
            rowheight=24,
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#0f172a",
            bordercolor="#e2e8f0",
            borderwidth=1,
        )
        style.configure(
            "Buscar.Treeview.Heading",
            font=("Segoe UI", 8, "bold"),
            background="#f1f5f9",
            foreground="#334155",
            padding=(4, 5),
        )
        style.map(
            "Buscar.Treeview",
            background=[("selected", BRAND_RED_SELECT)],
            foreground=[("selected", "#0f172a")],
        )
        aplicar_estilos_opcion4(self)

    def variables(self):
        # Campos del bien activo en el inspector
        self.codi = tk.StringVar()
        self.deno = tk.StringVar()
        self.inve = tk.StringVar()
        self.oficina_inv = tk.StringVar()
        self.codp = tk.StringVar()
        self.acta = tk.StringVar()
        self.marc = tk.StringVar()
        self.seri = tk.StringVar()
        self.fech = tk.StringVar()
        self.dadq = tk.StringVar()
        self.mode = tk.StringVar()
        self.colo = tk.StringVar()
        self.aact = tk.StringVar()
        self.esta = tk.StringVar()
        self.dime = tk.StringVar()
        self.obse = tk.StringVar()
        self.otro = tk.StringVar()
        self.situ = tk.StringVar()
        self.tipo = tk.StringVar()
        self.valo = tk.StringVar()
        self.ctac = tk.StringVar()
        self.cint = tk.StringVar()

        # Búsqueda y filtros
        self.bien = tk.StringVar()
        self.crit_ui = tk.StringVar(value=CRITERIOS_BUSQUEDA_UI[0][0])
        self.crit = tk.StringVar(value="TODOS")
        self.filtro_estado_inv = tk.StringVar(value="TODOS")  # TODOS | PENDIENTES | INVENTARIADOS
        self.filtro_fotos_mode = tk.StringVar(value="TODOS")  # TODOS | CON_FOTOS | SIN_FOTOS
        self.filtro_fotos_var = tk.StringVar(value="Todos los bienes")  # Compatibilidad

    # -------------------------------------------------------------------------
    # CONSTRUCCIÓN DE INTERFAZ (MAESTRO-DETALLE OPCIÓN 1)
    # -------------------------------------------------------------------------
    def _construir_ui(self):
        self.frame_u = tk.Frame(self, bg="#f8fafc")
        self.frame_u.pack(fill="both", expand=True, padx=12, pady=8)

        # 1. BARRA SUPERIOR UNIFICADA DE BÚSQUEDA + PÍLDORAS DE FILTRO
        search_card = tk.Frame(
            self.frame_u,
            bg="#ffffff",
            padx=12,
            pady=8,
            highlightbackground="#e2e8f0",
            highlightthickness=1,
            bd=0,
        )
        search_card.pack(fill="x", pady=(0, 8))

        # Fila 0: Criterio + Caja de búsqueda multipalabra + Botones
        row0 = tk.Frame(search_card, bg="#ffffff")
        row0.pack(fill="x", pady=(0, 6))

        tk.Label(row0, text="Buscar en:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 5))
        self.cbxCrit = ttk.Combobox(
            row0,
            textvariable=self.crit_ui,
            state="readonly",
            values=[lbl for lbl, _k in CRITERIOS_BUSQUEDA_UI],
            width=19,
            font=("Segoe UI", 8),
        )
        self.cbxCrit.pack(side="left", padx=(0, 8))
        self.cbxCrit.bind("<<ComboboxSelected>>", self._on_criterio_change)

        self.etrBien = ttk.Entry(row0, textvariable=self.bien, font=("Segoe UI", 9))
        self.etrBien.pack(side="left", fill="x", expand=True, padx=(0, 8))

        btn_buscar = tk.Button(
            row0,
            text="Buscar",
            bg=BRAND_SLATE_BTN,
            activebackground=BRAND_SLATE_BTN_HOVER,
            fg="#ffffff",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=12,
            pady=4,
            cursor="hand2",
            command=self.buscar,
        )
        btn_buscar.pack(side="left", padx=(0, 5))

        ttk.Button(row0, text="Limpiar", command=self._limpiar_filtro).pack(side="left", padx=(0, 8))

        ttk.Button(row0, text="Exportar Excel", command=self.exportar).pack(side="right")

        # Fila 1: Píldoras de Estado de Inventario (Izq.) + Píldoras de Fotografías (Der.)
        row1 = tk.Frame(search_card, bg="#ffffff")
        row1.pack(fill="x")

        tk.Label(row1, text="Inventario:", bg="#ffffff", fg="#64748b", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 5))
        grp_inv = tk.Frame(row1, bg="#ffffff", highlightbackground="#cbd5e1", highlightthickness=1, bd=0)
        grp_inv.pack(side="left", padx=(0, 14))

        self._pills_inv = {}
        for key, lbl in [
            ("TODOS", "Todos"),
            ("PENDIENTES", "Pendientes"),
            ("INVENTARIADOS", "Inventariados"),
        ]:
            b = tk.Button(
                grp_inv,
                text=lbl,
                font=("Segoe UI", 8, "bold"),
                padx=9,
                pady=2,
                relief="flat",
                bd=0,
                cursor="hand2",
                command=lambda k=key: self._set_filtro_estado_inv(k),
            )
            b.pack(side="left")
            self._pills_inv[key] = b

        tk.Label(row1, text="Fotos:", bg="#ffffff", fg="#64748b", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 5))
        grp_foto = tk.Frame(row1, bg="#ffffff", highlightbackground="#cbd5e1", highlightthickness=1, bd=0)
        grp_foto.pack(side="left")

        self._pills_foto = {}
        for key, lbl in [
            ("TODOS", "Todas"),
            ("CON_FOTOS", "Con foto"),
            ("SIN_FOTOS", "Sin foto"),
        ]:
            b = tk.Button(
                grp_foto,
                text=lbl,
                font=("Segoe UI", 8, "bold"),
                padx=9,
                pady=2,
                relief="flat",
                bd=0,
                cursor="hand2",
                command=lambda k=key: self._set_filtro_fotos(k),
            )
            b.pack(side="left")
            self._pills_foto[key] = b

        tk.Label(
            row1,
            text="Escribe varias palabras (ej. LENOVO E14 NEGRO o serie) para identificar el bien al instante.",
            bg="#ffffff",
            fg="#64748b",
            font=("Segoe UI", 8, "italic"),
        ).pack(side="right")

        self._actualizar_estilos_pildoras()

        # 2. ÁREA DIVIDIDA MAESTRO-DETALLE (Izq 62%: Tabla | Der 38%: Inspector Técnico + Fotos)
        paned = ttk.PanedWindow(self.frame_u, orient=tk.HORIZONTAL)
        paned.pack(fill="both", expand=True)
        self.paned = paned

        # ---- PANEL IZQUIERDO: TABLA DE RESULTADOS ----
        self.card_resultados = ttk.LabelFrame(
            paned,
            text=" Resultados en Base de Datos (0 bienes) ",
            style="Buscar.TLabelframe",
            padding=6,
        )
        paned.add(self.card_resultados, weight=62)

        table_frame = tk.Frame(self.card_resultados, bg="#ffffff")
        table_frame.pack(fill="both", expand=True)
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        cab = tuple(range(1, 17))
        self.tree = ttk.Treeview(
            table_frame,
            columns=cab,
            show="headings",
            style="Buscar.Treeview",
            selectmode="browse",
        )

        # Columnas priorizadas para identificación técnica rápida y ubicaciones claras
        headers = [
            (1,  "N°",                   40,  "center"),
            (2,  "Cód. Int.",            66,  "center"),
            (3,  "Cód. Patrimonial",     102, "center"),
            (4,  "Ficha / Ubic. Actual", 165, "w"),
            (5,  "Denominación",         210, "w"),
            (6,  "Marca",                82,  "w"),
            (7,  "Modelo",               82,  "w"),
            (8,  "Serie",                94,  "w"),
            (9,  "Color",                68,  "w"),
            (10, "Dimensión",            78,  "w"),
            (11, "Estado",               64,  "center"),
            (12, "Fotos",                50,  "center"),
            (13, "Ubicación Anterior",   155, "w"),
            (14, "Cta. Contable",        88,  "w"),
            (15, "Valor Adq.",           76,  "e"),
            (16, "Observación",          120, "w"),
        ]

        for col_id, titulo, ancho, alineacion in headers:
            self.tree.heading(col_id, text=titulo, command=lambda c=col_id: sort_by(self.tree, c, False))
            self.tree.column(col_id, width=ancho, minwidth=36, stretch=(col_id == 5), anchor=alineacion)

        self.tree.tag_configure("evenrow", background="#ffffff")
        self.tree.tag_configure("oddrow", background="#f8fafc")
        self.tree.tag_configure("pendiente", foreground="#92400e")
        self.tree.tag_configure("inventariado", foreground="#0f172a")

        vsb = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(column=0, row=0, sticky="nsew")
        vsb.grid(column=1, row=0, sticky="ns")
        hsb.grid(column=0, row=1, sticky="ew")

        # ---- PANEL DERECHO: INSPECTOR DEL BIEN (RESUMEN + INVENTARIAR + 2 PESTAÑAS) ----
        self.card_inspector = ttk.LabelFrame(
            paned,
            text=" Inspector del Bien Seleccionado ",
            style="Buscar.TLabelframe",
            padding=8,
        )
        paned.add(self.card_inspector, weight=38)

        # Cabecera del bien: Denominación + Estado Inv. + Chips de solo lectura + Copiar código
        insp_hd = tk.Frame(self.card_inspector, bg="#ffffff")
        insp_hd.pack(fill="x", pady=(0, 6))

        top_hd = tk.Frame(insp_hd, bg="#ffffff")
        top_hd.pack(fill="x")

        self.lbl_insp_estado_inv = tk.Label(
            top_hd,
            text="Sin selección",
            bg="#f1f5f9",
            fg="#475569",
            font=("Segoe UI", 7, "bold"),
            padx=7,
            pady=2,
            highlightbackground="#cbd5e1",
            highlightthickness=1,
            bd=0,
        )
        self.lbl_insp_estado_inv.pack(side="left")

        self.btn_copiar_cod = ttk.Button(
            top_hd,
            text="Copiar código",
            width=13,
            command=self._copiar_codigo_activo,
            state="disabled",
        )
        self.btn_copiar_cod.pack(side="right")

        self.lbl_insp_deno = tk.Label(
            insp_hd,
            text="Seleccione un bien de la lista",
            bg="#ffffff",
            fg="#0f172a",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=410,
        )
        self.lbl_insp_deno.pack(fill="x", pady=(5, 4))

        # Chips limpios con los datos patrimoniales de solo lectura (sin 7 Entry grises)
        self.lbl_insp_meta1 = tk.Label(
            insp_hd,
            text="Pat: —   |   Int: —   |   Valor: —",
            bg="#f8fafc",
            fg="#334155",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            padx=7,
            pady=4,
            highlightbackground="#e2e8f0",
            highlightthickness=1,
            bd=0,
        )
        self.lbl_insp_meta1.pack(fill="x", pady=(0, 3))

        self.lbl_insp_meta2 = tk.Label(
            insp_hd,
            text="Ubicación anterior: —",
            bg="#ffffff",
            fg="#475569",
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
            wraplength=410,
        )
        self.lbl_insp_meta2.pack(fill="x", pady=(1, 1))

        self.lbl_insp_meta3 = tk.Label(
            insp_hd,
            text="Cta.: —   |   Adq.: —",
            bg="#ffffff",
            fg="#64748b",
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
            wraplength=410,
        )
        self.lbl_insp_meta3.pack(fill="x")

        # Franja destacada para Inventariar / Asignar Ficha Actual (con nombre de oficina en vivo)
        box_inv = tk.Frame(
            self.card_inspector,
            bg=BRAND_RED_SOFT,
            padx=8,
            pady=6,
            highlightbackground=BRAND_RED_BORDER,
            highlightthickness=1,
            bd=0,
        )
        box_inv.pack(fill="x", pady=(4, 8))

        box_inv_top = tk.Frame(box_inv, bg=BRAND_RED_SOFT)
        box_inv_top.pack(fill="x")

        tk.Label(
            box_inv_top,
            text="Ficha Inv. Actual:",
            bg=BRAND_RED_SOFT,
            fg=BRAND_RED_DARK,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", padx=(0, 5))

        self.etrInve = ttk.Entry(box_inv_top, textvariable=self.inve, width=8, justify="center", font=("Segoe UI", 9, "bold"))
        self.etrInve.pack(side="left", padx=(0, 5))
        self.etrInve.bind("<KeyRelease>", self._actualizar_preview_oficina_ficha)

        self.btn_asignar_acta = tk.Button(
            box_inv_top,
            text="Inventariar aquí",
            bg=BRAND_SLATE_BTN,
            activebackground=BRAND_SLATE_BTN_HOVER,
            fg="#ffffff",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=9,
            pady=3,
            cursor="hand2",
            command=self.actualizar_cod,
        )
        self.btn_asignar_acta.pack(side="left", padx=(0, 5))

        self.btn_usar_ultima = ttk.Button(
            box_inv_top,
            text="Última",
            command=self._aplicar_ultima_ficha_a_acta,
        )
        self.btn_usar_ultima.pack(side="right")

        self.lbl_oficina_ficha = tk.Label(
            box_inv,
            text="Oficina actual: — (vacío = dejar pendiente)",
            bg=BRAND_RED_SOFT,
            fg="#475569",
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
            wraplength=400,
        )
        self.lbl_oficina_ficha.pack(fill="x", pady=(4, 0))

        # Notebook del Inspector: 1. Datos Técnicos | 2. Fotografías (N)
        self.nb_insp = ttk.Notebook(self.card_inspector)
        self.nb_insp.pack(fill="both", expand=True)

        tab_datos = tk.Frame(self.nb_insp, bg="#ffffff", padx=8, pady=8)
        self.nb_insp.add(tab_datos, text="  Datos Técnicos  ")
        self._construir_tab_datos(tab_datos)

        tab_fotos = tk.Frame(self.nb_insp, bg="#ffffff", padx=8, pady=8)
        self.nb_insp.add(tab_fotos, text="  Fotografías (0)  ")
        self._construir_tab_fotos(tab_fotos)

    def _construir_tab_datos(self, parent):
        grid = tk.Frame(parent, bg="#ffffff")
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        grid.columnconfigure(3, weight=1)

        def _lbl(txt, r, c):
            tk.Label(grid, text=txt, bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).grid(
                row=r, column=c, sticky="w", padx=(8 if c > 0 else 0, 4), pady=4
            )

        # Fila 0: Estado | Situación (Combobox editable para soportar códigos largos y cortos)
        _lbl("Estado:", 0, 0)
        ttk.Combobox(
            grid,
            textvariable=self.esta,
            values=("BUENO", "REGULAR", "MALO", "NUEVO", "CHATARRA", "RAEE"),
            font=("Segoe UI", 8),
        ).grid(row=0, column=1, sticky="ew", pady=4)

        _lbl("Situación:", 0, 2)
        ttk.Combobox(
            grid,
            textvariable=self.situ,
            values=("USO", "DESUSO"),
            font=("Segoe UI", 8),
        ).grid(row=0, column=3, sticky="ew", pady=4)

        # Fila 1: Marca | Modelo
        _lbl("Marca:", 1, 0)
        ttk.Entry(grid, textvariable=self.marc, font=("Segoe UI", 8)).grid(row=1, column=1, sticky="ew", pady=4)

        _lbl("Modelo:", 1, 2)
        ttk.Entry(grid, textvariable=self.mode, font=("Segoe UI", 8)).grid(row=1, column=3, sticky="ew", pady=4)

        # Fila 2: Serie | Tipo
        _lbl("Serie:", 2, 0)
        ttk.Entry(grid, textvariable=self.seri, font=("Segoe UI", 8)).grid(row=2, column=1, sticky="ew", pady=4)

        _lbl("Tipo:", 2, 2)
        ttk.Entry(grid, textvariable=self.tipo, font=("Segoe UI", 8)).grid(row=2, column=3, sticky="ew", pady=4)

        # Fila 3: Color | Dimensión
        _lbl("Color:", 3, 0)
        ttk.Entry(grid, textvariable=self.colo, font=("Segoe UI", 8)).grid(row=3, column=1, sticky="ew", pady=4)

        _lbl("Dimensión:", 3, 2)
        ttk.Entry(grid, textvariable=self.dime, font=("Segoe UI", 8)).grid(row=3, column=3, sticky="ew", pady=4)

        # Fila 4: Otros | Observación
        _lbl("Otros:", 4, 0)
        ttk.Entry(grid, textvariable=self.otro, font=("Segoe UI", 8)).grid(row=4, column=1, sticky="ew", pady=4)

        _lbl("Observación:", 4, 2)
        ttk.Entry(grid, textvariable=self.obse, font=("Segoe UI", 8)).grid(row=4, column=3, sticky="ew", pady=4)

        # Nota multilínea
        f_nota = tk.Frame(parent, bg="#ffffff")
        f_nota.pack(fill="both", expand=True, pady=(6, 8))
        tk.Label(f_nota, text="Nota:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0, 3))
        self.txtNota = tk.Text(
            f_nota,
            height=3,
            font=("Segoe UI", 8),
            bg="#ffffff",
            fg="#0f172a",
            relief="solid",
            bd=1,
            wrap="word",
        )
        self.txtNota.pack(fill="both", expand=True)

        # Barra inferior del tab Datos: mensaje sutil + botón Guardar Cambios
        bar_save = tk.Frame(parent, bg="#ffffff")
        bar_save.pack(fill="x", side="bottom")

        self.lbl_save_status = tk.Label(
            bar_save,
            text="",
            bg="#ffffff",
            fg="#0f766e",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        self.lbl_save_status.pack(side="left", fill="x", expand=True)

        tk.Button(
            bar_save,
            text="Guardar Cambios",
            bg=BRAND_SLATE_BTN,
            activebackground=BRAND_SLATE_BTN_HOVER,
            fg="#ffffff",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            bd=0,
            padx=14,
            pady=5,
            cursor="hand2",
            command=self.actualizar_det,
        ).pack(side="right")

    def _construir_tab_fotos(self, parent):
        # Cabecera de estado de foto
        hdr_foto = tk.Frame(parent, bg="#ffffff")
        hdr_foto.pack(fill="x", pady=(0, 6))

        tk.Label(hdr_foto, text="Galería del bien", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 9, "bold")).pack(side="left")

        self.lbl_foto_badge = tk.Label(
            hdr_foto,
            text="Sin seleccionar",
            bg="#f1f5f9",
            fg="#475569",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=2,
        )
        self.lbl_foto_badge.pack(side="right")

        # Contenedor oscuro grande para vista previa
        self.preview_container = tk.Frame(parent, bg="#0f172a", bd=1, relief="solid", height=225, cursor="hand2")
        self.preview_container.pack(fill="both", expand=True, pady=(0, 6))
        self.preview_container.pack_propagate(False)

        self.lbl_photo_preview = tk.Label(
            self.preview_container,
            text="Seleccione un bien\npara ver sus fotografías",
            bg="#0f172a",
            fg="#94a3b8",
            font=("Segoe UI", 9),
            justify="center",
            cursor="hand2",
        )
        self.lbl_photo_preview.pack(fill="both", expand=True)
        self.lbl_photo_preview.bind("<Button-1>", lambda _e: self.abrir_visor_foto_grande())

        # Barra de navegación
        nav_bar = tk.Frame(parent, bg="#ffffff")
        nav_bar.pack(fill="x", pady=(0, 6))

        self.btn_foto_prev = ttk.Button(nav_bar, text="Anterior", width=9, command=self._foto_anterior, state="disabled")
        self.btn_foto_prev.pack(side="left")

        self.lbl_foto_pag = tk.Label(nav_bar, text="0 / 0", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold"))
        self.lbl_foto_pag.pack(side="left", expand=True)

        self.btn_foto_next = ttk.Button(nav_bar, text="Siguiente", width=9, command=self._foto_siguiente, state="disabled")
        self.btn_foto_next.pack(side="left", padx=(0, 6))

        self.btn_foto_zoom = ttk.Button(nav_bar, text="Ampliar", width=9, command=self.abrir_visor_foto_grande, state="disabled")
        self.btn_foto_zoom.pack(side="right")

        # Acciones: Agregar y Eliminar Foto
        act_bar = tk.Frame(parent, bg="#ffffff")
        act_bar.pack(fill="x")

        self.btn_add_foto = tk.Button(
            act_bar,
            text="Agregar Foto",
            bg=BRAND_SLATE_BTN,
            activebackground=BRAND_SLATE_BTN_HOVER,
            fg="#ffffff",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=10,
            pady=5,
            cursor="hand2",
            command=self.accion_agregar_foto,
        )
        self.btn_add_foto.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.btn_del_foto = ttk.Button(
            act_bar,
            text="Eliminar Foto",
            command=self.accion_eliminar_foto,
            state="disabled",
        )
        self.btn_del_foto.pack(side="right", fill="x", expand=True, padx=(4, 0))

    # -------------------------------------------------------------------------
    # FILTROS, PÍLDORAS Y BÚSQUEDA EN TODA LA BD
    # -------------------------------------------------------------------------
    def _on_criterio_change(self, _event=None):
        mapa = dict(CRITERIOS_BUSQUEDA_UI)
        self.crit.set(mapa.get(self.crit_ui.get(), "TODOS"))
        self.buscar()

    def _on_search_keyrelease(self, event=None):
        if event and event.keysym in ("Return", "Up", "Down", "Left", "Right", "Tab", "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        if self._search_debounce_job is not None:
            try:
                self.after_cancel(self._search_debounce_job)
            except Exception:
                pass
        self._search_debounce_job = self.after(220, self.buscar)

    def _set_filtro_estado_inv(self, modo: str):
        self.filtro_estado_inv.set(modo)
        self._actualizar_estilos_pildoras()
        self.buscar()

    def _set_filtro_fotos(self, modo: str):
        self.filtro_fotos_mode.set(modo)
        if modo == "CON_FOTOS":
            self.filtro_fotos_var.set("Con fotografías")
        elif modo == "SIN_FOTOS":
            self.filtro_fotos_var.set("Sin fotografías")
        else:
            self.filtro_fotos_var.set("Todos los bienes")
        self._actualizar_estilos_pildoras()
        self.buscar()

    def _actualizar_estilos_pildoras(self):
        act_inv = self.filtro_estado_inv.get()
        for key, btn in self._pills_inv.items():
            if key == act_inv:
                if key == "PENDIENTES":
                    btn.configure(bg="#fffbeb", fg="#b45309", activebackground="#fef3c7", activeforeground="#92400e")
                elif key == "INVENTARIADOS":
                    btn.configure(bg="#f0fdfa", fg="#0f766e", activebackground="#ccfbf1", activeforeground="#0f766e")
                else:
                    btn.configure(bg=BRAND_SLATE_BTN, fg="#ffffff", activebackground=BRAND_SLATE_BTN_HOVER, activeforeground="#ffffff")
            else:
                btn.configure(bg="#ffffff", fg="#64748b", activebackground="#f1f5f9", activeforeground="#0f172a")

        act_foto = self.filtro_fotos_mode.get()
        for key, btn in self._pills_foto.items():
            if key == act_foto:
                if key == "CON_FOTOS":
                    btn.configure(bg="#f0fdfa", fg="#0f766e", activebackground="#ccfbf1", activeforeground="#0f766e")
                elif key == "SIN_FOTOS":
                    btn.configure(bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK, activebackground=BRAND_RED_SELECT, activeforeground=BRAND_RED_DARK)
                else:
                    btn.configure(bg=BRAND_SLATE_BTN, fg="#ffffff", activebackground=BRAND_SLATE_BTN_HOVER, activeforeground="#ffffff")
            else:
                btn.configure(bg="#ffffff", fg="#64748b", activebackground="#f1f5f9", activeforeground="#0f172a")

    def _limpiar_filtro(self):
        self.bien.set("")
        self.crit_ui.set(CRITERIOS_BUSQUEDA_UI[0][0])
        self.crit.set("TODOS")
        self.filtro_estado_inv.set("TODOS")
        self.filtro_fotos_mode.set("TODOS")
        self.filtro_fotos_var.set("Todos los bienes")
        self._actualizar_estilos_pildoras()
        self.buscar()
        self.etrBien.focus_set()

    def _recalcular_kpis(self):
        total = len(self._raw_rows_cache)
        inv_ok = sum(1 for r in self._raw_rows_cache if str(r[2] or "").strip())
        pend = total - inv_ok
        con_foto = sum(1 for r in self._raw_rows_cache if int(r[14] or 0) > 0)
        sin_foto = total - con_foto

        self.card_resultados.configure(text=f" Resultados en Base de Datos ({total:,} {'bien' if total == 1 else 'bienes'}) ")
        self._pills_inv["TODOS"].configure(text=f"Todos ({total:,})" if self.filtro_estado_inv.get() == "TODOS" else "Todos")
        self._pills_inv["PENDIENTES"].configure(
            text=f"Pendientes ({pend:,})" if self.filtro_estado_inv.get() in ("TODOS", "PENDIENTES") else "Pendientes"
        )
        self._pills_inv["INVENTARIADOS"].configure(
            text=f"Inventariados ({inv_ok:,})" if self.filtro_estado_inv.get() in ("TODOS", "INVENTARIADOS") else "Inventariados"
        )
        self._pills_foto["TODOS"].configure(text=f"Todas ({total:,})" if self.filtro_fotos_mode.get() == "TODOS" else "Todas")
        self._pills_foto["CON_FOTOS"].configure(
            text=f"Con foto ({con_foto:,})" if self.filtro_fotos_mode.get() in ("TODOS", "CON_FOTOS") else "Con foto"
        )
        self._pills_foto["SIN_FOTOS"].configure(
            text=f"Sin foto ({sin_foto:,})" if self.filtro_fotos_mode.get() in ("TODOS", "SIN_FOTOS") else "Sin foto"
        )

    def buscar(self):
        if self._search_debounce_job is not None:
            try:
                self.after_cancel(self._search_debounce_job)
            except Exception:
                pass
            self._search_debounce_job = None

        self._render_token += 1
        token_actual = self._render_token

        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)

        crit_key = dict(CRITERIOS_BUSQUEDA_UI).get(self.crit_ui.get(), self.crit.get() or "TODOS")
        self.crit.set(crit_key)

        try:
            r = buscar_data(
                crit_key,
                self.bien.get().strip(),
                filtro_fotos=self.filtro_fotos_mode.get(),
                filtro_estado_inv=self.filtro_estado_inv.get(),
            ) or []
            self._raw_rows_cache = list(r)
            self._recalcular_kpis()

            total_filas = len(self._raw_rows_cache)

            def _insertar_lote(inicio=0):
                if token_actual != self._render_token or not self.winfo_exists():
                    return
                fin = min(inicio + _RENDER_CHUNK_SIZE, total_filas)
                for idx in range(inicio, fin):
                    contact = self._raw_rows_cache[idx]
                    cell = idx + 1
                    # contact: [0:CodInt, 1:ActaAnt, 2:Inv, 3:CodPat, 4:DenBien, 5:Estado, 6:Dimension,
                    #           7:Marca, 8:Modelo, 9:Serie, 10:Color, 11:CtaCont, 12:ValAdq, 13:Obs,
                    #           14:TotalFotos, 15:OficinaInv, 16:OficinaAnt]
                    inv_str = str(contact[2] or "").strip()
                    ofi_inv = str(contact[15] or "").strip() if len(contact) > 15 else ""
                    if inv_str:
                        inv_disp = f"{inv_str} — {ofi_inv}" if ofi_inv else inv_str
                    else:
                        inv_disp = "Pendiente"
                    ant_str = str(contact[1] or "").strip()
                    ofi_ant = str(contact[16] or "").strip() if len(contact) > 16 else ""
                    if ant_str and ofi_ant:
                        ant_disp = f"{ant_str} — {ofi_ant}"
                    else:
                        ant_disp = ant_str or ofi_ant
                    num_fotos = int(contact[14] or 0)
                    fila_tree = [
                        str(cell),
                        contact[0],
                        contact[3],
                        inv_disp,
                        contact[4],
                        contact[7],
                        contact[8],
                        contact[9],
                        contact[10],
                        contact[6],
                        contact[5],
                        str(num_fotos),
                        ant_disp,
                        contact[11],
                        contact[12],
                        contact[13],
                    ]
                    base_tag = "evenrow" if cell % 2 == 0 else "oddrow"
                    inv_tag = "inventariado" if inv_str else "pendiente"
                    self.tree.insert("", tk.END, values=fila_tree, tags=(base_tag, inv_tag))

                if fin < total_filas:
                    self.after(1, _insertar_lote, fin)

            _insertar_lote(0)
        except Exception as e:
            mb.showerror("Error de Búsqueda", f"Ocurrió un error al consultar los datos: {e}", parent=self)

    # -------------------------------------------------------------------------
    # SELECCIÓN Y CARGA EN EL INSPECTOR DERECHO
    # -------------------------------------------------------------------------
    def _on_tree_select_debounced(self, _event=None):
        if self._select_debounce_job is not None:
            try:
                self.after_cancel(self._select_debounce_job)
            except Exception:
                pass
        self._select_debounce_job = self.after(90, self.mostrar_datos_)

    def _on_tree_double_click(self, _event=None):
        self.mostrar_datos_()
        if self.fotos_bien_actual:
            self.abrir_visor_foto_grande()

    def mostrar_datos_(self, *args):
        cur_item = self.tree.focus()
        if not cur_item:
            sel = self.tree.selection()
            cur_item = sel[0] if sel else ""
        if not cur_item:
            return
        vnb = self.tree.item(cur_item).get("values")
        if vnb and len(vnb) > 2:
            cod_sel = str(vnb[1] or vnb[2] or "").strip()
            if cod_sel:
                self.codi.set(cod_sel)
                self.buscar_cod(silencioso=True)

    def _refrescar_sugerencia_ultima_ficha(self):
        try:
            self._ultima_ficha_mem = obtener_ultima_ficha_inventariada() or ""
        except Exception:
            self._ultima_ficha_mem = ""
        if hasattr(self, "btn_usar_ultima"):
            if self._ultima_ficha_mem:
                self.btn_usar_ultima.configure(text=f"Última ({self._ultima_ficha_mem})", state="normal")
            else:
                self.btn_usar_ultima.configure(text="Última", state="disabled")

    def _aplicar_ultima_ficha_a_acta(self):
        self._refrescar_sugerencia_ultima_ficha()
        if self._ultima_ficha_mem:
            self.inve.set(self._ultima_ficha_mem)
            self._actualizar_preview_oficina_ficha()
            self.etrInve.focus_set()

    def _resolver_nombre_oficina_ficha(self, num_ficha: str) -> str:
        nf = str(num_ficha or "").strip()
        if not nf or nf == "0":
            return ""
        try:
            datos = mostrar_d_personal(nf) or []
            if datos:
                u = datos[0]
                ofi = str(u[3] or "").strip() if len(u) > 3 else ""
                area = str(u[2] or "").strip() if len(u) > 2 else ""
                loc = str(u[1] or "").strip() if len(u) > 1 else ""
                return ofi or area or loc
        except Exception:
            pass
        return ""

    def _actualizar_preview_oficina_ficha(self, _event=None):
        if not hasattr(self, "lbl_oficina_ficha"):
            return
        nf = self.inve.get().strip()
        if not nf or nf == "0":
            self.lbl_oficina_ficha.configure(text="Oficina actual: — (vacío = dejar pendiente)", fg="#64748b")
            return
        ofi = self._resolver_nombre_oficina_ficha(nf)
        if ofi:
            self.oficina_inv.set(ofi)
            self.lbl_oficina_ficha.configure(text=f"Oficina ficha {nf}: {ofi}", fg="#0f766e")
        else:
            self.lbl_oficina_ficha.configure(text=f"Ficha {nf}: oficina no registrada en ubicaciones", fg="#b45309")

    def _copiar_codigo_activo(self):
        cod = (self.codp.get() or self.cint.get() or self.codi.get()).strip()
        if not cod:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(cod)
            self.update_idletasks()
            self.btn_copiar_cod.configure(text="Copiado")
            if self._copy_reset_job is not None:
                try:
                    self.after_cancel(self._copy_reset_job)
                except Exception:
                    pass
            self._copy_reset_job = self.after(1600, lambda: self.btn_copiar_cod.configure(text="Copiar código") if self.winfo_exists() else None)
        except Exception:
            pass

    def _mostrar_estado_guardado(self, texto: str, color: str = "#0f766e"):
        if hasattr(self, "lbl_save_status") and self.lbl_save_status.winfo_exists():
            self.lbl_save_status.configure(text=texto, fg=color)
            if self._status_reset_job is not None:
                try:
                    self.after_cancel(self._status_reset_job)
                except Exception:
                    pass
            self._status_reset_job = self.after(
                3500,
                lambda: self.lbl_save_status.configure(text="") if self.winfo_exists() else None,
            )

    def _refrescar_cabecera_inspector(self):
        deno = self.deno.get().strip() or "Seleccione un bien de la lista"
        inv_act = self.inve.get().strip()
        ofi_inv = self.oficina_inv.get().strip()
        if inv_act and not ofi_inv:
            ofi_inv = self._resolver_nombre_oficina_ficha(inv_act)
            self.oficina_inv.set(ofi_inv)
        pat = self.codp.get().strip() or "—"
        cint = self.cint.get().strip() or "—"
        val = f"S/ {self.valo.get().strip()}" if self.valo.get().strip() else "—"
        ubic_ant = self.acta.get().strip() or "—"
        cta = self.ctac.get().strip() or "—"
        fech = self.fech.get().strip()
        doc = self.dadq.get().strip()
        adq_txt = " · ".join([x for x in (fech, doc) if x]) or "—"

        self.lbl_insp_deno.configure(text=deno)
        self.lbl_insp_meta1.configure(text=f"Pat: {pat}   |   Int: {cint}   |   Valor: {val}")
        self.lbl_insp_meta2.configure(text=f"Ubicación anterior: {ubic_ant}")
        self.lbl_insp_meta3.configure(text=f"Cta.: {cta}   |   Adq.: {adq_txt}")

        if inv_act:
            etiq_inv = f"Inventariado · Ficha {inv_act} — {ofi_inv}" if ofi_inv else f"Inventariado · Ficha {inv_act}"
            self.lbl_insp_estado_inv.configure(
                text=etiq_inv,
                bg="#f0fdfa",
                fg="#0f766e",
                highlightbackground="#99f6e4",
            )
            self.btn_asignar_acta.configure(text="Cambiar Ficha")
            self.lbl_oficina_ficha.configure(
                text=f"Oficina ficha {inv_act}: {ofi_inv}" if ofi_inv else f"Ficha {inv_act} asignada",
                fg="#0f766e",
            )
        else:
            self.lbl_insp_estado_inv.configure(
                text="Pendiente de inventariar",
                bg="#fffbeb",
                fg="#b45309",
                highlightbackground="#fde68a",
            )
            self.btn_asignar_acta.configure(text="Inventariar aquí")
            self.lbl_oficina_ficha.configure(
                text="Oficina actual: — (vacío = dejar pendiente)",
                fg="#64748b",
            )

        self.btn_copiar_cod.configure(state="normal" if (self.codp.get().strip() or self.cint.get().strip()) else "disabled")

    def buscar_cod(self, *args, silencioso=False):
        codigo_buscado = self.codi.get().strip()
        if not codigo_buscado:
            if not silencioso:
                mb.showinfo(message="Ingrese o seleccione un código para buscar.", title="Atención", parent=self)
            return

        r = buscar_bien_d(1, codigo_buscado)
        if not r:
            if not silencioso:
                mb.showinfo(message=f"El código '{codigo_buscado}' no existe en la base de datos.", title="Atención", parent=self)
                self.focus_set()
            return

        try:
            datos = [
                "deno", "inve", "acta", "marc", "seri", "mode", "fech", "dadq", "colo", "esta",
                "dime", "obse", "otro", "situ", "codp", "txtNota", "tipo", "valo", "ctac", "cint", "oficina_inv",
            ]
            for i, dato in enumerate(datos):
                valor = str(r[0][i]) if (i < len(r[0]) and r[0][i] is not None) else ""
                if dato == "valo":
                    try:
                        valor = "{:,.2f}".format(float(valor))
                    except (ValueError, TypeError):
                        pass
                    getattr(self, dato).set(valor)
                elif dato == "txtNota":
                    self.txtNota.delete("1.0", "end")
                    self.txtNota.insert("1.0", valor)
                else:
                    getattr(self, dato).set(valor)

            self._refrescar_cabecera_inspector()
            self._cargar_fotos_del_bien_actual()
        except Exception as e:
            if not silencioso:
                mb.showerror(message=f"Error procesando los datos del bien: {e}", title="Error", parent=self)
                self.focus_set()

    # -------------------------------------------------------------------------
    # PANEL DE FOTOGRAFÍAS (VISTA PREVIA, AGREGAR, ELIMINAR, VISOR GRANDE)
    # -------------------------------------------------------------------------
    def _cargar_fotos_del_bien_actual(self):
        codigo = (self.cint.get() or self.codi.get()).strip()
        if not codigo:
            self.fotos_bien_actual = []
            self.foto_idx_actual = 0
            self._actualizar_ui_panel_fotos()
            return
        self.fotos_bien_actual = obtener_fotos_bien(codigo)
        self.foto_idx_actual = 0
        self._actualizar_ui_panel_fotos()

    def _actualizar_ui_panel_fotos(self):
        total = len(self.fotos_bien_actual)
        self._tk_preview_img = None
        self._current_preview_path = None

        try:
            self.nb_insp.tab(1, text=f"  Fotografías ({total})  ")
        except Exception:
            pass

        if total == 0:
            self.lbl_foto_badge.configure(text="0 fotos (Sin foto)", bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK)
            self.lbl_foto_pag.configure(text="0 / 0")
            self.btn_foto_prev.configure(state="disabled")
            self.btn_foto_next.configure(state="disabled")
            self.btn_foto_zoom.configure(state="disabled")
            self.btn_del_foto.configure(state="disabled")
            self.lbl_photo_preview.configure(
                image="",
                text="Este bien no tiene fotografías\n\nPulse 'Agregar Foto' para adjuntar una imagen",
                fg="#cbd5e1",
            )
            return

        self.foto_idx_actual = max(0, min(self.foto_idx_actual, total - 1))
        foto = self.fotos_bien_actual[self.foto_idx_actual]
        sinc_txt = "Sincronizada" if foto.get("sincronizado") == 1 else "Pendiente local"
        self.lbl_foto_badge.configure(
            text=f"{total} {'foto' if total == 1 else 'fotos'} · {sinc_txt}",
            bg="#f0fdfa",
            fg="#0f766e",
        )
        self.lbl_foto_pag.configure(text=f"{self.foto_idx_actual + 1} / {total}")
        self.btn_foto_prev.configure(state="normal" if self.foto_idx_actual > 0 else "disabled")
        self.btn_foto_next.configure(state="normal" if self.foto_idx_actual < total - 1 else "disabled")
        self.btn_foto_zoom.configure(state="normal")
        self.btn_del_foto.configure(state="normal")

        ruta = foto.get("ruta_foto", "")
        local_path = self._resolver_ruta_local(ruta)
        if local_path and os.path.exists(local_path):
            self._render_miniatura_local(local_path)
        elif ruta:
            self.lbl_photo_preview.configure(image="", text="Descargando foto\ndesde el servidor...", fg="#38bdf8")
            threading.Thread(
                target=self._hilo_descargar_foto,
                args=(ruta, foto.get("id")),
                daemon=True,
            ).start()
        else:
            self.lbl_photo_preview.configure(image="", text="Ruta de foto vacía", fg="#94a3b8")

    def _resolver_ruta_local(self, ruta):
        if not ruta:
            return None
        ruta_clean = str(ruta).replace("\\", "/")
        if os.path.isabs(ruta) and os.path.exists(ruta):
            return ruta
        nombre = os.path.basename(ruta_clean)
        for c in (
            os.path.join(self.photos_dir, nombre),
            os.path.join(self.photos_dir, ruta_clean),
            os.path.join(self.photos_dir, f"code_{nombre}"),
        ):
            if os.path.exists(c):
                return c
        return None

    def _render_miniatura_local(self, path_img):
        self._current_preview_path = path_img
        try:
            with Image.open(path_img) as img:
                img_copy = img.copy()
                img_copy.thumbnail((360, 215), Image.Resampling.LANCZOS)
                self._tk_preview_img = ImageTk.PhotoImage(img_copy)
                self.lbl_photo_preview.configure(image=self._tk_preview_img, text="")
        except Exception as e:
            self.lbl_photo_preview.configure(image="", text=f"Error al leer imagen:\n{e}", fg="#f87171")

    def _hilo_descargar_foto(self, ruta_remota, foto_id):
        try:
            url = self.api_client.get_photo_url(ruta_remota)
            if not url:
                return
            nombre_archivo = os.path.basename(str(ruta_remota).replace("\\", "/"))
            destino = os.path.join(self.photos_dir, nombre_archivo)
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AcontarSoft/1.0"},
            )
            with urllib.request.urlopen(req, timeout=20) as response, open(destino, "wb") as out_file:
                out_file.write(response.read())

            if os.path.exists(destino) and os.path.getsize(destino) > 0:
                def _apply():
                    if not self.winfo_exists():
                        return
                    if (
                        self.fotos_bien_actual
                        and self.foto_idx_actual < len(self.fotos_bien_actual)
                        and self.fotos_bien_actual[self.foto_idx_actual].get("id") == foto_id
                    ):
                        self._render_miniatura_local(destino)
                self.after(0, _apply)
            else:
                self.after(0, lambda: self.lbl_photo_preview.configure(image="", text="Foto no disponible", fg="#94a3b8"))
        except Exception:
            if self.winfo_exists():
                self.after(
                    0,
                    lambda: self.lbl_photo_preview.configure(
                        image="", text="Foto en servidor\n(Sin conexión local)", fg="#fbbf24"
                    ),
                )

    def _foto_anterior(self):
        if self.foto_idx_actual > 0:
            self.foto_idx_actual -= 1
            self._actualizar_ui_panel_fotos()

    def _foto_siguiente(self):
        if self.foto_idx_actual < len(self.fotos_bien_actual) - 1:
            self.foto_idx_actual += 1
            self._actualizar_ui_panel_fotos()

    def accion_agregar_foto(self):
        codigo = (self.cint.get() or self.codi.get()).strip()
        if not codigo:
            mb.showinfo("Seleccione un bien", "Primero seleccione un bien en la lista para adjuntar fotografías.", parent=self)
            return

        archivos = filedialog.askopenfilenames(
            title=f"Agregar Fotografía(s) al Bien {codigo}",
            filetypes=[("Imágenes", "*.jpg;*.jpeg;*.png;*.webp;*.bmp"), ("Todos los archivos", "*.*")],
            parent=self,
        )
        if not archivos:
            return

        agregadas = 0
        errores = []
        for arc in archivos:
            try:
                agregar_foto_bien(codigo, arc, photos_dir=self.photos_dir)
                agregadas += 1
            except Exception as e:
                errores.append(f"{os.path.basename(arc)}: {e}")

        self._cargar_fotos_del_bien_actual()
        if self.fotos_bien_actual:
            self.foto_idx_actual = 0
            self._actualizar_ui_panel_fotos()
        self._actualizar_contador_fila_tree(codigo, len(self.fotos_bien_actual))

        if errores:
            mb.showwarning(
                "Resultado parcial",
                f"Se agregaron {agregadas} foto(s).\nErrores:\n" + "\n".join(errores),
                parent=self,
            )

    def accion_eliminar_foto(self):
        if not self.fotos_bien_actual or self.foto_idx_actual >= len(self.fotos_bien_actual):
            return

        foto = self.fotos_bien_actual[self.foto_idx_actual]
        codigo = (self.cint.get() or self.codi.get()).strip()
        nombre_foto = os.path.basename(foto.get("ruta_foto", "")) or f"ID #{foto.get('id')}"

        if not mb.askyesno(
            "Confirmar eliminación",
            f"¿Está seguro de eliminar la fotografía '{nombre_foto}' del bien '{codigo}'?",
            parent=self,
        ):
            return

        if eliminar_foto_bien(foto["id"]):
            self._cargar_fotos_del_bien_actual()
            self._actualizar_contador_fila_tree(codigo, len(self.fotos_bien_actual))
        else:
            mb.showerror("Error", "No se pudo eliminar la fotografía seleccionada.", parent=self)

    def _actualizar_contador_fila_tree(self, codigo_int, nuevo_total_fotos):
        cod_str = str(codigo_int).strip()
        modo = self.filtro_fotos_mode.get()
        if (modo == "SIN_FOTOS" and nuevo_total_fotos > 0) or (modo == "CON_FOTOS" and nuevo_total_fotos == 0):
            self.buscar()
            return

        for idx, r in enumerate(self._raw_rows_cache):
            if str(r[0]).strip() == cod_str or str(r[3]).strip() == cod_str:
                r_list = list(r)
                r_list[14] = nuevo_total_fotos
                self._raw_rows_cache[idx] = tuple(r_list)

        for item_id in self.tree.get_children():
            vals = list(self.tree.item(item_id, "values"))
            if len(vals) >= 12 and (str(vals[1]).strip() == cod_str or str(vals[2]).strip() == cod_str):
                vals[11] = str(nuevo_total_fotos)
                self.tree.item(item_id, values=vals)
                break

        self._recalcular_kpis()

    def abrir_visor_foto_grande(self):
        if not self.fotos_bien_actual:
            if (self.cint.get() or self.codi.get()).strip():
                self.accion_agregar_foto()
            return

        visor = tk.Toplevel(self)
        codigo = (self.cint.get() or self.codi.get()).strip()
        denom = self.deno.get().strip()
        visor.title(f"Visor Fotográfico — Bien [{codigo}] {denom}")
        visor.geometry("920x680")
        visor.minsize(720, 500)
        visor.configure(bg="#0f172a")
        visor.transient(self)

        top_f = tk.Frame(visor, bg="#1e293b", padx=14, pady=10)
        top_f.pack(fill="x")

        lbl_info = tk.Label(top_f, text="", bg="#1e293b", fg="#f8fafc", font=("Segoe UI", 10, "bold"), anchor="w")
        lbl_info.pack(side="left", fill="x", expand=True)

        lbl_meta = tk.Label(top_f, text="", bg="#1e293b", fg="#94a3b8", font=("Segoe UI", 9, "bold"))
        lbl_meta.pack(side="right")

        canvas_f = tk.Frame(visor, bg="#0f172a")
        canvas_f.pack(fill="both", expand=True, padx=12, pady=8)

        lbl_big = tk.Label(canvas_f, bg="#0f172a", fg="#cbd5e1", font=("Segoe UI", 10))
        lbl_big.pack(fill="both", expand=True)

        bot_f = tk.Frame(visor, bg="#1e293b", padx=14, pady=10)
        bot_f.pack(fill="x")

        btn_v_prev = ttk.Button(bot_f, text="Anterior")
        btn_v_prev.pack(side="left", padx=(0, 6))

        lbl_v_pag = tk.Label(bot_f, text="1 / 1", bg="#1e293b", fg="#f8fafc", font=("Segoe UI", 9, "bold"))
        lbl_v_pag.pack(side="left", padx=8)

        btn_v_next = ttk.Button(bot_f, text="Siguiente")
        btn_v_next.pack(side="left", padx=(6, 16))

        def _refrescar_visor():
            if not self.fotos_bien_actual:
                visor.destroy()
                return
            total = len(self.fotos_bien_actual)
            self.foto_idx_actual = max(0, min(self.foto_idx_actual, total - 1))
            foto = self.fotos_bien_actual[self.foto_idx_actual]
            ruta = foto.get("ruta_foto", "")
            sinc = "Sincronizado" if foto.get("sincronizado") == 1 else "Local (Pendiente)"
            lbl_info.configure(text=f"[{codigo}] {denom}  —  {os.path.basename(ruta)}")
            lbl_meta.configure(text=f"Fecha: {foto.get('fecha') or '—'}  |  {sinc}")
            lbl_v_pag.configure(text=f"Foto {self.foto_idx_actual + 1} de {total}")
            btn_v_prev.configure(state="normal" if self.foto_idx_actual > 0 else "disabled")
            btn_v_next.configure(state="normal" if self.foto_idx_actual < total - 1 else "disabled")

            local_p = self._resolver_ruta_local(ruta)
            if local_p and os.path.exists(local_p):
                try:
                    visor.update_idletasks()
                    w = max(480, canvas_f.winfo_width() - 24)
                    h = max(360, canvas_f.winfo_height() - 24)
                    with Image.open(local_p) as im:
                        im_c = im.copy()
                        im_c.thumbnail((w, h), Image.Resampling.LANCZOS)
                        visor._big_tk = ImageTk.PhotoImage(im_c)
                        lbl_big.configure(image=visor._big_tk, text="")
                except Exception as ex:
                    lbl_big.configure(image="", text=f"No se pudo renderizar la imagen:\n{ex}")
            else:
                lbl_big.configure(image="", text="Descargando imagen del servidor...")

        def _ir_ant():
            self._foto_anterior()
            _refrescar_visor()

        def _ir_sig():
            self._foto_siguiente()
            _refrescar_visor()

        def _agregar_desde_visor():
            self.accion_agregar_foto()
            if visor.winfo_exists():
                _refrescar_visor()

        def _eliminar_desde_visor():
            self.accion_eliminar_foto()
            if visor.winfo_exists():
                _refrescar_visor()

        btn_v_prev.configure(command=_ir_ant)
        btn_v_next.configure(command=_ir_sig)

        ttk.Button(bot_f, text="Eliminar Foto", command=_eliminar_desde_visor).pack(side="right", padx=(6, 0))
        ttk.Button(bot_f, text="Agregar Foto", command=_agregar_desde_visor).pack(side="right", padx=6)

        visor.bind("<Configure>", lambda _e: visor.after_idle(_refrescar_visor))
        visor.after(50, _refrescar_visor)

    # -------------------------------------------------------------------------
    # EDICIÓN DE DATOS TÉCNICOS, ASIGNACIÓN / INVENTARIO EN ACTA Y EXCEL
    # -------------------------------------------------------------------------
    def actualizar_det(self):
        codigo = (self.cint.get() or self.codi.get()).strip()
        if not codigo:
            mb.showinfo(message="Seleccione un bien de la lista antes de guardar cambios.", title="Atención", parent=self)
            return

        self.data = [
            self.marc.get(), self.mode.get(), self.colo.get(), self.seri.get(),
            self.esta.get(), self.dime.get(), self.obse.get(), self.otro.get(),
            self.situ.get(), self.fech.get(), self.dadq.get(), self.txtNota.get("1.0", "end-1c"),
            self.tipo.get(),
        ]
        self.data_c = [
            self.marc.get(), self.mode.get(), self.colo.get(), self.seri.get(),
            self.esta.get(), self.dime.get(), self.tipo.get(),
        ]

        try:
            self.validar_datos()
            actualizar_detalles(codigo, self.data)
            self.buscar_cod(silencioso=True)
            self._refrescar_fila_editada_en_tree(codigo)
            self._mostrar_estado_guardado("Cambios guardados y encolados")
        except Exception as e:
            mb.showerror(message=f"Error al actualizar el bien: {e}", title="Error", parent=self)
            self.focus_set()

    def _refrescar_fila_editada_en_tree(self, codigo_str: str):
        """Refresca en vivo los datos editados en la fila seleccionada del Treeview sin perder el scroll."""
        for item_id in self.tree.get_children():
            vals = list(self.tree.item(item_id, "values"))
            if len(vals) >= 16 and (str(vals[1]).strip() == codigo_str or str(vals[2]).strip() == codigo_str):
                vals[5] = self.marc.get().strip()
                vals[6] = self.mode.get().strip()
                vals[7] = self.seri.get().strip()
                vals[8] = self.colo.get().strip()
                vals[9] = self.dime.get().strip()
                vals[10] = self.esta.get().strip()
                vals[15] = self.obse.get().strip()
                self.tree.item(item_id, values=vals)
                break

    def actualizar_cod(self):
        codigo = (self.cint.get() or self.codi.get()).strip()
        if not codigo:
            mb.showinfo(message="Seleccione un bien de la lista primero.", title="Atención", parent=self)
            self.focus_set()
            return

        j = self.inve.get().strip()
        if not j or j == "0":
            confirmar = mb.askyesno(
                title="Des-inventariar Bien",
                message=(
                    f"El campo 'Acta Inv.' está vacío.\n\n"
                    f"¿Desea quitar el bien '{codigo}' del inventario actual (dejarlo pendiente)?"
                ),
                parent=self,
            )
            if not confirmar:
                self.focus_set()
                return
            try:
                actualizar_registro(codigo, ["", "", "", ""])
                self.buscar()
                self.buscar_cod(silencioso=True)
                self._mostrar_estado_guardado("Bien liberado (pendiente)", color="#b45309")
            except Exception as e:
                mb.showerror(message=f"Ocurrió un error al des-inventariar: {e}", title="Error", parent=self)
            return

        try:
            f_inv = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            actualizar_registro(codigo, [j, f_inv, self.user or "", self.team or ""])
            self._refrescar_sugerencia_ultima_ficha()
            self.buscar()
            self.buscar_cod(silencioso=True)
            self._mostrar_estado_guardado(f"Inventariado en Acta {j}")
        except Exception as e:
            mb.showerror(message=f"Ocurrió un error al inventariar el bien: {e}", title="Error", parent=self)

    def exportar(self):
        self.lista = [
            "Item", "Cód. Interno", "Cód. Patrimonial", "Ficha / Ubic. Actual", "Denominación",
            "Marca", "Modelo", "Serie", "Color", "Dimensión", "Estado",
            "Fotos", "Ubicación Anterior", "Cuenta Contable", "Valor Adq.", "Observación",
        ]
        datos = []
        for idx, contact in enumerate(self._raw_rows_cache, 1):
            inv_str = str(contact[2] or "").strip()
            ofi_inv = str(contact[15] or "").strip() if len(contact) > 15 else ""
            inv_disp = (f"{inv_str} — {ofi_inv}" if ofi_inv else inv_str) if inv_str else "Pendiente"
            ant_str = str(contact[1] or "").strip()
            ofi_ant = str(contact[16] or "").strip() if len(contact) > 16 else ""
            ant_disp = f"{ant_str} — {ofi_ant}" if (ant_str and ofi_ant) else (ant_str or ofi_ant)
            datos.append([
                str(idx),
                contact[0],
                contact[3],
                inv_disp,
                contact[4],
                contact[7],
                contact[8],
                contact[9],
                contact[10],
                contact[6],
                contact[5],
                str(int(contact[14] or 0)),
                ant_disp,
                contact[11],
                contact[12],
                contact[13],
            ])

        if not datos:
            mb.showwarning("Sin datos", "No hay registros disponibles para exportar.", parent=self)
            return

        try:
            exportar_excel("Buscar_Bienes", self.lista, datos, parent=self)
            self.focus_set()
        except Exception as e:
            mb.showerror("Error al Exportar", f"No se pudo exportar a Excel: {e}", parent=self)
            self.focus_set()

    def validar_datos(self):
        try:
            codigo = (self.cint.get() or self.codi.get()).strip()
            r = buscar_bien_d(2, codigo)
            if r and len(r) > 0:
                r_lista = list(r[0])
                if self.data_c != r_lista:
                    insertar = cambio_detalles(codigo)
                    try:
                        insertar_tabla2(insertar)
                    except Exception as e:
                        print(f"Registro en tabla de cambios duplicado o ignorado: {e}")
        except Exception as ex:
            print(f"Error en validar_datos: {ex}")
