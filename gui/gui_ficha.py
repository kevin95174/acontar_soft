import os
import tkinter as tk
from datetime import date
from tkinter import ttk, filedialog
from tkinter import messagebox as mb
from reportes.ficha import (
	iniciar_reporte,
	generar_fichas_lote_carpeta,
	generar_fichas_lote_consolidado,
	cargar_layout_firmas,
	guardar_layout_firmas,
	calcular_posiciones_defecto_firmas,
	construir_items_firma,
	es_ambiente_custodia_ocp,
	extraer_desuso_ocp_de_texto,
	resolver_situacion_desuso_ocp,
)
from data.exp_excel import exportar_excel
from utils.export_utils import solicitar_ruta_guardado, abrir_archivo_generado, generar_nombre_estandar
from label.label_gen import (
	obtener_impresoras_sistema,
	obtener_impresora_configurada,
	guardar_impresora_configurada,
	_enviar_pdf_a_impresora,
)
from gui.gui_detalles import Window_detalles
from db.query import (
	ficha_levantamiento,
	analisis_ficha,
	listar_fichas_centro,
	mostrar_d_personal,
	inventariador,
	select_inventariador,
	select_equipo,
	obtener_inventariador_ficha,
	listar_usuarios_inventariadores,
	obtener_inventariadores_seleccionados,
	guardar_inventariadores_seleccionados,
	actualizar_dni_desde_ficha,
	buscar_nombre_por_dni,
	obtener_ultima_ficha_inventariada,
)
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

OPCION_TODOS = "(Todos)"

CONDICIONES_FICHA_UI = (
	"Todas las fichas",
	"Con bienes (>0)",
	"Con sobrantes (>0)",
	"Con bienes en desuso (>0)",
	"Custodia OCP",
	"Sin bienes (0)",
)

ORDEN_FICHAS_UI = (
	("N° de Ficha", "acta"),
	("Oficina (A-Z)", "oficina"),
	("Mayor cant. bienes", "bienes_desc"),
	("Responsable (A-Z)", "responsable"),
)

ORDEN_BIENES_UI = (
	("Orden de inventario", "item"),
	("Código Patrimonial", "cod_pat"),
	("Denominación (A-Z)", "denominacion"),
	("Estado", "estado"),
	("Situación", "situacion"),
)

ESTADOS_FILTRO_UI = (
	OPCION_TODOS,
	"BUENO",
	"REGULAR",
	"MALO",
	"NUEVO",
	"CHATARRA",
	"RAEE",
)

SITUACIONES_FILTRO_UI = (
	OPCION_TODOS,
	"USO",
	"DESUSO",
)

SALIDA_LOTE_UI = (
	"Un PDF por ficha (Carpeta)",
	"Un solo PDF consolidado",
)


