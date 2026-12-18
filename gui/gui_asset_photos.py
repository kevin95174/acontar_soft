import math
import os
import re
import shutil
import sqlite3
import threading
import tkinter as tk
from collections import OrderedDict
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox as mb, ttk
from PIL import Image, ImageOps, ImageTk

from utils.api_client import ApiManagerAcontarSacClient
from utils.brand_theme import (
    BRAND_RED,
    BRAND_RED_BORDER,
    BRAND_RED_DARK,
    BRAND_RED_SELECT,
    BRAND_RED_SOFT,
    BRAND_SLATE_BTN,
    agregar_acento_izquierdo,
    aplicar_estilos_opcion4,
    envolver_ttk_con_foco,
)
from utils.config_helper import get_config
from utils.helpers import resource_path
from utils.photo_downloader import PhotoBulkDownloader, build_download_plan
from reportes.ficha_fotografica import (
    GROUP_BY_OPTIONS,
    IMAGE_FIT_OPTIONS,
    INDEX_MODE_OPTIONS,
    PAGE_ORIENTATION_OPTIONS,
    PHOTO_ORDER_OPTIONS,
    PHOTO_REPORT_FORMATS,
    QR_PLACEMENT_OPTIONS,
    SORT_ASSETS_OPTIONS,
    TEXT_DENSITY_OPTIONS,
    PhotoReportOptions,
    generate_photo_sheets_pdf,
)


