import os
import shutil
import traceback
import configparser
import tkinter as tk
import fitz
from tkinter import ttk, filedialog
from tkinter import messagebox as mb
from PIL import Image, ImageTk
from db.conex import iniciar_conexion_sqlite
from db.query import (
	mostrar_datos_print,
	data_label_ubi,
	datos_iniciales,
	actualizar_datos,
	mostrar_datos_sobrante,
	buscar_oficinas_predictivo,
)
from label.label_gen import (
	build_label,
	build_label_batch,
	obtener_impresoras_sistema,
	obtener_impresora_configurada,
	guardar_impresora_configurada,
)
from label.label_sobrante import build_label_sobrante
from utils.export_utils import solicitar_ruta_guardado, abrir_archivo_generado
from utils.brand_theme import (
	BRAND_RED,
	BRAND_RED_DARK,
	BRAND_RED_SOFT,
	BRAND_RED_SELECT,
	BRAND_RED_BORDER,
	BRAND_SLATE_BTN,
	BRAND_SLATE_BTN_HOVER,
	aplicar_estilos_opcion4,
	envolver_ttk_con_foco,
)
from services.label_batch_service import (
	obtener_oficinas,
	filtrar_bienes_oficina,
	buscar_bien_por_codigo,
	filtrar_oficinas_predictivo,
	buscar_oficina_por_codigo,
	formatear_texto_ubicacion,
	obtener_todos_los_bienes_bd,
	ordenar_bienes_por_ubicacion_y_codigo,
	clave_codigo_natural,
	obtener_estructura_primera_ubicacion,
	obtener_bienes_primera_ubicacion,
)


def _resolver_codigo_impresion(bien):
	"""
	Obtiene el código más específico para buscar/imprimir un bien:
	si codpat es vacío, 'NO CATALOGADO' o 'S/C', prioriza codint.
	"""
	if not isinstance(bien, dict):
		return str(bien or "").strip()
	codpat = str(bien.get("codpat") or bien.get("CodPat") or "").strip()
	codint = str(bien.get("codint") or bien.get("CodInt") or "").strip()
	if codpat and codpat.upper() not in ("NO CATALOGADO", "S/C", "SIN CODIGO", "SIN CÓDIGO", "---", "-"):
		return codpat
	return codint or codpat


