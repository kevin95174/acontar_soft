#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Recopilador y Depurador de Fotos Duplicadas + Verificador de Código Interno
===========================================================================
Optimizado para grandes volúmenes (+150,000 fotos):
- Escaneo rápido con os.scandir.
- Duplicados exactos en 2 etapas (pre-hash 16 KB + SHA-256 en paralelo).
- Duplicados visuales O(N) con índice por bloques (Multi-Index Hashing) + dHash en paralelo.
- OCR nativo de Windows en paralelo (pool de workers) con recorte rápido BMP y fallback.
- Caché SQLite persistente para reanudar sin repetir trabajo si se interrumpe.
- Interfaz Tkinter paginada (no se congela con cientos de miles de fotos),
  velocidad en vivo (fotos/s), tiempo restante estimado (ETA) y vista previa.
"""

import argparse
import base64
import csv
import hashlib
import io
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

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

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".bmp", ".webp",
    ".tif", ".tiff", ".gif", ".jfif", ".heic", ".heif",
}

DEFAULT_OCR_WORKERS = min(8, max(2, (os.cpu_count() or 4) // 2))
DEFAULT_IO_WORKERS = min(12, max(4, os.cpu_count() or 4))
DEFAULT_CACHE_PATH = str(Path(__file__).resolve().parent / "cache_depurador_fotos.sqlite3")
PAGE_SIZE = 1000

PAT_FILENAME_STD = re.compile(r"^([A-Za-z0-9\-]+)_FOTO_(\d+)$", re.IGNORECASE)
PAT_FILENAME_PREFIX = re.compile(r"^([A-Za-z0-9\-]+?)(?:_|\s|-|$)")
PAT_COD_INT = re.compile(
    r"C[OÓ0Q]D[\.,:;•\-\s]*[I1l'|!¡]?NT[\.,:;•\-\s]*([A-Za-z0-9][A-Za-z0-9\-]*)",
    re.IGNORECASE,
)
PAT_INT_FALLBACK = re.compile(
    r"\b[I1l']?NT[\.,:;•\-\s]+(\d+[A-Za-z0-9\-]*)",
    re.IGNORECASE,
)
PAT_COD_PAT = re.compile(
    r"C[OÓ0Q]D[\.,:;•\-\s]*P[A4]T[\.,:;•\-\s]*([A-Za-z0-9][A-Za-z0-9\-]*)",
    re.IGNORECASE,
)

WINDOWS_OCR_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $lang = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | Select-Object -First 1
    if ($null -ne $lang) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang) }
}
if ($null -eq $engine) {
    throw "No hay idiomas de OCR disponibles en Windows."
}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::WriteLine('READY')
[Console]::Out.Flush()
while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line -or $line -eq 'EXIT') { break }
    try {
        $bytes = [Convert]::FromBase64String($line)
        $mem = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        $writer = New-Object Windows.Storage.Streams.DataWriter($mem)
        $writer.WriteBytes($bytes)
        $null = Await ($writer.StoreAsync()) ([UInt32])
        $mem.Seek(0)
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($mem)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $ocr = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $texts = @()
        foreach ($l in $ocr.Lines) { $texts += $l.Text }
        $joined = ($texts -join ' || ')
        [Console]::WriteLine('OK:' + $joined)
    } catch {
        [Console]::WriteLine('ERR:' + $_.Exception.Message)
    }
    [Console]::Out.Flush()
}
"""


@dataclass
class PhotoItem:
    source_path: str
    size: int
    mtime_ns: int = 0
    status: str = "unica"  # "unica", "duplicada_exacta", "duplicada_visual", "error"
    detail: str = ""
    dest_path: str = ""
    planned_name: str = ""
    quick_hash: str = ""
    sha256: str = ""
    dhash: Optional[int] = None
    pixels: int = 0
    file_code: str = ""
    drawn_code: str = ""
    drawn_pat: str = ""
    consistency: str = ""  # "", "ok", "inconsistente_codigo", "inconsistente_formato", "sin_codigo"


def format_eta(seconds: float) -> str:
    """Formatea una duración en segundos de forma legible (ej: 1h 12m, 4m 30s, 18s)."""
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
    return f"{rate:.1f} fotos/s | Restante: ~{format_eta(remaining)}"


