import json
import os
import sqlite3
import threading
import tkinter as tk
from tkinter import messagebox as mb, scrolledtext, ttk

from services.db_mirror import (
    ensure_outbox_tables,
    reconciliar_tablas_locales_a_servidor,
    reconstruir_cola_desde_locales,
    sincronizar_cola_completa,
)
from services.sync_service import SyncService
from utils.api_client import (
    ApiManagerAcontarSacClient,
    clear_recent_http_traces,
    get_recent_http_traces,
    register_http_trace_listener,
    unregister_http_trace_listener,
)
from utils.helpers import resource_path


def _formatear_json_para_vista(obj, max_list_items: int = 15) -> str:
    """
    Formatea un diccionario/lista como JSON indentado legible.
    Si contiene listas masivas (como en initial_sync con miles de bienes),
    muestra el conteo total de cada lista y los primeros `max_list_items` elementos
    para que se vea exactamente la estructura JSON sin congelar la interfaz.
    """
    def _recortar(val):
        if isinstance(val, dict):
            nuevo = {}
            for k, v in val.items():
                if isinstance(v, list) and len(v) > max_list_items:
                    nuevo[f"{k} (total_items={len(v)}, mostrando primeros {max_list_items})"] = [
                        _recortar(x) for x in v[:max_list_items]
                    ]
                else:
                    nuevo[k] = _recortar(v)
            return nuevo
        if isinstance(val, list):
            if len(val) > max_list_items:
                return [_recortar(x) for x in val[:max_list_items]] + [
                    f"... ({len(val) - max_list_items} elementos adicionales omitidos en vista rápida)"
                ]
            return [_recortar(x) for x in val]
        return val

    try:
        procesado = _recortar(obj)
        return json.dumps(procesado, indent=2, ensure_ascii=False)
    except Exception:
        return str(obj)


def _resumen_respuesta(trace: dict) -> str:
    resp = trace.get("response_data")
    if isinstance(resp, dict):
        msg = resp.get("message") or resp.get("error") or ""
        data = resp.get("data")
        if isinstance(data, dict):
            # Si es initial_sync o sync_changes mostrar llaves y tamaños
            changes = data.get("changes") if isinstance(data.get("changes"), dict) else data
            resumen_listas = [
                f"{k}:{len(v)}" for k, v in changes.items() if isinstance(v, list)
            ]
            if resumen_listas:
                extra = ", ".join(resumen_listas)
                return f"{msg} [{extra}]".strip()
        if msg:
            return str(msg)
        return json.dumps(resp, ensure_ascii=False)[:140]
    return str(resp or "")[:140]


