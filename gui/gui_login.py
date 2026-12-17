import sqlite3
import threading
import tkinter as tk
import os
from tkinter import Toplevel, ttk
from PIL import ImageTk, Image, ImageOps, ImageDraw
from tkinter import messagebox as mb
from db.query import (
	login,
	login_register,
	login_user,
	autenticar_usuario_offline,
	guardar_credenciales_locales_usuario,
)
from services.sync_service import SyncService
from utils.api_client import ApiManagerAcontarSacClient
from utils.config_helper import set_config
from utils.helpers import resource_path
from utils.brand_theme import (
	BRAND_RED,
	BRAND_RED_DARK,
	BRAND_RED_SOFT,
	BRAND_RED_BORDER,
	BRAND_SLATE_BTN,
	BRAND_SLATE_BTN_HOVER,
	envolver_ttk_con_foco,
)
from utils.project_manager import ProjectManager
from db.conex import set_database_path
from db.init_db import init_db


class Frame_login(ttk.Frame):
	"""Pantalla de inicio de sesión y sincronización inicial del sistema."""

	def __init__(self, root=None, db_path=None, sync_realizado=False, api_client=None, *args, **kwargs):
		super().__init__(root, *args, **kwargs)
		self.root = root
		self.db_path = db_path
		self.sync_realizado = sync_realizado
		self.api_client = api_client or getattr(root, 'api_client', None)

		self._configurar_ventana_raiz()
		self._configurar_estilos()
		self.pack(fill="both", expand=True)

		# Variables de registro de usuario (/query/response/create_user)
		self.vNomb = tk.StringVar()
		self.vApat = tk.StringVar()
		self.vAmat = tk.StringVar()
		self.vCorreo = tk.StringVar()
		self.vNdni = tk.StringVar()
		self.vUser = tk.StringVar()
		self.vPass = tk.StringVar()
		self.vEqui = tk.StringVar(value="operador")
		self.vEstado = tk.IntVar(value=1)

		# Variables de login
		self.user = tk.StringVar()
		self.passw = tk.StringVar()
		self.mostrar_pass = tk.BooleanVar(value=False)
		self.sync_status_var = tk.StringVar(value="")

		# Configuración multi-proyecto
		self.proyectos_dict = ProjectManager.load_projects()
		active_id = ProjectManager.get_active_project_id()
		nombre_activo = self.proyectos_dict.get(active_id, {}).get("name", "Proyecto 1 (api.acontarsac.com)")
		self.proyecto_activo_var = tk.StringVar(value=nombre_activo)

		self._crear_interfaz()

	# -------------------------------------------------------------------------
	# CONFIGURACIÓN DE VENTANA Y ESTILOS
	# -------------------------------------------------------------------------
	def _configurar_ventana_raiz(self):
		if not self.root:
			return
		try:
			self.root.configure(bg="#0f172a")
			w, h = 960, 580
			self.root.update_idletasks()
			sw = self.root.winfo_screenwidth()
			sh = self.root.winfo_screenheight()
			x = (sw - w) // 2
			y = (sh - h) // 2
			self.root.geometry(f"{w}x{h}+{x}+{y}")
			self.root.minsize(860, 520)
		except Exception:
			pass

	def _configurar_estilos(self):
		style = ttk.Style(self)
		style.configure("Login.TLabelframe",
			background="#ffffff",
			relief="solid",
			borderwidth=1,
			bordercolor="#e2e8f0"
		)
		style.configure("Login.TLabelframe.Label",
			background="#ffffff",
			foreground="#334155",
			font=("Segoe UI", 9, "bold")
		)

	# -------------------------------------------------------------------------
	# CONSTRUCCIÓN DE INTERFAZ (OPCIÓN 2: HERO BACKGROUND + FLOATING CARD)
	# -------------------------------------------------------------------------
	def _crear_interfaz(self):
		w_init, h_init = 960, 580

		# Canvas que ocupa el 100% de la ventana con la foto de fondo
		self.canvas_bg = tk.Canvas(
			self,
			width=w_init,
			height=h_init,
			bg="#0f172a",
			highlightthickness=0,
			bd=0
		)
		self.canvas_bg.pack(fill="both", expand=True)

		# Renderizado de fondo con la foto y efectos de contraste
		self._cargar_fondo_canvas(w_init, h_init)

		# Branding y propuesta de valor sobre la foto (lado izquierdo)
		self.brand_line = self.canvas_bg.create_rectangle(
			60, 120, 102, 123,
			fill=BRAND_RED,
			outline=""
		)
		self.txt_tag = self.canvas_bg.create_text(
			60, 140,
			text="SISTEMA DE CONTROL PATRIMONIAL",
			fill="#f8fafc",
			font=("Segoe UI", 9, "bold"),
			anchor="w"
		)
		self.txt_title = self.canvas_bg.create_text(
			60, 185,
			text="ACONTAR S.A.C.",
			fill="#ffffff",
			font=("Segoe UI", 26, "bold"),
			anchor="w"
		)
		self.txt_desc = self.canvas_bg.create_text(
			60, 235,
			text="Especialistas en Gestión, Inventario Físico\ny Conciliación Patrimonial de Activos.",
			fill="#e2e8f0",
			font=("Segoe UI", 12),
			anchor="w"
		)
		self.txt_feat1 = self.canvas_bg.create_text(
			60, 305,
			text="⚡  Toma de inventario rápida y sin errores",
			fill="#cbd5e1",
			font=("Segoe UI", 10),
			anchor="w"
		)
		self.txt_feat2 = self.canvas_bg.create_text(
			60, 340,
			text="🔄  Sincronización híbrida (Online / Offline)",
			fill="#cbd5e1",
			font=("Segoe UI", 10),
			anchor="w"
		)
		self.txt_feat3 = self.canvas_bg.create_text(
			60, 375,
			text="🏷️  Impresión y control de etiquetas de activos",
			fill="#cbd5e1",
			font=("Segoe UI", 10),
			anchor="w"
		)
		self.txt_copy = self.canvas_bg.create_text(
			60, 535,
			text="© Acontar Especialistas Contables S.A.C. Todos los derechos reservados.",
			fill="#94a3b8",
			font=("Segoe UI", 8),
			anchor="w"
		)

		# =====================================================================
		# TARJETA BLANCA FLOTANTE (LADO DERECHO)
		# =====================================================================
		card_w, card_h = 380, 520
		self.card = tk.Frame(
			self.canvas_bg,
			bg="#ffffff",
			padx=0,
			pady=0,
			highlightbackground="#cbd5e1",
			highlightthickness=1,
			bd=0
		)
		# Filete corporativo superior muy sutil en la tarjeta de acceso
		tk.Frame(self.card, bg=BRAND_RED, height=3, bd=0, highlightthickness=0).pack(fill="x", side="top")

		card_inner = tk.Frame(self.card, bg="#ffffff", padx=32, pady=20)
		card_inner.pack(fill="both", expand=True)

		# Encabezado con avatar
		f_card_top = tk.Frame(card_inner, bg="#ffffff")
		f_card_top.pack(fill="x", pady=(0, 6))

		try:
			img_user_path = resource_path(os.path.join("img", "user.png"))
			self.image = Image.open(img_user_path)
			self.resize_img = self.image.resize((60, 60), Image.Resampling.LANCZOS)
			self.img = ImageTk.PhotoImage(self.resize_img)
			self.lblImg = tk.Label(f_card_top, image=self.img, bg="#ffffff")
			self.lblImg.pack(anchor="center")
		except Exception:
			tk.Label(
				f_card_top,
				text="👤",
				bg="#eff6ff",
				fg="#2563eb",
				font=("Segoe UI", 22),
				padx=12,
				pady=2
			).pack(anchor="center")

		tk.Label(
			f_card_top,
			text="Iniciar Sesión",
			bg="#ffffff",
			fg="#0f172a",
			font=("Segoe UI", 15, "bold")
		).pack(anchor="center", pady=(4, 1))

		tk.Label(
			f_card_top,
			text="Ingrese sus credenciales para continuar",
			bg="#ffffff",
			fg="#64748b",
			font=("Segoe UI", 9)
		).pack(anchor="center", pady=(0, 4))

		# Campos del formulario
		f_card_body = tk.Frame(card_inner, bg="#ffffff")
		f_card_body.pack(fill="x")

		# Selector de Proyecto / Servidor
		f_sel_proj = tk.Frame(f_card_body, bg="#ffffff")
		f_sel_proj.pack(fill="x", pady=(0, 5))

		tk.Label(
			f_sel_proj,
			text="Proyecto / Servidor:",
			bg="#ffffff",
			fg="#334155",
			font=("Segoe UI", 8, "bold"),
			anchor="w"
		).pack(fill="x", pady=(0, 2))

		proj_names = [p["name"] for p in self.proyectos_dict.values()]
		self.cb_proyecto = ttk.Combobox(
			f_sel_proj,
			textvariable=self.proyecto_activo_var,
			values=proj_names,
			state="readonly",
			font=("Segoe UI", 9)
		)
		self.cb_proyecto.pack(fill="x", ipady=2)
		self.cb_proyecto.bind("<<ComboboxSelected>>", self._al_cambiar_proyecto)

		# Etiqueta que muestra en pantalla la BD local activa (píldora tinte rubí suave)
		db_actual_nombre = os.path.basename(self.db_path or ProjectManager.get_active_db_path())
		self.lbl_info_db = tk.Label(
			f_sel_proj,
			text=f"📁 Base local: db/{db_actual_nombre}",
			bg=BRAND_RED_SOFT,
			fg=BRAND_RED_DARK,
			font=("Segoe UI", 8, "bold"),
			anchor="w",
			padx=6,
			pady=2,
			highlightbackground=BRAND_RED_BORDER,
			highlightthickness=1,
			bd=0,
		)
		self.lbl_info_db.pack(fill="x", pady=(4, 2))

		tk.Label(
			f_card_body,
			text="Usuario",
			bg="#ffffff",
			fg="#334155",
			font=("Segoe UI", 9, "bold"),
			anchor="w"
		).pack(fill="x", pady=(2, 2))

		wrap_user, self.etrUser = envolver_ttk_con_foco(
			f_card_body,
			lambda p: ttk.Entry(p, textvariable=self.user, font=("Segoe UI", 10)),
		)
		wrap_user.pack(fill="x", pady=(0, 8))
		self.etrUser.configure(width=24)
		self.etrUser.pack_configure(ipady=3)
		self.etrUser.bind("<Return>", lambda _e: self.etrPass.focus_set())

		tk.Label(
			f_card_body,
			text="Contraseña",
			bg="#ffffff",
			fg="#334155",
			font=("Segoe UI", 9, "bold"),
			anchor="w"
		).pack(fill="x", pady=(2, 3))

		wrap_pass, self.etrPass = envolver_ttk_con_foco(
			f_card_body,
			lambda p: ttk.Entry(p, textvariable=self.passw, show="●", font=("Segoe UI", 10)),
		)
		wrap_pass.pack(fill="x", pady=(0, 5))
		self.etrPass.pack_configure(ipady=3)
		self.etrPass.bind("<Return>", lambda _e: self.validar_ingreso())

		chk_pass = ttk.Checkbutton(
			f_card_body,
			text="Mostrar contraseña",
			variable=self.mostrar_pass,
			command=self._toggle_password
		)
		chk_pass.pack(anchor="w", pady=(0, 10))

		self.btnEtr = tk.Button(
			f_card_body,
			text="🔐  Ingresar al Sistema",
			bg=BRAND_SLATE_BTN,
			activebackground=BRAND_SLATE_BTN_HOVER,
			fg="#ffffff",
			activeforeground="#ffffff",
			font=("Segoe UI", 10, "bold"),
			relief="flat",
			bd=0,
			pady=8,
			cursor="hand2",
			command=self.validar_ingreso
		)
		self.btnEtr.pack(fill="x", pady=(0, 8))

		f_sec_btns = tk.Frame(f_card_body, bg="#ffffff")
		f_sec_btns.pack(fill="x", pady=(2, 0))

		self.btnReg = tk.Button(
			f_sec_btns,
			text="➕ Registrar",
			bg="#f1f5f9",
			activebackground="#e2e8f0",
			fg="#334155",
			activeforeground="#0f172a",
			font=("Segoe UI", 9, "bold"),
			relief="solid",
			bd=1,
			pady=6,
			cursor="hand2",
			command=self.abrir_ventana
		)
		self.btnReg.pack(side="left", fill="x", expand=True, padx=(0, 4))

		self.btnSync = tk.Button(
			f_sec_btns,
			text="🔄 Sincronizar",
			bg="#1e293b",
			activebackground="#0f172a",
			fg="#ffffff",
			activeforeground="#ffffff",
			font=("Segoe UI", 9, "bold"),
			relief="flat",
			bd=0,
			pady=7,
			cursor="hand2",
			command=self.abrir_sincronizacion
		)
		self.btnSync.pack(side="right", fill="x", expand=True, padx=(4, 0))

		self.lblSyncStatus = tk.Label(
			f_card_body,
			textvariable=self.sync_status_var,
			bg="#ffffff",
			fg="#2563eb",
			font=("Segoe UI", 9, "bold"),
			wraplength=310,
			justify="center"
		)
		self.lblSyncStatus.pack(fill="x", pady=(8, 0))

		# Incrustar la tarjeta flotante sobre el canvas
		card_x = w_init - card_w - 50
		card_y = (h_init - card_h) // 2
		self.card_window = self.canvas_bg.create_window(card_x, card_y, window=self.card, anchor="nw")

		# Manejador dinámico de reposicionamiento
		self.canvas_bg.bind("<Configure>", self._al_redimensionar_canvas)

		self.etrUser.focus_set()
		self.after(150, self._precargar_modulos_en_segundo_plano)

	def _precargar_modulos_en_segundo_plano(self):
		"""Precarga el módulo principal en un hilo de fondo mientras el usuario escribe sus credenciales."""
		def _preload():
			try:
				import gui.gui_app  # noqa: F401
			except Exception:
				pass
		threading.Thread(target=_preload, daemon=True).start()

	def _cargar_fondo_canvas(self, w: int, h: int):
		"""Carga la foto como fondo panorámico ocupando toda la ventana con efectos de contraste ultrarrápidos."""
		try:
			bkg_path = resource_path(os.path.join("img", "login_.jpg"))
			if not os.path.exists(bkg_path):
				bkg_path = resource_path(os.path.join("img", "login__.jpg"))

			if os.path.exists(bkg_path):
				raw_img = Image.open(bkg_path).convert("RGBA")
				fitted = ImageOps.fit(raw_img, (w, h), method=Image.Resampling.BILINEAR)

				# Generar una sola fila de 1px de alto y estirarla a (w, h) en C (20x más rápido que dibujar w líneas)
				grad_row = Image.new("RGBA", (w, 1))
				pixels = [
					(15, 23, 42, int(210 - (135 * (x / 520))) if x < 520 else 75)
					for x in range(w)
				]
				grad_row.putdata(pixels)
				scrim = grad_row.resize((w, h), resample=Image.Resampling.NEAREST)

				composited = Image.alpha_composite(fitted, scrim).convert("RGB")
				self.img_bkg = ImageTk.PhotoImage(composited)
				self.canvas_bg.create_image(0, 0, image=self.img_bkg, anchor="nw")
		except Exception as ex:
			print(f"Nota: No se pudo cargar el fondo panorámico: {ex}")

	def _al_redimensionar_canvas(self, event):
		if not self.winfo_exists() or not hasattr(self, "card_window"):
			return
		w, h = event.width, event.height
		card_w = 380
		card_x = max(w - card_w - 50, w // 2)
		card_y = max((h - 520) // 2, 20)
		self.canvas_bg.coords(self.card_window, card_x, card_y)
		if hasattr(self, "txt_copy"):
			self.canvas_bg.coords(self.txt_copy, 60, h - 30)

	def _al_cambiar_proyecto(self, _event=None):
		nombre_sel = self.proyecto_activo_var.get()
		target_proj = None
		for p in self.proyectos_dict.values():
			if p["name"] == nombre_sel:
				target_proj = p
				break

		if not target_proj:
			return

		# 1. Guardar proyecto activo en config.ini
		ProjectManager.set_active_project(target_proj["id"])

		# 2. Actualizar ruta de base de datos activa
		nueva_db = ProjectManager.get_active_db_path()
		self.db_path = nueva_db
		if self.root:
			self.root.db_path = nueva_db
		set_database_path(nueva_db)

		# 3. Inicializar esquema en la BD si no existe aún
		try:
			conn = sqlite3.connect(nueva_db)
			init_db(conn)
			sync_service = SyncService(conn)
			self.sync_realizado = sync_service.is_initial_sync_done()
			conn.close()
		except Exception as ex_db:
			print(f"Nota al inicializar BD de proyecto: {ex_db}")
			self.sync_realizado = False

		# 4. Actualizar cliente API con la nueva URL del proyecto
		self.api_client = ApiManagerAcontarSacClient(
			base_url=target_proj["api_url"],
			photos_base_url=target_proj.get("photos_url")
		)
		if self.root:
			self.root.api_client = self.api_client

		# 5. Notificar estado al usuario y actualizar etiqueta de BD local
		db_nombre = os.path.basename(nueva_db)
		if hasattr(self, 'lbl_info_db'):
			self.lbl_info_db.config(text=f"📁 Base local: db/{db_nombre}")

		if not self.sync_realizado:
			self.sync_status_var.set(f"🔄 Conectado a {target_proj['name']}.\nPrimer uso: se descargará la base de datos.")
		else:
			self.sync_status_var.set(f"✓ Conectado a: {target_proj['name']}")

		self.user.set("")
		self.passw.set("")
		self.etrUser.focus_set()

	def _toggle_password(self):
		self.etrPass.config(show="" if self.mostrar_pass.get() else "●")

	# -------------------------------------------------------------------------
	# LÓGICA DE SINCRONIZACIÓN Y AUTENTICACIÓN
	# -------------------------------------------------------------------------
	def abrir_sincronizacion(self):
		"""Abre la ventana de sincronización para conectar con el servidor directamente desde el login."""
		from gui.gui_connection_test import Window_connection_test
		self.root.api_client = getattr(self, 'api_client', None) or getattr(self.root, 'api_client', None)
		win_sync = Window_connection_test(root=self.root)
		win_sync.grab_set()

	def _set_login_controls_state(self, state: str):
		"""Habilita o deshabilita los controles del login durante la sincronización inicial."""
		for widget in (self.etrUser, self.etrPass, self.btnEtr, self.btnReg, self.btnSync):
			try:
				widget.configure(state=state)
			except Exception:
				pass

	def _iniciar_initial_sync_automatico(self, name, Ndni, team, api_client, user_id, usuario_login="", password_plana=""):
		"""Ejecuta automáticamente el Initial Sync al loguearse por primera vez y luego abre el sistema."""
		self._set_login_controls_state("disabled")
		self.btnEtr.configure(text="⏳ Sincronizando base de datos...")
		self.sync_status_var.set("🔄 Primer inicio de sesión: descargando datos del servidor (Initial Sync)...")

		db_path = getattr(self.root, "db_path", None) or self.db_path or ProjectManager.get_active_db_path()

		def _worker():
			try:
				conn = sqlite3.connect(db_path, timeout=30.0)
				sync_service = SyncService(conn)
				client = api_client or ApiManagerAcontarSacClient(timeout=120)
				resultado = sync_service.execute_initial_sync(client)
				if usuario_login and password_plana:
					try:
						conn.execute(
							"UPDATE users SET password_hash = ? WHERE UPPER(TRIM(usuario)) = UPPER(TRIM(?))",
							(password_plana, usuario_login),
						)
						conn.commit()
					except Exception:
						pass
				conn.close()
			except Exception as e:
				resultado = {"status": "error", "message": str(e)}

			if self.winfo_exists():
				self.after(0, lambda: self._finalizar_initial_sync_automatico(
					resultado, name, Ndni, team, api_client, user_id
				))

		threading.Thread(target=_worker, daemon=True).start()

	def _finalizar_initial_sync_automatico(self, resultado, name, Ndni, team, api_client, user_id):
		"""Completa la transición al sistema principal tras finalizar el Initial Sync automático."""
		from gui.gui_app import Frame
		if resultado.get("status") == "error":
			mb.showwarning(
				title="Aviso de Sincronización Inicial",
				message=f"No se pudo completar la descarga inicial automática:\n{resultado.get('message')}\n\n"
				        "Ingresando al sistema con los datos locales disponibles.",
				parent=self.root
			)

		self.pack_forget()
		active_db = getattr(self.root, "db_path", None) or self.db_path or ProjectManager.get_active_db_path()
		Frame(
			root=self.root,
			user=name,
			Ndni=Ndni,
			team=team,
			api_client=api_client,
			user_id=user_id,
			db_path=active_db
		)

	def validar_ingreso(self):
		u = self.user.get().strip()
		p = self.passw.get().strip()

		if not u or not p:
			mb.showwarning(message="Por favor ingrese usuario y contraseña.", title="Atención", parent=self.root)
			return

		try:
			# 1. Validación local prioritaria e instantánea (Offline-First)
			r = login(u, p)
			if r != 1:
				base_client = getattr(self, 'api_client', None) or getattr(self.root, 'api_client', None)
				base_url = getattr(base_client, 'base_url', None) if base_client else ProjectManager.get_active_api_url()
				# Si el usuario ya existe en la tabla local `users` (p.ej. hash bcrypt descargado en initial_sync),
				# autenticar inmediatamente sin bloquear 6 segundos esperando red cuando no hay internet.
				if autenticar_usuario_offline(u, p):
					r = 1
					def _refresh_creds_bg(usr=u, pwd=p, url=base_url):
						try:
							bg_client = ApiManagerAcontarSacClient(base_url=url, timeout=3)
							res_bg = bg_client.validate_credentials(usr, pwd)
							if res_bg and res_bg.get("success"):
								guardar_credenciales_locales_usuario(res_bg.get("data", {}), usr, pwd)
						except Exception:
							pass
					threading.Thread(target=_refresh_creds_bg, daemon=True).start()
				else:
					# Si no existe localmente aún, intentar validar en línea con timeout ágil
					login_client = ApiManagerAcontarSacClient(base_url=base_url, timeout=3)
					try:
						res_api = login_client.validate_credentials(u, p)
						if res_api and res_api.get("success"):
							user_data = res_api.get("data", {})
							guardar_credenciales_locales_usuario(user_data, u, p)
							r = 1
					except Exception as ex_net:
						print(f"Modo Offline detectado en login ({ex_net}).")

			if r == 1:
				from gui.gui_app import Frame
				j = login_user(u, p)
				name = j[0][0]
				Ndni = j[0][1]
				team = j[0][2]
				user_id = j[0][3] if len(j[0]) > 3 else 1

				# 1. Obtener la referencia de api_client
				api_client = getattr(self, 'api_client', None) or getattr(self.root, 'api_client', None)

				# 2. Obtener la ruta de la BD registrada en root
				db_path = getattr(self.root, "db_path", None) or self.db_path or ProjectManager.get_active_db_path()
				db_conn = sqlite3.connect(db_path, timeout=30.0)

				# 3. Persistir usuario activo en app_config
				set_config(db_conn, "logged_user_name", str(name))
				set_config(db_conn, "logged_user_dni", str(Ndni))
				set_config(db_conn, "logged_user_team", str(team))
				set_config(db_conn, "logged_user_id", str(user_id))

				# 4. Evaluar estado de la sincronización inicial
				sync_service = SyncService(db_conn)
				sync_listo = sync_service.is_initial_sync_done()
				db_conn.close()

				# 5. Si es el primer login (no se ha hecho initial_sync), ejecutarlo automáticamente sin preguntar
				if not sync_listo:
					self._iniciar_initial_sync_automatico(
						name, Ndni, team, api_client, user_id, usuario_login=u, password_plana=p
					)
				else:
					self.pack_forget()
					Frame(
						root=self.root,
						user=name,
						Ndni=Ndni,
						team=team,
						api_client=api_client,
						user_id=user_id,
						db_path=db_path
					)
			else:
				mb.showwarning(message="Usuario o contraseña incorrectos.", title="Atención", parent=self.root)

		except Exception as e:
			mb.showerror(message=f"Error inesperado al iniciar sesión:\n{str(e)}", title="Error", parent=self.root)

	# -------------------------------------------------------------------------
	# MODAL DE REGISTRO DE USUARIO (POST /query/response/create_user)
	# -------------------------------------------------------------------------
	def abrir_ventana(self):
		self.reg_win = Toplevel(self)
		self.reg_win.title("Registrar Nuevo Usuario — Acontar S.A.C.")
		self.reg_win.geometry("460x490")
		self.reg_win.resizable(False, False)
		self.reg_win.configure(bg="#f8fafc")
		self.reg_win.transient(self.root)
		self.reg_win.grab_set()

		try:
			self.reg_win.iconbitmap(resource_path("img/favicon.ico"))
		except Exception:
			pass

		# Centrar modal
		self.reg_win.update_idletasks()
		x = (self.reg_win.winfo_screenwidth() - 460) // 2
		y = (self.reg_win.winfo_screenheight() - 490) // 2
		self.reg_win.geometry(f"460x490+{x}+{y}")

		if not self.vEqui.get().strip():
			self.vEqui.set("operador")
		self.vEstado.set(1)

		card = ttk.LabelFrame(
			self.reg_win,
			text=" 👤 Crear Nuevo Usuario (create_user) ",
			style="Login.TLabelframe",
			padding=16
		)
		card.pack(fill="both", expand=True, padx=14, pady=14)

		campos = [
			("Nombres*:", self.vNomb, False, "entry"),
			("Apellidos*:", self.vApat, False, "entry"),
			("Correo*:", self.vCorreo, False, "entry"),
			("Usuario*:", self.vUser, False, "entry"),
			("Contraseña*:", self.vPass, True, "entry"),
			("Rol*:", self.vEqui, False, "rol"),
			("DNI (opcional):", self.vNdni, False, "entry"),
		]

		for idx, (lbl_txt, var, es_pass, tipo_w) in enumerate(campos):
			ttk.Label(card, text=lbl_txt, font=("Segoe UI", 9)).grid(row=idx, column=0, padx=(2, 8), pady=5, sticky="w")
			if tipo_w == "rol":
				cbx_rol = ttk.Combobox(
					card,
					textvariable=var,
					values=["operador", "capturador", "auxiliar", "inventariador", "admin"],
					font=("Segoe UI", 9),
				)
				cbx_rol.grid(row=idx, column=1, padx=2, pady=5, sticky="ew")
			else:
				etr = ttk.Entry(card, textvariable=var, show="●" if es_pass else "", font=("Segoe UI", 9))
				etr.grid(row=idx, column=1, padx=2, pady=5, sticky="ew")
				if idx == 0:
					etr.focus_set()

		# Fila Estado (1 = Activo, 0 = Inactivo)
		row_est = len(campos)
		ttk.Label(card, text="Estado:", font=("Segoe UI", 9)).grid(row=row_est, column=0, padx=(2, 8), pady=5, sticky="w")
		chk_est = ttk.Checkbutton(
			card,
			text="Activo (estado = 1)",
			variable=self.vEstado,
			onvalue=1,
			offvalue=0,
		)
		chk_est.grid(row=row_est, column=1, padx=2, pady=5, sticky="w")

		card.columnconfigure(1, weight=1)

		f_btns = tk.Frame(card, bg="#ffffff")
		f_btns.grid(row=row_est + 1, column=0, columnspan=2, sticky="ew", pady=(14, 2))

		ttk.Button(f_btns, text="Cancelar", command=self.reg_win.destroy).pack(side="right", padx=(6, 0))
		ttk.Button(f_btns, text="💾 Crear Usuario", command=self.registrar_user).pack(side="right")

	def registrar_user(self):
		nomb = self.vNomb.get().strip()
		apellidos = self.vApat.get().strip()
		correo = self.vCorreo.get().strip()
		u = self.vUser.get().strip()
		p = self.vPass.get().strip()
		rol = (self.vEqui.get().strip() or "operador").lower()
		dni = self.vNdni.get().strip()
		estado = int(self.vEstado.get() if self.vEstado.get() is not None else 1)

		if not nomb or not apellidos or not correo or not u or not p:
			mb.showwarning(
				title="Atención",
				message="Complete los campos obligatorios:\nNombres, Apellidos, Correo, Usuario y Contraseña.",
				parent=getattr(self, "reg_win", self.root)
			)
			return

		try:
			api_client = getattr(self, "api_client", None) or getattr(self.root, "api_client", None)
			res = login_register(
				usuario=u,
				password=p,
				nombres=nomb,
				apellidos=apellidos,
				amat="",
				dni=dni,
				rol=rol,
				correo=correo,
				estado=estado,
				api_client=api_client,
			)

			if isinstance(res, dict) and not res.get("success", False):
				mb.showerror(
					message=f"No se pudo crear el usuario:\n{res.get('message')}",
					title="¡Atención!",
					parent=getattr(self, "reg_win", self.root)
				)
				return

			msg_ok = (
				res.get("message", "Usuario registrado exitosamente.")
				if isinstance(res, dict)
				else "Usuario registrado exitosamente."
			)
			mb.showinfo(
				message=msg_ok,
				title="Acontar S.A.C.",
				parent=getattr(self, "reg_win", self.root)
			)
			self.user.set(u)
			for var in (self.vNomb, self.vApat, self.vAmat, self.vCorreo, self.vNdni, self.vUser, self.vPass):
				var.set("")
			self.vEqui.set("operador")
			self.vEstado.set(1)
			try:
				self.reg_win.destroy()
			except Exception:
				pass
			self.etrPass.focus_set()
		except Exception as e:
			mb.showerror(
				message=f"Ocurrió un error al crear el usuario:\n{e}",
				title="Error",
				parent=getattr(self, "reg_win", self.root)
			)
