# utils/sync_cli.py
"""
Script utilitario para subir cambios desde una base de datos SQLite específica hacia la API.
Uso:
    python utils/sync_cli.py [ruta_a_la_bd.db] [api_url_opcional]
"""

import sys
import os
import sqlite3

# Asegurar path del proyecto
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.sync_service import SyncService
from services.db_mirror import reconciliar_tablas_locales_a_servidor
from utils.api_client import ApiManagerAcontarSacClient
from utils.project_manager import ProjectManager


def subir_cambios_db(db_path: str, api_url: str = None, timeout: int = 120):
    if not os.path.exists(db_path):
        print(f"❌ Error: El archivo de base de datos no existe: {db_path}")
        return {"status": "error", "message": f"Archivo no encontrado: {db_path}"}

    url_destino = api_url or ProjectManager.get_active_api_url()
    print(f"==================================================")
    print(f"🚀 Iniciando sincronización de cambios")
    print(f"📁 Base de datos SQLite: {os.path.abspath(db_path)}")
    print(f"🌐 Servidor destino:    {url_destino}")
    print(f"==================================================")

    # 1. Conectar a la BD indicada
    conn = sqlite3.connect(db_path, timeout=30.0)
    try:
        # Reconciliar vistas/tablas locales a esquema servidor
        reconciliar_tablas_locales_a_servidor(conn)

        # 2. Instanciar cliente API
        client = ApiManagerAcontarSacClient(base_url=url_destino, timeout=timeout)

        # 3. Probar conexión rápida antes de subir
        print("📡 Probando conexión con el servidor...")
        ping_res = client.ping()
        print(f"✓ Servidor respondió: {ping_res.get('status_code', 'OK')}")

        # 4. Ejecutar sincronización
        sync = SyncService(conn)
        resultado = sync.execute_sync_changes(
            api_client=client,
            limit=20000,
            progress_callback=lambda msg: print(f"  ➔ {msg}")
        )

        print("\n================ RESULTADO ================")
        print(f"Estado: {resultado.get('status')}")
        print(f"Mensaje: {resultado.get('message')}")
        if "synced" in resultado:
            print(f"Subidos: {resultado.get('synced')} registros")
        if "downloaded" in resultado:
            print(f"Novedades descargadas: {resultado.get('downloaded')} registros")
        print("===========================================")
        return resultado

    except Exception as e:
        print(f"\n❌ Error durante la sincronización: {e}")
        return {"status": "error", "message": str(e)}
    finally:
        conn.close()


if __name__ == "__main__":
    target_db = sys.argv[1] if len(sys.argv) > 1 else ProjectManager.get_active_db_path()
    target_api = sys.argv[2] if len(sys.argv) > 2 else None
    subir_cambios_db(target_db, target_api)
