#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Subidor Masivo de Fotos al Servidor AcontarSoft (Tkinter + CLI)
===============================================================
Cumple la especificación técnica de POST /query/response/upload_photo:
- Content-Type: multipart/form-data
- Campos enviados:
    * photo          (File Binary: image/jpeg o image/png)
    * id             (inventory_records.id desde BD local, o "0" si no existe)
    * user_id        (users.id)
    * codigo_interno (extraído del nombre [CODIGO_INTERNO]_FOTO_[INDICE])
    * filename       (nombre del archivo)

Características para grandes volúmenes:
- Subida en paralelo con sesiones HTTPS reutilizables (keep-alive).
- Reintentos automáticos con backoff exponencial en errores temporales.
- Caché SQLite persistente por servidor para reanudar sin duplicar subidas.
- Botón "Probar 1 Foto" para verificar la respuesta JSON real antes de subir en masa.
- Conversión/compresión automática opcional si una imagen no es JPG/PNG o supera 9.5 MB.
- Interfaz Tkinter paginada (no se congela con decenas de miles de fotos),
  ETA en vivo, filtros, búsqueda y reporte CSV.
"""

import argparse
import configparser
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests
    from requests.adapters import HTTPAdapter
    HAS_REQUESTS = True
except ImportError:
    requests = None  # type: ignore[assignment]
    HTTPAdapter = None  # type: ignore[assignment]
    HAS_REQUESTS = False

try:
    from PIL import Image, ImageOps
    HAS_PIL = True
except ImportError:
    Image = None
    ImageOps = None
    HAS_PIL = False

try:
    from PIL import ImageTk
    HAS_IMAGETK = True
except Exception:
    ImageTk = None
    HAS_IMAGETK = False

APP_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = str(APP_DIR / "config.ini")
DEFAULT_CACHE_PATH = str(APP_DIR / "cache_subida_fotos.sqlite3")
DEFAULT_ENDPOINT = "/query/response/upload_photo"
DEFAULT_SYNC_ENDPOINT = "/query/response/initial_sync"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".jfif"}
MAX_BYTES_SAFE = int(9.5 * 1024 * 1024)
PAGE_SIZE = 1000

PAT_ASSET_FOTO = re.compile(r"^(?:ASSET_)?([A-Za-z0-9\-]+)_FOTO_\d+$", re.IGNORECASE)
PAT_CODE_PREFIX = re.compile(r"^code_([A-Za-z0-9\-]+)(?:_|$)", re.IGNORECASE)
PAT_LEAD_TOKEN = re.compile(r"^([A-Za-z0-9\-]+)")


@dataclass
class UploadItem:
    source_path: str
    filename: str
    size: int
    mtime_ns: int
    codigo_interno: str
    record_id: int = 0
    denominacion: str = ""
    server_photo_count: int = 0
    server_photo_urls: Tuple[str, ...] = ()
    status: str = "pendiente"  # "pendiente", "subida", "omitida_cache", "ya_en_servidor", "error"
    http_code: int = 0
    foto_url: str = ""
    foto_path: str = ""
    server_record_id: str = ""
    server_photo_id: str = ""
    code_mismatch: bool = False
    message: str = ""


def format_eta(seconds: float) -> str:
    if seconds < 0 or seconds > 86400 * 7:
        return "--"
    sec = int(round(seconds))
    if sec < 60:
        return f"{sec}s"
    mins, s = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {s:02d}s"
    hrs, m = divmod(mins, 60)
    return f"{hrs}h {m:02d}m"


def format_speed_eta(done: int, total: int, start_time: float) -> str:
    elapsed = max(0.001, time.monotonic() - start_time)
    if done <= 0:
        return ""
    rate = done / elapsed
    remaining = max(0, total - done) / max(0.001, rate)
    return f"{rate:.2f} fotos/s | Restante: ~{format_eta(remaining)}"


def load_projects_from_config(config_path: str = DEFAULT_CONFIG_PATH) -> List[Dict[str, str]]:
    """Lee los proyectos configurados en config.ini (api_url, db_file, name)."""
    projects: List[Dict[str, str]] = []
    if not os.path.exists(config_path):
        return [
            {
                "key": "proyecto_1",
                "name": "Proyecto 1 (api.acontarsac.com)",
                "api_url": "https://api.acontarsac.com",
                "photos_url": "https://admin.acontarsac.com/public",
                "db_file": str(APP_DIR / "orap2022.db"),
            }
        ]

    cp = configparser.ConfigParser()
    try:
        cp.read(config_path, encoding="utf-8")
    except Exception:
        cp.read(config_path)

    active = cp.get("Projects", "active_project", fallback="").strip()

    for section in cp.sections():
        if section.startswith("Project_"):
            key = section[len("Project_"):]
            api_url = cp.get(section, "api_url", fallback="https://api.acontarsac.com").strip()
            photos_url = cp.get(section, "photos_url", fallback="https://admin.acontarsac.com/public").strip()
            name = cp.get(section, "name", fallback=key).strip()
            db_file = cp.get(section, "db_file", fallback="orap2022.db").strip()
            if db_file and not os.path.isabs(db_file):
                db_file = str(APP_DIR / db_file)
            projects.append({
                "key": key,
                "name": name,
                "api_url": api_url,
                "photos_url": photos_url,
                "db_file": db_file,
                "active": "1" if key == active else "0",
            })

    if not projects:
        projects.append({
            "key": "default",
            "name": "Servidor AcontarSac",
            "api_url": "https://api.acontarsac.com",
            "photos_url": "https://admin.acontarsac.com/public",
            "db_file": str(APP_DIR / "orap2022.db"),
            "active": "1",
        })

    projects.sort(key=lambda p: (0 if p.get("active") == "1" else 1, p["name"]))
    return projects


def extract_codigo_interno(filename: str) -> str:
    """
    Extrae el codigo_interno del nombre del archivo:
    - 10609_FOTO_1.jpg -> 10609
    - ASSET_PAT-2023-001_FOTO_1.jpg -> PAT-2023-001
    - code_10609_2026...jpg -> 10609
    """
    stem = Path(filename).stem.strip()
    m = PAT_ASSET_FOTO.match(stem)
    if m:
        return m.group(1).strip().upper()
    m2 = PAT_CODE_PREFIX.match(stem)
    if m2:
        return m2.group(1).strip().upper()
    m3 = PAT_LEAD_TOKEN.match(stem)
    if m3:
        return m3.group(1).strip().upper()
    return stem.upper()


def _normalize_code_variants(code: str) -> List[str]:
    """Devuelve variantes del código (exacta y sin ceros a la izquierda si es numérico)."""
    raw = str(code or "").strip().upper()
    if not raw:
        return []
    variants = [raw]
    if raw.isdigit():
        stripped = raw.lstrip("0") or "0"
        if stripped != raw:
            variants.append(stripped)
    return variants


def lookup_record_info(record_map: Dict[str, Tuple[int, str]], code: str) -> Tuple[int, str]:
    for v in _normalize_code_variants(code):
        if v in record_map:
            return record_map[v]
    return 0, ""


def lookup_record_id(record_map: Dict[str, Any], code: str) -> int:
    for v in _normalize_code_variants(code):
        if v in record_map:
            val = record_map[v]
            return val[0] if isinstance(val, tuple) else int(val)
    return 0


def _codes_match(code_a: str, code_b: str) -> bool:
    """Compara dos códigos internos ignorando espacios, mayúsculas y ceros a la izquierda."""
    va = set(_normalize_code_variants(code_a))
    vb = set(_normalize_code_variants(code_b))
    if not va or not vb:
        return True
    return bool(va & vb)


def _post_json_request(url: str, payload: dict, timeout: int = 120) -> Tuple[int, dict]:
    """Envía un POST JSON usando requests si existe o urllib.request (librería estándar)."""
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "PostmanRuntime/7.55.1",
    }
    if HAS_REQUESTS and requests is not None:
        resp = requests.post(
            url,
            json=payload,
            headers=headers,
            timeout=timeout,
        )
        try:
            data = resp.json()
        except Exception:
            data = {"success": False, "message": resp.text[:300]}
        return int(resp.status_code), data

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers=headers,
    )
    ctx = ssl.create_default_context() if url.lower().startswith("https://") else None
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            status = int(getattr(resp, "status", resp.getcode()))
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        status = int(e.code)
        raw = e.read().decode("utf-8", errors="replace")

    try:
        data = json.loads(raw)
    except Exception:
        data = {"success": False, "message": raw[:300]}
    return status, data


def resolve_public_photo_url(ruta_foto: str, photos_base_url: str) -> str:
    """Construye la URL pública descargable de una foto registrada en asset_photos."""
    if not ruta_foto:
        return ""
    r = str(ruta_foto).strip()
    if r.startswith("http://") or r.startswith("https://"):
        return r
    clean = r.replace("\\", "/").lstrip("/")
    base = (photos_base_url or "https://admin.acontarsac.com/public").rstrip("/")
    if clean.startswith("public/"):
        clean = clean[len("public/"):]
    if clean.startswith("uploads/"):
        return f"{base}/{clean}"
    if clean.startswith("photos/"):
        return f"{base}/uploads/{clean}"
    return f"{base}/uploads/photos/{clean}"


def lookup_server_photos(
    photo_map: Dict[str, List[str]],
    record_id: int,
    codigo_interno: str,
) -> List[str]:
    """Devuelve la lista deduplicada de rutas de fotos ya existentes en el servidor para este bien."""
    found: List[str] = []
    seen = set()

    if record_id > 0:
        for u in photo_map.get(f"ID:{record_id}", ()):
            if u not in seen:
                seen.add(u)
                found.append(u)

    for v in _normalize_code_variants(codigo_interno):
        for u in photo_map.get(f"COD:{v}", ()):
            if u not in seen:
                seen.add(u)
                found.append(u)

    return found


def fetch_server_record_map(
    base_url: str,
    limit: int = 200000,
    sync_endpoint: str = DEFAULT_SYNC_ENDPOINT,
    cache_path: str = DEFAULT_CACHE_PATH,
    timeout: int = 120,
) -> Tuple[Dict[str, Tuple[int, str]], Dict[str, List[str]], int, int]:
    """
    Descarga los `inventory_records` y `asset_photos` reales directamente desde
    el servidor (POST /query/response/initial_sync) para obtener:
      - record_map: `{codigo_interno -> (id_real_servidor, denominacion)}`
      - photo_map:  `{"ID:<id>" / "COD:<cod>" -> [ruta_foto, ...]}`
    y los guarda en caché SQLite.
    """
    url = base_url.rstrip("/") + "/" + sync_endpoint.lstrip("/")
    status, resp = _post_json_request(url, {"limit": int(limit)}, timeout=timeout)
    if status == 422 and limit > 20000:
        status, resp = _post_json_request(url, {"limit": 20000}, timeout=timeout)
    if status not in (200, 201) or not isinstance(resp, dict):
        raise RuntimeError(f"Error al consultar initial_sync (HTTP {status}): {resp}")

    data = resp.get("data", resp)
    if not isinstance(data, dict):
        raise RuntimeError("Respuesta inesperada de initial_sync (sin objeto 'data').")

    records = data.get("inventory_records") or []
    if not records and data.get("assets"):
        records = data.get("assets") or []

    asset_photos = data.get("asset_photos") or []

    mapping: Dict[str, Tuple[int, str]] = {}
    rows_to_save: List[Tuple[str, str, int, str]] = []
    photo_map: Dict[str, List[str]] = {}
    photo_rows_set = set()
    norm_url = base_url.rstrip("/").lower()

    def _add_photo_ref(key: str, ruta: str):
        r = str(ruta or "").strip()
        if not r:
            return
        pair = (key, r)
        if pair not in photo_rows_set:
            photo_rows_set.add(pair)
            photo_map.setdefault(key, []).append(r)

    for rec in records:
        if not isinstance(rec, dict):
            continue
        rec_id = rec.get("id")
        if rec_id is None:
            continue
        rid = int(rec_id)
        denom = str(rec.get("denominacion") or "").strip()
        cod_int = rec.get("codigo_interno")
        cod_pat = rec.get("codigo_patrimonial")
        foto_u = str(rec.get("foto_url") or "").strip()

        if cod_int is not None and str(cod_int).strip():
            for k in _normalize_code_variants(str(cod_int)):
                if k not in mapping:
                    mapping[k] = (rid, denom)
                    rows_to_save.append((norm_url, k, rid, denom))
                if foto_u:
                    _add_photo_ref(f"COD:{k}", foto_u)
        if cod_pat is not None and str(cod_pat).strip():
            for pk in _normalize_code_variants(str(cod_pat)):
                if pk not in mapping:
                    mapping[pk] = (rid, denom)
                    rows_to_save.append((norm_url, pk, rid, denom))
        if foto_u:
            _add_photo_ref(f"ID:{rid}", foto_u)

    active_photo_count = 0
    for ap in asset_photos:
        if not isinstance(ap, dict):
            continue
        if ap.get("deleted_at") not in (None, "", "null"):
            continue
        ruta = str(ap.get("ruta_foto") or "").strip()
        if not ruta:
            continue
        active_photo_count += 1
        aid = ap.get("asset_id")
        if aid is not None and str(aid).strip().isdigit() and int(aid) > 0:
            _add_photo_ref(f"ID:{int(aid)}", ruta)
        cod = ap.get("codigo_interno")
        if cod is not None and str(cod).strip():
            for k in _normalize_code_variants(str(cod)):
                _add_photo_ref(f"COD:{k}", ruta)

    photo_rows_to_save = [(norm_url, k, r) for (k, r) in photo_rows_set]

    # Persistir en caché SQLite para reutilizar sin volver a descargar
    cache = UploadCache(cache_path)
    try:
        cache.open()
        if rows_to_save:
            cache.replace_server_records(norm_url, rows_to_save)
        cache.replace_server_photos(norm_url, photo_rows_to_save)
    finally:
        cache.close()

    return mapping, photo_map, len(records), active_photo_count


def load_server_maps_from_cache(
    base_url: str,
    cache_path: str = DEFAULT_CACHE_PATH,
) -> Tuple[Dict[str, Tuple[int, str]], Dict[str, List[str]]]:
    cache = UploadCache(cache_path)
    try:
        cache.open()
        norm_url = base_url.rstrip("/").lower()
        return cache.get_server_records(norm_url), cache.get_server_photos(norm_url)
    except Exception:
        return {}, {}
    finally:
        cache.close()


def load_local_asset_photos_map(db_path: str) -> Dict[str, List[str]]:
    """Lee las fotos existentes en `asset_photos` e `inventory_records.foto_url` desde SQLite local."""
    photo_map: Dict[str, List[str]] = {}
    seen = set()
    if not db_path or not os.path.isfile(db_path):
        return photo_map

    def _add(k: str, r: str):
        r = str(r or "").strip()
        if r and (k, r) not in seen:
            seen.add((k, r))
            photo_map.setdefault(k, []).append(r)

    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "asset_photos" in tables:
            for aid, cod, ruta in cur.execute(
                "SELECT asset_id, codigo_interno, ruta_foto FROM asset_photos "
                "WHERE deleted_at IS NULL AND COALESCE(TRIM(ruta_foto), '') <> ''"
            ):
                if aid is not None and str(aid).strip().isdigit() and int(aid) > 0:
                    _add(f"ID:{int(aid)}", ruta)
                if cod is not None and str(cod).strip():
                    for v in _normalize_code_variants(str(cod)):
                        _add(f"COD:{v}", ruta)
        if "inventory_records" in tables:
            cols = {r[1] for r in cur.execute("PRAGMA table_info(inventory_records)")}
            if "foto_url" in cols:
                for rid, cod, fu in cur.execute(
                    "SELECT id, codigo_interno, foto_url FROM inventory_records "
                    "WHERE COALESCE(TRIM(foto_url), '') <> ''"
                ):
                    if rid is not None:
                        _add(f"ID:{int(rid)}", fu)
                    if cod is not None and str(cod).strip():
                        for v in _normalize_code_variants(str(cod)):
                            _add(f"COD:{v}", fu)
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return photo_map


def load_record_id_map(db_path: str) -> Dict[str, Tuple[int, str]]:
    """
    Carga un diccionario {codigo_interno / codigo_patrimonial -> (inventory_records.id, denominacion)}
    desde la base de datos SQLite local (orap2022.db), tolerando ceros a la izquierda.
    """
    mapping: Dict[str, Tuple[int, str]] = {}
    if not db_path or not os.path.isfile(db_path):
        return mapping

    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        tables = {
            r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "inventory_records" in tables:
            cols = {
                r[1] for r in cur.execute("PRAGMA table_info(inventory_records)")
            }
            has_pat = "codigo_patrimonial" in cols
            has_den = "denominacion" in cols
            if "id" in cols and "codigo_interno" in cols:
                pat_expr = "codigo_patrimonial" if has_pat else "''"
                den_expr = "denominacion" if has_den else "''"
                query = f"SELECT id, codigo_interno, {pat_expr}, {den_expr} FROM inventory_records"
                for rec_id, cod_int, cod_pat, denom in cur.execute(query):
                    if rec_id is None:
                        continue
                    rid = int(rec_id)
                    den_txt = str(denom or "").strip()
                    if cod_int is not None and str(cod_int).strip():
                        for k in _normalize_code_variants(str(cod_int)):
                            mapping.setdefault(k, (rid, den_txt))
                    if cod_pat is not None and str(cod_pat).strip():
                        for pk in _normalize_code_variants(str(cod_pat)):
                            mapping.setdefault(pk, (rid, den_txt))
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return mapping


# ==============================================================================
# CACHÉ PERSISTENTE DE SUBIDAS (REANUDACIÓN)
# ==============================================================================
class UploadCache:
    """Registra en SQLite cada foto subida por servidor para evitar duplicados al reanudar."""

    def __init__(self, db_path: str = DEFAULT_CACHE_PATH):
        self.db_path = db_path
        self.conn: Optional[sqlite3.Connection] = None
        self._lock = threading.Lock()
        self.mem: Dict[Tuple[str, str], Tuple[int, int, str, int, str, str, str, str]] = {}

    def open(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS upload_cache (
                path_key TEXT NOT NULL,
                base_url TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                status TEXT NOT NULL,
                http_code INTEGER DEFAULT 0,
                foto_url TEXT DEFAULT '',
                foto_path TEXT DEFAULT '',
                server_record_id TEXT DEFAULT '',
                message TEXT DEFAULT '',
                updated_at TEXT DEFAULT '',
                PRIMARY KEY (path_key, base_url)
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS server_records_cache (
                base_url TEXT NOT NULL,
                code_key TEXT NOT NULL,
                record_id INTEGER NOT NULL,
                denominacion TEXT DEFAULT '',
                PRIMARY KEY (base_url, code_key)
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS server_photos_cache (
                base_url TEXT NOT NULL,
                lookup_key TEXT NOT NULL,
                ruta_foto TEXT NOT NULL,
                PRIMARY KEY (base_url, lookup_key, ruta_foto)
            )
            """
        )
        self.conn.commit()
        cur = self.conn.execute(
            """
            SELECT path_key, base_url, size, mtime_ns, status, http_code,
                   foto_url, foto_path, server_record_id, message
            FROM upload_cache
            """
        )
        for row in cur:
            self.mem[(row[0], row[1])] = row[2:]

    @staticmethod
    def _key(path: str, base_url: str) -> Tuple[str, str]:
        return (os.path.normcase(os.path.abspath(path)), base_url.rstrip("/").lower())

    def get_success(self, path: str, base_url: str, size: int, mtime_ns: int):
        entry = self.mem.get(self._key(path, base_url))
        if entry is not None and entry[0] == size and entry[1] == mtime_ns and entry[2] == "subida":
            return entry
        return None

    def save_result(self, item: UploadItem, base_url: str) -> None:
        key = self._key(item.source_path, base_url)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        val = (
            item.size,
            item.mtime_ns,
            item.status,
            item.http_code,
            item.foto_url,
            item.foto_path,
            item.server_record_id,
            item.message,
        )
        with self._lock:
            self.mem[key] = val
            if self.conn is not None:
                self.conn.execute(
                    """
                    INSERT INTO upload_cache (
                        path_key, base_url, size, mtime_ns, status, http_code,
                        foto_url, foto_path, server_record_id, message, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(path_key, base_url) DO UPDATE SET
                        size=excluded.size,
                        mtime_ns=excluded.mtime_ns,
                        status=excluded.status,
                        http_code=excluded.http_code,
                        foto_url=excluded.foto_url,
                        foto_path=excluded.foto_path,
                        server_record_id=excluded.server_record_id,
                        message=excluded.message,
                        updated_at=excluded.updated_at
                    """,
                    (key[0], key[1], *val, now_str),
                )
                self.conn.commit()

    def replace_server_records(self, norm_url: str, rows: List[Tuple[str, str, int, str]]) -> None:
        with self._lock:
            if self.conn is None:
                return
            self.conn.execute("DELETE FROM server_records_cache WHERE base_url = ?", (norm_url,))
            self.conn.executemany(
                """
                INSERT OR REPLACE INTO server_records_cache
                    (base_url, code_key, record_id, denominacion)
                VALUES (?, ?, ?, ?)
                """,
                rows,
            )
            self.conn.commit()

    def get_server_records(self, norm_url: str) -> Dict[str, Tuple[int, str]]:
        out: Dict[str, Tuple[int, str]] = {}
        if self.conn is None:
            return out
        cur = self.conn.execute(
            "SELECT code_key, record_id, denominacion FROM server_records_cache WHERE base_url = ?",
            (norm_url,),
        )
        for code_key, rec_id, denom in cur:
            out[code_key] = (int(rec_id), str(denom or ""))
        return out

    def replace_server_photos(self, norm_url: str, rows: List[Tuple[str, str, str]]) -> None:
        with self._lock:
            if self.conn is None:
                return
            self.conn.execute("DELETE FROM server_photos_cache WHERE base_url = ?", (norm_url,))
            if rows:
                self.conn.executemany(
                    """
                    INSERT OR IGNORE INTO server_photos_cache (base_url, lookup_key, ruta_foto)
                    VALUES (?, ?, ?)
                    """,
                    rows,
                )
            self.conn.commit()

    def get_server_photos(self, norm_url: str) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {}
        if self.conn is None:
            return out
        cur = self.conn.execute(
            "SELECT lookup_key, ruta_foto FROM server_photos_cache WHERE base_url = ?",
            (norm_url,),
        )
        for lk, rf in cur:
            out.setdefault(lk, []).append(rf)
        return out

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.commit()
                self.conn.close()
            except Exception:
                pass
            self.conn = None


