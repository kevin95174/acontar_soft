import os
import tkinter as tk
from tkinter import ttk, filedialog
from tkinter import messagebox as mb
from db.query import obtener_resultados_mef, obtener_anexo_mef
from reportes.informe_mef import (
    generar_pdf_resumen_11_cuadros_mef,
    generar_excel_resumen_11_cuadros_mef,
    generar_pdf_anexo_mef,
)
from data.exp_excel import exportar_excel
from gui.gui_detalles import Window_detalles
from utils.export_utils import (
    solicitar_ruta_guardado,
    abrir_archivo_generado,
    generar_nombre_estandar,
)
from utils.order_utils import sort_by
from utils.helpers import resource_path
from utils.brand_theme import BRAND_RED_DARK, BRAND_RED_SOFT, BRAND_RED_BORDER


OPCION_TODOS = "(Todos)"

# Esquema de columnas configurables según el tipo de anexo MEF
ESQUEMAS_ANEXO_MEF = {
    "bienes_std": {
        "filtros": ["local", "oficina", "estado", "responsable"],
        "agrupar": [
            ("Sin agrupar (listado corrido)", ""),
            ("Agrupar por Oficina", "oficina"),
            ("Agrupar por Local", "local"),
            ("Agrupar por Área", "area"),
            ("Agrupar por Responsable", "responsable"),
            ("Agrupar por Estado", "estado"),
            ("Agrupar por Situación", "situacion"),
            ("Agrupar por Cuenta Contable", "cuenta_contable"),
            ("Agrupar por Destino OCP", "destino_ocp"),
            ("Agrupar por Estado MEF", "estado_mef"),
        ],
        "cols": [
            {"key": "cod_int",         "label": "Código\nInterno",     "ui": "Cód. Interno",     "peso": 40,  "align": "CENTER", "def": True},
            {"key": "cod_pat",         "label": "Código\nPatrimonial", "ui": "Cód. Patrimonial", "peso": 68,  "align": "CENTER", "def": True},
            {"key": "denominacion",    "label": "Denominación",        "ui": "Denominación",     "peso": 165, "align": "LEFT",   "def": True},
            {"key": "marca",           "label": "Marca",               "ui": "Marca",            "peso": 55,  "align": "LEFT",   "def": True},
            {"key": "modelo",          "label": "Modelo",              "ui": "Modelo",           "peso": 55,  "align": "LEFT",   "def": False},
            {"key": "serie",           "label": "Serie",               "ui": "Serie",            "peso": 58,  "align": "LEFT",   "def": True},
            {"key": "tipo",            "label": "Tipo",                "ui": "Tipo",             "peso": 48,  "align": "LEFT",   "def": False},
            {"key": "color",           "label": "Color",               "ui": "Color",            "peso": 46,  "align": "LEFT",   "def": False},
            {"key": "dimension",       "label": "Dimensión",           "ui": "Dimensión",        "peso": 52,  "align": "LEFT",   "def": False},
            {"key": "estado",          "label": "Estado",              "ui": "Estado",           "peso": 44,  "align": "CENTER", "def": True},
            {"key": "situacion",       "label": "Situación",           "ui": "Situación",        "peso": 44,  "align": "CENTER", "def": True},
            {"key": "local",           "label": "Local",               "ui": "Local",            "peso": 85,  "align": "LEFT",   "def": True},
            {"key": "area",            "label": "Área",                "ui": "Área",             "peso": 85,  "align": "LEFT",   "def": False},
            {"key": "oficina",         "label": "Oficina",             "ui": "Oficina",          "peso": 95,  "align": "LEFT",   "def": True},
            {"key": "responsable",     "label": "Responsable",         "ui": "Responsable",      "peso": 95,  "align": "LEFT",   "def": True},
            {"key": "cuenta_contable", "label": "Cuenta\nContable",    "ui": "Cuenta Contable",  "peso": 58,  "align": "CENTER", "def": False},
            {"key": "val_adq",         "label": "Valor\nAdq. (S/)",    "ui": "Valor Adq.",       "peso": 60,  "align": "RIGHT",  "def": False},
            {"key": "destino_ocp",     "label": "Destino OCP",         "ui": "Destino OCP",      "peso": 95,  "align": "LEFT",   "def": False},
            {"key": "obs",             "label": "Observación",         "ui": "Observación",      "peso": 80,  "align": "LEFT",   "def": False},
        ],
    },
    "actos": {
        "filtros": ["afectante", "estado", "oficina"],
        "agrupar": [
            ("Sin agrupar (listado corrido)", ""),
            ("Agrupar por Tipo de Acto", "tipo_acto"),
            ("Agrupar por Afectante / Beneficiario", "afectante"),
            ("Agrupar por Estado", "estado"),
            ("Agrupar por Oficina", "oficina"),
        ],
        "cols": [
            {"key": "cod_pat",      "label": "Código\nPatrimonial",    "ui": "Cód. Patrimonial", "peso": 70,  "align": "CENTER", "def": True},
            {"key": "denominacion", "label": "Denominación",           "ui": "Denominación",     "peso": 170, "align": "LEFT",   "def": True},
            {"key": "estado",       "label": "Estado",                 "ui": "Estado",           "peso": 44,  "align": "CENTER", "def": True},
            {"key": "marca",        "label": "Marca",                  "ui": "Marca",            "peso": 55,  "align": "LEFT",   "def": True},
            {"key": "modelo",       "label": "Modelo",                 "ui": "Modelo",           "peso": 55,  "align": "LEFT",   "def": True},
            {"key": "serie",        "label": "Serie",                  "ui": "Serie",            "peso": 58,  "align": "LEFT",   "def": True},
            {"key": "local",        "label": "Local",                  "ui": "Local",            "peso": 85,  "align": "LEFT",   "def": True},
            {"key": "oficina",      "label": "Oficina",                "ui": "Oficina",          "peso": 90,  "align": "LEFT",   "def": True},
            {"key": "afectante",    "label": "Afectante /\nBenef.",    "ui": "Afectante / Benef.", "peso": 135, "align": "LEFT", "def": True},
            {"key": "tipo_acto",    "label": "Tipo de Acto",           "ui": "Tipo de Acto",     "peso": 110, "align": "LEFT",   "def": True},
            {"key": "obs",          "label": "Observación",            "ui": "Observación",      "peso": 80,  "align": "LEFT",   "def": False},
        ],
    },
    "baja": {
        "filtros": ["condicion_baja", "estado", "resolucion"],
        "agrupar": [
            ("Sin agrupar (listado corrido)", ""),
            ("Agrupar por Condición", "condicion_baja"),
            ("Agrupar por Resolución", "resolucion"),
            ("Agrupar por Estado", "estado"),
        ],
        "cols": [
            {"key": "cod_int",        "label": "Código\nInterno",     "ui": "Cód. Interno",     "peso": 40,  "align": "CENTER", "def": True},
            {"key": "cod_pat",        "label": "Código\nPatrimonial", "ui": "Cód. Patrimonial", "peso": 68,  "align": "CENTER", "def": True},
            {"key": "denominacion",   "label": "Denominación",        "ui": "Denominación",     "peso": 175, "align": "LEFT",   "def": True},
            {"key": "resolucion",     "label": "Resolución\nde Baja", "ui": "Resolución",       "peso": 95,  "align": "CENTER", "def": True},
            {"key": "condicion_baja", "label": "Condición",           "ui": "Condición",        "peso": 70,  "align": "CENTER", "def": True},
            {"key": "estado",         "label": "Estado",              "ui": "Estado",           "peso": 44,  "align": "CENTER", "def": True},
            {"key": "marca",          "label": "Marca",               "ui": "Marca",            "peso": 55,  "align": "LEFT",   "def": True},
            {"key": "modelo",         "label": "Modelo",              "ui": "Modelo",           "peso": 55,  "align": "LEFT",   "def": False},
            {"key": "serie",          "label": "Serie",               "ui": "Serie",            "peso": 58,  "align": "LEFT",   "def": True},
            {"key": "obs",            "label": "Observación",         "ui": "Observación",      "peso": 85,  "align": "LEFT",   "def": True},
        ],
    },
    "errores": {
        "filtros": ["tipo_error", "estado", "ubicacion"],
        "agrupar": [
            ("Sin agrupar (listado corrido)", ""),
            ("Agrupar por Tipo de Error", "tipo_error"),
            ("Agrupar por Ubicación", "ubicacion"),
            ("Agrupar por Estado", "estado"),
        ],
        "cols": [
            {"key": "cod_int",        "label": "Código\nInterno",         "ui": "Cód. Interno",       "peso": 40,  "align": "CENTER", "def": True},
            {"key": "cod_pat",        "label": "Código\nPatrimonial",     "ui": "Cód. Patrimonial",   "peso": 68,  "align": "CENTER", "def": True},
            {"key": "den_registrada", "label": "Denominación\nOriginal",  "ui": "Denom. Registrada",  "peso": 175, "align": "LEFT",   "def": True},
            {"key": "den_corregida",  "label": "Denominación\nCorregida", "ui": "Denom. Corregida",   "peso": 175, "align": "LEFT",   "def": True},
            {"key": "estado",         "label": "Estado",                  "ui": "Estado",             "peso": 44,  "align": "CENTER", "def": True},
            {"key": "ubicacion",      "label": "Ubicación",               "ui": "Ubicación",          "peso": 150, "align": "LEFT",   "def": True},
            {"key": "tipo_error",     "label": "Tipo de Error",           "ui": "Tipo de Error",      "peso": 95,  "align": "LEFT",   "def": True},
        ],
    },
    "depreciados": {
        "filtros": ["cuenta_contable", "estado"],
        "agrupar": [
            ("Sin agrupar (listado corrido)", ""),
            ("Agrupar por Cuenta Contable", "cuenta_contable"),
            ("Agrupar por Estado", "estado"),
        ],
        "cols": [
            {"key": "cod_int",         "label": "Código\nInterno",       "ui": "Cód. Interno",     "peso": 40,  "align": "CENTER", "def": True},
            {"key": "cod_pat",         "label": "Código\nPatrimonial",   "ui": "Cód. Patrimonial", "peso": 68,  "align": "CENTER", "def": True},
            {"key": "denominacion",    "label": "Denominación",          "ui": "Denominación",     "peso": 195, "align": "LEFT",   "def": True},
            {"key": "cuenta_contable", "label": "Cuenta\nContable",      "ui": "Cuenta Contable",  "peso": 66,  "align": "CENTER", "def": True},
            {"key": "fech_adq",        "label": "Fecha\nAdq.",           "ui": "Fecha Adq.",       "peso": 60,  "align": "CENTER", "def": True},
            {"key": "val_adq",         "label": "Valor\nAdq. (S/)",      "ui": "Valor Adq.",       "peso": 66,  "align": "RIGHT",  "def": True},
            {"key": "dep_acum",        "label": "Deprec.\nAcum. (S/)",   "ui": "Deprec. Acum.",    "peso": 68,  "align": "RIGHT",  "def": True},
            {"key": "valor_neto",      "label": "Valor\nNeto (S/)",      "ui": "Valor Neto",       "peso": 64,  "align": "RIGHT",  "def": True},
            {"key": "estado",          "label": "Estado",                "ui": "Estado",           "peso": 44,  "align": "CENTER", "def": True},
        ],
    },
}