# ==============================================================================
# CACHÉ PERSISTENTE SQLITE (REANUDACIÓN AUTOMÁTICA)
# ==============================================================================
class PhotoCache:
    """
    Almacena hashes y resultados OCR en SQLite indexados por (ruta, tamaño, mtime_ns)
    para reanudar análisis grandes sin repetir trabajo ya completado.
    """

    def __init__(self, db_path: str = DEFAULT_CACHE_PATH):
        self.db_path = db_path
        self.conn: Optional[sqlite3.Connection] = None
        self.mem: Dict[str, Tuple[int, int, str, str, Optional[int], int, str, str, int]] = {}
        self._pending: List[Tuple] = []
        self._lock = threading.Lock()

    def open(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS photo_cache (
                path_key TEXT PRIMARY KEY,
                size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                quick_hash TEXT DEFAULT '',
                sha256 TEXT DEFAULT '',
                dhash TEXT,
                pixels INTEGER DEFAULT 0,
                drawn_code TEXT DEFAULT '',
                drawn_pat TEXT DEFAULT '',
                ocr_done INTEGER DEFAULT 0
            )
            """
        )
        self.conn.commit()

        cur = self.conn.execute(
            "SELECT path_key, size, mtime_ns, quick_hash, sha256, dhash, pixels, drawn_code, drawn_pat, ocr_done FROM photo_cache"
        )
        for row in cur:
            raw_dh = row[5]
            if isinstance(raw_dh, str) and raw_dh:
                try:
                    dh_int: Optional[int] = int(raw_dh, 16)
                except ValueError:
                    dh_int = None
            elif isinstance(raw_dh, int):
                dh_int = raw_dh
            else:
                dh_int = None
            self.mem[row[0]] = (
                row[1], row[2], row[3], row[4], dh_int, row[6], row[7], row[8], row[9]
            )

    @staticmethod
    def _key(path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    def get(self, path: str, size: int, mtime_ns: int):
        entry = self.mem.get(self._key(path))
        if entry is not None and entry[0] == size and entry[1] == mtime_ns:
            return entry
        return None

    def put_item(self, it: PhotoItem, ocr_done: Optional[bool] = None) -> None:
        key = self._key(it.source_path)
        with self._lock:
            prev = self.mem.get(key)
            if prev is not None and prev[0] == it.size and prev[1] == it.mtime_ns:
                qh = it.quick_hash or prev[2]
                sh = it.sha256 or prev[3]
                dh = it.dhash if it.dhash is not None else prev[4]
                px = it.pixels or prev[5]
                dc = it.drawn_code if ocr_done else (it.drawn_code or prev[6])
                dp = it.drawn_pat if ocr_done else (it.drawn_pat or prev[7])
                od = 1 if (ocr_done or prev[8]) else 0
            else:
                qh = it.quick_hash
                sh = it.sha256
                dh = it.dhash
                px = it.pixels
                dc = it.drawn_code
                dp = it.drawn_pat
                od = 1 if ocr_done else 0

            val = (it.size, it.mtime_ns, qh, sh, dh, px, dc, dp, od)
            self.mem[key] = val
            dh_db = f"{dh:016x}" if dh is not None else None
            self._pending.append((key, it.size, it.mtime_ns, qh, sh, dh_db, px, dc, dp, od))
            if len(self._pending) >= 300:
                self._flush_locked()

    def _flush_locked(self) -> None:
        if not self._pending or self.conn is None:
            return
        try:
            self.conn.executemany(
                """
                INSERT INTO photo_cache
                    (path_key, size, mtime_ns, quick_hash, sha256, dhash, pixels, drawn_code, drawn_pat, ocr_done)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path_key) DO UPDATE SET
                    size=excluded.size,
                    mtime_ns=excluded.mtime_ns,
                    quick_hash=excluded.quick_hash,
                    sha256=excluded.sha256,
                    dhash=excluded.dhash,
                    pixels=excluded.pixels,
                    drawn_code=excluded.drawn_code,
                    drawn_pat=excluded.drawn_pat,
                    ocr_done=excluded.ocr_done
                """,
                self._pending,
            )
            self.conn.commit()
        finally:
            self._pending.clear()

    def flush(self) -> None:
        with self._lock:
            self._flush_locked()

    def close(self) -> None:
        self.flush()
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None


# ==============================================================================
# OCR NATIVO DE WINDOWS (PERSISTENTE + PARALELIZABLE)
# ==============================================================================
class WindowsOCRWorker:
    """
    Proceso persistente de PowerShell que usa Windows.Media.Ocr sin requerir
    instalaciones externas. Cada hilo de trabajo mantiene su propia instancia.
    """

    def __init__(self):
        self.proc: Optional[subprocess.Popen] = None
        self.available: bool = False
        self.error_msg: str = ""

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def start(self) -> bool:
        if sys.platform != "win32":
            self.error_msg = "OCR nativo solo disponible en Windows."
            return False
        try:
            encoded = base64.b64encode(
                WINDOWS_OCR_PS_SCRIPT.encode("utf-16le")
            ).decode("ascii")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            self.proc = subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-EncodedCommand",
                    encoded,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=flags,
            )
            assert self.proc.stdout is not None
            ready = self.proc.stdout.readline().strip()
            if ready == "READY":
                self.available = True
                return True
            err = self.proc.stderr.read().strip() if self.proc.stderr else ""
            self.error_msg = err or f"Respuesta inesperada de OCR: {ready}"
            self.close()
            return False
        except Exception as e:
            self.error_msg = str(e)
            self.close()
            return False

    def recognize_pil(self, img) -> str:
        if not self.available or self.proc is None:
            return ""
        assert self.proc.stdin is not None and self.proc.stdout is not None
        buf = io.BytesIO()
        # BMP sin compresión es mucho más rápido de codificar que PNG
        img.save(buf, format="BMP")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        try:
            self.proc.stdin.write(b64 + "\n")
            self.proc.stdin.flush()
            resp = self.proc.stdout.readline().strip()
        except Exception:
            return ""
        if resp.startswith("OK:"):
            return resp[3:]
        return ""

    def close(self):
        if self.proc is not None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.write("EXIT\n")
                    self.proc.stdin.flush()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        self.available = False


def sanitize_code(code: str) -> str:
    """Limpia caracteres no válidos para nombre de archivo en Windows."""
    return re.sub(r'[\\/:*?"<>|\s]+', "", code.strip()).upper()


def extract_codes_from_ocr(ocr_text: str) -> Tuple[str, str]:
    """Extrae (codigo_interno, codigo_patrimonial) del texto OCR separado por '||'."""
    if not ocr_text:
        return "", ""

    lines = [ln.strip() for ln in ocr_text.split("||") if ln.strip()]
    cod_int = ""
    cod_pat = ""

    for ln in lines:
        if not cod_int:
            m = PAT_COD_INT.search(ln)
            if m:
                cod_int = sanitize_code(m.group(1))
        if not cod_pat:
            mp = PAT_COD_PAT.search(ln)
            if mp:
                cod_pat = sanitize_code(mp.group(1))

    if not cod_int:
        for ln in lines:
            if "PAT" in ln.upper():
                continue
            m = PAT_INT_FALLBACK.search(ln)
            if m:
                cod_int = sanitize_code(m.group(1))
                break

    return cod_int, cod_pat


def read_drawn_codes_from_image(
    file_path: str,
    ocr_worker: WindowsOCRWorker,
) -> Tuple[str, str]:
    """
    Lee el CÓD. INT y CÓD. PAT dibujados en la tarjeta inferior de la imagen.
    1) Intento rápido: esquina inferior izquierda (65% ancho, 30% alto) en escala
       de grises + BMP (mínimo CPU).
    2) Fallback 1: franja inferior completa (38% alto).
    3) Fallback 2: imagen completa.
    """
    if not HAS_PIL or Image is None or ImageOps is None or not ocr_worker.available:
        return "", ""

    try:
        bilinear = (
            Image.Resampling.BILINEAR
            if hasattr(Image, "Resampling")
            else Image.BILINEAR
        )
        with Image.open(file_path) as raw:
            im = ImageOps.exif_transpose(raw)
            w, h = im.size

            # Intento 1 (rápido): esquina inferior izquierda donde está CÓD. INT
            fast_crop = im.crop((0, int(h * 0.70), int(w * 0.65), h)).convert("L")
            if fast_crop.width < 650:
                scale = 650.0 / max(1, fast_crop.width)
                fast_crop = fast_crop.resize(
                    (int(fast_crop.width * scale), max(1, int(fast_crop.height * scale))),
                    bilinear,
                )
            ocr_text = ocr_worker.recognize_pil(fast_crop)
            cod_int, cod_pat = extract_codes_from_ocr(ocr_text)
            if cod_int:
                return cod_int, cod_pat

            # Intento 2: franja inferior completa (38%)
            wide_crop = im.crop((0, int(h * 0.62), w, h)).convert("L")
            if wide_crop.width < 1000:
                scale = 1000.0 / max(1, wide_crop.width)
                wide_crop = wide_crop.resize(
                    (int(wide_crop.width * scale), max(1, int(wide_crop.height * scale))),
                    bilinear,
                )
            ocr_wide = ocr_worker.recognize_pil(wide_crop)
            cod_int2, cod_pat2 = extract_codes_from_ocr(ocr_wide)
            if cod_int2:
                return cod_int2, cod_pat2 or cod_pat

            # Intento 3: imagen completa
            full_img = im.convert("L")
            if full_img.width > 1400:
                scale = 1400.0 / full_img.width
                full_img = full_img.resize(
                    (1400, max(1, int(full_img.height * scale))),
                    bilinear,
                )
            ocr_full = ocr_worker.recognize_pil(full_img)
            cod_int3, cod_pat3 = extract_codes_from_ocr(ocr_full)
            return cod_int3, cod_pat3 or cod_pat2 or cod_pat
    except Exception:
        return "", ""


# ==============================================================================
# UTILIDADES DE HASH, ESCANEO Y NOMBRADO
# ==============================================================================
def parse_filename_info(file_path: str) -> Tuple[str, Optional[int], bool]:
    """
    Analiza el nombre del archivo.
    Retorna: (codigo_extraido, indice_si_cumple_formato, cumple_formato_std)
    """
    stem = Path(file_path).stem
    m = PAT_FILENAME_STD.match(stem)
    if m:
        return sanitize_code(m.group(1)), int(m.group(2)), True

    mp = PAT_FILENAME_PREFIX.match(stem)
    prefix = sanitize_code(mp.group(1)) if mp else ""
    return prefix, None, False


def is_subpath(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def compute_quick_hash(file_path: str, size: int, sample_bytes: int = 8192) -> str:
    """
    Hash rápido de cabecera + cola (8 KB inicio + 8 KB final + tamaño) para
    descartar casi al instante archivos del mismo tamaño que son distintos.
    """
    hasher = hashlib.blake2b(digest_size=16)
    hasher.update(str(size).encode("ascii"))
    with open(file_path, "rb") as f:
        head = f.read(sample_bytes)
        hasher.update(head)
        if size > sample_bytes:
            f.seek(max(0, size - sample_bytes))
            hasher.update(f.read(sample_bytes))
    return hasher.hexdigest()


def compute_sha256(file_path: str, chunk_size: int = 131072) -> str:
    """Calcula el hash SHA-256 completo del archivo."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_dhash_and_pixels(file_path: str, hash_size: int = 8) -> Tuple[Optional[int], int]:
    """Calcula dHash perceptual de 64 bits y cantidad de píxeles (w*h)."""
    if not HAS_PIL or Image is None or ImageOps is None:
        return None, 0

    try:
        bilinear = (
            Image.Resampling.BILINEAR
            if hasattr(Image, "Resampling")
            else Image.BILINEAR
        )
        with Image.open(file_path) as img:
            img = ImageOps.exif_transpose(img)
            pixels = img.width * img.height
            gray = img.convert("L").resize((hash_size + 1, hash_size), bilinear)
            pix = list(gray.getdata())

        diff_bits = 0
        bit_index = 0
        for row in range(hash_size):
            row_start = row * (hash_size + 1)
            for col in range(hash_size):
                if pix[row_start + col] > pix[row_start + col + 1]:
                    diff_bits |= 1 << bit_index
                bit_index += 1
        return diff_bits, pixels
    except Exception:
        return None, 0


def hamming_distance(hash1: int, hash2: int) -> int:
    return (hash1 ^ hash2).bit_count()


def split_hash_blocks(h: int, num_blocks: int) -> List[int]:
    """
    Divide un hash de 64 bits en `num_blocks` bloques contiguos para
    Multi-Index Hashing (principio del palomar: si Hamming <= threshold y
    num_blocks = threshold + 1, al menos un bloque coincide exactamente).
    """
    blocks: List[int] = []
    base = 64 // num_blocks
    rem = 64 % num_blocks
    shift = 0
    for i in range(num_blocks):
        bits = base + (1 if i < rem else 0)
        mask = (1 << bits) - 1
        blocks.append((h >> shift) & mask)
        shift += bits
    return blocks


