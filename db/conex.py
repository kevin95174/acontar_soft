import sqlite3
import sys
import os
from sqlite3 import Error

_DB_INITIALIZED = False
_DB_INITIALIZED_PATH = None
_CURRENT_DB_PATH = None


def set_database_path(db_path: str):
    """Establece explícitamente la ruta de la base de datos SQLite activa."""
    global _CURRENT_DB_PATH, _DB_INITIALIZED, _DB_INITIALIZED_PATH
    if db_path:
        norm = os.path.normpath(db_path)
        if norm != _CURRENT_DB_PATH:
            _CURRENT_DB_PATH = norm
            _DB_INITIALIZED = False
            _DB_INITIALIZED_PATH = None


def get_database_path():
    """Retorna la ruta absoluta al archivo SQLite tanto en desarrollo como en ejecutable PyInstaller."""
    global _CURRENT_DB_PATH
    if _CURRENT_DB_PATH and os.path.isabs(_CURRENT_DB_PATH):
        return _CURRENT_DB_PATH

    try:
        from utils.project_manager import ProjectManager
        return ProjectManager.get_active_db_path()
    except Exception:
        pass

    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    return os.path.join(base_dir, "db", "orap2022.db")


def iniciar_conexion_sqlite():
    global _DB_INITIALIZED, _DB_INITIALIZED_PATH
    try:
        db_path = get_database_path()
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        conn = sqlite3.connect(db_path, timeout=15.0)
        try:
            # Pragmas por conexión que NO adquieren bloqueos exclusivos
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=15000;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute("PRAGMA cache_size=-16000;")
        except Exception:
            pass
        if (not _DB_INITIALIZED) or (_DB_INITIALIZED_PATH != db_path):
            _DB_INITIALIZED = True
            _DB_INITIALIZED_PATH = db_path
            try:
                # journal_mode=WAL es persistente en el archivo .db: basta configurarlo 1 sola vez
                conn.execute("PRAGMA journal_mode=WAL;")
            except Exception:
                pass
            try:
                from db.init_db import init_db
                init_db(conn)
            except Exception as init_err:
                print("Advertencia al inicializar esquema unificado:", init_err)
        return conn
    except Error as e:
        print("Error al conectar a Sqlite:", e)
        return None
