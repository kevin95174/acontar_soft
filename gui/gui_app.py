import csv
import json
import os
import queue
import sqlite3
import threading
import time
import tkinter as tk
import qrcode
import urllib.request
from utils.api_client import ApiManagerAcontarSacClient
from utils.project_manager import ProjectManager
from utils.config_helper import get_config
from db.conex import set_database_path, get_database_path
from tkinter import ttk, Menu, PhotoImage, Toplevel, filedialog
from PIL import Image, ImageTk
from tkinter import messagebox as mb
from db.query import (
    mostrar_datos,
    mostrar_d_personal,
    buscar_oficinas_predictivo,
    obtener_id_inventory_record,
    query_codpat,
    total_bienes,
    mostrar_datos_test,
    val_codigo,
    registrar_inventario_local_pendiente,
    sincronizar_inventarios_pendientes,
    registrar_codpat_test,
    total_bienes_f,
    buscar_bien,
    actualizar_registro,
    registrar_codint_test,
    actualizar_detalles,
    mostrar_datos_criterio,
    mostrar_inventario,
    mostrar_datos_criterio_val1,
    total_bienes_s,
    obtener_fotos_bien,
    agregar_foto_bien,
    eliminar_foto_bien,
    obtener_mapa_conteo_fotos,
    obtener_conteo_fotos_bien,
    obtener_mapa_conteo_fotos_para_codigos,
    obtener_ultima_ficha_inventariada,
)
from datetime import datetime, date
from services.sync_service import SyncService
from utils.order_utils import sort_by
from utils.helpers import resource_path
from utils.brand_theme import (
    BRAND_RED,
    BRAND_RED_SELECT,
    instalar_acento_global_toplevel,
    aplicar_acento_ventana,
    aplicar_estilos_opcion4,
    envolver_ttk_con_foco,
)
from utils.export_utils import solicitar_ruta_guardado, abrir_archivo_generado, generar_nombre_estandar
from reportes.ficha import (
    iniciar_reporte,
    es_ambiente_custodia_ocp,
    OPCIONES_DESUSO_OCP,
    extraer_desuso_ocp_de_texto,
    limpiar_tag_desuso_ocp,
    inyectar_tag_desuso_ocp,
)
from gui.gui_sobrante import Window_surplus, DialogoSobranteRapido
from gui.gui_config import Window_config
from gui.gui_personal import Window_personal
from gui.gui_buscar import Window_buscar
from gui.gui_detalle import Window_detalle
from gui.gui_print import Window_print
from gui.gui_imp_exp import Window_inv
from gui.gui_catalogo import Window_catalogo
from gui.gui_detalles import Window_detalles, _beep_async
from gui.gui_vehiculos import Window_vehiculos
from gui.gui_analisis import Window_analisis
from gui.gui_reporte import Window_reporte
from gui.gui_informe_mef import Window_informe_mef
from gui.gui_ficha import Window_Acta
from gui.gui_connection_test import Window_connection_test
from gui.gui_view_data import Window_view_data
from gui.gui_asset_photos import Window_asset_photos
from gui.gui_estadisticas import Window_estadisticas
from gui.gui_usuarios import Window_usuarios
from label.label_gen import build_label
from services.local_print_server import LocalPrintServer
from label.label_no_cat import build_label_nc
from funciones.socket import Window_server


class ToolTip:
    """Muestra un tooltip flotante con información completa al posar el cursor sobre un widget."""

    def __init__(self, widget, text_variable=None, text="", prefix=""):
        self.widget = widget
        self.text_variable = text_variable
        self.text = text
        self.prefix = prefix
        self.tip_window = None
        self.widget.bind("<Enter>", self.show_tip)
        self.widget.bind("<Leave>", self.hide_tip)

    def show_tip(self, event=None):
        txt = self.text_variable.get() if self.text_variable else self.text
        if not txt or not str(txt).strip() or str(txt).strip() in ("-", "—", "SIN UBICACIÓN"):
            return
        if self.tip_window:
            return
        try:
            x = self.widget.winfo_rootx() + 10
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
            self.tip_window = tw = Toplevel(self.widget)
            tw.wm_overrideredirect(True)
            tw.wm_geometry(f"+{x}+{y}")
            tw.attributes("-topmost", True)
            lbl = tk.Label(
                tw,
                text=f"{self.prefix}{txt}",
                justify="left",
                background="#0f172a",
                foreground="#f8fafc",
                relief="solid",
                borderwidth=1,
                font=("Segoe UI", 9),
                padx=8,
                pady=4,
                wraplength=520
            )
            lbl.pack()
        except Exception:
            pass

    def hide_tip(self, event=None):
        if self.tip_window:
            try:
                self.tip_window.destroy()
            except Exception:
                pass
            self.tip_window = None


