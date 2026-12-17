import os
import sqlite3
import tkinter as tk
from tkinter import ttk


CAMPOS_COMPARABLES = [
    ("denominacion", "Denominación"),
    ("marca", "Marca"),
    ("modelo", "Modelo"),
    ("tipo", "Tipo"),
    ("color", "Color"),
    ("serie", "Serie"),
    ("dimension", "Dimensión"),
    ("estado_conservacion", "Estado Conserv."),
    ("situacion", "Situación"),
    ("observacion", "Observación"),
    ("otros", "Otros"),
    ("nota", "Nota"),
    ("placa", "Placa"),
    ("nro_motor", "Nro. Motor"),
    ("nro_chasis", "Nro. Chasis"),
    ("anio", "Año"),
]


class Window_view_data(tk.Toplevel):
    """Ventana para visualizar las tablas sincronizadas en SQLite y auditar cambios técnicos (assets vs inventory_records)."""

    def __init__(self, root=None):
        super().__init__(root)
        self.root = root
        self.title("Visor de Datos y Auditoría de Cambios Técnicos - AcontarSoft")
        self.geometry("1160x680")
        self.minsize(900, 520)

        from utils.project_manager import ProjectManager
        self.db_path = getattr(self.root, "db_path", None) or ProjectManager.get_active_db_path()

        active_proj = ProjectManager.get_active_project()
        db_file_name = os.path.basename(self.db_path)
        self.title(f"Explorador SQLite y Cambios Técnicos — [{active_proj.get('name', 'Proyecto')}] ({db_file_name})")

        self._diff_records_map = {}

        self._build_ui()
        self.cargar_datos_pestana_actual()

    def _build_ui(self):
        frame_search = ttk.Frame(self, padding=10)
        frame_search.pack(fill="x")

        ttk.Label(frame_search, text="🔍 Buscar:").pack(side="left", padx=(0, 5))
        self.txt_search = ttk.Entry(frame_search, width=38)
        self.txt_search.pack(side="left", padx=(0, 8))
        self.txt_search.bind("<KeyRelease>", lambda _e: self.filtrar_tabla())

        ttk.Button(
            frame_search,
            text="🔄 Refrescar",
            command=self.cargar_datos_pestana_actual,
        ).pack(side="left", padx=(0, 8))

        self.lbl_count = ttk.Label(frame_search, text="Registros: 0", font=("Segoe UI", 9, "bold"))
        self.lbl_count.pack(side="right")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.notebook.bind("<<NotebookTabChanged>>", lambda _e: self.cargar_datos_pestana_actual())

        # 1. Pestaña Especial: Comparativa de Cambios Técnicos (assets vs inventory_records)
        self._build_tab_cambios_tecnicos()

        # 2. Pestañas de tablas estándar
        self.tab_configs = {
            "assets": {
                "title": "📦 Bienes Originales (assets)",
                "columns": ["id", "codigo_interno", "codigo_patrimonial", "denominacion", "marca", "modelo", "tipo", "color", "serie", "dimension", "estado_conservacion", "situacion", "observacion"],
                "headers": ["ID", "Cód. Int.", "Cód. Patrimonial", "Denominación", "Marca", "Modelo", "Tipo", "Color", "Serie", "Dimensión", "Estado", "Situación", "Obs"],
            },
            "inventory_records": {
                "title": "📋 Inventario Modificado (inventory_records)",
                "columns": ["id", "codigo_interno", "codigo_patrimonial", "denominacion", "marca", "modelo", "tipo", "color", "serie", "dimension", "estado_conservacion", "codigo_ubicacion_final", "inventariado", "fecha_inventariado"],
                "headers": ["ID", "Cód. Int.", "Cód. Patrimonial", "Denominación", "Marca", "Modelo", "Tipo", "Color", "Serie", "Dimensión", "Estado", "Ubic. Final", "Inv.", "Fecha Inv."],
            },
            "locations": {
                "title": "🏢 Ubicaciones / Oficinas",
                "columns": ["id", "codigo_ubicacion", "local", "area", "oficina", "piso"],
                "headers": ["ID", "Cód. Ubicación", "Local", "Área", "Oficina", "Piso"],
            },
            "personnel": {
                "title": "👤 Personal",
                "columns": ["id", "codigo_personal", "nombres", "apellidos", "cargo", "oficina"],
                "headers": ["ID", "Cód. Personal", "Nombres", "Apellidos", "Cargo", "Oficina"],
            },
            "surplus": {
                "title": "➕ Sobrantes",
                "columns": ["id", "denominacion", "marca", "modelo", "serie", "codigo_ubicacion"],
                "headers": ["ID", "Denominación", "Marca", "Modelo", "Serie", "Ubicación"],
            },
        }

        self.tables = {}
        for table_key, cfg in self.tab_configs.items():
            frame_tab = ttk.Frame(self.notebook)
            self.notebook.add(frame_tab, text=cfg["title"])

            tree = ttk.Treeview(frame_tab, columns=cfg["columns"], show="headings", selectmode="browse")
            scrollbar_y = ttk.Scrollbar(frame_tab, orient="vertical", command=tree.yview)
            scrollbar_x = ttk.Scrollbar(frame_tab, orient="horizontal", command=tree.xview)
            tree.configure(yscrollcommand=scrollbar_y.set, xscrollcommand=scrollbar_x.set)

            scrollbar_y.pack(side="right", fill="y")
            scrollbar_x.pack(side="bottom", fill="x")
            tree.pack(fill="both", expand=True)

            for col, head in zip(cfg["columns"], cfg["headers"]):
                tree.heading(col, text=head)
                tree.column(col, width=115, anchor="w")

            self.tables[table_key] = tree

    def _build_tab_cambios_tecnicos(self):
        self.tab_diff = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_diff, text="🔄 Cambios Técnicos (assets vs inventory_records)")

        paned = ttk.PanedWindow(self.tab_diff, orient="vertical")
        paned.pack(fill="both", expand=True, padx=4, pady=4)

        # --- Parte Superior: Lista de bienes con modificaciones técnicas ---
        top_box = ttk.LabelFrame(
            paned,
            text=" 📋 Bienes con Detalles Técnicos Modificados (inventory_records ≠ assets) ",
            padding=6,
        )
        paned.add(top_box, weight=3)

        cols_top = ("id", "cod_int", "cod_pat", "denominacion", "ubic_final", "num_cambios", "campos", "resumen")
        self.tree_diff_top = ttk.Treeview(top_box, columns=cols_top, show="headings", selectmode="browse")
        self.tree_diff_top.heading("id", text="ID")
        self.tree_diff_top.heading("cod_int", text="Cód. Int.")
        self.tree_diff_top.heading("cod_pat", text="Cód. Patrimonial")
        self.tree_diff_top.heading("denominacion", text="Denominación")
        self.tree_diff_top.heading("ubic_final", text="Ficha Final")
        self.tree_diff_top.heading("num_cambios", text="N° Cambios")
        self.tree_diff_top.heading("campos", text="Campos Modificados")
        self.tree_diff_top.heading("resumen", text="Detalle de Cambios (Original en assets ➔ Modificado en inventory_records)")

        self.tree_diff_top.column("id", width=55, anchor="center", stretch=False)
        self.tree_diff_top.column("cod_int", width=75, anchor="center", stretch=False)
        self.tree_diff_top.column("cod_pat", width=105, anchor="center", stretch=False)
        self.tree_diff_top.column("denominacion", width=210, anchor="w", stretch=False)
        self.tree_diff_top.column("ubic_final", width=80, anchor="center", stretch=False)
        self.tree_diff_top.column("num_cambios", width=80, anchor="center", stretch=False)
        self.tree_diff_top.column("campos", width=165, anchor="w", stretch=False)
        self.tree_diff_top.column("resumen", width=360, anchor="w", stretch=True)

        sb_top_y = ttk.Scrollbar(top_box, orient="vertical", command=self.tree_diff_top.yview)
        sb_top_x = ttk.Scrollbar(top_box, orient="horizontal", command=self.tree_diff_top.xview)
        self.tree_diff_top.configure(yscrollcommand=sb_top_y.set, xscrollcommand=sb_top_x.set)

        sb_top_y.pack(side="right", fill="y")
        sb_top_x.pack(side="bottom", fill="x")
        self.tree_diff_top.pack(fill="both", expand=True)
        self.tree_diff_top.bind("<<TreeviewSelect>>", self._on_select_diff_asset)

        # --- Parte Inferior: Comparativa Campo por Campo del Bien Seleccionado ---
        bot_box = ttk.LabelFrame(
            paned,
            text=" 🔍 Comparativa Campo por Campo del Bien Seleccionado (Original vs Modificado) ",
            padding=6,
        )
        paned.add(bot_box, weight=2)

        cols_bot = ("campo", "val_assets", "val_inventory", "estado")
        self.tree_diff_bot = ttk.Treeview(bot_box, columns=cols_bot, show="headings", selectmode="browse", height=8)
        self.tree_diff_bot.heading("campo", text="Campo Técnico")
        self.tree_diff_bot.heading("val_assets", text="📦 Valor Original (Tabla assets)")
        self.tree_diff_bot.heading("val_inventory", text="📋 Valor Modificado (Tabla inventory_records)")
        self.tree_diff_bot.heading("estado", text="Estado")

        self.tree_diff_bot.column("campo", width=160, anchor="w", stretch=False)
        self.tree_diff_bot.column("val_assets", width=360, anchor="w", stretch=True)
        self.tree_diff_bot.column("val_inventory", width=360, anchor="w", stretch=True)
        self.tree_diff_bot.column("estado", width=140, anchor="center", stretch=False)

        self.tree_diff_bot.tag_configure("changed", background="#fef9c3", foreground="#854d0e")
        self.tree_diff_bot.tag_configure("same", background="#ffffff", foreground="#64748b")

        sb_bot_y = ttk.Scrollbar(bot_box, orient="vertical", command=self.tree_diff_bot.yview)
        self.tree_diff_bot.configure(yscrollcommand=sb_bot_y.set)
        sb_bot_y.pack(side="right", fill="y")
        self.tree_diff_bot.pack(fill="both", expand=True)

    def _cargar_cambios_tecnicos(self):
        for item in self.tree_diff_top.get_children():
            self.tree_diff_top.delete(item)
        for item in self.tree_diff_bot.get_children():
            self.tree_diff_bot.delete(item)
        self._diff_records_map.clear()

        filtro = self.txt_search.get().strip().lower()
        cols_sql = ", ".join(
            [f"COALESCE(a.{c}, '') AS a_{c}, COALESCE(ir.{c}, '') AS ir_{c}" for c, _ in CAMPOS_COMPARABLES]
        )
        sql = f"""
            SELECT
                ir.id,
                COALESCE(ir.codigo_interno, ''),
                COALESCE(ir.codigo_patrimonial, ''),
                COALESCE(ir.denominacion, ''),
                CASE WHEN COALESCE(ir.inventariado, 0) = 1 THEN COALESCE(CAST(ir.codigo_ubicacion_final AS TEXT), '') ELSE '' END AS ubic_final,
                {cols_sql}
            FROM inventory_records ir
            INNER JOIN assets a
                ON a.id = ir.asset_id OR (
                    COALESCE(TRIM(CAST(a.codigo_interno AS TEXT)), '') <> ''
                    AND TRIM(CAST(a.codigo_interno AS TEXT)) = TRIM(CAST(ir.codigo_interno AS TEXT))
                )
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            cur.execute(sql)
            rows = cur.fetchall()
            conn.close()

            modificados_cnt = 0
            for row in rows:
                rec_id, cod_int, cod_pat, denom, ubic_f = row[0], row[1], row[2], row[3], row[4]
                valores_campos = row[5:]

                campos_cambiados = []
                resumen_partes = []
                detalle_por_campo = []

                for idx_c, (_col_key, etiqueta) in enumerate(CAMPOS_COMPARABLES):
                    val_a = str(valores_campos[idx_c * 2] or "").strip()
                    val_ir = str(valores_campos[idx_c * 2 + 1] or "").strip()
                    cambio = (val_a != val_ir)
                    detalle_por_campo.append((etiqueta, val_a, val_ir, cambio))
                    if cambio:
                        campos_cambiados.append(etiqueta)
                        resumen_partes.append(f"{etiqueta}: '{val_a or '—'}' ➔ '{val_ir or '—'}'")

                if not campos_cambiados:
                    continue

                campos_str = ", ".join(campos_cambiados)
                resumen_str = "   |   ".join(resumen_partes)

                if filtro:
                    busq_full = f"{rec_id} {cod_int} {cod_pat} {denom} {ubic_f} {campos_str} {resumen_str}".lower()
                    if filtro not in busq_full:
                        continue

                iid = f"diff_{rec_id}"
                self._diff_records_map[iid] = detalle_por_campo
                self.tree_diff_top.insert(
                    "",
                    "end",
                    iid=iid,
                    values=(
                        rec_id,
                        cod_int,
                        cod_pat,
                        denom,
                        ubic_f or "—",
                        len(campos_cambiados),
                        campos_str,
                        resumen_str,
                    ),
                )
                modificados_cnt += 1

            self.lbl_count.config(text=f"Bienes con cambios técnicos: {modificados_cnt}")
            children = self.tree_diff_top.get_children()
            if children:
                self.tree_diff_top.selection_set(children[0])
                self._on_select_diff_asset()
        except Exception as e:
            self.lbl_count.config(text=f"Error al comparar tablas: {e}")

    def _on_select_diff_asset(self, _event=None):
        for item in self.tree_diff_bot.get_children():
            self.tree_diff_bot.delete(item)
        sel = self.tree_diff_top.selection()
        if not sel:
            return
        detalles = self._diff_records_map.get(sel[0], [])
        # Mostrar primero los campos que sí cambiaron, luego los que permanecen iguales
        ordenados = sorted(detalles, key=lambda x: (0 if x[3] else 1))
        for etiqueta, val_a, val_ir, cambio in ordenados:
            est = "✏️ MODIFICADO" if cambio else "Sin cambio"
            tag = "changed" if cambio else "same"
            self.tree_diff_bot.insert(
                "",
                "end",
                values=(etiqueta, val_a or "(vacío)", val_ir or "(vacío)", est),
                tags=(tag,),
            )

    def cargar_datos_pestana_actual(self):
        index = self.notebook.index(self.notebook.select())
        if index == 0:
            self._cargar_cambios_tecnicos()
            return

        table_key = list(self.tab_configs.keys())[index - 1]
        tree = self.tables[table_key]
        cfg = self.tab_configs[table_key]

        for item in tree.get_children():
            tree.delete(item)

        cols_str = ", ".join(cfg["columns"])
        filter_text = self.txt_search.get().strip()

        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()

            query = f"SELECT {cols_str} FROM {table_key}"
            params = []

            if filter_text:
                where_clauses = [f"CAST({col} AS TEXT) LIKE ?" for col in cfg["columns"]]
                query += " WHERE " + " OR ".join(where_clauses)
                params = [f"%{filter_text}%"] * len(cfg["columns"])

            query += " LIMIT 500"
            cursor.execute(query, params)
            rows = cursor.fetchall()
            conn.close()

            for row in rows:
                tree.insert("", "end", values=row)

            self.lbl_count.config(text=f"Registros cargados: {len(rows)}")

        except Exception as e:
            self.lbl_count.config(text=f"Error al leer BD: {e}")

    def filtrar_tabla(self):
        self.cargar_datos_pestana_actual()
