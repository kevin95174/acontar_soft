#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Motor de Administración de PDFs Escaneados (100% Offline)
=========================================================
Provee las operaciones de backend para `administrar_pdf_escaneados.py`:
- Renderizado rápido de miniaturas y páginas con PyMuPDF (`fitz`).
- OCR nativo de Windows (`winrt.windows.media.ocr`) con cajas por palabra
  para crear PDFs buscables (capa de texto invisible) y auto-orientación.
- Lectura de códigos QR y Códigos de Barras (`pyzbar` + preprocesamiento OpenCV).
- Limpieza de escaneos (enderezado/deskew, recorte de bordes negros, blanqueado
  de fondo gris, modo B/N nítido/adaptativo, contraste, nitidez, compresión DPI/JPEG).
- Detección automática de páginas en blanco y duplicados (SHA-256 + dHash visual).
- Unión, división (por cortes, rangos, cada N páginas, QR/Barras, patrón OCR o
  separador en blanco) y estandarización a A4.
- Clasificación y ordenamiento automático en carpetas y subcarpetas con vista
  previa, manejo de colisiones, reporte CSV y registro para deshacer (Undo).
"""

import asyncio
import csv
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import cv2
import fitz
import numpy as np
from PIL import Image, ImageEnhance, ImageOps

try:
    from pyzbar import pyzbar
    HAS_PYZBAR = True
except Exception:
    pyzbar = None
    HAS_PYZBAR = False

try:
    from winrt.windows.graphics.imaging import BitmapDecoder, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream
    HAS_WINRT_OCR = True
except Exception:
    BitmapDecoder = None
    BitmapPixelFormat = None
    SoftwareBitmap = None
    OcrEngine = None
    DataWriter = None
    InMemoryRandomAccessStream = None
    HAS_WINRT_OCR = False


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}

MONTH_NAMES_ES = {
    1: "01_Enero",
    2: "02_Febrero",
    3: "03_Marzo",
    4: "04_Abril",
    5: "05_Mayo",
    6: "06_Junio",
    7: "07_Julio",
    8: "08_Agosto",
    9: "09_Septiembre",
    10: "10_Octubre",
    11: "11_Noviembre",
    12: "12_Diciembre",
}

DEFAULT_CATEGORY_RULES: List[Tuple[str, List[str]]] = [
    (
        "Margesis",
        [
            "margesi de bienes",
            "margesi patrimonial",
            "margesi muebles",
            "margesi inmuebles",
            "margesi de activos",
            "registro margesi",
            "reporte margesi",
            "margesi",
        ],
    ),
    (
        "Fichas_Levantamiento",
        [
            "ficha de levantamiento",
            "levantamiento de informacion",
            "levantamiento de inventario",
            "ficha de toma de inventario",
            "ficha de inventario",
            "ficha de verificacion",
            "ficha de registro patrimonial",
            "toma de inventario",
            "ficha patrimonial",
        ],
    ),
    (
        "Actas_Asignacion",
        [
            "acta de asignacion",
            "actas de asignacion",
            "asignacion en uso",
            "asignacion de bienes",
            "ficha de asignacion",
            "cargo de asignacion",
            "hoja de asignacion",
            "constancia de asignacion",
            "cargo personal de bienes",
            "cargo personal",
        ],
    ),
    (
        "Actas_Entrega_Recepcion",
        [
            "acta de entrega y recepcion",
            "acta de entrega",
            "acta de recepcion",
            "acta de conformidad",
            "acta de transferencia",
            "acta de devolucion",
            "acta de desplazamiento",
            "entrega y recepcion",
            "entrega de cargo",
            "constancia de entrega",
            "cargo de entrega",
        ],
    ),
    (
        "Actas_Baja_Saneamiento",
        [
            "acta de baja",
            "baja de bienes",
            "baja patrimonial",
            "acta de saneamiento",
            "saneamiento de bienes",
            "saneamiento patrimonial",
            "acta de disposicion",
            "acta de donacion",
            "acta de destruccion",
            "acta de chatarreo",
            "bienes sobrantes",
            "bienes faltantes",
        ],
    ),
    (
        "Pecosas_y_NEA",
        [
            "pedido comprobante de salida",
            "pecosa",
            "nota de entrada a almacen",
            "nota de entrada",
            "n.e.a",
            "nea",
            "guia de remision",
            "kardex",
        ],
    ),
    (
        "Ordenes_Compra_Servicio",
        [
            "orden de compra",
            "orden de servicio",
            "o/c",
            "o/s",
            "cuadro comparativo",
            "conformidad de servicio",
            "siaf",
        ],
    ),
    (
        "Facturas_y_Comprobantes",
        [
            "factura electronica",
            "factura",
            "boleta de venta",
            "boleta electronica",
            "comprobante de pago",
            "nota de credito",
            "recibo por honorarios",
        ],
    ),
    (
        "Resoluciones_Oficios_Informes",
        [
            "resolucion directoral",
            "resolucion gerencial",
            "resolucion administrativa",
            "resolucion de alcaldia",
            "resolucion jefatural",
            "se resuelve",
            "oficio multiple",
            "oficio",
            "memorando",
            "memorandum",
            "informe tecnico",
            "informe",
            "carta",
        ],
    ),
    (
        "Personal_y_DNI",
        [
            "documento nacional de identidad",
            "reniec",
            "dni",
            "contrato de trabajo",
            "contrato cas",
            "constancia de trabajo",
            "boleta de pago",
            "legajo",
            "planilla",
        ],
    ),
]

CATEGORY_RULES_FILE = str(Path(__file__).resolve().parent / ".pdf_category_rules.txt")
OCR_CACHE_FILE = str(Path(__file__).resolve().parent / ".pdf_ocr_cache.sqlite")

CATEGORY_FILENAME_PREFIXES: Dict[str, str] = {
    "margesis": "MARGESI",
    "fichas_levantamiento": "FICHA_LEVANTAMIENTO",
    "actas_asignacion": "ACTA_ASIGNACION",
    "actas_entrega_recepcion": "ACTA_ENTREGA",
    "actas_baja_saneamiento": "ACTA_BAJA",
    "pecosas_y_nea": "PECOSA",
    "ordenes_compra_servicio": "ORDEN",
    "facturas_y_comprobantes": "FACTURA",
    "resoluciones_oficios_informes": "OFICIO",
    "personal_y_dni": "PERSONAL",
}

REGEX_PRESETS: List[Tuple[str, str]] = [
    ("Código Patrimonial (12 dígitos)", r"\b(\d{12})\b"),
    ("DNI (8 dígitos)", r"\b(?:DNI[\s:\.\-]*?)?(\d{8})\b"),
    ("Código Interno (COD INT / INT)", r"C[OÓ]D[\.\s\-]*INT[\.\s:\-]*([A-Za-z0-9\-]+)"),
    ("N° de Acta / Cargo / Oficio", r"(?:ACTA|CARGO|OFICIO|INFORME|MEMO\w*)[\sN°º\.\-:]*([0-9]{1,6}(?:-[0-9]{2,4})?)"),
    ("RUC (11 dígitos)", r"\b((?:10|20)\d{9})\b"),
    ("Fecha (DD/MM/YYYY)", r"\b(\d{2}[/\-\.]\d{2}[/\-\.]20\d{2})\b"),
]

ORGANIZE_MODES: List[Tuple[str, str]] = [
    ("category_ocr", "Por Categoría / Palabras Clave (OCR + Nombre)"),
    ("date_and_category", "Subcarpetas Año / Mes / Categoría (OCR)"),
    ("date_ym", "Por Fecha (Año / Mes)"),
    ("regex_ocr", "Por Dato Extraído con Patrón / Regex (OCR o Nombre)"),
    ("qr_barcode", "Por Código QR o Barras (Pág. 1)"),
    ("filename_prefix", "Por Prefijo del Nombre de Archivo"),
    ("page_count", "Por Cantidad de Páginas"),
]

CLEAN_COLOR_MODES: List[Tuple[str, str]] = [
    ("color", "Mantener Color"),
    ("grayscale", "Escala de Grises"),
    ("bw_adaptive", "Blanco y Negro Nítido (Adaptativo)"),
    ("bw_otsu", "Blanco y Negro Puro (Otsu)"),
]

ORIENTATION_MODES: List[Tuple[str, str]] = [
    ("keep", "Sin cambio (mantener orientación actual)"),
    ("auto_ocr", "🧠 Orientado Inteligente (Auto-rotar cada página con OCR)"),
    ("rot_90", "↻ Rotar todas +90° (Horario)"),
    ("rot_180", "🔄 Rotar todas 180° (Invertir)"),
    ("rot_270", "↺ Rotar todas 270° (-90° Antihorario)"),
    ("force_portrait", "📄 Forzar Vertical (rota 90° solo hojas horizontales)"),
    ("force_landscape", "🖼️ Forzar Horizontal (rota 90° solo hojas verticales)"),
]


@dataclass
class PageSpec:
    """Representa una página en el Organizador Visual (proveniente de PDF o imagen)."""
    source_path: str
    page_index: int  # 0-based para PDF; -1 si es imagen directa
    is_image: bool = False
    rotation: int = 0  # Rotación adicional (0, 90, 180, 270)
    is_blank: bool = False
    blank_score: float = 0.0
    split_before: bool = False
    label_hint: str = ""
    thumb_bytes: Optional[bytes] = None


@dataclass
class CleanOptions:
    """Parámetros de limpieza, orientación, enderezado y compresión de páginas escaneadas."""
    orientation_mode: str = "keep"  # keep | auto_ocr | rot_90 | rot_180 | rot_270 | force_portrait | force_landscape
    deskew: bool = True
    crop_black_borders: bool = False
    whiten_background: bool = True
    color_mode: str = "color"  # color | grayscale | bw_adaptive | bw_otsu
    contrast: float = 1.15
    sharpness: float = 1.2
    dpi: int = 180
    jpeg_quality: int = 78
    remove_blank_pages: bool = False
    blank_threshold_pct: float = 0.4  # % máximo de píxeles oscuros para considerar hoja en blanco
    normalize_a4: bool = False
    make_searchable: bool = False


@dataclass
class OrganizePlanItem:
    """Fila de previsualización del plan de ordenamiento en carpetas/subcarpetas."""
    source_path: str
    rel_source: str
    page_count: int
    size_bytes: int
    detected_info: str
    target_subfolder: str
    target_filename: str
    target_full_path: str
    status: str = "Listo"  # "Listo" | "Duplicado exacto" | "Duplicado visual" | "Omitido" | "Error"
    is_duplicate: bool = False
    sha256: str = ""
    dhash: Optional[int] = None
    detected_category: str = ""
    detected_office: str = ""
    manual_name: bool = False


# ==============================================================================
# UTILIDADES GENERALES
# ==============================================================================
def sanitize_path_segment(name: str, fallback: str = "Sin_Clasificar", max_len: int = 64) -> str:
    """Limpia un texto para usarlo de forma segura como nombre de carpeta o archivo en Windows."""
    s = str(name or "").strip()
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", s)
    s = re.sub(r"\s+", " ", s).strip(" ._-")
    if not s:
        return fallback
    if len(s) > max_len:
        s = s[:max_len].rstrip(" ._-")
    reserved = {
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    }
    if s.upper() in reserved:
        s = f"_{s}"
    return s or fallback


def format_size(num_bytes: int) -> str:
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} GB"


def unique_dest_path(dest_path: str, reserved_paths: Optional[set] = None) -> str:
    """Evita sobrescribir archivos existentes agregando _2, _3, etc."""
    p = Path(dest_path)
    stem = p.stem
    suffix = p.suffix
    parent = p.parent
    candidate = str(p)
    norm = os.path.normcase(os.path.abspath(candidate))
    idx = 2
    while os.path.exists(candidate) or (reserved_paths is not None and norm in reserved_paths):
        candidate = str(parent / f"{stem}_{idx}{suffix}")
        norm = os.path.normcase(os.path.abspath(candidate))
        idx += 1
    if reserved_paths is not None:
        reserved_paths.add(norm)
    return candidate


def compute_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_dhash(pil_img: Image.Image, hash_size: int = 8) -> int:
    """Calcula un hash perceptual dHash de 64 bits para detectar páginas/PDFs visualmente iguales."""
    gray = pil_img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    arr = np.asarray(gray, dtype=np.int16)
    diff = arr[:, 1:] > arr[:, :-1]
    val = 0
    for bit in diff.flatten():
        val = (val << 1) | int(bit)
    return val


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def parse_page_ranges(ranges_str: str, total_pages: int) -> List[List[int]]:
    """
    Convierte una cadena de rangos 1-based separados por comas o punto y coma
    (ej. '1-3, 4-5, 6') en grupos de índices 0-based: [[0,1,2], [3,4], [5]].
    """
    groups: List[List[int]] = []
    tokens = [t.strip() for t in re.split(r"[,;]+", ranges_str or "") if t.strip()]
    for tok in tokens:
        if "-" in tok:
            parts = tok.split("-", 1)
            a = max(1, int(parts[0].strip())) if parts[0].strip() else 1
            b = min(total_pages, int(parts[1].strip())) if parts[1].strip() else total_pages
            if a <= b:
                groups.append(list(range(a - 1, b)))
            else:
                groups.append(list(range(a - 1, b - 2, -1)))
        else:
            p = int(tok)
            if 1 <= p <= total_pages:
                groups.append([p - 1])
    return [g for g in groups if g]


# ==============================================================================
# OCR NATIVO DE WINDOWS (IN-PROCESS WINRT CON COORDENADAS POR PALABRA — ULTRA RÁPIDO)
# ==============================================================================
_WINRT_TLS = threading.local()


def _get_winrt_loop():
    """Devuelve un event loop `asyncio` reutilizable por hilo (evita crear/destruir uno por página)."""
    loop = getattr(_WINRT_TLS, "loop", None)
    if loop is None or loop.is_closed():
        loop = asyncio.new_event_loop()
        _WINRT_TLS.loop = loop
    return loop


def _get_winrt_engine():
    """Devuelve una instancia de `OcrEngine` por hilo para OCR paralelo seguro."""
    if not HAS_WINRT_OCR:
        return None
    eng = getattr(_WINRT_TLS, "engine", None)
    if eng is None:
        eng = OcrEngine.try_create_from_user_profile_languages()
        if eng is None:
            langs = OcrEngine.available_recognizer_languages
            if langs:
                eng = OcrEngine.try_create_from_language(langs[0])
        _WINRT_TLS.engine = eng
    return eng


async def _ocr_gray8_async(
    raw_gray: bytes,
    width: int,
    height: int,
    need_words: bool = True,
) -> Tuple[str, List[Tuple[str, float, float, float, float]]]:
    eng = _get_winrt_engine()
    if eng is None or width <= 0 or height <= 0:
        return "", []
    writer = DataWriter()
    writer.write_bytes(raw_gray)
    buf = writer.detach_buffer()
    bmp = SoftwareBitmap(BitmapPixelFormat.GRAY8, width, height)
    bmp.copy_from_buffer(buf)
    res = await eng.recognize_async(bmp)
    words: List[Tuple[str, float, float, float, float]] = []
    lines_out: List[str] = []
    for ln in res.lines:
        lines_out.append(ln.text)
        if need_words:
            for wd in ln.words:
                r = wd.bounding_rect
                words.append((wd.text, float(r.x), float(r.y), float(r.width), float(r.height)))
    return "\n".join(lines_out), words


async def _ocr_png_bytes_async(png_bytes: bytes) -> Tuple[str, List[Tuple[str, float, float, float, float]]]:
    eng = _get_winrt_engine()
    if eng is None:
        return "", []
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(png_bytes)
    await writer.store_async()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bmp = await decoder.get_software_bitmap_async()
    res = await eng.recognize_async(bmp)
    words: List[Tuple[str, float, float, float, float]] = []
    lines_out: List[str] = []
    for ln in res.lines:
        lines_out.append(ln.text)
        for wd in ln.words:
            r = wd.bounding_rect
            words.append((wd.text, float(r.x), float(r.y), float(r.width), float(r.height)))
    return "\n".join(lines_out), words


def ocr_gray_bytes(
    raw_gray: bytes,
    width: int,
    height: int,
    need_words: bool = True,
) -> Tuple[str, List[Tuple[str, float, float, float, float]]]:
    """
    Ejecuta OCR nativo de Windows directamente sobre un buffer GRAY8 (1 byte/píxel),
    sin compresión PNG y reutilizando el event loop del hilo.
    """
    if not HAS_WINRT_OCR or SoftwareBitmap is None or BitmapPixelFormat is None:
        return "", []
    try:
        loop = _get_winrt_loop()
        return loop.run_until_complete(_ocr_gray8_async(raw_gray, width, height, need_words=need_words))
    except Exception:
        return "", []


def ocr_fitz_page_fast(
    page: "fitz.Page",
    dpi: int = 115,
    clip_rel: Optional[Tuple[float, float, float, float]] = None,
) -> str:
    """
    Renderiza directamente una página (o solo una franja como el encabezado superior)
    a escala de grises `fitz.csGRAY` y la pasa directo a Windows OCR sin pasar por PIL ni PNG.
    """
    if not HAS_WINRT_OCR:
        return ""
    try:
        zoom = dpi / 72.0
        clip = None
        if clip_rel is not None:
            r = page.rect
            x0, y0, x1, y1 = clip_rel
            clip = fitz.Rect(
                r.x0 + r.width * max(0.0, min(1.0, x0)),
                r.y0 + r.height * max(0.0, min(1.0, y0)),
                r.x0 + r.width * max(0.0, min(1.0, x1)),
                r.y0 + r.height * max(0.0, min(1.0, y1)),
            )
            if clip.width < 10 or clip.height < 10:
                clip = None
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csGRAY, alpha=False, clip=clip)
        if pix.width <= 0 or pix.height <= 0:
            return ""
        raw = bytes(pix.samples)
        if pix.stride != pix.width:
            # Desempacar filas si hubiese padding
            raw = b"".join(raw[row * pix.stride : row * pix.stride + pix.width] for row in range(pix.height))
        txt, _ = ocr_gray_bytes(raw, pix.width, pix.height, need_words=False)
        return txt
    except Exception:
        return ""


def ocr_pil_image(pil_img: Image.Image) -> Tuple[str, List[Tuple[str, float, float, float, float]]]:
    """
    Ejecuta OCR nativo de Windows sobre una imagen PIL.
    Retorna `(texto_completo, [(palabra, x, y, w, h), ...])` en píxeles de `pil_img`.
    """
    if not HAS_WINRT_OCR:
        return "", []
    try:
        if SoftwareBitmap is not None and BitmapPixelFormat is not None:
            im_l = pil_img.convert("L") if pil_img.mode != "L" else pil_img
            w, h = im_l.size
            txt, words = ocr_gray_bytes(im_l.tobytes(), w, h, need_words=True)
            return txt, words
        im = pil_img.convert("RGB") if pil_img.mode != "RGB" else pil_img
        buf = io.BytesIO()
        im.save(buf, format="PNG", compress_level=1)
        loop = _get_winrt_loop()
        return loop.run_until_complete(_ocr_png_bytes_async(buf.getvalue()))
    except Exception:
        return "", []


# ==============================================================================
# CACHÉ PERSISTENTE SQLITE DE TEXTO/OCR (ACELERA RE-ANÁLISIS A < 1 SEGUNDO)
# ==============================================================================
class _PdfOcrCache:
    """Caché SQLite thread-safe de texto extraído (nativo u OCR) por archivo/tamaño/fecha."""

    def __init__(self, db_path: str = OCR_CACHE_FILE):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn: Optional[sqlite3.Connection] = None

    def _ensure_conn(self) -> Optional[sqlite3.Connection]:
        if self._conn is not None:
            return self._conn
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
            conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10.0)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pdf_ocr_cache (
                    path_norm TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    mode_key TEXT NOT NULL,
                    page_count INTEGER NOT NULL,
                    pdf_nature TEXT NOT NULL,
                    text_content TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (path_norm, file_size, mtime_ns, mode_key)
                )
                """
            )
            conn.commit()
            self._conn = conn
            return conn
        except Exception:
            return None

    def get(
        self,
        pdf_path: str,
        file_size: int,
        mtime_ns: int,
        mode_key: str,
    ) -> Optional[Tuple[str, int, str]]:
        """Retorna `(texto, page_count, pdf_nature)` o `None` si no existe en caché."""
        pnorm = os.path.normcase(os.path.abspath(pdf_path))
        # Un caché más completo ('full2' o 'full1') sirve también cuando se solicita 'hdr115'
        allowed = (mode_key,)
        if mode_key == "hdr115":
            allowed = ("full2", "full1", "hdr115")
        elif mode_key == "full1":
            allowed = ("full2", "full1")
        with self._lock:
            conn = self._ensure_conn()
            if conn is None:
                return None
            try:
                placeholders = ",".join("?" for _ in allowed)
                cur = conn.execute(
                    f"""
                    SELECT text_content, page_count, pdf_nature, mode_key
                    FROM pdf_ocr_cache
                    WHERE path_norm = ? AND file_size = ? AND mtime_ns = ?
                      AND mode_key IN ({placeholders})
                    """,
                    (pnorm, int(file_size), int(mtime_ns), *allowed),
                )
                rows = cur.fetchall()
                if not rows:
                    return None
                order = {"full2": 0, "full1": 1, "hdr115": 2}
                rows.sort(key=lambda r: order.get(r[3], 9))
                best = rows[0]
                return str(best[0] or ""), int(best[1] or 0), str(best[2] or "")
            except Exception:
                return None

    def put(
        self,
        pdf_path: str,
        file_size: int,
        mtime_ns: int,
        mode_key: str,
        text_content: str,
        page_count: int,
        pdf_nature: str = "",
    ) -> None:
        pnorm = os.path.normcase(os.path.abspath(pdf_path))
        with self._lock:
            conn = self._ensure_conn()
            if conn is None:
                return
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO pdf_ocr_cache
                    (path_norm, file_size, mtime_ns, mode_key, page_count, pdf_nature, text_content, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (pnorm, int(file_size), int(mtime_ns), mode_key, int(page_count), pdf_nature or "", text_content or "", time.time()),
                )
                conn.commit()
            except Exception:
                pass

    def clear(self) -> int:
        with self._lock:
            conn = self._ensure_conn()
            if conn is None:
                return 0
            try:
                cur = conn.execute("SELECT COUNT(*) FROM pdf_ocr_cache")
                cnt = int(cur.fetchone()[0])
                conn.execute("DELETE FROM pdf_ocr_cache")
                conn.commit()
                return cnt
            except Exception:
                return 0

    def count(self) -> int:
        with self._lock:
            conn = self._ensure_conn()
            if conn is None:
                return 0
            try:
                cur = conn.execute("SELECT COUNT(*) FROM pdf_ocr_cache")
                return int(cur.fetchone()[0])
            except Exception:
                return 0

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None


