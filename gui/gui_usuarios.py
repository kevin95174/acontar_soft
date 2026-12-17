import json
import os
import sqlite3
import tkinter as tk
from datetime import date
from tkinter import messagebox as mb, ttk

from db.conex import iniciar_conexion_sqlite
from db.query import login_register
from services.db_mirror import disparar_sincronizacion_background, mirror_usuario
from utils.helpers import resource_path


PERMISOS_CATALOGO = [
    ("inv_registrar", "Registrar inventario y escanear bienes"),
    ("inv_detalles", "Editar detalles técnicos de bienes"),
    ("inv_sobrantes", "Registrar y editar bienes sobrantes"),
    ("ubi_gestionar", "Gestionar ubicaciones y responsables"),
    ("ficha_generar", "Generar e imprimir Fichas de Levantamiento"),
    ("rep_exportar", "Ver y exportar Reportes y Estadísticas"),
    ("sync_servidor", "Sincronizar con el Servidor y gestionar BD"),
    ("usr_admin", "Administrar usuarios, roles, equipos y asignaciones"),
]

PRESETS_ROLES = {
    "administrador": [k for k, _ in PERMISOS_CATALOGO],
    "supervisor": [
        "inv_registrar", "inv_detalles", "inv_sobrantes",
        "ubi_gestionar", "ficha_generar", "rep_exportar", "sync_servidor",
    ],
    "inventariador": [
        "inv_registrar", "inv_detalles", "inv_sobrantes", "ficha_generar",
    ],
    "operador": [
        "inv_registrar", "inv_detalles", "inv_sobrantes", "ficha_generar", "rep_exportar",
    ],
    "consulta": [
        "ficha_generar", "rep_exportar",
    ],
}