class Window_Acta(tk.Toplevel):
	"""
	Centro de Generación de Fichas de Levantamiento de Información.
	Combina filtros en cascada, selección múltiple por lote, vista previa en vivo,
	edición de responsables/DNI, opciones de formato (B/N y Color #E30613),
	diseñador visual de Firmas y Logo, exportación a PDF/Excel e impresión individual o por lote.
	"""

	def __init__(self, root=None, acta=None, valor=None, user=None, team=None, dni=None):
		super().__init__(root)
		self.title("Centro de Generación de Fichas — AcontarSoft")
		self.configure(bg="#f8fafc")
		self.resizable(True, True)

		self.root = root
		self._acta_inicial = str(acta).strip() if acta is not None else ""
		if not self._acta_inicial:
			try:
				self._acta_inicial = obtener_ultima_ficha_inventariada() or ""
			except Exception:
				self._acta_inicial = ""
		self.valor = valor
		self.user = user
		self.team = team
		self.user_dni = dni

		self._fichas_base = []
		self._fichas_filtradas = []
		self._seleccion_lote = set()
		self._filas_ficha_raw = []
		self._filtro_job = None
		self._cargando_ficha_ui = False

		self._cargar_icono()
		self._centrar_ventana(1320, 780)
		self.minsize(1040, 620)
		self._configurar_estilos()

		self.variables()
		self.widgets()
		self._cargar_inventariador_inicial()
		self._cargar_impresoras()
		self._cargar_catalogo_fichas(seleccionar_acta=self._acta_inicial)

		self.lift()
		self.focus_set()

	# -------------------------------------------------------------------------
	# CONFIGURACIÓN DE VENTANA Y ESTILOS
	# -------------------------------------------------------------------------
	def _cargar_icono(self):
		try:
			self.iconbitmap(resource_path("img/favicon.ico"))
		except Exception:
			pass

	def _centrar_ventana(self, w, h):
		self.update_idletasks()
		sw = self.winfo_screenwidth()
		sh = self.winfo_screenheight()
		tw = min(w, max(1040, sw - 40))
		th = min(h, max(620, sh - 70))
		x = max(0, (sw - tw) // 2)
		y = max(0, (sh - th) // 2)
		self.geometry(f"{tw}x{th}+{x}+{y}")

	def _configurar_estilos(self):
		style = ttk.Style(self)
		style.configure(
			"Ficha.TLabelframe",
			background="#ffffff",
			relief="solid",
			borderwidth=1,
			bordercolor="#e2e8f0",
		)
		style.configure(
			"Ficha.TLabelframe.Label",
			background="#ffffff",
			foreground="#1e293b",
			font=("Segoe UI", 9, "bold"),
		)
		style.configure(
			"Ficha.Treeview",
			background="#ffffff",
			fieldbackground="#ffffff",
			foreground="#0f172a",
			font=("Segoe UI", 8),
			rowheight=23,
		)
		style.configure(
			"Ficha.Treeview.Heading",
			background="#f1f5f9",
			foreground="#334155",
			font=("Segoe UI", 8, "bold"),
			padding=(4, 5),
		)
		style.map(
			"Ficha.Treeview",
			background=[("selected", BRAND_RED_SELECT)],
			foreground=[("selected", "#0f172a")],
		)
		style.configure("FichaCheck.TCheckbutton", background="#ffffff", font=("Segoe UI", 8))
		aplicar_estilos_opcion4(self)

	# -------------------------------------------------------------------------
	# VARIABLES DEL FORMULARIO Y FILTROS
	# -------------------------------------------------------------------------
	def variables(self):
		layout_cfg = cargar_layout_firmas() or {}

		# Ficha activa y metadatos
		self.acta = tk.StringVar()
		self.ubic = tk.StringVar()
		self.usua = tk.StringVar()
		self.ndni = tk.StringVar()
		self.inve = tk.StringVar()
		self.idni = tk.StringVar()
		self.equi = tk.StringVar()
		self.fech = tk.StringVar(value=date.today().strftime("%d/%m/%Y"))
		self.crit = tk.StringVar(value="Denominación")
		self.camp = tk.StringVar()
		self.var_buscar_bien = tk.StringVar()

		# Filtros en cascada de fichas (Tab 1)
		self.var_f_local = tk.StringVar(value=OPCION_TODOS)
		self.var_f_area = tk.StringVar(value=OPCION_TODOS)
		self.var_f_oficina = tk.StringVar(value=OPCION_TODOS)
		self.var_f_resp = tk.StringVar(value=OPCION_TODOS)
		self.var_f_equipo = tk.StringVar(value=OPCION_TODOS)
		self.var_f_cond = tk.StringVar(value=CONDICIONES_FICHA_UI[0])
		self.var_f_orden = tk.StringVar(value=ORDEN_FICHAS_UI[0][0])
		self.var_f_texto = tk.StringVar(value="")

		# Opciones de formato y lote (Tab 2 — estilo Reporte Personalizado)
		self.var_titulo_pdf = tk.StringVar(value="FICHA DE LEVANTAMIENTO DE INFORMACIÓN")
		self.var_orden_bienes = tk.StringVar(value=ORDEN_BIENES_UI[0][0])
		self.var_filtro_estado = tk.StringVar(value=OPCION_TODOS)
		self.var_filtro_situacion = tk.StringVar(value=OPCION_TODOS)
		self.var_verificacion = tk.StringVar(value="Física")
		self.var_salida_lote = tk.StringVar(value=SALIDA_LOTE_UI[0])

		self.var_incluir_sobrantes = tk.BooleanVar(value=True)
		self.var_mostrar_logo = tk.BooleanVar(value=bool(layout_cfg.get("mostrar_logo", True)))
		self.var_incluir_datos_usu = tk.BooleanVar(value=bool(layout_cfg.get("incluir_datos_usuario", False)))
		self.var_incluir_consid = tk.BooleanVar(value=True)
		self.var_custodia_ocp = tk.BooleanVar(value=False)
		self.var_forzar_ocp_lote = tk.BooleanVar(value=False)
		self.var_teletrabajo = tk.BooleanVar(value=False)
		self.ba = tk.BooleanVar(value=False)

		# Impresora, modo PDF e inventariadores
		self.impresora_var = tk.StringVar(value="")
		self.var_modo_pdf = tk.StringVar(value="color")
		self.inventariadores_seleccionados = []

		# Contadores de la ficha activa
		self.nuev = tk.StringVar(value="0")
		self.buen = tk.StringVar(value="0")
		self.regu = tk.StringVar(value="0")
		self.malo = tk.StringVar(value="0")
		self.Best = tk.StringVar(value="0")
		self.test = tk.StringVar(value="0")
		self.euso = tk.StringVar(value="0")
		self.desu = tk.StringVar(value="0")
		self.Bsit = tk.StringVar(value="0")
		self.tsit = tk.StringVar(value="0")
		self.Tban = tk.StringVar(value="0")
		self.Tida = tk.StringVar(value="0")
		self.Tiea = tk.StringVar(value="0")
		self.Tfal = tk.StringVar(value="0")
		self.Tsob = tk.StringVar(value="0")
		self.Tinv = tk.StringVar(value="0")

	def _refrescar_vista_inventariadores(self):
		lista = self.inventariadores_seleccionados or []
		nombres = [str(x.get("nombre") or "").strip() for x in lista if str(x.get("nombre") or "").strip()]
		dnis = [str(x.get("dni") or "").strip() for x in lista if str(x.get("nombre") or "").strip()]
		equipos = [str(x.get("equipo") or "").strip() for x in lista if str(x.get("equipo") or "").strip()]

		if nombres:
			self.inve.set(" / ".join(nombres))
			self.idni.set(" / ".join(dnis))
			self.equi.set(equipos[0] if equipos else "")

		for btn in getattr(self, "_btns_sel_inv", []):
			try:
				btn.configure(text=f"Cambiar ({len(nombres)})")
			except Exception:
				pass

		if hasattr(self, "frame_chips_inv") and self.frame_chips_inv.winfo_exists():
			for child in self.frame_chips_inv.winfo_children():
				child.destroy()
			if not lista:
				tk.Label(
					self.frame_chips_inv,
					text="Sin inventariador asignado",
					bg="#ffffff",
					fg="#94a3b8",
					font=("Segoe UI", 8, "italic"),
				).pack(side="left")
			else:
				for item in lista[:3]:
					nom_c = str(item.get("nombre") or "").strip()
					dni_c = str(item.get("dni") or "").strip()
					eq_c = str(item.get("equipo") or "").strip()
					if not nom_c:
						continue
					# Nombre corto (primer nombre + primer apellido si es muy largo)
					partes_n = nom_c.split()
					nom_corto = " ".join(partes_n[:2]) if len(partes_n) > 2 else nom_c
					meta = dni_c or (f"Eq. {eq_c}" if eq_c else "")
					chip_txt = f"{nom_corto} · {meta}" if meta else nom_corto
					tk.Label(
						self.frame_chips_inv,
						text=chip_txt,
						bg=BRAND_RED_SOFT,
						fg=BRAND_RED_DARK,
						font=("Segoe UI", 8, "bold"),
						padx=7,
						pady=2,
						highlightbackground=BRAND_RED_BORDER,
						highlightthickness=1,
						bd=0,
					).pack(side="left", padx=(0, 5))
				if len(lista) > 3:
					tk.Label(
						self.frame_chips_inv,
						text=f"+{len(lista) - 3}",
						bg="#f1f5f9",
						fg="#475569",
						font=("Segoe UI", 8, "bold"),
						padx=6,
						pady=2,
					).pack(side="left")

	def _actualizar_badge_dni(self, *_args):
		"""Actualiza el indicador visual del DNI del responsable (✓ OK en teal o ! en ámbar)."""
		if not hasattr(self, "lbl_dni_status") or not self.lbl_dni_status.winfo_exists():
			return
		d = self.ndni.get().strip()
		if d.isdigit() and len(d) == 8:
			self.lbl_dni_status.configure(
				text="✓ OK",
				bg="#f0fdfa",
				fg="#0f766e",
				highlightbackground="#99f6e4",
			)
		elif not d:
			self.lbl_dni_status.configure(
				text="! Falta",
				bg="#fffbeb",
				fg="#b45309",
				highlightbackground="#fde68a",
			)
		else:
			self.lbl_dni_status.configure(
				text=f"! {len(d)} díg.",
				bg="#fffbeb",
				fg="#b45309",
				highlightbackground="#fde68a",
			)

	def _cargar_inventariador_inicial(self):
		try:
			seleccion = obtener_inventariadores_seleccionados(self._acta_inicial, default_count=2)
			if seleccion:
				self.inventariadores_seleccionados = seleccion
				self._refrescar_vista_inventariadores()
				return

			nom = str(self.user or "").strip()
			dni = str(self.user_dni or "").strip()
			eq = str(self.team or "").strip()
			if nom and (not dni or not eq):
				info = select_inventariador(nom)
				if info and len(info) >= 2:
					dni = dni or str(info[0] or "").strip()
					eq = eq or str(info[1] or "").strip()
			if not nom and self._acta_inicial:
				nom, dni, eq = obtener_inventariador_ficha(self._acta_inicial)
			if nom:
				self.inventariadores_seleccionados = [{"nombre": nom, "dni": dni, "equipo": eq}]
				self._refrescar_vista_inventariadores()
		except Exception as e:
			print(f"[GUI_FICHA][WARN] Error al precargar inventariador: {e}")

	# -------------------------------------------------------------------------
	# CONSTRUCCIÓN DE INTERFAZ (ESTILO REPORTE PERSONALIZADO + OPCIÓN 4)
	# -------------------------------------------------------------------------
	def widgets(self):
		cont = tk.Frame(self, bg="#f8fafc")
		cont.pack(fill="both", expand=True, padx=12, pady=8)
		self.contenedor = cont

		# 1. Cabecera limpia con KPI en vivo
		header = tk.Frame(cont, bg="#ffffff", bd=1, relief="solid", padx=12, pady=8)
		header.pack(fill="x", pady=(0, 6))

		f_tit = tk.Frame(header, bg="#ffffff")
		f_tit.pack(side="left", fill="x", expand=True)

		tk.Label(
			f_tit,
			text="Centro de Generación de Fichas de Levantamiento",
			font=("Segoe UI", 11, "bold"),
			bg="#ffffff",
			fg="#0f172a",
			anchor="w",
		).pack(fill="x")
		tk.Label(
			f_tit,
			text="Filtre oficinas, seleccione una o varias fichas y genere PDF en B/N o Color (#E30613), Excel o impresión directa.",
			font=("Segoe UI", 8),
			bg="#ffffff",
			fg="#64748b",
			anchor="w",
		).pack(fill="x")

		self.lbl_kpi = tk.Label(
			header,
			text="0 fichas  |  0 en lote",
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

		# 2. Barra inferior fija simplificada (Opción 1: Selector [Color | B/N] + 3 botones únicos)
		footer = tk.Frame(cont, bg="#f8fafc")
		footer.pack(side="bottom", fill="x", pady=(6, 0))

		frame_chip = tk.Frame(
			footer,
			bg=BRAND_RED_SOFT,
			highlightbackground=BRAND_RED_BORDER,
			highlightthickness=1,
			bd=0,
		)
		frame_chip.pack(side="left")
		self.lbl_total = tk.Label(
			frame_chip,
			text="0 bienes en ficha",
			bg=BRAND_RED_SOFT,
			fg=BRAND_RED_DARK,
			font=("Segoe UI", 8, "bold"),
			padx=9,
			pady=4,
		)
		self.lbl_total.pack()

		# Selector compacto en píldora: [ Color | B/N ]
		f_modo = tk.Frame(footer, bg="#ffffff", highlightbackground="#cbd5e1", highlightthickness=1, bd=0)
		f_modo.pack(side="left", padx=(8, 0))

		self.btn_modo_color = tk.Button(
			f_modo,
			text="Color",
			font=("Segoe UI", 8, "bold"),
			padx=10,
			pady=3,
			relief="flat",
			bd=0,
			cursor="hand2",
			command=lambda: self._cambiar_modo_pdf("color"),
		)
		self.btn_modo_color.pack(side="left")

		self.btn_modo_bn = tk.Button(
			f_modo,
			text="B/N",
			font=("Segoe UI", 8, "bold"),
			padx=10,
			pady=3,
			relief="flat",
			bd=0,
			cursor="hand2",
			command=lambda: self._cambiar_modo_pdf("bn"),
		)
		self.btn_modo_bn.pack(side="left")

		ttk.Button(
			footer,
			text="Firmas y Logo",
			command=self.abrir_disenador_firmas,
		).pack(side="left", padx=(8, 0))

		self.btn_opciones_pdf = ttk.Button(
			footer,
			text="Opciones PDF",
			command=self.abrir_opciones_pdf,
		)
		self.btn_opciones_pdf.pack(side="left", padx=(5, 0))

		ttk.Button(
			footer,
			text="Recargar",
			command=lambda: self._cargar_catalogo_fichas(seleccionar_acta=self.acta.get().strip()),
		).pack(side="left", padx=(5, 0))

		# 3 acciones únicas a la derecha: Excel | Imprimir | Botón Inteligente Generar PDF
		self.btn_generar_pdf_smart = tk.Button(
			footer,
			text="Generar PDF · Ficha",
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
			command=self._accion_generar_pdf_inteligente,
		)
		self.btn_generar_pdf_smart.pack(side="right", padx=(6, 0))

		self.btn_imprimir_smart = ttk.Button(
			footer,
			text="Imprimir",
			command=self.imprimir_ficha,
		)
		self.btn_imprimir_smart.pack(side="right", padx=(6, 0))

		ttk.Button(
			footer,
			text="Excel",
			command=self.exportar_ficha_excel,
		).pack(side="right", padx=(6, 0))

		self._actualizar_estilo_modo_pdf()

		# 3. Panel de 2 Pestañas: Ficha Individual (100% ancho) + Generación por Lote (con lista lateral)
		self._btns_sel_inv = []
		self._cbxs_impresora = []
		nb = ttk.Notebook(cont)
		nb.pack(fill="x", pady=(0, 6))
		self.nb = nb

		tab_clasica = tk.Frame(nb, bg="#f8fafc", padx=8, pady=6)
		nb.add(tab_clasica, text="  1. Ficha Individual  ")
		self._construir_tab_clasica(tab_clasica)

		tab_filtros = tk.Frame(nb, bg="#ffffff", padx=10, pady=8)
		nb.add(tab_filtros, text="  2. Generación por Lote  ")
		self._construir_tab_filtros(tab_filtros)

		# 4. Área de trabajo dividida: Izquierda (Lista de Fichas, visible en Tab 2) | Derecha (Vista Previa)
		paned = ttk.PanedWindow(cont, orient=tk.HORIZONTAL)
		paned.pack(fill="both", expand=True)
		self.paned = paned

		# ---- PANEL IZQUIERDO: Catálogo de Fichas Filtradas ----
		left_card = ttk.LabelFrame(
			paned,
			text=" Fichas Filtradas (clic en Sel o Espacio para lote) ",
			style="Ficha.TLabelframe",
			padding=6,
		)
		self.left_card = left_card
		paned.add(left_card, weight=42)

		f_left_tbl = tk.Frame(left_card, bg="#ffffff")
		f_left_tbl.pack(fill="both", expand=True)
		f_left_tbl.rowconfigure(0, weight=1)
		f_left_tbl.columnconfigure(0, weight=1)

		cols_f = ("sel", "acta", "oficina", "responsable", "bienes", "sobr", "ocp")
		self.tree_fichas = ttk.Treeview(
			f_left_tbl,
			columns=cols_f,
			show="headings",
			style="Ficha.Treeview",
			selectmode="browse",
		)
		self.tree_fichas.heading("sel", text="Sel")
		self.tree_fichas.heading("acta", text="Ficha")
		self.tree_fichas.heading("oficina", text="Oficina / Ambiente")
		self.tree_fichas.heading("responsable", text="Responsable")
		self.tree_fichas.heading("bienes", text="Bienes")
		self.tree_fichas.heading("sobr", text="Sobr.")
		self.tree_fichas.heading("ocp", text="OCP")

		self.tree_fichas.column("sel", width=34, stretch=False, anchor="center")
		self.tree_fichas.column("acta", width=58, stretch=False, anchor="center")
		self.tree_fichas.column("oficina", width=185, stretch=True, anchor="w")
		self.tree_fichas.column("responsable", width=140, stretch=True, anchor="w")
		self.tree_fichas.column("bienes", width=48, stretch=False, anchor="center")
		self.tree_fichas.column("sobr", width=42, stretch=False, anchor="center")
		self.tree_fichas.column("ocp", width=38, stretch=False, anchor="center")

		self.tree_fichas.tag_configure("odd", background="#ffffff")
		self.tree_fichas.tag_configure("even", background="#f8fafc")
		self.tree_fichas.tag_configure("checked", background=BRAND_RED_SOFT)

		sb_fv = ttk.Scrollbar(f_left_tbl, orient="vertical", command=self.tree_fichas.yview)
		sb_fh = ttk.Scrollbar(f_left_tbl, orient="horizontal", command=self.tree_fichas.xview)
		self.tree_fichas.configure(yscrollcommand=sb_fv.set, xscrollcommand=sb_fh.set)
		self.tree_fichas.grid(row=0, column=0, sticky="nsew")
		sb_fv.grid(row=0, column=1, sticky="ns")
		sb_fh.grid(row=1, column=0, sticky="ew")

		self.tree_fichas.bind("<<TreeviewSelect>>", self._al_seleccionar_ficha_lista)
		self.tree_fichas.bind("<Button-1>", self._al_click_tree_fichas)
		self.tree_fichas.bind("<space>", self._toggle_ficha_con_tecla)

		# ---- PANEL DERECHO: Vista Previa de Bienes y Estadísticas de la Ficha Activa ----
		self.right_card = ttk.LabelFrame(
			paned,
			text=" Vista Previa de Ficha Activa ",
			style="Ficha.TLabelframe",
			padding=6,
		)
		paned.add(self.right_card, weight=58)

		# Sub-barra de ubicación, custodia OCP y buscador interno de la ficha
		bar_prev = tk.Frame(self.right_card, bg="#ffffff")
		bar_prev.pack(fill="x", pady=(0, 5))

		self.lbl_ubic_activa = tk.Label(
			bar_prev,
			text="Seleccione una ficha de la lista izquierda",
			font=("Segoe UI", 8, "bold"),
			bg="#ffffff",
			fg="#0f172a",
			anchor="w",
		)
		self.lbl_ubic_activa.pack(side="left", fill="x", expand=True)

		ttk.Checkbutton(
			bar_prev,
			text="Custodia OCP — Col. (4)",
			variable=self.var_custodia_ocp,
			style="FichaCheck.TCheckbutton",
			command=self._poblar_tabla_ficha,
		).pack(side="right", padx=(8, 0))

		# Tira de métricas compactas + búsqueda rápida de bien en la ficha
		bar_stats = tk.Frame(self.right_card, bg="#f8fafc", padx=6, pady=4, highlightbackground="#e2e8f0", highlightthickness=1)
		bar_stats.pack(fill="x", pady=(0, 5))

		self.lbl_stats_inline = tk.Label(
			bar_stats,
			text="Bienes: 0  |  Bueno: 0  |  Regular: 0  |  Malo: 0  |  Uso: 0  |  Desuso: 0  |  Sobr: 0  |  Falt: 0",
			font=("Segoe UI", 8),
			bg="#f8fafc",
			fg="#334155",
			anchor="w",
		)
		self.lbl_stats_inline.pack(side="left", fill="x", expand=True)

		tk.Label(bar_stats, text="Buscar bien:", font=("Segoe UI", 8), bg="#f8fafc", fg="#475569").pack(side="left", padx=(8, 4))
		etr_bb = ttk.Entry(bar_stats, textvariable=self.var_buscar_bien, width=18, font=("Segoe UI", 8))
		etr_bb.pack(side="left")
		etr_bb.bind("<KeyRelease>", lambda _e: self._poblar_tabla_ficha())

		# Tabla de vista previa de bienes de la ficha
		self.frame_tabla = tk.Frame(self.right_card, bg="#ffffff")
		self.frame_tabla.pack(fill="both", expand=True)
		self.tree_view()
		self.tree.bind("<Double-Button-1>", self.mostrar_datos_)

		# Ocultar automáticamente la lista lateral en la pestaña '1. Ficha Individual' y ajustar altura al contenido
		self.nb.bind("<<NotebookTabChanged>>", self._al_cambiar_pestana)
		self._al_cambiar_pestana()
		self.after_idle(self._ajustar_altura_notebook)

	def _ajustar_altura_notebook(self):
		"""Ajusta la altura del Notebook a la pestaña activa para evitar espacios en blanco en la pestaña 2."""
		try:
			sel_id = self.nb.select()
			if not sel_id:
				return
			tab_w = self.nametowidget(sel_id)
			tab_w.update_idletasks()
			req_h = tab_w.winfo_reqheight()
			if req_h > 20:
				self.nb.configure(height=req_h)
		except Exception:
			pass

	def _al_cambiar_pestana(self, _event=None):
		"""Oculta la lista lateral izquierda en '1. Ficha Individual' y ajusta la altura del Notebook."""
		try:
			idx = self.nb.index(self.nb.select())
			panes = self.paned.panes()
			left_id = str(self.left_card)
			if idx == 0:
				if left_id in panes:
					self.paned.forget(self.left_card)
			else:
				if left_id not in panes:
					self.paned.insert(0, self.left_card, weight=42)
			self._ajustar_altura_notebook()
		except Exception:
			pass

	def _construir_tab_clasica(self, parent):
		"""Pestaña clásica compacta: 3 filas limpias con chips de inventariadores + Resumen Estadístico."""
		f_top = tk.Frame(parent, bg="#f8fafc")
		f_top.pack(fill="x")

		# ---- CARD 1 (IZQUIERDA): DATOS DE LA FICHA Y RESPONSABLES (COMPACTO) ----
		card_ficha = ttk.LabelFrame(
			f_top,
			text=" Datos de la Ficha y Responsables ",
			style="Ficha.TLabelframe",
			padding=8,
		)
		card_ficha.pack(side="left", fill="both", expand=True, padx=(0, 6))

		# Fila 0: N° Ficha + Buscar | Ubicación | Fecha
		f_r0 = tk.Frame(card_ficha, bg="#ffffff")
		f_r0.pack(fill="x", pady=(0, 5))

		tk.Label(f_r0, text="Ficha:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
		self.etrnAct = ttk.Entry(f_r0, textvariable=self.acta, width=7, justify="center", font=("Segoe UI", 8, "bold"))
		self.etrnAct.pack(side="left", padx=(0, 4))
		self.etrnAct.bind("<Return>", lambda _e: self.iniciar_filtro())
		ttk.Button(f_r0, text="Buscar", width=7, command=self.iniciar_filtro).pack(side="left", padx=(0, 10))

		tk.Label(f_r0, text="Ubicación:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
		ttk.Entry(f_r0, textvariable=self.ubic, font=("Segoe UI", 8)).pack(side="left", fill="x", expand=True, padx=(0, 10))

		tk.Label(f_r0, text="Fecha:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
		ttk.Entry(f_r0, textvariable=self.fech, width=10, justify="center", font=("Segoe UI", 8)).pack(side="left")

		# Fila 1: Responsable | DNI + Badge OK/Falta | Impresora
		f_r1 = tk.Frame(card_ficha, bg="#ffffff")
		f_r1.pack(fill="x", pady=(0, 5))

		tk.Label(f_r1, text="Responsable:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
		etr_u_c = ttk.Entry(f_r1, textvariable=self.usua, font=("Segoe UI", 8))
		etr_u_c.pack(side="left", fill="x", expand=True, padx=(0, 8))
		etr_u_c.bind("<Return>", lambda _e: self._guardar_dnis_editados(mostrar_aviso=True))

		tk.Label(f_r1, text="DNI:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
		etr_d_c = ttk.Entry(f_r1, textvariable=self.ndni, width=10, justify="center", font=("Segoe UI", 8, "bold"))
		etr_d_c.pack(side="left", padx=(0, 4))
		etr_d_c.bind("<KeyRelease>", self._al_cambiar_dni_usuario)
		etr_d_c.bind("<Return>", lambda _e: self._guardar_dnis_editados(mostrar_aviso=True))
		etr_d_c.bind("<FocusOut>", lambda _e: self._guardar_dnis_editados(mostrar_aviso=False))

		self.lbl_dni_status = tk.Label(
			f_r1,
			text="! Falta",
			bg="#fffbeb",
			fg="#b45309",
			font=("Segoe UI", 7, "bold"),
			padx=6,
			pady=2,
			highlightbackground="#fde68a",
			highlightthickness=1,
			bd=0,
		)
		self.lbl_dni_status.pack(side="left", padx=(0, 10))
		self.ndni.trace_add("write", self._actualizar_badge_dni)
		self._actualizar_badge_dni()

		tk.Label(f_r1, text="Impresora:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
		cbx_imp_c = ttk.Combobox(
			f_r1,
			textvariable=self.impresora_var,
			state="readonly",
			width=18,
			font=("Segoe UI", 8),
			postcommand=self._cargar_impresoras,
		)
		cbx_imp_c.pack(side="left")
		cbx_imp_c.bind("<<ComboboxSelected>>", self._al_seleccionar_impresora)
		self._cbxs_impresora.append(cbx_imp_c)

		# Fila 2: Inventariadores en chips + botón Cambiar (sin cajas repetidas de DNI Inv. ni Equipo)
		f_r2 = tk.Frame(card_ficha, bg="#ffffff")
		f_r2.pack(fill="x", pady=(0, 6))

		tk.Label(f_r2, text="Inventariadores:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))
		self.frame_chips_inv = tk.Frame(f_r2, bg="#ffffff")
		self.frame_chips_inv.pack(side="left", fill="x", expand=True)

		self.btn_sel_inv = ttk.Button(f_r2, text="Cambiar (0)", width=12, command=self.abrir_selector_inventariadores)
		self.btn_sel_inv.pack(side="right")
		self._btns_sel_inv.append(self.btn_sel_inv)

		ttk.Separator(card_ficha, orient="horizontal").pack(fill="x", pady=(0, 5))

		# Fila 3: Filtro clásico dentro de la ficha + Al Barrer + Custodia OCP
		f_flt_c = tk.Frame(card_ficha, bg="#ffffff")
		f_flt_c.pack(fill="x")

		tk.Label(f_flt_c, text="Filtrar bien:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
		criterios_cls = (
			"Denominación", "Cod. Patrimonial", "Cod. Interno", "Marca", "Modelo",
			"Serie", "Color", "Tipo", "Situación", "Estado", "Observaciones", "Desuso OCP (4)",
		)
		ttk.Combobox(f_flt_c, textvariable=self.crit, values=criterios_cls, state="readonly", width=15, font=("Segoe UI", 8)).pack(
			side="left", padx=(0, 4)
		)
		etr_camp = ttk.Entry(f_flt_c, textvariable=self.camp, width=16, font=("Segoe UI", 8))
		etr_camp.pack(side="left", fill="x", expand=True, padx=(0, 4))
		etr_camp.bind("<Return>", lambda _e: self.filtrar())
		ttk.Button(f_flt_c, text="Filtrar", width=7, command=self.filtrar).pack(side="left", padx=(0, 8))
		ttk.Checkbutton(f_flt_c, text="Al Barrer", variable=self.ba, style="FichaCheck.TCheckbutton").pack(side="left", padx=(0, 6))
		ttk.Checkbutton(
			f_flt_c,
			text="Custodia OCP (4)",
			variable=self.var_custodia_ocp,
			style="FichaCheck.TCheckbutton",
			command=self._poblar_tabla_ficha,
		).pack(side="left")

		# ---- CARD 2 (DERECHA): RESUMEN ESTADÍSTICO CLÁSICO ----
		card_stats = ttk.LabelFrame(
			f_top,
			text=" Resumen Estadístico de la Ficha ",
			style="Ficha.TLabelframe",
			padding=8,
		)
		card_stats.pack(side="right", fill="y")

		# Sub-bloques en 3 columnas: Estado | Situación | Balance General
		def _stat_row(frame_p, r, lbl_txt, var, bold=False, fg_val="#0f172a"):
			f_lbl = ("Segoe UI", 8, "bold") if bold else ("Segoe UI", 8)
			f_val = ("Segoe UI", 8, "bold") if bold else ("Segoe UI", 8)
			tk.Label(frame_p, text=lbl_txt, bg="#ffffff", fg="#475569" if not bold else "#0f172a", font=f_lbl).grid(
				row=r, column=0, sticky="w", padx=(0, 6), pady=1
			)
			tk.Label(frame_p, textvariable=var, bg="#ffffff", fg=fg_val, font=f_val, width=5, anchor="e").grid(
				row=r, column=1, sticky="e", pady=1
			)

		col_est = tk.Frame(card_stats, bg="#ffffff")
		col_est.grid(row=0, column=0, sticky="ns", padx=(0, 10))
		tk.Label(col_est, text="Estado", bg="#ffffff", fg=BRAND_RED_DARK, font=("Segoe UI", 8, "bold")).grid(
			row=0, column=0, columnspan=2, sticky="w", pady=(0, 2)
		)
		_stat_row(col_est, 1, "Nuevo:", self.nuev)
		_stat_row(col_est, 2, "Bueno:", self.buen)
		_stat_row(col_est, 3, "Regular:", self.regu)
		_stat_row(col_est, 4, "Malo/Otros:", self.malo, fg_val=BRAND_RED_DARK)
		_stat_row(col_est, 5, "Sin estado:", self.Best)
		_stat_row(col_est, 6, "Total:", self.test, bold=True)

		ttk.Separator(card_stats, orient="vertical").grid(row=0, column=1, sticky="ns", padx=2)

		col_sit = tk.Frame(card_stats, bg="#ffffff")
		col_sit.grid(row=0, column=2, sticky="ns", padx=(8, 10))
		tk.Label(col_sit, text="Situación", bg="#ffffff", fg=BRAND_RED_DARK, font=("Segoe UI", 8, "bold")).grid(
			row=0, column=0, columnspan=2, sticky="w", pady=(0, 2)
		)
		_stat_row(col_sit, 1, "En Uso:", self.euso)
		_stat_row(col_sit, 2, "Desuso:", self.desu, fg_val=BRAND_RED_DARK)
		_stat_row(col_sit, 3, "Sin sit.:", self.Bsit)
		_stat_row(col_sit, 4, "Total:", self.tsit, bold=True)

		ttk.Separator(card_stats, orient="vertical").grid(row=0, column=3, sticky="ns", padx=2)

		col_bal = tk.Frame(card_stats, bg="#ffffff")
		col_bal.grid(row=0, column=4, sticky="ns", padx=(8, 2))
		tk.Label(col_bal, text="Balance General", bg="#ffffff", fg=BRAND_RED_DARK, font=("Segoe UI", 8, "bold")).grid(
			row=0, column=0, columnspan=2, sticky="w", pady=(0, 2)
		)
		_stat_row(col_bal, 1, "Base anterior:", self.Tban)
		_stat_row(col_bal, 2, "De otras áreas:", self.Tida)
		_stat_row(col_bal, 3, "En otras áreas:", self.Tiea)
		_stat_row(col_bal, 4, "Faltantes:", self.Tfal, fg_val=BRAND_RED_DARK)
		_stat_row(col_bal, 5, "Sobrantes:", self.Tsob)
		_stat_row(col_bal, 6, "Inventariado:", self.Tinv, bold=True)

	def _construir_tab_filtros(self, parent):
		for c in range(8):
			parent.columnconfigure(c, weight=1 if c % 2 == 1 else 0)

		def _lbl(txt, r, c):
			tk.Label(parent, text=txt, bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
				row=r, column=c, sticky="w", padx=(6 if c > 0 else 0, 4), pady=3
			)

		# Fila 0: Local, Área, Oficina, Responsable
		_lbl("Local:", 0, 0)
		self.cbx_f_local = ttk.Combobox(parent, textvariable=self.var_f_local, state="readonly", width=18, font=("Segoe UI", 8))
		self.cbx_f_local.grid(row=0, column=1, sticky="ew", pady=3)
		self.cbx_f_local.bind("<<ComboboxSelected>>", self._on_cambio_filtro_cascada)

		_lbl("Área:", 0, 2)
		self.cbx_f_area = ttk.Combobox(parent, textvariable=self.var_f_area, state="readonly", width=18, font=("Segoe UI", 8))
		self.cbx_f_area.grid(row=0, column=3, sticky="ew", pady=3)
		self.cbx_f_area.bind("<<ComboboxSelected>>", self._on_cambio_filtro_cascada)

		_lbl("Oficina:", 0, 4)
		self.cbx_f_oficina = ttk.Combobox(parent, textvariable=self.var_f_oficina, state="readonly", width=20, font=("Segoe UI", 8))
		self.cbx_f_oficina.grid(row=0, column=5, sticky="ew", pady=3)
		self.cbx_f_oficina.bind("<<ComboboxSelected>>", self._on_cambio_filtro_cascada)

		_lbl("Responsable:", 0, 6)
		self.cbx_f_resp = ttk.Combobox(parent, textvariable=self.var_f_resp, state="readonly", width=18, font=("Segoe UI", 8))
		self.cbx_f_resp.grid(row=0, column=7, sticky="ew", pady=3)
		self.cbx_f_resp.bind("<<ComboboxSelected>>", self._on_cambio_filtro_cascada)

		# Fila 1: Equipo, Condición, Ordenar, Búsqueda libre
		_lbl("Equipo:", 1, 0)
		self.cbx_f_equipo = ttk.Combobox(parent, textvariable=self.var_f_equipo, state="readonly", width=18, font=("Segoe UI", 8))
		self.cbx_f_equipo.grid(row=1, column=1, sticky="ew", pady=3)
		self.cbx_f_equipo.bind("<<ComboboxSelected>>", lambda _e: self._aplicar_filtros_fichas())

		_lbl("Condición:", 1, 2)
		self.cbx_f_cond = ttk.Combobox(
			parent, textvariable=self.var_f_cond, values=CONDICIONES_FICHA_UI, state="readonly", width=18, font=("Segoe UI", 8)
		)
		self.cbx_f_cond.grid(row=1, column=3, sticky="ew", pady=3)
		self.cbx_f_cond.bind("<<ComboboxSelected>>", lambda _e: self._aplicar_filtros_fichas())

		_lbl("Ordenar:", 1, 4)
		self.cbx_f_orden = ttk.Combobox(
			parent, textvariable=self.var_f_orden, values=[x[0] for x in ORDEN_FICHAS_UI], state="readonly", width=18, font=("Segoe UI", 8)
		)
		self.cbx_f_orden.grid(row=1, column=5, sticky="ew", pady=3)
		self.cbx_f_orden.bind("<<ComboboxSelected>>", lambda _e: self._aplicar_filtros_fichas())

		_lbl("Buscar:", 1, 6)
		etr_txt = ttk.Entry(parent, textvariable=self.var_f_texto, width=18, font=("Segoe UI", 8))
		etr_txt.grid(row=1, column=7, sticky="ew", pady=3)
		etr_txt.bind("<KeyRelease>", self._programar_filtro_fichas)
		etr_txt.bind("<Return>", self._al_enter_buscar_ficha)

		# Fila 2: Barra de selección rápida por lote + Salida de lote + Limpiar
		bar_lote = tk.Frame(parent, bg="#ffffff")
		bar_lote.grid(row=2, column=0, columnspan=8, sticky="ew", pady=(5, 0))

		tk.Label(bar_lote, text="Selección:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 5))
		ttk.Button(bar_lote, text="Marcar visibles", command=self._marcar_visibles).pack(side="left", padx=(0, 4))
		ttk.Button(bar_lote, text="Desmarcar todas", command=self._desmarcar_todas).pack(side="left", padx=(0, 4))
		ttk.Button(bar_lote, text="Solo con bienes", command=self._marcar_solo_con_bienes).pack(side="left", padx=(0, 4))
		ttk.Button(bar_lote, text="Solo Custodia OCP", command=self._marcar_solo_ocp).pack(side="left", padx=(0, 10))

		ttk.Separator(bar_lote, orient="vertical").pack(side="left", fill="y", padx=(0, 10), pady=2)

		tk.Label(bar_lote, text="Salida lote:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 5))
		ttk.Combobox(
			bar_lote,
			textvariable=self.var_salida_lote,
			values=SALIDA_LOTE_UI,
			state="readonly",
			width=26,
			font=("Segoe UI", 8),
		).pack(side="left")

		ttk.Button(bar_lote, text="Limpiar filtros", command=self._limpiar_filtros_fichas).pack(side="right")

	def _contar_opciones_pdf_personalizadas(self) -> int:
		cambios = 0
		if self.var_titulo_pdf.get().strip() != "FICHA DE LEVANTAMIENTO DE INFORMACIÓN":
			cambios += 1
		if self.var_orden_bienes.get() != ORDEN_BIENES_UI[0][0]:
			cambios += 1
		if self.var_filtro_estado.get() != OPCION_TODOS:
			cambios += 1
		if self.var_filtro_situacion.get() != OPCION_TODOS:
			cambios += 1
		if self.var_verificacion.get() != "Física":
			cambios += 1
		if not bool(self.var_incluir_sobrantes.get()):
			cambios += 1
		if not bool(self.var_mostrar_logo.get()):
			cambios += 1
		if bool(self.var_incluir_datos_usu.get()):
			cambios += 1
		if not bool(self.var_incluir_consid.get()):
			cambios += 1
		if bool(self.var_forzar_ocp_lote.get()):
			cambios += 1
		if bool(self.var_teletrabajo.get()):
			cambios += 1
		return cambios

	def _actualizar_etiqueta_opciones_pdf(self):
		if hasattr(self, "btn_opciones_pdf"):
			n = self._contar_opciones_pdf_personalizadas()
			self.btn_opciones_pdf.configure(text=f"Opciones PDF ({n})" if n > 0 else "Opciones PDF")

	def abrir_opciones_pdf(self):
		"""Diálogo modal compacto para formato PDF, filtros de bienes y ajustes avanzados."""
		win = tk.Toplevel(self)
		win.title("Opciones de Formato PDF")
		win.configure(bg="#f8fafc")
		win.resizable(False, False)
		win.transient(self)
		win.grab_set()
		win.geometry("620x355")
		try:
			win.update_idletasks()
			px = self.winfo_rootx() + (self.winfo_width() - 620) // 2
			py = self.winfo_rooty() + (self.winfo_height() - 355) // 2
			win.geometry(f"620x355+{max(20, px)}+{max(20, py)}")
		except Exception:
			pass

		cont = tk.Frame(win, bg="#f8fafc", padx=14, pady=12)
		cont.pack(fill="both", expand=True)

		tk.Label(
			cont,
			text="Opciones de Formato y Contenido del PDF",
			bg="#f8fafc",
			fg="#0f172a",
			font=("Segoe UI", 10, "bold"),
		).pack(anchor="w")
		tk.Label(
			cont,
			text="Estos ajustes se aplican tanto a la Ficha Individual como a la Generación por Lote.",
			bg="#f8fafc",
			fg="#64748b",
			font=("Segoe UI", 8),
		).pack(anchor="w", pady=(1, 10))

		card = tk.Frame(cont, bg="#ffffff", padx=12, pady=10, highlightbackground="#e2e8f0", highlightthickness=1)
		card.pack(fill="both", expand=True)
		card.columnconfigure(1, weight=1)
		card.columnconfigure(3, weight=1)

		def _lbl(txt, r, c):
			tk.Label(card, text=txt, bg="#ffffff", fg="#334155", font=("Segoe UI", 8, "bold")).grid(
				row=r, column=c, sticky="w", padx=(10 if c > 0 else 0, 6), pady=4
			)

		def _on_change(_e=None):
			self._poblar_tabla_ficha()
			self._actualizar_etiqueta_opciones_pdf()

		_lbl("Título PDF:", 0, 0)
		etr_tit = ttk.Entry(card, textvariable=self.var_titulo_pdf, font=("Segoe UI", 8))
		etr_tit.grid(row=0, column=1, columnspan=3, sticky="ew", pady=4)
		etr_tit.bind("<KeyRelease>", lambda _e: self._actualizar_etiqueta_opciones_pdf())

		_lbl("Orden bienes:", 1, 0)
		cb_ob = ttk.Combobox(
			card, textvariable=self.var_orden_bienes, values=[x[0] for x in ORDEN_BIENES_UI], state="readonly", font=("Segoe UI", 8)
		)
		cb_ob.grid(row=1, column=1, sticky="ew", pady=4)
		cb_ob.bind("<<ComboboxSelected>>", _on_change)

		_lbl("Verificación:", 1, 2)
		cb_vf = ttk.Combobox(card, textvariable=self.var_verificacion, values=("Física", "Digital"), state="readonly", font=("Segoe UI", 8))
		cb_vf.grid(row=1, column=3, sticky="ew", pady=4)
		cb_vf.bind("<<ComboboxSelected>>", lambda _e: self._actualizar_etiqueta_opciones_pdf())

		_lbl("Estado bien:", 2, 0)
		cb_fe = ttk.Combobox(card, textvariable=self.var_filtro_estado, values=ESTADOS_FILTRO_UI, state="readonly", font=("Segoe UI", 8))
		cb_fe.grid(row=2, column=1, sticky="ew", pady=4)
		cb_fe.bind("<<ComboboxSelected>>", _on_change)

		_lbl("Situación bien:", 2, 2)
		cb_fs = ttk.Combobox(card, textvariable=self.var_filtro_situacion, values=SITUACIONES_FILTRO_UI, state="readonly", font=("Segoe UI", 8))
		cb_fs.grid(row=2, column=3, sticky="ew", pady=4)
		cb_fs.bind("<<ComboboxSelected>>", _on_change)

		ttk.Separator(card, orient="horizontal").grid(row=3, column=0, columnspan=4, sticky="ew", pady=(8, 8))

		f_chk = tk.Frame(card, bg="#ffffff")
		f_chk.grid(row=4, column=0, columnspan=4, sticky="ew")
		for idx_c in range(3):
			f_chk.columnconfigure(idx_c, weight=1)

		checks = [
			("Incluir bienes sobrantes", self.var_incluir_sobrantes, _on_change),
			("Mostrar logo institucional", self.var_mostrar_logo, lambda: self._actualizar_etiqueta_opciones_pdf()),
			("Datos del usuario en firma", self.var_incluir_datos_usu, lambda: self._actualizar_etiqueta_opciones_pdf()),
			("Mostrar consideraciones", self.var_incluir_consid, lambda: self._actualizar_etiqueta_opciones_pdf()),
			("Forzar Custodia OCP en lote", self.var_forzar_ocp_lote, lambda: self._actualizar_etiqueta_opciones_pdf()),
			("Marcar Teletrabajo", self.var_teletrabajo, lambda: self._actualizar_etiqueta_opciones_pdf()),
		]
		for i, (txt, var, cmd) in enumerate(checks):
			ttk.Checkbutton(
				f_chk,
				text=txt,
				variable=var,
				style="FichaCheck.TCheckbutton",
				command=cmd,
			).grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 8), pady=4)

		bar_btn = tk.Frame(cont, bg="#f8fafc")
		bar_btn.pack(fill="x", pady=(10, 0))

		def _reset_and_refresh():
			self._restablecer_opciones()
			self._actualizar_etiqueta_opciones_pdf()

		ttk.Button(bar_btn, text="Restablecer valores", command=_reset_and_refresh).pack(side="left")

		btn_ok = tk.Button(
			bar_btn,
			text="Aplicar y cerrar",
			bg=BRAND_SLATE_BTN,
			activebackground=BRAND_SLATE_BTN_HOVER,
			fg="#ffffff",
			activeforeground="#ffffff",
			font=("Segoe UI", 8, "bold"),
			relief="flat",
			bd=0,
			padx=14,
			pady=5,
			cursor="hand2",
			command=lambda: (self._actualizar_etiqueta_opciones_pdf(), win.destroy()),
		)
		btn_ok.pack(side="right")

		win.bind("<Escape>", lambda _e: (self._actualizar_etiqueta_opciones_pdf(), win.destroy()))
		return win

	def tree_view(self):
		self.lista = (
			'Item', 'N°', 'Cod. Interno', 'Cod. Patrimonial', 'Denominación',
			'Marca', 'Modelo', 'Tipo', 'Color', 'Serie', 'Dimensiones', 'Otros',
			'Situación', 'Estado', 'Observaciones', 'Desuso OCP (4)'
		)
		self.tree = ttk.Treeview(
			self.frame_tabla,
			columns=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16),
			show='headings',
			style="Ficha.Treeview",
		)
		for idx, col_text in enumerate(self.lista, 1):
			self.tree.heading(idx, text=col_text)

		self.tree.column(1, width=0, stretch=False)
		self.tree.column(2, width=36, stretch=False, anchor="center")
		self.tree.column(3, width=76, stretch=False, anchor="center")
		self.tree.column(4, width=96, stretch=False, anchor="center")
		self.tree.column(5, width=190, stretch=True)
		self.tree.column(6, width=78, stretch=False)
		self.tree.column(7, width=78, stretch=False)
		self.tree.column(8, width=65, stretch=False)
		self.tree.column(9, width=65, stretch=False)
		self.tree.column(10, width=85, stretch=False)
		self.tree.column(11, width=78, stretch=False)
		self.tree.column(12, width=68, stretch=False)
		self.tree.column(13, width=66, stretch=False, anchor="center")
		self.tree.column(14, width=76, stretch=False, anchor="center")
		self.tree.column(15, width=120, stretch=False)
		self.tree.column(16, width=165, stretch=False, anchor="center")

		self.tree.tag_configure("odd", background="#ffffff")
		self.tree.tag_configure("even", background="#f8fafc")
		self.tree.tag_configure("sobrante_sep", background=BRAND_RED_SOFT, foreground=BRAND_RED_DARK)

		sb_v = ttk.Scrollbar(self.frame_tabla, orient=tk.VERTICAL, command=self.tree.yview)
		sb_h = ttk.Scrollbar(self.frame_tabla, orient=tk.HORIZONTAL, command=self.tree.xview)
		self.tree.configure(yscroll=sb_v.set, xscroll=sb_h.set)
		self.tree.grid(column=0, row=0, sticky="nsew")
		sb_v.grid(column=1, row=0, sticky="ns")
		sb_h.grid(column=0, row=1, sticky="ew")
		self.frame_tabla.rowconfigure(0, weight=1)
		self.frame_tabla.columnconfigure(0, weight=1)

	# -------------------------------------------------------------------------
	# CATÁLOGO DE FICHAS, FILTROS EN CASCADA Y SELECCIÓN POR LOTE
	# -------------------------------------------------------------------------
	def _cargar_catalogo_fichas(self, seleccionar_acta: str = ""):
		self._fichas_base = listar_fichas_centro() or []
		actas_validas = {f["acta"] for f in self._fichas_base}
		self._seleccion_lote = {a for a in self._seleccion_lote if a in actas_validas}

		self._actualizar_combos_cascada()
		self._aplicar_filtros_fichas(seleccionar_acta=seleccionar_acta)

	def _actualizar_combos_cascada(self):
		f_loc = self.var_f_local.get()
		f_area = self.var_f_area.get()
		f_ofi = self.var_f_oficina.get()

		locales = sorted({f["local"] for f in self._fichas_base if f["local"]})
		sub_loc = [f for f in self._fichas_base if f_loc == OPCION_TODOS or f["local"] == f_loc]
		areas = sorted({f["area"] for f in sub_loc if f["area"]})
		if f_area != OPCION_TODOS and f_area not in areas:
			self.var_f_area.set(OPCION_TODOS)
			f_area = OPCION_TODOS

		sub_area = [f for f in sub_loc if f_area == OPCION_TODOS or f["area"] == f_area]
		oficinas = sorted({f["oficina"] for f in sub_area if f["oficina"]})
		if f_ofi != OPCION_TODOS and f_ofi not in oficinas:
			self.var_f_oficina.set(OPCION_TODOS)
			f_ofi = OPCION_TODOS

		sub_ofi = [f for f in sub_area if f_ofi == OPCION_TODOS or f["oficina"] == f_ofi]
		resps = sorted({f["responsable"] for f in sub_ofi if f["responsable"]})
		if self.var_f_resp.get() != OPCION_TODOS and self.var_f_resp.get() not in resps:
			self.var_f_resp.set(OPCION_TODOS)

		equipos = sorted({f["equipo"] for f in self._fichas_base if f["equipo"]})

		self.cbx_f_local["values"] = [OPCION_TODOS] + locales
		self.cbx_f_area["values"] = [OPCION_TODOS] + areas
		self.cbx_f_oficina["values"] = [OPCION_TODOS] + oficinas
		self.cbx_f_resp["values"] = [OPCION_TODOS] + resps
		self.cbx_f_equipo["values"] = [OPCION_TODOS] + equipos

	def _on_cambio_filtro_cascada(self, _event=None):
		self._actualizar_combos_cascada()
		self._aplicar_filtros_fichas()

	def _programar_filtro_fichas(self, _event=None):
		if self._filtro_job is not None:
			try:
				self.after_cancel(self._filtro_job)
			except Exception:
				pass
		self._filtro_job = self.after(140, self._aplicar_filtros_fichas)

	def _al_enter_buscar_ficha(self, _event=None):
		txt = self.var_f_texto.get().strip()
		self._aplicar_filtros_fichas(seleccionar_acta=txt if txt.isdigit() else "")

	def _aplicar_filtros_fichas(self, seleccionar_acta: str = ""):
		f_loc = self.var_f_local.get()
		f_area = self.var_f_area.get()
		f_ofi = self.var_f_oficina.get()
		f_resp = self.var_f_resp.get()
		f_eq = self.var_f_equipo.get()
		f_cond = self.var_f_cond.get()
		q = self.var_f_texto.get().strip().lower()

		filtradas = []
		for f in self._fichas_base:
			if f_loc != OPCION_TODOS and f["local"] != f_loc:
				continue
			if f_area != OPCION_TODOS and f["area"] != f_area:
				continue
			if f_ofi != OPCION_TODOS and f["oficina"] != f_ofi:
				continue
			if f_resp != OPCION_TODOS and f["responsable"] != f_resp:
				continue
			if f_eq != OPCION_TODOS and f["equipo"] != f_eq:
				continue

			if f_cond == "Con bienes (>0)" and f["cant_bienes"] <= 0:
				continue
			elif f_cond == "Con sobrantes (>0)" and f["cant_sobrantes"] <= 0:
				continue
			elif f_cond == "Con bienes en desuso (>0)" and f["cant_desuso"] <= 0:
				continue
			elif f_cond == "Custodia OCP" and not f["es_ocp"]:
				continue
			elif f_cond == "Sin bienes (0)" and f["cant_bienes"] > 0:
				continue

			if q:
				haystack = f"{f['acta']} {f['local']} {f['area']} {f['oficina']} {f['responsable']} {f['dni']} {f['equipo']}".lower()
				if q not in haystack:
					continue

			filtradas.append(f)

		ord_map = dict(ORDEN_FICHAS_UI)
		ord_k = ord_map.get(self.var_f_orden.get(), "acta")
		if ord_k == "oficina":
			filtradas.sort(key=lambda x: (x["oficina"].lower(), x["acta"]))
		elif ord_k == "bienes_desc":
			filtradas.sort(key=lambda x: (-x["cant_bienes"], -x["cant_sobrantes"], x["acta"]))
		elif ord_k == "responsable":
			filtradas.sort(key=lambda x: (x["responsable"].lower(), x["acta"]))
		else:
			filtradas.sort(key=lambda x: (0, int(x["acta"]), x["acta"]) if x["acta"].isdigit() else (1, 0, x["acta"]))

		self._fichas_filtradas = filtradas
		self._poblar_lista_fichas(seleccionar_acta=seleccionar_acta or self.acta.get().strip())

	def _poblar_lista_fichas(self, seleccionar_acta: str = ""):
		for it in self.tree_fichas.get_children():
			self.tree_fichas.delete(it)

		target_iid = None
		acta_norm = str(seleccionar_acta or "").strip()
		acta_num = str(int(acta_norm)) if acta_norm.isdigit() else acta_norm

		for idx, f in enumerate(self._fichas_filtradas, 1):
			a = f["acta"]
			marcado = a in self._seleccion_lote
			chk = "☑" if marcado else "☐"
			tag = "checked" if marcado else ("odd" if idx % 2 == 1 else "even")
			iid = self.tree_fichas.insert(
				"",
				tk.END,
				iid=f"f_{a}",
				values=(
					chk,
					a,
					f["oficina"] or f["local"] or f"Ficha {a}",
					f["responsable"] or "—",
					f["cant_bienes"],
					f["cant_sobrantes"],
					"SI" if f["es_ocp"] else "",
				),
				tags=(tag,),
			)
			a_num = str(int(a)) if a.isdigit() else a
			if acta_norm and (a == acta_norm or a_num == acta_num):
				target_iid = iid

		self._actualizar_resumen_kpi()

		if target_iid is None and self._fichas_filtradas:
			target_iid = f"f_{self._fichas_filtradas[0]['acta']}"

		if target_iid and self.tree_fichas.exists(target_iid):
			self.tree_fichas.selection_set(target_iid)
			self.tree_fichas.focus(target_iid)
			self.tree_fichas.see(target_iid)
			acta_sel = target_iid[2:]
			self.acta.set(acta_sel)
			self.iniciar_filtro(silencioso=True)
		elif acta_norm:
			self.acta.set(acta_norm)
			self.iniciar_filtro(silencioso=True)

	def _al_click_tree_fichas(self, event):
		region = self.tree_fichas.identify("region", event.x, event.y)
		if region != "cell":
			return
		col = self.tree_fichas.identify_column(event.x)
		if col == "#1":
			iid = self.tree_fichas.identify_row(event.y)
			if iid:
				self._toggle_ficha_iid(iid)
				return "break"

	def _toggle_ficha_con_tecla(self, _event=None):
		sel = self.tree_fichas.focus()
		if sel:
			self._toggle_ficha_iid(sel)
		return "break"

	def _toggle_ficha_iid(self, iid: str):
		if not iid or not iid.startswith("f_"):
			return
		acta = iid[2:]
		if acta in self._seleccion_lote:
			self._seleccion_lote.remove(acta)
			marcado = False
		else:
			self._seleccion_lote.add(acta)
			marcado = True
		vals = list(self.tree_fichas.item(iid, "values"))
		if vals:
			vals[0] = "☑" if marcado else "☐"
			idx_pos = self.tree_fichas.index(iid)
			tag = "checked" if marcado else ("odd" if idx_pos % 2 == 0 else "even")
			self.tree_fichas.item(iid, values=vals, tags=(tag,))
		self._actualizar_resumen_kpi()

	def _al_seleccionar_ficha_lista(self, _event=None):
		if self._cargando_ficha_ui:
			return
		sel = self.tree_fichas.selection()
		if not sel:
			return
		iid = sel[0]
		if iid.startswith("f_"):
			acta_sel = iid[2:]
			if acta_sel != self.acta.get().strip():
				self.acta.set(acta_sel)
				self.iniciar_filtro(silencioso=True)

	def _marcar_visibles(self):
		for f in self._fichas_filtradas:
			self._seleccion_lote.add(f["acta"])
		self._refrescar_checks_lista()

	def _desmarcar_todas(self):
		self._seleccion_lote.clear()
		self._refrescar_checks_lista()

	def _marcar_solo_con_bienes(self):
		self._seleccion_lote.clear()
		for f in self._fichas_filtradas:
			if f["cant_bienes"] > 0 or f["cant_sobrantes"] > 0:
				self._seleccion_lote.add(f["acta"])
		self._refrescar_checks_lista()

	def _marcar_solo_ocp(self):
		self._seleccion_lote.clear()
		for f in self._fichas_filtradas:
			if f["es_ocp"]:
				self._seleccion_lote.add(f["acta"])
		self._refrescar_checks_lista()

	def _refrescar_checks_lista(self):
		for idx, iid in enumerate(self.tree_fichas.get_children()):
			acta = iid[2:] if iid.startswith("f_") else ""
			marcado = acta in self._seleccion_lote
			vals = list(self.tree_fichas.item(iid, "values"))
			if vals:
				vals[0] = "☑" if marcado else "☐"
				tag = "checked" if marcado else ("odd" if idx % 2 == 0 else "even")
				self.tree_fichas.item(iid, values=vals, tags=(tag,))
		self._actualizar_resumen_kpi()

	def _limpiar_filtros_fichas(self):
		self.var_f_local.set(OPCION_TODOS)
		self.var_f_area.set(OPCION_TODOS)
		self.var_f_oficina.set(OPCION_TODOS)
		self.var_f_resp.set(OPCION_TODOS)
		self.var_f_equipo.set(OPCION_TODOS)
		self.var_f_cond.set(CONDICIONES_FICHA_UI[0])
		self.var_f_orden.set(ORDEN_FICHAS_UI[0][0])
		self.var_f_texto.set("")
		self._actualizar_combos_cascada()
		self._aplicar_filtros_fichas()

	def _restablecer_opciones(self):
		self.var_titulo_pdf.set("FICHA DE LEVANTAMIENTO DE INFORMACIÓN")
		self.var_orden_bienes.set(ORDEN_BIENES_UI[0][0])
		self.var_filtro_estado.set(OPCION_TODOS)
		self.var_filtro_situacion.set(OPCION_TODOS)
		self.var_verificacion.set("Física")
		self.var_salida_lote.set(SALIDA_LOTE_UI[0])
		self.var_incluir_sobrantes.set(True)
		self.var_mostrar_logo.set(True)
		self.var_incluir_datos_usu.set(False)
		self.var_incluir_consid.set(True)
		self.var_forzar_ocp_lote.set(False)
		self.var_teletrabajo.set(False)
		self.ba.set(False)
		self.var_buscar_bien.set("")
		self._poblar_tabla_ficha()

	def _cambiar_modo_pdf(self, modo: str):
		self.var_modo_pdf.set("color" if modo == "color" else "bn")
		self._actualizar_estilo_modo_pdf()
		self._actualizar_resumen_kpi()

	def _actualizar_estilo_modo_pdf(self):
		es_col = (self.var_modo_pdf.get() == "color")
		if hasattr(self, "btn_modo_color") and hasattr(self, "btn_modo_bn"):
			if es_col:
				self.btn_modo_color.configure(bg=BRAND_RED_SOFT, fg=BRAND_RED_DARK, activebackground=BRAND_RED_SOFT, activeforeground=BRAND_RED_DARK)
				self.btn_modo_bn.configure(bg="#ffffff", fg="#64748b", activebackground="#f1f5f9", activeforeground="#0f172a")
			else:
				self.btn_modo_color.configure(bg="#ffffff", fg="#64748b", activebackground="#f1f5f9", activeforeground="#0f172a")
				self.btn_modo_bn.configure(bg=BRAND_SLATE_BTN, fg="#ffffff", activebackground=BRAND_SLATE_BTN_HOVER, activeforeground="#ffffff")

	def _accion_generar_pdf_inteligente(self):
		"""Genera Lote PDF si hay fichas marcadas en la lista, o la Ficha activa si el lote está vacío."""
		modo = self.var_modo_pdf.get()
		if len(self._seleccion_lote) > 0:
			self.exportar_lote_pdf(modo_color=modo)
		else:
			self.acta_inventario(modo_color=modo)

	def _actualizar_resumen_kpi(self):
		n_filt = len(self._fichas_filtradas)
		n_lote = len(self._seleccion_lote)
		tot_b = sum(f["cant_bienes"] for f in self._fichas_filtradas)
		self.lbl_kpi.config(text=f"{n_filt:,} fichas  |  {n_lote:,} en lote  |  {tot_b:,} bienes")
		acta_txt = self.acta.get().strip() or "—"
		n_bienes_act = sum(1 for r in self._filas_ficha_raw if r and r[0] != 2)
		modo_lbl = "Color" if self.var_modo_pdf.get() == "color" else "B/N"

		if n_lote > 0:
			self.lbl_total.config(text=f"Lote: {n_lote:,} {'ficha marcada' if n_lote == 1 else 'fichas marcadas'}")
			if hasattr(self, "btn_generar_pdf_smart"):
				self.btn_generar_pdf_smart.configure(text=f"Generar PDF · Lote ({n_lote}) [{modo_lbl}]")
			if hasattr(self, "btn_imprimir_smart"):
				self.btn_imprimir_smart.configure(text=f"Imprimir Lote ({n_lote})")
		else:
			self.lbl_total.config(text=f"Ficha {acta_txt}: {n_bienes_act:,} bienes")
			if hasattr(self, "btn_generar_pdf_smart"):
				self.btn_generar_pdf_smart.configure(text=f"Generar PDF · Ficha {acta_txt} [{modo_lbl}]")
			if hasattr(self, "btn_imprimir_smart"):
				self.btn_imprimir_smart.configure(text="Imprimir")

	# -------------------------------------------------------------------------
	# CARGA Y VISTA PREVIA DE LA FICHA ACTIVA
	# -------------------------------------------------------------------------
	def iniciar_filtro(self, *args, silencioso: bool = False):
		acta_val = self.acta.get().strip()
		if not acta_val:
			if not silencioso:
				mb.showwarning(title="Atención", message="Ingrese o seleccione un número de Ficha.", parent=self)
			return

		self._cargando_ficha_ui = True
		try:
			datos_usu = mostrar_d_personal(acta_val)
			es_ocp = False
			if datos_usu and len(datos_usu) > 0:
				u = datos_usu[0]
				ubi_txt = " - ".join([str(x or "").strip() for x in (u[1], u[2], u[3]) if str(x or "").strip()])
				self.ubic.set(ubi_txt)
				self.ndni.set(u[4] or "")
				self.usua.set(u[5] or "")
				es_ocp = es_ambiente_custodia_ocp(u[1], u[2], u[3])
				self.lbl_ubic_activa.config(
					text=f"Ficha {acta_val}: {ubi_txt or '(Sin ubicación)'}   |   Resp.: {u[5] or '—'} ({u[4] or 'Sin DNI'})"
				)

				if len(u) > 6 and u[6]:
					equipo = select_equipo(u[6])
					if equipo and len(equipo) > 0 and not self.inventariadores_seleccionados:
						self.inventariadores_seleccionados = [
							{"nombre": r_eq[0] or "", "dni": r_eq[1] or "", "equipo": r_eq[2] or ""}
							for r_eq in equipo[:2] if r_eq and r_eq[0]
						]
						self._refrescar_vista_inventariadores()
			else:
				self.ubic.set("")
				self.ndni.set("")
				self.usua.set("")
				self.lbl_ubic_activa.config(text=f"Ficha {acta_val}")

			self.right_card.configure(text=f" Vista Previa de Ficha N° {acta_val} (doble clic en un bien para editar) ")

			self._filas_ficha_raw = ficha_levantamiento(acta_val) or []
			if not es_ocp:
				es_ocp = any(
					extraer_desuso_ocp_de_texto(row[15])
					for row in self._filas_ficha_raw
					if len(row) > 15 and row[15]
				)
			self.var_custodia_ocp.set(es_ocp)
			self._poblar_tabla_ficha()

			if not self.inventariadores_seleccionados:
				seleccion = obtener_inventariadores_seleccionados(acta_val, default_count=2)
				if seleccion:
					self.inventariadores_seleccionados = seleccion
					self._refrescar_vista_inventariadores()

			analisis = analisis_ficha(acta_val)
			if analisis and len(analisis) >= 17:
				self.nuev.set(str(analisis[1]))
				self.buen.set(str(analisis[2]))
				self.regu.set(str(analisis[3]))
				self.malo.set(str(analisis[4]))
				self.test.set(str(analisis[13]))
				self.euso.set(str(analisis[5]))
				self.desu.set(str(analisis[6]))
				self.tsit.set(str(analisis[14]))
				self.Tban.set(str(analisis[7]))
				self.Tida.set(str(analisis[8]))
				self.Tiea.set(str(analisis[9]))
				self.Tfal.set(str(analisis[10]))
				self.Tsob.set(str(analisis[11]))
				self.Tinv.set(str(analisis[12]))
				self.Best.set(str(analisis[15]))
				self.Bsit.set(str(analisis[16]))
				self.lbl_stats_inline.config(
					text=(
						f"Bienes: {analisis[12]}  |  Bueno/Nvo: {analisis[2] + analisis[1]}  |  "
						f"Regular: {analisis[3]}  |  Malo/Otros: {analisis[4]}  |  "
						f"Uso: {analisis[5]}  |  Desuso: {analisis[6]}  |  "
						f"Sobr.: {analisis[11]}  |  Falt.: {analisis[10]}"
					)
				)
			self._actualizar_resumen_kpi()
		except Exception as e:
			print(f"Error en iniciar_filtro: {e}")
			if not silencioso:
				mb.showerror(title="Error", message=f"No se pudieron cargar los datos de la ficha [{acta_val}]:\n{e}", parent=self)
		finally:
			self._cargando_ficha_ui = False

	def _match_estado_filtro(self, val: str, filtro: str) -> bool:
		if not filtro or filtro == OPCION_TODOS:
			return True
		u = str(val or "").strip().upper()
		if filtro == "BUENO":
			return u in ("BUENO", "B")
		if filtro == "REGULAR":
			return u in ("REGULAR", "R")
		if filtro == "MALO":
			return u in ("MALO", "M")
		if filtro == "NUEVO":
			return u in ("NUEVO", "N")
		if filtro == "CHATARRA":
			return u in ("CHATARRA", "C", "X")
		if filtro == "RAEE":
			return u in ("RAEE", "A", "Y")
		return u == filtro

	def _match_situacion_filtro(self, val: str, filtro: str) -> bool:
		if not filtro or filtro == OPCION_TODOS:
			return True
		u = str(val or "").strip().upper()
		if filtro == "USO":
			return u in ("USO", "U", "EN USO")
		if filtro == "DESUSO":
			return u in ("DESUSO", "D", "EN DESUSO")
		return u == filtro

	def _poblar_tabla_ficha(self):
		"""Renderiza la tabla de vista previa aplicando filtros de bien, orden y Desuso OCP (4)."""
		for item in self.tree.get_children():
			self.tree.delete(item)

		es_ocp = bool(self.var_custodia_ocp.get())
		inc_sob = bool(self.var_incluir_sobrantes.get())
		f_est = self.var_filtro_estado.get()
		f_sit = self.var_filtro_situacion.get()
		q_bien = self.var_buscar_bien.get().strip().lower()
		ord_map = dict(ORDEN_BIENES_UI)
		ord_k = ord_map.get(self.var_orden_bienes.get(), "item")

		normales = []
		sobrantes = []
		for row in (self._filas_ficha_raw or []):
			if not row:
				continue
			s_idx = row[0]
			if s_idx == 2:
				continue
			if s_idx == 3 and not inc_sob:
				continue
			sit_v = row[12] if len(row) > 12 else ""
			est_v = row[13] if len(row) > 13 else ""
			if not self._match_estado_filtro(est_v, f_est):
				continue
			if not self._match_situacion_filtro(sit_v, f_sit):
				continue
			if q_bien:
				txt_row = " ".join(str(x or "") for x in row[2:15]).lower()
				if q_bien not in txt_row:
					continue
			if s_idx == 3:
				sobrantes.append(row)
			else:
				normales.append(row)

		if ord_k in ("cod_pat", "denominacion", "estado", "situacion"):
			c_idx = {"cod_pat": 3, "denominacion": 4, "situacion": 12, "estado": 13}[ord_k]
			normales.sort(key=lambda r: str(r[c_idx] if len(r) > c_idx else "").upper())
			sobrantes.sort(key=lambda r: str(r[c_idx] if len(r) > c_idx else "").upper())

		def _insertar_fila(num_corr, row, es_sobrante=False):
			vals = list(row[:15])
			while len(vals) < 15:
				vals.append("")
			vals[1] = num_corr
			nota_v = row[15] if len(row) > 15 else ""
			desuso_txt = resolver_situacion_desuso_ocp(
				es_ocp=es_ocp,
				situacion=vals[12],
				estado=vals[13],
				obs=vals[14],
				nota=nota_v,
				es_sobrante=es_sobrante,
			)
			vals.append(desuso_txt)
			tag = "odd" if num_corr % 2 == 1 else "even"
			self.tree.insert("", tk.END, values=vals, tags=(tag,))

		for i, r in enumerate(normales, 1):
			_insertar_fila(i, r, es_sobrante=False)

		if sobrantes:
			sep_vals = [2, "", "--- SOBRANTES ---"] + [""] * 13
			self.tree.insert("", tk.END, values=sep_vals, tags=("sobrante_sep",))
			for i, r in enumerate(sobrantes, 1):
				_insertar_fila(i, r, es_sobrante=True)

		self._actualizar_resumen_kpi()

	# -------------------------------------------------------------------------
	# OPCIONES DE GENERACIÓN, VALIDACIÓN, PDF INDIVIDUAL, LOTE, EXCEL E IMPRESIÓN
	# -------------------------------------------------------------------------
	def _construir_opciones_pdf(self, modo_color: str = "bn", es_lote: bool = False) -> dict:
		ord_map = dict(ORDEN_BIENES_UI)
		opts = {
			"pinv": self.inve.get(),
			"Ndni": self.idni.get(),
			"equi": self.equi.get(),
			"valor": self.ba.get(),
			"fecha": self.fech.get(),
			"inventariadores": self._obtener_lista_actual_inventariadores(),
			"modo_color": modo_color,
			"incluir_sobrantes": bool(self.var_incluir_sobrantes.get()),
			"mostrar_logo": bool(self.var_mostrar_logo.get()),
			"incluir_datos_usuario": bool(self.var_incluir_datos_usu.get()),
			"incluir_consideraciones": bool(self.var_incluir_consid.get()),
			"titulo_personalizado": self.var_titulo_pdf.get().strip(),
			"ordenar_por": ord_map.get(self.var_orden_bienes.get(), "item"),
			"tipo_verificacion": "DIGITAL" if "Digital" in self.var_verificacion.get() else "FISICA",
			"teletrabajo": bool(self.var_teletrabajo.get()),
			"filtro_estado": self.var_filtro_estado.get(),
			"filtro_situacion": self.var_filtro_situacion.get(),
		}
		if es_lote:
			opts["forzar_ocp"] = True if bool(self.var_forzar_ocp_lote.get()) else None
		return opts

	def _validar_datos_para_ficha(self) -> bool:
		advertencias = []
		dni_resp = self.ndni.get().strip()
		if not dni_resp:
			advertencias.append("• DNI del Responsable: vacío (debe tener 8 dígitos).")
		elif not (dni_resp.isdigit() and len(dni_resp) == 8):
			advertencias.append(f"• DNI del Responsable: '{dni_resp}' no tiene 8 dígitos.")

		if bool(self.var_mostrar_logo.get()):
			try:
				from utils.config_utils import ConfigUtils
				cfg_dir = ConfigUtils().load_config()
				logo_p = cfg_dir[1] if (cfg_dir and len(cfg_dir) > 1) else ""
				layout_cfg = cargar_layout_firmas() or {}
				logo_custom = str(layout_cfg.get("logo_path", "") or "").strip()
				logo_eff = logo_custom or logo_p
				if not logo_eff or not os.path.exists(logo_eff):
					advertencias.append("• Logo institucional no encontrado (revise en Firmas y Logo).")
			except Exception:
				pass

		if advertencias:
			return mb.askyesno(
				title="Verificación previa de Ficha",
				message="Se detectaron observaciones antes de generar:\n\n"
				+ "\n".join(advertencias)
				+ "\n\n¿Desea continuar de todas formas?",
				icon="warning",
				parent=self,
			)
		return True

	def acta_inventario(self, modo_color: str = "bn"):
		num_acta = self.acta.get().strip()
		if not num_acta:
			mb.showwarning(title="Atención", message="Seleccione una Ficha antes de generar el PDF.", parent=self)
			return
		if not self._validar_datos_para_ficha():
			return

		sufijo = "_COLOR" if modo_color == "color" else "_BN"
		etiq = "Color Corporativo" if modo_color == "color" else "Blanco y Negro"
		sugerido = generar_nombre_estandar(f"Ficha_Levantamiento{sufijo}", identificador=num_acta, extension="pdf")
		ruta_pdf = solicitar_ruta_guardado(
			tipo="pdf",
			nombre_sugerido=sugerido,
			carpeta_defecto="fichas_inventario",
			parent=self,
			titulo=f"Guardar Ficha N° {num_acta} en PDF ({etiq})",
		)
		if not ruta_pdf:
			return

		try:
			opts = self._construir_opciones_pdf(modo_color=modo_color, es_lote=False)
			pdf_gen = iniciar_reporte(
				n_acta=num_acta,
				direccion=ruta_pdf,
				ndeacta=num_acta,
				usuario_resp=self.usua.get().strip(),
				dni_resp=self.ndni.get().strip(),
				custodia_ocp=bool(self.var_custodia_ocp.get()),
				**opts,
			)
			abrir_archivo_generado(
				pdf_gen or ruta_pdf,
				parent=self,
				mensaje_exito=f"Ficha N° {num_acta} ({etiq}) generada con éxito.",
			)
			self.focus_set()
		except Exception as e:
			mb.showerror(title="Error al generar PDF", message=f"No se pudo generar la ficha:\n{e}", parent=self)
			self.focus_set()

	def _obtener_lista_fichas_para_lote(self) -> list[dict]:
		if not self._seleccion_lote:
			return []
		mapa = {f["acta"]: f for f in self._fichas_base}
		# Mantener el orden visible actual
		en_orden = [f for f in self._fichas_filtradas if f["acta"] in self._seleccion_lote]
		incluidas = {f["acta"] for f in en_orden}
		for a in sorted(self._seleccion_lote):
			if a not in incluidas and a in mapa:
				en_orden.append(mapa[a])
		return en_orden

	def exportar_lote_pdf(self, modo_color: str = "bn"):
		lista = self._obtener_lista_fichas_para_lote()
		if not lista:
			mb.showinfo(
				title="Sin fichas marcadas",
				message="Marque al menos una ficha en la columna 'Sel' (o use 'Solo con bienes' / 'Marcar visibles') para generar un lote.",
				parent=self,
			)
			return

		es_consolidado = "consolidado" in self.var_salida_lote.get().lower()
		etiq = "Color Corporativo" if modo_color == "color" else "Blanco y Negro"
		sufijo = "_COLOR" if modo_color == "color" else "_BN"
		opts = self._construir_opciones_pdf(modo_color=modo_color, es_lote=True)

		if es_consolidado:
			sugerido = generar_nombre_estandar(f"LOTE_{len(lista)}_FICHAS{sufijo}", extension="pdf")
			destino = solicitar_ruta_guardado(
				tipo="pdf",
				nombre_sugerido=sugerido,
				carpeta_defecto="fichas_inventario",
				parent=self,
				titulo=f"Guardar PDF Consolidado de {len(lista)} Fichas ({etiq})",
			)
		else:
			destino = filedialog.askdirectory(
				title=f"Seleccionar carpeta para guardar {len(lista)} Fichas PDF ({etiq})",
				parent=self,
			)

		if not destino:
			return

		# Ventana compacta de progreso
		prog = tk.Toplevel(self)
		prog.title("Generando lote de fichas...")
		prog.configure(bg="#ffffff")
		prog.resizable(False, False)
		prog.geometry("420x120")
		prog.transient(self)
		prog.grab_set()
		lbl_p = tk.Label(prog, text="Preparando generación...", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 9, "bold"))
		lbl_p.pack(padx=16, pady=(16, 8), anchor="w")
		pb = ttk.Progressbar(prog, maximum=len(lista), mode="determinate")
		pb.pack(fill="x", padx=16, pady=(0, 12))
		prog.update()

		def _on_prog(idx, total, acta, ofi):
			lbl_p.config(text=f"Generando ficha {idx}/{total}: N° {acta} — {str(ofi)[:34]}")
			pb["value"] = idx
			prog.update()

		try:
			if es_consolidado:
				out_pdf = generar_fichas_lote_consolidado(lista, destino, opciones_pdf=opts, on_progress=_on_prog)
				prog.destroy()
				abrir_archivo_generado(
					out_pdf,
					parent=self,
					mensaje_exito=f"PDF consolidado ({etiq}) con {len(lista)} fichas generado con éxito.",
				)
			else:
				generados = generar_fichas_lote_carpeta(lista, destino, opciones_pdf=opts, on_progress=_on_prog)
				prog.destroy()
				mb.showinfo(
					title="Lote de Fichas Generado",
					message=f"Se generaron {len(generados)} fichas en PDF ({etiq}) en:\n{destino}",
					parent=self,
				)
				try:
					os.startfile(destino)
				except Exception:
					pass
		except Exception as e:
			try:
				prog.destroy()
			except Exception:
				pass
			mb.showerror(title="Error en generación por lote", message=f"Ocurrió un error al generar el lote:\n{e}", parent=self)

	def exportar_ficha_excel(self):
		num_acta = self.acta.get().strip()
		if not num_acta:
			mb.showwarning(title="Atención", message="Seleccione una ficha para exportar a Excel.", parent=self)
			return
		filas = []
		for iid in self.tree.get_children():
			vals = self.tree.item(iid, "values")
			if vals and str(vals[0]) != "2":
				filas.append(list(vals[1:]))
		if not filas:
			mb.showwarning(title="Sin datos", message=f"La ficha N° {num_acta} no tiene bienes visibles para exportar.", parent=self)
			return
		encabezados = list(self.lista[1:])
		exportar_excel(f"FICHA_{num_acta}", encabezados, filas, parent=self)
		self.focus_set()

	def _cargar_impresoras(self):
		try:
			res = obtener_impresoras_sistema()
			if isinstance(res, tuple):
				impresoras, predeterminada = res
			else:
				impresoras, predeterminada = list(res or []), ""
			cbxs = getattr(self, "_cbxs_impresora", []) or ([self.cbx_impresora] if hasattr(self, "cbx_impresora") else [])
			if not impresoras:
				for cbx in cbxs:
					cbx['values'] = ["(Sin impresoras)"]
				self.impresora_var.set("(Sin impresoras)")
				return
			for cbx in cbxs:
				cbx['values'] = impresoras
			imp_guardada = obtener_impresora_configurada()
			if imp_guardada and imp_guardada in impresoras:
				self.impresora_var.set(imp_guardada)
			elif predeterminada and predeterminada in impresoras:
				self.impresora_var.set(predeterminada)
			else:
				self.impresora_var.set(impresoras[0])
		except Exception as e:
			print(f"[GUI_FICHA][WARN] No se pudieron cargar las impresoras: {e}")

	def filtrar(self):
		"""Filtro clásico por criterio y texto sobre los bienes de la ficha activa."""
		columna = self.crit.get().strip()
		valor = self.camp.get().strip().lower()
		self._poblar_tabla_ficha()
		if not valor:
			return
		col_clean = columna.replace("\n", " ")
		lista_clean = [c.replace("\n", " ") for c in self.lista]
		col_idx = lista_clean.index(col_clean) if col_clean in lista_clean else 4
		coinciden = []
		for item in self.tree.get_children():
			vals = self.tree.item(item, "values")
			if col_idx < len(vals) and valor in str(vals[col_idx]).lower():
				coinciden.append(tuple(vals))
		for item in self.tree.get_children():
			self.tree.delete(item)
		for idx, vals in enumerate(coinciden, 1):
			tag = "odd" if idx % 2 == 1 else "even"
			self.tree.insert("", tk.END, values=vals, tags=(tag,))
		self.lbl_total.config(
			text=f"Ficha {self.acta.get().strip()}: {len(coinciden):,} encontrados  |  Lote: {len(self._seleccion_lote):,} marcadas"
		)

	def _al_seleccionar_impresora(self, _event=None):
		sel = self.impresora_var.get().strip()
		if sel and sel != "(Sin impresoras)":
			try:
				guardar_impresora_configurada(sel)
			except Exception as e:
				print(f"[GUI_FICHA][WARN] Error al guardar impresora: {e}")

	def imprimir_ficha(self):
		imp_activa = self.impresora_var.get().strip()
		if not imp_activa or imp_activa == "(Sin impresoras)":
			mb.showwarning(
				title="Impresora no detectada",
				message="No se detectó ninguna impresora activa en el sistema.",
				parent=self,
			)
			return

		lote = self._obtener_lista_fichas_para_lote()
		if len(lote) > 1:
			usar_lote = mb.askyesnocancel(
				title="Impresión de Fichas",
				message=(
					f"Tiene {len(lote)} fichas marcadas en el lote.\n\n"
					f"• Sí: Imprimir las {len(lote)} fichas marcadas\n"
					f"• No: Imprimir solo la ficha activa (N° {self.acta.get().strip()})\n"
					f"• Cancelar: Abortar\n\n"
					f"Impresora: {imp_activa}"
				),
				parent=self,
			)
			if usar_lote is None:
				return
			if usar_lote:
				try:
					temp_dir = os.path.abspath("fichas_inventario")
					os.makedirs(temp_dir, exist_ok=True)
					tmp_merged = os.path.join(temp_dir, "_temp_print_lote_fichas.pdf")
					opts = self._construir_opciones_pdf(modo_color=self.var_modo_pdf.get(), es_lote=True)
					generar_fichas_lote_consolidado(lote, tmp_merged, opciones_pdf=opts)
					_enviar_pdf_a_impresora(tmp_merged, impresora=imp_activa)
					mb.showinfo(
						title="Impresión enviada",
						message=f"Se envió el lote de {len(lote)} fichas a la impresora:\n'{imp_activa}'.",
						parent=self,
					)
				except Exception as e:
					mb.showerror(title="Error de Impresión", message=f"No se pudo imprimir el lote:\n{e}", parent=self)
				return

		num_acta = self.acta.get().strip()
		if not num_acta:
			mb.showwarning(title="Atención", message="Seleccione una ficha antes de imprimir.", parent=self)
			return
		if not self._validar_datos_para_ficha():
			return

		if not mb.askyesno(
			title="Confirmar Impresión",
			message=f"¿Desea enviar la Ficha N° {num_acta} a imprimir?\n\nImpresora destino:\n'{imp_activa}'",
			parent=self,
		):
			return

		try:
			temp_dir = os.path.abspath("fichas_inventario")
			os.makedirs(temp_dir, exist_ok=True)
			temp_pdf = os.path.join(temp_dir, f"_temp_print_acta_{num_acta}.pdf")
			opts = self._construir_opciones_pdf(modo_color=self.var_modo_pdf.get(), es_lote=False)
			pdf_gen = iniciar_reporte(
				n_acta=num_acta,
				direccion=temp_pdf,
				ndeacta=num_acta,
				usuario_resp=self.usua.get().strip(),
				dni_resp=self.ndni.get().strip(),
				custodia_ocp=bool(self.var_custodia_ocp.get()),
				**opts,
			)
			_enviar_pdf_a_impresora(pdf_gen or temp_pdf, impresora=imp_activa)
			mb.showinfo(
				title="Impresión enviada",
				message=f"La Ficha N° {num_acta} fue enviada con éxito a:\n'{imp_activa}'.",
				parent=self,
			)
			self.focus_set()
		except Exception as e:
			mb.showerror(title="Error de Impresión", message=f"No se pudo imprimir la ficha:\n{e}", parent=self)
			self.focus_set()

	def mostrar_datos_(self, *args):
		try:
			curActa = self.tree.focus()
			if not curActa:
				return
			vnb = self.tree.item(curActa).get("values", [])
			if not vnb or len(vnb) < 3 or str(vnb[0]) == "2":
				return
			dato = str(vnb[2] or "").strip()
			if not dato:
				return
			ventana_detalles = Window_detalles(
				codigo=dato,
				es_ocp=bool(self.var_custodia_ocp.get()),
			)
			ventana_detalles.wait_window(ventana_detalles)
			self.focus_set()
			self.after(50, lambda: self.iniciar_filtro(silencioso=True))
		except Exception as e:
			self.focus_set()
			print(e)

	def actualizar_entry(self, event=None):
		try:
			nom_sel = self.inve.get().strip()
			resultado = select_inventariador(nom_sel)
			if resultado and len(resultado) >= 2:
				dni_val = str(resultado[0] or "").strip()
				eq_val = str(resultado[1] or "").strip()
				self.idni.set(dni_val)
				self.equi.set(eq_val)
				self.inventariadores_seleccionados = [{"nombre": nom_sel, "dni": dni_val, "equipo": eq_val}]
				guardar_inventariadores_seleccionados(self.inventariadores_seleccionados)
				for btn in getattr(self, "_btns_sel_inv", []):
					try:
						btn.configure(text="Seleccionar (1)")
					except Exception:
						pass
		except Exception as e:
			print(f"Error en actualizar_entry: {e}")

	def _obtener_lista_actual_inventariadores(self):
		nombres_txt = [n.strip() for n in self.inve.get().split("/") if n.strip()]
		dnis_txt = [d.strip() for d in self.idni.get().split("/")]
		eq_txt = self.equi.get().strip()
		if nombres_txt:
			return [
				{"nombre": nom, "dni": dnis_txt[idx] if idx < len(dnis_txt) else "", "equipo": eq_txt}
				for idx, nom in enumerate(nombres_txt)
			]
		return self.inventariadores_seleccionados or []

	def _al_cambiar_dni_usuario(self, _event=None):
		dni_val = self.ndni.get().strip()
		if len(dni_val) >= 8:
			nom_encontrado = buscar_nombre_por_dni(dni_val)
			if nom_encontrado:
				self.usua.set(nom_encontrado)

	def _guardar_dnis_editados(self, mostrar_aviso=False):
		try:
			dni_val = self.ndni.get().strip()
			nom_val = self.usua.get().strip()
			if not nom_val and dni_val:
				nom_encontrado = buscar_nombre_por_dni(dni_val)
				if nom_encontrado:
					nom_val = nom_encontrado
					self.usua.set(nom_val)

			lista_inv = self._obtener_lista_actual_inventariadores()
			self.inventariadores_seleccionados = lista_inv
			actualizar_dni_desde_ficha(
				n_acta=self.acta.get().strip(),
				dni_resp=dni_val,
				nombre_resp=nom_val,
				lista_inventariadores=lista_inv,
			)
			if mostrar_aviso:
				mb.showinfo(
					title="DNI Actualizado",
					message="El número de DNI ha sido actualizado y guardado.",
					parent=self,
				)
		except Exception as e:
			print(f"[GUI_FICHA][WARN] Error al guardar DNI editado: {e}")

	def abrir_selector_inventariadores(self):
		"""Abre una ventana modal para elegir 1, 2, 3 o más inventariadores desde la tabla `users` (estándar = 2)."""
		usuarios_db = listar_usuarios_inventariadores()
		if not usuarios_db:
			mb.showwarning(
				title="Sin usuarios registrados",
				message="No se encontraron inventariadores en la tabla 'users'.\nEjecute la sincronización o registre un usuario.",
				parent=self,
			)
			return

		win = tk.Toplevel(self)
		win.title("Seleccionar Personal Inventariador (users)")
		win.geometry("620x460")
		win.minsize(560, 380)
		win.configure(bg="#f8fafc")
		win.transient(self)
		win.grab_set()

		# Centrar respecto a la ventana padre
		win.update_idletasks()
		x = self.winfo_rootx() + (self.winfo_width() - 620) // 2
		y = self.winfo_rooty() + (self.winfo_height() - 460) // 2
		win.geometry(f"620x460+{max(0, x)}+{max(0, y)}")

		header = tk.Frame(win, bg="#ffffff", padx=14, pady=10, highlightbackground="#e2e8f0", highlightthickness=1)
		header.pack(fill="x", padx=12, pady=(12, 8))

		tk.Label(
			header,
			text="👷 Seleccione los Inventariadores que saldrán en la Ficha PDF",
			font=("Segoe UI", 10, "bold"),
			bg="#ffffff",
			fg="#0f172a",
			anchor="w",
		).pack(fill="x")

		tk.Label(
			header,
			text="El estándar es 2 inventariadores, pero puede marcar 1, 2, 3 o más según la tabla de usuarios (users). También puede editar su DNI.",
			font=("Segoe UI", 8),
			bg="#ffffff",
			fg="#64748b",
			anchor="w",
		).pack(fill="x", pady=(2, 0))

		# Barra de selección rápida (1, 2 Estándar, 3, Todos, Limpiar)
		f_quick = tk.Frame(win, bg="#f8fafc")
		f_quick.pack(fill="x", padx=12, pady=(0, 6))

		tk.Label(f_quick, text="Selección rápida:", font=("Segoe UI", 8, "bold"), bg="#f8fafc", fg="#475569").pack(side="left", padx=(2, 6))

		# Contenedor con scroll para las filas de usuarios
		f_list_card = tk.Frame(win, bg="#ffffff", highlightbackground="#e2e8f0", highlightthickness=1)
		f_list_card.pack(fill="both", expand=True, padx=12, pady=(0, 8))

		canvas = tk.Canvas(f_list_card, bg="#ffffff", highlightthickness=0)
		scrollbar = ttk.Scrollbar(f_list_card, orient="vertical", command=canvas.yview)
		f_rows = tk.Frame(canvas, bg="#ffffff")

		f_rows.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
		canvas.create_window((0, 0), window=f_rows, anchor="nw")
		canvas.configure(yscrollcommand=scrollbar.set)

		canvas.pack(side="left", fill="both", expand=True, padx=6, pady=6)
		scrollbar.pack(side="right", fill="y")

		# Encabezados de la lista
		tk.Label(f_rows, text="Incluir", font=("Segoe UI", 8, "bold"), bg="#f1f5f9", fg="#334155", width=8, pady=4).grid(row=0, column=0, padx=2, pady=(0, 4), sticky="ew")
		tk.Label(f_rows, text="Nombre del Inventariador (users)", font=("Segoe UI", 8, "bold"), bg="#f1f5f9", fg="#334155", width=34, anchor="w", padx=6, pady=4).grid(row=0, column=1, padx=2, pady=(0, 4), sticky="ew")
		tk.Label(f_rows, text="DNI", font=("Segoe UI", 8, "bold"), bg="#f1f5f9", fg="#334155", width=15, pady=4).grid(row=0, column=2, padx=2, pady=(0, 4), sticky="ew")
		tk.Label(f_rows, text="Rol / Equipo", font=("Segoe UI", 8, "bold"), bg="#f1f5f9", fg="#334155", width=16, pady=4).grid(row=0, column=3, padx=2, pady=(0, 4), sticky="ew")

		actuales = self._obtener_lista_actual_inventariadores()
		mapa_actual = {str(x.get("nombre") or "").strip().upper(): x for x in actuales}

		filas_widgets = []
		lbl_resumen = tk.Label(f_quick, text="", font=("Segoe UI", 8, "bold"), bg="#f8fafc", fg="#2563eb")

		def _actualizar_contador():
			n_sel = sum(1 for item in filas_widgets if item["var_chk"].get() == 1)
			lbl_resumen.config(text=f"Seleccionados: {n_sel}")

		for idx, u in enumerate(usuarios_db, start=1):
			nom_u = u["nombre"]
			clave = nom_u.upper()
			esta_marcado = 1 if clave in mapa_actual else 0
			dni_inicial = mapa_actual[clave].get("dni") if (clave in mapa_actual and mapa_actual[clave].get("dni")) else u.get("dni", "")
			eq_inicial = mapa_actual[clave].get("equipo") if (clave in mapa_actual and mapa_actual[clave].get("equipo")) else u.get("equipo", "")

			var_chk = tk.IntVar(value=esta_marcado)
			var_dni = tk.StringVar(value=dni_inicial)
			var_eq = tk.StringVar(value=eq_inicial)

			chk = ttk.Checkbutton(f_rows, variable=var_chk, command=_actualizar_contador)
			chk.grid(row=idx, column=0, padx=4, pady=3)

			lbl_nom = tk.Label(f_rows, text=nom_u, font=("Segoe UI", 9), bg="#ffffff", fg="#0f172a", anchor="w")
			lbl_nom.grid(row=idx, column=1, padx=4, pady=3, sticky="w")

			etr_dni = ttk.Entry(f_rows, textvariable=var_dni, width=15, justify="center")
			etr_dni.grid(row=idx, column=2, padx=4, pady=3)

			etr_eq = ttk.Entry(f_rows, textvariable=var_eq, width=16, justify="center")
			etr_eq.grid(row=idx, column=3, padx=4, pady=3)

			filas_widgets.append({
				"id": u.get("id"),
				"nombre": nom_u,
				"var_chk": var_chk,
				"var_dni": var_dni,
				"var_eq": var_eq,
			})

		def _marcar_primeros(cantidad):
			for i, item in enumerate(filas_widgets):
				item["var_chk"].set(1 if i < cantidad else 0)
			_actualizar_contador()

		ttk.Button(f_quick, text="1 Inv.", width=7, command=lambda: _marcar_primeros(1)).pack(side="left", padx=2)
		ttk.Button(f_quick, text="2 Inv. (Estándar)", width=15, command=lambda: _marcar_primeros(2)).pack(side="left", padx=2)
		ttk.Button(f_quick, text="3 Inv.", width=7, command=lambda: _marcar_primeros(3)).pack(side="left", padx=2)
		ttk.Button(f_quick, text="Todos", width=7, command=lambda: _marcar_primeros(len(filas_widgets))).pack(side="left", padx=2)
		ttk.Button(f_quick, text="Limpiar", width=8, command=lambda: _marcar_primeros(0)).pack(side="left", padx=2)
		lbl_resumen.pack(side="right", padx=4)

		_actualizar_contador()

		f_footer = tk.Frame(win, bg="#f8fafc")
		f_footer.pack(fill="x", padx=12, pady=(0, 12))

		def _aplicar():
			seleccionados = []
			for item in filas_widgets:
				if item["var_chk"].get() == 1:
					seleccionados.append({
						"id": item["id"],
						"nombre": item["nombre"],
						"dni": item["var_dni"].get().strip(),
						"equipo": item["var_eq"].get().strip(),
					})
			if not seleccionados:
				mb.showwarning(
					title="Atención",
					message="Seleccione al menos 1 inventariador para la ficha.",
					parent=win,
				)
				return

			self.inventariadores_seleccionados = seleccionados
			guardar_inventariadores_seleccionados(seleccionados)
			self._refrescar_vista_inventariadores()
			win.destroy()

		ttk.Button(f_footer, text="Cancelar", command=win.destroy).pack(side="right", padx=(6, 0))
		ttk.Button(f_footer, text="✅ Aplicar y Guardar Selección", command=_aplicar).pack(side="right")
		ttk.Button(
			f_footer,
			text="✍️ Posicionar Firmas (Arrastrar y Soltar)",
			command=lambda: (_aplicar(), self.abrir_disenador_firmas()),
		).pack(side="left")

	def abrir_disenador_firmas(self):
		"""
		Abre un lienzo visual interactivo (Drag & Drop) de la hoja A4 Horizontal completa (841.89 x 595.27 pt)
		para arrastrar y soltar libremente tanto la posición del LOGO superior como la de las FIRMAS al pie,
		además de configurar márgenes moderados y opciones de marca (Opción A y B).
		"""
		from tkinter import filedialog
		from PIL import Image, ImageTk
		from utils.config_utils import ConfigUtils

		PDF_W = 841.89
		PDF_H = 595.27
		CANVAS_W = 842
		CANVAS_H = 485
		PDF_Y_MAX_VISIBLE = PDF_H

		win = tk.Toplevel(self)
		win.title("🎨 Diseñador Visual de Ficha PDF: Posición de Logo, Firmas, Márgenes y Empresa")
		
		# Adaptar tamaño dinámicamente a la resolución de la pantalla (laptops pequeñas, escalados de pantalla)
		sw = win.winfo_screenwidth()
		sh = win.winfo_screenheight()
		w = min(1000, max(760, sw - 40))
		h = min(760, max(460, sh - 70))
		x = max(0, (sw - w) // 2)
		y = max(0, (sh - h) // 2)
		win.geometry(f"{w}x{h}+{x}+{y}")
		win.minsize(min(760, sw - 20), min(450, sh - 50))
		win.resizable(True, True)
		win.configure(bg="#f8fafc")
		win.grab_set()

		cfg_actual = cargar_layout_firmas()
		incluir_usu_var = tk.BooleanVar(value=bool(cfg_actual.get("incluir_datos_usuario", False)))
		snap_guia_var = tk.BooleanVar(value=True)
		ancho_linea_var = tk.IntVar(value=int(cfg_actual.get("line_width", 145) or 145))

		# Variables para Logo y los 4 Márgenes Personalizables (Izq, Der, Sup, Inf)
		mostrar_logo_var = tk.BooleanVar(value=bool(cfg_actual.get("mostrar_logo", True)))
		logo_x_init = float(cfg_actual.get("logo_x", 34.0) if cfg_actual.get("logo_x") is not None else 34.0)
		logo_y_init = float(cfg_actual.get("logo_y", 536.0) if cfg_actual.get("logo_y") is not None else 536.0)
		logo_h_var = tk.IntVar(value=int(float(cfg_actual.get("logo_height", 46) or 46)))

		def_mx = int(float(cfg_actual.get("margin_x", 32) or 32))
		margin_left_var = tk.IntVar(value=int(float(cfg_actual.get("margin_left", def_mx) or def_mx)))
		margin_right_var = tk.IntVar(value=int(float(cfg_actual.get("margin_right", def_mx) or def_mx)))
		margin_top_var = tk.IntVar(value=int(float(cfg_actual.get("margin_top", 24) or 24)))
		margin_bottom_var = tk.IntVar(value=int(float(cfg_actual.get("margin_bottom", 88) or 88)))

		logo_cfg_path = str(cfg_actual.get("logo_path", "") or "").strip()
		if not logo_cfg_path:
			try:
				cfg_ini = ConfigUtils().load_config()
				logo_cfg_path = cfg_ini[1] if (cfg_ini and len(cfg_ini) > 1) else ""
			except Exception:
				logo_cfg_path = ""
		logo_path_var = tk.StringVar(value=logo_cfg_path)

		logo_state = {
			"x": max(10.0, min(PDF_W - 60.0, logo_x_init)),
			"y": max(40.0, min(PDF_H - 25.0, logo_y_init)),
			"aspect": 2.2,
			"tk_img": None,
		}

		def _recargar_miniatura_logo():
			p = logo_path_var.get().strip()
			logo_state["tk_img"] = None
			if p and os.path.exists(p):
				try:
					with Image.open(p) as im:
						if im.height > 0:
							logo_state["aspect"] = max(0.5, min(6.0, im.width / float(im.height)))
						h_pdf = max(18, int(logo_h_var.get() or 46))
						w_pdf = h_pdf * logo_state["aspect"]
						w_cv = max(24, int((w_pdf / PDF_W) * CANVAS_W))
						h_cv = max(16, int((h_pdf / PDF_H) * CANVAS_H))
						im_resized = im.copy().resize((w_cv, h_cv), Image.Resampling.BILINEAR)
						logo_state["tk_img"] = ImageTk.PhotoImage(im_resized)
				except Exception:
					logo_state["tk_img"] = None

		_recargar_miniatura_logo()

		# Variables para Opción A (Pie de página) y Opción B (Equipo de Trabajo + Firma Inventariador)
		mostrar_emp_equipo_var = tk.BooleanVar(value=bool(cfg_actual.get("mostrar_empresa_equipo", True)))
		mostrar_emp_firma_var = tk.BooleanVar(value=bool(cfg_actual.get("mostrar_empresa_firma", True)))
		nombre_emp_var = tk.StringVar(
			value=str(cfg_actual.get("nombre_empresa", "ACONTAR S.A.C.") or "ACONTAR S.A.C.")
		)
		mostrar_emp_pie_var = tk.BooleanVar(value=bool(cfg_actual.get("mostrar_empresa_pie", True)))
		texto_pie_var = tk.StringVar(
			value=str(
				cfg_actual.get(
					"texto_pie_empresa",
					"Servicio de Toma de Inventario Físico — ACONTAR ESPECIALISTAS CONTABLES S.A.C.",
				)
				or "Servicio de Toma de Inventario Físico — ACONTAR ESPECIALISTAS CONTABLES S.A.C."
			)
		)

		coords_status_var = tk.StringVar(
			value="💡 Arrastre el 🖼️ LOGO (arriba) o cualquier ✍️ FIRMA (abajo) con el mouse para personalizar su ubicación en la Ficha."
		)

		# Encabezado e instrucciones
		header = tk.Frame(win, bg="#ffffff", padx=14, pady=6, highlightbackground="#e2e8f0", highlightthickness=1)
		header.pack(fill="x", padx=12, pady=(8, 4))

		tk.Label(
			header,
			text="🎨 Personalizar Posición del Logo, Firmas (Drag & Drop), Márgenes Moderados y Marca de Empresa",
			font=("Segoe UI", 10, "bold"),
			bg="#ffffff",
			fg="#0f172a",
			anchor="w",
		).pack(fill="x")

		tk.Label(
			header,
			text="Arrastre con el mouse el cuadro del LOGO en el encabezado o los bloques de FIRMAS al pie de la hoja A4.",
			font=("Segoe UI", 8),
			bg="#ffffff",
			fg="#64748b",
			anchor="w",
		).pack(fill="x", pady=(1, 0))

		# Panel de Personalización de Empresa (Opción A y Opción B) + Logo y Márgenes
		brand_frame = tk.LabelFrame(
			win,
			text=" 🏢 Empresa Consultora (Opción A y B), Logo Institucional y Márgenes de Ficha ",
			bg="#ffffff",
			fg="#0f172a",
			font=("Segoe UI", 8, "bold"),
			padx=10,
			pady=4,
		)
		brand_frame.pack(fill="x", padx=12, pady=(0, 4))
		brand_frame.columnconfigure(3, weight=1)

		# Fila 0: Opción B (En Firma de Inventariador)
		tk.Label(
			brand_frame,
			text="Opción B:",
			bg="#ffffff",
			fg="#1d4ed8",
			font=("Segoe UI", 8, "bold"),
		).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=1)

		tk.Checkbutton(
			brand_frame,
			text="Mostrar Empresa en Firma 'Personal Inventariador'",
			variable=mostrar_emp_firma_var,
			command=lambda: _reconstruir_bloques(usar_posiciones_actuales=True),
			bg="#ffffff",
			fg="#334155",
			font=("Segoe UI", 8),
		).grid(row=0, column=1, columnspan=2, sticky="w", padx=(0, 8), pady=1)

		box_emp_b = tk.Frame(brand_frame, bg="#ffffff")
		box_emp_b.grid(row=0, column=3, sticky="ew", pady=1)
		tk.Label(box_emp_b, text="Nombre Empresa:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(
			side="left", padx=(0, 4)
		)
		etr_emp_b = ttk.Entry(box_emp_b, textvariable=nombre_emp_var, font=("Segoe UI", 8))
		etr_emp_b.pack(side="left", fill="x", expand=True)
		etr_emp_b.bind("<KeyRelease>", lambda _e: _reconstruir_bloques(usar_posiciones_actuales=True))

		# Fila 1: Opción A (Leyenda en el pie de página)
		tk.Label(
			brand_frame,
			text="Opción A:",
			bg="#ffffff",
			fg="#059669",
			font=("Segoe UI", 8, "bold"),
		).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=1)

		tk.Checkbutton(
			brand_frame,
			text="Mostrar leyenda en el Pie de Página",
			variable=mostrar_emp_pie_var,
			command=lambda: _redibujar_lienzo(),
			bg="#ffffff",
			fg="#334155",
			font=("Segoe UI", 8),
		).grid(row=1, column=1, columnspan=2, sticky="w", padx=(0, 8), pady=1)

		box_emp_a = tk.Frame(brand_frame, bg="#ffffff")
		box_emp_a.grid(row=1, column=3, sticky="ew", pady=1)
		tk.Label(box_emp_a, text="Texto Pie de Pág.:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8, "bold")).pack(
			side="left", padx=(0, 4)
		)
		etr_emp_a = ttk.Entry(box_emp_a, textvariable=texto_pie_var, font=("Segoe UI", 8))
		etr_emp_a.pack(side="left", fill="x", expand=True)
		etr_emp_a.bind("<KeyRelease>", lambda _e: _redibujar_lienzo())

		# Fila 2: Controles de Logo y Personalización de los 4 Márgenes (Izq, Der, Sup, Inf)
		tk.Label(
			brand_frame,
			text="Logo y Márgenes:",
			bg="#ffffff",
			fg="#7c3aed",
			font=("Segoe UI", 8, "bold"),
		).grid(row=2, column=0, sticky="w", padx=(0, 6), pady=(3, 1))

		row_logo_ctrl = tk.Frame(brand_frame, bg="#ffffff")
		row_logo_ctrl.grid(row=2, column=1, columnspan=3, sticky="ew", pady=(3, 1))

		tk.Checkbutton(
			row_logo_ctrl,
			text="Mostrar Logo",
			variable=mostrar_logo_var,
			command=lambda: _redibujar_lienzo(),
			bg="#ffffff",
			fg="#334155",
			font=("Segoe UI", 8, "bold"),
		).pack(side="left", padx=(0, 6))

		def _al_cambiar_tam_logo():
			_recargar_miniatura_logo()
			_redibujar_lienzo()

		tk.Label(row_logo_ctrl, text="Alto Logo:", bg="#ffffff", fg="#475569", font=("Segoe UI", 8)).pack(side="left", padx=(0, 2))
		spn_logo_h = ttk.Spinbox(
			row_logo_ctrl,
			from_=18,
			to=120,
			textvariable=logo_h_var,
			width=4,
			command=_al_cambiar_tam_logo,
		)
		spn_logo_h.pack(side="left", padx=(0, 6))
		spn_logo_h.bind("<Return>", lambda _e: _al_cambiar_tam_logo())

		def _seleccionar_archivo_logo():
			archivo = filedialog.askopenfilename(
				title="Seleccionar Imagen de Logo para la Ficha",
				filetypes=[("Imágenes", "*.png;*.jpg;*.jpeg;*.bmp"), ("Todos los archivos", "*.*")],
				parent=win,
			)
			if archivo:
				logo_path_var.set(archivo)
				_recargar_miniatura_logo()
				_redibujar_lienzo()

		ttk.Button(row_logo_ctrl, text="📂 Cambiar Logo", command=_seleccionar_archivo_logo).pack(side="left", padx=(0, 10))

		# Controles dedicados para personalizar los 4 márgenes (también arrastrables en el lienzo)
		tk.Label(row_logo_ctrl, text="📏 Márgenes (pt) ➔ Izq:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 2))
		spn_ml = ttk.Spinbox(
			row_logo_ctrl,
			from_=14,
			to=85,
			textvariable=margin_left_var,
			width=4,
			command=lambda: _redibujar_lienzo(),
		)
		spn_ml.pack(side="left", padx=(0, 5))
		spn_ml.bind("<Return>", lambda _e: _redibujar_lienzo())

		tk.Label(row_logo_ctrl, text="Der:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 2))
		spn_mr = ttk.Spinbox(
			row_logo_ctrl,
			from_=14,
			to=85,
			textvariable=margin_right_var,
			width=4,
			command=lambda: _redibujar_lienzo(),
		)
		spn_mr.pack(side="left", padx=(0, 5))
		spn_mr.bind("<Return>", lambda _e: _redibujar_lienzo())

		tk.Label(row_logo_ctrl, text="Sup:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 2))
		spn_mt = ttk.Spinbox(
			row_logo_ctrl,
			from_=12,
			to=85,
			textvariable=margin_top_var,
			width=4,
			command=lambda: _redibujar_lienzo(),
		)
		spn_mt.pack(side="left", padx=(0, 5))
		spn_mt.bind("<Return>", lambda _e: _redibujar_lienzo())

		tk.Label(row_logo_ctrl, text="Inf:", bg="#ffffff", fg="#0f172a", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 2))
		spn_mb = ttk.Spinbox(
			row_logo_ctrl,
			from_=60,
			to=220,
			textvariable=margin_bottom_var,
			width=4,
			command=lambda: _redibujar_lienzo(),
		)
		spn_mb.pack(side="left", padx=(0, 4))
		spn_mb.bind("<Return>", lambda _e: _redibujar_lienzo())

		# Barra de herramientas rápidas
		toolbar = tk.Frame(win, bg="#ffffff", padx=10, pady=4, highlightbackground="#e2e8f0", highlightthickness=1)
		toolbar.pack(fill="x", padx=12, pady=(0, 4))

		# Barra inferior fija (Sticky Footer): se empaqueta abajo ANTES que el lienzo para garantizar
		# que los botones de Guardar, Cancelar y Estado NUNCA se oculten en pantallas pequeñas.
		footer = tk.Frame(win, bg="#f8fafc")
		footer.pack(fill="x", side="bottom", padx=12, pady=(2, 6))

		tk.Label(
			footer,
			textvariable=coords_status_var,
			bg="#f8fafc",
			fg="#1e40af",
			font=("Segoe UI", 8, "bold"),
			anchor="w",
		).pack(side="left", fill="x", expand=True)

		def _construir_dict_guardar():
			pos_dict = {b["key"]: {"x": b["x"], "y": b["y"]} for b in bloques_estado}
			ml_val = int(margin_left_var.get() or 32)
			mr_val = int(margin_right_var.get() or 32)
			return {
				"positions": pos_dict,
				"incluir_datos_usuario": bool(incluir_usu_var.get()),
				"line_width": int(ancho_linea_var.get() or 145),
				"font_size": 8,
				"mostrar_empresa_equipo": bool(mostrar_emp_equipo_var.get()),
				"mostrar_empresa_firma": bool(mostrar_emp_firma_var.get()),
				"nombre_empresa": nombre_emp_var.get().strip(),
				"mostrar_empresa_pie": bool(mostrar_emp_pie_var.get()),
				"texto_pie_empresa": texto_pie_var.get().strip(),
				"mostrar_logo": bool(mostrar_logo_var.get()),
				"logo_x": round(float(logo_state["x"]), 1),
				"logo_y": round(float(logo_state["y"]), 1),
				"logo_height": int(logo_h_var.get() or 46),
				"logo_path": logo_path_var.get().strip(),
				"margin_x": ml_val,
				"margin_left": ml_val,
				"margin_right": mr_val,
				"margin_top": int(margin_top_var.get() or 24),
				"margin_bottom": int(margin_bottom_var.get() or 88),
			}

		def _vista_previa_pdf():
			guardar_layout_firmas(_construir_dict_guardar())
			num_acta = self.acta.get().strip() or "1"
			try:
				temp_dir = os.path.abspath("fichas_inventario")
				os.makedirs(temp_dir, exist_ok=True)
				preview_pdf = os.path.join(temp_dir, f"_preview_firmas_acta_{num_acta}.pdf")
				iniciar_reporte(
					num_acta,
					preview_pdf,
					self.inve.get(),
					self.idni.get(),
					self.equi.get(),
					self.ba.get(),
					self.fech.get(),
					num_acta,
					inventariadores=lista_invs,
					usuario_resp=self.usua.get().strip(),
					dni_resp=self.ndni.get().strip(),
				)
				if os.path.exists(preview_pdf):
					os.startfile(preview_pdf)
			except Exception as e:
				mb.showerror("Error en Vista Previa", str(e), parent=win)

		def _guardar_y_cerrar():
			if guardar_layout_firmas(_construir_dict_guardar()):
				win.destroy()
				mb.showinfo(
					"Diseño Guardado",
					"La posición personalizada del logo, los márgenes moderados y las firmas se han guardado y se aplicarán al generar o imprimir las Fichas PDF.",
					parent=self,
				)

		ttk.Button(footer, text="Cancelar", command=win.destroy).pack(side="right", padx=(6, 0))
		ttk.Button(footer, text="💾 Guardar Diseño (Logo, Márgenes y Firmas)", command=_guardar_y_cerrar).pack(side="right", padx=6)
		ttk.Button(footer, text="👁️ Vista Previa en PDF", command=_vista_previa_pdf).pack(side="right", padx=6)

		# Lienzo visual con barras de desplazamiento horizontal y vertical (Scrollbars)
		canvas_wrap = tk.Frame(win, bg="#cbd5e1", bd=1, relief="solid")
		canvas_wrap.pack(fill="both", expand=True, padx=12, pady=(0, 4))
		canvas_wrap.rowconfigure(0, weight=1)
		canvas_wrap.columnconfigure(0, weight=1)

		cv = tk.Canvas(
			canvas_wrap,
			width=CANVAS_W,
			height=CANVAS_H,
			scrollregion=(0, 0, CANVAS_W, CANVAS_H),
			bg="#ffffff",
			highlightthickness=0,
			cursor="hand2",
		)
		sb_v = ttk.Scrollbar(canvas_wrap, orient="vertical", command=cv.yview)
		sb_h = ttk.Scrollbar(canvas_wrap, orient="horizontal", command=cv.xview)
		cv.configure(xscrollcommand=sb_h.set, yscrollcommand=sb_v.set)

		cv.grid(row=0, column=0, sticky="nsew")
		sb_v.grid(row=0, column=1, sticky="ns")
		sb_h.grid(row=1, column=0, sticky="ew")

		# Soporte de rueda de ratón (MouseWheel): vertical normal y horizontal con Shift
		def _on_mousewheel(event):
			if event.state & 0x0001:  # Shift presionado -> scroll horizontal
				cv.xview_scroll(int(-1 * (event.delta / 120)), "units")
			else:
				cv.yview_scroll(int(-1 * (event.delta / 120)), "units")

		cv.bind("<MouseWheel>", _on_mousewheel)

		# Conversión entre coordenadas PDF (x: 0..841.89, y: 0..595.27 desde el borde inferior) y Canvas (0..842, 0..485)
		def pdf_to_canvas(px: float, py: float) -> tuple[float, float]:
			cx = (px / PDF_W) * CANVAS_W
			cy = CANVAS_H - (py / PDF_Y_MAX_VISIBLE) * CANVAS_H
			return cx, cy

		def canvas_to_pdf(cx: float, cy: float, is_logo: bool = False) -> tuple[float, float]:
			px = (cx / CANVAS_W) * PDF_W
			py = ((CANVAS_H - cy) / CANVAS_H) * PDF_Y_MAX_VISIBLE
			if is_logo:
				h_l = max(18.0, float(logo_h_var.get() or 46.0))
				w_l = h_l * logo_state["aspect"]
				px = max(8.0, min(PDF_W - w_l - 8.0, px))
				py = max(25.0, min(PDF_H - h_l - 6.0, py))
			else:
				px = max(65.0, min(PDF_W - 65.0, px))
				py = max(32.0, min(250.0, py))
			return round(px, 1), round(py, 1)

		lista_invs = self._obtener_lista_actual_inventariadores()
		bloques_estado = []

		def _reconstruir_bloques(usar_posiciones_actuales=True):
			pos_map = {}
			if usar_posiciones_actuales and bloques_estado:
				for b in bloques_estado:
					pos_map[b["key"]] = {"x": b["x"], "y": b["y"]}
			elif isinstance(cfg_actual.get("positions"), dict):
				pos_map = dict(cfg_actual["positions"])

			temp_cfg = {
				"positions": pos_map,
				"incluir_datos_usuario": incluir_usu_var.get(),
				"line_width": ancho_linea_var.get(),
				"mostrar_empresa_equipo": mostrar_emp_equipo_var.get(),
				"mostrar_empresa_firma": mostrar_emp_firma_var.get(),
				"nombre_empresa": nombre_emp_var.get().strip(),
				"mostrar_empresa_pie": mostrar_emp_pie_var.get(),
				"texto_pie_empresa": texto_pie_var.get().strip(),
			}
			nuevos = construir_items_firma(
				responsable=self.usua.get().strip(),
				dni_resp=self.ndni.get().strip(),
				lista_inventariadores=lista_invs,
				layout_cfg=temp_cfg,
			)
			bloques_estado.clear()
			bloques_estado.extend(nuevos)
			_redibujar_lienzo()

		drag_data = {"target": None, "active_idx": None, "offset_x": 0.0, "offset_y": 0.0}

		def _obtener_caja_logo_canvas():
			h_pdf = max(18.0, float(logo_h_var.get() or 46.0))
			w_pdf = h_pdf * logo_state["aspect"]
			# En PDF drawImage(x, y, width, height), (x, y) es la esquina inferior-izquierda del logo
			x1, y2 = pdf_to_canvas(logo_state["x"], logo_state["y"])
			x2, y1 = pdf_to_canvas(logo_state["x"] + w_pdf, logo_state["y"] + h_pdf)
			return x1, y1, x2, y2

		def _redibujar_lienzo(guia_y_pdf=None, guia_x_pdf=None):
			cv.delete("all")

			try:
				ml_pt = max(14.0, min(85.0, float(margin_left_var.get() or 32.0)))
			except Exception:
				ml_pt = 32.0
			try:
				mr_pt = max(14.0, min(85.0, float(margin_right_var.get() or 32.0)))
			except Exception:
				mr_pt = 32.0
			try:
				mt_pt = max(12.0, min(85.0, float(margin_top_var.get() or 24.0)))
			except Exception:
				mt_pt = 24.0
			try:
				mb_pt = max(60.0, min(220.0, float(margin_bottom_var.get() or 88.0)))
			except Exception:
				mb_pt = 88.0

			# 1. Dibujar los 4 márgenes personalizables (con líneas interactivas arrastrables)
			m_izq, _ = pdf_to_canvas(ml_pt, 0)
			m_der, _ = pdf_to_canvas(PDF_W - mr_pt, 0)
			_, y_top_margin = pdf_to_canvas(0, PDF_H - mt_pt)

			max_y_firma = max((b["y"] for b in bloques_estado), default=58.0)
			mb_efectivo = max(mb_pt, max_y_firma + 24.0)
			_, y_bot_margin = pdf_to_canvas(0, mb_efectivo)

			# Guías punteadas de los 4 márgenes (arrastrables con el mouse)
			col_ml = "#2563eb" if drag_data["target"] == "margin_left" else "#93c5fd"
			col_mr = "#2563eb" if drag_data["target"] == "margin_right" else "#93c5fd"
			col_mt = "#2563eb" if drag_data["target"] == "margin_top" else "#93c5fd"
			col_mb = "#2563eb" if drag_data["target"] == "margin_bottom" else "#93c5fd"

			cv.create_line(m_izq, 4, m_izq, CANVAS_H - 4, fill=col_ml, width=2 if drag_data["target"] == "margin_left" else 1, dash=(4, 2))
			cv.create_line(m_der, 4, m_der, CANVAS_H - 4, fill=col_mr, width=2 if drag_data["target"] == "margin_right" else 1, dash=(4, 2))
			cv.create_line(4, y_top_margin, CANVAS_W - 4, y_top_margin, fill=col_mt, width=2 if drag_data["target"] == "margin_top" else 1, dash=(4, 2))
			cv.create_line(m_izq, y_bot_margin, m_der, y_bot_margin, fill=col_mb, width=2 if drag_data["target"] == "margin_bottom" else 1, dash=(4, 3))

			# Etiquetas sutiles de margen en los bordes
			cv.create_text(m_izq + 3, 11, anchor="nw", text=f"◀ Izq: {int(ml_pt)}pt", fill="#2563eb", font=("Segoe UI", 6, "bold"))
			cv.create_text(m_der - 3, 11, anchor="ne", text=f"Der: {int(mr_pt)}pt ▶", fill="#2563eb", font=("Segoe UI", 6, "bold"))
			cv.create_text((m_izq + m_der) / 2, max(8, y_top_margin - 6), text=f"▼ Margen Sup: {int(mt_pt)}pt", fill="#2563eb", font=("Segoe UI", 6, "bold"))
			cv.create_text(
				m_der - 4,
				y_bot_margin - 4,
				anchor="se",
				text=f"▲ Margen Inf: {int(mb_efectivo)}pt (arrastrable)",
				fill="#2563eb",
				font=("Segoe UI", 6, "italic"),
			)

			# Simulación del Encabezado Independiente de la Ficha (en la parte superior de la hoja A4)
			_, y_hdr_bot = pdf_to_canvas(0, PDF_H - mt_pt - 92)
			cv.create_rectangle(m_izq, y_top_margin, m_der, y_hdr_bot, fill="#ffffff", outline="#cbd5e1")
			cv.create_text(
				(m_izq + m_der) / 2,
				y_top_margin + 10,
				text="FICHA DE LEVANTAMIENTO DE INFORMACIÓN",
				fill="#0f172a",
				font=("Segoe UI", 8, "bold"),
			)
			cv.create_text(
				(m_izq + m_der) / 2,
				y_top_margin + 22,
				text="INVENTARIO PATRIMONIAL",
				fill="#334155",
				font=("Segoe UI", 7, "bold"),
			)
			num_ficha_str = f"FICHA  {str(self.acta.get() or '1').zfill(4)}"
			cv.create_text(
				m_der - 10,
				y_top_margin + 12,
				anchor="e",
				text=num_ficha_str,
				fill="#0f172a",
				font=("Segoe UI", 9, "bold"),
			)

			x_col_der = m_izq + (m_der - m_izq) * 0.54
			cv.create_text(
				m_izq + 8,
				y_top_margin + 36,
				anchor="nw",
				text=f"USUARIO: {self.usua.get().strip() or 'RESPONSABLE'}   |   UBICACIÓN: {self.ubic.get().strip() or 'OFICINA'}",
				fill="#334155",
				font=("Segoe UI", 7),
			)
			cv.create_text(
				x_col_der,
				y_top_margin + 36,
				anchor="nw",
				text="PERSONAL INVENTARIADOR (Nombres uno debajo del otro)",
				fill="#1e40af",
				font=("Segoe UI", 7, "bold"),
			)
			# Fila en negrita y separada de TIPO DE VERIFICACIÓN y ASIGNADO PARA TELETRABAJO
			cv.create_text(
				m_izq + 8,
				y_hdr_bot - 14,
				anchor="nw",
				text="TIPO DE VERIFICACIÓN: FÍSICA ( X )  DIGITAL (___)",
				fill="#0f172a",
				font=("Segoe UI", 7, "bold"),
			)
			cv.create_text(
				x_col_der,
				y_hdr_bot - 14,
				anchor="nw",
				text="ASIGNADO PARA TELETRABAJO: SI (  )  NO ( X )",
				fill="#0f172a",
				font=("Segoe UI", 7, "bold"),
			)

			# Simulación del Cuerpo de la Tabla de Bienes y Consideraciones (zona central)
			y_bot_tabla = y_bot_margin - 4
			cv.create_rectangle(m_izq, y_hdr_bot + 2, m_der, y_bot_tabla, fill="#f8fafc", outline="#cbd5e1")
			cv.create_rectangle(m_izq, y_hdr_bot + 2, m_der, y_hdr_bot + 20, fill="#e2e8f0", outline="#cbd5e1")
			cv.create_text(
				(m_izq + m_der) / 2,
				y_hdr_bot + 11,
				text="N° | Código Patrimonial | Denominación | Marca | Modelo | Tipo | Color | Serie | Dimensiones | Otros | Sit.(1) | Est.(2) | Obs. | Sit. Desuso(4)",
				fill="#1e293b",
				font=("Segoe UI", 6, "bold"),
			)
			cv.create_text(
				(m_izq + m_der) / 2,
				(y_hdr_bot + y_bot_tabla) / 2 - 10,
				text="▲  CUERPO DE LA TABLA DE BIENES PATRIMONIALES (VISTA A ESCALA DE HOJA A4 HORIZONTAL COMPLETA)  ▲",
				fill="#64748b",
				font=("Segoe UI", 8, "bold"),
			)
			cv.create_text(
				m_izq + 8,
				y_bot_tabla - 28,
				anchor="nw",
				text=(
					"(1) Uso(U), Desuso(D)  |  (2) Estado: Bueno, Regular, Malo, Chatarra y RAEE  |  (4) Situación del bien en desuso\n"
					"CONSIDERACIONES: El usuario declara haber mostrado todos los bienes muebles bajo su responsabilidad..."
				),
				fill="#64748b",
				font=("Segoe UI", 6),
			)

			# 2. Dibujar el bloque arrastrable del LOGO (si está habilitado)
			if mostrar_logo_var.get():
				lx1, ly1, lx2, ly2 = _obtener_caja_logo_canvas()
				logo_activo = (drag_data["target"] == "logo")
				b_col_logo = "#7c3aed" if logo_activo else "#a855f7"
				cv.create_rectangle(
					lx1,
					ly1,
					lx2,
					ly2,
					fill="#faf5ff",
					outline=b_col_logo,
					width=2 if logo_activo else 1,
					tags=("logo_box", "draggable"),
				)
				if logo_state["tk_img"] is not None:
					cv.create_image(
						(lx1 + lx2) / 2,
						(ly1 + ly2) / 2,
						image=logo_state["tk_img"],
						tags=("logo_box", "draggable"),
					)
				else:
					cv.create_text(
						(lx1 + lx2) / 2,
						(ly1 + ly2) / 2,
						text="🖼️ LOGO",
						fill="#6d28d9",
						font=("Segoe UI", 8, "bold"),
						tags=("logo_box", "draggable"),
					)
				cv.create_rectangle(
					lx1,
					ly1 - 13,
					lx1 + 112,
					ly1,
					fill="#7c3aed",
					outline="#7c3aed",
					tags=("logo_box", "draggable"),
				)
				cv.create_text(
					lx1 + 4,
					ly1 - 6,
					anchor="w",
					text=f"✥ Logo ({int(logo_state['x'])}, {int(logo_state['y'])})",
					fill="#ffffff",
					font=("Segoe UI", 6, "bold"),
					tags=("logo_box", "draggable"),
				)

			# Cuadrícula punteada y línea central vertical en la zona de firmas
			cx_mid, _ = pdf_to_canvas(PDF_W / 2.0, 0)
			cv.create_line(cx_mid, y_bot_tabla, cx_mid, CANVAS_H - 18, fill="#f1f5f9", dash=(2, 4))
			for y_grid_pt in (50, 80, 110, 145, 180):
				_, cy_g = pdf_to_canvas(0, y_grid_pt)
				cv.create_line(m_izq, cy_g, m_der, cy_g, fill="#f1f5f9")
				cv.create_text(m_izq - 4, cy_g, anchor="e", text=f"{y_grid_pt}pt", fill="#94a3b8", font=("Segoe UI", 6))

			# Pie de página simulado (Fecha, Leyenda Opción A en el centro y Página X de Y)
			_, y_footer_line = pdf_to_canvas(0, 22)
			cv.create_line(m_izq, y_footer_line, m_der, y_footer_line, fill="#94a3b8")
			cv.create_text(m_izq, y_footer_line + 8, anchor="w", text=f"Fecha: {self.fech.get()}", fill="#64748b", font=("Segoe UI", 7))
			if mostrar_emp_pie_var.get() and texto_pie_var.get().strip():
				cv.create_text(
					(m_izq + m_der) / 2.0,
					y_footer_line + 8,
					anchor="center",
					text=texto_pie_var.get().strip(),
					fill="#059669",
					font=("Segoe UI", 7, "italic"),
				)
			cv.create_text(m_der, y_footer_line + 8, anchor="e", text="Página 1 de 1", fill="#64748b", font=("Segoe UI", 7))

			# Guías magnéticas activas durante el arrastre
			if guia_y_pdf is not None:
				_, cy_guia = pdf_to_canvas(0, guia_y_pdf)
				cv.create_line(m_izq, cy_guia, m_der, cy_guia, fill="#22c55e", width=1, dash=(4, 2))
			if guia_x_pdf is not None:
				cx_guia, _ = pdf_to_canvas(guia_x_pdf, 0)
				cv.create_line(cx_guia, y_bot_tabla, cx_guia, y_footer_line, fill="#22c55e", width=1, dash=(4, 2))

			# 4. Dibujar cada bloque de firma arrastrable
			half_lw = float(ancho_linea_var.get() or 145) / 2.0
			for idx, b in enumerate(bloques_estado):
				cx, cy = pdf_to_canvas(b["x"], b["y"])
				es_activo = (drag_data["target"] == "sig" and drag_data["active_idx"] == idx)
				es_usuario = (b["key"] == "usuario")

				box_w = max(half_lw * 2 + 16, 155)
				lineas = b.get("lineas") or []
				box_h = 22 + len(lineas) * 11

				x1 = cx - box_w / 2
				y1 = cy - 13
				x2 = cx + box_w / 2
				y2 = y1 + box_h

				bg_card = "#eff6ff" if es_usuario else "#f0fdf4"
				border_col = "#2563eb" if es_activo else ("#93c5fd" if es_usuario else "#86efac")
				border_w = 2 if es_activo else 1

				tag_item = f"sig_{idx}"
				cv.create_rectangle(
					x1, y1, x2, y2,
					fill=bg_card,
					outline=border_col,
					width=border_w,
					tags=(tag_item, "draggable"),
				)

				# Etiqueta superior discreta con coordenadas
				badge_col = "#1d4ed8" if es_usuario else "#15803d"
				cv.create_text(
					x1 + 5,
					y1 + 7,
					anchor="w",
					text=f"✥ {b['etiqueta']}",
					fill=badge_col,
					font=("Segoe UI", 7, "bold"),
					tags=(tag_item, "draggable"),
				)
				cv.create_text(
					x2 - 5,
					y1 + 7,
					anchor="e",
					text=f"({int(b['x'])}, {int(b['y'])})",
					fill="#64748b",
					font=("Consolas", 7),
					tags=(tag_item, "draggable"),
				)

				# Línea real de firma en el PDF
				cv.create_line(
					cx - half_lw, cy, cx + half_lw, cy,
					fill="#0f172a",
					width=1.5,
					tags=(tag_item, "draggable"),
				)

				# Líneas de texto debajo de la raya de firma
				for l_idx, txt_l in enumerate(lineas):
					font_l = ("Helvetica", 7, "bold") if l_idx == 0 else ("Helvetica", 6)
					cv.create_text(
						cx,
						cy + 8 + l_idx * 10,
						text=str(txt_l),
						fill="#0f172a",
						font=font_l,
						tags=(tag_item, "draggable"),
					)

		def _punto_en_logo(event_x, event_y) -> bool:
			if not mostrar_logo_var.get():
				return False
			lx1, ly1, lx2, ly2 = _obtener_caja_logo_canvas()
			return lx1 <= event_x <= lx2 and (ly1 - 13) <= event_y <= ly2

		def _encontrar_bloque_en_punto(event_x, event_y):
			half_lw = float(ancho_linea_var.get() or 145) / 2.0
			for idx in reversed(range(len(bloques_estado))):
				b = bloques_estado[idx]
				cx, cy = pdf_to_canvas(b["x"], b["y"])
				box_w = max(half_lw * 2 + 16, 155)
				box_h = 22 + len(b.get("lineas") or []) * 11
				if (cx - box_w / 2) <= event_x <= (cx + box_w / 2) and (cy - 13) <= event_y <= (cy - 13 + box_h):
					return idx
			return None

		def _detectar_margen_en_punto(event_x, event_y):
			try:
				ml_pt = max(14.0, min(85.0, float(margin_left_var.get() or 32.0)))
				mr_pt = max(14.0, min(85.0, float(margin_right_var.get() or 32.0)))
				mt_pt = max(12.0, min(85.0, float(margin_top_var.get() or 24.0)))
				mb_pt = max(60.0, min(220.0, float(margin_bottom_var.get() or 88.0)))
			except Exception:
				ml_pt, mr_pt, mt_pt, mb_pt = 32.0, 32.0, 24.0, 88.0

			m_izq, _ = pdf_to_canvas(ml_pt, 0)
			m_der, _ = pdf_to_canvas(PDF_W - mr_pt, 0)
			_, y_top_margin = pdf_to_canvas(0, PDF_H - mt_pt)
			_, y_bot_margin = pdf_to_canvas(0, mb_pt)

			if abs(event_x - m_izq) <= 5:
				return "margin_left"
			if abs(event_x - m_der) <= 5:
				return "margin_right"
			if abs(event_y - y_top_margin) <= 5:
				return "margin_top"
			if abs(event_y - y_bot_margin) <= 5:
				return "margin_bottom"
			return None

		def _on_press(event):
			cx = cv.canvasx(event.x)
			cy = cv.canvasy(event.y)
			if _punto_en_logo(cx, cy):
				drag_data["target"] = "logo"
				drag_data["active_idx"] = None
				lx_cv, ly_cv = pdf_to_canvas(logo_state["x"], logo_state["y"])
				drag_data["offset_x"] = lx_cv - cx
				drag_data["offset_y"] = ly_cv - cy
				_redibujar_lienzo()
				return

			idx = _encontrar_bloque_en_punto(cx, cy)
			if idx is not None:
				drag_data["target"] = "sig"
				drag_data["active_idx"] = idx
				bcx, bcy = pdf_to_canvas(bloques_estado[idx]["x"], bloques_estado[idx]["y"])
				drag_data["offset_x"] = bcx - cx
				drag_data["offset_y"] = bcy - cy
				_redibujar_lienzo()
				return

			m_hit = _detectar_margen_en_punto(cx, cy)
			if m_hit is not None:
				drag_data["target"] = m_hit
				drag_data["active_idx"] = None
				_redibujar_lienzo()

		def _on_motion(event):
			cx = cv.canvasx(event.x)
			cy = cv.canvasy(event.y)
			t_act = drag_data["target"]
			if t_act == "margin_left":
				px = (cx / CANVAS_W) * PDF_W
				val = int(round(max(14.0, min(85.0, px))))
				margin_left_var.set(val)
				coords_status_var.set(f"📏 Ajustando Margen Izquierdo ➔ {val} pt")
				_redibujar_lienzo()
				return
			if t_act == "margin_right":
				px = PDF_W - ((cx / CANVAS_W) * PDF_W)
				val = int(round(max(14.0, min(85.0, px))))
				margin_right_var.set(val)
				coords_status_var.set(f"📏 Ajustando Margen Derecho ➔ {val} pt")
				_redibujar_lienzo()
				return
			if t_act == "margin_top":
				py_top = PDF_H - (((CANVAS_H - cy) / CANVAS_H) * PDF_Y_MAX_VISIBLE)
				val = int(round(max(12.0, min(85.0, py_top))))
				margin_top_var.set(val)
				coords_status_var.set(f"📏 Ajustando Margen Superior ➔ {val} pt")
				_redibujar_lienzo()
				return
			if t_act == "margin_bottom":
				py_bot = ((CANVAS_H - cy) / CANVAS_H) * PDF_Y_MAX_VISIBLE
				val = int(round(max(60.0, min(220.0, py_bot))))
				margin_bottom_var.set(val)
				coords_status_var.set(f"📏 Ajustando Margen Inferior ➔ {val} pt")
				_redibujar_lienzo()
				return

			if t_act == "logo":
				new_lx = cx + drag_data["offset_x"]
				new_ly = cy + drag_data["offset_y"]
				px, py = canvas_to_pdf(new_lx, new_ly, is_logo=True)
				logo_state["x"] = px
				logo_state["y"] = py
				coords_status_var.set(
					f"🖼️ Moviendo LOGO  ➔  Posición X: {px} pt  |  Altura Y desde borde inferior: {py} pt"
				)
				_redibujar_lienzo()
				return

			idx = drag_data["active_idx"]
			if t_act != "sig" or idx is None:
				return
			new_cx = cx + drag_data["offset_x"]
			new_cy = cy + drag_data["offset_y"]
			px, py = canvas_to_pdf(new_cx, new_cy, is_logo=False)

			guia_y = None
			guia_x = None
			if snap_guia_var.get():
				# Imán horizontal con otras firmas (para alinearlas a la misma altura fácilmente)
				for o_idx, otro in enumerate(bloques_estado):
					if o_idx != idx and abs(py - otro["y"]) <= 5.0:
						py = otro["y"]
						guia_y = py
						break
				# Imán al centro de la hoja
				if abs(px - (PDF_W / 2.0)) <= 6.0:
					px = round(PDF_W / 2.0, 1)
					guia_x = px

			bloques_estado[idx]["x"] = px
			bloques_estado[idx]["y"] = py
			b_act = bloques_estado[idx]
			coords_status_var.set(f"✥ Moviendo '{b_act['etiqueta']}'  ➔  Posición X: {px} pt  |  Altura Y desde el borde inferior: {py} pt")
			_redibujar_lienzo(guia_y_pdf=guia_y, guia_x_pdf=guia_x)

		def _on_release(_event):
			if drag_data["target"] is not None:
				drag_data["target"] = None
				drag_data["active_idx"] = None
				_redibujar_lienzo()

		cv.bind("<ButtonPress-1>", _on_press)
		cv.bind("<B1-Motion>", _on_motion)
		cv.bind("<ButtonRelease-1>", _on_release)

		# Funciones de alineación rápida en la barra de herramientas
		def _alinear_misma_altura():
			if not bloques_estado:
				return
			y_prom = round(sum(b["y"] for b in bloques_estado) / len(bloques_estado), 1)
			for b in bloques_estado:
				b["y"] = y_prom
			coords_status_var.set(f"📏 Todas las firmas alineadas a la misma altura (Y = {y_prom} pt).")
			_redibujar_lienzo(guia_y_pdf=y_prom)

		def _distribuir_uniformemente():
			n = len(bloques_estado)
			if n == 0:
				return
			# Conservar el orden horizontal actual (de izquierda a derecha) al distribuir
			ordenados = sorted(range(n), key=lambda i: bloques_estado[i]["x"])
			margen_x = 60.0
			ancho_util = PDF_W - 2 * margen_x
			paso = ancho_util / n
			y_ref = bloques_estado[ordenados[0]]["y"]
			for pos_idx, b_idx in enumerate(ordenados):
				bloques_estado[b_idx]["x"] = round(margen_x + paso * (pos_idx + 0.5), 1)
				bloques_estado[b_idx]["y"] = y_ref
			coords_status_var.set("↔️ Firmas distribuidas uniformemente a lo ancho de la hoja.")
			_redibujar_lienzo(guia_y_pdf=y_ref)

		def _invertir_orden_horizontal():
			if len(bloques_estado) < 2:
				return
			xs = [b["x"] for b in bloques_estado]
			for b, nuevo_x in zip(bloques_estado, reversed(xs)):
				b["x"] = nuevo_x
			coords_status_var.set("🔄 Orden horizontal de las firmas invertido.")
			_redibujar_lienzo()

		def _restablecer_defecto():
			pos_def = calcular_posiciones_defecto_firmas(len(bloques_estado), ancho_pag=PDF_W)
			for b, (dx, dy) in zip(bloques_estado, pos_def):
				b["x"] = dx
				b["y"] = dy
			logo_state["x"] = 34.0
			logo_state["y"] = 536.0
			logo_h_var.set(46)
			margin_left_var.set(32)
			margin_right_var.set(32)
			margin_top_var.set(24)
			margin_bottom_var.set(88)
			_recargar_miniatura_logo()
			coords_status_var.set("♻️ Posiciones de logo, 4 márgenes moderados (32 / 32 / 24 / 88 pt) y firmas restablecidos al diseño estándar.")
			_redibujar_lienzo()

		ttk.Button(toolbar, text="📏 Alinear Altura Firmas", command=_alinear_misma_altura).pack(side="left", padx=(0, 4))
		ttk.Button(toolbar, text="↔️ Distribuir Firmas", command=_distribuir_uniformemente).pack(side="left", padx=4)
		ttk.Button(toolbar, text="🔄 Invertir Orden (Izq ⇄ Der)", command=_invertir_orden_horizontal).pack(side="left", padx=4)
		ttk.Button(toolbar, text="♻️ Restablecer Todo Estándar", command=_restablecer_defecto).pack(side="left", padx=4)

		tk.Checkbutton(
			toolbar,
			text="🧲 Imán de alineación",
			variable=snap_guia_var,
			bg="#ffffff",
			fg="#334155",
			font=("Segoe UI", 8),
		).pack(side="right", padx=4)

		tk.Checkbutton(
			toolbar,
			text="Mostrar Nombre y DNI en Usuario",
			variable=incluir_usu_var,
			command=lambda: _reconstruir_bloques(usar_posiciones_actuales=True),
			bg="#ffffff",
			fg="#334155",
			font=("Segoe UI", 8, "bold"),
		).pack(side="right", padx=8)

		# Fin de la interfaz del diseñador
		_reconstruir_bloques(usar_posiciones_actuales=False)

