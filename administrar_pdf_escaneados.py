#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Administrador Integral de PDFs Escaneados (Tkinter — 100% Offline)
==================================================================
Interfaz gráfica de 4 pestañas construida sobre `pdf_scanner_engine.py`:
1. Organizador Visual de Páginas: miniaturas, vista previa, unir, dividir
   (cortes, rangos, cada N), rotar, auto-rotar por OCR, detectar/quitar blancas.
2. Limpieza, Enderezado y Compresión por Lotes: deskew, bordes negros, blanqueo
   de fondo, B/N adaptativo/Otsu, DPI/JPEG, A4, con comparador Antes/Después.
3. OCR Buscable, Separación por QR/Barras/OCR y Buscador en Carpeta.
4. Ordenador en Carpetas y Subcarpetas + Depurador de Duplicados con plan
   previsualizable, reporte CSV y opción Deshacer (Undo).
"""

import io
import os
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox as mb, simpledialog, ttk
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageTk

from utils.brand_theme import (
    BRAND_RED,
    BRAND_RED_BORDER,
    BRAND_RED_DARK,
    BRAND_RED_SELECT,
    BRAND_RED_SOFT,
    BRAND_SLATE_BTN,
    agregar_acento_izquierdo,
    aplicar_acento_ventana,
    aplicar_estilos_opcion4,
    instalar_acento_global_toplevel,
)
from pdf_scanner_engine import (
    CLEAN_COLOR_MODES,
    DEFAULT_CATEGORY_RULES,
    HAS_PYZBAR,
    HAS_WINRT_OCR,
    IMAGE_EXTENSIONS,
    ORGANIZE_MODES,
    ORIENTATION_MODES,
    REGEX_PRESETS,
    RENAME_PRESETS,
    SMART_TEMPLATE_TOKENS,
    TITLE_ZONE_PRESETS,
    CleanOptions,
    DocumentProfile,
    FolderDiagnosis,
    OrganizePlanItem,
    PageSpec,
    SmartSplitPlan,
    TitleAnalysisConfig,
    build_organized_filename,
    build_pdf_from_page_specs,
    build_per_document_name_proposals,
    build_plan_from_profiles,
    clean_and_compress_single_pdf,
    clean_scanned_pil,
    clear_ocr_cache,
    compute_orientation_delta,
    detect_best_orientation_ocr,
    diagnose_and_propose_order,
    execute_folder_organization,
    execute_smart_split_plan,
    export_plan_csv,
    extract_smart_document_title,
    extract_text_from_pdf_roi,
    extract_title_from_pdf_page,
    format_category_rules_text,
    format_size,
    get_ocr_cache_count,
    is_blank_page,
    list_pdfs_in_folder,
    load_page_from_image,
    load_pages_from_pdf,
    load_saved_category_rules,
    load_title_zone_profiles,
    make_pdf_first_page_thumb,
    make_pdf_searchable,
    orient_pdf_lossless,
    parse_category_rules_text,
    parse_page_ranges,
    plan_folder_organization,
    plan_smart_split,
    rebuild_organization_plan_filenames,
    render_page_spec_pil,
    render_pdf_page_zoomed,
    render_smart_template,
    sanitize_path_segment,
    save_category_rules,
    save_title_zone_profiles,
    search_text_in_pdf_folder,
    split_and_rename_smart,
    split_page_specs_by_groups,
    undo_last_organization,
    unique_dest_path,
)


UNDO_LOG_FILE = str(Path(__file__).resolve().parent / ".ultimo_ordenamiento_pdf_undo.json")


class ScannedPDFManagerApp(tk.Tk):
    """Ventana principal del Administrador de PDFs Escaneados."""

    def __init__(self):
        super().__init__()
        self.title("Administrador Integral de PDFs Escaneados — AcontarSoft")
        self.geometry("1260x800")
        self.minsize(1060, 680)
        self.configure(bg="#f8fafc")

        # Icono corporativo AcontarSoft
        icon_path = Path(__file__).resolve().parent / "img" / "favicon.ico"
        if icon_path.is_file():
            try:
                self.iconbitmap(str(icon_path))
            except Exception:
                pass

        # Tema nativo Windows (sin clam) + Identidad Visual Corporativa AcontarSoft (#E30613)
        try:
            style = ttk.Style(self)
            aplicar_estilos_opcion4(self)
            style.configure("TNotebook.Tab", padding=(12, 5), font=("Segoe UI", 9, "bold"), foreground="#475569")
            style.map("TNotebook.Tab", foreground=[("selected", BRAND_RED_DARK), ("active", "#0f172a")])
            style.configure("Header.TLabel", font=("Segoe UI", 10, "bold"), foreground="#0f172a")
            style.configure("Muted.TLabel", font=("Segoe UI", 8), foreground="#64748b")
            style.configure(
                "Treeview",
                background="#ffffff",
                fieldbackground="#ffffff",
                foreground="#0f172a",
                font=("Segoe UI", 9),
                rowheight=24,
            )
            style.configure(
                "Treeview.Heading",
                background="#f1f5f9",
                foreground="#334155",
                font=("Segoe UI", 8, "bold"),
            )
            style.map(
                "Treeview",
                background=[("selected", BRAND_RED_SELECT)],
                foreground=[("selected", "#0f172a")],
            )
            aplicar_acento_ventana(self, altura=2)
            instalar_acento_global_toplevel(altura=2)
        except Exception:
            pass

        # Estado de tareas en segundo plano
        self._cancel_event = threading.Event()
        self._busy = False

        # Estado Pestaña 1 (Organizador Visual)
        self.pages: List[PageSpec] = []
        self.selected_indices: set = set()
        self.active_page_idx: Optional[int] = None
        self._thumb_photos: List[ImageTk.PhotoImage] = []
        self._preview_photo: Optional[ImageTk.PhotoImage] = None

        # Estado Pestaña 2 (Limpieza, Orientación y Compresión)
        self.clean_files: List[str] = []
        self.clean_file_roots: Dict[str, str] = {}  # pdf_path -> carpeta raíz para conservar subcarpetas
        self._before_photo: Optional[ImageTk.PhotoImage] = None
        self._after_photo: Optional[ImageTk.PhotoImage] = None

        # Estado Pestaña 3 (OCR / Separador / Buscador)
        self.ocr_batch_files: List[str] = []
        self.smart_split_plan: Optional[SmartSplitPlan] = None
        self._sp_preview_photo: Optional[ImageTk.PhotoImage] = None

        # Estado Pestaña 4 (Ordenar en Carpetas / Subcarpetas)
        self.org_plan: List[OrganizePlanItem] = []

        # Estado Pestaña 5 (Diagnóstico Inteligente, Propuestas y Renombrado por Plantilla)
        self.diag_result: Optional[FolderDiagnosis] = None
        self.diag_plan: List[OrganizePlanItem] = []
        self._diag_last_focused_entry: Optional[ttk.Entry] = None
        self._diag_preview_photo: Optional[ImageTk.PhotoImage] = None

        # Estado Pestaña 6 (Exclusiva Renombrar + Visor con Zoom)
        self.rn_items: List[dict] = []  # {"path", "profile", "bien", "proposed_name", "locked", "status"}
        self.rn_selected_idx: Optional[int] = None
        self.rn_page_idx: int = 0
        self.rn_total_pages: int = 0
        self.rn_zoom_pct: float = 100.0
        self.rn_view_rot: int = 0
        self._rn_viewer_photo: Optional[ImageTk.PhotoImage] = None
        self._rn_zoom_job = None
        self._rn_updating_fields = False

        self._build_layout()

    # =========================================================================
    # HELPER DE TABLAS CON SCROLL VERTICAL Y HORIZONTAL
    # =========================================================================
    def _create_scrolled_treeview(
        self,
        parent,
        columns,
        col_specs,
        height: int = 10,
        selectmode: str = "extended",
        pack_kw: Optional[dict] = None,
    ) -> ttk.Treeview:
        """Crea un `ttk.Treeview` envuelto con barras de desplazamiento vertical y horizontal."""
        box = tk.Frame(parent, bg="#ffffff", bd=1, relief="solid")
        kw = {"fill": "both", "expand": True}
        if pack_kw:
            kw.update(pack_kw)
        box.pack(**kw)
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)

        tv = ttk.Treeview(box, columns=columns, show="headings", height=height, selectmode=selectmode)
        for spec in col_specs:
            cid, txt, w = spec[0], spec[1], spec[2]
            anc = spec[3] if len(spec) >= 4 else "w"
            tv.heading(cid, text=txt)
            tv.column(cid, width=w, minwidth=min(w, 45), anchor=anc, stretch=(w >= 140))

        sy = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        sx = ttk.Scrollbar(box, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)

        tv.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        return tv

    # =========================================================================
    # ESTRUCTURA GENERAL Y BARRA DE PROGRESO / CANCELACIÓN
    # =========================================================================
    def _build_layout(self):
        # Encabezado superior corporativo limpio (estilo AcontarSoft Opción 4)
        hdr = tk.Frame(self, bg="#ffffff", highlightthickness=1, highlightbackground="#e2e8f0")
        hdr.pack(fill="x", padx=8, pady=(8, 4))

        hdr_in = tk.Frame(hdr, bg="#ffffff")
        hdr_in.pack(fill="x", padx=10, pady=7)
        agregar_acento_izquierdo(hdr_in, ancho=3, padx=(0, 10), pady=1)

        title_box = tk.Frame(hdr_in, bg="#ffffff")
        title_box.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_box,
            text="📚 Administrador Integral de PDFs Escaneados",
            bg="#ffffff",
            fg="#0f172a",
            font=("Segoe UI", 11, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="AcontarSoft · Organizador Visual, Orientación/Limpieza, OCR Zonal, División y Renombrado Inteligente (100% Offline)",
            bg="#ffffff",
            fg="#64748b",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(anchor="w")

        # Píldoras corporativas de estado de motores
        badge_box = tk.Frame(hdr_in, bg="#ffffff")
        badge_box.pack(side="right")

        qr_ok = HAS_PYZBAR
        tk.Label(
            badge_box,
            text="✅ QR/Barras activo" if qr_ok else "⚠️ pyzbar no disponible",
            bg="#f0fdf4" if qr_ok else BRAND_RED_SOFT,
            fg="#15803d" if qr_ok else BRAND_RED_DARK,
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=3,
            highlightthickness=1,
            highlightbackground="#bbf7d0" if qr_ok else BRAND_RED_BORDER,
        ).pack(side="right", padx=(4, 0))

        ocr_ok = HAS_WINRT_OCR
        tk.Label(
            badge_box,
            text="✅ Windows OCR activo" if ocr_ok else "⚠️ Windows OCR no disponible",
            bg=BRAND_RED_SOFT if ocr_ok else "#fffbeb",
            fg=BRAND_RED_DARK if ocr_ok else "#b45309",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=3,
            highlightthickness=1,
            highlightbackground=BRAND_RED_BORDER if ocr_ok else "#fde68a",
        ).pack(side="right", padx=4)

        # Notebook con las 6 pestañas
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=(2, 4))

        self.tab_visual = ttk.Frame(self.nb, padding=6)
        self.tab_clean = ttk.Frame(self.nb, padding=6)
        self.tab_ocr = ttk.Frame(self.nb, padding=6)
        self.tab_org = ttk.Frame(self.nb, padding=6)
        self.tab_diag = ttk.Frame(self.nb, padding=6)
        self.tab_rename = ttk.Frame(self.nb, padding=6)

        self.nb.add(self.tab_visual, text="📄 1. Organizador Visual")
        self.nb.add(self.tab_clean, text="✨ 2. Orientación y Limpieza")
        self.nb.add(self.tab_ocr, text="🔍 3. OCR, Separar y Buscar")
        self.nb.add(self.tab_org, text="📁 4. Ordenar por Reglas")
        self.nb.add(self.tab_diag, text="🧠 5. Diagnóstico y Orden")
        self.nb.add(self.tab_rename, text="✏️ 6. Renombrar (Visor Zoom)")

        self._build_tab_visual()
        self._build_tab_clean()
        self._build_tab_ocr()
        self._build_tab_organize()
        self._build_tab_diagnosis()
        self._build_tab_rename()

        # Barra inferior corporativa de estado y progreso
        foot = tk.Frame(self, bg="#ffffff", highlightthickness=1, highlightbackground="#e2e8f0")
        foot.pack(fill="x", side="bottom", padx=8, pady=(0, 6))

        self.var_status = tk.StringVar(value="Listo. Selecciona una pestaña para empezar.")
        tk.Label(foot, textvariable=self.var_status, bg="#ffffff", fg="#334155", font=("Segoe UI", 9), anchor="w").pack(side="left", padx=10, pady=5)

        self.btn_cancel = ttk.Button(foot, text="⏹ Cancelar", command=self._request_cancel, state="disabled")
        self.btn_cancel.pack(side="right", padx=6, pady=4)

        self.progress = ttk.Progressbar(foot, mode="determinate", length=240)
        self.progress.pack(side="right", padx=6, pady=5)

    def _run_background(self, task_fn, on_done):
        if self._busy:
            mb.showwarning("Tarea en curso", "Espera a que termine la operación actual o cancélala primero.", parent=self)
            return
        self._busy = True
        self._cancel_event.clear()
        self.btn_cancel.configure(state="normal")
        self.progress.configure(value=0, maximum=100)

        def progress_cb(cur: int, total: int, msg: str):
            pct = int(round((cur / max(total, 1)) * 100)) if total > 0 else 0
            self.after(0, lambda p=pct, m=msg: self._update_progress_ui(p, m))

        def worker():
            res = None
            err = None
            try:
                res = task_fn(progress_cb, self._cancel_event)
            except Exception as exc:
                err = exc
            self.after(0, lambda: self._finish_background(res, err, on_done))

        threading.Thread(target=worker, daemon=True).start()

    def _update_progress_ui(self, pct: int, msg: str):
        self.progress.configure(value=max(0, min(100, pct)))
        self.var_status.set(msg)

    def _finish_background(self, res, err, on_done):
        self._busy = False
        self.btn_cancel.configure(state="disabled")
        if err is not None:
            self.var_status.set(f"Error: {err}")
            mb.showerror("Error", str(err), parent=self)
        else:
            if self._cancel_event.is_set():
                self.var_status.set("Operación cancelada por el usuario.")
            else:
                self.progress.configure(value=100)
            try:
                on_done(res)
            except Exception as e2:
                mb.showerror("Error", str(e2), parent=self)

    def _request_cancel(self):
        if self._busy:
            self._cancel_event.set()
            self.var_status.set("Cancelando operación...")

    # =========================================================================
    # PESTAÑA 1: ORGANIZADOR VISUAL DE PÁGINAS
    # =========================================================================
    def _build_tab_visual(self):
        # Barra de herramientas fila 1
        tb1 = ttk.Frame(self.tab_visual)
        tb1.pack(fill="x", pady=(0, 4))

        ttk.Button(tb1, text="➕ Agregar PDF(s)", command=self._v_add_pdfs).pack(side="left", padx=2)
        ttk.Button(tb1, text="🖼️ Agregar Imágenes", command=self._v_add_images).pack(side="left", padx=2)
        ttk.Button(tb1, text="🧹 Vaciar", command=self._v_clear).pack(side="left", padx=(2, 8))

        ttk.Separator(tb1, orient="vertical").pack(side="left", fill="y", padx=4, pady=2)
        ttk.Button(tb1, text="↺ -90°", width=7, command=lambda: self._v_rotate_sel(-90)).pack(side="left", padx=2)
        ttk.Button(tb1, text="↻ +90°", width=7, command=lambda: self._v_rotate_sel(90)).pack(side="left", padx=2)
        ttk.Button(tb1, text="🔄 Auto-Rotar (OCR)", command=self._v_auto_rotate_ocr).pack(side="left", padx=2)

        ttk.Separator(tb1, orient="vertical").pack(side="left", fill="y", padx=4, pady=2)
        ttk.Button(tb1, text="⬆ Subir", width=8, command=lambda: self._v_move_sel(-1)).pack(side="left", padx=2)
        ttk.Button(tb1, text="⬇ Bajar", width=8, command=lambda: self._v_move_sel(1)).pack(side="left", padx=2)
        ttk.Button(tb1, text="✂️ Marcar Corte Aquí", command=self._v_toggle_split).pack(side="left", padx=2)

        ttk.Separator(tb1, orient="vertical").pack(side="left", fill="y", padx=4, pady=2)
        ttk.Button(tb1, text="⬜ Detectar Blancas", command=self._v_detect_blanks).pack(side="left", padx=2)
        ttk.Button(tb1, text="🗑️ Quitar Blancas", command=self._v_remove_blanks).pack(side="left", padx=2)
        ttk.Button(tb1, text="🗑️ Quitar Sel.", command=self._v_delete_sel).pack(side="left", padx=2)

        # Panel central dividido: Miniaturas (izq) + Vista Previa Grande (der)
        paned = tk.PanedWindow(self.tab_visual, orient="horizontal", bg="#cbd5e1", sashwidth=5, bd=0)
        paned.pack(fill="both", expand=True, pady=4)

        left = ttk.Frame(paned, padding=4)
        paned.add(left, minsize=560, width=740)

        self.lbl_v_summary = ttk.Label(
            left,
            text="0 páginas cargadas | Clic: seleccionar | Ctrl+Clic: selección múltiple",
            style="Muted.TLabel",
        )
        self.lbl_v_summary.pack(anchor="w", pady=(0, 4))

        grid_box = tk.Frame(left, bg="#ffffff", bd=1, relief="solid")
        grid_box.pack(fill="both", expand=True)

        self.v_canvas = tk.Canvas(grid_box, bg="#f8fafc", highlightthickness=0)
        v_scroll = ttk.Scrollbar(grid_box, orient="vertical", command=self.v_canvas.yview)
        self.v_grid_frame = tk.Frame(self.v_canvas, bg="#f8fafc")
        self.v_grid_frame.bind(
            "<Configure>",
            lambda _e: self.v_canvas.configure(scrollregion=self.v_canvas.bbox("all")),
        )
        self.v_canvas.create_window((0, 0), window=self.v_grid_frame, anchor="nw")
        self.v_canvas.configure(yscrollcommand=v_scroll.set)
        self.v_canvas.pack(side="left", fill="both", expand=True)
        v_scroll.pack(side="right", fill="y")

        def _v_wheel(ev):
            self.v_canvas.yview_scroll(int(-1 * (ev.delta / 120)), "units")

        self.v_canvas.bind("<Enter>", lambda _e: self.v_canvas.bind_all("<MouseWheel>", _v_wheel))
        self.v_canvas.bind("<Leave>", lambda _e: self.v_canvas.unbind_all("<MouseWheel>"))

        # Derecha: Vista previa de la página activa
        right = ttk.LabelFrame(paned, text=" Vista Previa de Página Seleccionada ", padding=6)
        paned.add(right, minsize=340, width=440)

        self.lbl_v_page_info = ttk.Label(right, text="Haz clic en una miniatura para verla en grande.", style="Muted.TLabel")
        self.lbl_v_page_info.pack(anchor="w", pady=(0, 4))

        self.v_preview_canvas = tk.Canvas(right, bg="#e2e8f0", highlightthickness=1, highlightbackground="#94a3b8")
        self.v_preview_canvas.pack(fill="both", expand=True)

        # Barra inferior de guardado / división
        exp = tk.Frame(self.tab_visual, bg="#f8fafc", bd=1, relief="groove")
        exp.pack(fill="x", pady=(4, 0))

        self.var_v_ocr = tk.BooleanVar(value=False)
        self.var_v_clean = tk.BooleanVar(value=False)
        ttk.Checkbutton(exp, text="Hacer PDF Buscable (OCR)", variable=self.var_v_ocr).pack(side="left", padx=8, pady=6)
        ttk.Checkbutton(exp, text="Aplicar Limpieza/Compresión (Pestaña 2)", variable=self.var_v_clean).pack(side="left", padx=6, pady=6)

        ttk.Button(exp, text="📑 Dividir por Rangos / Cada N", command=self._v_split_ranges_or_n).pack(side="right", padx=4, pady=5)
        ttk.Button(exp, text="✂️ Dividir por Cortes Marcados", command=self._v_split_by_markers).pack(side="right", padx=4, pady=5)
        ttk.Button(exp, text="💾 Guardar PDF Unido", command=self._v_save_merged).pack(side="right", padx=6, pady=5)

    def _v_add_pdfs(self):
        paths = filedialog.askopenfilenames(
            title="Seleccionar PDF(s) Escaneados",
            filetypes=[("Archivos PDF", "*.pdf"), ("Todos", "*.*")],
            parent=self,
        )
        if not paths:
            return

        def task(progress_cb, cancel_ev):
            added: List[PageSpec] = []
            total = len(paths)
            for idx, p in enumerate(paths):
                if cancel_ev.is_set():
                    break
                progress_cb(idx + 1, total, f"Cargando miniaturas de {os.path.basename(p)}...")
                added.extend(load_pages_from_pdf(p, detect_blanks=False))
            return added

        def done(added):
            self.pages.extend(added)
            if self.pages and self.active_page_idx is None:
                self.active_page_idx = 0
                self.selected_indices = {0}
            self._v_refresh_grid()
            self._v_refresh_preview()
            self.var_status.set(f"Se cargaron {len(added)} página(s). Total: {len(self.pages)}.")

        self._run_background(task, done)

    def _v_add_images(self):
        paths = filedialog.askopenfilenames(
            title="Seleccionar Imágenes Escaneadas",
            filetypes=[("Imágenes", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp"), ("Todos", "*.*")],
            parent=self,
        )
        if not paths:
            return
        for p in paths:
            try:
                self.pages.append(load_page_from_image(p))
            except Exception:
                pass
        if self.pages and self.active_page_idx is None:
            self.active_page_idx = 0
            self.selected_indices = {0}
        self._v_refresh_grid()
        self._v_refresh_preview()
        self.var_status.set(f"Se agregaron {len(paths)} imagen(es). Total: {len(self.pages)} páginas.")

    def _v_clear(self):
        self.pages.clear()
        self.selected_indices.clear()
        self.active_page_idx = None
        self._v_refresh_grid()
        self._v_refresh_preview()
        self.var_status.set("Lista de páginas vaciada.")

    def _v_refresh_grid(self):
        for w in self.v_grid_frame.winfo_children():
            w.destroy()
        self._thumb_photos.clear()

        blanks = sum(1 for p in self.pages if p.is_blank)
        cuts = sum(1 for p in self.pages if p.split_before)
        self.lbl_v_summary.configure(
            text=f"{len(self.pages)} páginas cargadas | Seleccionadas: {len(self.selected_indices)} | Blancas: {blanks} | Cortes: {cuts}"
        )

        cols = 4
        for idx, spec in enumerate(self.pages):
            r, c = divmod(idx, cols)
            is_sel = idx in self.selected_indices
            border_col = "#2563eb" if is_sel else ("#f59e0b" if spec.is_blank else "#cbd5e1")
            bg_col = "#dbeafe" if is_sel else ("#fef3c7" if spec.is_blank else "#ffffff")

            card = tk.Frame(self.v_grid_frame, bg=bg_col, bd=2, relief="solid", highlightbackground=border_col, highlightthickness=2 if is_sel else 0)
            card.grid(row=r, column=c, padx=6, pady=6, sticky="nsew")

            if spec.split_before:
                tk.Label(
                    card,
                    text="✂── CORTE DE DOCUMENTO ──✂",
                    bg="#dc2626",
                    fg="#ffffff",
                    font=("Segoe UI", 7, "bold"),
                ).pack(fill="x")

            # Miniatura con rotación aplicada
            im = Image.open(io.BytesIO(spec.thumb_bytes)) if spec.thumb_bytes else Image.new("RGB", (110, 145), "white")
            if spec.rotation % 360:
                im = im.rotate(-(spec.rotation % 360), expand=True, fillcolor=(255, 255, 255))
            im.thumbnail((135, 160), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(im)
            self._thumb_photos.append(photo)

            lbl_img = tk.Label(card, image=photo, bg=bg_col, cursor="hand2")
            lbl_img.pack(padx=6, pady=(5, 2))

            src_short = os.path.basename(spec.source_path)
            if len(src_short) > 18:
                src_short = src_short[:15] + "..."
            rot_txt = f" ↻{spec.rotation}°" if spec.rotation % 360 else ""
            blk_txt = " [BLANCA]" if spec.is_blank else ""
            caption = f"#{idx + 1} · {src_short}{rot_txt}{blk_txt}"
            lbl_cap = tk.Label(card, text=caption, bg=bg_col, fg="#0f172a", font=("Segoe UI", 7, "bold"), wraplength=142)
            lbl_cap.pack(padx=4, pady=(0, 4))

            for widget in (card, lbl_img, lbl_cap):
                widget.bind("<Button-1>", lambda e, i=idx: self._v_on_card_click(e, i))

    def _v_on_card_click(self, event, idx: int):
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        if shift and self.active_page_idx is not None:
            a, b = sorted((self.active_page_idx, idx))
            self.selected_indices.update(range(a, b + 1))
        elif ctrl:
            if idx in self.selected_indices:
                self.selected_indices.remove(idx)
            else:
                self.selected_indices.add(idx)
        else:
            self.selected_indices = {idx}
        self.active_page_idx = idx
        self._v_refresh_grid()
        self._v_refresh_preview()

    def _v_refresh_preview(self):
        self.v_preview_canvas.delete("all")
        if self.active_page_idx is None or not (0 <= self.active_page_idx < len(self.pages)):
            self.lbl_v_page_info.configure(text="Haz clic en una miniatura para verla en grande.")
            return
        spec = self.pages[self.active_page_idx]
        src_name = os.path.basename(spec.source_path)
        pg_txt = "Imagen" if spec.is_image else f"Pág. orig. {spec.page_index + 1}"
        self.lbl_v_page_info.configure(
            text=f"Página #{self.active_page_idx + 1} | {src_name} ({pg_txt}) | Rotación: {spec.rotation}°"
        )
        try:
            im = render_page_spec_pil(spec, dpi=130)
            cw = max(self.v_preview_canvas.winfo_width(), 360) - 16
            ch = max(self.v_preview_canvas.winfo_height(), 460) - 16
            im.thumbnail((cw, ch), Image.Resampling.LANCZOS)
            self._preview_photo = ImageTk.PhotoImage(im)
            self.v_preview_canvas.create_image(cw // 2 + 8, ch // 2 + 8, image=self._preview_photo, anchor="center")
        except Exception as e:
            self.lbl_v_page_info.configure(text=f"Error mostrando vista previa: {e}")

    def _v_rotate_sel(self, delta: int):
        if not self.selected_indices:
            return
        for i in self.selected_indices:
            if 0 <= i < len(self.pages):
                self.pages[i].rotation = (self.pages[i].rotation + delta) % 360
        self._v_refresh_grid()
        self._v_refresh_preview()

    def _v_auto_rotate_ocr(self):
        if not HAS_WINRT_OCR:
            mb.showwarning("OCR no disponible", "Windows OCR no está disponible en este entorno.", parent=self)
            return
        targets = sorted(self.selected_indices) if self.selected_indices else list(range(len(self.pages)))
        if not targets:
            return

        def task(progress_cb, cancel_ev):
            rotated = 0
            total = len(targets)
            for k, idx in enumerate(targets):
                if cancel_ev.is_set():
                    break
                progress_cb(k + 1, total, f"Evaluando orientación OCR página {idx + 1}...")
                im = render_page_spec_pil(self.pages[idx], dpi=130)
                best_deg = detect_best_orientation_ocr(im)
                if best_deg:
                    self.pages[idx].rotation = (self.pages[idx].rotation + best_deg) % 360
                    rotated += 1
            return rotated

        def done(rotated):
            self._v_refresh_grid()
            self._v_refresh_preview()
            self.var_status.set(f"Auto-rotación OCR completada: {rotated} página(s) corregida(s).")

        self._run_background(task, done)

    def _v_move_sel(self, direction: int):
        if len(self.selected_indices) != 1:
            mb.showinfo("Mover página", "Selecciona una sola página para subirla o bajarla.", parent=self)
            return
        idx = next(iter(self.selected_indices))
        new_idx = idx + direction
        if 0 <= new_idx < len(self.pages):
            self.pages[idx], self.pages[new_idx] = self.pages[new_idx], self.pages[idx]
            self.selected_indices = {new_idx}
            self.active_page_idx = new_idx
            self._v_refresh_grid()
            self._v_refresh_preview()

    def _v_toggle_split(self):
        if not self.selected_indices:
            return
        for i in self.selected_indices:
            if 0 < i < len(self.pages):
                self.pages[i].split_before = not self.pages[i].split_before
        self._v_refresh_grid()

    def _v_detect_blanks(self):
        if not self.pages:
            return

        def task(progress_cb, cancel_ev):
            found = 0
            total = len(self.pages)
            for i, spec in enumerate(self.pages):
                if cancel_ev.is_set():
                    break
                progress_cb(i + 1, total, f"Analizando página {i + 1}/{total}...")
                im = Image.open(io.BytesIO(spec.thumb_bytes)) if spec.thumb_bytes else render_page_spec_pil(spec, dpi=80)
                blk, score = is_blank_page(im, max_dark_ratio=0.004)
                spec.is_blank = blk
                spec.blank_score = score
                if blk:
                    found += 1
            return found

        def done(found):
            self.selected_indices = {i for i, p in enumerate(self.pages) if p.is_blank}
            self._v_refresh_grid()
            self.var_status.set(f"Detección lista: {found} hoja(s) en blanco encontrada(s) y seleccionada(s).")

        self._run_background(task, done)

    def _v_remove_blanks(self):
        before = len(self.pages)
        self.pages = [p for p in self.pages if not p.is_blank]
        removed = before - len(self.pages)
        self.selected_indices.clear()
        self.active_page_idx = 0 if self.pages else None
        self._v_refresh_grid()
        self._v_refresh_preview()
        self.var_status.set(f"Se eliminaron {removed} hoja(s) en blanco.")

    def _v_delete_sel(self):
        if not self.selected_indices:
            return
        self.pages = [p for i, p in enumerate(self.pages) if i not in self.selected_indices]
        self.selected_indices.clear()
        self.active_page_idx = 0 if self.pages else None
        self._v_refresh_grid()
        self._v_refresh_preview()

    def _v_save_merged(self):
        if not self.pages:
            mb.showwarning("Sin páginas", "Agrega al menos un PDF o imagen primero.", parent=self)
            return
        out = filedialog.asksaveasfilename(
            title="Guardar PDF Unido",
            defaultextension=".pdf",
            initialfile="documento_organizado.pdf",
            filetypes=[("Archivo PDF", "*.pdf")],
            parent=self,
        )
        if not out:
            return
        clean_opts = self._get_clean_options() if self.var_v_clean.get() else None
        do_ocr = bool(self.var_v_ocr.get())
        specs_copy = list(self.pages)

        def task(progress_cb, cancel_ev):
            return build_pdf_from_page_specs(
                specs_copy,
                output_path=out,
                clean_opts=clean_opts,
                make_searchable=do_ocr,
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )

        def done(res):
            written, skipped = res
            self.var_status.set(f"PDF guardado: {out} ({written} págs, {skipped} blancas omitidas).")
            mb.showinfo("PDF Guardado", f"Guardado correctamente ({written} páginas):\n{out}", parent=self)

        self._run_background(task, done)

    def _v_split_by_markers(self):
        if not self.pages:
            return
        out_dir = filedialog.askdirectory(title="Carpeta destino para los PDFs divididos", parent=self)
        if not out_dir:
            return
        prefix = simpledialog.askstring("Prefijo de archivos", "Prefijo base para los documentos:", initialvalue="Documento", parent=self) or "Documento"

        groups: List[Tuple[str, List[PageSpec]]] = []
        cur: List[PageSpec] = []
        idx_doc = 1
        for i, spec in enumerate(self.pages):
            if i > 0 and spec.split_before and cur:
                groups.append((f"{prefix}_{idx_doc:03d}", cur))
                cur = []
                idx_doc += 1
            cur.append(spec)
        if cur:
            groups.append((f"{prefix}_{idx_doc:03d}", cur))

        clean_opts = self._get_clean_options() if self.var_v_clean.get() else None
        do_ocr = bool(self.var_v_ocr.get())

        def task(progress_cb, cancel_ev):
            return split_page_specs_by_groups(
                groups, output_dir=out_dir, clean_opts=clean_opts, make_searchable=do_ocr,
                progress_cb=progress_cb, cancel_event=cancel_ev,
            )

        def done(created):
            self.var_status.set(f"División completada: {len(created)} PDF(s) creados en {out_dir}.")
            mb.showinfo("División Exitosa", f"Se crearon {len(created)} archivo(s) PDF en:\n{out_dir}", parent=self)

        self._run_background(task, done)

    def _v_split_ranges_or_n(self):
        if not self.pages:
            return
        total = len(self.pages)
        ans = simpledialog.askstring(
            "Dividir por Rangos o Cada N páginas",
            f"Total de páginas cargadas: {total}\n\n"
            "• Para dividir por rangos escribe ej: 1-3, 4-6, 7-10\n"
            "• Para dividir cada N páginas escribe ej: cada 2",
            initialvalue="cada 2",
            parent=self,
        )
        if not ans or not ans.strip():
            return
        out_dir = filedialog.askdirectory(title="Carpeta destino para los PDFs divididos", parent=self)
        if not out_dir:
            return

        txt = ans.strip().lower()
        groups: List[Tuple[str, List[PageSpec]]] = []
        if txt.startswith("cada"):
            digits = "".join(ch for ch in txt if ch.isdigit())
            n = max(1, int(digits)) if digits else 1
            for k, start in enumerate(range(0, total, n), start=1):
                groups.append((f"Parte_{k:03d}", self.pages[start:start + n]))
        else:
            idx_groups = parse_page_ranges(ans, total)
            if not idx_groups:
                mb.showwarning("Rango inválido", "No se pudo interpretar el rango ingresado.", parent=self)
                return
            for k, idxs in enumerate(idx_groups, start=1):
                groups.append((f"Rango_{k:03d}", [self.pages[i] for i in idxs]))

        clean_opts = self._get_clean_options() if self.var_v_clean.get() else None
        do_ocr = bool(self.var_v_ocr.get())

        def task(progress_cb, cancel_ev):
            return split_page_specs_by_groups(
                groups, output_dir=out_dir, clean_opts=clean_opts, make_searchable=do_ocr,
                progress_cb=progress_cb, cancel_event=cancel_ev,
            )

        def done(created):
            self.var_status.set(f"Se generaron {len(created)} PDF(s) en {out_dir}.")
            mb.showinfo("División Exitosa", f"Se crearon {len(created)} archivo(s) PDF en:\n{out_dir}", parent=self)

        self._run_background(task, done)

    # =========================================================================
    # PESTAÑA 2: ORIENTACIÓN INTELIGENTE, LIMPIEZA Y COMPRESIÓN POR LOTES
    # =========================================================================
    def _build_tab_clean(self):
        # Variables de orientación y limpieza
        self.var_c_orient_mode = tk.StringVar(value=ORIENTATION_MODES[0][1])
        self.var_c_only_orient = tk.BooleanVar(value=False)
        self.var_c_keep_subfolders = tk.BooleanVar(value=True)
        self.var_c_overwrite = tk.BooleanVar(value=False)
        self.var_c_rec_folder = tk.BooleanVar(value=True)

        self.var_c_deskew = tk.BooleanVar(value=True)
        self.var_c_crop_black = tk.BooleanVar(value=False)
        self.var_c_whiten = tk.BooleanVar(value=True)
        self.var_c_color_mode = tk.StringVar(value=CLEAN_COLOR_MODES[0][1])
        self.var_c_contrast = tk.DoubleVar(value=1.15)
        self.var_c_sharpness = tk.DoubleVar(value=1.20)
        self.var_c_dpi = tk.IntVar(value=180)
        self.var_c_quality = tk.IntVar(value=78)
        self.var_c_a4 = tk.BooleanVar(value=False)
        self.var_c_rm_blank = tk.BooleanVar(value=False)
        self.var_c_ocr = tk.BooleanVar(value=False)
        self.var_c_outdir = tk.StringVar(value="")

        self._clean_mode_label_to_key = {lbl: k for k, lbl in CLEAN_COLOR_MODES}
        self._orient_label_to_key = {lbl: k for k, lbl in ORIENTATION_MODES}

        # Top: barra de selección de archivos/carpeta y carpeta salida
        top = ttk.Frame(self.tab_clean)
        top.pack(fill="x", pady=(0, 4))
        ttk.Button(top, text="➕ Agregar PDF(s)", command=self._c_add_files).pack(side="left", padx=2)
        ttk.Button(top, text="📂 Agregar Carpeta", command=self._c_add_folder).pack(side="left", padx=2)
        ttk.Checkbutton(top, text="Incluir subcarpetas", variable=self.var_c_rec_folder).pack(side="left", padx=(2, 6))
        ttk.Button(top, text="🧹 Vaciar", command=self._c_clear_files).pack(side="left", padx=(2, 10))

        ttk.Label(top, text="Salida:").pack(side="left", padx=(4, 4))
        ttk.Entry(top, textvariable=self.var_c_outdir).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(top, text="📁...", width=4, command=self._c_pick_outdir).pack(side="left", padx=2)
        ttk.Button(top, text="🚀 Procesar Lote", command=self._c_run_batch).pack(side="left", padx=(8, 2))

        # Fila 2: Opciones de subcarpetas y sobrescritura
        top2 = ttk.Frame(self.tab_clean)
        top2.pack(fill="x", pady=(0, 5))
        ttk.Checkbutton(
            top2,
            text="📁 Mantener estructura de subcarpetas en la salida",
            variable=self.var_c_keep_subfolders,
        ).pack(side="left", padx=4)
        ttk.Checkbutton(
            top2,
            text="⚡ Solo corregir orientación (sin pérdida, sin recomprimir PDF)",
            variable=self.var_c_only_orient,
        ).pack(side="left", padx=12)
        ttk.Checkbutton(
            top2,
            text="⚠️ Sobrescribir originales en su misma carpeta",
            variable=self.var_c_overwrite,
        ).pack(side="right", padx=4)

        # Cuerpo en 2 columnas: Izquierda (Tabla + Ajustes), Derecha (Comparador Antes/Después)
        paned = tk.PanedWindow(self.tab_clean, orient="horizontal", bg="#cbd5e1", sashwidth=5, bd=0)
        paned.pack(fill="both", expand=True)

        left = ttk.Frame(paned, padding=4)
        paned.add(left, minsize=540, width=640)

        # Tabla de archivos con scroll vertical y horizontal
        cols = ("archivo", "orig", "nuevo", "ahorro", "estado")
        self.tree_clean = self._create_scrolled_treeview(
            left,
            columns=cols,
            col_specs=[
                ("archivo", "Archivo PDF (Ruta Relativa)", 250, "w"),
                ("orig", "Tamaño Orig.", 85, "center"),
                ("nuevo", "Nuevo Tamaño", 90, "center"),
                ("ahorro", "Ahorro", 65, "center"),
                ("estado", "Estado", 140, "center"),
            ],
            height=10,
            pack_kw={"pady": (0, 6)},
        )

        # Ajustes de orientación y limpieza
        f_opt = ttk.LabelFrame(left, text=" Orientación (90° / 180° / Auto-OCR), Limpieza y Compresión ", padding=8)
        f_opt.pack(fill="x")
        f_opt.columnconfigure(1, weight=1)
        f_opt.columnconfigure(3, weight=1)

        ttk.Label(f_opt, text="Orientación:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=4, pady=3)
        ttk.Combobox(
            f_opt,
            textvariable=self.var_c_orient_mode,
            values=[lbl for _k, lbl in ORIENTATION_MODES],
            state="readonly",
        ).grid(row=0, column=1, columnspan=3, sticky="ew", padx=4, pady=3)

        ttk.Checkbutton(f_opt, text="Enderezar automáticamente (Deskew)", variable=self.var_c_deskew).grid(row=1, column=0, columnspan=2, sticky="w", padx=4, pady=2)
        ttk.Checkbutton(f_opt, text="Blanquear fondo gris / sombras", variable=self.var_c_whiten).grid(row=1, column=2, columnspan=2, sticky="w", padx=4, pady=2)

        ttk.Checkbutton(f_opt, text="Recortar bordes negros del escáner", variable=self.var_c_crop_black).grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=2)
        ttk.Checkbutton(f_opt, text="Quitar hojas en blanco", variable=self.var_c_rm_blank).grid(row=2, column=2, columnspan=2, sticky="w", padx=4, pady=2)

        ttk.Checkbutton(f_opt, text="Estandarizar páginas a A4", variable=self.var_c_a4).grid(row=3, column=0, columnspan=2, sticky="w", padx=4, pady=2)
        ttk.Checkbutton(f_opt, text="Incrustar capa OCR buscable", variable=self.var_c_ocr).grid(row=3, column=2, columnspan=2, sticky="w", padx=4, pady=2)

        ttk.Label(f_opt, text="Modo Color:").grid(row=4, column=0, sticky="w", padx=4, pady=3)
        ttk.Combobox(
            f_opt,
            textvariable=self.var_c_color_mode,
            values=[lbl for _k, lbl in CLEAN_COLOR_MODES],
            state="readonly",
        ).grid(row=4, column=1, columnspan=3, sticky="ew", padx=4, pady=3)

        ttk.Label(f_opt, text="DPI:").grid(row=5, column=0, sticky="w", padx=4, pady=2)
        ttk.Spinbox(f_opt, from_=100, to=300, increment=20, textvariable=self.var_c_dpi, width=8).grid(row=5, column=1, sticky="w", padx=4, pady=2)

        ttk.Label(f_opt, text="Calidad JPEG:").grid(row=5, column=2, sticky="w", padx=4, pady=2)
        ttk.Spinbox(f_opt, from_=40, to=95, increment=5, textvariable=self.var_c_quality, width=8).grid(row=5, column=3, sticky="w", padx=4, pady=2)

        ttk.Label(f_opt, text="Contraste:").grid(row=6, column=0, sticky="w", padx=4, pady=2)
        ttk.Spinbox(f_opt, from_=0.6, to=2.5, increment=0.1, textvariable=self.var_c_contrast, width=8).grid(row=6, column=1, sticky="w", padx=4, pady=2)

        ttk.Label(f_opt, text="Nitidez:").grid(row=6, column=2, sticky="w", padx=4, pady=2)
        ttk.Spinbox(f_opt, from_=0.5, to=3.0, increment=0.1, textvariable=self.var_c_sharpness, width=8).grid(row=6, column=3, sticky="w", padx=4, pady=2)

        # Derecha: Comparador Antes / Después
        right = ttk.LabelFrame(paned, text=" Comparador Antes / Después (Página 1 del PDF seleccionado) ", padding=6)
        paned.add(right, minsize=420, width=540)

        ttk.Button(right, text="👁️ Generar Vista Previa Antes / Después", command=self._c_preview_before_after).pack(anchor="w", pady=(0, 6))

        cmp_frame = ttk.Frame(right)
        cmp_frame.pack(fill="both", expand=True)
        cmp_frame.columnconfigure(0, weight=1)
        cmp_frame.columnconfigure(1, weight=1)
        cmp_frame.rowconfigure(1, weight=1)

        ttk.Label(cmp_frame, text="ANTES (Original)", style="Header.TLabel").grid(row=0, column=0, pady=2)
        ttk.Label(cmp_frame, text="DESPUÉS (Orientado / Limpio)", style="Header.TLabel").grid(row=0, column=1, pady=2)

        self.c_before_canvas = tk.Canvas(cmp_frame, bg="#e2e8f0", highlightthickness=1, highlightbackground="#94a3b8")
        self.c_before_canvas.grid(row=1, column=0, sticky="nsew", padx=(0, 4))

        self.c_after_canvas = tk.Canvas(cmp_frame, bg="#e2e8f0", highlightthickness=1, highlightbackground="#94a3b8")
        self.c_after_canvas.grid(row=1, column=1, sticky="nsew", padx=(4, 0))

    def _get_clean_options(self) -> CleanOptions:
        return CleanOptions(
            orientation_mode=self._orient_label_to_key.get(self.var_c_orient_mode.get(), "keep"),
            deskew=bool(self.var_c_deskew.get()),
            crop_black_borders=bool(self.var_c_crop_black.get()),
            whiten_background=bool(self.var_c_whiten.get()),
            color_mode=self._clean_mode_label_to_key.get(self.var_c_color_mode.get(), "color"),
            contrast=float(self.var_c_contrast.get()),
            sharpness=float(self.var_c_sharpness.get()),
            dpi=max(100, min(300, int(self.var_c_dpi.get()))),
            jpeg_quality=max(35, min(95, int(self.var_c_quality.get()))),
            remove_blank_pages=bool(self.var_c_rm_blank.get()),
            normalize_a4=bool(self.var_c_a4.get()),
            make_searchable=bool(self.var_c_ocr.get()),
        )

    def _c_display_name(self, pdf_path: str) -> str:
        root = self.clean_file_roots.get(pdf_path)
        if root:
            try:
                return os.path.relpath(pdf_path, root)
            except Exception:
                pass
        return os.path.basename(pdf_path)

    def _c_add_files(self):
        paths = filedialog.askopenfilenames(title="Seleccionar PDF(s)", filetypes=[("PDF", "*.pdf")], parent=self)
        for p in paths:
            if p not in self.clean_files:
                self.clean_files.append(p)
                self.clean_file_roots[p] = os.path.dirname(p)
                sz = format_size(os.path.getsize(p))
                self.tree_clean.insert("", "end", iid=p, values=(self._c_display_name(p), sz, "-", "-", "Pendiente"))
        if paths and not self.var_c_outdir.get().strip():
            self.var_c_outdir.set(os.path.join(os.path.dirname(paths[0]), "PDFs_Procesados"))

    def _c_add_folder(self):
        folder = filedialog.askdirectory(title="Seleccionar Carpeta con PDFs", parent=self)
        if not folder:
            return
        pdfs = list_pdfs_in_folder(folder, recursive=bool(self.var_c_rec_folder.get()))
        for p in pdfs:
            if p not in self.clean_files:
                self.clean_files.append(p)
                self.clean_file_roots[p] = folder
                sz = format_size(os.path.getsize(p))
                self.tree_clean.insert("", "end", iid=p, values=(self._c_display_name(p), sz, "-", "-", "Pendiente"))
        if not self.var_c_outdir.get().strip():
            self.var_c_outdir.set(os.path.join(folder, "PDFs_Procesados"))
        self.var_status.set(f"Se agregaron {len(pdfs)} PDF(s) desde {folder}.")

    def _c_clear_files(self):
        self.clean_files.clear()
        self.clean_file_roots.clear()
        self.tree_clean.delete(*self.tree_clean.get_children())

    def _c_pick_outdir(self):
        d = filedialog.askdirectory(title="Carpeta de salida para PDFs procesados", parent=self)
        if d:
            self.var_c_outdir.set(d)

    def _c_preview_before_after(self):
        sel = self.tree_clean.selection()
        pdf_path = sel[0] if sel else (self.clean_files[0] if self.clean_files else None)
        if not pdf_path:
            mb.showinfo("Sin archivo", "Agrega y selecciona un PDF en la lista primero.", parent=self)
            return
        opts = self._get_clean_options()
        only_orient = bool(self.var_c_only_orient.get())

        def task(progress_cb, _cancel_ev):
            progress_cb(30, 100, "Renderizando página 1...")
            spec = PageSpec(source_path=pdf_path, page_index=0)
            orig_im = render_page_spec_pil(spec, dpi=min(opts.dpi, 180))
            if only_orient:
                progress_cb(70, 100, "Calculando orientación...")
                deg = compute_orientation_delta(orig_im, opts.orientation_mode)
                clean_im = orig_im.rotate(-deg, expand=True, fillcolor=(255, 255, 255)) if deg else orig_im.copy()
            else:
                progress_cb(70, 100, "Aplicando orientación, limpieza y enderezado...")
                clean_im = clean_scanned_pil(orig_im, opts)
            return orig_im, clean_im

        def done(res):
            orig_im, clean_im = res
            for canvas, im_obj, attr in [
                (self.c_before_canvas, orig_im, "_before_photo"),
                (self.c_after_canvas, clean_im, "_after_photo"),
            ]:
                canvas.delete("all")
                cw = max(canvas.winfo_width(), 220) - 12
                ch = max(canvas.winfo_height(), 360) - 12
                copy_im = im_obj.convert("RGB")
                copy_im.thumbnail((cw, ch), Image.Resampling.LANCZOS)
                ph = ImageTk.PhotoImage(copy_im)
                setattr(self, attr, ph)
                canvas.create_image(cw // 2 + 6, ch // 2 + 6, image=ph, anchor="center")
            self.var_status.set("Vista previa Antes / Después actualizada.")

        self._run_background(task, done)

    def _c_run_batch(self):
        if not self.clean_files:
            mb.showwarning("Sin archivos", "Agrega al menos un PDF o carpeta a la lista.", parent=self)
            return
        overwrite = bool(self.var_c_overwrite.get())
        only_orient = bool(self.var_c_only_orient.get())
        keep_sub = bool(self.var_c_keep_subfolders.get())
        outdir = self.var_c_outdir.get().strip()

        if not overwrite and not outdir:
            mb.showwarning("Carpeta requerida", "Elige una carpeta de salida (o marca sobrescribir originales).", parent=self)
            return

        opts = self._get_clean_options()
        if only_orient and opts.orientation_mode == "keep":
            mb.showwarning(
                "Elige una orientación",
                "Tienes marcado 'Solo corregir orientación', pero la orientación está en 'Sin cambio'.\n\n"
                "Selecciona 'Orientado Inteligente (Auto-OCR)', +90°, 180°, 270°, etc.",
                parent=self,
            )
            return

        if overwrite:
            if not mb.askyesno(
                "Confirmar Sobrescritura",
                f"Se sobrescribirán {len(self.clean_files)} archivo(s) PDF directamente en sus carpetas originales.\n¿Deseas continuar?",
                parent=self,
            ):
                return

        files = list(self.clean_files)
        roots_map = dict(self.clean_file_roots)

        def task(progress_cb, cancel_ev):
            if not overwrite:
                os.makedirs(outdir, exist_ok=True)
            rows_update = []
            total = len(files)
            for idx, pdf_path in enumerate(files):
                if cancel_ev.is_set():
                    break
                disp = self._c_display_name(pdf_path)
                orig_b = os.path.getsize(pdf_path)
                if overwrite:
                    out_p = pdf_path
                elif keep_sub and pdf_path in roots_map:
                    rel_p = os.path.relpath(pdf_path, roots_map[pdf_path])
                    out_p = os.path.join(outdir, rel_p)
                else:
                    out_p = os.path.join(outdir, os.path.basename(pdf_path))

                os.makedirs(os.path.dirname(os.path.abspath(out_p)), exist_ok=True)
                verb = "Orientando" if only_orient else "Procesando"
                progress_cb(idx + 1, total, f"{verb} {disp} ({idx + 1}/{total})...")
                try:
                    if only_orient:
                        total_p, rot_p = orient_pdf_lossless(
                            pdf_path, out_p, orientation_mode=opts.orientation_mode, cancel_event=cancel_ev
                        )
                        new_b = os.path.getsize(out_p) if os.path.isfile(out_p) else orig_b
                        saved_pct = ((orig_b - new_b) / max(orig_b, 1)) * 100.0
                        st = f"OK ({rot_p}/{total_p} rot.)"
                    else:
                        written, skipped = clean_and_compress_single_pdf(
                            pdf_path, out_p, opts=opts, cancel_event=cancel_ev
                        )
                        new_b = os.path.getsize(out_p) if os.path.isfile(out_p) else 0
                        saved_pct = ((orig_b - new_b) / max(orig_b, 1)) * 100.0
                        st = f"OK ({written}p)" if skipped == 0 else f"OK ({written}p, -{skipped}b)"
                    rows_update.append((pdf_path, disp, format_size(orig_b), format_size(new_b), f"{saved_pct:+.0f}%", st))
                except Exception as e:
                    rows_update.append((pdf_path, disp, format_size(orig_b), "-", "-", f"Error: {e}"))
            return rows_update

        def done(rows_update):
            for pdf_path, disp, s_orig, s_new, s_sav, st in rows_update:
                if self.tree_clean.exists(pdf_path):
                    self.tree_clean.item(pdf_path, values=(disp, s_orig, s_new, s_sav, st))
            dest_lbl = "sus carpetas originales" if overwrite else outdir
            self.var_status.set(f"Lote completado ({len(rows_update)} PDF(s)) en {dest_lbl}.")
            mb.showinfo("Lote Procesado", f"Se procesaron {len(rows_update)} archivo(s) en:\n{dest_lbl}", parent=self)

        self._run_background(task, done)

    # =========================================================================
    # PESTAÑA 3: OCR BUSCABLE, SEPARAR POR QR/OCR Y BUSCADOR
    # =========================================================================
    def _build_tab_ocr(self):
        # 3 bloques claros en Notebook interno o paneles apilados
        sub_nb = ttk.Notebook(self.tab_ocr)
        sub_nb.pack(fill="both", expand=True)

        p_search_pdf = ttk.Frame(sub_nb, padding=8)
        p_smart_split = ttk.Frame(sub_nb, padding=8)
        p_finder = ttk.Frame(sub_nb, padding=8)

        sub_nb.add(p_search_pdf, text="🔎 Hacer PDF(s) Buscables (Windows OCR)")
        sub_nb.add(p_smart_split, text="✂️ Separar y Renombrar Lote (QR / OCR / Blancas)")
        sub_nb.add(p_finder, text="🗂️ Buscar Texto en Carpeta de Escaneos")

        # --- Subpestaña 3A: PDF Buscable ---
        self.var_ocr_outdir = tk.StringVar(value="")
        self.var_ocr_dpi = tk.IntVar(value=180)

        r1 = ttk.Frame(p_search_pdf)
        r1.pack(fill="x", pady=(0, 6))
        ttk.Button(r1, text="➕ Agregar PDF(s)", command=self._o_add_files).pack(side="left", padx=2)
        ttk.Button(r1, text="📂 Agregar Carpeta", command=self._o_add_folder).pack(side="left", padx=2)
        ttk.Button(r1, text="🧹 Vaciar", command=self._o_clear_files).pack(side="left", padx=(2, 10))
        ttk.Label(r1, text="DPI OCR:").pack(side="left", padx=(4, 4))
        ttk.Spinbox(r1, from_=130, to=300, increment=20, textvariable=self.var_ocr_dpi, width=6).pack(side="left", padx=4)

        r2 = ttk.Frame(p_search_pdf)
        r2.pack(fill="x", pady=(0, 6))
        ttk.Label(r2, text="Carpeta Salida:").pack(side="left", padx=(0, 4))
        ttk.Entry(r2, textvariable=self.var_ocr_outdir).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(r2, text="📁...", width=5, command=self._o_pick_outdir).pack(side="left", padx=2)
        ttk.Button(r2, text="🚀 Convertir a PDF Buscable (OCR)", command=self._o_run_searchable).pack(side="left", padx=(8, 2))

        self.tree_ocr = self._create_scrolled_treeview(
            p_search_pdf,
            columns=("archivo", "paginas", "palabras", "estado"),
            col_specs=[
                ("archivo", "Archivo PDF", 420, "w"),
                ("paginas", "Páginas", 80, "center"),
                ("palabras", "Palabras OCR", 110, "center"),
                ("estado", "Estado", 220, "center"),
            ],
            height=16,
        )

        # --- Subpestaña 3B: Separar y Renombrar Lote ---
        self.var_sp_pdf = tk.StringVar(value="")
        self.var_sp_outdir = tk.StringVar(value="")
        self.var_sp_mode = tk.StringVar(value="auto_title")
        self.var_sp_preset = tk.StringVar(value=REGEX_PRESETS[0][0])
        self.var_sp_regex = tk.StringVar(value=REGEX_PRESETS[0][1])
        self.var_sp_prefix = tk.StringVar(value="DOC")
        self.var_sp_ocr = tk.BooleanVar(value=False)

        f_sp = ttk.LabelFrame(p_smart_split, text=" Configuración de Separación Automática de Lote Escaneado ", padding=8)
        f_sp.pack(fill="x", pady=(0, 8))
        f_sp.columnconfigure(1, weight=1)

        ttk.Label(f_sp, text="PDF Lote Origen:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        ttk.Entry(f_sp, textvariable=self.var_sp_pdf).grid(row=0, column=1, sticky="ew", padx=4, pady=3)
        ttk.Button(f_sp, text="📄 Elegir PDF...", command=self._sp_pick_pdf).grid(row=0, column=2, padx=4, pady=3)

        ttk.Label(f_sp, text="Carpeta Salida:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        ttk.Entry(f_sp, textvariable=self.var_sp_outdir).grid(row=1, column=1, sticky="ew", padx=4, pady=3)
        ttk.Button(f_sp, text="📁 Elegir Carpeta...", command=self._sp_pick_outdir).grid(row=1, column=2, padx=4, pady=3)

        f_rad = ttk.Frame(f_sp)
        f_rad.grid(row=2, column=0, columnspan=3, sticky="w", padx=4, pady=4)
        ttk.Label(f_rad, text="Método de corte:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 8))
        ttk.Radiobutton(f_rad, text="🧠 Por Título / Nuevo Documento", variable=self.var_sp_mode, value="auto_title").pack(side="left", padx=5)
        ttk.Radiobutton(f_rad, text="📱 Por QR / Barras", variable=self.var_sp_mode, value="qr_barcode").pack(side="left", padx=5)
        ttk.Radiobutton(f_rad, text="🔍 Por Patrón OCR", variable=self.var_sp_mode, value="ocr_regex").pack(side="left", padx=5)
        ttk.Radiobutton(f_rad, text="⬜ Por Hoja en Blanco", variable=self.var_sp_mode, value="blank_separator").pack(side="left", padx=5)

        ttk.Label(f_sp, text="Preajuste Regex:").grid(row=3, column=0, sticky="w", padx=4, pady=3)
        cbx_pre = ttk.Combobox(f_sp, textvariable=self.var_sp_preset, values=[k for k, _ in REGEX_PRESETS], state="readonly")
        cbx_pre.grid(row=3, column=1, sticky="ew", padx=4, pady=3)
        cbx_pre.bind("<<ComboboxSelected>>", self._sp_on_preset)

        ttk.Label(f_sp, text="Expresión Regex:").grid(row=4, column=0, sticky="w", padx=4, pady=3)
        ttk.Entry(f_sp, textvariable=self.var_sp_regex).grid(row=4, column=1, sticky="ew", padx=4, pady=3)

        f_sp_bot = ttk.Frame(f_sp)
        f_sp_bot.grid(row=5, column=0, columnspan=3, sticky="ew", padx=4, pady=(6, 2))
        ttk.Label(f_sp_bot, text="Prefijo respaldo:").pack(side="left", padx=(0, 4))
        ttk.Entry(f_sp_bot, textvariable=self.var_sp_prefix, width=14).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(f_sp_bot, text="Hacer PDFs resultantes buscables (OCR)", variable=self.var_sp_ocr).pack(side="left", padx=4)
        ttk.Button(f_sp_bot, text="✂️ 2. Ejecutar División Ahora", command=self._sp_execute_plan).pack(side="right", padx=4)
        ttk.Button(f_sp_bot, text="👁️ 1. Previsualizar División (Antes / Después)", command=self._sp_preview_plan).pack(side="right", padx=4)

        # Panel Comparador ANTES / DESPUÉS de la División Inteligente
        sp_paned = tk.PanedWindow(p_smart_split, orient="horizontal", bg="#cbd5e1", sashwidth=5, bd=0)
        sp_paned.pack(fill="both", expand=True)

        sp_left = ttk.LabelFrame(sp_paned, text=" ANTES — Lote Original y 1ra Página del Corte Seleccionado ", padding=6)
        sp_paned.add(sp_left, minsize=310, width=380)

        self.lbl_sp_before = ttk.Label(
            sp_left,
            text="Presiona '1. Previsualizar División' para ver cómo se dividirá el PDF antes de crear archivos.",
            style="Muted.TLabel",
            wraplength=350,
        )
        self.lbl_sp_before.pack(anchor="w", pady=(0, 5))

        self.sp_preview_canvas = tk.Canvas(sp_left, bg="#e2e8f0", highlightthickness=1, highlightbackground="#94a3b8")
        self.sp_preview_canvas.pack(fill="both", expand=True)

        sp_right = ttk.LabelFrame(sp_paned, text=" DESPUÉS — PDFs que se crearán (Clic: ver 1ra pág. | Doble clic: editar nombre) ", padding=6)
        sp_paned.add(sp_right, minsize=500, width=740)

        self.lbl_sp_after = ttk.Label(sp_right, text="0 documentos propuestos.", style="Header.TLabel")
        self.lbl_sp_after.pack(anchor="w", pady=(0, 4))

        self.tree_sp = self._create_scrolled_treeview(
            sp_right,
            columns=("num", "archivo", "rango", "paginas", "dato"),
            col_specs=[
                ("num", "#", 36, "center"),
                ("archivo", "DESPUÉS: Archivo PDF Nuevo", 260, "w"),
                ("rango", "ANTES: Páginas Origen", 130, "center"),
                ("paginas", "Cant.", 55, "center"),
                ("dato", "Motivo del Corte / Dato Detectado", 230, "w"),
            ],
            height=12,
        )
        self.tree_sp.bind("<<TreeviewSelect>>", self._sp_on_select_group)
        self.tree_sp.bind("<Double-1>", self._sp_edit_group_name)

        # --- Subpestaña 3C: Buscador de Texto en Carpeta ---
        self.var_find_dir = tk.StringVar(value="")
        self.var_find_query = tk.StringVar(value="")
        self.var_find_ocr = tk.BooleanVar(value=True)
        self.var_find_rec = tk.BooleanVar(value=True)

        f_fd = ttk.Frame(p_finder)
        f_fd.pack(fill="x", pady=(0, 6))
        ttk.Label(f_fd, text="Carpeta:").pack(side="left", padx=(0, 4))
        ttk.Entry(f_fd, textvariable=self.var_find_dir, width=36).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(f_fd, text="📁...", width=4, command=self._f_pick_dir).pack(side="left", padx=(0, 10))
        ttk.Label(f_fd, text="Texto a buscar:").pack(side="left", padx=(0, 4))
        etr_fq = ttk.Entry(f_fd, textvariable=self.var_find_query, width=26)
        etr_fq.pack(side="left", padx=4)
        etr_fq.bind("<Return>", lambda _e: self._f_run_search())
        ttk.Button(f_fd, text="🔍 Buscar", command=self._f_run_search).pack(side="left", padx=4)

        f_fd2 = ttk.Frame(p_finder)
        f_fd2.pack(fill="x", pady=(0, 6))
        ttk.Checkbutton(f_fd2, text="Incluir subcarpetas", variable=self.var_find_rec).pack(side="left", padx=4)
        ttk.Checkbutton(f_fd2, text="Usar Windows OCR si el PDF es escaneado", variable=self.var_find_ocr).pack(side="left", padx=12)
        ttk.Label(f_fd2, text="(Doble clic en un resultado para abrir el PDF)", style="Muted.TLabel").pack(side="right", padx=4)

        self.tree_find = self._create_scrolled_treeview(
            p_finder,
            columns=("archivo", "pagina", "fragmento"),
            col_specs=[
                ("archivo", "Archivo PDF", 360, "w"),
                ("pagina", "Pág.", 60, "center"),
                ("fragmento", "Coincidencia encontrada", 520, "w"),
            ],
            height=16,
        )
        self.tree_find.bind("<Double-1>", self._f_open_selected)

    def _o_add_files(self):
        paths = filedialog.askopenfilenames(title="Seleccionar PDF(s) Escaneados", filetypes=[("PDF", "*.pdf")], parent=self)
        for p in paths:
            if p not in self.ocr_batch_files:
                self.ocr_batch_files.append(p)
                self.tree_ocr.insert("", "end", iid=p, values=(os.path.basename(p), "-", "-", "Pendiente"))
        if paths and not self.var_ocr_outdir.get().strip():
            self.var_ocr_outdir.set(os.path.join(os.path.dirname(paths[0]), "PDFs_Buscables_OCR"))

    def _o_add_folder(self):
        d = filedialog.askdirectory(title="Seleccionar Carpeta", parent=self)
        if not d:
            return
        pdfs = list_pdfs_in_folder(d, recursive=True)
        for p in pdfs:
            if p not in self.ocr_batch_files:
                self.ocr_batch_files.append(p)
                self.tree_ocr.insert("", "end", iid=p, values=(os.path.basename(p), "-", "-", "Pendiente"))
        if not self.var_ocr_outdir.get().strip():
            self.var_ocr_outdir.set(os.path.join(d, "PDFs_Buscables_OCR"))

    def _o_clear_files(self):
        self.ocr_batch_files.clear()
        self.tree_ocr.delete(*self.tree_ocr.get_children())

    def _o_pick_outdir(self):
        d = filedialog.askdirectory(title="Carpeta de salida OCR", parent=self)
        if d:
            self.var_ocr_outdir.set(d)

    def _o_run_searchable(self):
        if not HAS_WINRT_OCR:
            mb.showwarning("OCR no disponible", "Windows OCR no está disponible.", parent=self)
            return
        if not self.ocr_batch_files:
            mb.showwarning("Sin archivos", "Agrega al menos un PDF.", parent=self)
            return
        outdir = self.var_ocr_outdir.get().strip()
        if not outdir:
            mb.showwarning("Carpeta requerida", "Elige una carpeta de salida.", parent=self)
            return
        dpi = max(120, min(300, int(self.var_ocr_dpi.get())))
        files = list(self.ocr_batch_files)

        def task(progress_cb, cancel_ev):
            os.makedirs(outdir, exist_ok=True)
            updates = []
            total = len(files)
            for idx, pdf_path in enumerate(files):
                if cancel_ev.is_set():
                    break
                fname = os.path.basename(pdf_path)
                out_p = os.path.join(outdir, fname)
                progress_cb(idx + 1, total, f"OCR en {fname} ({idx + 1}/{total})...")
                try:
                    pages_n, words_n = make_pdf_searchable(pdf_path, out_p, dpi=dpi, cancel_event=cancel_ev)
                    updates.append((pdf_path, str(pages_n), str(words_n), "OK (Buscable)"))
                except Exception as e:
                    updates.append((pdf_path, "-", "-", f"Error: {e}"))
            return updates

        def done(updates):
            for p, pg, wd, st in updates:
                if self.tree_ocr.exists(p):
                    self.tree_ocr.item(p, values=(os.path.basename(p), pg, wd, st))
            self.var_status.set(f"OCR completado para {len(updates)} PDF(s) en {outdir}.")
            mb.showinfo("OCR Completado", f"Se convirtieron {len(updates)} PDF(s) a buscables en:\n{outdir}", parent=self)

        self._run_background(task, done)

    def _sp_pick_pdf(self):
        p = filedialog.askopenfilename(title="Seleccionar PDF Lote Escaneado", filetypes=[("PDF", "*.pdf")], parent=self)
        if p:
            self.var_sp_pdf.set(p)
            if not self.var_sp_outdir.get().strip():
                self.var_sp_outdir.set(os.path.join(os.path.dirname(p), f"{Path(p).stem}_Separados"))

    def _sp_pick_outdir(self):
        d = filedialog.askdirectory(title="Carpeta destino para documentos separados", parent=self)
        if d:
            self.var_sp_outdir.set(d)

    def _sp_on_preset(self, _e=None):
        sel = self.var_sp_preset.get()
        for k, pat in REGEX_PRESETS:
            if k == sel:
                self.var_sp_regex.set(pat)
                break

    def _sp_preview_plan(self):
        pdf_path = self.var_sp_pdf.get().strip()
        if not pdf_path or not os.path.isfile(pdf_path):
            mb.showwarning("Archivo requerido", "Selecciona un PDF escaneado válido.", parent=self)
            return
        if not self.var_sp_outdir.get().strip():
            self.var_sp_outdir.set(os.path.join(os.path.dirname(pdf_path), f"{Path(pdf_path).stem}_Separados"))

        mode = self.var_sp_mode.get()
        regex_pat = self.var_sp_regex.get().strip() or r"\b(\d{8})\b"
        prefix = self.var_sp_prefix.get().strip() or "DOC"
        self.tree_sp.delete(*self.tree_sp.get_children())
        self.smart_split_plan = None

        def task(progress_cb, cancel_ev):
            return plan_smart_split(
                pdf_path=pdf_path,
                mode=mode,
                regex_pattern=regex_pat,
                fallback_prefix=prefix,
                title_config=getattr(self, "rn_title_config", None),
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )

        def done(plan: SmartSplitPlan):
            self.smart_split_plan = plan
            blanks_txt = (
                f"\nHojas en blanco descartadas: {', '.join(map(str, plan.discarded_blank_pages))}"
                if plan.discarded_blank_pages
                else ""
            )
            self.lbl_sp_before.configure(
                text=f"📄 ANTES: {os.path.basename(plan.source_pdf)}\n"
                f"Total: {plan.total_source_pages} pág(s) ({format_size(plan.source_size_bytes)}){blanks_txt}"
            )
            self.lbl_sp_after.configure(
                text=f"✂️ DESPUÉS: 1 PDF ({plan.total_source_pages} págs.)  ➜  {len(plan.groups)} PDF(s) independientes"
            )
            self.tree_sp.delete(*self.tree_sp.get_children())
            for idx, g in enumerate(plan.groups):
                self.tree_sp.insert(
                    "",
                    "end",
                    iid=str(idx),
                    values=(g.index, g.target_filename, g.page_range_str, len(g.page_indices), g.cut_reason),
                )
            if plan.groups:
                self.tree_sp.selection_set("0")
                self._sp_on_select_group()
            self.var_status.set(
                f"Previsualización lista: {plan.total_source_pages} págs. se dividirán en {len(plan.groups)} PDF(s). "
                "Revisa y presiona '2. Ejecutar División Ahora'."
            )

        self._run_background(task, done)

    def _sp_on_select_group(self, _e=None):
        self.sp_preview_canvas.delete("all")
        if not self.smart_split_plan:
            return
        sel = self.tree_sp.selection()
        if not sel:
            return
        idx = int(sel[0])
        if not (0 <= idx < len(self.smart_split_plan.groups)):
            return
        g = self.smart_split_plan.groups[idx]
        if g.first_page_thumb:
            im = Image.open(io.BytesIO(g.first_page_thumb))
            cw = max(self.sp_preview_canvas.winfo_width(), 280) - 12
            ch = max(self.sp_preview_canvas.winfo_height(), 240) - 12
            im.thumbnail((cw, ch), Image.Resampling.LANCZOS)
            self._sp_preview_photo = ImageTk.PhotoImage(im)
            self.sp_preview_canvas.create_image(cw // 2 + 6, ch // 2 + 6, image=self._sp_preview_photo, anchor="center")

    def _sp_edit_group_name(self, _e=None):
        if not self.smart_split_plan:
            return
        sel = self.tree_sp.selection()
        if not sel:
            return
        idx = int(sel[0])
        if not (0 <= idx < len(self.smart_split_plan.groups)):
            return
        g = self.smart_split_plan.groups[idx]
        new_name = simpledialog.askstring(
            "Editar Nombre del PDF Dividido",
            f"Nombre para el documento #{g.index} ({g.page_range_str}):",
            initialvalue=g.target_filename,
            parent=self,
        )
        if not new_name or not new_name.strip():
            return
        clean = new_name.strip()
        if not clean.lower().endswith(".pdf"):
            clean += ".pdf"
        g.target_filename = clean
        self.tree_sp.item(
            str(idx),
            values=(g.index, g.target_filename, g.page_range_str, len(g.page_indices), g.cut_reason),
        )

    def _sp_execute_plan(self):
        outdir = self.var_sp_outdir.get().strip()
        if not outdir:
            mb.showwarning("Carpeta requerida", "Selecciona una carpeta de salida.", parent=self)
            return
        if self.smart_split_plan is None or not self.smart_split_plan.groups:
            mb.showinfo(
                "Previsualiza primero",
                "Primero presiona '👁️ 1. Previsualizar División (Antes / Después)' para verificar los cortes y nombres.",
                parent=self,
            )
            return
        plan = self.smart_split_plan
        do_ocr = bool(self.var_sp_ocr.get())
        if not mb.askyesno(
            "Confirmar División Inteligente",
            f"Se dividirán {plan.total_source_pages} páginas en {len(plan.groups)} PDF(s) en:\n{outdir}\n\n¿Continuar?",
            parent=self,
        ):
            return

        def task(progress_cb, cancel_ev):
            return execute_smart_split_plan(
                plan=plan,
                output_dir=outdir,
                make_searchable=do_ocr,
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )

        def done(results):
            self.var_status.set(f"División ejecutada: {len(results)} PDF(s) creados en {outdir}.")
            mb.showinfo("División Completada", f"Se crearon {len(results)} documento(s) PDF en:\n{outdir}", parent=self)

        self._run_background(task, done)

    def _f_pick_dir(self):
        d = filedialog.askdirectory(title="Carpeta con PDFs Escaneados", parent=self)
        if d:
            self.var_find_dir.set(d)

    def _f_run_search(self):
        folder = self.var_find_dir.get().strip()
        q = self.var_find_query.get().strip()
        if not folder or not os.path.isdir(folder):
            mb.showwarning("Carpeta requerida", "Selecciona una carpeta válida.", parent=self)
            return
        if not q:
            mb.showwarning("Texto requerido", "Escribe una palabra o código para buscar.", parent=self)
            return
        self.tree_find.delete(*self.tree_find.get_children())
        rec = bool(self.var_find_rec.get())
        use_ocr = bool(self.var_find_ocr.get())

        def task(progress_cb, cancel_ev):
            return search_text_in_pdf_folder(
                folder=folder,
                query=q,
                recursive=rec,
                use_ocr=use_ocr,
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )

        def done(hits):
            for path, pno, snip in hits:
                self.tree_find.insert("", "end", iid=path, values=(os.path.relpath(path, folder), pno, snip))
            self.var_status.set(f"Búsqueda finalizada: {len(hits)} coincidencia(s) encontrada(s).")

        self._run_background(task, done)

    def _f_open_selected(self, _e=None):
        sel = self.tree_find.selection()
        if sel and os.path.isfile(sel[0]):
            try:
                os.startfile(sel[0])
            except Exception as e:
                mb.showerror("Error", str(e), parent=self)

    # =========================================================================
    # PESTAÑA 4: ORDENAR EN CARPETAS, SUBCARPETAS Y DUPLICADOS
    # =========================================================================
    def _build_tab_organize(self):
        self.var_org_src = tk.StringVar(value="")
        self.var_org_dst = tk.StringVar(value="")
        self.var_org_rec = tk.BooleanVar(value=True)
        self.var_org_op = tk.StringVar(value="copy")  # copy | move
        self.var_org_mode = tk.StringVar(value=ORGANIZE_MODES[0][1])
        self.var_org_regex_preset = tk.StringVar(value=REGEX_PRESETS[0][0])
        self.var_org_regex = tk.StringVar(value=REGEX_PRESETS[0][1])
        self.var_org_delim = tk.StringVar(value="_")
        self.var_org_rename = tk.StringVar(value="keep")
        self.var_org_use_prefix = tk.BooleanVar(value=True)
        self.var_org_custom_prefix = tk.StringVar(value="")
        self.var_org_use_office = tk.BooleanVar(value=True)
        self.var_org_default_office = tk.StringVar(value="")
        self.var_org_keep_orig = tk.BooleanVar(value=False)
        self.var_org_use_db = tk.BooleanVar(value=True)
        self.var_org_dup_exact = tk.BooleanVar(value=True)
        self.var_org_dup_visual = tk.BooleanVar(value=False)
        self.var_org_dup_action = tk.StringVar(value="folder")  # folder | skip
        self.var_org_ocr = tk.BooleanVar(value=True)
        self.var_org_fast = tk.BooleanVar(value=True)
        self.var_org_cache = tk.BooleanVar(value=True)

        self._org_mode_label_to_key = {lbl: k for k, lbl in ORGANIZE_MODES}

        # Panel superior de carpetas origen/destino + reglas
        cfg = ttk.Frame(self.tab_org)
        cfg.pack(fill="x", pady=(0, 6))

        # Izquierda: Carpetas + Modo + Duplicados
        left_cfg = ttk.LabelFrame(cfg, text=" 1. Carpetas, Criterio de Subcarpetas y Duplicados ", padding=8)
        left_cfg.pack(side="left", fill="both", expand=True, padx=(0, 6))
        left_cfg.columnconfigure(1, weight=1)

        ttk.Label(left_cfg, text="Carpeta Origen:").grid(row=0, column=0, sticky="w", padx=4, pady=2)
        ttk.Entry(left_cfg, textvariable=self.var_org_src).grid(row=0, column=1, sticky="ew", padx=4, pady=2)
        ttk.Button(left_cfg, text="📁...", width=4, command=self._org_pick_src).grid(row=0, column=2, padx=2, pady=2)
        ttk.Checkbutton(left_cfg, text="Subcarpetas", variable=self.var_org_rec).grid(row=0, column=3, padx=4, pady=2)

        ttk.Label(left_cfg, text="Carpeta Destino:").grid(row=1, column=0, sticky="w", padx=4, pady=2)
        ttk.Entry(left_cfg, textvariable=self.var_org_dst).grid(row=1, column=1, sticky="ew", padx=4, pady=2)
        ttk.Button(left_cfg, text="📁...", width=4, command=self._org_pick_dst).grid(row=1, column=2, padx=2, pady=2)

        f_op = ttk.Frame(left_cfg)
        f_op.grid(row=1, column=3, padx=4, pady=2, sticky="w")
        ttk.Radiobutton(f_op, text="Copiar", variable=self.var_org_op, value="copy").pack(side="left", padx=2)
        ttk.Radiobutton(f_op, text="Mover", variable=self.var_org_op, value="move").pack(side="left", padx=2)

        ttk.Label(left_cfg, text="Organizar por:").grid(row=2, column=0, sticky="w", padx=4, pady=3)
        cbx_om = ttk.Combobox(
            left_cfg,
            textvariable=self.var_org_mode,
            values=[lbl for _k, lbl in ORGANIZE_MODES],
            state="readonly",
        )
        cbx_om.grid(row=2, column=1, columnspan=3, sticky="ew", padx=4, pady=3)

        # Fila 3: Regex + Delimitador prefijo
        f_rx = ttk.Frame(left_cfg)
        f_rx.grid(row=3, column=0, columnspan=4, sticky="ew", padx=2, pady=2)
        ttk.Label(f_rx, text="Regex (si aplica):").pack(side="left", padx=(2, 4))
        cbx_orx = ttk.Combobox(f_rx, textvariable=self.var_org_regex_preset, values=[k for k, _ in REGEX_PRESETS], state="readonly", width=24)
        cbx_orx.pack(side="left", padx=2)
        cbx_orx.bind("<<ComboboxSelected>>", self._org_on_regex_preset)
        ttk.Entry(f_rx, textvariable=self.var_org_regex, width=22).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Label(f_rx, text="Delim. Prefijo:").pack(side="left", padx=(4, 2))
        ttk.Entry(f_rx, textvariable=self.var_org_delim, width=4).pack(side="left", padx=2)

        # Fila 4a: Nombre final — Prefijo opcional (MARGESI / ACTA / FICHA o personalizado) + Original
        f_rn1 = ttk.Frame(left_cfg)
        f_rn1.grid(row=4, column=0, columnspan=4, sticky="ew", padx=2, pady=2)
        ttk.Label(f_rn1, text="Nombre PDF:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 4))
        ttk.Checkbutton(
            f_rn1,
            text="Prefijo (MARGESI/ACTA/FICHA)",
            variable=self.var_org_use_prefix,
            command=self._org_on_name_opts_change,
        ).pack(side="left", padx=3)
        ttk.Label(f_rn1, text="Otro prefijo:").pack(side="left", padx=(6, 2))
        ent_cpref = ttk.Entry(f_rn1, textvariable=self.var_org_custom_prefix, width=15)
        ent_cpref.pack(side="left", padx=2)
        ent_cpref.bind("<KeyRelease>", self._org_on_name_opts_change)
        ttk.Checkbutton(
            f_rn1,
            text="Conservar nombre original",
            variable=self.var_org_keep_orig,
            command=self._org_on_name_opts_change,
        ).pack(side="left", padx=(8, 2))

        # Fila 4b: Nombre final — Oficina (OCR/BD) + Oficina por defecto + Ejemplo en vivo
        f_rn2 = ttk.Frame(left_cfg)
        f_rn2.grid(row=5, column=0, columnspan=4, sticky="ew", padx=2, pady=2)
        ttk.Checkbutton(
            f_rn2,
            text="Incluir Oficina (OCR/BD)",
            variable=self.var_org_use_office,
            command=self._org_on_name_opts_change,
        ).pack(side="left", padx=(2, 4))
        ttk.Label(f_rn2, text="Oficina por defecto:").pack(side="left", padx=(4, 2))
        ent_dofi = ttk.Entry(f_rn2, textvariable=self.var_org_default_office, width=18)
        ent_dofi.pack(side="left", padx=2)
        ent_dofi.bind("<KeyRelease>", self._org_on_name_opts_change)
        ttk.Checkbutton(f_rn2, text="🔗 BD ACONTAR", variable=self.var_org_use_db).pack(side="left", padx=(6, 4))
        self.lbl_org_name_example = ttk.Label(f_rn2, text="", style="Muted.TLabel")
        self.lbl_org_name_example.pack(side="left", padx=(6, 2))

        # Fila 6: Duplicados y OCR
        f_dp = ttk.Frame(left_cfg)
        f_dp.grid(row=6, column=0, columnspan=4, sticky="w", padx=2, pady=2)
        ttk.Checkbutton(f_dp, text="Usar Windows OCR", variable=self.var_org_ocr).pack(side="left", padx=4)
        ttk.Checkbutton(f_dp, text="Duplicados exactos", variable=self.var_org_dup_exact).pack(side="left", padx=4)
        ttk.Checkbutton(f_dp, text="Duplicados visuales (Pág. 1)", variable=self.var_org_dup_visual).pack(side="left", padx=4)
        ttk.Radiobutton(f_dp, text="A _DUPLICADOS", variable=self.var_org_dup_action, value="folder").pack(side="left", padx=(8, 2))
        ttk.Radiobutton(f_dp, text="Omitir", variable=self.var_org_dup_action, value="skip").pack(side="left", padx=2)

        # Fila 7: Rendimiento y Caché OCR
        f_spd = ttk.Frame(left_cfg)
        f_spd.grid(row=7, column=0, columnspan=4, sticky="w", padx=2, pady=2)
        ttk.Checkbutton(
            f_spd,
            text="⚡ Modo Rápido (Encabezado Pág. 1 + Multi-hilo)",
            variable=self.var_org_fast,
        ).pack(side="left", padx=4)
        ttk.Checkbutton(
            f_spd,
            text="💾 Caché OCR (re-análisis instantáneo)",
            variable=self.var_org_cache,
        ).pack(side="left", padx=6)
        ttk.Button(f_spd, text="🧹 Limpiar Caché", command=self._clear_ocr_cache_action).pack(side="left", padx=6)

        self._org_update_name_example()

        # Derecha: Editor de Reglas de Categorías / Subcarpetas
        right_cfg = ttk.LabelFrame(cfg, text=" 2. Reglas de Subcarpetas (Carpeta = frase1, frase2) ", padding=6)
        right_cfg.pack(side="right", fill="both", expand=False)

        f_rules_wrap = ttk.Frame(right_cfg)
        f_rules_wrap.pack(fill="both", expand=True)
        self.txt_org_rules = tk.Text(f_rules_wrap, width=48, height=7, font=("Consolas", 8), wrap="none")
        sc_rules = ttk.Scrollbar(f_rules_wrap, orient="vertical", command=self.txt_org_rules.yview)
        sc_rules_x = ttk.Scrollbar(right_cfg, orient="horizontal", command=self.txt_org_rules.xview)
        self.txt_org_rules.configure(yscrollcommand=sc_rules.set, xscrollcommand=sc_rules_x.set)
        self.txt_org_rules.pack(side="left", fill="both", expand=True)
        sc_rules.pack(side="right", fill="y")
        sc_rules_x.pack(fill="x")
        self.txt_org_rules.insert("1.0", format_category_rules_text(load_saved_category_rules()))

        f_rules_btns = ttk.Frame(right_cfg)
        f_rules_btns.pack(fill="x", pady=(4, 0))
        ttk.Button(f_rules_btns, text="➕ Agregar Carpeta", command=self._org_add_category_dialog).pack(side="left", padx=(0, 3))
        ttk.Button(f_rules_btns, text="💾 Guardar Reglas", command=self._org_save_rules).pack(side="left", padx=3)
        ttk.Button(f_rules_btns, text="↺ Patrimoniales", command=self._org_reset_rules).pack(side="right")

        # Barra de acciones del plan
        act = ttk.Frame(self.tab_org)
        act.pack(fill="x", pady=(0, 6))
        ttk.Button(act, text="🔎 1. Analizar y Previsualizar Plan", command=self._org_analyze_plan).pack(side="left", padx=3)
        ttk.Button(act, text="✅ 2. Ejecutar Ordenamiento", command=self._org_execute_plan).pack(side="left", padx=6)
        ttk.Button(act, text="✏️ Editar Carpeta / Nombre", command=self._org_edit_row_folder).pack(side="left", padx=4)
        ttk.Button(act, text="↩ Deshacer Último Movimiento", command=self._org_undo).pack(side="left", padx=4)
        ttk.Button(act, text="📊 Exportar Reporte CSV", command=self._org_export_csv).pack(side="left", padx=4)
        ttk.Button(act, text="📂 Abrir Destino", command=self._org_open_dest).pack(side="right", padx=4)

        self.lbl_org_summary = ttk.Label(act, text="Sin plan analizado aún.", style="Muted.TLabel")
        self.lbl_org_summary.pack(side="right", padx=12)

        # Tabla de previsualización del plan (ANTES vs DESPUÉS) con scroll
        cols = ("origen", "pags", "dato", "oficina", "subcarpeta", "nombre_final", "estado")
        self.tree_org = self._create_scrolled_treeview(
            self.tab_org,
            columns=cols,
            col_specs=[
                ("origen", "ANTES: Archivo Origen", 190, "w"),
                ("pags", "Págs", 45, "center"),
                ("dato", "Categoría / Dato", 160, "w"),
                ("oficina", "Oficina Detectada", 180, "w"),
                ("subcarpeta", "DESPUÉS: Subcarpeta", 175, "w"),
                ("nombre_final", "DESPUÉS: Nombre Final (doble clic editar)", 250, "w"),
                ("estado", "Estado", 140, "w"),
            ],
            height=13,
        )
        self.tree_org.tag_configure("dup", background="#fef3c7", foreground="#92400e")
        self.tree_org.tag_configure("err", background="#fee2e2", foreground="#991b1b")
        self.tree_org.tag_configure("ok", background="#f0fdf4", foreground="#166534")
        self.tree_org.bind("<<TreeviewSelect>>", self._org_on_row_select)
        self.tree_org.bind("<Double-1>", self._org_edit_row_folder)

        # Barra comparadora rápida ANTES -> DESPUÉS
        cmp_org = tk.Frame(self.tab_org, bg="#f8fafc", bd=1, relief="groove")
        cmp_org.pack(fill="x", pady=(4, 0))
        self.lbl_org_before = tk.Label(cmp_org, text="ANTES: (selecciona una fila)", bg="#fef2f2", fg="#991b1b", font=("Segoe UI", 8, "bold"), padx=8, pady=4, anchor="w")
        self.lbl_org_before.pack(side="left", fill="x", expand=True)
        tk.Label(cmp_org, text="  ➜  ", bg="#f8fafc", fg="#0f172a", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.lbl_org_after = tk.Label(cmp_org, text="DESPUÉS: (selecciona una fila)", bg="#f0fdf4", fg="#166534", font=("Segoe UI", 8, "bold"), padx=8, pady=4, anchor="w")
        self.lbl_org_after.pack(side="left", fill="x", expand=True)

    def _org_pick_src(self):
        d = filedialog.askdirectory(title="Carpeta Origen con PDFs Escaneados", parent=self)
        if d:
            self.var_org_src.set(d)
            if not self.var_org_dst.get().strip():
                self.var_org_dst.set(os.path.join(d, "PDFs_Ordenados"))

    def _org_pick_dst(self):
        d = filedialog.askdirectory(title="Carpeta Destino para Subcarpetas Ordenadas", parent=self)
        if d:
            self.var_org_dst.set(d)

    def _org_on_regex_preset(self, _e=None):
        sel = self.var_org_regex_preset.get()
        for k, pat in REGEX_PRESETS:
            if k == sel:
                self.var_org_regex.set(pat)
                break

    def _org_reset_rules(self):
        self.txt_org_rules.delete("1.0", tk.END)
        self.txt_org_rules.insert("1.0", format_category_rules_text(DEFAULT_CATEGORY_RULES))
        try:
            save_category_rules(self.txt_org_rules.get("1.0", tk.END))
        except Exception:
            pass
        self.var_status.set("Reglas patrimoniales por defecto restauradas (Margesís, Fichas de Levantamiento, Actas de Asignación, etc.).")

    def _org_save_rules(self):
        raw = self.txt_org_rules.get("1.0", tk.END).strip()
        parsed = parse_category_rules_text(raw)
        if not parsed:
            mb.showwarning("Reglas vacías", "Define al menos una regla con el formato:\nNombre_Carpeta = frase1, frase2", parent=self)
            return
        try:
            saved_path = save_category_rules(raw)
            self.var_status.set(f"Reglas guardadas ({len(parsed)} carpeta(s)): {os.path.basename(saved_path)}")
            mb.showinfo("Reglas Guardadas", f"Se guardaron {len(parsed)} regla(s) de carpetas.\nSe cargarán automáticamente la próxima vez.", parent=self)
        except Exception as e:
            mb.showerror("Error al guardar", str(e), parent=self)

    def _org_add_category_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("Agregar Carpeta / Regla de Separación")
        dlg.geometry("460x220")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()
        aplicar_acento_ventana(dlg)

        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="Nombre de la Carpeta Destino (ej. Margesis, Planos, Contratos):", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        var_cat = tk.StringVar(value="")
        ent_cat = ttk.Entry(frm, textvariable=var_cat)
        ent_cat.pack(fill="x", pady=(3, 10))

        ttk.Label(frm, text="Palabras o frases clave dentro del PDF o nombre (separadas por coma):", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        var_kws = tk.StringVar(value="")
        ent_kws = ttk.Entry(frm, textvariable=var_kws)
        ent_kws.pack(fill="x", pady=(3, 4))
        ttk.Label(
            frm,
            text="Ej.: ficha de levantamiento, levantamiento de informacion, toma de inventario",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 12))

        def _confirm():
            cat_clean = sanitize_path_segment(var_cat.get().strip(), fallback="")
            kws_list = [k.strip() for k in var_kws.get().split(",") if k.strip()]
            if not cat_clean:
                mb.showwarning("Nombre requerido", "Escribe un nombre válido para la carpeta.", parent=dlg)
                return
            if not kws_list:
                mb.showwarning("Palabras clave", "Escribe al menos una palabra o frase clave separada por coma.", parent=dlg)
                return
            new_line = f"{cat_clean} = {', '.join(kws_list)}"
            cur_text = self.txt_org_rules.get("1.0", tk.END).rstrip()
            if cur_text:
                self.txt_org_rules.delete("1.0", tk.END)
                self.txt_org_rules.insert("1.0", cur_text + "\n" + new_line)
            else:
                self.txt_org_rules.insert("1.0", new_line)
            try:
                save_category_rules(self.txt_org_rules.get("1.0", tk.END))
            except Exception:
                pass
            self.var_status.set(f"Carpeta '{cat_clean}' agregada y guardada en las reglas.")
            dlg.destroy()

        btns = ttk.Frame(frm)
        btns.pack(fill="x")
        ttk.Button(btns, text="Cancelar", command=dlg.destroy).pack(side="right", padx=(4, 0))
        ttk.Button(btns, text="➕ Agregar y Guardar", command=_confirm).pack(side="right")
        ent_cat.focus_set()

    def _org_update_name_example(self):
        ex = build_organized_filename(
            orig_filename="SCAN_001.pdf",
            category="Margesis",
            office="OFICINA DE LOGISTICA",
            include_prefix=bool(self.var_org_use_prefix.get()),
            custom_prefix=self.var_org_custom_prefix.get().strip(),
            include_office=bool(self.var_org_use_office.get()),
            default_office=self.var_org_default_office.get().strip(),
            keep_original_name=bool(self.var_org_keep_orig.get()),
        )
        self.lbl_org_name_example.configure(text=f"Ej.: {ex}")

    def _org_on_name_opts_change(self, _e=None):
        self._org_update_name_example()
        if not self.org_plan:
            return
        dst_root = self.var_org_dst.get().strip() or os.path.join(self.var_org_src.get().strip(), "PDFs_Ordenados")
        rebuild_organization_plan_filenames(
            plan=self.org_plan,
            dest_dir=dst_root,
            include_prefix=bool(self.var_org_use_prefix.get()),
            custom_prefix=self.var_org_custom_prefix.get().strip(),
            include_office=bool(self.var_org_use_office.get()),
            default_office=self.var_org_default_office.get().strip(),
            keep_original_name=bool(self.var_org_keep_orig.get()),
        )
        self._org_refresh_tree()

    def _org_refresh_tree(self):
        cur_sel = self.tree_org.selection()
        self.tree_org.delete(*self.tree_org.get_children())
        dups = 0
        folders = set()
        for idx, it in enumerate(self.org_plan):
            if it.is_duplicate:
                dups += 1
                tag = "dup"
            elif it.status.startswith("Error"):
                tag = "err"
            else:
                tag = "ok"
            if it.target_subfolder and it.target_subfolder != "(Omitido)":
                folders.add(it.target_subfolder)
            self.tree_org.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    it.rel_source,
                    it.page_count,
                    it.detected_info,
                    it.detected_office or "—",
                    it.target_subfolder,
                    it.target_filename,
                    it.status,
                ),
                tags=(tag,),
            )
        if cur_sel and self.tree_org.exists(cur_sel[0]):
            self.tree_org.selection_set(cur_sel[0])
        elif self.org_plan:
            self.tree_org.selection_set("0")
        self._org_on_row_select()
        return len(folders), dups

    def _org_edit_row_folder(self, _e=None):
        sel = self.tree_org.selection()
        if not sel or not self.org_plan:
            mb.showinfo("Editar Fila", "Selecciona primero una fila en el plan analizado.", parent=self)
            return
        idx = int(sel[0])
        if not (0 <= idx < len(self.org_plan)):
            return
        it = self.org_plan[idx]
        if it.status.startswith("Error"):
            return

        # Opciones sugeridas: carpetas definidas en reglas + subcarpetas ya presentes en el plan
        parsed_rules = parse_category_rules_text(self.txt_org_rules.get("1.0", tk.END))
        choices: List[str] = []
        seen = set()
        for c, _ in parsed_rules:
            sc = sanitize_path_segment(c, fallback="")
            if sc and sc not in seen:
                seen.add(sc)
                choices.append(sc)
        for p_item in self.org_plan:
            if p_item.target_subfolder and p_item.target_subfolder not in ("(Omitido)",) and p_item.target_subfolder not in seen:
                seen.add(p_item.target_subfolder)
                choices.append(p_item.target_subfolder)
        if "Sin_Clasificar" not in seen:
            choices.append("Sin_Clasificar")

        dlg = tk.Toplevel(self)
        dlg.title("Editar Carpeta, Oficina y Nombre Final")
        dlg.geometry("500x290")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()
        aplicar_acento_ventana(dlg)

        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=f"Archivo: {it.rel_source}", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 8))

        ttk.Label(frm, text="Subcarpeta destino (ej. Margesis, Actas_Asignacion, Fichas_Levantamiento):").pack(anchor="w")
        var_sub = tk.StringVar(value=it.target_subfolder if it.target_subfolder != "(Omitido)" else "")
        cbx = ttk.Combobox(frm, textvariable=var_sub, values=choices)
        cbx.pack(fill="x", pady=(2, 8))

        ttk.Label(frm, text="Oficina (al cambiarla actualiza el nombre sugerido):").pack(anchor="w")
        var_ofi = tk.StringVar(value=it.detected_office or "")
        ent_ofi = ttk.Entry(frm, textvariable=var_ofi)
        ent_ofi.pack(fill="x", pady=(2, 8))

        ttk.Label(frm, text="Nombre final del archivo PDF:").pack(anchor="w")
        var_fname = tk.StringVar(value=it.target_filename)
        ent_fn = ttk.Entry(frm, textvariable=var_fname)
        ent_fn.pack(fill="x", pady=(2, 12))

        def _recalc_from_ofi(_ev=None):
            new_cat = var_sub.get().strip().split("/")[-1].split("\\")[-1]
            proposed = build_organized_filename(
                orig_filename=os.path.basename(it.source_path),
                category=new_cat or it.detected_category,
                office=var_ofi.get().strip(),
                detected_info=it.detected_info,
                include_prefix=bool(self.var_org_use_prefix.get()),
                custom_prefix=self.var_org_custom_prefix.get().strip(),
                include_office=bool(self.var_org_use_office.get()),
                default_office=self.var_org_default_office.get().strip(),
                keep_original_name=bool(self.var_org_keep_orig.get()),
            )
            var_fname.set(proposed)

        ent_ofi.bind("<KeyRelease>", _recalc_from_ofi)
        cbx.bind("<<ComboboxSelected>>", _recalc_from_ofi)

        def _apply():
            raw_sub = var_sub.get().strip().replace("\\", "/")
            parts = [sanitize_path_segment(p, fallback="") for p in raw_sub.split("/") if p.strip()]
            parts = [p for p in parts if p]
            if not parts:
                mb.showwarning("Carpeta inválida", "Indica un nombre de carpeta destino válido.", parent=dlg)
                return
            new_sub = os.path.join(*parts)
            raw_fn = var_fname.get().strip()
            if not raw_fn:
                mb.showwarning("Nombre inválido", "Indica un nombre de archivo PDF válido.", parent=dlg)
                return
            stem_fn = sanitize_path_segment(Path(raw_fn).stem, fallback="Documento", max_len=120)
            clean_fn = f"{stem_fn}.pdf"
            dst_root = self.var_org_dst.get().strip() or os.path.join(self.var_org_src.get().strip(), "PDFs_Ordenados")
            it.target_subfolder = new_sub
            it.detected_category = parts[-1]
            it.detected_office = var_ofi.get().strip()
            it.target_filename = clean_fn
            it.target_full_path = os.path.join(dst_root, new_sub, clean_fn)
            it.manual_name = True
            it.detected_info = f"{new_sub} (manual)"
            it.status = "Ajustado manualmente"
            n_folders, n_dups = self._org_refresh_tree()
            self.lbl_org_summary.configure(
                text=f"Total: {len(self.org_plan)} PDF(s) | Subcarpetas: {n_folders} | Duplicados: {n_dups}"
            )
            self.var_status.set(f"Fila actualizada -> {new_sub}/{clean_fn}")
            dlg.destroy()

        btns = ttk.Frame(frm)
        btns.pack(fill="x")
        ttk.Button(btns, text="Cancelar", command=dlg.destroy).pack(side="right", padx=(4, 0))
        ttk.Button(btns, text="✅ Aplicar Cambios", command=_apply).pack(side="right")
        ent_ofi.focus_set()

    def _clear_ocr_cache_action(self):
        cnt = get_ocr_cache_count()
        if cnt == 0:
            mb.showinfo("Caché OCR", "El caché OCR ya está vacío.", parent=self)
            return
        if not mb.askyesno(
            "Limpiar Caché OCR",
            f"Hay {cnt} archivo(s) en caché de texto/OCR.\n¿Deseas limpiar el caché para forzar una lectura desde cero?",
            parent=self,
        ):
            return
        removed = clear_ocr_cache()
        self.var_status.set(f"Caché OCR limpiado ({removed} registro(s) eliminado(s)).")

    def _org_analyze_plan(self):
        src = self.var_org_src.get().strip()
        dst = self.var_org_dst.get().strip()
        if not src or not os.path.isdir(src):
            mb.showwarning("Carpeta Origen", "Selecciona una carpeta de origen válida.", parent=self)
            return
        if not dst:
            dst = os.path.join(src, "PDFs_Ordenados")
            self.var_org_dst.set(dst)

        mode = self._org_mode_label_to_key.get(self.var_org_mode.get(), "category_ocr")
        rules = parse_category_rules_text(self.txt_org_rules.get("1.0", tk.END))
        regex_pat = self.var_org_regex.get().strip() or r"\b(\d{8})\b"
        delim = self.var_org_delim.get() or "_"
        rename_mode = self.var_org_rename.get()
        inc_pref = bool(self.var_org_use_prefix.get())
        cust_pref = self.var_org_custom_prefix.get().strip()
        inc_ofi = bool(self.var_org_use_office.get())
        def_ofi = self.var_org_default_office.get().strip()
        keep_orig = bool(self.var_org_keep_orig.get())
        use_db = bool(self.var_org_use_db.get())
        rec = bool(self.var_org_rec.get())
        dup_ex = bool(self.var_org_dup_exact.get())
        dup_vis = bool(self.var_org_dup_visual.get())
        dup_act = self.var_org_dup_action.get()
        use_ocr = bool(self.var_org_ocr.get())
        fast_mode = bool(self.var_org_fast.get())
        use_cache = bool(self.var_org_cache.get())

        self.tree_org.delete(*self.tree_org.get_children())
        self.org_plan.clear()

        def task(progress_cb, cancel_ev):
            t0 = time.perf_counter()
            plan = plan_folder_organization(
                source_dir=src,
                dest_dir=dst,
                mode=mode,
                recursive=rec,
                category_rules=rules,
                regex_pattern=regex_pat,
                prefix_delimiter=delim,
                rename_mode=rename_mode,
                include_prefix=inc_pref,
                custom_prefix=cust_pref,
                include_office=inc_ofi,
                default_office=def_ofi,
                keep_original_name=keep_orig,
                use_acontar_db=use_db,
                detect_exact_dups=dup_ex,
                detect_visual_dups=dup_vis,
                duplicate_action=dup_act,
                use_ocr=use_ocr,
                fast_mode=fast_mode,
                use_cache=use_cache,
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )
            return plan, time.perf_counter() - t0

        def done(res):
            plan, elapsed = res
            self.org_plan = plan
            n_folders, dups = self._org_refresh_tree()
            ofi_hits = sum(1 for p in plan if p.detected_office)
            self.lbl_org_summary.configure(
                text=f"Total: {len(plan)} PDF(s) | Subcarpetas: {n_folders} | Oficinas: {ofi_hits} | Duplicados: {dups} | ⏱ {elapsed:.1f}s"
            )
            self.var_status.set(f"Plan analizado en {elapsed:.1f}s ({ofi_hits} oficinas detectadas). Puedes activar/desactivar Prefijo u Oficina en vivo.")

        self._run_background(task, done)

    def _org_on_row_select(self, _e=None):
        sel = self.tree_org.selection()
        if not sel or not self.org_plan:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.org_plan):
            it = self.org_plan[idx]
            self.lbl_org_before.configure(text=f"ANTES: {it.rel_source}")
            dest_rel = os.path.join(it.target_subfolder, it.target_filename) if it.target_subfolder else it.target_filename
            self.lbl_org_after.configure(text=f"DESPUÉS: {dest_rel}")

    def _org_execute_plan(self):
        if not self.org_plan:
            mb.showwarning("Sin plan", "Primero presiona '1. Analizar y Previsualizar Plan'.", parent=self)
            return
        op = self.var_org_op.get()
        verb = "MOVER" if op == "move" else "COPIAR"
        if not mb.askyesno(
            "Confirmar Ordenamiento",
            f"¿Deseas {verb} {len(self.org_plan)} archivo(s) PDF hacia las subcarpetas mostradas en el plan?",
            parent=self,
        ):
            return
        plan_copy = list(self.org_plan)

        def task(progress_cb, cancel_ev):
            return execute_folder_organization(
                plan_copy,
                operation=op,
                undo_log_path=UNDO_LOG_FILE if op == "move" else None,
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )

        def done(res):
            ok_c, skip_c, err_c = res
            self.var_status.set(f"Ordenamiento finalizado: {ok_c} OK, {skip_c} omitido(s), {err_c} error(es).")
            extra = "\n(Puedes revertir el movimiento con '↩ Deshacer Último Movimiento')" if op == "move" else ""
            mb.showinfo(
                "Ordenamiento Completado",
                f"Operación ({verb}) terminada:\n• Procesados: {ok_c}\n• Omitidos: {skip_c}\n• Errores: {err_c}{extra}",
                parent=self,
            )

        self._run_background(task, done)

    def _org_undo(self):
        if not os.path.isfile(UNDO_LOG_FILE):
            mb.showinfo("Deshacer", "No hay ningún movimiento reciente pendiente de deshacer.", parent=self)
            return
        if not mb.askyesno("Deshacer Último Movimiento", "¿Restaurar todos los PDFs movidos a su carpeta original?", parent=self):
            return
        restored, errs = undo_last_organization(UNDO_LOG_FILE)
        self.var_status.set(f"Deshacer completado: {restored} restaurado(s), {errs} error(es).")
        mb.showinfo("Deshacer Completado", f"Se restauraron {restored} archivo(s) a su ubicación original (errores: {errs}).", parent=self)

    def _org_export_csv(self):
        if not self.org_plan:
            mb.showwarning("Sin plan", "Analiza un plan primero para exportar el reporte.", parent=self)
            return
        out = filedialog.asksaveasfilename(
            title="Exportar Plan de Ordenamiento CSV",
            defaultextension=".csv",
            initialfile="plan_ordenamiento_pdfs.csv",
            filetypes=[("Archivo CSV", "*.csv")],
            parent=self,
        )
        if not out:
            return
        export_plan_csv(self.org_plan, out)
        mb.showinfo("CSV Exportado", f"Reporte guardado en:\n{out}", parent=self)

    def _org_open_dest(self):
        d = self.var_org_dst.get().strip()
        if d and os.path.isdir(d):
            try:
                os.startfile(d)
            except Exception as e:
                mb.showerror("Error", str(e), parent=self)
        else:
            mb.showinfo("Carpeta Destino", "La carpeta destino aún no existe.", parent=self)

    # =========================================================================
    # PESTAÑA 5: DIAGNÓSTICO DE TIPO DE PDF, PROPUESTA DE ORDEN Y RENOMBRADO
    # =========================================================================
    def _build_tab_diagnosis(self):
        self.var_d_src = tk.StringVar(value="")
        self.var_d_dst = tk.StringVar(value="")
        self.var_d_rec = tk.BooleanVar(value=True)
        self.var_d_ocr = tk.BooleanVar(value=True)
        self.var_d_db = tk.BooleanVar(value=True)
        self.var_d_vdup = tk.BooleanVar(value=False)
        self.var_d_fast = tk.BooleanVar(value=True)
        self.var_d_cache = tk.BooleanVar(value=True)
        self.var_d_qr = tk.BooleanVar(value=False)
        self.var_d_folder_tpl = tk.StringVar(value="{ANIO}/{MES}/{TIPO_CARPETA}")
        self.var_d_name_tpl = tk.StringVar(value="{FECHA}_{TIPO}_{NUMERO}_{DNI}")
        self.var_d_action = tk.StringVar(value="copy")  # copy | move | in_place
        self.var_d_dup_act = tk.StringVar(value="folder")  # folder | skip | keep

        # 1. Barra superior: carpetas + opciones de diagnóstico
        top = ttk.LabelFrame(self.tab_diag, text=" 1. Seleccionar Carpeta y Diagnosticar Tipos de PDF ", padding=6)
        top.pack(fill="x", pady=(0, 5))
        top.columnconfigure(1, weight=1)
        top.columnconfigure(4, weight=1)

        ttk.Label(top, text="Carpeta Origen:").grid(row=0, column=0, sticky="w", padx=4, pady=2)
        ttk.Entry(top, textvariable=self.var_d_src).grid(row=0, column=1, sticky="ew", padx=4, pady=2)
        ttk.Button(top, text="📁...", width=4, command=self._d_pick_src).grid(row=0, column=2, padx=(0, 8), pady=2)

        ttk.Label(top, text="Carpeta Destino:").grid(row=0, column=3, sticky="w", padx=4, pady=2)
        ttk.Entry(top, textvariable=self.var_d_dst).grid(row=0, column=4, sticky="ew", padx=4, pady=2)
        ttk.Button(top, text="📁...", width=4, command=self._d_pick_dst).grid(row=0, column=5, padx=2, pady=2)

        r_opt = ttk.Frame(top)
        r_opt.grid(row=1, column=0, columnspan=6, sticky="ew", padx=2, pady=(4, 1))
        ttk.Checkbutton(r_opt, text="Subcarpetas", variable=self.var_d_rec).pack(side="left", padx=3)
        ttk.Checkbutton(r_opt, text="Windows OCR", variable=self.var_d_ocr).pack(side="left", padx=4)
        ttk.Checkbutton(r_opt, text="⚡ Modo Rápido (Multi-hilo)", variable=self.var_d_fast).pack(side="left", padx=4)
        ttk.Checkbutton(r_opt, text="💾 Caché OCR", variable=self.var_d_cache).pack(side="left", padx=4)
        ttk.Checkbutton(r_opt, text="🔗 BD ACONTAR", variable=self.var_d_db).pack(side="left", padx=4)
        ttk.Checkbutton(r_opt, text="Leer QR/Barras", variable=self.var_d_qr).pack(side="left", padx=4)
        ttk.Checkbutton(r_opt, text="Dup. visuales", variable=self.var_d_vdup).pack(side="left", padx=4)
        ttk.Button(r_opt, text="🔬 1. Analizar PDFs y Proponer Orden", command=self._d_run_diagnosis).pack(side="right", padx=4)

        # 2. Panel medio: Diagnóstico (Izquierda) + Propuestas Automáticas (Derecha)
        mid = tk.PanedWindow(self.tab_diag, orient="horizontal", bg="#cbd5e1", sashwidth=5, bd=0)
        mid.pack(fill="x", pady=(0, 5))

        f_sum = ttk.LabelFrame(mid, text=" Diagnóstico del Lote ", padding=6)
        mid.add(f_sum, minsize=340, width=420)
        f_sum_wrap = ttk.Frame(f_sum)
        f_sum_wrap.pack(fill="both", expand=True)
        self.txt_d_summary = tk.Text(f_sum_wrap, height=7, font=("Segoe UI", 8), wrap="word", bg="#f8fafc", relief="flat")
        sc_dsum = ttk.Scrollbar(f_sum_wrap, orient="vertical", command=self.txt_d_summary.yview)
        self.txt_d_summary.configure(yscrollcommand=sc_dsum.set)
        self.txt_d_summary.pack(side="left", fill="both", expand=True)
        sc_dsum.pack(side="right", fill="y")
        self.txt_d_summary.insert("1.0", "Presiona '1. Analizar PDFs y Proponer Orden' para inspeccionar tu carpeta.\n\nEl sistema detectará si cada PDF es escaneado o digital, su tipo documental (Actas, Fichas, Facturas, Oficios, etc.), fechas, DNI, códigos y te propondrá los mejores esquemas de carpetas y renombrado.")
        self.txt_d_summary.configure(state="disabled")

        f_prop = ttk.LabelFrame(mid, text=" 2. Propuestas de Orden y Renombrado (Clic para previsualizar) ", padding=6)
        mid.add(f_prop, minsize=520, width=760)
        self.tree_d_props = self._create_scrolled_treeview(
            f_prop,
            columns=("score", "titulo", "carpetas", "nombre", "motivo"),
            col_specs=[
                ("score", "⭐", 45, "center"),
                ("titulo", "Propuesta Recomendada", 230, "w"),
                ("carpetas", "Subcarpetas", 165, "w"),
                ("nombre", "Nombre Inteligente", 180, "w"),
                ("motivo", "Por qué se propone", 220, "w"),
            ],
            height=5,
            selectmode="browse",
        )
        self.tree_d_props.bind("<<TreeviewSelect>>", self._d_on_proposal_select)

        # 3. Editor de Plantilla de Subcarpetas + Renombrado Inteligente (recalcula en vivo)
        tpl_box = ttk.LabelFrame(self.tab_diag, text=" 3. Ajustar Plantilla de Subcarpetas y Renombrado Inteligente ", padding=6)
        tpl_box.pack(fill="x", pady=(0, 5))
        tpl_box.columnconfigure(1, weight=1)
        tpl_box.columnconfigure(3, weight=1)

        ttk.Label(tpl_box, text="Subcarpetas:").grid(row=0, column=0, sticky="w", padx=4, pady=2)
        self.etr_d_folder = ttk.Entry(tpl_box, textvariable=self.var_d_folder_tpl)
        self.etr_d_folder.grid(row=0, column=1, sticky="ew", padx=4, pady=2)
        self.etr_d_folder.bind("<FocusIn>", lambda _e: setattr(self, "_diag_last_focused_entry", self.etr_d_folder))
        self.etr_d_folder.bind("<KeyRelease>", lambda _e: self._d_rebuild_plan_preview())

        ttk.Label(tpl_box, text="Nombre PDF:").grid(row=0, column=2, sticky="w", padx=(10, 4), pady=2)
        self.etr_d_name = ttk.Entry(tpl_box, textvariable=self.var_d_name_tpl)
        self.etr_d_name.grid(row=0, column=3, sticky="ew", padx=4, pady=2)
        self.etr_d_name.bind("<FocusIn>", lambda _e: setattr(self, "_diag_last_focused_entry", self.etr_d_name))
        self.etr_d_name.bind("<KeyRelease>", lambda _e: self._d_rebuild_plan_preview())
        self._diag_last_focused_entry = self.etr_d_name

        # Chips rápidos de campos inteligentes
        f_tok = ttk.Frame(tpl_box)
        f_tok.grid(row=1, column=0, columnspan=4, sticky="ew", padx=2, pady=(3, 2))
        ttk.Label(f_tok, text="Insertar campo:", style="Muted.TLabel").pack(side="left", padx=(2, 4))
        quick_tokens = [
            "{TIPO}", "{FECHA}", "{ANIO}", "{MES}", "{NUMERO}",
            "{DNI}", "{RUC}", "{COD_PAT}", "{COD_INT}", "{QR}",
            "{OFICINA}", "{RESPONSABLE}", "{TITULO}", "{ORIGINAL}", "{CONTADOR}",
        ]
        for tok in quick_tokens:
            ttk.Button(
                f_tok,
                text=tok,
                width=max(6, len(tok)),
                command=lambda t=tok: self._d_insert_token(t),
            ).pack(side="left", padx=1)

        # Modo de ejecución + Duplicados + Botones finales
        f_act = ttk.Frame(tpl_box)
        f_act.grid(row=2, column=0, columnspan=4, sticky="ew", padx=2, pady=(4, 0))
        ttk.Radiobutton(f_act, text="Copiar a subcarpetas", variable=self.var_d_action, value="copy", command=self._d_rebuild_plan_preview).pack(side="left", padx=4)
        ttk.Radiobutton(f_act, text="Mover a subcarpetas", variable=self.var_d_action, value="move", command=self._d_rebuild_plan_preview).pack(side="left", padx=4)
        ttk.Radiobutton(f_act, text="✏️ Solo Renombrar en el mismo lugar", variable=self.var_d_action, value="in_place", command=self._d_rebuild_plan_preview).pack(side="left", padx=4)

        ttk.Separator(f_act, orient="vertical").pack(side="left", fill="y", padx=6, pady=2)
        ttk.Label(f_act, text="Duplicados:").pack(side="left", padx=(0, 3))
        ttk.Radiobutton(f_act, text="A _DUPLICADOS", variable=self.var_d_dup_act, value="folder", command=self._d_rebuild_plan_preview).pack(side="left", padx=2)
        ttk.Radiobutton(f_act, text="Omitir", variable=self.var_d_dup_act, value="skip", command=self._d_rebuild_plan_preview).pack(side="left", padx=2)

        ttk.Button(f_act, text="📊 CSV", width=7, command=self._d_export_csv).pack(side="right", padx=2)
        ttk.Button(f_act, text="↩ Deshacer", width=11, command=self._org_undo).pack(side="right", padx=2)
        ttk.Button(f_act, text="✅ Aplicar Propuesta / Renombrado", command=self._d_execute_plan).pack(side="right", padx=6)

        # 4. Panel dividido: Tabla ANTES/DESPUÉS (izq) + Comparador Visual con Página 1 (der)
        bot_paned = tk.PanedWindow(self.tab_diag, orient="horizontal", bg="#cbd5e1", sashwidth=5, bd=0)
        bot_paned.pack(fill="both", expand=True)

        p_tbl = ttk.Frame(bot_paned, padding=2)
        bot_paned.add(p_tbl, minsize=620, width=820)

        ttk.Label(
            p_tbl,
            text="Comparación ANTES ➜ DESPUÉS (Clic: inspeccionar Página 1 | Doble clic: editar nombre a mano):",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 2))

        cols_d = ("origen", "naturaleza", "datos", "subcarpeta", "nombre_final", "estado")
        self.tree_d_plan = self._create_scrolled_treeview(
            p_tbl,
            columns=cols_d,
            col_specs=[
                ("origen", "ANTES: Archivo Original", 170, "w"),
                ("naturaleza", "Tipo PDF", 110, "w"),
                ("datos", "Datos Extraídos", 195, "w"),
                ("subcarpeta", "DESPUÉS: Subcarpeta", 165, "w"),
                ("nombre_final", "DESPUÉS: Nombre Nuevo", 215, "w"),
                ("estado", "Estado", 105, "w"),
            ],
            height=10,
        )
        self.tree_d_plan.tag_configure("dup", background="#fef3c7", foreground="#92400e")
        self.tree_d_plan.tag_configure("err", background="#fee2e2", foreground="#991b1b")
        self.tree_d_plan.tag_configure("ok", background="#f0fdf4", foreground="#166534")
        self.tree_d_plan.tag_configure("same", background="#f8fafc", foreground="#475569")
        self.tree_d_plan.bind("<<TreeviewSelect>>", self._d_on_plan_row_select)
        self.tree_d_plan.bind("<Double-1>", self._d_edit_row_manual)

        # Panel derecho: Comparador Visual ANTES vs DESPUÉS + Miniatura Pág. 1
        p_cmp = ttk.LabelFrame(bot_paned, text=" 👁️ Antes / Después del PDF Seleccionado ", padding=6)
        bot_paned.add(p_cmp, minsize=310, width=360)

        self.lbl_d_before = tk.Label(
            p_cmp,
            text="ANTES:\n(Selecciona una fila)",
            bg="#fef2f2",
            fg="#991b1b",
            font=("Segoe UI", 8, "bold"),
            justify="left",
            anchor="w",
            wraplength=330,
            padx=6,
            pady=4,
            relief="solid",
            bd=1,
        )
        self.lbl_d_before.pack(fill="x", pady=(0, 3))

        self.lbl_d_arrow = ttk.Label(p_cmp, text="⬇  Cambio de nombre / ubicación  ⬇", style="Muted.TLabel")
        self.lbl_d_arrow.pack(pady=1)

        self.lbl_d_after = tk.Label(
            p_cmp,
            text="DESPUÉS:\n(Selecciona una fila)",
            bg="#f0fdf4",
            fg="#166534",
            font=("Segoe UI", 8, "bold"),
            justify="left",
            anchor="w",
            wraplength=330,
            padx=6,
            pady=4,
            relief="solid",
            bd=1,
        )
        self.lbl_d_after.pack(fill="x", pady=(0, 4))

        f_d_ed = ttk.Frame(p_cmp)
        f_d_ed.pack(fill="x", pady=(0, 4))
        self.lbl_d_fields = ttk.Label(f_d_ed, text="", style="Muted.TLabel", wraplength=245)
        self.lbl_d_fields.pack(side="left", fill="x", expand=True)
        ttk.Button(f_d_ed, text="✏️ Editar", width=9, command=self._d_edit_row_manual).pack(side="right", padx=2)

        self.d_preview_canvas = tk.Canvas(p_cmp, bg="#e2e8f0", highlightthickness=1, highlightbackground="#94a3b8", height=160)
        self.d_preview_canvas.pack(fill="both", expand=True)

    def _d_pick_src(self):
        d = filedialog.askdirectory(title="Carpeta de PDFs a Diagnosticar", parent=self)
        if d:
            self.var_d_src.set(d)
            if not self.var_d_dst.get().strip():
                self.var_d_dst.set(os.path.join(d, "PDFs_Ordenados_Inteligente"))

    def _d_pick_dst(self):
        d = filedialog.askdirectory(title="Carpeta Destino para los PDFs Ordenados", parent=self)
        if d:
            self.var_d_dst.set(d)
            self._d_rebuild_plan_preview()

    def _d_insert_token(self, token: str):
        target = self._diag_last_focused_entry or self.etr_d_name
        try:
            pos = target.index(tk.INSERT)
            cur = target.get()
            sep = "/" if (target is self.etr_d_folder and cur and not cur.endswith(("/", "\\"))) else (
                "_" if (target is self.etr_d_name and cur and not cur.endswith(("_", "-"))) else ""
            )
            target.insert(pos, f"{sep}{token}")
            target.focus_set()
            self._d_rebuild_plan_preview()
        except Exception:
            pass

    def _d_run_diagnosis(self):
        src = self.var_d_src.get().strip()
        if not src or not os.path.isdir(src):
            mb.showwarning("Carpeta Origen", "Selecciona una carpeta origen válida.", parent=self)
            return
        if not self.var_d_dst.get().strip():
            self.var_d_dst.set(os.path.join(src, "PDFs_Ordenados_Inteligente"))

        rec = bool(self.var_d_rec.get())
        use_ocr = bool(self.var_d_ocr.get())
        use_db = bool(self.var_d_db.get())
        vdup = bool(self.var_d_vdup.get())
        fast_mode = bool(self.var_d_fast.get())
        use_cache = bool(self.var_d_cache.get())
        scan_qr = bool(self.var_d_qr.get())

        def task(progress_cb, cancel_ev):
            t0 = time.perf_counter()
            diag = diagnose_and_propose_order(
                source_dir=src,
                recursive=rec,
                use_ocr=use_ocr,
                enrich_with_acontar_db=use_db,
                detect_visual_dups=vdup,
                fast_mode=fast_mode,
                scan_qr=scan_qr,
                generate_thumbs=False,
                use_cache=use_cache,
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )
            return diag, time.perf_counter() - t0

        def done(res):
            diag, elapsed = res
            self.diag_result = diag
            # Actualizar panel de diagnóstico
            lines = [
                f"📊 Total analizados: {diag.total_pdfs} PDF(s) en {elapsed:.1f}s | Escaneados: {diag.scanned_count} | Digitales: {diag.digital_count} | Mixtos: {diag.mixed_count}",
                f"🔁 Duplicados: {diag.duplicate_count} | 🔗 Enriquecidos con BD ACONTAR: {diag.db_enriched_count}",
                "",
            ]
            for ins in diag.insights:
                lines.append(f"• {ins}")
            self.txt_d_summary.configure(state="normal")
            self.txt_d_summary.delete("1.0", tk.END)
            self.txt_d_summary.insert("1.0", "\n".join(lines))
            self.txt_d_summary.configure(state="disabled")

            # Cargar propuestas sugeridas
            self.tree_d_props.delete(*self.tree_d_props.get_children())
            for i, pr in enumerate(diag.proposals):
                self.tree_d_props.insert(
                    "",
                    "end",
                    iid=str(i),
                    values=(
                        f"{pr.score}%",
                        pr.title,
                        pr.folder_template or "(Misma carpeta)",
                        pr.name_template,
                        pr.reason,
                    ),
                )
            if diag.proposals:
                self.tree_d_props.selection_set("0")
                self._d_on_proposal_select()
            else:
                self._d_rebuild_plan_preview()
            self.var_status.set(f"Diagnóstico listo en {elapsed:.1f}s: {diag.total_pdfs} PDF(s) analizados y {len(diag.proposals)} propuesta(s) generada(s).")

        self._run_background(task, done)

    def _d_on_proposal_select(self, _e=None):
        if not self.diag_result:
            return
        sel = self.tree_d_props.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.diag_result.proposals):
            pr = self.diag_result.proposals[idx]
            self.var_d_folder_tpl.set(pr.folder_template)
            self.var_d_name_tpl.set(pr.name_template)
            if pr.id == "rename_only":
                self.var_d_action.set("in_place")
            elif self.var_d_action.get() == "in_place":
                self.var_d_action.set("copy")
            self._d_rebuild_plan_preview()

    def _d_rebuild_plan_preview(self):
        if not self.diag_result:
            return
        dst = self.var_d_dst.get().strip() or os.path.join(self.diag_result.source_dir, "PDFs_Ordenados_Inteligente")
        in_place = self.var_d_action.get() == "in_place"
        self.diag_plan = build_plan_from_profiles(
            profiles=self.diag_result.profiles,
            dest_dir=dst,
            folder_template=self.var_d_folder_tpl.get(),
            name_template=self.var_d_name_tpl.get(),
            in_place=in_place,
            duplicate_action=self.var_d_dup_act.get(),
        )
        self.tree_d_plan.delete(*self.tree_d_plan.get_children())
        for idx, (prof, it) in enumerate(zip(self.diag_result.profiles, self.diag_plan)):
            if it.is_duplicate:
                tag = "dup"
            elif it.status.startswith("Error"):
                tag = "err"
            elif it.status == "Sin cambios":
                tag = "same"
            else:
                tag = "ok"
            self.tree_d_plan.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    it.rel_source,
                    prof.pdf_nature,
                    it.detected_info,
                    it.target_subfolder,
                    it.target_filename,
                    it.status,
                ),
                tags=(tag,),
            )
        if self.diag_plan:
            self.tree_d_plan.selection_set("0")
            self._d_on_plan_row_select()

    def _d_on_plan_row_select(self, _e=None):
        self.d_preview_canvas.delete("all")
        if not self.diag_result or not self.diag_plan:
            return
        sel = self.tree_d_plan.selection()
        if not sel:
            return
        idx = int(sel[0])
        if not (0 <= idx < len(self.diag_plan)):
            return
        it = self.diag_plan[idx]
        prof = self.diag_result.profiles[idx]

        act = self.var_d_action.get()
        act_lbl = "Renombrar en sitio" if act == "in_place" else ("Mover a subcarpeta" if act == "move" else "Copiar a subcarpeta")
        self.lbl_d_before.configure(text=f"ANTES (Actual):\n{it.rel_source}")
        self.lbl_d_arrow.configure(text=f"⬇  {act_lbl} ({it.status})  ⬇")
        dest_txt = (
            it.target_filename
            if act == "in_place"
            else (os.path.join(it.target_subfolder, it.target_filename) if it.target_subfolder else it.target_filename)
        )
        self.lbl_d_after.configure(text=f"DESPUÉS (Propuesto):\n{dest_txt}")
        self.lbl_d_fields.configure(text=f"{prof.pdf_nature} · {prof.page_count} pág. · {it.detected_info}")

        if not prof.first_page_thumb and os.path.isfile(prof.source_path):
            prof.first_page_thumb = make_pdf_first_page_thumb(prof.source_path, max_px=260)

        if prof.first_page_thumb:
            im = Image.open(io.BytesIO(prof.first_page_thumb))
            cw = max(self.d_preview_canvas.winfo_width(), 240) - 10
            ch = max(self.d_preview_canvas.winfo_height(), 150) - 10
            im.thumbnail((cw, ch), Image.Resampling.LANCZOS)
            self._diag_preview_photo = ImageTk.PhotoImage(im)
            self.d_preview_canvas.create_image(cw // 2 + 5, ch // 2 + 5, image=self._diag_preview_photo, anchor="center")

    def _d_edit_row_manual(self, _e=None):
        sel = self.tree_d_plan.selection()
        if not sel or not self.diag_plan:
            return
        idx = int(sel[0])
        if not (0 <= idx < len(self.diag_plan)):
            return
        it = self.diag_plan[idx]
        new_name = simpledialog.askstring(
            "Editar Nombre Final",
            f"Nombre propuesto para:\n{it.rel_source}",
            initialvalue=it.target_filename,
            parent=self,
        )
        if not new_name or not new_name.strip():
            return
        clean_name = new_name.strip()
        if not clean_name.lower().endswith(".pdf"):
            clean_name += ".pdf"
        it.target_filename = clean_name
        if it.target_full_path:
            it.target_full_path = os.path.join(os.path.dirname(it.target_full_path), clean_name)
        it.status = "Editado manual"
        prof = self.diag_result.profiles[idx] if self.diag_result else None
        self.tree_d_plan.item(
            str(idx),
            values=(
                it.rel_source,
                prof.pdf_nature if prof else "",
                it.detected_info,
                it.target_subfolder,
                it.target_filename,
                it.status,
            ),
        )
        self._d_on_plan_row_select()

    def _d_execute_plan(self):
        if not self.diag_plan:
            mb.showwarning("Sin diagnóstico", "Primero presiona '1. Analizar PDFs y Proponer Orden'.", parent=self)
            return
        act = self.var_d_action.get()
        op = "move" if act in ("move", "in_place") else "copy"
        verb = "RENOMBRAR EN SITIO" if act == "in_place" else ("MOVER Y RENOMBRAR" if act == "move" else "COPIAR Y RENOMBRAR")
        if not mb.askyesno(
            "Confirmar Acción Inteligente",
            f"¿Deseas {verb} {len(self.diag_plan)} archivo(s) PDF según la vista previa?",
            parent=self,
        ):
            return
        plan_copy = list(self.diag_plan)

        def task(progress_cb, cancel_ev):
            return execute_folder_organization(
                plan_copy,
                operation=op,
                undo_log_path=UNDO_LOG_FILE if op == "move" else None,
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )

        def done(res):
            ok_c, skip_c, err_c = res
            self.var_status.set(f"{verb} finalizado: {ok_c} OK, {skip_c} omitido(s), {err_c} error(es).")
            extra = "\n(Puedes revertir con '↩ Deshacer')" if op == "move" else ""
            mb.showinfo(
                "Proceso Completado",
                f"Operación ({verb}) terminada:\n• Procesados: {ok_c}\n• Omitidos: {skip_c}\n• Errores: {err_c}{extra}",
                parent=self,
            )

        self._run_background(task, done)

    def _d_export_csv(self):
        if not self.diag_plan:
            mb.showwarning("Sin datos", "Primero ejecuta el diagnóstico.", parent=self)
            return
        out = filedialog.asksaveasfilename(
            title="Exportar Diagnóstico y Plan Inteligente CSV",
            defaultextension=".csv",
            initialfile="diagnostico_ordenamiento_pdfs.csv",
            filetypes=[("Archivo CSV", "*.csv")],
            parent=self,
        )
        if not out:
            return
        export_plan_csv(self.diag_plan, out)
        mb.showinfo("CSV Exportado", f"Reporte guardado en:\n{out}", parent=self)

    # =========================================================================
    # PESTAÑA 6: RENOMBRADO EXCLUSIVO + PROPUESTAS + VISOR PDF CON ZOOM
    # =========================================================================
    def _build_tab_rename(self):
        self.var_rn_rec = tk.BooleanVar(value=True)
        self.var_rn_ocr = tk.BooleanVar(value=True)
        self.var_rn_db = tk.BooleanVar(value=True)
        self.var_rn_preset = tk.StringVar(value=RENAME_PRESETS[0][0])
        self.var_rn_tpl = tk.StringVar(value=RENAME_PRESETS[0][1])
        self.var_rn_mode = tk.StringVar(value="in_place")  # in_place | copy
        self.var_rn_outdir = tk.StringVar(value="")

        self.var_rn_titulo = tk.StringVar(value="")
        self.var_rn_bien = tk.StringVar(value="")
        self.var_rn_final = tk.StringVar(value="")
        self.var_rn_locked = tk.BooleanVar(value=False)
        self.var_rn_wheel_zoom = tk.BooleanVar(value=True)

        # 1. Barra superior: cargar archivos/carpeta + analizar + ejecutar
        top1 = ttk.Frame(self.tab_rename)
        top1.pack(fill="x", pady=(0, 4))
        ttk.Button(top1, text="➕ Agregar PDF(s)", command=self._rn_add_files).pack(side="left", padx=2)
        ttk.Button(top1, text="📂 Cargar Carpeta", command=self._rn_add_folder).pack(side="left", padx=2)
        ttk.Checkbutton(top1, text="Subcarpetas", variable=self.var_rn_rec).pack(side="left", padx=(2, 6))
        ttk.Button(top1, text="🧹 Vaciar", command=self._rn_clear).pack(side="left", padx=(0, 8))

        ttk.Separator(top1, orient="vertical").pack(side="left", fill="y", padx=4, pady=2)
        ttk.Checkbutton(top1, text="Windows OCR", variable=self.var_rn_ocr).pack(side="left", padx=3)
        ttk.Checkbutton(top1, text="🔗 BD ACONTAR", variable=self.var_rn_db).pack(side="left", padx=3)
        ttk.Button(top1, text="🔬 Analizar y Proponer Nombres", command=self._rn_analyze_all).pack(side="left", padx=4)
        ttk.Button(top1, text="✂️ Separar PDF por Título", command=self._rn_open_smart_split_dialog).pack(side="left", padx=4)

        ttk.Button(top1, text="📊 CSV", width=7, command=self._rn_export_csv).pack(side="right", padx=2)
        ttk.Button(top1, text="↩ Deshacer", width=11, command=self._org_undo).pack(side="right", padx=2)
        ttk.Button(top1, text="✅ Aplicar Renombrado", command=self._rn_apply_all).pack(side="right", padx=5)

        # Barra destino (en sitio vs copiar)
        top2 = ttk.Frame(self.tab_rename)
        top2.pack(fill="x", pady=(0, 5))
        ttk.Radiobutton(top2, text="✏️ Renombrar en su misma carpeta (in-place)", variable=self.var_rn_mode, value="in_place").pack(side="left", padx=4)
        ttk.Radiobutton(top2, text="📋 Copiar renombrados a carpeta:", variable=self.var_rn_mode, value="copy").pack(side="left", padx=(12, 4))
        ttk.Entry(top2, textvariable=self.var_rn_outdir, width=38).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(top2, text="📁...", width=4, command=self._rn_pick_outdir).pack(side="left", padx=2)

        # 2. Panel principal dividido: Izquierda (Propuestas + Lista + Editor) | Derecha (Visor con Zoom)
        paned = tk.PanedWindow(self.tab_rename, orient="horizontal", bg="#cbd5e1", sashwidth=6, bd=0)
        paned.pack(fill="both", expand=True)

        left = ttk.Frame(paned, padding=4)
        paned.add(left, minsize=540, width=640)

        right = ttk.LabelFrame(paned, text=" 🔍 Visor de PDF con Zoom (Rueda: Zoom | Arrastrar: Mover vista) ", padding=6)
        paned.add(right, minsize=460, width=560)

        # --- IZQUIERDA A: Propuestas globales de plantilla ---
        f_tpl = ttk.LabelFrame(left, text=" 1. Propuestas de Renombrado para el Lote ", padding=6)
        f_tpl.pack(fill="x", pady=(0, 5))
        f_tpl.columnconfigure(1, weight=1)

        ttk.Label(f_tpl, text="Propuesta:").grid(row=0, column=0, sticky="w", padx=3, pady=2)
        cbx_rp = ttk.Combobox(f_tpl, textvariable=self.var_rn_preset, values=[k for k, _ in RENAME_PRESETS], state="readonly")
        cbx_rp.grid(row=0, column=1, sticky="ew", padx=3, pady=2)
        cbx_rp.bind("<<ComboboxSelected>>", self._rn_on_preset_select)
        ttk.Button(f_tpl, text="Aplicar a todos", command=self._rn_recalc_unlocked).grid(row=0, column=2, padx=3, pady=2)

        ttk.Label(f_tpl, text="Plantilla:").grid(row=1, column=0, sticky="w", padx=3, pady=2)
        self.etr_rn_tpl = ttk.Entry(f_tpl, textvariable=self.var_rn_tpl)
        self.etr_rn_tpl.grid(row=1, column=1, columnspan=2, sticky="ew", padx=3, pady=2)
        self.etr_rn_tpl.bind("<KeyRelease>", lambda _e: self._rn_recalc_unlocked())

        f_chips = ttk.Frame(f_tpl)
        f_chips.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(3, 0))
        for tok in ["{TITULO}", "{FECHA}", "{TIPO}", "{COD_PAT}", "{COD_INT}", "{BIEN}", "{DNI}", "{OFICINA}", "{QR}", "{ORIGINAL}", "{CONTADOR}"]:
            ttk.Button(f_chips, text=tok, width=max(5, len(tok) - 1), command=lambda t=tok: self._rn_insert_token(t)).pack(side="left", padx=1)

        # --- IZQUIERDA B: Tabla ANTES ➜ DESPUÉS con scroll vertical y horizontal ---
        cols_rn = ("num", "antes", "despues", "bien", "estado")
        self.tree_rn = self._create_scrolled_treeview(
            left,
            columns=cols_rn,
            col_specs=[
                ("num", "#", 32, "center"),
                ("antes", "ANTES (Actual)", 155, "w"),
                ("despues", "DESPUÉS (Propuesto)", 230, "w"),
                ("bien", "Título / Bien Detectado", 175, "w"),
                ("estado", "Estado", 95, "w"),
            ],
            height=9,
            selectmode="browse",
            pack_kw={"pady": (0, 5)},
        )
        self.tree_rn.tag_configure("manual", background=BRAND_RED_SOFT, foreground=BRAND_RED_DARK)
        self.tree_rn.tag_configure("ok", background="#f0fdf4", foreground="#166534")
        self.tree_rn.tag_configure("same", background="#f8fafc", foreground="#475569")
        self.tree_rn.bind("<<TreeviewSelect>>", self._rn_on_select_row)

        # --- IZQUIERDA C: Editor Manual del Título, Bien y Nombre Final ---
        f_ed = ttk.LabelFrame(left, text=" 2. Editar Título Detectado, Nombre del Bien y Nombre Final ", padding=7)
        f_ed.pack(fill="x")
        f_ed.columnconfigure(1, weight=1)

        self.lbl_rn_before = tk.Label(
            f_ed,
            text="ANTES: (selecciona un PDF de la lista)",
            bg="#fef2f2",
            fg="#991b1b",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
            padx=6,
            pady=3,
            relief="solid",
            bd=1,
        )
        self.lbl_rn_before.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))

        # Propuestas rápidas individuales para este PDF
        ttk.Label(f_ed, text="💡 Sugerencias:", style="Muted.TLabel").grid(row=1, column=0, sticky="w", padx=3, pady=2)
        self.f_rn_suggestions = ttk.Frame(f_ed)
        self.f_rn_suggestions.grid(row=1, column=1, columnspan=2, sticky="ew", padx=2, pady=2)

        ttk.Label(f_ed, text="Título del Doc.:", font=("Segoe UI", 9, "bold"), foreground=BRAND_RED_DARK).grid(row=2, column=0, sticky="w", padx=3, pady=2)
        self.etr_rn_titulo = ttk.Entry(f_ed, textvariable=self.var_rn_titulo, font=("Segoe UI", 9))
        self.etr_rn_titulo.grid(row=2, column=1, sticky="ew", padx=3, pady=2)
        self.etr_rn_titulo.bind("<KeyRelease>", self._rn_on_titulo_edit)
        self.etr_rn_titulo.bind("<Return>", lambda _e: self._rn_save_and_next())
        ttk.Button(f_ed, text="📖 Leer Pág.", width=11, command=self._rn_read_title_current_page).grid(row=2, column=2, padx=2, pady=2)

        ttk.Label(f_ed, text="Nombre del Bien:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", padx=3, pady=2)
        self.etr_rn_bien = ttk.Entry(f_ed, textvariable=self.var_rn_bien, font=("Segoe UI", 9))
        self.etr_rn_bien.grid(row=3, column=1, columnspan=2, sticky="ew", padx=3, pady=2)
        self.etr_rn_bien.bind("<KeyRelease>", self._rn_on_bien_edit)
        self.etr_rn_bien.bind("<Return>", lambda _e: self._rn_save_and_next())

        ttk.Label(f_ed, text="DESPUÉS (.pdf):", font=("Segoe UI", 9, "bold"), foreground="#166534").grid(row=4, column=0, sticky="w", padx=3, pady=2)
        self.etr_rn_final = ttk.Entry(f_ed, textvariable=self.var_rn_final, font=("Segoe UI", 9, "bold"))
        self.etr_rn_final.grid(row=4, column=1, columnspan=2, sticky="ew", padx=3, pady=2)
        self.etr_rn_final.bind("<KeyRelease>", self._rn_on_final_edit)
        self.etr_rn_final.bind("<Return>", lambda _e: self._rn_save_and_next())

        f_nav = ttk.Frame(f_ed)
        f_nav.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(5, 0))
        ttk.Checkbutton(f_nav, text="🔒 Bloquear manual", variable=self.var_rn_locked, command=self._rn_toggle_lock).pack(side="left", padx=2)
        ttk.Button(f_nav, text="↺ Revertir", width=9, command=self._rn_revert_selected).pack(side="left", padx=3)
        ttk.Button(f_nav, text="Siguiente ➡", width=11, command=lambda: self._rn_step_row(1)).pack(side="right", padx=2)
        ttk.Button(f_nav, text="✔ Guardar y Siguiente (Enter)", command=self._rn_save_and_next).pack(side="right", padx=4)
        ttk.Button(f_nav, text="⬅ Ant.", width=7, command=lambda: self._rn_step_row(-1)).pack(side="right", padx=2)

        # --- DERECHA: Visor PDF Interactivo con Zoom, Paneo y Dibujo de Zonas ROI ---
        self.rn_title_config = TitleAnalysisConfig()
        self._rn_zone_lbl_to_key = {lbl: key for key, lbl, _roi in TITLE_ZONE_PRESETS}
        self._rn_zone_key_to_lbl = {key: lbl for key, lbl, _roi in TITLE_ZONE_PRESETS}
        self.var_rn_zone_preset = tk.StringVar(value=self._rn_zone_key_to_lbl["auto_top"])
        self._rn_draw_mode = None      # None (paneo) | "title" | "bien"
        self._rn_drag_start = None
        self._rn_drag_rect_id = None
        self._rn_img_size = (0, 0)
        self._rn_img_pad = 16

        v_bar = ttk.Frame(right)
        v_bar.pack(fill="x", pady=(0, 3))

        ttk.Button(v_bar, text="◀", width=3, command=lambda: self._rn_change_page(-1)).pack(side="left", padx=1)
        self.lbl_rn_page = ttk.Label(v_bar, text="Pág. 0 / 0", width=11, anchor="center", font=("Segoe UI", 8, "bold"))
        self.lbl_rn_page.pack(side="left", padx=2)
        ttk.Button(v_bar, text="▶", width=3, command=lambda: self._rn_change_page(1)).pack(side="left", padx=1)

        ttk.Separator(v_bar, orient="vertical").pack(side="left", fill="y", padx=5, pady=2)
        ttk.Button(v_bar, text="➖", width=3, command=lambda: self._rn_adjust_zoom(-25)).pack(side="left", padx=1)
        self.lbl_rn_zoom = ttk.Label(v_bar, text="100%", width=6, anchor="center", font=("Segoe UI", 8, "bold"))
        self.lbl_rn_zoom.pack(side="left", padx=1)
        ttk.Button(v_bar, text="➕", width=3, command=lambda: self._rn_adjust_zoom(25)).pack(side="left", padx=1)
        ttk.Button(v_bar, text="100%", width=5, command=lambda: self._rn_set_zoom(100)).pack(side="left", padx=1)
        ttk.Button(v_bar, text="⊡ Ancho", width=7, command=self._rn_fit_width).pack(side="left", padx=1)
        ttk.Button(v_bar, text="⤢ Pág.", width=6, command=self._rn_fit_page).pack(side="left", padx=1)
        ttk.Button(v_bar, text="↻ 90°", width=5, command=self._rn_rotate_view).pack(side="left", padx=2)
        ttk.Checkbutton(v_bar, text="Rueda=Zoom", variable=self.var_rn_wheel_zoom).pack(side="right", padx=2)

        # Barra 2 del Visor: Zona de Análisis Personalizada (ROI interactivo + Perfiles/Reglas)
        z_bar = ttk.Frame(right)
        z_bar.pack(fill="x", pady=(0, 4))

        ttk.Label(z_bar, text="Zona:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 3))
        self.cbx_rn_zone = ttk.Combobox(
            z_bar,
            textvariable=self.var_rn_zone_preset,
            values=[lbl for _k, lbl, _r in TITLE_ZONE_PRESETS],
            state="readonly",
            width=26,
        )
        self.cbx_rn_zone.pack(side="left", padx=(0, 4))
        self.cbx_rn_zone.bind("<<ComboboxSelected>>", self._rn_on_zone_preset_change)

        self.btn_rn_draw_title = tk.Button(
            z_bar,
            text="🟩 Zona Título",
            bg="#dcfce7",
            fg="#166534",
            activebackground="#bbf7d0",
            font=("Segoe UI", 8, "bold"),
            relief="solid",
            bd=1,
            padx=6,
            pady=2,
            cursor="hand2",
            command=lambda: self._rn_toggle_draw_mode("title"),
        )
        self.btn_rn_draw_title.pack(side="left", padx=2)

        self.btn_rn_draw_bien = tk.Button(
            z_bar,
            text="🟦 Zona Bien",
            bg="#dbeafe",
            fg="#1e40af",
            activebackground="#bfdbfe",
            font=("Segoe UI", 8, "bold"),
            relief="solid",
            bd=1,
            padx=6,
            pady=2,
            cursor="hand2",
            command=lambda: self._rn_toggle_draw_mode("bien"),
        )
        self.btn_rn_draw_bien.pack(side="left", padx=2)

        ttk.Button(z_bar, text="✖", width=3, command=self._rn_clear_custom_rois).pack(side="left", padx=1)
        ttk.Button(z_bar, text="⚙️ Reglas / Perfiles", command=self._rn_open_zone_rules_dialog).pack(side="right", padx=2)

        # Canvas con barras X/Y y arrastre (paneo normal o dibujo de recuadro ROI)
        v_box = tk.Frame(right, bg="#334155", bd=1, relief="solid")
        v_box.pack(fill="both", expand=True)
        v_box.rowconfigure(0, weight=1)
        v_box.columnconfigure(0, weight=1)

        self.rn_canvas = tk.Canvas(v_box, bg="#334155", highlightthickness=0, cursor="fleur")
        rn_sy = ttk.Scrollbar(v_box, orient="vertical", command=self.rn_canvas.yview)
        rn_sx = ttk.Scrollbar(v_box, orient="horizontal", command=self.rn_canvas.xview)
        self.rn_canvas.configure(yscrollcommand=rn_sy.set, xscrollcommand=rn_sx.set)

        self.rn_canvas.grid(row=0, column=0, sticky="nsew")
        rn_sy.grid(row=0, column=1, sticky="ns")
        rn_sx.grid(row=1, column=0, sticky="ew")

        # Eventos de paneo / dibujo ROI y zoom con rueda
        self.rn_canvas.bind("<ButtonPress-1>", self._rn_canvas_press)
        self.rn_canvas.bind("<B1-Motion>", self._rn_canvas_drag)
        self.rn_canvas.bind("<ButtonRelease-1>", self._rn_canvas_release)
        self.rn_canvas.bind("<Enter>", lambda _e: self.rn_canvas.bind_all("<MouseWheel>", self._rn_on_viewer_wheel))
        self.rn_canvas.bind("<Leave>", lambda _e: self.rn_canvas.unbind_all("<MouseWheel>"))

    def _rn_add_files(self):
        paths = filedialog.askopenfilenames(title="Seleccionar PDF(s) para Renombrar", filetypes=[("PDF", "*.pdf")], parent=self)
        if not paths:
            return
        self._rn_ingest_paths(paths)
        if not self.var_rn_outdir.get().strip():
            self.var_rn_outdir.set(os.path.join(os.path.dirname(paths[0]), "PDFs_Renombrados"))

    def _rn_add_folder(self):
        d = filedialog.askdirectory(title="Seleccionar Carpeta con PDFs", parent=self)
        if not d:
            return
        paths = list_pdfs_in_folder(d, recursive=bool(self.var_rn_rec.get()))
        self._rn_ingest_paths(paths)
        if not self.var_rn_outdir.get().strip():
            self.var_rn_outdir.set(os.path.join(d, "PDFs_Renombrados"))
        self.var_status.set(f"Se cargaron {len(paths)} PDF(s) en la pestaña Renombrar. Presiona 'Analizar y Proponer Nombres' o edita manualmente.")

    def _rn_ingest_paths(self, paths):
        existing = {os.path.normcase(os.path.abspath(it["path"])) for it in self.rn_items}
        for p in paths:
            norm = os.path.normcase(os.path.abspath(p))
            if norm in existing:
                continue
            existing.add(norm)
            fname = os.path.basename(p)
            dummy_prof = DocumentProfile(
                source_path=p,
                rel_source=fname,
                filename=fname,
                page_count=1,
                size_bytes=os.path.getsize(p) if os.path.isfile(p) else 0,
                pdf_nature="Sin analizar",
                doc_type="Documentos_Generales",
                doc_type_short="DOC",
                confidence=0,
                fields={"ORIGINAL": Path(fname).stem, "TIPO": "DOC", "BIEN": ""},
            )
            self.rn_items.append({
                "path": p,
                "profile": dummy_prof,
                "titulo": "",
                "bien": "",
                "proposed_name": fname,
                "locked": False,
                "status": "Sin cambios",
            })
        self._rn_refresh_tree()
        if self.rn_items and self.rn_selected_idx is None:
            self.tree_rn.selection_set("0")
            self._rn_on_select_row()

    def _rn_clear(self):
        self.rn_items.clear()
        self.rn_selected_idx = None
        self.tree_rn.delete(*self.tree_rn.get_children())
        self.rn_canvas.delete("all")
        self.lbl_rn_before.configure(text="ANTES: (selecciona un PDF de la lista)")
        self.lbl_rn_page.configure(text="Pág. 0 / 0")
        self.var_rn_titulo.set("")
        self.var_rn_bien.set("")
        self.var_rn_final.set("")

    def _rn_pick_outdir(self):
        d = filedialog.askdirectory(title="Carpeta destino para copias renombradas", parent=self)
        if d:
            self.var_rn_outdir.set(d)

    def _rn_analyze_all(self):
        if not self.rn_items:
            mb.showwarning("Sin archivos", "Agrega PDF(s) o carga una carpeta primero.", parent=self)
            return
        use_ocr = bool(self.var_rn_ocr.get())
        use_db = bool(self.var_rn_db.get())
        t_cfg = TitleAnalysisConfig.from_dict(self.rn_title_config.to_dict())
        paths = [it["path"] for it in self.rn_items]

        def task(progress_cb, cancel_ev):
            from pdf_scanner_engine import (
                _AcontarDbLookup,
                _detect_document_type,
                _extract_structured_fields,
                decode_codes_from_pil,
                ocr_pil_image,
            )
            import fitz as _fitz

            db_lookup = _AcontarDbLookup() if use_db else None
            results = []
            total = len(paths)
            for idx, p in enumerate(paths):
                if cancel_ev.is_set():
                    break
                fname = os.path.basename(p)
                progress_cb(idx + 1, total, f"Analizando {fname} ({idx + 1}/{total})...")
                try:
                    native_txts = []
                    ocr_txts = []
                    first_img = None
                    with _fitz.open(p) as doc:
                        npg = len(doc)
                        for pno in range(min(npg, 2)):
                            pg = doc[pno]
                            nt = pg.get_text("text").strip()
                            if len(nt) >= 25:
                                native_txts.append(nt)
                            if pno == 0 or (use_ocr and len(nt) < 25):
                                pix = pg.get_pixmap(matrix=_fitz.Matrix(155 / 72.0, 155 / 72.0), alpha=False)
                                im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                                if pno == 0:
                                    first_img = im
                                if use_ocr and len(nt) < 25:
                                    ot, _ = ocr_pil_image(im)
                                    if ot:
                                        ocr_txts.append(ot)

                    # Extracción zonal/personalizada del Título (usa ROI dibujada o zona predefinida + reglas)
                    smart_title, _tc, _tw = extract_title_from_pdf_page(p, page_index=0, use_ocr=use_ocr, config=t_cfg)
                    # Extracción zonal opcional de Nombre del Bien si el usuario marcó Zona Bien
                    zonal_bien = ""
                    if t_cfg.bien_roi is not None:
                        zonal_bien, _bc, _bw = extract_text_from_pdf_roi(
                            p, page_index=0, roi=t_cfg.bien_roi, use_ocr=use_ocr, config=t_cfg, literal_override=True
                        )

                    full_txt = "\n".join(native_txts + ocr_txts)
                    qrs = decode_codes_from_pil(first_img) if first_img is not None else []
                    qr_val = qrs[0][1] if qrs else ""
                    nature = "Digital / Buscable" if native_txts else "Escaneado (sin texto)"
                    dtype, dshort, conf = _detect_document_type(full_txt, fname)
                    fields, enriched = _extract_structured_fields(
                        text=full_txt,
                        filename=fname,
                        pdf_path=p,
                        page_count=npg,
                        qr_value=qr_val,
                        doc_type=dtype,
                        doc_type_short=dshort,
                        pdf_nature=nature,
                        db_lookup=db_lookup,
                    )
                    if smart_title:
                        fields["TITULO"] = smart_title
                    if zonal_bien:
                        fields["BIEN"] = zonal_bien
                    prof = DocumentProfile(
                        source_path=p,
                        rel_source=fname,
                        filename=fname,
                        page_count=npg,
                        size_bytes=os.path.getsize(p),
                        pdf_nature=nature,
                        doc_type=dtype,
                        doc_type_short=dshort,
                        confidence=conf,
                        fields=fields,
                        db_enriched=enriched,
                    )
                    results.append((idx, prof))
                except Exception:
                    pass
            return results

        def done(results):
            for idx, prof in results:
                if 0 <= idx < len(self.rn_items):
                    it = self.rn_items[idx]
                    it["profile"] = prof
                    if not it["locked"]:
                        it["titulo"] = prof.fields.get("TITULO", "")
                        it["bien"] = prof.fields.get("BIEN", "")
            self._rn_recalc_unlocked()
            if self.rn_selected_idx is not None:
                self._rn_load_row_into_editor(self.rn_selected_idx)
            self.var_status.set(f"Análisis completado para {len(results)} PDF(s). Haz clic en cada uno para revisar con zoom y editar.")

        self._run_background(task, done)

    def _rn_on_preset_select(self, _e=None):
        sel = self.var_rn_preset.get()
        for k, tpl in RENAME_PRESETS:
            if k == sel:
                self.var_rn_tpl.set(tpl)
                break
        self._rn_recalc_unlocked()

    def _rn_insert_token(self, tok: str):
        try:
            pos = self.etr_rn_tpl.index(tk.INSERT)
            cur = self.etr_rn_tpl.get()
            sep = "_" if (cur and not cur.endswith(("_", "-"))) else ""
            self.etr_rn_tpl.insert(pos, f"{sep}{tok}")
            self._rn_recalc_unlocked()
        except Exception:
            pass

    def _rn_recalc_unlocked(self):
        tpl = self.var_rn_tpl.get().strip() or "{ORIGINAL}"
        for idx, it in enumerate(self.rn_items, start=1):
            if it["locked"]:
                continue
            prof: DocumentProfile = it["profile"]
            fields = dict(prof.fields)
            if it.get("titulo", "").strip():
                fields["TITULO"] = it["titulo"].strip()
            if it["bien"].strip():
                fields["BIEN"] = it["bien"].strip()
            stem = render_smart_template(tpl, fields, counter_idx=idx, is_path=False)
            new_fname = f"{stem}.pdf" if not stem.lower().endswith(".pdf") else stem
            it["proposed_name"] = new_fname
            orig = os.path.basename(it["path"])
            it["status"] = "Sin cambios" if new_fname.lower() == orig.lower() else ("Propuesto (+BD)" if prof.db_enriched else "Propuesto")
        self._rn_refresh_tree()
        if self.rn_selected_idx is not None and 0 <= self.rn_selected_idx < len(self.rn_items):
            self._rn_load_row_into_editor(self.rn_selected_idx, keep_viewer=True)

    def _rn_refresh_tree(self):
        cur_sel = self.tree_rn.selection()
        self.tree_rn.delete(*self.tree_rn.get_children())
        for idx, it in enumerate(self.rn_items):
            tag = "manual" if it["locked"] else ("same" if it["status"] == "Sin cambios" else "ok")
            st = f"🔒 {it['status']}" if it["locked"] else it["status"]
            col_disp = it.get("titulo") or it["bien"] or ""
            self.tree_rn.insert(
                "",
                "end",
                iid=str(idx),
                values=(idx + 1, os.path.basename(it["path"]), it["proposed_name"], col_disp, st),
                tags=(tag,),
            )
        if cur_sel and self.tree_rn.exists(cur_sel[0]):
            self.tree_rn.selection_set(cur_sel[0])

    def _rn_on_select_row(self, _e=None):
        sel = self.tree_rn.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.rn_items):
            self.rn_selected_idx = idx
            self.rn_page_idx = 0
            self.rn_view_rot = 0
            self._rn_load_row_into_editor(idx, keep_viewer=False)

    def _rn_load_row_into_editor(self, idx: int, keep_viewer: bool = False):
        it = self.rn_items[idx]
        prof: DocumentProfile = it["profile"]
        self._rn_updating_fields = True
        try:
            self.lbl_rn_before.configure(text=f"ANTES: {os.path.basename(it['path'])}")
            self.var_rn_titulo.set(it.get("titulo", ""))
            self.var_rn_bien.set(it["bien"])
            self.var_rn_final.set(it["proposed_name"])
            self.var_rn_locked.set(bool(it["locked"]))
        finally:
            self._rn_updating_fields = False

        # Reconstruir sugerencias rápidas específicas para este PDF
        for w in self.f_rn_suggestions.winfo_children():
            w.destroy()
        proposals = build_per_document_name_proposals(prof, counter_idx=idx + 1)
        for lbl, cand_name in proposals[:4]:
            short_txt = cand_name[:-4] if cand_name.lower().endswith(".pdf") else cand_name
            if len(short_txt) > 22:
                short_txt = short_txt[:19] + "..."
            ttk.Button(
                self.f_rn_suggestions,
                text=f"💡 {short_txt}",
                command=lambda n=cand_name: self._rn_pick_suggestion(n),
            ).pack(side="left", padx=2)

        if not keep_viewer:
            self._rn_render_viewer()

    def _rn_pick_suggestion(self, filename: str):
        if self.rn_selected_idx is None:
            return
        it = self.rn_items[self.rn_selected_idx]
        it["proposed_name"] = filename
        it["locked"] = True
        it["status"] = "Elegido"
        self._rn_updating_fields = True
        try:
            self.var_rn_final.set(filename)
            self.var_rn_locked.set(True)
        finally:
            self._rn_updating_fields = False
        self._rn_update_single_row(self.rn_selected_idx)

    def _rn_on_titulo_edit(self, _e=None):
        if self._rn_updating_fields or self.rn_selected_idx is None:
            return
        idx = self.rn_selected_idx
        it = self.rn_items[idx]
        tit_txt = self.var_rn_titulo.get().strip()
        it["titulo"] = tit_txt
        it["profile"].fields["TITULO"] = tit_txt
        tpl = self.var_rn_tpl.get().strip() or "{TITULO}"
        use_tpl = tpl if "{TITULO}" in tpl.upper() else "{TITULO}"
        stem = render_smart_template(use_tpl, it["profile"].fields, counter_idx=idx + 1, is_path=False)
        new_fname = f"{stem}.pdf" if not stem.lower().endswith(".pdf") else stem
        it["proposed_name"] = new_fname
        it["locked"] = True
        it["status"] = "Editado"
        self._rn_updating_fields = True
        try:
            self.var_rn_final.set(new_fname)
            self.var_rn_locked.set(True)
        finally:
            self._rn_updating_fields = False
        self._rn_update_single_row(idx)

    def _rn_read_title_current_page(self):
        """Lee inteligentemente el título desde la página actual del visor con zoom."""
        if self.rn_selected_idx is None or not (0 <= self.rn_selected_idx < len(self.rn_items)):
            mb.showinfo("Selecciona un PDF", "Selecciona un PDF de la lista primero.", parent=self)
            return
        idx = self.rn_selected_idx
        pdf_path = self.rn_items[idx]["path"]
        pno = self.rn_page_idx
        use_ocr = bool(self.var_rn_ocr.get())

        def task(progress_cb, _cancel_ev):
            progress_cb(1, 1, f"Leyendo título en pág. {pno + 1} de {os.path.basename(pdf_path)}...")
            return extract_title_from_pdf_page(pdf_path, page_index=pno, use_ocr=use_ocr, config=self.rn_title_config)

        def done(res):
            title, conf, why = res
            if not title:
                mb.showinfo(
                    "Sin título detectado",
                    f"No se pudo detectar un título claro en la página {pno + 1}.\nPuedes escribirlo manualmente o probar otra página.",
                    parent=self,
                )
                return
            self._rn_updating_fields = True
            try:
                self.var_rn_titulo.set(title)
            finally:
                self._rn_updating_fields = False
            self._rn_on_titulo_edit()
            self.var_status.set(f"Título leído de pág. {pno + 1} ({conf}% · {why}): {title}")

        self._run_background(task, done)

    def _rn_open_smart_split_dialog(self):
        """Asistente para analizar un PDF multipágina por título/encabezado y separarlo inteligentemente."""
        pdf_path = ""
        if self.rn_selected_idx is not None and 0 <= self.rn_selected_idx < len(self.rn_items):
            pdf_path = self.rn_items[self.rn_selected_idx]["path"]
        if not pdf_path or not os.path.isfile(pdf_path):
            pdf_path = filedialog.askopenfilename(
                title="Seleccionar PDF Multipágina para Separar por Título",
                filetypes=[("Documentos PDF", "*.pdf")],
                parent=self,
            )
        if not pdf_path or not os.path.isfile(pdf_path):
            return

        dlg = tk.Toplevel(self)
        dlg.title(f"Separación Inteligente por Título — {os.path.basename(pdf_path)}")
        dlg.geometry("940x580")
        dlg.minsize(780, 480)
        dlg.transient(self)
        dlg.grab_set()

        v_pdf = tk.StringVar(value=pdf_path)
        v_outdir = tk.StringVar(value=os.path.join(os.path.dirname(pdf_path), f"{Path(pdf_path).stem}_Separados"))
        v_load_back = tk.BooleanVar(value=True)
        v_make_ocr = tk.BooleanVar(value=False)
        v_status = tk.StringVar(value="Haz clic en '🔬 Analizar Cortes por Título' para detectar cada documento.")
        dlg_state = {"plan": None, "thumb_ref": None}

        top = ttk.Frame(dlg, padding=8)
        top.pack(fill="x")
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="PDF Origen:").grid(row=0, column=0, sticky="w", padx=3, pady=2)
        ttk.Entry(top, textvariable=v_pdf).grid(row=0, column=1, sticky="ew", padx=3, pady=2)
        ttk.Button(
            top,
            text="📄...",
            width=5,
            command=lambda: self._rn_pick_split_src(v_pdf, v_outdir, dlg),
        ).grid(row=0, column=2, padx=2, pady=2)

        ttk.Label(top, text="Carpeta Salida:").grid(row=1, column=0, sticky="w", padx=3, pady=2)
        ttk.Entry(top, textvariable=v_outdir).grid(row=1, column=1, sticky="ew", padx=3, pady=2)
        ttk.Button(
            top,
            text="📁...",
            width=5,
            command=lambda: v_outdir.set(filedialog.askdirectory(title="Carpeta destino", parent=dlg) or v_outdir.get()),
        ).grid(row=1, column=2, padx=2, pady=2)

        act = ttk.Frame(dlg, padding=(8, 0, 8, 6))
        act.pack(fill="x")
        btn_scan = ttk.Button(act, text="🔬 1. Analizar Cortes por Título")
        btn_scan.pack(side="left", padx=2)
        btn_merge = ttk.Button(act, text="🔗 Unir con Anterior (Corregir Corte)")
        btn_merge.pack(side="left", padx=4)
        ttk.Checkbutton(act, text="Cargar separados en pestaña Renombrar", variable=v_load_back).pack(side="left", padx=8)
        ttk.Checkbutton(act, text="Hacer buscables (OCR)", variable=v_make_ocr).pack(side="left", padx=4)
        btn_exec = ttk.Button(act, text="✂️ 2. Separar PDFs Ahora")
        btn_exec.pack(side="right", padx=2)

        pw = tk.PanedWindow(dlg, orient="horizontal", bg="#cbd5e1", sashwidth=5, bd=0)
        pw.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        f_left = ttk.LabelFrame(pw, text=" Vista Previa (1ra pág. del corte) ", padding=5)
        pw.add(f_left, minsize=250, width=300)
        cv_prev = tk.Canvas(f_left, bg="#e2e8f0", highlightthickness=1, highlightbackground="#94a3b8")
        cv_prev.pack(fill="both", expand=True)

        f_right = ttk.LabelFrame(pw, text=" Documentos Detectados (Doble clic para editar nombre) ", padding=5)
        pw.add(f_right, minsize=480, width=600)
        tree = self._create_scrolled_treeview(
            f_right,
            columns=("num", "archivo", "rango", "pags", "motivo"),
            col_specs=[
                ("num", "#", 32, "center"),
                ("archivo", "Nombre Propuesto (por Título)", 260, "w"),
                ("rango", "Páginas", 95, "center"),
                ("pags", "Cant.", 45, "center"),
                ("motivo", "Motivo del Corte", 210, "w"),
            ],
            height=13,
        )

        bot = ttk.Frame(dlg, padding=(8, 0, 8, 8))
        bot.pack(fill="x")
        ttk.Label(bot, textvariable=v_status).pack(side="left", fill="x", expand=True)
        ttk.Button(bot, text="Cerrar", command=dlg.destroy).pack(side="right")

        def _refresh_tree():
            tree.delete(*tree.get_children())
            pl = dlg_state["plan"]
            if not pl:
                return
            for i, g in enumerate(pl.groups):
                tree.insert("", "end", iid=str(i), values=(g.index, g.target_filename, g.page_range_str, len(g.page_indices), g.cut_reason))
            if pl.groups:
                tree.selection_set("0")
                _on_sel()

        def _on_sel(_e=None):
            cv_prev.delete("all")
            pl = dlg_state["plan"]
            sel = tree.selection()
            if not pl or not sel:
                return
            idx_g = int(sel[0])
            if 0 <= idx_g < len(pl.groups):
                g = pl.groups[idx_g]
                if g.first_page_thumb:
                    im = Image.open(io.BytesIO(g.first_page_thumb))
                    cw = max(cv_prev.winfo_width(), 240) - 10
                    ch = max(cv_prev.winfo_height(), 280) - 10
                    im.thumbnail((cw, ch), Image.Resampling.LANCZOS)
                    dlg_state["thumb_ref"] = ImageTk.PhotoImage(im)
                    cv_prev.create_image(cw // 2 + 5, ch // 2 + 5, image=dlg_state["thumb_ref"], anchor="center")

        def _edit_name(_e=None):
            pl = dlg_state["plan"]
            sel = tree.selection()
            if not pl or not sel:
                return
            idx_g = int(sel[0])
            g = pl.groups[idx_g]
            new_n = simpledialog.askstring("Editar Nombre", f"Nombre para documento #{g.index} ({g.page_range_str}):", initialvalue=g.target_filename, parent=dlg)
            if new_n and new_n.strip():
                clean = sanitize_path_segment(Path(new_n.strip()).stem, fallback=f"DOC_{g.index:03d}", max_len=100) + ".pdf"
                g.target_filename = clean
                _refresh_tree()

        def _merge_prev():
            pl = dlg_state["plan"]
            sel = tree.selection()
            if not pl or not sel:
                return
            idx_g = int(sel[0])
            if idx_g <= 0 or idx_g >= len(pl.groups):
                mb.showinfo("Aviso", "Selecciona un documento a partir del #2 para unirlo con el anterior.", parent=dlg)
                return
            prev_g = pl.groups[idx_g - 1]
            cur_g = pl.groups.pop(idx_g)
            prev_g.page_indices.extend(cur_g.page_indices)
            p1, p2 = prev_g.page_indices[0] + 1, prev_g.page_indices[-1] + 1
            prev_g.page_range_str = f"Pág. {p1}" if p1 == p2 else f"Págs. {p1}–{p2}"
            for k, gg in enumerate(pl.groups, start=1):
                gg.index = k
            _refresh_tree()
            v_status.set(f"Unido con el documento anterior. Total actual: {len(pl.groups)} documento(s).")

        def _do_scan():
            src = v_pdf.get().strip()
            if not src or not os.path.isfile(src):
                mb.showwarning("Archivo requerido", "Selecciona un PDF válido.", parent=dlg)
                return
            v_status.set("⏳ Analizando títulos página por página con OCR inteligente...")
            btn_scan.configure(state="disabled")
            btn_exec.configure(state="disabled")

            def _worker():
                try:
                    t_cfg = TitleAnalysisConfig.from_dict(self.rn_title_config.to_dict())
                    pl = plan_smart_split(
                        pdf_path=src,
                        mode="auto_title",
                        fallback_prefix=Path(src).stem[:24],
                        title_config=t_cfg,
                        progress_cb=lambda c, t, m: dlg.after(0, lambda msg=m: v_status.set(msg)) if dlg.winfo_exists() else None,
                    )

                    def _ok():
                        if not dlg.winfo_exists():
                            return
                        dlg_state["plan"] = pl
                        btn_scan.configure(state="normal")
                        btn_exec.configure(state="normal")
                        _refresh_tree()
                        bl = f" ({len(pl.discarded_blank_pages)} hoja(s) en blanco descartadas)" if pl.discarded_blank_pages else ""
                        v_status.set(f"✅ Detectados {len(pl.groups)} documento(s) en {pl.total_source_pages} páginas{bl}.")

                    if dlg.winfo_exists():
                        dlg.after(0, _ok)
                except Exception as exc:
                    if dlg.winfo_exists():
                        dlg.after(0, lambda e=exc: (btn_scan.configure(state="normal"), v_status.set(f"Error: {e}")))

            threading.Thread(target=_worker, daemon=True).start()

        def _do_exec():
            pl = dlg_state["plan"]
            outdir = v_outdir.get().strip()
            if not pl or not pl.groups:
                mb.showinfo("Analiza primero", "Presiona '1. Analizar Cortes por Título' primero.", parent=dlg)
                return
            if not outdir:
                mb.showwarning("Carpeta requerida", "Elige una carpeta de salida.", parent=dlg)
                return
            btn_exec.configure(state="disabled")
            btn_scan.configure(state="disabled")
            v_status.set("✂️ Separando PDFs...")

            def _worker():
                try:
                    created = execute_smart_split_plan(
                        plan=pl,
                        output_dir=outdir,
                        make_searchable=bool(v_make_ocr.get()),
                        progress_cb=lambda c, t, m: dlg.after(0, lambda msg=m: v_status.set(msg)) if dlg.winfo_exists() else None,
                    )

                    def _ok():
                        if not dlg.winfo_exists():
                            return
                        btn_exec.configure(state="normal")
                        btn_scan.configure(state="normal")
                        created_paths = [r[0] for r in created if r and os.path.isfile(r[0])]
                        if v_load_back.get() and created_paths:
                            self._rn_ingest_paths(created_paths)
                        mb.showinfo("Separación Completada", f"Se crearon {len(created_paths)} PDF(s) en:\n{outdir}", parent=dlg)
                        dlg.destroy()

                    if dlg.winfo_exists():
                        dlg.after(0, _ok)
                except Exception as exc:
                    if dlg.winfo_exists():
                        dlg.after(0, lambda e=exc: (btn_exec.configure(state="normal"), mb.showerror("Error", str(e), parent=dlg)))

            threading.Thread(target=_worker, daemon=True).start()

        tree.bind("<<TreeviewSelect>>", _on_sel)
        tree.bind("<Double-1>", _edit_name)
        btn_scan.configure(command=_do_scan)
        btn_merge.configure(command=_merge_prev)
        btn_exec.configure(command=_do_exec)
        dlg.after(120, _do_scan)

    def _rn_pick_split_src(self, v_pdf, v_outdir, parent_dlg):
        p = filedialog.askopenfilename(title="Seleccionar PDF Multipágina", filetypes=[("PDF", "*.pdf")], parent=parent_dlg)
        if p:
            v_pdf.set(p)
            v_outdir.set(os.path.join(os.path.dirname(p), f"{Path(p).stem}_Separados"))

    def _rn_on_bien_edit(self, _e=None):
        if self._rn_updating_fields or self.rn_selected_idx is None:
            return
        idx = self.rn_selected_idx
        it = self.rn_items[idx]
        bien_txt = self.var_rn_bien.get().strip()
        it["bien"] = bien_txt
        it["profile"].fields["BIEN"] = bien_txt
        tpl = self.var_rn_tpl.get().strip() or "{COD_PAT}_{BIEN}"
        # Si la plantilla actual no incluye {BIEN}, usar {BIEN} directamente al editar el nombre del bien
        use_tpl = tpl if "{BIEN}" in tpl.upper() else (
            "{COD_PAT}_{BIEN}" if it["profile"].fields.get("COD_PAT") else "{BIEN}"
        )
        stem = render_smart_template(use_tpl, it["profile"].fields, counter_idx=idx + 1, is_path=False)
        new_fname = f"{stem}.pdf" if not stem.lower().endswith(".pdf") else stem
        it["proposed_name"] = new_fname
        it["locked"] = True
        it["status"] = "Editado"
        self._rn_updating_fields = True
        try:
            self.var_rn_final.set(new_fname)
            self.var_rn_locked.set(True)
        finally:
            self._rn_updating_fields = False
        self._rn_update_single_row(idx)

    def _rn_on_final_edit(self, _e=None):
        if self._rn_updating_fields or self.rn_selected_idx is None:
            return
        idx = self.rn_selected_idx
        it = self.rn_items[idx]
        raw = self.var_rn_final.get().strip()
        if not raw:
            return
        clean = sanitize_path_segment(Path(raw).stem, fallback=Path(it["path"]).stem, max_len=110) + ".pdf"
        it["proposed_name"] = clean
        it["locked"] = True
        it["status"] = "Manual"
        self.var_rn_locked.set(True)
        self._rn_update_single_row(idx)

    def _rn_toggle_lock(self):
        if self.rn_selected_idx is None:
            return
        it = self.rn_items[self.rn_selected_idx]
        it["locked"] = bool(self.var_rn_locked.get())
        self._rn_update_single_row(self.rn_selected_idx)

    def _rn_revert_selected(self):
        if self.rn_selected_idx is None:
            return
        idx = self.rn_selected_idx
        it = self.rn_items[idx]
        it["locked"] = False
        it["proposed_name"] = os.path.basename(it["path"])
        it["status"] = "Sin cambios"
        self._rn_update_single_row(idx)
        self._rn_load_row_into_editor(idx, keep_viewer=True)

    def _rn_update_single_row(self, idx: int):
        if not (0 <= idx < len(self.rn_items)):
            return
        it = self.rn_items[idx]
        tag = "manual" if it["locked"] else ("same" if it["status"] == "Sin cambios" else "ok")
        st = f"🔒 {it['status']}" if it["locked"] else it["status"]
        if self.tree_rn.exists(str(idx)):
            col_disp = it.get("titulo") or it["bien"] or ""
            self.tree_rn.item(
                str(idx),
                values=(idx + 1, os.path.basename(it["path"]), it["proposed_name"], col_disp, st),
                tags=(tag,),
            )

    def _rn_save_and_next(self):
        if self.rn_selected_idx is None:
            return
        self._rn_on_final_edit()
        self._rn_step_row(1)
        self.etr_rn_bien.focus_set()
        self.etr_rn_bien.select_range(0, tk.END)

    def _rn_step_row(self, delta: int):
        if not self.rn_items:
            return
        cur = self.rn_selected_idx if self.rn_selected_idx is not None else 0
        nxt = max(0, min(len(self.rn_items) - 1, cur + delta))
        self.tree_rn.selection_set(str(nxt))
        self.tree_rn.see(str(nxt))
        self._rn_on_select_row()

    # --- Controles del Visor con Zoom ---
    def _rn_render_viewer(self):
        self.rn_canvas.delete("all")
        if self.rn_selected_idx is None or not (0 <= self.rn_selected_idx < len(self.rn_items)):
            return
        pdf_path = self.rn_items[self.rn_selected_idx]["path"]
        try:
            im, total = render_pdf_page_zoomed(
                pdf_path,
                page_index=self.rn_page_idx,
                zoom_pct=self.rn_zoom_pct,
                view_rotation=self.rn_view_rot,
            )
            self.rn_total_pages = total
            self.lbl_rn_page.configure(text=f"Pág. {min(self.rn_page_idx + 1, max(1, total))} / {total}")
            self.lbl_rn_zoom.configure(text=f"{int(round(self.rn_zoom_pct))}%")
            if im is not None:
                self._rn_viewer_photo = ImageTk.PhotoImage(im)
                pad = self._rn_img_pad
                self._rn_img_size = (im.width, im.height)
                self.rn_canvas.create_image(pad, pad, image=self._rn_viewer_photo, anchor="nw")
                self.rn_canvas.configure(scrollregion=(0, 0, im.width + pad * 2, im.height + pad * 2))
                self._rn_draw_roi_overlays()
        except Exception as e:
            self.rn_canvas.create_text(20, 20, text=f"Error al mostrar PDF: {e}", fill="#f87171", anchor="nw")

    # --- Controles Interactivos de Zona de Lectura (ROI) y Reglas / Perfiles ---
    def _rn_on_zone_preset_change(self, _e=None):
        key = self._rn_zone_lbl_to_key.get(self.var_rn_zone_preset.get(), "auto_top")
        self.rn_title_config.zone_preset = key
        self._rn_draw_roi_overlays()
        self.var_status.set(f"Zona de lectura cambiada a: {self.var_rn_zone_preset.get()}")

    def _rn_toggle_draw_mode(self, mode: str):
        if self._rn_draw_mode == mode:
            self._rn_draw_mode = None
        else:
            self._rn_draw_mode = mode
        self._rn_style_draw_buttons()
        if self._rn_draw_mode == "title":
            self.rn_canvas.configure(cursor="crosshair")
            self.var_status.set("🟩 Arrastra sobre el PDF en el visor para marcar la ZONA DE TÍTULO.")
        elif self._rn_draw_mode == "bien":
            self.rn_canvas.configure(cursor="crosshair")
            self.var_status.set("🟦 Arrastra sobre el PDF en el visor para marcar la ZONA DE BIEN / CÓDIGO.")
        else:
            self.rn_canvas.configure(cursor="fleur")
            self.var_status.set("Modo paneo restaurado.")

    def _rn_style_draw_buttons(self):
        if self._rn_draw_mode == "title":
            self.btn_rn_draw_title.configure(bg="#16a34a", fg="#ffffff")
        else:
            self.btn_rn_draw_title.configure(bg="#dcfce7", fg="#166534")
        if self._rn_draw_mode == "bien":
            self.btn_rn_draw_bien.configure(bg="#2563eb", fg="#ffffff")
        else:
            self.btn_rn_draw_bien.configure(bg="#dbeafe", fg="#1e40af")

    def _rn_clear_custom_rois(self):
        self.rn_title_config.title_roi = None
        self.rn_title_config.bien_roi = None
        self.rn_title_config.zone_preset = "auto_top"
        self.var_rn_zone_preset.set(self._rn_zone_key_to_lbl["auto_top"])
        self._rn_draw_mode = None
        self._rn_style_draw_buttons()
        self.rn_canvas.configure(cursor="fleur")
        self._rn_draw_roi_overlays()
        self.var_status.set("Zonas personalizadas limpiadas (modo Automático 0%–62%).")

    def _rn_unrotate_roi(self, roi: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
        """Convierte coordenadas normalizadas del visor rotado temporalmente a coordenadas reales del PDF."""
        x0, y0, x1, y1 = roi
        rot = int(self.rn_view_rot) % 360
        if rot == 90:
            pts = [(y0, 1.0 - x0), (y1, 1.0 - x1)]
        elif rot == 180:
            pts = [(1.0 - x0, 1.0 - y0), (1.0 - x1, 1.0 - y1)]
        elif rot == 270:
            pts = [(1.0 - y0, x0), (1.0 - y1, x1)]
        else:
            return roi
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (max(0.0, min(xs)), max(0.0, min(ys)), min(1.0, max(xs)), min(1.0, max(ys)))

    def _rn_rotate_roi_for_display(self, roi: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
        x0, y0, x1, y1 = roi
        rot = int(self.rn_view_rot) % 360
        if rot == 90:
            pts = [(1.0 - y0, x0), (1.0 - y1, x1)]
        elif rot == 180:
            pts = [(1.0 - x0, 1.0 - y0), (1.0 - x1, 1.0 - y1)]
        elif rot == 270:
            pts = [(y0, 1.0 - x0), (y1, 1.0 - x1)]
        else:
            return roi
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (max(0.0, min(xs)), max(0.0, min(ys)), min(1.0, max(xs)), min(1.0, max(ys)))

    def _rn_canvas_press(self, event):
        if self._rn_draw_mode is None:
            self.rn_canvas.scan_mark(event.x, event.y)
            return
        cx = self.rn_canvas.canvasx(event.x)
        cy = self.rn_canvas.canvasy(event.y)
        self._rn_drag_start = (cx, cy)
        color = "#16a34a" if self._rn_draw_mode == "title" else "#2563eb"
        if self._rn_drag_rect_id is not None:
            self.rn_canvas.delete(self._rn_drag_rect_id)
        self._rn_drag_rect_id = self.rn_canvas.create_rectangle(
            cx, cy, cx, cy, outline=color, width=2, dash=(4, 2), tags=("roi_drag",)
        )

    def _rn_canvas_drag(self, event):
        if self._rn_draw_mode is None:
            self.rn_canvas.scan_dragto(event.x, event.y, gain=1)
            return
        if self._rn_drag_start and self._rn_drag_rect_id is not None:
            cx = self.rn_canvas.canvasx(event.x)
            cy = self.rn_canvas.canvasy(event.y)
            sx, sy = self._rn_drag_start
            self.rn_canvas.coords(self._rn_drag_rect_id, sx, sy, cx, cy)

    def _rn_canvas_release(self, event):
        if self._rn_draw_mode is None or not self._rn_drag_start:
            return
        mode = self._rn_draw_mode
        sx, sy = self._rn_drag_start
        cx = self.rn_canvas.canvasx(event.x)
        cy = self.rn_canvas.canvasy(event.y)
        self._rn_drag_start = None
        if self._rn_drag_rect_id is not None:
            self.rn_canvas.delete(self._rn_drag_rect_id)
            self._rn_drag_rect_id = None

        iw, ih = self._rn_img_size
        pad = self._rn_img_pad
        if iw <= 20 or ih <= 20 or abs(cx - sx) < 10 or abs(cy - sy) < 8:
            self._rn_toggle_draw_mode(mode)
            return

        x0 = max(0.0, min(1.0, (min(sx, cx) - pad) / float(iw)))
        y0 = max(0.0, min(1.0, (min(sy, cy) - pad) / float(ih)))
        x1 = max(0.0, min(1.0, (max(sx, cx) - pad) / float(iw)))
        y1 = max(0.0, min(1.0, (max(sy, cy) - pad) / float(ih)))
        roi_pdf = self._rn_unrotate_roi((x0, y0, x1, y1))

        if mode == "title":
            self.rn_title_config.title_roi = roi_pdf
            self.rn_title_config.zone_preset = "custom"
            self.var_rn_zone_preset.set(self._rn_zone_key_to_lbl["custom"])
        else:
            self.rn_title_config.bien_roi = roi_pdf

        self._rn_draw_mode = None
        self._rn_style_draw_buttons()
        self.rn_canvas.configure(cursor="fleur")
        self._rn_draw_roi_overlays()

        # Probar lectura instantánea sobre la página actual y rellenar el campo correspondiente
        if self.rn_selected_idx is not None and 0 <= self.rn_selected_idx < len(self.rn_items):
            pdf_path = self.rn_items[self.rn_selected_idx]["path"]
            pno = self.rn_page_idx
            use_ocr = bool(self.var_rn_ocr.get())
            cfg_snap = TitleAnalysisConfig.from_dict(self.rn_title_config.to_dict())

            def task(progress_cb, _cancel_ev):
                progress_cb(1, 1, f"Leyendo zona {'Título' if mode == 'title' else 'Bien'} en pág. {pno + 1}...")
                if mode == "title":
                    return extract_title_from_pdf_page(pdf_path, page_index=pno, use_ocr=use_ocr, config=cfg_snap)
                return extract_text_from_pdf_roi(pdf_path, page_index=pno, roi=roi_pdf, use_ocr=use_ocr, config=cfg_snap, literal_override=True)

            def done(res):
                txt, conf, why = res
                if not txt:
                    self.var_status.set(f"⚠️ Zona marcada ({int(roi_pdf[0]*100)}%,{int(roi_pdf[1]*100)}%–{int(roi_pdf[2]*100)}%,{int(roi_pdf[3]*100)}%), pero no se leyó texto.")
                    return
                if mode == "title":
                    self._rn_updating_fields = True
                    try:
                        self.var_rn_titulo.set(txt)
                    finally:
                        self._rn_updating_fields = False
                    self._rn_on_titulo_edit()
                    self.var_status.set(f"🟩 Zona Título leída ({conf}% · {why}): {txt}")
                else:
                    self._rn_updating_fields = True
                    try:
                        self.var_rn_bien.set(txt)
                    finally:
                        self._rn_updating_fields = False
                    self._rn_on_bien_edit()
                    self.var_status.set(f"🟦 Zona Bien leída ({conf}%): {txt}")

            self._run_background(task, done)

    def _rn_draw_roi_overlays(self):
        self.rn_canvas.delete("roi_overlay")
        iw, ih = self._rn_img_size
        if iw <= 20 or ih <= 20:
            return
        pad = self._rn_img_pad

        def _draw_box(roi_norm, color, bg_tag, lbl_txt, dashed=False):
            rx0, ry0, rx1, ry1 = self._rn_rotate_roi_for_display(roi_norm)
            x0, y0 = pad + rx0 * iw, pad + ry0 * ih
            x1, y1 = pad + rx1 * iw, pad + ry1 * ih
            kw = {"dash": (5, 3)} if dashed else {}
            self.rn_canvas.create_rectangle(x0, y0, x1, y1, outline=color, width=2, tags=("roi_overlay",), **kw)
            self.rn_canvas.create_rectangle(x0, max(2, y0 - 16), x0 + 96, max(18, y0), fill=bg_tag, outline=color, tags=("roi_overlay",))
            self.rn_canvas.create_text(x0 + 4, max(10, y0 - 8), text=lbl_txt, fill="#ffffff", font=("Segoe UI", 7, "bold"), anchor="w", tags=("roi_overlay",))

        if self.rn_title_config.zone_preset == "custom" and self.rn_title_config.title_roi:
            _draw_box(self.rn_title_config.title_roi, "#16a34a", "#16a34a", "🟩 ZONA TÍTULO", dashed=False)
        elif self.rn_title_config.zone_preset not in ("auto_top", "full_page"):
            _draw_box(self.rn_title_config.effective_title_roi(), "#16a34a", "#15803d", "🟩 ZONA PREDEF.", dashed=True)

        if self.rn_title_config.bien_roi:
            _draw_box(self.rn_title_config.bien_roi, "#2563eb", "#2563eb", "🟦 ZONA BIEN", dashed=False)

    def _rn_open_zone_rules_dialog(self):
        """Ventana para personalizar reglas de lectura de títulos y guardar/cargar perfiles de zonas ROI."""
        dlg = tk.Toplevel(self)
        dlg.title("Personalizar Análisis de Títulos y Perfiles de Zonas (ROI)")
        dlg.geometry("560x500")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()

        profiles = load_title_zone_profiles()

        # 1. Perfiles guardados
        lf_prof = ttk.LabelFrame(dlg, text=" 1. Perfiles Guardados de Zonas y Reglas ", padding=8)
        lf_prof.pack(fill="x", padx=10, pady=(10, 6))

        v_prof_name = tk.StringVar(value="")
        cb_prof = ttk.Combobox(lf_prof, textvariable=v_prof_name, values=sorted(profiles.keys()), width=28)
        cb_prof.pack(side="left", fill="x", expand=True, padx=(0, 6))

        # 2. Modo de lectura dentro de la zona
        lf_mode = ttk.LabelFrame(dlg, text=" 2. Modo de Lectura dentro de la Zona ", padding=8)
        lf_mode.pack(fill="x", padx=10, pady=6)

        v_read_mode = tk.StringVar(value=self.rn_title_config.zone_read_mode)
        ttk.Radiobutton(
            lf_mode,
            text="🧠 Título Inteligente (filtra membretes, prioriza encabezado y une 2 líneas)",
            variable=v_read_mode,
            value="smart",
        ).pack(anchor="w", pady=1)
        ttk.Radiobutton(
            lf_mode,
            text="📝 Texto Literal de la Zona (toma tal cual todo el texto dentro del recuadro dibujado)",
            variable=v_read_mode,
            value="literal",
        ).pack(anchor="w", pady=1)

        # Resumen de zonas activas
        tr = self.rn_title_config.title_roi
        br = self.rn_title_config.bien_roi
        v_roi_info = tk.StringVar(
            value=f"🟩 Zona Título: {tr if tr else self.rn_title_config.zone_preset}   |   🟦 Zona Bien: {br if br else '(sin marcar)'}"
        )
        ttk.Label(lf_mode, textvariable=v_roi_info, style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

        # 3. Reglas personalizadas
        lf_rules = ttk.LabelFrame(dlg, text=" 3. Reglas Personalizadas (una frase o palabra por línea) ", padding=8)
        lf_rules.pack(fill="both", expand=True, padx=10, pady=6)
        lf_rules.columnconfigure(0, weight=1)
        lf_rules.columnconfigure(1, weight=1)
        lf_rules.rowconfigure(1, weight=1)

        ttk.Label(lf_rules, text="🚫 Membretes / Frases a IGNORAR:", font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 6), pady=(0, 3))
        ttk.Label(lf_rules, text="⭐ Palabras Clave de TÍTULO propias:", font=("Segoe UI", 8, "bold")).grid(row=0, column=1, sticky="w", padx=(6, 0), pady=(0, 3))

        txt_ign = tk.Text(lf_rules, height=8, font=("Consolas", 8), wrap="word")
        txt_ign.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        txt_ign.insert("1.0", "\n".join(self.rn_title_config.ignore_phrases))

        txt_kw = tk.Text(lf_rules, height=8, font=("Consolas", 8), wrap="word")
        txt_kw.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        txt_kw.insert("1.0", "\n".join(self.rn_title_config.extra_title_keywords))

        def _collect_into_config():
            self.rn_title_config.zone_read_mode = v_read_mode.get()
            self.rn_title_config.ignore_phrases = [ln.strip() for ln in txt_ign.get("1.0", tk.END).splitlines() if ln.strip()]
            self.rn_title_config.extra_title_keywords = [ln.strip() for ln in txt_kw.get("1.0", tk.END).splitlines() if ln.strip()]

        def _load_profile():
            name = v_prof_name.get().strip()
            if name not in profiles:
                mb.showinfo("Perfil no encontrado", "Selecciona un perfil guardado de la lista.", parent=dlg)
                return
            loaded = profiles[name]
            self.rn_title_config = TitleAnalysisConfig.from_dict(loaded.to_dict())
            self.var_rn_zone_preset.set(self._rn_zone_key_to_lbl.get(self.rn_title_config.zone_preset, self._rn_zone_key_to_lbl["auto_top"]))
            v_read_mode.set(self.rn_title_config.zone_read_mode)
            txt_ign.delete("1.0", tk.END)
            txt_ign.insert("1.0", "\n".join(self.rn_title_config.ignore_phrases))
            txt_kw.delete("1.0", tk.END)
            txt_kw.insert("1.0", "\n".join(self.rn_title_config.extra_title_keywords))
            v_roi_info.set(
                f"🟩 Zona Título: {self.rn_title_config.title_roi or self.rn_title_config.zone_preset}   |   🟦 Zona Bien: {self.rn_title_config.bien_roi or '(sin marcar)'}"
            )
            self._rn_draw_roi_overlays()
            self.var_status.set(f"Perfil de zona cargado: {name}")

        def _save_profile():
            name = v_prof_name.get().strip()
            if not name:
                mb.showwarning("Nombre requerido", "Escribe un nombre para el perfil (ej. 'Acta de Entrega' o 'Factura').", parent=dlg)
                return
            _collect_into_config()
            profiles[name] = TitleAnalysisConfig.from_dict(self.rn_title_config.to_dict())
            save_title_zone_profiles(profiles)
            cb_prof["values"] = sorted(profiles.keys())
            mb.showinfo("Perfil Guardado", f"Perfil '{name}' guardado correctamente.", parent=dlg)

        def _del_profile():
            name = v_prof_name.get().strip()
            if name in profiles:
                del profiles[name]
                save_title_zone_profiles(profiles)
                cb_prof["values"] = sorted(profiles.keys())
                v_prof_name.set("")

        ttk.Button(lf_prof, text="📂 Cargar", width=9, command=_load_profile).pack(side="left", padx=2)
        ttk.Button(lf_prof, text="💾 Guardar", width=10, command=_save_profile).pack(side="left", padx=2)
        ttk.Button(lf_prof, text="🗑️", width=3, command=_del_profile).pack(side="left", padx=2)

        bot = ttk.Frame(dlg, padding=10)
        bot.pack(fill="x")

        def _apply_and_close():
            _collect_into_config()
            self._rn_draw_roi_overlays()
            self.var_status.set(
                f"Reglas actualizadas ({self.rn_title_config.zone_read_mode} · "
                f"{len(self.rn_title_config.ignore_phrases)} ignoradas · {len(self.rn_title_config.extra_title_keywords)} claves)."
            )
            dlg.destroy()

        ttk.Button(bot, text="Cancelar", command=dlg.destroy).pack(side="right", padx=4)
        ttk.Button(bot, text="✅ Aplicar Reglas", command=_apply_and_close).pack(side="right", padx=4)

    def _rn_schedule_viewer_render(self, delay_ms: int = 55):
        if self._rn_zoom_job is not None:
            try:
                self.after_cancel(self._rn_zoom_job)
            except Exception:
                pass
        self._rn_zoom_job = self.after(delay_ms, self._rn_exec_scheduled_render)

    def _rn_exec_scheduled_render(self):
        self._rn_zoom_job = None
        self._rn_render_viewer()

    def _rn_adjust_zoom(self, delta: float):
        self._rn_set_zoom(self.rn_zoom_pct + delta)

    def _rn_set_zoom(self, new_zoom: float):
        self.rn_zoom_pct = max(35.0, min(400.0, float(new_zoom)))
        self.lbl_rn_zoom.configure(text=f"{int(round(self.rn_zoom_pct))}%")
        self._rn_schedule_viewer_render(40)

    def _rn_fit_width(self):
        if self.rn_selected_idx is None:
            return
        pdf_path = self.rn_items[self.rn_selected_idx]["path"]
        try:
            import fitz as _fitz
            with _fitz.open(pdf_path) as doc:
                pg = doc[min(self.rn_page_idx, len(doc) - 1)]
                pw = pg.rect.height if (self.rn_view_rot % 180 == 90) else pg.rect.width
            cw = max(self.rn_canvas.winfo_width() - 36, 320)
            # Base 100% = 115 DPI => width_px_at_100 = pw * (115 / 72)
            w_at_100 = max(1.0, pw * (115.0 / 72.0))
            self._rn_set_zoom((cw / w_at_100) * 100.0)
        except Exception:
            self._rn_set_zoom(100.0)

    def _rn_fit_page(self):
        if self.rn_selected_idx is None:
            return
        pdf_path = self.rn_items[self.rn_selected_idx]["path"]
        try:
            import fitz as _fitz
            with _fitz.open(pdf_path) as doc:
                pg = doc[min(self.rn_page_idx, len(doc) - 1)]
                pw, ph = (pg.rect.height, pg.rect.width) if (self.rn_view_rot % 180 == 90) else (pg.rect.width, pg.rect.height)
            cw = max(self.rn_canvas.winfo_width() - 36, 320)
            ch = max(self.rn_canvas.winfo_height() - 36, 380)
            zx = (cw / max(1.0, pw * (115.0 / 72.0))) * 100.0
            zy = (ch / max(1.0, ph * (115.0 / 72.0))) * 100.0
            self._rn_set_zoom(min(zx, zy))
        except Exception:
            self._rn_set_zoom(80.0)

    def _rn_rotate_view(self):
        self.rn_view_rot = (self.rn_view_rot + 90) % 360
        self._rn_render_viewer()

    def _rn_change_page(self, delta: int):
        if self.rn_total_pages <= 1:
            return
        nxt = max(0, min(self.rn_total_pages - 1, self.rn_page_idx + delta))
        if nxt != self.rn_page_idx:
            self.rn_page_idx = nxt
            self._rn_render_viewer()

    def _rn_on_viewer_wheel(self, event):
        ctrl = bool(event.state & 0x0004)
        if self.var_rn_wheel_zoom.get() or ctrl:
            step = 20.0 if event.delta > 0 else -20.0
            self._rn_adjust_zoom(step)
        else:
            self.rn_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    # --- Ejecución del Renombrado y Exportación CSV ---
    def _rn_build_org_plan(self) -> List[OrganizePlanItem]:
        mode = self.var_rn_mode.get()
        outdir = self.var_rn_outdir.get().strip()
        reserved = set()
        plan: List[OrganizePlanItem] = []
        for it in self.rn_items:
            src = it["path"]
            prof: DocumentProfile = it["profile"]
            target_fname = it["proposed_name"].strip() or os.path.basename(src)
            if not target_fname.lower().endswith(".pdf"):
                target_fname += ".pdf"
            if mode == "in_place":
                t_dir = os.path.dirname(os.path.abspath(src))
                sub = "(Misma carpeta)"
            else:
                t_dir = outdir or os.path.join(os.path.dirname(os.path.abspath(src)), "PDFs_Renombrados")
                sub = os.path.basename(t_dir)
            cand = os.path.join(t_dir, target_fname)
            if os.path.normcase(os.path.abspath(cand)) == os.path.normcase(os.path.abspath(src)):
                full_t = os.path.abspath(src)
                reserved.add(os.path.normcase(full_t))
                st = "Sin cambios"
            else:
                full_t = unique_dest_path(cand, reserved)
                st = it["status"]
            plan.append(
                OrganizePlanItem(
                    source_path=src,
                    rel_source=os.path.basename(src),
                    page_count=prof.page_count,
                    size_bytes=prof.size_bytes,
                    detected_info=it["bien"] or prof.doc_type_short,
                    target_subfolder=sub,
                    target_filename=os.path.basename(full_t),
                    target_full_path=full_t,
                    status=st,
                )
            )
        return plan

    def _rn_apply_all(self):
        if not self.rn_items:
            mb.showwarning("Sin archivos", "Carga al menos un PDF primero.", parent=self)
            return
        mode = self.var_rn_mode.get()
        if mode == "copy" and not self.var_rn_outdir.get().strip():
            mb.showwarning("Carpeta requerida", "Elige una carpeta destino para las copias renombradas.", parent=self)
            return
        plan = self._rn_build_org_plan()
        to_change = sum(
            1 for it in plan
            if it.target_full_path and os.path.normcase(os.path.abspath(it.source_path)) != os.path.normcase(os.path.abspath(it.target_full_path))
        )
        if to_change == 0:
            mb.showinfo("Sin cambios", "No hay cambios de nombre pendientes por aplicar.", parent=self)
            return
        verb = "RENOMBRAR EN SITIO" if mode == "in_place" else "COPIAR RENOMBRADOS"
        if not mb.askyesno("Confirmar Renombrado", f"Se van a {verb} {to_change} archivo(s) PDF.\n¿Deseas continuar?", parent=self):
            return

        op = "move" if mode == "in_place" else "copy"

        def task(progress_cb, cancel_ev):
            return execute_folder_organization(
                plan,
                operation=op,
                undo_log_path=UNDO_LOG_FILE if op == "move" else None,
                progress_cb=progress_cb,
                cancel_event=cancel_ev,
            )

        def done(res):
            ok_c, skip_c, err_c = res
            if op == "move":
                # Actualizar rutas locales en la tabla tras renombrar en sitio
                for item_dict, p_it in zip(self.rn_items, plan):
                    if p_it.target_full_path and os.path.isfile(p_it.target_full_path):
                        item_dict["path"] = p_it.target_full_path
                        item_dict["status"] = "Renombrado"
                        item_dict["locked"] = False
                self._rn_refresh_tree()
            self.var_status.set(f"{verb} completado: {ok_c} OK, {skip_c} sin cambios, {err_c} error(es).")
            extra = "\n(Puedes revertir con '↩ Deshacer')" if op == "move" else ""
            mb.showinfo(
                "Renombrado Completado",
                f"Operación ({verb}) terminada:\n• Renombrados: {ok_c}\n• Sin cambios/omitidos: {skip_c}\n• Errores: {err_c}{extra}",
                parent=self,
            )

        self._run_background(task, done)

    def _rn_export_csv(self):
        if not self.rn_items:
            mb.showwarning("Sin archivos", "Carga PDFs primero para exportar la tabla.", parent=self)
            return
        out = filedialog.asksaveasfilename(
            title="Exportar Tabla de Renombrado CSV",
            defaultextension=".csv",
            initialfile="renombrado_pdfs.csv",
            filetypes=[("Archivo CSV", "*.csv")],
            parent=self,
        )
        if not out:
            return
        export_plan_csv(self._rn_build_org_plan(), out)
        mb.showinfo("CSV Exportado", f"Reporte guardado en:\n{out}", parent=self)


def main():
    app = ScannedPDFManagerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