def fast_walk_photos(
    src_path: Path,
    dst_path: Optional[Path],
    recursive: bool,
    cancel_event: Optional[threading.Event],
    progress_cb=None,
) -> Tuple[List[Tuple[str, int, int]], int]:
    """
    Escaneo rápido de carpetas con os.scandir (reutiliza stat del sistema de
    archivos en Windows, mucho más rápido que os.walk + os.path.getsize).
    """
    results: List[Tuple[str, int, int]] = []
    total_files = 0
    stack: List[Path] = [src_path]
    last_report = time.monotonic()

    while stack:
        if cancel_event and cancel_event.is_set():
            return results, total_files

        cur_dir = stack.pop()
        if dst_path is not None and is_subpath(cur_dir, dst_path):
            continue

        try:
            with os.scandir(cur_dir) as it:
                for entry in it:
                    if cancel_event and cancel_event.is_set():
                        return results, total_files
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if recursive:
                                sub_p = Path(entry.path)
                                if dst_path is None or not is_subpath(sub_p, dst_path):
                                    stack.append(sub_p)
                        elif entry.is_file(follow_symlinks=False):
                            total_files += 1
                            ext = os.path.splitext(entry.name)[1].lower()
                            if ext in IMAGE_EXTENSIONS:
                                st = entry.stat(follow_symlinks=False)
                                results.append((entry.path, st.st_size, st.st_mtime_ns))
                            if progress_cb and (total_files % 1000 == 0):
                                now = time.monotonic()
                                if now - last_report >= 0.25:
                                    last_report = now
                                    progress_cb(
                                        f"Escaneando carpetas: {total_files:,} archivos revisados, {len(results):,} fotos encontradas...",
                                        0,
                                        0,
                                    )
                    except OSError:
                        continue
        except OSError:
            continue

    results.sort(key=lambda x: x[0].lower())
    return results, total_files


def unique_destination_path(dest_dir: Path, filename: str) -> Path:
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        candidate = dest_dir / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def unique_indexed_code_path(dest_dir: Path, code: str, start_idx: int, ext: str) -> Tuple[Path, int]:
    idx = max(1, start_idx)
    while True:
        candidate = dest_dir / f"{code}_FOTO_{idx}{ext}"
        if not candidate.exists():
            return candidate, idx
        idx += 1


def assign_planned_names_and_consistency(
    items: List[PhotoItem],
    verify_ocr: bool,
) -> None:
    """
    Asigna estado de consistencia y nombre planificado
    `[CODIGO_INTERNO]_FOTO_[INDICE]` para cada foto única.
    """
    unique_items = [it for it in items if it.status == "unica"]
    if not verify_ocr:
        for it in unique_items:
            it.planned_name = os.path.basename(it.source_path)
        return

    grouped: Dict[str, List[Tuple[int, str, PhotoItem]]] = {}
    for it in unique_items:
        file_code, file_idx, is_std = parse_filename_info(it.source_path)
        it.file_code = file_code

        if not it.drawn_code:
            it.consistency = "sin_codigo"
            it.planned_name = os.path.basename(it.source_path)
            it.detail = "No se detectó 'CÓD. INT' dibujado en la foto"
            continue

        if is_std and file_code == it.drawn_code:
            it.consistency = "ok"
            it.detail = f"Nombre consistente con CÓD. INT: {it.drawn_code}"
            sort_order = (0, file_idx if file_idx is not None else 999999)
        elif file_code and file_code != it.drawn_code:
            it.consistency = "inconsistente_codigo"
            it.detail = (
                f"INCONSISTENCIA: nombre indica '{file_code}' pero la foto dice "
                f"CÓD. INT: {it.drawn_code}"
            )
            sort_order = (1, file_idx if file_idx is not None else 999999)
        else:
            it.consistency = "inconsistente_formato"
            it.detail = (
                f"INCONSISTENCIA de formato: debe ser {it.drawn_code}_FOTO_[INDICE]"
            )
            sort_order = (1, 999999)

        grouped.setdefault(it.drawn_code, []).append(
            (sort_order[0] * 1000000 + sort_order[1], it.source_path.lower(), it)
        )

    for code, entries in grouped.items():
        entries.sort(key=lambda t: (t[0], t[1]))
        for idx, (_, _, it) in enumerate(entries, 1):
            ext = Path(it.source_path).suffix.lower() or ".jpg"
            it.planned_name = f"{code}_FOTO_{idx}{ext}"