# ==============================================================================
# PREPARACIÓN DE IMAGEN Y SUBIDA HTTP (CONTRATO upload_photo)
# ==============================================================================
def prepare_image_payload(
    file_path: str,
    send_filename: str,
    auto_optimize: bool = True,
) -> Tuple[str, bytes, str]:
    """
    Prepara (nombre_envio, bytes_imagen, mime_type) garantizando formato
    image/jpeg o image/png válido y tamaño < 9.5 MB si auto_optimize=True.
    """
    ext = Path(file_path).suffix.lower()
    is_jpg = ext in (".jpg", ".jpeg", ".jfif")
    is_png = ext == ".png"

    with open(file_path, "rb") as f:
        raw_bytes = f.read()

    if (is_jpg or is_png) and (not auto_optimize or len(raw_bytes) <= MAX_BYTES_SAFE):
        mime = "image/png" if is_png else "image/jpeg"
        out_name = send_filename if not ext == ".jfif" else f"{Path(send_filename).stem}.jpg"
        return out_name, raw_bytes, mime

    if not HAS_PIL or Image is None or ImageOps is None:
        mime = "image/png" if is_png else "image/jpeg"
        return send_filename, raw_bytes, mime

    with Image.open(io.BytesIO(raw_bytes)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        quality = 90
        out_bytes = b""
        while True:
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=quality, optimize=True)
            out_bytes = buf.getvalue()
            if len(out_bytes) <= MAX_BYTES_SAFE or quality <= 60:
                break
            quality -= 10
            if quality == 70 and max(im.size) > 2200:
                im.thumbnail((2200, 2200))

    out_name = f"{Path(send_filename).stem}.jpg"
    return out_name, out_bytes, "image/jpeg"