class Window_usuarios(tk.Toplevel):
    """
    Ventana integral para:
    1. Crear/editar usuarios, asignar roles y establecer permisos granulares.
    2. Crear y gestionar equipos/brigadas de inventario (teams).
    3. Asignar equipos e inventariadores a oficinas/fichas a inventariar (inventory_assignments + locations).
    """

    def __init__(self, root=None):
        super().__init__(root)
        self.root = root
        self.title("👥 Gestión de Usuarios, Roles, Permisos, Equipos y Asignación de Oficinas — AcontarSoft")
        self.geometry("1240x730")
        self.minsize(1020, 600)
        self.resizable(True, True)
        self.configure(bg="#f8fafc")

        self._cargar_icono()
        self._centrar_ventana(1240, 730)
        self._configurar_estilos()
        self._asegurar_columnas_esquema()

        # Variables Pestaña 1 (Usuarios y Permisos)
        self.usr_id_sel = None
        self.usr_login_var = tk.StringVar()
        self.usr_pwd_var = tk.StringVar()
        self.usr_dni_var = tk.StringVar()
        self.usr_nombres_var = tk.StringVar()
        self.usr_apat_var = tk.StringVar()
        self.usr_amat_var = tk.StringVar()
        self.usr_correo_var = tk.StringVar()
        self.usr_rol_var = tk.StringVar(value="inventariador")
        self.usr_equipo_var = tk.StringVar(value="EQUIPO 01")
        self.usr_estado_var = tk.StringVar(value="1 - Activo")
        self.usr_buscar_var = tk.StringVar()
        self.permisos_vars = {k: tk.BooleanVar(value=True) for k, _ in PERMISOS_CATALOGO}

        # Variables Pestaña 2 (Equipos / Brigadas)
        self.team_id_sel = None
        self.team_nombre_var = tk.StringVar()
        self.team_cap_var = tk.StringVar()
        self.team_aux_var = tk.StringVar()
        self.team_estado_var = tk.StringVar(value="ACTIVO")

        # Variables Pestaña 3 (Asignación de Oficinas a Inventariar)
        self.asg_filtro_texto_var = tk.StringVar()
        self.asg_filtro_estado_var = tk.StringVar(value="Todas")
        self.asg_equipo_sel_var = tk.StringVar()
        self.asg_usuario_sel_var = tk.StringVar()
        self.asg_fecha_var = tk.StringVar(value=date.today().strftime("%Y-%m-%d"))
        self.asg_estado_var = tk.StringVar(value="PENDIENTE")
        self.asg_resumen_var = tk.StringVar(value="Oficinas: 0")

        self._mapa_usuarios_combo = {}
        self._mapa_equipos_combo = {}

        self._build_ui()
        self._aplicar_preset_rol()
        self.recargar_todo()

    def _cargar_icono(self):
        for p in (resource_path("img/favicon.ico"), "./img/favicon.ico"):
            if os.path.exists(p):
                try:
                    self.iconbitmap(p)
                    break
                except Exception:
                    pass

    def _centrar_ventana(self, w, h):
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 20)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _configurar_estilos(self):
        style = ttk.Style(self)
        style.configure(
            "Usr.TLabelframe",
            background="#ffffff",
            relief="solid",
            borderwidth=1,
            bordercolor="#e2e8f0",
        )
        style.configure(
            "Usr.TLabelframe.Label",
            background="#ffffff",
            foreground="#0f172a",
            font=("Segoe UI", 9, "bold"),
        )
        style.configure(
            "Usr.Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#0f172a",
            font=("Segoe UI", 9),
            rowheight=25,
        )
        style.configure(
            "Usr.Treeview.Heading",
            background="#f1f5f9",
            foreground="#334155",
            font=("Segoe UI", 8, "bold"),
            padding=(6, 5),
        )
        style.map(
            "Usr.Treeview",
            background=[("selected", "#2563eb")],
            foreground=[("selected", "#ffffff")],
        )

    def _asegurar_columnas_esquema(self):
        """Asegura que existan las columnas de permisos, equipo y asignaciones extendidas en SQLite."""
        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()

            def _add_col(tbl, col, col_def):
                cur.execute(f"PRAGMA table_info({tbl})")
                cols = [r[1] for r in cur.fetchall()]
                if cols and col not in cols:
                    cur.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {col_def}")

            _add_col("users", "permisos_json", "TEXT DEFAULT ''")
            _add_col("users", "equipo_nombre", "TEXT DEFAULT ''")
            _add_col("inventory_assignments", "user_id", "INTEGER DEFAULT NULL")
            _add_col("inventory_assignments", "responsable_inv", "TEXT DEFAULT ''")
            _add_col("inventory_assignments", "equipo_nombre", "TEXT DEFAULT ''")
            conn.commit()
        except Exception as e:
            print(f"Nota en _asegurar_columnas_esquema: {e}")
        finally:
            if conn:
                conn.close()

    # -------------------------------------------------------------------------
    # CONSTRUCCIÓN DE INTERFAZ (3 PESTAÑAS)
    # -------------------------------------------------------------------------
    def _build_ui(self):
        main_box = tk.Frame(self, bg="#f8fafc", padx=12, pady=10)
        main_box.pack(fill="both", expand=True)

        header = tk.Frame(main_box, bg="#ffffff", bd=1, relief="solid", padx=14, pady=8)
        header.pack(fill="x", pady=(0, 8))

        tk.Label(
            header,
            text="👥 Centro de Administración de Usuarios, Roles, Permisos, Equipos y Asignación de Oficinas",
            bg="#ffffff",
            fg="#0f172a",
            font=("Segoe UI", 12, "bold"),
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            header,
            text="Cree usuarios inventariadores o supervisores, defina sus permisos de acceso, arme brigadas de trabajo y asigne las oficinas a inventariar.",
            bg="#ffffff",
            fg="#64748b",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x", pady=(2, 0))

        self.notebook = ttk.Notebook(main_box)
        self.notebook.pack(fill="both", expand=True)

        self._build_tab_usuarios()
        self._build_tab_equipos()
        self._build_tab_asignaciones()

    # =========================================================================
    # PESTAÑA 1: USUARIOS, ROLES Y PERMISOS
    # =========================================================================
    def _build_tab_usuarios(self):
        tab1 = tk.Frame(self.notebook, bg="#f8fafc", padx=8, pady=8)
        self.notebook.add(tab1, text="  👤 1. Usuarios, Roles y Permisos  ")
        tab1.columnconfigure(0, weight=0)
        tab1.columnconfigure(1, weight=1)
        tab1.rowconfigure(0, weight=1)

        # --- Panel Izquierdo: Formulario de Usuario y Matriz de Permisos ---
        form_card = ttk.LabelFrame(
            tab1,
            text=" 📝 Datos del Usuario, Rol y Permisos ",
            style="Usr.TLabelframe",
            padding=12,
        )
        form_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        grid_f = tk.Frame(form_card, bg="#ffffff")
        grid_f.pack(fill="x")
        grid_f.columnconfigure(1, weight=1)
        grid_f.columnconfigure(3, weight=1)

        tk.Label(grid_f, text="Usuario (Login)*:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).grid(
            row=0, column=0, sticky="w", pady=3, padx=(0, 4)
        )
        ttk.Entry(grid_f, textvariable=self.usr_login_var, width=16).grid(row=0, column=1, sticky="ew", pady=3, padx=(0, 8))

        tk.Label(grid_f, text="Contraseña*:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).grid(
            row=0, column=2, sticky="w", pady=3, padx=(0, 4)
        )
        ttk.Entry(grid_f, textvariable=self.usr_pwd_var, width=16).grid(row=0, column=3, sticky="ew", pady=3)

        tk.Label(grid_f, text="DNI*:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).grid(
            row=1, column=0, sticky="w", pady=3, padx=(0, 4)
        )
        ttk.Entry(grid_f, textvariable=self.usr_dni_var, width=16).grid(row=1, column=1, sticky="ew", pady=3, padx=(0, 8))

        tk.Label(grid_f, text="Nombres*:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).grid(
            row=1, column=2, sticky="w", pady=3, padx=(0, 4)
        )
        ttk.Entry(grid_f, textvariable=self.usr_nombres_var, width=18).grid(row=1, column=3, sticky="ew", pady=3)

        tk.Label(grid_f, text="Apellido Pat.*:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
            row=2, column=0, sticky="w", pady=3, padx=(0, 4)
        )
        ttk.Entry(grid_f, textvariable=self.usr_apat_var, width=16).grid(row=2, column=1, sticky="ew", pady=3, padx=(0, 8))

        tk.Label(grid_f, text="Apellido Mat.:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8)).grid(
            row=2, column=2, sticky="w", pady=3, padx=(0, 4)
        )
        ttk.Entry(grid_f, textvariable=self.usr_amat_var, width=18).grid(row=2, column=3, sticky="ew", pady=3)

        tk.Label(grid_f, text="Correo:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8)).grid(
            row=3, column=0, sticky="w", pady=3, padx=(0, 4)
        )
        ttk.Entry(grid_f, textvariable=self.usr_correo_var).grid(row=3, column=1, columnspan=3, sticky="ew", pady=3)

        tk.Label(grid_f, text="Rol en Sistema:", bg="#ffffff", fg="#1d4ed8", font=("Segoe UI", 8, "bold")).grid(
            row=4, column=0, sticky="w", pady=4, padx=(0, 4)
        )
        self.cbx_usr_rol = ttk.Combobox(
            grid_f,
            textvariable=self.usr_rol_var,
            values=["administrador", "supervisor", "inventariador", "operador", "consulta"],
            state="readonly",
            width=15,
        )
        self.cbx_usr_rol.grid(row=4, column=1, sticky="ew", pady=4, padx=(0, 8))
        self.cbx_usr_rol.bind("<<ComboboxSelected>>", lambda _e: self._aplicar_preset_rol())

        tk.Label(grid_f, text="Equipo / Brigada:", bg="#ffffff", fg="#1d4ed8", font=("Segoe UI", 8, "bold")).grid(
            row=4, column=2, sticky="w", pady=4, padx=(0, 4)
        )
        self.cbx_usr_equipo = ttk.Combobox(
            grid_f,
            textvariable=self.usr_equipo_var,
            values=["EQUIPO 01", "EQUIPO 02", "EQUIPO 03", "EQUIPO 04"],
            width=16,
        )
        self.cbx_usr_equipo.grid(row=4, column=3, sticky="ew", pady=4)

        tk.Label(grid_f, text="Estado:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
            row=5, column=0, sticky="w", pady=3, padx=(0, 4)
        )
        ttk.Combobox(
            grid_f,
            textvariable=self.usr_estado_var,
            values=["1 - Activo", "0 - Inactivo"],
            state="readonly",
            width=15,
        ).grid(row=5, column=1, sticky="ew", pady=3, padx=(0, 8))

        # Matriz de Permisos
        perm_box = tk.LabelFrame(
            form_card,
            text=" 🔐 Permisos Asignados al Usuario ",
            bg="#f8fafc",
            fg="#0f172a",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=6,
        )
        perm_box.pack(fill="both", expand=True, pady=(10, 8))

        q_bar = tk.Frame(perm_box, bg="#f8fafc")
        q_bar.pack(fill="x", pady=(0, 4))
        ttk.Button(
            q_bar,
            text="☑ Marcar Todos",
            command=lambda: [v.set(True) for v in self.permisos_vars.values()],
        ).pack(side="left", padx=(0, 4))
        ttk.Button(
            q_bar,
            text="☐ Desmarcar Todos",
            command=lambda: [v.set(False) for v in self.permisos_vars.values()],
        ).pack(side="left")

        for k_perm, desc_perm in PERMISOS_CATALOGO:
            tk.Checkbutton(
                perm_box,
                text=desc_perm,
                variable=self.permisos_vars[k_perm],
                bg="#f8fafc",
                fg="#1e293b",
                font=("Segoe UI", 8),
                anchor="w",
            ).pack(fill="x", pady=1)

        # Botones de acción de usuario
        btn_u_bar = tk.Frame(form_card, bg="#ffffff")
        btn_u_bar.pack(fill="x", pady=(4, 0))

        ttk.Button(
            btn_u_bar,
            text="💾 Guardar / Crear Usuario",
            command=self.guardar_usuario,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        ttk.Button(
            btn_u_bar,
            text="🧹 Nuevo / Limpiar",
            command=self.limpiar_form_usuario,
        ).pack(side="left", padx=4)

        ttk.Button(
            btn_u_bar,
            text="🗑️ Eliminar",
            command=self.eliminar_usuario,
        ).pack(side="left", padx=(4, 0))

        # --- Panel Derecho: Tabla de Usuarios ---
        list_card = ttk.LabelFrame(
            tab1,
            text=" 📋 Usuarios Registrados en el Sistema ",
            style="Usr.TLabelframe",
            padding=10,
        )
        list_card.grid(row=0, column=1, sticky="nsew")
        list_card.rowconfigure(1, weight=1)
        list_card.columnconfigure(0, weight=1)

        search_u = tk.Frame(list_card, bg="#ffffff")
        search_u.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        tk.Label(search_u, text="🔍 Buscar usuario / DNI / rol:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 6)
        )
        etr_bu = ttk.Entry(search_u, textvariable=self.usr_buscar_var, width=28)
        etr_bu.pack(side="left", padx=(0, 6))
        etr_bu.bind("<KeyRelease>", lambda _e: self.cargar_usuarios())
        ttk.Button(search_u, text="🔄 Refrescar", command=self.cargar_usuarios).pack(side="right")

        cols_u = ("id", "usuario", "nombre_completo", "dni", "rol", "equipo", "estado", "permisos")
        self.tree_users = ttk.Treeview(list_card, columns=cols_u, show="headings", style="Usr.Treeview")
        self.tree_users.heading("id", text="ID")
        self.tree_users.heading("usuario", text="Usuario (Login)")
        self.tree_users.heading("nombre_completo", text="Nombre Completo")
        self.tree_users.heading("dni", text="DNI")
        self.tree_users.heading("rol", text="Rol")
        self.tree_users.heading("equipo", text="Equipo / Brigada")
        self.tree_users.heading("estado", text="Estado")
        self.tree_users.heading("permisos", text="Permisos Habilitados")

        self.tree_users.column("id", width=45, anchor="center", stretch=False)
        self.tree_users.column("usuario", width=95, anchor="center", stretch=False)
        self.tree_users.column("nombre_completo", width=185, anchor="w", stretch=False)
        self.tree_users.column("dni", width=85, anchor="center", stretch=False)
        self.tree_users.column("rol", width=95, anchor="center", stretch=False)
        self.tree_users.column("equipo", width=105, anchor="center", stretch=False)
        self.tree_users.column("estado", width=75, anchor="center", stretch=False)
        self.tree_users.column("permisos", width=220, anchor="w", stretch=True)

        sb_uy = ttk.Scrollbar(list_card, orient="vertical", command=self.tree_users.yview)
        sb_ux = ttk.Scrollbar(list_card, orient="horizontal", command=self.tree_users.xview)
        self.tree_users.configure(yscrollcommand=sb_uy.set, xscrollcommand=sb_ux.set)

        self.tree_users.grid(row=1, column=0, sticky="nsew")
        sb_uy.grid(row=1, column=1, sticky="ns")
        sb_ux.grid(row=2, column=0, sticky="ew")
        self.tree_users.bind("<<TreeviewSelect>>", self._on_select_user)

    # =========================================================================
    # PESTAÑA 2: EQUIPOS / BRIGADAS DE TRABAJO
    # =========================================================================
    def _build_tab_equipos(self):
        tab2 = tk.Frame(self.notebook, bg="#f8fafc", padx=8, pady=8)
        self.notebook.add(tab2, text="  👥 2. Equipos / Brigadas de Inventario  ")
        tab2.columnconfigure(0, weight=0)
        tab2.columnconfigure(1, weight=1)
        tab2.rowconfigure(0, weight=1)

        form_t = ttk.LabelFrame(
            tab2,
            text=" 🛠️ Configurar Equipo / Brigada ",
            style="Usr.TLabelframe",
            padding=14,
        )
        form_t.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        tk.Label(form_t, text="Nombre del Equipo / Brigada*:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 9, "bold")).pack(
            anchor="w", pady=(2, 2)
        )
        ttk.Entry(form_t, textvariable=self.team_nombre_var, width=32, font=("Segoe UI", 9)).pack(fill="x", pady=(0, 10))

        tk.Label(form_t, text="Inventariador 1 (Capturador Principal)*:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 9, "bold")).pack(
            anchor="w", pady=(2, 2)
        )
        self.cbx_team_cap = ttk.Combobox(form_t, textvariable=self.team_cap_var, state="readonly", width=32)
        self.cbx_team_cap.pack(fill="x", pady=(0, 10))

        tk.Label(form_t, text="Inventariador 2 (Auxiliar / Pareja):", bg="#ffffff", fg="#334155", font=("Segoe UI", 9, "bold")).pack(
            anchor="w", pady=(2, 2)
        )
        self.cbx_team_aux = ttk.Combobox(form_t, textvariable=self.team_aux_var, state="readonly", width=32)
        self.cbx_team_aux.pack(fill="x", pady=(0, 10))

        tk.Label(form_t, text="Estado del Equipo:", bg="#ffffff", fg="#334155", font=("Segoe UI", 9, "bold")).pack(
            anchor="w", pady=(2, 2)
        )
        ttk.Combobox(
            form_t,
            textvariable=self.team_estado_var,
            values=["ACTIVO", "INACTIVO"],
            state="readonly",
            width=20,
        ).pack(fill="x", pady=(0, 16))

        btn_t_box = tk.Frame(form_t, bg="#ffffff")
        btn_t_box.pack(fill="x", pady=4)
        ttk.Button(btn_t_box, text="💾 Guardar Equipo", command=self.guardar_equipo).pack(
            side="left", fill="x", expand=True, padx=(0, 4)
        )
        ttk.Button(btn_t_box, text="🧹 Nuevo", command=self.limpiar_form_equipo).pack(side="left", padx=4)
        ttk.Button(btn_t_box, text="🗑️ Eliminar", command=self.eliminar_equipo).pack(side="left", padx=(4, 0))

        list_t = ttk.LabelFrame(
            tab2,
            text=" 📋 Equipos / Brigadas Registradas ",
            style="Usr.TLabelframe",
            padding=10,
        )
        list_t.grid(row=0, column=1, sticky="nsew")
        list_t.rowconfigure(0, weight=1)
        list_t.columnconfigure(0, weight=1)

        cols_t = ("id", "nombre", "capturador", "auxiliar", "oficinas_asig", "estado")
        self.tree_teams = ttk.Treeview(list_t, columns=cols_t, show="headings", style="Usr.Treeview")
        self.tree_teams.heading("id", text="ID")
        self.tree_teams.heading("nombre", text="Nombre del Equipo")
        self.tree_teams.heading("capturador", text="Inventariador 1 (Principal)")
        self.tree_teams.heading("auxiliar", text="Inventariador 2 (Auxiliar)")
        self.tree_teams.heading("oficinas_asig", text="Oficinas Asignadas")
        self.tree_teams.heading("estado", text="Estado")

        self.tree_teams.column("id", width=50, anchor="center", stretch=False)
        self.tree_teams.column("nombre", width=150, anchor="center", stretch=False)
        self.tree_teams.column("capturador", width=220, anchor="w", stretch=True)
        self.tree_teams.column("auxiliar", width=220, anchor="w", stretch=True)
        self.tree_teams.column("oficinas_asig", width=120, anchor="center", stretch=False)
        self.tree_teams.column("estado", width=90, anchor="center", stretch=False)

        sb_ty = ttk.Scrollbar(list_t, orient="vertical", command=self.tree_teams.yview)
        self.tree_teams.configure(yscrollcommand=sb_ty.set)
        self.tree_teams.grid(row=0, column=0, sticky="nsew")
        sb_ty.grid(row=0, column=1, sticky="ns")
        self.tree_teams.bind("<<TreeviewSelect>>", self._on_select_team)

    # =========================================================================
    # PESTAÑA 3: ASIGNACIÓN DE OFICINAS A INVENTARIAR
    # =========================================================================
    def _build_tab_asignaciones(self):
        tab3 = tk.Frame(self.notebook, bg="#f8fafc", padx=8, pady=8)
        self.notebook.add(tab3, text="  🏢 3. Asignar Equipos y Usuarios a Oficinas a Inventariar  ")
        tab3.rowconfigure(1, weight=1)
        tab3.columnconfigure(0, weight=1)

        # Barra superior de asignación rápida
        assign_card = ttk.LabelFrame(
            tab3,
            text=" 📌 Asignar Equipo e Inventariador a la(s) Oficina(s) Seleccionada(s) ",
            style="Usr.TLabelframe",
            padding=(12, 8),
        )
        assign_card.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        row_a1 = tk.Frame(assign_card, bg="#ffffff")
        row_a1.pack(fill="x", pady=(0, 6))

        tk.Label(row_a1, text="Equipo / Brigada:", bg="#ffffff", fg="#1d4ed8", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 4)
        )
        self.cbx_asg_equipo = ttk.Combobox(row_a1, textvariable=self.asg_equipo_sel_var, width=18)
        self.cbx_asg_equipo.pack(side="left", padx=(0, 12))

        tk.Label(row_a1, text="Inventariador Asignado:", bg="#ffffff", fg="#1d4ed8", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 4)
        )
        self.cbx_asg_usuario = ttk.Combobox(row_a1, textvariable=self.asg_usuario_sel_var, width=26)
        self.cbx_asg_usuario.pack(side="left", padx=(0, 12))

        tk.Label(row_a1, text="Fecha Prog.:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 4)
        )
        ttk.Entry(row_a1, textvariable=self.asg_fecha_var, width=11, justify="center").pack(side="left", padx=(0, 12))

        tk.Label(row_a1, text="Estado:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 4)
        )
        ttk.Combobox(
            row_a1,
            textvariable=self.asg_estado_var,
            values=["PENDIENTE", "EN PROCESO", "COMPLETADO"],
            state="readonly",
            width=13,
        ).pack(side="left", padx=(0, 12))

        ttk.Button(
            row_a1,
            text="📌 Asignar a Oficina(s) Seleccionada(s)",
            command=self.asignar_oficinas_seleccionadas,
        ).pack(side="left", padx=(0, 6))

        ttk.Button(
            row_a1,
            text="✖ Quitar Asignación",
            command=self.quitar_asignacion_oficinas,
        ).pack(side="left")

        # Barra de filtro de oficinas
        row_a2 = tk.Frame(assign_card, bg="#f8fafc", bd=1, relief="solid", padx=8, pady=5)
        row_a2.pack(fill="x")

        tk.Label(row_a2, text="🔍 Filtrar Oficina / Área / Local / Ficha:", bg="#f8fafc", fg="#334155", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 4)
        )
        etr_fo = ttk.Entry(row_a2, textvariable=self.asg_filtro_texto_var, width=30)
        etr_fo.pack(side="left", padx=(0, 10))
        etr_fo.bind("<KeyRelease>", lambda _e: self.cargar_asignaciones_oficinas())

        tk.Label(row_a2, text="Mostrar:", bg="#f8fafc", fg="#334155", font=("Segoe UI", 8, "bold")).pack(
            side="left", padx=(0, 4)
        )
        cb_est_o = ttk.Combobox(
            row_a2,
            textvariable=self.asg_filtro_estado_var,
            values=["Todas", "Asignadas", "Sin Asignar", "PENDIENTE", "EN PROCESO", "COMPLETADO"],
            state="readonly",
            width=14,
        )
        cb_est_o.pack(side="left", padx=(0, 10))
        cb_est_o.bind("<<ComboboxSelected>>", lambda _e: self.cargar_asignaciones_oficinas())

        ttk.Button(
            row_a2,
            text="☑️ Seleccionar Todas las Visibles",
            command=self._seleccionar_todas_oficinas_visibles,
        ).pack(side="left", padx=4)

        tk.Label(
            row_a2,
            textvariable=self.asg_resumen_var,
            bg="#eff6ff",
            fg="#1d4ed8",
            font=("Segoe UI", 8, "bold"),
            padx=10,
            pady=2,
        ).pack(side="right")

        # Tabla de Oficinas y su Estado de Asignación / Avance
        table_card = ttk.LabelFrame(
            tab3,
            text=" 🏢 Oficinas / Fichas del Inventario (Seleccione una o varias con Ctrl/Shift para asignar) ",
            style="Usr.TLabelframe",
            padding=8,
        )
        table_card.grid(row=1, column=0, sticky="nsew")
        table_card.rowconfigure(0, weight=1)
        table_card.columnconfigure(0, weight=1)

        cols_o = (
            "loc_id", "ficha", "local", "area", "oficina", "responsable_ofi",
            "equipo_asignado", "inventariador_asignado", "fecha_prog", "avance", "estado_asg",
        )
        self.tree_oficinas = ttk.Treeview(
            table_card,
            columns=cols_o,
            show="headings",
            selectmode="extended",
            style="Usr.Treeview",
        )
        self.tree_oficinas.heading("loc_id", text="ID")
        self.tree_oficinas.heading("ficha", text="N° Ficha")
        self.tree_oficinas.heading("local", text="Local / Sede")
        self.tree_oficinas.heading("area", text="Área")
        self.tree_oficinas.heading("oficina", text="Oficina a Inventariar")
        self.tree_oficinas.heading("responsable_ofi", text="Responsable Oficina")
        self.tree_oficinas.heading("equipo_asignado", text="Equipo Asignado")
        self.tree_oficinas.heading("inventariador_asignado", text="Inventariador Asignado")
        self.tree_oficinas.heading("fecha_prog", text="Fecha Prog.")
        self.tree_oficinas.heading("avance", text="Avance Bienes")
        self.tree_oficinas.heading("estado_asg", text="Estado")

        self.tree_oficinas.column("loc_id", width=45, anchor="center", stretch=False)
        self.tree_oficinas.column("ficha", width=70, anchor="center", stretch=False)
        self.tree_oficinas.column("local", width=120, anchor="w", stretch=False)
        self.tree_oficinas.column("area", width=135, anchor="w", stretch=False)
        self.tree_oficinas.column("oficina", width=190, anchor="w", stretch=True)
        self.tree_oficinas.column("responsable_ofi", width=155, anchor="w", stretch=False)
        self.tree_oficinas.column("equipo_asignado", width=110, anchor="center", stretch=False)
        self.tree_oficinas.column("inventariador_asignado", width=155, anchor="w", stretch=False)
        self.tree_oficinas.column("fecha_prog", width=85, anchor="center", stretch=False)
        self.tree_oficinas.column("avance", width=95, anchor="center", stretch=False)
        self.tree_oficinas.column("estado_asg", width=95, anchor="center", stretch=False)

        self.tree_oficinas.tag_configure("assigned", background="#f0fdf4", foreground="#166534")
        self.tree_oficinas.tag_configure("unassigned", background="#ffffff", foreground="#0f172a")

        sb_oy = ttk.Scrollbar(table_card, orient="vertical", command=self.tree_oficinas.yview)
        sb_ox = ttk.Scrollbar(table_card, orient="horizontal", command=self.tree_oficinas.xview)
        self.tree_oficinas.configure(yscrollcommand=sb_oy.set, xscrollcommand=sb_ox.set)

        self.tree_oficinas.grid(row=0, column=0, sticky="nsew")
        sb_oy.grid(row=0, column=1, sticky="ns")
        sb_ox.grid(row=1, column=0, sticky="ew")

    # -------------------------------------------------------------------------
    # LÓGICA DE DATOS: USUARIOS, ROLES Y PERMISOS
    # -------------------------------------------------------------------------
    def _aplicar_preset_rol(self):
        rol = self.usr_rol_var.get().strip().lower()
        activos = set(PRESETS_ROLES.get(rol, PRESETS_ROLES["inventariador"]))
        for k, var in self.permisos_vars.items():
            var.set(k in activos)

    def recargar_todo(self):
        self.cargar_usuarios()
        self.cargar_equipos()
        self.cargar_asignaciones_oficinas()

    def cargar_usuarios(self):
        for item in self.tree_users.get_children():
            self.tree_users.delete(item)
        self._mapa_usuarios_combo.clear()

        filtro = self.usr_buscar_var.get().strip().lower()
        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    id,
                    COALESCE(usuario, ''),
                    COALESCE(nombres, ''),
                    COALESCE(apellidos, ''),
                    COALESCE(apellido_mat, ''),
                    COALESCE(dni, ''),
                    COALESCE(correo, ''),
                    COALESCE(rol, 'inventariador'),
                    COALESCE(equipo_nombre, ''),
                    COALESCE(estado, 1),
                    COALESCE(permisos_json, '')
                FROM users
                ORDER BY id ASC
            """)
            rows = cur.fetchall()
            nombres_combo = []

            for r in rows:
                uid, login_u, nom, apat, amat, dni_u, correo, rol, eq_nom, est, perm_raw = r
                full_name = " ".join(p for p in [nom, apat, amat] if str(p or "").strip()).strip()
                dni_mostrar = dni_u or login_u
                etiqueta_combo = f"{uid} | {full_name or login_u} ({dni_mostrar})"
                self._mapa_usuarios_combo[etiqueta_combo] = {
                    "id": uid,
                    "nombre": full_name or login_u,
                    "dni": dni_mostrar,
                    "usuario": login_u,
                }
                nombres_combo.append(etiqueta_combo)

                if filtro:
                    busq = f"{uid} {login_u} {full_name} {dni_mostrar} {rol} {eq_nom}".lower()
                    if filtro not in busq:
                        continue

                try:
                    p_list = json.loads(perm_raw) if perm_raw else PRESETS_ROLES.get(rol.lower(), [])
                except Exception:
                    p_list = PRESETS_ROLES.get(rol.lower(), [])

                est_txt = "🟢 Activo" if int(est or 0) == 1 else "🔴 Inactivo"
                perm_resumen = f"{len(p_list)}/{len(PERMISOS_CATALOGO)} permisos"
                self.tree_users.insert(
                    "",
                    "end",
                    iid=f"u_{uid}",
                    values=(uid, login_u, full_name, dni_mostrar, rol, eq_nom or "—", est_txt, perm_resumen),
                )

            self.cbx_team_cap["values"] = nombres_combo
            self.cbx_team_aux["values"] = ["(Ninguno)"] + nombres_combo
            self.cbx_asg_usuario["values"] = ["(Según Equipo)"] + nombres_combo
            if not self.asg_usuario_sel_var.get():
                self.asg_usuario_sel_var.set("(Según Equipo)")
        except Exception as e:
            print(f"Error en cargar_usuarios: {e}")
        finally:
            if conn:
                conn.close()

    def _on_select_user(self, _event=None):
        sel = self.tree_users.selection()
        if not sel:
            return
        vals = self.tree_users.item(sel[0], "values")
        if not vals:
            return
        uid = int(vals[0])
        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    id, COALESCE(usuario, ''), COALESCE(password_hash, ''),
                    COALESCE(nombres, ''), COALESCE(apellidos, ''), COALESCE(apellido_mat, ''),
                    COALESCE(dni, ''), COALESCE(correo, ''), COALESCE(rol, 'inventariador'),
                    COALESCE(equipo_nombre, ''), COALESCE(estado, 1), COALESCE(permisos_json, '')
                FROM users
                WHERE id = ?
            """, (uid,))
            row = cur.fetchone()
            if not row:
                return
            self.usr_id_sel = row[0]
            self.usr_login_var.set(row[1])
            self.usr_pwd_var.set(row[2] if not str(row[2]).startswith("$2y$") else "")
            self.usr_nombres_var.set(row[3])
            self.usr_apat_var.set(row[4])
            self.usr_amat_var.set(row[5])
            self.usr_dni_var.set(row[6] or row[1])
            self.usr_correo_var.set(row[7])
            self.usr_rol_var.set(row[8] or "inventariador")
            self.usr_equipo_var.set(row[9] or "")
            self.usr_estado_var.set("1 - Activo" if int(row[10] or 0) == 1 else "0 - Inactivo")

            perm_raw = row[11]
            try:
                activos = set(json.loads(perm_raw)) if perm_raw else set(PRESETS_ROLES.get(row[8].lower(), []))
            except Exception:
                activos = set(PRESETS_ROLES.get(row[8].lower(), []))
            for k, var in self.permisos_vars.items():
                var.set(k in activos)
        except Exception as e:
            print(f"Error al cargar detalle de usuario: {e}")
        finally:
            if conn:
                conn.close()

    def limpiar_form_usuario(self):
        self.usr_id_sel = None
        self.usr_login_var.set("")
        self.usr_pwd_var.set("")
        self.usr_dni_var.set("")
        self.usr_nombres_var.set("")
        self.usr_apat_var.set("")
        self.usr_amat_var.set("")
        self.usr_correo_var.set("")
        self.usr_rol_var.set("inventariador")
        self.usr_equipo_var.set("EQUIPO 01")
        self.usr_estado_var.set("1 - Activo")
        self._aplicar_preset_rol()
        self.tree_users.selection_remove(self.tree_users.selection())

    def guardar_usuario(self):
        usuario = self.usr_login_var.get().strip() or self.usr_dni_var.get().strip()
        pwd = self.usr_pwd_var.get().strip()
        dni = self.usr_dni_var.get().strip() or usuario
        nombres = self.usr_nombres_var.get().strip()
        apat = self.usr_apat_var.get().strip()
        amat = self.usr_amat_var.get().strip()
        correo = self.usr_correo_var.get().strip()
        rol = self.usr_rol_var.get().strip().lower() or "inventariador"
        equipo = self.usr_equipo_var.get().strip()
        estado = 1 if self.usr_estado_var.get().startswith("1") else 0
        permisos_activos = [k for k, v in self.permisos_vars.items() if v.get()]
        permisos_json = json.dumps(permisos_activos, ensure_ascii=False)

        if not usuario or not nombres:
            mb.showwarning(
                "Campos requeridos",
                "Complete al menos el Usuario (o DNI) y los Nombres del usuario.",
                parent=self,
            )
            return

        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()

            # Conservar password anterior si se está editando y se dejó en blanco
            if self.usr_id_sel is not None and not pwd:
                cur.execute("SELECT COALESCE(password_hash, '') FROM users WHERE id = ?", (self.usr_id_sel,))
                r_pw = cur.fetchone()
                pwd = r_pw[0] if r_pw and r_pw[0] else "1234"
            elif not pwd:
                pwd = dni or "1234"

            mirror_usuario(
                cur,
                usuario=usuario,
                password=pwd,
                nombres=nombres,
                apat=apat,
                amat=amat,
                dni=dni,
                equipo=rol,
                correo=correo,
                estado=estado,
                user_id=self.usr_id_sel,
                encolar=True,
            )
            cur.execute("""
                UPDATE users
                SET permisos_json = ?,
                    equipo_nombre = ?,
                    apellido_mat = ?,
                    dni = ?
                WHERE UPPER(TRIM(usuario)) = UPPER(TRIM(?))
            """, (permisos_json, equipo, amat, dni, usuario))
            conn.commit()
            disparar_sincronizacion_background()

            mb.showinfo(
                "Usuario Guardado",
                f"El usuario '{nombres} {apat}' (Rol: {rol}, Equipo: {equipo or '—'}) se guardó localmente y se encoló para sincronización.",
                parent=self,
            )
            self.limpiar_form_usuario()
            self.recargar_todo()
        except Exception as e:
            if conn:
                conn.rollback()
            mb.showerror("Error al guardar usuario", str(e), parent=self)
        finally:
            if conn:
                conn.close()

    def eliminar_usuario(self):
        if self.usr_id_sel is None:
            mb.showinfo("Seleccione un usuario", "Seleccione un usuario de la tabla para eliminar.", parent=self)
            return
        nom = self.usr_nombres_var.get().strip()
        if not mb.askyesno("Confirmar eliminación", f"¿Desea eliminar al usuario '{nom}'?", parent=self):
            return
        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            cur.execute("DELETE FROM users WHERE id = ?", (self.usr_id_sel,))
            conn.commit()
            self.limpiar_form_usuario()
            self.recargar_todo()
        except Exception as e:
            mb.showerror("Error", str(e), parent=self)
        finally:
            if conn:
                conn.close()

    # -------------------------------------------------------------------------
    # LÓGICA DE DATOS: EQUIPOS / BRIGADAS (TEAMS)
    # -------------------------------------------------------------------------
    def cargar_equipos(self):
        for item in self.tree_teams.get_children():
            self.tree_teams.delete(item)
        self._mapa_equipos_combo.clear()

        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    t.id,
                    COALESCE(t.nombre, ''),
                    t.capturador_id,
                    COALESCE(TRIM(u1.nombres || ' ' || u1.apellidos), CAST(t.capturador_id AS TEXT), '—') AS cap_nom,
                    t.auxiliar_id,
                    COALESCE(TRIM(u2.nombres || ' ' || u2.apellidos), '—') AS aux_nom,
                    COALESCE(t.estado, 'ACTIVO'),
                    (SELECT COUNT(*) FROM locations l WHERE UPPER(TRIM(COALESCE(l.team_id, ''))) = UPPER(TRIM(t.nombre)) OR CAST(l.team_id AS TEXT) = CAST(t.id AS TEXT)) AS n_ofi
                FROM teams t
                LEFT JOIN users u1 ON u1.id = t.capturador_id
                LEFT JOIN users u2 ON u2.id = t.auxiliar_id
                ORDER BY t.id ASC
            """)
            rows = cur.fetchall()
            nombres_equipos = []
            for tid, tnom, cap_id, cap_nom, aux_id, aux_nom, testado, n_ofi in rows:
                self._mapa_equipos_combo[tnom] = {"id": tid, "nombre": tnom, "cap_id": cap_id, "aux_id": aux_id}
                nombres_equipos.append(tnom)
                self.tree_teams.insert(
                    "",
                    "end",
                    iid=f"t_{tid}",
                    values=(tid, tnom, cap_nom, aux_nom if aux_id else "—", f"{n_ofi} oficinas", testado),
                )

            defaults = ["EQUIPO 01", "EQUIPO 02", "EQUIPO 03", "EQUIPO 04"]
            lista_eq_final = list(dict.fromkeys(nombres_equipos + defaults))
            self.cbx_usr_equipo["values"] = lista_eq_final
            self.cbx_asg_equipo["values"] = lista_eq_final
            if not self.asg_equipo_sel_var.get() and lista_eq_final:
                self.asg_equipo_sel_var.set(lista_eq_final[0])
        except Exception as e:
            print(f"Error en cargar_equipos: {e}")
        finally:
            if conn:
                conn.close()

    def _on_select_team(self, _event=None):
        sel = self.tree_teams.selection()
        if not sel:
            return
        vals = self.tree_teams.item(sel[0], "values")
        if not vals:
            return
        tid = int(vals[0])
        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            cur.execute("SELECT id, nombre, capturador_id, auxiliar_id, estado FROM teams WHERE id = ?", (tid,))
            row = cur.fetchone()
            if not row:
                return
            self.team_id_sel = row[0]
            self.team_nombre_var.set(row[1] or "")
            self.team_estado_var.set(row[4] or "ACTIVO")

            cap_label = next((k for k, v in self._mapa_usuarios_combo.items() if v["id"] == row[2]), "")
            aux_label = next((k for k, v in self._mapa_usuarios_combo.items() if v["id"] == row[3]), "(Ninguno)")
            self.team_cap_var.set(cap_label)
            self.team_aux_var.set(aux_label)
        except Exception as e:
            print(f"Error seleccionando equipo: {e}")
        finally:
            if conn:
                conn.close()

    def limpiar_form_equipo(self):
        self.team_id_sel = None
        self.team_nombre_var.set("")
        self.team_cap_var.set("")
        self.team_aux_var.set("(Ninguno)")
        self.team_estado_var.set("ACTIVO")
        self.tree_teams.selection_remove(self.tree_teams.selection())

    def guardar_equipo(self):
        nombre = self.team_nombre_var.get().strip()
        cap_info = self._mapa_usuarios_combo.get(self.team_cap_var.get())
        aux_info = self._mapa_usuarios_combo.get(self.team_aux_var.get())
        estado = self.team_estado_var.get().strip() or "ACTIVO"

        if not nombre or not cap_info:
            mb.showwarning(
                "Datos incompletos",
                "Ingrese el nombre del Equipo/Brigada y seleccione al Inventariador Principal.",
                parent=self,
            )
            return

        cap_id = cap_info["id"]
        aux_id = aux_info["id"] if aux_info else None

        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            if self.team_id_sel is not None:
                cur.execute("""
                    UPDATE teams
                    SET nombre = ?, capturador_id = ?, auxiliar_id = ?, estado = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (nombre, cap_id, aux_id, estado, self.team_id_sel))
            else:
                cur.execute("""
                    INSERT INTO teams (nombre, capturador_id, auxiliar_id, estado, created_at, updated_at)
                    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """, (nombre, cap_id, aux_id, estado))

            # Vincular el nombre del equipo en los usuarios integrantes
            cur.execute("UPDATE users SET equipo_nombre = ? WHERE id = ?", (nombre, cap_id))
            if aux_id:
                cur.execute("UPDATE users SET equipo_nombre = ? WHERE id = ?", (nombre, aux_id))

            conn.commit()
            mb.showinfo("Equipo Guardado", f"El equipo '{nombre}' se ha guardado correctamente.", parent=self)
            self.limpiar_form_equipo()
            self.recargar_todo()
        except Exception as e:
            if conn:
                conn.rollback()
            mb.showerror("Error al guardar equipo", str(e), parent=self)
        finally:
            if conn:
                conn.close()

    def eliminar_equipo(self):
        if self.team_id_sel is None:
            mb.showinfo("Seleccione un equipo", "Seleccione un equipo de la tabla para eliminar.", parent=self)
            return
        if not mb.askyesno("Confirmar", "¿Eliminar el equipo seleccionado?", parent=self):
            return
        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            cur.execute("DELETE FROM teams WHERE id = ?", (self.team_id_sel,))
            conn.commit()
            self.limpiar_form_equipo()
            self.recargar_todo()
        except Exception as e:
            mb.showerror("Error", str(e), parent=self)
        finally:
            if conn:
                conn.close()

    # -------------------------------------------------------------------------
    # LÓGICA DE DATOS: ASIGNACIÓN DE OFICINAS A INVENTARIAR
    # -------------------------------------------------------------------------
    def cargar_asignaciones_oficinas(self):
        for item in self.tree_oficinas.get_children():
            self.tree_oficinas.delete(item)

        filtro_txt = self.asg_filtro_texto_var.get().strip().lower()
        filtro_est = self.asg_filtro_estado_var.get()

        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            cur.execute("""
                WITH b_stats AS (
                    SELECT
                        CAST(codigo_ubicacion_inicial AS TEXT) AS acta_k,
                        COUNT(*) AS tot,
                        SUM(CASE WHEN COALESCE(inventariado, 0) = 1 AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0') THEN 1 ELSE 0 END) AS inv
                    FROM inventory_records
                    GROUP BY CAST(codigo_ubicacion_inicial AS TEXT)
                ),
                ult_asg AS (
                    SELECT
                        location_id,
                        MAX(id) AS max_asg_id
                    FROM inventory_assignments
                    GROUP BY location_id
                )
                SELECT
                    l.id,
                    COALESCE(CAST(l.codigo_ubicacion AS TEXT), CAST(l.id AS TEXT)) AS ficha,
                    COALESCE(l.local, ''),
                    COALESCE(l.area, ''),
                    COALESCE(l.oficina, ''),
                    TRIM(COALESCE(p.nombres, '') || ' ' || COALESCE(p.apellidos, '') || ' ' || COALESCE(p.apellido_mat, '')) AS resp_ofi,
                    COALESCE(NULLIF(ia.equipo_nombre, ''), NULLIF(t.nombre, ''), NULLIF(l.team_id, ''), '') AS equipo_asg,
                    COALESCE(
                        NULLIF(ia.responsable_inv, ''),
                        TRIM(COALESCE(u.nombres, '') || ' ' || COALESCE(u.apellidos, '')),
                        ''
                    ) AS inv_asg,
                    COALESCE(ia.fecha_programada, '') AS fecha_prog,
                    COALESCE(bs.tot, 0) AS tot_bienes,
                    COALESCE(bs.inv, 0) AS inv_bienes,
                    COALESCE(ia.estado, CASE WHEN COALESCE(TRIM(l.team_id), '') <> '' THEN 'PENDIENTE' ELSE 'SIN ASIGNAR' END) AS est_asg
                FROM locations l
                LEFT JOIN personnel p ON TRIM(CAST(l.codigo_personal AS TEXT)) = TRIM(CAST(p.codigo_personal AS TEXT))
                LEFT JOIN ult_asg ua ON ua.location_id = l.id
                LEFT JOIN inventory_assignments ia ON ia.id = ua.max_asg_id
                LEFT JOIN teams t ON t.id = ia.team_id
                LEFT JOIN users u ON u.id = ia.user_id
                LEFT JOIN b_stats bs ON bs.acta_k = COALESCE(CAST(l.codigo_ubicacion AS TEXT), CAST(l.id AS TEXT))
                ORDER BY CAST(COALESCE(l.codigo_ubicacion, l.id) AS INTEGER) ASC
            """)
            rows = cur.fetchall()

            visibles = 0
            asignadas_cnt = 0
            for r in rows:
                loc_id, ficha, loc, area, ofi, resp, eq_asg, inv_asg, f_prog, tot_b, inv_b, est_asg = r
                tiene_asg = bool(eq_asg or inv_asg or est_asg != "SIN ASIGNAR")

                if filtro_est == "Asignadas" and not tiene_asg:
                    continue
                if filtro_est == "Sin Asignar" and tiene_asg:
                    continue
                if filtro_est in ("PENDIENTE", "EN PROCESO", "COMPLETADO") and est_asg != filtro_est:
                    continue

                if filtro_txt:
                    busq = f"{ficha} {loc} {area} {ofi} {resp} {eq_asg} {inv_asg}".lower()
                    if filtro_txt not in busq:
                        continue

                visibles += 1
                if tiene_asg:
                    asignadas_cnt += 1

                avance_txt = f"{inv_b} / {tot_b}"
                tag = "assigned" if tiene_asg else "unassigned"
                self.tree_oficinas.insert(
                    "",
                    "end",
                    iid=f"loc_{loc_id}",
                    values=(
                        loc_id,
                        ficha,
                        loc,
                        area,
                        ofi,
                        resp or "—",
                        eq_asg or "—",
                        inv_asg or "—",
                        f_prog or "—",
                        avance_txt,
                        est_asg,
                    ),
                    tags=(tag,),
                )

            self.asg_resumen_var.set(f"Mostrando: {visibles} oficinas ({asignadas_cnt} asignadas)")
        except Exception as e:
            print(f"Error en cargar_asignaciones_oficinas: {e}")
        finally:
            if conn:
                conn.close()

    def _seleccionar_todas_oficinas_visibles(self):
        items = self.tree_oficinas.get_children()
        if items:
            self.tree_oficinas.selection_set(items)

    def asignar_oficinas_seleccionadas(self):
        sel = self.tree_oficinas.selection()
        if not sel:
            mb.showinfo(
                "Seleccione oficinas",
                "Seleccione una o más oficinas en la tabla inferior para asignarles el equipo e inventariador.",
                parent=self,
            )
            return

        equipo_nom = self.asg_equipo_sel_var.get().strip()
        usu_key = self.asg_usuario_sel_var.get().strip()
        usu_info = self._mapa_usuarios_combo.get(usu_key)
        team_info = self._mapa_equipos_combo.get(equipo_nom)
        fecha_p = self.asg_fecha_var.get().strip() or date.today().strftime("%Y-%m-%d")
        estado_a = self.asg_estado_var.get().strip() or "PENDIENTE"

        if not equipo_nom and not usu_info:
            mb.showwarning("Atención", "Seleccione un Equipo/Brigada o un Inventariador.", parent=self)
            return

        team_id = team_info["id"] if team_info else 0
        user_id = usu_info["id"] if usu_info else (team_info["cap_id"] if team_info else None)
        resp_inv_nom = usu_info["nombre"] if usu_info else ""

        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()

            if not resp_inv_nom and user_id:
                cur.execute("SELECT TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '')) FROM users WHERE id = ?", (user_id,))
                ru = cur.fetchone()
                if ru and ru[0]:
                    resp_inv_nom = ru[0]

            for iid in sel:
                vals = self.tree_oficinas.item(iid, "values")
                loc_id = int(vals[0])

                # Actualizar locations.team_id para que toda la app y las Fichas reconozcan el equipo asignado
                cur.execute("""
                    UPDATE locations
                    SET team_id = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (equipo_nom or resp_inv_nom, loc_id))

                # Registrar o actualizar en inventory_assignments
                cur.execute("DELETE FROM inventory_assignments WHERE location_id = ?", (loc_id,))
                cur.execute("""
                    INSERT INTO inventory_assignments (
                        team_id, location_id, fecha_programada, estado,
                        user_id, responsable_inv, equipo_nombre, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """, (team_id, loc_id, fecha_p, estado_a, user_id, resp_inv_nom, equipo_nom))

            conn.commit()
            self.cargar_asignaciones_oficinas()
            self.cargar_equipos()
            mb.showinfo(
                "Asignación Completada",
                f"Se asignaron {len(sel)} oficina(s) al equipo '{equipo_nom or '—'}' / inventariador '{resp_inv_nom or 'Según Equipo'}'.",
                parent=self,
            )
        except Exception as e:
            if conn:
                conn.rollback()
            mb.showerror("Error al asignar oficinas", str(e), parent=self)
        finally:
            if conn:
                conn.close()

    def quitar_asignacion_oficinas(self):
        sel = self.tree_oficinas.selection()
        if not sel:
            mb.showinfo("Seleccione oficinas", "Seleccione las oficinas cuya asignación desea limpiar.", parent=self)
            return
        conn = None
        try:
            conn = iniciar_conexion_sqlite()
            cur = conn.cursor()
            for iid in sel:
                loc_id = int(self.tree_oficinas.item(iid, "values")[0])
                cur.execute("UPDATE locations SET team_id = '' WHERE id = ?", (loc_id,))
                cur.execute("DELETE FROM inventory_assignments WHERE location_id = ?", (loc_id,))
            conn.commit()
            self.cargar_asignaciones_oficinas()
            self.cargar_equipos()
        except Exception as e:
            mb.showerror("Error", str(e), parent=self)
        finally:
            if conn:
                conn.close()