# ==============================================================================
# MOTOR PRINCIPAL OPTIMIZADO
# ==============================================================================
def scan_and_deduplicate(
    source_dir: str,
    dest_dir: Optional[str] = None,
    recursive: bool = True,
    detect_visual: bool = False,
    visual_threshold: int = 4,
    verify_ocr: bool = True,
    ocr_workers: int = DEFAULT_OCR_WORKERS,
    use_cache: bool = True,
    cache_path: str = DEFAULT_CACHE_PATH,
    cancel_event: Optional[threading.Event] = None,
    progress_cb=None,
) -> Tuple[List[PhotoItem], Dict[str, int]]:
    """
    Pipeline optimizado para grandes volúmenes:
    1) Escaneo rápido (os.scandir) + duplicados exactos en 2 fases (pre-hash + SHA-256 paralelo).
    2) Duplicados visuales O(N) con dHash paralelo + Multi-Index Hashing.
    3) OCR paralelo de CÓD. INT únicamente sobre fotos únicas + caché SQLite reanudable.
    """
    src_path = Path(source_dir).resolve()
    dst_path = Path(dest_dir).resolve() if dest_dir else None

    stats = {
        "total_archivos": 0,
        "fotos_encontradas": 0,
        "unicas": 0,
        "duplicadas_exactas": 0,
        "duplicadas_visuales": 0,
        "inconsistentes": 0,
        "sin_codigo": 0,
        "errores": 0,
        "cache_hits": 0,
    }

    cache: Optional[PhotoCache] = None
    if use_cache:
        cache = PhotoCache(cache_path)
        try:
            cache.open()
        except Exception:
            cache = None

    try:
        if progress_cb:
            progress_cb("Escaneando carpetas y archivos...", 0, 0)

        photo_entries, total_files = fast_walk_photos(
            src_path, dst_path, recursive, cancel_event, progress_cb
        )
        stats["total_archivos"] = total_files
        stats["fotos_encontradas"] = len(photo_entries)

        if not photo_entries or (cancel_event and cancel_event.is_set()):
            return [], stats

        items: List[PhotoItem] = [
            PhotoItem(source_path=p, size=sz, mtime_ns=mt)
            for (p, sz, mt) in photo_entries
        ]

        # ------------------------------------------------------------------
        # PASO 1: DUPLICADOS EXACTOS (tamaño -> pre-hash 16KB -> SHA-256)
        # ------------------------------------------------------------------
        size_groups: Dict[int, List[PhotoItem]] = {}
        for it in items:
            if it.size < 0:
                it.status = "error"
                it.detail = "No se pudo leer el tamaño del archivo"
                stats["errores"] += 1
            else:
                size_groups.setdefault(it.size, []).append(it)

        same_size_items = [
            it for grp in size_groups.values() if len(grp) > 1 for it in grp
        ]

        if same_size_items:
            t1 = time.monotonic()
            to_qhash: List[PhotoItem] = []
            for it in same_size_items:
                cached = cache.get(it.source_path, it.size, it.mtime_ns) if cache else None
                if cached and cached[2]:
                    it.quick_hash = cached[2]
                    if cached[3]:
                        it.sha256 = cached[3]
                    stats["cache_hits"] += 1
                else:
                    to_qhash.append(it)

            if to_qhash:
                q_total = len(to_qhash)
                done_q = 0
                if progress_cb:
                    progress_cb(
                        f"Paso 1a: Pre-hash rápido en {q_total:,} candidatas con mismo tamaño...",
                        0,
                        q_total,
                    )

                def _do_qhash(item: PhotoItem):
                    if cancel_event and cancel_event.is_set():
                        return item, None, None
                    try:
                        return item, compute_quick_hash(item.source_path, item.size), None
                    except Exception as e:
                        return item, None, str(e)

                with ThreadPoolExecutor(max_workers=DEFAULT_IO_WORKERS) as ex:
                    futures = [ex.submit(_do_qhash, it) for it in to_qhash]
                    last_ui = time.monotonic()
                    for fut in as_completed(futures):
                        if cancel_event and cancel_event.is_set():
                            break
                        item, qh, err = fut.result()
                        done_q += 1
                        if err:
                            item.status = "error"
                            item.detail = f"Error al leer archivo: {err}"
                            stats["errores"] += 1
                        elif qh:
                            item.quick_hash = qh
                            if cache:
                                cache.put_item(item)
                        if progress_cb and (done_q == q_total or done_q % 100 == 0):
                            now = time.monotonic()
                            if done_q == q_total or now - last_ui >= 0.2:
                                last_ui = now
                                eta_txt = format_speed_eta(done_q, q_total, t1)
                                progress_cb(
                                    f"Paso 1a (Pre-hash): {done_q:,}/{q_total:,} ({eta_txt})",
                                    done_q,
                                    q_total,
                                )

            if cancel_event and cancel_event.is_set():
                return items, stats

            # Agrupar por (size, quick_hash) y calcular SHA-256 solo en colisiones
            q_groups: Dict[Tuple[int, str], List[PhotoItem]] = {}
            for it in same_size_items:
                if it.status != "error" and it.quick_hash:
                    q_groups.setdefault((it.size, it.quick_hash), []).append(it)

            to_sha = [
                it for grp in q_groups.values() if len(grp) > 1
                for it in grp if not it.sha256
            ]
            if to_sha:
                t_sha = time.monotonic()
                s_total = len(to_sha)
                done_s = 0
                if progress_cb:
                    progress_cb(
                        f"Paso 1b: SHA-256 completo en {s_total:,} duplicadas potenciales...",
                        0,
                        s_total,
                    )

                def _do_sha(item: PhotoItem):
                    if cancel_event and cancel_event.is_set():
                        return item, None, None
                    try:
                        return item, compute_sha256(item.source_path), None
                    except Exception as e:
                        return item, None, str(e)

                with ThreadPoolExecutor(max_workers=DEFAULT_IO_WORKERS) as ex:
                    futures = [ex.submit(_do_sha, it) for it in to_sha]
                    last_ui = time.monotonic()
                    for fut in as_completed(futures):
                        if cancel_event and cancel_event.is_set():
                            break
                        item, dig, err = fut.result()
                        done_s += 1
                        if err:
                            item.status = "error"
                            item.detail = f"Error al calcular SHA-256: {err}"
                            stats["errores"] += 1
                        elif dig:
                            item.sha256 = dig
                            if cache:
                                cache.put_item(item)
                        if progress_cb and (done_s == s_total or done_s % 50 == 0):
                            now = time.monotonic()
                            if done_s == s_total or now - last_ui >= 0.2:
                                last_ui = now
                                eta_txt = format_speed_eta(done_s, s_total, t_sha)
                                progress_cb(
                                    f"Paso 1b (SHA-256): {done_s:,}/{s_total:,} ({eta_txt})",
                                    done_s,
                                    s_total,
                                )

            if cancel_event and cancel_event.is_set():
                return items, stats

            # Marcar duplicadas exactas en orden determinista
            seen_sha: Dict[str, str] = {}
            for it in items:
                if it.status != "unica" or not it.sha256:
                    continue
                if it.sha256 in seen_sha:
                    it.status = "duplicada_exacta"
                    it.detail = f"Idéntica a: {seen_sha[it.sha256]}"
                    stats["duplicadas_exactas"] += 1
                else:
                    seen_sha[it.sha256] = it.source_path

            if cache:
                cache.flush()

        # ------------------------------------------------------------------
        # PASO 2 (opcional): DUPLICADOS VISUALES O(N) (dHash paralelo + MIH)
        # ------------------------------------------------------------------
        if detect_visual and HAS_PIL:
            unique_candidates = [it for it in items if it.status == "unica"]
            to_dhash: List[PhotoItem] = []

            for it in unique_candidates:
                cached = cache.get(it.source_path, it.size, it.mtime_ns) if cache else None
                if cached and cached[4] is not None:
                    it.dhash = cached[4]
                    it.pixels = cached[5]
                    stats["cache_hits"] += 1
                else:
                    to_dhash.append(it)

            if to_dhash:
                t_vis = time.monotonic()
                v_total = len(to_dhash)
                done_v = 0
                if progress_cb:
                    progress_cb(
                        f"Paso 2: Calculando huella visual (dHash) en {v_total:,} fotos únicas...",
                        0,
                        v_total,
                    )

                def _do_dhash(item: PhotoItem):
                    if cancel_event and cancel_event.is_set():
                        return item, None, 0
                    dh, px = compute_dhash_and_pixels(item.source_path)
                    return item, dh, px

                with ThreadPoolExecutor(max_workers=DEFAULT_IO_WORKERS) as ex:
                    futures = [ex.submit(_do_dhash, it) for it in to_dhash]
                    last_ui = time.monotonic()
                    for fut in as_completed(futures):
                        if cancel_event and cancel_event.is_set():
                            break
                        item, dh, px = fut.result()
                        done_v += 1
                        item.dhash = dh
                        item.pixels = px
                        if cache and dh is not None:
                            cache.put_item(item)
                        if progress_cb and (done_v == v_total or done_v % 50 == 0):
                            now = time.monotonic()
                            if done_v == v_total or now - last_ui >= 0.2:
                                last_ui = now
                                eta_txt = format_speed_eta(done_v, v_total, t_vis)
                                progress_cb(
                                    f"Paso 2 (Huella visual): {done_v:,}/{v_total:,} ({eta_txt})",
                                    done_v,
                                    v_total,
                                )

                if cache:
                    cache.flush()

            if cancel_event and cancel_event.is_set():
                return items, stats

            # Agrupar duplicadas visuales con Multi-Index Hashing (O(N))
            if progress_cb:
                progress_cb("Paso 2: Comparando huellas visuales con índice rápido...", 0, 0)

            unique_candidates.sort(key=lambda x: (x.pixels, x.size), reverse=True)
            thr = max(0, min(10, int(visual_threshold)))

            if thr == 0:
                seen_exact_dh: Dict[int, PhotoItem] = {}
                for it in unique_candidates:
                    if it.dhash is None:
                        continue
                    ref = seen_exact_dh.get(it.dhash)
                    if ref is not None:
                        it.status = "duplicada_visual"
                        it.detail = f"Similar visualmente a: {ref.source_path}"
                        stats["duplicadas_visuales"] += 1
                    else:
                        seen_exact_dh[it.dhash] = it
            else:
                num_blocks = thr + 1
                tables: List[Dict[int, List[int]]] = [{} for _ in range(num_blocks)]
                kept_refs: List[PhotoItem] = []

                for it in unique_candidates:
                    if cancel_event and cancel_event.is_set():
                        return items, stats
                    if it.dhash is None:
                        continue

                    blocks = split_hash_blocks(it.dhash, num_blocks)
                    checked: Set[int] = set()
                    matched_ref: Optional[PhotoItem] = None

                    for b_idx, b_val in enumerate(blocks):
                        bucket = tables[b_idx].get(b_val)
                        if not bucket:
                            continue
                        for ref_idx in bucket:
                            if ref_idx in checked:
                                continue
                            checked.add(ref_idx)
                            ref_item = kept_refs[ref_idx]
                            if (
                                ref_item.dhash is not None
                                and hamming_distance(it.dhash, ref_item.dhash) <= thr
                            ):
                                matched_ref = ref_item
                                break
                        if matched_ref is not None:
                            break

                    if matched_ref is not None:
                        it.status = "duplicada_visual"
                        it.detail = f"Similar visualmente a: {matched_ref.source_path}"
                        stats["duplicadas_visuales"] += 1
                    else:
                        new_idx = len(kept_refs)
                        kept_refs.append(it)
                        for b_idx, b_val in enumerate(blocks):
                            tables[b_idx].setdefault(b_val, []).append(new_idx)

        # ------------------------------------------------------------------
        # PASO 3 (opcional): OCR PARALELO DE CÓD. INT SOLO SOBRE FOTOS ÚNICAS
        # ------------------------------------------------------------------
        if verify_ocr and HAS_PIL:
            unique_for_ocr = [it for it in items if it.status == "unica"]
            to_ocr: List[PhotoItem] = []

            for it in unique_for_ocr:
                cached = cache.get(it.source_path, it.size, it.mtime_ns) if cache else None
                if cached and cached[8] == 1:
                    it.drawn_code = cached[6]
                    it.drawn_pat = cached[7]
                    stats["cache_hits"] += 1
                else:
                    to_ocr.append(it)

            if to_ocr:
                n_workers = max(1, min(16, int(ocr_workers), len(to_ocr)))
                o_total = len(to_ocr)
                t_ocr = time.monotonic()

                if progress_cb:
                    progress_cb(
                        f"Paso 3: Iniciando {n_workers} motores OCR de Windows para {o_total:,} fotos únicas...",
                        0,
                        o_total,
                    )

                work_q: queue.Queue = queue.Queue()
                for it in to_ocr:
                    work_q.put(it)

                done_lock = threading.Lock()
                done_count = 0
                last_ui = [time.monotonic()]
                ocr_errors: List[str] = []

                def ocr_thread_fn():
                    nonlocal done_count
                    with WindowsOCRWorker() as wkr:
                        if not wkr.available:
                            with done_lock:
                                ocr_errors.append(wkr.error_msg)
                            return

                        while True:
                            if cancel_event and cancel_event.is_set():
                                break
                            try:
                                item: PhotoItem = work_q.get_nowait()
                            except queue.Empty:
                                break

                            try:
                                cod_int, cod_pat = read_drawn_codes_from_image(
                                    item.source_path, wkr
                                )
                                item.drawn_code = cod_int
                                item.drawn_pat = cod_pat
                                if cache:
                                    cache.put_item(item, ocr_done=True)
                            finally:
                                work_q.task_done()
                                with done_lock:
                                    done_count += 1
                                    cur_done = done_count
                                    now = time.monotonic()
                                    if progress_cb and (
                                        cur_done == o_total
                                        or cur_done == 1
                                        or now - last_ui[0] >= 0.25
                                    ):
                                        last_ui[0] = now
                                        eta_txt = format_speed_eta(cur_done, o_total, t_ocr)
                                        cached_cnt = len(unique_for_ocr) - o_total
                                        c_note = f" | Caché: {cached_cnt:,}" if cached_cnt else ""
                                        progress_cb(
                                            f"Paso 3 (OCR x{n_workers}): {cur_done:,}/{o_total:,} ({eta_txt}){c_note}",
                                            cur_done,
                                            o_total,
                                        )

                threads = [
                    threading.Thread(target=ocr_thread_fn, daemon=True)
                    for _ in range(n_workers)
                ]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join()

                if cache:
                    cache.flush()

                if done_count == 0 and ocr_errors:
                    err_txt = ocr_errors[0]
                    for it in to_ocr:
                        it.consistency = "sin_codigo"
                        it.detail = f"OCR no disponible: {err_txt}"

            assign_planned_names_and_consistency(items, verify_ocr=True)
        else:
            assign_planned_names_and_consistency(items, verify_ocr=False)

        stats["unicas"] = sum(1 for it in items if it.status == "unica")
        stats["inconsistentes"] = sum(
            1 for it in items
            if it.status == "unica" and it.consistency in ("inconsistente_codigo", "inconsistente_formato")
        )
        stats["sin_codigo"] = sum(
            1 for it in items
            if it.status == "unica" and it.consistency == "sin_codigo"
        )
        return items, stats
    finally:
        if cache is not None:
            cache.close()