_GLOBAL_OCR_CACHE = _PdfOcrCache(OCR_CACHE_FILE)


def clear_ocr_cache(cache_path: str = OCR_CACHE_FILE) -> int:
    """Limpia el caché persistente de texto/OCR y devuelve cuántos registros se eliminaron."""
    if os.path.normcase(os.path.abspath(cache_path)) == os.path.normcase(os.path.abspath(OCR_CACHE_FILE)):
        return _GLOBAL_OCR_CACHE.clear()
    c = _PdfOcrCache(cache_path)
    try:
        return c.clear()
    finally:
        c.close()


def get_ocr_cache_count(cache_path: str = OCR_CACHE_FILE) -> int:
    """Devuelve cuántos PDFs están cacheados actualmente."""
    if os.path.normcase(os.path.abspath(cache_path)) == os.path.normcase(os.path.abspath(OCR_CACHE_FILE)):
        return _GLOBAL_OCR_CACHE.count()
    c = _PdfOcrCache(cache_path)
    try:
        return c.count()
    finally:
        c.close()


def make_pdf_first_page_thumb(pdf_path: str, max_px: int = 260) -> Optional[bytes]:
    """Genera bajo demanda la miniatura JPEG de la página 1 de un PDF (para vista previa diferida)."""
    try:
        with fitz.open(pdf_path) as doc:
            if len(doc) == 0:
                return None
            pg = doc[0]
            r = pg.rect
            scale = min(max_px / max(r.width, 1.0), max_px / max(r.height, 1.0), 1.5)
            scale = max(scale, 0.25)
            pix = pg.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=78)
            return buf.getvalue()
    except Exception:
        return None


def detect_best_orientation_ocr(pil_img: Image.Image) -> int:
    """
    Evalúa rotaciones 0°, 90°, 180° y 270° (horarias) con Windows OCR y devuelve
    el ángulo con mayor cantidad de palabras alfanuméricas legibles.
    """
    if not HAS_WINRT_OCR:
        return 0
    # Reducir tamaño para evaluar orientación muy rápido
    probe = pil_img.copy()
    probe.thumbnail((1100, 1100), Image.Resampling.LANCZOS)
    best_deg = 0
    best_score = -1
    for deg in (0, 90, 180, 270):
        cand = probe.rotate(-deg, expand=True, fillcolor=(255, 255, 255)) if deg else probe
        txt, words = ocr_pil_image(cand)
        # Puntuación: palabras de >= 2 letras/dígitos + longitud alfanumérica
        good_words = sum(1 for w, *_ in words if len(re.sub(r"[^A-Za-z0-9ÁÉÍÓÚÑáéíóúñ]", "", w)) >= 2)
        alnum_len = len(re.sub(r"[^A-Za-z0-9ÁÉÍÓÚÑáéíóúñ]", "", txt))
        score = good_words * 5 + alnum_len
        if score > best_score:
            best_score = score
            best_deg = deg
            # Si 0° ya tiene texto muy claro, no hace falta probar más si supera umbral alto
            if deg == 0 and good_words >= 18:
                break
    return best_deg


# ==============================================================================
# DETECCIÓN DE CÓDIGOS QR / BARRAS Y PÁGINAS EN BLANCO
# ==============================================================================
def decode_codes_from_pil(pil_img: Image.Image) -> List[Tuple[str, str]]:
    """Detecta códigos QR y códigos de barras en una página escaneada."""
    if not HAS_PYZBAR:
        return []
    found: List[Tuple[str, str]] = []
    seen = set()

    def _scan(img_obj):
        try:
            for item in pyzbar.decode(img_obj):
                val = item.data.decode("utf-8", errors="replace").strip()
                ctype = str(item.type or "CODE")
                if val and (ctype, val) not in seen:
                    seen.add((ctype, val))
                    found.append((ctype, val))
        except Exception:
            pass

    gray = pil_img.convert("L")
    _scan(gray)
    if not found:
        # Intento adicional con realce de contraste / umbral Otsu para escaneos tenues
        arr = np.asarray(gray)
        _, bw = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        _scan(bw)
    return found


def is_blank_page(
    pil_img: Image.Image,
    white_cutoff: int = 232,
    max_dark_ratio: float = 0.004,
) -> Tuple[bool, float]:
    """
    Detecta si una hoja escaneada está en blanco (ignorando el 4% de bordes exteriores
    donde suelen aparecer sombras del escáner y adaptándose a papel ligeramente grisáceo).
    Retorna `(es_blanca, porcentaje_tinta_0_a_100)`.
    """
    gray = pil_img.convert("L")
    arr = np.asarray(gray)
    h, w = arr.shape
    my = max(1, int(h * 0.04))
    mx = max(1, int(w * 0.04))
    roi = arr[my:max(my + 1, h - my), mx:max(mx + 1, w - mx)]
    # Filtro mediano ligero para ignorar motas de polvo de 1px
    if roi.shape[0] > 16 and roi.shape[1] > 16:
        roi = cv2.medianBlur(roi, 3)
    # Estimar el tono del papel (percentil 90) para tolerar escaneos con fondo gris suave
    bg_level = float(np.percentile(roi, 90))
    if bg_level < 120.0:
        # Página mayoritariamente oscura (no es hoja blanca)
        return False, 100.0
    ink_cutoff = min(float(white_cutoff), bg_level - 35.0)
    dark_ratio = float(np.mean(roi < ink_cutoff))
    return (dark_ratio <= max_dark_ratio), round(dark_ratio * 100.0, 3)


# ==============================================================================
# RENDERIZADO DE PÁGINAS Y MINIATURAS
# ==============================================================================
def render_page_spec_pil(spec: PageSpec, dpi: int = 150) -> Image.Image:
    """Renderiza un `PageSpec` (PDF o imagen) aplicando su rotación actual."""
    if spec.is_image:
        with Image.open(spec.source_path) as raw:
            im = ImageOps.exif_transpose(raw)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            im = im.copy()
    else:
        with fitz.open(spec.source_path) as doc:
            page = doc[spec.page_index]
            zoom = dpi / 72.0
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    rot = spec.rotation % 360
    if rot in (90, 180, 270):
        im = im.rotate(-rot, expand=True, fillcolor=(255, 255, 255))
    return im


def load_pages_from_pdf(
    pdf_path: str,
    detect_blanks: bool = False,
    blank_pct: float = 0.4,
    thumb_max_px: int = 160,
) -> List[PageSpec]:
    """Carga todas las páginas de un PDF como `PageSpec` con miniaturas cacheadas."""
    specs: List[PageSpec] = []
    with fitz.open(pdf_path) as doc:
        for i in range(len(doc)):
            page = doc[i]
            # Renderizado rápido a ~65 DPI para miniatura y detección de blancos
            rect = page.rect
            scale = min(thumb_max_px / max(rect.width, 1.0), thumb_max_px / max(rect.height, 1.0), 1.5)
            scale = max(scale, 0.2)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            blank, score = is_blank_page(im, max_dark_ratio=blank_pct / 100.0) if detect_blanks else (False, 0.0)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=80)
            specs.append(
                PageSpec(
                    source_path=pdf_path,
                    page_index=i,
                    is_image=False,
                    rotation=0,
                    is_blank=blank,
                    blank_score=score,
                    thumb_bytes=buf.getvalue(),
                )
            )
    return specs


def load_page_from_image(img_path: str, thumb_max_px: int = 160) -> PageSpec:
    with Image.open(img_path) as raw:
        im = ImageOps.exif_transpose(raw).convert("RGB")
        thumb = im.copy()
        thumb.thumbnail((thumb_max_px, thumb_max_px), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        thumb.save(buf, format="JPEG", quality=80)
    return PageSpec(
        source_path=img_path,
        page_index=-1,
        is_image=True,
        rotation=0,
        thumb_bytes=buf.getvalue(),
    )


# ==============================================================================
# LIMPIEZA, ENDEREZADO (DESKEW) Y MEJORA DE ESCANEOS
# ==============================================================================
def _detect_skew_angle(gray_np: np.ndarray) -> float:
    """Estima el ángulo de inclinación de un documento escaneado (-12° a +12°)."""
    h, w = gray_np.shape
    scale = min(1.0, 1000.0 / max(h, w, 1))
    small = cv2.resize(gray_np, (max(1, int(w * scale)), max(1, int(h * scale)))) if scale < 1.0 else gray_np
    # Invertir para que el texto sea blanco sobre fondo negro
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    _, thresh = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # Dilatar horizontalmente para unir letras en líneas de texto
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3))
    dilated = cv2.dilate(thresh, kernel, iterations=1)

    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    angles: List[float] = []
    weights: List[float] = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 180:
            continue
        rect = cv2.minAreaRect(cnt)
        rw, rh = rect[1]
        if max(rw, rh) < 25 or min(rw, rh) <= 0:
            continue
        if max(rw, rh) / min(rw, rh) < 2.0:
            continue
        angle = rect[2]
        if rw < rh:
            angle = angle - 90.0
        # Normalizar a rango [-45, 45]
        while angle < -45.0:
            angle += 90.0
        while angle > 45.0:
            angle -= 90.0
        if -12.0 <= angle <= 12.0:
            angles.append(angle)
            weights.append(area)

    if not angles:
        return 0.0
    # Mediana ponderada para ignorar sellos o firmas inclinadas
    order = np.argsort(angles)
    cum = np.cumsum(np.array(weights)[order])
    cutoff = cum[-1] * 0.5
    med_angle = float(np.array(angles)[order][np.searchsorted(cum, cutoff)])
    if abs(med_angle) < 0.35:
        return 0.0
    return med_angle


def _crop_black_scanner_borders(img_bgr: np.ndarray) -> np.ndarray:
    """Recorta franjas negras sólidas en los bordes producidas por la tapa del escáner."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    max_trim_y = int(h * 0.12)
    max_trim_x = int(w * 0.12)

    top = 0
    while top < max_trim_y and float(np.mean(gray[top, :])) < 55.0:
        top += 1
    bottom = h
    while (h - bottom) < max_trim_y and bottom > top + 20 and float(np.mean(gray[bottom - 1, :])) < 55.0:
        bottom -= 1
    left = 0
    while left < max_trim_x and float(np.mean(gray[:, left])) < 55.0:
        left += 1
    right = w
    while (w - right) < max_trim_x and right > left + 20 and float(np.mean(gray[:, right - 1])) < 55.0:
        right -= 1

    if top > 0 or left > 0 or bottom < h or right < w:
        return img_bgr[top:bottom, left:right]
    return img_bgr


def _whiten_background_bgr(img_bgr: np.ndarray) -> np.ndarray:
    """Elimina fondos grises/sombras de papel manteniendo el texto y sellos nítidos."""
    # Dividir cada canal por su estimación de fondo suavizada (iluminación plana)
    planes = cv2.split(img_bgr)
    out_planes = []
    for p in planes:
        dilated = cv2.dilate(p, np.ones((7, 7), np.uint8))
        bg = cv2.medianBlur(dilated, 21)
        norm = cv2.divide(p, bg, scale=255)
        out_planes.append(norm)
    return cv2.merge(out_planes)


def compute_orientation_delta(pil_img: Image.Image, orientation_mode: str) -> int:
    """
    Calcula cuántos grados horarios (0, 90, 180, 270) rotar una página según
    `orientation_mode`: keep, auto_ocr, rot_90, rot_180, rot_270, force_portrait, force_landscape.
    """
    m = (orientation_mode or "keep").lower().strip()
    if m == "rot_90":
        return 90
    if m == "rot_180":
        return 180
    if m == "rot_270":
        return 270
    if m == "force_portrait":
        return 90 if pil_img.width > pil_img.height else 0
    if m == "force_landscape":
        return 90 if pil_img.height > pil_img.width else 0
    if m == "auto_ocr":
        return detect_best_orientation_ocr(pil_img)
    return 0


def clean_scanned_pil(pil_img: Image.Image, opts: CleanOptions) -> Image.Image:
    """Aplica orientación + tubería completa de limpieza y mejora sobre una imagen PIL escaneada."""
    rgb = pil_img.convert("RGB") if pil_img.mode != "RGB" else pil_img
    rot_deg = compute_orientation_delta(rgb, opts.orientation_mode)
    if rot_deg in (90, 180, 270):
        rgb = rgb.rotate(-rot_deg, expand=True, fillcolor=(255, 255, 255))
    img_bgr = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)

    if opts.crop_black_borders:
        img_bgr = _crop_black_scanner_borders(img_bgr)

    if opts.deskew:
        gray_for_angle = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        angle = _detect_skew_angle(gray_for_angle)
        if abs(angle) >= 0.35:
            h, w = img_bgr.shape[:2]
            M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
            img_bgr = cv2.warpAffine(
                img_bgr, M, (w, h),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=(255, 255, 255),
            )

    if opts.whiten_background:
        img_bgr = _whiten_background_bgr(img_bgr)

    mode = (opts.color_mode or "color").lower().strip()
    if mode == "grayscale":
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        out = Image.fromarray(gray, mode="L")
    elif mode == "bw_adaptive":
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        bw = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
        )
        out = Image.fromarray(bw, mode="L")
    elif mode == "bw_otsu":
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        out = Image.fromarray(bw, mode="L")
    else:
        out = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB), mode="RGB")

    if mode in ("color", "grayscale"):
        if abs(opts.contrast - 1.0) > 0.02:
            out = ImageEnhance.Contrast(out).enhance(opts.contrast)
        if abs(opts.sharpness - 1.0) > 0.02:
            out = ImageEnhance.Sharpness(out).enhance(opts.sharpness)

    return out


# ==============================================================================
# CONSTRUCCIÓN DE PDF (SIN PÉRDIDA, LIMPIEZA, COMPRESIÓN Y CAPA OCR BUSCABLE)
# ==============================================================================
def _insert_invisible_ocr_layer(
    page: fitz.Page,
    words: Sequence[Tuple[str, float, float, float, float]],
    img_w_px: int,
    img_h_px: int,
    dest_rect: Optional[fitz.Rect] = None,
) -> None:
    """Incrusta palabras OCR invisibles (`render_mode=3`) alineadas con el escaneo."""
    if not words or img_w_px <= 0 or img_h_px <= 0:
        return
    rect = dest_rect if dest_rect is not None else page.rect
    sx = rect.width / float(img_w_px)
    sy = rect.height / float(img_h_px)

    for word_text, wx, wy, ww, wh in words:
        if not word_text.strip():
            continue
        x_pt = rect.x0 + wx * sx
        y_bottom_pt = rect.y0 + (wy + wh * 0.88) * sy
        fontsize = max(4.0, min(48.0, wh * sy * 0.92))
        try:
            page.insert_text(
                fitz.Point(x_pt, y_bottom_pt),
                word_text + " ",
                fontsize=fontsize,
                fontname="helv",
                render_mode=3,  # Invisible pero seleccionable y buscable con Ctrl+F
            )
        except Exception:
            pass


def _add_pil_page_to_pdf(
    out_doc: fitz.Document,
    pil_img: Image.Image,
    dpi: int = 180,
    jpeg_quality: int = 78,
    normalize_a4: bool = False,
    ocr_words: Optional[List[Tuple[str, float, float, float, float]]] = None,
) -> None:
    """Agrega una imagen PIL como página de un PDF PyMuPDF con compresión inteligente."""
    w_px, h_px = pil_img.size
    if normalize_a4:
        # A4 vertical u horizontal según orientación de la imagen
        if w_px > h_px:
            page_w_pt, page_h_pt = 841.89, 595.28
        else:
            page_w_pt, page_h_pt = 595.28, 841.89
        # Ajustar manteniendo proporción y centrado
        scale = min(page_w_pt / max(w_px, 1), page_h_pt / max(h_px, 1))
        dw, dh = w_px * scale, h_px * scale
        ox = (page_w_pt - dw) / 2.0
        oy = (page_h_pt - dh) / 2.0
        img_rect = fitz.Rect(ox, oy, ox + dw, oy + dh)
    else:
        page_w_pt = max(72.0, (w_px / float(max(dpi, 72))) * 72.0)
        page_h_pt = max(72.0, (h_px / float(max(dpi, 72))) * 72.0)
        img_rect = fitz.Rect(0, 0, page_w_pt, page_h_pt)

    page = out_doc.new_page(width=page_w_pt, height=page_h_pt)

    buf = io.BytesIO()
    if pil_img.mode == "1":
        pil_img.save(buf, format="PNG", optimize=True)
    elif pil_img.mode == "L":
        # Si es binaria real (solo 0 y 255), guardar en PNG 1-bit ocupa mucho menos que JPEG
        arr = np.asarray(pil_img)
        if np.all((arr == 0) | (arr == 255)):
            pil_img.convert("1").save(buf, format="PNG", optimize=True)
        else:
            pil_img.save(buf, format="JPEG", quality=max(35, min(95, jpeg_quality)), optimize=True)
    else:
        pil_img.convert("RGB").save(buf, format="JPEG", quality=max(35, min(95, jpeg_quality)), optimize=True)

    page.insert_image(img_rect, stream=buf.getvalue())
    if ocr_words:
        _insert_invisible_ocr_layer(page, ocr_words, w_px, h_px, dest_rect=img_rect)


def build_pdf_from_page_specs(
    page_specs: Sequence[PageSpec],
    output_path: str,
    clean_opts: Optional[CleanOptions] = None,
    make_searchable: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[int, int]:
    """
    Construye un PDF desde una lista de `PageSpec`.
    - Si `clean_opts is None` y `not make_searchable` y las páginas son PDF,
      copia páginas vectoriales/nativas SIN PÉRDIDA (instantáneo).
    - Si se pide limpieza, compresión o OCR buscable, procesa cada página.
    Retorna `(paginas_escritas, paginas_omitidas_por_blanco)`.
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    out_doc = fitz.open()
    open_docs: Dict[str, fitz.Document] = {}
    written = 0
    skipped_blank = 0
    total = len(page_specs)

    try:
        for idx, spec in enumerate(page_specs):
            if cancel_event and cancel_event.is_set():
                break
            if progress_cb:
                progress_cb(idx + 1, total, f"Procesando página {idx + 1}/{total}...")

            needs_raster = (
                spec.is_image
                or clean_opts is not None
                or make_searchable
            )

            if not needs_raster:
                src_doc = open_docs.get(spec.source_path)
                if src_doc is None:
                    src_doc = fitz.open(spec.source_path)
                    open_docs[spec.source_path] = src_doc
                out_doc.insert_pdf(src_doc, from_page=spec.page_index, to_page=spec.page_index)
                if spec.rotation % 360:
                    new_page = out_doc[-1]
                    new_page.set_rotation((new_page.rotation + spec.rotation) % 360)
                written += 1
            else:
                dpi = clean_opts.dpi if clean_opts else 180
                im = render_page_spec_pil(spec, dpi=dpi)

                if clean_opts and clean_opts.remove_blank_pages:
                    is_blk, _ = is_blank_page(im, max_dark_ratio=clean_opts.blank_threshold_pct / 100.0)
                    if is_blk:
                        skipped_blank += 1
                        continue

                if clean_opts is not None:
                    im = clean_scanned_pil(im, clean_opts)

                ocr_words = None
                if make_searchable or (clean_opts and clean_opts.make_searchable):
                    _txt, ocr_words = ocr_pil_image(im)

                _add_pil_page_to_pdf(
                    out_doc,
                    im,
                    dpi=dpi,
                    jpeg_quality=clean_opts.jpeg_quality if clean_opts else 85,
                    normalize_a4=bool(clean_opts and clean_opts.normalize_a4),
                    ocr_words=ocr_words,
                )
                written += 1

        if written > 0:
            out_doc.save(output_path, garbage=4, deflate=True, clean=True)
    finally:
        out_doc.close()
        for d in open_docs.values():
            try:
                d.close()
            except Exception:
                pass

    return written, skipped_blank