class Window_print(tk.Toplevel):
	"""
	Estudio de Impresión de Etiquetas (Diseño 1-2-3):
	- Izquierda (~65%): Paso 1 (Origen: Por Oficina | Escaneo Rápido | Masivo Local/Área)
	  + Paso 2 (Cola de Etiquetas amplia con búsqueda, edición de oficina y ordenamiento).
	- Derecha (~35% fija): Paso 3 (Estación de Etiqueta con vista previa 50x25 mm en vivo,
	  detalle editable, impresora, diseñador y botones directos de impresión/PDF).
	"""

	MODOS = (
		("oficina", "Por Oficina"),
		("escaneo", "Escaneo Rápido"),
		("masivo", "Masivo (Local / Área)"),
	)

	def __init__(self, root=None, valor=1):
		super().__init__(root)
		self.root = root
		self.valor = valor or 1
		self.title("Estudio de Impresión de Etiquetas — AcontarSoft")
		self.configure(bg="#f8fafc")
		self.resizable(True, True)

		self.config_path = "config.ini"
		self.config = configparser.ConfigParser()
		self.img_label_path = None
		self.impresora_var = tk.StringVar()
		self._oficina_seleccionada_data = None

		# Variables de estado de la cola y modos
		self._modo_activo = "oficina"
		self._modo_botones = {}
		self._modo_frames = {}
		self.lote_oficinas_data = []
		self.lote_cod_oficina = tk.StringVar()
		self.lote_oficina_sel = tk.StringVar()
		self.lote_filtro_sel = tk.StringVar(value="Ubicados (Inventariados en esta oficina)")
		self.lote_ofic_personalizada = tk.StringVar()
		self.lote_codigo_agregar = tk.StringVar()
		self.var_buscar_cola = tk.StringVar()
		self.imprimir_al_agregar = tk.BooleanVar(value=False)
		self.lote_items = []
		self._visible_indices = []
		self.lote_photo = None
		self._sort_col = None
		self._sort_rev = False

		# Masivo (Primera Ubicación)
		self.masivo_local_sel = tk.StringVar(value="(Todos los Locales)")
		self.masivo_area_sel = tk.StringVar(value="(Todas las Áreas)")
		self.masivo_oficina_sel = tk.StringVar(value="(Todas las Oficinas)")
		self.masivo_deno_busq = tk.StringVar()
		self.masivo_estructura = {}

		# Entidad / Periodo (diálogo de ajustes)
		self.ent = tk.StringVar()
		self.per = tk.StringVar()

		# Popup predictivo de oficinas
		self._popup_oficinas = None
		self._listbox_oficinas = None
		self._lbl_popup_info = None
		self._resultados_oficinas_actuales = []
		self._entry_activo_oficina = None
		self.bind("<Unmap>", lambda _e: self._cerrar_popup_oficinas())
		self.bind("<Destroy>", lambda _e: self._cerrar_popup_oficinas())

		# Detalle del bien activo en la estación derecha
		self.prev_codpat = tk.StringVar()
		self.prev_codint = tk.StringVar()
		self.prev_deno = tk.StringVar()
		self.prev_actaant = tk.StringVar()
		self.prev_ubic = tk.StringVar()
		self.prev_ofic_etiqueta = tk.StringVar()
		self.prev_estado = tk.StringVar()
		self._bien_pendiente_agregar = None
		self._codigo_previsualizado = None

		self._cargar_icono()
		self._centrar_ventana(1240, 750)
		self.minsize(1000, 620)
		self._configurar_estilos()

		self._construir_ui()
		self.load_config()
		self._cargar_datos_entidad()
		self._cargar_impresoras()
		self._cargar_oficinas_combobox()
		self._cargar_combos_primera_ubicacion()
		self._cambiar_modo("oficina")

		self.lift()
		self.focus_set()

		if self.valor == 2:
			self.after(150, lambda: self.abrir_popup_individual(valor=2))

	# -------------------------------------------------------------------------
	# CONFIGURACIÓN DE VENTANA Y ESTILOS
	# -------------------------------------------------------------------------
	def _cargar_icono(self):
		try:
			from utils.helpers import resource_path
			self.iconbitmap(resource_path("img/favicon.ico"))
		except Exception:
			pass

	def _centrar_ventana(self, w, h):
		self.update_idletasks()
		sw = self.winfo_screenwidth()
		sh = self.winfo_screenheight()
		tw = min(w, max(1000, sw - 40))
		th = min(h, max(620, sh - 70))
		x = max(0, (sw - tw) // 2)
		y = max(0, (sh - th) // 2)
		self.geometry(f"{tw}x{th}+{x}+{y}")

	def _configurar_estilos(self):
		style = ttk.Style(self)
		style.configure(
			"Print.TLabelframe",
			background="#ffffff",
			relief="solid",
			borderwidth=1,
			bordercolor="#e2e8f0",
		)
		style.configure(
			"Print.TLabelframe.Label",
			background="#ffffff",
			foreground="#1e293b",
			font=("Segoe UI", 9, "bold"),
		)
		style.configure(
			"Print.Treeview",
			background="#ffffff",
			fieldbackground="#ffffff",
			foreground="#0f172a",
			font=("Segoe UI", 8),
			rowheight=24,
		)
		style.configure(
			"Print.Treeview.Heading",
			background="#f1f5f9",
			foreground="#334155",
			font=("Segoe UI", 8, "bold"),
			padding=(4, 5),
		)
		style.map(
			"Print.Treeview",
			background=[("selected", BRAND_RED_SELECT)],
			foreground=[("selected", "#0f172a")],
		)
		style.configure("PrintCheck.TCheckbutton", background="#ffffff", font=("Segoe UI", 8))
		aplicar_estilos_opcion4(self)

	# -------------------------------------------------------------------------
	# CONSTRUCCIÓN DE INTERFAZ: ESTUDIO 1-2-3
	# -------------------------------------------------------------------------
	def _construir_ui(self):
		cont = tk.Frame(self, bg="#f8fafc")
		cont.pack(fill="both", expand=True, padx=12, pady=8)

		# 1. Cabecera superior limpia
		header = tk.Frame(cont, bg="#ffffff", bd=1, relief="solid", padx=12, pady=8)
		header.pack(fill="x", pady=(0, 8))

		f_tit = tk.Frame(header, bg="#ffffff")
		f_tit.pack(side="left", fill="x", expand=True)

		tk.Label(
			f_tit,
			text="Estudio de Impresión de Etiquetas",
			font=("Segoe UI", 11, "bold"),
			bg="#ffffff",
			fg="#0f172a",
			anchor="w",
		).pack(fill="x")
		tk.Label(
			f_tit,
			text="1. Elija el origen de los bienes   →   2. Revise la cola   →   3. Previsualice e imprima o exporte en PDF",
			font=("Segoe UI", 8),
			bg="#ffffff",
			fg="#64748b",
			anchor="w",
		).pack(fill="x")

		ttk.Button(
			header,
			text="Entidad y Logo",
			command=self.abrir_ajustes_entidad,
		).pack(side="right", padx=(8, 0))

		self.lbl_total_lote = tk.Label(
			header,
			text="0 etiquetas en cola",
			bg=BRAND_RED_SOFT,
			fg=BRAND_RED_DARK,
			font=("Segoe UI", 9, "bold"),
			padx=10,
			pady=5,
			bd=0,
			highlightbackground=BRAND_RED_BORDER,
			highlightthickness=1,
		)
		self.lbl_total_lote.pack(side="right", padx=(8, 0))

		# 2. Workspace dividido en 2 zonas (Izquierda 64%: Pasos 1 y 2 | Derecha 36%: Paso 3 Estación fija)
		paned = ttk.PanedWindow(cont, orient=tk.HORIZONTAL)
		paned.pack(fill="both", expand=True)

		left_col = tk.Frame(paned, bg="#f8fafc")
		paned.add(left_col, weight=64)

		right_col = tk.Frame(paned, bg="#f8fafc")
		paned.add(right_col, weight=36)

		self._construir_paso1_origen(left_col)
		self._construir_paso2_cola(left_col)
		self._construir_paso3_estacion(right_col)

	def _construir_paso1_origen(self, parent):
		card = ttk.LabelFrame(parent, text=" 1. Origen de Bienes ", style="Print.TLabelframe", padding=8)
		card.pack(fill="x", pady=(0, 8))

		# Barra de píldoras para elegir el modo activo (sin duplicar pestañas)
		bar_modos = tk.Frame(card, bg="#ffffff")
		bar_modos.pack(fill="x", pady=(0, 8))

		for key, label in self.MODOS:
			btn = tk.Button(
				bar_modos,
				text=label,
				font=("Segoe UI", 8, "bold"),
				padx=12,
				pady=4,
				relief="flat",
				bd=0,
				cursor="hand2",
				command=lambda k=key: self._cambiar_modo(k),
			)
			btn.pack(side="left", padx=(0, 6))
			self._modo_botones[key] = btn

		# Acciones rápidas siempre accesibles a la derecha de las píldoras
		ttk.Button(
			bar_modos,
			text="Búsqueda detallada",
			command=lambda: self.abrir_popup_individual(valor=1),
		).pack(side="right", padx=(4, 0))
		ttk.Button(
			bar_modos,
			text="+ Sobrante",
			command=lambda: self.abrir_popup_individual(valor=2),
		).pack(side="right", padx=(4, 0))

		# Contenedor dinámico del formulario según el modo activo
		self.frame_modo_host = tk.Frame(card, bg="#ffffff")
		self.frame_modo_host.pack(fill="x")

		# ---- MODO A: POR OFICINA ----
		f_ofi = tk.Frame(self.frame_modo_host, bg="#ffffff")
		f_ofi.columnconfigure(3, weight=2)
		f_ofi.columnconfigure(5, weight=1)

		tk.Label(f_ofi, text="N° Ficha:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=0, sticky="w", padx=(0, 4), pady=2
		)
		self.etr_cod_oficina = ttk.Entry(f_ofi, textvariable=self.lote_cod_oficina, width=7, justify="center", font=("Segoe UI", 9, "bold"))
		self.etr_cod_oficina.grid(row=0, column=1, sticky="w", padx=(0, 8), pady=2)
		self.etr_cod_oficina.bind("<KeyRelease>", self._on_cod_oficina_keyrelease)
		self.etr_cod_oficina.bind("<Return>", lambda _e: self.cargar_bienes_lote())

		tk.Label(f_ofi, text="Oficina:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=2, sticky="w", padx=(0, 4), pady=2
		)
		box_ofi = tk.Frame(f_ofi, bg="#ffffff")
		box_ofi.grid(row=0, column=3, sticky="ew", padx=(0, 8), pady=2)
		box_ofi.columnconfigure(0, weight=1)

		self.etr_lote_oficinas = ttk.Entry(box_ofi, textvariable=self.lote_oficina_sel, font=("Segoe UI", 9))
		self.etr_lote_oficinas.grid(row=0, column=0, sticky="ew")
		self.etr_lote_oficinas.bind("<FocusIn>", lambda _e: self.etr_lote_oficinas.select_range(0, tk.END))
		self.cbx_lote_oficinas = self.etr_lote_oficinas

		self.btn_desplegar_ofi = ttk.Button(
			box_ofi, text="▼", width=3, command=lambda: self._desplegar_todas_oficinas(self.etr_lote_oficinas)
		)
		self.btn_desplegar_ofi.grid(row=0, column=1, padx=(3, 0))
		self._vincular_busqueda_predictiva_oficina(self.etr_lote_oficinas)

		tk.Label(f_ofi, text="Estado:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=4, sticky="w", padx=(0, 4), pady=2
		)
		self.cbx_lote_filtro = ttk.Combobox(
			f_ofi,
			textvariable=self.lote_filtro_sel,
			state="readonly",
			width=26,
			font=("Segoe UI", 8),
			values=[
				"Ubicados (Inventariados en esta oficina)",
				"Faltantes (No inventariados de esta oficina)",
				"Primera Ubicación (Asignados originalmente)",
				"Todos (Ubicados + Asignados de oficina)",
				"Crear una nueva lista",
			],
		)
		self.cbx_lote_filtro.grid(row=0, column=5, sticky="ew", padx=(0, 6), pady=2)
		self.cbx_lote_filtro.bind("<<ComboboxSelected>>", self._on_estado_filtro_select)

		ttk.Button(f_ofi, text="Cargar", style="Primary.TButton", command=self.cargar_bienes_lote).grid(
			row=0, column=6, sticky="ew", pady=2
		)
		self._modo_frames["oficina"] = f_ofi

		# ---- MODO B: ESCANEO RÁPIDO ----
		f_scan = tk.Frame(self.frame_modo_host, bg="#ffffff")
		f_scan.columnconfigure(1, weight=1)

		tk.Label(f_scan, text="Código de barras / Interno:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=0, sticky="w", padx=(0, 6), pady=2
		)
		wrap_add, self.etr_lote_add = envolver_ttk_con_foco(
			f_scan,
			lambda p: ttk.Entry(p, textvariable=self.lote_codigo_agregar, font=("Segoe UI", 10, "bold")),
		)
		wrap_add.grid(row=0, column=1, sticky="ew", padx=(0, 6), pady=2)
		self.etr_lote_add.bind("<Return>", self.on_enter_codigo_lote)
		self.etr_lote_add.bind("<KP_Enter>", self.on_enter_codigo_lote)

		self.btnAdd = ttk.Button(f_scan, text="Agregar a cola", style="Primary.TButton", command=self.agregar_codigo_lote)
		self.btnAdd.grid(row=0, column=2, sticky="ew", padx=(0, 4), pady=2)

		f_scan_sub = tk.Frame(f_scan, bg="#ffffff")
		f_scan_sub.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(4, 0))
		ttk.Checkbutton(
			f_scan_sub,
			text="Imprimir automáticamente al agregar a la cola",
			variable=self.imprimir_al_agregar,
			style="PrintCheck.TCheckbutton",
		).pack(side="left")
		tk.Label(
			f_scan_sub,
			text="1er Enter: previsualiza a la derecha  |  2do Enter: agrega a la cola",
			bg="#ffffff",
			fg="#64748b",
			font=("Segoe UI", 8, "italic"),
		).pack(side="right")
		self._modo_frames["escaneo"] = f_scan

		# ---- MODO C: MASIVO (LOCAL / ÁREA / OFICINA — PRIMERA UBICACIÓN) ----
		f_mas = tk.Frame(self.frame_modo_host, bg="#ffffff")
		for c in (1, 3, 5):
			f_mas.columnconfigure(c, weight=1)

		tk.Label(f_mas, text="Local:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=0, sticky="w", padx=(0, 4), pady=2
		)
		self.cbx_masivo_local = ttk.Combobox(f_mas, textvariable=self.masivo_local_sel, state="readonly", font=("Segoe UI", 8))
		self.cbx_masivo_local.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=2)
		self.cbx_masivo_local.bind("<<ComboboxSelected>>", self._al_cambiar_local_masivo)

		tk.Label(f_mas, text="Área:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=2, sticky="w", padx=(0, 4), pady=2
		)
		self.cbx_masivo_area = ttk.Combobox(f_mas, textvariable=self.masivo_area_sel, state="readonly", font=("Segoe UI", 8))
		self.cbx_masivo_area.grid(row=0, column=3, sticky="ew", padx=(0, 8), pady=2)
		self.cbx_masivo_area.bind("<<ComboboxSelected>>", self._al_cambiar_area_masivo)

		tk.Label(f_mas, text="Oficina:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=4, sticky="w", padx=(0, 4), pady=2
		)
		self.cbx_masivo_oficina = ttk.Combobox(f_mas, textvariable=self.masivo_oficina_sel, state="readonly", font=("Segoe UI", 8))
		self.cbx_masivo_oficina.grid(row=0, column=5, sticky="ew", pady=2)

		tk.Label(f_mas, text="Denominación:", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
			row=1, column=0, sticky="w", padx=(0, 4), pady=(4, 0)
		)
		etr_md = ttk.Entry(f_mas, textvariable=self.masivo_deno_busq, font=("Segoe UI", 8))
		etr_md.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(0, 8), pady=(4, 0))
		etr_md.bind("<Return>", lambda _e: self.cargar_bienes_masivo())

		bar_mas_btn = tk.Frame(f_mas, bg="#ffffff")
		bar_mas_btn.grid(row=1, column=3, columnspan=3, sticky="e", pady=(4, 0))
		ttk.Button(bar_mas_btn, text="Limpiar", command=self.limpiar_filtros_masivo).pack(side="left", padx=(0, 4))
		ttk.Button(bar_mas_btn, text="Todo el padrón", command=self.cargar_todo_primera_ubicacion).pack(side="left", padx=(0, 4))
		ttk.Button(bar_mas_btn, text="Cargar filtro", style="Primary.TButton", command=self.cargar_bienes_masivo).pack(side="left")
		self._modo_frames["masivo"] = f_mas

	def _construir_paso2_cola(self, parent):
		card = ttk.LabelFrame(parent, text=" 2. Cola de Etiquetas a Imprimir ", style="Print.TLabelframe", padding=8)
		card.pack(fill="both", expand=True)

		# Barra de utilidades sobre la cola
		bar_q = tk.Frame(card, bg="#ffffff")
		bar_q.pack(fill="x", pady=(0, 6))

		tk.Label(bar_q, text="Buscar en cola:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8)).pack(side="left", padx=(0, 4))
		etr_bq = ttk.Entry(bar_q, textvariable=self.var_buscar_cola, width=16, font=("Segoe UI", 8))
		etr_bq.pack(side="left", padx=(0, 10))
		etr_bq.bind("<KeyRelease>", lambda _e: self._refrescar_tabla_lote())

		tk.Label(bar_q, text="Oficina etiqueta (todo el lote):", bg="#ffffff", fg="#475569", font=("Segoe UI", 8)).pack(
			side="left", padx=(0, 4)
		)
		self.etr_lote_ofic = ttk.Entry(bar_q, textvariable=self.lote_ofic_personalizada, width=20, font=("Segoe UI", 8))
		self.etr_lote_ofic.pack(side="left", fill="x", expand=True, padx=(0, 8))
		self.etr_lote_ofic.bind("<KeyRelease>", self._on_lote_ofic_personalizada_change)
		self.etr_lote_ofic.bind("<Return>", self._on_lote_ofic_personalizada_change)

		ttk.Button(bar_q, text="Ordenar", command=self.ordenar_lote_por_ubicacion_y_codigo).pack(side="right", padx=(4, 0))
		ttk.Button(bar_q, text="Vaciar", command=self.nueva_lista_lote).pack(side="right", padx=(4, 0))
		ttk.Button(bar_q, text="Quitar sel.", command=self.quitar_seleccionados_lote).pack(side="right", padx=(4, 0))

		# Tabla principal de la cola (doble de espacio vertical)
		f_tbl = tk.Frame(card, bg="#ffffff")
		f_tbl.pack(fill="both", expand=True)
		f_tbl.rowconfigure(0, weight=1)
		f_tbl.columnconfigure(0, weight=1)

		columnas = ("num", "codpat", "codint", "deno", "acta_ant", "estado", "oficina")
		self.tree_lote = ttk.Treeview(f_tbl, columns=columnas, show="headings", selectmode="extended", style="Print.Treeview")
		self.tree_lote.heading("num", text="#", command=lambda: self._ordenar_tree_por_columna("num"))
		self.tree_lote.heading("codpat", text="Cód. Patrimonial", command=lambda: self._ordenar_tree_por_columna("codpat"))
		self.tree_lote.heading("codint", text="Cód. Interno", command=lambda: self._ordenar_tree_por_columna("codint"))
		self.tree_lote.heading("deno", text="Denominación", command=lambda: self._ordenar_tree_por_columna("deno"))
		self.tree_lote.heading("acta_ant", text="Ficha", command=lambda: self._ordenar_tree_por_columna("acta_ant"))
		self.tree_lote.heading("estado", text="Estado", command=lambda: self._ordenar_tree_por_columna("estado"))
		self.tree_lote.heading("oficina", text="Oficina Etiqueta", command=lambda: self._ordenar_tree_por_columna("oficina"))

		self.tree_lote.column("num", width=36, stretch=False, anchor="center")
		self.tree_lote.column("codpat", width=102, stretch=False, anchor="center")
		self.tree_lote.column("codint", width=76, stretch=False, anchor="center")
		self.tree_lote.column("deno", width=220, stretch=True, anchor="w")
		self.tree_lote.column("acta_ant", width=58, stretch=False, anchor="center")
		self.tree_lote.column("estado", width=78, stretch=False, anchor="center")
		self.tree_lote.column("oficina", width=155, stretch=True, anchor="w")

		self.tree_lote.tag_configure("odd", background="#ffffff")
		self.tree_lote.tag_configure("even", background="#f8fafc")

		sb_y = ttk.Scrollbar(f_tbl, orient="vertical", command=self.tree_lote.yview)
		sb_x = ttk.Scrollbar(f_tbl, orient="horizontal", command=self.tree_lote.xview)
		self.tree_lote.configure(yscrollcommand=sb_y.set, xscrollcommand=sb_x.set)
		self.tree_lote.grid(row=0, column=0, sticky="nsew")
		sb_y.grid(row=0, column=1, sticky="ns")
		sb_x.grid(row=1, column=0, sticky="ew")

		self.tree_lote.bind("<<TreeviewSelect>>", self._on_tree_lote_select)
		self.tree_lote.bind("<Double-Button-1>", lambda _e: self.previsualizar_seleccionado_lote())
		self.tree_lote.bind("<Delete>", lambda _e: self.quitar_seleccionados_lote())

	def _construir_paso3_estacion(self, parent):
		card = ttk.LabelFrame(parent, text=" 3. Estación de Etiqueta e Impresión ", style="Print.TLabelframe", padding=10)
		card.pack(fill="both", expand=True)

		# A. Vista previa gráfica fija 50mm x 25mm
		hdr_prev = tk.Frame(card, bg="#ffffff")
		hdr_prev.pack(fill="x", pady=(0, 4))
		tk.Label(hdr_prev, text="Vista previa en vivo (50 × 25 mm)", bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).pack(side="left")
		ttk.Button(hdr_prev, text="Diseñar etiqueta", command=self.abrir_disenador_etiqueta).pack(side="right")

		frame_img_box = tk.Frame(
			card, bg="#f8fafc", highlightbackground="#cbd5e1", highlightthickness=1, bd=0, width=340, height=162
		)
		frame_img_box.pack_propagate(False)
		frame_img_box.pack(fill="x", pady=(0, 6))

		self.lbl_lote_preview = tk.Label(
			frame_img_box,
			text="Seleccione un bien de la cola\no escanee un código para ver la etiqueta",
			bg="#f8fafc",
			fg="#94a3b8",
			font=("Segoe UI", 9),
			justify="center",
		)
		self.lbl_lote_preview.pack(fill="both", expand=True)

		self.lbl_prev_info = tk.Label(
			card,
			text="Sin bien seleccionado",
			bg=BRAND_RED_SOFT,
			fg=BRAND_RED_DARK,
			font=("Segoe UI", 8, "bold"),
			anchor="w",
			padx=8,
			pady=4,
			highlightbackground=BRAND_RED_BORDER,
			highlightthickness=1,
			bd=0,
		)
		self.lbl_prev_info.pack(fill="x", pady=(0, 8))

		# B. Detalle compacto del bien seleccionado
		det = tk.Frame(card, bg="#ffffff")
		det.pack(fill="x", pady=(0, 8))
		det.columnconfigure(1, weight=1)
		det.columnconfigure(3, weight=1)

		def _d_lbl(txt, r, c):
			tk.Label(det, text=txt, bg="#ffffff", fg="#475569", font=("Segoe UI", 8)).grid(
				row=r, column=c, sticky="w", padx=(6 if c > 0 else 0, 4), pady=2
			)

		_d_lbl("Denominación:", 0, 0)
		ttk.Entry(det, textvariable=self.prev_deno, state="readonly", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=1, columnspan=3, sticky="ew", pady=2
		)

		_d_lbl("Cód. Patrim.:", 1, 0)
		ttk.Entry(det, textvariable=self.prev_codpat, state="readonly", font=("Segoe UI", 8)).grid(row=1, column=1, sticky="ew", pady=2)
		_d_lbl("Interno:", 1, 2)
		ttk.Entry(det, textvariable=self.prev_codint, state="readonly", font=("Segoe UI", 8)).grid(row=1, column=3, sticky="ew", pady=2)

		_d_lbl("Ficha / Acta:", 2, 0)
		ttk.Entry(det, textvariable=self.prev_actaant, state="readonly", font=("Segoe UI", 8)).grid(row=2, column=1, sticky="ew", pady=2)
		_d_lbl("Estado:", 2, 2)
		ttk.Entry(det, textvariable=self.prev_estado, state="readonly", font=("Segoe UI", 8)).grid(row=2, column=3, sticky="ew", pady=2)

		_d_lbl("Ubicación:", 3, 0)
		ttk.Entry(det, textvariable=self.prev_ubic, state="readonly", font=("Segoe UI", 8)).grid(
			row=3, column=1, columnspan=3, sticky="ew", pady=2
		)

		_d_lbl("Oficina etiq.:", 4, 0)
		f_of_ed = tk.Frame(det, bg="#ffffff")
		f_of_ed.grid(row=4, column=1, columnspan=3, sticky="ew", pady=(3, 2))
		f_of_ed.columnconfigure(0, weight=1)
		self.etr_prev_ofic = ttk.Entry(f_of_ed, textvariable=self.prev_ofic_etiqueta, font=("Segoe UI", 8))
		self.etr_prev_ofic.grid(row=0, column=0, sticky="ew", padx=(0, 4))
		self.etr_prev_ofic.bind("<Return>", lambda _e: self._actualizar_oficina_bien_seleccionado())
		ttk.Button(f_of_ed, text="Aplicar", width=8, command=self._actualizar_oficina_bien_seleccionado).grid(row=0, column=1)

		ttk.Separator(card, orient="horizontal").pack(fill="x", pady=(4, 8))

		# C. Impresora siempre visible
		f_imp = tk.Frame(card, bg="#ffffff")
		f_imp.pack(fill="x", pady=(0, 10))
		f_imp.columnconfigure(1, weight=1)
		tk.Label(f_imp, text="Impresora:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).grid(
			row=0, column=0, sticky="w", padx=(0, 6)
		)
		self.cbx_impresora_lote = ttk.Combobox(f_imp, textvariable=self.impresora_var, state="readonly", font=("Segoe UI", 8))
		self.cbx_impresora_lote.grid(row=0, column=1, sticky="ew", padx=(0, 4))
		self.cbx_impresora_lote.bind("<<ComboboxSelected>>", self._on_impresora_seleccionada)
		ttk.Button(f_imp, text="Actualizar", width=9, command=self._cargar_impresoras).grid(row=0, column=2)

		# D. Acciones de salida claras (ancladas al fondo de la estación derecha)
		f_out = tk.Frame(card, bg="#ffffff")
		f_out.pack(side="bottom", fill="x", pady=(4, 0))
		f_out.columnconfigure(0, weight=1)
		f_out.columnconfigure(1, weight=1)

		ttk.Button(
			f_out,
			text="Imprimir esta etiqueta",
			command=self.imprimir_seleccionado_lote,
		).grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 6))

		ttk.Button(
			f_out,
			text="Exportar lote PDF",
			command=self.generar_pdf_lote,
		).grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=(0, 6))

		self.btn_imprimir_cola = tk.Button(
			f_out,
			text="Imprimir Cola (0)",
			bg=BRAND_SLATE_BTN,
			activebackground=BRAND_SLATE_BTN_HOVER,
			fg="#ffffff",
			activeforeground="#ffffff",
			font=("Segoe UI", 9, "bold"),
			relief="flat",
			bd=0,
			pady=8,
			cursor="hand2",
			command=self.imprimir_lote,
		)
		self.btn_imprimir_cola.grid(row=1, column=0, columnspan=2, sticky="ew")

	def _cambiar_modo(self, modo: str):
		self._cerrar_popup_oficinas()
		self._modo_activo = modo
		for k, frame in self._modo_frames.items():
			if k == modo:
				frame.pack(fill="x")
			else:
				frame.pack_forget()
		for k, btn in self._modo_botones.items():
			if k == modo:
				btn.configure(
					bg=BRAND_RED_SOFT,
					fg=BRAND_RED_DARK,
					activebackground=BRAND_RED_SOFT,
					activeforeground=BRAND_RED_DARK,
					highlightbackground=BRAND_RED,
					highlightthickness=1,
				)
			else:
				btn.configure(
					bg="#f1f5f9",
					fg="#475569",
					activebackground="#e2e8f0",
					activeforeground="#0f172a",
					highlightbackground="#cbd5e1",
					highlightthickness=1,
				)
		if modo == "escaneo" and hasattr(self, "etr_lote_add"):
			self.after(20, lambda: self.etr_lote_add.focus_set())
		elif modo == "oficina" and hasattr(self, "etr_cod_oficina"):
			self.after(20, lambda: self.etr_cod_oficina.focus_set())

	# -------------------------------------------------------------------------
	# BUSCADOR PREDICTIVO DE OFICINAS
	# -------------------------------------------------------------------------
	def _cargar_oficinas_combobox(self):
		try:
			self.lote_oficinas_data = obtener_oficinas()
		except Exception as e:
			print(f"Error cargando oficinas para lote: {e}")

	def _vincular_busqueda_predictiva_oficina(self, entry_widget):
		entry_widget.bind("<KeyRelease>", lambda e, w=entry_widget: self._on_keyrelease_oficina(e, w))
		entry_widget.bind("<Down>", lambda _e, w=entry_widget: self._navegar_popup_oficina(1, w))
		entry_widget.bind("<Up>", lambda _e, w=entry_widget: self._navegar_popup_oficina(-1, w))
		entry_widget.bind("<Return>", lambda _e, w=entry_widget: self._confirmar_oficina_predictiva(w))
		entry_widget.bind("<Escape>", lambda _e: self._cerrar_popup_oficinas())
		entry_widget.bind("<FocusOut>", lambda _e: self.after(160, self._verificar_foco_popup_oficinas))

	def _formatear_item_oficina_predictiva(self, fila):
		acta, local, area, oficina, _dni, full_name = fila
		partes_ubi = [p for p in (local, area) if p]
		contexto = " / ".join(partes_ubi)
		extras = []
		if contexto:
			extras.append(contexto)
		if full_name:
			extras.append(full_name)
		sufijo = f"  —  {' | '.join(extras)}" if extras else ""
		return f"[{acta}] {oficina}{sufijo}"

	def _on_keyrelease_oficina(self, event, entry_widget):
		if event.keysym in ("Up", "Down", "Return", "Escape", "Tab", "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"):
			return
		termino = entry_widget.get().strip()
		if not termino:
			self._oficina_seleccionada_data = None
			self.lote_cod_oficina.set("")
			self._cerrar_popup_oficinas()
			return
		resultados = buscar_oficinas_predictivo(termino, limite=35)
		if not resultados:
			self._cerrar_popup_oficinas()
			return
		self._mostrar_popup_oficinas(entry_widget, resultados, termino)

	def _desplegar_todas_oficinas(self, entry_widget=None):
		target = entry_widget or self.etr_lote_oficinas
		termino = target.get().strip()
		resultados = buscar_oficinas_predictivo(termino, limite=45)
		if not resultados and termino:
			resultados = buscar_oficinas_predictivo("", limite=45)
		if not resultados:
			mb.showinfo(title="Oficinas", message="No se encontraron oficinas registradas.", parent=self)
			return
		target.focus_set()
		self._mostrar_popup_oficinas(target, resultados, termino)

	def _mostrar_popup_oficinas(self, entry_widget, resultados, termino=""):
		self._resultados_oficinas_actuales = resultados
		self._entry_activo_oficina = entry_widget

		if self._popup_oficinas is None or not self._popup_oficinas.winfo_exists():
			popup = tk.Toplevel(self)
			popup.overrideredirect(True)
			popup.configure(bg="#cbd5e1")
			try:
				popup.attributes("-topmost", True)
			except Exception:
				pass

			cont = tk.Frame(popup, bg="#ffffff", bd=1, relief="solid")
			cont.pack(fill="both", expand=True)

			hdr = tk.Frame(cont, bg="#f8fafc", padx=8, pady=4)
			hdr.pack(fill="x")
			self._lbl_popup_info = tk.Label(hdr, text="", bg="#f8fafc", fg="#475569", font=("Segoe UI", 8, "bold"), anchor="w")
			self._lbl_popup_info.pack(side="left", fill="x", expand=True)

			list_frame = tk.Frame(cont, bg="#ffffff")
			list_frame.pack(fill="both", expand=True)

			sb = ttk.Scrollbar(list_frame, orient="vertical")
			lb = tk.Listbox(
				list_frame,
				activestyle="none",
				bg="#ffffff",
				fg="#0f172a",
				selectbackground=BRAND_RED_SELECT,
				selectforeground="#0f172a",
				highlightthickness=0,
				bd=0,
				font=("Segoe UI", 9),
				yscrollcommand=sb.set,
				exportselection=False,
			)
			sb.config(command=lb.yview)
			lb.pack(side="left", fill="both", expand=True)
			sb.pack(side="right", fill="y")

			lb.bind("<ButtonRelease-1>", self._seleccionar_item_popup_oficina)
			lb.bind("<Return>", self._seleccionar_item_popup_oficina)
			lb.bind("<Escape>", lambda _e: self._cerrar_popup_oficinas())
			lb.bind("<Motion>", self._on_hover_popup_oficina)

			self._popup_oficinas = popup
			self._listbox_oficinas = lb

		lb = self._listbox_oficinas
		lb.delete(0, tk.END)
		for fila in resultados:
			lb.insert(tk.END, self._formatear_item_oficina_predictiva(fila))

		if resultados:
			lb.selection_clear(0, tk.END)
			lb.selection_set(0)
			lb.activate(0)

		total = len(resultados)
		sufijo_busq = f" para '{termino}'" if termino else ""
		self._lbl_popup_info.config(text=f"{total} {'oficina' if total == 1 else 'oficinas'}{sufijo_busq}  •  Enter o clic")
		lb.config(height=min(10, max(1, total)))
		self._posicionar_popup_oficinas(entry_widget)

	def _posicionar_popup_oficinas(self, entry_widget):
		if self._popup_oficinas is None or not self._popup_oficinas.winfo_exists():
			return
		self.update_idletasks()
		x = entry_widget.winfo_rootx()
		y = entry_widget.winfo_rooty() + entry_widget.winfo_height() + 2
		ancho = max(entry_widget.winfo_width() + 28, 460)
		alto = min(280, max(54, len(self._resultados_oficinas_actuales) * 23 + 32))
		sw = self.winfo_screenwidth()
		if x + ancho > sw - 10:
			x = max(10, sw - ancho - 10)
		self._popup_oficinas.geometry(f"{ancho}x{alto}+{x}+{y}")
		self._popup_oficinas.lift()

	def _on_hover_popup_oficina(self, event):
		if self._listbox_oficinas is None:
			return
		idx = self._listbox_oficinas.nearest(event.y)
		if 0 <= idx < self._listbox_oficinas.size():
			self._listbox_oficinas.selection_clear(0, tk.END)
			self._listbox_oficinas.selection_set(idx)
			self._listbox_oficinas.activate(idx)

	def _navegar_popup_oficina(self, delta, entry_widget):
		if self._popup_oficinas is None or not self._popup_oficinas.winfo_exists():
			resultados = buscar_oficinas_predictivo(entry_widget.get().strip(), limite=35)
			if resultados:
				self._mostrar_popup_oficinas(entry_widget, resultados, entry_widget.get().strip())
			return "break"
		lb = self._listbox_oficinas
		total = lb.size()
		if total == 0:
			return "break"
		sel = lb.curselection()
		idx = sel[0] if sel else -1
		nuevo = (idx + delta) % total
		lb.selection_clear(0, tk.END)
		lb.selection_set(nuevo)
		lb.activate(nuevo)
		lb.see(nuevo)
		return "break"

	def _seleccionar_item_popup_oficina(self, _event=None):
		if self._listbox_oficinas is None or not self._resultados_oficinas_actuales:
			return "break"
		sel = self._listbox_oficinas.curselection()
		idx = sel[0] if sel else 0
		if 0 <= idx < len(self._resultados_oficinas_actuales):
			self._aplicar_oficina_seleccionada(self._resultados_oficinas_actuales[idx])
		return "break"

	def _confirmar_oficina_predictiva(self, entry_widget=None):
		target = entry_widget or self.etr_lote_oficinas
		if self._popup_oficinas is not None and self._popup_oficinas.winfo_exists() and self._resultados_oficinas_actuales:
			return self._seleccionar_item_popup_oficina()
		termino = target.get().strip()
		if not termino:
			return "break"
		resultados = buscar_oficinas_predictivo(termino, limite=35)
		if not resultados:
			mb.showinfo(title="Búsqueda de Oficina", message=f"No se encontró ninguna oficina para '{termino}'.", parent=self)
			return "break"
		if len(resultados) == 1:
			self._aplicar_oficina_seleccionada(resultados[0])
		else:
			self._mostrar_popup_oficinas(target, resultados, termino)
		return "break"

	def _aplicar_oficina_seleccionada(self, fila_personal):
		acta, local, area, oficina, _dni, _full_name = fila_personal
		self._cerrar_popup_oficinas()
		acta_str = str(acta or "").strip()
		self._oficina_seleccionada_data = {
			"acta": acta_str,
			"local": local or "",
			"area": area or "",
			"oficina": oficina or "",
		}
		self.lote_cod_oficina.set(acta_str)
		self.lote_oficina_sel.set(f"[{acta_str}] {oficina or ''}")
		self.cargar_bienes_lote()

	def _verificar_foco_popup_oficinas(self):
		if self._popup_oficinas is None or not self._popup_oficinas.winfo_exists():
			return
		try:
			foco = self.focus_get()
			if foco in (self.etr_lote_oficinas, self._listbox_oficinas, self.btn_desplegar_ofi):
				return
		except Exception:
			pass
		self._cerrar_popup_oficinas()

	def _cerrar_popup_oficinas(self, _event=None):
		if self._popup_oficinas is not None:
			try:
				if self._popup_oficinas.winfo_exists():
					self._popup_oficinas.destroy()
			except Exception:
				pass
		self._popup_oficinas = None
		self._listbox_oficinas = None
		self._lbl_popup_info = None
		self._resultados_oficinas_actuales = []

	def _on_cod_oficina_keyrelease(self, _event=None):
		cod = self.lote_cod_oficina.get().strip()
		if not cod:
			self._oficina_seleccionada_data = None
			return
		ofi = buscar_oficina_por_codigo(cod, self.lote_oficinas_data)
		if ofi:
			self._oficina_seleccionada_data = ofi
			self.lote_oficina_sel.set(f"[{ofi['acta']}] {ofi['oficina']}")
		else:
			self._oficina_seleccionada_data = None

	def _on_lote_ofic_personalizada_change(self, _event=None):
		nuevo_texto = self.lote_ofic_personalizada.get().strip()
		if not self.lote_items:
			return
		for item in self.lote_items:
			if nuevo_texto:
				item["oficina_etiqueta"] = nuevo_texto
			else:
				loc = item.get("local", "")
				are = item.get("area", "")
				ofi = item.get("oficina", "") or item.get("oficina_actual", "") or item.get("oficina_anterior", "")
				item["oficina_etiqueta"] = formatear_texto_ubicacion(loc, are, ofi)
		self._refrescar_tabla_lote()
		if self.tree_lote.selection():
			self.previsualizar_seleccionado_lote()

	def _resolver_acta_actual(self):
		cod_directo = self.lote_cod_oficina.get().strip()
		if cod_directo:
			ofi = buscar_oficina_por_codigo(cod_directo, self.lote_oficinas_data)
			return ofi["acta"] if ofi else cod_directo
		if self._oficina_seleccionada_data and self._oficina_seleccionada_data.get("acta"):
			return str(self._oficina_seleccionada_data["acta"]).strip()
		sel_txt = self.lote_oficina_sel.get().strip()
		if sel_txt.startswith("[") and "]" in sel_txt:
			return sel_txt[1:sel_txt.index("]")].strip()
		if sel_txt:
			coinc = buscar_oficinas_predictivo(sel_txt, limite=1)
			if coinc:
				return str(coinc[0][0] or "").strip()
		return None

	def _on_estado_filtro_select(self, _event=None):
		if "nueva lista" in self.lote_filtro_sel.get().lower():
			self.nueva_lista_lote()
			self._cambiar_modo("escaneo")

	# -------------------------------------------------------------------------
	# CARGA DE BIENES (POR OFICINA / ESCANEO / MASIVO)
	# -------------------------------------------------------------------------
	def cargar_bienes_lote(self):
		if self._popup_oficinas is not None and self._popup_oficinas.winfo_exists() and self._resultados_oficinas_actuales:
			self._seleccionar_item_popup_oficina()
			return
		self._cerrar_popup_oficinas()

		filtro_txt = self.lote_filtro_sel.get()
		if "nueva lista" in filtro_txt.lower():
			self.nueva_lista_lote()
			self._cambiar_modo("escaneo")
			return

		acta = self._resolver_acta_actual()
		if not acta:
			termino = self.lote_oficina_sel.get().strip()
			if termino:
				coinc = buscar_oficinas_predictivo(termino, limite=35)
				if len(coinc) > 1:
					self._mostrar_popup_oficinas(self.etr_lote_oficinas, coinc, termino)
					return
			mb.showwarning(title="Atención", message="Ingrese un N° de Ficha válido o seleccione una oficina.", parent=self)
			return

		if "Ubicados" in filtro_txt:
			filtro = "ubicados"
		elif "Faltantes" in filtro_txt:
			filtro = "faltantes"
		elif "Primera" in filtro_txt:
			filtro = "primera_ubicacion"
		else:
			filtro = "todos"

		bienes = filtrar_bienes_oficina(acta, filtro) or []
		if not bienes:
			mb.showinfo(title="Sin registros", message=f"No se encontraron bienes con '{filtro_txt}' para la ficha [{acta}].", parent=self)
			self.nueva_lista_lote()
			return

		ofic_pers = self.lote_ofic_personalizada.get().strip()
		if ofic_pers:
			for b in bienes:
				b["oficina_etiqueta"] = ofic_pers

		self.lote_items = bienes
		self._refrescar_tabla_lote(seleccionar_primero=True)

	def _cargar_combos_primera_ubicacion(self):
		try:
			self.masivo_estructura = obtener_estructura_primera_ubicacion() or {}
			self.cbx_masivo_local["values"] = ["(Todos los Locales)"] + self.masivo_estructura.get("locales", [])
			self.cbx_masivo_area["values"] = ["(Todas las Áreas)"] + self.masivo_estructura.get("areas", [])
			self.cbx_masivo_oficina["values"] = ["(Todas las Oficinas)"] + self.masivo_estructura.get("oficinas", [])
		except Exception as e:
			print(f"[GUI_PRINT][WARN] Error cargando estructura primera ubicación: {e}")

	def _al_cambiar_local_masivo(self, _event=None):
		try:
			loc = self.masivo_local_sel.get().strip()
			if not loc or loc.startswith("(Todos"):
				self.cbx_masivo_area["values"] = ["(Todas las Áreas)"] + self.masivo_estructura.get("areas", [])
				self.cbx_masivo_oficina["values"] = ["(Todas las Oficinas)"] + self.masivo_estructura.get("oficinas", [])
				return
			conn = iniciar_conexion_sqlite()
			if not conn:
				return
			cur = conn.cursor()
			cur.execute("""
				SELECT DISTINCT COALESCE(pa.area, ''), COALESCE(pa.oficina, '')
				FROM bienes b
				LEFT JOIN personal pa ON CAST(b.ActaAnt AS TEXT) = CAST(pa.Acta AS TEXT)
				WHERE LOWER(TRIM(COALESCE(pa.local, ''))) = ?
				ORDER BY pa.area ASC, pa.oficina ASC
			""", (loc.lower(),))
			filas = cur.fetchall()
			conn.close()
			areas = sorted({str(f[0]).strip() for f in filas if f[0]})
			oficinas = sorted({str(f[1]).strip() for f in filas if f[1]})
			self.cbx_masivo_area["values"] = ["(Todas las Áreas)"] + areas
			self.cbx_masivo_oficina["values"] = ["(Todas las Oficinas)"] + oficinas
			self.masivo_area_sel.set("(Todas las Áreas)")
			self.masivo_oficina_sel.set("(Todas las Oficinas)")
		except Exception as e:
			print(f"[GUI_PRINT][WARN] Error filtrando local masivo: {e}")

	def _al_cambiar_area_masivo(self, _event=None):
		try:
			loc = self.masivo_local_sel.get().strip()
			are = self.masivo_area_sel.get().strip()
			if not are or are.startswith("(Todas"):
				return
			conn = iniciar_conexion_sqlite()
			if not conn:
				return
			cur = conn.cursor()
			if loc and not loc.startswith("(Todos"):
				cur.execute("""
					SELECT DISTINCT COALESCE(pa.oficina, '')
					FROM bienes b
					LEFT JOIN personal pa ON CAST(b.ActaAnt AS TEXT) = CAST(pa.Acta AS TEXT)
					WHERE LOWER(TRIM(COALESCE(pa.local, ''))) = ? AND LOWER(TRIM(COALESCE(pa.area, ''))) = ?
					ORDER BY pa.oficina ASC
				""", (loc.lower(), are.lower()))
			else:
				cur.execute("""
					SELECT DISTINCT COALESCE(pa.oficina, '')
					FROM bienes b
					LEFT JOIN personal pa ON CAST(b.ActaAnt AS TEXT) = CAST(pa.Acta AS TEXT)
					WHERE LOWER(TRIM(COALESCE(pa.area, ''))) = ?
					ORDER BY pa.oficina ASC
				""", (are.lower(),))
			filas = cur.fetchall()
			conn.close()
			oficinas = sorted({str(f[0]).strip() for f in filas if f[0]})
			self.cbx_masivo_oficina["values"] = ["(Todas las Oficinas)"] + oficinas
			self.masivo_oficina_sel.set("(Todas las Oficinas)")
		except Exception as e:
			print(f"[GUI_PRINT][WARN] Error filtrando área masiva: {e}")

	def limpiar_filtros_masivo(self):
		self.masivo_local_sel.set("(Todos los Locales)")
		self.masivo_area_sel.set("(Todas las Áreas)")
		self.masivo_oficina_sel.set("(Todas las Oficinas)")
		self.masivo_deno_busq.set("")

	def cargar_bienes_masivo(self):
		bienes = obtener_bienes_primera_ubicacion(
			local=self.masivo_local_sel.get().strip(),
			area=self.masivo_area_sel.get().strip(),
			oficina=self.masivo_oficina_sel.get().strip(),
			denominacion=self.masivo_deno_busq.get().strip(),
			ordenar=True,
		) or []
		if not bienes:
			mb.showinfo(title="Sin registros", message="No se encontraron bienes con los filtros masivos seleccionados.", parent=self)
			self.nueva_lista_lote()
			return
		ofic_pers = self.lote_ofic_personalizada.get().strip()
		if ofic_pers:
			for b in bienes:
				b["oficina_etiqueta"] = ofic_pers
		self.lote_items = bienes
		self._refrescar_tabla_lote(seleccionar_primero=True)

	def cargar_todo_primera_ubicacion(self):
		self.limpiar_filtros_masivo()
		self.cargar_bienes_masivo()

	def cargar_todos_los_bienes_bd(self, filtro="todos"):
		bienes = obtener_todos_los_bienes_bd(filtro=filtro) or []
		self.lote_items = bienes
		self._refrescar_tabla_lote(seleccionar_primero=True)

	# -------------------------------------------------------------------------
	# COLA DE ETIQUETAS (RENDER, FILTRO INTERNO, ORDEN, ESCANEO)
	# -------------------------------------------------------------------------
	def _refrescar_tabla_lote(self, seleccionar_primero: bool = False):
		for item in self.tree_lote.get_children():
			self.tree_lote.delete(item)

		q = self.var_buscar_cola.get().strip().lower()
		self._visible_indices = []
		num_vis = 0
		for real_idx, b in enumerate(self.lote_items):
			cp = str(b.get("codpat", "") or b.get("CodPat", ""))
			ci = str(b.get("codint", "") or b.get("CodInt", ""))
			den = str(b.get("deno", "") or b.get("DenBien", ""))
			act = str(b.get("acta_ant", "") or b.get("ActaAnt", ""))
			est = str(b.get("estado_filtro", "") or b.get("estado_bien", ""))
			ofi = str(b.get("oficina_etiqueta", "") or b.get("oficina", ""))
			if q and q not in f"{cp} {ci} {den} {act} {est} {ofi}".lower():
				continue
			num_vis += 1
			self._visible_indices.append(real_idx)
			tag = "odd" if num_vis % 2 == 1 else "even"
			self.tree_lote.insert("", tk.END, iid=f"r_{real_idx}", tags=(tag,), values=(num_vis, cp, ci, den, act, est, ofi))

		tot = len(self.lote_items)
		vis = len(self._visible_indices)
		if q and vis != tot:
			self.lbl_total_lote.config(text=f"{vis:,} de {tot:,} etiquetas")
		else:
			self.lbl_total_lote.config(text=f"{tot:,} {'etiqueta' if tot == 1 else 'etiquetas'} en cola")
		if hasattr(self, "btn_imprimir_cola"):
			self.btn_imprimir_cola.config(text=f"Imprimir Cola ({tot:,})")

		if seleccionar_primero and self.tree_lote.get_children():
			first = self.tree_lote.get_children()[0]
			self.tree_lote.selection_set(first)
			self.tree_lote.focus(first)
			self.previsualizar_seleccionado_lote()
		elif not self.lote_items:
			self._limpiar_detalle_preview()

	def ordenar_lote_por_ubicacion_y_codigo(self):
		if not self.lote_items:
			return
		self.lote_items = ordenar_bienes_por_ubicacion_y_codigo(self.lote_items)
		self._refrescar_tabla_lote(seleccionar_primero=True)

	def _ordenar_tree_por_columna(self, col):
		if not self.lote_items:
			return
		if self._sort_col == col:
			self._sort_rev = not self._sort_rev
		else:
			self._sort_col = col
			self._sort_rev = False

		if col in ("codpat", "codint", "acta_ant"):
			self.lote_items.sort(key=lambda b: clave_codigo_natural(b.get(col, "")), reverse=self._sort_rev)
		elif col == "deno":
			self.lote_items.sort(key=lambda b: str(b.get("deno", "") or "").lower(), reverse=self._sort_rev)
		elif col == "oficina":
			self.lote_items.sort(key=lambda b: str(b.get("oficina_etiqueta", "") or "").lower(), reverse=self._sort_rev)
		elif col == "estado":
			self.lote_items.sort(key=lambda b: str(b.get("estado_filtro", "") or b.get("estado_bien", "")).lower(), reverse=self._sort_rev)
		self._refrescar_tabla_lote(seleccionar_primero=True)

	def on_enter_codigo_lote(self, _event=None):
		codigo = self.lote_codigo_agregar.get().strip()
		if not codigo:
			mb.showwarning(title="Atención", message="Ingrese o escanee un código patrimonial o interno.", parent=self)
			return
		if self._codigo_previsualizado == codigo and self._bien_pendiente_agregar is not None:
			bien_a_agregar = self._bien_pendiente_agregar
			self._bien_pendiente_agregar = None
			self._codigo_previsualizado = None
			if self._ejecutar_agregar_bien(bien_a_agregar):
				self.lote_codigo_agregar.set("")
			self.etr_lote_add.focus_set()
		else:
			self.previsualizar_codigo_entrada(codigo)

	def previsualizar_codigo_entrada(self, codigo):
		bien = buscar_bien_por_codigo(codigo)
		if not bien:
			mb.showerror(title="No encontrado", message=f"No se encontró ningún bien con el código '{codigo}'.", parent=self)
			self._bien_pendiente_agregar = None
			self._codigo_previsualizado = None
			return False

		ofic_activa = self.lote_ofic_personalizada.get().strip()
		if ofic_activa:
			bien["oficina_etiqueta"] = ofic_activa

		self._bien_pendiente_agregar = bien
		self._codigo_previsualizado = codigo
		self._poblar_estacion_bien(bien, prefijo_estado="Previsualizado — Enter para agregar")
		self.etr_lote_add.focus_set()
		return True

	def agregar_codigo_lote(self):
		codigo = self.lote_codigo_agregar.get().strip()
		if not codigo:
			mb.showwarning(title="Atención", message="Ingrese o escanee un código patrimonial o interno.", parent=self)
			return
		if self._codigo_previsualizado == codigo and self._bien_pendiente_agregar is not None:
			bien_a_agregar = self._bien_pendiente_agregar
		else:
			bien_a_agregar = buscar_bien_por_codigo(codigo)
			if not bien_a_agregar:
				mb.showerror(title="No encontrado", message=f"No se encontró ningún bien con el código '{codigo}'.", parent=self)
				return
			ofic_activa = self.lote_ofic_personalizada.get().strip()
			if ofic_activa:
				bien_a_agregar["oficina_etiqueta"] = ofic_activa

		self._bien_pendiente_agregar = None
		self._codigo_previsualizado = None
		if self._ejecutar_agregar_bien(bien_a_agregar):
			self.lote_codigo_agregar.set("")
		self.etr_lote_add.focus_set()

	def _ejecutar_agregar_bien(self, bien):
		ofic_detalle = self.prev_ofic_etiqueta.get().strip()
		ofic_global = self.lote_ofic_personalizada.get().strip()
		if ofic_detalle:
			bien["oficina_etiqueta"] = ofic_detalle
		elif ofic_global:
			bien["oficina_etiqueta"] = ofic_global

		cod_id = _resolver_codigo_impresion(bien)
		for item in self.lote_items:
			mismo_cp = bool(item.get("codpat") and bien.get("codpat") and item["codpat"] == bien.get("codpat") and str(bien.get("codpat")).upper() != "NO CATALOGADO")
			mismo_ci = bool(item.get("codint") and bien.get("codint") and str(item["codint"]) == str(bien.get("codint")))
			if mismo_cp or mismo_ci:
				if not mb.askyesno(title="Ya existe", message=f"El bien {cod_id} ya está en la cola.\n¿Desea agregarlo nuevamente?", parent=self):
					return False
				break

		impreso_ok = False
		if self.imprimir_al_agregar.get():
			try:
				build_label(
					1,
					cod_id,
					bien.get("inv") or bien.get("acta_ant") or "1",
					oficina_personalizada=bien.get("oficina_etiqueta"),
					bien_data=bien,
					impresora=self.impresora_var.get().strip(),
				)
				impreso_ok = True
			except Exception as e:
				mb.showerror(title="Error al imprimir", message=f"No se pudo imprimir automáticamente:\n{e}", parent=self)

		self.lote_items.append(bien)
		self._refrescar_tabla_lote()
		children = self.tree_lote.get_children()
		if children:
			last = children[-1]
			self.tree_lote.selection_set(last)
			self.tree_lote.see(last)
			self.previsualizar_seleccionado_lote()

		suf = " (Impresa)" if impreso_ok else ""
		self.lbl_prev_info.config(text=f"Agregado a la cola: [{cod_id}]{suf}")
		return True

	def agregar_bien_desde_popup(self, bien):
		self._bien_pendiente_agregar = None
		self._codigo_previsualizado = None
		self.lote_items.append(bien)
		self._refrescar_tabla_lote()
		children = self.tree_lote.get_children()
		if children:
			last = children[-1]
			self.tree_lote.selection_set(last)
			self.tree_lote.see(last)
			self.previsualizar_seleccionado_lote()

	def abrir_popup_individual(self, valor=None):
		v = valor if valor is not None else 1
		Window_individual_popup(
			self,
			valor=v,
			callback_agregar=self.agregar_bien_desde_popup,
			imprimir_al_agregar_var=self.imprimir_al_agregar,
			impresora_var=self.impresora_var,
		)

	# -------------------------------------------------------------------------
	# ESTACIÓN DERECHA: VISTA PREVIA, EDICIÓN, IMPRESIÓN Y PDF
	# -------------------------------------------------------------------------
	def _indice_real_seleccionado(self):
		sel = self.tree_lote.selection()
		if not sel:
			return None
		iid = sel[0]
		if iid.startswith("r_"):
			try:
				idx = int(iid[2:])
				if 0 <= idx < len(self.lote_items):
					return idx
			except ValueError:
				pass
		return None

	def _limpiar_detalle_preview(self):
		for var in (self.prev_codpat, self.prev_codint, self.prev_deno, self.prev_actaant, self.prev_ubic, self.prev_estado, self.prev_ofic_etiqueta):
			var.set("")
		self.lbl_lote_preview.config(image="", text="Seleccione un bien de la cola\no escanee un código para ver la etiqueta")
		self.lote_photo = None
		self.lbl_prev_info.config(text="Sin bien seleccionado")

	def _poblar_estacion_bien(self, item: dict, prefijo_estado: str = ""):
		codpat = item.get("codpat", "") or item.get("CodPat", "")
		codint = item.get("codint", "") or item.get("CodInt", "")
		deno = item.get("deno", "") or item.get("DenBien", "")
		acta_ant = item.get("acta_ant", "") or item.get("ActaAnt", "")
		inv_val = item.get("inv", "") or item.get("Inv", "")
		ofi_act = item.get("oficina_actual", "") or item.get("oficina", "")
		ofi_ant = item.get("oficina_anterior", "")
		estado = item.get("estado_filtro", "") or item.get("estado_bien", "") or ""
		ofic_etiq = item.get("oficina_etiqueta", "") or self.lote_ofic_personalizada.get().strip()

		self.prev_codpat.set(codpat)
		self.prev_codint.set(codint)
		self.prev_deno.set(deno)
		self.prev_actaant.set(acta_ant)
		ubi_txt = f"[{inv_val}] {ofi_act}" if (inv_val and ofi_act) else (inv_val or ofi_act or ofi_ant)
		self.prev_ubic.set(ubi_txt)
		self.prev_estado.set(estado)
		self.prev_ofic_etiqueta.set(ofic_etiq)

		etiq_info = prefijo_estado or f"[{codpat or codint}] {str(deno)[:34]}"
		self.lbl_prev_info.config(text=etiq_info)

		try:
			ofi_render = self.prev_ofic_etiqueta.get().strip() or ofic_etiq or self.lote_ofic_personalizada.get().strip()
			pdf_path = build_label_batch([item], valor=0, output_name="lote_preview_single.pdf", oficina_personalizada_global=ofi_render)
			if not pdf_path or not os.path.exists(pdf_path):
				return
			with fitz.open(pdf_path) as pdf_doc:
				if not pdf_doc.page_count:
					return
				pix = pdf_doc[0].get_pixmap(matrix=fitz.Matrix(2.2, 2.2), alpha=False)
			pil_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
			pil_img.thumbnail((328, 152))
			self.lote_photo = ImageTk.PhotoImage(pil_img)
			self.lbl_lote_preview.config(image=self.lote_photo, text="")
		except Exception as e:
			print(f"[GUI_PRINT][WARN] Error en vista previa de etiqueta: {e}")

	def _on_tree_lote_select(self, _event=None):
		if self.tree_lote.selection():
			self.previsualizar_seleccionado_lote()

	def previsualizar_seleccionado_lote(self):
		idx = self._indice_real_seleccionado()
		if idx is None:
			self._limpiar_detalle_preview()
			return
		item = self.lote_items[idx]
		cp = item.get("codpat", "") or item.get("codint", "")
		den = str(item.get("deno", "") or "")[:28]
		self._poblar_estacion_bien(item, prefijo_estado=f"Bien #{idx + 1} de {len(self.lote_items)}  •  [{cp}] {den}")

	def _actualizar_oficina_bien_seleccionado(self):
		nueva_ofi = self.prev_ofic_etiqueta.get().strip()
		idx = self._indice_real_seleccionado()
		if idx is not None:
			self.lote_items[idx]["oficina_etiqueta"] = nueva_ofi
			self._refrescar_tabla_lote()
			iid = f"r_{idx}"
			if self.tree_lote.exists(iid):
				self.tree_lote.selection_set(iid)
				self.previsualizar_seleccionado_lote()
		elif self._bien_pendiente_agregar is not None:
			self._bien_pendiente_agregar["oficina_etiqueta"] = nueva_ofi
			self._poblar_estacion_bien(self._bien_pendiente_agregar, prefijo_estado="Previsualizado (Oficina actualizada)")

	def imprimir_seleccionado_lote(self):
		idx = self._indice_real_seleccionado()
		if idx is not None:
			item = self.lote_items[idx]
		elif self._bien_pendiente_agregar is not None:
			item = self._bien_pendiente_agregar
		else:
			mb.showwarning(title="Atención", message="Seleccione un bien de la cola o previsualice un código antes de imprimir.", parent=self)
			return

		ofic_print = self.prev_ofic_etiqueta.get().strip() or item.get("oficina_etiqueta") or self.lote_ofic_personalizada.get().strip()
		imp_activa = self.impresora_var.get().strip()
		cod_print = _resolver_codigo_impresion(item)
		acta_print = item.get("inv") or item.get("acta_ant") or "1"
		try:
			build_label(
				1,
				cod_print,
				acta_print,
				oficina_personalizada=ofic_print,
				bien_data=item,
				impresora=imp_activa,
			)
			self.lbl_prev_info.config(text=f"Etiqueta enviada [{cod_print}] → {imp_activa or 'Predeterminada'}")
		except Exception as e:
			mb.showerror(title="Error de impresión", message=f"No se pudo imprimir la etiqueta:\n{e}", parent=self)

	def quitar_seleccionados_lote(self):
		sel = self.tree_lote.selection()
		if not sel:
			return
		indices = sorted(
			[int(iid[2:]) for iid in sel if iid.startswith("r_") and iid[2:].isdigit()],
			reverse=True,
		)
		for idx in indices:
			if 0 <= idx < len(self.lote_items):
				self.lote_items.pop(idx)
		self._refrescar_tabla_lote(seleccionar_primero=True)

	def nueva_lista_lote(self):
		self.lote_items = []
		self._bien_pendiente_agregar = None
		self._codigo_previsualizado = None
		self._refrescar_tabla_lote()

	def generar_pdf_lote(self):
		if not self.lote_items:
			mb.showwarning(title="Cola vacía", message="Cargue bienes de una oficina o escanee códigos antes de exportar.", parent=self)
			return

		ofic_global = self.lote_ofic_personalizada.get().strip()
		sugerido = f"Etiquetas_Lote_{len(self.lote_items)}_items.pdf"
		destino = filedialog.asksaveasfilename(
			title="Guardar PDF de etiquetas en lote",
			initialdir="labels/lotes",
			initialfile=sugerido,
			defaultextension=".pdf",
			filetypes=[("Archivos PDF", "*.pdf")],
			parent=self,
		)
		if not destino:
			return

		try:
			dir_padre = os.path.dirname(destino)
			nombre_archivo = os.path.basename(destino)
			if dir_padre:
				os.makedirs(dir_padre, exist_ok=True)
			pdf_path = build_label_batch(
				self.lote_items,
				valor=0,
				output_name=nombre_archivo,
				oficina_personalizada_global=ofic_global if ofic_global else None,
			)
			if not pdf_path or not os.path.exists(pdf_path):
				raise RuntimeError("No se generó el archivo PDF.")
			if os.path.abspath(pdf_path) != os.path.abspath(destino):
				shutil.copy2(pdf_path, destino)
				pdf_path = destino
			abrir_archivo_generado(
				pdf_path,
				parent=self,
				mensaje_exito=f"PDF con {len(self.lote_items)} etiquetas generado con éxito.",
			)
		except Exception as e:
			traceback.print_exc()
			mb.showerror(title="Error", message=f"No se pudo generar el PDF del lote:\n{e}", parent=self)

	def imprimir_lote(self):
		if not self.lote_items:
			mb.showwarning(title="Cola vacía", message="Cargue bienes o escanee códigos antes de imprimir el lote.", parent=self)
			return
		imp_activa = self.impresora_var.get().strip()
		if not mb.askyesno(
			title="Confirmar Impresión de Cola",
			message=f"Se enviarán {len(self.lote_items)} etiquetas a la impresora:\n'{imp_activa or 'Predeterminada'}'\n\n¿Desea continuar?",
			parent=self,
		):
			return

		ofic_global = self.lote_ofic_personalizada.get().strip()
		try:
			pdf_path = build_label_batch(
				self.lote_items,
				valor=1,
				oficina_personalizada_global=ofic_global if ofic_global else None,
				impresora=imp_activa,
			)
			if pdf_path:
				mb.showinfo(
					title="Impresión enviada",
					message=f"Se enviaron {len(self.lote_items)} etiquetas a '{imp_activa or 'Predeterminada'}'.",
					parent=self,
				)
		except Exception as e:
			traceback.print_exc()
			mb.showerror(title="Error de impresión", message=f"No se pudo enviar el lote a la impresora:\n{e}", parent=self)

	# -------------------------------------------------------------------------
	# IMPRESORA, DISEÑADOR Y DIÁLOGO DE ENTIDAD / LOGO
	# -------------------------------------------------------------------------
	def _cargar_impresoras(self):
		try:
			res = obtener_impresoras_sistema()
			if isinstance(res, tuple):
				impresoras, predeterminada = res
			else:
				impresoras, predeterminada = list(res or []), ""
			guardada = obtener_impresora_configurada(self.config_path)
			seleccion = guardada or predeterminada or (impresoras[0] if impresoras else "")
			self.impresora_var.set(seleccion)
			valores = impresoras if impresoras else ([seleccion] if seleccion else ["(Sin impresoras)"])
			if hasattr(self, "cbx_impresora_lote"):
				self.cbx_impresora_lote["values"] = valores
		except Exception as e:
			print(f"[GUI_PRINT][WARN] Error al cargar impresoras: {e}")

	def _on_impresora_seleccionada(self, _event=None):
		nom = self.impresora_var.get().strip()
		if nom and nom != "(Sin impresoras)":
			guardar_impresora_configurada(nom, self.config_path)
			self.lbl_prev_info.config(text=f"Impresora activa: {nom}")

	def load_config(self):
		if os.path.exists(self.config_path):
			self.config.read(self.config_path, encoding="utf-8")
			if "Settings" in self.config:
				self.img_label_path = self.config["Settings"].get("img_label_path", "")
				imp_cfg = self.config["Settings"].get("printer_name", "").strip()
				if imp_cfg:
					self.impresora_var.set(imp_cfg)

	def _cargar_datos_entidad(self):
		try:
			datos = datos_iniciales()
			if datos and len(datos) > 2:
				self.ent.set(str(datos[1] or ""))
				self.per.set(str(datos[2] or ""))
		except Exception:
			pass

	def abrir_ajustes_entidad(self):
		"""Diálogo limpio para editar Entidad, Periodo y visualizar el Logo de etiqueta."""
		dlg = tk.Toplevel(self)
		dlg.title("Ajustes de Entidad y Logo de Etiqueta")
		dlg.configure(bg="#f8fafc")
		dlg.resizable(False, False)
		dlg.transient(self)
		dlg.grab_set()

		cont = tk.Frame(dlg, bg="#f8fafc", padx=16, pady=14)
		cont.pack(fill="both", expand=True)

		card = tk.Frame(cont, bg="#ffffff", bd=1, relief="solid", padx=14, pady=12)
		card.pack(fill="both", expand=True)
		card.columnconfigure(1, weight=1)

		tk.Label(card, text="Entidad:", bg="#ffffff", fg="#334155", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=6)
		ttk.Entry(card, textvariable=self.ent, width=36).grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=6)

		tk.Label(card, text="Periodo:", bg="#ffffff", fg="#334155", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=6)
		ttk.Combobox(
			card, textvariable=self.per, values=[2020, 2021, 2022, 2023, 2024, 2025, 2026, 2027], state="readonly", width=34
		).grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=6)

		tk.Label(card, text="Logo actual:", bg="#ffffff", fg="#334155", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="nw", pady=6)
		box_logo = tk.Frame(card, bg="#f8fafc", highlightbackground="#cbd5e1", highlightthickness=1, width=200, height=110)
		box_logo.pack_propagate(False)
		box_logo.grid(row=2, column=1, sticky="w", padx=(8, 0), pady=6)
		lbl_logo = tk.Label(box_logo, bg="#f8fafc", fg="#94a3b8", text="Sin logo configurado", font=("Segoe UI", 8))
		lbl_logo.pack(fill="both", expand=True)

		if self.img_label_path and os.path.exists(self.img_label_path):
			try:
				im = Image.open(self.img_label_path)
				im.thumbnail((180, 96))
				dlg._logo_tk = ImageTk.PhotoImage(im)
				lbl_logo.config(image=dlg._logo_tk, text="")
			except Exception:
				pass

		btns = tk.Frame(cont, bg="#f8fafc")
		btns.pack(fill="x", pady=(10, 0))
		ttk.Button(btns, text="Diseñar etiqueta...", command=lambda: (dlg.destroy(), self.abrir_disenador_etiqueta())).pack(side="left")
		ttk.Button(btns, text="Cerrar", command=dlg.destroy).pack(side="right", padx=(6, 0))
		ttk.Button(btns, text="Guardar", style="Primary.TButton", command=lambda: (self.actualizar(), dlg.destroy())).pack(side="right")

	def actualizar(self):
		try:
			actualizar_datos(1, [self.ent.get(), self.per.get()])
			nom_imp = self.impresora_var.get().strip()
			if nom_imp and nom_imp != "(Sin impresoras)":
				guardar_impresora_configurada(nom_imp, self.config_path)
			mb.showinfo(title="Acontar S.A.C.", message="Ajustes actualizados con éxito.", parent=self)
			if self.tree_lote.selection():
				self.previsualizar_seleccionado_lote()
		except Exception as e:
			mb.showerror(title="Error", message=f"Ocurrió un error al guardar ajustes:\n{e}", parent=self)

	def abrir_disenador_etiqueta(self):
		from gui.gui_label_designer import Window_label_designer
		Window_label_designer(self, on_save_callback=self._on_layout_actualizado)

	def _on_layout_actualizado(self):
		try:
			self._cargar_datos_entidad()
			nom_pers = self.lote_ofic_personalizada.get().strip()
			for b in self.lote_items:
				if not nom_pers:
					loc = b.get("local", "")
					are = b.get("area", "")
					ofi = b.get("oficina", "") or b.get("oficina_actual", "")
					b["oficina_etiqueta"] = formatear_texto_ubicacion(loc, are, ofi)
			self._refrescar_tabla_lote()
			if self.tree_lote.selection():
				self.previsualizar_seleccionado_lote()
			elif self._bien_pendiente_agregar is not None:
				codigo = self.lote_codigo_agregar.get().strip()
				if codigo:
					self.previsualizar_codigo_entrada(codigo)
		except Exception as e:
			print(f"[GUI_PRINT][WARN] Error al refrescar tras actualizar diseño: {e}")


