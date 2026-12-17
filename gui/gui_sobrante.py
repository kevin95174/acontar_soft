import threading
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox as mb
from gui.gui_print import Window_print
from db.query import (
	delete_sobrante, 
	registrar_sobrantes, 
	mostrar_sobrantes, 
	mostrar_d_personal, 
	actualizar_sobrante,
	obtener_denominaciones_sugeridas,
)
from label.label_sobrante import build_label_sobrante
from utils.helpers import resource_path
from utils.brand_theme import BRAND_RED_DARK, BRAND_RED_TEXT, BRAND_RED_SOFT, BRAND_RED_BORDER

class Window_surplus(tk.Toplevel):
	"""Ventana de registro, consulta y administración de bienes sobrantes."""
	def __init__(self, root=None, valor=None):
		super().__init__(root)
		self.title("Gestión de Bienes Sobrantes")
		self.geometry("1240x760")
		self.minsize(1050, 620)
		self.configure(bg="#f8fafc")
		self.resizable(True, True)

		self._cargar_icono()
		self._centrar_ventana(1240, 760)
		self._configurar_estilos()

		self.variables()
		self.widgets()
		self.tree_view()

		if valor:
			self.acta.set(valor)
			self.buscar()
		else:
			self.mostrar_todos()

	def _cargar_icono(self):
		try:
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

	def _configurar_estilos(self):
		style = ttk.Style(self)

		# Cards Frame
		style.configure("Sobrante.TLabelframe",
			background="#ffffff",
			relief="solid",
			borderwidth=1,
			bordercolor="#e2e8f0"
		)
		style.configure("Sobrante.TLabelframe.Label",
			background="#ffffff",
			foreground="#334155",
			font=("Segoe UI", 9, "bold")
		)

		# Treeview
		style.configure("Sobrante.Treeview",
			background="#ffffff",
			fieldbackground="#ffffff",
			foreground="#0f172a",
			font=("Segoe UI", 9),
			rowheight=24
		)
		style.configure("Sobrante.Treeview.Heading",
			background="#f1f5f9",
			foreground="#475569",
			font=("Segoe UI", 8, "bold"),
			relief="flat",
			padding=(6, 6)
		)
		style.map("Sobrante.Treeview",
			background=[("selected", "#2563eb")],
			foreground=[("selected", "#ffffff")]
		)

	def variables(self):
		self.acta = tk.StringVar()
		self.local = tk.StringVar()
		self.area = tk.StringVar()
		self.oficina = tk.StringVar()
		self.den = tk.StringVar()
		self.estado = tk.StringVar(value="BUENO")
		self.marca = tk.StringVar(value="S/M")
		self.modelo = tk.StringVar(value="S/M")
		self.serie = tk.StringVar(value="S/S")
		self.color = tk.StringVar()
		self.dim = tk.StringVar(value="S/D")
		self.obs = tk.StringVar(value="N/A")
		self.tip = tk.StringVar(value="S/T")
		self.otr = tk.StringVar()
		self.sit = tk.StringVar()
		self.cb = tk.IntVar(value=1)
		self.item_actual = None

	def widgets(self):
		contenedor = tk.Frame(self, bg="#f8fafc")
		contenedor.pack(fill="both", expand=True, padx=12, pady=10)

		# =========================================================================
		# PANEL SUPERIOR: CARDS DE FORMULARIO Y ACCIONES
		# =========================================================================
		f_top = tk.Frame(contenedor, bg="#f8fafc")
		f_top.pack(fill="x", pady=(0, 10))

		# 1. Card Ubicación y Ficha
		card_ubi = ttk.LabelFrame(f_top, text=" 📍 Ficha y Ubicación ", style="Sobrante.TLabelframe", padding=10)
		card_ubi.pack(side="left", fill="both", padx=(0, 8))

		ttk.Label(card_ubi, text="Ficha / Acta:").grid(row=0, column=0, padx=4, pady=3, sticky="w")
		f_acta = tk.Frame(card_ubi, bg="#ffffff")
		f_acta.grid(row=0, column=1, padx=4, pady=3, sticky="ew")

		self.etrActa = ttk.Entry(f_acta, textvariable=self.acta, width=8, justify="center")
		self.etrActa.pack(side="left", padx=(0, 4))
		self.etrActa.bind("<Return>", lambda _e: self.buscar())

		btnBuscarActa = ttk.Button(f_acta, text="🔍", width=3, command=self.buscar)
		btnBuscarActa.pack(side="left")

		ttk.Label(card_ubi, text="Local:").grid(row=1, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_ubi, textvariable=self.local, width=22).grid(row=1, column=1, padx=4, pady=3, sticky="ew")

		ttk.Label(card_ubi, text="Área:").grid(row=2, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_ubi, textvariable=self.area, width=22).grid(row=2, column=1, padx=4, pady=3, sticky="ew")

		ttk.Label(card_ubi, text="Oficina:").grid(row=3, column=0, padx=4, pady=3, sticky="w")
		ttk.Entry(card_ubi, textvariable=self.oficina, width=22).grid(row=3, column=1, padx=4, pady=3, sticky="ew")

		card_ubi.columnconfigure(1, weight=1)

		# 2. Card Datos del Bien Sobrante
		card_bien = ttk.LabelFrame(f_top, text=" 📦 Especificaciones del Bien Sobrante ", style="Sobrante.TLabelframe", padding=10)
		card_bien.pack(side="left", fill="both", expand=True, padx=4)

		# Fila 0: Denominación (ancho completo)
		ttk.Label(card_bien, text="Denominación:").grid(row=0, column=0, padx=4, pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.den, font=("Segoe UI", 9, "bold")).grid(row=0, column=1, columnspan=5, padx=4, pady=2, sticky="ew")

		# Fila 1: Estado, Marca, Modelo
		ttk.Label(card_bien, text="Estado:").grid(row=1, column=0, padx=4, pady=2, sticky="w")
		cbx_estado = ttk.Combobox(card_bien, textvariable=self.estado, values=["BUENO", "REGULAR", "MALO", "CHATARRA"], width=12)
		cbx_estado.grid(row=1, column=1, padx=4, pady=2, sticky="ew")

		ttk.Label(card_bien, text="Marca:").grid(row=1, column=2, padx=(8, 4), pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.marca, width=14).grid(row=1, column=3, padx=4, pady=2, sticky="ew")

		ttk.Label(card_bien, text="Modelo:").grid(row=1, column=4, padx=(8, 4), pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.modelo, width=14).grid(row=1, column=5, padx=4, pady=2, sticky="ew")

		# Fila 2: Serie, Tipo, Color
		ttk.Label(card_bien, text="Serie:").grid(row=2, column=0, padx=4, pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.serie, width=12).grid(row=2, column=1, padx=4, pady=2, sticky="ew")

		ttk.Label(card_bien, text="Tipo:").grid(row=2, column=2, padx=(8, 4), pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.tip, width=14).grid(row=2, column=3, padx=4, pady=2, sticky="ew")

		ttk.Label(card_bien, text="Color:").grid(row=2, column=4, padx=(8, 4), pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.color, width=14).grid(row=2, column=5, padx=4, pady=2, sticky="ew")

		# Fila 3: Dimensión, Situación, Otros
		ttk.Label(card_bien, text="Dimensión:").grid(row=3, column=0, padx=4, pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.dim, width=12).grid(row=3, column=1, padx=4, pady=2, sticky="ew")

		ttk.Label(card_bien, text="Situación:").grid(row=3, column=2, padx=(8, 4), pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.sit, width=14).grid(row=3, column=3, padx=4, pady=2, sticky="ew")

		ttk.Label(card_bien, text="Otros:").grid(row=3, column=4, padx=(8, 4), pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.otr, width=14).grid(row=3, column=5, padx=4, pady=2, sticky="ew")

		# Fila 4: Observaciones y Nota
		ttk.Label(card_bien, text="Observación:").grid(row=4, column=0, padx=4, pady=2, sticky="w")
		ttk.Entry(card_bien, textvariable=self.obs).grid(row=4, column=1, columnspan=2, padx=4, pady=2, sticky="ew")

		ttk.Label(card_bien, text="Nota:").grid(row=4, column=3, padx=(8, 4), pady=2, sticky="w")
		self.txtNota = tk.Text(card_bien, height=2, width=16, font=("Segoe UI", 9), relief="solid", bd=1)
		self.txtNota.grid(row=4, column=4, columnspan=2, padx=4, pady=2, sticky="ew")

		card_bien.columnconfigure(1, weight=1)
		card_bien.columnconfigure(3, weight=1)
		card_bien.columnconfigure(5, weight=1)

		# 3. Card Acciones
		card_acc = ttk.LabelFrame(f_top, text=" ⚡ Acciones ", style="Sobrante.TLabelframe", padding=10)
		card_acc.pack(side="left", fill="y", padx=(8, 0))

		btnReg = ttk.Button(card_acc, text="➕ Registrar", command=self.registrar)
		btnReg.pack(fill="x", pady=2)

		btnMod = ttk.Button(card_acc, text="💾 Modificar", command=self.modificar)
		btnMod.pack(fill="x", pady=2)

		btnDel = ttk.Button(card_acc, text="🗑️ Eliminar", command=self.eliminar)
		btnDel.pack(fill="x", pady=2)

		btnImp = ttk.Button(card_acc, text="🖨️ Imprimir", command=self.imprimir_etiqueta)
		btnImp.pack(fill="x", pady=2)

		btnLimpiar = ttk.Button(card_acc, text="🧹 Limpiar", command=self.limpiar)
		btnLimpiar.pack(fill="x", pady=2)

		# =========================================================================
		# PANEL INFERIOR: TREEVIEW Y TABLA
		# =========================================================================
		frame_tabla = ttk.LabelFrame(contenedor, text=" 📋 Lista de Bienes Sobrantes Registrados ", style="Sobrante.TLabelframe", padding=8)
		frame_tabla.pack(fill="both", expand=True)

		self.frame_tabla = frame_tabla

	def tree_view(self):
		cab = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18)
		self.tree = ttk.Treeview(self.frame_tabla, columns=cab, show="headings", style="Sobrante.Treeview")

		self.tree.heading(1,  text="#",             anchor="center")
		self.tree.heading(2,  text="Item",          anchor="center")
		self.tree.heading(3,  text="Acta",          anchor="center")
		self.tree.heading(4,  text="Local")
		self.tree.heading(5,  text="Área")
		self.tree.heading(6,  text="Oficina")
		self.tree.heading(7,  text="Denominación")
		self.tree.heading(8,  text="Estado",        anchor="center")
		self.tree.heading(9,  text="Marca")
		self.tree.heading(10, text="Modelo")
		self.tree.heading(11, text="Serie")
		self.tree.heading(12, text="Tipo")
		self.tree.heading(13, text="Color")
		self.tree.heading(14, text="Dimensión")
		self.tree.heading(15, text="Otros")
		self.tree.heading(16, text="Situación")
		self.tree.heading(17, text="Observaciones")
		self.tree.heading(18, text="Nota")

		self.tree.column(1,  width=40,  anchor="center", stretch=False)
		self.tree.column(2,  width=50,  anchor="center", stretch=False)
		self.tree.column(3,  width=55,  anchor="center", stretch=False)
		self.tree.column(4,  width=120, stretch=False)
		self.tree.column(5,  width=120, stretch=False)
		self.tree.column(6,  width=130, stretch=False)
		self.tree.column(7,  width=260, stretch=False)
		self.tree.column(8,  width=75,  anchor="center", stretch=False)
		self.tree.column(9,  width=95,  stretch=False)
		self.tree.column(10, width=95,  stretch=False)
		self.tree.column(11, width=95,  stretch=False)
		self.tree.column(12, width=90,  stretch=False)
		self.tree.column(13, width=90,  stretch=False)
		self.tree.column(14, width=90,  stretch=False)
		self.tree.column(15, width=90,  stretch=False)
		self.tree.column(16, width=90,  stretch=False)
		self.tree.column(17, width=120, stretch=False)
		self.tree.column(18, width=120, stretch=False)

		self.tree.tag_configure("odd",  background="#ffffff")
		self.tree.tag_configure("even", background="#f8fafc")

		scrollbarV = ttk.Scrollbar(self.frame_tabla, orient=tk.VERTICAL,   command=self.tree.yview)
		scrollbarH = ttk.Scrollbar(self.frame_tabla, orient=tk.HORIZONTAL, command=self.tree.xview)
		self.tree.configure(yscroll=scrollbarV.set, xscroll=scrollbarH.set)

		self.tree.grid(column=0, row=0, sticky="nsew")
		scrollbarV.grid(column=1, row=0, sticky="ns")
		scrollbarH.grid(column=0, row=1, sticky="ew")

		self.frame_tabla.rowconfigure(0, weight=1)
		self.frame_tabla.columnconfigure(0, weight=1)

		self.tree.bind("<Double-Button-1>", self.mostrar_datos)

		# =========================================================================
		# FOOTER BAR: CONTADOR Y TIPS
		# =========================================================================
		frame_footer = tk.Frame(self.frame_tabla.master, bg="#f8fafc")
		frame_footer.pack(fill="x", pady=(8, 0))

		frame_chip = tk.Frame(frame_footer, bg="#eff6ff", bd=1, relief="solid")
		frame_chip.pack(side="left")
		self.lbl_total = tk.Label(
			frame_chip,
			text="📦  0 bienes sobrantes",
			bg="#eff6ff",
			fg="#1d4ed8",
			font=("Segoe UI", 9, "bold"),
			padx=10,
			pady=4
		)
		self.lbl_total.pack()

		btnVerTodos = ttk.Button(frame_footer, text="🔄 Ver Todos", command=self.mostrar_todos)
		btnVerTodos.pack(side="left", padx=10)

		lbl_tip = tk.Label(
			frame_footer,
			text="💡 Doble clic en una fila para cargar datos en el formulario",
			bg="#f8fafc",
			fg="#64748b",
			font=("Segoe UI", 8, "italic")
		)
		lbl_tip.pack(side="left", padx=4)

	# -------------------------------------------------------------------------
	# LÓGICA DE DATOS
	# -------------------------------------------------------------------------
	def buscar(self):
		acta_val = self.acta.get().strip()
		if acta_val == "":
			valores = mostrar_sobrantes(1, 2)
		else:
			valores = mostrar_sobrantes(acta_val, 1)
			try:
				r = mostrar_d_personal(acta_val)
				if r and len(r) > 0 and len(r[0]) > 3:
					self.local.set(r[0][1] or "")
					self.area.set(r[0][2] or "")
					self.oficina.set(r[0][3] or "")
			except Exception:
				pass

		try:
			for item in self.tree.get_children():
				self.tree.delete(item)
			for cell, lista in enumerate(valores or [], 1):
				b = list(lista)
				b.insert(0, str(cell))
				tag = "odd" if cell % 2 == 1 else "even"
				self.tree.insert("", tk.END, values=b, tags=(tag,))
			n = len(valores or [])
			self.lbl_total.config(text=f"📦  {n} {'sobrante' if n == 1 else 'bienes sobrantes'}")
		except Exception as e:
			mb.showerror(title="Error", message=f"Ocurrió un error al buscar:\n{e}", parent=self)
			self.focus_set()

	def mostrar_todos(self):
		try:
			valores = mostrar_sobrantes(1, 2)
			for item in self.tree.get_children():
				self.tree.delete(item)
			for cell, lista in enumerate(valores or [], 1):
				b = list(lista)
				b.insert(0, str(cell))
				tag = "odd" if cell % 2 == 1 else "even"
				self.tree.insert("", tk.END, values=b, tags=(tag,))
			n = len(valores or [])
			self.lbl_total.config(text=f"📦  {n} {'sobrante' if n == 1 else 'bienes sobrantes'}")
		except Exception as e:
			print(f"Error en mostrar_todos: {e}")

	def mostrar(self):
		acta_val = self.acta.get().strip()
		if acta_val:
			self.buscar()
		else:
			self.mostrar_todos()

	def registrar(self, *args):
		aa = str(self.acta.get()).strip()
		bb = str(self.local.get()).strip()
		cc = str(self.area.get()).strip()
		dd = str(self.oficina.get()).strip()
		ee = str(self.den.get()).strip()
		ff = str(self.estado.get()).strip()
		gg = str(self.dim.get()).strip()
		hh = str(self.marca.get()).strip()
		ii = str(self.modelo.get()).strip()
		jj = str(self.serie.get()).strip()
		kk = str(self.color.get()).strip()
		ll = str(self.obs.get()).strip()
		mm = str(self.tip.get()).strip()
		nn = str(self.otr.get()).strip()
		oo = str(self.sit.get()).strip()
		pp = self.txtNota.get("1.0", "end-1c").strip()

		if not aa:
			mb.showwarning(title="Atención", message="Ingrese el número de Ficha / Acta.", parent=self)
			self.focus_set()
			return

		if not ee:
			mb.showwarning(title="Atención", message="Ingrese la denominación del bien sobrante.", parent=self)
			self.focus_set()
			return

		try:
			registrar_sobrantes(aa, bb, cc, dd, ee, ff, gg, hh, ii, jj, kk, ll, mm, nn, oo, pp)
			self.mostrar()
			self.limpiar()
			mb.showinfo(title="Acontar S.A.C.", message="Bien sobrante registrado con éxito.", parent=self)
			self.focus_set()
		except Exception as e:
			mb.showerror(title="Error al registrar", message=f"No se pudo registrar el bien sobrante:\n{e}", parent=self)
			self.focus_set()

	def modificar(self):
		curItem = self.tree.focus()
		if not curItem:
			mb.showwarning(title="Atención", message="Seleccione un registro de la tabla para modificar.", parent=self)
			self.focus_set()
			return

		vals = self.tree.item(curItem).get("values", [])
		if not vals or len(vals) < 2:
			return

		vnb = vals[1]  # item id
		v1 = self.acta.get().strip()
		v2 = self.local.get().strip()
		v3 = self.area.get().strip()
		v4 = self.oficina.get().strip()
		v5 = self.den.get().strip()
		v6 = self.estado.get().strip()
		v7 = self.dim.get().strip()
		v8 = self.marca.get().strip()
		v9 = self.modelo.get().strip()
		v10 = self.serie.get().strip()
		v11 = self.color.get().strip()
		v12 = self.obs.get().strip()
		v13 = self.tip.get().strip()
		v14 = self.otr.get().strip()
		v15 = self.sit.get().strip()
		v16 = self.txtNota.get("1.0", "end-1c").strip()

		data = [v1, v2, v3, v4, v5, v6, v7, v8, v9, v10, v11, v12, v13, v14, v15, v16]

		try:
			actualizar_sobrante(vnb, data)
			self.mostrar()
			mb.showinfo(title="Acontar S.A.C.", message="Registro actualizado correctamente.", parent=self)
			self.focus_set()
		except Exception as e:
			mb.showerror(title="Error al actualizar", message=f"Ocurrió un error:\n{e}", parent=self)
			self.focus_set()

	def eliminar(self, *args):
		curItem = self.tree.focus()
		if not curItem:
			mb.showwarning(title="Atención", message="Seleccione un bien de la tabla para eliminar.", parent=self)
			self.focus_set()
			return

		vals = self.tree.item(curItem).get("values", [])
		if not vals or len(vals) < 7:
			return

		item_id = vals[1]
		den_val = vals[6]

		confirm = mb.askyesno(
			title="Confirmar Eliminación",
			message=f"¿Está seguro de eliminar el bien sobrante Item [{item_id}]?\n\n{den_val}",
			parent=self
		)
		if not confirm:
			return

		try:
			delete_sobrante(item_id)
			self.mostrar()
			self.limpiar()
			mb.showinfo(title="Acontar S.A.C.", message="Registro eliminado exitosamente.", parent=self)
			self.focus_set()
		except Exception as e:
			mb.showerror(title="Error al eliminar", message=f"No se pudo eliminar el registro:\n{e}", parent=self)
			self.focus_set()

	def imprimir_etiqueta(self):
		"""Abre la ventana de impresión de etiquetas para sobrantes o genera la etiqueta directa."""
		curItem = self.tree.focus()
		if curItem:
			vals = self.tree.item(curItem).get("values", [])
			if vals and len(vals) > 6:
				item_id = vals[1]
				loc = vals[3] or self.local.get().strip()
				are = vals[4] or self.area.get().strip()
				ofi = vals[5] or self.oficina.get().strip()
				den = vals[6] or self.den.get().strip()
				try:
					build_label_sobrante(item_id, loc, are, ofi, den)
					mb.showinfo(title="Impresión", message=f"Etiqueta enviada para el Item [{item_id}].", parent=self)
					return
				except Exception as e:
					print(f"Error generando etiqueta directa: {e}")

		# Si no hay selección o falla, abrir la ventana Window_print con valor=2
		Window_print(self, valor=2)

	def limpiar(self):
		self.item_actual = None
		self.den.set("")
		self.estado.set("BUENO")
		self.marca.set("S/M")
		self.modelo.set("S/M")
		self.serie.set("S/S")
		self.color.set("")
		self.dim.set("S/D")
		self.obs.set("N/A")
		self.tip.set("S/T")
		self.otr.set("")
		self.sit.set("")
		self.txtNota.delete("1.0", "end")

	def mostrar_datos(self, *args):
		curItem = self.tree.focus()
		if not curItem:
			return

		vnb = self.tree.item(curItem).get("values", [])
		if not vnb or len(vnb) < 17:
			return

		self.item_actual = vnb[1]
		self.acta.set(vnb[2] if vnb[2] is not None else "")
		self.local.set(vnb[3] if vnb[3] is not None else "")
		self.area.set(vnb[4] if vnb[4] is not None else "")
		self.oficina.set(vnb[5] if vnb[5] is not None else "")
		self.den.set(vnb[6] if vnb[6] is not None else "")
		self.estado.set(vnb[7] if vnb[7] is not None else "BUENO")
		self.marca.set(vnb[8] if vnb[8] is not None else "S/M")
		self.modelo.set(vnb[9] if vnb[9] is not None else "S/M")
		self.serie.set(vnb[10] if vnb[10] is not None else "S/S")
		self.tip.set(vnb[11] if vnb[11] is not None else "S/T")
		self.color.set(vnb[12] if vnb[12] is not None else "")
		self.dim.set(vnb[13] if vnb[13] is not None else "S/D")
		self.otr.set(vnb[14] if vnb[14] is not None else "")
		self.sit.set(vnb[15] if vnb[15] is not None else "")
		self.obs.set(vnb[16] if vnb[16] is not None else "N/A")
		self.txtNota.delete("1.0", "end")
		if len(vnb) > 17 and vnb[17]:
			self.txtNota.insert("1.0", str(vnb[17]))