def build_http_session(pool_size: int = 8) -> Optional[Any]:
    if not HAS_REQUESTS or requests is None or HTTPAdapter is None:
        return None
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({
        "Accept": "application/json",
        "User-Agent": "AcontarSoft-PhotoUploader/1.0",
    })
    return session


def _post_multipart_stdlib(
    url: str,
    form_data: Dict[str, str],
    file_field: str,
    send_name: str,
    img_bytes: bytes,
    mime: str,
    timeout: int = 60,
) -> Tuple[int, str]:
    """Envía multipart/form-data usando solo librería estándar (sin requerir requests)."""
    boundary = f"----AcontarBoundary{uuid.uuid4().hex}"
    chunks: List[bytes] = []

    for key, val in form_data.items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n{val}\r\n'.encode("utf-8")
        )

    safe_name = send_name.replace('"', "")
    chunks.append(f"--{boundary}\r\n".encode("utf-8"))
    chunks.append(
        (
            f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
    )
    chunks.append(img_bytes)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(chunks)

    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
            "Accept": "application/json",
            "User-Agent": "AcontarSoft-PhotoUploader/1.0",
        },
    )
    ctx = ssl.create_default_context() if url.lower().startswith("https://") else None
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            status = getattr(resp, "status", resp.getcode())
            raw_text = resp.read().decode("utf-8", errors="replace")
            return int(status), raw_text
    except urllib.error.HTTPError as e:
        raw_text = e.read().decode("utf-8", errors="replace")
        return int(e.code), raw_text


def _extract_error_message(payload: dict, status_code: int) -> str:
    """Extrae el mensaje de error incluyendo detalles de validación Laravel (data.errors / errors)."""
    base_msg = str(payload.get("message") or f"HTTP {status_code}")
    errors = None
    if isinstance(payload.get("data"), dict) and isinstance(payload["data"].get("errors"), dict):
        errors = payload["data"]["errors"]
    elif isinstance(payload.get("errors"), dict):
        errors = payload["errors"]

    if errors:
        parts: List[str] = []
        for field, msgs in errors.items():
            if isinstance(msgs, list) and msgs:
                parts.append(f"{field}: {msgs[0]}")
            elif msgs:
                parts.append(f"{field}: {msgs}")
        if parts:
            return " | ".join(parts)
    return base_msg


def upload_single_photo(
    item: UploadItem,
    base_url: str,
    user_id: int,
    endpoint: str = DEFAULT_ENDPOINT,
    session: Optional[Any] = None,
    timeout: int = 60,
    max_retries: int = 3,
    auto_optimize: bool = True,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[bool, int, dict]:
    """
    Sube una sola foto cumpliendo el contrato multipart/form-data:
      photo, id, user_id, codigo_interno, filename
    Usa `requests` si está instalado o `urllib.request` (librería estándar) si no.
    """
    url = base_url.rstrip("/") + "/" + endpoint.lstrip("/")
    http = session if session is not None else build_http_session(2)

    try:
        send_name, img_bytes, mime = prepare_image_payload(
            item.source_path, item.filename, auto_optimize=auto_optimize
        )
    except Exception as e:
        item.status = "error"
        item.http_code = 0
        item.message = f"No se pudo leer/preparar imagen: {e}"
        return False, 0, {"success": False, "message": item.message}

    form_data = {
        "id": str(int(item.record_id or 0)),
        "user_id": str(int(user_id or 1)),
        "filename": send_name,
    }
    if item.codigo_interno:
        form_data["codigo_interno"] = item.codigo_interno

    last_code = 0
    last_payload: dict = {}

    for attempt in range(1, max(1, max_retries) + 1):
        if cancel_event and cancel_event.is_set():
            item.status = "pendiente"
            item.message = "Cancelado antes de enviar"
            return False, 0, {"success": False, "message": "Cancelado"}

        try:
            if http is not None:
                files = {"photo": (send_name, io.BytesIO(img_bytes), mime)}
                resp = http.post(url, data=form_data, files=files, timeout=timeout)
                status_code = int(resp.status_code)
                raw_text = resp.text
            else:
                status_code, raw_text = _post_multipart_stdlib(
                    url=url,
                    form_data=form_data,
                    file_field="photo",
                    send_name=send_name,
                    img_bytes=img_bytes,
                    mime=mime,
                    timeout=timeout,
                )

            last_code = status_code
            try:
                last_payload = json.loads(raw_text)
            except Exception:
                last_payload = {
                    "success": False,
                    "message": f"Respuesta no JSON (HTTP {status_code}): {raw_text[:250]}",
                }

            ok_flag = last_payload.get("success")
            status_txt = str(last_payload.get("status", "")).lower()
            is_ok = (status_code in (200, 201)) and (
                ok_flag is True or status_txt == "success" or ok_flag is None
            )

            if is_ok:
                data_obj = last_payload.get("data") or {}
                rec_obj = data_obj.get("record") if isinstance(data_obj, dict) else {}
                ap_obj = data_obj.get("asset_photo") if isinstance(data_obj, dict) else {}

                item.http_code = status_code
                item.foto_url = str(data_obj.get("foto_url") or "") if isinstance(data_obj, dict) else ""
                item.foto_path = str(data_obj.get("foto_path") or "") if isinstance(data_obj, dict) else ""
                if isinstance(rec_obj, dict) and rec_obj.get("id") is not None:
                    item.server_record_id = str(rec_obj.get("id"))
                if isinstance(ap_obj, dict) and ap_obj.get("id") is not None:
                    item.server_photo_id = str(ap_obj.get("id"))

                # SEGURO ANTI-CRUCE: verificar que el codigo_interno del servidor coincida con la foto
                srv_cod = ""
                if isinstance(rec_obj, dict) and rec_obj.get("codigo_interno") is not None:
                    srv_cod = str(rec_obj.get("codigo_interno")).strip()
                elif isinstance(ap_obj, dict) and ap_obj.get("codigo_interno") is not None:
                    srv_cod = str(ap_obj.get("codigo_interno")).strip()

                if item.codigo_interno and srv_cod and not _codes_match(item.codigo_interno, srv_cod):
                    item.status = "error"
                    item.code_mismatch = True
                    ap_note = f" (asset_photo #{item.server_photo_id})" if item.server_photo_id else ""
                    item.message = (
                        f"CRUCE DE CÓDIGO: foto='{item.codigo_interno}' pero el servidor "
                        f"asoció id={item.record_id} al código '{srv_cod}'{ap_note}. "
                        f"Sincroniza los IDs del servidor."
                    )
                    return False, status_code, last_payload

                item.status = "subida"
                item.code_mismatch = False
                item.message = str(last_payload.get("message") or "Foto subida exitosamente")
                return True, status_code, last_payload

            # Errores de validación 400/422/401/403/404 no se reintentan
            if status_code in (400, 401, 403, 404, 422):
                item.status = "error"
                item.http_code = status_code
                item.message = _extract_error_message(last_payload, status_code)
                return False, status_code, last_payload

            # 429 o 5xx -> reintentar con backoff
            if attempt < max_retries:
                time.sleep(min(8.0, 1.5 ** attempt))
                continue

        except Exception as e:
            last_code = 0
            last_payload = {"success": False, "message": f"Error de red: {e}"}
            if attempt < max_retries:
                time.sleep(min(8.0, 1.5 ** attempt))
                continue

    item.status = "error"
    item.http_code = last_code
    item.message = str(last_payload.get("message") or f"Fallo tras {max_retries} intentos (HTTP {last_code})")
    return False, last_code, last_payload


def compute_bytes_fingerprint(raw_bytes: bytes) -> Tuple[str, Optional[int]]:
    """Devuelve (sha256_hex, dhash_64bits_opcional) de los bytes de una imagen."""
    sha = hashlib.sha256(raw_bytes).hexdigest()
    dhash_val: Optional[int] = None
    if HAS_PIL and Image is not None and ImageOps is not None:
        try:
            bilinear = (
                Image.Resampling.BILINEAR
                if hasattr(Image, "Resampling")
                else Image.BILINEAR
            )
            with Image.open(io.BytesIO(raw_bytes)) as im:
                im = ImageOps.exif_transpose(im).convert("L").resize((9, 8), bilinear)
                pix = list(im.getdata())
            bits = 0
            idx = 0
            for r in range(8):
                rs = r * 9
                for c in range(8):
                    if pix[rs + c] > pix[rs + c + 1]:
                        bits |= 1 << idx
                    idx += 1
            dhash_val = bits
        except Exception:
            dhash_val = None
    return sha, dhash_val


def download_photo_bytes(url: str, session: Optional[Any] = None, timeout: int = 20) -> Optional[bytes]:
    """Descarga los bytes de una foto pública del servidor para comparar duplicados."""
    if not url:
        return None
    try:
        if session is not None:
            resp = session.get(url, timeout=timeout)
            if resp.status_code == 200 and resp.content:
                return resp.content
            return None
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "PostmanRuntime/7.55.1"},
        )
        ctx = ssl.create_default_context() if url.lower().startswith("https://") else None
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            if getattr(resp, "status", resp.getcode()) == 200:
                return resp.read()
    except Exception:
        return None
    return None