def collect_unique_photos(
    items: List[PhotoItem],
    dest_dir: str,
    move_files: bool = False,
    rename_by_drawn_code: bool = True,
    save_report: bool = True,
    cancel_event: Optional[threading.Event] = None,
    progress_cb=None,
) -> Tuple[int, int, Optional[str]]:
    """
    Copia (o mueve) las fotos marcadas como 'unica' hacia `dest_dir`,
    renombrándolas al formato `[CODIGO_INTERNO]_FOTO_[INDICE]` según lo dibujado
    en la foto cuando `rename_by_drawn_code=True`.
    """
    dst_path = Path(dest_dir).resolve()
    dst_path.mkdir(parents=True, exist_ok=True)

    unique_items = [it for it in items if it.status == "unica"]

    def _planned_sort_key(it: PhotoItem):
        m = PAT_FILENAME_STD.match(Path(it.planned_name).stem) if it.planned_name else None
        if m:
            return (0, m.group(1).upper(), int(m.group(2)), it.source_path.lower())
        return (1, it.drawn_code, 0, it.source_path.lower())

    if rename_by_drawn_code:
        unique_items.sort(key=_planned_sort_key)

    total = len(unique_items)
    copied = 0
    errors = 0
    code_next_idx: Dict[str, int] = {}
    t0 = time.monotonic()
    last_ui = t0

    for idx, it in enumerate(unique_items, 1):
        if cancel_event and cancel_event.is_set():
            break

        src = Path(it.source_path)
        if progress_cb and (idx == 1 or idx == total or idx % 20 == 0):
            now = time.monotonic()
            if idx == 1 or idx == total or now - last_ui >= 0.25:
                last_ui = now
                accion = "Moviendo" if move_files else "Copiando"
                eta_txt = format_speed_eta(idx, total, t0)
                progress_cb(f"{accion} fotos ({idx:,}/{total:,}) | {eta_txt}", idx, total)

        try:
            ext = src.suffix.lower() or ".jpg"
            if rename_by_drawn_code and it.drawn_code:
                start_i = code_next_idx.get(it.drawn_code, 1)
                target, used_i = unique_indexed_code_path(dst_path, it.drawn_code, start_i, ext)
                code_next_idx[it.drawn_code] = used_i + 1
            else:
                target = unique_destination_path(dst_path, src.name)

            if move_files:
                shutil.move(str(src), str(target))
            else:
                shutil.copy2(str(src), str(target))

            it.dest_path = str(target)
            it.planned_name = target.name
            if target.name.lower() != src.name.lower():
                if it.consistency in ("inconsistente_codigo", "inconsistente_formato"):
                    it.detail = f"Corregida: {src.name} -> {target.name} (CÓD. INT: {it.drawn_code})"
                elif rename_by_drawn_code and it.drawn_code:
                    it.detail = f"Renombrada a {target.name} (CÓD. INT: {it.drawn_code})"
                else:
                    it.detail = f"Renombrada a {target.name} (evitar colisión)"
            elif not it.detail:
                it.detail = "Recopilada correctamente"
            copied += 1
        except Exception as e:
            it.status = "error"
            it.detail = f"Error al copiar/mover: {e}"
            errors += 1

    report_path: Optional[str] = None
    if save_report and items:
        rpath = dst_path / "reporte_depuracion_fotos.csv"
        try:
            with open(rpath, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Estado",
                    "Consistencia",
                    "Nombre_Original",
                    "Codigo_En_Nombre",
                    "Codigo_En_Foto",
                    "Codigo_Patrimonial_Foto",
                    "Nombre_Final",
                    "Tamano_Bytes",
                    "Ruta_Origen",
                    "Ruta_Destino",
                    "Detalle",
                ])
                for it in items:
                    writer.writerow([
                        it.status,
                        it.consistency or "-",
                        os.path.basename(it.source_path),
                        it.file_code,
                        it.drawn_code,
                        it.drawn_pat,
                        it.planned_name,
                        it.size,
                        it.source_path,
                        it.dest_path,
                        it.detail,
                    ])
            report_path = str(rpath)
        except Exception:
            report_path = None

    return copied, errors, report_path