class Window_connection_test(tk.Toplevel):
    """Centro de Sincronización Bidireccional con Inspector de Peticiones y Respuestas JSON."""

    def __init__(self, root=None, custom_db_path: str = None):
        super().__init__(root)
        self.root = root
        self.title("Centro de Sincronización e Inspector HTTP/JSON - AEC S.A.C.")
        self.geometry("1140x760")
        self.minsize(940, 620)
        self.resizable(True, True)
        self.configure(bg="#f8fafc")

        try:
            self.iconbitmap(resource_path("img/favicon.ico"))
        except Exception:
            pass

        from utils.project_manager import ProjectManager
        self.projects = ProjectManager.load_projects()

        default_db = getattr(self.root, "db_path", None) or ProjectManager.get_active_db_path()
        self.db_path = custom_db_path or default_db
        self.db_path_var = tk.StringVar(value=self.db_path)

        active_p_id = ProjectManager.get_active_project_id()
        self.selected_project_id = tk.StringVar(value=active_p_id)

        # Auto-detectar proyecto por el nombre del archivo SQLite cargado
        db_lower = self.db_path.lower()
        if "project2" in db_lower or "proyecto2" in db_lower:
            if "proyecto_2" in self.projects:
                self.selected_project_id.set("proyecto_2")
        elif "orap2022" in db_lower or "proyecto1" in db_lower:
            if "proyecto_1" in self.projects:
                self.selected_project_id.set("proyecto_1")

        curr_p = self.projects.get(self.selected_project_id.get(), {})
        self.api_url_var = tk.StringVar(value=f"🌐 URL: {curr_p.get('api_url', '')}")
        self.db_stats_var = tk.StringVar(value="")

        self.status = tk.StringVar(value="Listo para sincronizar.")
        self.pending_summary = tk.StringVar(value="Cola pendiente: 0 cambios")
        self.http_stats_var = tk.StringVar(value="Peticiones: 0  |  ✅ Success: 0  |  ❌ Errores: 0")
        self.filtro_http_var = tk.StringVar(value="Todos")
        self.buscar_http_var = tk.StringVar(value="")
        self.log_json_completo_var = tk.BooleanVar(value=True)
        self.mostrar_listas_completas_var = tk.BooleanVar(value=False)

        self._traces_by_iid = {}
        self._all_traces = []

        self._configurar_estilos()
        self._build()
        self._centrar_ventana()
        self._actualizar_ui_proyecto()
        self._actualizar_estado_inicial()
        self._actualizar_resumen_db()

        # Cargar trazas previas de la sesión y suscribirse en tiempo real
        for tr in get_recent_http_traces():
            self._registrar_traza_en_memoria(tr, escribir_en_bitacora=False)
        self._aplicar_filtro_trazas()
        self._cargar_tabla_outbox()

        register_http_trace_listener(self._on_http_trace_from_thread)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _get_selected_project(self) -> dict:
        from utils.project_manager import ProjectManager
        p_id = self.selected_project_id.get()
        return self.projects.get(p_id) or ProjectManager.get_active_project()

    def _get_api_client(self, timeout=120):
        proj = self._get_selected_project()
        return ApiManagerAcontarSacClient(
            base_url=proj.get("api_url"),
            photos_base_url=proj.get("photos_url"),
            timeout=timeout,
        )

    def _actualizar_ui_proyecto(self):
        proj = self._get_selected_project()
        self.api_url_var.set(f"🌐 URL: {proj.get('api_url', '')}")
        if hasattr(self, "cb_proyecto"):
            for val in self.cb_proyecto["values"]:
                if f"[{proj.get('id')}]" in val:
                    self.cb_proyecto.set(val)
                    break

    def _on_proyecto_cambiado(self, _event=None):
        val = self.cb_proyecto.get()
        for p_id in self.projects:
            if f"[{p_id}]" in val:
                self.selected_project_id.set(p_id)
                break
        self._actualizar_ui_proyecto()
        proj = self._get_selected_project()
        self.log(f"🎯 Servidor de sincronización cambiado a: {proj.get('name')} ({proj.get('api_url')})", tag="url_tag")

    def seleccionar_otra_db(self, ruta_archivo=None):
        if not ruta_archivo:
            from tkinter import filedialog
            ruta = filedialog.askopenfilename(
                title="Seleccionar archivo de base de datos SQLite para sincronizar",
                filetypes=[
                    ("Archivos de Base de Datos (*.db, *.sqlite)", "*.db *.sqlite *.sqlite3"),
                    ("Todos los archivos", "*.*"),
                ],
                parent=self,
            )
            if not ruta:
                return
            ruta_archivo = os.path.abspath(ruta)

        if not os.path.exists(ruta_archivo):
            mb.showerror("Error", f"El archivo no existe:\n{ruta_archivo}", parent=self)
            return

        self.db_path = ruta_archivo
        self.db_path_var.set(self.db_path)

        # Auto-detectar servidor según nombre de archivo
        nombre_lower = os.path.basename(ruta_archivo).lower()
        if "project2" in nombre_lower or "proyecto2" in nombre_lower:
            if "proyecto_2" in self.projects:
                self.selected_project_id.set("proyecto_2")
        elif "orap2022" in nombre_lower or "proyecto1" in nombre_lower:
            if "proyecto_1" in self.projects:
                self.selected_project_id.set("proyecto_1")
        self._actualizar_ui_proyecto()

        self.log(f"📂 Base de datos externa cargada: {self.db_path}", tag="url_tag")
        self._refrescar_conteo_cola()
        self._actualizar_estado_inicial()
        self._actualizar_resumen_db()
        self._cargar_tabla_outbox()

    def restaurar_db_proyecto(self):
        from utils.project_manager import ProjectManager
        self.db_path = ProjectManager.get_active_db_path()
        self.db_path_var.set(self.db_path)
        self.selected_project_id.set(ProjectManager.get_active_project_id())
        self._actualizar_ui_proyecto()
        self.log(f"🏠 Restaurada base de datos del proyecto activo: {self.db_path}", tag="url_tag")
        self._refrescar_conteo_cola()
        self._actualizar_estado_inicial()
        self._actualizar_resumen_db()
        self._cargar_tabla_outbox()

    def _actualizar_resumen_db(self):
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            total_bienes = 0
            try:
                cur.execute("SELECT COUNT(*) FROM inventory_records")
                total_bienes = cur.fetchone()[0]
            except Exception:
                try:
                    cur.execute("SELECT COUNT(*) FROM assets")
                    total_bienes = cur.fetchone()[0]
                except Exception:
                    pass

            ensure_outbox_tables(cur)
            cur.execute("SELECT COUNT(*) FROM inventory_sync_outbox WHERE status = 'pending'")
            p_inv = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sync_mutations_outbox WHERE status = 'pending'")
            p_mut = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM inventory_sync_outbox WHERE status = 'conflict'")
            c_inv = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sync_mutations_outbox WHERE status = 'conflict'")
            c_mut = cur.fetchone()[0]
            conn.close()

            conf = c_inv + c_mut
            conf_txt = f" | ⚠️ Conflictos: {conf}" if conf > 0 else ""
            txt = f"📦 Total Registros: {total_bienes:,} | 📤 Cola Inv: {p_inv} | 📝 Cola Edic: {p_mut}{conf_txt}"
            self.db_stats_var.set(txt)
        except Exception as e:
            self.db_stats_var.set(f"Error leyendo BD: {e}")

    def _on_close(self):
        unregister_http_trace_listener(self._on_http_trace_from_thread)
        try:
            self.destroy()
        except Exception:
            pass

    def _configurar_estilos(self):
        style = ttk.Style(self)
        style.configure(
            "Sync.TLabelframe",
            background="#ffffff",
            bordercolor="#e2e8f0",
            relief="solid",
            borderwidth=1,
        )
        style.configure(
            "Sync.TLabelframe.Label",
            background="#ffffff",
            foreground="#1e293b",
            font=("Segoe UI", 9, "bold"),
        )

    def _centrar_ventana(self):
        self.update_idletasks()
        w = self.winfo_width()
        h = self.winfo_height()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 20)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _build(self):
        main_frame = tk.Frame(self, bg="#f8fafc", padx=14, pady=10)
        main_frame.pack(fill="both", expand=True)

        # 1. Encabezado
        header = tk.Frame(main_frame, bg="#f8fafc")
        header.pack(fill="x", pady=(0, 8))

        title_col = tk.Frame(header, bg="#f8fafc")
        title_col.pack(side="left", fill="x", expand=True)

        tk.Label(
            title_col,
            text="Centro de Sincronización e Inspector de Tráfico JSON (App ↔ Servidor)",
            bg="#f8fafc",
            fg="#0f172a",
            font=("Segoe UI", 12, "bold"),
            anchor="w",
        ).pack(fill="x")

        try:
            from utils.project_manager import ProjectManager
            active_proj = ProjectManager.get_active_project()
            db_file_name = os.path.basename(self.db_path)
            tk.Label(
                title_col,
                text=f"Proyecto: {active_proj.get('name')}  |  URL Base: {active_proj.get('api_url')}  |  BD Local: {db_file_name}",
                bg="#f8fafc",
                fg="#2563eb",
                font=("Segoe UI", 8, "bold"),
                anchor="w",
            ).pack(fill="x", pady=(2, 0))
        except Exception:
            pass

        chips_col = tk.Frame(header, bg="#f8fafc")
        chips_col.pack(side="right")

        self.lbl_http_stats = tk.Label(
            chips_col,
            textvariable=self.http_stats_var,
            bg="#f1f5f9",
            fg="#0f172a",
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=5,
            highlightbackground="#cbd5e1",
            highlightthickness=1,
        )
        self.lbl_http_stats.pack(side="left", padx=(0, 6))

        self.lbl_pending_chip = tk.Label(
            chips_col,
            textvariable=self.pending_summary,
            bg="#eff6ff",
            fg="#1d4ed8",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=5,
            highlightbackground="#bfdbfe",
            highlightthickness=1,
        )
        self.lbl_pending_chip.pack(side="left")

        # 2. Selector de Base de Datos y Servidor Destino
        card_db = ttk.LabelFrame(
            main_frame,
            text="  📁 Base de Datos SQLite a Sincronizar y Servidor Destino  ",
            style="Sync.TLabelframe",
            padding=(10, 6),
        )
        card_db.pack(fill="x", pady=(0, 8))

        row_db = tk.Frame(card_db, bg="#ffffff")
        row_db.pack(fill="x", pady=(2, 4))

        tk.Label(
            row_db,
            text="Archivo .db:",
            bg="#ffffff",
            fg="#1e293b",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 6))

        etr_db = ttk.Entry(
            row_db,
            textvariable=self.db_path_var,
            state="readonly",
            font=("Segoe UI", 8),
        )
        etr_db.pack(side="left", fill="x", expand=True, padx=(0, 6))

        ttk.Button(
            row_db,
            text="📂 Cargar otra BD...",
            command=self.seleccionar_otra_db,
        ).pack(side="left", padx=(0, 4))

        ttk.Button(
            row_db,
            text="🏠 BD Proyecto Activo",
            command=self.restaurar_db_proyecto,
        ).pack(side="left")

        row_proj = tk.Frame(card_db, bg="#ffffff")
        row_proj.pack(fill="x", pady=(2, 2))

        tk.Label(
            row_proj,
            text="Servidor:",
            bg="#ffffff",
            fg="#1e293b",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 6))

        project_values = [
            f"{p.get('name')} [{p_id}]" for p_id, p in self.projects.items()
        ]
        self.cb_proyecto = ttk.Combobox(
            row_proj,
            values=project_values,
            state="readonly",
            width=32,
            font=("Segoe UI", 8),
        )
        self.cb_proyecto.pack(side="left", padx=(0, 8))
        self.cb_proyecto.bind("<<ComboboxSelected>>", self._on_proyecto_cambiado)

        self.lbl_api_url = tk.Label(
            row_proj,
            textvariable=self.api_url_var,
            bg="#f1f5f9",
            fg="#0369a1",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=2,
            highlightbackground="#bae6fd",
            highlightthickness=1,
        )
        self.lbl_api_url.pack(side="left", padx=(0, 8))

        ttk.Button(
            row_proj,
            text="♻️ Reactivar Conflictos",
            command=self._reactivar_conflictos_manual,
        ).pack(side="left", padx=(0, 8))

        self.lbl_db_stats = tk.Label(
            row_proj,
            textvariable=self.db_stats_var,
            bg="#ffffff",
            fg="#334155",
            font=("Segoe UI", 8, "bold"),
            anchor="e",
        )
        self.lbl_db_stats.pack(side="right")

        # 3. Tarjeta de Controles y Estado
        card_ctrl = ttk.LabelFrame(
            main_frame,
            text="  Acciones de Sincronización  ",
            style="Sync.TLabelframe",
            padding=(12, 8),
        )
        card_ctrl.pack(fill="x", pady=(0, 8))

        btn_row = tk.Frame(card_ctrl, bg="#ffffff")
        btn_row.pack(fill="x", pady=(0, 6))

        self.btn_sync = ttk.Button(
            btn_row,
            text="🔄 Sincronizar Automático",
            command=self.ejecutar_sincronizacion,
        )
        self.btn_sync.pack(side="left", padx=(0, 6))

        self.btn_initial = ttk.Button(
            btn_row,
            text="📥 Initial Sync",
            command=self.ejecutar_initial_sync,
        )
        self.btn_initial.pack(side="left", padx=(0, 6))

        self.btn_changes = ttk.Button(
            btn_row,
            text="⚡ Sync Changes",
            command=self.ejecutar_sync_changes,
        )
        self.btn_changes.pack(side="left", padx=(0, 6))

        self.btn_push = ttk.Button(
            btn_row,
            text="📤 Subir Cola",
            command=self.enviar_cola_local,
        )
        self.btn_push.pack(side="left", padx=(0, 6))

        self.btn_ping = ttk.Button(
            btn_row,
            text="📡 Probar Conexión (Ping)",
            command=self.probar_conexion,
        )
        self.btn_ping.pack(side="left", padx=(0, 12))

        tk.Checkbutton(
            btn_row,
            text="Imprimir JSON en Bitácora",
            variable=self.log_json_completo_var,
            bg="#ffffff",
            fg="#334155",
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")

        status_row = tk.Frame(card_ctrl, bg="#f1f5f9", padx=10, pady=5)
        status_row.pack(fill="x")

        tk.Label(
            status_row,
            textvariable=self.status,
            bg="#f1f5f9",
            fg="#0f172a",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(fill="x")

        # 3. Pestañas: Inspector HTTP/JSON | Bitácora en Vivo | Cola Local (Outbox)
        self.notebook = ttk.Notebook(main_frame)
        self.notebook.pack(fill="both", expand=True)

        self._build_tab_inspector_http()
        self._build_tab_bitacora()
        self._build_tab_outbox()

    def _build_tab_inspector_http(self):
        tab_http = tk.Frame(self.notebook, bg="#ffffff", padx=8, pady=8)
        self.notebook.add(tab_http, text=" 📡 Inspector de Peticiones y Respuestas JSON (URLs / Success / Errores) ")

        # Barra de filtro del inspector
        filter_bar = tk.Frame(tab_http, bg="#f8fafc", bd=1, relief="solid", padx=8, pady=5)
        filter_bar.pack(fill="x", pady=(0, 6))

        tk.Label(filter_bar, text="Filtrar Resultado:", bg="#f8fafc", fg="#334155", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 4)
        )
        cb_filtro = ttk.Combobox(
            filter_bar,
            textvariable=self.filtro_http_var,
            values=["Todos", "✅ Solo Success", "❌ Solo Errores"],
            state="readonly",
            width=16,
            font=("Segoe UI", 8),
        )
        cb_filtro.pack(side="left", padx=(0, 10))
        cb_filtro.bind("<<ComboboxSelected>>", lambda _e: self._aplicar_filtro_trazas())

        tk.Label(filter_bar, text="Buscar en URL o JSON:", bg="#f8fafc", fg="#334155", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 4)
        )
        etr_b = ttk.Entry(filter_bar, textvariable=self.buscar_http_var, width=26, font=("Segoe UI", 8))
        etr_b.pack(side="left", padx=(0, 4))
        etr_b.bind("<KeyRelease>", lambda _e: self._aplicar_filtro_trazas())

        ttk.Button(
            filter_bar,
            text="✖",
            width=3,
            command=lambda: (self.buscar_http_var.set(""), self._aplicar_filtro_trazas()),
        ).pack(side="left", padx=(0, 10))

        tk.Checkbutton(
            filter_bar,
            text="Expandir arrays masivos (>15 items)",
            variable=self.mostrar_listas_completas_var,
            command=self._on_select_trace,
            bg="#f8fafc",
            fg="#334155",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=(0, 8))

        ttk.Button(
            filter_bar,
            text="🧹 Limpiar Peticiones",
            command=self._limpiar_trazas_ui,
        ).pack(side="right", padx=(4, 0))

        ttk.Button(
            filter_bar,
            text="📋 Copiar Petición + Respuesta JSON",
            command=self._copiar_json_seleccionado,
        ).pack(side="right", padx=4)

        # PanedWindow vertical: arriba tabla de llamadas URL, abajo visor doble Request JSON / Response JSON
        paned_v = ttk.PanedWindow(tab_http, orient="vertical")
        paned_v.pack(fill="both", expand=True)

        # --- Parte Superior: Tabla de Llamadas HTTP ---
        table_frame = tk.Frame(paned_v, bg="#ffffff")
        paned_v.add(table_frame, weight=2)
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        cols = ("seq", "hora", "resultado", "http_code", "tiempo", "url", "resumen")
        self.tree_http = ttk.Treeview(table_frame, columns=cols, show="headings", height=7)
        self.tree_http.heading("seq", text="#")
        self.tree_http.heading("hora", text="Hora")
        self.tree_http.heading("resultado", text="Estado")
        self.tree_http.heading("http_code", text="HTTP")
        self.tree_http.heading("tiempo", text="Tiempo")
        self.tree_http.heading("url", text="URL Llamada")
        self.tree_http.heading("resumen", text="Mensaje / Resumen JSON Recibido")

        self.tree_http.column("seq", width=42, anchor="center", stretch=False)
        self.tree_http.column("hora", width=85, anchor="center", stretch=False)
        self.tree_http.column("resultado", width=95, anchor="center", stretch=False)
        self.tree_http.column("http_code", width=58, anchor="center", stretch=False)
        self.tree_http.column("tiempo", width=68, anchor="e", stretch=False)
        self.tree_http.column("url", width=330, anchor="w", stretch=False)
        self.tree_http.column("resumen", width=390, anchor="w", stretch=True)

        self.tree_http.tag_configure("ok", background="#f0fdf4", foreground="#166534")
        self.tree_http.tag_configure("err", background="#fef2f2", foreground="#991b1b")

        sb_y = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree_http.yview)
        sb_x = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree_http.xview)
        self.tree_http.configure(yscrollcommand=sb_y.set, xscrollcommand=sb_x.set)

        self.tree_http.grid(row=0, column=0, sticky="nsew")
        sb_y.grid(row=0, column=1, sticky="ns")
        sb_x.grid(row=1, column=0, sticky="ew")
        self.tree_http.bind("<<TreeviewSelect>>", self._on_select_trace)

        # --- Parte Inferior: Visor Lado a Lado (Request Payload JSON vs Response JSON) ---
        paned_h = ttk.PanedWindow(paned_v, orient="horizontal")
        paned_v.add(paned_h, weight=3)

        req_box = ttk.LabelFrame(
            paned_h,
            text=" 📤 PETICIÓN ENVIADA AL SERVIDOR (URL & Payload JSON) ",
            style="Sync.TLabelframe",
            padding=6,
        )
        paned_h.add(req_box, weight=1)

        self.txt_req_json = scrolledtext.ScrolledText(
            req_box,
            wrap="none",
            bg="#0f172a",
            fg="#38bdf8",
            insertbackground="#ffffff",
            font=("Consolas", 9),
            relief="flat",
            padx=8,
            pady=6,
        )
        self.txt_req_json.pack(fill="both", expand=True)

        resp_box = ttk.LabelFrame(
            paned_h,
            text=" 📥 RESPUESTA DEL SERVIDOR (HTTP Status & Formato JSON Recibido) ",
            style="Sync.TLabelframe",
            padding=6,
        )
        paned_h.add(resp_box, weight=2)

        self.txt_resp_json = scrolledtext.ScrolledText(
            resp_box,
            wrap="none",
            bg="#0f172a",
            fg="#a7f3d0",
            insertbackground="#ffffff",
            font=("Consolas", 9),
            relief="flat",
            padx=8,
            pady=6,
        )
        self.txt_resp_json.pack(fill="both", expand=True)

    def _build_tab_bitacora(self):
        tab_log = tk.Frame(self.notebook, bg="#ffffff", padx=8, pady=8)
        self.notebook.add(tab_log, text=" 📜 Bitácora de Operaciones en Vivo ")

        top_l = tk.Frame(tab_log, bg="#ffffff")
        top_l.pack(fill="x", pady=(0, 4))
        tk.Label(
            top_l,
            text="Registro cronológico de sincronización, URLs llamadas, payloads enviados y respuestas JSON:",
            bg="#ffffff",
            fg="#475569",
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left")
        ttk.Button(
            top_l,
            text="🧹 Limpiar Bitácora",
            command=self._limpiar_bitacora,
        ).pack(side="right")

        self.log_area = scrolledtext.ScrolledText(
            tab_log,
            height=18,
            wrap="word",
            state="disabled",
            bg="#0f172a",
            fg="#e2e8f0",
            insertbackground="#ffffff",
            font=("Consolas", 9),
            relief="flat",
            padx=10,
            pady=8,
        )
        self.log_area.pack(fill="both", expand=True)
        self.log_area.tag_config("ok_tag", foreground="#4ade80")
        self.log_area.tag_config("err_tag", foreground="#f87171")
        self.log_area.tag_config("url_tag", foreground="#38bdf8")

    def _build_tab_outbox(self):
        tab_out = tk.Frame(self.notebook, bg="#ffffff", padx=8, pady=8)
        self.notebook.add(tab_out, text=" 📦 Cola Local Pendiente / Conflictos (SQLite Outbox) ")

        bar = tk.Frame(tab_out, bg="#f8fafc", bd=1, relief="solid", padx=8, pady=5)
        bar.pack(fill="x", pady=(0, 6))

        tk.Label(
            bar,
            text="Registros guardados localmente pendientes de subir o con error reportado por el servidor:",
            bg="#f8fafc",
            fg="#334155",
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left")

        ttk.Button(
            bar,
            text="🔄 Actualizar Lista",
            command=self._cargar_tabla_outbox,
        ).pack(side="right", padx=(4, 0))

        ttk.Button(
            bar,
            text="♻️ Reactivar Conflictos a 'pending'",
            command=self._reactivar_conflictos_manual,
        ).pack(side="right", padx=4)

        cols = ("origen", "tipo", "clave", "estado", "intentos", "fecha", "error", "payload")
        self.tree_outbox = ttk.Treeview(tab_out, columns=cols, show="headings", height=12)
        self.tree_outbox.heading("origen", text="Cola")
        self.tree_outbox.heading("tipo", text="Operación")
        self.tree_outbox.heading("clave", text="ID / Clave")
        self.tree_outbox.heading("estado", text="Estado")
        self.tree_outbox.heading("intentos", text="Intentos")
        self.tree_outbox.heading("fecha", text="Fecha Local")
        self.tree_outbox.heading("error", text="Último Error del Servidor")
        self.tree_outbox.heading("payload", text="Datos / JSON a Enviar")

        self.tree_outbox.column("origen", width=95, anchor="center", stretch=False)
        self.tree_outbox.column("tipo", width=115, anchor="center", stretch=False)
        self.tree_outbox.column("clave", width=85, anchor="center", stretch=False)
        self.tree_outbox.column("estado", width=75, anchor="center", stretch=False)
        self.tree_outbox.column("intentos", width=60, anchor="center", stretch=False)
        self.tree_outbox.column("fecha", width=125, anchor="center", stretch=False)
        self.tree_outbox.column("error", width=230, anchor="w", stretch=False)
        self.tree_outbox.column("payload", width=300, anchor="w", stretch=True)

        self.tree_outbox.tag_configure("conflict", background="#fef2f2", foreground="#991b1b")
        self.tree_outbox.tag_configure("pending", background="#eff6ff", foreground="#1e3a8a")

        sb_out = ttk.Scrollbar(tab_out, orient="vertical", command=self.tree_outbox.yview)
        self.tree_outbox.configure(yscrollcommand=sb_out.set)
        self.tree_outbox.pack(side="left", fill="both", expand=True)
        sb_out.pack(side="right", fill="y")

    # -------------------------------------------------------------------------
    # RECEPCIÓN Y VISUALIZACIÓN EN TIEMPO REAL DE PETICIONES Y RESPUESTAS HTTP
    # -------------------------------------------------------------------------
    def _on_http_trace_from_thread(self, trace: dict):
        if not self.winfo_exists():
            return
        try:
            self.after(0, lambda tr=trace: self._procesar_nueva_traza_ui(tr))
        except Exception:
            pass

    def _registrar_traza_en_memoria(self, trace: dict, escribir_en_bitacora: bool = True):
        self._all_traces.append(trace)
        total = len(self._all_traces)
        ok_cnt = sum(1 for t in self._all_traces if t.get("ok"))
        err_cnt = total - ok_cnt
        self.http_stats_var.set(f"Peticiones: {total}  |  ✅ Success: {ok_cnt}  |  ❌ Errores: {err_cnt}")

        if escribir_en_bitacora and self.log_json_completo_var.get():
            estado_txt = "✅ SUCCESS" if trace.get("ok") else "❌ ERROR"
            code_txt = trace.get("status_code") if trace.get("status_code") is not None else "SIN RED"
            url_txt = trace.get("url", "")
            ms = trace.get("elapsed_ms", 0)
            req_str = _formatear_json_para_vista(trace.get("request_payload"), max_list_items=5)
            resp_str = _formatear_json_para_vista(trace.get("response_data"), max_list_items=5)
            bloque = (
                f"\n──────────────────────────────────────────────────────────────────────\n"
                f"[{trace.get('timestamp')}] {estado_txt} (HTTP {code_txt} - {ms} ms)\n"
                f"🌐 URL: {trace.get('method')} {url_txt}\n"
                f"📤 PAYLOAD ENVIADO:\n{req_str}\n"
                f"📥 RESPUESTA JSON:\n{resp_str}\n"
                f"──────────────────────────────────────────────────────────────────────"
            )
            self.log(bloque, tag="ok_tag" if trace.get("ok") else "err_tag")

    def _procesar_nueva_traza_ui(self, trace: dict):
        if not self.winfo_exists():
            return
        self._registrar_traza_en_memoria(trace, escribir_en_bitacora=True)
        if self._cumple_filtro_traza(trace):
            iid = self._insertar_fila_tree_http(trace, al_inicio=True)
            # Seleccionar automáticamente la primera petición o si es un error
            if len(self.tree_http.get_children()) == 1 or not trace.get("ok"):
                self.tree_http.selection_set(iid)
                self._on_select_trace()

    def _cumple_filtro_traza(self, trace: dict) -> bool:
        modo = self.filtro_http_var.get()
        if modo == "✅ Solo Success" and not trace.get("ok"):
            return False
        if modo == "❌ Solo Errores" and trace.get("ok"):
            return False

        q = self.buscar_http_var.get().strip().lower()
        if q:
            texto_busqueda = (
                f"{trace.get('url', '')} {trace.get('status_code', '')} "
                f"{json.dumps(trace.get('request_payload'), ensure_ascii=False)} "
                f"{_resumen_respuesta(trace)}"
            ).lower()
            if q not in texto_busqueda:
                return False
        return True

    def _insertar_fila_tree_http(self, trace: dict, al_inicio: bool = False) -> str:
        iid = f"tr_{trace.get('seq')}"
        self._traces_by_iid[iid] = trace
        est_txt = "✅ SUCCESS" if trace.get("ok") else "❌ ERROR"
        code_txt = str(trace.get("status_code")) if trace.get("status_code") is not None else "ERR"
        ms_txt = f"{trace.get('elapsed_ms', 0)} ms"
        resumen = _resumen_respuesta(trace)
        tag = "ok" if trace.get("ok") else "err"
        pos = 0 if al_inicio else "end"
        self.tree_http.insert(
            "",
            pos,
            iid=iid,
            values=(
                trace.get("seq"),
                trace.get("timestamp"),
                est_txt,
                code_txt,
                ms_txt,
                trace.get("url"),
                resumen,
            ),
            tags=(tag,),
        )
        return iid

    def _aplicar_filtro_trazas(self):
        for item in self.tree_http.get_children():
            self.tree_http.delete(item)
        self._traces_by_iid.clear()

        for tr in reversed(self._all_traces):
            if self._cumple_filtro_traza(tr):
                self._insertar_fila_tree_http(tr, al_inicio=False)

        children = self.tree_http.get_children()
        if children:
            self.tree_http.selection_set(children[0])
            self._on_select_trace()

    def _on_select_trace(self, _event=None):
        sel = self.tree_http.selection()
        if not sel:
            return
        trace = self._traces_by_iid.get(sel[0])
        if not trace:
            return

        max_items = 999999 if self.mostrar_listas_completas_var.get() else 15
        req_formatted = _formatear_json_para_vista(trace.get("request_payload"), max_list_items=max_items)
        resp_formatted = _formatear_json_para_vista(trace.get("response_data"), max_list_items=max_items)

        est_txt = "✅ SUCCESS" if trace.get("ok") else "❌ ERROR"
        code_txt = trace.get("status_code") if trace.get("status_code") is not None else "SIN CONEXIÓN"

        req_header = (
            f"Método: {trace.get('method')}\n"
            f"URL:    {trace.get('url')}\n"
            f"Hora:   {trace.get('timestamp')}\n"
            f"--------------------------------------------------\n"
            f"{req_formatted}\n"
        )
        resp_header = (
            f"Resultado: {est_txt}  |  Código HTTP: {code_txt}  |  Tiempo: {trace.get('elapsed_ms')} ms\n"
            f"Endpoint:  {trace.get('endpoint')}\n"
            f"--------------------------------------------------------------------------\n"
            f"{resp_formatted}\n"
        )

        self.txt_req_json.delete("1.0", "end")
        self.txt_req_json.insert("1.0", req_header)

        self.txt_resp_json. configure(fg="#a7f3d0" if trace.get("ok") else "#fca5a5")
        self.txt_resp_json.delete("1.0", "end")
        self.txt_resp_json.insert("1.0", resp_header)

    def _copiar_json_seleccionado(self):
        req_txt = self.txt_req_json.get("1.0", "end-1c").strip()
        resp_txt = self.txt_resp_json.get("1.0", "end-1c").strip()
        if not req_txt and not resp_txt:
            return
        full = f"=== PETICIÓN ENVIADA ===\n{req_txt}\n\n=== RESPUESTA DEL SERVIDOR ===\n{resp_txt}"
        self.clipboard_clear()
        self.clipboard_append(full)
        self.status.set("📋 Petición y Respuesta JSON copiadas al portapapeles.")

    def _limpiar_trazas_ui(self):
        clear_recent_http_traces()
        self._all_traces.clear()
        self._traces_by_iid.clear()
        for item in self.tree_http.get_children():
            self.tree_http.delete(item)
        self.txt_req_json.delete("1.0", "end")
        self.txt_resp_json.delete("1.0", "end")
        self.http_stats_var.set("Peticiones: 0  |  ✅ Success: 0  |  ❌ Errores: 0")

    def _limpiar_bitacora(self):
        self.log_area.configure(state="normal")
        self.log_area.delete("1.0", "end")
        self.log_area.configure(state="disabled")

    def _cargar_tabla_outbox(self):
        if not hasattr(self, "tree_outbox"):
            return
        for item in self.tree_outbox.get_children():
            self.tree_outbox.delete(item)
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            ensure_outbox_tables(cur)

            cur.execute("""
                SELECT record_id, codigo_ubicacion_final, user_id, created_at, attempts, COALESCE(last_error, ''), status
                FROM inventory_sync_outbox
                ORDER BY CASE WHEN status = 'conflict' THEN 0 ELSE 1 END, id DESC
                LIMIT 500
            """)
            for rec_id, ubic, uid, f_cr, att, l_err, st in cur.fetchall():
                payload_s = json.dumps({"id": rec_id, "codigo_ubicacion_final": ubic, "user_id": uid}, ensure_ascii=False)
                self.tree_outbox.insert(
                    "",
                    "end",
                    values=("Inventario", "update_ubicacion_final", rec_id, st, att, f_cr, l_err, payload_s),
                    tags=("conflict" if st == "conflict" else "pending",),
                )

            cur.execute("""
                SELECT entity_type, entity_key, payload, created_at, attempts, COALESCE(last_error, ''), status
                FROM sync_mutations_outbox
                ORDER BY CASE WHEN status = 'conflict' THEN 0 ELSE 1 END, id DESC
                LIMIT 500
            """)
            for etype, ekey, pay, f_cr, att, l_err, st in cur.fetchall():
                self.tree_outbox.insert(
                    "",
                    "end",
                    values=("Mutaciones", etype, ekey, st, att, f_cr, l_err, pay),
                    tags=("conflict" if st == "conflict" else "pending",),
                )
            conn.close()
        except Exception as e:
            print(f"Error cargando outbox: {e}")

    def _reactivar_conflictos_manual(self):
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            ensure_outbox_tables(cur)
            res = reconstruir_cola_desde_locales(cur, reintentar_conflictos=True)
            cur.execute("UPDATE sync_mutations_outbox SET status = 'pending', attempts = 0 WHERE status = 'conflict'")
            mut_reactivadas = cur.rowcount
            conn.commit()
            conn.close()
            self._refrescar_conteo_cola()
            self._actualizar_resumen_db()
            self._cargar_tabla_outbox()
            total_r = res.get("reactivados", 0) + mut_reactivadas
            msg = f"♻️ Reactivados {total_r} registros ({res.get('reactivados', 0)} inventarios, {mut_reactivadas} mutaciones/ediciones)."
            self.status.set(msg)
            self.log(msg, tag="ok_tag")
            mb.showinfo(
                "Conflictos Reactivados",
                f"Se han reactivado {total_r} registros en la cola a estado 'pending'.\n"
                f"Ahora puede hacer clic en '⚡ Sync Changes' o '📤 Subir Cola' para enviarlos al servidor.",
                parent=self,
            )
        except Exception as e:
            mb.showerror("Error", str(e), parent=self)

    def log(self, text, tag=None):
        """Escribe mensajes en la bitácora de la interfaz."""
        if not self.winfo_exists():
            return
        self.log_area.configure(state="normal")
        if tag:
            self.log_area.insert("end", f"{text}\n", tag)
        else:
            self.log_area.insert("end", f"{text}\n")
        self.log_area.see("end")
        self.log_area.configure(state="disabled")

    def _refrescar_conteo_cola(self, conn=None):
        """Actualiza el chip con el conteo de cambios pendientes en SQLite (incluyendo avances offline)."""
        close_after = False
        try:
            if conn is None:
                conn = sqlite3.connect(self.db_path)
                close_after = True
            cur = conn.cursor()
            ensure_outbox_tables(cur)
            rec = reconstruir_cola_desde_locales(cur, reintentar_conflictos=False)
            if rec.get("recuperados"):
                conn.commit()
            cur.execute("SELECT COUNT(*) FROM inventory_sync_outbox WHERE status = 'pending'")
            n_inv = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sync_mutations_outbox WHERE status = 'pending'")
            n_mut = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM inventory_sync_outbox WHERE status = 'conflict'")
            c_inv = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sync_mutations_outbox WHERE status = 'conflict'")
            c_mut = cur.fetchone()[0]
            total = n_inv + n_mut
            conflictos = c_inv + c_mut
            extra_conf = f" | ⚠️ {conflictos} obs." if conflictos > 0 else ""
            self.pending_summary.set(f"📤 Cola pendiente: {total} ({n_inv} inv. / {n_mut} edic.){extra_conf}")
        except Exception:
            pass
        finally:
            if close_after and conn:
                conn.close()
        self._cargar_tabla_outbox()

    def _actualizar_estado_inicial(self):
        """Verifica la base de datos al abrir la ventana o cambiar de archivo."""
        try:
            db_conn = sqlite3.connect(self.db_path)
            sync_service = SyncService(db_conn)
            self._refrescar_conteo_cola(db_conn)

            if sync_service.is_initial_sync_done():
                last_sync = sync_service.get_last_sync_timestamp()
                self.status.set(f"Estado: Base de datos lista | Último sync: {last_sync or 'N/A'}")
                self.log(f"✅ Base de datos verificada: {os.path.basename(self.db_path)} ({last_sync or 'Inicializada'}).")
            else:
                self.status.set("Estado: Requiere Sincronización Inicial (Initial Sync)")
                self.log("⚠️ La base de datos local no cuenta con Initial Sync previo.")

            db_conn.close()
        except Exception as e:
            self.log(f"❌ Error al consultar SQLite: {e}")

    def _set_buttons_state(self, state: str):
        for btn in (self.btn_sync, self.btn_initial, self.btn_changes, self.btn_push, self.btn_ping):
            try:
                btn.configure(state=state)
            except Exception:
                pass

    def ejecutar_initial_sync(self):
        """Fuerza la ejecución explícita de Initial Sync (con advertencia, confirmación, respaldo y protección)."""
        confirma = mb.askyesno(
            title="⚠️ Advertencia: Descarga Inicial (Initial Sync)",
            message="¿Está seguro de ejecutar la Descarga Inicial Completa (Initial Sync)?\n\n"
                    "⚠️ ADVERTENCIAS IMPORTANTES:\n"
                    "• Esta operación descargará todo el catálogo de bienes, ubicaciones y usuarios desde el servidor.\n"
                    "• Dependiendo del tamaño de los datos y su conexión, puede tardar varios minutos.\n\n"
                    "🛡️ PROTECCIÓN DE DATOS:\n"
                    "• Se creará un respaldo automático previo en la carpeta 'backups/'.\n"
                    "• Se enviarán primero sus cambios locales pendientes.\n"
                    "• Ningún bien inventariado localmente será borrado.\n\n"
                    "¿Desea continuar con la descarga inicial?",
            parent=self
        )
        if not confirma:
            return

        self._set_buttons_state("disabled")
        self.status.set("Creando respaldo preventivo, subiendo cola local y descargando catálogo (Initial Sync)...")
        self.log("🛡️ Creando respaldo en carpeta 'backups/', subiendo avances locales y ejecutando Initial Sync...")

        def _prog(msg):
            self.after(0, lambda m=msg: self.status.set(m))
            self.after(0, lambda m=msg: self.log(m))

        def _hilo():
            try:
                db_conn = sqlite3.connect(self.db_path)
                sync_service = SyncService(db_conn)
                client = self._get_api_client(timeout=180)
                resultado = sync_service.execute_initial_sync(client, progress_callback=_prog)
                db_conn.close()
                self.after(0, self._refrescar_conteo_cola)
                self.after(0, self._actualizar_resumen_db)
                self.after(0, self._finalizar_sincronizacion, resultado)
            except Exception as e:
                self.after(0, self._finalizar_sincronizacion, {"status": "error", "message": str(e)})

        threading.Thread(target=_hilo, daemon=True).start()

    def ejecutar_sync_changes(self):
        """Fuerza la ejecución explícita de Sync Changes (subida completa por lotes + descarga diferencial)."""
        self._set_buttons_state("disabled")
        self.status.set("Subiendo todo el trabajo local y consultando novedades (Sync Changes)...")
        self.log("⚡ Subiendo cola local completa por lotes y consultando novedades en el servidor (Sync Changes)...")

        def _prog(msg):
            self.after(0, lambda m=msg: self.status.set(m))
            self.after(0, lambda m=msg: self.log(m))

        def _hilo():
            try:
                db_conn = sqlite3.connect(self.db_path)
                sync_service = SyncService(db_conn)
                client = self._get_api_client(timeout=120)
                resultado = sync_service.execute_sync_changes(client, progress_callback=_prog)
                db_conn.close()
                self.after(0, self._refrescar_conteo_cola)
                self.after(0, self._actualizar_resumen_db)
                self.after(0, self._finalizar_sincronizacion, resultado)
            except Exception as e:
                self.after(0, self._finalizar_sincronizacion, {"status": "error", "message": str(e)})

        threading.Thread(target=_hilo, daemon=True).start()

    def probar_conexion(self):
        """Lanza un hilo para verificar respuesta del servidor."""
        self._set_buttons_state("disabled")
        self.status.set("Comprobando servidor (/query/response/ping)...")
        threading.Thread(target=self._hilo_ping, daemon=True).start()

    def _hilo_ping(self):
        try:
            client = self._get_api_client(timeout=10)
            res = client.ping()
            self.after(0, lambda: self.log(f"📡 Respuesta servidor ({client.base_url}): {json.dumps(res, ensure_ascii=False)}", tag="ok_tag"))
            self.after(0, lambda: self.status.set("Servidor en línea (200 OK)."))
        except Exception as e:
            self.after(0, lambda: self.log(f"❌ Error de conexión: {e}", tag="err_tag"))
            self.after(0, lambda: self.status.set("Servidor no disponible."))
        finally:
            self.after(0, lambda: self._set_buttons_state("normal"))

    def enviar_cola_local(self):
        """Envía únicamente los cambios pendientes locales al servidor."""
        self._set_buttons_state("disabled")
        self.status.set("Enviando cambios locales pendientes al servidor...")
        threading.Thread(target=self._hilo_enviar_cola, daemon=True).start()

    def _hilo_enviar_cola(self):
        db_conn = None
        try:
            db_conn = sqlite3.connect(self.db_path)
            reconciliar_tablas_locales_a_servidor(db_conn)

            def _prog(msg):
                self.after(0, lambda m=msg: self.status.set(m))
                self.after(0, lambda m=msg: self.log(m))

            client = self._get_api_client(timeout=45)
            total_synced = 0
            last_res = {}
            for _ciclo in range(10):
                res = sincronizar_cola_completa(
                    client,
                    limite=5000,
                    reintentar_conflictos=(_ciclo == 0),
                    progress_callback=_prog,
                    db_connection=db_conn,
                )
                last_res = res
                lote = int(res.get("synced", 0))
                total_synced += lote
                if res.get("network_failed") or res.get("pending", 0) == 0 or lote == 0:
                    break

            pending = last_res.get("pending", 0)
            conflicts = last_res.get("conflicts", 0)
            last_err = last_res.get("last_error", "")

            self.after(0, self._refrescar_conteo_cola)
            self.after(0, self._actualizar_resumen_db)
            if pending == 0 and conflicts == 0:
                self.after(0, lambda: self.log(f"📤 Cola enviada con éxito ({total_synced} cambios sincronizados).", tag="ok_tag"))
                self.after(0, lambda: self.status.set("Cola local enviada completamente."))
            else:
                det_txt = f" | Detalle: {last_err}" if last_err else ""
                self.after(0, lambda: self.log(
                    f"⚠️ Se enviaron {total_synced} cambios; quedan {pending} pendientes y {conflicts} con observación{det_txt}.",
                    tag="err_tag",
                ))
                self.after(0, lambda: self.status.set(f"Subidos: {total_synced} | Pendientes: {pending} | Obs: {conflicts}"))
        except Exception as e:
            self.after(0, lambda: self.log(f"❌ Error al enviar cola local: {e}", tag="err_tag"))
            self.after(0, lambda: self.status.set("Error al enviar cola local."))
        finally:
            if db_conn:
                try:
                    db_conn.close()
                except Exception:
                    pass
            self.after(0, lambda: self._set_buttons_state("normal"))

    def ejecutar_sincronizacion(self):
        """Bloquea botones e inicia el proceso de sincronización bidireccional."""
        self._set_buttons_state("disabled")
        threading.Thread(target=self._hilo_sincronizacion, daemon=True).start()

    def _hilo_sincronizacion(self):
        try:
            db_conn = sqlite3.connect(self.db_path)
            sync_service = SyncService(db_conn)
            client = self._get_api_client(timeout=120)

            def _prog(msg):
                self.after(0, lambda m=msg: self.status.set(m))
                self.after(0, lambda m=msg: self.log(m))

            if not sync_service.is_initial_sync_done():
                self.after(0, lambda: self.status.set("Descargando catálogo completo (Initial Sync)..."))
                self.after(0, lambda: self.log("🚀 Iniciando descarga masiva e inserción en SQLite..."))
                resultado = sync_service.execute_initial_sync(client, progress_callback=_prog)
            else:
                self.after(0, lambda: self.status.set("Sincronizando cambios locales y descargando novedades..."))
                self.after(0, lambda: self.log("⚡ Subiendo cola local y consultando novedades en el servidor..."))
                resultado = sync_service.execute_sync_changes(client, progress_callback=_prog)

            db_conn.close()
            self.after(0, self._refrescar_conteo_cola)
            self.after(0, self._actualizar_resumen_db)
            self.after(0, self._finalizar_sincronizacion, resultado)

        except Exception as e:
            error_res = {"status": "error", "message": f"Excepción en hilo: {str(e)}"}
            self.after(0, self._finalizar_sincronizacion, error_res)

    def _finalizar_sincronizacion(self, resultado):
        st = resultado.get("status")
        if st == "success":
            self.log(f"🎉 ¡ÉXITO! {resultado.get('message')}", tag="ok_tag")
            indicators = resultado.get("indicators") or []
            if indicators:
                self.log("📊 Indicadores de descarga por tabla:")
                for linea in indicators:
                    self.log(f"   • {linea}")

            # Detalle de bienes recibidos si vinieron en sync_changes
            bienes_desc = resultado.get("bienes_descargados") or []
            if bienes_desc:
                self.log(f"📦 Bienes recibidos del servidor ({len(bienes_desc)}):")
                for b in bienes_desc[:15]:
                    f_inv = b.get('fecha_inventariado') or 'Sin fecha'
                    inv_dor = b.get('inventariador') or 'Sin inventariador'
                    self.log(f"   • Cód: {b.get('codigo_patrimonial') or b.get('codigo_interno')} | {b.get('denominacion')} | Ubic: {b.get('codigo_ubicacion_final')} | Fecha: {f_inv} | Inv: {inv_dor}")
                if len(bienes_desc) > 15:
                    self.log(f"   ... ({len(bienes_desc) - 15} bienes adicionales recibidos)")

            # Alerta destacada por posibles conflictos de duplicidad o doble registro
            conflictos = resultado.get("conflictos_duplicidad") or []
            if conflictos:
                self.log(f"⚠️ ATENCIÓN: Se detectaron {len(conflictos)} posibles conflictos / dobles registros:", tag="err_tag")
                for c in conflictos:
                    self.log(
                        f"   ❗ Bien: {c.get('codigo_patrimonial') or c.get('codigo_interno')} - {c.get('denominacion')}\n"
                        f"      Ubicación Local: '{c.get('ubicacion_local')}'  vs  Servidor: '{c.get('ubicacion_servidor')}'",
                        tag="err_tag"
                    )

            self.status.set("Sincronización completada con éxito.")
        elif st == "deferred":
            self.log(f"⚠️ {resultado.get('message')}", tag="err_tag")
            self.status.set("Sincronización diferida: cambios locales pendientes.")
        else:
            self.log(f"❌ ERROR: {resultado.get('message')}", tag="err_tag")
            self.status.set("Error durante la sincronización.")

        self._set_buttons_state("normal")