def scan_photos_for_upload(
    folder: str,
    db_path: str,
    base_url: str,
    recursive: bool = False,
    use_cache: bool = True,
    id_source: str = "servidor",  # "servidor" o "local"
    server_dedup_mode: str = "omitir_con_foto",  # "omitir_con_foto", "comparar_contenido", "no_omitir"
    force_sync_server: bool = False,
    cache_path: str = DEFAULT_CACHE_PATH,
    status_cb=None,
) -> Tuple[List[UploadItem], Dict[str, int]]:
    """
    Escanea la carpeta de fotos, resuelve `codigo_interno`, `inventory_records.id`
    y las fotos ya existentes en `asset_photos` del servidor (o BD local), aplicando
    la regla de deduplicación seleccionada.
    """
    record_map: Dict[str, Tuple[int, str]] = {}
    photo_map: Dict[str, List[str]] = {}
    server_synced_count = 0
    server_photos_total = 0

    if id_source == "servidor":
        if not force_sync_server:
            record_map, photo_map = load_server_maps_from_cache(base_url, cache_path=cache_path)
        if not record_map or force_sync_server:
            if status_cb:
                status_cb(f"Descargando IDs y asset_photos desde {base_url} (initial_sync)...")
            record_map, photo_map, server_synced_count, server_photos_total = fetch_server_record_map(
                base_url=base_url,
                cache_path=cache_path,
            )
    else:
        record_map = load_record_id_map(db_path)
        photo_map = load_local_asset_photos_map(db_path)

    cache = UploadCache(cache_path) if use_cache else None
    if cache:
        try:
            cache.open()
        except Exception:
            cache = None

    items: List[UploadItem] = []
    stats = {
        "total": 0,
        "con_id": 0,
        "sin_id": 0,
        "pendientes": 0,
        "en_cache": 0,
        "ya_en_servidor": 0,
        "subidas": 0,
        "errores": 0,
        "server_records": server_synced_count or len(record_map),
        "server_photos": server_photos_total,
    }

    try:
        src_p = Path(folder).resolve()
        stack = [src_p]
        entries: List[Tuple[str, str, int, int]] = []

        while stack:
            cur_dir = stack.pop()
            try:
                with os.scandir(cur_dir) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if recursive:
                                    stack.append(Path(e.path))
                            elif e.is_file(follow_symlinks=False):
                                ext = os.path.splitext(e.name)[1].lower()
                                if ext in IMAGE_EXTENSIONS:
                                    st = e.stat(follow_symlinks=False)
                                    entries.append((e.path, e.name, st.st_size, st.st_mtime_ns))
                        except OSError:
                            continue
            except OSError:
                continue

        entries.sort(key=lambda x: x[1].lower())

        for fpath, fname, fsize, fmtime in entries:
            cod_int = extract_codigo_interno(fname)
            rec_id, denom = lookup_record_info(record_map, cod_int)
            srv_urls = lookup_server_photos(photo_map, rec_id, cod_int)
            up = UploadItem(
                source_path=fpath,
                filename=fname,
                size=fsize,
                mtime_ns=fmtime,
                codigo_interno=cod_int,
                record_id=rec_id,
                denominacion=denom,
                server_photo_count=len(srv_urls),
                server_photo_urls=tuple(srv_urls),
            )
            if rec_id > 0:
                stats["con_id"] += 1
            else:
                stats["sin_id"] += 1

            hit = cache.get_success(fpath, base_url, fsize, fmtime) if cache else None
            if hit:
                up.status = "omitida_cache"
                up.http_code = hit[3]
                up.foto_url = hit[4]
                up.foto_path = hit[5]
                up.server_record_id = hit[6]
                up.message = f"Ya subida anteriormente ({hit[4] or 'caché'})"
                stats["en_cache"] += 1
            elif server_dedup_mode == "omitir_con_foto" and up.server_photo_count > 0:
                up.status = "ya_en_servidor"
                up.foto_path = srv_urls[0]
                up.message = (
                    f"Omitida: el bien ya tiene {up.server_photo_count} foto(s) en asset_photos del servidor"
                )
                stats["ya_en_servidor"] += 1
            else:
                if server_dedup_mode == "comparar_contenido" and up.server_photo_count > 0:
                    up.message = f"Se comparará con {up.server_photo_count} foto(s) del servidor antes de subir"
                stats["pendientes"] += 1

            items.append(up)

        stats["total"] = len(items)
        return items, stats
    finally:
        if cache:
            cache.close()


def save_upload_report_csv(items: List[UploadItem], output_path: str) -> Optional[str]:
    try:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow([
                "Estado",
                "HTTP",
                "Archivo",
                "Codigo_Interno",
                "Record_ID_Enviado",
                "Record_ID_Servidor",
                "Asset_Photo_ID",
                "Fotos_En_Servidor",
                "Denominacion",
                "Foto_URL",
                "Foto_Path",
                "Tamano_Bytes",
                "Ruta_Local",
                "Mensaje",
            ])
            for it in items:
                writer.writerow([
                    it.status,
                    it.http_code or "",
                    it.filename,
                    it.codigo_interno,
                    it.record_id,
                    it.server_record_id,
                    it.server_photo_id,
                    it.server_photo_count,
                    it.denominacion,
                    it.foto_url,
                    it.foto_path,
                    it.size,
                    it.source_path,
                    it.message,
                ])
        return output_path
    except Exception:
        return None