class Window_asset_photos(tk.Toplevel):
    """
    Ventana rediseñada para gestionar y visualizar fotografías de activos (`asset_photos`):
    - Panel lateral de filtros plegable (Opción 2): búsqueda en vivo (debounce),
      Sede/Oficina en cascada, Responsable, Conservación, Sincronización, Origen
      (Local vs Remoto), Rango de Fechas, Solo bienes con varias fotos y Ordenamiento.
    - Doble modo de visualización (Opción 3): Tabla paginada ordenable ⇄ Galería
      de miniaturas con carga asíncrona en segundo plano.
    - Visor potenciado con zoom, paneo, rotación temporal y Tira de Miniaturas
      (Filmstrip) de todas las fotos del mismo bien.
    - Identidad visual corporativa AcontarSoft (`brand_theme.py`).
    """

    PAGE_SIZE_OPTIONS = [24, 48, 96, 180]
    SEARCH_SCOPES = [
        "Cód. Int / Patrimonial (Estricto)",
        "Cód. Interno (Estricto)",
        "Cód. Patrimonial (Estricto)",
        "Denominación (Contiene)",
        "Marca / Modelo / Serie",
        "Archivo / Ruta",
        "ID Asset",
        "Todo (Flexible)",
    ]
    DATE_PRESETS = [
        "Todas las fechas",
        "Hoy",
        "Últimos 7 días",
        "Últimos 30 días",
        "Este año",
        "Rango manual",
    ]
    SORT_OPTIONS = [
        ("Más recientes (ID ↓)", "ap.id DESC"),
        ("Más antiguas (ID ↑)", "ap.id ASC"),
        ("Cód. Interno (A–Z)", "CAST(COALESCE(ap.codigo_interno, ast.codigo_interno, '0') AS INTEGER) ASC, ap.id DESC"),
        ("Denominación (A–Z)", "COALESCE(ast.denominacion, '') ASC, ap.id DESC"),
        ("Fecha (Recientes ↓)", "COALESCE(ap.fecha, '') DESC, ap.id DESC"),
    ]

    def __init__(self, root=None):
        super().__init__(root)
        self.root = root
        self.title("Gestión de Fotografías de Activos — AcontarSoft")

        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        target_w = min(1360, max(980, sw - 40))
        target_h = min(800, max(600, sh - 70))
        self.geometry(f"{target_w}x{target_h}+{(sw - target_w) // 2}+{max(0, (sh - target_h) // 2)}")
        self.minsize(min(960, sw - 20), min(560, sh - 50))
        self.configure(bg="#f8fafc")

        self._cargar_icono()
        self._configurar_estilos()

        # Rutas de base de datos y fotos
        base_dir = os.path.dirname(os.path.abspath(__file__))
        from utils.project_manager import ProjectManager

        self.db_path = getattr(self.root, "db_path", None) or ProjectManager.get_active_db_path()
        self.photos_dir = os.path.join(base_dir, "..", "photos")
        os.makedirs(self.photos_dir, exist_ok=True)

        active_proj = ProjectManager.get_active_project()
        db_file_name = os.path.basename(self.db_path)
        self.project_badge_text = f"{active_proj.get('name', 'Proyecto')} ({db_file_name})"
        self.title(f"Gestión de Fotografías — [{active_proj.get('name', 'Proyecto')}] ({db_file_name})")

        self.api_client = getattr(self.root, "api_client", None) or ApiManagerAcontarSacClient()

        # Capacidades reales de la BD activa (tolerante a esquemas antiguos y nuevos)
        self._tables = set()
        self._assets_cols = set()
        self._inv_cols = set()
        self._detectar_esquema()
        self._asegurar_indices()

        # Estado de paginación, vistas y cachés
        self.page_current = 1
        self.page_size = 48
        self.total_records = 0
        self.total_pages = 1
        self._current_page_data = []
        self._local_files_set = set()
        self._refrescar_indice_local()

        self._thumb_cache = OrderedDict()  # path -> PIL.Image (thumbnail)
        self._gallery_tk_refs = []
        self._filmstrip_tk_refs = []
        self._gallery_cards = {}  # photo_id -> Frame
        self._gallery_gen_id = 0

        # Variables de Filtros y Vista
        self.search_mode = tk.StringVar(value="simple")  # "simple" | "advanced"
        self.view_mode = tk.StringVar(value="table")     # "table" | "gallery"
        self.search_var = tk.StringVar(value="")
        self.search_field_var = tk.StringVar(value=self.SEARCH_SCOPES[0])
        self.filter_sync_var = tk.StringVar(value="Todos")  # Todos | Sincronizados (1) | Pendientes (0)
        self.filter_origin_var = tk.StringVar(value="Todos")  # Todos | Local | Servidor
        self.filter_local_sede_var = tk.StringVar(value="Todas las sedes")
        self.filter_area_var = tk.StringVar(value="Todas las áreas")
        self.filter_oficina_var = tk.StringVar(value="Todas las oficinas")
        self.filter_responsable_var = tk.StringVar(value="Todos los responsables")
        self.filter_estado_var = tk.StringVar(value="Todos")
        self.filter_date_preset_var = tk.StringVar(value="Todas las fechas")
        self.filter_date_from_var = tk.StringVar(value="")
        self.filter_date_to_var = tk.StringVar(value="")
        self.filter_multi_only_var = tk.BooleanVar(value=False)
        self.sort_var = tk.StringVar(value=self.SORT_OPTIONS[0][0])

        self.page_size_var = tk.IntVar(value=48)
        self.page_input_var = tk.StringVar(value="1")

        # Mapas auxiliares en memoria para filtros instantáneos sin JOIN lento
        self._loc_rows = []  # lista de (cod, sede, area, oficina)
        self._sede_to_oficinas = {}
        self._sede_to_codes = {}
        self._area_to_codes = {}
        self._oficina_label_to_codes = {}
        self._loc_code_to_ofi = {}
        self._resp_label_to_code = {}
        self._pers_code_to_name = {}
        self._sort_label_to_sql = {lbl: sql for lbl, sql in self.SORT_OPTIONS}

        # Estado del visor y paneles
        self.current_selected_photo = None
        self._current_tk_img = None
        self._current_image_path = None
        self._viewer_zoom = 1.0  # None/0 = ajustar automático; >0 = zoom manual
        self._viewer_fit_mode = True
        self._viewer_rot = 0
        self._resize_job = None
        self._search_job = None
        self._sidebar_visible = True
        self._adv_filters_open = False
        self._lista_oculta = False
        self._updating_filters = False

        self._cargar_catalogos_filtros()
        self._build_ui()
        self.cargar_pagina(1)

        # Atajos de teclado útiles
        self.bind("<Control-f>", lambda _e: self._enfocar_buscador())
        self.bind("<Control-F>", lambda _e: self._enfocar_buscador())

    # -------------------------------------------------------------------------
    # CONFIGURACIÓN DE VENTANA, ESTILOS Y ESQUEMA BD
    # -------------------------------------------------------------------------
    def _cargar_icono(self):
        try:
            self.iconbitmap(resource_path("img/favicon.ico"))
            return
        except Exception:
            pass
        icon_path = os.path.join(os.path.dirname(__file__), "..", "img", "favicon.ico")
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

    def _configurar_estilos(self):
        # Conservar el tema nativo de la aplicación principal (sin cambiar theme_use global)
        style = ttk.Style(self)

        style.configure(
            "Photos.TLabelframe",
            background="#ffffff",
            relief="solid",
            borderwidth=1,
            bordercolor="#e2e8f0",
        )
        style.configure(
            "Photos.TLabelframe.Label",
            background="#ffffff",
            foreground="#1e293b",
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "Photos.Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#0f172a",
            font=("Segoe UI", 9),
            rowheight=26,
        )
        style.configure(
            "Photos.Treeview.Heading",
            background="#f1f5f9",
            foreground="#334155",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padding=(6, 6),
        )
        style.map(
            "Photos.Treeview",
            background=[("selected", BRAND_RED_SELECT)],
            foreground=[("selected", "#0f172a")],
        )

    def _detectar_esquema(self):
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            self._tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "assets" in self._tables:
                self._assets_cols = {r[1] for r in cur.execute("PRAGMA table_info(assets)")}
            if "inventory_records" in self._tables:
                self._inv_cols = {r[1] for r in cur.execute("PRAGMA table_info(inventory_records)")}
            conn.close()
        except Exception:
            self._tables = set()
            self._assets_cols = set()
            self._inv_cols = set()

    def _asegurar_indices(self):
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            if "asset_photos" in self._tables:
                cur.execute("CREATE INDEX IF NOT EXISTS idx_asset_photos_asset_id ON asset_photos(asset_id);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_asset_photos_cod_int ON asset_photos(codigo_interno);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_asset_photos_sync ON asset_photos(sincronizado);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_asset_photos_fecha ON asset_photos(fecha);")
            if "assets" in self._tables:
                cur.execute("CREATE INDEX IF NOT EXISTS idx_assets_id ON assets(id);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_assets_cod_int ON assets(codigo_interno);")
                if "codigo_ubicacion_final" in self._assets_cols:
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_assets_ubi_fin ON assets(codigo_ubicacion_final);")
                if "codigo_personal" in self._assets_cols:
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_assets_pers ON assets(codigo_personal);")
            conn.commit()
            conn.close()
        except Exception:
            pass

    def _refrescar_indice_local(self):
        """Escanea la carpeta local `photos/` una sola vez para saber en O(1) qué fotos están en disco."""
        found = set()
        try:
            for root_d, _dirs, files in os.walk(self.photos_dir):
                for fn in files:
                    if fn.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp")):
                        found.add(fn.lower())
        except Exception:
            pass
        self._local_files_set = found

    def _esta_en_disco_rapido(self, ruta):
        if not ruta:
            return False
        s = str(ruta).replace("\\", "/")
        base = os.path.basename(s).lower()
        if base in self._local_files_set or f"code_{base}" in self._local_files_set:
            return True
        if os.path.isabs(ruta) and os.path.exists(ruta):
            return True
        return False

    def _cargar_catalogos_filtros(self):
        """Carga Sedes, Áreas, Oficinas, Responsables y Estados en memoria (<5 ms) para filtros instantáneos."""
        self._loc_rows = []
        self._sede_to_oficinas = {}
        self._sede_to_codes = {}
        self._area_to_codes = {}
        self._oficina_label_to_codes = {}
        self._loc_code_to_ofi = {}
        self._resp_label_to_code = {}
        self._pers_code_to_name = {}
        self._estados_disponibles = ["Todos"]

        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()

            if "locations" in self._tables:
                rows = cur.execute("""
                    SELECT codigo_ubicacion, COALESCE(local, ''), COALESCE(area, ''), COALESCE(oficina, '')
                    FROM locations
                    WHERE deleted_at IS NULL
                    ORDER BY local, area, oficina
                """).fetchall()
                for cod, loc, area, ofi in rows:
                    cod_s = str(cod or "").strip()
                    sede = str(loc or "").strip() or "Sin sede"
                    area_s = str(area or "").strip() or "Sin área"
                    ofi_s = str(ofi or "").strip() or area_s
                    if cod_s:
                        self._loc_rows.append((cod_s, sede, area_s, ofi_s))
                        self._sede_to_oficinas.setdefault(sede, set()).add(ofi_s)
                        self._sede_to_codes.setdefault(sede, set()).add(cod_s)
                        self._area_to_codes.setdefault((sede, area_s), set()).add(cod_s)
                        self._oficina_label_to_codes.setdefault(ofi_s, set()).add(cod_s)
                        self._loc_code_to_ofi[cod_s] = f"{ofi_s} ({sede})" if sede != "Sin sede" else ofi_s

            if "personnel" in self._tables:
                rows = cur.execute("""
                    SELECT codigo_personal, COALESCE(apellidos, ''), COALESCE(apellido_mat, ''), COALESCE(nombres, '')
                    FROM personnel
                    WHERE deleted_at IS NULL
                    ORDER BY apellidos, apellido_mat, nombres
                """).fetchall()
                for cod, ap1, ap2, nom in rows:
                    cod_s = str(cod or "").strip().lstrip("'")
                    full = " ".join(p.strip() for p in (ap1, ap2, nom) if p and p.strip())
                    if full and cod_s:
                        lbl = f"{full} ({cod_s})"
                        self._resp_label_to_code[lbl] = cod_s
                        self._pers_code_to_name[cod_s] = full
                        cod_noz = cod_s.lstrip("0")
                        if cod_noz:
                            self._pers_code_to_name[cod_noz] = full

            ests_set = set()
            if "inventory_records" in self._tables and "estado_conservacion" in self._inv_cols:
                for (val,) in cur.execute("SELECT DISTINCT TRIM(estado_conservacion) FROM inventory_records WHERE estado_conservacion IS NOT NULL AND TRIM(estado_conservacion) != ''"):
                    if val:
                        ests_set.add(val)
            if "assets" in self._tables and "estado_conservacion" in self._assets_cols:
                for (val,) in cur.execute("SELECT DISTINCT TRIM(estado_conservacion) FROM assets WHERE estado_conservacion IS NOT NULL AND TRIM(estado_conservacion) != ''"):
                    if val:
                        ests_set.add(val)
            self._estados_disponibles = ["Todos"] + sorted(ests_set)

            conn.close()
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # CONSTRUCCIÓN DE INTERFAZ (OPCIONES 2 + 3 + BRAND THEME)
    # -------------------------------------------------------------------------
    def _build_ui(self):
        # 1. Barra Superior Corporativa Limpia (Header + Conmutador Vista + KPIs + Acciones)
        header = tk.Frame(self, bg="#ffffff", bd=0, highlightthickness=1, highlightbackground="#e2e8f0")
        header.pack(fill="x", padx=10, pady=(10, 6))

        inner_hdr = tk.Frame(header, bg="#ffffff")
        inner_hdr.pack(fill="x", padx=10, pady=7)

        # Botón plegar/desplegar panel lateral de filtros
        self.btn_toggle_sidebar = tk.Button(
            inner_hdr,
            text="☰ Filtros",
            bg=BRAND_SLATE_BTN,
            fg="#ffffff",
            activebackground="#0f172a",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
            command=self.toggle_sidebar,
        )
        self.btn_toggle_sidebar.pack(side="left", padx=(0, 10))

        agregar_acento_izquierdo(inner_hdr, ancho=3, padx=(0, 8), pady=1)

        title_box = tk.Frame(inner_hdr, bg="#ffffff")
        title_box.pack(side="left", padx=(0, 14))
        tk.Label(
            title_box,
            text="Catálogo Fotográfico de Activos",
            bg="#ffffff",
            fg="#0f172a",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text=self.project_badge_text,
            bg="#ffffff",
            fg="#64748b",
            font=("Segoe UI", 8),
        ).pack(anchor="w")

        # Conmutador de Modo de Búsqueda: Simple (Tabla) ⇄ Avanzado (Galería / Tabla)
        view_box = tk.Frame(inner_hdr, bg="#f1f5f9", bd=1, relief="solid", padx=2, pady=2)
        view_box.pack(side="left", padx=(4, 6))

        self.btn_mode_simple = tk.Button(
            view_box,
            text="🔎 Simple (Tabla)",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=9,
            pady=3,
            cursor="hand2",
            command=lambda: self._cambiar_modo_busqueda("simple"),
        )
        self.btn_mode_simple.pack(side="left", padx=1)

        self.btn_mode_advanced = tk.Button(
            view_box,
            text="⚙️ Avanzado",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=9,
            pady=3,
            cursor="hand2",
            command=lambda: self._cambiar_modo_busqueda("advanced"),
        )
        self.btn_mode_advanced.pack(side="left", padx=1)

        # Sub-conmutador exclusivo de Modo Avanzado: 🖼️ Galería ⇄ 📋 Tabla
        self.adv_view_box = tk.Frame(inner_hdr, bg=BRAND_RED_SOFT, bd=1, relief="solid", padx=2, pady=2)

        self.btn_view_gallery = tk.Button(
            self.adv_view_box,
            text="🖼️ Galería",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=8,
            pady=3,
            cursor="hand2",
            command=lambda: self._cambiar_modo_vista("gallery"),
        )
        self.btn_view_gallery.pack(side="left", padx=1)

        self.btn_view_table = tk.Button(
            self.adv_view_box,
            text="📋 Tabla",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=8,
            pady=3,
            cursor="hand2",
            command=lambda: self._cambiar_modo_vista("table"),
        )
        self.btn_view_table.pack(side="left", padx=1)

        # Acciones principales a la derecha (sobrias, sin saturar)
        act_box = tk.Frame(inner_hdr, bg="#ffffff")
        act_box.pack(side="right")

        ttk.Button(act_box, text="🔄 Refrescar", command=self.refrescar_todo).pack(side="right", padx=2)
        ttk.Button(act_box, text="📂 Escanear Carpeta", command=self.escanear_carpeta_local).pack(side="right", padx=2)
        ttk.Button(act_box, text="➕ Asociar Foto", command=self.dialogo_asociar_foto).pack(side="right", padx=2)
        tk.Button(
            act_box,
            text="📄 Fichas / Catálogo PDF",
            bg=BRAND_RED,
            fg="#ffffff",
            activebackground=BRAND_RED_DARK,
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
            command=lambda: self.dialogo_generar_fichas_pdf(default_scope="auto"),
        ).pack(side="right", padx=(2, 4))
        tk.Button(
            act_box,
            text="⬇️ Descargar Fotos",
            bg=BRAND_SLATE_BTN,
            fg="#ffffff",
            activebackground="#0f172a",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            padx=9,
            pady=4,
            cursor="hand2",
            command=self.dialogo_descargar_fotos_faltantes,
        ).pack(side="right", padx=(2, 2))

        # KPIs clicables (filtran al hacer clic)
        kpi_box = tk.Frame(inner_hdr, bg="#ffffff")
        kpi_box.pack(side="right", padx=(0, 10))

        self.lbl_kpi_pend = tk.Label(
            kpi_box,
            text="⏳ Pend: 0",
            bg="#fffbeb",
            fg="#b45309",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=4,
            relief="solid",
            bd=1,
            cursor="hand2",
        )
        self.lbl_kpi_pend.pack(side="right", padx=3)
        self.lbl_kpi_pend.bind("<Button-1>", lambda _e: self._filtro_rapido_sync("Pendientes (0)"))

        self.lbl_kpi_sync = tk.Label(
            kpi_box,
            text="✅ Sync: 0",
            bg="#f0fdf4",
            fg="#15803d",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=4,
            relief="solid",
            bd=1,
            cursor="hand2",
        )
        self.lbl_kpi_sync.pack(side="right", padx=3)
        self.lbl_kpi_sync.bind("<Button-1>", lambda _e: self._filtro_rapido_sync("Sincronizados (1)"))

        self.lbl_global_count = tk.Label(
            kpi_box,
            text="📷 Total: 0",
            bg=BRAND_RED_SOFT,
            fg=BRAND_RED_DARK,
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=4,
            highlightbackground=BRAND_RED_BORDER,
            highlightthickness=1,
            cursor="hand2",
        )
        self.lbl_global_count.pack(side="right", padx=3)
        self.lbl_global_count.bind("<Button-1>", lambda _e: self._filtro_rapido_sync("Todos"))

        # 2. Contenedor Principal de 3 Columnas: [Sidebar Filtros] | [Catálogo Tabla/Galería] | [Visor + Filmstrip]
        self.main_body = tk.Frame(self, bg="#f8fafc")
        self.main_body.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # --- COLUMNA 1: Panel Lateral de Filtros Plegable (Opción 2) ---
        self.sidebar_outer = tk.Frame(
            self.main_body,
            bg="#ffffff",
            width=268,
            highlightthickness=1,
            highlightbackground="#e2e8f0",
        )
        self.sidebar_outer.pack(side="left", fill="y", padx=(0, 8))
        self.sidebar_outer.pack_propagate(False)
        self._build_filter_sidebar()

        # --- COLUMNAS 2 y 3: PanedWindow (Catálogo Central + Visor Derecho) ---
        self.paned = ttk.PanedWindow(self.main_body, orient="horizontal")
        self.paned.pack(side="left", fill="both", expand=True)

        self._build_catalog_panel()
        self._build_viewer_panel()
        self._actualizar_botones_vista()

    def _build_filter_sidebar(self):
        # Cabecera del panel lateral
        sb_hdr = tk.Frame(self.sidebar_outer, bg="#f8fafc", height=36)
        sb_hdr.pack(fill="x")
        sb_hdr.pack_propagate(False)
        self.lbl_filter_hdr = tk.Label(
            sb_hdr,
            text="🔎 Búsqueda y Filtros",
            bg="#f8fafc",
            fg="#0f172a",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_filter_hdr.pack(side="left", padx=10)

        btn_clear_all = tk.Button(
            sb_hdr,
            text="✖ Limpiar",
            bg="#f8fafc",
            fg=BRAND_RED_DARK,
            activebackground=BRAND_RED_SOFT,
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            bd=0,
            cursor="hand2",
            command=self.limpiar_busqueda,
        )
        btn_clear_all.pack(side="right", padx=8)

        # Zona desplazable vertical de filtros
        sb_canvas = tk.Canvas(self.sidebar_outer, bg="#ffffff", highlightthickness=0)
        sb_scroll = ttk.Scrollbar(self.sidebar_outer, orient="vertical", command=sb_canvas.yview)
        self.sb_inner = tk.Frame(sb_canvas, bg="#ffffff", padx=10, pady=8)

        self.sb_inner.bind(
            "<Configure>",
            lambda _e: sb_canvas.configure(scrollregion=sb_canvas.bbox("all")),
        )
        win_id = sb_canvas.create_window((0, 0), window=self.sb_inner, anchor="nw")
        sb_canvas.bind(
            "<Configure>",
            lambda e: sb_canvas.itemconfigure(win_id, width=e.width),
        )
        sb_canvas.configure(yscrollcommand=sb_scroll.set)

        def _sb_wheel(ev):
            sb_canvas.yview_scroll(int(-1 * (ev.delta / 120)), "units")

        sb_canvas.bind("<Enter>", lambda _e: sb_canvas.bind_all("<MouseWheel>", _sb_wheel))
        sb_canvas.bind("<Leave>", lambda _e: sb_canvas.unbind_all("<MouseWheel>"))

        sb_canvas.pack(side="left", fill="both", expand=True)
        sb_scroll.pack(side="right", fill="y")

        def _section_title(parent, text):
            tk.Label(
                parent,
                text=text,
                bg="#ffffff",
                fg="#334155",
                font=("Segoe UI", 8, "bold"),
            ).pack(anchor="w", pady=(8, 3))

        # 1. Búsqueda Simple y Estricta por Cód. Interno / Patrimonial (Tabla) / Buscador (Galería)
        self.lbl_search_title = tk.Label(
            self.sb_inner,
            text="CÓD. INTERNO / PATRIMONIAL (ESTRICTO)",
            bg="#ffffff",
            fg=BRAND_RED_DARK,
            font=("Segoe UI", 8, "bold"),
        )
        self.lbl_search_title.pack(anchor="w", pady=(0, 3))

        search_row = tk.Frame(self.sb_inner, bg="#ffffff")
        search_row.pack(fill="x", pady=(0, 5))
        wrap_s, self.txt_search = envolver_ttk_con_foco(
            search_row,
            lambda p: ttk.Entry(p, textvariable=self.search_var, font=("Segoe UI", 9)),
        )
        wrap_s.pack(side="left", fill="x", expand=True)
        self.txt_search.bind("<KeyRelease>", self._on_search_keyrelease)
        self.txt_search.bind("<Return>", lambda _e: self.aplicar_filtros())

        tk.Button(
            search_row,
            text="✕",
            bg="#f1f5f9",
            fg="#475569",
            relief="flat",
            width=2,
            cursor="hand2",
            command=self._limpiar_solo_texto,
        ).pack(side="right", padx=(4, 0))

        self.btn_search_exec = tk.Button(
            self.sb_inner,
            text="🔍 Buscar Exacto",
            bg=BRAND_SLATE_BTN,
            fg="#ffffff",
            activebackground="#0f172a",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            pady=4,
            cursor="hand2",
            command=self.aplicar_filtros,
        )
        self.btn_search_exec.pack(fill="x", pady=(0, 5))

        # Contenedor dinámico de chips de filtros activos
        self.f_active_chips = tk.Frame(self.sb_inner, bg="#ffffff")
        self.f_active_chips.pack(fill="x", pady=(2, 2))

        ttk.Separator(self.sb_inner, orient="horizontal").pack(fill="x", pady=(6, 6))

        # En Modo Tabla: botón directo para cambiar a Galería y usar Búsqueda Avanzada
        self.btn_toggle_adv = tk.Button(
            self.sb_inner,
            text="🖼️  Filtros Avanzados (Modo Galería)",
            bg="#f1f5f9",
            fg="#1e293b",
            activebackground="#e2e8f0",
            activeforeground="#0f172a",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            cursor="hand2",
            command=self.toggle_filtros_avanzados,
        )
        self.btn_toggle_adv.pack(fill="x", pady=(0, 4))

        # Contenedor de TODOS los filtros avanzados (exclusivo del Modo Avanzado)
        self.f_adv_filters = tk.Frame(self.sb_inner, bg="#ffffff")

        # Selector rápido de vista dentro del panel avanzado (Galería ⇄ Tabla)
        _section_title(self.f_adv_filters, "VISTA DE RESULTADOS")
        seg_view = tk.Frame(self.f_adv_filters, bg="#f1f5f9", padx=2, pady=2)
        seg_view.pack(fill="x", pady=(0, 2))
        self._adv_view_btns = {}
        for vkey, vlbl in [("gallery", "🖼️ Galería"), ("table", "📋 Tabla")]:
            vb = tk.Button(
                seg_view,
                text=vlbl,
                font=("Segoe UI", 8, "bold"),
                relief="flat",
                bd=0,
                pady=3,
                cursor="hand2",
                command=lambda m=vkey: self._cambiar_modo_vista(m),
            )
            vb.pack(side="left", fill="x", expand=True, padx=1)
            self._adv_view_btns[vkey] = vb

        _section_title(self.f_adv_filters, "CRITERIO DE BÚSQUEDA")
        self.cb_criterio = ttk.Combobox(
            self.f_adv_filters,
            textvariable=self.search_field_var,
            values=self.SEARCH_SCOPES,
            state="readonly",
        )
        self.cb_criterio.pack(fill="x", pady=(0, 2))
        self.cb_criterio.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        # Estado de Sincronización (Botones segmentados)
        _section_title(self.f_adv_filters, "SINCRONIZACIÓN")
        seg_sync = tk.Frame(self.f_adv_filters, bg="#f1f5f9", padx=2, pady=2)
        seg_sync.pack(fill="x")
        self._sync_btns = {}
        for key, label in [
            ("Todos", "Todos"),
            ("Sincronizados (1)", "✅ Sync"),
            ("Pendientes (0)", "⏳ Pend."),
        ]:
            b = tk.Button(
                seg_sync,
                text=label,
                font=("Segoe UI", 8, "bold"),
                relief="flat",
                bd=0,
                pady=3,
                cursor="hand2",
                command=lambda k=key: self._filtro_rapido_sync(k),
            )
            b.pack(side="left", fill="x", expand=True, padx=1)
            self._sync_btns[key] = b
        self._estilizar_botones_sync()

        # Disponibilidad de Archivo (Local vs Solo Servidor)
        _section_title(self.f_adv_filters, "ORIGEN DE ARCHIVO")
        seg_org = tk.Frame(self.f_adv_filters, bg="#f1f5f9", padx=2, pady=2)
        seg_org.pack(fill="x")
        self._origin_btns = {}
        for key, label in [("Todos", "Todos"), ("Local", "💾 Disco"), ("Servidor", "☁️ Nube")]:
            b = tk.Button(
                seg_org,
                text=label,
                font=("Segoe UI", 8, "bold"),
                relief="flat",
                bd=0,
                pady=3,
                cursor="hand2",
                command=lambda k=key: self._filtro_rapido_origen(k),
            )
            b.pack(side="left", fill="x", expand=True, padx=1)
            self._origin_btns[key] = b
        self._estilizar_botones_origen()

        # Ubicación en cascada: Sede / Local -> Área -> Oficina
        _section_title(self.f_adv_filters, "SEDE / LOCAL")
        sedes = ["Todas las sedes"] + sorted(self._sede_to_codes.keys())
        self.cb_sede = ttk.Combobox(
            self.f_adv_filters,
            textvariable=self.filter_local_sede_var,
            values=sedes,
            state="readonly",
        )
        self.cb_sede.pack(fill="x")
        self.cb_sede.bind("<<ComboboxSelected>>", self._on_sede_changed)

        _section_title(self.f_adv_filters, "ÁREA / GERENCIA")
        areas_all = ["Todas las áreas"] + sorted({a for _, _, a, _ in self._loc_rows})
        self.cb_area = ttk.Combobox(
            self.f_adv_filters,
            textvariable=self.filter_area_var,
            values=areas_all,
            state="readonly",
        )
        self.cb_area.pack(fill="x")
        self.cb_area.bind("<<ComboboxSelected>>", self._on_area_changed)

        _section_title(self.f_adv_filters, "OFICINA")
        ofis = ["Todas las oficinas"] + sorted({o for _, _, _, o in self._loc_rows})
        self.cb_oficina = ttk.Combobox(
            self.f_adv_filters,
            textvariable=self.filter_oficina_var,
            values=ofis,
            state="readonly",
        )
        self.cb_oficina.pack(fill="x")
        self.cb_oficina.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        # Responsable y Conservación
        _section_title(self.f_adv_filters, "RESPONSABLE")
        resps = ["Todos los responsables"] + sorted(self._resp_label_to_code.keys())
        self.cb_resp = ttk.Combobox(
            self.f_adv_filters,
            textvariable=self.filter_responsable_var,
            values=resps,
            state="readonly",
        )
        self.cb_resp.pack(fill="x")
        self.cb_resp.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        _section_title(self.f_adv_filters, "ESTADO CONSERVACIÓN")
        self.cb_estado = ttk.Combobox(
            self.f_adv_filters,
            textvariable=self.filter_estado_var,
            values=self._estados_disponibles,
            state="readonly",
        )
        self.cb_estado.pack(fill="x")
        self.cb_estado.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        # Fecha de Registro
        _section_title(self.f_adv_filters, "FECHA DE REGISTRO")
        self.cb_date_preset = ttk.Combobox(
            self.f_adv_filters,
            textvariable=self.filter_date_preset_var,
            values=self.DATE_PRESETS,
            state="readonly",
        )
        self.cb_date_preset.pack(fill="x")
        self.cb_date_preset.bind("<<ComboboxSelected>>", self._on_date_preset_changed)

        f_dates = tk.Frame(self.f_adv_filters, bg="#ffffff")
        f_dates.pack(fill="x", pady=(4, 0))
        f_dates.columnconfigure(0, weight=1)
        f_dates.columnconfigure(1, weight=1)

        tk.Label(f_dates, text="Desde (AAAA-MM-DD)", bg="#ffffff", fg="#64748b", font=("Segoe UI", 7)).grid(row=0, column=0, sticky="w")
        tk.Label(f_dates, text="Hasta (AAAA-MM-DD)", bg="#ffffff", fg="#64748b", font=("Segoe UI", 7)).grid(row=0, column=1, sticky="w", padx=(4, 0))

        e_from = ttk.Entry(f_dates, textvariable=self.filter_date_from_var, width=11, font=("Segoe UI", 8))
        e_from.grid(row=1, column=0, sticky="ew", padx=(0, 2))
        e_from.bind("<Return>", lambda _e: self._on_manual_date_enter())

        e_to = ttk.Entry(f_dates, textvariable=self.filter_date_to_var, width=11, font=("Segoe UI", 8))
        e_to.grid(row=1, column=1, sticky="ew", padx=(2, 0))
        e_to.bind("<Return>", lambda _e: self._on_manual_date_enter())

        # Auditoría especial + Ordenamiento
        ttk.Separator(self.f_adv_filters, orient="horizontal").pack(fill="x", pady=(8, 4))
        ttk.Checkbutton(
            self.f_adv_filters,
            text="📸 Solo bienes con varias fotos (+1)",
            variable=self.filter_multi_only_var,
            command=self.aplicar_filtros,
        ).pack(anchor="w", pady=(2, 4))

        _section_title(self.f_adv_filters, "ORDENAR POR")
        cb_sort = ttk.Combobox(
            self.f_adv_filters,
            textvariable=self.sort_var,
            values=[lbl for lbl, _ in self.SORT_OPTIONS],
            state="readonly",
        )
        cb_sort.pack(fill="x", pady=(0, 8))
        cb_sort.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtros())

        tk.Button(
            self.f_adv_filters,
            text="🔍 Aplicar Filtros Avanzados",
            bg=BRAND_SLATE_BTN,
            fg="#ffffff",
            activebackground="#0f172a",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            pady=4,
            cursor="hand2",
            command=self.aplicar_filtros,
        ).pack(fill="x", pady=(2, 6))

    def _build_catalog_panel(self):
        self.frame_left = ttk.LabelFrame(
            self.paned,
            text=" 📋 Catálogo de Fotografías ",
            style="Photos.TLabelframe",
            padding=6,
        )
        self.paned.add(self.frame_left, weight=3)
        self.frame_left.rowconfigure(0, weight=1)
        self.frame_left.columnconfigure(0, weight=1)

        # Contenedor intercambiable: Vista Tabla vs Vista Galería
        self.catalog_stack = tk.Frame(self.frame_left, bg="#ffffff")
        self.catalog_stack.grid(row=0, column=0, sticky="nsew")
        self.catalog_stack.rowconfigure(0, weight=1)
        self.catalog_stack.columnconfigure(0, weight=1)

        # --- Subvista A: Tabla ---
        self.frame_table_view = tk.Frame(self.catalog_stack, bg="#ffffff")
        self.frame_table_view.grid(row=0, column=0, sticky="nsew")
        self.frame_table_view.rowconfigure(0, weight=1)
        self.frame_table_view.columnconfigure(0, weight=1)

        columns = ("id", "codigo_interno", "cod_patrimonial", "denominacion", "oficina", "fecha", "sincronizado", "ruta_foto")
        self.tree = ttk.Treeview(
            self.frame_table_view,
            columns=columns,
            show="headings",
            selectmode="extended",
            style="Photos.Treeview",
        )

        col_specs = [
            ("id", "ID", 52, "center", "Más recientes (ID ↓)"),
            ("codigo_interno", "Cód. Int", 72, "center", "Cód. Interno (A–Z)"),
            ("cod_patrimonial", "Cód. Patrimonial", 104, "center", None),
            ("denominacion", "Denominación del Bien", 190, "w", "Denominación (A–Z)"),
            ("oficina", "Oficina / Ubicación", 130, "w", None),
            ("fecha", "Fecha", 92, "center", "Fecha (Recientes ↓)"),
            ("sincronizado", "Estado", 76, "center", None),
            ("ruta_foto", "Archivo", 120, "w", None),
        ]
        for cid, txt, w, anc, sort_lbl in col_specs:
            if sort_lbl:
                self.tree.heading(cid, text=txt, command=lambda s=sort_lbl: self._ordenar_desde_columna(s))
            else:
                self.tree.heading(cid, text=txt)
            self.tree.column(cid, width=w, anchor=anc)

        self.tree.tag_configure("odd", background="#ffffff")
        self.tree.tag_configure("even", background="#f8fafc")
        self.tree.tag_configure("pending", background="#fffbeb")
        self.tree.tag_configure("no_photo", background=BRAND_RED_SOFT, foreground=BRAND_RED_DARK)

        scroll_y = ttk.Scrollbar(self.frame_table_view, orient="vertical", command=self.tree.yview)
        scroll_x = ttk.Scrollbar(self.frame_table_view, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll_y.grid(row=0, column=1, sticky="ns")
        scroll_x.grid(row=1, column=0, sticky="ew")

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda _e: self.ver_pantalla_completa())

        # --- Subvista B: Galería de Miniaturas (Opción 3) ---
        self.frame_gallery_view = tk.Frame(self.catalog_stack, bg="#f8fafc")
        self.frame_gallery_view.rowconfigure(0, weight=1)
        self.frame_gallery_view.columnconfigure(0, weight=1)

        self.gal_canvas = tk.Canvas(self.frame_gallery_view, bg="#f8fafc", highlightthickness=0)
        gal_scroll = ttk.Scrollbar(self.frame_gallery_view, orient="vertical", command=self.gal_canvas.yview)
        self.gal_inner = tk.Frame(self.gal_canvas, bg="#f8fafc", padx=4, pady=4)
        self.gal_inner.bind(
            "<Configure>",
            lambda _e: self.gal_canvas.configure(scrollregion=self.gal_canvas.bbox("all")),
        )
        self._gal_win_id = self.gal_canvas.create_window((0, 0), window=self.gal_inner, anchor="nw")
        self.gal_canvas.bind(
            "<Configure>",
            lambda e: self.gal_canvas.itemconfigure(self._gal_win_id, width=e.width),
        )
        self.gal_canvas.configure(yscrollcommand=gal_scroll.set)

        def _gal_wheel(ev):
            self.gal_canvas.yview_scroll(int(-1 * (ev.delta / 120)), "units")

        self.gal_canvas.bind("<Enter>", lambda _e: self.gal_canvas.bind_all("<MouseWheel>", _gal_wheel))
        self.gal_canvas.bind("<Leave>", lambda _e: self.gal_canvas.unbind_all("<MouseWheel>"))

        self.gal_canvas.grid(row=0, column=0, sticky="nsew")
        gal_scroll.grid(row=0, column=1, sticky="ns")

        # --- Barra Inferior de Paginación ---
        frame_pagination = tk.Frame(self.frame_left, bg="#f8fafc", bd=1, relief="solid", padx=6, pady=4)
        frame_pagination.grid(row=1, column=0, sticky="ew", pady=(6, 0))

        self.btn_first = ttk.Button(frame_pagination, text="⏮", width=3, command=self.ir_primera_pagina)
        self.btn_first.pack(side="left", padx=1)
        self.btn_prev = ttk.Button(frame_pagination, text="◀", width=3, command=self.pagina_anterior)
        self.btn_prev.pack(side="left", padx=1)

        tk.Label(frame_pagination, text="Pág.", bg="#f8fafc", fg="#334155", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(4, 2))
        self.etr_page = ttk.Entry(frame_pagination, textvariable=self.page_input_var, width=5, justify="center")
        self.etr_page.pack(side="left", padx=2)
        self.etr_page.bind("<Return>", lambda _e: self._ir_a_pagina_escrita())

        self.lbl_pages_total = tk.Label(frame_pagination, text="de 1", bg="#f8fafc", fg="#475569", font=("Segoe UI", 8))
        self.lbl_pages_total.pack(side="left", padx=(2, 4))

        ttk.Button(frame_pagination, text="Ir", width=3, command=self._ir_a_pagina_escrita).pack(side="left", padx=1)

        self.btn_next = ttk.Button(frame_pagination, text="▶", width=3, command=self.pagina_siguiente)
        self.btn_next.pack(side="left", padx=1)
        self.btn_last = ttk.Button(frame_pagination, text="⏭", width=3, command=self.ir_ultima_pagina)
        self.btn_last.pack(side="left", padx=1)

        ttk.Separator(frame_pagination, orient="vertical").pack(side="left", fill="y", padx=6, pady=2)

        tk.Label(frame_pagination, text="Por pág:", bg="#f8fafc", fg="#475569", font=("Segoe UI", 8)).pack(side="left", padx=(2, 2))
        cb_size = ttk.Combobox(
            frame_pagination,
            textvariable=self.page_size_var,
            values=self.PAGE_SIZE_OPTIONS,
            state="readonly",
            width=4,
        )
        cb_size.pack(side="left", padx=2)
        cb_size.bind("<<ComboboxSelected>>", self._on_change_page_size)

        self.lbl_page_info = tk.Label(
            frame_pagination,
            text="0 - 0 de 0",
            bg="#f8fafc",
            fg="#64748b",
            font=("Segoe UI", 8, "italic"),
        )
        self.lbl_page_info.pack(side="right", padx=4)

    def _build_viewer_panel(self):
        self.frame_right = ttk.LabelFrame(
            self.paned,
            text=" 🖼️ Visor y Detalle de Fotografía ",
            style="Photos.TLabelframe",
            padding=8,
        )
        self.paned.add(self.frame_right, weight=3)

        # Ficha de metadatos del bien seleccionado
        frame_info = tk.Frame(self.frame_right, bg="#f8fafc", bd=1, relief="solid", padx=10, pady=7)
        frame_info.pack(fill="x", pady=(0, 6))

        self.lbl_den = tk.Label(
            frame_info,
            text="Seleccione una fotografía para previsualizar",
            font=("Segoe UI", 10, "bold"),
            bg="#f8fafc",
            fg="#0f172a",
            anchor="w",
            justify="left",
            wraplength=520,
        )
        self.lbl_den.pack(fill="x", pady=(0, 2))

        self.lbl_codes = tk.Label(
            frame_info,
            text="Cód. Patrimonial: —   |   Cód. Interno: —",
            font=("Segoe UI", 9, "bold"),
            bg="#f8fafc",
            fg=BRAND_RED_DARK,
            anchor="w",
        )
        self.lbl_codes.pack(fill="x", pady=(0, 2))

        self.lbl_meta_extra = tk.Label(
            frame_info,
            text="Oficina: —   •   Responsable: —",
            font=("Segoe UI", 8),
            bg="#f8fafc",
            fg="#334155",
            anchor="w",
            wraplength=520,
        )
        self.lbl_meta_extra.pack(fill="x", pady=(0, 1))

        self.lbl_path = tk.Label(
            frame_info,
            text="Archivo: —",
            font=("Segoe UI", 8),
            bg="#f8fafc",
            fg="#64748b",
            anchor="w",
            wraplength=520,
        )
        self.lbl_path.pack(fill="x")

        # Barra mini de controles del visor (Zoom + Rotar + Navegar)
        v_ctrl = tk.Frame(self.frame_right, bg="#1e293b", padx=6, pady=4)
        v_ctrl.pack(fill="x")

        def _vbtn(txt, cmd, side="left"):
            b = tk.Button(
                v_ctrl,
                text=txt,
                bg="#334155",
                fg="#f8fafc",
                activebackground="#475569",
                activeforeground="#ffffff",
                font=("Segoe UI", 8, "bold"),
                relief="flat",
                bd=0,
                padx=7,
                pady=2,
                cursor="hand2",
                command=cmd,
            )
            b.pack(side=side, padx=2)
            return b

        _vbtn("◀ Ant.", lambda: self._navegar_foto(-1))
        _vbtn("Sig. ▶", lambda: self._navegar_foto(1))
        _vbtn("➖", lambda: self._ajustar_zoom(-0.25))
        self.lbl_zoom_pct = tk.Label(v_ctrl, text="Ajustar", bg="#1e293b", fg="#cbd5e1", font=("Segoe UI", 8, "bold"), width=7)
        self.lbl_zoom_pct.pack(side="left", padx=2)
        _vbtn("➕", lambda: self._ajustar_zoom(0.25))
        _vbtn("⊡ Ajustar", self._reset_zoom_ajustar)
        _vbtn("↻ 90°", self._rotar_vista)
        _vbtn("🔍 Pantalla Completa", self.ver_pantalla_completa, side="right")

        # Contenedor interactivo con Zoom y Paneo (Canvas oscuro)
        self.frame_img_container = tk.Frame(self.frame_right, bg="#0f172a", bd=1, relief="solid")
        self.frame_img_container.pack(fill="both", expand=True)

        self.img_canvas = tk.Canvas(self.frame_img_container, bg="#0f172a", highlightthickness=0, cursor="fleur")
        self.img_canvas.pack(fill="both", expand=True)

        self._canvas_msg_id = self.img_canvas.create_text(
            260, 180,
            text="📷  Haga clic en un registro o tarjeta para visualizar la fotografía\n\n(Rueda: Zoom · Arrastrar: Mover · Doble clic: Pantalla Completa)",
            fill="#94a3b8",
            font=("Segoe UI", 9),
            justify="center",
        )
        self.img_canvas.bind("<Double-1>", lambda _e: self.ver_pantalla_completa())
        self.img_canvas.bind("<ButtonPress-1>", lambda e: self.img_canvas.scan_mark(e.x, e.y))
        self.img_canvas.bind("<B1-Motion>", lambda e: self.img_canvas.scan_dragto(e.x, e.y, gain=1))
        self.img_canvas.bind("<Enter>", lambda _e: self.img_canvas.bind_all("<MouseWheel>", self._on_viewer_wheel))
        self.img_canvas.bind("<Leave>", lambda _e: self.img_canvas.unbind_all("<MouseWheel>"))
        self.frame_img_container.bind("<Configure>", self._on_container_resize)

        # --- Tira de Miniaturas del Mismo Bien (Filmstrip — Opción 3) ---
        self.f_filmstrip_box = tk.Frame(self.frame_right, bg="#f8fafc", bd=1, relief="solid", padx=6, pady=4)
        self.f_filmstrip_box.pack(fill="x", pady=(6, 0))

        self.lbl_filmstrip = tk.Label(
            self.f_filmstrip_box,
            text="🎞️ Fotos de este bien (0)",
            bg="#f8fafc",
            fg="#334155",
            font=("Segoe UI", 8, "bold"),
        )
        self.lbl_filmstrip.pack(anchor="w", pady=(0, 3))

        self.f_filmstrip_items = tk.Frame(self.f_filmstrip_box, bg="#f8fafc", height=64)
        self.f_filmstrip_items.pack(fill="x")

        # Barra de Acciones del Visor
        frame_actions = tk.Frame(self.frame_right, bg="#ffffff")
        frame_actions.pack(fill="x", pady=(6, 0))

        self.btn_toggle_list = ttk.Button(frame_actions, text="◀ Ocultar Catálogo", command=self.toggle_lista)
        self.btn_toggle_list.pack(side="left", padx=(0, 4))

        self.btn_open_external = ttk.Button(frame_actions, text="🖥️ Abrir", command=self.abrir_en_visor_sistema)
        self.btn_open_external.pack(side="left", padx=2)

        self.btn_open_folder = ttk.Button(frame_actions, text="📁 Carpeta", command=self.abrir_carpeta_fotos)
        self.btn_open_folder.pack(side="left", padx=2)

        self.btn_upload = ttk.Button(frame_actions, text="⬆️ Subir al Servidor", command=self.subir_foto_al_servidor)
        self.btn_upload.pack(side="left", padx=2)

        self.btn_export_single = ttk.Button(
            frame_actions,
            text="📄 Ficha PDF",
            command=lambda: self.dialogo_generar_fichas_pdf(default_scope="selected"),
        )
        self.btn_export_single.pack(side="left", padx=2)

        self.btn_delete = ttk.Button(frame_actions, text="🗑️ Eliminar", command=self.eliminar_foto)
        self.btn_delete.pack(side="right", padx=(4, 0))

    # -------------------------------------------------------------------------
    # CONTROLES DE FILTROS, VISTAS Y CHIPS ACTIVOS
    # -------------------------------------------------------------------------
    def _enfocar_buscador(self):
        if not self._sidebar_visible:
            self.toggle_sidebar()
        self.txt_search.focus_set()
        self.txt_search.select_range(0, tk.END)

    def toggle_sidebar(self):
        if self._sidebar_visible:
            self.sidebar_outer.pack_forget()
            self._sidebar_visible = False
            self.btn_toggle_sidebar.configure(text="☰ Mostrar Filtros")
        else:
            self.sidebar_outer.pack(side="left", fill="y", padx=(0, 8), before=self.paned)
            self._sidebar_visible = True
            self.btn_toggle_sidebar.configure(text="☰ Filtros")
        self.after(90, self._render_imagen_actual)

    def _cambiar_modo_busqueda(self, mode):
        """Alterna entre `simple` (Tabla + búsqueda estricta) y `advanced` (todos los filtros + Galería/Tabla)."""
        if self.search_mode.get() == mode:
            return
        self.search_mode.set(mode)
        if mode == "advanced":
            if not self._sidebar_visible:
                self.toggle_sidebar()
            self.lbl_search_title.configure(text="BÚSQUEDA AVANZADA (Ctrl+F)")
            self.btn_search_exec.configure(text="🔍 Buscar")
            self._adv_filters_open = True
            self.f_adv_filters.pack(fill="x", pady=(2, 4))
            self.adv_view_box.pack(side="left", padx=(0, 8))
            # Al entrar en Avanzado iniciar en Galería (el usuario puede cambiar a Tabla cuando quiera)
            self.view_mode.set("gallery")
            self._aplicar_vista_actual(render_gallery=False)
            self._actualizar_botones_vista()
            self._actualizar_etiqueta_avanzados()
            self.cargar_pagina(1)
        else:
            self.lbl_search_title.configure(text="CÓD. INTERNO / PATRIMONIAL (ESTRICTO)")
            self.btn_search_exec.configure(text="🔍 Buscar Exacto")
            self._adv_filters_open = False
            self.f_adv_filters.pack_forget()
            self.adv_view_box.pack_forget()
            self.search_field_var.set(self.SEARCH_SCOPES[0])
            self.view_mode.set("table")
            self._aplicar_vista_actual(render_gallery=False)
            self._actualizar_botones_vista()
            self._actualizar_etiqueta_avanzados()
            self.cargar_pagina(1)

    def _aplicar_vista_actual(self, render_gallery=True):
        is_adv = (self.search_mode.get() == "advanced")
        mode = self.view_mode.get()
        if mode == "gallery":
            self.frame_table_view.grid_forget()
            self.frame_gallery_view.grid(row=0, column=0, sticky="nsew")
            self.frame_left.configure(text=" 🖼️ Galería de Fotografías (Búsqueda Avanzada) ")
            if render_gallery:
                self._render_galeria_actual()
        else:
            self.frame_gallery_view.grid_forget()
            self.frame_table_view.grid(row=0, column=0, sticky="nsew")
            lbl = " 📋 Tabla de Fotografías (Búsqueda Avanzada) " if is_adv else " 📋 Catálogo de Fotografías (Búsqueda Simple) "
            self.frame_left.configure(text=lbl)

    def _cambiar_modo_vista(self, mode):
        """Cambia la visualización (Galería ⇄ Tabla). En Modo Avanzado conserva todos los filtros activos."""
        if mode == "gallery" and self.search_mode.get() != "advanced":
            self._cambiar_modo_busqueda("advanced")
            return
        if self.view_mode.get() == mode:
            return
        self.view_mode.set(mode)
        self._aplicar_vista_actual(render_gallery=True)
        self._actualizar_botones_vista()

    def _actualizar_botones_vista(self):
        sm = self.search_mode.get()
        vm = self.view_mode.get()
        if sm == "simple":
            self.btn_mode_simple.configure(bg=BRAND_SLATE_BTN, fg="#ffffff")
            self.btn_mode_advanced.configure(bg="#f1f5f9", fg="#475569")
        else:
            self.btn_mode_advanced.configure(bg=BRAND_SLATE_BTN, fg="#ffffff")
            self.btn_mode_simple.configure(bg="#f1f5f9", fg="#475569")

        if vm == "table":
            self.btn_view_table.configure(bg=BRAND_RED_DARK, fg="#ffffff")
            self.btn_view_gallery.configure(bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK)
        else:
            self.btn_view_gallery.configure(bg=BRAND_RED_DARK, fg="#ffffff")
            self.btn_view_table.configure(bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK)

        for vkey, btn in getattr(self, "_adv_view_btns", {}).items():
            if vkey == vm:
                btn.configure(bg=BRAND_SLATE_BTN, fg="#ffffff")
            else:
                btn.configure(bg="#f1f5f9", fg="#475569")

    def _estilizar_botones_sync(self):
        cur = self.filter_sync_var.get()
        for k, btn in self._sync_btns.items():
            if k == cur:
                btn.configure(bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK, highlightthickness=1, highlightbackground=BRAND_RED_BORDER)
            else:
                btn.configure(bg="#f1f5f9", fg="#475569", highlightthickness=0)

    def _estilizar_botones_origen(self):
        cur = self.filter_origin_var.get()
        for k, btn in self._origin_btns.items():
            if k == cur:
                btn.configure(bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK, highlightthickness=1, highlightbackground=BRAND_RED_BORDER)
            else:
                btn.configure(bg="#f1f5f9", fg="#475569", highlightthickness=0)

    def _filtro_rapido_sync(self, val):
        self.filter_sync_var.set(val)
        self._estilizar_botones_sync()
        if val != "Todos" and self.search_mode.get() != "advanced":
            self._cambiar_modo_busqueda("advanced")
            return
        self.aplicar_filtros()

    def _filtro_rapido_origen(self, val):
        self.filter_origin_var.set(val)
        self._estilizar_botones_origen()
        self.aplicar_filtros()

    def _on_search_keyrelease(self, _e=None):
        if self._search_job is not None:
            try:
                self.after_cancel(self._search_job)
            except Exception:
                pass
        self._search_job = self.after(260, self.aplicar_filtros)

    def _limpiar_solo_texto(self):
        self.search_var.set("")
        self.aplicar_filtros()
        self.txt_search.focus_set()

    def _on_sede_changed(self, _e=None):
        sede = self.filter_local_sede_var.get()
        if sede == "Todas las sedes":
            areas = ["Todas las áreas"] + sorted({a for _, _, a, _ in self._loc_rows})
            ofis = ["Todas las oficinas"] + sorted({o for _, _, _, o in self._loc_rows})
        else:
            areas = ["Todas las áreas"] + sorted({a for _, s, a, _ in self._loc_rows if s == sede})
            ofis = ["Todas las oficinas"] + sorted({o for _, s, _, o in self._loc_rows if s == sede})
        self.cb_area["values"] = areas
        self.cb_oficina["values"] = ofis
        if self.filter_area_var.get() not in areas:
            self.filter_area_var.set("Todas las áreas")
        if self.filter_oficina_var.get() not in ofis:
            self.filter_oficina_var.set("Todas las oficinas")
        self.aplicar_filtros()

    def _on_area_changed(self, _e=None):
        sede = self.filter_local_sede_var.get()
        area = self.filter_area_var.get()
        ofis_set = {
            o for _, s, a, o in self._loc_rows
            if (sede == "Todas las sedes" or s == sede) and (area == "Todas las áreas" or a == area)
        }
        ofis = ["Todas las oficinas"] + sorted(ofis_set)
        self.cb_oficina["values"] = ofis
        if self.filter_oficina_var.get() not in ofis:
            self.filter_oficina_var.set("Todas las oficinas")
        self.aplicar_filtros()

    def _on_date_preset_changed(self, _e=None):
        preset = self.filter_date_preset_var.get()
        today = datetime.now().date()
        if preset == "Todas las fechas":
            self.filter_date_from_var.set("")
            self.filter_date_to_var.set("")
        elif preset == "Hoy":
            s = today.strftime("%Y-%m-%d")
            self.filter_date_from_var.set(s)
            self.filter_date_to_var.set(s)
        elif preset == "Últimos 7 días":
            self.filter_date_from_var.set((today - timedelta(days=7)).strftime("%Y-%m-%d"))
            self.filter_date_to_var.set(today.strftime("%Y-%m-%d"))
        elif preset == "Últimos 30 días":
            self.filter_date_from_var.set((today - timedelta(days=30)).strftime("%Y-%m-%d"))
            self.filter_date_to_var.set(today.strftime("%Y-%m-%d"))
        elif preset == "Este año":
            self.filter_date_from_var.set(f"{today.year}-01-01")
            self.filter_date_to_var.set(today.strftime("%Y-%m-%d"))
        if preset != "Rango manual":
            self.aplicar_filtros()

    def _on_manual_date_enter(self):
        self.filter_date_preset_var.set("Rango manual")
        self.aplicar_filtros()

    def _ordenar_desde_columna(self, sort_label):
        self.sort_var.set(sort_label)
        self.aplicar_filtros()

    def toggle_filtros_avanzados(self):
        """Alterna entre Búsqueda Simple (Tabla) y Búsqueda Avanzada (Galería / Tabla)."""
        if self.search_mode.get() == "simple":
            self._cambiar_modo_busqueda("advanced")
        else:
            self._cambiar_modo_busqueda("simple")

    def _contar_filtros_avanzados_activos(self):
        cnt = 0
        if self.search_field_var.get() != self.SEARCH_SCOPES[0]:
            cnt += 1
        if self.filter_sync_var.get() != "Todos":
            cnt += 1
        if self.filter_origin_var.get() != "Todos":
            cnt += 1
        if self.filter_local_sede_var.get() != "Todas las sedes":
            cnt += 1
        if self.filter_area_var.get() != "Todas las áreas":
            cnt += 1
        if self.filter_oficina_var.get() != "Todas las oficinas":
            cnt += 1
        if self.filter_responsable_var.get() != "Todos los responsables":
            cnt += 1
        if self.filter_estado_var.get() != "Todos":
            cnt += 1
        if self.filter_date_from_var.get().strip() or self.filter_date_to_var.get().strip():
            cnt += 1
        if self.filter_multi_only_var.get():
            cnt += 1
        if self.sort_var.get() != self.SORT_OPTIONS[0][0]:
            cnt += 1
        return cnt

    def _actualizar_etiqueta_avanzados(self):
        is_adv = (self.search_mode.get() == "advanced")
        n_adv = self._contar_filtros_avanzados_activos()
        if is_adv:
            txt = f"🔎  Volver a Simple ({n_adv} filtros)" if n_adv > 0 else "🔎  Volver a Búsqueda Simple"
            self.btn_toggle_adv.configure(text=txt, bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK)
        else:
            txt = f"⚙️  Abrir Búsqueda Avanzada ({n_adv})" if n_adv > 0 else "⚙️  Abrir Búsqueda Avanzada"
            self.btn_toggle_adv.configure(
                text=txt,
                bg=BRAND_RED_SOFT if n_adv > 0 else "#f1f5f9",
                fg=BRAND_RED_DARK if n_adv > 0 else "#1e293b",
            )

    def limpiar_busqueda(self):
        """Restaura búsqueda y todos los filtros del panel lateral."""
        self.search_var.set("")
        self.search_field_var.set(self.SEARCH_SCOPES[0])
        self.filter_sync_var.set("Todos")
        self.filter_origin_var.set("Todos")
        self.filter_local_sede_var.set("Todas las sedes")
        self.cb_area["values"] = ["Todas las áreas"] + sorted({a for _, _, a, _ in self._loc_rows})
        self.filter_area_var.set("Todas las áreas")
        self.cb_oficina["values"] = ["Todas las oficinas"] + sorted({o for _, _, _, o in self._loc_rows})
        self.filter_oficina_var.set("Todas las oficinas")
        self.filter_responsable_var.set("Todos los responsables")
        self.filter_estado_var.set("Todos")
        self.filter_date_preset_var.set("Todas las fechas")
        self.filter_date_from_var.set("")
        self.filter_date_to_var.set("")
        self.filter_multi_only_var.set(False)
        self.sort_var.set(self.SORT_OPTIONS[0][0])
        self._estilizar_botones_sync()
        self._estilizar_botones_origen()
        self.aplicar_filtros()

    def refrescar_todo(self):
        self._refrescar_indice_local()
        self._thumb_cache.clear()
        self.cargar_pagina(self.page_current)

    def _actualizar_chips_filtros(self):
        for w in self.f_active_chips.winfo_children():
            w.destroy()

        active = []
        if self.search_var.get().strip():
            active.append((f"Texto: {self.search_var.get().strip()[:16]}", self._limpiar_solo_texto))
        if self.filter_sync_var.get() != "Todos":
            active.append((self.filter_sync_var.get().split(" ")[0], lambda: self._filtro_rapido_sync("Todos")))
        if self.filter_origin_var.get() != "Todos":
            active.append((f"Origen: {self.filter_origin_var.get()}", lambda: self._filtro_rapido_origen("Todos")))
        if self.filter_local_sede_var.get() != "Todas las sedes":
            active.append((f"Local: {self.filter_local_sede_var.get()[:14]}", lambda: (self.filter_local_sede_var.set("Todas las sedes"), self._on_sede_changed())))
        if self.filter_area_var.get() != "Todas las áreas":
            active.append((f"Área: {self.filter_area_var.get()[:15]}", lambda: (self.filter_area_var.set("Todas las áreas"), self._on_area_changed())))
        if self.filter_oficina_var.get() != "Todas las oficinas":
            active.append((f"Ofi: {self.filter_oficina_var.get()[:15]}", lambda: (self.filter_oficina_var.set("Todas las oficinas"), self.aplicar_filtros())))
        if self.filter_responsable_var.get() != "Todos los responsables":
            active.append((f"Resp: {self.filter_responsable_var.get()[:14]}", lambda: (self.filter_responsable_var.set("Todos los responsables"), self.aplicar_filtros())))
        if self.filter_estado_var.get() != "Todos":
            active.append((f"Est: {self.filter_estado_var.get()}", lambda: (self.filter_estado_var.set("Todos"), self.aplicar_filtros())))
        if self.filter_date_from_var.get().strip() or self.filter_date_to_var.get().strip():
            active.append(("Fecha", lambda: (self.filter_date_preset_var.set("Todas las fechas"), self._on_date_preset_changed())))
        if self.filter_multi_only_var.get():
            active.append(("Múltiples fotos", lambda: (self.filter_multi_only_var.set(False), self.aplicar_filtros())))

        if active:
            self.lbl_filter_hdr.configure(text=f"🔎 Filtros ({len(active)} activos)")
            for txt, clear_fn in active:
                chip = tk.Frame(self.f_active_chips, bg=BRAND_RED_SOFT, highlightbackground=BRAND_RED_BORDER, highlightthickness=1)
                chip.pack(fill="x", pady=1)
                tk.Label(chip, text=txt, bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK, font=("Segoe UI", 7, "bold"), anchor="w").pack(side="left", padx=5, pady=1)
                tk.Button(
                    chip, text="✕", bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK,
                    relief="flat", bd=0, font=("Segoe UI", 7, "bold"), cursor="hand2",
                    command=clear_fn,
                ).pack(side="right", padx=3)
        else:
            self.lbl_filter_hdr.configure(text="🔎 Búsqueda y Filtros")
        self._actualizar_etiqueta_avanzados()

    def toggle_lista(self):
        if self._lista_oculta:
            self.paned.insert(0, self.frame_left, weight=3)
            self._lista_oculta = False
            self.btn_toggle_list.config(text="◀ Ocultar Catálogo")
        else:
            self.paned.forget(self.frame_left)
            self._lista_oculta = True
            self.btn_toggle_list.config(text="▶ Mostrar Catálogo")
        self.after(90, self._render_imagen_actual)

    # -------------------------------------------------------------------------
    # CONSULTAS SQL DINÁMICAS Y PAGINACIÓN (USA inventory_records + assets)
    # -------------------------------------------------------------------------
    def _build_joins_sql(self):
        has_assets = "assets" in self._tables
        has_inv = "inventory_records" in self._tables
        has_bienes = "bienes" in self._tables and has_assets
        joins = ["FROM asset_photos ap"]
        if has_inv:
            joins.append("LEFT JOIN inventory_records ir ON ir.id = ap.asset_id")
        if has_assets:
            joins.append("LEFT JOIN assets ast ON ast.id = ap.asset_id")
            if has_bienes:
                joins.append("LEFT JOIN bienes b ON b.CodInt = ast.codigo_interno")

        # Priorizar ubicación real de inventory_records (final -> inicial) y luego assets, ignorando '' y '0'
        ubi_candidates = []
        if has_inv:
            if "codigo_ubicacion_final" in self._inv_cols:
                ubi_candidates.append("NULLIF(NULLIF(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), ''), '0')")
            if "codigo_ubicacion_inicial" in self._inv_cols:
                ubi_candidates.append("NULLIF(NULLIF(TRIM(CAST(ir.codigo_ubicacion_inicial AS TEXT)), ''), '0')")
        if has_assets:
            if "codigo_ubicacion_final" in self._assets_cols:
                ubi_candidates.append("NULLIF(NULLIF(TRIM(CAST(ast.codigo_ubicacion_final AS TEXT)), ''), '0')")
            if "codigo_ubicacion_inicial" in self._assets_cols:
                ubi_candidates.append("NULLIF(NULLIF(TRIM(CAST(ast.codigo_ubicacion_inicial AS TEXT)), ''), '0')")
        ubi_expr = f"COALESCE({', '.join(ubi_candidates)}, '')" if ubi_candidates else None

        # Priorizar responsable real de inventory_records y luego assets
        pers_candidates = []
        if has_inv and "codigo_personal" in self._inv_cols:
            pers_candidates.append("NULLIF(NULLIF(LTRIM(TRIM(CAST(ir.codigo_personal AS TEXT)), ''''), ''), '0')")
        if has_assets and "codigo_personal" in self._assets_cols:
            pers_candidates.append("NULLIF(NULLIF(LTRIM(TRIM(CAST(ast.codigo_personal AS TEXT)), ''''), ''), '0')")
        pers_expr = f"COALESCE({', '.join(pers_candidates)}, '')" if pers_candidates else None

        # Priorizar estado de conservación real de inventory_records y luego assets
        est_candidates = []
        if has_inv and "estado_conservacion" in self._inv_cols:
            est_candidates.append("NULLIF(TRIM(ir.estado_conservacion), '')")
        if has_assets and "estado_conservacion" in self._assets_cols:
            est_candidates.append("NULLIF(TRIM(ast.estado_conservacion), '')")
        est_expr = f"COALESCE({', '.join(est_candidates)}, '')" if est_candidates else None

        return "\n".join(joins), has_assets, has_inv, ubi_expr, pers_expr, est_expr, has_bienes

    def _construir_where(self, has_assets, has_inv, ubi_expr, pers_expr, est_expr, has_bienes):
        conditions = ["ap.deleted_at IS NULL"]
        params = []

        is_advanced = (self.search_mode.get() == "advanced")
        query = self.search_var.get().strip()
        criterio = self.search_field_var.get() if is_advanced else self.SEARCH_SCOPES[0]

        if query:
            like_val = f"%{query}%"
            q_noz = query.lstrip("0") if query.isdigit() else ""

            def _strict_eq(col_sql):
                if q_noz:
                    params.extend([query, q_noz])
                    return f"(TRIM(COALESCE(CAST({col_sql} AS TEXT), '')) = ? OR LTRIM(TRIM(COALESCE(CAST({col_sql} AS TEXT), '')), '0') = ?)"
                params.append(query)
                return f"TRIM(COALESCE(CAST({col_sql} AS TEXT), '')) = ?"

            if criterio == "Cód. Int / Patrimonial (Estricto)":
                parts = [_strict_eq("ap.codigo_interno")]
                if has_inv:
                    parts.append(_strict_eq("ir.codigo_interno"))
                    parts.append(_strict_eq("ir.codigo_patrimonial"))
                if has_assets:
                    parts.append(_strict_eq("ast.codigo_interno"))
                    parts.append(_strict_eq("ast.codigo_patrimonial"))
                    if has_bienes:
                        parts.append(_strict_eq("b.CodPat"))
                conditions.append("(" + " OR ".join(parts) + ")")
            elif criterio == "Cód. Interno (Estricto)":
                parts = [_strict_eq("ap.codigo_interno")]
                if has_inv:
                    parts.append(_strict_eq("ir.codigo_interno"))
                if has_assets:
                    parts.append(_strict_eq("ast.codigo_interno"))
                conditions.append("(" + " OR ".join(parts) + ")")
            elif criterio == "Cód. Patrimonial (Estricto)" and (has_assets or has_inv):
                parts = []
                if has_inv:
                    parts.append(_strict_eq("ir.codigo_patrimonial"))
                if has_assets:
                    parts.append(_strict_eq("ast.codigo_patrimonial"))
                    if has_bienes:
                        parts.append(_strict_eq("b.CodPat"))
                conditions.append("(" + " OR ".join(parts) + ")")
            elif criterio == "Denominación (Contiene)" and (has_assets or has_inv):
                parts = []
                if has_inv:
                    parts.append("ir.denominacion LIKE ?")
                    params.append(like_val)
                if has_assets:
                    parts.append("ast.denominacion LIKE ?")
                    params.append(like_val)
                    if has_bienes:
                        parts.append("b.DenBien LIKE ?")
                        params.append(like_val)
                conditions.append("(" + " OR ".join(parts) + ")")
            elif criterio == "Marca / Modelo / Serie" and (has_assets or has_inv):
                parts = []
                for col in ("marca", "modelo", "serie"):
                    if has_inv and col in self._inv_cols:
                        parts.append(f"ir.{col} LIKE ?")
                        params.append(like_val)
                    if has_assets and col in self._assets_cols:
                        parts.append(f"ast.{col} LIKE ?")
                        params.append(like_val)
                if parts:
                    conditions.append("(" + " OR ".join(parts) + ")")
            elif criterio == "Archivo / Ruta":
                conditions.append("ap.ruta_foto LIKE ?")
                params.append(like_val)
            elif criterio == "ID Asset":
                conditions.append("CAST(ap.asset_id AS TEXT) = ?")
                params.append(query)
            else:  # Todo (Flexible)
                or_parts = [
                    "ap.codigo_interno LIKE ?",
                    "ap.ruta_foto LIKE ?",
                    "CAST(ap.id AS TEXT) LIKE ?",
                    "CAST(ap.asset_id AS TEXT) LIKE ?",
                ]
                params.extend([like_val] * 4)
                if has_inv:
                    for col in ("codigo_interno", "codigo_patrimonial", "denominacion", "marca", "modelo", "serie"):
                        if col in self._inv_cols:
                            or_parts.append(f"ir.{col} LIKE ?")
                            params.append(like_val)
                if has_assets:
                    for col in ("codigo_interno", "codigo_patrimonial", "denominacion", "marca", "modelo", "serie"):
                        if col in self._assets_cols:
                            or_parts.append(f"ast.{col} LIKE ?")
                            params.append(like_val)
                q_low = query.lower()
                if ubi_expr:
                    loc_hits = [c for c, name in self._loc_code_to_ofi.items() if q_low in name.lower()][:60]
                    if loc_hits:
                        ph = ",".join("?" for _ in loc_hits)
                        or_parts.append(f"{ubi_expr} IN ({ph})")
                        params.extend(loc_hits)
                if pers_expr:
                    pers_hits = [c for c, name in self._pers_code_to_name.items() if q_low in name.lower()][:60]
                    if pers_hits:
                        ph = ",".join("?" for _ in pers_hits)
                        or_parts.append(f"{pers_expr} IN ({ph})")
                        params.extend(pers_hits)
                conditions.append("(" + " OR ".join(or_parts) + ")")

        # Filtros avanzados (solo activos en Búsqueda Avanzada; en Simple únicamente búsqueda estricta)
        if not is_advanced:
            return " WHERE " + " AND ".join(conditions), params

        # Sincronización
        sync_f = self.filter_sync_var.get()
        if sync_f == "Sincronizados (1)":
            conditions.append("COALESCE(ap.sincronizado, 0) = 1")
        elif sync_f == "Pendientes (0)":
            conditions.append("COALESCE(ap.sincronizado, 0) = 0")

        # Ubicación en cascada: Local (Sede) -> Área -> Oficina
        if ubi_expr:
            sede = self.filter_local_sede_var.get()
            area = self.filter_area_var.get()
            ofi_lbl = self.filter_oficina_var.get()
            if sede != "Todas las sedes" or area != "Todas las áreas" or ofi_lbl != "Todas las oficinas":
                matched_codes = sorted({
                    cod for cod, s, a, o in self._loc_rows
                    if (sede == "Todas las sedes" or s == sede)
                    and (area == "Todas las áreas" or a == area)
                    and (ofi_lbl == "Todas las oficinas" or o == ofi_lbl)
                })
                if matched_codes:
                    ph = ",".join("?" for _ in matched_codes)
                    conditions.append(f"{ubi_expr} IN ({ph})")
                    params.extend(matched_codes)
                else:
                    conditions.append("1 = 0")

        # Responsable (coincidencia normalizada con y sin ceros a la izquierda)
        if pers_expr:
            resp_lbl = self.filter_responsable_var.get()
            if resp_lbl and resp_lbl != "Todos los responsables":
                rc = self._resp_label_to_code.get(resp_lbl)
                if rc:
                    rc_noz = rc.lstrip("0")
                    if rc_noz and rc_noz != rc:
                        conditions.append(f"({pers_expr} = ? OR LTRIM({pers_expr}, '0') = ?)")
                        params.extend([rc, rc_noz])
                    else:
                        conditions.append(f"({pers_expr} = ? OR LTRIM({pers_expr}, '0') = ?)")
                        params.extend([rc, rc.lstrip("0") or rc])

        # Estado conservación
        if est_expr:
            est = self.filter_estado_var.get()
            if est and est != "Todos":
                conditions.append(f"{est_expr} = ?")
                params.append(est)

        # Fechas
        d_from = self.filter_date_from_var.get().strip()
        d_to = self.filter_date_to_var.get().strip()
        if len(d_from) >= 10:
            conditions.append("substr(COALESCE(ap.fecha, ''), 1, 10) >= ?")
            params.append(d_from[:10])
        if len(d_to) >= 10:
            conditions.append("substr(COALESCE(ap.fecha, ''), 1, 10) <= ?")
            params.append(d_to[:10])

        # Solo bienes con más de 1 foto (agrupación rápida con índice)
        if self.filter_multi_only_var.get():
            conditions.append("""(
                ap.asset_id IN (
                    SELECT asset_id FROM asset_photos
                    WHERE deleted_at IS NULL AND asset_id IS NOT NULL AND asset_id != 0
                    GROUP BY asset_id HAVING COUNT(*) > 1
                )
                OR
                ((ap.asset_id IS NULL OR ap.asset_id = 0) AND ap.codigo_interno IN (
                    SELECT codigo_interno FROM asset_photos
                    WHERE deleted_at IS NULL AND codigo_interno IS NOT NULL AND TRIM(codigo_interno) != ''
                    GROUP BY codigo_interno HAVING COUNT(*) > 1
                ))
            )""")

        return " WHERE " + " AND ".join(conditions), params

    def cargar_pagina(self, numero_pagina):
        """Consulta SQLite paginada ultrarrápida, actualiza KPIs, Tabla o Galería y controles."""
        self._actualizar_chips_filtros()
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()

            joins_sql, has_assets, has_inv, ubi_expr, pers_expr, est_expr, has_bienes = self._build_joins_sql()
            where_sql, params = self._construir_where(has_assets, has_inv, ubi_expr, pers_expr, est_expr, has_bienes)
            order_sql = self._sort_label_to_sql.get(self.sort_var.get(), "ap.id DESC")
            if not has_assets and "ast." in order_sql:
                order_sql = "ap.id DESC"

            cod_int_expr = "COALESCE(NULLIF(TRIM(ap.codigo_interno), ''), ast.codigo_interno, '')" if has_assets else "COALESCE(ap.codigo_interno, '')"
            if has_assets and has_bienes:
                cod_pat_expr = "COALESCE(NULLIF(TRIM(ast.codigo_patrimonial), ''), b.CodPat, '')"
                den_expr = "COALESCE(NULLIF(TRIM(ast.denominacion), ''), b.DenBien, 'Bien sin denominación')"
            elif has_assets:
                cod_pat_expr = "COALESCE(ast.codigo_patrimonial, '')"
                den_expr = "COALESCE(ast.denominacion, 'Bien sin denominación')"
            else:
                cod_pat_expr = "''"
                den_expr = "'Bien sin denominación'"

            ubi_sel = ubi_expr if ubi_expr else "''"
            pers_sel = pers_expr if pers_expr else "''"
            marca_expr = "COALESCE(NULLIF(TRIM(ir.marca), ''), ast.marca, '')" if (has_inv and has_assets and "marca" in self._inv_cols and "marca" in self._assets_cols) else (
                "COALESCE(ast.marca, '')" if (has_assets and "marca" in self._assets_cols) else "''"
            )
            modelo_expr = "COALESCE(NULLIF(TRIM(ir.modelo), ''), ast.modelo, '')" if (has_inv and has_assets and "modelo" in self._inv_cols and "modelo" in self._assets_cols) else (
                "COALESCE(ast.modelo, '')" if (has_assets and "modelo" in self._assets_cols) else "''"
            )

            origin_f = self.filter_origin_var.get() if self.search_mode.get() == "advanced" else "Todos"

            kpi_row = cur.execute(f"""
                SELECT
                    COUNT(*),
                    SUM(CASE WHEN COALESCE(ap.sincronizado, 0) = 1 THEN 1 ELSE 0 END),
                    SUM(CASE WHEN COALESCE(ap.sincronizado, 0) = 0 THEN 1 ELSE 0 END)
                {joins_sql}
                {where_sql}
            """, params).fetchone()
            tot_sql = int(kpi_row[0] or 0)
            sync_sql = int(kpi_row[1] or 0)
            pend_sql = int(kpi_row[2] or 0)

            self.page_size = int(self.page_size_var.get())

            select_cols = f"""
                SELECT
                    ap.id,
                    {cod_int_expr},
                    {cod_pat_expr},
                    {den_expr},
                    COALESCE(ap.ruta_foto, ''),
                    COALESCE(ap.fecha, ''),
                    COALESCE(ap.sincronizado, 0),
                    COALESCE(ap.asset_id, 0),
                    {ubi_sel},
                    {pers_sel},
                    {marca_expr},
                    {modelo_expr}
                {joins_sql}
                {where_sql}
                ORDER BY {order_sql}
            """

            if origin_f == "Todos":
                self.total_records = tot_sql
                self.total_pages = max(1, math.ceil(self.total_records / self.page_size))
                numero_pagina = max(1, min(numero_pagina, self.total_pages))
                self.page_current = numero_pagina
                offset = (self.page_current - 1) * self.page_size
                cur.execute(select_cols + " LIMIT ? OFFSET ?", params + [self.page_size, offset])
                raw_rows = cur.fetchall()
            else:
                want_local = (origin_f == "Local")
                cur.execute(select_cols, params)
                matched = [r for r in cur.fetchall() if self._esta_en_disco_rapido(r[4]) == want_local]
                self.total_records = len(matched)
                sync_sql = sum(1 for r in matched if r[6] == 1)
                pend_sql = self.total_records - sync_sql
                self.total_pages = max(1, math.ceil(self.total_records / self.page_size))
                numero_pagina = max(1, min(numero_pagina, self.total_pages))
                self.page_current = numero_pagina
                offset = (self.page_current - 1) * self.page_size
                raw_rows = matched[offset:offset + self.page_size]

            # Si se buscó un código específico y no hay fotos en asset_photos, verificar si el bien existe en `assets`
            no_photo_assets = []
            q_search = self.search_var.get().strip()
            if self.total_records == 0 and q_search and has_assets:
                no_photo_assets = self._buscar_bienes_sin_foto(cur, q_search, ubi_sel, pers_sel, marca_expr, modelo_expr)

            conn.close()

            # Enriquecer nombres de oficina y responsable en O(1) para las filas de la página actual
            self._current_page_data = []
            source_rows = raw_rows if raw_rows else no_photo_assets
            for r in source_rows:
                ubi_c = str(r[8] or "").strip()
                per_c = str(r[9] or "").strip().lstrip("'")
                ofi_name = self._loc_code_to_ofi.get(ubi_c, ubi_c if ubi_c not in ("", "0") else "")
                resp_name = self._pers_code_to_name.get(per_c, per_c if per_c not in ("", "0") else "")
                self._current_page_data.append(
                    (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], ofi_name, resp_name, r[10], r[11])
                )

            self.page_input_var.set(str(self.page_current))
            self._poblar_tabla_actual()
            if self.view_mode.get() == "gallery":
                self._render_galeria_actual()

            if no_photo_assets and self._current_page_data:
                # Auto-seleccionar el bien encontrado sin foto para mostrar claramente su aviso en el visor
                first_np = self._row_to_dict(self._current_page_data[0])
                if self.tree.exists(str(first_np["id"])):
                    self.tree.selection_set(str(first_np["id"]))
                self.current_selected_photo = first_np
                self._actualizar_visor(first_np)
            elif self.total_records == 0 and q_search:
                self.current_selected_photo = None
                self._current_image_path = None
                self.lbl_den.config(text=f"❌ Sin resultados para «{q_search}»")
                self.lbl_codes.config(text="Cód. Patrimonial: —   |   Cód. Interno: —")
                self.lbl_meta_extra.config(text="Oficina: —   •   Responsable: —")
                self.lbl_path.config(text=f"Base de datos activa: {os.path.basename(self.db_path)}")
                self.lbl_filmstrip.config(text="🎞️ Fotos de este bien (0)")
                for w in self.f_filmstrip_items.winfo_children():
                    w.destroy()
                self._mostrar_mensaje_canvas(
                    f"❌  No se encontró ningún bien ni fotografía con «{q_search}»\n"
                    f"en la base de datos local ({os.path.basename(self.db_path)})."
                )

            desde = offset + 1 if self.total_records > 0 else 0
            hasta = min(offset + len(raw_rows), self.total_records)
            self.lbl_pages_total.config(text=f"de {self.total_pages}")
            if no_photo_assets:
                self.lbl_page_info.config(text=f"Bien encontrado sin fotografía local ({len(no_photo_assets)})")
            else:
                self.lbl_page_info.config(text=f"Mostrando {desde}–{hasta} de {self.total_records:,}")
            self.lbl_global_count.config(text=f"📷 Total: {self.total_records:,}")
            self.lbl_kpi_sync.config(text=f"✅ Sync: {sync_sql:,}")
            self.lbl_kpi_pend.config(text=f"⏳ Pend: {pend_sql:,}")

            self.btn_first.config(state="normal" if self.page_current > 1 else "disabled")
            self.btn_prev.config(state="normal" if self.page_current > 1 else "disabled")
            self.btn_next.config(state="normal" if self.page_current < self.total_pages else "disabled")
            self.btn_last.config(state="normal" if self.page_current < self.total_pages else "disabled")

        except Exception as e:
            mb.showerror("Error al cargar fotos", f"No se pudo consultar asset_photos:\n{e}", parent=self)

    def _buscar_bienes_sin_foto(self, cur, query, ubi_sel, pers_sel, marca_expr, modelo_expr):
        """Si la búsqueda no devolvió fotos en `asset_photos`, verifica si el bien existe en `assets`."""
        try:
            q_noz = query.lstrip("0") if query.isdigit() else ""
            criterio = self.search_field_var.get()
            p = []
            parts = []

            def _eq_ast(col):
                if q_noz:
                    p.extend([query, q_noz])
                    return f"(TRIM(COALESCE(CAST({col} AS TEXT), '')) = ? OR LTRIM(TRIM(COALESCE(CAST({col} AS TEXT), '')), '0') = ?)"
                p.append(query)
                return f"TRIM(COALESCE(CAST({col} AS TEXT), '')) = ?"

            if criterio == "Cód. Interno (Estricto)":
                parts.append(_eq_ast("ast.codigo_interno"))
            elif criterio == "Cód. Patrimonial (Estricto)":
                parts.append(_eq_ast("ast.codigo_patrimonial"))
            elif criterio == "ID Asset":
                parts.append("CAST(ast.id AS TEXT) = ?")
                p.append(query)
            elif criterio == "Denominación (Contiene)":
                parts.append("ast.denominacion LIKE ?")
                p.append(f"%{query}%")
            else:
                parts.append(_eq_ast("ast.codigo_interno"))
                parts.append(_eq_ast("ast.codigo_patrimonial"))

            inv_join = "LEFT JOIN inventory_records ir ON ir.id = ast.id" if "inventory_records" in self._tables else ""
            where_ast = "WHERE ast.deleted_at IS NULL AND (" + " OR ".join(parts) + ")"
            rows = cur.execute(f"""
                SELECT
                    -ast.id,
                    COALESCE(CAST(ast.codigo_interno AS TEXT), ''),
                    COALESCE(CAST(ast.codigo_patrimonial AS TEXT), ''),
                    COALESCE(ast.denominacion, 'Bien sin denominación'),
                    '',
                    '',
                    -1,
                    ast.id,
                    {ubi_sel},
                    {pers_sel},
                    {marca_expr},
                    {modelo_expr}
                FROM assets ast
                {inv_join}
                {where_ast}
                LIMIT 20
            """, p).fetchall()
            return rows
        except Exception:
            return []

    def _poblar_tabla_actual(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        for idx, row in enumerate(self._current_page_data, 1):
            photo_id, cod_int, cod_pat, den, ruta, fecha, sinc, _aid, ofi, _resp, _mar, _mod = row
            if photo_id < 0 or sinc == -1:
                self.tree.insert(
                    "",
                    "end",
                    iid=str(photo_id),
                    tags=("no_photo",),
                    values=("—", cod_int, cod_pat, den, ofi, "—", "📷 Sin foto", "(sin fotografía local)"),
                )
                continue
            en_disco = self._esta_en_disco_rapido(ruta)
            sinc_txt = ("✅" if sinc == 1 else "⏳") + (" 💾" if en_disco else " ☁️")
            fecha_corta = str(fecha)[:10] if fecha else ""
            tag = "pending" if sinc == 0 else ("odd" if idx % 2 == 1 else "even")
            self.tree.insert(
                "",
                "end",
                iid=str(photo_id),
                tags=(tag,),
                values=(
                    photo_id,
                    cod_int,
                    cod_pat,
                    den,
                    ofi,
                    fecha_corta,
                    sinc_txt,
                    os.path.basename(ruta) if ruta else "",
                ),
            )

    def _row_to_dict(self, row):
        return {
            "id": row[0],
            "codigo_interno": row[1],
            "cod_patrimonial": row[2],
            "denominacion": row[3],
            "ruta_foto": row[4],
            "fecha": row[5],
            "sincronizado": row[6],
            "asset_id": row[7],
            "oficina": row[8],
            "responsable": row[9],
            "marca": row[10],
            "modelo": row[11],
        }

    # -------------------------------------------------------------------------
    # VISTA GALERÍA DE MINIATURAS (OPCIÓN 3 — ASÍNCRONA SIN CONGELAR UI)
    # -------------------------------------------------------------------------
    def _render_galeria_actual(self):
        self._gallery_gen_id += 1
        gen_id = self._gallery_gen_id

        for w in self.gal_inner.winfo_children():
            w.destroy()
        self._gallery_tk_refs.clear()
        self._gallery_cards.clear()

        if not self._current_page_data:
            tk.Label(
                self.gal_inner,
                text="No hay fotografías que coincidan con los filtros actuales.",
                bg="#f8fafc",
                fg="#64748b",
                font=("Segoe UI", 10),
                pady=30,
            ).pack()
            return

        cw = max(self.gal_canvas.winfo_width(), 480)
        cols = max(2, min(4, cw // 168))
        for c in range(cols):
            self.gal_inner.columnconfigure(c, weight=1)

        sel_id = self.current_selected_photo["id"] if self.current_selected_photo else None
        pending_load = []

        for idx, row in enumerate(self._current_page_data):
            data = self._row_to_dict(row)
            pid = data["id"]
            r, c = divmod(idx, cols)
            is_sel = (pid == sel_id)

            card = tk.Frame(
                self.gal_inner,
                bg=BRAND_RED_SOFT if is_sel else "#ffffff",
                highlightthickness=2 if is_sel else 1,
                highlightbackground=BRAND_RED if is_sel else "#e2e8f0",
                padx=5,
                pady=5,
                cursor="hand2",
            )
            card.grid(row=r, column=c, padx=4, pady=4, sticky="nsew")
            self._gallery_cards[pid] = card

            is_no_photo = (pid < 0 or data["sincronizado"] == -1)
            en_disco = False if is_no_photo else self._esta_en_disco_rapido(data["ruta_foto"])
            lbl_img = tk.Label(
                card,
                bg="#0f172a" if en_disco else ("#fef2f2" if is_no_photo else "#e2e8f0"),
                fg="#94a3b8" if en_disco else (BRAND_RED_DARK if is_no_photo else "#475569"),
                text="⏳" if en_disco else ("📷\nSin foto local" if is_no_photo else "☁️\nEn servidor"),
                font=("Segoe UI", 8, "bold"),
                width=18,
                height=6,
            )
            lbl_img.pack(fill="x", pady=(0, 4))

            sync_ic = "📷" if is_no_photo else ("✅" if data["sincronizado"] == 1 else "⏳")
            lbl_top = tk.Label(
                card,
                text=f"{sync_ic} INT: {data['codigo_interno'] or 'S/C'}",
                bg=card["bg"],
                fg=BRAND_RED_DARK if is_sel else "#0f172a",
                font=("Segoe UI", 8, "bold"),
                anchor="w",
            )
            lbl_top.pack(fill="x")

            den_short = (data["denominacion"] or "")[:28]
            lbl_sub = tk.Label(
                card,
                text=den_short,
                bg=card["bg"],
                fg="#475569",
                font=("Segoe UI", 7),
                anchor="w",
            )
            lbl_sub.pack(fill="x")

            for w in (card, lbl_img, lbl_top, lbl_sub):
                w.bind("<Button-1>", lambda _e, d=data: self._seleccionar_desde_galeria(d))
                w.bind("<Double-1>", lambda _e, d=data: (self._seleccionar_desde_galeria(d), self.ver_pantalla_completa()))

            if en_disco:
                local_p = self._resolver_ruta_local(data["ruta_foto"])
                if local_p:
                    cached = self._thumb_cache.get(local_p)
                    if cached is not None:
                        ph = ImageTk.PhotoImage(cached)
                        self._gallery_tk_refs.append(ph)
                        lbl_img.configure(image=ph, text="", width=0, height=0)
                    else:
                        pending_load.append((local_p, lbl_img))

        if pending_load:
            threading.Thread(
                target=self._hilo_cargar_miniaturas_galeria,
                args=(gen_id, pending_load),
                daemon=True,
            ).start()

    def _hilo_cargar_miniaturas_galeria(self, gen_id, items):
        for path, lbl_widget in items:
            if gen_id != self._gallery_gen_id:
                return
            try:
                with Image.open(path) as raw:
                    im = ImageOps.exif_transpose(raw).convert("RGB")
                    im.thumbnail((148, 108), Image.Resampling.LANCZOS)
                self._thumb_cache[path] = im
                if len(self._thumb_cache) > 320:
                    self._thumb_cache.popitem(last=False)

                def _apply(w=lbl_widget, pil_im=im, gid=gen_id):
                    if gid != self._gallery_gen_id or not w.winfo_exists():
                        return
                    ph = ImageTk.PhotoImage(pil_im)
                    self._gallery_tk_refs.append(ph)
                    w.configure(image=ph, text="", width=0, height=0)

                self._safe_after(_apply)
            except Exception:
                pass

    def _seleccionar_desde_galeria(self, photo_data):
        pid = photo_data["id"]
        # Resaltar tarjeta activa
        for cid, card in self._gallery_cards.items():
            if not card.winfo_exists():
                continue
            is_sel = (cid == pid)
            bg = BRAND_RED_SOFT if is_sel else "#ffffff"
            card.configure(bg=bg, highlightthickness=2 if is_sel else 1, highlightbackground=BRAND_RED if is_sel else "#e2e8f0")
            for ch in card.winfo_children():
                if isinstance(ch, tk.Label) and not ch.cget("image") and ch.cget("bg") not in ("#0f172a", "#e2e8f0"):
                    ch.configure(bg=bg)
        # Sincronizar selección en la tabla también
        if self.tree.exists(str(pid)):
            self.tree.selection_set(str(pid))
            self.tree.see(str(pid))
        self.current_selected_photo = photo_data
        self._actualizar_visor(photo_data)

    # -------------------------------------------------------------------------
    # PAGINACIÓN Y NAVEGACIÓN
    # -------------------------------------------------------------------------
    def aplicar_filtros(self):
        self.cargar_pagina(1)

    def ir_primera_pagina(self):
        self.cargar_pagina(1)

    def ir_ultima_pagina(self):
        self.cargar_pagina(self.total_pages)

    def pagina_anterior(self):
        if self.page_current > 1:
            self.cargar_pagina(self.page_current - 1)

    def pagina_siguiente(self):
        if self.page_current < self.total_pages:
            self.cargar_pagina(self.page_current + 1)

    def _ir_a_pagina_escrita(self):
        try:
            pag = int(self.page_input_var.get().strip())
            self.cargar_pagina(pag)
        except ValueError:
            self.page_input_var.set(str(self.page_current))

    def _on_change_page_size(self, _e=None):
        self.cargar_pagina(1)

    def _navegar_foto(self, delta):
        if not self._current_page_data:
            return
        ids = [r[0] for r in self._current_page_data]
        if self.current_selected_photo and self.current_selected_photo["id"] in ids:
            idx = ids.index(self.current_selected_photo["id"])
            nxt = max(0, min(len(ids) - 1, idx + delta))
        else:
            nxt = 0
        data = self._row_to_dict(self._current_page_data[nxt])
        if self.view_mode.get() == "gallery":
            self._seleccionar_desde_galeria(data)
        else:
            self.tree.selection_set(str(data["id"]))
            self.tree.see(str(data["id"]))
            self.current_selected_photo = data
            self._actualizar_visor(data)

    # -------------------------------------------------------------------------
    # SELECCIÓN, VISOR CON ZOOM Y TIRA DE MINIATURAS DEL MISMO BIEN (FILMSTRIP)
    # -------------------------------------------------------------------------
    def _on_tree_select(self, _event=None):
        selected = self.tree.selection()
        if not selected:
            return
        photo_id = int(selected[0])
        for row in self._current_page_data:
            if row[0] == photo_id:
                self.current_selected_photo = self._row_to_dict(row)
                self._actualizar_visor(self.current_selected_photo)
                break

    def _actualizar_visor(self, photo_data):
        self._viewer_fit_mode = True
        self._viewer_zoom = 1.0
        self._viewer_rot = 0
        self.lbl_zoom_pct.config(text="Ajustar")

        self.lbl_den.config(text=f"📦  {photo_data['denominacion']}")
        if photo_data.get("id", 0) < 0 or photo_data.get("sincronizado") == -1:
            sync_badge = "📷 Sin fotografía local"
        else:
            sync_badge = "✅ Sincronizado" if photo_data.get("sincronizado") == 1 else "⏳ Pendiente"
        mm_txt = " ".join(p for p in (photo_data.get("marca", ""), photo_data.get("modelo", "")) if p).strip()
        mm_part = f"   |   {mm_txt}" if mm_txt else ""
        self.lbl_codes.config(
            text=f"Cód. Patrimonial: {photo_data['cod_patrimonial'] or 'S/C'}   |   "
                 f"Cód. Interno: {photo_data['codigo_interno'] or 'S/C'}   |   {sync_badge}{mm_part}"
        )
        ofi = photo_data.get("oficina") or "—"
        resp = photo_data.get("responsable") or "—"
        self.lbl_meta_extra.config(text=f"Oficina: {ofi}   •   Responsable: {resp}")
        ruta = photo_data["ruta_foto"]
        fecha = photo_data.get("fecha") or "—"
        self.lbl_path.config(text=f"Archivo: {ruta or '(sin archivo)'}   •   Fecha: {fecha}")

        self._current_tk_img = None
        self._current_image_path = None
        self._cargar_filmstrip_bien(photo_data)

        if photo_data.get("id", 0) < 0 or photo_data.get("sincronizado") == -1:
            aid = photo_data.get("asset_id") or "—"
            self._mostrar_mensaje_canvas(
                f"📷  Este bien SÍ existe en la base de datos (ID Asset: {aid}),\n"
                f"pero aún NO tiene fotografías registradas en {os.path.basename(self.db_path)}.\n\n"
                "• Si ya existe foto en otro dispositivo, ejecuta Sincronización.\n"
                "• O haz clic en '➕ Asociar Foto' para vincular una fotografía ahora."
            )
            return

        archivo_local = self._resolver_ruta_local(ruta)
        if archivo_local and os.path.exists(archivo_local):
            self._mostrar_imagen_en_label(archivo_local)
        else:
            if ruta and str(ruta).strip():
                self._mostrar_mensaje_canvas("⬇️  Descargando fotografía desde el servidor...")
                threading.Thread(target=self._hilo_descargar_foto, args=(ruta,), daemon=True).start()
            else:
                self._mostrar_mensaje_canvas("📷  Sin fotografía asignada")

    def _cargar_filmstrip_bien(self, photo_data):
        """Muestra la tira inferior con todas las fotografías asociadas al mismo activo."""
        for w in self.f_filmstrip_items.winfo_children():
            w.destroy()
        self._filmstrip_tk_refs.clear()

        asset_id = photo_data.get("asset_id") or 0
        cod_int = str(photo_data.get("codigo_interno") or "").strip()
        active_pid = photo_data["id"]

        siblings = []
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            if asset_id:
                siblings = cur.execute("""
                    SELECT id, COALESCE(ruta_foto, ''), COALESCE(fecha, ''), COALESCE(sincronizado, 0)
                    FROM asset_photos
                    WHERE deleted_at IS NULL AND asset_id = ?
                    ORDER BY id ASC
                    LIMIT 12
                """, (asset_id,)).fetchall()
            elif cod_int:
                siblings = cur.execute("""
                    SELECT id, COALESCE(ruta_foto, ''), COALESCE(fecha, ''), COALESCE(sincronizado, 0)
                    FROM asset_photos
                    WHERE deleted_at IS NULL AND codigo_interno = ?
                    ORDER BY id ASC
                    LIMIT 12
                """, (cod_int,)).fetchall()
            conn.close()
        except Exception:
            siblings = []

        self.lbl_filmstrip.config(text=f"🎞️ Fotos de este bien ({len(siblings)})")
        if not siblings:
            return

        for idx, (sid, sruta, sfecha, ssinc) in enumerate(siblings, 1):
            is_cur = (sid == active_pid)
            tile = tk.Frame(
                self.f_filmstrip_items,
                bg=BRAND_RED_SOFT if is_cur else "#ffffff",
                highlightthickness=2 if is_cur else 1,
                highlightbackground=BRAND_RED if is_cur else "#cbd5e1",
                padx=3,
                pady=2,
                cursor="hand2",
            )
            tile.pack(side="left", padx=3)

            local_p = self._resolver_ruta_local(sruta)
            if local_p and os.path.exists(local_p):
                try:
                    cached = self._thumb_cache.get(local_p)
                    if cached is None:
                        with Image.open(local_p) as raw:
                            cached = ImageOps.exif_transpose(raw).convert("RGB")
                            cached.thumbnail((148, 108), Image.Resampling.LANCZOS)
                        self._thumb_cache[local_p] = cached
                    mini = cached.copy()
                    mini.thumbnail((56, 42), Image.Resampling.LANCZOS)
                    ph = ImageTk.PhotoImage(mini)
                    self._filmstrip_tk_refs.append(ph)
                    lbl_t = tk.Label(tile, image=ph, bg=tile["bg"])
                except Exception:
                    lbl_t = tk.Label(tile, text=f"#{idx}", width=7, height=2, bg="#e2e8f0", font=("Segoe UI", 8, "bold"))
            else:
                lbl_t = tk.Label(tile, text=f"☁️ #{idx}", width=7, height=2, bg="#e2e8f0", fg="#475569", font=("Segoe UI", 7, "bold"))
            lbl_t.pack()

            lbl_n = tk.Label(tile, text=f"Foto {idx}", bg=tile["bg"], fg=BRAND_RED_DARK if is_cur else "#334155", font=("Segoe UI", 7, "bold"))
            lbl_n.pack()

            sib_dict = dict(photo_data)
            sib_dict.update({"id": sid, "ruta_foto": sruta, "fecha": sfecha, "sincronizado": ssinc})
            for w in (tile, lbl_t, lbl_n):
                w.bind("<Button-1>", lambda _e, sd=sib_dict: self._seleccionar_hermana(sd))

    def _seleccionar_hermana(self, sib_dict):
        self.current_selected_photo = sib_dict
        if self.tree.exists(str(sib_dict["id"])):
            self.tree.selection_set(str(sib_dict["id"]))
        self._actualizar_visor(sib_dict)

    def _resolver_ruta_local(self, ruta):
        if not ruta:
            return None
        ruta_clean = str(ruta).replace("\\", "/")
        if os.path.isabs(ruta) and os.path.exists(ruta):
            return ruta
        nombre = os.path.basename(ruta_clean)
        candidatos = [
            os.path.join(self.photos_dir, nombre),
            os.path.join(self.photos_dir, ruta_clean),
            os.path.join(self.photos_dir, f"code_{nombre}"),
            os.path.join(self.photos_dir, "photos", nombre),
            os.path.join(self.photos_dir, "uploads", "photos", nombre),
        ]
        for c in candidatos:
            if os.path.exists(c):
                return c
        return None

    def _mostrar_mensaje_canvas(self, texto):
        self.img_canvas.delete("all")
        cw = max(self.img_canvas.winfo_width(), 320)
        ch = max(self.img_canvas.winfo_height(), 240)
        self.img_canvas.create_text(cw // 2, ch // 2, text=texto, fill="#94a3b8", font=("Segoe UI", 10), justify="center")

    def _mostrar_imagen_en_label(self, path_img):
        self._current_image_path = path_img
        self._render_imagen_actual()

    def _ajustar_zoom(self, delta):
        if not self._current_image_path:
            return
        if self._viewer_fit_mode:
            self._viewer_zoom = 1.0
            self._viewer_fit_mode = False
        self._viewer_zoom = max(0.35, min(3.5, self._viewer_zoom + delta))
        self.lbl_zoom_pct.config(text=f"{int(round(self._viewer_zoom * 100))}%")
        self._render_imagen_actual()

    def _reset_zoom_ajustar(self):
        self._viewer_fit_mode = True
        self._viewer_zoom = 1.0
        self.lbl_zoom_pct.config(text="Ajustar")
        self._render_imagen_actual()

    def _rotar_vista(self):
        if not self._current_image_path:
            return
        self._viewer_rot = (self._viewer_rot + 90) % 360
        self._render_imagen_actual()

    def _on_viewer_wheel(self, event):
        if not self._current_image_path:
            return
        self._ajustar_zoom(0.20 if event.delta > 0 else -0.20)

    def _render_imagen_actual(self):
        if not self._current_image_path or not os.path.exists(self._current_image_path):
            return
        try:
            self.frame_img_container.update_idletasks()
            cw = max(220, self.img_canvas.winfo_width())
            ch = max(180, self.img_canvas.winfo_height())

            with Image.open(self._current_image_path) as raw:
                im = ImageOps.exif_transpose(raw).convert("RGB")
                if self._viewer_rot in (90, 180, 270):
                    im = im.rotate(-self._viewer_rot, expand=True)

                if self._viewer_fit_mode:
                    im.thumbnail((cw - 16, ch - 16), Image.Resampling.LANCZOS)
                else:
                    # Escala base respecto a tamaño ajustado * factor zoom
                    base_scale = min((cw - 16) / max(im.width, 1), (ch - 16) / max(im.height, 1))
                    nw = max(40, int(im.width * base_scale * self._viewer_zoom))
                    nh = max(40, int(im.height * base_scale * self._viewer_zoom))
                    im = im.resize((nw, nh), Image.Resampling.LANCZOS)

                self._current_tk_img = ImageTk.PhotoImage(im)
                self.img_canvas.delete("all")
                cx = max(cw // 2, im.width // 2 + 12)
                cy = max(ch // 2, im.height // 2 + 12)
                self.img_canvas.create_image(cx, cy, image=self._current_tk_img, anchor="center")
                self.img_canvas.configure(scrollregion=(0, 0, max(cw, im.width + 24), max(ch, im.height + 24)))
        except Exception as e:
            self._mostrar_mensaje_canvas(f"❌  Error al abrir imagen:\n{e}")

    def _on_container_resize(self, _event=None):
        if not self._current_image_path:
            return
        if self._resize_job:
            try:
                self.after_cancel(self._resize_job)
            except Exception:
                pass
        self._resize_job = self.after(90, self._render_imagen_actual)

    def _safe_after(self, fn):
        """Ejecuta `fn` en el hilo principal de Tkinter solo si la ventana sigue abierta."""
        try:
            if self.winfo_exists():
                self.after(0, fn)
        except Exception:
            pass

    def _hilo_descargar_foto(self, ruta_remota):
        try:
            url = self.api_client.get_photo_url(ruta_remota)
            if not url:
                return
            nombre_archivo = os.path.basename(str(ruta_remota).replace("\\", "/"))
            destino = os.path.join(self.photos_dir, nombre_archivo)

            import urllib.request

            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AcontarSoft/1.0"},
            )
            with urllib.request.urlopen(req, timeout=15) as response, open(destino, "wb") as out_file:
                out_file.write(response.read())

            if os.path.exists(destino) and os.path.getsize(destino) > 0:
                self._local_files_set.add(nombre_archivo.lower())
                self._safe_after(lambda: self._mostrar_imagen_en_label(destino))
            else:
                self._safe_after(lambda: self._mostrar_mensaje_canvas("📷  Imagen vacía recibida del servidor"))
        except Exception as e:
            self._safe_after(lambda err=e: self._mostrar_mensaje_canvas(f"📷  Foto en servidor no descargada:\n{err}"))

    # -------------------------------------------------------------------------
    # PANTALLA COMPLETA Y OPERACIONES SOBRE ARCHIVOS / SERVIDOR
    # -------------------------------------------------------------------------
    def ver_pantalla_completa(self):
        if not self._current_image_path or not os.path.exists(self._current_image_path):
            mb.showinfo("Información", "Por favor seleccione una fotografía descargada primero.", parent=self)
            return

        top = tk.Toplevel(self)
        titulo = "Fotografía en Pantalla Completa"
        if self.current_selected_photo:
            titulo = (
                f"📷 {self.current_selected_photo.get('denominacion', '')}  —  "
                f"Cód. Int: {self.current_selected_photo.get('codigo_interno', '')}  |  "
                f"Cód. Pat: {self.current_selected_photo.get('cod_patrimonial', '')}"
            )
        top.title(titulo)
        top.geometry("1024x720")
        try:
            top.state("zoomed")
        except Exception:
            pass
        top.configure(bg="#0f172a")

        bar_top = tk.Frame(top, bg="#1e293b", height=42)
        bar_top.pack(fill="x")
        tk.Label(bar_top, text=titulo, bg="#1e293b", fg="#f8fafc", font=("Segoe UI", 10, "bold")).pack(side="left", padx=14, pady=8)
        ttk.Button(bar_top, text="✕ Cerrar (Esc)", command=top.destroy).pack(side="right", padx=12, pady=6)
        top.bind("<Escape>", lambda _e: top.destroy())

        lbl_full = tk.Label(top, bg="#0f172a")
        lbl_full.pack(fill="both", expand=True)

        def _render_full(_event=None):
            try:
                top.update_idletasks()
                w = max(300, top.winfo_width() - 24)
                h = max(200, top.winfo_height() - 60)
                with Image.open(self._current_image_path) as img:
                    im = ImageOps.exif_transpose(img).copy()
                    if self._viewer_rot in (90, 180, 270):
                        im = im.rotate(-self._viewer_rot, expand=True)
                    im.thumbnail((w, h), Image.Resampling.LANCZOS)
                    top._tk_img = ImageTk.PhotoImage(im)
                    lbl_full.config(image=top._tk_img)
            except Exception as e:
                lbl_full.config(text=f"Error al abrir imagen: {e}", fg="#f8fafc")

        top.bind("<Configure>", lambda _e: top.after(80, _render_full))
        top.after(50, _render_full)

    def abrir_en_visor_sistema(self):
        if not self.current_selected_photo:
            mb.showinfo("Información", "Por favor seleccione una fotografía primero.", parent=self)
            return
        ruta = self._resolver_ruta_local(self.current_selected_photo["ruta_foto"])
        if ruta and os.path.exists(ruta):
            try:
                os.startfile(ruta)
            except Exception as e:
                mb.showerror("Error", f"No se pudo abrir el visor del sistema: {e}", parent=self)
        else:
            mb.showwarning("Atención", "El archivo de imagen no se encuentra en el disco local.", parent=self)

    def abrir_carpeta_fotos(self):
        try:
            os.startfile(self.photos_dir)
        except Exception as e:
            mb.showerror("Error", f"No se pudo abrir la carpeta: {e}", parent=self)

    def dialogo_asociar_foto(self):
        archivo = filedialog.askopenfilename(
            title="Seleccionar Fotografía de Activo",
            filetypes=[("Imágenes", "*.jpg;*.jpeg;*.png"), ("Todos los archivos", "*.*")],
            parent=self,
        )
        if not archivo:
            return

        win_input = tk.Toplevel(self)
        win_input.title("Asociar Fotografía a Bien")
        win_input.geometry("420x235")
        win_input.resizable(False, False)
        win_input.configure(bg="#f8fafc")
        win_input.transient(self)
        win_input.grab_set()

        win_input.update_idletasks()
        x = (win_input.winfo_screenwidth() - 420) // 2
        y = (win_input.winfo_screenheight() - 235) // 2
        win_input.geometry(f"420x235+{x}+{y}")

        cod_default = self.current_selected_photo["codigo_interno"] if self.current_selected_photo else ""
        v_cod = tk.StringVar(value=cod_default)

        card = ttk.LabelFrame(win_input, text=" 📎 Vincular Imagen a Activo ", style="Photos.TLabelframe", padding=14)
        card.pack(fill="both", expand=True, padx=12, pady=12)

        ttk.Label(card, text="Archivo seleccionado:", font=("Segoe UI", 8)).pack(anchor="w")
        ttk.Label(card, text=os.path.basename(archivo), font=("Segoe UI", 9, "bold"), foreground="#1e293b").pack(anchor="w", pady=(0, 10))

        ttk.Label(card, text="Código Interno o Patrimonial del Bien:", font=("Segoe UI", 9)).pack(anchor="w", pady=(0, 4))
        etr_cod = ttk.Entry(card, textvariable=v_cod, width=32, font=("Segoe UI", 9))
        etr_cod.pack(fill="x", pady=(0, 12))
        etr_cod.focus_set()

        def _guardar_asociacion():
            codigo = v_cod.get().strip()
            if not codigo:
                mb.showwarning("Atención", "Ingrese el código del bien.", parent=win_input)
                return
            try:
                nombre_destino = f"code_{codigo}_{os.path.basename(archivo)}"
                ruta_final = os.path.join(self.photos_dir, nombre_destino)
                shutil.copy2(archivo, ruta_final)
                self._local_files_set.add(nombre_destino.lower())

                conn = sqlite3.connect(self.db_path)
                cur = conn.cursor()
                row_ast = None
                if "assets" in self._tables:
                    cur.execute(
                        "SELECT id, codigo_interno FROM assets WHERE codigo_interno = ? OR codigo_patrimonial = ? LIMIT 1",
                        (codigo, codigo),
                    )
                    row_ast = cur.fetchone()
                asset_id = row_ast[0] if row_ast else None
                cod_int = row_ast[1] if row_ast else codigo

                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cur.execute(
                    """
                    INSERT INTO asset_photos (
                        asset_id, codigo_interno, ruta_foto, fecha, sincronizado, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 0, ?, ?)
                    """,
                    (asset_id, cod_int, nombre_destino, now_str, now_str, now_str),
                )
                conn.commit()
                conn.close()

                win_input.destroy()
                mb.showinfo("Éxito", "Fotografía asociada correctamente a asset_photos.", parent=self)
                self.cargar_pagina(1)
            except Exception as e:
                mb.showerror("Error", f"No se pudo guardar la fotografía:\n{e}", parent=win_input)

        etr_cod.bind("<Return>", lambda _e: _guardar_asociacion())
        ttk.Button(card, text="💾 Guardar Asociación", command=_guardar_asociacion).pack(fill="x")

    def subir_foto_al_servidor(self):
        if not self.current_selected_photo:
            mb.showinfo("Información", "Seleccione una foto para subir.", parent=self)
            return

        photo = self.current_selected_photo
        if photo["id"] < 0 or photo["sincronizado"] == -1:
            mb.showinfo("Sin fotografía", "Este bien aún no tiene una fotografía asociada.\nUsa '➕ Asociar Foto' primero.", parent=self)
            return
        if photo["sincronizado"] == 1:
            mb.showinfo("Información", "Esta fotografía ya figura como sincronizada en el servidor.", parent=self)
            return

        archivo_local = self._resolver_ruta_local(photo["ruta_foto"])
        if not archivo_local or not os.path.exists(archivo_local):
            mb.showerror("Error", "No se encontró el archivo local para subir.", parent=self)
            return

        def _hilo_subida():
            try:
                conn = sqlite3.connect(self.db_path)
                cur = conn.cursor()
                cur.execute(
                    "SELECT id FROM inventory_records WHERE codigo_interno = ? OR codigo_patrimonial = ? LIMIT 1",
                    (photo["codigo_interno"], photo["cod_patrimonial"]),
                )
                row_inv = cur.fetchone()
                user_id = int(get_config(conn, "logged_user_id", "1"))
                conn.close()

                if not row_inv:
                    self.after(
                        0,
                        lambda: mb.showwarning(
                            "Atención",
                            "No se encontró un registro en inventory_records para vincular la foto.",
                            parent=self,
                        ),
                    )
                    return

                record_id = row_inv[0]
                res = self.api_client.upload_photo(record_id, user_id, archivo_local)

                if res.get("status_code") in (200, 201):
                    conn = sqlite3.connect(self.db_path)
                    cur = conn.cursor()
                    cur.execute("UPDATE asset_photos SET sincronizado = 1 WHERE id = ?", (photo["id"],))
                    conn.commit()
                    conn.close()

                    self.after(0, lambda: mb.showinfo("Éxito", "Foto subida y sincronizada correctamente.", parent=self))
                    self.after(0, lambda: self.cargar_pagina(self.page_current))
                else:
                    msg = res.get("data", {}).get("message", "Error desconocido del servidor.")
                    self.after(0, lambda m=msg: mb.showerror("Error al subir", f"El servidor rechazó la foto:\n{m}", parent=self))
            except Exception as e:
                self.after(0, lambda err=e: mb.showerror("Error de red", f"No se pudo conectar al servidor:\n{err}", parent=self))

        threading.Thread(target=_hilo_subida, daemon=True).start()

    def eliminar_foto(self):
        # Soporta eliminación múltiple desde la tabla o individual desde galería/visor
        selected_ids = []
        if self.view_mode.get() == "table":
            selected_ids = [int(s) for s in self.tree.selection() if int(s) > 0]
        if not selected_ids and self.current_selected_photo and self.current_selected_photo["id"] > 0:
            selected_ids = [self.current_selected_photo["id"]]
        if not selected_ids:
            mb.showinfo("Información", "Seleccione una o más fotos registradas para eliminar.", parent=self)
            return

        msg = (
            f"¿Desea eliminar el registro de la foto #{selected_ids[0]}?"
            if len(selected_ids) == 1
            else f"¿Desea eliminar los {len(selected_ids)} registros seleccionados?"
        )
        if not mb.askyesno("Confirmar eliminación", msg, parent=self):
            return

        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            ph = ",".join("?" for _ in selected_ids)
            cur.execute(
                f"UPDATE asset_photos SET deleted_at = CURRENT_TIMESTAMP WHERE id IN ({ph})",
                selected_ids,
            )
            conn.commit()
            conn.close()

            mb.showinfo("Éxito", f"Se eliminaron {len(selected_ids)} registro(s) de fotografía.", parent=self)
            self.current_selected_photo = None
            self._current_image_path = None
            self._mostrar_mensaje_canvas("📷  Registro eliminado")
            self.cargar_pagina(self.page_current)
        except Exception as e:
            mb.showerror("Error", f"No se pudo eliminar el registro:\n{e}", parent=self)

    def escanear_carpeta_local(self):
        try:
            archivos = [
                f for f in os.listdir(self.photos_dir)
                if f.lower().endswith((".jpg", ".jpeg", ".png"))
            ]
            if not archivos:
                mb.showinfo("Escanear Carpeta", "No se encontraron imágenes en la carpeta photos/.", parent=self)
                return

            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            cur.execute("SELECT ruta_foto FROM asset_photos WHERE deleted_at IS NULL")
            registrados = {os.path.basename(r[0]) for r in cur.fetchall() if r[0]}

            nuevos = 0
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for f in archivos:
                if f not in registrados:
                    cod = f.replace("code_", "").split(".")[0].split("_")[0]
                    row = None
                    if "assets" in self._tables:
                        cur.execute(
                            "SELECT id, codigo_interno FROM assets WHERE codigo_interno = ? OR codigo_patrimonial = ? LIMIT 1",
                            (cod, cod),
                        )
                        row = cur.fetchone()
                    asset_id = row[0] if row else None
                    cod_int = row[1] if row else cod

                    cur.execute(
                        """
                        INSERT INTO asset_photos (
                            asset_id, codigo_interno, ruta_foto, fecha, sincronizado, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, 0, ?, ?)
                        """,
                        (asset_id, cod_int, f, now_str, now_str, now_str),
                    )
                    nuevos += 1

            conn.commit()
            conn.close()
            self._refrescar_indice_local()
            mb.showinfo("Escanear Carpeta", f"Escaneo completado.\nSe registraron {nuevos} nuevas fotografías locales.", parent=self)
            self.cargar_pagina(1)
        except Exception as e:
            mb.showerror("Error al escanear", f"Ocurrió un error al escanear la carpeta:\n{e}", parent=self)

    # -------------------------------------------------------------------------
    # GENERACIÓN DE FICHAS FOTOGRÁFICAS INDIVIDUALES Y CATÁLOGOS PDF
    # -------------------------------------------------------------------------
    def _resumen_filtro_actual(self):
        parts = []
        q = self.search_var.get().strip()
        if q:
            parts.append(f"Búsqueda: {q}")
        if self.search_mode.get() == "advanced":
            if self.filter_local_sede_var.get() != "Todas las sedes":
                parts.append(f"Local: {self.filter_local_sede_var.get()}")
            if self.filter_area_var.get() != "Todas las áreas":
                parts.append(f"Área: {self.filter_area_var.get()}")
            if self.filter_oficina_var.get() != "Todas las oficinas":
                parts.append(f"Oficina: {self.filter_oficina_var.get()}")
            if self.filter_responsable_var.get() != "Todos los responsables":
                parts.append(f"Resp.: {self.filter_responsable_var.get()}")
            if self.filter_estado_var.get() != "Todos":
                parts.append(f"Estado: {self.filter_estado_var.get()}")
            if self.filter_sync_var.get() != "Todos":
                parts.append(self.filter_sync_var.get().split(" ")[0])
            if self.filter_origin_var.get() != "Todos":
                parts.append(f"Origen: {self.filter_origin_var.get()}")
            if self.filter_date_from_var.get().strip() or self.filter_date_to_var.get().strip():
                parts.append(f"Fecha: {self.filter_date_from_var.get().strip() or '...'} a {self.filter_date_to_var.get().strip() or '...'}")
            if self.filter_multi_only_var.get():
                parts.append("Solo bienes +1 foto")
        return " | ".join(parts) if parts else "Catálogo general de activos"

    def _dedup_asset_refs(self, raw_refs):
        seen = set()
        out = []
        for aid, cod in raw_refs:
            aid_i = int(aid or 0)
            cod_s = str(cod or "").strip()
            key = ("id", aid_i) if aid_i > 0 else ("cod", cod_s)
            if not aid_i and not cod_s:
                continue
            if key in seen:
                continue
            seen.add(key)
            out.append((aid_i, cod_s))
        return out

    def _obtener_refs_bienes_seleccionados(self):
        refs = []
        if self.view_mode.get() == "table":
            sel_ids = {int(s) for s in self.tree.selection()}
            if sel_ids:
                for row in self._current_page_data:
                    if row[0] in sel_ids:
                        refs.append((row[7], row[1]))
        if not refs and self.current_selected_photo:
            refs.append((self.current_selected_photo.get("asset_id", 0), self.current_selected_photo.get("codigo_interno", "")))
        return self._dedup_asset_refs(refs)

    def _obtener_refs_bienes_pagina_actual(self):
        return self._dedup_asset_refs([(r[7], r[1]) for r in self._current_page_data])

    def _obtener_refs_bienes_filtro_actual(self, max_assets=500):
        """Obtiene los bienes únicos (asset_id, codigo_interno) de todo el filtro activo respetando el orden."""
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            joins_sql, has_assets, has_inv, ubi_expr, pers_expr, est_expr, has_bienes = self._build_joins_sql()
            where_sql, params = self._construir_where(has_assets, has_inv, ubi_expr, pers_expr, est_expr, has_bienes)
            order_sql = self._sort_label_to_sql.get(self.sort_var.get(), "ap.id DESC")
            if not has_assets and "ast." in order_sql:
                order_sql = "ap.id DESC"

            cod_int_expr = "COALESCE(NULLIF(TRIM(ap.codigo_interno), ''), ast.codigo_interno, '')" if has_assets else "COALESCE(ap.codigo_interno, '')"
            origin_f = self.filter_origin_var.get() if self.search_mode.get() == "advanced" else "Todos"

            cur.execute(
                f"""
                SELECT COALESCE(ap.asset_id, 0), {cod_int_expr}, COALESCE(ap.ruta_foto, '')
                {joins_sql}
                {where_sql}
                ORDER BY {order_sql}
                """,
                params,
            )
            rows = cur.fetchall()
            conn.close()

            if origin_f != "Todos":
                want_local = (origin_f == "Local")
                rows = [r for r in rows if self._esta_en_disco_rapido(r[2]) == want_local]

            all_unique = self._dedup_asset_refs([(r[0], r[1]) for r in rows])
            if not all_unique and self._current_page_data:
                all_unique = self._obtener_refs_bienes_pagina_actual()

            total_unique = len(all_unique)
            limit = max(1, int(max_assets)) if max_assets else total_unique
            return all_unique[:limit], total_unique
        except Exception:
            fallback = self._obtener_refs_bienes_pagina_actual()
            return fallback, len(fallback)

    def dialogo_generar_fichas_pdf(self, default_scope="auto"):
        """Abre el configurador para generar Fichas Individuales y Catálogos Fotográficos en PDF."""
        sel_refs = self._obtener_refs_bienes_seleccionados()
        page_refs = self._obtener_refs_bienes_pagina_actual()
        single_ref = []
        if self.current_selected_photo:
            single_ref = self._dedup_asset_refs([
                (self.current_selected_photo.get("asset_id", 0), self.current_selected_photo.get("codigo_interno", ""))
            ])
        elif sel_refs:
            single_ref = [sel_refs[0]]

        if default_scope == "selected" and single_ref:
            init_scope = "selected"
        elif default_scope == "auto":
            if len(sel_refs) > 1:
                init_scope = "selection_or_page"
            elif self.search_mode.get() == "advanced" and self._contar_filtros_avanzados_activos() > 0:
                init_scope = "filter"
            elif single_ref:
                init_scope = "selected"
            else:
                init_scope = "selection_or_page"
        else:
            init_scope = "selection_or_page" if page_refs else "filter"

        dlg = tk.Toplevel(self)
        dlg.title("Fichas Fotográficas y Catálogos PDF — AcontarSoft")
        dlg.configure(bg="#f8fafc")
        dlg.transient(self)
        dlg.grab_set()
        w_dlg = min(860, max(760, dlg.winfo_screenwidth() - 40))
        h_dlg = min(695, max(590, dlg.winfo_screenheight() - 60))
        dlg.update_idletasks()
        x = (dlg.winfo_screenwidth() - w_dlg) // 2
        y = max(16, (dlg.winfo_screenheight() - h_dlg) // 2 - 12)
        dlg.geometry(f"{w_dlg}x{h_dlg}+{x}+{y}")
        dlg.minsize(740, 560)

        # Cabecera corporativa + Presets rápidos
        hdr = tk.Frame(dlg, bg="#ffffff", highlightthickness=1, highlightbackground="#e2e8f0")
        hdr.pack(fill="x", padx=12, pady=(10, 8))
        hdr_in = tk.Frame(hdr, bg="#ffffff")
        hdr_in.pack(fill="x", padx=10, pady=7)
        agregar_acento_izquierdo(hdr_in, ancho=4, padx=(0, 10), pady=1)
        hdr_txt = tk.Frame(hdr_in, bg="#ffffff")
        hdr_txt.pack(side="left", fill="x", expand=True)
        tk.Label(
            hdr_txt,
            text="Generar Fichas Fotográficas y Catálogos en PDF",
            bg="#ffffff",
            fg="#0f172a",
            font=("Segoe UI", 11, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            hdr_txt,
            text="Estándar de 2 fotos distintas por bien · QR individual por foto · Opciones de máximo espacio",
            bg="#ffffff",
            fg="#64748b",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x")

        preset_box = tk.Frame(hdr_in, bg="#ffffff")
        preset_box.pack(side="right", padx=(8, 0))

        # Cuerpo principal en 2 columnas equilibradas (sin necesidad de scroll)
        body = tk.Frame(dlg, bg="#f8fafc")
        body.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        body.columnconfigure(0, weight=1, uniform="cols")
        body.columnconfigure(1, weight=1, uniform="cols")
        body.rowconfigure(0, weight=1)

        col_left = tk.Frame(body, bg="#f8fafc")
        col_left.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        col_right = tk.Frame(body, bg="#f8fafc")
        col_right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        # --- 1. Alcance (Columna Izquierda) ---
        lf_scope = ttk.LabelFrame(col_left, text=" 1. Alcance de Bienes a Exportar ", style="Photos.TLabelframe", padding=8)
        lf_scope.pack(fill="x", pady=(0, 7))

        v_scope = tk.StringVar(value=init_scope)
        v_max_filter = tk.IntVar(value=200)

        if single_ref and self.current_selected_photo:
            sel_label = (
                f"Bien seleccionado — INT: {self.current_selected_photo.get('codigo_interno') or 'S/C'} "
                f"({(self.current_selected_photo.get('denominacion') or '')[:22]})"
            )
        else:
            sel_label = "Bien seleccionado actual (seleccione uno)"

        rb_sel = ttk.Radiobutton(lf_scope, text=sel_label, variable=v_scope, value="selected")
        rb_sel.pack(anchor="w", pady=1)
        if not single_ref:
            rb_sel.configure(state="disabled")

        if len(sel_refs) > 1:
            multi_label = f"Filas seleccionadas en tabla ({len(sel_refs)} bienes únicos)"
        else:
            multi_label = f"Bienes de la página actual ({len(page_refs)} bienes únicos)"
        rb_multi = ttk.Radiobutton(lf_scope, text=multi_label, variable=v_scope, value="selection_or_page")
        rb_multi.pack(anchor="w", pady=1)
        if not (sel_refs if len(sel_refs) > 1 else page_refs):
            rb_multi.configure(state="disabled")

        filtro_resumen = self._resumen_filtro_actual()
        flt_short = filtro_resumen if len(filtro_resumen) <= 32 else filtro_resumen[:29] + "..."
        ttk.Radiobutton(
            lf_scope,
            text=f"Todos del filtro actual ({flt_short})",
            variable=v_scope,
            value="filter",
        ).pack(anchor="w", pady=(1, 0))

        row_lim = tk.Frame(lf_scope, bg="#ffffff")
        row_lim.pack(fill="x", padx=(20, 0), pady=(2, 0))
        tk.Label(row_lim, text="Máx. bienes:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8)).pack(side="left")
        sp_max = ttk.Spinbox(row_lim, from_=1, to=5000, increment=50, textvariable=v_max_filter, width=6)
        sp_max.pack(side="left", padx=5)
        tk.Label(
            row_lim,
            text=f"({self.total_records:,} fotos en filtro)",
            bg="#ffffff",
            fg="#64748b",
            font=("Segoe UI", 8, "italic"),
        ).pack(side="left")

        # --- 2. Formato / Plantilla (Columna Izquierda) ---
        lf_fmt = ttk.LabelFrame(col_left, text=" 2. Plantilla de Ficha / Catálogo ", style="Photos.TLabelframe", padding=8)
        lf_fmt.pack(fill="x", pady=(0, 7))

        fmt_label_to_key = {lbl: key for key, lbl in PHOTO_REPORT_FORMATS}
        fmt_key_to_label = {key: lbl for key, lbl in PHOTO_REPORT_FORMATS}
        fmt_descriptions = {
            "individual_full": "1 bien/hoja · 2 fotos grandes (hasta 5) con crecimiento dinámico + datos + firmas.",
            "individual_compact": "2 bienes/hoja con línea de corte · Vertical (arriba/abajo) u Horizontal (lado a lado).",
            "catalog_grid_4": "Grilla visual 2×2 (4 tarjetas/hoja) · 2 fotos lado a lado por bien. Ideal para entregas.",
            "catalog_grid_6": "Grilla compacta (6 tarjetas/hoja: 2×3 vertical o 3×2 horizontal) · 2 fotos por bien.",
            "catalog_list": "Tabla tipo listado con 2 fotos lado a lado (3 filas = fotos extra grandes, o 4 filas).",
        }

        default_fmt_key = "individual_full" if init_scope == "selected" else "catalog_grid_4"
        v_fmt_label = tk.StringVar(value=fmt_key_to_label[default_fmt_key])

        cb_fmt = ttk.Combobox(
            lf_fmt,
            textvariable=v_fmt_label,
            values=[lbl for _, lbl in PHOTO_REPORT_FORMATS],
            state="readonly",
            font=("Segoe UI", 9),
        )
        cb_fmt.pack(fill="x")

        lbl_fmt_desc = tk.Label(
            lf_fmt,
            text=fmt_descriptions[default_fmt_key],
            bg="#ffffff",
            fg="#475569",
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
            wraplength=355,
        )
        lbl_fmt_desc.pack(fill="x", pady=(4, 0))

        # --- 3. Salida, Orden, Índice y Navegación (Columna Izquierda) ---
        lf_out = ttk.LabelFrame(col_left, text=" 3. Salida, Orden e Índice / Navegación ", style="Photos.TLabelframe", padding=8)
        lf_out.pack(fill="both", expand=True)

        v_output_mode = tk.StringVar(value="single_pdf")
        v_sub_office = tk.BooleanVar(value=True)
        grp_label_to_key = {lbl: key for key, lbl in GROUP_BY_OPTIONS}
        v_group_label = tk.StringVar(value=GROUP_BY_OPTIONS[0][1])
        v_page_break = tk.BooleanVar(value=False)

        sort_a_label_to_key = {lbl: key for key, lbl in SORT_ASSETS_OPTIONS}
        v_sort_assets = tk.StringVar(value=SORT_ASSETS_OPTIONS[0][1])

        ph_ord_label_to_key = {lbl: key for key, lbl in PHOTO_ORDER_OPTIONS}
        v_photo_order = tk.StringVar(value=PHOTO_ORDER_OPTIONS[0][1])

        idx_label_to_key = {lbl: key for key, lbl in INDEX_MODE_OPTIONS}
        idx_key_to_label = {key: lbl for key, lbl in INDEX_MODE_OPTIONS}
        v_index_mode = tk.StringVar(value=idx_key_to_label["groups_and_assets" if init_scope != "selected" else "none"])

        v_bookmarks = tk.BooleanVar(value=True)
        v_print_guides = tk.BooleanVar(value=True)

        row_om = tk.Frame(lf_out, bg="#ffffff")
        row_om.pack(fill="x", pady=(0, 2))
        ttk.Radiobutton(
            row_om, text="📄 Un PDF consolidado", variable=v_output_mode, value="single_pdf"
        ).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(
            row_om, text="📁 1 PDF por bien", variable=v_output_mode, value="folder_per_asset"
        ).pack(side="left")

        chk_sub_ofi = ttk.Checkbutton(
            lf_out,
            text="Subcarpetas automáticas por Oficina",
            variable=v_sub_office,
        )
        chk_sub_ofi.pack(anchor="w", padx=(18, 0), pady=(0, 4))

        def _add_left_combo(label_txt, var, values):
            fr = tk.Frame(lf_out, bg="#ffffff")
            fr.pack(fill="x", pady=2)
            tk.Label(fr, text=label_txt, bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold"), width=13, anchor="w").pack(side="left")
            cb = ttk.Combobox(fr, textvariable=var, values=values, state="readonly", font=("Segoe UI", 8))
            cb.pack(side="left", fill="x", expand=True)
            return cb

        cb_sort_assets = _add_left_combo("Orden bienes:", v_sort_assets, [lbl for _, lbl in SORT_ASSETS_OPTIONS])
        _add_left_combo("Orden fotos:", v_photo_order, [lbl for _, lbl in PHOTO_ORDER_OPTIONS])
        cb_grp = _add_left_combo("Agrupar por:", v_group_label, [lbl for _, lbl in GROUP_BY_OPTIONS])
        cb_idx_mode = _add_left_combo("Índice PDF:", v_index_mode, [lbl for _, lbl in INDEX_MODE_OPTIONS])

        chk_pb = ttk.Checkbutton(lf_out, text="Salto de página al cambiar de grupo", variable=v_page_break)
        chk_pb.pack(anchor="w", pady=(3, 1))
        chk_bkm = ttk.Checkbutton(lf_out, text="🔖 Marcadores PDF (panel lateral navegable)", variable=v_bookmarks)
        chk_bkm.pack(anchor="w", pady=1)
        chk_guides = ttk.Checkbutton(lf_out, text="📖 Guías impresas (rango en pie + pestaña lateral)", variable=v_print_guides)
        chk_guides.pack(anchor="w", pady=1)

        # --- 4. Maximizar Espacio Fotográfico (Columna Derecha — 7 Métodos) ---
        lf_max = ttk.LabelFrame(col_right, text=" 4. Maximizar Espacio de Fotografías ", style="Photos.TLabelframe", padding=8)
        lf_max.pack(fill="x", pady=(0, 7))

        fit_label_to_key = {lbl: key for key, lbl in IMAGE_FIT_OPTIONS}
        fit_key_to_label = {key: lbl for key, lbl in IMAGE_FIT_OPTIONS}
        v_image_fit = tk.StringVar(value=fit_key_to_label["contain"])

        ori_label_to_key = {lbl: key for key, lbl in PAGE_ORIENTATION_OPTIONS}
        ori_key_to_label = {key: lbl for key, lbl in PAGE_ORIENTATION_OPTIONS}
        v_orientation = tk.StringVar(value=ori_key_to_label["auto"])

        dens_label_to_key = {lbl: key for key, lbl in TEXT_DENSITY_OPTIONS}
        dens_key_to_label = {key: lbl for key, lbl in TEXT_DENSITY_OPTIONS}
        v_text_density = tk.StringVar(value=dens_key_to_label["full"])

        qrp_label_to_key = {lbl: key for key, lbl in QR_PLACEMENT_OPTIONS}
        qrp_key_to_label = {key: lbl for key, lbl in QR_PLACEMENT_OPTIONS}
        v_qr_placement = tk.StringVar(value=qrp_key_to_label["header_or_below"])

        list_rows_opts = [
            ("4 bienes / hoja (Estándar)", 4),
            ("3 bienes / hoja (Fotos grandes ~100 mm)", 3),
        ]
        lr_label_to_num = {lbl: num for lbl, num in list_rows_opts}
        v_list_rows = tk.StringVar(value=list_rows_opts[0][0])

        v_compact_margins = tk.BooleanVar(value=False)
        v_dynamic_height = tk.BooleanVar(value=True)

        def _add_combo_row(parent, label_txt, var, values):
            fr = tk.Frame(parent, bg="#ffffff")
            fr.pack(fill="x", pady=2)
            tk.Label(fr, text=label_txt, bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold"), width=14, anchor="w").pack(side="left")
            cb = ttk.Combobox(fr, textvariable=var, values=values, state="readonly", font=("Segoe UI", 8))
            cb.pack(side="left", fill="x", expand=True)
            return cb

        _add_combo_row(lf_max, "Ajuste de foto:", v_image_fit, [lbl for _, lbl in IMAGE_FIT_OPTIONS])
        _add_combo_row(lf_max, "Orientación:", v_orientation, [lbl for _, lbl in PAGE_ORIENTATION_OPTIONS])
        _add_combo_row(lf_max, "Densidad datos:", v_text_density, [lbl for _, lbl in TEXT_DENSITY_OPTIONS])
        cb_qr_place = _add_combo_row(lf_max, "Posición QR:", v_qr_placement, [lbl for _, lbl in QR_PLACEMENT_OPTIONS])
        cb_list_rows = _add_combo_row(lf_max, "Filas Listado:", v_list_rows, [lbl for lbl, _ in list_rows_opts])

        ttk.Checkbutton(
            lf_max,
            text="Márgenes y encabezado compactos (Alta densidad: 7 mm)",
            variable=v_compact_margins,
        ).pack(anchor="w", pady=(3, 1))
        chk_dyn_h = ttk.Checkbutton(
            lf_max,
            text="Crecimiento dinámico de fotos (usar alto sobrante en Ficha)",
            variable=v_dynamic_height,
        )
        chk_dyn_h.pack(anchor="w", pady=(1, 0))

        # --- 5. Paleta, Fotos por Bien y Contenido (Columna Derecha) ---
        lf_opt = ttk.LabelFrame(col_right, text=" 5. Paleta, Fotos y Contenido ", style="Photos.TLabelframe", padding=8)
        lf_opt.pack(fill="both", expand=True)

        v_color_mode = tk.StringVar(value="color")
        v_qr = tk.BooleanVar(value=True)
        qr_content_opts = [
            ("🌐 URL de la foto en el servidor", "photo_url"),
            ("🏷️ Código Patrimonial / Interno", "code"),
        ]
        qr_label_to_key = {lbl: key for lbl, key in qr_content_opts}
        v_qr_content = tk.StringVar(value=qr_content_opts[0][0])
        v_sign = tk.BooleanVar(value=True)
        v_acc = tk.BooleanVar(value=False)
        photos_per_asset_opts = [
            ("2 fotos por bien (Estándar)", 2),
            ("1 foto por bien (Solo principal)", 1),
            ("3 fotos por bien (Fichas)", 3),
            ("4 fotos por bien (Ficha Completa)", 4),
            ("5 fotos por bien (Ficha Completa)", 5),
        ]
        ppa_label_to_num = {lbl: num for lbl, num in photos_per_asset_opts}
        v_photos_per_asset = tk.StringVar(value=photos_per_asset_opts[0][0])
        v_cover = tk.BooleanVar(value=(init_scope != "selected"))
        v_download = tk.BooleanVar(value=True)

        row_pal = tk.Frame(lf_opt, bg="#ffffff")
        row_pal.pack(fill="x", pady=(0, 4))
        tk.Label(row_pal, text="Paleta:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 8))
        ttk.Radiobutton(row_pal, text="🎨 Color (#E30613)", variable=v_color_mode, value="color").pack(side="left", padx=(0, 10))
        ttk.Radiobutton(row_pal, text="🖨️ Blanco y Negro", variable=v_color_mode, value="bn").pack(side="left")

        _add_combo_row(lf_opt, "Fotos por bien:", v_photos_per_asset, [lbl for lbl, _ in photos_per_asset_opts])
        cb_qr_content = _add_combo_row(lf_opt, "Contenido QR:", v_qr_content, [lbl for lbl, _ in qr_content_opts])

        grid_chk = tk.Frame(lf_opt, bg="#ffffff")
        grid_chk.pack(fill="x", pady=(3, 0))
        grid_chk.columnconfigure(0, weight=1)
        grid_chk.columnconfigure(1, weight=1)

        ttk.Checkbutton(grid_chk, text="Incluir código QR", variable=v_qr).grid(row=0, column=0, sticky="w", pady=1)
        ttk.Checkbutton(grid_chk, text="Bloque de firmas", variable=v_sign).grid(row=0, column=1, sticky="w", pady=1)
        ttk.Checkbutton(grid_chk, text="Datos contables / valor", variable=v_acc).grid(row=1, column=0, sticky="w", pady=1)
        chk_cover = ttk.Checkbutton(grid_chk, text="Portada / resumen", variable=v_cover)
        chk_cover.grid(row=1, column=1, sticky="w", pady=1)
        ttk.Checkbutton(grid_chk, text="Descargar fotos faltantes del servidor (☁️)", variable=v_download).grid(row=2, column=0, columnspan=2, sticky="w", pady=1)

        def _aplicar_preset_max_fotos():
            v_image_fit.set(fit_key_to_label["cover"])
            v_compact_margins.set(True)
            v_dynamic_height.set(True)
            v_qr_placement.set(qrp_key_to_label["corner_overlay"])
            v_text_density.set(dens_key_to_label["photo_priority"])
            v_list_rows.set(list_rows_opts[1][0])
            fkey = fmt_label_to_key.get(v_fmt_label.get(), "individual_full")
            if fkey in ("individual_full", "individual_compact", "catalog_list"):
                v_orientation.set(ori_key_to_label["landscape"])
            v_status.set("⚡ Preset 'Máximo Espacio Fotos' aplicado (puedes ajustar cualquier opción).")

        def _aplicar_preset_estandar():
            v_image_fit.set(fit_key_to_label["contain"])
            v_compact_margins.set(False)
            v_dynamic_height.set(True)
            v_qr_placement.set(qrp_key_to_label["header_or_below"])
            v_text_density.set(dens_key_to_label["full"])
            v_list_rows.set(list_rows_opts[0][0])
            v_orientation.set(ori_key_to_label["auto"])
            v_status.set("↩️ Configuración estándar restaurada.")

        tk.Button(
            preset_box,
            text="⚡ Máximo Espacio Fotos",
            bg=BRAND_RED_SOFT,
            fg=BRAND_RED_DARK,
            activebackground=BRAND_RED_SELECT,
            activeforeground=BRAND_RED_DARK,
            font=("Segoe UI", 8, "bold"),
            relief="solid",
            bd=1,
            padx=8,
            pady=4,
            cursor="hand2",
            command=_aplicar_preset_max_fotos,
        ).pack(side="left", padx=(0, 4))
        ttk.Button(preset_box, text="↩️ Estándar", command=_aplicar_preset_estandar).pack(side="left")

        def _sync_controls(*_args):
            fkey = fmt_label_to_key.get(v_fmt_label.get(), "individual_full")
            lbl_fmt_desc.configure(text=fmt_descriptions.get(fkey, ""))
            is_folder = (v_output_mode.get() == "folder_per_asset")
            chk_sub_ofi.configure(state="normal" if is_folder else "disabled")
            cb_grp.configure(state="disabled" if is_folder else "readonly")
            cb_sort_assets.configure(state="disabled" if is_folder else "readonly")
            cb_idx_mode.configure(state="disabled" if is_folder else "readonly")
            chk_pb.configure(state="disabled" if is_folder else "normal")
            chk_bkm.configure(state="disabled" if is_folder else "normal")
            chk_guides.configure(state="disabled" if is_folder else "normal")
            chk_cover.configure(state="disabled" if is_folder else "normal")
            sp_max.configure(state="normal" if v_scope.get() == "filter" else "disabled")
            cb_qr_content.configure(state="readonly" if v_qr.get() else "disabled")
            cb_qr_place.configure(state="readonly" if v_qr.get() else "disabled")
            cb_list_rows.configure(state="readonly" if fkey == "catalog_list" else "disabled")
            chk_dyn_h.configure(state="normal" if (fkey == "individual_full" or is_folder) else "disabled")

        cb_fmt.bind("<<ComboboxSelected>>", _sync_controls)
        v_output_mode.trace_add("write", _sync_controls)
        v_scope.trace_add("write", _sync_controls)
        v_qr.trace_add("write", _sync_controls)
        _sync_controls()

        # --- 5. Progreso y Botones ---
        prog_frame = tk.Frame(dlg, bg="#f8fafc")
        prog_frame.pack(fill="x", padx=12, pady=(0, 8))

        v_status = tk.StringVar(value="Listo para generar.")
        lbl_status = tk.Label(prog_frame, textvariable=v_status, bg="#f8fafc", fg="#334155", font=("Segoe UI", 8), anchor="w")
        lbl_status.pack(fill="x", pady=(0, 3))
        pb = ttk.Progressbar(prog_frame, mode="determinate", maximum=100)
        pb.pack(fill="x")

        btn_bar = tk.Frame(dlg, bg="#f8fafc")
        btn_bar.pack(fill="x", padx=12, pady=(0, 12))

        cancel_ev = threading.Event()
        running_state = {"active": False}

        def _on_cancel_or_close():
            if running_state["active"]:
                cancel_ev.set()
                v_status.set("Cancelando proceso...")
            else:
                dlg.destroy()

        btn_cancel = ttk.Button(btn_bar, text="Cerrar", command=_on_cancel_or_close)
        btn_cancel.pack(side="right", padx=(6, 0))

        btn_generate = tk.Button(
            btn_bar,
            text="📄 Generar PDF(s)",
            bg=BRAND_RED,
            fg="#ffffff",
            activebackground=BRAND_RED_DARK,
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            bd=0,
            padx=16,
            pady=6,
            cursor="hand2",
        )
        btn_generate.pack(side="right")

        def _start_export():
            if running_state["active"]:
                return

            scope = v_scope.get()
            if scope == "selected":
                refs = list(single_ref)
                total_available = len(refs)
            elif scope == "selection_or_page":
                refs = list(sel_refs if len(sel_refs) > 1 else page_refs)
                total_available = len(refs)
            else:
                try:
                    lim = max(1, min(5000, int(v_max_filter.get())))
                except Exception:
                    lim = 200
                refs, total_available = self._obtener_refs_bienes_filtro_actual(max_assets=lim)

            if not refs:
                mb.showwarning("Sin bienes", "No hay bienes disponibles para exportar en el alcance seleccionado.", parent=dlg)
                return

            if scope == "filter" and total_available > len(refs):
                if not mb.askyesno(
                    "Límite aplicado",
                    f"El filtro actual tiene {total_available:,} bienes únicos.\n"
                    f"Se generarán los primeros {len(refs):,} bienes según el límite configurado.\n\n"
                    "¿Desea continuar?",
                    parent=dlg,
                ):
                    return

            fkey = fmt_label_to_key.get(v_fmt_label.get(), "individual_full")
            out_mode = v_output_mode.get()
            stamp = datetime.now().strftime("%Y%m%d_%H%M")

            if out_mode == "single_pdf":
                if len(refs) == 1:
                    code_hint = re.sub(r"[^A-Za-z0-9_-]", "_", refs[0][1] or str(refs[0][0]))
                    def_name = f"Ficha_Bien_{code_hint}_{stamp}.pdf"
                else:
                    prefix = "Fichas" if fkey.startswith("individual") else "Catalogo"
                    def_name = f"{prefix}_Fotografico_{stamp}.pdf"
                target = filedialog.asksaveasfilename(
                    title="Guardar Ficha / Catálogo PDF",
                    defaultextension=".pdf",
                    initialfile=def_name,
                    filetypes=[("Documentos PDF", "*.pdf")],
                    parent=dlg,
                )
            else:
                target = filedialog.askdirectory(
                    title="Seleccionar Carpeta Destino para PDFs Individuales",
                    parent=dlg,
                )

            if not target:
                return

            n_photos = ppa_label_to_num.get(v_photos_per_asset.get(), 2)
            opts = PhotoReportOptions(
                format_key=fkey,
                color_mode=v_color_mode.get(),
                include_qr=bool(v_qr.get()),
                qr_content=qr_label_to_key.get(v_qr_content.get(), "photo_url"),
                qr_placement=qrp_label_to_key.get(v_qr_placement.get(), "header_or_below"),
                image_fit=fit_label_to_key.get(v_image_fit.get(), "contain"),
                compact_margins=bool(v_compact_margins.get()),
                dynamic_photo_height=bool(v_dynamic_height.get()),
                page_orientation=ori_label_to_key.get(v_orientation.get(), "auto"),
                text_density=dens_label_to_key.get(v_text_density.get(), "full"),
                list_rows_per_page=lr_label_to_num.get(v_list_rows.get(), 4),
                include_signatures=bool(v_sign.get()),
                include_accounting=bool(v_acc.get()),
                include_all_photos=(n_photos > 1),
                photos_per_asset=n_photos,
                include_cover=bool(v_cover.get()) if out_mode == "single_pdf" else False,
                group_by=grp_label_to_key.get(v_group_label.get(), "none") if out_mode == "single_pdf" else "none",
                page_break_on_group=bool(v_page_break.get()) if out_mode == "single_pdf" else False,
                sort_assets=sort_a_label_to_key.get(v_sort_assets.get(), "screen"),
                photo_order=ph_ord_label_to_key.get(v_photo_order.get(), "oldest_first"),
                index_mode=idx_label_to_key.get(v_index_mode.get(), "none") if out_mode == "single_pdf" else "none",
                include_bookmarks=bool(v_bookmarks.get()) if out_mode == "single_pdf" else False,
                include_print_guides=bool(v_print_guides.get()) if out_mode == "single_pdf" else False,
                download_missing=bool(v_download.get()),
                output_mode=out_mode,
                subfolder_by_office=bool(v_sub_office.get()),
                filter_summary=filtro_resumen if scope == "filter" else f"Selección de {len(refs)} bien(es)",
            )

            cancel_ev.clear()
            running_state["active"] = True
            btn_generate.configure(state="disabled", bg="#94a3b8")
            btn_cancel.configure(text="⏹ Cancelar")
            pb.configure(value=0, maximum=100)
            v_status.set(f"Cargando datos de {len(refs):,} bien(es)...")

            def _progress_cb(curr, total, msg):
                pct = int(round((curr / max(total, 1)) * 100))

                def _upd():
                    if dlg.winfo_exists():
                        pb.configure(value=min(100, max(0, pct)))
                        v_status.set(msg)

                try:
                    if dlg.winfo_exists():
                        dlg.after(0, _upd)
                except Exception:
                    pass

            def _worker():
                try:
                    files_created, total_done = generate_photo_sheets_pdf(
                        db_path=self.db_path,
                        photos_dir=self.photos_dir,
                        selected_asset_refs=refs,
                        output_target=target,
                        opts=opts,
                        api_client=self.api_client,
                        progress_cb=_progress_cb,
                        cancel_event=cancel_ev,
                    )

                    def _finish_ok():
                        running_state["active"] = False
                        if opts.download_missing:
                            self._refrescar_indice_local()
                        if not dlg.winfo_exists():
                            return
                        btn_generate.configure(state="normal", bg=BRAND_RED)
                        btn_cancel.configure(text="Cerrar")
                        if cancel_ev.is_set():
                            v_status.set("Exportación cancelada por el usuario.")
                            mb.showinfo("Cancelado", "La generación de PDF fue cancelada.", parent=dlg)
                            return
                        pb.configure(value=100)
                        if not files_created:
                            v_status.set("No se generó ningún archivo.")
                            mb.showwarning("Sin resultados", "No se pudo generar el PDF para los bienes seleccionados.", parent=dlg)
                            return
                        v_status.set(f"✅ Listo: {len(files_created)} archivo(s) generado(s) ({total_done} bienes).")
                        open_target = files_created[0] if out_mode == "single_pdf" else target
                        msg_ok = (
                            f"PDF generado correctamente con {total_done:,} bien(es):\n{files_created[0]}\n\n¿Desea abrirlo ahora?"
                            if out_mode == "single_pdf"
                            else f"Se generaron {len(files_created):,} fichas PDF individuales en:\n{target}\n\n¿Desea abrir la carpeta destino?"
                        )
                        if mb.askyesno("Exportación Exitosa", msg_ok, parent=dlg):
                            try:
                                os.startfile(open_target)
                            except Exception:
                                pass

                    try:
                        if dlg.winfo_exists():
                            dlg.after(0, _finish_ok)
                    except Exception:
                        pass
                except Exception as exc:
                    err_txt = str(exc)

                    def _finish_err():
                        running_state["active"] = False
                        if not dlg.winfo_exists():
                            return
                        btn_generate.configure(state="normal", bg=BRAND_RED)
                        btn_cancel.configure(text="Cerrar")
                        v_status.set(f"❌ Error: {err_txt[:80]}")
                        mb.showerror("Error al generar PDF", f"Ocurrió un error al generar el reporte:\n{err_txt}", parent=dlg)

                    try:
                        if dlg.winfo_exists():
                            dlg.after(0, _finish_err)
                    except Exception:
                        pass

            threading.Thread(target=_worker, daemon=True).start()

        btn_generate.configure(command=_start_export)
        dlg.protocol("WM_DELETE_WINDOW", _on_cancel_or_close)

    # -------------------------------------------------------------------------
    # DESCARGADOR PARALELO DE FOTOS FALTANTES (HTTP KEEP-ALIVE)
    # -------------------------------------------------------------------------
    def dialogo_descargar_fotos_faltantes(self):
        """Descarga al disco local (`photos/`) las fotografías faltantes del servidor vía HTTP Keep-Alive paralelo."""
        dlg = tk.Toplevel(self)
        dlg.title("Descargar Fotografías Faltantes al Disco Local — AcontarSoft")
        dlg.configure(bg="#f8fafc")
        dlg.transient(self)
        dlg.grab_set()
        w_dlg, h_dlg = 690, 620
        dlg.update_idletasks()
        x = (dlg.winfo_screenwidth() - w_dlg) // 2
        y = max(20, (dlg.winfo_screenheight() - h_dlg) // 2 - 15)
        dlg.geometry(f"{w_dlg}x{h_dlg}+{x}+{y}")
        dlg.minsize(650, 560)

        # Cabecera corporativa
        hdr = tk.Frame(dlg, bg="#ffffff", highlightthickness=1, highlightbackground="#e2e8f0")
        hdr.pack(fill="x", padx=12, pady=(10, 8))
        hdr_in = tk.Frame(hdr, bg="#ffffff")
        hdr_in.pack(fill="x", padx=10, pady=8)
        agregar_acento_izquierdo(hdr_in, ancho=4, padx=(0, 10), pady=1)
        hdr_txt = tk.Frame(hdr_in, bg="#ffffff")
        hdr_txt.pack(side="left", fill="x", expand=True)
        tk.Label(
            hdr_txt,
            text="Descarga Masiva Paralela de Fotografías (HTTP Keep-Alive)",
            bg="#ffffff",
            fg="#0f172a",
            font=("Segoe UI", 11, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            hdr_txt,
            text=f"Destino: {os.path.abspath(self.photos_dir)}  ·  100% reanudable (omite fotos ya en disco)",
            bg="#ffffff",
            fg="#64748b",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x")

        body = tk.Frame(dlg, bg="#f8fafc")
        body.pack(fill="both", expand=True, padx=12, pady=(0, 8))

        # --- 1. Configuración de Descarga ---
        lf_cfg = ttk.LabelFrame(body, text=" 1. Alcance y Modo de Descarga ", style="Photos.TLabelframe", padding=8)
        lf_cfg.pack(fill="x", pady=(0, 8))

        has_active_filter = (self.search_mode.get() == "advanced" and self._contar_filtros_avanzados_activos() > 0) or bool(self.search_var.get().strip())
        v_scope = tk.StringVar(value="filter" if has_active_filter else "all")

        limit_opts = [
            ("2 fotos distintas por bien (Estándar — Recomendado)", 2),
            ("1 foto por bien (Solo principal — Más rápido)", 1),
            ("3 fotos distintas por bien", 3),
            ("Todas las fotos registradas en la BD (Histórico completo)", 0),
        ]
        lim_lbl_to_num = {lbl: num for lbl, num in limit_opts}
        v_limit = tk.StringVar(value=limit_opts[0][0])

        ord_opts = [
            ("Más recientes primero (Recomendado)", "newest_first"),
            ("Más antiguas primero (Foto 1 → Foto 2)", "oldest_first"),
        ]
        ord_lbl_to_key = {lbl: k for lbl, k in ord_opts}
        v_order = tk.StringVar(value=ord_opts[0][0])

        worker_opts = ["4 hilos (Conservador)", "6 hilos", "8 hilos (Recomendado)", "12 hilos (Rápido)", "16 hilos (Máximo)"]
        worker_lbl_to_num = {"4 hilos (Conservador)": 4, "6 hilos": 6, "8 hilos (Recomendado)": 8, "12 hilos (Rápido)": 12, "16 hilos (Máximo)": 16}
        v_workers = tk.StringVar(value="8 hilos (Recomendado)")
        v_dedup_md5 = tk.BooleanVar(value=True)

        filtro_txt = self._resumen_filtro_actual()
        flt_short = filtro_txt if len(filtro_txt) <= 52 else filtro_txt[:49] + "..."
        row_sc = tk.Frame(lf_cfg, bg="#ffffff")
        row_sc.pack(fill="x", pady=(0, 4))
        ttk.Radiobutton(row_sc, text=f"Solo bienes del filtro actual ({flt_short})", variable=v_scope, value="filter").pack(anchor="w")
        ttk.Radiobutton(row_sc, text="Todos los bienes de la base de datos activa", variable=v_scope, value="all").pack(anchor="w")

        grid_c = tk.Frame(lf_cfg, bg="#ffffff")
        grid_c.pack(fill="x", pady=(2, 2))
        grid_c.columnconfigure(1, weight=1)
        grid_c.columnconfigure(3, weight=1)

        tk.Label(grid_c, text="Fotos por bien:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        cb_lim = ttk.Combobox(grid_c, textvariable=v_limit, values=[lbl for lbl, _ in limit_opts], state="readonly", font=("Segoe UI", 8))
        cb_lim.grid(row=0, column=1, columnspan=3, sticky="ew", pady=2)

        tk.Label(grid_c, text="Prioridad fotos:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        cb_ord = ttk.Combobox(grid_c, textvariable=v_order, values=[lbl for lbl, _ in ord_opts], state="readonly", font=("Segoe UI", 8))
        cb_ord.grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=2)

        tk.Label(grid_c, text="Conexiones:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(row=1, column=2, sticky="w", padx=(0, 6), pady=2)
        cb_wrk = ttk.Combobox(grid_c, textvariable=v_workers, values=worker_opts, state="readonly", font=("Segoe UI", 8))
        cb_wrk.grid(row=1, column=3, sticky="ew", pady=2)

        ttk.Checkbutton(
            lf_cfg,
            text="Descartar fotos repetidas idénticas (MD5) dentro del mismo bien y buscar una foto distinta",
            variable=v_dedup_md5,
        ).pack(anchor="w", pady=(3, 0))

        # --- 2. Diagnóstico en vivo ---
        diag_bar = tk.Frame(body, bg=BRAND_RED_SOFT, highlightthickness=1, highlightbackground=BRAND_RED_BORDER, padx=10, pady=7)
        diag_bar.pack(fill="x", pady=(0, 8))
        v_diag = tk.StringVar(value="⏳ Analizando base de datos y carpeta photos/...")
        tk.Label(diag_bar, textvariable=v_diag, bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK, font=("Segoe UI", 9, "bold"), anchor="w", justify="left").pack(fill="x")
        v_bench = tk.StringVar(value="💡 Consejo: usa '⚡ Medir Velocidad (20 fotos)' para ver el tiempo real exacto desde tu conexión.")
        tk.Label(diag_bar, textvariable=v_bench, bg=BRAND_RED_SOFT, fg="#475569", font=("Segoe UI", 8), anchor="w", justify="left").pack(fill="x", pady=(2, 0))

        # --- 3. Progreso, KPIs y Registro ---
        lf_prog = ttk.LabelFrame(body, text=" 2. Progreso en Tiempo Real ", style="Photos.TLabelframe", padding=8)
        lf_prog.pack(fill="both", expand=True)

        v_status = tk.StringVar(value="Listo.")
        tk.Label(lf_prog, textvariable=v_status, bg="#ffffff", fg="#1e293b", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
        pb = ttk.Progressbar(lf_prog, mode="determinate", maximum=100)
        pb.pack(fill="x", pady=(0, 6))

        kpi_row = tk.Frame(lf_prog, bg="#ffffff")
        kpi_row.pack(fill="x", pady=(0, 6))
        v_k_ok = tk.StringVar(value="✅ Descargadas: 0")
        v_k_dup = tk.StringVar(value="⏭ Duplicadas: 0")
        v_k_404 = tk.StringVar(value="⚠️ No en servidor: 0")
        v_k_err = tk.StringVar(value="❌ Errores: 0")
        v_k_spd = tk.StringVar(value="🚀 Vel: —")
        v_k_eta = tk.StringVar(value="⏱️ Restante: —")

        for var, bg_c, fg_c in [
            (v_k_ok, "#f0fdf4", "#15803d"),
            (v_k_dup, "#f1f5f9", "#334155"),
            (v_k_404, "#fffbeb", "#b45309"),
            (v_k_err, "#fef2f2", BRAND_RED_DARK),
            (v_k_spd, "#eff6ff", "#1d4ed8"),
            (v_k_eta, "#f8fafc", "#0f172a"),
        ]:
            tk.Label(kpi_row, textvariable=var, bg=bg_c, fg=fg_c, font=("Segoe UI", 8, "bold"), padx=6, pady=3, relief="solid", bd=1).pack(side="left", padx=2)

        log_box = tk.Frame(lf_prog, bg="#ffffff")
        log_box.pack(fill="both", expand=True)
        txt_log = tk.Text(log_box, height=8, bg="#0f172a", fg="#e2e8f0", font=("Consolas", 8), relief="flat", state="disabled", wrap="word")
        scr_log = ttk.Scrollbar(log_box, orient="vertical", command=txt_log.yview)
        txt_log.configure(yscrollcommand=scr_log.set)
        txt_log.pack(side="left", fill="both", expand=True)
        scr_log.pack(side="right", fill="y")

        # --- Barra de botones ---
        btn_bar = tk.Frame(dlg, bg="#f8fafc")
        btn_bar.pack(fill="x", padx=12, pady=(0, 12))

        state = {
            "plan": None,
            "downloader": None,
            "running": False,
            "paused": False,
            "failed_tasks": [],
            "any_downloaded": False,
            "plan_gen": 0,
        }

        def _fmt_eta(sec: float) -> str:
            if sec <= 0:
                return "—"
            s = int(round(sec))
            if s < 60:
                return f"{s}s"
            m, rem_s = divmod(s, 60)
            if m < 60:
                return f"{m}m {rem_s:02d}s"
            h, rem_m = divmod(m, 60)
            return f"{h}h {rem_m:02d}m"

        def _append_log(line: str):
            def _do():
                if not dlg.winfo_exists():
                    return
                txt_log.configure(state="normal")
                txt_log.insert("end", line + "\n")
                if int(txt_log.index("end-1c").split(".")[0]) > 250:
                    txt_log.delete("1.0", "50.0")
                txt_log.see("end")
                txt_log.configure(state="disabled")

            try:
                if dlg.winfo_exists():
                    dlg.after(0, _do)
            except Exception:
                pass

        def _recalcular_plan(*_args):
            if state["running"]:
                return
            state["plan_gen"] += 1
            gen = state["plan_gen"]
            v_diag.set("⏳ Recalculando fotos faltantes...")
            scope = v_scope.get()
            lim = lim_lbl_to_num.get(v_limit.get(), 2)
            p_ord = ord_lbl_to_key.get(v_order.get(), "newest_first")

            def _scan_worker():
                restrict = None
                if scope == "filter":
                    refs, _tot = self._obtener_refs_bienes_filtro_actual(max_assets=100000)
                    restrict = refs
                plan = build_download_plan(
                    db_path=self.db_path,
                    photos_dir=self.photos_dir,
                    max_photos_per_asset=lim,
                    photo_order=p_ord,
                    restrict_asset_refs=restrict,
                )

                def _apply_plan():
                    if gen != state["plan_gen"] or not dlg.winfo_exists():
                        return
                    state["plan"] = plan
                    gb_str = f"{plan.estimated_mb / 1024.0:.2f} GB" if plan.estimated_mb >= 1024 else f"{plan.estimated_mb:.1f} MB"
                    v_diag.set(
                        f"📊 Faltan {plan.estimated_photos_to_download:,} fotos (~{gb_str}) para {plan.assets_needing_download:,} bienes  "
                        f"(Ya completos: {plan.assets_already_complete:,} · En disco: {plan.already_local_count:,})"
                    )
                    btn_start.configure(state="normal" if plan.estimated_photos_to_download > 0 else "disabled")
                    btn_bench.configure(state="normal" if plan.estimated_photos_to_download > 0 else "disabled")

                try:
                    if dlg.winfo_exists():
                        dlg.after(0, _apply_plan)
                except Exception:
                    pass

            threading.Thread(target=_scan_worker, daemon=True).start()

        def _set_running_ui(is_running: bool):
            state["running"] = is_running
            st_cfg = "disabled" if is_running else "readonly"
            cb_lim.configure(state=st_cfg)
            cb_ord.configure(state=st_cfg)
            cb_wrk.configure(state=st_cfg)
            btn_start.configure(state="disabled" if is_running else "normal")
            btn_bench.configure(state="disabled" if is_running else "normal")
            btn_pause.configure(state="normal" if is_running else "disabled", text="⏸ Pausar")
            btn_stop.configure(state="normal" if is_running else "disabled")
            btn_retry.configure(state="disabled" if (is_running or not state["failed_tasks"]) else "normal")

        def _run_download(tasks_override=None, sample_limit=None):
            if state["running"]:
                return
            plan = state["plan"]
            tasks = list(tasks_override) if tasks_override is not None else (list(plan.tasks) if plan else [])
            if not tasks:
                mb.showinfo("Todo completo", "No hay fotografías faltantes para descargar en el alcance elegido.", parent=dlg)
                return

            workers = worker_lbl_to_num.get(v_workers.get(), 8)
            dl = PhotoBulkDownloader(
                photos_dir=self.photos_dir,
                api_client=self.api_client,
                workers=workers,
                dedup_md5=bool(v_dedup_md5.get()),
            )
            state["downloader"] = dl
            state["paused"] = False
            _set_running_ui(True)
            pb.configure(value=0, maximum=100)
            is_bench = (sample_limit is not None)
            v_status.set(f"⚡ Midiendo velocidad real con {sample_limit} fotos ({workers} hilos)..." if is_bench else f"⬇️ Descargando con {workers} conexiones Keep-Alive...")
            _append_log(f"--- {'PRUEBA DE VELOCIDAD (' + str(sample_limit) + ' fotos)' if is_bench else 'INICIO DESCARGA'} · {workers} hilos ---")

            def _on_prog(st):
                pct = int(round((st.completed_photos / max(st.target_photos, 1)) * 100))

                def _upd():
                    if not dlg.winfo_exists():
                        return
                    pb.configure(value=min(100, max(0, pct)))
                    v_status.set(f"{st.completed_photos:,} / {st.target_photos:,} fotos ({pct}%)  ·  {st.current_label}")
                    v_k_ok.set(f"✅ Descargadas: {st.completed_photos:,}")
                    v_k_dup.set(f"⏭ Duplicadas: {st.skipped_duplicates:,}")
                    v_k_404.set(f"⚠️ 404: {st.not_found_404:,}")
                    v_k_err.set(f"❌ Errores: {st.errors:,}")
                    v_k_spd.set(f"🚀 {st.speed_photos_per_sec:.1f} f/s ({st.speed_kbps:.0f} KB/s)")
                    v_k_eta.set(f"⏱️ Restante: {_fmt_eta(st.eta_sec)}")

                try:
                    if dlg.winfo_exists():
                        dlg.after(0, _upd)
                except Exception:
                    pass

            def _worker():
                res = dl.run_tasks(tasks, progress_cb=_on_prog, log_cb=_append_log, max_photos_limit=sample_limit)

                def _done():
                    _set_running_ui(False)
                    if res.completed_photos > 0:
                        state["any_downloaded"] = True
                    state["failed_tasks"] = list(res.failed_tasks)
                    btn_retry.configure(state="normal" if state["failed_tasks"] else "disabled")
                    if not dlg.winfo_exists():
                        return

                    mb_dl = res.bytes_downloaded / (1024.0 * 1024.0)
                    if is_bench:
                        if res.speed_photos_per_sec > 0.05 and state["plan"]:
                            rem_total = max(0, state["plan"].estimated_photos_to_download - res.completed_photos)
                            proj_sec = rem_total / res.speed_photos_per_sec
                            v_bench.set(
                                f"⚡ Velocidad real medida: {res.speed_photos_per_sec:.1f} fotos/seg ({res.speed_kbps:.0f} KB/s)  ·  "
                                f"Tiempo estimado para el resto ({rem_total:,} fotos): {_fmt_eta(proj_sec)}"
                            )
                        else:
                            v_bench.set("⚠️ No se pudo medir velocidad (verifica conexión a internet o servidor).")
                        v_status.set(f"⚡ Prueba completada: {res.completed_photos} fotos guardadas ({mb_dl:.1f} MB) en {res.elapsed_sec:.1f}s.")
                        _append_log(f"✅ Prueba terminada: {res.completed_photos} fotos, {res.speed_photos_per_sec:.1f} f/s.")
                        _recalcular_plan()
                    else:
                        cancelled = dl.cancel_event.is_set()
                        v_status.set(
                            f"{'⏹ Detenido por usuario' if cancelled else '✅ Descarga finalizada'}: "
                            f"{res.completed_photos:,} descargadas ({mb_dl:.1f} MB) · {res.skipped_duplicates:,} dup · {res.not_found_404:,} (404) · {res.errors:,} errores."
                        )
                        _append_log(f"--- FIN: {res.completed_photos:,} fotos ({mb_dl:.1f} MB) en {_fmt_eta(res.elapsed_sec)} ---")
                        _recalcular_plan()
                        if not cancelled:
                            mb.showinfo(
                                "Descarga Completada",
                                f"Descarga finalizada en {_fmt_eta(res.elapsed_sec)}.\n\n"
                                f"• Descargadas: {res.completed_photos:,} ({mb_dl:.1f} MB)\n"
                                f"• Duplicadas omitidas (MD5): {res.skipped_duplicates:,}\n"
                                f"• No encontradas en servidor (404): {res.not_found_404:,}\n"
                                f"• Errores de red: {res.errors:,}",
                                parent=dlg,
                            )

                try:
                    if dlg.winfo_exists():
                        dlg.after(0, _done)
                except Exception:
                    pass

            threading.Thread(target=_worker, daemon=True).start()

        def _toggle_pause():
            dl = state["downloader"]
            if not dl or not state["running"]:
                return
            if not state["paused"]:
                dl.pause_event.clear()
                state["paused"] = True
                btn_pause.configure(text="▶ Reanudar")
                v_status.set("⏸ Descarga en pausa... (puedes reanudar cuando quieras)")
                _append_log("⏸ Pausado por el usuario.")
            else:
                dl.pause_event.set()
                state["paused"] = False
                btn_pause.configure(text="⏸ Pausar")
                v_status.set("▶ Reanudando descarga...")
                _append_log("▶ Reanudado.")

        def _stop_download():
            dl = state["downloader"]
            if dl and state["running"]:
                dl.cancel_event.set()
                dl.pause_event.set()
                v_status.set("⏹ Deteniendo hilos de forma segura...")
                _append_log("⏹ Deteniendo descarga (el progreso queda guardado para reanudar luego)...")

        def _close_dialog():
            if state["running"]:
                if not mb.askyesno("Descarga en curso", "Hay una descarga activa.\n¿Deseas detenerla y cerrar? (Podrás reanudarla luego sin perder lo bajado)", parent=dlg):
                    return
                _stop_download()
            dlg.destroy()
            if state["any_downloaded"]:
                self._refrescar_indice_local()
                self.cargar_pagina(self.page_current)

        btn_bench = tk.Button(
            btn_bar,
            text="⚡ Medir Velocidad (20 fotos)",
            bg=BRAND_RED_SOFT,
            fg=BRAND_RED_DARK,
            activebackground=BRAND_RED_SELECT,
            activeforeground=BRAND_RED_DARK,
            font=("Segoe UI", 8, "bold"),
            relief="solid",
            bd=1,
            padx=9,
            pady=5,
            cursor="hand2",
            command=lambda: _run_download(sample_limit=20),
        )
        btn_bench.pack(side="left", padx=(0, 6))

        btn_start = tk.Button(
            btn_bar,
            text="⬇️ Iniciar Descarga",
            bg=BRAND_RED,
            fg="#ffffff",
            activebackground=BRAND_RED_DARK,
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=lambda: _run_download(sample_limit=None),
        )
        btn_start.pack(side="left", padx=(0, 6))

        btn_pause = ttk.Button(btn_bar, text="⏸ Pausar", state="disabled", command=_toggle_pause)
        btn_pause.pack(side="left", padx=2)
        btn_stop = ttk.Button(btn_bar, text="⏹ Detener", state="disabled", command=_stop_download)
        btn_stop.pack(side="left", padx=2)
        btn_retry = ttk.Button(btn_bar, text="🔄 Reintentar Fallidas", state="disabled", command=lambda: _run_download(tasks_override=state["failed_tasks"]))
        btn_retry.pack(side="left", padx=2)
        ttk.Button(btn_bar, text="Cerrar", command=_close_dialog).pack(side="right")

        v_scope.trace_add("write", _recalcular_plan)
        cb_lim.bind("<<ComboboxSelected>>", _recalcular_plan)
        cb_ord.bind("<<ComboboxSelected>>", _recalcular_plan)
        dlg.protocol("WM_DELETE_WINDOW", _close_dialog)
        _recalcular_plan()
