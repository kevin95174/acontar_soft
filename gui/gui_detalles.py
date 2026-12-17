import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from tkinter import messagebox as mb
from db.query import (
	buscar_bien_d,
	actualizar_detalles,
	actualizar_registro,
	cambio_detalles,
	insertar_tabla2
)
from utils.helpers import resource_path
from utils.brand_theme import BRAND_RED, BRAND_RED_TEXT, BRAND_RED_SOFT, BRAND_RED_BORDER
from reportes.ficha import (
	OPCIONES_DESUSO_OCP,
	es_ambiente_custodia_ocp,
	extraer_desuso_ocp_de_texto,
	limpiar_tag_desuso_ocp,
	inyectar_tag_desuso_ocp,
)

try:
	import winsound
except Exception:
	winsound = None


def _beep_async(tipo="ok"):
	"""Reproduce un aviso sonoro discreto en un hilo secundario sin bloquear la UI."""
	if winsound is None:
		return

	def _play():
		try:
			if tipo == "ok":
				winsound.Beep(1250, 80)
			elif tipo == "warn":
				winsound.Beep(780, 75)
				time.sleep(0.05)
				winsound.Beep(780, 75)
			elif tipo == "error":
				winsound.Beep(380, 190)
		except Exception:
			pass

	threading.Thread(target=_play, daemon=True).start()