def upload_batch_parallel(
    items: List[UploadItem],
    base_url: str,
    user_id: int,
    endpoint: str = DEFAULT_ENDPOINT,
    photos_base_url: str = "https://admin.acontarsac.com/public",
    server_dedup_mode: str = "omitir_con_foto",
    workers: int = 4,
    max_retries: int = 3,
    auto_optimize: bool = True,
    use_cache: bool = True,
    cache_path: str = DEFAULT_CACHE_PATH,
    retry_only_errors: bool = False,
    skip_without_id: bool = False,
    cancel_event: Optional[threading.Event] = None,
    progress_cb=None,
) -> Dict[str, int]:
    """Sube en paralelo las fotos pendientes, guardando cada éxito en el caché SQLite."""
    if retry_only_errors:
        targets = [it for it in items if it.status == "error"]
    else:
        targets = [it for it in items if it.status in ("pendiente", "error")]

    if skip_without_id:
        targets = [it for it in targets if it.record_id > 0]

    res_stats = {
        "procesadas": 0,
        "subidas": 0,
        "errores": 0,
        "omitidas": sum(
            1 for it in items if it.status in ("omitida_cache", "ya_en_servidor", "subida")
        ),
        "omitidas_contenido": 0,
        "mismatch_aborted": 0,
    }
    total = len(targets)
    if total == 0:
        return res_stats

    cache = UploadCache(cache_path) if use_cache else None
    if cache:
        try:
            cache.open()
        except Exception:
            cache = None

    thread_local = threading.local()
    n_workers = max(1, min(12, int(workers), total))
    t0 = time.monotonic()
    last_ui = [t0]
    done = 0

    # Caché en memoria de huellas de fotos descargadas del servidor por bien (solo modo comparar_contenido)
    srv_fp_lock = threading.Lock()
    srv_fp_cache: Dict[str, List[Tuple[str, Optional[int], str]]] = {}

    def _get_session() -> Optional[Any]:
        if not HAS_REQUESTS:
            return None
        sess = getattr(thread_local, "session", None)
        if sess is None:
            sess = build_http_session(4)
            thread_local.session = sess
        return sess

    def _get_server_fingerprints(it: UploadItem, sess: Optional[Any]) -> List[Tuple[str, Optional[int], str]]:
        asset_key = f"ID:{it.record_id}" if it.record_id > 0 else f"COD:{it.codigo_interno}"
        with srv_fp_lock:
            if asset_key in srv_fp_cache:
                return srv_fp_cache[asset_key]
        fps: List[Tuple[str, Optional[int], str]] = []
        for raw_ruta in it.server_photo_urls:
            pub_url = resolve_public_photo_url(raw_ruta, photos_base_url)
            b = download_photo_bytes(pub_url, session=sess, timeout=20)
            if b:
                sha, dh = compute_bytes_fingerprint(b)
                fps.append((sha, dh, raw_ruta))
        with srv_fp_lock:
            srv_fp_cache[asset_key] = fps
        return fps

    def _work(it: UploadItem):
        if cancel_event and cancel_event.is_set():
            return it, False, False

        sess = _get_session()

        # Comparación exacta/visual contra fotos ya existentes en el servidor para este bien
        if server_dedup_mode == "comparar_contenido" and it.server_photo_urls:
            try:
                with open(it.source_path, "rb") as f:
                    local_sha, local_dh = compute_bytes_fingerprint(f.read())
                srv_fps = _get_server_fingerprints(it, sess)
                for s_sha, s_dh, s_ruta in srv_fps:
                    is_exact = local_sha == s_sha
                    is_visual = (
                        local_dh is not None
                        and s_dh is not None
                        and (local_dh ^ s_dh).bit_count() <= 5
                    )
                    if is_exact or is_visual:
                        it.status = "ya_en_servidor"
                        it.foto_path = s_ruta
                        tipo = "exacta" if is_exact else "visual"
                        it.message = f"Omitida: ya existe en servidor (coincidencia {tipo} con {os.path.basename(s_ruta)})"
                        return it, False, True
            except Exception:
                pass

        ok, _, _ = upload_single_photo(
            item=it,
            base_url=base_url,
            user_id=user_id,
            endpoint=endpoint,
            session=sess,
            max_retries=max_retries,
            auto_optimize=auto_optimize,
            cancel_event=cancel_event,
        )
        if cache and (ok or it.status == "error") and not it.code_mismatch:
            cache.save_result(it, base_url)
        if it.code_mismatch and cancel_event is not None:
            cancel_event.set()
        return it, ok, False

    try:
        with ThreadPoolExecutor(max_workers=n_workers) as ex:
            futures = [ex.submit(_work, it) for it in targets]
            for fut in as_completed(futures):
                it, ok, skipped_dup = fut.result()
                done += 1
                res_stats["procesadas"] += 1
                if ok:
                    res_stats["subidas"] += 1
                elif skipped_dup:
                    res_stats["omitidas_contenido"] += 1
                    res_stats["omitidas"] += 1
                elif it.status == "error":
                    res_stats["errores"] += 1
                    if it.code_mismatch:
                        res_stats["mismatch_aborted"] = 1
                        if cancel_event is not None:
                            cancel_event.set()
                        break

                if cancel_event and cancel_event.is_set():
                    break

                if progress_cb:
                    now = time.monotonic()
                    if done == 1 or done == total or now - last_ui[0] >= 0.2:
                        last_ui[0] = now
                        eta = format_speed_eta(done, total, t0)
                        dup_txt = f" | YaSrv: {res_stats['omitidas_contenido']:,}" if res_stats["omitidas_contenido"] else ""
                        progress_cb(
                            f"Subiendo ({n_workers} hilos): {done:,}/{total:,} | OK: {res_stats['subidas']:,}{dup_txt} | Err: {res_stats['errores']:,} | {eta}",
                            done,
                            total,
                        )
    finally:
        if cache:
            cache.close()

    return res_stats