class Window_informe_mef(tk.Toplevel):
    """
    Dashboard simple y visual del Resumen Consolidado del Inventario Patrimonial
    (11 Cuadros Oficiales MEF — Directiva N° 0006-2021-EF/54.01).
    Muestra los 11 cuadros en tarjetas limpias de un vistazo, permite abrir el reporte
    detallado de cada cuadro en `Window_reporte` y exportar a Excel (para Word), PDF o Paquete.
    """

    def __init__(self, root=None):
        super().__init__(root)
        self.root = root
        self.resultados = {"cuadros": []}

        self.title("Resumen Consolidado MEF — 11 Cuadros (Directiva 0006-2021)")
        self.configure(bg="#f8fafc")
        self.resizable(True, True)

        self._cargar_favicon()
        self._centrar_ventana(1180, 740)
        self.minsize(920, 560)
        self._construir_ui()
        self.recargar_resultados()
        self.lift()
        self.focus_set()

    def _cargar_favicon(self):
        try:
            self.iconbitmap(resource_path("img/favicon.ico"))
        except Exception:
            pass

    def _centrar_ventana(self, w, h):
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        tw = min(w, max(920, sw - 40))
        th = min(h, max(560, sh - 70))
        x = max(0, (sw - tw) // 2)
        y = max(0, (sh - th) // 2)
        self.geometry(f"{tw}x{th}+{x}+{y}")

    def _construir_ui(self):
        cont = tk.Frame(self, bg="#f8fafc")
        cont.pack(fill="both", expand=True, padx=14, pady=10)

        # 1. Cabecera limpia
        header = tk.Frame(cont, bg="#ffffff", bd=1, relief="solid", padx=14, pady=10)
        header.pack(fill="x", pady=(0, 8))

        header_txt = tk.Frame(header, bg="#ffffff")
        header_txt.pack(side="left", fill="x", expand=True)

        tk.Label(
            header_txt,
            text="Resumen Consolidado del Inventario — 11 Cuadros MEF",
            font=("Segoe UI", 12, "bold"),
            bg="#ffffff",
            fg="#0f172a",
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            header_txt,
            text="Directiva N° 0006-2021-EF/54.01 — Vista rápida de los 11 cuadros oficiales. Exporte directo a Excel (para pegar en Word) o PDF, o abra el detalle de cada cuadro.",
            font=("Segoe UI", 8),
            bg="#ffffff",
            fg="#64748b",
            anchor="w",
        ).pack(fill="x", pady=(2, 0))

        tk.Label(
            header,
            text="11 Cuadros MEF",
            font=("Segoe UI", 8, "bold"),
            bg=BRAND_RED_SOFT,
            fg=BRAND_RED_DARK,
            padx=9,
            pady=4,
            highlightbackground=BRAND_RED_BORDER,
            highlightthickness=1,
            bd=0,
        ).pack(side="right", padx=(8, 0))

        # 2. Barra de 4 KPIs globales
        self.kpi_bar = tk.Frame(cont, bg="#f8fafc")
        self.kpi_bar.pack(fill="x", pady=(0, 8))
        for i in range(4):
            self.kpi_bar.columnconfigure(i, weight=1)

        self._kpi_vals = {}
        kpi_defs = [
            ("padron",   "Total Padrón",     "#0f172a"),
            ("ubicados", "Bienes Ubicados",  "#1d4ed8"),
            ("faltantes","Bienes Faltantes", "#b91c1c"),
            ("ocp_sob",  "Custodia OCP / Sobrantes", "#475569"),
        ]
        for idx, (key, titulo, color) in enumerate(kpi_defs):
            card = tk.Frame(self.kpi_bar, bg="#ffffff", bd=1, relief="solid", padx=12, pady=8)
            card.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 6, 0))
            tk.Label(card, text=titulo, font=("Segoe UI", 8), bg="#ffffff", fg="#64748b", anchor="w").pack(fill="x")
            lbl_v = tk.Label(card, text="0", font=("Segoe UI", 13, "bold"), bg="#ffffff", fg=color, anchor="w")
            lbl_v.pack(fill="x", pady=(2, 0))
            self._kpi_vals[key] = lbl_v

        # 3. Barra inferior fija (empaquetada primero con side='bottom')
        footer = tk.Frame(cont, bg="#f8fafc")
        footer.pack(side="bottom", fill="x", pady=(8, 0))

        ttk.Button(footer, text="Actualizar", command=self.recargar_resultados).pack(side="left")

        ttk.Button(
            footer,
            text="Paquete Completo (Carpeta)",
            command=self.exportar_paquete_completo,
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            footer,
            text="Exportar PDF (Color)",
            command=lambda: self.exportar_resumen_11_cuadros(modo_color="color"),
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            footer,
            text="Exportar PDF (B/N)",
            command=lambda: self.exportar_resumen_11_cuadros(modo_color="bn"),
        ).pack(side="right", padx=(6, 0))

        ttk.Button(
            footer,
            text="Exportar Excel (para Word)",
            style="Primary.TButton",
            command=self.exportar_resumen_11_cuadros_excel,
        ).pack(side="right", padx=(6, 0))

        # 4. Cuadrícula desplazable de tarjetas para los 11 cuadros MEF
        wrap = tk.Frame(cont, bg="#f8fafc")
        wrap.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(wrap, bg="#f8fafc", highlightthickness=0, bd=0)
        sb_v = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb_v.set)

        sb_v.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.grid_frame = tk.Frame(self.canvas, bg="#f8fafc")
        self._canvas_win = self.canvas.create_window((0, 0), window=self.grid_frame, anchor="nw")

        self.grid_frame.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._canvas_win, width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.bind("<Destroy>", self._on_destroy)

    def _on_mousewheel(self, event):
        try:
            if self.winfo_exists() and self.focus_get() and self.focus_get().winfo_toplevel() is self:
                self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass

    def _on_destroy(self, event):
        if event.widget is self:
            try:
                self.canvas.unbind_all("<MouseWheel>")
            except Exception:
                pass

    # -------------------------------------------------------------------------
    # CARGA Y RENDER DE TARJETAS DEL DASHBOARD
    # -------------------------------------------------------------------------
    def recargar_resultados(self):
        self.resultados = obtener_resultados_mef()
        cuadros = self.resultados.get("cuadros", [])
        por_num = {c["num"]: c for c in cuadros}

        ubic = int((por_num.get(1) or {}).get("total", 0))
        falt = int((por_num.get(4) or {}).get("total", 0))
        padron = ubic + falt
        pct_u = (ubic * 100.0 / padron) if padron > 0 else 0.0
        sob = int((por_num.get(5) or {}).get("total", 0))
        ocp = int((por_num.get(11) or {}).get("total", 0))

        self._kpi_vals["padron"].config(text=f"{padron:,}")
        self._kpi_vals["ubicados"].config(text=f"{ubic:,}  ({pct_u:.1f}%)")
        self._kpi_vals["faltantes"].config(text=f"{falt:,}")
        self._kpi_vals["ocp_sob"].config(text=f"{ocp:,} OCP  /  {sob:,} Sob.")

        for w in self.grid_frame.winfo_children():
            w.destroy()

        cols_grid = 3
        for c_i in range(cols_grid):
            self.grid_frame.columnconfigure(c_i, weight=1, uniform="mef_card")

        for idx, cuadro in enumerate(cuadros):
            r_i = idx // cols_grid
            c_i = idx % cols_grid
            self._crear_tarjeta_cuadro(cuadro, r_i, c_i)

    def _crear_tarjeta_cuadro(self, cuadro: dict, row: int, col: int):
        num = cuadro["num"]
        total = int(cuadro.get("total", 0))
        titulo = cuadro.get("titulo", "")
        filas = cuadro.get("filas", [])

        card = tk.Frame(self.grid_frame, bg="#ffffff", bd=1, relief="solid", padx=10, pady=8)
        card.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)

        # Encabezado de tarjeta: número + título + badge total
        top = tk.Frame(card, bg="#ffffff")
        top.pack(fill="x", pady=(0, 6))

        tk.Label(
            top,
            text=f"{num}. {titulo}",
            font=("Segoe UI", 9, "bold"),
            bg="#ffffff",
            fg="#0f172a",
            anchor="w",
            justify="left",
            wraplength=255,
        ).pack(side="left", fill="x", expand=True)

        badge_bg = "#eff6ff" if total > 0 else "#f1f5f9"
        badge_fg = "#1d4ed8" if total > 0 else "#64748b"
        tk.Label(
            top,
            text=f"{total:,}",
            font=("Segoe UI", 9, "bold"),
            bg=badge_bg,
            fg=badge_fg,
            padx=8,
            pady=2,
            bd=1,
            relief="solid",
        ).pack(side="right", anchor="n", padx=(6, 0))

        ttk.Separator(card, orient="horizontal").pack(fill="x", pady=(0, 5))

        # Filas resumidas exactas del cuadro MEF
        body = tk.Frame(card, bg="#ffffff")
        body.pack(fill="both", expand=True)

        for fila in filas:
            etq = str(fila[0])
            es_tot = etq.strip().lower() == "total"
            # Para cuadros de 4 columnas (1 y 8) mostrar el desglose compacto
            if len(fila) == 4:
                val_txt = f"{fila[1]:,} / {fila[2]:,}  (Tot: {fila[3]:,})"
            else:
                v = fila[-1]
                val_txt = f"{v:,}" if isinstance(v, int) else str(v)

            f_row = tk.Frame(body, bg="#f8fafc" if es_tot else "#ffffff")
            f_row.pack(fill="x", pady=1)
            tk.Label(
                f_row,
                text=etq,
                font=("Segoe UI", 8, "bold" if es_tot else "normal"),
                bg="#f8fafc" if es_tot else "#ffffff",
                fg="#0f172a" if es_tot else "#334155",
                anchor="w",
            ).pack(side="left")
            tk.Label(
                f_row,
                text=val_txt,
                font=("Segoe UI", 8, "bold" if es_tot else "normal"),
                bg="#f8fafc" if es_tot else "#ffffff",
                fg="#0f172a" if es_tot else "#1e293b",
                anchor="e",
            ).pack(side="right")

        # Pie de tarjeta: acceso directo al reporte detallado
        pie = tk.Frame(card, bg="#ffffff")
        pie.pack(fill="x", pady=(6, 0))
        ttk.Button(
            pie,
            text="Ver detalle",
            command=lambda n=num: self._abrir_reporte_detalle(n),
        ).pack(side="right")

    def _abrir_reporte_detalle(self, num: int):
        from gui.gui_reporte import Window_reporte
        Window_reporte(root=self.root, valor=100 + int(num))

    # -------------------------------------------------------------------------
    # EXPORTACIONES (EXCEL PARA WORD / PDF / PAQUETE COMPLETO)
    # -------------------------------------------------------------------------
    def exportar_resumen_11_cuadros_excel(self):
        sugerido = generar_nombre_estandar("RESUMEN_RESULTADOS_MEF_11_CUADROS", extension="xlsx")
        file_path = solicitar_ruta_guardado(
            tipo="xlsx",
            nombre_sugerido=sugerido,
            carpeta_defecto="exportar/informe_mef",
            parent=self,
            titulo="Guardar Resumen de 11 Cuadros MEF en Excel (para Word)",
        )
        if not file_path:
            return
        try:
            xlsx_gen = generar_excel_resumen_11_cuadros_mef(self.resultados, file_path)
            abrir_archivo_generado(
                xlsx_gen or file_path,
                parent=self,
                mensaje_exito="Resumen de los 11 Cuadros MEF exportado a Excel (listo para copiar y pegar en Word).",
            )
        except Exception as e:
            mb.showerror("Error al generar Excel", f"No se pudo generar el Excel:\n{e}", parent=self)

    def exportar_resumen_11_cuadros(self, modo_color: str = "bn"):
        sufijo = "_COLOR" if modo_color == "color" else "_BN"
        etiq = "Color Corporativo" if modo_color == "color" else "Blanco y Negro"
        sugerido = generar_nombre_estandar(f"RESUMEN_RESULTADOS_MEF_11_CUADROS{sufijo}", extension="pdf")
        file_path = solicitar_ruta_guardado(
            tipo="pdf",
            nombre_sugerido=sugerido,
            carpeta_defecto="report_actas/informe_mef",
            parent=self,
            titulo=f"Guardar Resumen de 11 Cuadros MEF (PDF {etiq})",
        )
        if not file_path:
            return
        try:
            pdf_gen = generar_pdf_resumen_11_cuadros_mef(self.resultados, file_path, modo_color=modo_color)
            abrir_archivo_generado(
                pdf_gen or file_path,
                parent=self,
                mensaje_exito=f"Informe Resumen de los 11 Cuadros MEF ({etiq}) generado con éxito.",
            )
        except Exception as e:
            mb.showerror("Error al generar PDF", f"No se pudo generar el PDF:\n{e}", parent=self)

    def exportar_paquete_completo(self):
        carpeta = filedialog.askdirectory(
            title="Seleccionar carpeta para guardar el Paquete MEF (Excel + PDF Resumen + Anexos)",
            parent=self,
        )
        if not carpeta:
            return
        try:
            generados = []
            p_xlsx = generar_excel_resumen_11_cuadros_mef(
                self.resultados,
                os.path.join(carpeta, "00_RESUMEN_RESULTADOS_MEF_11_CUADROS.xlsx"),
            )
            generados.append(os.path.basename(p_xlsx))

            p_res = generar_pdf_resumen_11_cuadros_mef(
                self.resultados,
                os.path.join(carpeta, "00_RESUMEN_RESULTADOS_MEF_11_CUADROS.pdf"),
            )
            generados.append(os.path.basename(p_res))

            for c in self.resultados.get("cuadros", []):
                if c["total"] > 0:
                    anx = obtener_anexo_mef(c["num"])
                    p_anx = generar_pdf_anexo_mef(
                        anx,
                        os.path.join(carpeta, f"Anexo_{c['num']:02d}_MEF.pdf"),
                    )
                    generados.append(os.path.basename(p_anx))

            mb.showinfo(
                "Paquete MEF Generado",
                f"Se generaron {len(generados)} archivos en:\n{carpeta}\n\n"
                + "\n".join(f"- {g}" for g in generados),
                parent=self,
            )
            try:
                os.startfile(carpeta)
            except Exception:
                pass
        except Exception as e:
            mb.showerror("Error al generar Paquete MEF", f"Ocurrió un error:\n{e}", parent=self)