class DialogoSobranteRapido(tk.Toplevel):
	"""
	Registro rápido e intuitivo de Bienes Sobrantes directamente desde la pantalla
	principal de inventario (`gui_app.py`).
	- Hereda automáticamente Ficha/Acta, Local, Área, Oficina y Responsable.
	- Autocompletado predictivo de Denominación desde el padrón/catálogo.
	- Cantidad por lote (1..50) para registrar varios sobrantes iguales en un clic.
	- Atajos de teclado rápidos (1 tecla para Estado/Situación, `/` o `F3` por campo,
	  `F4` completar vacíos, `Ctrl+Enter` Guardar y Otro, `Esc` Cerrar).
	"""

	_CACHE_DENOMS = None
	ESTADOS = ("BUENO", "REGULAR", "MALO", "CHATARRA", "RAEE")
	SITUACIONES = ("USO", "DESUSO")
	ATAJOS_ESTADO = {"b": "BUENO", "n": "BUENO", "r": "REGULAR", "m": "MALO", "c": "CHATARRA", "a": "RAEE"}
	ATAJOS_SIT = {"u": "USO", "d": "DESUSO"}

	def __init__(
		self,
		root,
		acta: str,
		local: str = "",
		area: str = "",
		oficina: str = "",
		responsable: str = "",
		codigo_leido: str = "",
		imprimir_defecto: bool = False,
		on_saved=None,
		on_ver_lista=None,
	):
		super().__init__(root)
		self.root = root
		self.acta_val = str(acta or "").strip()
		self.local_val = str(local or "").strip()
		self.area_val = str(area or "").strip()
		self.oficina_val = str(oficina or "").strip()
		self.resp_val = str(responsable or "").strip()
		self.on_saved = on_saved
		self.on_ver_lista = on_ver_lista
		self.registrados_sesion = 0
		self._popup_sug = None
		self._listbox_sug = None

		# Cargar datos de ubicación si faltaran pero sí vino el acta
		if self.acta_val and not (self.local_val or self.oficina_val):
			try:
				r = mostrar_d_personal(self.acta_val)
				if r and len(r[0]) > 3:
					self.local_val = str(r[0][1] or "").strip()
					self.area_val = str(r[0][2] or "").strip()
					self.oficina_val = str(r[0][3] or "").strip()
			except Exception:
				pass

		# Cachear denominaciones para autocompletado instantáneo
		if DialogoSobranteRapido._CACHE_DENOMS is None:
			DialogoSobranteRapido._CACHE_DENOMS = obtener_denominaciones_sugeridas()
		self._denoms = DialogoSobranteRapido._CACHE_DENOMS or []

		self.title(f"➕ Agregar Bien Sobrante — Ficha / Acta {self.acta_val}")
		self.configure(bg="#f8fafc")
		self.resizable(True, True)
		self.minsize(640, 440)
		self._cargar_icono()
		self._centrar(720, 500)

		# Variables del formulario
		self.var_den = tk.StringVar()
		self.var_estado = tk.StringVar(value="BUENO")
		self.var_situacion = tk.StringVar(value="USO")
		self.var_cantidad = tk.IntVar(value=1)
		self.var_marca = tk.StringVar(value="S/M")
		self.var_modelo = tk.StringVar(value="S/M")
		self.var_serie = tk.StringVar(value="S/S")
		self.var_color = tk.StringVar(value="")
		self.var_tipo = tk.StringVar(value="S/T")
		self.var_dim = tk.StringVar(value="S/D")
		self.var_otros = tk.StringVar(value="")
		obs_ini = f"Código sin padrón: {codigo_leido}" if codigo_leido else ""
		self.var_obs = tk.StringVar(value=obs_ini)
		self.var_imprimir = tk.BooleanVar(value=bool(imprimir_defecto))

		self._construir_ui()
		self._configurar_atajos()
		self.lift()
		self.focus_force()
		self.after(30, lambda: self.etr_den.focus_set())

	def _cargar_icono(self):
		try:
			self.iconbitmap(resource_path("img/favicon.ico"))
		except Exception:
			pass

	def _centrar(self, w, h):
		self.update_idletasks()
		sw = self.winfo_screenwidth()
		sh = self.winfo_screenheight()
		tw = min(w, max(640, sw - 40))
		th = min(h, max(440, sh - 70))
		x = max(0, (sw - tw) // 2)
		y = max(0, (sh - th) // 2)
		self.geometry(f"{tw}x{th}+{x}+{y}")

	def _construir_ui(self):
		cont = tk.Frame(self, bg="#f8fafc")
		cont.pack(fill="both", expand=True, padx=14, pady=12)

		# 1. Banner de ubicación heredada (tinte rubí suave corporativo)
		banner = tk.Frame(
			cont,
			bg=BRAND_RED_SOFT,
			highlightbackground=BRAND_RED_BORDER,
			highlightthickness=1,
			bd=0,
			padx=12,
			pady=8,
		)
		banner.pack(fill="x", pady=(0, 10))

		top_b = tk.Frame(banner, bg=BRAND_RED_SOFT)
		top_b.pack(fill="x")
		tk.Label(
			top_b,
			text=f"➕ Nuevo Bien Sobrante — Ficha / Acta N° {self.acta_val}",
			font=("Segoe UI", 10, "bold"),
			bg=BRAND_RED_SOFT,
			fg=BRAND_RED_DARK,
		).pack(side="left")

		self.lbl_contador_sesion = tk.Label(
			top_b,
			text="",
			font=("Segoe UI", 8, "bold"),
			bg=BRAND_RED_SOFT,
			fg="#166534",
		)
		self.lbl_contador_sesion.pack(side="right")

		ubi_txt = " · ".join(p for p in (self.local_val, self.area_val, self.oficina_val) if p) or "Ubicación según Acta"
		if self.resp_val:
			ubi_txt += f"   |   👤 {self.resp_val}"
		tk.Label(
			banner,
			text=f"📍 {ubi_txt}",
			font=("Segoe UI", 8),
			bg=BRAND_RED_SOFT,
			fg=BRAND_RED_TEXT,
			anchor="w",
		).pack(fill="x", pady=(2, 0))

		# 2. Card principal del formulario
		card = tk.Frame(cont, bg="#ffffff", bd=1, relief="solid", padx=14, pady=12)
		card.pack(fill="both", expand=True)
		card.columnconfigure(1, weight=1)
		card.columnconfigure(3, weight=1)
		card.columnconfigure(5, weight=1)

		# Fila 0: Denominación (obligatorio + predictivo)
		tk.Label(
			card, text="Denominación (*):", font=("Segoe UI", 9, "bold"), bg="#ffffff", fg="#0f172a"
		).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=(0, 8))

		self.etr_den = ttk.Entry(card, textvariable=self.var_den, font=("Segoe UI", 10, "bold"))
		self.etr_den.grid(row=0, column=1, columnspan=5, sticky="ew", pady=(0, 8))
		self.etr_den.bind("<KeyRelease>", self._on_den_keyrelease)
		self.etr_den.bind("<Down>", self._enfocar_sugerencias)
		self.etr_den.bind("<Escape>", lambda _e: self._cerrar_sugerencias())

		# Fila 1: Estado | Situación | Cantidad
		tk.Label(card, text="Estado [B/R/M/C/A]:", font=("Segoe UI", 9, "bold"), bg="#ffffff", fg="#334155").grid(
			row=1, column=0, sticky="w", padx=(0, 6), pady=5
		)
		self.cbx_estado = ttk.Combobox(card, textvariable=self.var_estado, values=self.ESTADOS, state="readonly", width=13)
		self.cbx_estado.grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=5)
		self.cbx_estado.bind("<Key>", self._atajo_estado)

		tk.Label(card, text="Situación [U/D]:", font=("Segoe UI", 9, "bold"), bg="#ffffff", fg="#334155").grid(
			row=1, column=2, sticky="w", padx=(0, 6), pady=5
		)
		self.cbx_sit = ttk.Combobox(card, textvariable=self.var_situacion, values=self.SITUACIONES, state="readonly", width=11)
		self.cbx_sit.grid(row=1, column=3, sticky="ew", padx=(0, 10), pady=5)
		self.cbx_sit.bind("<Key>", self._atajo_situacion)

		tk.Label(card, text="Cantidad:", font=("Segoe UI", 9, "bold"), bg="#ffffff", fg="#334155").grid(
			row=1, column=4, sticky="w", padx=(0, 6), pady=5
		)
		self.spn_cant = ttk.Spinbox(card, from_=1, to=50, textvariable=self.var_cantidad, width=7, justify="center")
		self.spn_cant.grid(row=1, column=5, sticky="w", pady=5)

		# Separador visual sutil
		ttk.Separator(card, orient="horizontal").grid(row=2, column=0, columnspan=6, sticky="ew", pady=(8, 8))

		# Fila 3: Marca | Modelo | Serie
		tk.Label(card, text="Marca:", font=("Segoe UI", 9), bg="#ffffff", fg="#334155").grid(row=3, column=0, sticky="w", padx=(0, 6), pady=4)
		self.etr_marca = ttk.Entry(card, textvariable=self.var_marca)
		self.etr_marca.grid(row=3, column=1, sticky="ew", padx=(0, 10), pady=4)

		tk.Label(card, text="Modelo:", font=("Segoe UI", 9), bg="#ffffff", fg="#334155").grid(row=3, column=2, sticky="w", padx=(0, 6), pady=4)
		self.etr_modelo = ttk.Entry(card, textvariable=self.var_modelo)
		self.etr_modelo.grid(row=3, column=3, sticky="ew", padx=(0, 10), pady=4)

		tk.Label(card, text="Serie:", font=("Segoe UI", 9), bg="#ffffff", fg="#334155").grid(row=3, column=4, sticky="w", padx=(0, 6), pady=4)
		self.etr_serie = ttk.Entry(card, textvariable=self.var_serie)
		self.etr_serie.grid(row=3, column=5, sticky="ew", pady=4)

		# Fila 4: Color | Tipo | Dimensión
		tk.Label(card, text="Color:", font=("Segoe UI", 9), bg="#ffffff", fg="#334155").grid(row=4, column=0, sticky="w", padx=(0, 6), pady=4)
		self.etr_color = ttk.Entry(card, textvariable=self.var_color)
		self.etr_color.grid(row=4, column=1, sticky="ew", padx=(0, 10), pady=4)

		tk.Label(card, text="Tipo:", font=("Segoe UI", 9), bg="#ffffff", fg="#334155").grid(row=4, column=2, sticky="w", padx=(0, 6), pady=4)
		self.etr_tipo = ttk.Entry(card, textvariable=self.var_tipo)
		self.etr_tipo.grid(row=4, column=3, sticky="ew", padx=(0, 10), pady=4)

		tk.Label(card, text="Dimensión:", font=("Segoe UI", 9), bg="#ffffff", fg="#334155").grid(row=4, column=4, sticky="w", padx=(0, 6), pady=4)
		self.etr_dim = ttk.Entry(card, textvariable=self.var_dim)
		self.etr_dim.grid(row=4, column=5, sticky="ew", pady=4)

		# Fila 5: Observación | Otros
		tk.Label(card, text="Observación:", font=("Segoe UI", 9), bg="#ffffff", fg="#334155").grid(row=5, column=0, sticky="w", padx=(0, 6), pady=4)
		self.etr_obs = ttk.Entry(card, textvariable=self.var_obs)
		self.etr_obs.grid(row=5, column=1, columnspan=3, sticky="ew", padx=(0, 10), pady=4)

		tk.Label(card, text="Otros:", font=("Segoe UI", 9), bg="#ffffff", fg="#334155").grid(row=5, column=4, sticky="w", padx=(0, 6), pady=4)
		self.etr_otros = ttk.Entry(card, textvariable=self.var_otros)
		self.etr_otros.grid(row=5, column=5, sticky="ew", pady=4)

		# Fila 6: Opciones y tips de teclado
		opts = tk.Frame(card, bg="#ffffff")
		opts.grid(row=6, column=0, columnspan=6, sticky="ew", pady=(10, 0))

		ttk.Checkbutton(
			opts,
			text="🖨️ Imprimir etiqueta al guardar",
			variable=self.var_imprimir,
		).pack(side="left")

		ttk.Button(
			opts,
			text="⚡ S/M · S/S (F4)",
			command=self._autocompletar_sin_datos,
		).pack(side="right")

		# 3. Barra de feedback inline (no bloqueante)
		self.lbl_feedback = tk.Label(
			cont,
			text="💡 Escriba la denominación (con autocompletado) y pulse Enter para avanzar. Ctrl+Enter guarda y prepara otro.",
			font=("Segoe UI", 8),
			bg="#f1f5f9",
			fg="#475569",
			anchor="w",
			padx=8,
			pady=5,
			relief="solid",
			bd=1,
		)
		self.lbl_feedback.pack(fill="x", pady=(8, 8))

		# 4. Barra de acciones inferior
		foot = tk.Frame(cont, bg="#f8fafc")
		foot.pack(fill="x")

		if callable(self.on_ver_lista):
			ttk.Button(
				foot,
				text="📋 Ver todos los Sobrantes",
				command=self._abrir_lista_completa,
			).pack(side="left")

		ttk.Button(foot, text="✖ Cerrar (Esc)", command=self._cerrar).pack(side="right")
		ttk.Button(
			foot,
			text="💾 Guardar y Cerrar",
			style="Primary.TButton",
			command=lambda: self._guardar(cerrar_despues=True),
		).pack(side="right", padx=(0, 6))
		ttk.Button(
			foot,
			text="➕ Guardar y Otro (Ctrl+Enter)",
			style="Success.TButton",
			command=lambda: self._guardar(cerrar_despues=False),
		).pack(side="right", padx=(0, 6))

	def _configurar_atajos(self):
		self.protocol("WM_DELETE_WINDOW", self._cerrar)
		self.bind("<Escape>", self._on_escape)
		self.bind("<F4>", lambda _e: self._autocompletar_sin_datos())
		self.bind("<Control-Return>", lambda _e: self._guardar(cerrar_despues=False))

		# Atajo '/' o F3 para autocompletar "S/M", "S/S", etc. en cada campo técnico
		defaults_campo = [
			(self.etr_marca, self.var_marca, "S/M"),
			(self.etr_modelo, self.var_modelo, "S/M"),
			(self.etr_serie, self.var_serie, "S/S"),
			(self.etr_color, self.var_color, "S/C"),
			(self.etr_tipo, self.var_tipo, "S/T"),
			(self.etr_dim, self.var_dim, "S/D"),
		]
		for entry, var, val_def in defaults_campo:
			def _fill(_e, v=var, d=val_def, w=entry):
				v.set(d)
				w.tk_focusNext().focus_set()
				return "break"
			entry.bind("<slash>", _fill)
			entry.bind("<F3>", _fill)
			entry.bind("<FocusIn>", lambda _e, w=entry: w.after_idle(lambda: w.select_range(0, tk.END)))

		# Navegación fluida con Enter entre campos
		orden_campos = [
			self.etr_den,
			self.cbx_estado,
			self.cbx_sit,
			self.spn_cant,
			self.etr_marca,
			self.etr_modelo,
			self.etr_serie,
			self.etr_color,
			self.etr_tipo,
			self.etr_dim,
			self.etr_obs,
		]
		for i, w in enumerate(orden_campos):
			nxt = orden_campos[i + 1] if i + 1 < len(orden_campos) else None
			def _on_ret(_e, cur=w, sig=nxt):
				if cur is self.etr_den and self._popup_sug is not None:
					# Si el popup está abierto y hay un match, dejar continuar tras cerrarlo
					self._cerrar_sugerencias()
				if sig is not None:
					sig.focus_set()
					return "break"
				self._guardar(cerrar_despues=True)
				return "break"
			w.bind("<Return>", _on_ret)

		self.etr_otros.bind("<Return>", lambda _e: self._guardar(cerrar_despues=True))

	def _atajo_estado(self, event):
		ch = (event.char or "").lower()
		if ch in self.ATAJOS_ESTADO:
			self.var_estado.set(self.ATAJOS_ESTADO[ch])
			return "break"

	def _atajo_situacion(self, event):
		ch = (event.char or "").lower()
		if ch in self.ATAJOS_SIT:
			self.var_situacion.set(self.ATAJOS_SIT[ch])
			return "break"

	def _autocompletar_sin_datos(self):
		pares = [
			(self.var_marca, "S/M"),
			(self.var_modelo, "S/M"),
			(self.var_serie, "S/S"),
			(self.var_color, "S/C"),
			(self.var_tipo, "S/T"),
			(self.var_dim, "S/D"),
		]
		for var, val in pares:
			if not var.get().strip():
				var.set(val)
		self._set_feedback("⚡ Campos vacíos completados con S/M · S/S · S/C · S/T · S/D.", "info")

	# ---- Autocompletado predictivo de Denominación ----
	def _on_den_keyrelease(self, event):
		if event.keysym in ("Up", "Down", "Return", "Escape", "Tab", "Shift_L", "Shift_R", "Control_L", "Control_R"):
			return
		txt = self.var_den.get().strip().upper()
		if len(txt) < 2 or not self._denoms:
			self._cerrar_sugerencias()
			return
		# Primero los que empiezan con txt, luego los que lo contienen
		pref = [d for d in self._denoms if d.startswith(txt)]
		cont = [d for d in self._denoms if txt in d and not d.startswith(txt)]
		matches = (pref + cont)[:12]
		if not matches or (len(matches) == 1 and matches[0] == txt):
			self._cerrar_sugerencias()
			return
		self._mostrar_sugerencias(matches)

	def _mostrar_sugerencias(self, items):
		if self._popup_sug is None or not self._popup_sug.winfo_exists():
			self._popup_sug = tk.Toplevel(self)
			self._popup_sug.wm_overrideredirect(True)
			self._popup_sug.configure(bg="#cbd5e1")
			self._listbox_sug = tk.Listbox(
				self._popup_sug,
				font=("Segoe UI", 9),
				bg="#ffffff",
				fg="#0f172a",
				selectbackground="#2563eb",
				selectforeground="#ffffff",
				activestyle="none",
				relief="flat",
				bd=0,
			)
			self._listbox_sug.pack(fill="both", expand=True, padx=1, pady=1)
			self._listbox_sug.bind("<ButtonRelease-1>", self._seleccionar_sugerencia)
			self._listbox_sug.bind("<Return>", self._seleccionar_sugerencia)
			self._listbox_sug.bind("<Escape>", lambda _e: (self._cerrar_sugerencias(), self.etr_den.focus_set()))

		self._listbox_sug.delete(0, tk.END)
		for it in items:
			self._listbox_sug.insert(tk.END, it)
		self._listbox_sug.selection_set(0)

		self.update_idletasks()
		x = self.etr_den.winfo_rootx()
		y = self.etr_den.winfo_rooty() + self.etr_den.winfo_height() + 1
		w = max(self.etr_den.winfo_width(), 360)
		h = min(len(items), 8) * 22 + 6
		self._popup_sug.geometry(f"{w}x{h}+{x}+{y}")
		self._popup_sug.lift()

	def _enfocar_sugerencias(self, _event=None):
		if self._popup_sug is not None and self._popup_sug.winfo_exists() and self._listbox_sug is not None:
			self._listbox_sug.focus_set()
			return "break"

	def _seleccionar_sugerencia(self, _event=None):
		if self._listbox_sug is None:
			return
		sel = self._listbox_sug.curselection()
		if sel:
			val = self._listbox_sug.get(sel[0])
			self.var_den.set(val)
			self.etr_den.icursor(tk.END)
		self._cerrar_sugerencias()
		self.cbx_estado.focus_set()
		return "break"

	def _cerrar_sugerencias(self):
		if self._popup_sug is not None:
			try:
				self._popup_sug.destroy()
			except Exception:
				pass
			self._popup_sug = None
			self._listbox_sug = None

	def _set_feedback(self, msg: str, nivel: str = "info"):
		pal = {
			"info": ("#f1f5f9", "#475569"),
			"ok": ("#dcfce7", "#166534"),
			"warn": ("#fef3c7", "#92400e"),
			"error": ("#fee2e2", "#991b1b"),
		}
		bg, fg = pal.get(nivel, pal["info"])
		self.lbl_feedback.config(text=msg, bg=bg, fg=fg)

	def _guardar(self, cerrar_despues: bool = False):
		self._cerrar_sugerencias()
		den = self.var_den.get().strip().upper()
		if not den:
			self._set_feedback("⚠️ Ingrese la Denominación del bien sobrante antes de guardar.", "warn")
			self.etr_den.focus_set()
			return

		try:
			cant = int(self.var_cantidad.get() or 1)
		except Exception:
			cant = 1
		cant = max(1, min(50, cant))

		est = self.var_estado.get().strip() or "BUENO"
		sit = self.var_situacion.get().strip() or "USO"
		marca = self.var_marca.get().strip() or "S/M"
		modelo = self.var_modelo.get().strip() or "S/M"
		serie = self.var_serie.get().strip() or "S/S"
		color = self.var_color.get().strip() or "S/C"
		tipo = self.var_tipo.get().strip() or "S/T"
		dim = self.var_dim.get().strip() or "S/D"
		obs = self.var_obs.get().strip()
		otros = self.var_otros.get().strip()

		ids_creados = []
		try:
			for _ in range(cant):
				new_id = registrar_sobrantes(
					self.acta_val,
					self.local_val,
					self.area_val,
					self.oficina_val,
					den,
					est,
					dim,
					marca,
					modelo,
					serie,
					color,
					obs,
					tipo,
					otros,
					sit,
					"",
				)
				if new_id:
					ids_creados.append(new_id)
		except Exception as e:
			self._set_feedback(f"❌ Error al registrar sobrante: {e}", "error")
			return

		# Agregar nueva denominación al caché para futuras sugerencias
		if den not in self._denoms:
			self._denoms.append(den)
			self._denoms.sort()

		# Impresión de etiquetas en segundo plano si está marcado
		if self.var_imprimir.get() and ids_creados:
			def _print_worker(id_list, loc, are, ofi, denom):
				for item_id in id_list:
					try:
						build_label_sobrante(item_id, loc, are, ofi, denom)
					except Exception as ex:
						print(f"Error imprimiendo etiqueta sobrante {item_id}: {ex}")
			threading.Thread(
				target=_print_worker,
				args=(list(ids_creados), self.local_val, self.area_val, self.oficina_val, den),
				daemon=True,
			).start()

		self.registrados_sesion += cant
		if callable(self.on_saved):
			try:
				self.on_saved(den, cant, ids_creados)
			except Exception:
				pass

		if cerrar_despues:
			self._cerrar()
			return

		# Limpiar para cargar otro bien sobrante al toque
		self.lbl_contador_sesion.config(
			text=f"✅ {self.registrados_sesion} registrado(s) en esta sesión"
		)
		ids_txt = f" (Item #{ids_creados[-1]})" if len(ids_creados) == 1 else (f" ({cant} ítems)" if cant > 1 else "")
		self._set_feedback(f"✅ Guardado: {den}{ids_txt} — Listo para registrar el siguiente sobrante.", "ok")
		self.var_den.set("")
		self.var_cantidad.set(1)
		self.var_marca.set("S/M")
		self.var_modelo.set("S/M")
		self.var_serie.set("S/S")
		self.var_color.set("")
		self.var_tipo.set("S/T")
		self.var_dim.set("S/D")
		self.var_obs.set("")
		self.var_otros.set("")
		self.etr_den.focus_set()

	def _abrir_lista_completa(self):
		cb = self.on_ver_lista
		self._cerrar()
		if callable(cb):
			cb()

	def _on_escape(self, _event=None):
		if self._popup_sug is not None and self._popup_sug.winfo_exists():
			self._cerrar_sugerencias()
			return "break"
		self._cerrar()
		return "break"

	def _cerrar(self):
		self._cerrar_sugerencias()
		try:
			self.destroy()
		except Exception:
			pass