class Frame(ttk.Frame):
    
    def __init__(self, root=None, user=None, Ndni=None, team=None, api_client=None, user_id=1, db_path=None):
        super().__init__(root)
        self.root = root
        self.user = user
        self.Ndni = Ndni
        self.team = team
        
        # 1. Resolver y registrar la base de datos local activa
        self.db_path = db_path or getattr(root, 'db_path', None) or ProjectManager.get_active_db_path()
        set_database_path(self.db_path)
        if self.root:
            self.root.db_path = self.db_path

        # 2. Guardar la instancia de ApiClient y el ID de usuario
        self.api_client = api_client or getattr(root, 'api_client', None) or ApiManagerAcontarSacClient()
        if self.root:
            self.root.api_client = self.api_client

        # 3. Actualizar el título de la ventana para reflejar el proyecto y la BD activa
        try:
            active_proj = ProjectManager.get_active_project()
            db_name = os.path.basename(self.db_path)
            proj_name = active_proj.get('name', 'Proyecto')
            if self.root:
                self.root.title(f"AcontarSoft — [{proj_name}] (BD: {db_name}) — Usuario: {self.user or 'Inventariador'}")
        except Exception:
            pass

        self.user_id = user_id
        # Evita que varios registros inicien sincronizaciones simultáneas.
        self._sync_outbox_lock = threading.Lock()
        self._print_label_lock = threading.Lock()

        # Directorio de fotos y estado sutil de fotografías del bien seleccionado
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.photos_dir = os.path.normpath(os.path.join(base_dir, "..", "photos"))
        os.makedirs(self.photos_dir, exist_ok=True)
        self.fotos_bien_actual = []
        self.foto_idx_actual = 0
        self._select_debounce_job = None
        self._popup_oficinas = None
        self._listbox_oficinas = None
        self._lbl_popup_info = None
        self._resultados_oficinas_actuales = []
        self._entry_activo_oficina = None
        self._ventana_scanner = None
        self._registrando_en_curso = False
        self._ultimo_escaneo = ("", 0.0)
        self._ultimo_codigo_no_encontrado = ("", 0.0)
        self._scan_status_reset_job = None
        
        self.pack(fill='both', expand=True)
        instalar_acento_global_toplevel(altura=2)
        if self.root:
            aplicar_acento_ventana(self.root, altura=2)
        if self.root:
            try:
                self.root.state('zoomed')
            except Exception:
                try:
                    sw = self.root.winfo_screenwidth()
                    sh = self.root.winfo_screenheight()
                    self.root.geometry(f"{max(1024, sw - 40)}x{max(680, sh - 70)}+10+10")
                except Exception:
                    pass
        self.crear_menu()

        # Cargar iconos de forma segura
        self.iconoBuscar = self._cargar_icono('img/lupa.png')
        self.iconoRegistrar = self._cargar_icono('img/registrar.png')

        self.sincronizar_en_segundo_plano()
        
        # Estilos modernos TTK
        self._configurar_estilos()

        self.variables()
        self.frame_datos()
        self.widgets_buscar()
        # Empaquetar primero la barra inferior con side='bottom' para que nunca quede oculta en pantallas pequeñas
        self.frame_botton()
        self.frame_tree()

        # Enlaces de teclado y eventos
        self.etrCodpat.bind("<Return>", self._on_enter_codpat)
        self.etrnActa.bind("<Return>", lambda event: self.iniciar_filtro())
        self.etrnActa.bind("<KeyRelease>", lambda _e: self._cerrar_popup_oficinas())
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select_sutil)
        self.tree.bind("<Double-Button-1>", self.mostrar_datos_)
        if self.root:
            self.root.bind("<F6>", lambda _e: self.agregar_sobrante_rapido())
            self.root.bind("<F7>", lambda _e: self.abrir_ventana_ficha())
            self.root.bind("<F9>", lambda _e: self.abrir_escaner_camara())

        try:
            self.local_print_server = LocalPrintServer()
            self.local_print_server.start()
            self.root.after(100, self._procesar_impresiones_remotas)
        except OSError as exc:
            self.local_print_server = None
            mb.showerror(title="Impresión desde celular", message=f"No se pudo iniciar el servicio local:\n{exc}")

        # Restaurar automáticamente la última ficha inventariada del proyecto activo
        self.after(120, self._cargar_ultima_ficha_inventariada)

    def _cargar_ultima_ficha_inventariada(self):
        """Selecciona y carga automáticamente la última ficha inventariada en la BD activa."""
        try:
            if not self.winfo_exists():
                return
            if self.valor.get().strip():
                return
            ultima = obtener_ultima_ficha_inventariada()
            if not ultima:
                return
            datos_p = mostrar_d_personal(ultima) or []
            if not datos_p:
                return
            self.valor.set(ultima)
            self.iniciar_filtro()
            ofi_txt = self.oficina.get().strip()
            sufijo = f" ({ofi_txt})" if ofi_txt else ""
            self._mostrar_estado_escaneo(
                f"Última ficha inventariada restaurada: Ficha {ultima}{sufijo} — Listo para escanear.",
                "info",
                auto_reset_ms=6500,
            )
        except Exception as exc:
            print(f"[GUI_APP][WARN] No se pudo restaurar la última ficha inventariada: {exc}")

    def _cargar_icono(self, rel_path):
        """Carga un PhotoImage usando resource_path de forma segura."""
        full_path = resource_path(rel_path)
        if os.path.exists(full_path):
            try:
                return PhotoImage(file=full_path)
            except Exception:
                return None
        return None

    def _configurar_estilos(self):
        s = ttk.Style()

        # Paleta general moderna
        s.configure('Frame1.TFrame', background='#f8fafc')
        s.configure('Frame2.TFrame', background='#ffffff')
        s.configure('Frame3.TFrame', background='#ffffff')
        s.configure('White.TCheckbutton', background='#ffffff', font=('Segoe UI', 9))

        s.configure('Card.TLabelframe', background='#ffffff', relief='solid', borderwidth=1, bordercolor='#e2e8f0')
        s.configure('Card.TLabelframe.Label', background='#ffffff', foreground='#0f172a', font=('Segoe UI', 10, 'bold'))

        s.configure('StatCard.TLabelframe', background='#ffffff', relief='solid', borderwidth=1, bordercolor='#e2e8f0')
        s.configure('StatCard.TLabelframe.Label', background='#ffffff', foreground='#475569', font=('Segoe UI', 9, 'bold'))

        # Labels generales
        s.configure('TLabel', background='#ffffff', foreground='#334155', font=('Segoe UI', 9))
        s.configure('Bold.TLabel', background='#ffffff', foreground='#0f172a', font=('Segoe UI', 9, 'bold'))

        # Botones
        s.configure('TButton', font=('Segoe UI', 9), padding=(6, 3))
        s.configure('Primary.TButton', font=('Segoe UI', 9, 'bold'), padding=(8, 4))
        s.configure('Success.TButton', font=('Segoe UI', 9, 'bold'), padding=(10, 5))

        # Treeview
        s.configure(
            'Treeview',
            font=('Segoe UI', 9),
            rowheight=26,
            background='#ffffff',
            fieldbackground='#ffffff',
            bordercolor='#e2e8f0',
            borderwidth=1
        )
        s.configure(
            'Treeview.Heading',
            font=('Segoe UI', 9, 'bold'),
            background='#f1f5f9',
            foreground='#1e293b',
            padding=(5, 6)
        )
        s.map('Treeview', background=[('selected', BRAND_RED_SELECT)], foreground=[('selected', '#0f172a')])
        aplicar_estilos_opcion4(self)

        self.style = 'Frame1.TFrame'

    def _procesar_impresiones_remotas(self):
        if not self.winfo_exists():
            return
        while True:
            try:
                job = self.local_print_server.jobs.get_nowait()
            except queue.Empty:
                break
            try:
                build_label(1, job["codigo"], job["acta"])
                job["result"] = (200, {"ok": True, "message": "Etiqueta enviada a la impresora"})
            except Exception as exc:
                job["result"] = (500, {"ok": False, "error": str(exc)})
            finally:
                job["done"].set()
        self.root.after(100, self._procesar_impresiones_remotas)

    def mostrar_conexion_movil(self):
        server = self.local_print_server
        if server is None:
            mb.showerror(title="Impresión desde celular", message="El servicio local no está disponible.")
            return
        url = f"http://{server.local_ip()}:{server.port}/api/imprimir"
        datos_qr = json.dumps({"url": url, "token": server.token})
        ventana = Toplevel(self.root)
        ventana.title("Conectar celular para imprimir")
        ventana.transient(self.root)
        ventana.grab_set()
        ttk.Label(ventana, text="Conecte el celular a la misma red Wi-Fi y use estos datos:").pack(padx=16, pady=(16, 8))
        qr_image = qrcode.make(datos_qr).resize((220, 220))
        qr_photo = ImageTk.PhotoImage(qr_image)
        qr_label = ttk.Label(ventana, image=qr_photo)
        qr_label.image = qr_photo
        qr_label.pack(padx=16, pady=8)
        ttk.Label(ventana, text=f"Dirección: {url}", wraplength=400).pack(padx=16, pady=4)
        ttk.Label(ventana, text=f"PIN de conexión: {server.token}", wraplength=400).pack(padx=16, pady=4)
        ttk.Label(ventana, text="El QR contiene la dirección y el PIN. Envíe codigo y acta al endpoint.", wraplength=400).pack(padx=16, pady=(4, 16))
        ttk.Button(ventana, text="Cerrar", command=ventana.destroy).pack(pady=(0, 12))

    def variables(self):
        self.valor = tk.StringVar()
        self.id = tk.StringVar()
        self.local = tk.StringVar()
        self.area = tk.StringVar()
        self.oficina = tk.StringVar()
        self.resp = tk.StringVar()
        self.dni = tk.StringVar()
        self.totalb = tk.IntVar(value=0)
        self.totals = tk.IntVar(value=0)
        self.totalF = tk.IntVar(value=0)
        self.narch = tk.StringVar()
        self.cb = tk.IntVar(value=0)
        self.ba = tk.IntVar(value=0)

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
        self.desuso_ocp = tk.StringVar(value="")
        self._desuso_ocp_manual_app = False
        self._cargando_bien_app = False
        self.tipo = tk.StringVar()
        self.crit = tk.StringVar(value="DenBien")
        self.camp = tk.StringVar()
        self.filtro_fotos_var = tk.StringVar(value="Todos")
        self.resumen_fotos_acta_var = tk.StringVar(value="")
        self.busqueda_oficina_var = tk.StringVar(value="")

    def frame_datos(self):
        # Contenedor superior (Frame1)
        self.frame1 = tk.Frame(self, bg='#f8fafc')
        self.frame1.pack(side='top', fill="x", padx=10, pady=(8, 4))
        self.frame1.columnconfigure(0, weight=1)
        self.frame1.columnconfigure(1, weight=1)

        # ---- Panel Izquierdo: Ficha y Registro ----
        self.card_ficha = ttk.LabelFrame(
            self.frame1,
            text=" 📍 Ficha de Ubicación y Registro de Inventario ",
            style='Card.TLabelframe',
            padding=(10, 8)
        )
        self.card_ficha.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        self.frame1_1 = tk.Frame(self.card_ficha, bg='#ffffff')
        self.frame1_1.pack(fill="both", expand=True)
        self.frame1_1.columnconfigure(2, weight=1)
        self.frame1_1.columnconfigure(4, weight=1)

        # Fila 0: Nro de Ficha y Búsqueda + Buscador Predictivo de Oficina
        lblActa = ttk.Label(self.frame1_1, text="Nro de Ficha:", style='Bold.TLabel')
        lblActa.grid(column=0, row=0, padx=(2, 6), pady=4, sticky="w")
        self.lblActa = lblActa

        self.etrnActa = ttk.Entry(self.frame1_1, textvariable=self.valor, width=9, justify="center", font=('Segoe UI', 9, 'bold'))
        self.etrnActa.grid(column=1, row=0, padx=(0, 6), pady=4, sticky="w")

        self.btnbuscar = ttk.Button(
            self.frame1_1,
            text=" Buscar Ficha",
            width=13,
            command=self.iniciar_filtro,
            image=self.iconoBuscar if self.iconoBuscar else None,
            compound='left',
            style='Primary.TButton'
        )
        self.btnbuscar.grid(column=2, row=0, padx=(2, 10), pady=4, sticky="w")

        lblBuscarOfi = ttk.Label(self.frame1_1, text="Buscar Oficina:", style='Bold.TLabel')
        lblBuscarOfi.grid(column=3, row=0, padx=(2, 6), pady=4, sticky="w")

        box_buscar_ofi = tk.Frame(self.frame1_1, bg='#ffffff')
        box_buscar_ofi.grid(column=4, row=0, columnspan=2, padx=(0, 2), pady=4, sticky="ew")

        self.etrBuscarOficina = ttk.Entry(
            box_buscar_ofi,
            textvariable=self.busqueda_oficina_var,
            font=('Segoe UI', 9)
        )
        self.etrBuscarOficina.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self.etrBuscarOficina.bind(
            "<FocusIn>",
            lambda _e: self.etrBuscarOficina.after_idle(
                lambda: self.etrBuscarOficina.select_range(0, tk.END)
            )
        )

        self.btnDesplegarOfi = ttk.Button(
            box_buscar_ofi,
            text="▼",
            width=3,
            command=lambda: self._desplegar_todas_oficinas(self.etrBuscarOficina)
        )
        self.btnDesplegarOfi.pack(side="left")

        # Fila 1: Local y Responsable
        lblLocal = ttk.Label(self.frame1_1, text="Local:")
        lblLocal.grid(column=0, row=1, padx=(2, 6), pady=3, sticky="w")
        self.lblLocal = lblLocal
        self.etrLocal = ttk.Entry(self.frame1_1, textvariable=self.local, state='readonly')
        self.etrLocal.grid(column=1, row=1, columnspan=2, padx=(0, 10), pady=3, sticky="ew")

        lblResp = ttk.Label(self.frame1_1, text="Responsable:")
        lblResp.grid(column=3, row=1, padx=(2, 6), pady=3, sticky="w")
        self.lblResp = lblResp
        self.etrResp = ttk.Entry(self.frame1_1, textvariable=self.resp, state='readonly')
        self.etrResp.grid(column=4, row=1, columnspan=2, padx=(0, 2), pady=3, sticky="ew")

        # Fila 2: Área y DNI
        lblArea = ttk.Label(self.frame1_1, text="Área:")
        lblArea.grid(column=0, row=2, padx=(2, 6), pady=3, sticky="w")
        self.lblArea = lblArea
        self.etrArea = ttk.Entry(self.frame1_1, textvariable=self.area, state='readonly')
        self.etrArea.grid(column=1, row=2, columnspan=2, padx=(0, 10), pady=3, sticky="ew")

        lblDni = ttk.Label(self.frame1_1, text="DNI:")
        lblDni.grid(column=3, row=2, padx=(2, 6), pady=3, sticky="w")
        self.lblDni = lblDni
        self.etrDni = ttk.Entry(self.frame1_1, textvariable=self.dni, state='readonly')
        self.etrDni.grid(column=4, row=2, columnspan=2, padx=(0, 2), pady=3, sticky="ew")

        # Fila 3: Oficina (también con búsqueda predictiva) y Checkbox "Al Barrer"
        lblOficina = ttk.Label(self.frame1_1, text="Oficina:")
        lblOficina.grid(column=0, row=3, padx=(2, 6), pady=3, sticky="w")
        self.lblOficina = lblOficina
        self.etrOficina = ttk.Entry(self.frame1_1, textvariable=self.oficina, font=('Segoe UI', 9))
        self.etrOficina.grid(column=1, row=3, columnspan=2, padx=(0, 10), pady=3, sticky="ew")

        self._vincular_busqueda_predictiva_oficina(self.etrBuscarOficina)
        self._vincular_busqueda_predictiva_oficina(self.etrOficina)

        box_bar_ficha = tk.Frame(self.frame1_1, bg='#ffffff')
        box_bar_ficha.grid(column=3, row=3, columnspan=3, sticky='ew', padx=2, pady=3)

        self.checkBar = ttk.Checkbutton(
            box_bar_ficha,
            text='Inventario al Barrer',
            variable=self.ba,
            onvalue=1,
            offvalue=0,
            style='White.TCheckbutton'
        )
        self.checkBar.pack(side='left')

        self.btnGenerarFichaRapida = tk.Button(
            box_bar_ficha,
            text="Generar Ficha (F7)",
            command=self.abrir_ventana_ficha,
            bg="#0f766e",
            fg="#ffffff",
            activebackground="#115e59",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
        )
        self.btnGenerarFichaRapida.pack(side='right')

        # Fila 4: Escaneo de Código de Barras (Destacado), Cámara y Registrar
        lblCodpat = ttk.Label(self.frame1_1, text="Escanear Código:", style='Bold.TLabel')
        lblCodpat.grid(column=0, row=4, padx=(2, 6), pady=(8, 4), sticky="w")
        self.lblCodpat = lblCodpat

        box_scan_cod = tk.Frame(self.frame1_1, bg='#ffffff')
        box_scan_cod.grid(column=1, row=4, columnspan=2, padx=(0, 10), pady=(8, 4), sticky="ew")

        wrap_scan, self.etrCodpat = envolver_ttk_con_foco(
            box_scan_cod,
            lambda p: ttk.Entry(p, textvariable=self.id, font=('Segoe UI', 10, 'bold')),
        )
        wrap_scan.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.btnCamScan = ttk.Button(
            box_scan_cod,
            text="📷 Cámara",
            width=10,
            command=self.abrir_escaner_camara
        )
        self.btnCamScan.pack(side="left")

        self.btnreg = ttk.Button(
            self.frame1_1,
            text=" Registrar",
            command=lambda: self.registrar(self.valor.get(), self.id.get()),
            image=self.iconoRegistrar if self.iconoRegistrar else None,
            compound='left',
            style='Success.TButton'
        )
        self.btnreg.grid(column=3, row=4, padx=(0, 6), pady=(8, 4), sticky="ew")

        box_reg_extra = tk.Frame(self.frame1_1, bg='#ffffff')
        box_reg_extra.grid(column=4, row=4, columnspan=2, sticky='ew', pady=(8, 4))

        self.btnAddSobranteTop = tk.Button(
            box_reg_extra,
            text="➕ Sobrante (F6)",
            command=self.agregar_sobrante_rapido,
            bg="#7c3aed",
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=8,
            pady=4,
            cursor="hand2",
        )
        self.btnAddSobranteTop.pack(side="left", padx=(0, 8))

        self.checkImp = ttk.Checkbutton(
            box_reg_extra,
            text='Imprimir Etiquetas',
            variable=self.cb,
            onvalue=1,
            offvalue=0,
            style='White.TCheckbutton'
        )
        self.checkImp.pack(side="left")

        # Fila 5: Banner compacto de estado del escaneo + acceso directo a sobrante si no existe en padrón
        self.scan_status_bar = tk.Frame(self.frame1_1, bg="#f1f5f9", bd=1, relief="solid")
        self.scan_status_bar.grid(row=5, column=0, columnspan=6, sticky="ew", padx=2, pady=(2, 2))

        self.lbl_scan_status = tk.Label(
            self.scan_status_bar,
            text="Listo para escanear — Escriba o escanee un código y presione Enter (F6: Sobrante · F7: Generar Ficha · F9: Cámara)",
            bg="#f1f5f9",
            fg="#475569",
            font=("Segoe UI", 8),
            anchor="w",
            padx=6,
            pady=3,
        )
        self.lbl_scan_status.pack(side="left", fill="x", expand=True)

        self.btn_sobrante_inline = tk.Button(
            self.scan_status_bar,
            text="➕ Registrar como Sobrante (F6)",
            command=lambda: self.agregar_sobrante_rapido(usar_ultimo_no_encontrado=True),
            bg="#7c3aed",
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=8,
            pady=1,
            cursor="hand2",
        )

        # Fila 6: Filtro rápido en la tabla
        lblCri = ttk.Label(self.frame1_1, text="Filtrar tabla:")
        lblCri.grid(row=6, column=0, padx=(2, 6), pady=(6, 2), sticky="w")

        cbxCri = ttk.Combobox(
            self.frame1_1,
            textvariable=self.crit,
            state="readonly",
            values=['CodInt', 'CodPat', 'DenBien', 'ActaAnt', 'Estado', 'Dimension', 'Marca', 'Modelo',
                    'Serie', 'Color', 'ValAdq', 'Obs', 'Otros', 'Situacion', 'FechInv', 'Inventariador', 'Equipo'],
            width=11,
            font=('Segoe UI', 9)
        )
        cbxCri.grid(row=6, column=1, padx=(0, 6), pady=(6, 2), sticky="w")

        etrCrit = ttk.Entry(self.frame1_1, textvariable=self.camp, font=('Segoe UI', 9))
        etrCrit.grid(row=6, column=2, padx=(0, 8), pady=(6, 2), sticky="ew")
        etrCrit.bind("<Return>", lambda e: self.buscar_criterio())

        btnCrit = ttk.Button(
            self.frame1_1,
            text="Filtrar",
            command=self.buscar_criterio,
            image=self.iconoBuscar if self.iconoBuscar else None,
            compound='left',
            style='Action.TButton'
        )
        btnCrit.grid(row=6, column=3, padx=2, pady=(6, 2), sticky="w")

        # Filtro sutil por estado fotográfico + contador discreto
        fotos_filter_box = tk.Frame(self.frame1_1, bg="#ffffff")
        fotos_filter_box.grid(row=6, column=4, columnspan=2, padx=(6, 2), pady=(6, 2), sticky="e")

        ttk.Label(fotos_filter_box, text="Fotos:").pack(side="left", padx=(0, 3))
        self.cbxFiltroFotosApp = ttk.Combobox(
            fotos_filter_box,
            textvariable=self.filtro_fotos_var,
            state="readonly",
            values=["Todos", "Sin foto", "Con foto"],
            width=8,
            font=('Segoe UI', 8)
        )
        self.cbxFiltroFotosApp.pack(side="left", padx=(0, 4))
        self.cbxFiltroFotosApp.bind("<<ComboboxSelected>>", lambda _e: self._aplicar_filtro_fotos_tabla())

        self.lbl_resumen_fotos_acta = tk.Label(
            fotos_filter_box,
            textvariable=self.resumen_fotos_acta_var,
            bg="#f8fafc",
            fg="#64748b",
            font=("Segoe UI", 8)
        )
        self.lbl_resumen_fotos_acta.pack(side="left")

    def widgets_buscar(self):
        # ---- Panel Derecho: Inspección y Edición de Bien ----
        self.card_inspector = ttk.LabelFrame(
            self.frame1,
            text=" 🔍 Detalle y Edición del Bien Seleccionado ",
            style='Card.TLabelframe',
            padding=(10, 8)
        )
        self.card_inspector.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        self.frame1_2 = tk.Frame(self.frame1_2 if hasattr(self, 'frame1_2') else self.card_inspector, bg='#ffffff')
        self.frame1_2.pack(fill='both', expand=True)

        # Barra superior de búsqueda de bien
        self.frame1_2_1 = tk.Frame(self.frame1_2, bg='#ffffff')
        self.frame1_2_1.pack(fill='x', side='top', pady=(0, 6))

        ttk.Label(self.frame1_2_1, text="Cód. Bien:", style='Bold.TLabel').pack(side='left', padx=(0, 4))
        etrCod = ttk.Entry(self.frame1_2_1, textvariable=self.codi, width=12, font=('Segoe UI', 9, 'bold'))
        etrCod.pack(side='left', padx=(0, 6))
        etrCod.bind("<Return>", lambda e: self.buscar_cod())

        btnBus = ttk.Button(self.frame1_2_1, text="Buscar", command=self.buscar_cod, style='Action.TButton')
        btnBus.pack(side='left', padx=(0, 10))

        ttk.Label(self.frame1_2_1, text="Acta Destino:").pack(side='left', padx=(0, 4))
        etrAct = ttk.Entry(self.frame1_2_1, textvariable=self.aact, width=8, justify="center")
        etrAct.pack(side='left', padx=(0, 6))

        btnAct = ttk.Button(self.frame1_2_1, text="Actualizar Acta", command=self.actualizar_cod, style='Action.TButton')
        btnAct.pack(side='left')

        # Fila de Denominación
        den_frame = tk.Frame(self.frame1_2, bg='#ffffff')
        den_frame.pack(fill='x', pady=(0, 6))
        ttk.Label(den_frame, text="Denominación:").pack(side='left', padx=(0, 4))
        etrDen = ttk.Entry(den_frame, textvariable=self.deno, state='readonly', font=('Segoe UI', 9))
        etrDen.pack(side='left', fill='x', expand=True)

        # Cuadrícula de detalles del bien (frame1_2_2)
        # Banner informativo de Ubicaciones (Inventario Actual y Anterior) con Tooltips
        self.banner_ubicaciones = tk.Frame(self.frame1_2, bg="#f8fafc", bd=1, relief="solid")
        self.banner_ubicaciones.pack(fill="x", pady=(0, 6), padx=1)
        self.banner_ubicaciones.columnconfigure(1, weight=1)

        # Fila 1: Inventario Actual
        lbl_inve_tag = tk.Label(
            self.banner_ubicaciones,
            text="📍 Inv. Actual:",
            font=("Segoe UI", 9, "bold"),
            bg="#f8fafc",
            fg="#1d4ed8"
        )
        lbl_inve_tag.grid(row=0, column=0, padx=(8, 6), pady=(4, 2), sticky="w")

        self.lbl_inve_val = tk.Label(
            self.banner_ubicaciones,
            textvariable=self.inve,
            font=("Segoe UI", 9),
            bg="#f8fafc",
            fg="#0f172a",
            anchor="w",
            cursor="hand2"
        )
        self.lbl_inve_val.grid(row=0, column=1, padx=(0, 8), pady=(4, 2), sticky="ew")

        # Fila 2: Inventario Anterior
        lbl_acta_tag = tk.Label(
            self.banner_ubicaciones,
            text="🕒 Inv. Anterior:",
            font=("Segoe UI", 9, "bold"),
            bg="#f8fafc",
            fg="#475569"
        )
        lbl_acta_tag.grid(row=1, column=0, padx=(8, 6), pady=(2, 4), sticky="w")

        self.lbl_acta_val = tk.Label(
            self.banner_ubicaciones,
            textvariable=self.acta,
            font=("Segoe UI", 9),
            bg="#f8fafc",
            fg="#334155",
            anchor="w",
            cursor="hand2"
        )
        self.lbl_acta_val.grid(row=1, column=1, padx=(0, 8), pady=(2, 4), sticky="ew")

        # Vincular Tooltips interactivos con el texto completo
        ToolTip(self.lbl_inve_val, text_variable=self.inve, prefix="📍 Ubicación / Inventario Actual:\n")
        ToolTip(lbl_inve_tag, text_variable=self.inve, prefix="📍 Ubicación / Inventario Actual:\n")
        ToolTip(self.lbl_acta_val, text_variable=self.acta, prefix="🕒 Ubicación / Inventario Anterior:\n")
        ToolTip(lbl_acta_tag, text_variable=self.acta, prefix="🕒 Ubicación / Inventario Anterior:\n")

        self.frame1_2_2 = tk.Frame(self.frame1_2, bg='#ffffff')
        self.frame1_2_2.pack(fill='both', expand=True)

        # Columna 0 y 1: Identificación básica
        # Inventario e Inv. Anterior ahora en banner superior





        ttk.Label(self.frame1_2_2, text="Cód. Patrim.:").grid(column=0, row=0, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.codp, state='readonly', width=14).grid(column=1, row=0, padx=(0, 8), pady=2, sticky="ew")

        ttk.Label(self.frame1_2_2, text="Marca:").grid(column=0, row=1, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.marc, width=14).grid(column=1, row=1, padx=(0, 8), pady=2, sticky="ew")

        ttk.Label(self.frame1_2_2, text="Serie:").grid(column=0, row=2, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.seri, width=14).grid(column=1, row=2, padx=(0, 8), pady=2, sticky="ew")

        # Columna 2 y 3: Características
        ttk.Label(self.frame1_2_2, text="Modelo:").grid(column=2, row=0, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.mode, width=14).grid(column=3, row=0, padx=(0, 8), pady=2, sticky="ew")

        ttk.Label(self.frame1_2_2, text="Color:").grid(column=2, row=1, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.colo, width=14).grid(column=3, row=1, padx=(0, 8), pady=2, sticky="ew")

        ttk.Label(self.frame1_2_2, text="Otros:").grid(column=2, row=2, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.otro, width=14).grid(column=3, row=2, padx=(0, 8), pady=2, sticky="ew")

        ttk.Label(self.frame1_2_2, text="Tipo:").grid(column=0, row=3, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.tipo, width=14).grid(column=1, row=3, padx=(0, 8), pady=2, sticky="ew")

        ttk.Label(self.frame1_2_2, text="Situación:").grid(column=2, row=3, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.situ, width=14).grid(column=3, row=3, padx=(0, 8), pady=2, sticky="ew")

        # Columna 4 y 5: Estado, Dimensiones y Control Sutil de Fotos
        ttk.Label(self.frame1_2_2, text="Estado:").grid(row=0, column=4, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.esta, width=14).grid(row=0, column=5, padx=(0, 2), pady=2, sticky="ew")

        ttk.Label(self.frame1_2_2, text="Dimensión:").grid(row=1, column=4, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.dime, width=14).grid(row=1, column=5, padx=(0, 2), pady=2, sticky="ew")

        ttk.Label(self.frame1_2_2, text="Obs:").grid(row=2, column=4, padx=(0, 4), pady=2, sticky="w")
        ttk.Entry(self.frame1_2_2, textvariable=self.obse, width=14).grid(row=2, column=5, padx=(0, 2), pady=2, sticky="ew")

        # Fila 3 y 4 en Columnas 4 y 5: Indicador sutil de Fotos + Acciones rápidas (Ver / + / Eliminar)
        ttk.Label(self.frame1_2_2, text="Fotos:").grid(row=3, column=4, padx=(0, 4), pady=2, sticky="w")
        fotos_sutil_box = tk.Frame(self.frame1_2_2, bg="#ffffff")
        fotos_sutil_box.grid(row=3, column=5, padx=(0, 2), pady=2, sticky="ew")

        self.lbl_foto_sutil = tk.Label(
            fotos_sutil_box,
            text="📷 —",
            bg="#f1f5f9",
            fg="#64748b",
            font=("Segoe UI", 8, "bold"),
            padx=6,
            pady=2,
            relief="solid",
            bd=1,
            cursor="hand2"
        )
        self.lbl_foto_sutil.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self.lbl_foto_sutil.bind("<Button-1>", lambda _e: self._abrir_visor_sutil_fotos())

        self.btn_add_foto_sutil = ttk.Button(
            fotos_sutil_box,
            text="➕",
            width=3,
            command=self._agregar_foto_sutil
        )
        self.btn_add_foto_sutil.pack(side="left", padx=(0, 2))

        self.btn_del_foto_sutil = ttk.Button(
            fotos_sutil_box,
            text="🗑️",
            width=3,
            command=self._eliminar_foto_sutil,
            state="disabled"
        )
        self.btn_del_foto_sutil.pack(side="left")

        # Fila 4: Situación del bien en desuso (4) — OCP
        self.lbl_desuso_app = tk.Label(
            self.frame1_2_2,
            text="Desuso (4):",
            bg="#ffffff",
            fg="#94a3b8",
            font=("Segoe UI", 9, "normal"),
        )
        self.lbl_desuso_app.grid(row=4, column=0, padx=(0, 4), pady=(4, 2), sticky="w")
        self.cbx_desuso_app = ttk.Combobox(
            self.frame1_2_2,
            textvariable=self.desuso_ocp,
            values=("",) + OPCIONES_DESUSO_OCP,
            state="disabled",
            font=("Segoe UI", 8, "bold"),
        )
        self.cbx_desuso_app.grid(row=4, column=1, columnspan=5, padx=(0, 2), pady=(4, 2), sticky="ew")
        self.cbx_desuso_app.bind("<<ComboboxSelected>>", lambda _e: setattr(self, "_desuso_ocp_manual_app", True))
        self.situ.trace_add("write", lambda *_a: self._actualizar_desuso_app(autosugerir=True))
        self.esta.trace_add("write", lambda *_a: self._actualizar_desuso_app(autosugerir=True))

        # Fila 5: Nota y Botón Modificar
        ttk.Label(self.frame1_2_2, text="Nota:").grid(row=5, column=0, padx=(0, 4), pady=(4, 2), sticky="w")
        self.txtNota = tk.Text(self.frame1_2_2, height=2, width=28, font=('Segoe UI', 9), bg='#ffffff', relief='solid', bd=1)
        self.txtNota.grid(row=5, column=1, columnspan=4, padx=(0, 8), pady=(4, 2), sticky="ew")

        btnDeta = ttk.Button(self.frame1_2_2, text="💾 Modificar", command=self.actualizar_det, style='Primary.TButton')
        btnDeta.grid(row=5, column=5, padx=(0, 2), pady=(4, 2), sticky="ew")

        # ---- Panel Lateral Integrado de Cámara (se instancia bajo demanda al pulsar 📷 Cámara / F9) ----
        self.card_camara = None
        self._camara_embebida_visible = False

    def frame_tree(self):
        # Treeview Container (se adapta dinámicamente al alto restante de la pantalla)
        self.frame2 = tk.Frame(self, bg='#ffffff', bd=1, relief='solid')
        self.frame2.pack(side='top', fill='both', expand=True, padx=10, pady=(2, 4))
        self.frame2.rowconfigure(0, weight=1)
        self.frame2.columnconfigure(0, weight=1)

        cab = tuple(range(1, 25))
        self.tree = ttk.Treeview(self.frame2, height=6, columns=cab, show='headings')

        # Tags para resaltado
        self.tree.tag_configure('normal', foreground="#0f172a")
        self.tree.tag_configure('fail', foreground="#dc2626", background="#fee2e2")

        columnas_cfg = [
            (1,  'Item', 45, "center"),
            (2,  'Cód. Patrimonial', 105, "center"),
            (3,  'Cód. Interno', 80, "center"),
            (4,  'Denominación del Bien', 295, "w"),
            (5,  'Fotos', 58, "center"),
            (6,  'Anterior', 70, "center"),
            (7,  'Sede', 100, "w"),
            (8,  'Área', 100, "w"),
            (9,  'Oficina', 100, "w"),
            (10, 'Responsable', 190, "w"),
            (11, 'Estado', 60, "center"),
            (12, 'Dimensión', 85, "w"),
            (13, 'Marca', 85, "w"),
            (14, 'Modelo', 85, "w"),
            (15, 'Serie', 85, "w"),
            (16, 'Color', 85, "w"),
            (17, 'Tipo', 85, "w"),
            (18, 'Valor', 85, "e"),
            (19, 'Obs', 90, "w"),
            (20, 'Otros', 75, "w"),
            (21, 'Situación', 75, "center"),
            (22, 'Fecha Inv.', 120, "w"),
            (23, 'Inventariador', 175, "w"),
            (24, 'Equipo', 65, "center")
        ]

        for col_id, titulo, ancho, alineacion in columnas_cfg:
            self.tree.heading(col_id, text=titulo, command=lambda c=col_id: sort_by(self.tree, c, False))
            self.tree.column(col_id, width=ancho, minwidth=40, stretch=(col_id == 4), anchor=alineacion)

        self.tree.grid(column=0, row=0, padx=4, pady=4, sticky="nsew")
        scrollbarV = ttk.Scrollbar(self.frame2, orient=tk.VERTICAL, command=self.tree.yview)
        scrollbarH = ttk.Scrollbar(self.frame2, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscroll=scrollbarV.set, xscroll=scrollbarH.set)

        scrollbarV.grid(column=1, row=0, sticky='ns')
        scrollbarH.grid(column=0, row=1, sticky='ew')

    def frame_botton(self):
        # Barra inferior con tarjetas de estadísticas (anclada con side='bottom' para ser siempre visible)
        self.frame3 = tk.Frame(self, bg='#f8fafc')
        self.frame3.pack(side='bottom', fill='x', padx=10, pady=(2, 6))
        self.frame3.columnconfigure(0, weight=1)
        self.frame3.columnconfigure(1, weight=1)
        self.frame3.columnconfigure(2, weight=1)
        self.frame3.columnconfigure(3, weight=1)

        # Card 1: Total Bienes
        card_tot = ttk.LabelFrame(self.frame3, text=" 📦 Total Bienes ", style='StatCard.TLabelframe', padding=(10, 4))
        card_tot.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        
        box_tot = tk.Frame(card_tot, bg='#ffffff')
        box_tot.pack(fill='x')
        self.lbl_tot_num = tk.Label(box_tot, textvariable=self.totalb, font=('Segoe UI', 12, 'bold'), bg='#ffffff', fg='#0284c7')
        self.lbl_tot_num.pack(side='left', padx=(0, 10))
        self.btnTot = ttk.Button(
            box_tot,
            text='Ver Detalle',
            style='Action.TButton',
            command=lambda: Window_detalle(self, acta=self.valor.get(), valor=1, user=self.user, team=self.team)
        )
        self.btnTot.pack(side='right')

        # Card 2: Bienes Sobrantes
        card_sob = ttk.LabelFrame(self.frame3, text=" ➕ Bienes Sobrantes ", style='StatCard.TLabelframe', padding=(10, 4))
        card_sob.grid(row=0, column=1, sticky="ew", padx=(2, 2))

        box_sob = tk.Frame(card_sob, bg='#ffffff')
        box_sob.pack(fill='x')
        self.lbl_sob_num = tk.Label(box_sob, textvariable=self.totals, font=('Segoe UI', 12, 'bold'), bg='#ffffff', fg='#7c3aed')
        self.lbl_sob_num.pack(side='left', padx=(0, 8))
        self.btnSob = ttk.Button(
            box_sob,
            text='Ver Lista',
            style='Action.TButton',
            command=self.ver_sobrantes
        )
        self.btnSob.pack(side='right')
        self.btnSobAdd = tk.Button(
            box_sob,
            text='➕ Agregar',
            bg='#7c3aed',
            fg='#ffffff',
            activebackground='#6d28d9',
            activeforeground='#ffffff',
            font=('Segoe UI', 8, 'bold'),
            relief='flat',
            padx=8,
            pady=3,
            cursor='hand2',
            command=self.agregar_sobrante_rapido
        )
        self.btnSobAdd.pack(side='right', padx=(0, 4))

        # Card 3: Bienes Faltantes
        card_fal = ttk.LabelFrame(self.frame3, text=" ⚠️ Bienes Faltantes ", style='StatCard.TLabelframe', padding=(10, 4))
        card_fal.grid(row=0, column=2, sticky="ew", padx=(2, 2))

        box_fal = tk.Frame(card_fal, bg='#ffffff')
        box_fal.pack(fill='x')
        self.lbl_fal_num = tk.Label(box_fal, textvariable=self.totalF, font=('Segoe UI', 12, 'bold'), bg='#ffffff', fg='#dc2626')
        self.lbl_fal_num.pack(side='left', padx=(0, 10))
        self.btnFal = ttk.Button(
            box_fal,
            text='Ver Detalle',
            style='Action.TButton',
            command=lambda: Window_detalle(self, acta=self.valor.get(), valor=2, user=self.user, team=self.team)
        )
        self.btnFal.pack(side='right')

        # Card 4: Estadísticas Globales del Inventario
        card_est = ttk.LabelFrame(self.frame3, text=" 📊 Estadísticas Globales ", style='StatCard.TLabelframe', padding=(10, 4))
        card_est.grid(row=0, column=3, sticky="ew", padx=(4, 0))

        box_est = tk.Frame(card_est, bg='#ffffff')
        box_est.pack(fill='x')
        tk.Label(box_est, text="Dashboard", font=('Segoe UI', 10, 'bold'), bg='#ffffff', fg='#059669').pack(side='left', padx=(0, 6))
        btnEst = ttk.Button(
            box_est,
            text='Ver Estadísticas',
            style='Action.TButton',
            command=lambda: Window_estadisticas(self)
        )
        btnEst.pack(side='right')

    def _on_enter_codpat(self, _event=None):
        self.registrar(self.valor.get(), self.id.get())
        return "break"

    def _mostrar_estado_escaneo(self, mensaje, nivel="info", auto_reset_ms=None, mostrar_btn_sobrante=False):
        """Actualiza el banner compacto de estado del escaneo sin bloquear el flujo con popups."""
        if not hasattr(self, "lbl_scan_status"):
            return
        paletas = {
            "info": ("#f1f5f9", "#475569"),
            "ok": ("#dcfce7", "#166534"),
            "warn": ("#fef3c7", "#92400e"),
            "error": ("#fee2e2", "#991b1b"),
        }
        bg, fg = paletas.get(nivel, paletas["info"])
        if self._scan_status_reset_job is not None:
            try:
                self.after_cancel(self._scan_status_reset_job)
            except Exception:
                pass
            self._scan_status_reset_job = None
        try:
            if self.lbl_scan_status.winfo_exists():
                if hasattr(self, "scan_status_bar") and self.scan_status_bar.winfo_exists():
                    self.scan_status_bar.config(bg=bg)
                self.lbl_scan_status.config(text=mensaje, bg=bg, fg=fg)
                if hasattr(self, "btn_sobrante_inline") and self.btn_sobrante_inline.winfo_exists():
                    if mostrar_btn_sobrante:
                        self.btn_sobrante_inline.pack(side="right", padx=(6, 4), pady=2)
                    else:
                        self.btn_sobrante_inline.pack_forget()
                if auto_reset_ms:
                    self._scan_status_reset_job = self.after(
                        auto_reset_ms,
                        lambda: self._mostrar_estado_escaneo(
                            "Listo para escanear — Escriba o escanee un código y presione Enter (F6: Sobrante · F7: Generar Ficha · F9: Cámara)",
                            "info"
                        )
                    )
        except Exception:
            pass

    def _preparar_campo_escaneo(self, enfocar_acta=False):
        """Limpia el campo de código de barras y garantiza el retorno del foco para el siguiente escaneo."""
        try:
            if not self.winfo_exists():
                return
            self.etrCodpat.delete(0, 'end')
            target = self.etrnActa if enfocar_acta else self.etrCodpat

            def _enfocar():
                try:
                    if target.winfo_exists():
                        target.focus_set()
                        target.select_range(0, tk.END)
                except Exception:
                    pass

            _enfocar()
            self.after(25, _enfocar)
        except Exception:
            pass

    def _confirmar_acta_anterior(self, id_codigo, denom, acta_anterior, nom_ubicacion, numero_ficha):
        """
        Diálogo rápido con protección anti-rebote (320 ms) para evitar que un Enter accidental del escáner
        confirme sin leer cuando el bien pertenece a otra acta anterior.
        Retorna: True (acta actual), False (acta anterior), None (cancelar).
        """
        resultado = {"val": None}
        opened_at = time.monotonic()

        dlg = Toplevel(self.root)
        dlg.title("⚠️ Bien registrado en otra Acta Anterior")
        dlg.configure(bg="#ffffff")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()

        w, h = 520, 235
        dlg.update_idletasks()
        sw = dlg.winfo_screenwidth()
        sh = dlg.winfo_screenheight()
        dlg.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

        header = tk.Frame(dlg, bg="#fef3c7", padx=14, pady=10)
        header.pack(fill="x")
        tk.Label(
            header,
            text=f"⚠️ Bien [{id_codigo}] proviene de otra oficina",
            font=("Segoe UI", 10, "bold"),
            bg="#fef3c7",
            fg="#92400e",
            anchor="w"
        ).pack(fill="x")

        body = tk.Frame(dlg, bg="#ffffff", padx=16, pady=12)
        body.pack(fill="both", expand=True)

        denom_txt = f"{denom}\n" if denom else ""
        tk.Label(
            body,
            text=(
                f"{denom_txt}"
                f"Acta anterior: {acta_anterior} — {nom_ubicacion or 'Sin descripción'}\n"
                f"Acta actual abierta: {numero_ficha}\n\n"
                f"¿Dónde desea registrar este bien?"
            ),
            font=("Segoe UI", 9),
            bg="#ffffff",
            fg="#1e293b",
            justify="left",
            wraplength=480
        ).pack(anchor="w")

        foot = tk.Frame(dlg, bg="#f8fafc", padx=14, pady=10)
        foot.pack(fill="x", side="bottom")

        def _elegir(val, ignorar_rebote=False):
            if not ignorar_rebote and (time.monotonic() - opened_at) < 0.32:
                return "break"
            resultado["val"] = val
            try:
                dlg.grab_release()
            except Exception:
                pass
            dlg.destroy()

        btn_si = ttk.Button(
            foot,
            text=f"✅ Acta Actual ({numero_ficha}) [S / Enter]",
            style="Primary.TButton",
            command=lambda: _elegir(True, ignorar_rebote=True)
        )
        btn_si.pack(side="left", padx=(0, 6))

        btn_no = ttk.Button(
            foot,
            text=f"↩️ Acta Anterior ({acta_anterior}) [N]",
            command=lambda: _elegir(False, ignorar_rebote=True)
        )
        btn_no.pack(side="left", padx=(0, 6))

        btn_cancel = ttk.Button(
            foot,
            text="✖ Cancelar [Esc]",
            command=lambda: _elegir(None, ignorar_rebote=True)
        )
        btn_cancel.pack(side="right")

        dlg.protocol("WM_DELETE_WINDOW", lambda: _elegir(None, ignorar_rebote=True))
        dlg.bind("<Return>", lambda _e: _elegir(True))
        dlg.bind("<Key-s>", lambda _e: _elegir(True))
        dlg.bind("<Key-S>", lambda _e: _elegir(True))
        dlg.bind("<Key-n>", lambda _e: _elegir(False))
        dlg.bind("<Key-N>", lambda _e: _elegir(False))
        dlg.bind("<Escape>", lambda _e: _elegir(None, ignorar_rebote=True))

        _beep_async("warn")
        dlg.lift()
        dlg.focus_force()
        self.wait_window(dlg)
        return resultado["val"]

    def registrar(self, numero_ficha, codigo):
        # Evitar doble disparo simultáneo mientras se procesa un registro o modal
        if getattr(self, "_registrando_en_curso", False):
            return

        numero_ficha = str(numero_ficha or "").strip()
        id_codigo = (self.etrCodpat.get() or str(codigo or "")).strip()

        # Anti-rebote de escáner: ignorar exactamente el mismo código si llega en < 1.2s
        ahora = time.monotonic()
        ult_cod, ult_ts = getattr(self, "_ultimo_escaneo", ("", 0.0))
        if id_codigo and id_codigo == ult_cod and (ahora - ult_ts) < 1.2:
            self._preparar_campo_escaneo()
            return

        self._registrando_en_curso = True
        enfocar_acta = False
        try:
            # 1. Validaciones iniciales (Guard Clauses no bloqueantes)
            if not numero_ficha:
                enfocar_acta = True
                _beep_async("warn")
                self._mostrar_estado_escaneo("⚠️ Ingrese o seleccione un Número de Ficha antes de escanear.", "warn")
                return

            if not id_codigo:
                _beep_async("warn")
                self._mostrar_estado_escaneo("⚠️ Ingrese o escanee un código de inventario.", "warn")
                return

            self._ultimo_escaneo = (id_codigo, ahora)

            resultado_val = val_codigo(id_codigo)
            if not resultado_val or str(resultado_val) not in ('1', 'True'):
                _beep_async("error")
                self._ultimo_codigo_no_encontrado = (id_codigo, time.monotonic())
                self._mostrar_estado_escaneo(
                    f"❌ El código '{id_codigo}' no existe en el padrón.",
                    "error",
                    mostrar_btn_sobrante=True,
                )
                return

            is_long_code = len(id_codigo) > 5
            resumen_det = {}

            # 3. Tratamiento especial para código corto "NO CATALOGADO"
            es_no_catalogado = False
            if not is_long_code:
                qcp = query_codpat(id_codigo)
                if qcp and qcp[0][0] == "NO CATALOGADO":
                    es_no_catalogado = True
                    detalle_window = Window_detalles(
                        root=self.root,
                        user=self.user,
                        team=self.team,
                        codigo=id_codigo,
                        mostrar_aviso_exito=False,
                        es_ocp=es_ambiente_custodia_ocp(self.local.get(), self.area.get(), self.oficina.get()),
                    )
                    self.wait_window(detalle_window)
                    if getattr(detalle_window, 'accion', None) == 1:
                        self._mostrar_estado_escaneo(f"✖ Registro cancelado para '{id_codigo}'.", "warn")
                        return
                    resumen_det = getattr(detalle_window, 'resumen_guardado', {}) or {}

            # 4. Obtener información del bien en la base de datos
            g = buscar_bien(id_codigo, 1)
            if not g:
                _beep_async("error")
                self._mostrar_estado_escaneo(f"❌ El código '{id_codigo}' no existe en la base de datos.", "error")
                return

            denom_bien = str(g[0][0] or "").strip()
            ubicacion_final_actual = str(g[0][1] or "").strip()  # Campo Inv (Acta donde ya se inventarió)
            acta_anterior = str(g[0][2] or "").strip()           # Campo ActaAnt (Ubicación inicial)
            nom_ubicacion = str(g[0][12] or "").strip()          # Descripción de la ubicación

            # 5. Validar si ya fue inventariado en la sesión/campaña actual (no bloqueante)
            if ubicacion_final_actual != "":
                _beep_async("warn")
                self._mostrar_estado_escaneo(
                    f"⚠️ Ya registrado: [{id_codigo}] {denom_bien} → Acta {ubicacion_final_actual}"
                    f"{f' ({nom_ubicacion})' if nom_ubicacion else ''}",
                    "warn"
                )
                self.codi.set(id_codigo)
                self.buscar_cod(silencioso=True)
                return

            # 6. Determinar en qué Acta se va a registrar
            acta_destino = numero_ficha

            if str(numero_ficha) != str(acta_anterior):
                v = self._confirmar_acta_anterior(
                    id_codigo, denom_bien, acta_anterior, nom_ubicacion, numero_ficha
                )
                if v is True:
                    acta_destino = numero_ficha
                elif v is False:
                    acta_destino = acta_anterior
                else:
                    self._mostrar_estado_escaneo(f"✖ Registro cancelado para [{id_codigo}].", "warn")
                    return

            # 7. Obtener ID y abrir ventana de detalles técnicos (si no es Al Barrer ni NO CATALOGADO ya revisado)
            record_id = obtener_id_inventory_record(id_codigo)

            if not record_id:
                _beep_async("error")
                self._mostrar_estado_escaneo(
                    f"❌ No se encontró '{id_codigo}' en la tabla local inventory_records.",
                    "error"
                )
                return

            raw_user_id = getattr(self, 'user_id', 1) or 1
            user_id = int(raw_user_id)

            if is_long_code or not es_no_catalogado:
                ok_det, resumen_det = self.procesar_codigo(id_codigo)
                if not ok_det:
                    self._mostrar_estado_escaneo(f"✖ Registro cancelado para [{id_codigo}].", "warn")
                    return

            now_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            registro_local = registrar_inventario_local_pendiente(
                id_codigo, record_id, acta_destino, now_str,
                self.user, self.team, user_id
            )
            if not registro_local["success"]:
                _beep_async("error")
                mb.showerror(title="Error local", message=registro_local["message"])
                return

            # 8. Mostrar inmediatamente el nuevo registro en tabla e inspector derecho
            self.registro_co(codigo=id_codigo, acta_destino=acta_destino, numero_ficha=numero_ficha)
            self._sincronizar_registro_en_segundo_plano()

            if self.cb.get():
                self.after_idle(
                    self._generar_etiqueta,
                    is_long_code, es_no_catalogado, id_codigo, acta_destino
                )

            _beep_async("ok")
            est_txt = resumen_det.get("estado") or str(g[0][9] or "").strip()
            sit_txt = resumen_det.get("situacion") or str(g[0][14] or "").strip()
            meta_txt = " / ".join([x for x in (est_txt, sit_txt) if x])
            sufijo_meta = f" [{meta_txt}]" if meta_txt else ""

            if str(acta_destino) != str(numero_ficha):
                self._mostrar_estado_escaneo(
                    f"✅ Registrado en Acta anterior ({acta_destino}): [{id_codigo}] {denom_bien}{sufijo_meta}",
                    "ok"
                )
            else:
                self._mostrar_estado_escaneo(
                    f"✅ Registrado: [{id_codigo}] {denom_bien}{sufijo_meta}",
                    "ok"
                )
        finally:
            self._registrando_en_curso = False
            self._preparar_campo_escaneo(enfocar_acta=enfocar_acta)

    def procesar_codigo(self, id_codigo):
        if self.ba.get() == False:
            detalle_window = Window_detalles(
                root=self.root,
                user=self.user,
                team=self.team,
                codigo=id_codigo,
                mostrar_aviso_exito=False,
                es_ocp=es_ambiente_custodia_ocp(self.local.get(), self.area.get(), self.oficina.get()),
            )
            self.wait_window(detalle_window)
            if getattr(detalle_window, 'accion', None) == 1:
                return False, {}
            try:
                if not self.winfo_exists():
                    return False, {}
            except tk.TclError:
                return False, {}
            return True, (getattr(detalle_window, 'resumen_guardado', {}) or {})
        else:
            return True, {}

    def registro_co(self, codigo=None, acta_destino=None, numero_ficha=None):
        cod = (codigo or self.id.get()).strip()
        if acta_destino is None or numero_ficha is None or str(acta_destino) == str(numero_ficha):
            self.add_reg(codigo=cod)
        self.total_reg()
        self.tree.yview_moveto(1.0)
        if cod:
            self.codi.set(cod)
            self.buscar_cod(silencioso=True)
        self._preparar_campo_escaneo()

    def _sincronizar_registro_en_segundo_plano(self):
        """Envía la cola sin detener la interacción ni el refresco del Treeview."""
        if self.api_client is None or not self._sync_outbox_lock.acquire(blocking=False):
            return

        def _enviar():
            try:
                resultado = sincronizar_inventarios_pendientes(self.api_client, limite=1)
                if resultado.get("pending", 0):
                    print("⚠️ Registro guardado localmente; pendiente de sincronización.")
            except Exception as error:
                print(f"⚠️ No se pudo sincronizar el registro: {error}")
            finally:
                self._sync_outbox_lock.release()

        threading.Thread(target=_enviar, daemon=True).start()

    def _generar_etiqueta(self, is_long_code, es_no_catalogado, codigo, acta_destino):
        """Imprime la etiqueta en segundo plano para evitar congelar la UI si la impresora demora."""
        def _imprimir():
            with self._print_label_lock:
                try:
                    if is_long_code or not es_no_catalogado:
                        build_label(1, codigo, acta_destino)
                    else:
                        build_label_nc(1, codigo, acta_destino)
                except Exception as exc:
                    print(f"⚠️ Error al imprimir etiqueta para '{codigo}': {exc}")

        threading.Thread(target=_imprimir, daemon=True).start()
    
    def _formatear_fila_tree_con_fotos(self, idx_item, contact, mapa_fotos):
        """Inserta el número de ítem y el conteo sutil de fotografías en la posición 4 (Columna 5 'Fotos')."""
        b = list(contact)
        cod_int_str = str(b[1] if len(b) > 1 else "").strip()
        num_fotos = int(mapa_fotos.get(cod_int_str, 0))
        foto_txt = f"📷 {num_fotos}" if num_fotos > 0 else "0"
        acta_ant_str = str(b[3] if len(b) > 3 else "").strip()
        b.insert(0, str(idx_item))
        b.insert(4, foto_txt)
        return b, num_fotos, acta_ant_str

    def _actualizar_resumen_fotos_acta(self, filas_crudas, mapa_fotos):
        total = len(filas_crudas)
        if total == 0:
            self.resumen_fotos_acta_var.set("")
            return
        con_foto = sum(
            1 for r in filas_crudas if int(mapa_fotos.get(str(r[1] if len(r) > 1 else "").strip(), 0)) > 0
        )
        sin_foto = total - con_foto
        self.resumen_fotos_acta_var.set(f"📷 {con_foto}  |  ⚠️ {sin_foto} s/f")

    def _poblar_tree_con_filtro_fotos(self, filas_crudas):
        hijos = self.tree.get_children()
        if hijos:
            self.tree.delete(*hijos)

        numero_ficha = self.valor.get().strip()
        cods_acta = [str(r[1]).strip() for r in filas_crudas if len(r) > 1 and r[1] is not None]
        mapa_fotos = obtener_mapa_conteo_fotos_para_codigos(cods_acta)
        self._actualizar_resumen_fotos_acta(filas_crudas, mapa_fotos)

        modo_fotos = self.filtro_fotos_var.get()
        cell = 0
        for contact in filas_crudas:
            cod_int_str = str(contact[1] if len(contact) > 1 else "").strip()
            n_fotos = int(mapa_fotos.get(cod_int_str, 0))
            if modo_fotos == "Sin foto" and n_fotos > 0:
                continue
            if modo_fotos == "Con foto" and n_fotos == 0:
                continue
            cell += 1
            b, _, acta_ant_str = self._formatear_fila_tree_con_fotos(cell, contact, mapa_fotos)
            my_tag = 'normal' if acta_ant_str == numero_ficha else 'fail'
            self.tree.insert('', tk.END, values=b, tags=(my_tag,))

    def _aplicar_filtro_fotos_tabla(self):
        if not self.valor.get().strip():
            return
        if self.camp.get().strip():
            self.buscar_criterio()
        else:
            self.iniciar_filtro()

    def add_reg(self, codigo=None):
        r = (codigo if codigo is not None else self.id.get()).strip()
        if not r:
            return
        b = mostrar_datos_test(r[0:12])
        if not b:
            print(f"⚠️ No se encontró el registro recién creado para '{r}'.")
            return

        cod_int_str = str(b[0][1] if len(b[0]) > 1 else "").strip()
        n_fotos = obtener_conteo_fotos_bien(cod_int_str)
        mapa_fotos = {cod_int_str: n_fotos}
        idx_nuevo = len(self.tree.get_children()) + 1
        fila_tree, _, acta_ant_str = self._formatear_fila_tree_con_fotos(idx_nuevo, b[0], mapa_fotos)
        my_tag = 'normal' if acta_ant_str == self.valor.get().strip() else 'fail'
        item_id = self.tree.insert('', tk.END, values=fila_tree, tags=(my_tag,))
        try:
            self.tree.selection_set(item_id)
            self.tree.see(item_id)
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # BUSCADOR DE FICHA POR NOMBRE DE OFICINA CON TEXTO PREDICTIVO
    # -------------------------------------------------------------------------
    def _vincular_busqueda_predictiva_oficina(self, entry_widget):
        entry_widget.bind("<KeyRelease>", lambda e, w=entry_widget: self._on_keyrelease_oficina(e, w))
        entry_widget.bind("<Down>", lambda e, w=entry_widget: self._navegar_popup_oficina(1, w))
        entry_widget.bind("<Up>", lambda e, w=entry_widget: self._navegar_popup_oficina(-1, w))
        entry_widget.bind("<Next>", lambda e, w=entry_widget: self._navegar_popup_oficina(5, w))
        entry_widget.bind("<Prior>", lambda e, w=entry_widget: self._navegar_popup_oficina(-5, w))
        entry_widget.bind("<Return>", lambda e, w=entry_widget: self._confirmar_oficina_predictiva(w))
        entry_widget.bind("<Escape>", lambda e: self._cerrar_popup_oficinas())
        entry_widget.bind("<FocusOut>", lambda e: self.after(180, self._verificar_foco_popup_oficinas))

    def _formatear_item_oficina_predictiva(self, fila):
        acta, local, area, oficina, _dni, full_name = fila
        ofi_txt = oficina or "(Sin nombre de oficina)"
        detalles = []
        if area:
            detalles.append(area)
        if local and local != area:
            detalles.append(local)
        ubic_txt = f" — {' / '.join(detalles)}" if detalles else ""
        resp_txt = f"  |  👤 {full_name}" if full_name else ""
        return f"🏢 {ofi_txt}   [Ficha: {acta}]{ubic_txt}{resp_txt}"

    def _on_keyrelease_oficina(self, event, entry_widget):
        teclas_ignorar = {
            "Up", "Down", "Left", "Right", "Return", "Escape", "Tab",
            "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
            "Caps_Lock", "Prior", "Next", "Home", "End"
        }
        if event.keysym in teclas_ignorar:
            return

        termino = entry_widget.get().strip()
        if not termino:
            self._cerrar_popup_oficinas()
            return

        resultados = buscar_oficinas_predictivo(termino, limite=35)
        if not resultados:
            self._mostrar_popup_oficinas(entry_widget, [], termino)
            return

        self._mostrar_popup_oficinas(entry_widget, resultados, termino)

    def _desplegar_todas_oficinas(self, entry_widget=None):
        target = entry_widget or self.etrBuscarOficina
        if self._popup_oficinas is not None and self._popup_oficinas.winfo_exists():
            self._cerrar_popup_oficinas()
            return
        termino = target.get().strip()
        # Si el texto actual coincide exactamente con la oficina ya cargada, mostrar todas para facilitar cambiar
        if termino and termino == self.oficina.get().strip():
            resultados = buscar_oficinas_predictivo("", limite=60)
        else:
            resultados = buscar_oficinas_predictivo(termino, limite=60)
        target.focus_set()
        self._mostrar_popup_oficinas(target, resultados, termino)

    def _mostrar_popup_oficinas(self, entry_widget, resultados, termino=""):
        self._resultados_oficinas_actuales = list(resultados)
        self._entry_activo_oficina = entry_widget

        if self._popup_oficinas is None or not self._popup_oficinas.winfo_exists():
            popup = Toplevel(self.root)
            popup.wm_overrideredirect(True)
            popup.transient(self.root)
            popup.configure(bg="#2563eb")

            contenedor = tk.Frame(popup, bg="#ffffff", bd=0)
            contenedor.pack(fill="both", expand=True, padx=1, pady=1)

            header = tk.Frame(contenedor, bg="#eff6ff", padx=8, pady=4)
            header.pack(fill="x")

            self._lbl_popup_info = tk.Label(
                header,
                text="",
                bg="#eff6ff",
                fg="#1e40af",
                font=("Segoe UI", 8, "bold"),
                anchor="w"
            )
            self._lbl_popup_info.pack(side="left", fill="x", expand=True)

            lbl_Cerrar = tk.Label(
                header,
                text="✕",
                bg="#eff6ff",
                fg="#64748b",
                font=("Segoe UI", 8, "bold"),
                cursor="hand2",
                padx=4
            )
            lbl_Cerrar.pack(side="right")
            lbl_Cerrar.bind("<Button-1>", lambda _e: self._cerrar_popup_oficinas())

            body = tk.Frame(contenedor, bg="#ffffff")
            body.pack(fill="both", expand=True)

            scrollbar = ttk.Scrollbar(body, orient=tk.VERTICAL)
            listbox = tk.Listbox(
                body,
                font=("Segoe UI", 9),
                bg="#ffffff",
                fg="#0f172a",
                selectbackground="#2563eb",
                selectforeground="#ffffff",
                activestyle="none",
                highlightthickness=0,
                bd=0,
                yscrollcommand=scrollbar.set,
                cursor="hand2"
            )
            scrollbar.config(command=listbox.yview)
            listbox.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=2)
            scrollbar.pack(side="right", fill="y", pady=2)

            listbox.bind("<ButtonRelease-1>", self._seleccionar_item_popup_oficina)
            listbox.bind("<Return>", self._seleccionar_item_popup_oficina)
            listbox.bind("<Escape>", lambda _e: self._cerrar_popup_oficinas())
            listbox.bind("<Motion>", self._on_hover_popup_oficina)

            self._popup_oficinas = popup
            self._listbox_oficinas = listbox

        listbox = self._listbox_oficinas
        listbox.delete(0, tk.END)

        if not resultados:
            self._lbl_popup_info.config(
                text=f"⚠️ Sin coincidencias para '{termino}'",
                fg="#b91c1c"
            )
            listbox.insert(tk.END, "  No se encontraron oficinas que coincidan con la búsqueda.")
            listbox.config(height=2, fg="#64748b")
        else:
            n = len(resultados)
            primera = resultados[0]
            self._lbl_popup_info.config(
                text=f"✨ {n} {'oficina encontrada' if n == 1 else 'oficinas encontradas'} — ↑↓ navegar | Enter o clic: cargar [Ficha {primera[0]}]",
                fg="#1e40af"
            )
            listbox.config(fg="#0f172a")
            for fila in resultados:
                listbox.insert(tk.END, self._formatear_item_oficina_predictiva(fila))
            listbox.config(height=min(max(n, 2), 9))
            listbox.selection_clear(0, tk.END)
            listbox.selection_set(0)
            listbox.activate(0)

        self._posicionar_popup_oficinas(entry_widget)

    def _posicionar_popup_oficinas(self, entry_widget):
        if self._popup_oficinas is None or not self._popup_oficinas.winfo_exists():
            return
        try:
            self.update_idletasks()
            x = entry_widget.winfo_rootx()
            y = entry_widget.winfo_rooty() + entry_widget.winfo_height() + 2
            ancho = max(entry_widget.winfo_width() + 34, 480)
            sw = self.winfo_screenwidth()
            if x + ancho > sw - 12:
                x = max(8, sw - ancho - 12)
            self._popup_oficinas.geometry(f"{ancho}x{self._popup_oficinas.winfo_reqheight()}+{x}+{y}")
            self._popup_oficinas.lift()
        except Exception:
            pass

    def _on_hover_popup_oficina(self, event):
        if not self._resultados_oficinas_actuales or self._listbox_oficinas is None:
            return
        idx = self._listbox_oficinas.nearest(event.y)
        if 0 <= idx < len(self._resultados_oficinas_actuales):
            self._listbox_oficinas.selection_clear(0, tk.END)
            self._listbox_oficinas.selection_set(idx)
            self._listbox_oficinas.activate(idx)
            fila = self._resultados_oficinas_actuales[idx]
            if self._lbl_popup_info is not None:
                self._lbl_popup_info.config(
                    text=f"✨ Seleccionar: {fila[3] or fila[2]} [Ficha {fila[0]}] — Enter o clic para cargar"
                )

    def _navegar_popup_oficina(self, delta, entry_widget):
        if self._popup_oficinas is None or not self._popup_oficinas.winfo_exists():
            self._desplegar_todas_oficinas(entry_widget)
            return "break"

        if not self._resultados_oficinas_actuales or self._listbox_oficinas is None:
            return "break"

        sel = self._listbox_oficinas.curselection()
        actual = int(sel[0]) if sel else 0
        nuevo = max(0, min(len(self._resultados_oficinas_actuales) - 1, actual + delta))
        self._listbox_oficinas.selection_clear(0, tk.END)
        self._listbox_oficinas.selection_set(nuevo)
        self._listbox_oficinas.activate(nuevo)
        self._listbox_oficinas.see(nuevo)

        fila = self._resultados_oficinas_actuales[nuevo]
        if self._lbl_popup_info is not None:
            self._lbl_popup_info.config(
                text=f"✨ Seleccionar: {fila[3] or fila[2]} [Ficha {fila[0]}] — Presione Enter para cargar"
            )
        return "break"

    def _seleccionar_item_popup_oficina(self, _event=None):
        if not self._resultados_oficinas_actuales or self._listbox_oficinas is None:
            self._cerrar_popup_oficinas()
            return "break"

        sel = self._listbox_oficinas.curselection()
        idx = int(sel[0]) if sel else 0
        if 0 <= idx < len(self._resultados_oficinas_actuales):
            fila = self._resultados_oficinas_actuales[idx]
            self._aplicar_oficina_seleccionada(fila)
        return "break"

    def _confirmar_oficina_predictiva(self, entry_widget=None):
        target = entry_widget or self.etrBuscarOficina
        if (
            self._popup_oficinas is not None
            and self._popup_oficinas.winfo_exists()
            and self._resultados_oficinas_actuales
        ):
            return self._seleccionar_item_popup_oficina()

        termino = target.get().strip()
        if not termino:
            return "break"

        resultados = buscar_oficinas_predictivo(termino, limite=35)
        if not resultados:
            mb.showinfo(
                title="Búsqueda de Oficina",
                message=f"No se encontró ninguna oficina que coincida con '{termino}'."
            )
            return "break"

        if len(resultados) == 1:
            self._aplicar_oficina_seleccionada(resultados[0])
        else:
            self._mostrar_popup_oficinas(target, resultados, termino)
        return "break"

    def _aplicar_oficina_seleccionada(self, fila_personal):
        acta, local, area, oficina, dni, full_name = fila_personal
        self._cerrar_popup_oficinas()
        self.valor.set(str(acta or "").strip())
        self.local.set(local or "")
        self.area.set(area or "")
        self.oficina.set(oficina or "")
        self.busqueda_oficina_var.set(oficina or "")
        self.dni.set(dni or "")
        self.resp.set(full_name or "")
        self.iniciar_filtro()
        self.etrCodpat.focus_set()

    def _verificar_foco_popup_oficinas(self):
        if self._popup_oficinas is None or not self._popup_oficinas.winfo_exists():
            return
        try:
            foco = self.root.focus_get()
            if foco in (self.etrBuscarOficina, self.etrOficina, self._listbox_oficinas, self.btnDesplegarOfi):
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

    def iniciar_filtro(self):
        try:
            tree_disponible = hasattr(self, 'tree') and self.tree.winfo_exists()
        except tk.TclError:
            tree_disponible = False

        if not tree_disponible:
            return

        if (
            self._popup_oficinas is not None
            and self._popup_oficinas.winfo_exists()
            and self._resultados_oficinas_actuales
        ):
            self._seleccionar_item_popup_oficina()
            return

        self._cerrar_popup_oficinas()
        numero_ficha = self.valor.get().strip()

        if not numero_ficha:
            termino_ofi = self.busqueda_oficina_var.get().strip() or self.oficina.get().strip()
            if termino_ofi:
                coincidencias = buscar_oficinas_predictivo(termino_ofi, limite=35)
                if len(coincidencias) == 1:
                    self._aplicar_oficina_seleccionada(coincidencias[0])
                    return
                elif len(coincidencias) > 1:
                    self._mostrar_popup_oficinas(self.etrBuscarOficina, coincidencias, termino_ofi)
                    return
                else:
                    mb.showinfo(
                        message=f"No se encontró ninguna oficina que coincida con '{termino_ofi}'.",
                        title="¡Atención!"
                    )
                    return
            mb.showinfo(message="Ingrese un número de ficha o busque por nombre de oficina", title="¡Atención!")
            return

        # Limpiar Treeview
        for item in self.tree.get_children():
            self.tree.delete(item)

        try:
            datos_personal = mostrar_d_personal(numero_ficha) or []

            if not datos_personal:
                mb.showinfo(message="La ficha no existe", title="¡Atención!")
                self.focus_set()
                return

            fila = datos_personal[0]
            self.local.set(fila[1] if len(fila) > 1 and fila[1] else "")
            self.area.set(fila[2] if len(fila) > 2 and fila[2] else "")
            ofi_val = fila[3] if len(fila) > 3 and fila[3] else ""
            self.oficina.set(ofi_val)
            self.busqueda_oficina_var.set(ofi_val)
            self.dni.set(fila[4] if len(fila) > 4 and fila[4] else "")
            self.resp.set(fila[5] if len(fila) > 5 and fila[5] else "")

            self.total_reg()

            lista_datos_registrados = mostrar_datos(numero_ficha) or []
            self._poblar_tree_con_filtro_fotos(lista_datos_registrados)
            self.etrCodpat.focus_set()

        except Exception as e:
            mb.showerror(message=f"Error en la aplicación: {e}", title="Error")
            print(f"❌ Error detallado: {e}")
                
    def total_reg(self):		
        rr = total_bienes(self.valor.get())
        if rr and len(rr) > 0 and len(rr[0]) > 0:
            try:
                tot_val = int(rr[0][0])
                self.totalb.set(tot_val)
            except Exception:
                self.totalb.set(0)
        else:
            self.totalb.set(0)

        ss = total_bienes_s(self.valor.get())
        if ss and len(ss) > 0:
            try:
                self.totals.set(int(ss[0]))
            except Exception:
                self.totals.set(0)
        else:
            self.totals.set(0)

        bf = total_bienes_f(self.valor.get())
        if rr and bf and len(rr) > 0 and len(bf) > 0:
            try:
                tot_val = int(rr[0][0])
                bf_val = int(bf[0][0])
                rtf = tot_val - bf_val
                self.totalF.set(tot_val - rtf)
            except Exception:
                self.totalF.set(0)
        else:
            self.totalF.set(0)
        
    def buscar_cod(self, *args, silencioso=False):
        codigo_buscado = self.codi.get().strip()
        
        if not codigo_buscado:
            if not silencioso:
                mb.showinfo(message="Ingrese un código para buscar", title="¡Atención!")
            return

        r = buscar_bien(codigo_buscado, 1)
        bi = buscar_bien(codigo_buscado, 2)

        if not r:
            if not silencioso:
                mb.showinfo(message="El código ingresado no existe", title="¡Atención!")
            return

        try:
            fila = r[0]
            
            def get_val(val):
                return str(val) if val is not None else ''

            self.deno.set(get_val(fila[0]))
            
            if bi and bi[0][0]:
                self.inve.set(get_val(bi[0][0]))
            else:
                self.inve.set('')

            acta_ant = get_val(fila[2])
            ubicacion = get_val(fila[12])
            self.acta.set(f"{acta_ant} - {ubicacion}" if acta_ant else ubicacion)

            self._cargando_bien_app = True
            self.marc.set(get_val(fila[3]))
            self.seri.set(get_val(fila[4]))
            self.mode.set(get_val(fila[5]))
            self.fech.set(get_val(fila[6]))
            self.dadq.set(get_val(fila[7]))
            self.colo.set(get_val(fila[8]))
            self.esta.set(get_val(fila[9]))
            self.dime.set(get_val(fila[10]))
            self.obse.set(get_val(fila[11]))
            self.otro.set(get_val(fila[13]))
            self.situ.set(get_val(fila[14]))
            self.codp.set(get_val(fila[15]))

            nota_raw = get_val(fila[16])
            val_desuso = extraer_desuso_ocp_de_texto(nota_raw)
            self.desuso_ocp.set(val_desuso)
            self._desuso_ocp_manual_app = bool(val_desuso)
            self.txtNota.delete("1.0", "end")
            self.txtNota.insert("1.0", limpiar_tag_desuso_ocp(nota_raw))

            self.tipo.set(get_val(fila[17]))
            self._cargando_bien_app = False
            self._actualizar_desuso_app(autosugerir=True)

            self._cargar_fotos_bien_sutil()

        except Exception as e:
            if not silencioso:
                mb.showerror(message=f"Error procesando los datos: {e}", title="Error")
            print(f"❌ Error en buscar_cod: {e}")
    
    def actualizar_cod(self):
        codigo = self.codi.get().strip()
        acta_destino = self.aact.get().strip()

        if not codigo:
            mb.showinfo(message="Ingrese un código para actualizar.", title="¡Atención!")
            return

        # Si el acta de destino está vacía o es '0', permitir des-inventariar el bien
        if not acta_destino or acta_destino == "0":
            confirmar = mb.askyesno(
                title="Des-inventariar Bien",
                message=(
                    f"El campo 'Acta Destino' está vacío.\n\n"
                    f"¿Desea quitar el bien '{codigo}' del inventario actual (des-inventariar)?"
                ),
            )
            if not confirmar:
                return
            try:
                actualizar_registro(codigo, ["", "", "", ""])
                self.iniciar_filtro()
                self.buscar_cod(silencioso=True)
                mb.showinfo(
                    message="Bien liberado del inventario localmente y encolado para sincronizar con el servidor.",
                    title="Des-inventariado",
                )
            except Exception as error:
                mb.showerror(message=f"Error al des-inventariar: {error}", title="Error")
            return

        try:
            fecha = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            actualizar_registro(codigo, [acta_destino, fecha, self.user, self.team])
            self.iniciar_filtro()
            self.buscar_cod(silencioso=True)
            mb.showinfo(
                message="Ubicación final actualizada localmente y enviada a la cola de sincronización del servidor.",
                title="Actualización",
            )
        except Exception as error:
            print(f"❌ Error al actualizar ubicación final: {error}")
            mb.showerror(
                message=f"Ocurrió un error al actualizar la ubicación: {error}",
                title="Actualización",
            )

    def _actualizar_desuso_app(self, autosugerir: bool = True):
        """Habilita 'Desuso (4)' en el panel de edición cuando Situación es DESUSO o la oficina es OCP."""
        if getattr(self, "_cargando_bien_app", False) or not hasattr(self, "cbx_desuso_app"):
            return
        sit_u = str(self.situ.get() or "").strip().upper()
        est_u = str(self.esta.get() or "").strip().upper()
        es_desuso = sit_u in ("D", "DESUSO", "EN DESUSO")
        es_uso = sit_u in ("U", "USO", "EN USO")
        es_ocp = es_ambiente_custodia_ocp(self.local.get(), self.area.get(), self.oficina.get()) or es_ambiente_custodia_ocp(oficina=self.inve.get())

        if es_desuso or (es_ocp and not es_uso):
            self.cbx_desuso_app.config(state="readonly")
            self.lbl_desuso_app.config(fg="#1d4ed8", font=("Segoe UI", 9, "bold"))
            if autosugerir and not self._desuso_ocp_manual_app:
                obs_u = str(self.obse.get() or "").upper()
                if est_u in ("M", "MALO", "C", "X", "CHATARRA", "A", "Y", "RAEE") or "BAJA" in obs_u:
                    self.desuso_ocp.set("Propuesto para baja")
                elif "MANTENIMIENTO" in obs_u or "REPARACION" in obs_u or "REPARACIÓN" in obs_u:
                    self.desuso_ocp.set("Propuesto para mantenimiento")
                elif est_u:
                    self.desuso_ocp.set("Disponibles para asignación en uso")
        else:
            self.cbx_desuso_app.config(state="disabled")
            self.lbl_desuso_app.config(fg="#94a3b8", font=("Segoe UI", 9, "normal"))
            if es_uso:
                self.desuso_ocp.set("")
                self._desuso_ocp_manual_app = False

    def actualizar_det(self):
        nota_comb = inyectar_tag_desuso_ocp(
            self.txtNota.get("1.0", "end-1c").strip(),
            self.desuso_ocp.get().strip(),
        )
        data = [self.marc.get(), self.mode.get(), self.colo.get(), self.seri.get(),
                self.esta.get(), self.dime.get(), self.obse.get(), self.otro.get(), 
                self.situ.get(), self.fech.get(), self.dadq.get(), nota_comb,
                self.tipo.get()]
        try:
            actualizar_detalles(self.codi.get(), data)
            if self.crit.get()=="" or self.camp.get()=="":
                self.iniciar_filtro()
            else:
                self.buscar_criterio()
            mb.showinfo(message="Se actualizó correctamente", title="Acontar S.A.C.")
        except Exception as e:
            mb.showerror(message=f"Error al actualizar: {e}", title="Error")

    def buscar_criterio(self):
        if self.crit.get()=="" or self.valor.get()=="" or self.camp.get()=="":
            mb.showinfo(message="Ingrese un criterio y valor para buscar", title="¡Atención!")
        else:	
            if self.crit.get()=="ValAdq":
                r = mostrar_datos_criterio_val1(self.valor.get(), self.crit.get(), self.camp.get()) or []
            else:
                r = mostrar_datos_criterio(self.valor.get(), self.crit.get(), self.camp.get()) or []
            self._poblar_tree_con_filtro_fotos(r)

    def exportar_inv(self):
        val = str(self.valor.get()).strip()
        if not val:
            mb.showwarning(title="¡Atención!", message="Ingrese un número de acta antes de exportar.")
            return

        try:
            r = mostrar_inventario(val)
            if not r:
                mb.showwarning(title="Sin datos", message=f"No se encontraron registros para el acta {val}.")
                return

            sugerido = generar_nombre_estandar("Inventario_Acta", identificador=val, extension="csv")
            ruta_csv = solicitar_ruta_guardado(
                tipo="csv",
                nombre_sugerido=sugerido,
                carpeta_defecto="exportar",
                parent=self,
                titulo=f"Exportar Inventario Acta {val} a CSV"
            )
            if not ruta_csv:
                return

            with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as csv_file:
                csv_writer = csv.writer(csv_file, delimiter=",")
                csv_writer.writerows(r)

            abrir_archivo_generado(
                ruta_csv,
                parent=self,
                mensaje_exito=f"Inventario del acta {val} exportado con éxito a CSV."
            )
        except Exception as e:
            mb.showerror(message=f"Ha ocurrido un error al exportar el inventario: {e}", title="Error")

    def _validar_datos_para_ficha(self, val: str) -> bool:
        """
        Valida y advierte al usuario si faltan requisitos clave antes de generar la Ficha PDF:
        1. DNI del Responsable (verificar que exista y tenga exactamente 8 dígitos numéricos).
        2. Fecha de inventario patrimonial configurada (formato 31/12/202_).
        3. Logo correspondiente configurado y existente.
        """
        advertencias = []
        import re
        from db.query import mostrar_d_personal, datos_iniciales
        from reportes.ficha import cargar_layout_firmas
        from utils.config_utils import ConfigUtils

        # 1. DNI del Responsable
        try:
            d_pers = mostrar_d_personal(val)
            if d_pers and len(d_pers) > 0:
                dni_resp = str(d_pers[0][4] or "").strip()
                nom_resp = str(d_pers[0][5] or "").strip()
            else:
                dni_resp = ""
                nom_resp = ""
        except Exception:
            dni_resp = ""
            nom_resp = ""

        if not dni_resp:
            advertencias.append(f"• DNI del Responsable: No se ha ingresado el DNI para '{nom_resp or 'Responsable'}'.")
        elif not (dni_resp.isdigit() and len(dni_resp) == 8):
            advertencias.append(f"• DNI del Responsable: El DNI '{dni_resp}' no es válido (debe tener exactamente 8 números).")

        # 2. Fecha de inventario (31/12/202_)
        try:
            d_ini = datos_iniciales()
            fecha_inv = str(d_ini[3] or "").strip() if d_ini and len(d_ini) > 3 else ""
        except Exception:
            fecha_inv = ""

        if not fecha_inv:
            advertencias.append("• Fecha de Inventario: No está configurada la fecha de inventario patrimonial (ejemplo: 31/12/2025).")
        elif not re.match(r"^31/12/202\d$", fecha_inv) and not re.match(r"^\d{2}/\d{2}/202\d$", fecha_inv):
            advertencias.append(f"• Fecha de Inventario: La fecha actual configurada es '{fecha_inv}'. Se recomienda el formato oficial '31/12/202_'.")

        # 3. Logo correspondiente
        try:
            cfg_layout = cargar_layout_firmas()
            mostrar_logo = bool(cfg_layout.get("mostrar_logo", True))
            logo_p = str(cfg_layout.get("logo_path", "") or "").strip()
            if not logo_p:
                cfg_ini = ConfigUtils().load_config()
                logo_p = cfg_ini[1] if (cfg_ini and len(cfg_ini) > 1) else ""
        except Exception:
            mostrar_logo = True
            logo_p = ""

        if mostrar_logo:
            if not logo_p:
                advertencias.append("• Logo de Entidad: No se ha seleccionado ningún archivo de logo para la ficha.")
            elif not os.path.exists(logo_p):
                advertencias.append(f"• Logo de Entidad: El archivo de logo configurado no existe o no se encuentra:\n  '{logo_p}'")

        if advertencias:
            msg = (
                "⚠️ Se detectaron las siguientes observaciones en la configuración de la ficha:\n\n"
                + "\n\n".join(advertencias)
                + "\n\n¿Desea continuar generando el documento de todas formas?"
            )
            continuar = mb.askyesno(
                title="⚠️ Advertencia previa a la emisión de Ficha",
                message=msg,
                parent=self
            )
            return bool(continuar)

        return True

    def abrir_ventana_ficha(self):
        """Abre la ventana completa de Ficha de Levantamiento precargada con la ficha activa."""
        Window_Acta(
            root=self.root,
            acta=self.valor.get().strip(),
            user=self.user,
            team=self.team,
            dni=self.Ndni,
        )

    def generar_acta(self):
        val = str(self.valor.get()).strip()
        if not val:
            _beep_async("warn")
            self._mostrar_estado_escaneo(
                "Primero seleccione o ingrese un Número de Ficha antes de generar el PDF.",
                "warn",
            )
            self._preparar_campo_escaneo(enfocar_acta=True)
            return

        if not self._validar_datos_para_ficha(val):
            return
        try:
            sugerido = generar_nombre_estandar("FICHA_INVENTARIO", identificador=f"Acta_{val}", extension="pdf")
            file_path = solicitar_ruta_guardado(
                tipo="pdf",
                nombre_sugerido=sugerido,
                carpeta_defecto="fichas_inventario",
                parent=self,
                titulo=f"Guardar Ficha de Acta {val}"
            )
            if not file_path:
                return

            pdf_gen = iniciar_reporte(val, file_path, self.user, self.Ndni, self.team)
            self._mostrar_estado_escaneo(
                f"Ficha PDF generada correctamente para el Acta {val}.",
                "ok",
                auto_reset_ms=5000,
            )
            abrir_archivo_generado(
                pdf_gen or file_path,
                parent=self,
                mensaje_exito=f"El acta {val} se generó con éxito en formato PDF."
            )
        except Exception as e:
            mb.showerror(message=f"Ocurrió un error al generar el acta:\n{e}", title="Error")
            print(str(e))

    def _on_tree_select_sutil(self, _event=None):
        if self._select_debounce_job is not None:
            try:
                self.after_cancel(self._select_debounce_job)
            except Exception:
                pass
        self._select_debounce_job = self.after(140, lambda: self.mostrar_datos_(silencioso=True))

    def mostrar_datos_(self, *args, silencioso=False):
        try:
            curActa = self.tree.focus()
            if not curActa:
                sel = self.tree.selection()
                curActa = sel[0] if sel else ""
            if not curActa:
                return
            vnb = self.tree.item(curActa)['values']
            if vnb and len(vnb) > 2:
                j = vnb[2]
                self.codi.set(j)
                self.buscar_cod(silencioso=silencioso)
        except Exception as e:
            print(e)

    # -------------------------------------------------------------------------
    # GESTIÓN SUTIL DE FOTOGRAFÍAS (INDICADOR COMPACTO + VISOR EMERGENTE)
    # -------------------------------------------------------------------------
    def _cargar_fotos_bien_sutil(self):
        codigo = self.codi.get().strip()
        if not codigo:
            self.fotos_bien_actual = []
            self.foto_idx_actual = 0
            self.lbl_foto_sutil.config(text="📷 —", bg="#f1f5f9", fg="#64748b")
            self.btn_del_foto_sutil.config(state="disabled")
            return

        self.fotos_bien_actual = obtener_fotos_bien(codigo)
        self.foto_idx_actual = 0
        n = len(self.fotos_bien_actual)
        if n == 0:
            self.lbl_foto_sutil.config(text="⚠️ 0 (Sin foto)", bg="#fef2f2", fg="#b91c1c")
            self.btn_del_foto_sutil.config(state="disabled")
        else:
            self.lbl_foto_sutil.config(
                text=f"📷 {n} {'foto' if n == 1 else 'fotos'} (Ver)",
                bg="#dcfce7",
                fg="#15803d"
            )
            self.btn_del_foto_sutil.config(state="normal")

    def _refrescar_celda_foto_en_tree(self, codigo, nuevo_total):
        cod_str = str(codigo).strip()
        modo_fotos = self.filtro_fotos_var.get()
        if (modo_fotos == "Sin foto" and nuevo_total > 0) or (modo_fotos == "Con foto" and nuevo_total == 0):
            self._aplicar_filtro_fotos_tabla()
            return

        foto_txt = f"📷 {nuevo_total}" if nuevo_total > 0 else "0"
        for item_id in self.tree.get_children():
            vals = list(self.tree.item(item_id, "values"))
            if len(vals) >= 5 and (str(vals[2]).strip() == cod_str or str(vals[1]).strip() == cod_str):
                vals[4] = foto_txt
                self.tree.item(item_id, values=vals)
                break

        if self.valor.get().strip():
            filas_acta = mostrar_datos(self.valor.get().strip()) or []
            cods_acta = [str(r[1]).strip() for r in filas_acta if len(r) > 1 and r[1] is not None]
            self._actualizar_resumen_fotos_acta(filas_acta, obtener_mapa_conteo_fotos_para_codigos(cods_acta))

    def _agregar_foto_sutil(self):
        codigo = self.codi.get().strip()
        if not codigo:
            mb.showinfo("Seleccione un bien", "Seleccione una fila de la tabla o busque un Cód. Bien primero.", parent=self)
            return

        archivos = filedialog.askopenfilenames(
            title=f"Adjuntar Fotografía(s) al Bien {codigo}",
            filetypes=[("Imágenes", "*.jpg;*.jpeg;*.png;*.webp;*.bmp"), ("Todos los archivos", "*.*")],
            parent=self
        )
        if not archivos:
            return

        for arc in archivos:
            try:
                agregar_foto_bien(codigo, arc, photos_dir=self.photos_dir)
            except Exception as e:
                mb.showerror("Error al guardar foto", str(e), parent=self)

        self._cargar_fotos_bien_sutil()
        self._refrescar_celda_foto_en_tree(codigo, len(self.fotos_bien_actual))

    def _eliminar_foto_sutil(self):
        if not self.fotos_bien_actual:
            return
        codigo = self.codi.get().strip()
        foto = self.fotos_bien_actual[self.foto_idx_actual]
        nombre = os.path.basename(foto.get("ruta_foto", "")) or f"ID #{foto.get('id')}"
        if not mb.askyesno(
            "Confirmar eliminación",
            f"¿Eliminar la fotografía '{nombre}' del bien '{codigo}'?",
            parent=self
        ):
            return
        if eliminar_foto_bien(foto["id"]):
            self._cargar_fotos_bien_sutil()
            self._refrescar_celda_foto_en_tree(codigo, len(self.fotos_bien_actual))

    def _resolver_ruta_foto_local(self, ruta):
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

    def _abrir_visor_sutil_fotos(self):
        codigo = self.codi.get().strip()
        if not codigo:
            return
        if not self.fotos_bien_actual:
            if mb.askyesno(
                "Sin fotografías",
                f"El bien '{codigo}' aún no tiene fotografías.\n¿Desea agregar una foto ahora?",
                parent=self
            ):
                self._agregar_foto_sutil()
            return

        visor = Toplevel(self.root)
        denom = self.deno.get().strip()
        visor.title(f"Fotografías del Bien [{codigo}] — {denom}")
        visor.geometry("760x560")
        visor.minsize(580, 420)
        visor.configure(bg="#0f172a")
        visor.transient(self.root)

        top_f = tk.Frame(visor, bg="#1e293b", padx=12, pady=8)
        top_f.pack(fill="x")

        lbl_info = tk.Label(top_f, text="", bg="#1e293b", fg="#f8fafc", font=("Segoe UI", 9, "bold"), anchor="w")
        lbl_info.pack(side="left", fill="x", expand=True)

        lbl_meta = tk.Label(top_f, text="", bg="#1e293b", fg="#38bdf8", font=("Segoe UI", 8, "bold"))
        lbl_meta.pack(side="right")

        canvas_f = tk.Frame(visor, bg="#0f172a")
        canvas_f.pack(fill="both", expand=True, padx=10, pady=8)

        lbl_img = tk.Label(canvas_f, bg="#0f172a", fg="#94a3b8", font=("Segoe UI", 9))
        lbl_img.pack(fill="both", expand=True)

        bot_f = tk.Frame(visor, bg="#1e293b", padx=12, pady=8)
        bot_f.pack(fill="x")

        btn_ant = ttk.Button(bot_f, text="◀ Anterior")
        btn_ant.pack(side="left", padx=(0, 6))

        lbl_pag = tk.Label(bot_f, text="1 / 1", bg="#1e293b", fg="#f8fafc", font=("Segoe UI", 9, "bold"))
        lbl_pag.pack(side="left", padx=8)

        btn_sig = ttk.Button(bot_f, text="Siguiente ▶")
        btn_sig.pack(side="left", padx=(6, 12))

        def _render_foto_visor():
            if not visor.winfo_exists():
                return
            if not self.fotos_bien_actual:
                visor.destroy()
                return
            total = len(self.fotos_bien_actual)
            if self.foto_idx_actual >= total:
                self.foto_idx_actual = total - 1
            foto = self.fotos_bien_actual[self.foto_idx_actual]
            ruta = foto.get("ruta_foto", "")
            sinc = "✅ Sincronizada" if foto.get("sincronizado") == 1 else "⏳ Local"
            lbl_info.config(text=f"📦 [{codigo}] {denom}   —   {os.path.basename(ruta)}")
            lbl_meta.config(text=f"{foto.get('fecha') or ''}   |   {sinc}")
            lbl_pag.config(text=f"{self.foto_idx_actual + 1} / {total}")
            btn_ant.config(state="normal" if self.foto_idx_actual > 0 else "disabled")
            btn_sig.config(state="normal" if self.foto_idx_actual < total - 1 else "disabled")

            local_p = self._resolver_ruta_foto_local(ruta)
            if local_p and os.path.exists(local_p):
                try:
                    visor.update_idletasks()
                    w = max(400, canvas_f.winfo_width() - 20)
                    h = max(300, canvas_f.winfo_height() - 20)
                    with Image.open(local_p) as im:
                        im_c = im.copy()
                        im_c.thumbnail((w, h), Image.Resampling.LANCZOS)
                        visor._tk_im = ImageTk.PhotoImage(im_c)
                        lbl_img.config(image=visor._tk_im, text="")
                except Exception as ex:
                    lbl_img.config(image="", text=f"No se pudo mostrar la imagen:\n{ex}")
            elif ruta:
                lbl_img.config(image="", text="⬇️ Descargando foto desde el servidor...")

                def _dl():
                    try:
                        url = self.api_client.get_photo_url(ruta)
                        destino = os.path.join(self.photos_dir, os.path.basename(str(ruta).replace("\\", "/")))
                        req = urllib.request.Request(
                            url, headers={"User-Agent": "Mozilla/5.0 AcontarSoft/1.0"}
                        )
                        with urllib.request.urlopen(req, timeout=20) as resp, open(destino, "wb") as out:
                            out.write(resp.read())
                        if visor.winfo_exists():
                            visor.after(0, _render_foto_visor)
                    except Exception:
                        if visor.winfo_exists():
                            visor.after(0, lambda: lbl_img.config(image="", text="📷 Foto en servidor (sin conexión)"))

                threading.Thread(target=_dl, daemon=True).start()

        def _prev():
            if self.foto_idx_actual > 0:
                self.foto_idx_actual -= 1
                _render_foto_visor()

        def _next():
            if self.foto_idx_actual < len(self.fotos_bien_actual) - 1:
                self.foto_idx_actual += 1
                _render_foto_visor()

        def _add():
            self._agregar_foto_sutil()
            if visor.winfo_exists():
                _render_foto_visor()

        def _del():
            self._eliminar_foto_sutil()
            if visor.winfo_exists():
                _render_foto_visor()

        btn_ant.config(command=_prev)
        btn_sig.config(command=_next)

        ttk.Button(bot_f, text="🗑️ Eliminar", command=_del).pack(side="right", padx=(6, 0))
        ttk.Button(bot_f, text="➕ Agregar Foto", command=_add).pack(side="right", padx=6)

        visor.bind("<Configure>", lambda _e: visor.after_idle(_render_foto_visor))
        visor.after(40, _render_foto_visor)

    def agregar_sobrante_rapido(self, usar_ultimo_no_encontrado: bool = False):
        """Abre el diálogo rápido e intuitivo de registro de sobrante heredando la Ficha/Acta activa."""
        acta_actual = str(self.valor.get() or "").strip()
        if not acta_actual:
            _beep_async("warn")
            self._mostrar_estado_escaneo(
                "⚠️ Primero seleccione o busque una Ficha / Oficina antes de agregar un sobrante.",
                "warn",
            )
            self._preparar_campo_escaneo(enfocar_acta=True)
            return

        codigo_precargado = ""
        ult_cod, ult_ts = getattr(self, "_ultimo_codigo_no_encontrado", ("", 0.0))
        if ult_cod and (usar_ultimo_no_encontrado or (time.monotonic() - ult_ts) <= 20.0):
            codigo_precargado = ult_cod
            self._ultimo_codigo_no_encontrado = ("", 0.0)

        def _on_sobrante_guardado(den, cant, ids_creados):
            self.total_reg()
            _beep_async("ok")
            extra = f" x{cant}" if cant > 1 else (f" (Item #{ids_creados[-1]})" if ids_creados else "")
            self._mostrar_estado_escaneo(
                f"✅ Sobrante registrado en Acta {acta_actual}: {den}{extra}",
                "ok",
                auto_reset_ms=5000,
            )

        dlg = DialogoSobranteRapido(
            root=self.root or self,
            acta=acta_actual,
            local=self.local.get(),
            area=self.area.get(),
            oficina=self.oficina.get(),
            responsable=self.resp.get(),
            codigo_leido=codigo_precargado,
            imprimir_defecto=bool(self.cb.get() == 1),
            on_saved=_on_sobrante_guardado,
            on_ver_lista=self.ver_sobrantes,
        )
        dlg.bind("<Destroy>", lambda e: self._preparar_campo_escaneo() if e.widget is dlg else None)

    def ver_sobrantes(self):
        ventana = Window_surplus(root=self.root, valor=self.valor.get())
        ventana.buscar()
        ventana.bind("<Destroy>", lambda e: self.total_reg() if e.widget is ventana else None)

    def exportar_resumen_mef_excel_directo(self):
        """Exporta directamente los 11 cuadros resumen MEF a Excel (.xlsx) listo para pegar en Word."""
        try:
            from db.query import obtener_resultados_mef
            from reportes.informe_mef import generar_excel_resumen_11_cuadros_mef

            resultados = obtener_resultados_mef()
            sugerido = generar_nombre_estandar("RESUMEN_RESULTADOS_MEF_11_CUADROS", extension="xlsx")
            ruta = solicitar_ruta_guardado(
                tipo="xlsx",
                nombre_sugerido=sugerido,
                carpeta_defecto="exportar/informe_mef",
                parent=self.root,
                titulo="Guardar 11 Cuadros MEF en Excel (listo para Word)",
            )
            if not ruta:
                return
            generado = generar_excel_resumen_11_cuadros_mef(resultados, ruta)
            abrir_archivo_generado(
                generado or ruta,
                parent=self.root,
                mensaje_exito="Los 11 Cuadros MEF fueron exportados a Excel (listos para copiar y pegar en Word).",
            )
        except Exception as e:
            mb.showerror("Error al exportar Excel MEF", f"No se pudo generar el archivo:\n{e}", parent=self.root)

    def abrir_escaner_camara(self):
        """Muestra u oculta el widget de escáner con cámara integrado directamente en gui_app."""
        if getattr(self, "_camara_embebida_visible", False) and self.card_camara is not None:
            self.card_camara.detener_y_ocultar()
        else:
            if self.card_camara is None:
                from funciones.scanner_cam import EmbeddedScannerWidget
                self.card_camara = EmbeddedScannerWidget(
                    self.frame1,
                    frame_app=self,
                    on_close=self._ocultar_escaner_embebido
                )
            self.card_camara.grid(row=0, column=2, sticky="nsew", padx=(6, 0))
            self._camara_embebida_visible = True
            self.btnCamScan.config(text="⏹ Cámara")
            self.card_camara.activar()

    def _ocultar_escaner_embebido(self):
        if self.card_camara is not None:
            self.card_camara.grid_remove()
        self._camara_embebida_visible = False
        if hasattr(self, "btnCamScan"):
            self.btnCamScan.config(text="📷 Cámara")

    def _abrir_usuarios_tab(self, tab_idx=0):
        win = Window_usuarios(self.root)
        try:
            win.notebook.select(tab_idx)
        except Exception:
            pass

    def crear_menu(self):
        barra_menu = Menu(self.root)
        self.root.config(menu=barra_menu)

        opc_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Opciones", menu=opc_menu)
        opc_menu.add_command(label="Configuración y Datos", command=lambda: Window_config())
        opc_menu.add_command(label="Buscar Bienes", command=lambda: Window_buscar(root=self.root, user=self.user, team=self.team))
        opc_menu.add_command(label="Catálogo SBN", command=lambda: Window_catalogo())
        opc_menu.add_separator()
        opc_menu.add_command(label="Salir del Sistema", command=self.root.destroy)

        opc_usr_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Usuarios", menu=opc_usr_menu)
        opc_usr_menu.add_command(label="Usuarios, Roles y Permisos", command=lambda: Window_usuarios(self.root))
        opc_usr_menu.add_command(label="Equipos / Brigadas", command=lambda: self._abrir_usuarios_tab(1))
        opc_usr_menu.add_command(label="Asignar Oficinas a Inventariar", command=lambda: self._abrir_usuarios_tab(2))

        opc2_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Ubicaciones", menu=opc2_menu)
        opc2_menu.add_command(label="Personal y Ubicaciones", command=lambda: Window_personal())

        opc3_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Sobrantes", menu=opc3_menu)
        opc3_menu.add_command(label="Agregar Sobrante Rápido (F6)", command=self.agregar_sobrante_rapido)
        opc3_menu.add_command(label="Gestionar Bienes Sobrantes", command=self.ver_sobrantes)

        opc4_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Etiquetas", menu=opc4_menu)
        opc4_menu.add_command(label="Imprimir Etiquetas", command=lambda: Window_print(valor=1))
        opc4_menu.add_command(label="Conectar Celular para Imprimir", command=self.mostrar_conexion_movil)

        opc5_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Inventario", menu=opc5_menu)
        opc5_menu.add_command(label="Importar / Exportar Inventario", command=lambda: Window_inv())

        opc9_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Ficha", menu=opc9_menu)
        opc9_menu.add_command(label="Ficha de Levantamiento (F7)", command=self.abrir_ventana_ficha)
        opc9_menu.add_separator()
        opc9_menu.add_command(label="Ficha Vehicular", command=lambda: Window_vehiculos())

        opc7_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Análisis", menu=opc7_menu)
        opc7_menu.add_command(label="Panel de Estadísticas y Dashboard", command=lambda: Window_estadisticas(self))
        opc7_menu.add_separator()
        opc7_menu.add_command(label="Avance por Ubicación", command=lambda: Window_analisis(valor=1))
        opc7_menu.add_command(label="Avance por Cuenta Contable", command=lambda: Window_analisis(valor=2))
        opc7_menu.add_command(label="Avance por Denominación", command=lambda: Window_analisis(valor=3))
        opc7_menu.add_command(label="Avance por Usuario / Inventariador", command=lambda: Window_analisis(valor=4))

        opc8_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Reportes", menu=opc8_menu)

        reportes_tecnicos = Menu(opc8_menu, tearoff=0)
        reportes_contables = Menu(opc8_menu, tearoff=0)
        opc8_menu.add_cascade(label="Reportes Técnicos", menu=reportes_tecnicos)
        opc8_menu.add_cascade(label="Reportes Contables", menu=reportes_contables)

        # Lista unificada: Resumen Consolidado (Dashboard) + 11 Reportes Oficiales MEF + Actualización Técnica
        reportes_tecnicos.add_command(label="Resumen Consolidado (11 Cuadros)", command=lambda: Window_informe_mef(self.root))
        reportes_tecnicos.add_separator()
        reportes_tecnicos.add_command(label="1. Bienes Ubicados (Tipo de Verificación)", command=lambda: Window_reporte(valor=101))
        reportes_tecnicos.add_command(label="2. Ubicados por Estado de Conservación", command=lambda: Window_reporte(valor=102))
        reportes_tecnicos.add_command(label="3. Bienes por Situación de Uso / Desuso", command=lambda: Window_reporte(valor=103))
        reportes_tecnicos.add_command(label="4. Bienes Faltantes", command=lambda: Window_reporte(valor=104))
        reportes_tecnicos.add_command(label="5. Bienes Sobrantes por Estado", command=lambda: Window_reporte(valor=105))
        reportes_tecnicos.add_command(label="6. Bienes Asignados en Teletrabajo", command=lambda: Window_reporte(valor=106))
        reportes_tecnicos.add_command(label="7. Actos de Administración", command=lambda: Window_reporte(valor=107))
        reportes_tecnicos.add_command(label="8. Bienes Dados de Baja sin Disposición", command=lambda: Window_reporte(valor=108))
        reportes_tecnicos.add_command(label="9. Bienes Erróneamente Registrados", command=lambda: Window_reporte(valor=109))
        reportes_tecnicos.add_command(label="10. Bienes Totalmente Depreciados", command=lambda: Window_reporte(valor=110))
        reportes_tecnicos.add_command(label="11. Bienes Bajo Custodia de la OCP", command=lambda: Window_reporte(valor=111))
        reportes_tecnicos.add_separator()
        reportes_tecnicos.add_command(label="Actualización Técnica (Diferencias)", command=lambda: Window_reporte(valor=11))

        reportes_contables.add_command(label="Conciliación de Inventario", command=lambda: Window_reporte(valor=10))
        reportes_contables.add_command(label="Bienes Ubicados por Cuenta", command=lambda: Window_reporte(valor=12))
        reportes_contables.add_command(label="Bienes Faltantes por Cuenta", command=lambda: Window_reporte(valor=13))
        reportes_contables.add_command(label="Actualización de Valor Neto", command=lambda: Window_reporte(valor=4))

        opc12_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Fotos y Cámara", menu=opc12_menu)
        opc12_menu.add_command(label="Escanear con Cámara (F9)", command=self.abrir_escaner_camara)
        opc12_menu.add_separator()
        opc12_menu.add_command(label="Galería de Fotos", command=lambda: Window_asset_photos(self))
        opc12_menu.add_command(label="Asociar / Subir Foto", command=lambda: Window_asset_photos(self).dialogo_asociar_foto())

        opc11_menu = Menu(barra_menu, tearoff=0)
        barra_menu.add_cascade(label="Servidor", menu=opc11_menu)
        opc11_menu.add_command(label="Sincronizar ahora", command=self.ejecutar_sync_changes_directo)
        opc11_menu.add_separator()

        servidor_avanzado = Menu(opc11_menu, tearoff=0)
        opc11_menu.add_cascade(label="Avanzado", menu=servidor_avanzado)
        servidor_avanzado.add_command(label="Descargar padrón completo", command=self.ejecutar_initial_sync_directo)
        servidor_avanzado.add_command(label="Estado de conexión y pendientes", command=self.mostrar_info_servidor)
        servidor_avanzado.add_separator()
        servidor_avanzado.add_command(label="Centro de Sincronización Cloud", command=lambda: Window_connection_test(self))
        servidor_avanzado.add_command(label="Sincronizar BD externa (.db)...", command=self.abrir_sincronizador_db_externa)
        servidor_avanzado.add_command(label="Explorador de Tablas Locales", command=lambda: Window_view_data(self))
        servidor_avanzado.add_command(label="Servidor Local (P2P Legacy)", command=lambda: Window_server(self))

    def abrir_sincronizador_db_externa(self):
        """Abre un diálogo para seleccionar un archivo .db externo y lanza el Centro de Sincronización."""
        from tkinter import filedialog
        ruta = filedialog.askopenfilename(
            title="Seleccionar Base de Datos SQLite externa para sincronizar",
            filetypes=[
                ("Archivos SQLite (*.db, *.sqlite)", "*.db *.sqlite *.sqlite3"),
                ("Todos los archivos", "*.*"),
            ],
            parent=self.root,
        )
        if ruta:
            Window_connection_test(self, custom_db_path=ruta)

    def mostrar_info_servidor(self):
        """Muestra una ventana informativa con el estado del servidor y la base de datos activa."""
        try:
            active_proj = ProjectManager.get_active_project()
            p_id = ProjectManager.get_active_project_id()
            db_name = os.path.basename(self.db_path)
            
            total_assets = 0
            pendientes = 0
            sync_hecho = False
            last_sync = "Nunca"
            try:
                conn = sqlite3.connect(self.db_path, timeout=30.0)
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*) FROM inventory_records")
                total_assets = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM inventory_sync_outbox WHERE status = 'pending'")
                pend_inv = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM sync_mutations_outbox WHERE status = 'pending'")
                pend_mut = cur.fetchone()[0]
                pendientes = pend_inv + pend_mut
                sync_service = SyncService(conn)
                sync_hecho = sync_service.is_initial_sync_done()
                last_sync = get_config(conn, "last_sync_timestamp", "Nunca")
                conn.close()
            except Exception as e_db:
                print(f"Error al consultar métricas de BD: {e_db}")

            info_msg = (
                f"🏷️  Proyecto Activo: {active_proj.get('name')} [{p_id}]\n"
                f"🌐 Servidor API: {active_proj.get('api_url')}\n"
                f"📁 Archivo SQLite: {db_name}\n"
                f"📍 Ruta completa:\n    {self.db_path}\n\n"
                f"-----------------------------------------\n"
                f"📦 Bienes registrados en BD local: {total_assets:,}\n"
                f"⏳ Cambios pendientes en cola: {pendientes}\n"
                f"🔄 Sincronización Inicial: {'✅ Realizada' if sync_hecho else '⚠️ Pendiente'}\n"
                f"🕒 Última sincronización: {last_sync}\n"
            )
            mb.showinfo(title="Estado del Servidor y BD Activa", message=info_msg, parent=self.root)
        except Exception as e:
            mb.showerror(title="Error al consultar estado", message=str(e), parent=self.root)

    def ejecutar_initial_sync_directo(self):
        """Ejecuta Initial Sync (descarga masiva) directamente desde el menú Servidor."""
        if getattr(self, '_sync_en_proceso', False):
            mb.showwarning(title="Sincronización en curso", message="Ya existe una sincronización ejecutándose.", parent=self.root)
            return

        confirma = mb.askyesno(
            title="Confirmar Descarga Inicial (Initial Sync)",
            message="¿Desea ejecutar la Descarga Inicial Completa (Initial Sync)?\n\n"
                    "🛡️ PROTECCIÓN DE DATOS:\n"
                    "• Se creará un respaldo automático de su BD local en la carpeta 'backups/'.\n"
                    "• Se subirán primero sus cambios locales pendientes.\n"
                    "• Ningún bien inventariado localmente sin sincronizar será borrado.",
            parent=self.root
        )
        if not confirma:
            return

        self._sync_en_proceso = True

        modal = Toplevel(self.root)
        modal.title("Descargando Catálogo Inicial...")
        modal.geometry("410x135")
        modal.resizable(False, False)
        modal.transient(self.root)
        modal.grab_set()

        lbl_info = tk.Label(
            modal,
            text="🛡️ Creando respaldo preventivo y subiendo avances locales...",
            font=("Segoe UI", 9),
            padx=15,
            pady=15
        )
        lbl_info.pack(fill="both", expand=True)

        prog = ttk.Progressbar(modal, mode="indeterminate")
        prog.pack(fill="x", padx=20, pady=(0, 15))
        prog.start(10)

        def _prog_init(msg):
            try:
                if modal.winfo_exists():
                    self.root.after(0, lambda m=msg: lbl_info.config(text=m))
            except Exception:
                pass

        def _worker():
            try:
                db_conn = sqlite3.connect(self.db_path)
                sync_service = SyncService(db_conn)
                client = self.api_client or ApiManagerAcontarSacClient(timeout=180)
                resultado = sync_service.execute_initial_sync(client, progress_callback=_prog_init)
                db_conn.close()
            except Exception as e:
                resultado = {"status": "error", "message": str(e)}

            def _finalizar():
                try:
                    prog.stop()
                    modal.destroy()
                except Exception:
                    pass
                self._sync_en_proceso = False

                if resultado.get("status") == "success":
                    resumen_tablas = resultado.get("summary_table", "")
                    detalle_msg = f"\n\n📊 Registros por tabla:\n{resumen_tablas}" if resumen_tablas else "\n\nLos bienes y ubicaciones se han actualizado."
                    mb.showinfo(
                        title="Initial Sync Exitoso",
                        message=f"✅ {resultado.get('message')}{detalle_msg}",
                        parent=self.root
                    )
                else:
                    mb.showerror(
                        title="Error en Initial Sync",
                        message=f"❌ No se pudo completar Initial Sync:\n{resultado.get('message')}",
                        parent=self.root
                    )

            self.root.after(0, _finalizar)

        threading.Thread(target=_worker, daemon=True).start()

    def _mostrar_resumen_sync_changes(self, resultado: dict):
        """
        Muestra una ventana modal detallada con el resumen de la sincronización de novedades:
        - Total de cambios subidos y novedades descargadas.
        - Detalle de bienes descargados o actualizados.
        - Alerta visual destacada en caso de conflicto de duplicidad o doble registro.
        """
        win_res = Toplevel(self.root)
        win_res.title("📋 Resumen Detallado de Sincronización (Sync Changes)")
        
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        tw = min(780, sw - 40)
        th = min(560, sh - 70)
        x = max(0, (sw - tw) // 2)
        y = max(0, (sh - th) // 2)
        win_res.geometry(f"{tw}x{th}+{x}+{y}")
        win_res.minsize(620, 420)
        win_res.configure(bg="#f8fafc")
        win_res.transient(self.root)
        win_res.grab_set()

        # Encabezado
        f_top = tk.Frame(win_res, bg="#0f172a", padx=16, pady=12)
        f_top.pack(fill="x")
        tk.Label(
            f_top,
            text="⚡ SINCRONIZACIÓN DE NOVEDADES COMPLETADA",
            font=("Segoe UI", 11, "bold"),
            fg="#ffffff",
            bg="#0f172a"
        ).pack(anchor="w")

        subidos = resultado.get("synced", 0)
        descargados = resultado.get("downloaded", 0)
        bienes_desc = resultado.get("bienes_descargados", [])
        surplus_desc = resultado.get("surplus_descargados", [])
        personnel_desc = resultado.get("personnel_descargados", [])
        locations_desc = resultado.get("locations_descargadas", [])
        conflictos = resultado.get("conflictos_duplicidad", [])

        # Subtítulo resumen
        lbl_sub = tk.Label(
            win_res,
            text=(
                f"📤 Subidos: {subidos}  |  📥 Novedades: {descargados}  "
                f"(📦 Bienes: {len(bienes_desc)} | ➕ Sobrantes: {len(surplus_desc)} | 👤 Personal: {len(personnel_desc)} | 🏢 Ubicaciones: {len(locations_desc)})"
            ),
            font=("Segoe UI", 9, "bold"),
            fg="#1e40af",
            bg="#eff6ff",
            padx=12,
            pady=8,
            bd=1,
            relief="solid"
        )
        lbl_sub.pack(fill="x", padx=12, pady=(10, 6))

        # Panel de alerta por conflictos si existen
        if conflictos:
            f_conflicto = tk.Frame(win_res, bg="#fef2f2", bd=1, relief="solid", padx=10, pady=8)
            f_conflicto.pack(fill="x", padx=12, pady=(0, 8))

            tk.Label(
                f_conflicto,
                text=f"⚠️ ALERTA: Se detectaron {len(conflictos)} posibles conflictos o dobles registros:",
                font=("Segoe UI", 10, "bold"),
                fg="#b91c1c",
                bg="#fef2f2"
            ).pack(anchor="w")

            tk.Label(
                f_conflicto,
                text="Los siguientes bienes fueron registrados con distinta ubicación en el servidor y localmente.\nSus avances locales se encuentran protegidos, pero verifique la información:",
                font=("Segoe UI", 8),
                fg="#7f1d1d",
                bg="#fef2f2",
                justify="left"
            ).pack(anchor="w", pady=(2, 4))

            # Lista rápida de conflictos
            t_conf = scrolledtext.ScrolledText(f_conflicto, height=4, font=("Consolas", 8), bg="#ffffff", fg="#991b1b")
            t_conf.pack(fill="x", pady=2)
            for idx, c in enumerate(conflictos, 1):
                t_conf.insert(
                    "end",
                    f"[{idx}] C.Pat: {c.get('codigo_patrimonial')} | C.Int: {c.get('codigo_interno')} | {c.get('denominacion')}\n"
                    f"     ➔ Ubicación Local: '{c.get('ubicacion_local')}'  vs  Servidor: '{c.get('ubicacion_servidor')}'\n"
                )
            t_conf.configure(state="disabled")

        # Pestañas / Notebook con Treeview de Bienes Descargados
        f_tabs = ttk.Frame(win_res, padding=(12, 0, 12, 8))
        f_tabs.pack(fill="both", expand=True)

        nb = ttk.Notebook(f_tabs)
        nb.pack(fill="both", expand=True)

        # Tab 1: Bienes Descargados
        tab_bienes = ttk.Frame(nb, padding=6)
        nb.add(tab_bienes, text=f"📦 Bienes Recibidos ({len(bienes_desc)})")

        cols = ("item", "cod_pat", "cod_int", "denominacion", "ubicacion_final", "estado_inv", "fecha_inv", "inventariador")
        tree_b = ttk.Treeview(tab_bienes, columns=cols, show="headings", height=8)
        tree_b.heading("item", text="N°")
        tree_b.heading("cod_pat", text="Cód. Patrimonial")
        tree_b.heading("cod_int", text="Cód. Interno")
        tree_b.heading("denominacion", text="Denominación")
        tree_b.heading("ubicacion_final", text="Ubic. Final")
        tree_b.heading("estado_inv", text="Estado Inv.")
        tree_b.heading("fecha_inv", text="Fecha Inventario")
        tree_b.heading("inventariador", text="Inventariador")

        tree_b.column("item", width=35, anchor="center")
        tree_b.column("cod_pat", width=115, anchor="center")
        tree_b.column("cod_int", width=75, anchor="center")
        tree_b.column("denominacion", width=220, anchor="w")
        tree_b.column("ubicacion_final", width=80, anchor="center")
        tree_b.column("estado_inv", width=85, anchor="center")
        tree_b.column("fecha_inv", width=125, anchor="center")
        tree_b.column("inventariador", width=140, anchor="w")

        sb_tb = ttk.Scrollbar(tab_bienes, orient="vertical", command=tree_b.yview)
        sb_h = ttk.Scrollbar(tab_bienes, orient="horizontal", command=tree_b.xview)
        tree_b.configure(yscrollcommand=sb_tb.set, xscrollcommand=sb_h.set)
        tree_b.pack(side="left", fill="both", expand=True)
        sb_tb.pack(side="right", fill="y")
        sb_h.pack(side="bottom", fill="x")

        if bienes_desc:
            for idx, b in enumerate(bienes_desc, 1):
                inv_txt = "Inventariado" if b.get("inventariado") == 1 else "Pendiente"
                tree_b.insert(
                    "", "end",
                    values=(
                        idx,
                        b.get("codigo_patrimonial") or "-",
                        b.get("codigo_interno") or "-",
                        b.get("denominacion") or "-",
                        b.get("codigo_ubicacion_final") or "-",
                        inv_txt,
                        b.get("fecha_inventariado") or "-",
                        b.get("inventariador") or "-"
                    )
                )
        else:
            tree_b.insert("", "end", values=("—", "Sin novedades", "—", "No llegaron modificaciones en bienes en este lote", "—", "—", "—", "—"))

        # Tab 2: Sobrantes (Surplus)
        tab_surplus = ttk.Frame(nb, padding=6)
        nb.add(tab_surplus, text=f"➕ Sobrantes ({len(surplus_desc)})")

        cols_s = ("item", "cod_pat", "cod_int", "denominacion", "ubicacion", "estado_cons")
        tree_s = ttk.Treeview(tab_surplus, columns=cols_s, show="headings", height=8)
        tree_s.heading("item", text="N°")
        tree_s.heading("cod_pat", text="Cód. Patrimonial")
        tree_s.heading("cod_int", text="Cód. Interno")
        tree_s.heading("denominacion", text="Denominación")
        tree_s.heading("ubicacion", text="Ubicación")
        tree_s.heading("estado_cons", text="Estado Cons.")

        tree_s.column("item", width=35, anchor="center")
        tree_s.column("cod_pat", width=120, anchor="center")
        tree_s.column("cod_int", width=80, anchor="center")
        tree_s.column("denominacion", width=260, anchor="w")
        tree_s.column("ubicacion", width=90, anchor="center")
        tree_s.column("estado_cons", width=100, anchor="center")

        sb_s = ttk.Scrollbar(tab_surplus, orient="vertical", command=tree_s.yview)
        tree_s.configure(yscrollcommand=sb_s.set)
        tree_s.pack(side="left", fill="both", expand=True)
        sb_s.pack(side="right", fill="y")

        if surplus_desc:
            for idx, s in enumerate(surplus_desc, 1):
                tree_s.insert(
                    "", "end",
                    values=(
                        idx,
                        s.get("codigo_patrimonial") or "-",
                        s.get("codigo_interno") or "-",
                        s.get("denominacion") or "-",
                        s.get("codigo_ubicacion") or "-",
                        s.get("estado_conservacion") or "-"
                    )
                )
        else:
            tree_s.insert("", "end", values=("—", "Sin sobrantes", "—", "No llegaron bienes sobrantes nuevos en este lote", "—", "—"))

        # Tab 3: Personal / Responsables (Personnel)
        tab_pers = ttk.Frame(nb, padding=6)
        nb.add(tab_pers, text=f"👤 Personal ({len(personnel_desc)})")

        cols_p = ("item", "dni", "nombre_completo", "cargo", "oficina")
        tree_p = ttk.Treeview(tab_pers, columns=cols_p, show="headings", height=8)
        tree_p.heading("item", text="N°")
        tree_p.heading("dni", text="DNI / Cód. Personal")
        tree_p.heading("nombre_completo", text="Nombre y Apellidos")
        tree_p.heading("cargo", text="Cargo")
        tree_p.heading("oficina", text="Oficina")

        tree_p.column("item", width=35, anchor="center")
        tree_p.column("dni", width=120, anchor="center")
        tree_p.column("nombre_completo", width=240, anchor="w")
        tree_p.column("cargo", width=150, anchor="w")
        tree_p.column("oficina", width=180, anchor="w")

        sb_p = ttk.Scrollbar(tab_pers, orient="vertical", command=tree_p.yview)
        tree_p.configure(yscrollcommand=sb_p.set)
        tree_p.pack(side="left", fill="both", expand=True)
        sb_p.pack(side="right", fill="y")

        if personnel_desc:
            for idx, p in enumerate(personnel_desc, 1):
                tree_p.insert(
                    "", "end",
                    values=(
                        idx,
                        p.get("dni") or "-",
                        p.get("nombre_completo") or "-",
                        p.get("cargo") or "-",
                        p.get("oficina") or "-"
                    )
                )
        else:
            tree_p.insert("", "end", values=("—", "Sin personal", "No llegaron cambios en personal en este lote", "—", "—"))

        # Tab 4: Ubicaciones (Locations)
        tab_loc = ttk.Frame(nb, padding=6)
        nb.add(tab_loc, text=f"🏢 Ubicaciones ({len(locations_desc)})")

        cols_l = ("item", "cod_ubi", "local", "area", "oficina", "cod_pers")
        tree_l = ttk.Treeview(tab_loc, columns=cols_l, show="headings", height=8)
        tree_l.heading("item", text="N°")
        tree_l.heading("cod_ubi", text="Cód. Ubicación")
        tree_l.heading("local", text="Local")
        tree_l.heading("area", text="Área")
        tree_l.heading("oficina", text="Oficina")
        tree_l.heading("cod_pers", text="DNI Responsable")

        tree_l.column("item", width=35, anchor="center")
        tree_l.column("cod_ubi", width=100, anchor="center")
        tree_l.column("local", width=170, anchor="w")
        tree_l.column("area", width=170, anchor="w")
        tree_l.column("oficina", width=170, anchor="w")
        tree_l.column("cod_pers", width=110, anchor="center")

        sb_l = ttk.Scrollbar(tab_loc, orient="vertical", command=tree_l.yview)
        tree_l.configure(yscrollcommand=sb_l.set)
        tree_l.pack(side="left", fill="both", expand=True)
        sb_l.pack(side="right", fill="y")

        if locations_desc:
            for idx, l in enumerate(locations_desc, 1):
                tree_l.insert(
                    "", "end",
                    values=(
                        idx,
                        l.get("codigo_ubicacion") or "-",
                        l.get("local") or "-",
                        l.get("area") or "-",
                        l.get("oficina") or "-",
                        l.get("codigo_personal") or "-"
                    )
                )
        else:
            tree_l.insert("", "end", values=("—", "Sin ubicaciones", "No llegaron cambios en ubicaciones en este lote", "—", "—", "—"))

        # Botón inferior para cerrar
        f_bot = tk.Frame(win_res, bg="#f8fafc", padx=12, pady=10)
        f_bot.pack(fill="x", side="bottom")

        btn_cerrar = ttk.Button(f_bot, text="Entendido / Cerrar", command=win_res.destroy)
        btn_cerrar.pack(side="right", padx=4)

    def ejecutar_sync_changes_directo(self):
        """Ejecuta Sync Changes (diferencial) directamente desde el menú Servidor."""
        if getattr(self, '_sync_en_proceso', False):
            mb.showwarning(title="Sincronización en curso", message="Ya existe una sincronización ejecutándose.", parent=self.root)
            return

        self._sync_en_proceso = True

        modal = Toplevel(self.root)
        modal.title("Sincronizando Cambios...")
        modal.geometry("380x130")
        modal.resizable(False, False)
        modal.transient(self.root)
        modal.grab_set()

        lbl_info = tk.Label(
            modal,
            text="⚡ Subiendo cola local pendiente y\nconsultando novedades del servidor...",
            font=("Segoe UI", 10),
            padx=15,
            pady=15
        )
        lbl_info.pack(fill="both", expand=True)

        prog = ttk.Progressbar(modal, mode="indeterminate")
        prog.pack(fill="x", padx=20, pady=(0, 15))
        prog.start(10)

        def _prog_chg(msg):
            try:
                if modal.winfo_exists():
                    self.root.after(0, lambda m=msg: lbl_info.config(text=m))
            except Exception:
                pass

        def _worker():
            try:
                db_conn = sqlite3.connect(self.db_path)
                sync_service = SyncService(db_conn)
                client = self.api_client or ApiManagerAcontarSacClient(timeout=120)
                resultado = sync_service.execute_sync_changes(client, progress_callback=_prog_chg)
                db_conn.close()
            except Exception as e:
                resultado = {"status": "error", "message": str(e)}

            def _finalizar():
                try:
                    prog.stop()
                    modal.destroy()
                except Exception:
                    pass
                self._sync_en_proceso = False

                st = resultado.get("status")
                if st == "success":
                    self._mostrar_resumen_sync_changes(resultado)
                elif st == "deferred":
                    mb.showwarning(
                        title="Sync Changes Diferido",
                        message=f"⚠️ {resultado.get('message')}",
                        parent=self.root
                    )
                else:
                    mb.showerror(
                        title="Error en Sync Changes",
                        message=f"❌ No se pudo completar Sync Changes:\n{resultado.get('message')}",
                        parent=self.root
                    )

            self.root.after(0, _finalizar)

        threading.Thread(target=_worker, daemon=True).start()

    def sincronizar_en_segundo_plano(self, intervalo_minutos=15):
        """Ejecuta sync_changes periódicamente en segundo plano sin bloquear el modo offline."""
        
        def _tarea():
            intervalo_segundos = intervalo_minutos * 60
            # Esperar unos segundos tras abrir la ventana para no competir con la carga inicial local
            time.sleep(8)
            
            while True:
                db_conn = None
                try:
                    from utils.project_manager import ProjectManager
                    db_path = getattr(self.root, "db_path", None) or getattr(self, "db_path", None) or ProjectManager.get_active_db_path()
                    db_conn = sqlite3.connect(db_path, timeout=15.0)
                    try:
                        db_conn.execute("PRAGMA synchronous=NORMAL;")
                        db_conn.execute("PRAGMA busy_timeout=15000;")
                    except Exception:
                        pass

                    sync_service = SyncService(db_conn)
                    base_client = getattr(self, 'api_client', None) or getattr(self.root, 'api_client', None)
                    base_url = getattr(base_client, 'base_url', None) if base_client else ProjectManager.get_active_api_url()
                    api_client = ApiManagerAcontarSacClient(base_url=base_url, timeout=8)

                    if sync_service.is_initial_sync_done():
                        print("⚡ Ejecutando actualización periódica en segundo plano...")
                        res = sync_service.execute_sync_changes(api_client)
                        print(f"✅ Sync periódico completado: {res.get('message')}")
                except Exception as e:
                    print(f"⚠️ Sync periódico omitido (modo offline): {e}")
                finally:
                    if db_conn is not None:
                        try:
                            db_conn.close()
                        except Exception:
                            pass

                time.sleep(intervalo_segundos)

        threading.Thread(target=_tarea, daemon=True).start()