class Window_detalles(tk.Toplevel):
	"""Ventana emergente para consultar y editar las especificaciones técnicas de un bien."""

	ESTADOS_OPCIONES_LARGO = ("BUENO", "REGULAR", "MALO", "NUEVO", "CHATARRA", "RAEE")
	ESTADOS_OPCIONES_CORTO = ("B", "R", "M", "N", "X", "Y")
	ESTADOS_ATAJOS_LARGO = {
		"B": "BUENO",
		"R": "REGULAR",
		"M": "MALO",
		"N": "NUEVO",
		"X": "CHATARRA",
		"Y": "RAEE",
	}
	ESTADOS_ATAJOS_CORTO = {
		"B": "B",
		"R": "R",
		"M": "M",
		"N": "N",
		"X": "X",
		"Y": "Y",
	}

	SITUACIONES_OPCIONES_LARGO = ("USO", "DESUSO")
	SITUACIONES_OPCIONES_CORTO = ("U", "D")
	SITUACIONES_ATAJOS_LARGO = {
		"U": "USO",
		"D": "DESUSO",
	}
	SITUACIONES_ATAJOS_CORTO = {
		"U": "U",
		"D": "D",
	}

	def __init__(self, root=None, user=None, team=None, codigo=None, mostrar_aviso_exito=True, es_ocp=None):
		super().__init__(root)
		self.root = root
		self.user = user
		self.team = team
		self.codigo = codigo
		self.accion = None
		self.guardado_exitoso = False
		self.resumen_guardado = {}
		self._mostrar_aviso_exito = mostrar_aviso_exito
		self._es_ocp_param = es_ocp
		self._es_contexto_ocp = bool(es_ocp) if es_ocp is not None else False
		self._desuso_ocp_manual = False
		self._cargando_bien = False
		self._opened_at = time.monotonic()
		self._scanner_burst_until = 0.0
		self._formato_corto = self._detectar_formato_corto_bd()
		self.ESTADOS_OPCIONES = self.ESTADOS_OPCIONES_CORTO if self._formato_corto else self.ESTADOS_OPCIONES_LARGO
		self.ESTADOS_ATAJOS = self.ESTADOS_ATAJOS_CORTO if self._formato_corto else self.ESTADOS_ATAJOS_LARGO
		self.SITUACIONES_OPCIONES = self.SITUACIONES_OPCIONES_CORTO if self._formato_corto else self.SITUACIONES_OPCIONES_LARGO
		self.SITUACIONES_ATAJOS = self.SITUACIONES_ATAJOS_CORTO if self._formato_corto else self.SITUACIONES_ATAJOS_LARGO
		self._default_estado = "B" if self._formato_corto else "BUENO"
		self._default_situacion = "U" if self._formato_corto else "USO"

		self.title("Ficha Detallada del Bien — AcontarSoft")
		self.configure(bg="#f8fafc")
		if root:
			self.transient(root)

		self.protocol("WM_DELETE_WINDOW", self.on_closing)

		self._cargar_icono()
		self._centrar_ventana(910, 600)
		self.minsize(780, 500)
		self._configurar_estilos()

		self.variables()
		self.widgets()
		self.buscar_cod()

		try:
			self.grab_set()
		except Exception:
			pass
		self.lift()
		self.after(30, self._enfocar_campo_inicial)

	# -------------------------------------------------------------------------
	# CONFIGURACIÓN DE VENTANA Y ESTILOS
	# -------------------------------------------------------------------------
	@staticmethod
	def _detectar_formato_corto_bd() -> bool:
		"""Detecta si la BD activa usa códigos cortos (B/R/M, U/D) o palabras completas (BUENO/REGULAR, USO/DESUSO)."""
		try:
			from db.conex import iniciar_conexion_sqlite
			conn = iniciar_conexion_sqlite()
			cur = conn.cursor()
			cur.execute("SELECT Estado FROM bienes WHERE Estado IS NOT NULL AND TRIM(Estado) != '' LIMIT 30")
			muestra = [str(r[0]).strip().upper() for r in cur.fetchall() if r and r[0]]
			cur.close()
			conn.close()
			if not muestra:
				return False
			cortos = sum(1 for v in muestra if len(v) == 1)
			return cortos > (len(muestra) / 2)
		except Exception:
			return False

	def _cargar_icono(self):
		try:
			self.iconbitmap(resource_path("img/favicon.ico"))
		except Exception:
			pass

	def _centrar_ventana(self, w, h):
		self.update_idletasks()
		sw = self.winfo_screenwidth()
		sh = self.winfo_screenheight()
		tw = min(w, max(780, sw - 40))
		th = min(h, max(500, sh - 70))
		x = max(0, (sw - tw) // 2)
		y = max(0, (sh - th) // 2)
		self.geometry(f"{tw}x{th}+{x}+{y}")

	def _configurar_estilos(self):
		style = ttk.Style(self)
		style.configure(
			"Detalles.TLabelframe",
			background="#ffffff",
			relief="solid",
			borderwidth=1,
			bordercolor="#e2e8f0"
		)
		style.configure(
			"Detalles.TLabelframe.Label",
			background="#ffffff",
			foreground="#334155",
			font=("Segoe UI", 9, "bold")
		)
		style.configure(
			"QuickFill.TButton",
			font=("Segoe UI", 8, "bold"),
			padding=(4, 1)
		)
		style.configure(
			"Guardar.TButton",
			font=("Segoe UI", 9, "bold"),
			padding=(10, 5)
		)

	def on_closing(self):
		self.cancelar_codigo()

	def variables(self):
		self.codi = tk.StringVar()
		self.deno = tk.StringVar()
		self.inve = tk.StringVar()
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
		self.desuso_ocp = tk.StringVar(value="")

	# -------------------------------------------------------------------------
	# CONSTRUCCIÓN DE INTERFAZ
	# -------------------------------------------------------------------------
	def widgets(self):
		self.frameU = tk.Frame(self, bg="#f8fafc")
		self.frameU.pack(fill="both", expand=True, padx=14, pady=10)

		# 1. Cabecera: Identificación principal del Bien
		card_header = tk.Frame(self.frameU, bg="#ffffff", bd=1, relief="solid", padx=12, pady=8)
		card_header.pack(fill="x", pady=(0, 8))

		tk.Label(
			card_header,
			text="📦  Código:",
			bg="#ffffff",
			fg="#475569",
			font=("Segoe UI", 9, "bold")
		).pack(side="left", padx=(0, 6))

		etrCod = ttk.Entry(
			card_header,
			textvariable=self.codi,
			state="readonly",
			width=16,
			font=("Segoe UI", 9, "bold"),
			justify="center"
		)
		etrCod.pack(side="left", padx=(0, 12))

		tk.Label(
			card_header,
			text="Denominación:",
			bg="#ffffff",
			fg="#475569",
			font=("Segoe UI", 9, "bold")
		).pack(side="left", padx=(0, 6))

		etrDen = ttk.Entry(
			card_header,
			textvariable=self.deno,
			font=("Segoe UI", 9, "bold")
		)
		etrDen.pack(side="left", fill="x", expand=True)

		# 2. Panel Central en 2 Columnas
		f_body = tk.Frame(self.frameU, bg="#f8fafc")
		f_body.pack(fill="both", expand=True, pady=(0, 8))

		# --- Columna Izquierda: Datos Patrimoniales y Complementarios ---
		f_left = tk.Frame(f_body, bg="#f8fafc")
		f_left.pack(side="left", fill="both", expand=True, padx=(0, 6))

		card_pat = ttk.LabelFrame(
			f_left,
			text=" 🏛️ Información Patrimonial y Contable ",
			style="Detalles.TLabelframe",
			padding=10
		)
		card_pat.pack(fill="x", pady=(0, 8))

		ttk.Label(card_pat, text="Ubicación Actual:").grid(row=0, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_pat, textvariable=self.inve, state="readonly").grid(row=0, column=1, columnspan=3, padx=4, pady=3, sticky="ew")

		ttk.Label(card_pat, text="Ubicación Ant.:").grid(row=1, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_pat, textvariable=self.acta, state="readonly").grid(row=1, column=1, columnspan=3, padx=4, pady=3, sticky="ew")

		ttk.Label(card_pat, text="Cuenta Contable:").grid(row=2, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_pat, textvariable=self.ctac, state="readonly").grid(row=2, column=1, columnspan=3, padx=4, pady=3, sticky="ew")

		ttk.Label(card_pat, text="Cód. Patrimonial:").grid(row=3, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_pat, textvariable=self.codp, state="readonly", width=16).grid(row=3, column=1, padx=4, pady=3, sticky="ew")

		ttk.Label(card_pat, text="Cód. Interno:").grid(row=3, column=2, padx=(8, 4), pady=3, sticky="w")
		ttk.Entry(card_pat, textvariable=self.cint, state="readonly", width=14).grid(row=3, column=3, padx=4, pady=3, sticky="ew")

		ttk.Label(card_pat, text="Fecha Adquisición:").grid(row=4, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_pat, textvariable=self.fech, state="readonly", width=16).grid(row=4, column=1, padx=4, pady=3, sticky="ew")

		ttk.Label(card_pat, text="Valor Adqui. (S/):").grid(row=4, column=2, padx=(8, 4), pady=3, sticky="w")
		ttk.Entry(card_pat, textvariable=self.valo, state="readonly", justify="right", width=14).grid(row=4, column=3, padx=4, pady=3, sticky="ew")

		ttk.Label(card_pat, text="Doc. Adquisición:").grid(row=5, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_pat, textvariable=self.dadq, state="readonly").grid(row=5, column=1, columnspan=3, padx=4, pady=3, sticky="ew")

		card_pat.columnconfigure(1, weight=1)
		card_pat.columnconfigure(3, weight=1)

		# --- Sub-card Izquierda Inferior: Datos Complementarios y Nota ---
		card_comp = ttk.LabelFrame(
			f_left,
			text=" 📝 Datos Complementarios y Notas ",
			style="Detalles.TLabelframe",
			padding=10
		)
		card_comp.pack(fill="both", expand=True)

		ttk.Label(card_comp, text="Otros:").grid(row=0, column=0, padx=4, pady=3, sticky="w")
		self.etrOtro = ttk.Entry(card_comp, textvariable=self.otro)
		self.etrOtro.grid(row=0, column=1, columnspan=3, padx=4, pady=3, sticky="ew")
		self._vincular_proteccion_escaner(self.etrOtro, self.otro)
		self.etrOtro.bind("<Return>", self._on_enter_en_campo)

		ttk.Label(card_comp, text="Observaciones:").grid(row=1, column=0, padx=4, pady=3, sticky="w")
		self.etrObs = ttk.Entry(card_comp, textvariable=self.obse)
		self.etrObs.grid(row=1, column=1, columnspan=3, padx=4, pady=3, sticky="ew")
		self._vincular_proteccion_escaner(self.etrObs, self.obse)
		self.etrObs.bind("<Return>", self._on_enter_en_campo)

		ttk.Label(card_comp, text="Nota:").grid(row=2, column=0, padx=4, pady=3, sticky="nw")
		self.txtNota = tk.Text(
			card_comp,
			height=4,
			font=("Segoe UI", 9),
			bg="#ffffff",
			fg="#0f172a",
			relief="solid",
			bd=1
		)
		self.txtNota.grid(row=2, column=1, columnspan=3, padx=4, pady=3, sticky="nsew")

		card_comp.columnconfigure(1, weight=1)
		card_comp.columnconfigure(3, weight=1)
		card_comp.rowconfigure(2, weight=1)

		# --- Columna Derecha: Estado, Situación y Especificaciones Físicas ---
		card_fis = ttk.LabelFrame(
			f_body,
			text=" 🔧 Estado, Situación y Detalles (* Obligatorios) ",
			style="Detalles.TLabelframe",
			padding=10
		)
		card_fis.pack(side="right", fill="both", padx=(6, 0))

		# Lista ordenada de campos del flujo de teclado
		self._campos_flujo = []          # lista de dicts {nombre, widget, var, obligatorio, default, es_combo}
		self._campos_obligatorios = []   # subconjunto obligatorio

		# Fila 0: Estado * (Combobox con atajo 1 tecla)
		tk.Label(
			card_fis,
			text="Estado *",
			bg="#ffffff",
			fg="#1e293b",
			font=("Segoe UI", 9, "bold")
		).grid(row=0, column=0, padx=(2, 8), pady=5, sticky="w")

		self.cbxEstado = ttk.Combobox(
			card_fis,
			textvariable=self.esta,
			values=self.ESTADOS_OPCIONES,
			width=18,
			font=("Segoe UI", 9, "bold")
		)
		self.cbxEstado.grid(row=0, column=1, padx=2, pady=5, sticky="ew")

		tk.Label(
			card_fis,
			text="B/R/M/N/C/A",
			bg="#eff6ff",
			fg="#1d4ed8",
			font=("Segoe UI", 7, "bold"),
			padx=4,
			pady=2
		).grid(row=0, column=2, padx=(4, 0), pady=5, sticky="ew")

		self._registrar_campo_combo(
			nombre="Estado",
			widget=self.cbxEstado,
			var=self.esta,
			atajos=self.ESTADOS_ATAJOS,
			obligatorio=True,
			default=self._default_estado
		)

		# Fila 1: Situación (Combobox con atajo 1 tecla: U / D)
		tk.Label(
			card_fis,
			text="Situación",
			bg="#ffffff",
			fg="#1e293b",
			font=("Segoe UI", 9, "bold")
		).grid(row=1, column=0, padx=(2, 8), pady=5, sticky="w")

		self.cbxSituacion = ttk.Combobox(
			card_fis,
			textvariable=self.situ,
			values=self.SITUACIONES_OPCIONES,
			width=18,
			font=("Segoe UI", 9, "bold")
		)
		self.cbxSituacion.grid(row=1, column=1, padx=2, pady=5, sticky="ew")

		tk.Label(
			card_fis,
			text="U / D",
			bg="#eff6ff",
			fg="#1d4ed8",
			font=("Segoe UI", 7, "bold"),
			padx=4,
			pady=2
		).grid(row=1, column=2, padx=(4, 0), pady=5, sticky="ew")

		self._registrar_campo_combo(
			nombre="Situación",
			widget=self.cbxSituacion,
			var=self.situ,
			atajos=self.SITUACIONES_ATAJOS,
			obligatorio=False,
			default=self._default_situacion
		)

		# Fila 2: Situación del bien en desuso (4) — justo debajo de Situación
		self.lblDesusoOcp = tk.Label(
			card_fis,
			text="Desuso (4):",
			bg="#ffffff",
			fg="#94a3b8",
			font=("Segoe UI", 9, "normal"),
		)
		self.lblDesusoOcp.grid(row=2, column=0, padx=(2, 8), pady=5, sticky="w")

		self.cbxDesusoOcp = ttk.Combobox(
			card_fis,
			textvariable=self.desuso_ocp,
			values=("",) + OPCIONES_DESUSO_OCP,
			state="disabled",
			width=26,
			font=("Segoe UI", 8, "bold"),
		)
		self.cbxDesusoOcp.grid(row=2, column=1, columnspan=2, padx=2, pady=5, sticky="ew")
		self.cbxDesusoOcp.bind("<<ComboboxSelected>>", self._on_desuso_ocp_manual)
		self.situ.trace_add("write", lambda *_a: self._actualizar_estado_desuso_ocp(autosugerir=True))
		self.esta.trace_add("write", lambda *_a: self._actualizar_estado_desuso_ocp(autosugerir=True))

		ttk.Separator(card_fis, orient="horizontal").grid(row=3, column=0, columnspan=3, sticky="ew", pady=(4, 6))

		# Filas 4..9: Campos físicos obligatorios con botón rápido S/M, S/S, S/T, S/C, S/D
		campos_texto = [
			("Marca *",     "Marca",     self.marc, "S/M", False),
			("Modelo *",    "Modelo",    self.mode, "S/M", False),
			("Serie *",     "Serie",     self.seri, "S/S", True),
			("Tipo *",      "Tipo",      self.tipo, "S/T", False),
			("Color *",     "Color",     self.colo, "S/C", False),
			("Dimensión *", "Dimensión", self.dime, "S/D", False),
		]

		self._entries_obligatorios = [self.cbxEstado]
		for offset, (lbl_txt, nombre, var, default_val, es_serie) in enumerate(campos_texto):
			row_idx = 4 + offset
			tk.Label(
				card_fis,
				text=lbl_txt,
				bg="#ffffff",
				fg="#1e293b",
				font=("Segoe UI", 9, "bold")
			).grid(row=row_idx, column=0, padx=(2, 8), pady=5, sticky="w")

			etr = tk.Entry(
				card_fis,
				textvariable=var,
				width=20,
				font=("Segoe UI", 9),
				bg="#f8fafc",
				fg="#0f172a",
				relief="solid",
				bd=1,
				highlightbackground="#cbd5e1",
				highlightcolor=BRAND_RED,
				highlightthickness=1
			)
			etr.grid(row=row_idx, column=1, padx=2, pady=5, sticky="ew")

			btn_quick = ttk.Button(
				card_fis,
				text=default_val,
				width=5,
				style="QuickFill.TButton",
				command=lambda w=etr, v=var, d=default_val: self._aplicar_rapido_campo(w, v, d, avanzar=True)
			)
			btn_quick.grid(row=row_idx, column=2, padx=(4, 0), pady=5, sticky="ew")

			info = {
				"nombre": nombre,
				"widget": etr,
				"var": var,
				"obligatorio": True,
				"default": default_val,
				"es_combo": False,
			}
			self._campos_flujo.append(info)
			self._campos_obligatorios.append(info)
			self._entries_obligatorios.append(etr)

			self._vincular_eventos_campo_texto(etr, var, default_val, es_serie=es_serie)

		card_fis.columnconfigure(1, weight=1)

		# 3. Barra Inline de Estado / Alertas (sin interrumpir con popups)
		self.lbl_inline_status = tk.Label(
			self.frameU,
			text="⌨️ Enter: avanzar vacíos o guardar  |  F4: completar vacíos  |  Ctrl+Enter / F2: guardar  |  Esc: cancelar",
			bg=BRAND_RED_SOFT,
			fg=BRAND_RED_TEXT,
			font=("Segoe UI", 8, "bold"),
			anchor="w",
			padx=10,
			pady=5,
			bd=0,
			highlightbackground=BRAND_RED_BORDER,
			highlightthickness=1,
		)
		self.lbl_inline_status.pack(fill="x", pady=(0, 8))

		# 4. Barra de Acciones Inferior
		frame_actions = tk.Frame(self.frameU, bg="#f8fafc")
		frame_actions.pack(fill="x")

		tk.Label(
			frame_actions,
			text="🛡️ Protección activa contra escaneo accidental dentro de esta ventana",
			bg="#f8fafc",
			fg="#64748b",
			font=("Segoe UI", 8, "italic")
		).pack(side="left")

		btnCanc = ttk.Button(frame_actions, text="✖ Cancelar (Esc)", width=16, command=self.cancelar_codigo)
		btnCanc.pack(side="right", padx=(6, 0))

		self.btnDeta = ttk.Button(
			frame_actions,
			text="💾 Aceptar y Guardar (Enter)",
			width=26,
			style="Guardar.TButton",
			command=self.actualizar_det
		)
		self.btnDeta.pack(side="right")

		# Atajos globales de la ventana
		self.bind("<Escape>", lambda _e: self.cancelar_codigo())
		self.bind("<F4>", lambda _e: self.completar_vacios_rapido())
		self.bind("<F2>", lambda _e: self.actualizar_det())
		self.bind("<Control-Return>", lambda _e: self.actualizar_det())
		self.bind("<Return>", self._on_enter_ventana)

	# -------------------------------------------------------------------------
	# ATAJOS DE TECLADO, AUTOCOMPLETADO Y PROTECCIÓN DE ESCÁNER
	# -------------------------------------------------------------------------
	def _set_inline_status(self, texto, nivel="info"):
		paletas = {
			"info": ("#eff6ff", "#1e40af"),
			"ok": ("#dcfce7", "#166534"),
			"warn": ("#fef3c7", "#92400e"),
			"error": ("#fee2e2", "#991b1b"),
		}
		bg, fg = paletas.get(nivel, paletas["info"])
		try:
			if self.lbl_inline_status.winfo_exists():
				self.lbl_inline_status.config(text=texto, bg=bg, fg=fg)
		except Exception:
			pass

	def _registrar_campo_combo(self, nombre, widget, var, atajos, obligatorio, default):
		info = {
			"nombre": nombre,
			"widget": widget,
			"var": var,
			"obligatorio": obligatorio,
			"default": default,
			"es_combo": True,
			"atajos": atajos,
		}
		self._campos_flujo.append(info)
		if obligatorio:
			self._campos_obligatorios.append(info)

		widget.bind("<FocusIn>", lambda _e, w=widget: w.after_idle(lambda: self._seleccionar_todo(w)))
		widget.bind("<KeyRelease>", lambda e, w=widget, v=var, m=atajos: self._on_keyrelease_combo(e, w, v, m))
		widget.bind("<FocusOut>", lambda _e, v=var, m=atajos: self._normalizar_combo(v, m))
		widget.bind("<Return>", self._on_enter_en_campo)
		self._vincular_proteccion_escaner(widget, var, es_serie=False)

	def _vincular_eventos_campo_texto(self, widget, var, default_val, es_serie=False):
		widget.bind("<FocusIn>", lambda _e, w=widget: w.after_idle(lambda: self._seleccionar_todo(w)))
		widget.bind("<Return>", self._on_enter_en_campo)
		widget.bind("<F3>", lambda _e, w=widget, v=var, d=default_val: self._aplicar_rapido_campo(w, v, d, avanzar=True))
		widget.bind("<KeyRelease>", lambda e, w=widget, v=var, d=default_val: self._on_keyrelease_texto(e, w, v, d))
		widget.bind("<Down>", lambda _e, w=widget: self._mover_campo_vertical(w, 1))
		widget.bind("<Up>", lambda _e, w=widget: self._mover_campo_vertical(w, -1))
		self._vincular_proteccion_escaner(widget, var, es_serie=es_serie)

	def _vincular_proteccion_escaner(self, widget, var, es_serie=False):
		"""Detecta ráfagas de teclado de escáner de código de barras (<45ms por tecla) para evitar sobrescritura accidental."""
		widget._burst_safe_val = ""
		widget._burst_last_ts = 0.0
		widget._burst_count = 0

		def _on_focus_in(_e):
			widget._burst_safe_val = var.get()
			widget._burst_last_ts = 0.0
			widget._burst_count = 0

		def _on_key_press(event):
			if not event.char or not event.char.isprintable():
				return
			now = time.monotonic()
			if widget._burst_last_ts > 0 and (now - widget._burst_last_ts) < 0.045:
				widget._burst_count += 1
			else:
				widget._burst_count = 1
				widget._burst_safe_val = var.get()
			widget._burst_last_ts = now

			if widget._burst_count >= 5:
				if es_serie:
					# En Serie sí permitimos escanear el serial del fabricante,
					# pero bloqueamos si escaneó accidentalmente el código patrimonial/interno del propio bien.
					def _verificar_serie(safe_val=widget._burst_safe_val):
						actual = var.get().strip()
						cods_propios = {
							str(self.codigo or "").strip(),
							self.codp.get().strip(),
							self.cint.get().strip(),
						}
						cods_propios.discard("")
						if actual and actual in cods_propios:
							self._scanner_burst_until = time.monotonic() + 0.65
							var.set(safe_val)
							self._seleccionar_todo(widget)
							_beep_async("error")
							self._set_inline_status(
								"🛡️ Se bloqueó el código patrimonial en 'Serie'. Guarde (Enter) o escanee la serie del fabricante.",
								"error"
							)

					self.after(110, _verificar_serie)
				else:
					self._scanner_burst_until = now + 0.65
					safe_val = widget._burst_safe_val

					def _restaurar():
						var.set(safe_val)
						self._seleccionar_todo(widget)
						self._resaltar_vacios()

					widget.after_idle(_restaurar)
					_beep_async("error")
					self._set_inline_status(
						"🛡️ Escaneo detectado con la ventana abierta — bloqueado para proteger los datos. Guarde (Enter) o cancele (Esc).",
						"error"
					)
					return "break"

		widget.bind("<FocusIn>", _on_focus_in, add="+")
		widget.bind("<KeyPress>", _on_key_press, add="+")

	def _seleccionar_todo(self, widget):
		try:
			if not widget.winfo_exists():
				return
			if isinstance(widget, ttk.Combobox):
				widget.selection_range(0, tk.END)
				widget.icursor(tk.END)
			elif isinstance(widget, tk.Entry):
				widget.select_range(0, tk.END)
				widget.icursor(tk.END)
		except Exception:
			pass

	def _on_keyrelease_combo(self, event, widget, var, atajos):
		if time.monotonic() < self._scanner_burst_until:
			return
		if event.keysym in ("BackSpace", "Delete", "Left", "Right", "Up", "Down", "Return", "Tab", "Escape"):
			self._resaltar_vacios()
			return
		val = var.get().strip().upper()
		if len(val) == 1 and val in atajos:
			var.set(atajos[val])
			self._seleccionar_todo(widget)
		self._resaltar_vacios()

	def _normalizar_combo(self, var, atajos):
		val = var.get().strip().upper()
		if val in atajos:
			var.set(atajos[val])
		elif val:
			var.set(val)
		self._resaltar_vacios()

	def _on_keyrelease_texto(self, event, widget, var, default_val):
		if time.monotonic() < self._scanner_burst_until:
			return
		if event.keysym in ("slash", "KP_Divide", "minus", "KP_Subtract"):
			val = var.get().strip()
			if val in ("/", "-"):
				self._aplicar_rapido_campo(widget, var, default_val, avanzar=True)
				return
		self._resaltar_vacios()

	def _aplicar_rapido_campo(self, widget, var, default_val, avanzar=True):
		var.set(default_val)
		self._resaltar_vacios()
		self._set_inline_status(f"⚡ Campo completado con '{default_val}'.", "info")
		if avanzar:
			siguiente = self._obtener_siguiente_obligatorio_vacio(despues_de=widget)
			if siguiente is not None:
				siguiente["widget"].focus_set()
				siguiente["widget"].after_idle(lambda w=siguiente["widget"]: self._seleccionar_todo(w))
			else:
				self._mover_campo_vertical(widget, 1)
		return "break"

	def _mover_campo_vertical(self, widget_actual, delta):
		widgets = [c["widget"] for c in self._campos_flujo]
		if widget_actual not in widgets:
			return
		idx = widgets.index(widget_actual)
		nuevo = idx + delta
		if 0 <= nuevo < len(widgets):
			target = widgets[nuevo]
			target.focus_set()
			target.after_idle(lambda w=target: self._seleccionar_todo(w))
			return "break"

	def _obtener_siguiente_obligatorio_vacio(self, despues_de=None):
		oblig = self._campos_obligatorios
		if not oblig:
			return None
		start_idx = 0
		if despues_de is not None:
			for i, item in enumerate(oblig):
				if item["widget"] is despues_de:
					start_idx = (i + 1) % len(oblig)
					break
		for offset in range(len(oblig)):
			cand = oblig[(start_idx + offset) % len(oblig)]
			if not cand["var"].get().strip():
				return cand
		return None

	def _resaltar_vacios(self):
		"""Resalta en amarillo suave los campos obligatorios que aún estén vacíos."""
		vacios = 0
		for item in self._campos_obligatorios:
			w = item["widget"]
			vacio = not item["var"].get().strip()
			if vacio:
				vacios += 1
			if not item["es_combo"]:
				try:
					if vacio:
						w.config(bg="#fef9c3", highlightbackground="#f59e0b", highlightcolor="#d97706")
					else:
						w.config(bg="#f8fafc", highlightbackground="#93c5fd", highlightcolor="#2563eb")
				except Exception:
					pass
		return vacios

	def _enfocar_campo_inicial(self):
		try:
			if not self.winfo_exists():
				return
			self.focus_force()
			vacios = self._resaltar_vacios()
			primero_vacio = self._obtener_siguiente_obligatorio_vacio()
			if primero_vacio is not None:
				w = primero_vacio["widget"]
				w.focus_set()
				w.after_idle(lambda target=w: self._seleccionar_todo(target))
			else:
				self.cbxEstado.focus_set()
				self.cbxEstado.after_idle(lambda: self._seleccionar_todo(self.cbxEstado))
		except Exception:
			pass

	def completar_vacios_rapido(self):
		"""Rellena todos los campos vacíos con los valores estándar patrimoniales (F4)."""
		completados = 0
		for item in self._campos_flujo:
			if not item["var"].get().strip():
				item["var"].set(item["default"])
				completados += 1
		self._resaltar_vacios()
		if completados > 0:
			_beep_async("ok")
			self._set_inline_status(
				f"⚡ Se autocompletaron {completados} campo(s) vacío(s). Revise Estado/Situación y presione Enter para guardar.",
				"ok"
			)
		else:
			self._set_inline_status(
				"✅ Todos los campos ya están completos. Presione Enter para guardar.",
				"ok"
			)
		self.cbxEstado.focus_set()
		self.cbxEstado.after_idle(lambda: self._seleccionar_todo(self.cbxEstado))
		return "break"

	def _on_enter_ventana(self, event):
		# Evitar doble disparo si el widget ya tiene su propio binding o si es Text (Nota)
		if event.widget is self.txtNota:
			return
		if event.widget in [c["widget"] for c in self._campos_flujo] or event.widget in (self.etrOtro, self.etrObs):
			return
		return self._on_enter_en_campo(event)

	def _on_enter_en_campo(self, event=None):
		now = time.monotonic()
		# 1. Anti-rebote al abrir la ventana (evita que el Enter del escáner cierre antes de ver)
		if (now - self._opened_at) < 0.28:
			return "break"
		# 2. Anti-ráfaga de escaneo accidental
		if now < self._scanner_burst_until:
			return "break"

		# Normalizar Estado y Situación antes de validar
		self._normalizar_combo(self.esta, self.ESTADOS_ATAJOS)
		self._normalizar_combo(self.situ, self.SITUACIONES_ATAJOS)

		widget_actual = event.widget if event is not None else None
		vacio = self._obtener_siguiente_obligatorio_vacio(despues_de=widget_actual)
		if vacio is not None:
			self._resaltar_vacios()
			w = vacio["widget"]
			w.focus_set()
			w.after_idle(lambda target=w: self._seleccionar_todo(target))
			_beep_async("warn")
			sug = f"escriba '/' para '{vacio['default']}' o " if not vacio["es_combo"] else ""
			self._set_inline_status(
				f"⚠️ Falta '{vacio['nombre']}' — complételo ({sug}pulse F4 para llenar todos los vacíos).",
				"warn"
			)
			return "break"

		self.actualizar_det()
		return "break"

	# -------------------------------------------------------------------------
	# LÓGICA DE DATOS Y ACTUALIZACIÓN
	# -------------------------------------------------------------------------
	def cancelar_codigo(self):
		self.accion = 1
		self.guardado_exitoso = False
		try:
			self.grab_release()
		except Exception:
			pass
		self.destroy()

	def _on_desuso_ocp_manual(self, _event=None):
		"""Marca que el usuario seleccionó explícitamente un valor para Desuso OCP (4)."""
		self._desuso_ocp_manual = True

	def _actualizar_estado_desuso_ocp(self, autosugerir: bool = True):
		"""
		Habilita y resalta 'Desuso OCP (4)' automáticamente cuando Situación es DESUSO
		o el bien se está inventariando en un ambiente bajo custodia de la OCP (sin ser USO).
		Sugiere automáticamente Propuesto para baja o Disponible para asignación en uso
		mientras el usuario no haya elegido otra opción manualmente.
		"""
		if self._cargando_bien or not hasattr(self, "cbxDesusoOcp"):
			return

		sit_u = str(self.situ.get() or "").strip().upper()
		est_u = str(self.esta.get() or "").strip().upper()
		es_desuso = sit_u in ("D", "DESUSO", "EN DESUSO")
		es_uso = sit_u in ("U", "USO", "EN USO")

		habilitar = es_desuso or (self._es_contexto_ocp and not es_uso)

		if habilitar:
			self.cbxDesusoOcp.config(state="readonly")
			self.lblDesusoOcp.config(fg="#1d4ed8", font=("Segoe UI", 9, "bold"))
			if autosugerir and not self._desuso_ocp_manual:
				obs_u = str(self.obse.get() or "").upper()
				if est_u in ("M", "MALO", "C", "X", "CHATARRA", "A", "Y", "RAEE") or "BAJA" in obs_u:
					self.desuso_ocp.set("Propuesto para baja")
				elif "MANTENIMIENTO" in obs_u or "REPARACION" in obs_u or "REPARACIÓN" in obs_u:
					self.desuso_ocp.set("Propuesto para mantenimiento")
				elif est_u:
					self.desuso_ocp.set("Disponibles para asignación en uso")
		else:
			self.cbxDesusoOcp.config(state="disabled")
			self.lblDesusoOcp.config(fg="#94a3b8", font=("Segoe UI", 9, "normal"))
			if es_uso:
				self.desuso_ocp.set("")
				self._desuso_ocp_manual = False

	def buscar_cod(self, *args):
		r = buscar_bien_d(1, self.codigo)
		self.codi.set(self.codigo or "")
		self._cargando_bien = True
		try:
			datos = [
				'deno', 'inve', 'acta', 'marc', 'seri', 'mode', 'fech', 'dadq', 'colo', 'esta',
				'dime', 'obse', 'otro', 'situ', 'codp', 'txtNota', 'tipo', 'valo', 'ctac', 'cint'
			]
			valor_desuso_guardado = ""
			for i, dato in enumerate(datos):
				valor_original = r[0][i]
				valor = str(valor_original) if valor_original is not None else ''
				if dato == 'valo':
					valor = '{:,.2f}'.format(float(valor_original or 0))
					getattr(self, dato).set(valor)
				elif dato == 'txtNota':
					valor_desuso_guardado = extraer_desuso_ocp_de_texto(valor)
					self.desuso_ocp.set(valor_desuso_guardado)
					self.txtNota.delete("1.0", "end")
					self.txtNota.insert("1.0", limpiar_tag_desuso_ocp(valor))
				else:
					getattr(self, dato).set(valor)

			self._desuso_ocp_manual = bool(valor_desuso_guardado)
			if self._es_ocp_param is None:
				self._es_contexto_ocp = es_ambiente_custodia_ocp(oficina=self.inve.get())
			self._resaltar_vacios()
		except Exception as e:
			mb.showinfo(message=f"El código no existe. Detalle: {str(e)}", title="¡Atención!", parent=self)
			print(str(e))
		finally:
			self._cargando_bien = False
			self._actualizar_estado_desuso_ocp(autosugerir=True)

	def actualizar_det(self):
		self._normalizar_combo(self.esta, self.ESTADOS_ATAJOS)
		self._normalizar_combo(self.situ, self.SITUACIONES_ATAJOS)

		nota_combinada = inyectar_tag_desuso_ocp(
			self.txtNota.get("1.0", "end-1c").strip(),
			self.desuso_ocp.get().strip(),
		)
		self.data = [
			self.marc.get().strip(), self.mode.get().strip(), self.colo.get().strip(), self.seri.get().strip(),
			self.esta.get().strip(), self.dime.get().strip(), self.obse.get().strip(), self.otro.get().strip(),
			self.situ.get().strip(), self.fech.get().strip(), self.dadq.get().strip(),
			nota_combinada, self.tipo.get().strip()
		]

		self.data_c = [
			self.marc.get().strip(), self.mode.get().strip(), self.colo.get().strip(), self.seri.get().strip(),
			self.esta.get().strip(), self.dime.get().strip(), self.tipo.get().strip()
		]

		if any(val == "" for val in self.data_c):
			self._resaltar_vacios()
			primero = self._obtener_siguiente_obligatorio_vacio()
			if primero is not None:
				primero["widget"].focus_set()
				primero["widget"].after_idle(lambda w=primero["widget"]: self._seleccionar_todo(w))
			_beep_async("warn")
			self._set_inline_status(
				"⚠️ Los campos Marca, Modelo, Color, Tipo, Serie, Estado y Dimensión son obligatorios (pulse F4 para autocompletar).",
				"warn"
			)
			return

		try:
			self.validar_datos()
			actualizar_detalles(self.codi.get(), self.data)
			self.guardado_exitoso = True
			self.resumen_guardado = {
				"codigo": self.codi.get().strip(),
				"denominacion": self.deno.get().strip(),
				"estado": self.esta.get().strip(),
				"situacion": self.situ.get().strip(),
			}
			if self._mostrar_aviso_exito:
				mb.showinfo(message="Se actualizó correctamente.", title="Acontar S.A.C.", parent=self)
			try:
				self.grab_release()
			except Exception:
				pass
			self.destroy()
		except Exception as e:
			mb.showerror(message=f"Error al actualizar: {str(e)}", title="Error", parent=self)

	def actualizar_cod(self):
		j = self.codi.get().strip()
		if j == "":
			mb.showinfo(message="Ingrese un número de acta.", title="¡Atención!", parent=self)
		else:
			try:
				Acta = self.aact.get()
				now = datetime.now()
				F_inv = now.strftime("%d/%m/%Y %H:%M:%S")
				data = [Acta, F_inv, self.user, self.team]

				actualizar_registro(self.codi.get(), data)
				self.buscar()
				self.buscar_cod()
				mb.showinfo(message="Se actualizó correctamente.", title="Actualización", parent=self)
			except Exception:
				mb.showerror(message="Ocurrió un error al actualizar el registro.", title="Error", parent=self)

	def validar_datos(self):
		r = buscar_bien_d(2, self.codigo)
		r_lista = list(r[0])
		if self.data_c == r_lista:
			print("Si coinciden")
		else:
			insertar = cambio_detalles(self.codigo)
			try:
				insertar_tabla2(insertar)
			except Exception as e:
				print(f"Este es el error se duplican {str(e)}")
			print("No coinciden")