# ==============================================================================
# INTERFAZ GRÁFICA TKINTER
# ==============================================================================
def iniciar_gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    root = tk.Tk()
    root.title("Subidor Masivo de Fotos al Servidor — AcontarSoft")
    root.geometry("1260x760")
    root.minsize(980, 620)

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    projects = load_projects_from_config()
    project_names = [p["name"] for p in projects]
    default_proj = projects[0]

    default_photos_dir = str(APP_DIR / "photos") if (APP_DIR / "photos").is_dir() else ""

    project_var = tk.StringVar(value=default_proj["name"])
    api_url_var = tk.StringVar(value=default_proj["api_url"])
    photos_url_var = tk.StringVar(value=default_proj.get("photos_url", "https://admin.acontarsac.com/public"))
    endpoint_var = tk.StringVar(value=DEFAULT_ENDPOINT)
    id_source_var = tk.StringVar(value="Servidor (API - Recomendado)")
    dedup_srv_var = tk.StringVar(value="Omitir si bien ya tiene foto (>=1)")
    db_path_var = tk.StringVar(value=default_proj["db_file"])
    folder_var = tk.StringVar(value=default_photos_dir)
    user_id_var = tk.StringVar(value="1")
    workers_var = tk.IntVar(value=4)
    retries_var = tk.IntVar(value=3)
    recursive_var = tk.BooleanVar(value=False)
    use_cache_var = tk.BooleanVar(value=True)
    optimize_var = tk.BooleanVar(value=True)
    skip_no_id_var = tk.BooleanVar(value=True)
    filter_var = tk.StringVar(value="Todas")
    search_var = tk.StringVar(value="")
    page_info_var = tk.StringVar(value="Página 0 / 0 (0 registros)")
    status_var = tk.StringVar(
        value="Listo. Selecciona la carpeta con fotos y haz clic en 'Cargar Carpeta' para revisar antes de subir."
    )

    stat_vars = {
        "total": tk.StringVar(value="0"),
        "con_id": tk.StringVar(value="0"),
        "sin_id": tk.StringVar(value="0"),
        "ya_en_servidor": tk.StringVar(value="0"),
        "pendientes": tk.StringVar(value="0"),
        "subidas": tk.StringVar(value="0"),
        "en_cache": tk.StringVar(value="0"),
        "errores": tk.StringVar(value="0"),
    }

    all_items: List[UploadItem] = []
    filtered_items: List[UploadItem] = []
    page_items: List[UploadItem] = []
    current_page = 0
    preview_ref = None
    cancel_event = threading.Event()
    is_running = False

    main = ttk.Frame(root, padding=12)
    main.pack(fill=tk.BOTH, expand=True)

    # Encabezado
    ttk.Label(
        main,
        text="Subidor Masivo de Fotos al Servidor (POST /query/response/upload_photo)",
        font=("Segoe UI", 15, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        main,
        text="Envía multipart/form-data (photo, id, user_id, codigo_interno, filename) en paralelo, con reintentos y reanudación automática.",
        foreground="#555",
    ).pack(anchor="w", pady=(0, 8))

    # Configuración del servidor y origen
    cfg_frame = ttk.LabelFrame(main, text=" Configuración del Servidor y Carpeta de Fotos ", padding=8)
    cfg_frame.pack(fill=tk.X, pady=(0, 8))

    r1 = ttk.Frame(cfg_frame)
    r1.pack(fill=tk.X, pady=(0, 5))
    ttk.Label(r1, text="Proyecto:", width=14).pack(side=tk.LEFT)
    cb_proj = ttk.Combobox(r1, textvariable=project_var, values=project_names, state="readonly", width=34)
    cb_proj.pack(side=tk.LEFT, padx=(0, 10))

    ttk.Label(r1, text="URL API:").pack(side=tk.LEFT, padx=(0, 4))
    ttk.Entry(r1, textvariable=api_url_var, width=32).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))

    ttk.Label(r1, text="User ID:").pack(side=tk.LEFT, padx=(0, 4))
    ttk.Entry(r1, textvariable=user_id_var, width=8).pack(side=tk.LEFT)

    def on_project_change(_event=None):
        sel = project_var.get()
        for p in projects:
            if p["name"] == sel:
                api_url_var.set(p["api_url"])
                photos_url_var.set(p.get("photos_url", "https://admin.acontarsac.com/public"))
                db_path_var.set(p["db_file"])
                break

    cb_proj.bind("<<ComboboxSelected>>", on_project_change)

    r2 = ttk.Frame(cfg_frame)
    r2.pack(fill=tk.X, pady=(0, 5))
    ttk.Label(r2, text="Carpeta fotos:", width=14).pack(side=tk.LEFT)
    ttk.Entry(r2, textvariable=folder_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

    def choose_folder():
        initial = folder_var.get().strip() or str(APP_DIR)
        d = filedialog.askdirectory(title="Seleccionar Carpeta con Fotos a Subir", initialdir=initial)
        if d:
            folder_var.set(os.path.abspath(d))

    ttk.Button(r2, text="Explorar...", command=choose_folder).pack(side=tk.LEFT, padx=(0, 10))

    ttk.Label(r2, text="Fuente IDs:").pack(side=tk.LEFT, padx=(0, 4))
    cb_src_id = ttk.Combobox(
        r2,
        textvariable=id_source_var,
        values=["Servidor (API - Recomendado)", "BD Local (SQLite)"],
        state="readonly",
        width=26,
    )
    cb_src_id.pack(side=tk.LEFT, padx=(0, 6))

    btn_sync_ids = ttk.Button(r2, text="Sincronizar IDs Servidor")
    btn_sync_ids.pack(side=tk.LEFT, padx=(0, 8))

    ent_db = ttk.Entry(r2, textvariable=db_path_var, width=20)
    ent_db.pack(side=tk.LEFT, padx=(0, 4))

    def choose_db():
        f = filedialog.askopenfilename(
            title="Seleccionar Base de Datos SQLite (orap2022.db)",
            filetypes=[("SQLite DB", "*.db *.sqlite *.sqlite3"), ("Todos", "*.*")],
            initialdir=str(APP_DIR),
        )
        if f:
            db_path_var.set(os.path.abspath(f))

    btn_db = ttk.Button(r2, text="...", width=3, command=choose_db)
    btn_db.pack(side=tk.LEFT)

    def _toggle_id_source_widgets(*_a):
        is_local = id_source_var.get().startswith("BD Local")
        ent_db.configure(state="normal" if is_local else "disabled")
        btn_db.configure(state="normal" if is_local else "disabled")

    id_source_var.trace_add("write", _toggle_id_source_widgets)
    _toggle_id_source_widgets()

    r3 = ttk.Frame(cfg_frame)
    r3.pack(fill=tk.X, pady=(0, 4))
    ttk.Label(r3, text="Duplicados Srv:", width=14).pack(side=tk.LEFT)
    cb_dedup = ttk.Combobox(
        r3,
        textvariable=dedup_srv_var,
        values=[
            "Omitir si bien ya tiene foto (>=1)",
            "Comparar contenido con servidor (SHA/visual)",
            "No omitir por servidor (solo caché local)",
        ],
        state="readonly",
        width=40,
    )
    cb_dedup.pack(side=tk.LEFT, padx=(0, 12))

    ttk.Checkbutton(r3, text="Incluir subcarpetas", variable=recursive_var).pack(side=tk.LEFT, padx=(0, 10))
    ttk.Checkbutton(r3, text="Caché local", variable=use_cache_var).pack(side=tk.LEFT, padx=(0, 10))
    ttk.Checkbutton(r3, text="Omitir sin ID (id=0)", variable=skip_no_id_var).pack(side=tk.LEFT, padx=(0, 10))
    ttk.Checkbutton(r3, text="Ajustar >9.5MB", variable=optimize_var).pack(side=tk.LEFT, padx=(0, 10))

    r4 = ttk.Frame(cfg_frame)
    r4.pack(fill=tk.X)
    ttk.Label(r4, text="Hilos:", width=14).pack(side=tk.LEFT)
    ttk.Spinbox(r4, from_=1, to=12, textvariable=workers_var, width=4).pack(side=tk.LEFT, padx=(0, 12))

    ttk.Label(r4, text="Reintentos:").pack(side=tk.LEFT, padx=(0, 4))
    ttk.Spinbox(r4, from_=1, to=6, textvariable=retries_var, width=4).pack(side=tk.LEFT, padx=(0, 12))

    def clear_cache():
        if is_running:
            return
        if os.path.exists(DEFAULT_CACHE_PATH):
            if messagebox.askyesno("Limpiar Caché", "¿Eliminar el registro de fotos ya subidas y datos sincronizados?"):
                for suffix in ("", "-wal", "-shm"):
                    p = DEFAULT_CACHE_PATH + suffix
                    if os.path.exists(p):
                        os.remove(p)
                status_var.set("Caché eliminado.")
        else:
            messagebox.showinfo("Caché", "No existe caché todavía.")

    ttk.Button(r4, text="Limpiar Caché", command=clear_cache).pack(side=tk.RIGHT)

    def _get_dedup_mode() -> str:
        val = dedup_srv_var.get()
        if val.startswith("Omitir si"):
            return "omitir_con_foto"
        if val.startswith("Comparar"):
            return "comparar_contenido"
        return "no_omitir"

    # Tarjetas de resumen
    stats_frame = ttk.Frame(main)
    stats_frame.pack(fill=tk.X, pady=(0, 8))

    cards = [
        ("Total Fotos", "total", "#1d4ed8"),
        ("Con ID", "con_id", "#0f766e"),
        ("Sin ID (0)", "sin_id", "#b45309"),
        ("Ya en Srv", "ya_en_servidor", "#0369a1"),
        ("Pendientes", "pendientes", "#334155"),
        ("Subidas OK", "subidas", "#15803d"),
        ("En Caché", "en_cache", "#64748b"),
        ("Errores", "errores", "#dc2626"),
    ]
    for title_txt, key, color in cards:
        box = ttk.LabelFrame(stats_frame, text=f" {title_txt} ", padding=(6, 3))
        box.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        ttk.Label(
            box,
            textvariable=stat_vars[key],
            font=("Segoe UI", 13, "bold"),
            foreground=color,
            anchor="center",
        ).pack(fill=tk.X)

    # Barra de filtros y acciones
    bar = ttk.Frame(main)
    bar.pack(fill=tk.X, pady=(0, 6))

    ttk.Label(bar, text="Filtrar:").pack(side=tk.LEFT, padx=(0, 4))
    cmb_filter = ttk.Combobox(
        bar,
        textvariable=filter_var,
        state="readonly",
        width=20,
        values=[
            "Todas",
            "Pendientes",
            "Ya en Servidor",
            "Subidas OK",
            "Ya en Caché",
            "Errores",
            "Sin ID en BD (id=0)",
        ],
    )
    cmb_filter.pack(side=tk.LEFT, padx=(0, 8))

    ttk.Label(bar, text="Buscar:").pack(side=tk.LEFT, padx=(0, 4))
    ent_search = ttk.Entry(bar, textvariable=search_var, width=20)
    ent_search.pack(side=tk.LEFT, padx=(0, 8))

    btn_export = ttk.Button(bar, text="Exportar CSV")
    btn_export.pack(side=tk.RIGHT, padx=(6, 0))

    btn_cancel = ttk.Button(bar, text="Pausar / Cancelar", state="disabled")
    btn_cancel.pack(side=tk.RIGHT, padx=(6, 0))

    btn_retry = ttk.Button(bar, text="Reintentar Errores")
    btn_retry.pack(side=tk.RIGHT, padx=(6, 0))

    btn_upload = ttk.Button(bar, text="Subir Pendientes")
    btn_upload.pack(side=tk.RIGHT, padx=(6, 0))

    btn_test = ttk.Button(bar, text="Probar 1 Foto")
    btn_test.pack(side=tk.RIGHT, padx=(6, 0))

    btn_load = ttk.Button(bar, text="Cargar Carpeta")
    btn_load.pack(side=tk.RIGHT)

    # Panel dividido: Tabla izquierda + Vista previa derecha
    paned = ttk.PanedWindow(main, orient=tk.HORIZONTAL)
    paned.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

    left_panel = ttk.Frame(paned)
    paned.add(left_panel, weight=4)

    table_frame = ttk.Frame(left_panel)
    table_frame.pack(fill=tk.BOTH, expand=True)

    cols = ("estado", "http", "archivo", "codigo_interno", "record_id", "en_srv", "foto_url", "mensaje")
    tree = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="browse")
    tree.heading("estado", text="Estado")
    tree.heading("http", text="HTTP")
    tree.heading("archivo", text="Archivo")
    tree.heading("codigo_interno", text="Cód. Interno")
    tree.heading("record_id", text="ID Srv")
    tree.heading("en_srv", text="En Srv")
    tree.heading("foto_url", text="Foto URL / Ruta")
    tree.heading("mensaje", text="Mensaje / Detalle")

    tree.column("estado", width=105, anchor="center")
    tree.column("http", width=50, anchor="center")
    tree.column("archivo", width=170)
    tree.column("codigo_interno", width=85, anchor="center")
    tree.column("record_id", width=65, anchor="center")
    tree.column("en_srv", width=55, anchor="center")
    tree.column("foto_url", width=190)
    tree.column("mensaje", width=220)

    tree.tag_configure("subida", background="#dcfce7")
    tree.tag_configure("omitida_cache", background="#f1f5f9", foreground="#475569")
    tree.tag_configure("ya_en_servidor", background="#e0f2fe", foreground="#075985")
    tree.tag_configure("error", background="#fecaca")
    tree.tag_configure("pendiente", background="#ffffff")
    tree.tag_configure("sin_id", background="#fef3c7")

    scroll_y = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=tree.yview)
    scroll_x = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL, command=tree.xview)
    tree.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)

    tree.grid(row=0, column=0, sticky="nsew")
    scroll_y.grid(row=0, column=1, sticky="ns")
    scroll_x.grid(row=1, column=0, sticky="ew")
    table_frame.rowconfigure(0, weight=1)
    table_frame.columnconfigure(0, weight=1)

    pager = ttk.Frame(left_panel)
    pager.pack(fill=tk.X, pady=(4, 0))
    btn_prev = ttk.Button(pager, text="« Anterior", state="disabled")
    btn_prev.pack(side=tk.LEFT)
    ttk.Label(pager, textvariable=page_info_var, anchor="center").pack(side=tk.LEFT, fill=tk.X, expand=True)
    btn_next = ttk.Button(pager, text="Siguiente »", state="disabled")
    btn_next.pack(side=tk.RIGHT)

    # Panel derecho: Vista previa
    preview_frame = ttk.LabelFrame(paned, text=" Vista Previa y Detalle ", padding=8)
    paned.add(preview_frame, weight=2)

    lbl_img = ttk.Label(
        preview_frame,
        text="Selecciona una foto de la lista\npara ver su vista previa",
        anchor="center",
        justify="center",
    )
    lbl_img.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

    info_var = tk.StringVar(value="")
    ttk.Label(
        preview_frame,
        textvariable=info_var,
        justify="left",
        wraplength=310,
        font=("Segoe UI", 9),
    ).pack(fill=tk.X, anchor="w")

    # Progreso
    progress = ttk.Progressbar(main, mode="determinate")
    progress.pack(fill=tk.X, pady=(4, 2))
    ttk.Label(main, textvariable=status_var, font=("Segoe UI", 9)).pack(anchor="w")

    def refresh_stats():
        total = len(all_items)
        con_id = sum(1 for it in all_items if it.record_id > 0)
        sin_id = total - con_id
        ya_srv = sum(1 for it in all_items if it.status == "ya_en_servidor")
        pend = sum(1 for it in all_items if it.status == "pendiente")
        sub = sum(1 for it in all_items if it.status == "subida")
        cac = sum(1 for it in all_items if it.status == "omitida_cache")
        err = sum(1 for it in all_items if it.status == "error")

        stat_vars["total"].set(f"{total:,}")
        stat_vars["con_id"].set(f"{con_id:,}")
        stat_vars["sin_id"].set(f"{sin_id:,}")
        stat_vars["ya_en_servidor"].set(f"{ya_srv:,}")
        stat_vars["pendientes"].set(f"{pend:,}")
        stat_vars["subidas"].set(f"{sub:,}")
        stat_vars["en_cache"].set(f"{cac:,}")
        stat_vars["errores"].set(f"{err:,}")

    def render_page():
        nonlocal page_items, current_page
        tree.delete(*tree.get_children())
        total_f = len(filtered_items)
        if total_f == 0:
            page_items = []
            current_page = 0
            page_info_var.set("Página 0 / 0 (0 registros)")
            btn_prev.configure(state="disabled")
            btn_next.configure(state="disabled")
            return

        total_pages = (total_f + PAGE_SIZE - 1) // PAGE_SIZE
        current_page = max(0, min(current_page, total_pages - 1))
        start = current_page * PAGE_SIZE
        end = min(total_f, start + PAGE_SIZE)
        page_items = filtered_items[start:end]

        labels = {
            "pendiente": "Pendiente",
            "subida": "Subida OK",
            "omitida_cache": "En Caché",
            "ya_en_servidor": "En Servidor",
            "error": "Error",
        }
        for it in page_items:
            tag = it.status
            if it.status == "pendiente" and it.record_id == 0:
                tag = "sin_id"
            tree.insert(
                "",
                tk.END,
                values=(
                    labels.get(it.status, it.status),
                    it.http_code or "-",
                    it.filename,
                    it.codigo_interno or "-",
                    it.record_id,
                    it.server_photo_count,
                    it.foto_url or it.foto_path or "-",
                    it.message or "-",
                ),
                tags=(tag,),
            )

        page_info_var.set(
            f"Página {current_page + 1:,} / {total_pages:,} "
            f"(mostrando {start + 1:,}–{end:,} de {total_f:,})"
        )
        btn_prev.configure(state="normal" if current_page > 0 else "disabled")
        btn_next.configure(state="normal" if current_page < total_pages - 1 else "disabled")

    def apply_filter(*_args):
        nonlocal filtered_items, current_page
        sel = filter_var.get()
        q = search_var.get().strip().lower()
        out: List[UploadItem] = []

        for it in all_items:
            if sel == "Pendientes" and it.status != "pendiente":
                continue
            if sel == "Ya en Servidor" and it.status != "ya_en_servidor":
                continue
            if sel == "Subidas OK" and it.status != "subida":
                continue
            if sel == "Ya en Caché" and it.status != "omitida_cache":
                continue
            if sel == "Errores" and it.status != "error":
                continue
            if sel == "Sin ID en BD (id=0)" and it.record_id != 0:
                continue

            if q:
                hay = f"{it.filename} {it.codigo_interno} {it.record_id} {it.foto_url} {it.message}".lower()
                if q not in hay:
                    continue
            out.append(it)

        filtered_items = out
        current_page = 0
        render_page()

    btn_prev.configure(command=lambda: _change_page(-1))
    btn_next.configure(command=lambda: _change_page(1))

    def _change_page(delta: int):
        nonlocal current_page
        current_page += delta
        render_page()

    cmb_filter.bind("<<ComboboxSelected>>", apply_filter)
    ent_search.bind("<Return>", apply_filter)
    search_job = [None]

    def on_search_key(_e=None):
        if search_job[0] is not None:
            root.after_cancel(search_job[0])
        search_job[0] = root.after(300, apply_filter)

    ent_search.bind("<KeyRelease>", on_search_key)

    def show_preview(_e=None):
        nonlocal preview_ref
        sel = tree.selection()
        if not sel:
            return
        idx = tree.index(sel[0])
        if idx < 0 or idx >= len(page_items):
            return
        it = page_items[idx]
        lines = [
            f"Archivo: {it.filename} ({it.size / 1024:.1f} KB)",
            f"codigo_interno: {it.codigo_interno or '-'}",
            f"id (inventory_records): {it.record_id}",
            f"Fotos ya en servidor: {it.server_photo_count}",
        ]
        if it.denominacion:
            lines.append(f"Bien vinculado: {it.denominacion}")
        lines.append(f"Estado: {it.status} (HTTP {it.http_code or '-'})")
        if it.server_photo_id:
            lines.append(f"asset_photo.id: {it.server_photo_id}")
        if it.foto_url:
            lines.append(f"foto_url: {it.foto_url}")
        if it.message:
            lines.append(f"Mensaje: {it.message}")
        info_var.set("\n".join(lines))

        if not (HAS_PIL and HAS_IMAGETK and Image is not None and ImageOps is not None and ImageTk is not None):
            return
        try:
            with Image.open(it.source_path) as raw:
                im = ImageOps.exif_transpose(raw).convert("RGB")
                im.thumbnail((320, 320))
                preview_ref = ImageTk.PhotoImage(im)
                lbl_img.configure(image=preview_ref, text="")
        except Exception as e:
            lbl_img.configure(image="", text=f"No se pudo mostrar vista previa:\n{e}")

    tree.bind("<<TreeviewSelect>>", show_preview)

    def set_running(active: bool):
        nonlocal is_running
        is_running = active
        st = "disabled" if active else "normal"
        btn_load.configure(state=st)
        btn_sync_ids.configure(state=st)
        btn_test.configure(state=st)
        btn_upload.configure(state=st)
        btn_retry.configure(state=st)
        btn_export.configure(state=st)
        btn_cancel.configure(state="normal" if active else "disabled")

    def sync_server_ids_now():
        url = api_url_var.get().strip()
        if not url:
            messagebox.showwarning("URL inválida", "Ingresa la URL del servidor API.")
            return
        set_running(True)
        status_var.set(f"Descargando IDs reales desde {url} (/query/response/initial_sync)...")

        def worker():
            try:
                rmap, pmap, rec_count, photo_count = fetch_server_record_map(base_url=url)

                def done():
                    set_running(False)
                    status_var.set(
                        f"Sincronizado desde {url}: {rec_count:,} bienes y {photo_count:,} fotos en asset_photos."
                    )
                    messagebox.showinfo(
                        "Servidor Sincronizado",
                        f"Descargados desde:\n{url}\n\n"
                        f"- Registros de inventario: {rec_count:,}\n"
                        f"- Fotos activas en asset_photos: {photo_count:,}\n\n"
                        "Ahora haz clic en 'Cargar Carpeta' para cruzar contra tus fotos locales.",
                    )

                root.after(0, done)
            except Exception as e:
                err_msg = str(e)

                def err(msg=err_msg):
                    set_running(False)
                    status_var.set(f"Error al sincronizar IDs: {msg}")
                    messagebox.showerror("Error al sincronizar IDs", msg)

                root.after(0, err)

        threading.Thread(target=worker, daemon=True).start()

    btn_sync_ids.configure(command=sync_server_ids_now)

    def on_cancel():
        if is_running:
            cancel_event.set()
            status_var.set("Pausando subida y guardando avance en caché...")

    btn_cancel.configure(command=on_cancel)

    def load_folder():
        folder = folder_var.get().strip()
        if not folder or not os.path.isdir(folder):
            messagebox.showwarning("Carpeta inválida", "Selecciona una carpeta con fotos válida.")
            return
        url = api_url_var.get().strip()
        if not url:
            messagebox.showwarning("URL inválida", "Ingresa la URL del servidor API.")
            return

        set_running(True)
        src_mode = "local" if id_source_var.get().startswith("BD Local") else "servidor"
        status_var.set(
            "Escaneando fotos y vinculando con IDs reales del servidor..."
            if src_mode == "servidor"
            else "Escaneando fotos y vinculando con la base de datos local..."
        )
        db_p = db_path_var.get().strip()
        rec = recursive_var.get()
        use_c = use_cache_var.get()
        dedup_mode = _get_dedup_mode()

        def ui_status(msg: str):
            root.after(0, lambda: status_var.set(msg))

        def worker():
            nonlocal all_items
            try:
                items, st = scan_photos_for_upload(
                    folder=folder,
                    db_path=db_p,
                    base_url=url,
                    recursive=rec,
                    use_cache=use_c,
                    id_source=src_mode,
                    server_dedup_mode=dedup_mode,
                    status_cb=ui_status,
                )

                def done():
                    nonlocal all_items
                    all_items = items
                    refresh_stats()
                    apply_filter()
                    set_running(False)
                    fuente_txt = "IDs del Servidor" if src_mode == "servidor" else "BD Local"
                    status_var.set(
                        f"Cargadas {st['total']:,} fotos ({fuente_txt}): {st['pendientes']:,} pendientes, "
                        f"{st['ya_en_servidor']:,} ya en servidor, {st['en_cache']:,} en caché."
                    )

                root.after(0, done)
            except Exception as e:
                err_msg = str(e)

                def err(msg=err_msg):
                    set_running(False)
                    status_var.set(f"Error al cargar carpeta: {msg}")
                    messagebox.showerror("Error", msg)

                root.after(0, err)

        threading.Thread(target=worker, daemon=True).start()

    def test_one_photo():
        if not all_items:
            messagebox.showinfo("Sin fotos", "Primero haz clic en 'Cargar Carpeta'.")
            return
        url = api_url_var.get().strip()
        try:
            uid = int(user_id_var.get().strip())
        except Exception:
            messagebox.showwarning("User ID", "Ingresa un User ID numérico válido.")
            return

        sel = tree.selection()
        target_item: Optional[UploadItem] = None
        if sel:
            idx = tree.index(sel[0])
            if 0 <= idx < len(page_items):
                target_item = page_items[idx]
        if target_item is None:
            for it in all_items:
                if it.status in ("pendiente", "error"):
                    target_item = it
                    break
        if target_item is None:
            target_item = all_items[0]

        set_running(True)
        status_var.set(f"Probando subida de 1 foto: {target_item.filename}...")
        use_c = use_cache_var.get()
        opt = optimize_var.get()
        ep = endpoint_var.get().strip()

        def worker():
            ok, code, payload = upload_single_photo(
                item=target_item,
                base_url=url,
                user_id=uid,
                endpoint=ep,
                max_retries=1,
                auto_optimize=opt,
            )
            if use_c and ok:
                c = UploadCache()
                try:
                    c.open()
                    c.save_result(target_item, url)
                finally:
                    c.close()

            def show_res():
                refresh_stats()
                render_page()
                set_running(False)
                status_var.set(
                    f"Prueba finalizada ({target_item.filename}): HTTP {code} - {target_item.message}"
                )

                win = tk.Toplevel(root)
                win.title("Resultado de Prueba (1 Foto)")
                win.geometry("680x460")
                txt = scrolledtext.ScrolledText(win, font=("Consolas", 10), wrap=tk.WORD)
                txt.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
                header_res = (
                    "ALERTA: CRUCE DE CÓDIGO DETECTADO"
                    if target_item.code_mismatch
                    else ("ÉXITO" if ok else "ERROR")
                )
                summary = (
                    f"URL: {url.rstrip('/')}/{ep.lstrip('/')}\n"
                    f"Archivo: {target_item.filename}\n"
                    f"Bien vinculado: {target_item.denominacion or '-'}\n"
                    f"Parámetros enviados:\n"
                    f"  - id: {target_item.record_id}\n"
                    f"  - user_id: {uid}\n"
                    f"  - codigo_interno: {target_item.codigo_interno}\n"
                    f"  - filename: {target_item.filename}\n\n"
                    f"Resultado: {header_res} (HTTP {code})\n"
                    f"Mensaje: {target_item.message}\n\n"
                    f"Respuesta JSON del servidor:\n"
                    f"{json.dumps(payload, indent=2, ensure_ascii=False)}"
                )
                txt.insert("1.0", summary)
                txt.configure(state="disabled")

            root.after(0, show_res)

        threading.Thread(target=worker, daemon=True).start()

    def start_upload(retry_only_errors: bool = False):
        if not all_items:
            messagebox.showinfo("Sin fotos", "Primero haz clic en 'Cargar Carpeta'.")
            return
        url = api_url_var.get().strip()
        if not url:
            messagebox.showwarning("URL inválida", "Ingresa la URL del servidor API.")
            return
        try:
            uid = int(user_id_var.get().strip())
        except Exception:
            messagebox.showwarning("User ID", "Ingresa un User ID numérico válido.")
            return
        try:
            n_w = max(1, min(12, int(workers_var.get())))
        except Exception:
            n_w = 4
        try:
            n_r = max(1, min(6, int(retries_var.get())))
        except Exception:
            n_r = 3

        skip_no_id = skip_no_id_var.get()
        count_pending = sum(
            1 for it in all_items
            if (it.status == "error" if retry_only_errors else it.status in ("pendiente", "error"))
            and (not skip_no_id or it.record_id > 0)
        )
        if count_pending == 0:
            messagebox.showinfo(
                "Nada por subir",
                "No hay fotos pendientes con ID válido para subir."
                if skip_no_id
                else "No hay fotos pendientes para subir.",
            )
            return

        if not messagebox.askyesno(
            "Confirmar Subida Masiva",
            f"Se subirán {count_pending:,} fotos a:\n{url.rstrip('/')}{endpoint_var.get()}\n\n"
            f"User ID: {uid} | Hilos paralelos: {n_w} | Reintentos: {n_r}\n\n¿Deseas comenzar?",
        ):
            return

        cancel_event.clear()
        set_running(True)
        progress["value"] = 0
        progress["maximum"] = count_pending
        use_c = use_cache_var.get()
        opt = optimize_var.get()
        ep = endpoint_var.get().strip()
        p_url = photos_url_var.get().strip()
        dedup_mode = _get_dedup_mode()
        folder_out = folder_var.get().strip()

        def ui_prog(msg: str, cur: int, tot: int):
            def _apply():
                status_var.set(msg)
                if tot > 0:
                    progress["maximum"] = tot
                    progress["value"] = min(cur, tot)
            root.after(0, _apply)

        def worker():
            t0 = time.monotonic()
            res = upload_batch_parallel(
                items=all_items,
                base_url=url,
                user_id=uid,
                endpoint=ep,
                photos_base_url=p_url,
                server_dedup_mode=dedup_mode,
                workers=n_w,
                max_retries=n_r,
                auto_optimize=opt,
                use_cache=use_c,
                retry_only_errors=retry_only_errors,
                skip_without_id=skip_no_id,
                cancel_event=cancel_event,
                progress_cb=ui_prog,
            )
            elapsed = format_eta(time.monotonic() - t0)
            rep_path = save_upload_report_csv(
                all_items,
                os.path.join(folder_out, "reporte_subida_servidor.csv"),
            )

            def finish():
                refresh_stats()
                apply_filter()
                set_running(False)
                if res.get("mismatch_aborted"):
                    status_var.set(
                        "DETENIDO AUTOMÁTICAMENTE: se detectó un cruce de código_interno con el servidor."
                    )
                    messagebox.showerror(
                        "Cruce de Códigos Detectado — Subida Detenida",
                        "La subida se detuvo automáticamente por seguridad porque el servidor devolvió "
                        "un `codigo_interno` distinto al de la foto enviada.\n\n"
                        "Haz clic en 'Sincronizar IDs Servidor' y vuelve a 'Cargar Carpeta' antes de subir.",
                    )
                    return

                if cancel_event.is_set():
                    status_var.set(
                        f"Pausado tras {elapsed}. Subidas: {res['subidas']:,}, Errores: {res['errores']:,}. "
                        "El avance quedó guardado en caché."
                    )
                    return

                status_var.set(
                    f"Completado en {elapsed}: {res['subidas']:,} subidas OK, {res['errores']:,} errores."
                )
                msg = (
                    f"Subida finalizada en {elapsed}:\n"
                    f"- Subidas exitosas: {res['subidas']:,}\n"
                    f"- Omitidas por duplicado en servidor: {res.get('omitidas_contenido', 0):,}\n"
                    f"- Errores: {res['errores']:,}\n"
                    f"- Total ya omitidas (servidor/caché): {res['omitidas']:,}"
                )
                if rep_path:
                    msg += f"\n\nReporte guardado en:\n{rep_path}"
                messagebox.showinfo("Subida Completada", msg)

            root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def export_csv():
        if not all_items:
            messagebox.showinfo("Sin datos", "No hay fotos cargadas para exportar.")
            return
        out = filedialog.asksaveasfilename(
            title="Guardar Reporte de Subida",
            defaultextension=".csv",
            initialfile="reporte_subida_servidor.csv",
            filetypes=[("CSV", "*.csv")],
        )
        if out:
            saved = save_upload_report_csv(all_items, out)
            if saved:
                messagebox.showinfo("Reporte Exportado", f"Guardado en:\n{saved}")
            else:
                messagebox.showerror("Error", "No se pudo guardar el archivo CSV.")

    btn_load.configure(command=load_folder)
    btn_test.configure(command=test_one_photo)
    btn_upload.configure(command=lambda: start_upload(retry_only_errors=False))
    btn_retry.configure(command=lambda: start_upload(retry_only_errors=True))
    btn_export.configure(command=export_csv)

    root.mainloop()