def orient_pdf_lossless(
    pdf_path: str,
    output_path: str,
    orientation_mode: str = "auto_ocr",
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[int, int]:
    """
    Corrige la orientación de cada página de un PDF SIN PÉRDIDA (solo actualiza el
    metadato `/Rotate` de cada página sin recomprimir imágenes ni degradar calidad).
    Soporta sobrescritura segura en el mismo archivo (`output_path == pdf_path`).
    Retorna `(total_paginas, paginas_rotadas)`.
    """
    src_abs = os.path.abspath(pdf_path)
    dst_abs = os.path.abspath(output_path)
    os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
    same_file = os.path.normcase(src_abs) == os.path.normcase(dst_abs)
    write_target = f"{dst_abs}.tmp_orient_{os.getpid()}.pdf" if same_file else dst_abs

    rotated_count = 0
    total_pages = 0
    mode = (orientation_mode or "keep").lower().strip()

    with fitz.open(src_abs) as doc:
        total_pages = len(doc)
        for i in range(total_pages):
            if cancel_event and cancel_event.is_set():
                break
            if progress_cb:
                progress_cb(i + 1, total_pages, f"Orientando página {i + 1}/{total_pages}...")
            page = doc[i]
            delta = 0
            if mode == "rot_90":
                delta = 90
            elif mode == "rot_180":
                delta = 180
            elif mode == "rot_270":
                delta = 270
            elif mode == "force_portrait":
                if page.rect.width > page.rect.height:
                    delta = 90
            elif mode == "force_landscape":
                if page.rect.height > page.rect.width:
                    delta = 90
            elif mode == "auto_ocr":
                zoom = 125.0 / 72.0
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                delta = detect_best_orientation_ocr(im)

            if delta in (90, 180, 270):
                page.set_rotation((page.rotation + delta) % 360)
                rotated_count += 1

        if not (cancel_event and cancel_event.is_set()):
            doc.save(write_target, garbage=3, deflate=True)

    if same_file and os.path.isfile(write_target):
        os.replace(write_target, dst_abs)

    return total_pages, rotated_count


def clean_and_compress_single_pdf(
    pdf_path: str,
    output_path: str,
    opts: CleanOptions,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[int, int]:
    """Limpia, orienta, endereza, comprime y opcionalmente aplica OCR a un PDF completo."""
    src_abs = os.path.abspath(pdf_path)
    dst_abs = os.path.abspath(output_path)
    same_file = os.path.normcase(src_abs) == os.path.normcase(dst_abs)
    write_target = f"{dst_abs}.tmp_clean_{os.getpid()}.pdf" if same_file else dst_abs

    with fitz.open(src_abs) as doc:
        specs = [PageSpec(source_path=src_abs, page_index=i) for i in range(len(doc))]
    res = build_pdf_from_page_specs(
        specs,
        output_path=write_target,
        clean_opts=opts,
        make_searchable=opts.make_searchable,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )
    if same_file and os.path.isfile(write_target):
        os.replace(write_target, dst_abs)
    return res


def make_pdf_searchable(
    pdf_path: str,
    output_path: str,
    dpi: int = 180,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[int, int]:
    """
    Crea una copia buscable de un PDF escaneado conservando las páginas originales
    e incrustando encima la capa de texto OCR invisible (Windows OCR).
    Retorna `(paginas_procesadas, palabras_totales)`.
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    total_words = 0
    done = 0
    with fitz.open(pdf_path) as doc:
        total = len(doc)
        for i in range(total):
            if cancel_event and cancel_event.is_set():
                break
            if progress_cb:
                progress_cb(i + 1, total, f"OCR página {i + 1}/{total}...")
            page = doc[i]
            zoom = dpi / 72.0
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            _txt, words = ocr_pil_image(im)
            if words:
                _insert_invisible_ocr_layer(page, words, pix.width, pix.height)
                total_words += len(words)
            done += 1
        doc.save(output_path, garbage=3, deflate=True)
    return done, total_words


# ==============================================================================
# DIVISIÓN INTELIGENTE (CORTES, RANGOS, CADA N, QR/BARRAS, OCR REGEX, BLANCOS)
# ==============================================================================
def split_page_specs_by_groups(
    groups: Sequence[Tuple[str, Sequence[PageSpec]]],
    output_dir: str,
    clean_opts: Optional[CleanOptions] = None,
    make_searchable: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> List[str]:
    """Guarda cada grupo `(nombre_archivo_sin_ext, lista_specs)` como un PDF individual."""
    os.makedirs(output_dir, exist_ok=True)
    created: List[str] = []
    reserved = set()
    total = len(groups)
    for idx, (name_stem, specs) in enumerate(groups):
        if cancel_event and cancel_event.is_set():
            break
        if not specs:
            continue
        safe_stem = sanitize_path_segment(name_stem, fallback=f"Documento_{idx + 1:03d}")
        dest = unique_dest_path(os.path.join(output_dir, f"{safe_stem}.pdf"), reserved)
        if progress_cb:
            progress_cb(idx + 1, total, f"Guardando {os.path.basename(dest)} ({len(specs)} págs)...")
        written, _ = build_pdf_from_page_specs(
            specs,
            output_path=dest,
            clean_opts=clean_opts,
            make_searchable=make_searchable,
            cancel_event=cancel_event,
        )
        if written > 0:
            created.append(dest)
    return created


@dataclass
class SmartSplitGroup:
    """Documento resultante propuesto en una división inteligente (Antes -> Después)."""
    index: int
    label: str
    target_filename: str
    page_indices: List[int]
    page_range_str: str
    cut_reason: str
    first_page_thumb: Optional[bytes] = None


@dataclass
class SmartSplitPlan:
    """Plan previsualizable de división inteligente sin haber escrito archivos aún."""
    source_pdf: str
    source_size_bytes: int
    total_source_pages: int
    mode: str
    discarded_blank_pages: List[int]
    groups: List[SmartSplitGroup]


def _make_thumb_jpeg(im: Image.Image, max_px: int = 320) -> bytes:
    copy_im = im.convert("RGB")
    copy_im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    copy_im.save(buf, format="JPEG", quality=82)
    return buf.getvalue()


def _format_page_range(indices_0based: Sequence[int]) -> str:
    if not indices_0based:
        return "-"
    p1 = indices_0based[0] + 1
    p2 = indices_0based[-1] + 1
    return f"Pág. {p1}" if p1 == p2 else f"Págs. {p1}–{p2}"


# ==============================================================================
# EXTRACCIÓN INTELIGENTE DE TÍTULO DE DOCUMENTO (ZONAL ROI + LAYOUT + OCR)
# ==============================================================================
TITLE_ZONE_PRESETS: List[Tuple[str, str, Optional[Tuple[float, float, float, float]]]] = [
    ("auto_top", "Automático (Mitad superior 0%–62%)", (0.0, 0.0, 1.0, 0.62)),
    ("band_top_25", "Banda Superior (0%–25%)", (0.0, 0.0, 1.0, 0.25)),
    ("header_mid", "Encabezado Medio (12%–38%)", (0.0, 0.12, 1.0, 0.38)),
    ("top_half", "Mitad Superior (0%–50%)", (0.0, 0.0, 1.0, 0.50)),
    ("full_page", "Página Completa (0%–100%)", (0.0, 0.0, 1.0, 1.0)),
    ("custom", "📐 Zona Personalizada (dibujada en visor)", None),
]

TITLE_ZONES_PROFILES_FILE = str(Path(__file__).resolve().parent / ".pdf_title_zones.json")


@dataclass
class TitleAnalysisConfig:
    """Configuración personalizable para lectura zonal (ROI) y reglas de títulos."""
    zone_preset: str = "auto_top"                           # ver TITLE_ZONE_PRESETS
    title_roi: Optional[Tuple[float, float, float, float]] = None  # (x0, y0, x1, y1) en 0..1
    bien_roi: Optional[Tuple[float, float, float, float]] = None   # ROI opcional para {BIEN}
    zone_read_mode: str = "smart"                           # "smart" | "literal"
    ignore_phrases: List[str] = field(default_factory=list) # Membretes/frases propias a ignorar
    extra_title_keywords: List[str] = field(default_factory=list)  # Palabras clave de título propias

    def effective_title_roi(self) -> Tuple[float, float, float, float]:
        if self.zone_preset == "custom" and self.title_roi and len(self.title_roi) == 4:
            return _normalize_roi(self.title_roi)
        for key, _lbl, roi in TITLE_ZONE_PRESETS:
            if key == self.zone_preset and roi is not None:
                return roi
        if self.title_roi and len(self.title_roi) == 4:
            return _normalize_roi(self.title_roi)
        return (0.0, 0.0, 1.0, 0.62)

    def to_dict(self) -> Dict:
        return {
            "zone_preset": self.zone_preset,
            "title_roi": list(self.title_roi) if self.title_roi else None,
            "bien_roi": list(self.bien_roi) if self.bien_roi else None,
            "zone_read_mode": self.zone_read_mode,
            "ignore_phrases": list(self.ignore_phrases),
            "extra_title_keywords": list(self.extra_title_keywords),
        }

    @staticmethod
    def from_dict(d: Dict) -> "TitleAnalysisConfig":
        tr = d.get("title_roi")
        br = d.get("bien_roi")
        return TitleAnalysisConfig(
            zone_preset=str(d.get("zone_preset", "auto_top")),
            title_roi=tuple(float(v) for v in tr) if isinstance(tr, (list, tuple)) and len(tr) == 4 else None,
            bien_roi=tuple(float(v) for v in br) if isinstance(br, (list, tuple)) and len(br) == 4 else None,
            zone_read_mode=str(d.get("zone_read_mode", "smart")),
            ignore_phrases=[str(x).strip() for x in (d.get("ignore_phrases") or []) if str(x).strip()],
            extra_title_keywords=[str(x).strip() for x in (d.get("extra_title_keywords") or []) if str(x).strip()],
        )


def _normalize_roi(roi: Sequence[float]) -> Tuple[float, float, float, float]:
    x0, y0, x1, y1 = [max(0.0, min(1.0, float(v))) for v in roi[:4]]
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    if x1 - x0 < 0.01:
        x1 = min(1.0, x0 + 0.05)
    if y1 - y0 < 0.01:
        y1 = min(1.0, y0 + 0.05)
    return (round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4))


def load_title_zone_profiles(path: str = TITLE_ZONES_PROFILES_FILE) -> Dict[str, TitleAnalysisConfig]:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            return {}
        return {str(k): TitleAnalysisConfig.from_dict(v) for k, v in raw.items() if isinstance(v, dict)}
    except Exception:
        return {}


def save_title_zone_profiles(profiles: Dict[str, TitleAnalysisConfig], path: str = TITLE_ZONES_PROFILES_FILE) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    payload = {k: v.to_dict() for k, v in profiles.items()}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)


_BOILERPLATE_LINE_PATTERNS = [
    re.compile(r'^\s*["“”\'‘’]?\s*A[ÑN]O\s+DE', re.IGNORECASE),
    re.compile(r'^\s*["“”\'‘’]?\s*DECENIO\s+DE', re.IGNORECASE),
    re.compile(r'^\s*REP[ÚU]BLICA\s+DEL\s+PER[ÚU]\s*$', re.IGNORECASE),
    re.compile(r'^\s*PER[ÚU]\s*$', re.IGNORECASE),
    re.compile(r'^\s*(?:GOBIERNO\s+REGIONAL|MUNICIPALIDAD\s+(?:PROVINCIAL|DISTRITAL)|MINISTERIO\s+DE|PODER\s+JUDICIAL|CONGRESO\s+DE\s+LA\s+REP[ÚU]BLICA|PRESIDENCIA\s+DEL\s+CONSEJO)', re.IGNORECASE),
    re.compile(r'^\s*(?:GERENCIA|SUB\s*GERENCIA|DIRECCI[ÓO]N|OFICINA|UNIDAD|JEFATURA|SECRETAR[ÍI]A|AREA|[ÁA]REA|DIVISI[ÓO]N)\s+(?:GENERAL|REGIONAL|MUNICIPAL|EJECUTIVA|DE)\b', re.IGNORECASE),
    re.compile(r'^\s*(?:R\.?U\.?C\.?|TEL[ÉE]FONO|TELF\.?|CEL\.?|E-?MAIL|CORREO|WEB|WWW\.|HTTP|JR\.|AV\.|CALLE|PSJE\.|PASAJE|PLAZA)\b', re.IGNORECASE),
    re.compile(r'^\s*(?:P[ÁA]G(?:INA)?\.?\s*\d+(?:\s*(?:DE|/)\s*\d+)?)\s*$', re.IGNORECASE),
    re.compile(r'^\s*[\d\s\-/\.\,:;]+$'),
]

_STRONG_TITLE_REGEX = re.compile(
    r'\b('
    r'ACTA\s+DE\b|ACTA\s+N[°ºO\.\-]|'
    r'INFORME(?:\s+T[ÉE]CNICO|\s+LEGAL|\s+FINAL|\s+N[°ºO\.\-]|\s+M[ÚU]LTIPLE)?\b|'
    r'OFICIO(?:\s+M[ÚU]LTIPLE|\s+CIRCULAR|\s+N[°ºO\.\-])?\b|'
    r'MEMOR[ÁA]ND(?:O|UM)(?:\s+M[ÚU]LTIPLE)?\b|'
    r'RESOLUCI[ÓO]N(?:\s+(?:GERENCIAL|DIRECTORAL|DE\s+ALCALD[ÍI]A|EJECUTIVA|MINISTERIAL|ADMINISTRATIVA|JEFATURAL|N[°ºO\.\-]))?\b|'
    r'CARTA(?:\s+NOTARIAL|\s+M[ÚU]LTIPLE|\s+CIRCULAR|\s+N[°ºO\.\-])?\b|'
    r'FICHA\s+(?:DE\s+|T[ÉE]CNICA\b)|'
    r'CARGO\s+(?:DE\s+|PERSONAL\b)|'
    r'ORDEN\s+DE\s+(?:COMPRA|SERVICIO)\b|'
    r'GU[ÍI]A\s+DE\s+(?:REMISI[ÓO]N|INTERNAMIENTO)\b|'
    r'FACTURA(?:\s+ELECTR[ÓO]NICA)?\b|'
    r'BOLETA\s+DE\s+VENTA\b|'
    r'PECOSA\b|NOTA\s+DE\s+ENTRADA\b|N\.?E\.?A\.?\s*N[°º]|'
    r'COMPROBANTE\s+DE\s+PAGO\b|'
    r'CONTRATO(?:\s+DE|\s+N[°ºO\.\-])?\b|ADENDA\b|'
    r'CONSTANCIA\s+DE\b|CERTIFICADO\s+DE\b|'
    r'DECLARACI[ÓO]N\s+JURADA\b|'
    r'INVENTARIO\s+(?:F[ÍI]SICO|GENERAL|PATRIMONIAL)\b|'
    r'SOLICITUD\s+DE\b|REQUERIMIENTO\b|CONVENIO\b|PLANILLA\b|'
    r'EXPEDIENTE\b|HOJA\s+DE\s+TR[ÁA]MITE\b|PROVE[ÍI]DO\b|'
    r'COTIZACI[ÓO]N\b|PROFORMA\b|PRESUPUESTO\b|'
    r'TARJETA\s+DE\s+(?:PROPIEDAD|IDENTIFICACI[ÓO]N)\b|P[ÓO]LIZA\b|SOAT\b|'
    r'ANEXO\s+N?[°º\d]|BASES\s+|DIRECTIVA\b|REGLAMENTO\b|MANUAL\s+DE\b|PLAN\s+DE\b'
    r')',
    re.IGNORECASE,
)

_DOC_NUM_IN_TITLE_RE = re.compile(r'(?:N[°º\.]|NO\.?|#)\s*[0-9]{1,6}(?:[\-/][A-Z0-9]{1,10}){0,4}', re.IGNORECASE)
_BODY_STARTER_RE = re.compile(r'^\s*(?:SE[ÑN]OR(?:A|ES)?|A\s*:|DE\s*:|PARA\s*:|ASUNTO\s*:|REFERENCIA\s*:|REF\.?\s*:|FECHA\s*:|LUGAR\s*:|MEDIANTE\s+LA\s+PRESENTE|POR\s+MEDIO\s+DE|TENGO\s+EL\s+AGRADO|ES\s+GRATO|VISTO|CONSIDERANDO)\b', re.IGNORECASE)
_CONTINUATION_END_RE = re.compile(r'(?:\b(?:DE|DEL|DE\s+LA|DE\s+LOS|DE\s+LAS|Y|E|EN|PARA|POR|CON|AL|A\s+LA|N[°º]|NO\.?)|[-–—:])$', re.IGNORECASE)


def _is_boilerplate_line(line: str, ignore_phrases: Optional[Sequence[str]] = None, extra_keywords: Optional[Sequence[str]] = None) -> bool:
    s = re.sub(r"\s+", " ", (line or "")).strip()
    if len(s) < 3:
        return True
    s_low = s.lower()
    if ignore_phrases:
        for phr in ignore_phrases:
            p = phr.strip().lower()
            if p and p in s_low:
                return True
    if extra_keywords:
        for kw in extra_keywords:
            k = kw.strip().lower()
            if k and k in s_low:
                return False
    # Si la línea ya contiene un título documental fuerte (ej. "RESOLUCIÓN GERENCIAL N° 015"), no es membrete
    if _STRONG_TITLE_REGEX.search(s):
        return False
    for pat in _BOILERPLATE_LINE_PATTERNS:
        if pat.search(s):
            return True
    return False


def _clean_title_text(raw: str, max_len: int = 72) -> str:
    s = re.sub(r"\s+", " ", (raw or "")).strip()
    s = s.strip(' "\'“”‘’|-_=•*.:;')
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" ._-")
    if len(s) > max_len:
        cut = s[:max_len]
        if " " in cut and len(cut) > 20:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.rstrip(" ._-")
    return s


def _group_ocr_words_into_lines(
    ocr_words: Sequence[Tuple[str, float, float, float, float]],
    page_w: float,
    page_h: float,
) -> List[Dict]:
    """Agrupa palabras OCR `(text, x, y, w, h)` en líneas ordenadas de arriba hacia abajo con métricas geométricas."""
    if not ocr_words:
        return []
    sorted_w = sorted(ocr_words, key=lambda t: (t[2], t[1]))
    grouped: List[List[Tuple[str, float, float, float, float]]] = []
    for wd in sorted_w:
        _t, wx, wy, ww, wh = wd
        placed = False
        for grp in reversed(grouped[-6:]):
            gy_mid = sum(g[2] + g[4] * 0.5 for g in grp) / len(grp)
            gh_avg = sum(g[4] for g in grp) / len(grp)
            if abs((wy + wh * 0.5) - gy_mid) <= max(6.0, gh_avg * 0.65):
                grp.append(wd)
                placed = True
                break
        if not placed:
            grouped.append([wd])

    lines_info: List[Dict] = []
    for grp in grouped:
        grp.sort(key=lambda t: t[1])
        txt = " ".join(g[0].strip() for g in grp if g[0].strip()).strip()
        if not txt:
            continue
        x0 = min(g[1] for g in grp)
        x1 = max(g[1] + g[3] for g in grp)
        y0 = min(g[2] for g in grp)
        h_avg = sum(g[4] for g in grp) / len(grp)
        center_ratio = ((x0 + x1) * 0.5) / max(page_w, 1.0)
        y_ratio = y0 / max(page_h, 1.0)
        lines_info.append({
            "text": txt,
            "y": y0,
            "y_ratio": y_ratio,
            "height": h_avg,
            "bold": False,
            "centered": abs(center_ratio - 0.5) <= 0.16 and (x1 - x0) < page_w * 0.85,
        })
    lines_info.sort(key=lambda d: d["y"])
    return lines_info


def _extract_native_page_lines(page: fitz.Page, clip: Optional[fitz.Rect] = None) -> List[Dict]:
    """Extrae líneas con tamaño real de fuente, negrita y centrado desde una página (o recorte ROI) PDF digital."""
    lines_info: List[Dict] = []
    ref_rect = clip if clip is not None else page.rect
    rx0, ry0 = float(ref_rect.x0), float(ref_rect.y0)
    pw = max(float(ref_rect.width), 1.0)
    ph = max(float(ref_rect.height), 1.0)
    try:
        d = page.get_text("dict", clip=clip) if clip is not None else page.get_text("dict")
    except Exception:
        return []
    for blk in d.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            spans = ln.get("spans", [])
            if not spans:
                continue
            txt = "".join(sp.get("text", "") for sp in spans).strip()
            txt = re.sub(r"\s+", " ", txt)
            if not txt:
                continue
            bbox = ln.get("bbox", (rx0, ry0, rx0 + pw, ry0 + 12))
            x0, y0, x1, y1 = bbox
            sizes = [float(sp.get("size", 10.0)) for sp in spans if sp.get("text", "").strip()]
            max_sz = max(sizes) if sizes else 10.0
            is_bold = any(
                ("bold" in str(sp.get("font", "")).lower()) or (int(sp.get("flags", 0)) & 16)
                for sp in spans if sp.get("text", "").strip()
            )
            center_ratio = (((x0 + x1) * 0.5) - rx0) / pw
            lines_info.append({
                "text": txt,
                "y": float(y0 - ry0),
                "y_ratio": max(0.0, min(1.0, float(y0 - ry0) / ph)),
                "height": max_sz,
                "bold": is_bold,
                "centered": abs(center_ratio - 0.5) <= 0.16 and (x1 - x0) < pw * 0.85,
            })
    lines_info.sort(key=lambda d: d["y"])
    return lines_info


def extract_smart_document_title(
    text: str,
    ocr_words: Optional[Sequence[Tuple[str, float, float, float, float]]] = None,
    page_w: float = 0.0,
    page_h: float = 0.0,
    native_page: Optional[fitz.Page] = None,
    native_clip: Optional[fitz.Rect] = None,
    config: Optional[TitleAnalysisConfig] = None,
    literal_override: bool = False,
) -> Tuple[str, int, str]:
    """
    Lee inteligentemente el título real de un documento (digital o escaneado),
    ignorando membretes institucionales y frases personalizadas, ponderando
    tipografía/centrado/posición y uniendo títulos de 2 líneas.
    Si `literal_override=True` o `config.zone_read_mode == 'literal'` sobre una zona
    personalizada, devuelve el texto limpio de toda la zona (filtrando `ignore_phrases`).
    Retorna `(titulo_limpio, confianza_0_100, motivo)`.
    """
    ignore_phrases = config.ignore_phrases if config else []
    extra_kw = config.extra_title_keywords if config else []
    is_literal = bool(literal_override or (config and config.zone_read_mode == "literal"))

    lines_meta: List[Dict] = []
    if native_page is not None:
        lines_meta = _extract_native_page_lines(native_page, clip=native_clip)
    if not lines_meta and ocr_words and page_w > 0 and page_h > 0:
        lines_meta = _group_ocr_words_into_lines(ocr_words, page_w, page_h)
    if not lines_meta:
        raw_lines = [re.sub(r"\s+", " ", ln).strip() for ln in (text or "").splitlines() if ln.strip()]
        n_tot = max(1, len(raw_lines))
        for idx, ln in enumerate(raw_lines[:24]):
            lines_meta.append({
                "text": ln,
                "y": float(idx * 14),
                "y_ratio": idx / float(max(n_tot, 18)),
                "height": 11.0,
                "bold": False,
                "centered": False,
            })

    if not lines_meta:
        return "", 0, "Sin texto legible"

    if is_literal:
        kept: List[str] = []
        for info in lines_meta:
            s = info["text"].strip()
            if not s:
                continue
            s_low = s.lower()
            if ignore_phrases and any(p.strip().lower() in s_low for p in ignore_phrases if p.strip()):
                continue
            kept.append(s)
        joined = _clean_title_text(" ".join(kept), max_len=78)
        if joined:
            return joined, 92, "Lectura literal de zona ROI"
        return "", 0, "Zona vacía tras filtrar ignorados"

    heights = sorted(d["height"] for d in lines_meta if d["height"] > 0)
    median_h = heights[len(heights) // 2] if heights else 11.0

    # Evaluar las líneas candidatas dentro del área analizada
    candidates: List[Tuple[int, int, str, str]] = []  # (score, line_idx, text, reason)
    restrict_y = (native_clip is None and (config is None or config.zone_preset == "full_page"))
    for idx, info in enumerate(lines_meta[:20]):
        if restrict_y and info["y_ratio"] > 0.62 and idx >= 8:
            break
        s = info["text"]
        if len(s) < 3 or len(s) > 130:
            continue
        if _BODY_STARTER_RE.match(s) and not any(k.strip().lower() in s.lower() for k in extra_kw if k.strip()):
            continue
        if _is_boilerplate_line(s, ignore_phrases=ignore_phrases, extra_keywords=extra_kw):
            continue

        score = 12
        reasons: List[str] = []
        if extra_kw and any(k.strip().lower() in s.lower() for k in extra_kw if k.strip()):
            score += 58
            reasons.append("Palabra clave propia")
        elif _STRONG_TITLE_REGEX.search(s):
            score += 52
            reasons.append("Encabezado documental")
        if _DOC_NUM_IN_TITLE_RE.search(s):
            score += 18
            reasons.append("N° doc")
        if info["height"] >= median_h * 1.18:
            score += 16
            reasons.append("Fuente grande")
        if info["bold"]:
            score += 10
            reasons.append("Negrita")
        if info["centered"]:
            score += 10
            reasons.append("Centrado")
        alpha_chars = [ch for ch in s if ch.isalpha()]
        if alpha_chars and (sum(1 for ch in alpha_chars if ch.isupper()) / len(alpha_chars)) >= 0.78:
            score += 8
        if info["y_ratio"] <= 0.42:
            score += 8
        if len(s) > 85:
            score -= 10
        if len(alpha_chars) < 3:
            score -= 20

        candidates.append((score, idx, s, " + ".join(reasons) or "Línea destacada"))

    if not candidates:
        m_as = re.search(r"\bASUNTO\s*[:\-]\s*([^\n\r]{5,80})", text or "", re.IGNORECASE)
        if m_as:
            t_as = _clean_title_text(m_as.group(1), max_len=72)
            if t_as:
                return t_as, 52, "Extraído de ASUNTO"
        return "", 0, "Sin título reconocible"

    candidates.sort(key=lambda x: (x[0], -x[1]), reverse=True)
    best_score, best_idx, best_txt, best_reason = candidates[0]

    # Unir segunda línea si el título está partido en 2 renglones consecutivos
    full_title = best_txt
    if best_idx + 1 < len(lines_meta):
        nxt = lines_meta[best_idx + 1]
        nxt_s = nxt["text"]
        dy = nxt["y"] - lines_meta[best_idx]["y"]
        line_h = max(lines_meta[best_idx]["height"], 8.0)
        ends_open = bool(_CONTINUATION_END_RE.search(best_txt))
        same_style = (
            abs(nxt["height"] - lines_meta[best_idx]["height"]) <= line_h * 0.25
            and (nxt["centered"] or lines_meta[best_idx]["centered"] or nxt["bold"] == lines_meta[best_idx]["bold"])
        )
        nxt_alphas = [ch for ch in nxt_s if ch.isalpha()]
        nxt_upper = bool(nxt_alphas and (sum(1 for ch in nxt_alphas if ch.isupper()) / len(nxt_alphas)) >= 0.75)
        if (
            4 <= len(nxt_s) <= 58
            and dy <= line_h * 2.4
            and not _BODY_STARTER_RE.match(nxt_s)
            and not _is_boilerplate_line(nxt_s, ignore_phrases=ignore_phrases, extra_keywords=extra_kw)
            and (ends_open or (same_style and nxt_upper and len(best_txt) <= 45))
        ):
            full_title = f"{best_txt} {nxt_s}"

    cleaned = _clean_title_text(full_title, max_len=76)
    conf = max(0, min(99, int(best_score)))
    return cleaned, conf, best_reason


def extract_text_from_pdf_roi(
    pdf_path: str,
    page_index: int = 0,
    roi: Tuple[float, float, float, float] = (0.0, 0.0, 1.0, 0.62),
    use_ocr: bool = True,
    dpi: int = 185,
    config: Optional[TitleAnalysisConfig] = None,
    literal_override: bool = False,
) -> Tuple[str, int, str]:
    """
    Extrae texto o título exclusivamente dentro de una zona relativa `roi=(x0,y0,x1,y1)`
    (0..1) de una página PDF (digital nativo o Windows OCR recortado al instante).
    """
    if not pdf_path or not os.path.isfile(pdf_path):
        return "", 0, "Archivo no encontrado"
    nx0, ny0, nx1, ny1 = _normalize_roi(roi)
    with fitz.open(pdf_path) as doc:
        if len(doc) == 0:
            return "", 0, "PDF vacío"
        idx = max(0, min(len(doc) - 1, int(page_index)))
        page = doc[idx]
        pr = page.rect
        clip = fitz.Rect(
            pr.x0 + pr.width * nx0,
            pr.y0 + pr.height * ny0,
            pr.x0 + pr.width * nx1,
            pr.y0 + pr.height * ny1,
        )
        native_txt = page.get_text("text", clip=clip).strip()
        if len(native_txt) >= 3:
            return extract_smart_document_title(
                native_txt, native_page=page, native_clip=clip, config=config, literal_override=literal_override
            )
        if not use_ocr:
            return "", 0, "Sin texto nativo en zona"
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        otxt, owords = ocr_pil_image(im)
        return extract_smart_document_title(
            otxt, ocr_words=owords, page_w=im.width, page_h=im.height, config=config, literal_override=literal_override
        )


def extract_title_from_pdf_page(
    pdf_path: str,
    page_index: int = 0,
    use_ocr: bool = True,
    dpi: int = 175,
    config: Optional[TitleAnalysisConfig] = None,
) -> Tuple[str, int, str]:
    """Extrae inteligentemente el título del documento usando la zona y reglas de `config`."""
    cfg = config or TitleAnalysisConfig()
    roi = cfg.effective_title_roi()
    return extract_text_from_pdf_roi(
        pdf_path=pdf_path,
        page_index=page_index,
        roi=roi,
        use_ocr=use_ocr,
        dpi=dpi,
        config=cfg,
        literal_override=(cfg.zone_read_mode == "literal"),
    )


def _normalize_title_for_compare(title: str) -> str:
    s = re.sub(r"[^A-Za-z0-9ÁÉÍÓÚÑáéíóúñ]+", " ", (title or "").lower()).strip()
    return re.sub(r"\s+", " ", s)


def _titles_are_same_doc(t1: str, t2: str) -> bool:
    a = _normalize_title_for_compare(t1)
    b = _normalize_title_for_compare(t2)
    if not a or not b:
        return False
    if a == b:
        return True
    # Si ambos tienen número de documento distinto, son documentos distintos
    n1 = _DOC_NUM_IN_TITLE_RE.findall(t1 or "")
    n2 = _DOC_NUM_IN_TITLE_RE.findall(t2 or "")
    if n1 and n2 and n1[0].upper() != n2[0].upper():
        return False
    wa, wb = set(a.split()), set(b.split())
    if not wa or not wb:
        return False
    overlap = len(wa & wb) / float(max(len(wa), len(wb)))
    return overlap >= 0.80


def plan_smart_split(
    pdf_path: str,
    mode: str = "qr_barcode",  # "auto_title" | "qr_barcode" | "ocr_regex" | "blank_separator"
    regex_pattern: str = r"\b(\d{8})\b",
    fallback_prefix: str = "DOC",
    dpi: int = 170,
    blank_pct: float = 0.4,
    title_config: Optional[TitleAnalysisConfig] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> SmartSplitPlan:
    """
    Analiza un PDF escaneado en lote y construye un plan `SmartSplitPlan`
    (Antes vs Después) SIN escribir archivos en disco, listo para previsualizar
    y editar nombres antes de ejecutar la división.
    Soporta `mode="auto_title"` para separar automáticamente al detectar un nuevo
    título/encabezado documental (o página en blanco / nuevo QR).
    """
    compiled = re.compile(regex_pattern, re.IGNORECASE) if mode == "ocr_regex" else None

    raw_groups: List[Tuple[str, List[int], str, Optional[bytes]]] = []
    discarded_blanks: List[int] = []
    current_label = f"{fallback_prefix}_001"
    current_reason = "Inicio del lote"
    current_pages: List[int] = []
    current_thumb: Optional[bytes] = None
    current_qr = ""
    force_new_next = False
    doc_counter = 1
    total = 0

    with fitz.open(pdf_path) as doc:
        total = len(doc)
        for i in range(total):
            if cancel_event and cancel_event.is_set():
                break
            if progress_cb:
                progress_cb(i + 1, total, f"Analizando pág. {i + 1}/{total} ({mode})...")

            page = doc[i]
            zoom = dpi / 72.0
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

            if mode == "auto_title":
                # 1. Detectar separador en blanco
                is_blk, _ = is_blank_page(im, max_dark_ratio=blank_pct / 100.0)
                if is_blk:
                    discarded_blanks.append(i + 1)
                    if current_pages:
                        raw_groups.append((current_label, current_pages, current_reason, current_thumb))
                        current_pages = []
                        current_thumb = None
                        current_qr = ""
                        doc_counter += 1
                    force_new_next = True
                    continue

                # 2. Extraer título inteligente dentro de la zona configurada (ROI personalizada o predefinida)
                t_cfg = title_config or TitleAnalysisConfig()
                nx0, ny0, nx1, ny1 = t_cfg.effective_title_roi()
                is_custom_roi = (t_cfg.zone_preset == "custom" and t_cfg.title_roi is not None)
                pr = page.rect
                clip = fitz.Rect(
                    pr.x0 + pr.width * nx0,
                    pr.y0 + pr.height * ny0,
                    pr.x0 + pr.width * nx1,
                    pr.y0 + pr.height * ny1,
                )
                native_txt = page.get_text("text", clip=clip).strip()
                if len(native_txt) >= (3 if is_custom_roi else 20):
                    det_title, det_conf, det_why = extract_smart_document_title(
                        native_txt, native_page=page, native_clip=clip, config=t_cfg,
                        literal_override=(t_cfg.zone_read_mode == "literal"),
                    )
                    page_txt_check = page.get_text("text").strip()
                else:
                    cx0 = int(round(im.width * nx0))
                    cy0 = int(round(im.height * ny0))
                    cx1 = max(cx0 + 16, int(round(im.width * nx1)))
                    cy1 = max(cy0 + 16, int(round(im.height * ny1)))
                    roi_crop = im.crop((cx0, cy0, min(im.width, cx1), min(im.height, cy1)))
                    otxt, owords = ocr_pil_image(roi_crop)
                    det_title, det_conf, det_why = extract_smart_document_title(
                        otxt, ocr_words=owords, page_w=roi_crop.width, page_h=roi_crop.height,
                        config=t_cfg, literal_override=(t_cfg.zone_read_mode == "literal"),
                    )
                    page_txt_check = otxt

                # 3. Revisar QR/Barras opcional para reforzar detección de nuevo documento
                codes = decode_codes_from_pil(im)
                page_qr = codes[0][1] if codes else ""
                has_page1_hint = bool(re.search(r"\bP[ÁA]G(?:INA)?\.?\s*0?1\s*(?:DE|/)\s*\d+", page_txt_check or "", re.IGNORECASE))

                if not current_pages:
                    current_label = det_title if det_title else (page_qr or f"{fallback_prefix}_{doc_counter:03d}")
                    current_reason = (
                        f"Título ({det_conf}%): {det_why}"
                        if det_title
                        else (f"QR: {page_qr}" if page_qr else ("Tras hoja en blanco" if force_new_next else "Inicio del lote"))
                    )
                    current_qr = page_qr
                    current_thumb = _make_thumb_jpeg(im)
                    current_pages.append(i)
                    force_new_next = False
                    continue

                # Evaluar si esta página inicia un NUEVO documento
                is_new_doc = False
                new_reason = ""
                new_label = ""
                min_cut_conf = 45 if (is_custom_roi or t_cfg.zone_read_mode == "literal") else 58

                if page_qr and current_qr and page_qr != current_qr:
                    is_new_doc = True
                    new_label = det_title or page_qr
                    new_reason = f"Nuevo código QR ({page_qr})"
                elif det_title and det_conf >= min_cut_conf and not _titles_are_same_doc(det_title, current_label):
                    is_new_doc = True
                    new_label = det_title
                    new_reason = f"Nuevo título en zona ({det_conf}%): {det_why}"
                elif has_page1_hint and det_title and det_conf >= 40:
                    is_new_doc = True
                    new_label = det_title
                    new_reason = f"Pág. 1 detectada + título ({det_conf}%)"

                if is_new_doc:
                    raw_groups.append((current_label, current_pages, current_reason, current_thumb))
                    doc_counter += 1
                    current_label = new_label or f"{fallback_prefix}_{doc_counter:03d}"
                    current_reason = new_reason
                    current_pages = [i]
                    current_thumb = _make_thumb_jpeg(im)
                    current_qr = page_qr
                else:
                    current_pages.append(i)

            elif mode == "blank_separator":
                is_blk, _ = is_blank_page(im, max_dark_ratio=blank_pct / 100.0)
                if is_blk:
                    discarded_blanks.append(i + 1)
                    if current_pages:
                        raw_groups.append((current_label, current_pages, current_reason, current_thumb))
                        current_pages = []
                        current_thumb = None
                        doc_counter += 1
                        current_label = f"{fallback_prefix}_{doc_counter:03d}"
                        current_reason = f"Corte tras hoja en blanco #{i + 1}"
                    continue
                if not current_pages:
                    current_thumb = _make_thumb_jpeg(im)
                current_pages.append(i)

            elif mode == "qr_barcode":
                codes = decode_codes_from_pil(im)
                detected = codes[0][1] if codes else ""
                ctype = codes[0][0] if codes else ""
                if detected:
                    if not current_pages:
                        current_label = detected
                        current_reason = f"{ctype}: {detected}"
                    elif detected != current_label:
                        raw_groups.append((current_label, current_pages, current_reason, current_thumb))
                        current_pages = []
                        current_thumb = None
                        current_label = detected
                        current_reason = f"{ctype}: {detected}"
                if not current_pages:
                    current_thumb = _make_thumb_jpeg(im)
                current_pages.append(i)

            elif mode == "ocr_regex" and compiled is not None:
                text = page.get_text("text").strip()
                if len(text) < 15:
                    text, _ = ocr_pil_image(im)
                m = compiled.search(text or "")
                detected = (m.group(1) if (m and m.lastindex) else m.group(0)) if m else ""
                detected = detected.strip()
                if detected:
                    if not current_pages:
                        current_label = detected
                        current_reason = f"OCR Regex: {detected}"
                    elif detected != current_label:
                        raw_groups.append((current_label, current_pages, current_reason, current_thumb))
                        current_pages = []
                        current_thumb = None
                        current_label = detected
                        current_reason = f"OCR Regex: {detected}"
                if not current_pages:
                    current_thumb = _make_thumb_jpeg(im)
                current_pages.append(i)

    if current_pages:
        raw_groups.append((current_label, current_pages, current_reason, current_thumb))

    # Resolver nombres únicos sin colisiones
    used_names: Dict[str, int] = {}
    groups_out: List[SmartSplitGroup] = []
    for idx, (lbl, p_idxs, reason, thumb) in enumerate(raw_groups, start=1):
        stem = sanitize_path_segment(lbl, fallback=f"{fallback_prefix}_{idx:03d}")
        low = stem.lower()
        if low in used_names:
            used_names[low] += 1
            final_name = f"{stem}_{used_names[low]}.pdf"
        else:
            used_names[low] = 1
            final_name = f"{stem}.pdf"
        groups_out.append(
            SmartSplitGroup(
                index=idx,
                label=lbl,
                target_filename=final_name,
                page_indices=p_idxs,
                page_range_str=_format_page_range(p_idxs),
                cut_reason=reason,
                first_page_thumb=thumb,
            )
        )

    return SmartSplitPlan(
        source_pdf=pdf_path,
        source_size_bytes=os.path.getsize(pdf_path) if os.path.isfile(pdf_path) else 0,
        total_source_pages=total,
        mode=mode,
        discarded_blank_pages=discarded_blanks,
        groups=groups_out,
    )


def execute_smart_split_plan(
    plan: SmartSplitPlan,
    output_dir: str,
    make_searchable: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> List[Tuple[str, int, str]]:
    """Ejecuta un `SmartSplitPlan` previamente previsualizado (y posiblemente editado)."""
    groups_for_writer: List[Tuple[str, List[PageSpec]]] = []
    for g in plan.groups:
        stem = Path(g.target_filename).stem
        specs = [PageSpec(source_path=plan.source_pdf, page_index=pi) for pi in g.page_indices]
        groups_for_writer.append((stem, specs))

    created_paths = split_page_specs_by_groups(
        groups_for_writer,
        output_dir=output_dir,
        make_searchable=make_searchable,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )
    results: List[Tuple[str, int, str]] = []
    for path, g in zip(created_paths, plan.groups):
        results.append((path, len(g.page_indices), g.label))
    return results


def split_and_rename_smart(
    pdf_path: str,
    output_dir: str,
    mode: str = "qr_barcode",  # "qr_barcode" | "ocr_regex" | "blank_separator"
    regex_pattern: str = r"\b(\d{8})\b",
    fallback_prefix: str = "DOC",
    dpi: int = 170,
    make_searchable: bool = False,
    blank_pct: float = 0.4,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> List[Tuple[str, int, str]]:
    """
    Planifica y ejecuta en un solo paso la separación inteligente de un PDF lote.
    Retorna lista de `(ruta_pdf_creado, num_paginas, etiqueta_detectada)`.
    """
    plan = plan_smart_split(
        pdf_path=pdf_path,
        mode=mode,
        regex_pattern=regex_pattern,
        fallback_prefix=fallback_prefix,
        dpi=dpi,
        blank_pct=blank_pct,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )
    if cancel_event and cancel_event.is_set():
        return []
    return execute_smart_split_plan(
        plan=plan,
        output_dir=output_dir,
        make_searchable=make_searchable,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )


# ==============================================================================
# EXTRACCIÓN DE TEXTO / BUSCADOR EN CARPETA DE PDFS ESCANEADOS
# ==============================================================================
def extract_pdf_preview_text(
    pdf_path: str,
    max_pages: int = 2,
    dpi: int = 150,
    use_ocr_if_scanned: bool = True,
    need_first_image: bool = True,
) -> Tuple[str, int, Optional[Image.Image]]:
    """
    Extrae texto de las primeras `max_pages` páginas de un PDF (nativo o Windows OCR).
    Retorna `(texto_concatenado, total_paginas, pil_pagina_1)`.
    """
    texts: List[str] = []
    first_img: Optional[Image.Image] = None
    with fitz.open(pdf_path) as doc:
        total_pages = len(doc)
        limit = min(total_pages, max(1, max_pages))
        for i in range(limit):
            page = doc[i]
            native = page.get_text("text").strip()
            has_native = len(native) >= 20
            if i == 0 and need_first_image:
                zoom = dpi / 72.0
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                first_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            if has_native:
                texts.append(native)
            elif use_ocr_if_scanned:
                if i == 0 and first_img is not None:
                    ocr_txt, _ = ocr_pil_image(first_img)
                else:
                    ocr_txt = ocr_fitz_page_fast(page, dpi=dpi)
                if ocr_txt:
                    texts.append(ocr_txt)
    return "\n".join(texts), total_pages, first_img


def _precompute_exact_duplicates(
    pdf_files: Sequence[str],
    detect_exact_dups: bool = True,
    workers: int = 4,
) -> Tuple[List[Tuple[int, int]], Dict[int, str], Dict[int, str]]:
    """
    Precalcula `(size_bytes, mtime_ns)` de todos los archivos en milisegundos y
    solo calcula SHA-256 para archivos que comparten exactamente el mismo tamaño en bytes.
    Retorna `(stats_list, dup_of_by_idx, sha_by_idx)`.
    """
    stats_list: List[Tuple[int, int]] = []
    size_groups: Dict[int, List[int]] = {}
    for i, p in enumerate(pdf_files):
        try:
            st = os.stat(p)
            sz, mt = int(st.st_size), int(st.st_mtime_ns)
        except Exception:
            sz, mt = 0, 0
        stats_list.append((sz, mt))
        if detect_exact_dups and sz > 0:
            size_groups.setdefault(sz, []).append(i)

    dup_of_by_idx: Dict[int, str] = {}
    sha_by_idx: Dict[int, str] = {}
    if not detect_exact_dups:
        return stats_list, dup_of_by_idx, sha_by_idx

    candidate_indices = [i for idxs in size_groups.values() if len(idxs) > 1 for i in idxs]
    if not candidate_indices:
        return stats_list, dup_of_by_idx, sha_by_idx

    def _hash_one(idx: int) -> Tuple[int, str]:
        try:
            return idx, compute_sha256(pdf_files[idx])
        except Exception:
            return idx, ""

    if len(candidate_indices) > 2 and workers > 1:
        with ThreadPoolExecutor(max_workers=min(workers, len(candidate_indices))) as ex:
            for idx, digest in ex.map(_hash_one, candidate_indices):
                sha_by_idx[idx] = digest
    else:
        for idx in candidate_indices:
            _, digest = _hash_one(idx)
            sha_by_idx[idx] = digest

    seen_sha: Dict[str, str] = {}
    for idx in sorted(candidate_indices):
        digest = sha_by_idx.get(idx, "")
        if not digest:
            continue
        fname = os.path.basename(pdf_files[idx])
        if digest in seen_sha:
            dup_of_by_idx[idx] = seen_sha[digest]
        else:
            seen_sha[digest] = fname

    return stats_list, dup_of_by_idx, sha_by_idx


def _fast_extract_pdf_info(
    pdf_path: str,
    file_size: int,
    mtime_ns: int,
    use_ocr: bool = True,
    fast_mode: bool = True,
    need_first_image: bool = False,
    use_cache: bool = True,
    rules_for_early_exit: Optional[Sequence[Tuple[str, Sequence[str]]]] = None,
    filename_for_early_exit: str = "",
    cache_obj: Optional[_PdfOcrCache] = None,
) -> Tuple[str, int, str, Optional[Image.Image]]:
    """
    Extracción ultrarrápida de texto para clasificación y diagnóstico:
    1. Consulta caché SQLite persistente (si `use_cache=True`).
    2. Si el PDF es digital, lee texto nativo sin renderizar imágenes.
    3. Si es escaneado y `fast_mode=True`, usa OCR GRAY8 directo a 115 DPI:
       - Con `rules_for_early_exit`, lee primero el encabezado superior (42% de Pág. 1)
         y solo pasa a Pág. 1 completa si no clasificó.
       - Sin `rules_for_early_exit` (Tab 5), lee Pág. 1 completa a 120 DPI GRAY8.
    Retorna `(texto, page_count, pdf_nature, first_img)`.
    """
    cache = (cache_obj or _GLOBAL_OCR_CACHE) if use_cache else None
    wants_header_cascade = fast_mode and (rules_for_early_exit is not None)
    cache_key = "hdr115" if wants_header_cascade else ("full1" if fast_mode else "full2")

    if cache is not None and not need_first_image:
        cached = cache.get(pdf_path, file_size, mtime_ns, cache_key)
        if cached is not None:
            c_txt, c_pages, c_nat = cached
            if wants_header_cascade and c_txt:
                return c_txt, c_pages, c_nat or "Digital / Buscable", None
            if not wants_header_cascade:
                return c_txt, c_pages, c_nat or "Digital / Buscable", None

    texts: List[str] = []
    first_img: Optional[Image.Image] = None
    pages_with_native = 0
    pages_checked = 0
    saved_mode = cache_key

    with fitz.open(pdf_path) as doc:
        page_count = len(doc)
        if page_count == 0:
            return "", 0, "Escaneado (sin texto)", None

        pg0 = doc[0]
        if need_first_image:
            img_dpi = 120 if fast_mode else 150
            pix0 = pg0.get_pixmap(matrix=fitz.Matrix(img_dpi / 72.0, img_dpi / 72.0), alpha=False)
            first_img = Image.frombytes("RGB", (pix0.width, pix0.height), pix0.samples)

        max_pages = 1 if fast_mode else min(page_count, 2)
        for i in range(max_pages):
            pages_checked += 1
            pg = doc[i]
            ntxt = pg.get_text("text").strip()
            has_native = len(ntxt) >= 25
            if has_native:
                pages_with_native += 1
                texts.append(ntxt)
            elif use_ocr:
                if i == 0 and wants_header_cascade:
                    # Cascada rápida: primero 42% superior a 115 DPI GRAY8
                    hdr_txt = ocr_fitz_page_fast(pg, dpi=115, clip_rel=(0.0, 0.0, 1.0, 0.42))
                    if hdr_txt and _classify_category(hdr_txt, filename_for_early_exit, rules_for_early_exit) != "Sin_Clasificar":
                        texts.append(hdr_txt)
                        saved_mode = "hdr115"
                    else:
                        # Fallback a Página 1 completa a 125 DPI GRAY8
                        full_p1 = ocr_fitz_page_fast(pg, dpi=125)
                        if full_p1:
                            texts.append(full_p1)
                        elif hdr_txt:
                            texts.append(hdr_txt)
                        saved_mode = "full1"
                else:
                    ocr_dpi = 120 if fast_mode else 150
                    otxt = ocr_fitz_page_fast(pg, dpi=ocr_dpi)
                    if otxt:
                        texts.append(otxt)
                    saved_mode = "full1" if fast_mode else "full2"

    if pages_checked == 0 or pages_with_native == 0:
        nature = "Escaneado (sin texto)"
    elif pages_with_native == pages_checked:
        nature = "Digital / Buscable"
        saved_mode = "full2" if max_pages >= 2 or page_count == 1 else "full1"
    else:
        nature = "Mixto"

    full_text = "\n".join(texts)
    if cache is not None and (use_ocr or pages_with_native > 0):
        cache.put(pdf_path, file_size, mtime_ns, saved_mode, full_text, page_count, nature)

    return full_text, page_count, nature, first_img


def search_text_in_pdf_folder(
    folder: str,
    query: str,
    recursive: bool = True,
    use_ocr: bool = True,
    max_pages_per_pdf: int = 3,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> List[Tuple[str, int, str]]:
    """
    Busca una palabra o frase en todos los PDFs de una carpeta (texto nativo + OCR).
    Retorna `[(ruta_pdf, num_pagina_1based, fragmento_coincidencia), ...]`.
    """
    q_low = (query or "").strip().lower()
    if not q_low:
        return []
    pdf_files = list_pdfs_in_folder(folder, recursive=recursive)
    hits: List[Tuple[str, int, str]] = []
    total = len(pdf_files)

    for idx, pdf_path in enumerate(pdf_files):
        if cancel_event and cancel_event.is_set():
            break
        if progress_cb:
            progress_cb(idx + 1, total, f"Buscando en {os.path.basename(pdf_path)} ({idx + 1}/{total})...")
        try:
            with fitz.open(pdf_path) as doc:
                lim = min(len(doc), max(1, max_pages_per_pdf))
                for pno in range(lim):
                    page = doc[pno]
                    txt = page.get_text("text").strip()
                    if len(txt) < 20 and use_ocr:
                        pix = page.get_pixmap(matrix=fitz.Matrix(150 / 72.0, 150 / 72.0), alpha=False)
                        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                        txt, _ = ocr_pil_image(im)
                    pos = txt.lower().find(q_low)
                    if pos >= 0:
                        start = max(0, pos - 40)
                        end = min(len(txt), pos + len(q_low) + 60)
                        snippet = re.sub(r"\s+", " ", txt[start:end]).strip()
                        hits.append((pdf_path, pno + 1, snippet))
                        break
        except Exception:
            continue
    return hits


# ==============================================================================
# ORDENAMIENTO EN CARPETAS / SUBCARPETAS Y DETECCIÓN DE DUPLICADOS
# ==============================================================================
def list_pdfs_in_folder(folder: str, recursive: bool = True) -> List[str]:
    pdfs: List[str] = []
    if not folder or not os.path.isdir(folder):
        return pdfs
    if recursive:
        for root_dir, _dirs, files in os.walk(folder):
            for f in sorted(files):
                if f.lower().endswith(".pdf"):
                    pdfs.append(os.path.join(root_dir, f))
    else:
        for entry in sorted(os.scandir(folder), key=lambda e: e.name.lower()):
            if entry.is_file() and entry.name.lower().endswith(".pdf"):
                pdfs.append(entry.path)
    return pdfs


def _extract_year_month(text: str, pdf_path: str, prefer_ocr_date: bool = True) -> Tuple[str, str]:
    """Extrae (Año, Mes_Nombre) desde el texto OCR/nombre o fecha de modificación del archivo."""
    if prefer_ocr_date and text:
        # Formato DD/MM/YYYY o DD-MM-YYYY
        m = re.search(r"\b(\d{1,2})[/\-\.](\d{1,2})[/\-\.](20\d{2})\b", text)
        if m:
            mm_val = int(m.group(2))
            yy_val = m.group(3)
            if 1 <= mm_val <= 12:
                return yy_val, MONTH_NAMES_ES[mm_val]
        # Formato YYYY-MM-DD
        m2 = re.search(r"\b(20\d{2})[/\-\.](\d{1,2})[/\-\.](\d{1,2})\b", text)
        if m2:
            mm_val = int(m2.group(2))
            yy_val = m2.group(1)
            if 1 <= mm_val <= 12:
                return yy_val, MONTH_NAMES_ES[mm_val]

    ts = os.path.getmtime(pdf_path)
    dt = datetime.datetime.fromtimestamp(ts)
    return str(dt.year), MONTH_NAMES_ES.get(dt.month, f"{dt.month:02d}")


def _strip_accents(text: str) -> str:
    """Normaliza texto a minúsculas sin tildes ni diacríticos para clasificación robusta."""
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _keyword_in_normalized(kw_norm: str, haystack_norm: str) -> bool:
    """
    Comprueba si `kw_norm` aparece en `haystack_norm`.
    Para siglas/palabras cortas (<= 4 caracteres como 'nea', 'dni', 'o/c', 'siaf')
    exige límites de palabra para evitar falsos positivos (ej. 'nea' dentro de 'saneamiento').
    """
    if not kw_norm or not haystack_norm:
        return False
    if len(kw_norm) <= 4:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(kw_norm)}(?![a-z0-9])", haystack_norm))
    return kw_norm in haystack_norm


_COMPILED_RULES_CACHE: Dict[Tuple, List[Tuple[str, List[Tuple[str, Optional[re.Pattern], float]]]]] = {}


def _get_compiled_category_rules(
    rules: Sequence[Tuple[str, Sequence[str]]],
) -> List[Tuple[str, List[Tuple[str, Optional[re.Pattern], float]]]]:
    """Pre-normaliza y pre-compila regex de siglas cortas una sola vez por conjunto de reglas."""
    key = tuple((cat, tuple(kws)) for cat, kws in rules)
    cached = _COMPILED_RULES_CACHE.get(key)
    if cached is not None:
        return cached
    compiled: List[Tuple[str, List[Tuple[str, Optional[re.Pattern], float]]]] = []
    for cat_name, keywords in rules:
        cat_clean = sanitize_path_segment(cat_name, fallback="Sin_Clasificar")
        items: List[Tuple[str, Optional[re.Pattern], float]] = []
        for raw_kw in keywords:
            kw_norm = re.sub(r"\s+", " ", _strip_accents(raw_kw or "")).strip()
            if not kw_norm:
                continue
            word_count = len(kw_norm.split())
            base_w = 4.0 + 4.0 * word_count  # 1 palabra=8, 2=12, 3=16, 4=20
            rx = re.compile(rf"(?<![a-z0-9]){re.escape(kw_norm)}(?![a-z0-9])") if len(kw_norm) <= 4 else None
            items.append((kw_norm, rx, base_w))
        if items:
            compiled.append((cat_clean, items))
    if len(_COMPILED_RULES_CACHE) > 32:
        _COMPILED_RULES_CACHE.clear()
    _COMPILED_RULES_CACHE[key] = compiled
    return compiled


def _classify_category(text: str, filename: str, rules: Sequence[Tuple[str, Sequence[str]]]) -> str:
    """
    Clasifica un PDF en la carpeta de mayor puntaje ponderado:
    - Insensible a tildes y saltos de línea OCR (`ACTA DE\\nASIGNACIÓN` == `acta de asignacion`).
    - Frases específicas multi-palabra pesan mucho más que palabras sueltas.
    - Coincidencias en el nombre del archivo (2.0x) o en el encabezado/título superior (1.75x)
      tienen prioridad sobre menciones secundarias en el cuerpo del documento.
    """
    fname_clean = re.sub(r"[_\-]+", " ", Path(filename or "").stem)
    fname_norm = re.sub(r"\s+", " ", _strip_accents(fname_clean)).strip()
    text_norm = re.sub(r"\s+", " ", _strip_accents(text or "")).strip()
    head_norm = text_norm[:450]

    compiled_rules = _get_compiled_category_rules(rules)
    best_cat = "Sin_Clasificar"
    best_score = 0.0
    for cat_clean, items in compiled_rules:
        score = 0.0
        for kw_norm, rx, base_w in items:
            if rx is not None:
                if fname_norm and rx.search(fname_norm):
                    score += base_w * 2.0
                if head_norm and rx.search(head_norm):
                    score += base_w * 1.75
                elif text_norm and rx.search(text_norm):
                    score += base_w
            else:
                if kw_norm in fname_norm:
                    score += base_w * 2.0
                if kw_norm in head_norm:
                    score += base_w * 1.75
                elif kw_norm in text_norm:
                    score += base_w
        if score > best_score:
            best_score = score
            best_cat = cat_clean
    return best_cat


def get_category_prefix(category_name: str, custom_prefix: str = "") -> str:
    """
    Devuelve el prefijo limpio para el nombre del archivo según la categoría detectada
    (ej. 'Margesis' -> 'MARGESI', 'Actas_Asignacion' -> 'ACTA_ASIGNACION'),
    o usa `custom_prefix` si el usuario indicó uno personalizado.
    """
    cp = (custom_prefix or "").strip()
    if cp:
        return sanitize_path_segment(cp, fallback="", max_len=36).replace(" ", "_")
    cat = (category_name or "").strip()
    if not cat or cat.lower() in ("sin_clasificar", "_duplicados", "(omitido)", "sin_coincidencia", "sin_codigo_qr"):
        return ""
    mapped = CATEGORY_FILENAME_PREFIXES.get(cat.lower())
    if mapped:
        return mapped
    return sanitize_path_segment(cat, fallback="", max_len=36).replace(" ", "_").upper()


_OFFICE_STOP_RE = re.compile(
    r"\s+(?:FECHA|PAGINA|P[ÁA]GINA|PAG\.|P[ÁA]G\.|HORA|USUARIO|RESPONSABLE|ENCARGADO|"
    r"DNI|D\.N\.I|RUC|C[ÓO]DIGO|COD\.|LOCAL|SEDE|N[°º]|NRO\.?|A[ÑN]O|PERIODO|EJERCICIO)\b.*$",
    re.IGNORECASE,
)

_OFFICE_LABEL_RE = re.compile(
    r"(?:UNIDAD\s+ORG[ÁA]NICA|CENTRO\s+DE\s+COSTO|UBICACI[ÓO]N\s+F[ÍI]SICA|"
    r"SUB\s*GERENCIA|OFICINA|DEPENDENCIA|GERENCIA|DIRECCI[ÓO]N|"
    r"[ÁA]REA|UNIDAD|UBICACI[ÓO]N|DEPARTAMENTO|SERVICIO|AMBIENTE|LOCAL|SEDE)"
    r"\s*[:\-]\s*([^\n\r\|]{2,80})",
    re.IGNORECASE,
)

_OFFICE_LABEL_ONLY_RE = re.compile(
    r"^(?:UNIDAD\s+ORG[ÁA]NICA|CENTRO\s+DE\s+COSTO|UBICACI[ÓO]N\s+F[ÍI]SICA|"
    r"SUB\s*GERENCIA|OFICINA|DEPENDENCIA|GERENCIA|DIRECCI[ÓO]N|"
    r"[ÁA]REA|UNIDAD|UBICACI[ÓO]N|DEPARTAMENTO|SERVICIO|AMBIENTE)\s*[:\-]?\s*$",
    re.IGNORECASE,
)

_OFFICE_HEADING_RE = re.compile(
    r"^((?:OFICINA|GERENCIA|SUB\s*GERENCIA|SUBGERENCIA|DIRECCI[ÓO]N|UNIDAD|DEPARTAMENTO|"
    r"[ÁA]REA|JEFATURA|DIVISI[ÓO]N|SECRETAR[ÍI]A|SERVICIO)\s+(?:DE|DEL|DE\s+LA|GENERAL|REGIONAL|MUNICIPAL)\s+[A-ZÁÉÍÓÚÑ0-9][^\n\r\|]{2,65})$",
    re.IGNORECASE,
)


def _clean_office_candidate(raw: str) -> str:
    val = re.sub(r"\s+", " ", (raw or "")).strip(" .:-_|/\\")
    if not val:
        return ""
    val = _OFFICE_STOP_RE.sub("", val).strip(" .:-_|/\\")
    # Quitar prefijos numéricos de código de dependencia tipo "0012 - LOGISTICA" -> "LOGISTICA"
    val = re.sub(r"^\d{1,6}\s*[\-\.]\s*", "", val).strip(" .:-_")
    if len(val) < 3:
        return ""
    # Descartar si son solo números/fechas o palabras genéricas vacías
    if re.fullmatch(r"[\d\s/\-\.]+", val):
        return ""
    if _strip_accents(val) in (
        "fecha", "pagina", "usuario", "responsable", "codigo", "descripcion",
        "observacion", "firma", "cargo", "total", "s/n", "ninguna", "ninguno",
    ):
        return ""
    return val[:60].strip(" .:-_")


def extract_office_name(
    text: str,
    filename: str = "",
    db_lookup: Optional["_AcontarDbLookup"] = None,
) -> str:
    """
    Extrae el nombre de la Oficina / Dependencia / Área / Gerencia desde:
    1. Etiquetas explícitas en el texto/OCR (ej. 'OFICINA: LOGISTICA', 'DEPENDENCIA: TESORERIA').
    2. Encabezados propios de dependencia (ej. 'OFICINA DE CONTROL PATRIMONIAL', 'SUBGERENCIA DE SISTEMAS').
    3. Enriquecimiento opcional desde la BD activa de ACONTAR (por Código Patrimonial, Interno o DNI).
    """
    raw_text = text or ""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw_text.splitlines() if ln.strip()]

    # 1. Buscar etiqueta explícita en las primeras líneas (prioridad al encabezado)
    for idx, ln in enumerate(lines[:35]):
        m = _OFFICE_LABEL_RE.search(ln)
        if m:
            cand = _clean_office_candidate(m.group(1))
            if cand:
                return cand
        # Etiqueta sola en una línea y el valor en la línea siguiente (frecuente en tablas OCR)
        if _OFFICE_LABEL_ONLY_RE.match(ln) and idx + 1 < len(lines):
            nxt = lines[idx + 1]
            if not _OFFICE_LABEL_ONLY_RE.match(nxt):
                cand = _clean_office_candidate(nxt)
                if cand:
                    return cand

    # 2. Buscar en el resto del texto por si apareció más abajo
    m_all = _OFFICE_LABEL_RE.search(raw_text)
    if m_all:
        cand = _clean_office_candidate(m_all.group(1))
        if cand:
            return cand

    # 3. Buscar líneas que nombren directamente una dependencia sin ":"
    for ln in lines[:20]:
        m_h = _OFFICE_HEADING_RE.match(ln)
        if m_h:
            cand = _clean_office_candidate(m_h.group(1))
            if cand:
                return cand

    # 4. Fallback con BD activa de ACONTAR (si contiene código patrimonial, interno o DNI)
    if db_lookup is not None and db_lookup.loaded:
        combined = f"{raw_text}\n{filename or ''}"
        m_pat = re.search(r"\b(\d{12})\b", combined)
        if m_pat and m_pat.group(1) in db_lookup.by_cod_pat:
            db_ofi = db_lookup.by_cod_pat[m_pat.group(1)][1]
            if db_ofi:
                return _clean_office_candidate(db_ofi) or db_ofi
        m_int = re.search(r"C[OÓ]D[\.\s\-]*INT[\.\s:\-]*([A-Za-z0-9\-]{2,14})", combined, re.IGNORECASE)
        if m_int and m_int.group(1).strip() in db_lookup.by_cod_int:
            db_ofi = db_lookup.by_cod_int[m_int.group(1).strip()][1]
            if db_ofi:
                return _clean_office_candidate(db_ofi) or db_ofi
        m_dni = re.search(r"D\.?N\.?I\.?[\s:\.\-#]*(\d{8})\b", combined, re.IGNORECASE)
        if m_dni and m_dni.group(1) in db_lookup.by_dni:
            db_ofi = db_lookup.by_dni[m_dni.group(1)][1]
            if db_ofi:
                return _clean_office_candidate(db_ofi) or db_ofi

    return ""


def build_organized_filename(
    orig_filename: str,
    category: str = "",
    office: str = "",
    detected_info: str = "",
    include_prefix: bool = False,
    custom_prefix: str = "",
    include_office: bool = False,
    default_office: str = "",
    keep_original_name: bool = True,
    rename_mode: str = "keep",
) -> str:
    """
    Construye el nombre final del archivo PDF combinando opcionalmente:
    - Prefijo de tipo (ej. MARGESI, ACTA_ASIGNACION, FICHA_LEVANTAMIENTO o uno personalizado).
    - Nombre de la Oficina (detectada por OCR/BD o por defecto).
    - Nombre original del archivo.
    Mantiene compatibilidad con el parámetro clásico `rename_mode`.
    """
    stem_orig = sanitize_path_segment(Path(orig_filename or "Documento.pdf").stem, fallback="Documento", max_len=80)

    # Modo clásico si no se activaron las opciones compuestas
    if not include_prefix and not include_office and keep_original_name:
        tag_clean = sanitize_path_segment((detected_info or "").split("|")[-1].strip(), fallback="")
        if rename_mode == "prefix_detected" and tag_clean and not stem_orig.lower().startswith(tag_clean.lower()):
            return f"{tag_clean}_{stem_orig}.pdf"
        if rename_mode == "replace_detected" and tag_clean and not tag_clean.startswith("("):
            return f"{tag_clean}.pdf"
        return orig_filename

    parts: List[str] = []
    if include_prefix:
        pref = get_category_prefix(category or (detected_info or "").split("|")[-1].strip(), custom_prefix=custom_prefix)
        if pref:
            parts.append(pref)

    if include_office:
        raw_ofi = (office or "").strip() or (default_office or "").strip()
        ofi_clean = sanitize_path_segment(raw_ofi, fallback="", max_len=55).replace(" ", "_")
        if ofi_clean:
            parts.append(ofi_clean)

    if keep_original_name or not parts:
        # Evitar repetir el prefijo si el nombre original ya empieza igual
        if parts and stem_orig.lower().startswith(parts[0].lower() + "_"):
            parts_str = "_".join(parts)
            if not stem_orig.lower().startswith(parts_str.lower()):
                parts.append(stem_orig)
            else:
                parts = [stem_orig]
        else:
            parts.append(stem_orig)

    stem_final = "_".join(p for p in parts if p)
    stem_final = re.sub(r"_+", "_", stem_final).strip(" _-.")
    stem_final = sanitize_path_segment(stem_final, fallback=stem_orig, max_len=120)
    return f"{stem_final}.pdf"


def rebuild_organization_plan_filenames(
    plan: Sequence[OrganizePlanItem],
    dest_dir: str,
    include_prefix: bool = False,
    custom_prefix: str = "",
    include_office: bool = False,
    default_office: str = "",
    keep_original_name: bool = True,
    rename_mode: str = "keep",
) -> None:
    """
    Recalcula en vivo los nombres finales y rutas destino de un plan ya analizado
    sin volver a ejecutar OCR (respeta filas editadas manualmente).
    """
    reserved_targets = set()
    for it in plan:
        if it.status.startswith("Error") or it.target_subfolder == "(Omitido)":
            continue
        if it.manual_name:
            candidate_name = it.target_filename or os.path.basename(it.source_path)
        elif it.is_duplicate:
            candidate_name = os.path.basename(it.source_path)
        else:
            candidate_name = build_organized_filename(
                orig_filename=os.path.basename(it.source_path),
                category=it.detected_category,
                office=it.detected_office,
                detected_info=it.detected_info,
                include_prefix=include_prefix,
                custom_prefix=custom_prefix,
                include_office=include_office,
                default_office=default_office,
                keep_original_name=keep_original_name,
                rename_mode=rename_mode,
            )
        target_dir = os.path.join(dest_dir, it.target_subfolder) if it.target_subfolder else dest_dir
        full_target = unique_dest_path(os.path.join(target_dir, candidate_name), reserved_targets)
        it.target_filename = os.path.basename(full_target)
        it.target_full_path = full_target


def load_saved_category_rules(path: str = CATEGORY_RULES_FILE) -> List[Tuple[str, List[str]]]:
    """Carga reglas de carpetas guardadas por el usuario o devuelve las reglas patrimoniales por defecto."""
    try:
        if path and os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                parsed = parse_category_rules_text(f.read())
            if parsed:
                return parsed
    except Exception:
        pass
    return [(cat, list(kws)) for cat, kws in DEFAULT_CATEGORY_RULES]


def save_category_rules(rules_text: str, path: str = CATEGORY_RULES_FILE) -> str:
    """Guarda el texto de reglas de carpetas en disco para próximas sesiones."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write((rules_text or "").strip() + "\n")
    return path


def parse_category_rules_text(rules_text: str) -> List[Tuple[str, List[str]]]:
    """
    Convierte líneas `Nombre_Subcarpeta = palabra1, palabra2, ...` en lista de reglas.
    """
    rules: List[Tuple[str, List[str]]] = []
    for raw_line in (rules_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        cat, kws_str = line.split("=", 1)
        cat = cat.strip()
        kws = [k.strip() for k in kws_str.split(",") if k.strip()]
        if cat and kws:
            rules.append((cat, kws))
    return rules


def format_category_rules_text(rules: Sequence[Tuple[str, Sequence[str]]]) -> str:
    return "\n".join(f"{cat} = {', '.join(kws)}" for cat, kws in rules)


def plan_folder_organization(
    source_dir: str,
    dest_dir: str,
    mode: str = "category_ocr",
    recursive: bool = True,
    category_rules: Optional[Sequence[Tuple[str, Sequence[str]]]] = None,
    regex_pattern: str = r"\b(\d{8})\b",
    prefix_delimiter: str = "_",
    rename_mode: str = "keep",  # "keep" | "prefix_detected" | "replace_detected"
    include_prefix: bool = False,
    custom_prefix: str = "",
    include_office: bool = False,
    default_office: str = "",
    keep_original_name: bool = True,
    use_acontar_db: bool = False,
    detect_exact_dups: bool = True,
    detect_visual_dups: bool = False,
    visual_max_dist: int = 4,
    duplicate_action: str = "folder",  # "folder" (_DUPLICADOS) | "skip"
    use_ocr: bool = True,
    fast_mode: bool = True,
    use_cache: bool = True,
    workers: int = 0,
    cache_path: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> List[OrganizePlanItem]:
    """
    Analiza todos los PDFs de `source_dir` y construye un plan detallado de
    carpetas/subcarpetas destino y detección de duplicados sin modificar ningún archivo aún.

    Optimizaciones activas:
    - Duplicados exactos agrupados por tamaño antes de calcular SHA-256 (y sin OCR en duplicados).
    - Ejecución paralela multi-hilo (`workers`, por defecto 4–6 hilos).
    - Modo rápido (`fast_mode=True`): encabezado de Página 1 a 115 DPI GRAY8 + atajo por nombre claro.
    - Caché SQLite persistente (`use_cache=True`) para re-análisis en < 1 segundo.
    - Renombrado flexible: prefijo de tipo opcional (ej. MARGESI / ACTA_ASIGNACION o personalizado),
      nombre de la Oficina detectada (OCR/BD o valor por defecto) y conservación opcional del nombre original.
    """
    rules = list(category_rules) if category_rules else list(DEFAULT_CATEGORY_RULES)
    pdf_files = list_pdfs_in_folder(source_dir, recursive=recursive)
    total = len(pdf_files)
    if total == 0:
        return []

    compiled = re.compile(regex_pattern, re.IGNORECASE) if mode == "regex_ocr" else None
    need_text = mode in ("category_ocr", "date_and_category", "date_ym", "regex_ocr") or include_office
    need_qr = mode == "qr_barcode"
    need_img = need_qr or detect_visual_dups
    db_lookup = _AcontarDbLookup() if (use_acontar_db and include_office) else None

    max_workers = workers if workers > 0 else (min(6, max(2, os.cpu_count() or 4)) if fast_mode else 1)
    owns_cache = bool(use_cache and cache_path)
    cache_obj = _PdfOcrCache(cache_path) if owns_cache else (_GLOBAL_OCR_CACHE if use_cache else None)

    if progress_cb:
        progress_cb(0, total, f"Verificando tamaños y duplicados exactos ({total} PDFs)...")
    stats_list, dup_of_by_idx, sha_by_idx = _precompute_exact_duplicates(
        pdf_files, detect_exact_dups=detect_exact_dups, workers=max_workers
    )

    prog_lock = threading.Lock()
    done_counter = [0]

    def _analyze_one(idx: int) -> Dict[str, object]:
        if cancel_event and cancel_event.is_set():
            return {"cancelled": True}

        pdf_path = pdf_files[idx]
        fname = os.path.basename(pdf_path)
        rel_src = os.path.relpath(pdf_path, source_dir)
        size_b, mtime_ns = stats_list[idx]
        sha = sha_by_idx.get(idx, "")
        dup_of = dup_of_by_idx.get(idx, "")
        is_dup = bool(dup_of)
        dup_status = f"Duplicado exacto de {dup_of}" if is_dup else "Listo"

        try:
            # Si ya es duplicado exacto, evitamos completamente OCR y renderizado
            if is_dup:
                try:
                    with fitz.open(pdf_path) as doc:
                        page_count = len(doc)
                except Exception:
                    page_count = 0
                res = {
                    "idx": idx,
                    "pdf_path": pdf_path,
                    "fname": fname,
                    "rel_src": rel_src,
                    "size_b": size_b,
                    "page_count": page_count,
                    "sha": sha,
                    "is_dup": True,
                    "dup_status": dup_status,
                    "dhash_val": None,
                    "detected_info": f"Duplicado de {dup_of}",
                    "detected_category": "",
                    "detected_office": "",
                    "subfolder": "_DUPLICADOS",
                    "error": "",
                }
            else:
                text = ""
                first_img: Optional[Image.Image] = None
                page_count = 0
                dhash_val: Optional[int] = None
                detected_cat = ""
                detected_ofi = ""

                # Atajo ultrarrápido: en category_ocr + fast_mode, si el nombre ya clasifica
                # claramente (ej. MARGESI_2026.pdf) y NO necesitamos imagen ni Oficina, saltamos OCR.
                name_fast_cat = ""
                if fast_mode and mode == "category_ocr" and not need_img and not include_office:
                    c_name = _classify_category("", fname, rules)
                    if c_name != "Sin_Clasificar":
                        name_fast_cat = c_name

                if name_fast_cat:
                    with fitz.open(pdf_path) as doc:
                        page_count = len(doc)
                    detected_info = name_fast_cat
                    detected_cat = name_fast_cat
                    subfolder = name_fast_cat
                else:
                    if need_text or need_img:
                        text, page_count, nat, first_img = _fast_extract_pdf_info(
                            pdf_path=pdf_path,
                            file_size=size_b,
                            mtime_ns=mtime_ns,
                            use_ocr=(use_ocr and need_text),
                            fast_mode=fast_mode,
                            need_first_image=need_img,
                            use_cache=use_cache,
                            rules_for_early_exit=rules if (mode == "category_ocr" and not include_office) else None,
                            filename_for_early_exit=fname,
                            cache_obj=cache_obj,
                        )
                    else:
                        with fitz.open(pdf_path) as doc:
                            page_count = len(doc)

                    if text:
                        detected_ofi = extract_office_name(text, filename=fname, db_lookup=db_lookup)
                    elif db_lookup is not None:
                        detected_ofi = extract_office_name("", filename=fname, db_lookup=db_lookup)

                    if detect_visual_dups and first_img is not None:
                        dhash_val = compute_dhash(first_img)

                    detected_info = ""
                    subfolder = "Sin_Clasificar"

                    if mode == "category_ocr":
                        cat = _classify_category(text, fname, rules)
                        detected_cat = cat
                        detected_info = cat
                        subfolder = cat

                    elif mode == "date_and_category":
                        yr, mo = _extract_year_month(text, pdf_path, prefer_ocr_date=use_ocr)
                        cat = _classify_category(text, fname, rules)
                        detected_cat = cat
                        detected_info = f"{yr}/{mo} | {cat}"
                        subfolder = os.path.join(yr, mo, cat)

                    elif mode == "date_ym":
                        yr, mo = _extract_year_month(text, pdf_path, prefer_ocr_date=use_ocr)
                        detected_info = f"{yr}/{mo}"
                        subfolder = os.path.join(yr, mo)

                    elif mode == "regex_ocr" and compiled is not None:
                        m = compiled.search(f"{fname}\n{text}")
                        val = (m.group(1) if (m and m.lastindex) else m.group(0)) if m else ""
                        val = val.strip()
                        if val:
                            detected_info = val
                            subfolder = sanitize_path_segment(val, fallback="Sin_Coincidencia")
                        else:
                            detected_info = "(sin coincidencia)"
                            subfolder = "Sin_Coincidencia"

                    elif mode == "qr_barcode":
                        codes = decode_codes_from_pil(first_img) if first_img is not None else []
                        if codes:
                            val = codes[0][1]
                            detected_info = f"[{codes[0][0]}] {val}"
                            subfolder = sanitize_path_segment(val, fallback="Sin_Codigo_QR")
                        else:
                            detected_info = "(sin QR/barras)"
                            subfolder = "Sin_Codigo_QR"

                    elif mode == "filename_prefix":
                        stem = Path(fname).stem
                        delim = prefix_delimiter or "_"
                        pref = stem.split(delim)[0].strip() if delim in stem else stem[:12].strip()
                        detected_info = pref
                        subfolder = sanitize_path_segment(pref, fallback="Sin_Prefijo")

                    elif mode == "page_count":
                        if page_count <= 1:
                            subfolder = "01_Una_Pagina"
                        elif page_count <= 5:
                            subfolder = "02_De_2_a_5_Paginas"
                        elif page_count <= 20:
                            subfolder = "03_De_6_a_20_Paginas"
                        else:
                            subfolder = "04_Mas_de_20_Paginas"
                        detected_info = f"{page_count} pág."

                res = {
                    "idx": idx,
                    "pdf_path": pdf_path,
                    "fname": fname,
                    "rel_src": rel_src,
                    "size_b": size_b,
                    "page_count": page_count,
                    "sha": sha,
                    "is_dup": False,
                    "dup_status": dup_status,
                    "dhash_val": dhash_val,
                    "detected_info": detected_info,
                    "detected_category": detected_cat or subfolder,
                    "detected_office": detected_ofi,
                    "subfolder": subfolder,
                    "error": "",
                }
        except Exception as e:
            res = {
                "idx": idx,
                "pdf_path": pdf_path,
                "fname": fname,
                "rel_src": rel_src,
                "size_b": 0,
                "page_count": 0,
                "sha": "",
                "is_dup": False,
                "dup_status": f"Error: {e}",
                "dhash_val": None,
                "detected_info": str(e),
                "detected_category": "",
                "detected_office": "",
                "subfolder": "",
                "error": str(e),
            }

        with prog_lock:
            done_counter[0] += 1
            cur_done = done_counter[0]
            if progress_cb and (cur_done == total or cur_done == 1 or cur_done % max(1, min(10, total // 40 + 1)) == 0):
                progress_cb(cur_done, total, f"Analizando {fname} ({cur_done}/{total})...")
        return res

    try:
        raw_results: List[Optional[Dict[str, object]]] = [None] * total
        if max_workers > 1 and total > 1:
            with ThreadPoolExecutor(max_workers=min(max_workers, total)) as ex:
                futures = {ex.submit(_analyze_one, idx): idx for idx in range(total)}
                for fut in as_completed(futures):
                    idx = futures[fut]
                    raw_results[idx] = fut.result()
        else:
            for idx in range(total):
                if cancel_event and cancel_event.is_set():
                    break
                raw_results[idx] = _analyze_one(idx)
    finally:
        if owns_cache and cache_obj is not None:
            cache_obj.close()

    # Fase determinística: duplicados visuales + rutas destino únicas respetando el orden original
    seen_dhash: List[Tuple[int, str]] = []
    reserved_targets = set()
    plan: List[OrganizePlanItem] = []

    for r in raw_results:
        if not r or r.get("cancelled"):
            continue
        pdf_path = str(r["pdf_path"])
        fname = str(r["fname"])
        rel_src = str(r["rel_src"])
        size_b = int(r["size_b"])
        page_count = int(r["page_count"])
        sha = str(r["sha"])
        is_dup = bool(r["is_dup"])
        dup_status = str(r["dup_status"])
        dhash_val = r["dhash_val"]
        detected_info = str(r["detected_info"])
        detected_cat = str(r.get("detected_category", ""))
        detected_ofi = str(r.get("detected_office", ""))
        subfolder = str(r["subfolder"])
        err = str(r["error"])

        if err:
            plan.append(
                OrganizePlanItem(
                    source_path=pdf_path,
                    rel_source=rel_src,
                    page_count=0,
                    size_bytes=0,
                    detected_info=err,
                    target_subfolder="",
                    target_filename=fname,
                    target_full_path="",
                    status=f"Error: {err}",
                )
            )
            continue

        if not is_dup and detect_visual_dups and isinstance(dhash_val, int):
            for prev_h, prev_name in seen_dhash:
                if hamming_distance(dhash_val, prev_h) <= visual_max_dist:
                    is_dup = True
                    dup_status = f"Duplicado visual de {prev_name}"
                    break
            if not is_dup:
                seen_dhash.append((dhash_val, fname))

        if is_dup:
            final_name = fname
        else:
            final_name = build_organized_filename(
                orig_filename=fname,
                category=detected_cat,
                office=detected_ofi,
                detected_info=detected_info,
                include_prefix=include_prefix,
                custom_prefix=custom_prefix,
                include_office=include_office,
                default_office=default_office,
                keep_original_name=keep_original_name,
                rename_mode=rename_mode,
            )

        if is_dup:
            if duplicate_action == "skip":
                plan.append(
                    OrganizePlanItem(
                        source_path=pdf_path,
                        rel_source=rel_src,
                        page_count=page_count,
                        size_bytes=size_b,
                        detected_info=detected_info,
                        target_subfolder="(Omitido)",
                        target_filename=fname,
                        target_full_path="",
                        status=dup_status,
                        is_duplicate=True,
                        sha256=sha,
                        dhash=dhash_val if isinstance(dhash_val, int) else None,
                        detected_category=detected_cat,
                        detected_office=detected_ofi,
                    )
                )
                continue
            else:
                subfolder = "_DUPLICADOS"

        target_dir = os.path.join(dest_dir, subfolder)
        full_target = unique_dest_path(os.path.join(target_dir, final_name), reserved_targets)
        plan.append(
            OrganizePlanItem(
                source_path=pdf_path,
                rel_source=rel_src,
                page_count=page_count,
                size_bytes=size_b,
                detected_info=detected_info,
                target_subfolder=subfolder,
                target_filename=os.path.basename(full_target),
                target_full_path=full_target,
                status=dup_status,
                is_duplicate=is_dup,
                sha256=sha,
                dhash=dhash_val if isinstance(dhash_val, int) else None,
                detected_category=detected_cat,
                detected_office=detected_ofi,
            )
        )

    return plan


def execute_folder_organization(
    plan: Sequence[OrganizePlanItem],
    operation: str = "copy",  # "copy" | "move"
    undo_log_path: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[int, int, int]:
    """
    Ejecuta el plan de copia o movimiento hacia las subcarpetas destino.
    Si `operation == 'move'` y se pasa `undo_log_path`, guarda manifiesto JSON
    para poder revertir los movimientos con `undo_last_organization`.
    Retorna `(procesados_ok, omitidos, errores)`.
    """
    ok_count = 0
    skip_count = 0
    err_count = 0
    moved_records: List[Dict[str, str]] = []
    total = len(plan)

    for idx, item in enumerate(plan):
        if cancel_event and cancel_event.is_set():
            break
        if progress_cb:
            progress_cb(idx + 1, total, f"{'Moviendo' if operation == 'move' else 'Copiando'} {item.target_filename}...")

        if not item.target_full_path or item.status.startswith("Error"):
            skip_count += 1
            continue

        try:
            src_abs = os.path.abspath(item.source_path)
            dst_abs = os.path.abspath(item.target_full_path)
            if os.path.normcase(src_abs) == os.path.normcase(dst_abs):
                skip_count += 1
                continue
            os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
            final_dst = unique_dest_path(dst_abs)
            if operation == "move":
                shutil.move(src_abs, final_dst)
                moved_records.append({"from": src_abs, "to": final_dst})
            else:
                shutil.copy2(src_abs, final_dst)
            ok_count += 1
        except Exception:
            err_count += 1

    if operation == "move" and undo_log_path and moved_records:
        try:
            with open(undo_log_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "timestamp": datetime.datetime.now().isoformat(),
                        "moved": moved_records,
                    },
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
        except Exception:
            pass

    return ok_count, skip_count, err_count


def undo_last_organization(undo_log_path: str) -> Tuple[int, int]:
    """Revierte el último ordenamiento en modo Mover usando el manifiesto JSON."""
    if not undo_log_path or not os.path.isfile(undo_log_path):
        return 0, 0
    with open(undo_log_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    moved = data.get("moved", [])
    restored = 0
    errors = 0
    for rec in reversed(moved):
        src_now = rec.get("to", "")
        orig = rec.get("from", "")
        if src_now and orig and os.path.isfile(src_now):
            try:
                os.makedirs(os.path.dirname(orig), exist_ok=True)
                shutil.move(src_now, orig)
                restored += 1
            except Exception:
                errors += 1
    try:
        os.remove(undo_log_path)
    except Exception:
        pass
    return restored, errors


def export_plan_csv(plan: Sequence[OrganizePlanItem], csv_path: str) -> None:
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([
            "Archivo Origen", "Ruta Relativa", "Paginas", "Tamano",
            "Dato Detectado", "Subcarpeta Destino", "Nombre Final",
            "Ruta Final", "Estado",
        ])
        for it in plan:
            w.writerow([
                it.source_path,
                it.rel_source,
                it.page_count,
                format_size(it.size_bytes),
                it.detected_info,
                it.target_subfolder,
                it.target_filename,
                it.target_full_path,
                it.status,
            ])


# ==============================================================================
# DIAGNÓSTICO INTELIGENTE DE TIPO DE PDF, PROPUESTA DE ORDEN Y RENOMBRADO
# ==============================================================================
SMART_TEMPLATE_TOKENS: List[Tuple[str, str]] = [
    ("{TIPO}", "Tipo corto (ACTA, FICHA, FACTURA...)"),
    ("{TIPO_CARPETA}", "Carpeta del tipo documental"),
    ("{FECHA}", "Fecha YYYY-MM-DD"),
    ("{ANIO}", "Año (YYYY)"),
    ("{MES}", "Mes (01_Enero...)"),
    ("{MES_NUM}", "Mes numérico (01..12)"),
    ("{NUMERO}", "N° de documento / serie"),
    ("{DNI}", "DNI (8 dígitos)"),
    ("{RUC}", "RUC (11 dígitos)"),
    ("{COD_PAT}", "Código Patrimonial (12 dígitos)"),
    ("{COD_INT}", "Código Interno"),
    ("{BIEN}", "Denominación / Nombre del Bien"),
    ("{QR}", "Código QR o Barras"),
    ("{OFICINA}", "Oficina / Área / Dependencia"),
    ("{RESPONSABLE}", "Responsable / Persona"),
    ("{TITULO}", "Primera línea / Título"),
    ("{PAGS}", "Cantidad de páginas (ej. 3p)"),
    ("{NATURALEZA}", "Escaneados / Digitales"),
    ("{ORIGINAL}", "Nombre original del archivo"),
    ("{CONTADOR}", "Correlativo (001, 002...)"),
]

# (tipo_carpeta, tipo_corto, [(palabra_o_frase, peso), ...])
DOCUMENT_TYPE_PROFILES: List[Tuple[str, str, List[Tuple[str, int]]]] = [
    ("Margesis", "MARGESI", [
        ("margesi de bienes", 12), ("margesi patrimonial", 11),
        ("margesi muebles", 10), ("margesi inmuebles", 10),
        ("margesi de activos", 10), ("registro margesi", 10),
        ("reporte margesi", 10), ("margesi", 8),
    ]),
    ("Fichas_Levantamiento", "LEVANTAMIENTO", [
        ("ficha de levantamiento", 12), ("levantamiento de informacion", 11),
        ("levantamiento de inventario", 11), ("ficha de toma de inventario", 11),
        ("ficha de inventario", 10), ("ficha de verificacion", 9),
        ("ficha de registro patrimonial", 9), ("toma de inventario", 7),
        ("ficha patrimonial", 7),
    ]),
    ("Actas_Asignacion", "ASIGNACION", [
        ("acta de asignacion", 12), ("actas de asignacion", 12),
        ("asignacion en uso", 11), ("asignacion de bienes", 10),
        ("ficha de asignacion", 10), ("cargo de asignacion", 10),
        ("hoja de asignacion", 10), ("constancia de asignacion", 10),
        ("cargo personal de bienes", 9), ("cargo personal", 7),
    ]),
    ("Actas_Entrega_Recepcion", "ACTA", [
        ("acta de entrega y recepcion", 12), ("acta de entrega", 10),
        ("acta de recepcion", 10), ("acta de conformidad", 10),
        ("acta de transferencia", 10), ("acta de devolucion", 10),
        ("acta de desplazamiento", 10), ("entrega y recepcion", 8),
        ("entrega de cargo", 8), ("constancia de entrega", 8),
        ("cargo de entrega", 7),
    ]),
    ("Actas_Baja_Saneamiento", "BAJA", [
        ("acta de baja", 12), ("baja de bienes", 11), ("baja patrimonial", 11),
        ("acta de saneamiento", 11), ("saneamiento de bienes", 10),
        ("saneamiento patrimonial", 10), ("acta de disposicion", 10),
        ("acta de donacion", 10), ("acta de destruccion", 10),
        ("bienes sobrantes", 8), ("bienes faltantes", 8),
    ]),
    ("Pecosas_y_NEA", "PECOSA", [
        ("pedido comprobante de salida", 12), ("pecosa", 10),
        ("nota de entrada a almacen", 12), ("nota de entrada", 9),
        ("n.e.a", 8), ("nea", 7), ("kardex", 6),
    ]),
    ("Guias_de_Remision", "GUIA", [
        ("guia de remision", 10), ("punto de partida", 5),
        ("punto de llegada", 5), ("transportista", 4),
    ]),
    ("Facturas", "FACTURA", [
        ("factura electronica", 10), ("factura", 7),
        ("igv", 4), ("importe total", 4), ("valor venta", 4),
    ]),
    ("Boletas_de_Venta", "BOLETA", [
        ("boleta de venta", 10), ("boleta electronica", 10), ("boleta", 5),
    ]),
    ("Ordenes_Compra_Servicio", "ORDEN", [
        ("orden de compra", 10), ("orden de servicio", 10),
        ("o/c", 6), ("o/s", 6), ("siaf", 5), ("cuadro comparativo", 6),
    ]),
    ("Resoluciones", "RESOLUCION", [
        ("resolucion directoral", 10), ("resolucion gerencial", 10),
        ("resolucion administrativa", 10), ("resolucion de alcaldia", 10),
        ("resolucion jefatural", 10), ("se resuelve", 7),
        ("articulo primero", 6), ("resolucion", 5),
    ]),
    ("Oficios", "OFICIO", [
        ("oficio multiple", 10), ("oficio n", 8),
        ("tengo el agrado", 6), ("es grato dirigirme", 6), ("oficio", 5),
    ]),
    ("Memorandos", "MEMO", [
        ("memorando multiple", 10), ("memorandum", 8), ("memorando", 8),
    ]),
    ("Informes", "INFORME", [
        ("informe tecnico", 10), ("informe n", 7),
        ("conclusiones", 4), ("recomendaciones", 4), ("informe", 5),
    ]),
    ("Contratos_Convenios", "CONTRATO", [
        ("contrato n", 8), ("adenda", 8), ("convenio", 7),
        ("clausula primera", 6), ("contrato", 5),
    ]),
    ("Legajo_Personal_DNI", "LEGAJO", [
        ("documento nacional de identidad", 10), ("reniec", 8),
        ("constancia de trabajo", 8), ("boleta de pago", 8),
        ("curriculum", 7), ("legajo", 7), ("planilla", 5),
    ]),
]


@dataclass
class DocumentProfile:
    """Perfil analítico completo de un PDF escaneado o digital."""
    source_path: str
    rel_source: str
    filename: str
    page_count: int
    size_bytes: int
    pdf_nature: str  # "Escaneado (sin texto)" | "Digital / Buscable" | "Mixto"
    doc_type: str
    doc_type_short: str
    confidence: int  # 0..100
    fields: Dict[str, str] = field(default_factory=dict)
    is_duplicate: bool = False
    duplicate_of: str = ""
    sha256: str = ""
    dhash: Optional[int] = None
    db_enriched: bool = False
    ocr_snippet: str = ""
    first_page_thumb: Optional[bytes] = None


@dataclass
class OrderProposal:
    """Propuesta automática de estructura de carpetas y renombrado inteligente."""
    id: str
    title: str
    score: int  # 0..100
    reason: str
    folder_template: str
    name_template: str


@dataclass
class FolderDiagnosis:
    """Diagnóstico global de una carpeta de PDFs y sus propuestas de orden."""
    source_dir: str
    total_pdfs: int
    scanned_count: int
    digital_count: int
    mixed_count: int
    duplicate_count: int
    db_enriched_count: int
    type_counts: Dict[str, int]
    field_coverage: Dict[str, float]
    insights: List[str]
    proposals: List[OrderProposal]
    profiles: List[DocumentProfile]


class _AcontarDbLookup:
    """Búsqueda opcional y en solo-lectura en la BD SQLite activa de ACONTAR."""

    def __init__(self):
        self.by_dni: Dict[str, Tuple[str, str]] = {}                # dni -> (nombre, oficina)
        self.by_cod_pat: Dict[str, Tuple[str, str, str, str]] = {}  # cod_pat -> (cod_int, oficina, responsable, bien)
        self.by_cod_int: Dict[str, Tuple[str, str, str, str]] = {}  # cod_int -> (cod_pat, oficina, responsable, bien)
        self.loaded = False
        self._load()

    def _find_db_path(self) -> Optional[str]:
        try:
            from utils.project_manager import ProjectManager
            p = ProjectManager().get_active_db_path()
            if p and os.path.isfile(p):
                return p
        except Exception:
            pass
        fallback = Path(__file__).resolve().parent / "db" / "orap2022.db"
        return str(fallback) if fallback.is_file() else None

    def _load(self):
        db_path = self._find_db_path()
        if not db_path:
            return
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            cur = conn.cursor()
            tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}

            # Mapa de ubicaciones -> oficina
            loc_map: Dict[str, str] = {}
            if "locations" in tables:
                cols = {r[1] for r in cur.execute("PRAGMA table_info(locations)")}
                of_col = "oficina" if "oficina" in cols else ("area" if "area" in cols else None)
                id_col = "codigo_ubicacion" if "codigo_ubicacion" in cols else ("id" if "id" in cols else None)
                if of_col and id_col:
                    for rid, ofi in cur.execute(f"SELECT {id_col}, {of_col} FROM locations"):
                        if rid is not None and ofi:
                            loc_map[str(rid).strip()] = str(ofi).strip()

            # Mapa de personal (DNI -> nombre)
            pers_map: Dict[str, str] = {}
            if "personnel" in tables:
                cols = {r[1] for r in cur.execute("PRAGMA table_info(personnel)")}
                if "dni" in cols:
                    name_expr = "nombre_completo" if "nombre_completo" in cols else (
                        "nombres" if "nombres" in cols else None
                    )
                    if name_expr:
                        for dni, nom in cur.execute(f"SELECT dni, {name_expr} FROM personnel"):
                            d = re.sub(r"\D", "", str(dni or ""))
                            if len(d) == 8 and nom:
                                pers_map[d] = str(nom).strip()
                                self.by_dni[d] = (str(nom).strip(), "")

            # Registros de inventario
            rec_tbl = "inventory_records" if "inventory_records" in tables else ("assets" if "assets" in tables else None)
            if rec_tbl:
                cols = {r[1] for r in cur.execute(f"PRAGMA table_info({rec_tbl})")}
                c_pat = "codigo_patrimonial" if "codigo_patrimonial" in cols else None
                c_int = "codigo_interno" if "codigo_interno" in cols else None
                c_ubi = "codigo_ubicacion_final" if "codigo_ubicacion_final" in cols else (
                    "codigo_ubicacion_inicial" if "codigo_ubicacion_inicial" in cols else None
                )
                c_per = "codigo_personal" if "codigo_personal" in cols else None
                c_den = "denominacion" if "denominacion" in cols else ("descripcion" if "descripcion" in cols else None)
                if c_pat and c_int:
                    sel = [c_pat, c_int, c_ubi or "''", c_per or "''", c_den or "''"]
                    for pat, cint, ubi, per, den in cur.execute(f"SELECT {', '.join(sel)} FROM {rec_tbl}"):
                        pat_s = str(pat or "").strip()
                        int_s = str(cint or "").strip()
                        ofi_s = loc_map.get(str(ubi or "").strip(), "")
                        per_d = re.sub(r"\D", "", str(per or ""))
                        resp_s = pers_map.get(per_d, "")
                        den_s = re.sub(r"\s+", " ", str(den or "")).strip()
                        if pat_s:
                            self.by_cod_pat[pat_s] = (int_s, ofi_s, resp_s, den_s)
                        if int_s:
                            self.by_cod_int[int_s] = (pat_s, ofi_s, resp_s, den_s)
                        if len(per_d) == 8 and ofi_s:
                            prev_nom = self.by_dni.get(per_d, (resp_s, ""))[0] or resp_s
                            self.by_dni[per_d] = (prev_nom, ofi_s)
            conn.close()
            self.loaded = bool(self.by_dni or self.by_cod_pat or self.by_cod_int)
        except Exception:
            self.loaded = False


def _detect_document_type(text: str, filename: str) -> Tuple[str, str, int]:
    """Clasifica el tipo de documento (insensible a tildes y saltos de línea) y devuelve `(tipo_carpeta, tipo_corto, confianza_0_100)`."""
    fname_clean = re.sub(r"[_\-]+", " ", Path(filename or "").stem)
    low_name = re.sub(r"\s+", " ", _strip_accents(fname_clean)).strip()
    low_text = re.sub(r"\s+", " ", _strip_accents(text or "")).strip()
    # Dar mayor peso a las primeras líneas (encabezado del documento)
    head = low_text[:450]

    best_type = "Documentos_Generales"
    best_short = "DOC"
    best_score = 0

    for folder_type, short_code, cues in DOCUMENT_TYPE_PROFILES:
        score = 0
        for phrase, weight in cues:
            phrase_norm = re.sub(r"\s+", " ", _strip_accents(phrase)).strip()
            if _keyword_in_normalized(phrase_norm, low_name):
                score += weight + 4
            if _keyword_in_normalized(phrase_norm, head):
                score += weight + 3
            elif _keyword_in_normalized(phrase_norm, low_text):
                score += weight
        if score > best_score:
            best_score = score
            best_type = folder_type
            best_short = short_code

    if best_score == 0:
        return "Documentos_Generales", "DOC", 20
    conf = min(99, max(35, int(30 + best_score * 4.5)))
    return best_type, best_short, conf


def _extract_structured_fields(
    text: str,
    filename: str,
    pdf_path: str,
    page_count: int,
    qr_value: str,
    doc_type: str,
    doc_type_short: str,
    pdf_nature: str,
    db_lookup: Optional[_AcontarDbLookup] = None,
) -> Tuple[Dict[str, str], bool]:
    """Extrae campos estructurados del texto OCR/digital + nombre + QR + BD opcional."""
    combined = f"{text or ''}\n{filename}"
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in (text or "").splitlines() if ln.strip()]

    # Fecha (DD/MM/YYYY o YYYY-MM-DD)
    fecha_iso = ""
    anio = ""
    mes = ""
    mes_num = ""
    m_dmy = re.search(r"\b(\d{1,2})[/\-\.](\d{1,2})[/\-\.](20\d{2})\b", combined)
    if m_dmy:
        dd, mm_i, yy = int(m_dmy.group(1)), int(m_dmy.group(2)), m_dmy.group(3)
        if 1 <= mm_i <= 12 and 1 <= dd <= 31:
            fecha_iso = f"{yy}-{mm_i:02d}-{dd:02d}"
            anio, mes, mes_num = yy, MONTH_NAMES_ES[mm_i], f"{mm_i:02d}"
    if not fecha_iso:
        m_ymd = re.search(r"\b(20\d{2})[/\-\.](\d{1,2})[/\-\.](\d{1,2})\b", combined)
        if m_ymd:
            yy, mm_i, dd = m_ymd.group(1), int(m_ymd.group(2)), int(m_ymd.group(3))
            if 1 <= mm_i <= 12 and 1 <= dd <= 31:
                fecha_iso = f"{yy}-{mm_i:02d}-{dd:02d}"
                anio, mes, mes_num = yy, MONTH_NAMES_ES[mm_i], f"{mm_i:02d}"
    if not anio:
        dt = datetime.datetime.fromtimestamp(os.path.getmtime(pdf_path))
        anio = str(dt.year)
        mes = MONTH_NAMES_ES.get(dt.month, f"{dt.month:02d}")
        mes_num = f"{dt.month:02d}"

    # N° de documento / serie-correlativo
    numero = ""
    m_num = re.search(
        r"(?:N[°ºo\.]?\s*[:\-]?\s*)([A-Z]{0,3}\d{1,6}(?:[\-/]\d{1,6})?(?:[\-/]20\d{2})?)",
        text or "",
        re.IGNORECASE,
    )
    if m_num:
        numero = m_num.group(1).strip()
    if not numero:
        m_ser = re.search(r"\b([FB]\d{3}[\-]\d{1,8})\b", combined, re.IGNORECASE)
        if m_ser:
            numero = m_ser.group(1).upper()

    # Código Patrimonial (12 dígitos), RUC (11 dígitos), DNI (8 dígitos), Código Interno
    m_pat = re.search(r"\b(\d{12})\b", combined)
    cod_pat = m_pat.group(1) if m_pat else ""

    m_ruc = re.search(r"\b((?:10|20)\d{9})\b", combined)
    ruc = m_ruc.group(1) if m_ruc else ""

    dni = ""
    m_dni_lbl = re.search(r"D\.?N\.?I\.?[\s:\.\-#]*(\d{8})\b", combined, re.IGNORECASE)
    if m_dni_lbl:
        dni = m_dni_lbl.group(1)
    else:
        for cand in re.findall(r"\b(\d{8})\b", combined):
            if cand != cod_pat[:8] and cand != ruc[:8]:
                dni = cand
                break

    cod_int = ""
    m_int = re.search(r"C[OÓ]D[\.\s\-]*INT[\.\s:\-]*([A-Za-z0-9\-]{2,14})", combined, re.IGNORECASE)
    if m_int:
        cod_int = m_int.group(1).strip()

    # Oficina / Dependencia / Área (extractor robusto con limpieza de columnas adyacentes)
    oficina = extract_office_name(text or "", filename=filename)

    # Responsable / Usuario / Señor(a)
    responsable = ""
    m_resp = re.search(
        r"(?:RESPONSABLE|USUARIO|ASIGNADO\s+A|APELLIDOS\s+Y\s+NOMBRES|SE[ÑN]OR(?:\(A\))?)\s*[:\-]\s*([A-ZÁÉÍÓÚÑa-záéíóúñ\s,\.]{4,45})",
        text or "",
        re.IGNORECASE,
    )
    if m_resp:
        responsable = re.sub(r"\s+", " ", m_resp.group(1)).strip(" .:-,")

    # Denominación / Nombre del Bien
    bien = ""
    m_bien = re.search(
        r"(?:DENOMINACI[ÓO]N|DESCRIPCI[ÓO]N\s+DEL\s+BIEN|NOMBRE\s+DEL\s+BIEN|DESCRIPCI[ÓO]N|BIEN|EQUIPO)\s*[:\-]\s*([^\n\r\|]{3,55})",
        text or "",
        re.IGNORECASE,
    )
    if m_bien:
        bien = re.sub(r"\s+", " ", m_bien.group(1)).strip(" .:-")

    # Enriquecimiento opcional con BD activa de ACONTAR
    enriched = False
    if db_lookup and db_lookup.loaded:
        if cod_pat and cod_pat in db_lookup.by_cod_pat:
            db_int, db_ofi, db_resp, db_den = db_lookup.by_cod_pat[cod_pat]
            if db_int and not cod_int:
                cod_int = db_int
                enriched = True
            if db_ofi:
                oficina = db_ofi
                enriched = True
            if db_resp:
                responsable = db_resp
                enriched = True
            if db_den:
                bien = db_den
                enriched = True
        elif cod_int and cod_int in db_lookup.by_cod_int:
            db_pat, db_ofi, db_resp, db_den = db_lookup.by_cod_int[cod_int]
            if db_pat and not cod_pat:
                cod_pat = db_pat
                enriched = True
            if db_ofi:
                oficina = db_ofi
                enriched = True
            if db_resp:
                responsable = db_resp
                enriched = True
            if db_den:
                bien = db_den
                enriched = True
        if dni and dni in db_lookup.by_dni:
            db_nom, db_ofi = db_lookup.by_dni[dni]
            if db_nom:
                responsable = db_nom
                enriched = True
            if db_ofi and not oficina:
                oficina = db_ofi
                enriched = True

    # Título inteligente (filtra membretes "Año del...", "República del Perú", etc. y une títulos de 2 líneas)
    titulo, _t_conf, _t_why = extract_smart_document_title(text or "")
    if not titulo:
        for ln in lines[:6]:
            cleaned = _clean_title_text(ln, max_len=64)
            if len(cleaned) >= 5 and not _is_boilerplate_line(cleaned):
                titulo = cleaned
                break

    nat_folder = "Digitales" if "Digital" in pdf_nature else "Escaneados"
    fields = {
        "TIPO": doc_type_short,
        "TIPO_CARPETA": doc_type,
        "FECHA": fecha_iso,
        "ANIO": anio,
        "MES": mes,
        "MES_NUM": mes_num,
        "NUMERO": numero,
        "DNI": dni,
        "RUC": ruc,
        "COD_PAT": cod_pat,
        "COD_INT": cod_int,
        "BIEN": bien,
        "QR": qr_value,
        "OFICINA": oficina,
        "RESPONSABLE": responsable,
        "TITULO": titulo,
        "PAGS": f"{page_count}p",
        "NATURALEZA": nat_folder,
        "ORIGINAL": Path(filename).stem,
    }
    return fields, enriched


def render_smart_template(
    template_str: str,
    fields: Dict[str, str],
    counter_idx: int = 1,
    is_path: bool = False,
) -> str:
    """
    Evalúa una plantilla con tokens `{TIPO}`, `{FECHA}`, `{DNI}`, etc., limpiando
    automáticamente separadores sobrantes cuando algún token está vacío.
    """
    tpl = (template_str or "").strip()
    if not tpl:
        return ""

    values = dict(fields)
    values["CONTADOR"] = f"{counter_idx:03d}"

    def _replace_segment(seg: str) -> str:
        def _sub(m):
            key = m.group(1).upper()
            raw_v = values.get(key, "")
            if not raw_v:
                return ""
            max_seg = 76 if key in ("TITULO", "BIEN") else 42
            return sanitize_path_segment(raw_v, fallback="", max_len=max_seg).replace(" ", "_")

        out = re.sub(r"\{([A-Za-z0-9_]+)\}", _sub, seg)
        # Limpiar separadores repetidos o colgantes cuando faltó algún dato
        out = re.sub(r"[_\-\s]{2,}", "_", out)
        out = out.strip(" _-.")
        return sanitize_path_segment(out, fallback="", max_len=110)

    if is_path:
        raw_parts = re.split(r"[/\\]+", tpl)
        clean_parts = [_replace_segment(p) for p in raw_parts]
        clean_parts = [p for p in clean_parts if p]
        return os.path.join(*clean_parts) if clean_parts else "Sin_Clasificar"

    result = _replace_segment(tpl)
    if not result:
        orig = sanitize_path_segment(values.get("ORIGINAL", ""), fallback=f"Documento_{counter_idx:03d}")
        result = orig
    return result


def diagnose_and_propose_order(
    source_dir: str,
    recursive: bool = True,
    use_ocr: bool = True,
    enrich_with_acontar_db: bool = True,
    detect_visual_dups: bool = False,
    fast_mode: bool = True,
    scan_qr: bool = False,
    generate_thumbs: bool = False,
    use_cache: bool = True,
    workers: int = 0,
    cache_path: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> FolderDiagnosis:
    """
    Analiza todos los PDFs de una carpeta, determina su naturaleza (escaneado vs digital),
    clasifica su tipo documental, extrae sus campos clave y propone automáticamente
    los mejores esquemas de subcarpetas y renombrado inteligente según los datos hallados.

    Optimizado con procesamiento paralelo multi-hilo, caché OCR SQLite, OCR GRAY8 rápido
    y miniaturas/QR bajo demanda.
    """
    pdf_files = list_pdfs_in_folder(source_dir, recursive=recursive)
    db_lookup = _AcontarDbLookup() if enrich_with_acontar_db else None

    total = len(pdf_files)
    max_workers = workers if workers > 0 else (min(6, max(2, os.cpu_count() or 4)) if fast_mode else 1)
    owns_cache = bool(use_cache and cache_path)
    cache_obj = _PdfOcrCache(cache_path) if owns_cache else (_GLOBAL_OCR_CACHE if use_cache else None)
    need_img = detect_visual_dups or scan_qr or generate_thumbs

    if progress_cb and total > 0:
        progress_cb(0, total, f"Verificando archivos y duplicados exactos ({total} PDFs)...")
    stats_list, dup_of_by_idx, sha_by_idx = _precompute_exact_duplicates(
        pdf_files, detect_exact_dups=True, workers=max_workers
    )

    prog_lock = threading.Lock()
    done_counter = [0]

    def _diag_one(idx: int) -> Optional[DocumentProfile]:
        if cancel_event and cancel_event.is_set():
            return None
        pdf_path = pdf_files[idx]
        fname = os.path.basename(pdf_path)
        rel_src = os.path.relpath(pdf_path, source_dir)
        size_b, mtime_ns = stats_list[idx]
        sha = sha_by_idx.get(idx, "")
        dup_of = dup_of_by_idx.get(idx, "")
        is_dup = bool(dup_of)

        try:
            full_text, page_count, nature, first_img = _fast_extract_pdf_info(
                pdf_path=pdf_path,
                file_size=size_b,
                mtime_ns=mtime_ns,
                use_ocr=(use_ocr and not is_dup),
                fast_mode=fast_mode,
                need_first_image=(need_img and not is_dup),
                use_cache=use_cache,
                rules_for_early_exit=None,
                filename_for_early_exit=fname,
                cache_obj=cache_obj,
            )

            dhash_val = compute_dhash(first_img) if (not is_dup and detect_visual_dups and first_img is not None) else None
            qr_codes = decode_codes_from_pil(first_img) if (scan_qr and first_img is not None) else []
            qr_val = qr_codes[0][1] if qr_codes else ""

            doc_type, doc_short, conf = _detect_document_type(full_text, fname)
            fields, enriched = _extract_structured_fields(
                text=full_text,
                filename=fname,
                pdf_path=pdf_path,
                page_count=page_count,
                qr_value=qr_val,
                doc_type=doc_type,
                doc_type_short=doc_short,
                pdf_nature=nature,
                db_lookup=db_lookup,
            )
            snippet = re.sub(r"\s+", " ", full_text)[:120].strip()
            thumb = _make_thumb_jpeg(first_img, max_px=260) if (generate_thumbs and first_img is not None) else None
            prof = DocumentProfile(
                source_path=pdf_path,
                rel_source=rel_src,
                filename=fname,
                page_count=page_count,
                size_bytes=size_b,
                pdf_nature=nature,
                doc_type=doc_type,
                doc_type_short=doc_short,
                confidence=conf,
                fields=fields,
                is_duplicate=is_dup,
                duplicate_of=dup_of,
                sha256=sha,
                dhash=dhash_val,
                db_enriched=enriched,
                ocr_snippet=snippet,
                first_page_thumb=thumb,
            )
        except Exception as e:
            prof = DocumentProfile(
                source_path=pdf_path,
                rel_source=rel_src,
                filename=fname,
                page_count=0,
                size_bytes=0,
                pdf_nature="Error",
                doc_type="Error_Lectura",
                doc_type_short="ERR",
                confidence=0,
                fields={"ORIGINAL": Path(fname).stem, "TIPO": "ERR", "TIPO_CARPETA": "Error_Lectura"},
                ocr_snippet=str(e),
            )

        with prog_lock:
            done_counter[0] += 1
            cur_done = done_counter[0]
            if progress_cb and (cur_done == total or cur_done == 1 or cur_done % max(1, min(10, total // 40 + 1)) == 0):
                progress_cb(cur_done, total, f"Diagnosticando {fname} ({cur_done}/{total})...")
        return prof

    try:
        raw_profiles: List[Optional[DocumentProfile]] = [None] * total
        if max_workers > 1 and total > 1:
            with ThreadPoolExecutor(max_workers=min(max_workers, total)) as ex:
                futures = {ex.submit(_diag_one, idx): idx for idx in range(total)}
                for fut in as_completed(futures):
                    raw_profiles[futures[fut]] = fut.result()
        else:
            for idx in range(total):
                if cancel_event and cancel_event.is_set():
                    break
                raw_profiles[idx] = _diag_one(idx)
    finally:
        if owns_cache and cache_obj is not None:
            cache_obj.close()

    profiles: List[DocumentProfile] = [p for p in raw_profiles if p is not None]

    # Detección determinística de duplicados visuales (dHash) en orden original
    if detect_visual_dups:
        seen_dhash: List[Tuple[int, str]] = []
        for p in profiles:
            if not p.is_duplicate and p.dhash is not None:
                for ph, pn in seen_dhash:
                    if hamming_distance(p.dhash, ph) <= 4:
                        p.is_duplicate = True
                        p.duplicate_of = f"{pn} (visual)"
                        break
                if not p.is_duplicate:
                    seen_dhash.append((p.dhash, p.filename))

    # Estadísticas globales y cobertura de campos
    n = max(1, len(profiles))
    scanned_c = sum(1 for p in profiles if "Escaneado" in p.pdf_nature)
    digital_c = sum(1 for p in profiles if "Digital" in p.pdf_nature)
    mixed_c = sum(1 for p in profiles if p.pdf_nature == "Mixto")
    dup_c = sum(1 for p in profiles if p.is_duplicate)
    db_c = sum(1 for p in profiles if p.db_enriched)

    type_counts: Dict[str, int] = {}
    for p in profiles:
        type_counts[p.doc_type] = type_counts.get(p.doc_type, 0) + 1
    type_counts = dict(sorted(type_counts.items(), key=lambda kv: kv[1], reverse=True))

    tracked = ["FECHA", "NUMERO", "DNI", "RUC", "COD_PAT", "COD_INT", "QR", "OFICINA", "RESPONSABLE"]
    cov: Dict[str, float] = {}
    for k in tracked:
        cnt = sum(1 for p in profiles if p.fields.get(k))
        cov[k] = round((cnt / n) * 100.0, 1)

    classified_pct = round(
        (sum(1 for p in profiles if p.doc_type != "Documentos_Generales") / n) * 100.0, 1
    )

    # Generar insights legibles
    insights: List[str] = []
    if profiles:
        top_types = ", ".join(f"{k} ({v})" for k, v in list(type_counts.items())[:4])
        insights.append(f"Tipos detectados: {top_types}.")
        if scanned_c > 0:
            insights.append(
                f"{scanned_c} de {len(profiles)} PDF(s) son escaneados sin capa de texto "
                f"(puedes hacerlos buscables en la Pestaña 3)."
            )
        if dup_c > 0:
            insights.append(f"Se detectaron {dup_c} PDF(s) duplicado(s) → recomendado aislarlos en _DUPLICADOS.")
        if db_c > 0:
            insights.append(f"{db_c} PDF(s) fueron enriquecidos automáticamente con la BD de ACONTAR.")
        strong_fields = [f"{k} ({v:.0f}%)" for k, v in cov.items() if v >= 35.0]
        if strong_fields:
            insights.append("Campos más presentes: " + ", ".join(strong_fields) + ".")

    # Construir propuestas de orden y renombrado según lo que realmente existe en la carpeta
    proposals: List[OrderProposal] = []

    # Propuesta A: Por Año / Mes / Tipo Documental (fuerte si hay fechas y tipos)
    score_a = int(min(98, 45 + classified_pct * 0.30 + cov["FECHA"] * 0.25))
    name_parts_a = ["{FECHA}" if cov["FECHA"] >= 30 else "{ANIO}-{MES_NUM}", "{TIPO}"]
    if cov["NUMERO"] >= 25:
        name_parts_a.append("{NUMERO}")
    if cov["DNI"] >= 25:
        name_parts_a.append("{DNI}")
    elif cov["RUC"] >= 25:
        name_parts_a.append("{RUC}")
    elif cov["COD_PAT"] >= 25:
        name_parts_a.append("{COD_PAT}")
    else:
        name_parts_a.append("{ORIGINAL}")
    proposals.append(
        OrderProposal(
            id="chrono_type",
            title="Cronológico por Año / Mes / Tipo Documental",
            score=score_a,
            reason=f"{classified_pct:.0f}% clasificados por tipo y {cov['FECHA']:.0f}% con fecha detectada.",
            folder_template="{ANIO}/{MES}/{TIPO_CARPETA}",
            name_template="_".join(name_parts_a),
        )
    )

    # Propuesta B: Por Oficina / Responsable / Tipo (si hay oficinas o responsables)
    ofi_resp_cov = max(cov["OFICINA"], cov["RESPONSABLE"], cov["DNI"])
    if ofi_resp_cov >= 15.0:
        score_b = int(min(99, 40 + ofi_resp_cov * 0.45 + classified_pct * 0.20))
        folder_b = "{OFICINA}/{TIPO_CARPETA}" if cov["OFICINA"] >= 25 else "{TIPO_CARPETA}/{RESPONSABLE}"
        name_b = "{TIPO}_{RESPONSABLE}_{DNI}_{FECHA}" if cov["RESPONSABLE"] >= 20 else "{TIPO}_{DNI}_{FECHA}_{NUMERO}"
        proposals.append(
            OrderProposal(
                id="office_person",
                title="Por Oficina / Responsable y Tipo (Ideal Inventario / Legajos)",
                score=score_b,
                reason=f"Oficina: {cov['OFICINA']:.0f}%, Responsable: {cov['RESPONSABLE']:.0f}%, DNI: {cov['DNI']:.0f}%.",
                folder_template=folder_b,
                name_template=name_b,
            )
        )

    # Propuesta C: Por Código Patrimonial / QR (si hay códigos QR o patrimoniales)
    pat_qr_cov = max(cov["COD_PAT"], cov["COD_INT"], cov["QR"])
    if pat_qr_cov >= 15.0:
        score_c = int(min(99, 42 + pat_qr_cov * 0.50))
        key_tok = "{QR}" if cov["QR"] >= cov["COD_PAT"] else "{COD_PAT}"
        proposals.append(
            OrderProposal(
                id="patrimonial_qr",
                title="Por Tipo Documental y Código Patrimonial / QR",
                score=score_c,
                reason=f"QR: {cov['QR']:.0f}%, Cód. Patrimonial: {cov['COD_PAT']:.0f}%, Cód. Interno: {cov['COD_INT']:.0f}%.",
                folder_template="{TIPO_CARPETA}/{ANIO}",
                name_template=f"{key_tok}_{{TIPO}}_{{FECHA}}",
            )
        )

    # Propuesta D: Por Tipo Documental y Naturaleza (Escaneados vs Digitales)
    if scanned_c > 0 and digital_c > 0:
        proposals.append(
            OrderProposal(
                id="nature_type",
                title="Separar Escaneados vs Digitales y luego por Tipo",
                score=72,
                reason=f"Mezcla detectada: {scanned_c} escaneados y {digital_c} digitales.",
                folder_template="{NATURALEZA}/{TIPO_CARPETA}",
                name_template="{TIPO}_{FECHA}_{NUMERO}_{ORIGINAL}",
            )
        )

    # Propuesta E: Solo Renombrado Inteligente (sin crear subcarpetas)
    proposals.append(
        OrderProposal(
            id="rename_only",
            title="Solo Renombrado Inteligente (Mantener en misma carpeta)",
            score=60,
            reason="Renombra cada PDF según sus datos sin moverlo a subcarpetas.",
            folder_template="",
            name_template="_".join(name_parts_a),
        )
    )

    proposals.sort(key=lambda pr: pr.score, reverse=True)

    return FolderDiagnosis(
        source_dir=source_dir,
        total_pdfs=len(profiles),
        scanned_count=scanned_c,
        digital_count=digital_c,
        mixed_count=mixed_c,
        duplicate_count=dup_c,
        db_enriched_count=db_c,
        type_counts=type_counts,
        field_coverage=cov,
        insights=insights,
        proposals=proposals,
        profiles=profiles,
    )


def build_plan_from_profiles(
    profiles: Sequence[DocumentProfile],
    dest_dir: str,
    folder_template: str,
    name_template: str,
    in_place: bool = False,
    duplicate_action: str = "folder",  # "folder" (_DUPLICADOS) | "skip" | "keep"
) -> List[OrganizePlanItem]:
    """
    Construye (en milisegundos, sin repetir OCR) el plan final de carpetas y nombres
    inteligentes a partir de los `DocumentProfile` ya diagnosticados.
    """
    plan: List[OrganizePlanItem] = []
    reserved = set()

    for idx, prof in enumerate(profiles, start=1):
        if prof.pdf_nature == "Error":
            plan.append(
                OrganizePlanItem(
                    source_path=prof.source_path,
                    rel_source=prof.rel_source,
                    page_count=0,
                    size_bytes=0,
                    detected_info=prof.ocr_snippet,
                    target_subfolder="",
                    target_filename=prof.filename,
                    target_full_path="",
                    status=f"Error: {prof.ocr_snippet}",
                )
            )
            continue

        # Resumen compacto de campos detectados
        summary_bits = [f"{prof.doc_type_short} ({prof.confidence}%)"]
        for k in ("FECHA", "NUMERO", "DNI", "COD_PAT", "QR", "OFICINA", "RESPONSABLE"):
            v = prof.fields.get(k)
            if v:
                summary_bits.append(f"{k}:{v[:18]}")
        detected_str = " | ".join(summary_bits[:4])

        stem_new = render_smart_template(name_template, prof.fields, counter_idx=idx, is_path=False)
        final_name = f"{stem_new}.pdf" if not stem_new.lower().endswith(".pdf") else stem_new

        if prof.is_duplicate and duplicate_action == "skip":
            plan.append(
                OrganizePlanItem(
                    source_path=prof.source_path,
                    rel_source=prof.rel_source,
                    page_count=prof.page_count,
                    size_bytes=prof.size_bytes,
                    detected_info=detected_str,
                    target_subfolder="(Omitido)",
                    target_filename=prof.filename,
                    target_full_path="",
                    status=f"Duplicado de {prof.duplicate_of}",
                    is_duplicate=True,
                    sha256=prof.sha256,
                    dhash=prof.dhash,
                )
            )
            continue

        if in_place:
            sub = "(Misma carpeta)"
            target_dir = os.path.dirname(os.path.abspath(prof.source_path))
        elif prof.is_duplicate and duplicate_action == "folder":
            sub = "_DUPLICADOS"
            target_dir = os.path.join(dest_dir, sub)
        else:
            sub = render_smart_template(folder_template, prof.fields, counter_idx=idx, is_path=True) if folder_template.strip() else ""
            target_dir = os.path.join(dest_dir, sub) if sub else dest_dir
            if not sub:
                sub = "(Raíz destino)"

        candidate = os.path.join(target_dir, final_name)
        # Si es in-place y el nombre ya coincide exactamente con el origen, conservar sin agregar _2
        if os.path.normcase(os.path.abspath(candidate)) == os.path.normcase(os.path.abspath(prof.source_path)):
            full_target = os.path.abspath(prof.source_path)
            reserved.add(os.path.normcase(full_target))
            status_txt = "Sin cambios"
        else:
            full_target = unique_dest_path(candidate, reserved)
            status_txt = f"Duplicado de {prof.duplicate_of}" if prof.is_duplicate else (
                "Listo (+BD)" if prof.db_enriched else "Listo"
            )

        plan.append(
            OrganizePlanItem(
                source_path=prof.source_path,
                rel_source=prof.rel_source,
                page_count=prof.page_count,
                size_bytes=prof.size_bytes,
                detected_info=detected_str,
                target_subfolder=sub,
                target_filename=os.path.basename(full_target),
                target_full_path=full_target,
                status=status_txt,
                is_duplicate=prof.is_duplicate,
                sha256=prof.sha256,
                dhash=prof.dhash,
            )
        )

    return plan


# ==============================================================================
# UTILIDADES PARA PESTAÑA EXCLUSIVA DE RENOMBRADO + VISOR CON ZOOM
# ==============================================================================
RENAME_PRESETS: List[Tuple[str, str]] = [
    ("🧠 Título del Documento (Inteligente)", "{TITULO}"),
    ("🧠 Fecha + Título del Documento", "{FECHA}_{TITULO}"),
    ("Tipo + Título del Documento", "{TIPO}_{TITULO}"),
    ("Código Patrimonial + Bien", "{COD_PAT}_{BIEN}"),
    ("Cód. Interno + Cód. Patrimonial + Bien", "{COD_INT}_{COD_PAT}_{BIEN}"),
    ("Tipo + Código Patrimonial + Bien + Fecha", "{TIPO}_{COD_PAT}_{BIEN}_{FECHA}"),
    ("Tipo + Bien + Oficina", "{TIPO}_{BIEN}_{OFICINA}"),
    ("Fecha + Tipo + Número + DNI", "{FECHA}_{TIPO}_{NUMERO}_{DNI}"),
    ("Oficina + Responsable + DNI", "{OFICINA}_{RESPONSABLE}_{DNI}"),
    ("Código QR + Bien + Fecha", "{QR}_{BIEN}_{FECHA}"),
    ("Solo Nombre del Bien + Correlativo", "{BIEN}_{CONTADOR}"),
]


def build_per_document_name_proposals(
    profile: DocumentProfile,
    counter_idx: int = 1,
) -> List[Tuple[str, str]]:
    """
    Genera de 3 a 5 propuestas concretas de nombre `.pdf` específicas para un
    `DocumentProfile` según los datos realmente detectados en ese PDF.
    Retorna lista de `(etiqueta_corta, nombre_archivo_pdf)`.
    """
    f = profile.fields or {}
    candidates: List[Tuple[str, str]] = []
    seen_names = set()

    def _add(label: str, tpl: str):
        stem = render_smart_template(tpl, f, counter_idx=counter_idx, is_path=False)
        if not stem:
            return
        fname = f"{stem}.pdf"
        low = fname.lower()
        if low not in seen_names:
            seen_names.add(low)
            candidates.append((label, fname))

    if f.get("TITULO"):
        _add("Título Inteligente", "{TITULO}")
        if f.get("FECHA"):
            _add("Fecha + Título", "{FECHA}_{TITULO}")
    if f.get("COD_PAT") and f.get("BIEN"):
        _add("Patrimonial + Bien", "{COD_PAT}_{BIEN}")
    if f.get("COD_INT") and f.get("BIEN"):
        _add("Interno + Bien", "{COD_INT}_{BIEN}")
    if f.get("BIEN"):
        _add("Tipo + Bien", "{TIPO}_{BIEN}_{FECHA}")
    if f.get("QR"):
        _add("QR + Tipo", "{QR}_{BIEN}_{TIPO}")
    if f.get("FECHA") or f.get("NUMERO") or f.get("DNI"):
        _add("Fecha + Tipo + Dato", "{FECHA}_{TIPO}_{NUMERO}_{DNI}")
    if f.get("OFICINA") or f.get("RESPONSABLE"):
        _add("Oficina / Resp.", "{OFICINA}_{RESPONSABLE}_{TIPO}")
    if not candidates:
        _add("Original + Tipo", "{TIPO}_{ORIGINAL}")

    return candidates[:5]


def render_pdf_page_zoomed(
    pdf_path: str,
    page_index: int = 0,
    zoom_pct: float = 100.0,
    view_rotation: int = 0,
) -> Tuple[Optional[Image.Image], int]:
    """
    Renderiza una página de un PDF a alta nitidez según `zoom_pct` (35..400%)
    y rotación visual temporal (`0, 90, 180, 270`) para el visor interactivo.
    Retorna `(pil_image, total_paginas)`.
    """
    if not pdf_path or not os.path.isfile(pdf_path):
        return None, 0
    z = max(35.0, min(400.0, float(zoom_pct)))
    # Base 100% = 115 DPI (legible y rápido en pantallas Windows); 400% = 460 DPI (ultra nítido)
    dpi = (z / 100.0) * 115.0
    zoom_factor = dpi / 72.0

    with fitz.open(pdf_path) as doc:
        total = len(doc)
        if total == 0:
            return None, 0
        idx = max(0, min(total - 1, int(page_index)))
        page = doc[idx]
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom_factor, zoom_factor), alpha=False)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    rot = int(view_rotation) % 360
    if rot in (90, 180, 270):
        im = im.rotate(-rot, expand=True, fillcolor=(255, 255, 255))
    return im, total