# ==============================================================================
# INTERFAZ GRÁFICA (TKINTER PAGINADA PARA +150,000 FOTOS)
# ==============================================================================
def iniciar_gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("Recopilador de Fotos Sin Duplicados + Verificador de Código Interno (Optimizado)")
    root.geometry("1280x780")
    root.minsize(1000, 640)

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    source_var = tk.StringVar()
    dest_var = tk.StringVar()
    recursive_var = tk.BooleanVar(value=True)
    visual_var = tk.BooleanVar(value=False)
    threshold_var = tk.IntVar(value=4)
    verify_ocr_var = tk.BooleanVar(value=True)
    rename_by_code_var = tk.BooleanVar(value=True)
    workers_var = tk.IntVar(value=DEFAULT_OCR_WORKERS)
    use_cache_var = tk.BooleanVar(value=True)
    move_var = tk.BooleanVar(value=False)
    report_var = tk.BooleanVar(value=True)
    filter_var = tk.StringVar(value="Todas")
    search_var = tk.StringVar(value="")
    page_info_var = tk.StringVar(value="Página 0 / 0 (0 registros)")
    status_var = tk.StringVar(
        value="Listo. Selecciona una carpeta origen (optimizado para +150,000 fotos con OCR en paralelo y caché)."
    )

    stat_vars = {
        "total_archivos": tk.StringVar(value="0"),
        "fotos_encontradas": tk.StringVar(value="0"),
        "unicas": tk.StringVar(value="0"),
        "duplicadas": tk.StringVar(value="0"),
        "inconsistentes": tk.StringVar(value="0"),
        "sin_codigo": tk.StringVar(value="0"),
        "errores": tk.StringVar(value="0"),
    }

    current_items: List[PhotoItem] = []
    filtered_items: List[PhotoItem] = []
    page_items: List[PhotoItem] = []
    current_page = 0
    preview_photo_ref = None
    preview_card_ref = None
    cancel_event = threading.Event()
    is_running = False

    main = ttk.Frame(root, padding=12)
    main.pack(fill=tk.BOTH, expand=True)

    # Encabezado
    ttk.Label(
        main,
        text="Recopilador de Fotos, Depurador de Duplicadas y Verificador de Código Interno",
        font=("Segoe UI", 15, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        main,
        text="Depura duplicadas por contenido, lee CÓD. INT en paralelo, detecta inconsistencias y renombra a [CODIGO_INTERNO]_FOTO_[INDICE].",
        foreground="#555",
    ).pack(anchor="w", pady=(0, 8))

    # Carpetas
    folders_frame = ttk.LabelFrame(main, text=" Carpetas ", padding=8)
    folders_frame.pack(fill=tk.X, pady=(0, 8))

    row_src = ttk.Frame(folders_frame)
    row_src.pack(fill=tk.X, pady=(0, 5))
    ttk.Label(row_src, text="Carpeta origen:", width=16).pack(side=tk.LEFT)
    ttk.Entry(row_src, textvariable=source_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

    def choose_source():
        folder = filedialog.askdirectory(title="Seleccionar Carpeta a Analizar")
        if folder:
            abs_src = os.path.abspath(folder)
            source_var.set(abs_src)
            parent = os.path.dirname(abs_src)
            base = os.path.basename(abs_src.rstrip("\\/")) or "fotos"
            if not dest_var.get().strip():
                dest_var.set(os.path.join(parent, f"{base}_recopiladas"))

    ttk.Button(row_src, text="Explorar...", command=choose_source).pack(side=tk.LEFT)

    row_dst = ttk.Frame(folders_frame)
    row_dst.pack(fill=tk.X)
    ttk.Label(row_dst, text="Carpeta destino:", width=16).pack(side=tk.LEFT)
    ttk.Entry(row_dst, textvariable=dest_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

    def choose_dest():
        initial = dest_var.get().strip() or source_var.get().strip() or os.getcwd()
        folder = filedialog.askdirectory(title="Seleccionar Carpeta Destino", initialdir=initial)
        if folder:
            dest_var.set(os.path.abspath(folder))

    ttk.Button(row_dst, text="Explorar...", command=choose_dest).pack(side=tk.LEFT)

    # Opciones
    opts_frame = ttk.LabelFrame(main, text=" Opciones de Depuración, Rendimiento y Verificación ", padding=8)
    opts_frame.pack(fill=tk.X, pady=(0, 8))

    opt_row1 = ttk.Frame(opts_frame)
    opt_row1.pack(fill=tk.X, pady=(0, 4))

    ttk.Checkbutton(opt_row1, text="Incluir subcarpetas", variable=recursive_var).pack(side=tk.LEFT, padx=(0, 14))

    chk_ocr = ttk.Checkbutton(
        opt_row1,
        text="Leer CÓD. INT en foto y verificar inconsistencias",
        variable=verify_ocr_var,
    )
    chk_ocr.pack(side=tk.LEFT, padx=(0, 14))

    chk_rename = ttk.Checkbutton(
        opt_row1,
        text="Renombrar a [CODIGO_INTERNO]_FOTO_[INDICE]",
        variable=rename_by_code_var,
    )
    chk_rename.pack(side=tk.LEFT, padx=(0, 14))

    ttk.Label(opt_row1, text="Hilos OCR:").pack(side=tk.LEFT, padx=(0, 4))
    ttk.Spinbox(opt_row1, from_=1, to=16, textvariable=workers_var, width=4).pack(side=tk.LEFT)

    def on_ocr_toggle(*_args):
        if verify_ocr_var.get():
            chk_rename.configure(state="normal")
        else:
            rename_by_code_var.set(False)
            chk_rename.configure(state="disabled")

    verify_ocr_var.trace_add("write", on_ocr_toggle)

    opt_row2 = ttk.Frame(opts_frame)
    opt_row2.pack(fill=tk.X)

    chk_visual = ttk.Checkbutton(
        opt_row2,
        text="Duplicadas visuales (índice rápido)",
        variable=visual_var,
    )
    chk_visual.pack(side=tk.LEFT, padx=(0, 4))
    if not HAS_PIL:
        chk_visual.configure(state="disabled")
        chk_ocr.configure(state="disabled")
        verify_ocr_var.set(False)
        rename_by_code_var.set(False)
        ttk.Label(opt_row2, text="(Instala Pillow)", foreground="#b45309").pack(side=tk.LEFT, padx=(0, 12))
    else:
        ttk.Label(opt_row2, text="Tolerancia:").pack(side=tk.LEFT, padx=(4, 3))
        ttk.Spinbox(opt_row2, from_=0, to=10, textvariable=threshold_var, width=3).pack(side=tk.LEFT, padx=(0, 14))

    ttk.Checkbutton(
        opt_row2,
        text="Usar caché (reanudar progreso)",
        variable=use_cache_var,
    ).pack(side=tk.LEFT, padx=(0, 12))

    ttk.Checkbutton(opt_row2, text="Mover en lugar de copiar", variable=move_var).pack(side=tk.LEFT, padx=(0, 12))
    ttk.Checkbutton(opt_row2, text="Reporte CSV", variable=report_var).pack(side=tk.LEFT, padx=(0, 12))

    def clear_cache():
        if is_running:
            return
        if os.path.exists(DEFAULT_CACHE_PATH):
            if messagebox.askyesno("Limpiar Caché", "¿Eliminar el caché guardado de análisis anteriores?"):
                try:
                    os.remove(DEFAULT_CACHE_PATH)
                    for suffix in ("-wal", "-shm"):
                        p = DEFAULT_CACHE_PATH + suffix
                        if os.path.exists(p):
                            os.remove(p)
                    status_var.set("Caché eliminado.")
                except Exception as e:
                    messagebox.showerror("Error", f"No se pudo eliminar el caché:\n{e}")
        else:
            messagebox.showinfo("Caché", "No existe un archivo de caché actualmente.")

    ttk.Button(opt_row2, text="Limpiar Caché", command=clear_cache).pack(side=tk.RIGHT)

    # Tarjetas de resumen
    stats_frame = ttk.Frame(main)
    stats_frame.pack(fill=tk.X, pady=(0, 8))

    cards = [
        ("Archivos", "total_archivos", "#334155"),
        ("Fotos", "fotos_encontradas", "#1d4ed8"),
        ("Únicas", "unicas", "#15803d"),
        ("Duplicadas", "duplicadas", "#64748b"),
        ("Inconsistentes", "inconsistentes", "#d97706"),
        ("Sin Cód. Foto", "sin_codigo", "#c2410c"),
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

    # Barra de filtro, búsqueda y acciones
    action_bar = ttk.Frame(main)
    action_bar.pack(fill=tk.X, pady=(0, 6))

    ttk.Label(action_bar, text="Filtrar:").pack(side=tk.LEFT, padx=(0, 4))
    cmb_filter = ttk.Combobox(
        action_bar,
        textvariable=filter_var,
        state="readonly",
        width=20,
        values=[
            "Todas",
            "Inconsistentes",
            "Únicas (OK)",
            "Sin código en foto",
            "Duplicadas exactas",
            "Duplicadas visuales",
            "Errores",
        ],
    )
    cmb_filter.pack(side=tk.LEFT, padx=(0, 10))

    ttk.Label(action_bar, text="Buscar:").pack(side=tk.LEFT, padx=(0, 4))
    ent_search = ttk.Entry(action_bar, textvariable=search_var, width=22)
    ent_search.pack(side=tk.LEFT, padx=(0, 8))

    def open_dest_folder():
        d = dest_var.get().strip()
        if not d or not os.path.isdir(d):
            messagebox.showinfo("Carpeta destino", "La carpeta destino aún no existe.")
            return
        if sys.platform == "win32":
            os.startfile(d)
        else:
            messagebox.showinfo("Carpeta destino", f"Carpeta:\n{d}")

    btn_open_dest = ttk.Button(action_bar, text="Abrir Destino", command=open_dest_folder)
    btn_open_dest.pack(side=tk.RIGHT, padx=(6, 0))

    btn_cancel = ttk.Button(action_bar, text="Cancelar", state="disabled")
    btn_cancel.pack(side=tk.RIGHT, padx=(6, 0))

    btn_run = ttk.Button(action_bar, text="Analizar, Renombrar y Recopilar")
    btn_run.pack(side=tk.RIGHT, padx=(6, 0))

    btn_analyze = ttk.Button(action_bar, text="Solo Analizar")
    btn_analyze.pack(side=tk.RIGHT)

    # Panel dividido: Tabla izquierda (paginada) + Vista previa derecha
    paned = ttk.PanedWindow(main, orient=tk.HORIZONTAL)
    paned.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

    left_panel = ttk.Frame(paned)
    paned.add(left_panel, weight=4)

    table_frame = ttk.Frame(left_panel)
    table_frame.pack(fill=tk.BOTH, expand=True)

    cols = ("estado", "archivo", "cod_nombre", "cod_foto", "nombre_final", "detalle")
    tree = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="browse")
    tree.heading("estado", text="Estado")
    tree.heading("archivo", text="Archivo Original")
    tree.heading("cod_nombre", text="Cód. Nombre")
    tree.heading("cod_foto", text="Cód. en Foto")
    tree.heading("nombre_final", text="Nombre Final")
    tree.heading("detalle", text="Detalle / Motivo")

    tree.column("estado", width=125, anchor="center")
    tree.column("archivo", width=185)
    tree.column("cod_nombre", width=85, anchor="center")
    tree.column("cod_foto", width=85, anchor="center")
    tree.column("nombre_final", width=140)
    tree.column("detalle", width=260)

    tree.tag_configure("unica_ok", background="#dcfce7")
    tree.tag_configure("inconsistente", background="#fef3c7")
    tree.tag_configure("sin_codigo", background="#ffedd5")
    tree.tag_configure("duplicada", background="#f1f5f9", foreground="#475569")
    tree.tag_configure("error", background="#fecaca")

    scroll_y = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=tree.yview)
    scroll_x = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL, command=tree.xview)
    tree.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)

    tree.grid(row=0, column=0, sticky="nsew")
    scroll_y.grid(row=0, column=1, sticky="ns")
    scroll_x.grid(row=1, column=0, sticky="ew")
    table_frame.rowconfigure(0, weight=1)
    table_frame.columnconfigure(0, weight=1)

    # Barra de paginación (evita congelar Tkinter con 150,000+ registros)
    pager = ttk.Frame(left_panel)
    pager.pack(fill=tk.X, pady=(4, 0))

    btn_prev = ttk.Button(pager, text="« Anterior", state="disabled")
    btn_prev.pack(side=tk.LEFT)
    ttk.Label(pager, textvariable=page_info_var, anchor="center").pack(side=tk.LEFT, fill=tk.X, expand=True)
    btn_next = ttk.Button(pager, text="Siguiente »", state="disabled")
    btn_next.pack(side=tk.RIGHT)

    # Panel derecho: Vista previa
    preview_frame = ttk.LabelFrame(paned, text=" Vista Previa y Tarjeta ", padding=8)
    paned.add(preview_frame, weight=2)

    lbl_img_full = ttk.Label(
        preview_frame,
        text="Selecciona una foto de la tabla\npara inspeccionarla",
        anchor="center",
        justify="center",
    )
    lbl_img_full.pack(fill=tk.BOTH, expand=True, pady=(0, 6))

    ttk.Label(preview_frame, text="Zoom tarjeta inferior (CÓD. INT):", font=("Segoe UI", 9, "bold")).pack(anchor="w")
    lbl_img_card = ttk.Label(preview_frame, text="-", anchor="center")
    lbl_img_card.pack(fill=tk.X, pady=(2, 6))

    info_text_var = tk.StringVar(value="")
    ttk.Label(
        preview_frame,
        textvariable=info_text_var,
        justify="left",
        wraplength=320,
        font=("Segoe UI", 9),
    ).pack(fill=tk.X, anchor="w")

    def item_display_state(it: PhotoItem) -> Tuple[str, str]:
        if it.status == "duplicada_exacta":
            return "Duplicada exacta", "duplicada"
        if it.status == "duplicada_visual":
            return "Duplicada visual", "duplicada"
        if it.status == "error":
            return "Error", "error"
        if it.consistency in ("inconsistente_codigo", "inconsistente_formato"):
            return "Inconsistente", "inconsistente"
        if it.consistency == "sin_codigo":
            return "Sin código foto", "sin_codigo"
        return "Única (OK)", "unica_ok"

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

        for it in page_items:
            label, tag = item_display_state(it)
            tree.insert(
                "",
                tk.END,
                values=(
                    label,
                    os.path.basename(it.source_path),
                    it.file_code or "-",
                    it.drawn_code or "-",
                    it.planned_name or "-",
                    it.detail or it.dest_path,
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
        res: List[PhotoItem] = []

        for it in current_items:
            if sel == "Inconsistentes" and not (
                it.status == "unica" and it.consistency in ("inconsistente_codigo", "inconsistente_formato")
            ):
                continue
            if sel == "Únicas (OK)" and not (
                it.status == "unica" and it.consistency in ("", "ok")
            ):
                continue
            if sel == "Sin código en foto" and not (
                it.status == "unica" and it.consistency == "sin_codigo"
            ):
                continue
            if sel == "Duplicadas exactas" and it.status != "duplicada_exacta":
                continue
            if sel == "Duplicadas visuales" and it.status != "duplicada_visual":
                continue
            if sel == "Errores" and it.status != "error":
                continue

            if q:
                haystack = f"{os.path.basename(it.source_path)} {it.file_code} {it.drawn_code} {it.planned_name} {it.source_path}".lower()
                if q not in haystack:
                    continue
            res.append(it)

        filtered_items = res
        current_page = 0
        render_page()

    def go_prev():
        nonlocal current_page
        if current_page > 0:
            current_page -= 1
            render_page()

    def go_next():
        nonlocal current_page
        current_page += 1
        render_page()

    btn_prev.configure(command=go_prev)
    btn_next.configure(command=go_next)
    cmb_filter.bind("<<ComboboxSelected>>", apply_filter)
    ent_search.bind("<Return>", apply_filter)

    search_after_id = [None]

    def on_search_key(_event=None):
        if search_after_id[0] is not None:
            root.after_cancel(search_after_id[0])
        search_after_id[0] = root.after(300, apply_filter)

    ent_search.bind("<KeyRelease>", on_search_key)

    def show_selected_preview(_event=None):
        nonlocal preview_photo_ref, preview_card_ref
        sel = tree.selection()
        if not sel:
            return
        idx = tree.index(sel[0])
        if idx < 0 or idx >= len(page_items):
            return
        it = page_items[idx]

        info_lines = [
            f"Archivo: {os.path.basename(it.source_path)}",
            f"Cód. en nombre: {it.file_code or '-'}   |   Cód. en foto: {it.drawn_code or '-'}",
        ]
        if it.drawn_pat:
            info_lines.append(f"Cód. Patrimonial: {it.drawn_pat}")
        if it.planned_name:
            info_lines.append(f"Nombre final: {it.planned_name}")
        info_lines.append(f"Ruta: {it.source_path}")
        if it.detail:
            info_lines.append(f"Detalle: {it.detail}")
        info_text_var.set("\n".join(info_lines))

        if not (HAS_PIL and HAS_IMAGETK and Image is not None and ImageOps is not None and ImageTk is not None):
            lbl_img_full.configure(image="", text="Vista previa no disponible (instala Pillow)")
            return

        path_to_open = it.dest_path if it.dest_path and os.path.exists(it.dest_path) else it.source_path
        if not os.path.exists(path_to_open):
            lbl_img_full.configure(image="", text="Archivo no encontrado")
            lbl_img_card.configure(image="", text="-")
            return

        try:
            resample = (
                Image.Resampling.LANCZOS
                if hasattr(Image, "Resampling")
                else Image.LANCZOS
            )
            with Image.open(path_to_open) as raw:
                im = ImageOps.exif_transpose(raw).convert("RGB")
                w, h = im.size

                thumb = im.copy()
                thumb.thumbnail((320, 260), resample)
                preview_photo_ref = ImageTk.PhotoImage(thumb)
                lbl_img_full.configure(image=preview_photo_ref, text="")

                card = im.crop((0, int(h * 0.72), w, h))
                card.thumbnail((320, 120), resample)
                preview_card_ref = ImageTk.PhotoImage(card)
                lbl_img_card.configure(image=preview_card_ref, text="")
        except Exception as e:
            lbl_img_full.configure(image="", text=f"Error al cargar vista previa:\n{e}")
            lbl_img_card.configure(image="", text="-")

    tree.bind("<<TreeviewSelect>>", show_selected_preview)

    # Barra de progreso
    progress = ttk.Progressbar(main, mode="determinate")
    progress.pack(fill=tk.X, pady=(4, 2))
    ttk.Label(main, textvariable=status_var, font=("Segoe UI", 9)).pack(anchor="w")

    def set_running(active: bool):
        nonlocal is_running
        is_running = active
        state = "disabled" if active else "normal"
        btn_analyze.configure(state=state)
        btn_run.configure(state=state)
        btn_cancel.configure(state="normal" if active else "disabled")

    def update_stats(stats: Dict[str, int]):
        stat_vars["total_archivos"].set(f"{stats.get('total_archivos', 0):,}")
        stat_vars["fotos_encontradas"].set(f"{stats.get('fotos_encontradas', 0):,}")
        stat_vars["unicas"].set(f"{stats.get('unicas', 0):,}")
        dups = stats.get("duplicadas_exactas", 0) + stats.get("duplicadas_visuales", 0)
        stat_vars["duplicadas"].set(f"{dups:,}")
        stat_vars["inconsistentes"].set(f"{stats.get('inconsistentes', 0):,}")
        stat_vars["sin_codigo"].set(f"{stats.get('sin_codigo', 0):,}")
        stat_vars["errores"].set(f"{stats.get('errores', 0):,}")

    def on_cancel():
        if is_running:
            cancel_event.set()
            status_var.set("Cancelando y guardando avance en caché...")

    btn_cancel.configure(command=on_cancel)

    def start_task(collect: bool):
        src = source_var.get().strip()
        dst = dest_var.get().strip()

        if not src or not os.path.isdir(src):
            messagebox.showwarning("Carpeta inválida", "Selecciona una carpeta origen válida.")
            return

        if collect:
            if not dst:
                messagebox.showwarning("Carpeta destino", "Indica una carpeta destino para guardar las fotos.")
                return
            if Path(src).resolve() == Path(dst).resolve():
                messagebox.showwarning(
                    "Carpeta destino",
                    "La carpeta destino no puede ser exactamente la misma que la carpeta origen.",
                )
                return
            if move_var.get():
                confirm = messagebox.askyesno(
                    "Confirmar Mover",
                    "Has seleccionado MOVER archivos en lugar de copiar.\n"
                    "Las fotos únicas se moverán a la carpeta destino.\n\n¿Deseas continuar?",
                )
                if not confirm:
                    return

        try:
            thr = int(threshold_var.get())
        except Exception:
            thr = 4
        try:
            n_wrk = max(1, min(16, int(workers_var.get())))
        except Exception:
            n_wrk = DEFAULT_OCR_WORKERS

        cancel_event.clear()
        set_running(True)
        progress["value"] = 0
        progress["maximum"] = 100
        status_var.set("Iniciando análisis...")

        rec = recursive_var.get()
        vis = visual_var.get()
        use_ocr = verify_ocr_var.get()
        rename_code = rename_by_code_var.get() and use_ocr
        use_c = use_cache_var.get()
        mv = move_var.get()
        rep = report_var.get()

        def ui_progress(msg: str, current: int, total: int):
            def _apply():
                status_var.set(msg)
                if total > 0:
                    progress["maximum"] = total
                    progress["value"] = min(current, total)
            root.after(0, _apply)

        def worker():
            nonlocal current_items
            t_start = time.monotonic()
            try:
                items, stats = scan_and_deduplicate(
                    source_dir=src,
                    dest_dir=dst if dst else None,
                    recursive=rec,
                    detect_visual=vis,
                    visual_threshold=thr,
                    verify_ocr=use_ocr,
                    ocr_workers=n_wrk,
                    use_cache=use_c,
                    cancel_event=cancel_event,
                    progress_cb=ui_progress,
                )

                copied = 0
                copy_errors = 0
                report_path = None

                if collect and not cancel_event.is_set() and items:
                    copied, copy_errors, report_path = collect_unique_photos(
                        items=items,
                        dest_dir=dst,
                        move_files=mv,
                        rename_by_drawn_code=rename_code,
                        save_report=rep,
                        cancel_event=cancel_event,
                        progress_cb=ui_progress,
                    )
                    stats["errores"] += copy_errors
                    stats["unicas"] = sum(1 for it in items if it.status == "unica")

                elapsed_str = format_eta(time.monotonic() - t_start)

                def finish():
                    nonlocal current_items
                    current_items = items
                    update_stats(stats)
                    apply_filter()
                    set_running(False)

                    if cancel_event.is_set():
                        status_var.set(
                            f"Cancelado tras {elapsed_str}. El avance procesado quedó guardado en caché."
                        )
                        return

                    if not items:
                        status_var.set("No se encontraron fotos en la carpeta seleccionada.")
                        messagebox.showinfo("Sin fotos", "No se encontraron imágenes en la carpeta seleccionada.")
                        return

                    if collect:
                        accion = "movidas" if mv else "copiadas"
                        status_var.set(
                            f"Completado en {elapsed_str}: {copied:,} únicas {accion}, "
                            f"{stats['inconsistentes']:,} inconsistencias."
                        )
                        msg = (
                            f"Proceso finalizado en {elapsed_str}:\n"
                            f"- Fotos encontradas: {stats['fotos_encontradas']:,}\n"
                            f"- Fotos únicas {accion}: {copied:,}\n"
                            f"- Duplicadas exactas depuradas: {stats['duplicadas_exactas']:,}\n"
                            f"- Duplicadas visuales depuradas: {stats['duplicadas_visuales']:,}\n"
                            f"- Inconsistencias detectadas/corregidas: {stats['inconsistentes']:,}\n"
                            f"- Sin CÓD. INT detectado: {stats['sin_codigo']:,}\n"
                            f"- Reutilizadas desde caché: {stats['cache_hits']:,}\n"
                            f"- Errores: {stats['errores']:,}\n\n"
                            f"Carpeta destino:\n{dst}"
                        )
                        if report_path:
                            msg += f"\n\nReporte CSV guardado en:\n{report_path}"
                        messagebox.showinfo("Recopilación Completada", msg)
                    else:
                        status_var.set(
                            f"Análisis completado en {elapsed_str}: {stats['unicas']:,} únicas, "
                            f"{stats['duplicadas_exactas'] + stats['duplicadas_visuales']:,} duplicadas, "
                            f"{stats['inconsistentes']:,} inconsistentes."
                        )

                root.after(0, finish)
            except Exception as e:
                def on_err():
                    set_running(False)
                    status_var.set(f"Error: {e}")
                    messagebox.showerror("Error", f"Ocurrió un error durante el proceso:\n{e}")
                root.after(0, on_err)

        threading.Thread(target=worker, daemon=True).start()

    btn_analyze.configure(command=lambda: start_task(collect=False))
    btn_run.configure(command=lambda: start_task(collect=True))

    root.mainloop()


# ==============================================================================
# PUNTO DE ENTRADA (GUI O CONSOLA)
# ==============================================================================
def main():
    parser = argparse.ArgumentParser(
        description="Depura fotos duplicadas, verifica CÓD. INT en paralelo y renombra a [CODIGO_INTERNO]_FOTO_[INDICE]."
    )
    parser.add_argument("--origen", "-i", help="Carpeta origen a analizar")
    parser.add_argument("--destino", "-o", help="Carpeta destino para las fotos únicas")
    parser.add_argument("--no-recursivo", action="store_true", help="No analizar subcarpetas")
    parser.add_argument("--visual", action="store_true", help="Detectar también duplicadas visuales (índice rápido)")
    parser.add_argument("--tolerancia", type=int, default=4, help="Tolerancia visual dHash (0-10, defecto: 4)")
    parser.add_argument("--sin-ocr", action="store_true", help="No leer CÓD. INT dibujado en las fotos")
    parser.add_argument("--no-renombrar", action="store_true", help="No renombrar al formato [CODIGO_INTERNO]_FOTO_[INDICE]")
    parser.add_argument("--workers", type=int, default=DEFAULT_OCR_WORKERS, help="Número de workers OCR en paralelo")
    parser.add_argument("--sin-cache", action="store_true", help="No usar caché SQLite de reanudación")
    parser.add_argument("--mover", action="store_true", help="Mover fotos en lugar de copiarlas")
    parser.add_argument("--sin-reporte", action="store_true", help="No generar archivo reporte_depuracion_fotos.csv")

    args = parser.parse_args()

    if args.origen:
        origen = os.path.abspath(args.origen)
        destino = os.path.abspath(args.destino) if args.destino else f"{origen}_recopiladas"
        t0 = time.monotonic()

        def cli_progress(msg: str, cur: int, tot: int):
            print(f"\r{msg[:110]:<110}", end="", flush=True)

        items, stats = scan_and_deduplicate(
            source_dir=origen,
            dest_dir=destino,
            recursive=not args.no_recursivo,
            detect_visual=args.visual,
            visual_threshold=args.tolerancia,
            verify_ocr=not args.sin_ocr,
            ocr_workers=args.workers,
            use_cache=not args.sin_cache,
            progress_cb=cli_progress,
        )
        print()
        copied, copy_errors, report_path = collect_unique_photos(
            items=items,
            dest_dir=destino,
            move_files=args.mover,
            rename_by_drawn_code=(not args.sin_ocr and not args.no_renombrar),
            save_report=not args.sin_reporte,
            progress_cb=cli_progress,
        )
        elapsed = format_eta(time.monotonic() - t0)
        print("\n" + "=" * 68)
        print(f"Tiempo total:                    {elapsed}")
        print(f"Archivos revisados:              {stats['total_archivos']:,}")
        print(f"Fotos encontradas:               {stats['fotos_encontradas']:,}")
        print(f"Fotos únicas recopiladas:        {copied:,}")
        print(f"Duplicadas exactas depuradas:    {stats['duplicadas_exactas']:,}")
        print(f"Duplicadas visuales depuradas:   {stats['duplicadas_visuales']:,}")
        print(f"Inconsistencias detectadas:      {stats['inconsistentes']:,}")
        print(f"Sin CÓD. INT detectado:          {stats['sin_codigo']:,}")
        print(f"Aciertos de caché:               {stats['cache_hits']:,}")
        print(f"Errores:                         {stats['errores'] + copy_errors:,}")
        print(f"Carpeta destino:                 {destino}")
        if report_path:
            print(f"Reporte CSV:                     {report_path}")
        print("=" * 68)
    else:
        iniciar_gui()


if __name__ == "__main__":
    main()