# =============================================================================
# VENTANA EMERGENTE (POPUP): BÚSQUEDA INDIVIDUAL Y AGREGAR A LA LISTA
# =============================================================================
class Window_individual_popup(tk.Toplevel):
	"""Ventana emergente para consultar bien en detalle y agregarlo a la lista de impresión."""
	def __init__(self, parent, valor=1, codigo_inicial=None, callback_agregar=None, imprimir_al_agregar_var=None, impresora_var=None):
		super().__init__(parent)
		self.parent = parent
		self.valor = valor or 1
		self.callback_agregar = callback_agregar
		self.imprimir_al_agregar_var = imprimir_al_agregar_var
		self.impresora_var = impresora_var if impresora_var is not None else tk.StringVar(value=obtener_impresora_configurada())
		self.title("Búsqueda Detallada — Agregar Bien a la Lista")
		self.geometry("860x550")
		self.minsize(780, 480)
		self.configure(bg="#f8fafc")
		self.transient(parent)
		self.grab_set()

		self._cargar_icono()
		self._centrar_ventana(860, 550)

		self.acta = tk.StringVar()
		self.codi = tk.StringVar()
		self.deno = tk.StringVar()
		self.codI = tk.StringVar()
		self.inve = tk.StringVar()
		self.codP = tk.StringVar()
		self.ubic = tk.StringVar()
		self.ofic = tk.StringVar()
		self.loca = tk.StringVar()
		self.area = tk.StringVar()
		self._oficina_raw = ""
		self._local_raw = ""
		self._area_raw = ""
		self.imprimir_aqui = tk.BooleanVar(value=imprimir_al_agregar_var.get() if imprimir_al_agregar_var else False)
		self._codigo_consultado = None

		self._crear_widgets()

		if codigo_inicial:
			self.codi.set(codigo_inicial)
			if self.valor == 1:
				self.buscar()
			elif self.valor == 2:
				self.buscar_sobrante()

		# Iniciar foco directamente en el botón Agregar
		self.btnAgregar.focus_set()
		self.after(50, lambda: self.btnAgregar.focus_set())

	# -------------------------------------------------------------------------
	def _cargar_icono(self):
		try:
			from utils.helpers import resource_path
			self.iconbitmap(resource_path("img/favicon.ico"))
		except Exception:
			pass

	def _centrar_ventana(self, w, h):
		self.update_idletasks()
		sw = self.winfo_screenwidth()
		sh = self.winfo_screenheight()
		x = (sw - w) // 2
		y = (sh - h) // 2
		self.geometry(f"{w}x{h}+{x}+{y}")

	def _crear_widgets(self):
		contenedor = tk.Frame(self, bg="#f8fafc")
		contenedor.pack(fill="both", expand=True, padx=10, pady=10)

		# Marco Izquierdo: Formulario
		frame_form = tk.Frame(contenedor, bg="#ffffff", bd=1, relief="solid", padx=10, pady=10)
		frame_form.pack(side="left", fill="both", expand=True, padx=(0, 8))

		# Marco Derecho: Vista Previa
		frame_der = tk.Frame(contenedor, bg="#ffffff", bd=1, relief="solid", padx=8, pady=8)
		frame_der.pack(side="right", fill="y")

		# Caja de imagen preview
		frame_popup_img = tk.Frame(frame_der, bg="#f1f5f9", bd=1, relief="solid", width=320, height=160)
		frame_popup_img.pack_propagate(False)
		frame_popup_img.pack(fill="none", expand=False, pady=4)

		self.lbl_preview = tk.Label(
			frame_popup_img,
			text="Vista previa de la etiqueta\n\n(50mm x 25mm)",
			bg="#f1f5f9",
			fg="#94a3b8",
			font=("Segoe UI", 9)
		)
		self.lbl_preview.pack(fill="both", expand=True)

		if self.valor == 1:
			# Labels
			ttk.Label(frame_form, text="Código Pat/Int:").grid(column=0, row=0, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Ficha:").grid(column=0, row=1, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Denominación:").grid(column=0, row=2, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Código Interno:").grid(column=0, row=3, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Código Patrimonial:").grid(column=0, row=4, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Ubicación actual:").grid(column=0, row=5, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Ubicación anterior:").grid(column=0, row=6, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Oficina etiqueta:").grid(column=0, row=7, padx=4, pady=4, sticky=EW)

			# Entrys
			self.etrCod = ttk.Entry(frame_form, textvariable=self.codi, width=18)
			self.etrCod.grid(column=1, row=0, padx=4, pady=4, sticky=EW)
			self.etrCod.bind("<Return>", lambda _e: self.buscar())

			self.etrAct = ttk.Entry(frame_form, textvariable=self.acta)
			self.etrAct.grid(column=1, row=1, padx=4, pady=4, sticky=EW)
			self.acta.trace_add("write", self._acta_cambiada)

			ttk.Button(frame_form, text="🔍 Buscar",       command=self.buscar).grid(      column=2, row=0, padx=4, pady=4, sticky="nsew")
			ttk.Button(frame_form, text="👁️ Previsualizar", command=self.preview_pdf).grid(column=2, row=1, padx=4, pady=4, sticky="nsew")

			ttk.Entry(frame_form, textvariable=self.deno).grid(column=1, row=2, columnspan=2, padx=4, pady=4, sticky=EW)
			ttk.Entry(frame_form, textvariable=self.codI).grid(column=1, row=3, columnspan=2, padx=4, pady=4, sticky=EW)
			ttk.Entry(frame_form, textvariable=self.codP).grid(column=1, row=4, columnspan=2, padx=4, pady=4, sticky=EW)
			ttk.Entry(frame_form, textvariable=self.inve).grid(column=1, row=5, columnspan=2, padx=4, pady=4, sticky=EW)
			ttk.Entry(frame_form, textvariable=self.ubic).grid(column=1, row=6, columnspan=2, padx=4, pady=4, sticky=EW)

			# OFICINA DIRECTAMENTE EDITABLE (Nombre personalizado)
			self.etrOfi = ttk.Entry(frame_form, textvariable=self.ofic)
			self.etrOfi.grid(column=1, row=7, columnspan=2, padx=4, pady=4, sticky=EW)
			self.etrOfi.bind("<Return>", lambda _e: self.preview_pdf())
			self.etrOfi.bind("<KeyRelease>", lambda _e: self.preview_pdf())

		elif self.valor == 2:
			ttk.Label(frame_form, text="Item:").grid(column=0, row=0, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Local:").grid(column=0, row=1, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Área:").grid(column=0, row=2, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Oficina etiqueta:").grid(column=0, row=3, padx=4, pady=4, sticky=EW)
			ttk.Label(frame_form, text="Denominación:").grid(column=0, row=4, padx=4, pady=4, sticky=EW)

			self.etrCod = ttk.Entry(frame_form, textvariable=self.codi, width=18)
			self.etrCod.grid(column=1, row=0, padx=4, pady=4, sticky=EW)
			self.etrCod.bind("<Return>", lambda _e: self.buscar_sobrante())

			ttk.Button(frame_form, text="🔍 Buscar", command=self.buscar_sobrante).grid(column=2, row=0, padx=4, pady=4, sticky="nsew")

			ttk.Entry(frame_form, textvariable=self.loca).grid(column=1, row=1, columnspan=2, padx=4, pady=4, sticky=EW)
			ttk.Entry(frame_form, textvariable=self.area).grid(column=1, row=2, columnspan=2, padx=4, pady=4, sticky=EW)
			self.etrOfi = ttk.Entry(frame_form, textvariable=self.ofic)
			self.etrOfi.grid(column=1, row=3, columnspan=2, padx=4, pady=4, sticky=EW)
			ttk.Entry(frame_form, textvariable=self.deno).grid(column=1, row=4, columnspan=2, padx=4, pady=4, sticky=EW)

		frame_form.columnconfigure(1, weight=1)

		# Marco de Botones de Acción inferior
		frame_acciones = tk.Frame(self, bg="#f1f5f9", bd=0)
		frame_acciones.pack(fill="x", side="bottom", padx=10, pady=(0, 10))

		# Separador visual
		sep = ttk.Separator(self, orient="horizontal")
		sep.pack(fill="x", side="bottom", padx=10, pady=(0, 2))

		chkImp = ttk.Checkbutton(
			frame_acciones, 
			text="🖨️ Imprimir al agregar", 
			variable=self.imprimir_aqui,
			command=self._sync_imprimir_var
		)
		chkImp.pack(side="left", padx=(10, 4), pady=8)

		ttk.Label(frame_acciones, text="Impresora:").pack(side="left", padx=(6, 2))
		impresoras_sys, _ = obtener_impresoras_sistema()
		cbx_imp_pop = ttk.Combobox(
			frame_acciones,
			textvariable=self.impresora_var,
			values=impresoras_sys or ([self.impresora_var.get()] if self.impresora_var.get() else []),
			state="readonly",
			width=22
		)
		cbx_imp_pop.pack(side="left", padx=2)
		cbx_imp_pop.bind("<<ComboboxSelected>>", lambda _e: guardar_impresora_configurada(self.impresora_var.get()))

		btnCerrar = ttk.Button(frame_acciones, text="Cerrar", command=self.destroy)
		btnCerrar.pack(side="right", padx=5, pady=8)

		self.btnAgregar = ttk.Button(frame_acciones, text="➕ Agregar a la Lista de Lote", command=self.agregar_a_lista, default="active")
		self.btnAgregar.pack(side="right", padx=5, pady=8)
		self.btnAgregar.bind("<Return>",   lambda _e: self.agregar_a_lista())
		self.btnAgregar.bind("<KP_Enter>", lambda _e: self.agregar_a_lista())

		self.btnImpYAdd = ttk.Button(frame_acciones, text="🖨️ Imprimir y Agregar", command=self.imprimir_y_agregar)
		self.btnImpYAdd.pack(side="right", padx=5, pady=8)
		self.btnImpYAdd.bind("<Return>",   lambda _e: self.imprimir_y_agregar())
		self.btnImpYAdd.bind("<KP_Enter>", lambda _e: self.imprimir_y_agregar())

		self.lbl_estado = ttk.Label(frame_acciones, text="", foreground="#16a34a", font=("Segoe UI", 9, "italic"))
		self.lbl_estado.pack(side="left", padx=10)

	def _sync_imprimir_var(self):
		if self.imprimir_al_agregar_var:
			self.imprimir_al_agregar_var.set(self.imprimir_aqui.get())

	def _acta_cambiada(self, *_args):
		acta = self.acta.get().strip()
		if acta:
			try:
				ubi = data_label_ubi(acta)
				if ubi and len(ubi) > 0 and len(ubi[0]) > 0:
					self._oficina_raw = str(ubi[0][0] or "").strip()
					self._local_raw = str(ubi[0][1] or "").strip() if len(ubi[0]) > 1 else ""
					self._area_raw = str(ubi[0][2] or "").strip() if len(ubi[0]) > 2 else ""
					texto = formatear_texto_ubicacion(
						self._local_raw,
						self._area_raw,
						self._oficina_raw
					)
					self.ofic.set(texto)
			except Exception as e:
				print(f"[GUI_PRINT][Popup._acta_cambiada] Error al consultar ubicación para acta {acta}: {e}")

	def buscar(self):
		codigo = self.codi.get().strip()
		if not codigo:
			mb.showerror(title="Atención", message="Ingrese un código a consultar.", parent=self)
			return False
		try:
			r = mostrar_datos_print(codigo)
			if not r:
				print(f"[GUI_PRINT][Popup.buscar] No se encontraron datos para el código '{codigo}'")
				mb.showerror(title="No encontrado", message="No se encontraron datos para el código ingresado.", parent=self)
				return False
			self.deno.set(r[0] or "")
			self.codI.set(r[1] or "")
			self.codP.set(r[2] or "")
			self.inve.set(r[3] or "")
			self.ubic.set(r[4] or "")
			self._codigo_consultado = codigo

			# Extraer acta de inventario o anterior si no se había escrito
			if not self.acta.get().strip():
				if r[3] and " - " in str(r[3]):
					self.acta.set(str(r[3]).split(" - ")[0].strip())
				elif r[4] and " - " in str(r[4]):
					self.acta.set(str(r[4]).split(" - ")[0].strip())
			else:
				self._acta_cambiada()

			self.preview_pdf()
			self.btnAgregar.focus_set()
			return True
		except Exception as e:
			print(f"[GUI_PRINT][ERROR en Popup.buscar] Código='{codigo}': {e}")
			traceback.print_exc()
			mb.showerror(title="Error", message=f"No se pudieron consultar los datos:\n{e}", parent=self)
			return False

	def buscar_sobrante(self):
		codigo = self.codi.get().strip()
		if not codigo:
			mb.showerror(title="Atención", message="Ingrese un código de bien sobrante.", parent=self)
			return False
		try:
			r = mostrar_datos_sobrante(codigo)
			if not r:
				print(f"[GUI_PRINT][Popup.buscar_sobrante] No se encontraron datos de sobrante para '{codigo}'")
				mb.showerror(title="Error", message="No se encontraron datos para el código de sobrante.", parent=self)
				return False
			self.loca.set(str(r[0]))
			self.area.set(str(r[1]))
			self.ofic.set(str(r[2]))
			self.deno.set(str(r[3]))
			pdf_path = build_label_sobrante(0, self.loca.get(), self.area.get(), self.ofic.get(), self.deno.get())
			self._mostrar_pdf(pdf_path)
			self.btnAgregar.focus_set()
			return True
		except Exception as e:
			print(f"[GUI_PRINT][ERROR en Popup.buscar_sobrante] Código='{codigo}': {e}")
			traceback.print_exc()
			mb.showerror(title="Error", message=f"No se pudo consultar el sobrante:\n{e}", parent=self)
			return False

	def preview_pdf(self):
		bien_tmp = {
			"codpat": self.codP.get().strip(),
			"codint": self.codI.get().strip(),
			"deno": self.deno.get().strip(),
		}
		codigo = _resolver_codigo_impresion(bien_tmp) or self.codi.get().strip()
		acta = self.acta.get().strip() or "1"
		if not codigo:
			return False
		try:
			pdf_path = build_label(0, codigo, acta, oficina_personalizada=self.ofic.get().strip(), bien_data=bien_tmp)
			self._mostrar_pdf(pdf_path)
			return True
		except Exception as e:
			print(f"[GUI_PRINT][ERROR en Popup.preview_pdf] Código='{codigo}': {e}")
			traceback.print_exc()
			return False

	def _mostrar_pdf(self, pdf_path):
		try:
			with fitz.open(pdf_path) as pdf_doc:
				if not pdf_doc.page_count:
					return
				pix = pdf_doc[0].get_pixmap(matrix=fitz.Matrix(2.2, 2.2), alpha=False)
			pil_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
			self.photo = ImageTk.PhotoImage(pil_img)
			self.lbl_preview.config(image=self.photo, text="")
		except Exception as e:
			print(f"[GUI_PRINT][ERROR mostrando PDF en popup] Ruta='{pdf_path}': {e}")
			traceback.print_exc()

	def agregar_a_lista(self):
		codpat = self.codP.get().strip() or self.codi.get().strip()
		codint = self.codI.get().strip() or self.codi.get().strip()
		deno   = self.deno.get().strip()

		if not codpat and not codint:
			mb.showwarning(title="Atención", message="Debe buscar o ingresar al menos un código válido antes de agregar.", parent=self)
			return

		ofic_val = self.ofic.get().strip()
		acta_val = self.acta.get().strip() or "1"

		bien_dict = {
			"codpat": codpat,
			"codint": codint,
			"deno": deno,
			"acta_ant": acta_val,
			"inv": self.inve.get().strip(),
			"oficina_actual": self.inve.get().strip(),
			"oficina_anterior": self.ubic.get().strip(),
			"local": self._local_raw,
			"area": self._area_raw,
			"oficina": self._oficina_raw or ofic_val,
			"estado_bien": "",
			"estado_filtro": "Manual",
			"oficina_etiqueta": ofic_val
		}

		# Imprimir si el checkbox está activo
		if self.imprimir_aqui.get():
			cod_print = _resolver_codigo_impresion(bien_dict)
			imp_activa = self.impresora_var.get().strip()
			print(f"[GUI_PRINT][Popup.agregar_a_lista] Imprimiendo etiqueta -> cod_print='{cod_print}', acta='{acta_val}', oficina='{ofic_val}', impresora='{imp_activa}'")
			try:
				build_label(1, cod_print, acta_val, oficina_personalizada=ofic_val, bien_data=bien_dict, impresora=imp_activa)
			except Exception as e:
				print(f"[GUI_PRINT][ERROR en Popup.agregar_a_lista] Error al imprimir '{cod_print}': {e}")
				traceback.print_exc()
				mb.showerror(title="Error al imprimir", message=f"No se pudo imprimir la etiqueta:\n{e}", parent=self)

		if self.callback_agregar:
			self.callback_agregar(bien_dict)

		self.lbl_estado.config(text=f"✅ Agregado a la lista: {codpat or codint}")

		# Limpiar código para el siguiente escaneo y mantener el foco en el botón agregar
		self.codi.set("")
		self.btnAgregar.focus_set()

	def imprimir_y_agregar(self):
		self.imprimir_aqui.set(True)
		self._sync_imprimir_var()
		self.agregar_a_lista()
