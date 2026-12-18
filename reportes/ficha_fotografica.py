#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generador de Fichas Fotográficas Individuales y Catálogos de Bienes en PDF
==========================================================================
Soporta 5 formatos corporativos en ReportLab (Color #E30613 o B/N):
1. `individual_full`    : Ficha Técnica Individual Completa (1 bien por hoja A4 vertical).
2. `individual_compact` : Ficha Individual Compacta (2 bienes por hoja A4 vertical).
3. `catalog_grid_4`     : Catálogo Visual en Tarjetas 2×2 (4 bienes por hoja A4 vertical).
4. `catalog_grid_6`     : Catálogo Visual Compacto 2×3 (6 bienes por hoja A4 vertical).
5. `catalog_list`       : Catálogo Tipo Listado Fotográfico (Tabla con Foto, A4 horizontal).

Características:
- Agrupación automática de múltiples fotografías por bien (sin duplicar bienes).
- Descarga automática opcional de fotos remotas desde el servidor con progreso y cancelación.
- Portada / Resumen ejecutivo opcional, código QR por bien, bloque de firmas,
  datos contables/valorización, datos de vehículo (automático) y salto de página por grupo.
- Salida en un PDF consolidado o en PDFs individuales (con subcarpetas opcionales por oficina).
"""

import hashlib
import io
import math
import os
import re
import sqlite3
import threading
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import qrcode
from PIL import Image, ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas

from utils.config_utils import ConfigUtils
from utils.pdf_utils import obtener_paleta_pdf


PHOTO_REPORT_FORMATS: List[Tuple[str, str]] = [
    ("individual_full", "📄 Ficha Individual Completa (1 bien / hoja A4)"),
    ("individual_compact", "📑 Ficha Individual Compacta (2 bienes / hoja A4)"),
    ("catalog_grid_4", "🖼️ Catálogo Visual Tarjetas 2×2 (4 bienes / hoja A4)"),
    ("catalog_grid_6", "🗂️ Catálogo Visual Compacto 2×3 (6 bienes / hoja A4)"),
    ("catalog_list", "📋 Catálogo Listado Fotográfico (Tabla A4 Horizontal)"),
]

GROUP_BY_OPTIONS: List[Tuple[str, str]] = [
    ("none", "Sin agrupación (orden actual)"),
    ("oficina", "Agrupar por Oficina (con encabezado)"),
    ("local", "Agrupar por Local / Sede"),
    ("responsable", "Agrupar por Responsable"),
]

IMAGE_FIT_OPTIONS: List[Tuple[str, str]] = [
    ("contain", "Completa sin recortar (Contain)"),
    ("cover", "Llenar recuadro — Recorte inteligente (Cover)"),
]

QR_PLACEMENT_OPTIONS: List[Tuple[str, str]] = [
    ("header_or_below", "En cabecera / junto a datos (sin tapar foto)"),
    ("corner_overlay", "En esquina de cada foto (máximo tamaño)"),
    ("strip_below", "Franja detallada debajo de cada foto"),
]

PAGE_ORIENTATION_OPTIONS: List[Tuple[str, str]] = [
    ("auto", "Automática según plantilla"),
    ("portrait", "A4 Vertical (Retrato)"),
    ("landscape", "A4 Horizontal (Apaisado — Fotos grandes)"),
]

TEXT_DENSITY_OPTIONS: List[Tuple[str, str]] = [
    ("full", "Datos completos (Ficha detallada)"),
    ("photo_priority", "Prioridad Foto (Datos resumidos 70–80% foto)"),
]

SORT_ASSETS_OPTIONS: List[Tuple[str, str]] = [
    ("screen", "Orden actual de la pantalla"),
    ("codigo_interno_asc", "Código Interno (Menor a Mayor ↑)"),
    ("codigo_patrimonial_asc", "Código Patrimonial (Menor a Mayor ↑)"),
    ("denominacion_asc", "Denominación del Bien (A–Z)"),
    ("oficina_cod_asc", "Oficina ➜ Código Interno ↑"),
]

PHOTO_ORDER_OPTIONS: List[Tuple[str, str]] = [
    ("oldest_first", "Más antiguas primero (Foto 1 → Foto 2)"),
    ("newest_first", "Más recientes primero (Últimas subidas)"),
]

INDEX_MODE_OPTIONS: List[Tuple[str, str]] = [
    ("groups_and_assets", "Índice por Grupo + Índice de Bienes (Recomendado)"),
    ("groups_only", "Solo Índice por Oficina / Grupo"),
    ("assets_only", "Solo Índice de Bienes por Código (2 columnas)"),
    ("none", "Sin índice impreso"),
]


@dataclass
class AssetPhotoRecord:
    """Datos completos de un bien junto con todas sus rutas de fotografías."""
    asset_id: int
    codigo_interno: str = ""
    codigo_patrimonial: str = ""
    denominacion: str = "Bien sin denominación"
    marca: str = ""
    modelo: str = ""
    serie: str = ""
    tipo: str = ""
    color: str = ""
    dimension: str = ""
    otros: str = ""
    observacion: str = ""
    estado: str = ""
    situacion: str = ""
    estado_conservacion: str = ""
    cuenta_contable: str = ""
    denominacion_cuenta: str = ""
    nro_doc_adq: str = ""
    fech_adq: str = ""
    val_adq: str = ""
    dep_acumulada: str = ""
    valor_neto: str = ""
    placa: str = ""
    nro_motor: str = ""
    nro_chasis: str = ""
    matricula: str = ""
    anio: str = ""
    local_sede: str = ""
    area: str = ""
    oficina: str = ""
    responsable: str = ""
    responsable_dni: str = ""
    fecha_inventariado: str = ""
    photos: List[str] = field(default_factory=list)  # rutas/relativas en asset_photos
    primary_photo_url: str = ""                      # URL pública en el servidor de la foto principal
    photo_urls: List[str] = field(default_factory=list)


@dataclass
class PhotoReportOptions:
    """Configuración del reporte fotográfico."""
    format_key: str = "individual_full"  # ver PHOTO_REPORT_FORMATS
    color_mode: str = "color"            # "color" | "bn"
    include_qr: bool = True
    qr_content: str = "photo_url"        # "photo_url" (URL servidor) | "code" (Cód. Patrimonial/Interno)
    qr_placement: str = "header_or_below"  # "header_or_below" | "corner_overlay" | "strip_below"
    image_fit: str = "contain"           # "contain" | "cover"
    compact_margins: bool = False        # True = márgenes 7mm, header 1 línea, padding mínimo
    dynamic_photo_height: bool = True    # True = Ficha Completa usa todo el alto sobrante para fotos
    page_orientation: str = "auto"       # "auto" | "portrait" | "landscape"
    text_density: str = "full"           # "full" | "photo_priority"
    list_rows_per_page: int = 4          # 4 (estándar) | 3 (fotos grandes en listado horizontal)
    include_signatures: bool = True
    include_accounting: bool = False
    include_all_photos: bool = True      # Compatibilidad: False fuerza 1 foto
    photos_per_asset: int = 2            # Estándar: 2 fotos por bien (configurable 1..5)
    include_cover: bool = False
    group_by: str = "none"               # "none" | "oficina" | "local" | "responsable"
    page_break_on_group: bool = False
    sort_assets: str = "screen"          # ver SORT_ASSETS_OPTIONS
    photo_order: str = "oldest_first"    # "oldest_first" | "newest_first"
    index_mode: str = "groups_and_assets"  # ver INDEX_MODE_OPTIONS
    include_bookmarks: bool = True       # Marcadores nativos del PDF (panel lateral)
    include_print_guides: bool = True    # Guías impresas: rango en pie + pestaña lateral (Thumb Tab)
    download_missing: bool = True
    output_mode: str = "single_pdf"      # "single_pdf" | "folder_per_asset"
    subfolder_by_office: bool = False
    filter_summary: str = ""
    entity_name: str = ""
    period_title: str = ""
    logo_path: str = ""


# ==============================================================================
# FUENTES Y HELPERS DE DIBUJO REPORTLAB
# ==============================================================================
_FONTS_READY = False
_F_REG = "Helvetica"
_F_BOLD = "Helvetica-Bold"


def _ensure_fonts():
    global _FONTS_READY, _F_REG, _F_BOLD
    if _FONTS_READY:
        return
    _FONTS_READY = True
    proj_fonts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
    reg_p = os.path.join(proj_fonts, "Roboto-Regular.ttf")
    bold_p = os.path.join(proj_fonts, "Roboto-Bold.ttf")
    try:
        if os.path.isfile(reg_p) and os.path.isfile(bold_p):
            registered = pdfmetrics.getRegisteredFontNames()
            if "PhotoRepReg" not in registered:
                pdfmetrics.registerFont(TTFont("PhotoRepReg", reg_p))
            if "PhotoRepBold" not in registered:
                pdfmetrics.registerFont(TTFont("PhotoRepBold", bold_p))
            _F_REG = "PhotoRepReg"
            _F_BOLD = "PhotoRepBold"
    except Exception:
        _F_REG = "Helvetica"
        _F_BOLD = "Helvetica-Bold"


def _sanitize_filename(name: str, fallback: str = "BIEN") -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(name or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._-")
    return (s[:72] if s else fallback)


def _format_money(val) -> str:
    try:
        num = float(val)
        return f"S/ {num:,.2f}"
    except Exception:
        s = str(val or "").strip()
        return s if s else "—"


def _wrap_text(text: str, font_name: str, font_size: float, max_w: float, max_lines: int = 3) -> List[str]:
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return [""]
    words = raw.split(" ")
    lines: List[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}" if cur else w
        if pdfmetrics.stringWidth(cand, font_name, font_size) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
                if len(lines) >= max_lines:
                    break
            # Cortar palabra larga si excede max_w
            if pdfmetrics.stringWidth(w, font_name, font_size) <= max_w:
                cur = w
            else:
                chunk = ""
                for ch in w:
                    if chunk and pdfmetrics.stringWidth(chunk + ch, font_name, font_size) > max_w:
                        break
                    chunk += ch
                cur = chunk
    if cur and len(lines) < max_lines:
        lines.append(cur)
    elif len(lines) == max_lines and cur:
        last = lines[-1]
        while last and pdfmetrics.stringWidth(last + "…", font_name, font_size) > max_w:
            last = last[:-1]
        lines[-1] = (last + "…") if last else "…"
    return lines or [""]


def _draw_wrapped(
    c: rl_canvas.Canvas,
    text: str,
    x: float,
    y_top: float,
    max_w: float,
    font_name: str,
    font_size: float,
    color=colors.black,
    max_lines: int = 2,
    line_leading: Optional[float] = None,
    align: str = "left",
) -> float:
    """Dibuja texto ajustado en líneas desde `y_top` hacia abajo y retorna la coordenada `y` final."""
    lines = _wrap_text(text, font_name, font_size, max_w, max_lines=max_lines)
    lead = line_leading if line_leading is not None else font_size * 1.25
    c.saveState()
    c.setFont(font_name, font_size)
    c.setFillColor(color)
    y = y_top - font_size * 0.85
    for ln in lines:
        if align == "center":
            c.drawCentredString(x + max_w / 2.0, y, ln)
        elif align == "right":
            c.drawRightString(x + max_w, y, ln)
        else:
            c.drawString(x, y, ln)
        y -= lead
    c.restoreState()
    return y_top - len(lines) * lead


def _resolve_entity_meta(db_path: str) -> Tuple[str, str, str]:
    """Obtiene `(entidad, periodo, ruta_logo)` desde la BD y `config.ini`."""
    entidad = "ENTIDAD / INSTITUCIÓN"
    periodo = f"INVENTARIO PATRIMONIAL {datetime.now().year}"
    logo_path = ""

    try:
        cfg_logos = ConfigUtils().load_config()
        if isinstance(cfg_logos, (list, tuple)):
            for cand in reversed(cfg_logos):  # preferir img_ficha_path, luego img_label_path
                if cand and os.path.isfile(cand):
                    logo_path = cand
                    break
        elif isinstance(cfg_logos, str) and os.path.isfile(cfg_logos):
            logo_path = cfg_logos
    except Exception:
        pass

    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "datos" in tables:
            row = cur.execute("SELECT * FROM datos LIMIT 1").fetchone()
            if row:
                non_empty = [str(v).strip() for v in row if v and str(v).strip()]
                if non_empty:
                    entidad = non_empty[0]
                if len(non_empty) >= 2:
                    periodo = non_empty[1]
        if "app_config" in tables:
            for k in ("entity_name", "entidad", "company_name"):
                r = cur.execute("SELECT value FROM app_config WHERE key = ? LIMIT 1", (k,)).fetchone()
                if r and r[0] and str(r[0]).strip():
                    entidad = str(r[0]).strip()
                    break
        conn.close()
    except Exception:
        pass

    return entidad, periodo, logo_path


# ==============================================================================
# CARGA DE DATOS DESDE SQLITE Y RESOLUCIÓN / DESCARGA DE IMÁGENES
# ==============================================================================
def load_assets_with_photos_for_report(
    db_path: str,
    selected_asset_refs: Sequence[Tuple[int, str]],
) -> List[AssetPhotoRecord]:
    """
    Carga registros completos de bienes (sin duplicar el mismo bien) preservando el
    orden en `selected_asset_refs` = lista de `(asset_id, codigo_interno)`.
    Agrupa todas las fotografías de `asset_photos` para cada bien.
    """
    # Deduplicar preservando orden
    unique_refs: List[Tuple[int, str]] = []
    seen_keys = set()
    for aid, cint in selected_asset_refs:
        aid_i = int(aid or 0)
        cint_s = str(cint or "").strip()
        key = ("id", aid_i) if aid_i > 0 else ("cod", cint_s)
        if key not in seen_keys and (aid_i > 0 or cint_s):
            seen_keys.add(key)
            unique_refs.append((aid_i, cint_s))

    if not unique_refs:
        return []

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    has_inv = "inventory_records" in tables
    has_assets = "assets" in tables
    has_locs = "locations" in tables
    has_pers = "personnel" in tables
    has_photos = "asset_photos" in tables

    # Mapas rápidos de ubicaciones y personal
    loc_map: Dict[str, Tuple[str, str, str]] = {}
    if has_locs:
        for cod, loc, area, ofi in cur.execute(
            "SELECT codigo_ubicacion, COALESCE(local,''), COALESCE(area,''), COALESCE(oficina,'') FROM locations WHERE deleted_at IS NULL"
        ):
            c_s = str(cod or "").strip()
            if c_s:
                loc_map[c_s] = (str(loc or "").strip(), str(area or "").strip(), str(ofi or "").strip())

    pers_map: Dict[str, Tuple[str, str]] = {}
    if has_pers:
        for cod, ap1, ap2, nom in cur.execute(
            "SELECT codigo_personal, COALESCE(apellidos,''), COALESCE(apellido_mat,''), COALESCE(nombres,'') FROM personnel WHERE deleted_at IS NULL"
        ):
            c_s = str(cod or "").strip().lstrip("'")
            full = " ".join(p.strip() for p in (ap1, ap2, nom) if p and p.strip())
            if c_s and full:
                pers_map[c_s] = (full, c_s)
                if c_s.lstrip("0"):
                    pers_map[c_s.lstrip("0")] = (full, c_s)

    # Mapa rápido de fotos por asset_id y por codigo_interno
    photos_by_aid: Dict[int, List[str]] = {}
    photos_by_cod: Dict[str, List[str]] = {}
    if has_photos:
        for aid_p, cint_p, ruta_p in cur.execute(
            "SELECT COALESCE(asset_id,0), COALESCE(codigo_interno,''), COALESCE(ruta_foto,'') "
            "FROM asset_photos WHERE deleted_at IS NULL AND TRIM(COALESCE(ruta_foto,'')) != '' ORDER BY id ASC"
        ):
            r_s = str(ruta_p).strip()
            if aid_p:
                photos_by_aid.setdefault(int(aid_p), []).append(r_s)
            c_s = str(cint_p or "").strip()
            if c_s:
                photos_by_cod.setdefault(c_s, []).append(r_s)
                c_noz = c_s.lstrip("0")
                if c_noz and c_noz != c_s:
                    photos_by_cod.setdefault(c_noz, []).append(r_s)

    # Cargar columnas disponibles
    inv_cols = {r[1] for r in cur.execute("PRAGMA table_info(inventory_records)")} if has_inv else set()
    ast_cols = {r[1] for r in cur.execute("PRAGMA table_info(assets)")} if has_assets else set()

    fields_wanted = [
        "id", "codigo_interno", "codigo_patrimonial", "denominacion",
        "marca", "modelo", "serie", "tipo", "color", "dimension",
        "otros", "observacion", "estado", "situacion", "estado_conservacion",
        "cuenta_contable", "denominacion_cuenta", "nro_doc_adq", "fech_adq",
        "val_adq", "dep_acumulada", "valor_neto",
        "placa", "nro_motor", "nro_chasis", "matricula", "anio",
        "codigo_ubicacion_final", "codigo_ubicacion_inicial", "codigo_personal",
        "fecha_inventariado",
    ]

    def _fetch_row_dict(table_name: str, avail_cols: set, aid_val: int, cint_val: str) -> Dict[str, str]:
        cols_sel = [f if f in avail_cols else "''" for f in fields_wanted]
        row = None
        if aid_val > 0 and "id" in avail_cols:
            row = cur.execute(f"SELECT {', '.join(cols_sel)} FROM {table_name} WHERE id = ? LIMIT 1", (aid_val,)).fetchone()
        if row is None and cint_val and "codigo_interno" in avail_cols:
            row = cur.execute(
                f"SELECT {', '.join(cols_sel)} FROM {table_name} WHERE TRIM(CAST(codigo_interno AS TEXT)) = ? LIMIT 1",
                (cint_val,),
            ).fetchone()
        if not row:
            return {}
        return {k: ("" if v is None else str(v).strip()) for k, v in zip(fields_wanted, row)}

    records: List[AssetPhotoRecord] = []
    for aid_i, cint_s in unique_refs:
        d_inv = _fetch_row_dict("inventory_records", inv_cols, aid_i, cint_s) if has_inv else {}
        d_ast = _fetch_row_dict("assets", ast_cols, aid_i, cint_s) if has_assets else {}

        def _pick(k: str, default: str = "") -> str:
            v1 = d_inv.get(k, "")
            if v1 and v1 != "0":
                return v1
            v2 = d_ast.get(k, "")
            if v2 and v2 != "0":
                return v2
            return v1 or v2 or default

        real_aid = int(_pick("id", str(aid_i)) or 0) if str(_pick("id", str(aid_i))).isdigit() else aid_i
        real_cint = _pick("codigo_interno", cint_s)

        ubi_code = ""
        for cand_k in ("codigo_ubicacion_final", "codigo_ubicacion_inicial"):
            for src_d in (d_inv, d_ast):
                val = src_d.get(cand_k, "")
                if val and val != "0":
                    ubi_code = val
                    break
            if ubi_code:
                break
        loc_sede, loc_area, loc_ofi = loc_map.get(ubi_code, ("", "", ubi_code))

        p_code = _pick("codigo_personal").lstrip("'")
        resp_nom, resp_dni = pers_map.get(p_code, pers_map.get(p_code.lstrip("0"), ("", p_code)))

        # Reunir fotos del bien sin duplicar rutas
        p_list: List[str] = []
        seen_p = set()
        for ruta in (photos_by_aid.get(real_aid, []) + photos_by_cod.get(real_cint, [])):
            key_p = os.path.basename(ruta.replace("\\", "/")).lower()
            if key_p not in seen_p:
                seen_p.add(key_p)
                p_list.append(ruta)

        records.append(
            AssetPhotoRecord(
                asset_id=real_aid,
                codigo_interno=real_cint,
                codigo_patrimonial=_pick("codigo_patrimonial"),
                denominacion=_pick("denominacion", "Bien sin denominación"),
                marca=_pick("marca"),
                modelo=_pick("modelo"),
                serie=_pick("serie"),
                tipo=_pick("tipo"),
                color=_pick("color"),
                dimension=_pick("dimension"),
                otros=_pick("otros"),
                observacion=_pick("observacion"),
                estado=_pick("estado"),
                situacion=_pick("situacion"),
                estado_conservacion=_pick("estado_conservacion"),
                cuenta_contable=_pick("cuenta_contable"),
                denominacion_cuenta=_pick("denominacion_cuenta"),
                nro_doc_adq=_pick("nro_doc_adq"),
                fech_adq=_pick("fech_adq"),
                val_adq=_pick("val_adq"),
                dep_acumulada=_pick("dep_acumulada"),
                valor_neto=_pick("valor_neto"),
                placa=_pick("placa"),
                nro_motor=_pick("nro_motor"),
                nro_chasis=_pick("nro_chasis"),
                matricula=_pick("matricula"),
                anio=_pick("anio"),
                local_sede=loc_sede,
                area=loc_area,
                oficina=loc_ofi,
                responsable=resp_nom,
                responsable_dni=resp_dni,
                fecha_inventariado=_pick("fecha_inventariado")[:10],
                photos=p_list,
            )
        )

    conn.close()
    return records


def _resolve_local_photo_path(ruta: str, photos_dir: str) -> Optional[str]:
    if not ruta:
        return None
    r_clean = str(ruta).replace("\\", "/")
    if os.path.isabs(ruta) and os.path.isfile(ruta):
        return ruta
    base = os.path.basename(r_clean)
    for cand in (
        os.path.join(photos_dir, base),
        os.path.join(photos_dir, r_clean),
        os.path.join(photos_dir, f"code_{base}"),
        os.path.join(photos_dir, "photos", base),
        os.path.join(photos_dir, "uploads", "photos", base),
    ):
        if os.path.isfile(cand):
            return cand
    return None


def _ensure_local_photo(
    ruta: str,
    photos_dir: str,
    api_client=None,
    download_missing: bool = False,
) -> Optional[str]:
    local = _resolve_local_photo_path(ruta, photos_dir)
    if local:
        return local
    if not download_missing or api_client is None or not ruta:
        return None
    try:
        url = api_client.get_photo_url(ruta)
        if not url:
            return None
        base = os.path.basename(str(ruta).replace("\\", "/"))
        dest = os.path.join(photos_dir, base)
        os.makedirs(photos_dir, exist_ok=True)
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AcontarSoft/1.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp, open(dest, "wb") as out_f:
            out_f.write(resp.read())
        if os.path.isfile(dest) and os.path.getsize(dest) > 0:
            return dest
    except Exception:
        pass
    return None


def _get_page_size(opts: PhotoReportOptions) -> Tuple[float, float]:
    ori = getattr(opts, "page_orientation", "auto")
    if ori == "landscape":
        return landscape(A4)
    if ori == "portrait":
        return A4
    return landscape(A4) if opts.format_key == "catalog_list" else A4


def _get_layout_metrics(opts: PhotoReportOptions) -> Tuple[float, float]:
    """Retorna `(margin_pt, footer_reserve_pt)` según modo estándar o alta densidad."""
    if getattr(opts, "compact_margins", False):
        return 7.0 * mm, 8.5 * mm
    return 12.0 * mm, 14.0 * mm


def _load_image_reader_fit(
    img_path: str,
    max_px: int = 900,
    grayscale: bool = False,
    cache: Optional[Dict[Tuple, Tuple[ImageReader, int, int]]] = None,
    cover_aspect: Optional[float] = None,
) -> Tuple[Optional[ImageReader], int, int]:
    aspect_key = round(cover_aspect, 2) if cover_aspect and cover_aspect > 0 else None
    key = (img_path, max_px, grayscale, aspect_key)
    if cache is not None and key in cache:
        return cache[key]
    try:
        with Image.open(img_path) as raw:
            im = ImageOps.exif_transpose(raw)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                im = bg
            else:
                im = im.convert("RGB")
            if grayscale:
                im = im.convert("L").convert("RGB")
            if aspect_key is not None:
                # Recorte inteligente centrado a la proporción exacta del recuadro (Fill / Cover)
                iw, ih = im.size
                if iw > 0 and ih > 0:
                    cur_ratio = iw / float(ih)
                    if cur_ratio > aspect_key:
                        new_w = max(1, int(round(ih * aspect_key)))
                        x0 = (iw - new_w) // 2
                        im = im.crop((x0, 0, x0 + new_w, ih))
                    elif cur_ratio < aspect_key:
                        new_h = max(1, int(round(iw / aspect_key)))
                        y0 = (ih - new_h) // 2
                        im = im.crop((0, y0, iw, y0 + new_h))
            im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
            pw, ph = im.size
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=85, optimize=True)
            reader = ImageReader(io.BytesIO(buf.getvalue()))
            if cache is not None:
                if len(cache) > 200:
                    cache.clear()
                cache[key] = (reader, pw, ph)
            return reader, pw, ph
    except Exception:
        return None, 0, 0


def _draw_image_boxed(
    c: rl_canvas.Canvas,
    img_path: Optional[str],
    x: float,
    y: float,
    w: float,
    h: float,
    pal: dict,
    max_px: int = 850,
    grayscale: bool = False,
    placeholder_text: str = "Sin fotografía",
    img_cache: Optional[dict] = None,
    link_url: Optional[str] = None,
    cover: bool = False,
    compact_frame: bool = False,
    corner_qr_val: str = "",
    corner_qr_label: str = "",
    corner_qr_side: float = 12.0 * mm,
):
    """Dibuja un marco elegante y la imagen en modo Contain o Cover (llenado), con QR en esquina opcional."""
    c.saveState()
    pad = 0.5 if compact_frame else 2.2
    radius = 1.5 if compact_frame else 2.5
    c.setFillColor(colors.HexColor("#F8FAFC"))
    c.setStrokeColor(pal["borde_int"])
    c.setLineWidth(0.35 if compact_frame else 0.6)
    c.roundRect(x, y, w, h, radius, stroke=1, fill=1)

    drawn = False
    aw, ah = max(4.0, w - 2 * pad), max(4.0, h - 2 * pad)
    if img_path and os.path.isfile(img_path):
        c_asp = (aw / ah) if cover else None
        reader, pw, ph = _load_image_reader_fit(
            img_path, max_px=max_px, grayscale=grayscale, cache=img_cache, cover_aspect=c_asp
        )
        if reader and pw > 0 and ph > 0:
            if cover:
                dx, dy, dw, dh = x + pad, y + pad, aw, ah
            else:
                ratio = pw / float(ph)
                if aw / ah > ratio:
                    dh = ah
                    dw = ah * ratio
                else:
                    dw = aw
                    dh = aw / ratio
                dx = x + (w - dw) / 2.0
                dy = y + (h - dh) / 2.0
            c.drawImage(reader, dx, dy, width=dw, height=dh)
            drawn = True

    if not drawn:
        c.setFont(_F_REG, 7.5)
        c.setFillColor(colors.HexColor("#94A3B8"))
        c.drawCentredString(x + w / 2.0, y + h / 2.0 - 3, placeholder_text)
    if link_url and link_url.startswith(("http://", "https://")):
        c.linkURL(link_url, (x, y, x + w, y + h), relative=0)
    c.restoreState()

    # QR superpuesto en esquina inferior derecha con halo blanco sólido para escaneo garantizado
    if corner_qr_val and w >= corner_qr_side + 4 * mm and h >= corner_qr_side + 4 * mm:
        halo = 1.0 * mm
        qx = x + w - corner_qr_side - 1.4 * mm
        qy = y + 1.4 * mm
        c.saveState()
        c.setFillColor(colors.white)
        c.setStrokeColor(pal["borde_int"])
        c.setLineWidth(0.35)
        extra_top = 2.6 * mm if corner_qr_label else 0.0
        c.roundRect(
            qx - halo, qy - halo,
            corner_qr_side + 2 * halo, corner_qr_side + 2 * halo + extra_top,
            1.5, stroke=1, fill=1,
        )
        c.restoreState()
        _draw_qr_box(c, corner_qr_val, qx, qy, corner_qr_side, label=corner_qr_label, pal=pal)


def _build_server_photo_url(ruta: str, api_client=None) -> str:
    """Construye la URL pública de la fotografía en el servidor usando el cliente del proyecto activo."""
    if not ruta:
        return ""
    r_str = str(ruta).strip()
    if r_str.startswith(("http://", "https://")):
        return r_str
    if api_client is not None and hasattr(api_client, "get_photo_url"):
        try:
            url = api_client.get_photo_url(r_str)
            if url:
                return url
        except Exception:
            pass
    try:
        from utils.api_client import ApiManagerAcontarSacClient
        return ApiManagerAcontarSacClient().get_photo_url(r_str)
    except Exception:
        clean = r_str.replace("\\", "/").lstrip("/")
        if clean.startswith("uploads/"):
            return f"https://admin.acontarsac.com/public/{clean}"
        if clean.startswith("photos/"):
            return f"https://admin.acontarsac.com/public/uploads/{clean}"
        return f"https://admin.acontarsac.com/public/uploads/photos/{clean}"


def _resolve_qr_value(asset: AssetPhotoRecord, opts: PhotoReportOptions) -> str:
    """Retorna el contenido a codificar en el QR: URL de la foto en el servidor o código del bien."""
    if getattr(opts, "qr_content", "photo_url") == "photo_url":
        if asset.primary_photo_url:
            return asset.primary_photo_url
    return asset.codigo_patrimonial or asset.codigo_interno or str(asset.asset_id)


def _resolve_photo_urls_for_shown(asset: AssetPhotoRecord, count: int) -> List[str]:
    """Devuelve lista de `count` URLs de servidor alineadas 1-a-1 con las fotos mostradas del bien."""
    urls = list(asset.photo_urls or [])
    out: List[str] = []
    for i in range(max(count, 0)):
        u = urls[i] if i < len(urls) else ""
        if not u and i == 0 and asset.primary_photo_url:
            u = asset.primary_photo_url
        out.append(u)
    return out


def _draw_qr_box(c: rl_canvas.Canvas, value: str, x: float, y: float, side: float, label: str = "", pal: Optional[dict] = None):
    if not value:
        return
    try:
        is_url = value.startswith(("http://", "https://"))
        ec = qrcode.constants.ERROR_CORRECT_L if is_url else qrcode.constants.ERROR_CORRECT_M
        qr = qrcode.QRCode(border=1, box_size=6, error_correction=ec)
        qr.add_data(value)
        qr.make(fit=True)
        im = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        buf.seek(0)
        c.saveState()
        c.setFillColor(colors.white)
        c.setStrokeColor(pal["borde_int"] if pal else colors.HexColor("#CBD5E1"))
        c.setLineWidth(0.4)
        c.rect(x, y, side, side, stroke=1, fill=1)
        c.drawImage(ImageReader(buf), x + 0.5, y + 0.5, width=side - 1.0, height=side - 1.0)
        if label:
            c.setFont(_F_BOLD, 5.8)
            c.setFillColor(pal["text_muted"] if pal else colors.HexColor("#475569"))
            c.drawCentredString(x + side / 2.0, y + side + 1.0 * mm, label)
        if is_url:
            c.linkURL(value, (x, y, x + side, y + side), relative=0)
        c.restoreState()
    except Exception:
        pass


# ==============================================================================
# ENCABEZADO, PIE Y PORTADA INSTITUCIONAL
# ==============================================================================
def _draw_page_header(
    c: rl_canvas.Canvas,
    page_w: float,
    page_h: float,
    title: str,
    subtitle: str,
    opts: PhotoReportOptions,
    pal: dict,
    logo_cache: dict,
) -> float:
    """Dibuja cabecera institucional (estándar o compacta de 1 línea) y retorna `y` disponible."""
    margin, _ = _get_layout_metrics(opts)
    compact = bool(getattr(opts, "compact_margins", False))

    if compact:
        y_top = page_h - 6.0 * mm
        header_h = 9.0 * mm
        c.saveState()
        c.setFillColor(pal["accent"])
        c.rect(margin, y_top, page_w - 2 * margin, 1.4, stroke=0, fill=1)

        text_x = margin
        if opts.logo_path and os.path.isfile(opts.logo_path):
            reader, pw, ph = _load_image_reader_fit(opts.logo_path, max_px=180, grayscale=not pal["es_color"], cache=logo_cache)
            if reader and pw > 0 and ph > 0:
                lh = 6.8 * mm
                lw = min(18 * mm, lh * (pw / float(ph)))
                c.drawImage(reader, margin, y_top - 7.8 * mm, width=lw, height=lh)
                text_x = margin + lw + 2.5 * mm

        ent = (opts.entity_name or "ACONTARSOFT")[:36]
        c.setFont(_F_BOLD, 8.6)
        c.setFillColor(pal["text"])
        c.drawString(text_x, y_top - 4.4 * mm, f"{title[:46]}  ·  {ent}")
        if subtitle:
            c.setFont(_F_REG, 6.7)
            c.setFillColor(pal["text_muted"])
            c.drawString(text_x, y_top - 7.7 * mm, subtitle[:110])

        c.setFont(_F_REG, 6.6)
        c.setFillColor(pal["text_muted"])
        c.drawRightString(page_w - margin, y_top - 4.4 * mm, f"{(opts.period_title or '')[:26]} · {datetime.now().strftime('%d/%m/%Y')}")

        y_line = y_top - header_h
        c.setStrokeColor(pal["header_divider"])
        c.setLineWidth(0.6)
        c.line(margin, y_line, page_w - margin, y_line)
        c.restoreState()
        return y_line - 2.0 * mm

    y_top = page_h - 10 * mm
    header_h = 16 * mm

    # Filete superior corporativo
    c.saveState()
    c.setFillColor(pal["accent"])
    c.rect(margin, y_top, page_w - 2 * margin, 1.8, stroke=0, fill=1)

    text_x = margin
    if opts.logo_path and os.path.isfile(opts.logo_path):
        reader, pw, ph = _load_image_reader_fit(opts.logo_path, max_px=260, grayscale=not pal["es_color"], cache=logo_cache)
        if reader and pw > 0 and ph > 0:
            lh = 12 * mm
            lw = min(28 * mm, lh * (pw / float(ph)))
            c.drawImage(reader, margin, y_top - 14.5 * mm, width=lw, height=lh)
            text_x = margin + lw + 4 * mm

    # Entidad y Título
    c.setFont(_F_BOLD, 8.5)
    c.setFillColor(pal["text_muted"])
    c.drawString(text_x, y_top - 4.8 * mm, (opts.entity_name or "ACONTARSOFT")[:78])

    c.setFont(_F_BOLD, 11.5)
    c.setFillColor(pal["text"])
    c.drawString(text_x, y_top - 9.8 * mm, title[:72])

    if subtitle:
        c.setFont(_F_REG, 7.5)
        c.setFillColor(pal["text_muted"])
        c.drawString(text_x, y_top - 13.8 * mm, subtitle[:105])

    # Fecha y Período a la derecha
    c.setFont(_F_BOLD, 7.5)
    c.setFillColor(pal["text_muted"])
    c.drawRightString(page_w - margin, y_top - 5.2 * mm, (opts.period_title or "")[:40])
    c.setFont(_F_REG, 7.2)
    c.drawRightString(page_w - margin, y_top - 9.5 * mm, f"Emitido: {datetime.now().strftime('%d/%m/%Y %H:%M')}")

    y_line = y_top - header_h
    c.setStrokeColor(pal["header_divider"])
    c.setLineWidth(0.9)
    c.line(margin, y_line, page_w - margin, y_line)
    c.restoreState()
    return y_line - 3.5 * mm


def _draw_page_footer(
    c: rl_canvas.Canvas,
    page_w: float,
    page_num: int,
    total_pages: int,
    pal: dict,
    left_note: str = "",
    compact: bool = False,
):
    margin = 7.0 * mm if compact else 12.0 * mm
    y = 4.2 * mm if compact else 8.0 * mm
    c.saveState()
    c.setStrokeColor(pal["borde_int"])
    c.setLineWidth(0.4 if compact else 0.5)
    c.line(margin, y + (2.6 * mm if compact else 3.5 * mm), page_w - margin, y + (2.6 * mm if compact else 3.5 * mm))
    c.setFont(_F_REG, 6.5 if compact else 7.2)
    c.setFillColor(pal["text_muted"])
    c.drawString(margin, y, left_note or "AcontarSoft — Control Patrimonial y Catálogo Fotográfico")
    c.setFont(_F_BOLD, 6.8 if compact else 7.5)
    c.setFillColor(pal["page_num_color"])
    c.drawRightString(page_w - margin, y, f"Página {page_num} de {total_pages}")
    c.restoreState()


def _draw_cover_page(
    c: rl_canvas.Canvas,
    page_w: float,
    page_h: float,
    assets: Sequence[AssetPhotoRecord],
    opts: PhotoReportOptions,
    pal: dict,
    logo_cache: dict,
):
    margin = 18 * mm
    c.saveState()
    # Acento lateral izquierdo
    c.setFillColor(pal["accent"])
    c.rect(margin, page_h - 85 * mm, 3.2, 62 * mm, stroke=0, fill=1)

    if opts.logo_path and os.path.isfile(opts.logo_path):
        reader, pw, ph = _load_image_reader_fit(opts.logo_path, max_px=400, grayscale=not pal["es_color"], cache=logo_cache)
        if reader and pw > 0 and ph > 0:
            lh = 22 * mm
            lw = min(65 * mm, lh * (pw / float(ph)))
            c.drawImage(reader, margin + 8 * mm, page_h - 46 * mm, width=lw, height=lh)

    c.setFont(_F_BOLD, 10)
    c.setFillColor(pal["text_muted"])
    c.drawString(margin + 8 * mm, page_h - 56 * mm, (opts.entity_name or "ACONTARSOFT")[:72])

    fmt_title = dict(PHOTO_REPORT_FORMATS).get(opts.format_key, "CATÁLOGO FOTOGRÁFICO DE BIENES")
    fmt_clean = re.sub(r"^[^\w]+", "", fmt_title).strip()
    c.setFont(_F_BOLD, 20)
    c.setFillColor(pal["text"])
    c.drawString(margin + 8 * mm, page_h - 68 * mm, "CATÁLOGO FOTOGRÁFICO DE BIENES")

    c.setFont(_F_REG, 11)
    c.setFillColor(pal["accent_dark"])
    c.drawString(margin + 8 * mm, page_h - 77 * mm, fmt_clean)

    if opts.filter_summary:
        c.setFont(_F_REG, 9)
        c.setFillColor(pal["text_muted"])
        c.drawString(margin + 8 * mm, page_h - 85 * mm, f"Alcance / Filtro: {opts.filter_summary[:95]}")

    # Tarjetas KPI resumen
    total_assets = len(assets)
    total_photos = sum(len(a.photos) for a in assets)
    with_photo = sum(1 for a in assets if a.photos)
    oficinas_u = len({a.oficina for a in assets if a.oficina})

    kpis = [
        ("TOTAL DE BIENES", f"{total_assets:,}"),
        ("FOTOGRAFÍAS", f"{total_photos:,}"),
        ("BIENES CON FOTO", f"{with_photo:,}"),
        ("OFICINAS", f"{oficinas_u:,}"),
    ]
    ky = page_h - 122 * mm
    kw = (page_w - 2 * margin - 12 * mm) / 4.0
    kh = 22 * mm
    for idx, (klbl, kval) in enumerate(kpis):
        kx = margin + idx * (kw + 4 * mm)
        c.setFillColor(colors.HexColor("#F8FAFC"))
        c.setStrokeColor(pal["borde_int"])
        c.setLineWidth(0.6)
        c.roundRect(kx, ky, kw, kh, 3, stroke=1, fill=1)
        c.setFillColor(pal["accent"])
        c.rect(kx, ky + kh - 2, kw, 2, stroke=0, fill=1)
        c.setFont(_F_BOLD, 7.2)
        c.setFillColor(pal["text_muted"])
        c.drawString(kx + 4 * mm, ky + kh - 7 * mm, klbl)
        c.setFont(_F_BOLD, 15)
        c.setFillColor(pal["text"])
        c.drawString(kx + 4 * mm, ky + 5 * mm, kval)

    # Desglose por Estado de Conservación y Top Oficinas
    est_counts: Dict[str, int] = {}
    ofi_counts: Dict[str, int] = {}
    for a in assets:
        e = a.estado_conservacion or "Sin especificar"
        est_counts[e] = est_counts.get(e, 0) + 1
        o = a.oficina or "Sin oficina"
        ofi_counts[o] = ofi_counts.get(o, 0) + 1

    ty = ky - 14 * mm
    c.setFont(_F_BOLD, 9.5)
    c.setFillColor(pal["text"])
    c.drawString(margin, ty, "Resumen por Estado de Conservación")
    c.drawString(page_w / 2.0 + 4 * mm, ty, "Principales Oficinas Incluidas")
    ty -= 5 * mm
    c.setStrokeColor(pal["header_divider"])
    c.setLineWidth(0.7)
    c.line(margin, ty, page_w / 2.0 - 4 * mm, ty)
    c.line(page_w / 2.0 + 4 * mm, ty, page_w - margin, ty)

    y_l = ty - 6 * mm
    for est, cnt in sorted(est_counts.items(), key=lambda kv: kv[1], reverse=True)[:10]:
        c.setFont(_F_REG, 8.5)
        c.setFillColor(pal["text"])
        c.drawString(margin + 2 * mm, y_l, est[:34])
        c.setFont(_F_BOLD, 8.5)
        c.drawRightString(page_w / 2.0 - 6 * mm, y_l, f"{cnt:,}")
        y_l -= 5.8 * mm

    y_r = ty - 6 * mm
    for ofi, cnt in sorted(ofi_counts.items(), key=lambda kv: kv[1], reverse=True)[:10]:
        c.setFont(_F_REG, 8.5)
        c.setFillColor(pal["text"])
        c.drawString(page_w / 2.0 + 6 * mm, y_r, ofi[:40])
        c.setFont(_F_BOLD, 8.5)
        c.drawRightString(page_w - margin - 2 * mm, y_r, f"{cnt:,}")
        y_r -= 5.8 * mm

    c.setFont(_F_REG, 8)
    c.setFillColor(pal["text_muted"])
    c.drawString(margin, 14 * mm, f"{opts.period_title}  •  Generado el {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    c.restoreState()


# ==============================================================================
# FORMATO 1: FICHA INDIVIDUAL COMPLETA (1 BIEN POR HOJA A4 VERTICAL O HORIZONTAL)
# ==============================================================================
def _draw_individual_full_page(
    c: rl_canvas.Canvas,
    asset: AssetPhotoRecord,
    local_photos: List[Optional[str]],
    opts: PhotoReportOptions,
    pal: dict,
    logo_cache: dict,
    img_cache: dict,
    page_num: int,
    total_pages: int,
):
    page_w, page_h = _get_page_size(opts)
    margin, footer_res = _get_layout_metrics(opts)
    compact = bool(getattr(opts, "compact_margins", False))
    cover_fit = (getattr(opts, "image_fit", "contain") == "cover")
    photo_prio = (getattr(opts, "text_density", "full") == "photo_priority")
    qr_place = getattr(opts, "qr_placement", "header_or_below")
    content_w = page_w - 2 * margin
    gray = not pal["es_color"]

    y = _draw_page_header(
        c, page_w, page_h,
        title="FICHA TÉCNICA FOTOGRÁFICA DE BIEN PATRIMONIAL",
        subtitle=f"Cód. Patrimonial: {asset.codigo_patrimonial or 'S/C'}   •   Cód. Interno: {asset.codigo_interno or 'S/C'}   •   ID Asset: {asset.asset_id}",
        opts=opts, pal=pal, logo_cache=logo_cache,
    )

    valid_photos = [p for p in local_photos if p]
    max_p = 1 if not opts.include_all_photos else max(1, min(5, int(opts.photos_per_asset)))
    shown_photos = valid_photos[:max_p]
    shown_urls = _resolve_photo_urls_for_shown(asset, len(shown_photos))

    per_photo_qr = bool(opts.include_qr and getattr(opts, "qr_content", "photo_url") == "photo_url")
    use_corner_qr = bool(opts.include_qr and qr_place == "corner_overlay" and per_photo_qr)
    use_strip_qr = bool(per_photo_qr and qr_place == "strip_below")
    use_header_qrs = bool(opts.include_qr and not use_corner_qr and not use_strip_qr)

    # Preparar QRs de cabecera (1 para código o 1 foto; 2 lado a lado F1+F2 para 2 fotos)
    header_qr_items: List[Tuple[str, str]] = []
    if use_header_qrs:
        if per_photo_qr and len(shown_photos) >= 2:
            for iq in range(2):
                uq = shown_urls[iq] if iq < len(shown_urls) else ""
                header_qr_items.append((f"F{iq + 1}", uq or _resolve_qr_value(asset, opts)))
        elif per_photo_qr:
            u0 = shown_urls[0] if shown_urls else asset.primary_photo_url
            header_qr_items.append(("F1", u0 or _resolve_qr_value(asset, opts)))
        else:
            header_qr_items.append(("", _resolve_qr_value(asset, opts)))

    qr_size = (15.5 * mm if len(header_qr_items) >= 2 else 18.0 * mm) if header_qr_items else 0
    qr_gap_h = 2.0 * mm
    qr_block_w = (len(header_qr_items) * qr_size + max(0, len(header_qr_items) - 1) * qr_gap_h) if header_qr_items else 0
    banner_h = (20.5 * mm if header_qr_items else (11.5 * mm if compact else 13.5 * mm))

    c.saveState()
    c.setFillColor(pal["header_bg"])
    c.setStrokeColor(pal["borde_int"])
    c.setLineWidth(0.5 if compact else 0.6)
    c.roundRect(margin, y - banner_h, content_w, banner_h, 2.5, stroke=1, fill=1)
    c.setFillColor(pal["accent"])
    c.rect(margin, y - banner_h, 2.5, banner_h, stroke=0, fill=1)
    c.restoreState()

    text_w = content_w - (qr_block_w + 9 * mm if header_qr_items else 8 * mm)
    _draw_wrapped(c, asset.denominacion.upper(), margin + 4.5 * mm, y - (1.8 * mm if compact else 2.4 * mm), text_w, _F_BOLD, 9.8 if compact else 10.5, pal["text"], max_lines=2)
    c.saveState()
    c.setFont(_F_BOLD, 7.8 if compact else 8.2)
    c.setFillColor(pal["accent_dark"])
    c.drawString(
        margin + 4.5 * mm,
        y - banner_h + (2.2 * mm if compact else 3.0 * mm),
        f"PATRIMONIAL: {asset.codigo_patrimonial or 'S/C'}    |    INTERNO: {asset.codigo_interno or 'S/C'}    |    CONSERVACIÓN: {asset.estado_conservacion or '—'}",
    )
    c.restoreState()

    if header_qr_items:
        qx0 = margin + content_w - qr_block_w - 1.8 * mm
        qy0 = y - banner_h + 1.0 * mm
        for idx_q, (q_lbl, q_val) in enumerate(header_qr_items):
            _draw_qr_box(c, q_val, qx0 + idx_q * (qr_size + qr_gap_h), qy0, qr_size, label=q_lbl, pal=pal)

    y -= banner_h + (2.0 * mm if compact else 3.5 * mm)

    # Calcular espacio exacto requerido debajo de las fotos para CRECIMIENTO DINÁMICO (Método 3 + 6)
    has_vehicle = any((asset.placa, asset.nro_motor, asset.nro_chasis))
    sig_h = (15.0 * mm if compact else 19.0 * mm) if opts.include_signatures else 0.0
    if photo_prio:
        # Modo Prioridad Foto: 1 solo bloque compacto de 3 filas (~21 mm)
        meta_needed = 22.0 * mm + sig_h
    else:
        sec_gap = 2.0 * mm if compact else 2.8 * mm
        rh = 5.0 * mm if compact else 5.5 * mm
        hdr_s = 5.0 * mm if compact else 5.6 * mm
        meta_needed = (hdr_s + 4 * rh + sec_gap)  # Características técnicas
        meta_needed += (hdr_s + 3 * rh + sec_gap)  # Ubicación
        if opts.include_accounting:
            meta_needed += (hdr_s + 3 * rh + sec_gap)
        if has_vehicle:
            meta_needed += (hdr_s + 2 * rh + sec_gap)
        meta_needed += (10.5 * mm if compact else 12.5 * mm) + 2.5 * mm  # Observaciones
        meta_needed += sig_h

    avail_for_photos = max(46 * mm, y - (footer_res + meta_needed))
    extra_photos = shown_photos[2:6] if len(shown_photos) > 2 else []
    extra_urls = shown_urls[2:6] if len(shown_photos) > 2 else []
    strip_h = 15.5 * mm if use_strip_qr else 0.0
    extra_h = (20.0 * mm + 2.5 * mm) if extra_photos else 0.0
    dyn = bool(getattr(opts, "dynamic_photo_height", True))

    def _draw_photo_qr_strip(sx: float, sy_top: float, sw: float, sh_strip: float, idx_num: int, url_val: str):
        c.saveState()
        c.setFillColor(pal["header_bg"])
        c.setStrokeColor(pal["borde_int"])
        c.setLineWidth(0.45)
        c.roundRect(sx, sy_top - sh_strip, sw, sh_strip, 2, stroke=1, fill=1)
        q_s = sh_strip - 2.0 * mm
        lbl_max_w = sw - q_s - 5 * mm
        c.setFont(_F_BOLD, 7.0)
        c.setFillColor(pal["accent_dark"])
        c.drawString(sx + 2.2 * mm, sy_top - 4.4 * mm, f"FOTO {idx_num} — VER EN SERVIDOR")
        short_fn = os.path.basename(url_val) if url_val else "Sin enlace remoto"
        c.setFont(_F_REG, 6.2)
        c.setFillColor(pal["text_muted"])
        c.drawString(sx + 2.2 * mm, sy_top - 8.2 * mm, _wrap_text(short_fn, _F_REG, 6.2, lbl_max_w, 1)[0])
        c.setFont(_F_REG, 5.9)
        c.drawString(sx + 2.2 * mm, sy_top - 11.8 * mm, "Escanea o haz clic en el QR")
        c.restoreState()
        qr_target = url_val or _resolve_qr_value(asset, opts)
        _draw_qr_box(c, qr_target, sx + sw - q_s - 1.0 * mm, sy_top - sh_strip + 1.0 * mm, q_s, pal=pal)

    gap_p = 1.8 * mm if compact else 3.5 * mm
    if len(shown_photos) >= 2:
        if dyn:
            pair_h = max(42 * mm, avail_for_photos - strip_h - extra_h - (2.5 * mm if compact else 4.0 * mm))
        else:
            pair_h = (66 * mm if use_strip_qr else 78 * mm) if not extra_photos else (54 * mm if use_strip_qr else 64 * mm)
        pair_w = (content_w - gap_p) / 2.0
        for idx_p in range(2):
            px = margin + idx_p * (pair_w + gap_p)
            u_p = shown_urls[idx_p] if idx_p < len(shown_urls) else ""
            _draw_image_boxed(
                c,
                shown_photos[idx_p],
                px,
                y - pair_h,
                pair_w,
                pair_h,
                pal=pal,
                max_px=1200,
                grayscale=gray,
                img_cache=img_cache,
                link_url=u_p,
                cover=cover_fit,
                compact_frame=compact,
                corner_qr_val=(u_p or _resolve_qr_value(asset, opts)) if use_corner_qr else "",
                corner_qr_label=f"F{idx_p + 1}" if use_corner_qr else "",
                corner_qr_side=13.5 * mm,
            )
            if use_strip_qr:
                _draw_photo_qr_strip(px, y - pair_h - 1.0 * mm, pair_w, strip_h, idx_p + 1, u_p)
        y -= pair_h + (strip_h + 3.2 * mm if use_strip_qr else (2.0 * mm if compact else 3.0 * mm))

        if extra_photos:
            sh = 20 * mm
            gap_e = 1.8 * mm if compact else 3 * mm
            sw = (content_w - gap_e * (len(extra_photos) - 1)) / max(len(extra_photos), 1)
            sw = min(sw, (content_w - 2 * gap_e) / 3.0)
            for idx_e, sp in enumerate(extra_photos):
                sx = margin + idx_e * (sw + gap_e)
                u_e = extra_urls[idx_e] if idx_e < len(extra_urls) else ""
                if per_photo_qr and u_e and use_corner_qr:
                    _draw_image_boxed(c, sp, sx, y - sh, sw, sh, pal=pal, max_px=460, grayscale=gray, img_cache=img_cache, link_url=u_e, cover=cover_fit, compact_frame=compact, corner_qr_val=u_e, corner_qr_label=f"F{idx_e + 3}", corner_qr_side=11.0 * mm)
                elif per_photo_qr and u_e and sw >= 36 * mm:
                    q_e = 14.0 * mm
                    _draw_image_boxed(c, sp, sx, y - sh, sw - q_e - 1.5 * mm, sh, pal=pal, max_px=420, grayscale=gray, img_cache=img_cache, link_url=u_e, cover=cover_fit, compact_frame=compact)
                    _draw_qr_box(c, u_e, sx + sw - q_e, y - sh + (sh - q_e) / 2.0 - 1 * mm, q_e, label=f"F{idx_e + 3}", pal=pal)
                else:
                    _draw_image_boxed(c, sp, sx, y - sh, sw, sh, pal=pal, max_px=440, grayscale=gray, img_cache=img_cache, link_url=u_e, cover=cover_fit, compact_frame=compact)
            y -= sh + (2.0 * mm if compact else 3.0 * mm)
    else:
        u0 = shown_urls[0] if shown_urls else asset.primary_photo_url
        eff_strip = strip_h if (use_strip_qr and u0) else 0.0
        hero_h = max(48 * mm, avail_for_photos - eff_strip - 3.0 * mm) if dyn else (70 * mm if eff_strip else 84 * mm)
        _draw_image_boxed(
            c,
            shown_photos[0] if shown_photos else None,
            margin,
            y - hero_h,
            content_w,
            hero_h,
            pal=pal,
            max_px=1300,
            grayscale=gray,
            placeholder_text="Sin fotografía registrada para este bien",
            img_cache=img_cache,
            link_url=u0,
            cover=cover_fit,
            compact_frame=compact,
            corner_qr_val=(u0 or _resolve_qr_value(asset, opts)) if (use_corner_qr and u0) else "",
            corner_qr_label="F1" if (use_corner_qr and u0) else "",
            corner_qr_side=14.0 * mm,
        )
        if eff_strip:
            _draw_photo_qr_strip(margin, y - hero_h - 1.0 * mm, content_w, eff_strip, 1, u0)
            y -= hero_h + eff_strip + 3.2 * mm
        else:
            y -= hero_h + (2.0 * mm if compact else 3.0 * mm)

    if photo_prio:
        # Bloque ultra-compacto de 3 líneas para máximo protagonismo fotográfico
        box_h = 19.5 * mm
        c.saveState()
        c.setFillColor(colors.white)
        c.setStrokeColor(pal["borde_int"])
        c.setLineWidth(0.5)
        c.roundRect(margin, y - box_h, content_w, box_h, 2, stroke=1, fill=1)
        c.restoreState()
        line1 = "   |   ".join(p for p in (
            f"Marca: {asset.marca}" if asset.marca else "",
            f"Modelo: {asset.modelo}" if asset.modelo else "",
            f"Serie: {asset.serie}" if asset.serie else "",
            f"Color: {asset.color}" if asset.color else "",
            f"Placa: {asset.placa}" if asset.placa else "",
        ) if p) or "Sin especificaciones adicionales"
        line2 = "   |   ".join(p for p in (
            f"Local: {asset.local_sede}" if asset.local_sede else "",
            f"Oficina: {asset.oficina}" if asset.oficina else "",
            f"Resp.: {asset.responsable}" if asset.responsable else "",
            f"Estado: {asset.estado_conservacion}" if asset.estado_conservacion else "",
        ) if p)
        obs_c = " | ".join(p for p in (asset.otros, asset.observacion) if p).strip()
        if opts.include_accounting:
            obs_c = f"Cta: {asset.cuenta_contable or '—'} · Valor: {_format_money(asset.val_adq)}" + (f" · {obs_c}" if obs_c else "")
        _draw_wrapped(c, line1, margin + 2.5 * mm, y - 1.8 * mm, content_w - 5 * mm, _F_BOLD, 7.5, pal["text"], 1)
        _draw_wrapped(c, line2, margin + 2.5 * mm, y - 7.6 * mm, content_w - 5 * mm, _F_REG, 7.3, pal["text_muted"], 1)
        _draw_wrapped(c, f"Obs.: {obs_c or '—'}", margin + 2.5 * mm, y - 13.0 * mm, content_w - 5 * mm, _F_REG, 7.1, pal["text_muted"], 1)
        y -= box_h + 2.5 * mm
    else:
        # Bloques técnicos en rejilla de 2 columnas limpia
        sec_gap = 2.0 * mm if compact else 2.8 * mm
        rh = 5.0 * mm if compact else 5.5 * mm
        hdr_s = 5.0 * mm if compact else 5.5 * mm

        def _draw_kv_section(sec_title: str, rows_kv: List[Tuple[str, str, str, str]], cur_y: float) -> float:
            c.saveState()
            c.setFillColor(pal["group_bg"])
            c.rect(margin, cur_y - hdr_s, content_w, hdr_s, stroke=0, fill=1)
            c.setFillColor(pal["accent"])
            c.rect(margin, cur_y - hdr_s, 2.0, hdr_s, stroke=0, fill=1)
            c.setFont(_F_BOLD, 7.6 if compact else 8.0)
            c.setFillColor(pal["text"])
            c.drawString(margin + 3.8 * mm, cur_y - hdr_s + 1.4 * mm, sec_title)
            c.restoreState()
            cur_y -= hdr_s + 0.2 * mm

            half_w = content_w / 2.0
            lbl_w = 25 * mm if compact else 27 * mm
            val_w = half_w - lbl_w - 3 * mm
            for k1, v1, k2, v2 in rows_kv:
                c.saveState()
                c.setStrokeColor(pal["borde_int"])
                c.setLineWidth(0.4)
                c.rect(margin, cur_y - rh, content_w, rh, stroke=1, fill=0)
                c.line(margin + half_w, cur_y - rh, margin + half_w, cur_y)
                c.setFont(_F_BOLD, 7.0 if compact else 7.2)
                c.setFillColor(pal["text_muted"])
                c.drawString(margin + 2 * mm, cur_y - rh + 1.5 * mm, k1)
                c.setFont(_F_REG, 7.3 if compact else 7.6)
                c.setFillColor(pal["text"])
                c.drawString(margin + lbl_w, cur_y - rh + 1.5 * mm, _wrap_text(v1 or "—", _F_REG, 7.4, val_w, 1)[0])
                if k2:
                    c.setFont(_F_BOLD, 7.0 if compact else 7.2)
                    c.setFillColor(pal["text_muted"])
                    c.drawString(margin + half_w + 2 * mm, cur_y - rh + 1.5 * mm, k2)
                    c.setFont(_F_REG, 7.3 if compact else 7.6)
                    c.setFillColor(pal["text"])
                    c.drawString(margin + half_w + lbl_w, cur_y - rh + 1.5 * mm, _wrap_text(v2 or "—", _F_REG, 7.4, val_w, 1)[0])
                c.restoreState()
                cur_y -= rh
            return cur_y - sec_gap

        y = _draw_kv_section(
            "1. CARACTERÍSTICAS TÉCNICAS DEL BIEN",
            [
                ("Marca:", asset.marca, "Modelo:", asset.modelo),
                ("Serie:", asset.serie, "Color:", asset.color),
                ("Tipo:", asset.tipo, "Dimensiones:", asset.dimension),
                ("Estado / Sit.:", f"{asset.estado} {asset.situacion}".strip(), "Conservación:", asset.estado_conservacion),
            ],
            y,
        )

        y = _draw_kv_section(
            "2. UBICACIÓN Y ASIGNACIÓN PATRIMONIAL",
            [
                ("Local / Sede:", asset.local_sede, "Área:", asset.area),
                ("Oficina:", asset.oficina, "Fecha Inv.:", asset.fecha_inventariado),
                ("Responsable:", asset.responsable, "DNI Resp.:", asset.responsable_dni),
            ],
            y,
        )

        if opts.include_accounting:
            y = _draw_kv_section(
                "3. DATOS CONTABLES Y ADQUISICIÓN",
                [
                    ("Cuenta Cont.:", asset.cuenta_contable, "Doc. Adq.:", asset.nro_doc_adq),
                    ("Fecha Adq.:", asset.fech_adq, "Valor Adq.:", _format_money(asset.val_adq)),
                    ("Dep. Acum.:", _format_money(asset.dep_acumulada), "Valor Neto:", _format_money(asset.valor_neto)),
                ],
                y,
            )

        if has_vehicle:
            y = _draw_kv_section(
                "DATOS DE VEHÍCULO / MAQUINARIA",
                [
                    ("Placa:", asset.placa, "Año:", asset.anio),
                    ("Nro. Motor:", asset.nro_motor, "Nro. Chasis:", asset.nro_chasis),
                ],
                y,
            )

        # Observaciones / Detalles adicionales
        obs_txt = " | ".join(p for p in (asset.otros, asset.observacion) if p).strip() or "Sin observaciones registradas."
        obs_h = 10.5 * mm if compact else 12.5 * mm
        if y - obs_h > (footer_res + sig_h - 1 * mm):
            c.saveState()
            c.setStrokeColor(pal["borde_int"])
            c.setLineWidth(0.5)
            c.rect(margin, y - obs_h, content_w, obs_h, stroke=1, fill=0)
            c.setFont(_F_BOLD, 7.0)
            c.setFillColor(pal["text_muted"])
            c.drawString(margin + 2 * mm, y - 3.4 * mm, "DETALLES / OBSERVACIONES:")
            c.restoreState()
            _draw_wrapped(c, obs_txt, margin + 2 * mm, y - 4.3 * mm, content_w - 4 * mm, _F_REG, 7.2, pal["text"], max_lines=2 if compact else 3)
            y -= obs_h + 2.0 * mm

    # Bloque de firmas al pie (si está activado)
    if opts.include_signatures:
        sig_y = footer_res + 1.5 * mm
        sig_w = (content_w - 16 * mm) / 3.0
        labels_sig = [
            ("RESPONSABLE DEL BIEN", asset.responsable[:30] or "Firma y DNI"),
            ("INVENTARIADOR", "Nombre, Firma y DNI"),
            ("CONTROL PATRIMONIAL", "V° B° Jefatura / Comisión"),
        ]
        c.saveState()
        for idx, (stitle, ssub) in enumerate(labels_sig):
            sx = margin + idx * (sig_w + 8 * mm)
            c.setStrokeColor(pal["borde_ext"])
            c.setLineWidth(0.6)
            c.line(sx + 4 * mm, sig_y + 6.5 * mm, sx + sig_w - 4 * mm, sig_y + 6.5 * mm)
            c.setFont(_F_BOLD, 6.8)
            c.setFillColor(pal["text"])
            c.drawCentredString(sx + sig_w / 2.0, sig_y + 3.2 * mm, stitle)
            c.setFont(_F_REG, 6.3)
            c.setFillColor(pal["text_muted"])
            c.drawCentredString(sx + sig_w / 2.0, sig_y + 0.4 * mm, ssub)
        c.restoreState()

    f_note = _build_page_range_note([asset], asset.oficina or asset.local_sede) if getattr(opts, "include_print_guides", True) else ""
    _draw_page_footer(c, page_w, page_num, total_pages, pal, left_note=f_note, compact=compact)


# ==============================================================================
# FORMATO 2: FICHA INDIVIDUAL COMPACTA (2 BIENES POR HOJA A4 VERTICAL O HORIZONTAL)
# ==============================================================================
def _draw_compact_slot(
    c: rl_canvas.Canvas,
    asset: AssetPhotoRecord,
    local_photos: List[Optional[str]],
    x: float,
    y_top: float,
    w: float,
    h: float,
    opts: PhotoReportOptions,
    pal: dict,
    img_cache: dict,
):
    gray = not pal["es_color"]
    compact = bool(getattr(opts, "compact_margins", False))
    cover_fit = (getattr(opts, "image_fit", "contain") == "cover")
    photo_prio = (getattr(opts, "text_density", "full") == "photo_priority")
    qr_place = getattr(opts, "qr_placement", "header_or_below")
    per_photo_qr = bool(opts.include_qr and getattr(opts, "qr_content", "photo_url") == "photo_url")
    use_corner_qr = bool(per_photo_qr and qr_place == "corner_overlay")
    show_single_qr = bool(opts.include_qr and not per_photo_qr)
    pad = 1.8 * mm if compact else 3.0 * mm

    c.saveState()
    c.setFillColor(colors.white)
    c.setStrokeColor(pal["borde_int"])
    c.setLineWidth(0.5 if compact else 0.7)
    c.roundRect(x, y_top - h, w, h, 2.5, stroke=1, fill=1)
    hdr_h = 9.5 * mm if compact else 11 * mm
    c.setFillColor(pal["header_bg"])
    c.rect(x, y_top - hdr_h, w, hdr_h, stroke=0, fill=1)
    c.setFillColor(pal["accent"])
    c.rect(x, y_top - hdr_h, 2.5, hdr_h, stroke=0, fill=1)
    c.restoreState()

    qr_side = 15.5 * mm if show_single_qr else 0
    _draw_wrapped(c, asset.denominacion.upper(), x + 4.0 * mm, y_top - 1.2 * mm, w - 8 * mm, _F_BOLD, 8.4 if compact else 8.8, pal["text"], max_lines=1)
    c.saveState()
    c.setFont(_F_BOLD, 7.2 if compact else 7.6)
    c.setFillColor(pal["accent_dark"])
    c.drawString(
        x + 4.0 * mm,
        y_top - hdr_h + (2.0 * mm if compact else 2.4 * mm),
        f"PAT: {asset.codigo_patrimonial or 'S/C'}   |   INT: {asset.codigo_interno or 'S/C'}   |   {asset.estado_conservacion or '—'}",
    )
    c.restoreState()

    inner_y = y_top - hdr_h - pad
    inner_h = h - hdr_h - 2 * pad
    valid_photos = [p for p in local_photos if p]
    max_p = 1 if not opts.include_all_photos else max(1, min(3, int(opts.photos_per_asset)))
    shown_photos = valid_photos[:max_p]
    shown_urls = _resolve_photo_urls_for_shown(asset, len(shown_photos))

    # Si el slot es más alto que ancho (A4 Horizontal con 2 bienes lado a lado), fotos arriba + datos abajo
    vertical_card = (h > w * 1.05)
    if vertical_card:
        photo_h_tot = inner_h * (0.74 if photo_prio else 0.62)
        pw_tot = w - 2 * pad
        if len(shown_photos) >= 2:
            gap_h = 1.6 * mm if compact else 2.5 * mm
            ph_each = (photo_h_tot - gap_h) / 2.0
            q_s = 14.0 * mm if (per_photo_qr and not use_corner_qr) else 0
            iw = pw_tot - (q_s + 2 * mm if q_s else 0)
            for idx_p in range(2):
                py_b = inner_y - ph_each if idx_p == 0 else inner_y - photo_h_tot
                u_p = shown_urls[idx_p] if idx_p < len(shown_urls) else ""
                _draw_image_boxed(
                    c, shown_photos[idx_p], x + pad, py_b, iw, ph_each, pal, max_px=760, grayscale=gray, img_cache=img_cache,
                    link_url=u_p, cover=cover_fit, compact_frame=compact,
                    corner_qr_val=(u_p or _resolve_qr_value(asset, opts)) if use_corner_qr else "",
                    corner_qr_label=f"F{idx_p + 1}" if use_corner_qr else "", corner_qr_side=12.5 * mm,
                )
                if q_s:
                    _draw_qr_box(c, u_p or _resolve_qr_value(asset, opts), x + pad + iw + 2 * mm, py_b + (ph_each - q_s) / 2.0 - 1 * mm, q_s, label=f"Foto {idx_p + 1}", pal=pal)
        else:
            u0 = shown_urls[0] if shown_urls else asset.primary_photo_url
            _draw_image_boxed(
                c, shown_photos[0] if shown_photos else None, x + pad, inner_y - photo_h_tot, pw_tot, photo_h_tot, pal, max_px=860, grayscale=gray, img_cache=img_cache,
                link_url=u0, cover=cover_fit, compact_frame=compact,
                corner_qr_val=(u0 or _resolve_qr_value(asset, opts)) if (use_corner_qr and u0) else "",
                corner_qr_label="F1" if (use_corner_qr and u0) else "", corner_qr_side=13.0 * mm,
            )
        rx = x + pad
        rw = pw_tot
        ry = inner_y - photo_h_tot - 2.0 * mm
    else:
        photo_ratio = (0.60 if photo_prio else (0.50 if (per_photo_qr and not use_corner_qr) else 0.48))
        photo_w = w * photo_ratio
        if len(shown_photos) == 2:
            gap_v = 1.6 * mm if compact else 2.5 * mm
            half_h = (inner_h - gap_v) / 2.0
            q_s = 14.5 * mm if (per_photo_qr and not use_corner_qr) else 0
            img_w = photo_w - (q_s + 1.8 * mm if q_s else 0)
            for idx_p in range(2):
                py_bot = inner_y - half_h if idx_p == 0 else inner_y - inner_h
                u_p = shown_urls[idx_p] if idx_p < len(shown_urls) else ""
                _draw_image_boxed(
                    c, shown_photos[idx_p], x + pad, py_bot, img_w, half_h, pal, max_px=720, grayscale=gray, img_cache=img_cache,
                    link_url=u_p, cover=cover_fit, compact_frame=compact,
                    corner_qr_val=(u_p or _resolve_qr_value(asset, opts)) if use_corner_qr else "",
                    corner_qr_label=f"F{idx_p + 1}" if use_corner_qr else "", corner_qr_side=12.0 * mm,
                )
                if q_s:
                    q_y = py_bot + (half_h - q_s) / 2.0 - 1.0 * mm
                    _draw_qr_box(c, u_p or _resolve_qr_value(asset, opts), x + pad + img_w + 1.8 * mm, q_y, q_s, label=f"Foto {idx_p + 1}", pal=pal)
        elif len(shown_photos) >= 3:
            main_h = inner_h * 0.58
            q_top = 14.5 * mm if (per_photo_qr and not use_corner_qr) else 0
            u0 = shown_urls[0] if len(shown_urls) > 0 else ""
            _draw_image_boxed(
                c, shown_photos[0], x + pad, inner_y - main_h, photo_w - (q_top + 1.8 * mm if q_top else 0), main_h, pal, max_px=700, grayscale=gray, img_cache=img_cache,
                link_url=u0, cover=cover_fit, compact_frame=compact,
                corner_qr_val=(u0 or _resolve_qr_value(asset, opts)) if use_corner_qr else "",
                corner_qr_label="F1" if use_corner_qr else "", corner_qr_side=12.0 * mm,
            )
            if q_top:
                _draw_qr_box(c, u0 or _resolve_qr_value(asset, opts), x + pad + photo_w - q_top, inner_y - main_h + (main_h - q_top) / 2.0 - 1.0 * mm, q_top, label="Foto 1", pal=pal)
            mini_h = inner_h - main_h - 1.6 * mm
            mini_w = (photo_w - 1.6 * mm) / 2.0
            for idx, sp in enumerate(shown_photos[1:3]):
                mx = x + pad + idx * (mini_w + 1.6 * mm)
                u_m = shown_urls[idx + 1] if (idx + 1) < len(shown_urls) else ""
                if use_corner_qr:
                    _draw_image_boxed(c, sp, mx, inner_y - inner_h, mini_w, mini_h, pal, max_px=380, grayscale=gray, img_cache=img_cache, link_url=u_m, cover=cover_fit, compact_frame=compact, corner_qr_val=u_m, corner_qr_label=f"F{idx + 2}", corner_qr_side=11.0 * mm)
                elif per_photo_qr and mini_w >= 34 * mm:
                    q_m = 12.5 * mm
                    _draw_image_boxed(c, sp, mx, inner_y - inner_h, mini_w - q_m - 1.2 * mm, mini_h, pal, max_px=340, grayscale=gray, img_cache=img_cache, link_url=u_m, cover=cover_fit, compact_frame=compact)
                    _draw_qr_box(c, u_m or _resolve_qr_value(asset, opts), mx + mini_w - q_m, inner_y - inner_h + (mini_h - q_m) / 2.0 - 1 * mm, q_m, label=f"F{idx + 2}", pal=pal)
                else:
                    _draw_image_boxed(c, sp, mx, inner_y - inner_h, mini_w, mini_h, pal, max_px=340, grayscale=gray, img_cache=img_cache, link_url=u_m, cover=cover_fit, compact_frame=compact)
        else:
            u0 = shown_urls[0] if shown_urls else asset.primary_photo_url
            q_s = 15.5 * mm if (per_photo_qr and not use_corner_qr and u0) else 0
            img_w = photo_w - (q_s + 1.8 * mm if q_s else 0)
            _draw_image_boxed(
                c, shown_photos[0] if shown_photos else None, x + pad, inner_y - inner_h, img_w, inner_h, pal, max_px=800, grayscale=gray, img_cache=img_cache,
                link_url=u0, cover=cover_fit, compact_frame=compact,
                corner_qr_val=(u0 or _resolve_qr_value(asset, opts)) if (use_corner_qr and u0) else "",
                corner_qr_label="F1" if (use_corner_qr and u0) else "", corner_qr_side=13.0 * mm,
            )
            if q_s:
                _draw_qr_box(c, u0, x + pad + img_w + 1.8 * mm, inner_y - inner_h + (inner_h - q_s) / 2.0 - 1.0 * mm, q_s, label="Foto 1", pal=pal)

        rx = x + pad + photo_w + (2.5 * mm if compact else 3.5 * mm)
        rw = w - photo_w - 2 * pad - (2.5 * mm if compact else 3.5 * mm)
        ry = inner_y

    if show_single_qr:
        qr_val = _resolve_qr_value(asset, opts)
        _draw_qr_box(c, qr_val, x + w - qr_side - pad, y_top - h + pad, qr_side, pal=pal)

    if photo_prio:
        pairs = [
            ("Marca/Mod:", f"{asset.marca} {asset.modelo}".strip() or "—"),
            ("Serie:", asset.serie or "—"),
            ("Oficina:", asset.oficina or asset.local_sede or "—"),
            ("Responsable:", asset.responsable or "—"),
        ]
    else:
        pairs = [
            ("Marca / Modelo:", f"{asset.marca} {asset.modelo}".strip() or "—"),
            ("Serie / Color:", f"{asset.serie or 'S/S'}  •  {asset.color or '—'}"),
            ("Local / Sede:", asset.local_sede or "—"),
            ("Oficina:", asset.oficina or "—"),
            ("Responsable:", f"{asset.responsable or '—'} ({asset.responsable_dni})" if asset.responsable_dni else (asset.responsable or "—")),
            ("Estado / Fecha:", f"{asset.estado_conservacion or '—'}  •  {asset.fecha_inventariado or '—'}"),
        ]
        if opts.include_accounting:
            pairs.append(("Cuenta / Valor:", f"{asset.cuenta_contable or '—'}  •  {_format_money(asset.val_adq)}"))
        if asset.placa:
            pairs.append(("Placa / Motor:", f"{asset.placa}  •  {asset.nro_motor or '—'}"))
        obs = " | ".join(p for p in (asset.otros, asset.observacion) if p).strip()
        if obs:
            pairs.append(("Obs.:", obs))

    lbl_off = 20 * mm if (photo_prio or compact) else 25 * mm
    for k, v in pairs:
        if ry < y_top - h + 6 * mm:
            break
        c.saveState()
        c.setFont(_F_BOLD, 6.9 if compact else 7.2)
        c.setFillColor(pal["text_muted"])
        c.drawString(rx, ry - 3.0 * mm, k)
        c.restoreState()
        avail_v = rw - (qr_side + 2 * mm if (show_single_qr and ry < y_top - h + qr_side + 8 * mm) else 0)
        ry = _draw_wrapped(c, v, rx + lbl_off, ry - 0.4 * mm, max(18 * mm, avail_v - lbl_off), _F_REG, 7.1 if compact else 7.5, pal["text"], max_lines=1 if photo_prio else 2) - 1.2 * mm


# ==============================================================================
# FORMATOS 3 y 4: CATÁLOGO VISUAL EN TARJETAS (2x2 = 4/pág | 2x3 = 6/pág)
# ==============================================================================
def _draw_catalog_card(
    c: rl_canvas.Canvas,
    asset: AssetPhotoRecord,
    local_photos: List[Optional[str]],
    x: float,
    y_top: float,
    w: float,
    h: float,
    opts: PhotoReportOptions,
    pal: dict,
    img_cache: dict,
    compact_6: bool = False,
):
    gray = not pal["es_color"]
    compact = bool(getattr(opts, "compact_margins", False))
    cover_fit = (getattr(opts, "image_fit", "contain") == "cover")
    photo_prio = (getattr(opts, "text_density", "full") == "photo_priority")
    qr_place = getattr(opts, "qr_placement", "header_or_below")
    per_photo_qr = bool(opts.include_qr and getattr(opts, "qr_content", "photo_url") == "photo_url")
    use_corner_qr = bool(per_photo_qr and qr_place == "corner_overlay")

    c.saveState()
    c.setFillColor(colors.white)
    c.setStrokeColor(pal["borde_int"])
    c.setLineWidth(0.45 if compact else 0.6)
    c.roundRect(x, y_top - h, w, h, 2.2 if compact else 3.0, stroke=1, fill=1)
    # Acento superior sutil
    c.setFillColor(pal["accent"])
    c.rect(x, y_top - 1.5, w, 1.5, stroke=0, fill=1)
    c.restoreState()

    pad = 1.4 * mm if compact else 2.5 * mm
    if photo_prio:
        photo_h = h * (0.68 if compact_6 else 0.72)
    elif use_corner_qr:
        photo_h = h * (0.58 if compact_6 else 0.63)
    else:
        photo_h = h * (0.51 if compact_6 else 0.55)

    valid_photos = [p for p in local_photos if p]
    max_p = 1 if not opts.include_all_photos else max(1, min(2, int(opts.photos_per_asset)))
    shown_photos = valid_photos[:max_p]
    shown_urls = _resolve_photo_urls_for_shown(asset, len(shown_photos))
    c_qr_side = 11.2 * mm if compact_6 else 12.6 * mm

    if len(shown_photos) >= 2:
        gap_c = 1.2 * mm if compact else 1.8 * mm
        half_w = (w - 2 * pad - gap_c) / 2.0
        px_lim = 540 if compact_6 else 680
        for idx_p in range(2):
            u_p = shown_urls[idx_p] if idx_p < len(shown_urls) else ""
            _draw_image_boxed(
                c, shown_photos[idx_p],
                x + pad + idx_p * (half_w + gap_c), y_top - pad - photo_h, half_w, photo_h,
                pal=pal, max_px=px_lim, grayscale=gray, img_cache=img_cache,
                link_url=u_p, cover=cover_fit, compact_frame=compact,
                corner_qr_val=(u_p or _resolve_qr_value(asset, opts)) if use_corner_qr else "",
                corner_qr_label=f"F{idx_p + 1}" if use_corner_qr else "",
                corner_qr_side=c_qr_side,
            )
    else:
        u0 = shown_urls[0] if shown_urls else asset.primary_photo_url
        _draw_image_boxed(
            c, shown_photos[0] if shown_photos else None,
            x + pad, y_top - pad - photo_h, w - 2 * pad, photo_h,
            pal=pal, max_px=700 if compact_6 else 880, grayscale=gray, img_cache=img_cache,
            link_url=u0, cover=cover_fit, compact_frame=compact,
            corner_qr_val=(u0 or _resolve_qr_value(asset, opts)) if (use_corner_qr and u0) else "",
            corner_qr_label="F1" if (use_corner_qr and u0) else "",
            corner_qr_side=c_qr_side,
        )

    ty = y_top - pad - photo_h - (1.4 * mm if compact else 2.2 * mm)
    qr_list: List[Tuple[str, str]] = []
    if opts.include_qr and not use_corner_qr:
        if per_photo_qr and len(shown_photos) >= 2:
            for idx_q in range(2):
                u_q = shown_urls[idx_q] if idx_q < len(shown_urls) else ""
                qr_list.append((f"F{idx_q + 1}", u_q or _resolve_qr_value(asset, opts)))
        else:
            qr_list.append(("F1" if per_photo_qr else "", _resolve_qr_value(asset, opts)))

    if len(qr_list) >= 2:
        qr_side = (11.5 * mm if (compact_6 or photo_prio) else 14.0 * mm)
        qr_gap = 1.4 * mm
        qr_total_w = 2 * qr_side + qr_gap
    elif len(qr_list) == 1:
        qr_side = (11.8 * mm if (compact_6 or photo_prio) else 14.8 * mm)
        qr_gap = 0.0
        qr_total_w = qr_side
    else:
        qr_side = 0.0
        qr_gap = 0.0
        qr_total_w = 0.0

    txt_w = w - 2 * pad - (qr_total_w + 1.8 * mm if qr_total_w > 0 else 0)

    # Códigos destacados
    c.saveState()
    c.setFont(_F_BOLD, 7.2 if (compact_6 or photo_prio) else 8.0)
    c.setFillColor(pal["accent_dark"])
    c.drawString(x + pad, ty - 2.4 * mm, f"INT: {asset.codigo_interno or 'S/C'}  |  PAT: {asset.codigo_patrimonial or 'S/C'}")
    c.restoreState()
    ty -= 3.8 * mm

    # Denominación
    fs_den = 7.0 if (compact_6 or photo_prio) else 8.0
    ty = _draw_wrapped(c, asset.denominacion, x + pad, ty, txt_w, _F_BOLD, fs_den, pal["text"], max_lines=1 if photo_prio else 2) - 0.8 * mm

    # Detalles compactos
    fs_det = 6.3 if (compact_6 or photo_prio) else 7.0
    if photo_prio:
        summary_line = " · ".join(p for p in (asset.marca, asset.modelo, asset.oficina or asset.local_sede, asset.estado_conservacion) if p)
        if summary_line and ty > y_top - h + 3.0 * mm:
            _draw_wrapped(c, summary_line, x + pad, ty, txt_w, _F_REG, fs_det, pal["text_muted"], max_lines=1)
    else:
        mm_ser = " · ".join(p for p in (asset.marca, asset.modelo, f"S/N:{asset.serie}" if asset.serie else "") if p)
        if mm_ser and ty > y_top - h + 3.5 * mm:
            ty = _draw_wrapped(c, mm_ser, x + pad, ty, txt_w, _F_REG, fs_det, pal["text_muted"], max_lines=1) - 0.5 * mm

        loc_line = " · ".join(p for p in (asset.oficina or asset.local_sede, asset.estado_conservacion) if p)
        if loc_line and ty > y_top - h + 3.5 * mm:
            ty = _draw_wrapped(c, loc_line, x + pad, ty, txt_w, _F_REG, fs_det, pal["text_muted"], max_lines=1) - 0.5 * mm

        if asset.responsable and ty > y_top - h + 3.2 * mm:
            ty = _draw_wrapped(c, f"Resp: {asset.responsable}", x + pad, ty, txt_w, _F_REG, fs_det, pal["text_muted"], max_lines=1) - 0.4 * mm

        if opts.include_accounting and ty > y_top - h + 3.2 * mm:
            _draw_wrapped(c, f"Valor: {_format_money(asset.val_adq)} ({asset.cuenta_contable or '—'})", x + pad, ty, txt_w, _F_BOLD, fs_det, pal["text"], max_lines=1)

    if qr_list:
        qx_start = x + w - pad - qr_total_w
        qy = y_top - h + pad
        for idx_q, (q_lbl, q_val) in enumerate(qr_list):
            qx = qx_start + idx_q * (qr_side + qr_gap)
            _draw_qr_box(c, q_val, qx, qy, qr_side, label=q_lbl, pal=pal)


# ==============================================================================
# FORMATO 5: CATÁLOGO LISTADO FOTOGRÁFICO (A4 HORIZONTAL — 4 BIENES POR HOJA)
# ==============================================================================
def _draw_list_table_header(c: rl_canvas.Canvas, margin: float, y_top: float, col_widths: List[float], pal: dict) -> float:
    hdr_h = 7 * mm
    headers = ["#", "FOTOGRAFÍA", "CÓDIGOS", "DESCRIPCIÓN TÉCNICA", "UBICACIÓN / ESTADO", "OBSERVACIONES"]
    c.saveState()
    c.setFillColor(pal["header_bg"])
    c.setStrokeColor(pal["borde_ext"])
    c.setLineWidth(0.6)
    c.rect(margin, y_top - hdr_h, sum(col_widths), hdr_h, stroke=1, fill=1)
    c.setFont(_F_BOLD, 7.5)
    c.setFillColor(pal["header_fg"])
    cx = margin
    for title, cw in zip(headers, col_widths):
        c.drawCentredString(cx + cw / 2.0, y_top - 4.8 * mm, title)
        cx += cw
    c.restoreState()
    return y_top - hdr_h


def _draw_list_row(
    c: rl_canvas.Canvas,
    idx_num: int,
    asset: AssetPhotoRecord,
    local_photos: List[Optional[str]],
    margin: float,
    y_top: float,
    row_h: float,
    col_widths: List[float],
    opts: PhotoReportOptions,
    pal: dict,
    img_cache: dict,
    zebra: bool = False,
):
    gray = not pal["es_color"]
    total_w = sum(col_widths)
    c.saveState()
    if zebra:
        c.setFillColor(pal["zebra_bg"])
        c.rect(margin, y_top - row_h, total_w, row_h, stroke=0, fill=1)
    c.setStrokeColor(pal["borde_int"])
    c.setLineWidth(0.45)
    c.rect(margin, y_top - row_h, total_w, row_h, stroke=1, fill=0)
    cx = margin
    for cw in col_widths[:-1]:
        cx += cw
        c.line(cx, y_top - row_h, cx, y_top)
    c.restoreState()

    xs = [margin]
    for cw in col_widths[:-1]:
        xs.append(xs[-1] + cw)

    # Col 0: #
    c.saveState()
    c.setFont(_F_BOLD, 8)
    c.setFillColor(pal["text_muted"])
    c.drawCentredString(xs[0] + col_widths[0] / 2.0, y_top - row_h / 2.0 - 2.5, str(idx_num))
    c.restoreState()

    # Col 1: Foto(s) (estándar 2 fotos lado a lado, con opción Cover y QR en esquina)
    compact = bool(getattr(opts, "compact_margins", False))
    cover_fit = (getattr(opts, "image_fit", "contain") == "cover")
    qr_place = getattr(opts, "qr_placement", "header_or_below")
    per_photo_qr = bool(opts.include_qr and getattr(opts, "qr_content", "photo_url") == "photo_url")
    use_corner_qr = bool(per_photo_qr and qr_place == "corner_overlay")

    valid_photos = [p for p in local_photos if p]
    max_p = 1 if not opts.include_all_photos else max(1, min(2, int(opts.photos_per_asset)))
    shown_photos = valid_photos[:max_p]
    shown_urls = _resolve_photo_urls_for_shown(asset, len(shown_photos))
    pad = 1.0 * mm if compact else 1.6 * mm
    c_qr_s = min(12.2 * mm, row_h * 0.32)

    if len(shown_photos) >= 2:
        half = (col_widths[1] - 3 * pad) / 2.0
        for idx_p in range(2):
            u_p = shown_urls[idx_p] if idx_p < len(shown_urls) else ""
            _draw_image_boxed(
                c, shown_photos[idx_p], xs[1] + pad + idx_p * (half + pad), y_top - row_h + pad, half, row_h - 2 * pad,
                pal, max_px=560, grayscale=gray, img_cache=img_cache, link_url=u_p,
                cover=cover_fit, compact_frame=compact,
                corner_qr_val=(u_p or _resolve_qr_value(asset, opts)) if use_corner_qr else "",
                corner_qr_label=f"F{idx_p + 1}" if use_corner_qr else "", corner_qr_side=c_qr_s,
            )
    else:
        u0 = shown_urls[0] if shown_urls else asset.primary_photo_url
        _draw_image_boxed(
            c, shown_photos[0] if shown_photos else None, xs[1] + pad, y_top - row_h + pad, col_widths[1] - 2 * pad, row_h - 2 * pad,
            pal, max_px=640, grayscale=gray, img_cache=img_cache, link_url=u0,
            cover=cover_fit, compact_frame=compact,
            corner_qr_val=(u0 or _resolve_qr_value(asset, opts)) if (use_corner_qr and u0) else "",
            corner_qr_label="F1" if (use_corner_qr and u0) else "", corner_qr_side=c_qr_s,
        )

    # Col 2: Códigos + QR individual por cada foto (F1 / F2) si no está en esquina
    cy = y_top - 2.5 * mm
    cy = _draw_wrapped(c, f"PAT: {asset.codigo_patrimonial or 'S/C'}", xs[2] + 2 * mm, cy, col_widths[2] - 4 * mm, _F_BOLD, 7.6, pal["accent_dark"], 1) - 0.8 * mm
    cy = _draw_wrapped(c, f"INT: {asset.codigo_interno or 'S/C'}", xs[2] + 2 * mm, cy, col_widths[2] - 4 * mm, _F_BOLD, 7.6, pal["text"], 1) - 1.2 * mm
    if opts.include_qr and not use_corner_qr:
        if per_photo_qr and len(shown_photos) >= 2:
            gap_q = 1.6 * mm
            qs = min((col_widths[2] - 3.6 * mm - gap_q) / 2.0, row_h - 15 * mm)
            if qs >= 9 * mm:
                qx0 = xs[2] + (col_widths[2] - (2 * qs + gap_q)) / 2.0
                qy0 = y_top - row_h + 2 * mm
                for idx_q in range(2):
                    u_q = shown_urls[idx_q] if idx_q < len(shown_urls) else ""
                    _draw_qr_box(c, u_q or _resolve_qr_value(asset, opts), qx0 + idx_q * (qs + gap_q), qy0, qs, label=f"F{idx_q + 1}", pal=pal)
        else:
            qs = min(16.5 * mm, row_h - 15 * mm)
            if qs >= 9 * mm:
                _draw_qr_box(c, _resolve_qr_value(asset, opts), xs[2] + (col_widths[2] - qs) / 2.0, y_top - row_h + 2 * mm, qs, label="F1" if per_photo_qr else "", pal=pal)

    # Col 3: Descripción Técnica
    cy = y_top - 2.5 * mm
    cy = _draw_wrapped(c, asset.denominacion.upper(), xs[3] + 2 * mm, cy, col_widths[3] - 4 * mm, _F_BOLD, 7.8, pal["text"], 2) - 1.2 * mm
    spec_l1 = "  |  ".join(p for p in (f"Marca: {asset.marca}" if asset.marca else "", f"Mod: {asset.modelo}" if asset.modelo else "") if p)
    if spec_l1:
        cy = _draw_wrapped(c, spec_l1, xs[3] + 2 * mm, cy, col_widths[3] - 4 * mm, _F_REG, 7.1, pal["text_muted"], 1) - 0.8 * mm
    spec_l2 = "  |  ".join(p for p in (f"Serie: {asset.serie}" if asset.serie else "", f"Color: {asset.color}" if asset.color else "", f"Dim: {asset.dimension}" if asset.dimension else "") if p)
    if spec_l2:
        cy = _draw_wrapped(c, spec_l2, xs[3] + 2 * mm, cy, col_widths[3] - 4 * mm, _F_REG, 7.1, pal["text_muted"], 1) - 0.8 * mm
    if asset.placa:
        _draw_wrapped(c, f"Placa: {asset.placa}  Motor: {asset.nro_motor or '—'}", xs[3] + 2 * mm, cy, col_widths[3] - 4 * mm, _F_REG, 7.0, pal["text"], 1)

    # Col 4: Ubicación / Estado / Valor
    cy = y_top - 2.5 * mm
    cy = _draw_wrapped(c, f"Estado: {asset.estado_conservacion or '—'}", xs[4] + 2 * mm, cy, col_widths[4] - 4 * mm, _F_BOLD, 7.4, pal["text"], 1) - 0.8 * mm
    if asset.local_sede:
        cy = _draw_wrapped(c, f"Local: {asset.local_sede}", xs[4] + 2 * mm, cy, col_widths[4] - 4 * mm, _F_REG, 7.0, pal["text_muted"], 1) - 0.6 * mm
    if asset.oficina:
        cy = _draw_wrapped(c, f"Ofi: {asset.oficina}", xs[4] + 2 * mm, cy, col_widths[4] - 4 * mm, _F_REG, 7.0, pal["text_muted"], 2) - 0.6 * mm
    if asset.responsable:
        cy = _draw_wrapped(c, f"Resp: {asset.responsable}", xs[4] + 2 * mm, cy, col_widths[4] - 4 * mm, _F_REG, 6.9, pal["text_muted"], 1) - 0.6 * mm
    if opts.include_accounting:
        _draw_wrapped(c, f"Val: {_format_money(asset.val_adq)}", xs[4] + 2 * mm, cy, col_widths[4] - 4 * mm, _F_BOLD, 7.0, pal["text"], 1)

    # Col 5: Observaciones
    obs = " | ".join(p for p in (asset.otros, asset.observacion) if p).strip() or "—"
    _draw_wrapped(c, obs, xs[5] + 2 * mm, y_top - 2.5 * mm, col_widths[5] - 4 * mm, _F_REG, 7.0, pal["text_muted"], 4)


# ==============================================================================
# ORDENAMIENTO, ÍNDICES CLICABLES, MARCADORES PDF Y GUÍAS IMPRESAS
# ==============================================================================
def _nat_code_key(val: str) -> Tuple[int, int, str]:
    s = str(val or "").strip()
    if s.isdigit():
        return (0, int(s), s)
    m = re.match(r"^(\d+)", s)
    if m:
        return (0, int(m.group(1)), s.lower())
    return (1, 0, s.lower())


def _sort_assets(assets: List[AssetPhotoRecord], sort_key: str) -> List[AssetPhotoRecord]:
    if not sort_key or sort_key == "screen":
        return list(assets)
    if sort_key == "codigo_interno_asc":
        return sorted(assets, key=lambda a: (_nat_code_key(a.codigo_interno), a.asset_id))
    if sort_key == "codigo_patrimonial_asc":
        return sorted(assets, key=lambda a: (_nat_code_key(a.codigo_patrimonial), _nat_code_key(a.codigo_interno), a.asset_id))
    if sort_key == "denominacion_asc":
        return sorted(assets, key=lambda a: ((a.denominacion or "").lower(), _nat_code_key(a.codigo_interno), a.asset_id))
    if sort_key == "oficina_cod_asc":
        return sorted(assets, key=lambda a: ((a.local_sede or "").lower(), (a.oficina or "").lower(), _nat_code_key(a.codigo_interno), a.asset_id))
    return list(assets)


def _group_assets(assets: List[AssetPhotoRecord], group_by: str) -> List[Tuple[str, List[AssetPhotoRecord]]]:
    if group_by == "none":
        return [("", list(assets))]
    buckets: Dict[str, List[AssetPhotoRecord]] = {}
    for a in assets:
        if group_by == "oficina":
            key = f"{a.local_sede} — {a.oficina}".strip(" —") or "Sin Oficina"
        elif group_by == "local":
            key = a.local_sede or "Sin Local / Sede"
        elif group_by == "responsable":
            key = f"{a.responsable} ({a.responsable_dni})".strip() if a.responsable else "Sin Responsable"
        else:
            key = ""
        buckets.setdefault(key, []).append(a)
    return sorted(buckets.items(), key=lambda kv: kv[0].lower())


def _build_page_range_note(chunk: Sequence[AssetPhotoRecord], g_label: str = "") -> str:
    """Construye la guía impresa de pie de página (ej: 'INT: 06582 – 09921  ·  Oficina: ALMACÉN')."""
    if not chunk:
        return ""
    codes = [a.codigo_interno.strip() for a in chunk if a.codigo_interno and a.codigo_interno.strip()]
    if len(codes) >= 2:
        sorted_c = sorted(codes, key=_nat_code_key)
        rng = f"INT: {sorted_c[0]} – {sorted_c[-1]}" if sorted_c[0] != sorted_c[-1] else f"INT: {sorted_c[0]}"
    elif len(codes) == 1:
        rng = f"INT: {codes[0]}  ·  {chunk[0].denominacion[:34]}"
    else:
        rng = f"IDs: {chunk[0].asset_id} – {chunk[-1].asset_id}" if len(chunk) > 1 else f"ID: {chunk[0].asset_id}"
    sec = (g_label or (chunk[0].oficina if chunk else "") or "").strip()
    if sec and len(codes) != 1:
        return f"{rng}   •   {sec[:46]}"
    return rng


def _draw_thumb_tab(
    c: rl_canvas.Canvas,
    page_w: float,
    page_h: float,
    tab_index: int,
    tab_label: str,
    pal: dict,
):
    """Dibuja pestaña impresa escalonada en el borde derecho (Thumb Index) para ubicar secciones en papel."""
    if not tab_label:
        return
    tab_w = 5.2 * mm
    tab_h = 21.0 * mm
    usable_top = page_h - 24 * mm
    usable_bot = 16 * mm
    slots = 8
    step = max(tab_h * 0.7, (usable_top - usable_bot - tab_h) / max(slots - 1, 1))
    slot = tab_index % slots
    ty = max(usable_bot, usable_top - tab_h - slot * step)
    tx = page_w - tab_w

    c.saveState()
    c.setFillColor(pal["accent"])
    c.roundRect(tx, ty, tab_w + 1.5, tab_h, 1.8, stroke=0, fill=1)
    c.translate(tx + tab_w * 0.65, ty + tab_h / 2.0)
    c.rotate(90)
    c.setFont(_F_BOLD, 6.2)
    c.setFillColor(colors.white)
    c.drawCentredString(0, 0, tab_label[:11].upper())
    c.restoreState()


def _toc_capacities(page_h: float, opts: PhotoReportOptions) -> Tuple[int, int]:
    """Calcula `(filas_por_pag_grupos, items_por_pag_bienes_2cols)` según altura de hoja."""
    _, footer_res = _get_layout_metrics(opts)
    hdr_res = 20 * mm if getattr(opts, "compact_margins", False) else 30 * mm
    avail = max(80 * mm, page_h - hdr_res - footer_res - 10 * mm)
    rows_groups = max(10, int(avail / (6.4 * mm)))
    rows_per_col_assets = max(14, int(avail / (5.0 * mm)))
    return rows_groups, rows_per_col_assets * 2


def _draw_toc_groups_page(
    c: rl_canvas.Canvas,
    page_w: float,
    page_h: float,
    entries: List[Tuple[int, str, int, int, int]],  # (sec_num, group_name, asset_count, p_start, p_end)
    opts: PhotoReportOptions,
    pal: dict,
    logo_cache: dict,
    page_num: int,
    total_pages: int,
    toc_part_label: str = "",
):
    margin, _ = _get_layout_metrics(opts)
    compact = bool(getattr(opts, "compact_margins", False))
    content_w = page_w - 2 * margin
    sub = toc_part_label or "Haga clic en cualquier fila para ir directamente a esa sección"
    y = _draw_page_header(c, page_w, page_h, "ÍNDICE POR SECCIÓN / OFICINA", sub, opts, pal, logo_cache)

    # Cabecera de tabla
    hdr_h = 6.5 * mm
    c_num = 12 * mm
    c_cnt = 26 * mm
    c_pag = 34 * mm
    c_grp = content_w - (c_num + c_cnt + c_pag)

    c.saveState()
    c.setFillColor(pal["header_bg"])
    c.setStrokeColor(pal["borde_ext"])
    c.setLineWidth(0.5)
    c.rect(margin, y - hdr_h, content_w, hdr_h, stroke=1, fill=1)
    c.setFont(_F_BOLD, 7.6)
    c.setFillColor(pal["header_fg"])
    c.drawCentredString(margin + c_num / 2.0, y - 4.5 * mm, "SEC.")
    c.drawString(margin + c_num + 3 * mm, y - 4.5 * mm, "OFICINA / SEDE / GRUPO")
    c.drawCentredString(margin + c_num + c_grp + c_cnt / 2.0, y - 4.5 * mm, "BIENES")
    c.drawRightString(margin + content_w - 3 * mm, y - 4.5 * mm, "PÁGINAS")
    c.restoreState()
    y -= hdr_h

    row_h = 6.4 * mm
    for idx_r, (sec_num, g_name, cnt, p_start, p_end) in enumerate(entries):
        c.saveState()
        if idx_r % 2 == 1:
            c.setFillColor(pal["zebra_bg"])
            c.rect(margin, y - row_h, content_w, row_h, stroke=0, fill=1)
        c.setStrokeColor(pal["borde_int"])
        c.setLineWidth(0.35)
        c.line(margin, y - row_h, margin + content_w, y - row_h)

        # Insignia de número de sección (coincide con pestaña lateral impresa)
        c.setFillColor(pal["accent"])
        c.roundRect(margin + 2 * mm, y - row_h + 1.1 * mm, c_num - 4 * mm, row_h - 2.2 * mm, 1.2, stroke=0, fill=1)
        c.setFont(_F_BOLD, 7.2)
        c.setFillColor(colors.white)
        c.drawCentredString(margin + c_num / 2.0, y - row_h + 2.1 * mm, f"{sec_num:02d}")

        c.setFont(_F_BOLD, 8.0)
        c.setFillColor(pal["text"])
        lbl = _wrap_text(g_name or "Catálogo General", _F_BOLD, 8.0, c_grp - 6 * mm, 1)[0]
        c.drawString(margin + c_num + 3 * mm, y - row_h + 2.1 * mm, lbl)

        c.setFont(_F_REG, 8.0)
        c.setFillColor(pal["text_muted"])
        c.drawCentredString(margin + c_num + c_grp + c_cnt / 2.0, y - row_h + 2.1 * mm, f"{cnt:,}")

        p_txt = f"Pág. {p_start}" if p_start == p_end else f"Pág. {p_start} – {p_end}"
        c.setFont(_F_BOLD, 8.0)
        c.setFillColor(pal["accent_dark"])
        c.drawRightString(margin + content_w - 3 * mm, y - row_h + 2.1 * mm, p_txt)
        c.restoreState()

        # Enlace interno clicable directo a la primera página de la sección
        c.linkRect("", f"page_{p_start}", (margin, y - row_h, margin + content_w, y), relative=0, thickness=0)
        y -= row_h

    _draw_page_footer(c, page_w, page_num, total_pages, pal, left_note="Índice interactivo por sección (clicable en PDF y guía impresa)", compact=compact)


def _draw_toc_assets_page(
    c: rl_canvas.Canvas,
    page_w: float,
    page_h: float,
    entries: List[Tuple[str, str, str, int]],  # (cod_int, cod_pat, denominacion, target_page)
    opts: PhotoReportOptions,
    pal: dict,
    logo_cache: dict,
    page_num: int,
    total_pages: int,
    toc_part_label: str = "",
):
    margin, _ = _get_layout_metrics(opts)
    compact = bool(getattr(opts, "compact_margins", False))
    content_w = page_w - 2 * margin
    sub = toc_part_label or "Ordenado por Código Interno · Haga clic en cualquier bien para saltar a su fotografía"
    y_top = _draw_page_header(c, page_w, page_h, "ÍNDICE GENERAL DE BIENES POR CÓDIGO", sub, opts, pal, logo_cache)

    col_gap = 5 * mm
    col_w = (content_w - col_gap) / 2.0
    hdr_h = 5.8 * mm
    row_h = 5.0 * mm
    half = (len(entries) + 1) // 2
    cols_data = [entries[:half], entries[half:]]

    w_int = 15 * mm
    w_pat = 23 * mm
    w_pag = 11 * mm
    w_den = max(22 * mm, col_w - (w_int + w_pat + w_pag) - 3 * mm)

    for col_i, col_rows in enumerate(cols_data):
        if not col_rows:
            continue
        cx = margin + col_i * (col_w + col_gap)
        y = y_top
        c.saveState()
        c.setFillColor(pal["header_bg"])
        c.setStrokeColor(pal["borde_ext"])
        c.setLineWidth(0.45)
        c.rect(cx, y - hdr_h, col_w, hdr_h, stroke=1, fill=1)
        c.setFont(_F_BOLD, 6.7)
        c.setFillColor(pal["header_fg"])
        c.drawString(cx + 1.5 * mm, y - 4.0 * mm, "CÓD. INT")
        c.drawString(cx + w_int + 1.0 * mm, y - 4.0 * mm, "PATRIMONIAL")
        c.drawString(cx + w_int + w_pat + 1.0 * mm, y - 4.0 * mm, "DENOMINACIÓN")
        c.drawRightString(cx + col_w - 1.5 * mm, y - 4.0 * mm, "PÁG.")
        c.restoreState()
        y -= hdr_h

        for r_i, (c_int, c_pat, den, t_page) in enumerate(col_rows):
            c.saveState()
            if r_i % 2 == 1:
                c.setFillColor(pal["zebra_bg"])
                c.rect(cx, y - row_h, col_w, row_h, stroke=0, fill=1)
            c.setStrokeColor(pal["borde_int"])
            c.setLineWidth(0.25)
            c.line(cx, y - row_h, cx + col_w, y - row_h)

            c.setFont(_F_BOLD, 6.8)
            c.setFillColor(pal["accent_dark"])
            c.drawString(cx + 1.5 * mm, y - row_h + 1.5 * mm, (c_int or "S/C")[:9])

            c.setFont(_F_REG, 6.4)
            c.setFillColor(pal["text_muted"])
            c.drawString(cx + w_int + 1.0 * mm, y - row_h + 1.5 * mm, (c_pat or "—")[:13])

            c.setFont(_F_REG, 6.6)
            c.setFillColor(pal["text"])
            den_fit = _wrap_text(den or "Sin denominación", _F_REG, 6.6, w_den, 1)[0]
            c.drawString(cx + w_int + w_pat + 1.0 * mm, y - row_h + 1.5 * mm, den_fit)

            c.setFont(_F_BOLD, 7.0)
            c.setFillColor(pal["accent_dark"])
            c.drawRightString(cx + col_w - 1.5 * mm, y - row_h + 1.5 * mm, str(t_page))
            c.restoreState()

            c.linkRect("", f"page_{t_page}", (cx, y - row_h, cx + col_w, y), relative=0, thickness=0)
            y -= row_h

    _draw_page_footer(c, page_w, page_num, total_pages, pal, left_note="Índice alfabético/numérico de bienes (clicable en PDF y guía impresa)", compact=compact)


def _file_content_hash(path: str) -> str:
    """Hash MD5 rápido del archivo para evitar incluir la misma foto repetida bajo distinto nombre."""
    try:
        h = hashlib.md5()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return path


def _resolve_all_photos_map(
    assets: Sequence[AssetPhotoRecord],
    photos_dir: str,
    api_client,
    opts: PhotoReportOptions,
    progress_cb: Optional[Callable[[int, int, str], None]],
    cancel_event: Optional[threading.Event],
) -> Dict[int, List[Optional[str]]]:
    """Resuelve (y opcionalmente descarga) las rutas locales de fotos distintas necesarias para cada bien."""
    resolved: Dict[int, List[Optional[str]]] = {}
    fmt_max_map = {
        "individual_full": 5,
        "individual_compact": 3,
        "catalog_grid_4": 2,
        "catalog_grid_6": 2,
        "catalog_list": 2,
    }
    requested_max = 1 if not opts.include_all_photos else max(1, int(opts.photos_per_asset))
    max_per_asset = min(fmt_max_map.get(opts.format_key, 2), requested_max)
    total = len(assets)
    for idx, a in enumerate(assets):
        if cancel_event and cancel_event.is_set():
            break
        if progress_cb:
            progress_cb(idx + 1, total, f"Preparando fotos del bien {a.codigo_interno or a.asset_id} ({idx + 1}/{total})...")
        paths: List[Optional[str]] = []
        selected_urls: List[str] = []
        seen_hashes = set()
        remote_candidates: List[str] = []
        # 1. Priorizar fotos ya disponibles localmente en disco, descartando duplicados exactos por contenido (MD5)
        photo_seq = list(reversed(a.photos)) if getattr(opts, "photo_order", "oldest_first") == "newest_first" else list(a.photos)
        for ruta in photo_seq:
            lp = _resolve_local_photo_path(ruta, photos_dir)
            if lp:
                fh = _file_content_hash(lp)
                if fh not in seen_hashes:
                    seen_hashes.add(fh)
                    paths.append(lp)
                    selected_urls.append(_build_server_photo_url(ruta, api_client) or "")
                    if len(paths) >= max_per_asset:
                        break
            else:
                remote_candidates.append(ruta)
        # 2. Completar con descargas remotas solo si faltan fotos distintas y está habilitado
        if len(paths) < max_per_asset and opts.download_missing and api_client is not None:
            # Limitar intentos de descarga por bien para no atascar en registros históricos repetidos
            max_dl_tries = max(max_per_asset * 3, 6)
            for ruta in remote_candidates[:max_dl_tries]:
                if cancel_event and cancel_event.is_set():
                    break
                lp = _ensure_local_photo(ruta, photos_dir, api_client=api_client, download_missing=True)
                if lp:
                    fh = _file_content_hash(lp)
                    if fh not in seen_hashes:
                        seen_hashes.add(fh)
                        paths.append(lp)
                        selected_urls.append(_build_server_photo_url(ruta, api_client) or "")
                        if len(paths) >= max_per_asset:
                            break
        # Si no hubo archivo local pero sí rutas registradas en BD, conservar URL remota para el QR
        if not selected_urls and a.photos:
            u = _build_server_photo_url(a.photos[-1], api_client)
            if u:
                selected_urls.append(u)
        a.photo_urls = selected_urls
        a.primary_photo_url = selected_urls[0] if selected_urls else ""
        resolved[a.asset_id] = paths
    return resolved


def _render_single_pdf(
    assets: List[AssetPhotoRecord],
    photos_map: Dict[int, List[Optional[str]]],
    output_path: str,
    opts: PhotoReportOptions,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> str:
    _ensure_fonts()
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    pal = obtener_paleta_pdf(opts.color_mode)
    logo_cache: dict = {}
    img_cache: dict = {}

    fmt = opts.format_key
    page_size = _get_page_size(opts)
    page_w, page_h = page_size
    is_landscape = (page_w > page_h)
    margin, footer_res = _get_layout_metrics(opts)
    compact = bool(getattr(opts, "compact_margins", False))
    content_w = page_w - 2 * margin
    use_bookmarks = bool(getattr(opts, "include_bookmarks", True))
    use_guides = bool(getattr(opts, "include_print_guides", True))
    idx_mode = getattr(opts, "index_mode", "groups_and_assets") if len(assets) > 1 else "none"

    # 1. Ordenar y agrupar bienes
    ordered_assets = _sort_assets(assets, getattr(opts, "sort_assets", "screen"))
    grouped = _group_assets(ordered_assets, opts.group_by)

    list_rows = 3 if int(getattr(opts, "list_rows_per_page", 4)) == 3 else 4
    per_page_map = {
        "individual_full": 1,
        "individual_compact": 2,
        "catalog_grid_4": 4,
        "catalog_grid_6": 6,
        "catalog_list": list_rows,
    }
    per_page = per_page_map.get(fmt, 1)

    # 2. Planificar primero las páginas de contenido para calcular los números de página reales
    content_pages: List[Tuple[str, str, List[AssetPhotoRecord], int]] = []  # (kind, g_label, chunk, sec_idx)
    if opts.group_by == "none" or not opts.page_break_on_group:
        flat: List[Tuple[str, AssetPhotoRecord, int]] = []
        for g_i, (glbl, items) in enumerate(grouped, start=1):
            for it in items:
                flat.append((glbl, it, g_i))
        for i in range(0, len(flat), per_page):
            chunk_triples = flat[i:i + per_page]
            g_title = chunk_triples[0][0]
            sec_i = chunk_triples[0][2]
            content_pages.append((fmt, g_title, [x[1] for x in chunk_triples], sec_i))
    else:
        for g_i, (glbl, items) in enumerate(grouped, start=1):
            for i in range(0, len(items), per_page):
                content_pages.append((fmt, glbl, items[i:i + per_page], g_i))

    # 3. Calcular cuántas páginas de Portada + Índice preceden al contenido
    has_cover = bool(opts.include_cover and len(ordered_assets) > 1)
    cap_grp, cap_ast = _toc_capacities(page_h, opts)

    # Resumen por grupo/oficina (si no hay group_by explícito, usar oficina real de cada bien para un índice útil)
    want_grp_toc = idx_mode in ("groups_and_assets", "groups_only")
    want_ast_toc = idx_mode in ("groups_and_assets", "assets_only")

    # Contar entradas de grupos según content_pages
    grp_order_keys: List[str] = []
    grp_meta_tmp: Dict[str, List[int]] = {}  # key -> [count, first_content_idx, last_content_idx, sec_num]
    for c_i, (_k, glbl, ch, sec_i) in enumerate(content_pages):
        for a in ch:
            gkey = glbl if glbl else (f"{a.local_sede} — {a.oficina}".strip(" —") or "Catálogo General")
            if gkey not in grp_meta_tmp:
                grp_order_keys.append(gkey)
                grp_meta_tmp[gkey] = [0, c_i, c_i, len(grp_order_keys)]
            grp_meta_tmp[gkey][0] += 1
            grp_meta_tmp[gkey][2] = max(grp_meta_tmp[gkey][2], c_i)

    n_toc_grp_pages = math.ceil(len(grp_order_keys) / float(cap_grp)) if (want_grp_toc and grp_order_keys) else 0
    n_toc_ast_pages = math.ceil(len(ordered_assets) / float(cap_ast)) if (want_ast_toc and ordered_assets) else 0
    prefix_pages = (1 if has_cover else 0) + n_toc_grp_pages + n_toc_ast_pages

    # Construir entradas definitivas con número de página EXACTO (1-based)
    toc_group_entries: List[Tuple[int, str, int, int, int]] = []
    for gk in grp_order_keys:
        cnt, c_start, c_end, sec_num = grp_meta_tmp[gk]
        toc_group_entries.append((sec_num, gk, cnt, prefix_pages + c_start + 1, prefix_pages + c_end + 1))

    asset_page_map: Dict[int, int] = {}
    for c_i, (_k, _gl, ch, _si) in enumerate(content_pages):
        p_final = prefix_pages + c_i + 1
        for a in ch:
            asset_page_map.setdefault(a.asset_id, p_final)

    toc_asset_entries: List[Tuple[str, str, str, int]] = [
        (a.codigo_interno, a.codigo_patrimonial, a.denominacion, asset_page_map.get(a.asset_id, prefix_pages + 1))
        for a in sorted(ordered_assets, key=lambda x: (_nat_code_key(x.codigo_interno), _nat_code_key(x.codigo_patrimonial), x.asset_id))
    ]

    # 4. Ensamblar el plan maestro completo de páginas
    master_plan: List[Tuple[str, str, object, int]] = []
    if has_cover:
        master_plan.append(("cover", "", ordered_assets, 0))
    if n_toc_grp_pages:
        for t_i in range(n_toc_grp_pages):
            sl = toc_group_entries[t_i * cap_grp:(t_i + 1) * cap_grp]
            part = f"Página {t_i + 1} de {n_toc_grp_pages} · Haga clic en cualquier sección para navegar" if n_toc_grp_pages > 1 else ""
            master_plan.append(("toc_groups", part, sl, t_i))
    if n_toc_ast_pages:
        for t_i in range(n_toc_ast_pages):
            sl = toc_asset_entries[t_i * cap_ast:(t_i + 1) * cap_ast]
            part = f"Parte {t_i + 1} de {n_toc_ast_pages} · Ordenado por Código Interno (clicable)" if n_toc_ast_pages > 1 else ""
            master_plan.append(("toc_assets", part, sl, t_i))
    for k, glbl, ch, sec_i in content_pages:
        master_plan.append((k, glbl, ch, sec_i))

    total_pages = max(1, len(master_plan))
    c = rl_canvas.Canvas(output_path, pagesize=page_size)
    c.setTitle(f"Catálogo Fotográfico - {opts.entity_name or 'AcontarSoft'}")

    running_idx = 0
    seen_outline_groups = set()
    for p_idx, (kind, g_label, payload, meta_i) in enumerate(master_plan, start=1):
        if cancel_event and cancel_event.is_set():
            break
        if progress_cb:
            progress_cb(p_idx, total_pages, f"Generando página PDF {p_idx}/{total_pages}...")

        # Destino interno de página para enlaces del índice y marcadores PDF
        page_bk = f"page_{p_idx}"
        c.bookmarkPage(page_bk)

        if kind == "cover":
            if use_bookmarks:
                c.addOutlineEntry("Portada / Resumen Ejecutivo", page_bk, level=0)
            _draw_cover_page(c, page_w, page_h, payload, opts, pal, logo_cache)
            _draw_page_footer(c, page_w, p_idx, total_pages, pal, compact=compact)
            c.showPage()
            continue

        if kind == "toc_groups":
            if use_bookmarks and meta_i == 0:
                c.addOutlineEntry("Índice por Sección / Oficina", page_bk, level=0)
            _draw_toc_groups_page(c, page_w, page_h, payload, opts, pal, logo_cache, p_idx, total_pages, toc_part_label=g_label)
            c.showPage()
            continue

        if kind == "toc_assets":
            if use_bookmarks and meta_i == 0:
                c.addOutlineEntry("Índice General de Bienes por Código", page_bk, level=0)
            _draw_toc_assets_page(c, page_w, page_h, payload, opts, pal, logo_cache, p_idx, total_pages, toc_part_label=g_label)
            c.showPage()
            continue

        chunk: List[AssetPhotoRecord] = payload  # type: ignore[assignment]

        # Marcadores nativos del PDF (Nivel 0 = Grupo/Oficina, Nivel 1 = cada Bien)
        if use_bookmarks:
            grp_bk_title = g_label or (f"{chunk[0].local_sede} — {chunk[0].oficina}".strip(" —") if chunk else "") or "Catálogo de Bienes"
            if grp_bk_title not in seen_outline_groups:
                seen_outline_groups.add(grp_bk_title)
                c.addOutlineEntry(grp_bk_title[:68], page_bk, level=0, closed=False)
            for a_bk in chunk:
                a_key = f"asset_{a_bk.asset_id}_{p_idx}"
                c.bookmarkPage(a_key)
                c.addOutlineEntry(
                    f"{a_bk.codigo_interno or a_bk.codigo_patrimonial or a_bk.asset_id} — {a_bk.denominacion[:46]}",
                    a_key,
                    level=1,
                )

        # Etiqueta de pestaña lateral impresa (Thumb Tab)
        if g_label:
            tab_lbl = f"{meta_i:02d} {g_label[:7]}"
            tab_slot = max(0, meta_i - 1)
        elif chunk and chunk[0].codigo_interno:
            tab_lbl = f"INT {chunk[0].codigo_interno[:6]}"
            tab_slot = (p_idx - prefix_pages - 1) % 8
        else:
            tab_lbl = f"P.{p_idx}"
            tab_slot = (p_idx - prefix_pages - 1) % 8

        if kind == "individual_full":
            a = chunk[0]
            _draw_individual_full_page(
                c, a, photos_map.get(a.asset_id, []), opts, pal, logo_cache, img_cache, p_idx, total_pages
            )
            if use_guides:
                _draw_thumb_tab(c, page_w, page_h, tab_slot, tab_lbl, pal)
            c.showPage()
            continue

        # Formatos multipieza (compacto 2/pág, grilla 4/pág, grilla 6/pág, listado 3 o 4/pág)
        title_map = {
            "individual_compact": "FICHAS TÉCNICAS FOTOGRÁFICAS (COMPACTA)",
            "catalog_grid_4": "CATÁLOGO VISUAL DE BIENES PATRIMONIALES",
            "catalog_grid_6": "CATÁLOGO VISUAL COMPACTO DE BIENES",
            "catalog_list": "LISTADO FOTOGRÁFICO DE BIENES PATRIMONIALES",
        }
        sub_txt = g_label or opts.filter_summary or f"Total en reporte: {len(ordered_assets):,} bienes"
        y_start = _draw_page_header(c, page_w, page_h, title_map.get(kind, "CATÁLOGO"), sub_txt, opts, pal, logo_cache)
        avail_h = y_start - footer_res

        if kind == "individual_compact":
            gap = 2.6 * mm if compact else 4.5 * mm
            if is_landscape:
                slot_w = (content_w - gap) / 2.0
                for idx_s, a in enumerate(chunk):
                    sx = margin + idx_s * (slot_w + gap)
                    _draw_compact_slot(c, a, photos_map.get(a.asset_id, []), sx, y_start, slot_w, avail_h, opts, pal, img_cache)
                if len(chunk) == 2:
                    mid_x = margin + slot_w + gap / 2.0
                    c.saveState()
                    c.setDash(3, 3)
                    c.setStrokeColor(pal["borde_int"])
                    c.setLineWidth(0.5)
                    c.line(mid_x, footer_res, mid_x, y_start)
                    c.restoreState()
            else:
                slot_h = (avail_h - gap) / 2.0
                for idx_s, a in enumerate(chunk):
                    sy = y_start - idx_s * (slot_h + gap)
                    _draw_compact_slot(c, a, photos_map.get(a.asset_id, []), margin, sy, content_w, slot_h, opts, pal, img_cache)
                if len(chunk) == 2:
                    mid_y = y_start - slot_h - gap / 2.0
                    c.saveState()
                    c.setDash(3, 3)
                    c.setStrokeColor(pal["borde_int"])
                    c.setLineWidth(0.5)
                    c.line(margin, mid_y, page_w - margin, mid_y)
                    c.restoreState()

        elif kind in ("catalog_grid_4", "catalog_grid_6"):
            if kind == "catalog_grid_4":
                rows_n, cols_n = 2, 2
            else:
                rows_n, cols_n = (2, 3) if is_landscape else (3, 2)
            gx = 2.2 * mm if compact else 3.8 * mm
            gy = 2.2 * mm if compact else 3.8 * mm
            cw = (content_w - gx * (cols_n - 1)) / cols_n
            ch = (avail_h - gy * (rows_n - 1)) / rows_n
            for idx_c, a in enumerate(chunk):
                rr, cc = divmod(idx_c, cols_n)
                cx = margin + cc * (cw + gx)
                cy = y_start - rr * (ch + gy)
                p_list = photos_map.get(a.asset_id, [])
                _draw_catalog_card(
                    c, a, p_list,
                    cx, cy, cw, ch, opts, pal, img_cache,
                    compact_6=(kind == "catalog_grid_6"),
                )

        elif kind == "catalog_list":
            photo_prio = (getattr(opts, "text_density", "full") == "photo_priority")
            use_corner = (getattr(opts, "qr_placement", "header_or_below") == "corner_overlay" and getattr(opts, "qr_content", "photo_url") == "photo_url")
            if is_landscape:
                if list_rows == 3 or photo_prio:
                    w_photo = 104 * mm if use_corner else 96 * mm
                    w_cod = 28 * mm if use_corner else 38 * mm
                    w_desc = 58 * mm
                    w_ubi = 46 * mm
                else:
                    w_photo = 76 * mm if use_corner else 64 * mm
                    w_cod = 28 * mm if use_corner else 38 * mm
                    w_desc = 69 * mm
                    w_ubi = 52 * mm
                w_obs = max(24 * mm, content_w - (9 * mm + w_photo + w_cod + w_desc + w_ubi))
                col_w = [9 * mm, w_photo, w_cod, w_desc, w_ubi, w_obs]
            else:
                w_photo = content_w * (0.42 if (list_rows == 3 or photo_prio) else 0.34)
                w_cod = content_w * (0.14 if use_corner else 0.19)
                w_desc = content_w * 0.21
                w_ubi = content_w * 0.14
                w_obs = max(14 * mm, content_w - (8 * mm + w_photo + w_cod + w_desc + w_ubi))
                col_w = [8 * mm, w_photo, w_cod, w_desc, w_ubi, w_obs]

            y_cur = _draw_list_table_header(c, margin, y_start, col_w, pal)
            row_h = (y_cur - (footer_res + 1.0 * mm)) / float(list_rows)
            for idx_r, a in enumerate(chunk):
                running_idx += 1
                _draw_list_row(
                    c, running_idx, a, photos_map.get(a.asset_id, []),
                    margin, y_cur, row_h, col_w, opts, pal, img_cache,
                    zebra=(idx_r % 2 == 1),
                )
                y_cur -= row_h

        f_note = _build_page_range_note(chunk, g_label) if use_guides else ""
        _draw_page_footer(c, page_w, p_idx, total_pages, pal, left_note=f_note, compact=compact)
        if use_guides:
            _draw_thumb_tab(c, page_w, page_h, tab_slot, tab_lbl, pal)
        c.showPage()

    c.save()
    return output_path


def generate_photo_sheets_pdf(
    db_path: str,
    photos_dir: str,
    selected_asset_refs: Sequence[Tuple[int, str]],
    output_target: str,
    opts: PhotoReportOptions,
    api_client=None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[List[str], int]:
    """
    Punto de entrada principal para generar fichas individuales o catálogos PDF.
    - Si `opts.output_mode == 'single_pdf'`: `output_target` es la ruta del PDF consolidado.
    - Si `opts.output_mode == 'folder_per_asset'`: `output_target` es la carpeta destino donde
      se creará un PDF por cada bien (opcionalmente en subcarpetas por oficina).
    Retorna `(lista_pdfs_creados, total_bienes_procesados)`.
    """
    entidad_def, periodo_def, logo_def = _resolve_entity_meta(db_path)
    if not opts.entity_name:
        opts.entity_name = entidad_def
    if not opts.period_title:
        opts.period_title = periodo_def
    if not opts.logo_path:
        opts.logo_path = logo_def

    assets = load_assets_with_photos_for_report(db_path, selected_asset_refs)
    if not assets:
        return [], 0

    photos_map = _resolve_all_photos_map(
        assets, photos_dir=photos_dir, api_client=api_client, opts=opts,
        progress_cb=progress_cb, cancel_event=cancel_event,
    )
    if cancel_event and cancel_event.is_set():
        return [], 0

    created: List[str] = []
    if opts.output_mode == "folder_per_asset":
        os.makedirs(output_target, exist_ok=True)
        total = len(assets)
        for idx, a in enumerate(assets, start=1):
            if cancel_event and cancel_event.is_set():
                break
            if progress_cb:
                progress_cb(idx, total, f"Generando ficha PDF {idx}/{total}: {a.codigo_interno or a.asset_id}...")
            sub = _sanitize_filename(a.oficina or a.local_sede, "Sin_Oficina") if opts.subfolder_by_office else ""
            out_dir = os.path.join(output_target, sub) if sub else output_target
            os.makedirs(out_dir, exist_ok=True)
            stem = _sanitize_filename(
                f"{a.codigo_patrimonial}_{a.codigo_interno}" if a.codigo_patrimonial else (a.codigo_interno or f"ASSET_{a.asset_id}")
            )
            pdf_p = os.path.join(out_dir, f"FICHA_{stem}.pdf")
            if pdf_p in created or os.path.exists(pdf_p):
                pdf_p = os.path.join(out_dir, f"FICHA_{stem}_ID{a.asset_id}.pdf")
            single_opts = PhotoReportOptions(**{
                **opts.__dict__,
                "format_key": "individual_full",
                "include_cover": False,
                "group_by": "none",
                "index_mode": "none",
                "include_bookmarks": False,
                "include_print_guides": False,
            })
            _render_single_pdf([a], photos_map, pdf_p, single_opts)
            created.append(pdf_p)
        return created, len(created)

    out_pdf = _render_single_pdf(
        assets, photos_map, output_path=output_target, opts=opts,
        progress_cb=progress_cb, cancel_event=cancel_event,
    )
    return ([out_pdf] if os.path.isfile(out_pdf) else []), len(assets)