# ==============================================================================
# PUNTO DE ENTRADA (GUI O CLI)
# ==============================================================================
def main():
    parser = argparse.ArgumentParser(
        description="Subidor masivo de fotos al endpoint POST /query/response/upload_photo."
    )
    parser.add_argument("--carpeta", "-c", help="Carpeta con fotos a subir")
    parser.add_argument("--url", default="https://api.acontarsac.com", help="URL base del servidor API")
    parser.add_argument("--user-id", type=int, default=1, help="ID del usuario autenticado (users.id)")
    parser.add_argument("--db", default=str(APP_DIR / "orap2022.db"), help="Ruta a BD SQLite local (si --fuente-ids local)")
    parser.add_argument("--fuente-ids", choices=["servidor", "local"], default="servidor", help="Origen de los IDs (defecto: servidor)")
    parser.add_argument("--dedup-servidor", choices=["omitir_con_foto", "comparar_contenido", "no_omitir"], default="omitir_con_foto", help="Regla para evitar duplicados ya existentes en asset_photos del servidor")
    parser.add_argument("--workers", type=int, default=4, help="Hilos paralelos de subida (defecto: 4)")
    parser.add_argument("--reintentos", type=int, default=3, help="Reintentos por foto (defecto: 3)")
    parser.add_argument("--recursivo", action="store_true", help="Buscar fotos también en subcarpetas")
    parser.add_argument("--sin-cache", action="store_true", help="No omitir fotos ya subidas en caché")
    parser.add_argument("--incluir-sin-id", action="store_true", help="Intentar subir también fotos con id=0")

    args = parser.parse_args()

    if args.carpeta:
        folder = os.path.abspath(args.carpeta)
        items, st = scan_photos_for_upload(
            folder=folder,
            db_path=args.db,
            base_url=args.url,
            recursive=args.recursivo,
            use_cache=not args.sin_cache,
            id_source=args.fuente_ids,
            server_dedup_mode=args.dedup_servidor,
        )
        print(
            f"Fotos encontradas: {st['total']:,} | Con ID ({args.fuente_ids}): {st['con_id']:,} | "
            f"Ya en servidor: {st['ya_en_servidor']:,} | Pendientes: {st['pendientes']:,} | En caché: {st['en_cache']:,}"
        )

        def cli_prog(msg: str, cur: int, tot: int):
            print(f"\r{msg[:115]:<115}", end="", flush=True)

        t0 = time.monotonic()
        res = upload_batch_parallel(
            items=items,
            base_url=args.url,
            user_id=args.user_id,
            server_dedup_mode=args.dedup_servidor,
            workers=args.workers,
            max_retries=args.reintentos,
            use_cache=not args.sin_cache,
            skip_without_id=not args.incluir_sin_id,
            progress_cb=cli_prog,
        )
        rep = save_upload_report_csv(items, os.path.join(folder, "reporte_subida_servidor.csv"))
        print(f"\nFinalizado en {format_eta(time.monotonic() - t0)} | Subidas: {res['subidas']:,} | Errores: {res['errores']:,}")
        if rep:
            print(f"Reporte CSV: {rep}")
    else:
        iniciar_gui()


if __name__ == "__main__":
    main()
