# services/sync_service.py
from datetime import datetime
import os
import shutil
from db.conex import get_database_path
from services.db_mirror import (
    reconciliar_tablas_locales_a_servidor,
    reconstruir_cola_desde_locales,
    sincronizar_cola_completa,
)
from utils.config_helper import get_config, set_config


class SyncService:
    def __init__(self, db_connection):
        self.db = db_connection

    def _tiene_datos_locales(self) -> bool:
        """Verifica si la BD local ya cuenta con catálogo o avances de inventario."""
        try:
            cur = self.db.cursor()
            cur.execute("SELECT COUNT(*) FROM inventory_records")
            if (cur.fetchone() or [0])[0] > 0:
                return True
            cur.execute("SELECT COUNT(*) FROM assets")
            if (cur.fetchone() or [0])[0] > 0:
                return True
        except Exception:
            pass
        return False

    def is_initial_sync_done(self) -> bool:
        """
        Verifica si la carga inicial ya se realizó previamente.
        Si la bandera no estaba marcada pero la BD local ya tiene registros en
        `inventory_records` o `assets`, la marca automáticamente para evitar
        pedir un Initial Sync innecesario que alarme al usuario.
        """
        val = get_config(self.db, "initial_sync_done", "false")
        if val.lower() == "true":
            return True
        if self._tiene_datos_locales():
            set_config(self.db, "initial_sync_done", "true")
            if not get_config(self.db, "last_sync_timestamp", None):
                self._inferir_y_guardar_last_sync()
            return True
        return False

    def _inferir_y_guardar_last_sync(self) -> str:
        """Infiere un timestamp seguro desde la BD local cuando falta `last_sync_timestamp`."""
        ts = "2000-01-01 00:00:00"
        try:
            cur = self.db.cursor()
            cur.execute("""
                SELECT MAX(COALESCE(NULLIF(TRIM(fecha_servidor), ''), NULLIF(TRIM(updated_at), ''), NULLIF(TRIM(created_at), '')))
                FROM inventory_records
            """)
            row = cur.fetchone()
            if row and row[0] and len(str(row[0]).strip()) >= 10:
                candidato = str(row[0]).strip()
                # Asegurar formato YYYY-MM-DD HH:MM:SS compatible con Laravel
                if candidato[4:5] == "-" and candidato[7:8] == "-":
                    ts = candidato[:19]
        except Exception:
            pass
        set_config(self.db, "last_sync_timestamp", ts)
        return ts

    def get_last_sync_timestamp(self) -> str:
        """Devuelve el último timestamp registrado o lo infiere si la BD ya tiene datos."""
        ts = get_config(self.db, "last_sync_timestamp", None)
        if ts:
            return ts
        if self._tiene_datos_locales():
            set_config(self.db, "initial_sync_done", "true")
            return self._inferir_y_guardar_last_sync()
        return None

    def crear_respaldo_preventivo(self, motivo: str = "pre_sync") -> str | None:
        """Crea una copia de seguridad automática del archivo SQLite antes de un Initial Sync."""
        try:
            db_path = None
            try:
                cur = self.db.cursor()
                cur.execute("PRAGMA database_list")
                row = cur.fetchone()
                if row and len(row) > 2 and row[2]:
                    db_path = row[2]
            except Exception:
                pass
            if not db_path:
                db_path = get_database_path()
            if not db_path or not os.path.exists(db_path):
                return None
            base_dir = os.path.dirname(os.path.abspath(db_path))
            backups_dir = os.path.join(base_dir, "backups")
            os.makedirs(backups_dir, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            nombre_db = os.path.splitext(os.path.basename(db_path))[0]
            ruta_backup = os.path.join(backups_dir, f"{nombre_db}_{motivo}_{ts}.db")
            shutil.copy2(db_path, ruta_backup)
            print(f"[BACKUP] Copia preventiva creada en: {ruta_backup}")
            return ruta_backup
        except Exception as e:
            print(f"⚠️ No se pudo crear copia preventiva: {e}")
            return None

    def process_download_sync(self, data: dict) -> dict:
        """
        Guarda o actualiza todos los registros recibidos de la API en SQLite
        usando las tablas nativas del servidor (1:1 con MySQL), preservando
        las columnas auxiliares locales cuando no vienen en el JSON.
        """
        try:
            cursor = self.db.cursor()

            # 0. PROTECCIÓN PREVIA A DESCARGA: Asegurar que todo avance local sin `fecha_servidor`
            #    esté registrado en `inventory_sync_outbox` y tomar una instantánea en memoria de los
            #    bienes inventariados localmente para que ningún INSERT OR REPLACE los borre.
            #    También registramos el estado previo de los bienes locales para detectar conflictos de duplicidad.
            snapshot_locales = {}
            mapa_bienes_locales_previos = {}
            conflictos_duplicidad = []
            bienes_descargados_detalle = []
            surplus_descargados_detalle = []
            personnel_descargados_detalle = []
            locations_descargadas_detalle = []
            mapa_usuarios_locales = {}
            try:
                # Pre-cargar mapa de usuarios conocidos para resolver nombre de inventariador
                cursor.execute("SELECT id, usuario, nombres, apellidos, dni FROM users")
                for u_row in cursor.fetchall():
                    u_id = int(u_row[0])
                    u_nom = f"{u_row[2] or ''} {u_row[3] or ''}".strip() or str(u_row[1] or u_row[4] or "")
                    mapa_usuarios_locales[u_id] = u_nom
                    if u_row[1]:
                        mapa_usuarios_locales[str(u_row[1]).strip().upper()] = u_nom
                    if u_row[4]:
                        mapa_usuarios_locales[str(u_row[4]).strip()] = u_nom
            except Exception:
                pass

            try:
                reconstruir_cola_desde_locales(cursor, reintentar_conflictos=False)
                cursor.execute("""
                    SELECT
                        id, codigo_interno, codigo_patrimonial, denominacion,
                        codigo_ubicacion_final, user_id, fecha_inventariado,
                        inventariado, fecha_servidor,
                        inventariador_local, equipo_local, marca, modelo, tipo,
                        color, serie, dimension, estado_conservacion, estado,
                        situacion, observacion, otros, nota
                    FROM inventory_records
                """)
                for r in cursor.fetchall():
                    rec_id = int(r[0])
                    mapa_bienes_locales_previos[rec_id] = {
                        "id": rec_id,
                        "codigo_interno": str(r[1] or ""),
                        "codigo_patrimonial": str(r[2] or ""),
                        "denominacion": str(r[3] or ""),
                        "codigo_ubicacion_final": str(r[4] or ""),
                        "user_id": int(r[5] or 0),
                        "fecha_inventariado": str(r[6] or ""),
                        "inventariado": int(r[7] or 0),
                        "fecha_servidor": str(r[8] or ""),
                        "inventariador_local": str(r[9] or ""),
                    }
                    if int(r[7] or 0) == 1 and str(r[4] or "").strip() not in ('', '0'):
                        if not str(r[8] or "").strip():
                            # Avance local pendiente
                            snapshot_locales[rec_id] = (
                                r[0], r[4], r[5], r[6], r[9], r[10],
                                r[11], r[12], r[13], r[14], r[15], r[16],
                                r[17], r[18], r[19], r[20], r[21], r[22]
                            )
            except Exception as e_snap:
                print(f"⚠️ Nota en snapshot previo a descarga: {e_snap}")

            # 1. Locations
            locations_list = data.get("locations") or []
            for loc in locations_list:
                loc_id = loc.get("id")
                cod_ubi = str(loc.get("codigo_ubicacion")).strip() if loc.get("codigo_ubicacion") is not None else None
                cod_per_loc = str(loc.get("codigo_personal")).strip() if loc.get("codigo_personal") is not None else None

                locations_descargadas_detalle.append({
                    "id": loc_id,
                    "codigo_ubicacion": cod_ubi or str(loc_id),
                    "local": str(loc.get("local") or "").strip(),
                    "area": str(loc.get("area") or "").strip(),
                    "oficina": str(loc.get("oficina") or "").strip(),
                    "codigo_personal": cod_per_loc or "",
                })

                cursor.execute("""
                    INSERT OR REPLACE INTO locations (
                        id, codigo_ubicacion, dep, prov, dist, local, area, oficina,
                        piso, direccion, codigo_personal, team_id,
                        created_at, updated_at, deleted_at
                    ) VALUES (
                        ?, ?,
                        COALESCE(?, (SELECT dep FROM locations WHERE id = ? OR CAST(codigo_ubicacion AS TEXT) = CAST(? AS TEXT) LIMIT 1), ''),
                        COALESCE(?, (SELECT prov FROM locations WHERE id = ? OR CAST(codigo_ubicacion AS TEXT) = CAST(? AS TEXT) LIMIT 1), ''),
                        COALESCE(?, (SELECT dist FROM locations WHERE id = ? OR CAST(codigo_ubicacion AS TEXT) = CAST(? AS TEXT) LIMIT 1), ''),
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                """, (
                    loc_id, cod_ubi,
                    loc.get("dep"), loc_id, cod_ubi,
                    loc.get("prov"), loc_id, cod_ubi,
                    loc.get("dist"), loc_id, cod_ubi,
                    loc.get("local"), loc.get("area"), loc.get("oficina"),
                    loc.get("piso"), loc.get("direccion"), cod_per_loc,
                    loc.get("team_id") or "", loc.get("created_at"),
                    loc.get("updated_at"), loc.get("deleted_at")
                ))

            # 2. Personnel (soporta llave 'personnel' o 'personal')
            personnel_list = data.get("personnel") if "personnel" in data else (data.get("personal") or [])
            for per in personnel_list:
                cod_per_raw = per.get("codigo_personal") if per.get("codigo_personal") is not None else (per.get("dni") or per.get("id"))
                cod_per = str(cod_per_raw).strip() if cod_per_raw is not None else ""
                if not cod_per:
                    continue
                nombres_val = str(per.get("nombres") or per.get("nombre") or "").strip()
                apellidos_val = str(per.get("apellidos") or per.get("apellido_pat") or "").strip()
                estado_val = str(per.get("estado") if per.get("estado") is not None else "1")

                personnel_descargados_detalle.append({
                    "id": per.get("id"),
                    "dni": cod_per,
                    "nombre_completo": f"{nombres_val} {apellidos_val}".strip(),
                    "cargo": str(per.get("cargo") or "").strip(),
                    "oficina": str(per.get("oficina") or "").strip(),
                })

                cursor.execute("""
                    INSERT OR REPLACE INTO personnel (
                        id, codigo_personal, nombres, apellidos, apellido_mat,
                        cargo, oficina, telefono, email, estado,
                        created_at, updated_at, deleted_at
                    ) VALUES (
                        ?, ?, ?, ?,
                        COALESCE(?, (SELECT apellido_mat FROM personnel WHERE TRIM(CAST(codigo_personal AS TEXT)) = ? LIMIT 1), ''),
                        ?, ?, ?, ?, ?, ?, ?, ?
                    )
                """, (
                    per.get("id"), cod_per, nombres_val,
                    apellidos_val,
                    per.get("apellido_mat"), cod_per,
                    per.get("cargo"), per.get("oficina"),
                    per.get("telefono"), per.get("email"), estado_val,
                    per.get("created_at"), per.get("updated_at"), per.get("deleted_at")
                ))

            # 3. Assets
            for ast in data.get("assets", []):
                cursor.execute("""
                    INSERT OR REPLACE INTO assets (
                        id, codigo_interno, codigo_patrimonial, denominacion,
                        cuenta_contable, denominacion_cuenta, nro_doc_adq, fech_adq,
                        val_adq, dep_acumulada, valor_neto, estado, situacion,
                        estado_conservacion, marca, modelo, tipo, color, serie,
                        dimension, otros, observacion, placa, nro_motor, nro_chasis,
                        matricula, anio, nota, codigo_personal, codigo_ubicacion_inicial,
                        codigo_ubicacion_final, user_id, foto_url, fecha_inventariado,
                        inventariado, fecha_servidor, created_at, updated_at, deleted_at,
                        Column8, Column9
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                """, (
                    ast.get("id"), ast.get("codigo_interno"), ast.get("codigo_patrimonial"),
                    ast.get("denominacion"), ast.get("cuenta_contable", ""), ast.get("denominacion_cuenta", ""),
                    ast.get("nro_doc_adq", ""), ast.get("fech_adq"), ast.get("val_adq", 0),
                    ast.get("dep_acumulada", 0), ast.get("valor_neto", 0), ast.get("estado", ""),
                    ast.get("situacion", ""), ast.get("estado_conservacion", ""), ast.get("marca", ""),
                    ast.get("modelo", ""), ast.get("tipo", ""), ast.get("color", ""),
                    ast.get("serie", ""), ast.get("dimension", ""), ast.get("otros", ""),
                    ast.get("observacion", ""), ast.get("placa", ""), ast.get("nro_motor", ""),
                    ast.get("nro_chasis", ""), ast.get("matricula", ""), ast.get("anio", ""),
                    ast.get("nota", ""), ast.get("codigo_personal", ""), ast.get("codigo_ubicacion_inicial", 0),
                    ast.get("codigo_ubicacion_final", 0), ast.get("user_id", 0), ast.get("foto_url", ""),
                    ast.get("fecha_inventariado"), ast.get("inventariado", 0), ast.get("fecha_servidor"),
                    ast.get("created_at"), ast.get("updated_at"), ast.get("deleted_at"),
                    ast.get("Column8"), ast.get("Column9")
                ))

            # 4. Inventory Records
            for inv in data.get("inventory_records", []):
                inv_id = inv.get("id")
                u_id_val = inv.get("user_id")
                nom_inv = (
                    str(inv.get("inventariador_local") or "").strip()
                    or mapa_usuarios_locales.get(int(u_id_val or 0), "")
                    or (str(u_id_val) if u_id_val else "")
                )
                fech_inv_val = str(inv.get("fecha_inventariado") or "").strip()

                # Registrar para el resumen de bienes descargados
                bienes_descargados_detalle.append({
                    "id": inv_id,
                    "codigo_patrimonial": str(inv.get("codigo_patrimonial") or "").strip(),
                    "codigo_interno": str(inv.get("codigo_interno") or "").strip(),
                    "denominacion": str(inv.get("denominacion") or "").strip(),
                    "codigo_ubicacion_final": str(inv.get("codigo_ubicacion_final") or "").strip(),
                    "inventariado": int(inv.get("inventariado", 0) or 0),
                    "fecha_inventariado": fech_inv_val,
                    "inventariador": nom_inv,
                })

                # Detección de conflicto / duplicidad:
                # Si el bien ya existía localmente con inventariado=1 y el servidor también lo trae inventariado=1
                # pero en ubicaciones distintas, o si teníamos un avance local pendiente y el servidor trae otra ubicación.
                if inv_id in mapa_bienes_locales_previos:
                    prev_loc = mapa_bienes_locales_previos[inv_id]
                    loc_ub_f = str(prev_loc.get("codigo_ubicacion_final") or "").strip()
                    srv_ub_f = str(inv.get("codigo_ubicacion_final") or "").strip()
                    loc_inv = int(prev_loc.get("inventariado") or 0)
                    srv_inv = int(inv.get("inventariado") or 0)

                    if loc_inv == 1 and srv_inv == 1 and loc_ub_f and srv_ub_f and loc_ub_f != srv_ub_f:
                        conflictos_duplicidad.append({
                            "id": inv_id,
                            "codigo_patrimonial": str(inv.get("codigo_patrimonial") or prev_loc.get("codigo_patrimonial") or "").strip(),
                            "codigo_interno": str(inv.get("codigo_interno") or prev_loc.get("codigo_interno") or "").strip(),
                            "denominacion": str(inv.get("denominacion") or prev_loc.get("denominacion") or "").strip(),
                            "ubicacion_local": loc_ub_f,
                            "ubicacion_servidor": srv_ub_f,
                            "tipo_conflicto": "Doble asignación (ubicación local vs servidor)",
                        })

                cursor.execute("""
                    INSERT OR REPLACE INTO inventory_records (
                        id, asset_id, codigo_interno, codigo_patrimonial, denominacion,
                        cuenta_contable, denominacion_cuenta, nro_doc_adq, fech_adq,
                        val_adq, dep_acumulada, valor_neto, estado, situacion,
                        estado_conservacion, marca, modelo, tipo, color, serie,
                        dimension, otros, observacion, placa, nro_motor, nro_chasis,
                        matricula, anio, nota, codigo_personal, codigo_ubicacion_inicial,
                        codigo_ubicacion_final, user_id, foto_url, fecha_inventariado,
                        inventariador_local, equipo_local,
                        inventariado, fecha_servidor, created_at, updated_at, deleted_at
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        COALESCE((SELECT inventariador_local FROM inventory_records WHERE id = ?), ''),
                        COALESCE((SELECT equipo_local FROM inventory_records WHERE id = ?), ''),
                        ?, ?, ?, ?, ?
                    )
                """, (
                    inv_id, inv.get("asset_id"), inv.get("codigo_interno"),
                    inv.get("codigo_patrimonial"), inv.get("denominacion"), inv.get("cuenta_contable", ""),
                    inv.get("denominacion_cuenta", ""), inv.get("nro_doc_adq", ""), inv.get("fech_adq"),
                    inv.get("val_adq", 0), inv.get("dep_acumulada", 0), inv.get("valor_neto", 0),
                    inv.get("estado", ""), inv.get("situacion", ""), inv.get("estado_conservacion", ""),
                    inv.get("marca", ""), inv.get("modelo", ""), inv.get("tipo", ""),
                    inv.get("color", ""), inv.get("serie", ""), inv.get("dimension", ""),
                    inv.get("otros", ""), inv.get("observacion", ""), inv.get("placa", ""),
                    inv.get("nro_motor", ""), inv.get("nro_chasis", ""), inv.get("matricula", ""),
                    inv.get("anio", ""), inv.get("nota", ""), inv.get("codigo_personal", ""),
                    inv.get("codigo_ubicacion_inicial", 0), inv.get("codigo_ubicacion_final", 0),
                    inv.get("user_id", 0), inv.get("foto_url", ""), inv.get("fecha_inventariado"),
                    inv_id, inv_id,
                    inv.get("inventariado", 0), inv.get("fecha_servidor"), inv.get("created_at"),
                    inv.get("updated_at"), inv.get("deleted_at")
                ))

            # 4.1 Reconciliar: Asegurar que todo activo de `assets` exista en `inventory_records`
            cursor.execute("""
                INSERT INTO inventory_records (
                    id, asset_id, codigo_interno, codigo_patrimonial, denominacion,
                    cuenta_contable, denominacion_cuenta, nro_doc_adq, fech_adq,
                    val_adq, dep_acumulada, valor_neto, estado, situacion,
                    estado_conservacion, marca, modelo, tipo, color, serie,
                    dimension, otros, observacion, placa, nro_motor, nro_chasis,
                    matricula, anio, nota, codigo_personal, codigo_ubicacion_inicial,
                    codigo_ubicacion_final, user_id, foto_url, fecha_inventariado,
                    inventariado, fecha_servidor, created_at, updated_at, deleted_at
                )
                SELECT
                    a.id, a.id, a.codigo_interno, a.codigo_patrimonial, a.denominacion,
                    a.cuenta_contable, a.denominacion_cuenta, a.nro_doc_adq, a.fech_adq,
                    a.val_adq, a.dep_acumulada, a.valor_neto, a.estado, a.situacion,
                    a.estado_conservacion, a.marca, a.modelo, a.tipo, a.color, a.serie,
                    a.dimension, a.otros, a.observacion, a.placa, a.nro_motor, a.nro_chasis,
                    a.matricula, a.anio, a.nota, a.codigo_personal, a.codigo_ubicacion_inicial,
                    COALESCE(a.codigo_ubicacion_final, 0), COALESCE(a.user_id, 0), a.foto_url, a.fecha_inventariado,
                    COALESCE(a.inventariado, 0), a.fecha_servidor, a.created_at, a.updated_at, a.deleted_at
                FROM assets a
                WHERE NOT EXISTS (
                    SELECT 1 FROM inventory_records ir WHERE ir.id = a.id OR ir.asset_id = a.id
                );
            """)

            # 5. Surplus
            for sur in data.get("surplus", []):
                sur_id = sur.get("id")

                surplus_descargados_detalle.append({
                    "id": sur_id,
                    "codigo_patrimonial": str(sur.get("codigo_patrimonial") or "").strip(),
                    "codigo_interno": str(sur.get("codigo_interno") or "").strip(),
                    "denominacion": str(sur.get("denominacion") or "").strip(),
                    "codigo_ubicacion": str(sur.get("codigo_ubicacion") or "").strip(),
                    "estado_conservacion": str(sur.get("estado_conservacion") or "").strip(),
                })

                cursor.execute("""
                    INSERT OR REPLACE INTO surplus (
                        id, codigo_interno, codigo_patrimonial, codigo_ubicacion,
                        codigo_personal, local_override, area_override, oficina_override,
                        denominacion, marca, modelo, tipo, color,
                        serie, dimension, otros, situacion, estado_conservacion,
                        observacion, created_at, updated_at, deleted_at
                    ) VALUES (
                        ?, ?, ?, ?, ?,
                        COALESCE(?, (SELECT local_override FROM surplus WHERE id = ?), ''),
                        COALESCE(?, (SELECT area_override FROM surplus WHERE id = ?), ''),
                        COALESCE(?, (SELECT oficina_override FROM surplus WHERE id = ?), ''),
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                """, (
                    sur_id, sur.get("codigo_interno", ""), sur.get("codigo_patrimonial", ""),
                    sur.get("codigo_ubicacion", 0), sur.get("codigo_personal", 0),
                    sur.get("local"), sur_id,
                    sur.get("area"), sur_id,
                    sur.get("oficina"), sur_id,
                    sur.get("denominacion"), sur.get("marca", ""), sur.get("modelo", ""),
                    sur.get("tipo", ""), sur.get("color", ""), sur.get("serie", ""),
                    sur.get("dimension", ""), sur.get("otros", ""), sur.get("situacion", ""),
                    sur.get("estado_conservacion", ""), sur.get("observacion", ""),
                    sur.get("created_at"), sur.get("updated_at"), sur.get("deleted_at")
                ))

            # 6. Asset Photos (si viene del servidor)
            for photo in data.get("asset_photos", []):
                cursor.execute("""
                    INSERT OR REPLACE INTO asset_photos (
                        id, asset_id, codigo_interno, ruta_foto, fecha,
                        sincronizado, created_at, updated_at, deleted_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    photo.get("id"), photo.get("asset_id"), photo.get("codigo_interno"),
                    photo.get("ruta_foto"), photo.get("fecha"), photo.get("sincronizado", 0),
                    photo.get("created_at"), photo.get("updated_at"), photo.get("deleted_at")
                ))

            # 7. Teams (si viene del servidor)
            for tm in data.get("teams", []):
                cursor.execute("""
                    INSERT OR REPLACE INTO teams (
                        id, nombre, capturador_id, auxiliar_id, estado, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    tm.get("id"), tm.get("nombre"), tm.get("capturador_id"),
                    tm.get("auxiliar_id"), tm.get("estado", "ACTIVO"),
                    tm.get("created_at"), tm.get("updated_at")
                ))

            # 8. Users (si viene del servidor: el campo `usuario` es el DNI del inventariador;
            #    se preserva la contraseña verificada localmente para permitir login offline)
            for usr in data.get("users", []):
                usr_id = usr.get("id")
                usr_key = str(usr.get("usuario") or "").strip()
                dni_srv = str(usr.get("dni") or usr_key or "").strip()
                pwd_srv = str(usr.get("password") or usr.get("password_hash") or "").strip()
                cursor.execute("""
                    INSERT OR REPLACE INTO users (
                        id, nombres, apellidos, apellido_mat, dni,
                        correo, usuario, password_hash,
                        rol, estado, created_at, updated_at, token
                    ) VALUES (
                        ?, ?, ?,
                        COALESCE((SELECT apellido_mat FROM users WHERE id = ? OR UPPER(TRIM(usuario)) = UPPER(TRIM(?)) LIMIT 1), ''),
                        ?,
                        ?, ?,
                        COALESCE(
                            NULLIF((SELECT password_hash FROM users WHERE (id = ? OR UPPER(TRIM(usuario)) = UPPER(TRIM(?))) AND COALESCE(TRIM(password_hash), '') <> '' AND password_hash NOT LIKE '$2y$%' LIMIT 1), ''),
                            NULLIF(?, ''),
                            (SELECT password_hash FROM users WHERE id = ? OR UPPER(TRIM(usuario)) = UPPER(TRIM(?)) LIMIT 1),
                            ''
                        ),
                        ?, ?, ?, ?, ?
                    )
                """, (
                    usr_id,
                    usr.get("nombres") or "",
                    usr.get("apellidos") or "",
                    usr_id, usr_key,
                    dni_srv,
                    usr.get("correo"),
                    usr_key,
                    usr_id, usr_key,
                    pwd_srv,
                    usr_id, usr_key,
                    usr.get("rol") or "inventariador",
                    1 if usr.get("estado") is None else usr.get("estado"),
                    usr.get("created_at"),
                    usr.get("updated_at"),
                    usr.get("token") or ""
                ))

            # 9. Inventory Assignments (si viene del servidor)
            for asg in data.get("inventory_assignments", []):
                cursor.execute("""
                    INSERT OR REPLACE INTO inventory_assignments (
                        id, team_id, location_id, fecha_programada, estado, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    asg.get("id"), asg.get("team_id"), asg.get("location_id"),
                    asg.get("fecha_programada"), asg.get("estado", "PENDIENTE"),
                    asg.get("created_at"), asg.get("updated_at")
                ))

            # 10. Vincular codigo_personal en locations desde inventory_records si llegó vacío en locations
            cursor.execute("""
                UPDATE locations
                SET codigo_personal = (
                    SELECT TRIM(CAST(ir.codigo_personal AS TEXT))
                    FROM inventory_records ir
                    WHERE TRIM(CAST(ir.codigo_ubicacion_inicial AS TEXT)) = TRIM(CAST(locations.codigo_ubicacion AS TEXT))
                      AND COALESCE(TRIM(CAST(ir.codigo_personal AS TEXT)), '') NOT IN ('', '0')
                    LIMIT 1
                )
                WHERE COALESCE(TRIM(CAST(codigo_personal AS TEXT)), '') IN ('', '0')
                  AND EXISTS (
                      SELECT 1 FROM inventory_records ir
                      WHERE TRIM(CAST(ir.codigo_ubicacion_inicial AS TEXT)) = TRIM(CAST(locations.codigo_ubicacion AS TEXT))
                        AND COALESCE(TRIM(CAST(ir.codigo_personal AS TEXT)), '') NOT IN ('', '0')
                  );
            """)

            # 11. PROTECCIÓN OFFLINE-FIRST: Reaplicar sobre `inventory_records` y `assets` cualquier
            #     registro que esté en `snapshot_locales`, `inventory_sync_outbox` ('pending' o 'conflict')
            #     y `sync_mutations_outbox` para que un Initial Sync o Sync Changes jamás sobrescriba
            #     avances locales realizados sin internet.
            try:
                import json
                for rec_id, snap in snapshot_locales.items():
                    (
                        _id, ubic_f, uid, fech_inv, inv_loc, eq_loc,
                        marca_l, modelo_l, tipo_l, color_l, serie_l, dim_l,
                        est_cons_l, est_l, sit_l, obs_l, otros_l, nota_l,
                    ) = snap
                    cursor.execute("""
                        UPDATE inventory_records
                        SET codigo_ubicacion_final = ?,
                            inventariado = 1,
                            user_id = COALESCE(NULLIF(?, 0), user_id, 1),
                            fecha_inventariado = COALESCE(NULLIF(TRIM(?), ''), fecha_inventariado),
                            inventariador_local = COALESCE(NULLIF(TRIM(?), ''), inventariador_local, ''),
                            equipo_local = COALESCE(NULLIF(TRIM(?), ''), equipo_local, ''),
                            marca = COALESCE(NULLIF(?, ''), marca),
                            modelo = COALESCE(NULLIF(?, ''), modelo),
                            tipo = COALESCE(NULLIF(?, ''), tipo),
                            color = COALESCE(NULLIF(?, ''), color),
                            serie = COALESCE(NULLIF(?, ''), serie),
                            dimension = COALESCE(NULLIF(?, ''), dimension),
                            estado_conservacion = COALESCE(NULLIF(?, ''), estado_conservacion),
                            estado = COALESCE(NULLIF(?, ''), estado),
                            situacion = COALESCE(NULLIF(?, ''), situacion),
                            observacion = COALESCE(NULLIF(?, ''), observacion),
                            otros = COALESCE(NULLIF(?, ''), otros),
                            nota = COALESCE(NULLIF(?, ''), nota)
                        WHERE id = ?
                    """, (
                        str(ubic_f), int(uid or 1), str(fech_inv or ""),
                        str(inv_loc or ""), str(eq_loc or ""),
                        marca_l, modelo_l, tipo_l, color_l, serie_l, dim_l,
                        est_cons_l, est_l, sit_l, obs_l, otros_l, nota_l,
                        int(rec_id),
                    ))
                    cursor.execute("""
                        UPDATE assets
                        SET codigo_ubicacion_final = ?,
                            inventariado = 1,
                            user_id = COALESCE(NULLIF(?, 0), user_id, 1),
                            fecha_inventariado = COALESCE(NULLIF(TRIM(?), ''), fecha_inventariado)
                        WHERE id = ?
                    """, (str(ubic_f), int(uid or 1), str(fech_inv or ""), int(rec_id)))

                cursor.execute("""
                    SELECT record_id, codigo_ubicacion_final, user_id, created_at
                    FROM inventory_sync_outbox
                    WHERE status IN ('pending', 'conflict')
                """)
                for rec_id, ubic_final, uid, created_at in cursor.fetchall():
                    cursor.execute("""
                        UPDATE inventory_records
                        SET codigo_ubicacion_final = ?,
                            inventariado = 1,
                            user_id = ?,
                            fecha_inventariado = COALESCE(NULLIF(TRIM(?), ''), fecha_inventariado)
                        WHERE id = ?
                    """, (str(ubic_final), int(uid or 1), str(created_at or ""), int(rec_id)))
                    cursor.execute("""
                        UPDATE assets
                        SET codigo_ubicacion_final = ?,
                            inventariado = 1,
                            user_id = ?,
                            fecha_inventariado = COALESCE(NULLIF(TRIM(?), ''), fecha_inventariado)
                        WHERE id = ?
                    """, (str(ubic_final), int(uid or 1), str(created_at or ""), int(rec_id)))

                cursor.execute("""
                    SELECT entity_key, payload
                    FROM sync_mutations_outbox
                    WHERE entity_type = 'technical_details' AND status IN ('pending', 'conflict')
                """)
                for ekey, payload_raw in cursor.fetchall():
                    try:
                        p = json.loads(payload_raw)
                        rec_id = p.get("id") or p.get("asset_id") or ekey
                        est_cons = p.get("estado_conservacion") or p.get("estado") or ""
                        cursor.execute("""
                            UPDATE inventory_records
                            SET denominacion = COALESCE(NULLIF(?, ''), denominacion),
                                marca = COALESCE(?, marca),
                                modelo = COALESCE(?, modelo),
                                tipo = COALESCE(?, tipo),
                                color = COALESCE(?, color),
                                serie = COALESCE(?, serie),
                                dimension = COALESCE(?, dimension),
                                estado_conservacion = COALESCE(NULLIF(?, ''), estado_conservacion),
                                estado = COALESCE(NULLIF(?, ''), estado),
                                situacion = COALESCE(NULLIF(?, ''), situacion),
                                observacion = COALESCE(?, observacion),
                                otros = COALESCE(?, otros),
                                nota = COALESCE(?, nota),
                                placa = COALESCE(?, placa),
                                nro_motor = COALESCE(?, nro_motor),
                                nro_chasis = COALESCE(?, nro_chasis),
                                anio = COALESCE(?, anio)
                            WHERE id = ?
                        """, (
                            p.get("denominacion"), p.get("marca"), p.get("modelo"), p.get("tipo"),
                            p.get("color"), p.get("serie"), p.get("dimension"), est_cons, est_cons,
                            p.get("situacion"), p.get("observacion"), p.get("otros"), p.get("nota"),
                            p.get("placa"), p.get("nro_motor"), p.get("nro_chasis"), p.get("anio"),
                            int(rec_id),
                        ))
                    except Exception:
                        pass
            except Exception as e_reapply:
                print(f"⚠️ Nota al reaplicar cola local sobre tablas descargadas: {e_reapply}")

            # Calcular indicadores de descarga por tabla (recibidos en payload vs total en BD local)
            counts = {
                "assets": len(data.get("assets") or []),
                "inventory_records": len(data.get("inventory_records") or []),
                "locations": len(locations_list),
                "personnel": len(personnel_list),
                "surplus": len(data.get("surplus") or []),
                "asset_photos": len(data.get("asset_photos") or []),
                "teams": len(data.get("teams") or []),
                "users": len(data.get("users") or []),
                "inventory_assignments": len(data.get("inventory_assignments") or []),
            }

            db_totals = {}
            for tbl in (
                "assets",
                "inventory_records",
                "locations",
                "personnel",
                "personal",
                "surplus",
                "asset_photos",
                "teams",
                "users",
                "inventory_assignments",
            ):
                try:
                    db_totals[tbl] = cursor.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                except Exception:
                    db_totals[tbl] = 0

            self.db.commit()
            return {
                "status": "success",
                "counts": counts,
                "db_totals": db_totals,
                "bienes_descargados": bienes_descargados_detalle,
                "surplus_descargados": surplus_descargados_detalle,
                "personnel_descargados": personnel_descargados_detalle,
                "locations_descargadas": locations_descargadas_detalle,
                "conflictos_duplicidad": conflictos_duplicidad,
            }

        except Exception as e:
            self.db.rollback()
            return {"status": "error", "message": f"Error al procesar inserción en SQLite: {str(e)}"}

    def _build_table_indicators(self, counts: dict, db_totals: dict) -> list[str]:
        """Genera líneas legibles con los indicadores de registros descargados y almacenados por tabla."""
        etiquetas = [
            ("assets", "📦 Bienes maestro (assets)"),
            ("inventory_records", "📋 Bienes inventario (inventory_records)"),
            ("locations", "🏢 Ubicaciones / Fichas (locations)"),
            ("personnel", "👤 Personal / Responsables (personnel)"),
            ("personal", "🔗 Vista unificada Personal (personal)"),
            ("surplus", "➕ Bienes sobrantes (surplus)"),
            ("asset_photos", "📷 Fotografías (asset_photos)"),
            ("teams", "👥 Equipos / Brigadas (teams)"),
            ("users", "🔐 Usuarios (users)"),
            ("inventory_assignments", "📅 Asignaciones (inventory_assignments)"),
        ]
        lineas = []
        for key, label in etiquetas:
            total_bd = db_totals.get(key, 0)
            if key == "personal":
                lineas.append(f"{label}: {total_bd} activos en vista")
            else:
                desc = counts.get(key, 0)
                lineas.append(f"{label}: {desc} descargados (Total en BD: {total_bd})")
        return lineas

    def execute_initial_sync(self, api_client, limit: int = 20000, progress_callback=None) -> dict:
        """
        Descarga completa de la base de datos inicial en las tablas del servidor.
        Antes de descargar:
        1. Crea un respaldo preventivo del archivo SQLite en `backups/` si ya existen datos locales.
        2. Sube toda la cola local pendiente al servidor.
        3. Preserva en SQLite cualquier avance local que aún no haya podido subirse.
        """
        try:
            if self._tiene_datos_locales():
                self.crear_respaldo_preventivo(motivo="pre_initial_sync")

            reconciliar_tablas_locales_a_servidor(self.db)
            envio = sincronizar_cola_completa(
                api_client,
                limite=10000,
                reintentar_conflictos=True,
                progress_callback=progress_callback,
                db_connection=self.db,
            )

            if callable(progress_callback):
                progress_callback("📥 Descargando catálogo desde el servidor...")

            response = api_client.initial_sync(limit=limit)
            data = response.get("data", response)

            res_db = self.process_download_sync(data)
            if res_db.get("status") == "error":
                return res_db

            # Sembrar ficha técnica vehicular para activos con placa/motor/chasis
            self.populate_vehiculos_from_server()

            counts = res_db.get("counts", {})
            db_totals = res_db.get("db_totals", {})
            indicators = self._build_table_indicators(counts, db_totals)
            summary_table = "\n".join(f"  • {linea}" for linea in indicators)

            print("\n================ INDICADORES INITIAL SYNC POR TABLA ================")
            for linea in indicators:
                print(f"  {linea}")
            print("====================================================================\n")

            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            set_config(self.db, "initial_sync_done", "true")
            set_config(self.db, "last_sync_timestamp", now_str)

            subidos_prev = envio.get("synced", 0)
            extra_sub = f" ({subidos_prev} avances locales subidos previamente)" if subidos_prev else ""

            return {
                "status": "success",
                "message": f"Initial Sync completado con éxito el {now_str}{extra_sub}.",
                "timestamp": now_str,
                "counts": counts,
                "db_totals": db_totals,
                "indicators": indicators,
                "summary_table": summary_table,
            }

        except Exception as e:
            self.db.rollback()
            return {"status": "error", "message": f"Error en Initial Sync: {str(e)}"}

    def execute_sync_changes(self, api_client, limit: int = 20000, progress_callback=None) -> dict:
        """
        Sincronización diferencial segura para trabajo offline de uno o varios días:
        1. Reconstruye y reactiva cualquier inventario/edición pendiente en la BD local.
        2. Sube toda la cola pendiente por lotes con guardado incremental (sin límite de 100).
        3. Si no había `last_sync_timestamp` pero sí datos locales, lo infiere automáticamente
           sin obligar a ejecutar Initial Sync.
        4. Descarga novedades del servidor preservando 100% los registros locales pendientes.
        """
        try:
            reconciliar_tablas_locales_a_servidor(self.db)

            # 1. Subir toda la cola local acumulada (incluso de varios días sin internet)
            total_subidos = 0
            ultimo_envio = {}
            for _ciclo in range(10):
                envio = sincronizar_cola_completa(
                    api_client,
                    limite=5000,
                    reintentar_conflictos=(_ciclo == 0),
                    progress_callback=progress_callback,
                    db_connection=self.db,
                )
                ultimo_envio = envio
                subidos_lote = int(envio.get("synced", 0))
                total_subidos += subidos_lote
                if envio.get("network_failed") or envio.get("pending", 0) == 0 or subidos_lote == 0:
                    break

            if ultimo_envio.get("network_failed"):
                pend = ultimo_envio.get("pending", 0)
                err_det = ultimo_envio.get("last_error") or "Error de red con el servidor."
                return {
                    "status": "deferred",
                    "message": (
                        f"Se subieron {total_subidos} cambios (guardados en el servidor), pero la conexión "
                        f"se interrumpió con {pend} pendientes.\nDetalle: {err_det}\n"
                        f"Puede volver a pulsar 'Sync Changes' o 'Subir Cola' para continuar desde donde quedó."
                    ),
                }

            # 2. Resolver timestamp de última sincronización (sin exigir Initial Sync si ya hay BD local)
            last_sync = self.get_last_sync_timestamp()
            if not last_sync:
                last_sync = self._inferir_y_guardar_last_sync()
                set_config(self.db, "initial_sync_done", "true")

            if callable(progress_callback):
                progress_callback("📥 Consultando novedades del servidor...")

            response = api_client.sync_changes(last_sync=last_sync, limit=limit)
            payload = response.get("data", {})
            changes = payload.get("changes", {})
            server_time = payload.get("server_time")

            res_db = self.process_download_sync(changes)
            if res_db.get("status") == "error":
                return res_db

            self.populate_vehiculos_from_server()

            if server_time:
                set_config(self.db, "last_sync_timestamp", server_time)
                set_config(self.db, "initial_sync_done", "true")

            total_novedades = sum(len(v) for v in changes.values() if isinstance(v, list))
            conflictos = int(ultimo_envio.get("conflicts", 0))
            pendientes_rest = int(ultimo_envio.get("pending", 0))

            nota_extra = ""
            if conflictos > 0 or pendientes_rest > 0:
                det_err = ultimo_envio.get("last_error", "")
                nota_extra = (
                    f" ({pendientes_rest} pendientes / {conflictos} con observación del servidor"
                    f"{': ' + det_err if det_err else ''}; protegidos localmente)"
                )

            bienes_descargados = res_db.get("bienes_descargados", [])
            surplus_descargados = res_db.get("surplus_descargados", [])
            personnel_descargados = res_db.get("personnel_descargados", [])
            locations_descargadas = res_db.get("locations_descargadas", [])
            conflictos_duplicidad = res_db.get("conflictos_duplicidad", [])

            return {
                "status": "success",
                "message": (
                    f"Sincronización finalizada ({total_subidos} cambios locales subidos, "
                    f"{total_novedades} novedades descargadas){nota_extra}."
                ),
                "server_time": server_time,
                "synced": total_subidos,
                "downloaded": total_novedades,
                "bienes_descargados": bienes_descargados,
                "surplus_descargados": surplus_descargados,
                "personnel_descargados": personnel_descargados,
                "locations_descargadas": locations_descargadas,
                "conflictos_duplicidad": conflictos_duplicidad,
                "counts": res_db.get("counts", {}),
                "db_totals": res_db.get("db_totals", {}),
            }

        except Exception as e:
            self.db.rollback()
            return {"status": "error", "message": f"Error en Sync Changes: {str(e)}"}

    def populate_bienes_from_server(self):
        """
        En el esquema unificado (Fase 2/3), `bienes` es una VISTA SQL viva sobre
        `inventory_records`, `locations` y `users`, por lo que siempre está 100%
        sincronizada en tiempo real sin duplicar filas.
        """
        print("[OK] Vista unificada 'bienes' activa sobre 'inventory_records' (sin duplicación).")

    def populate_personal_from_server(self):
        """
        En el esquema unificado (Fase 2/3), `personal` es una VISTA SQL viva sobre
        `locations` y `personnel`, reflejando los datos en tiempo real.
        """
        print("[OK] Vista unificada 'personal' activa sobre 'locations' + 'personnel' (sin duplicación).")

    def populate_sobrantes_from_server(self):
        """
        En el esquema unificado (Fase 2/3), `sobrantes` es una VISTA SQL viva sobre
        `surplus` y `locations`, reflejando los datos en tiempo real.
        """
        print("[OK] Vista unificada 'sobrantes' activa sobre 'surplus' + 'locations' (sin duplicación).")

    def populate_usuarios_from_server(self):
        """
        En el esquema unificado (Fase 2/3), `usuarios` es una VISTA SQL viva sobre `users`.
        """
        print("[OK] Vista unificada 'usuarios' activa sobre 'users' (sin duplicación).")

    def populate_vehiculos_from_server(self):
        """
        Registra automáticamente en la tabla local 'vehiculos' los bienes de 'inventory_records'
        que tengan datos vehiculares (placa, motor o chasis), sin sobrescribir las inspecciones
        mecánicas de sistemas ya registradas localmente.
        """
        try:
            sql = """
                INSERT OR IGNORE INTO vehiculos (
                    CodInt, Entidad, CodPat, DenBien, NroPlaca, Carroceria,
                    Marca, Modelo, Categoria, NroChasis, NroEjes, NroMotor,
                    NroSerie, AFab, Color
                )
                SELECT
                    CAST(ir.codigo_interno AS INTEGER),
                    COALESCE((SELECT entidad FROM datos LIMIT 1), ''),
                    ir.codigo_patrimonial,
                    ir.denominacion,
                    ir.placa,
                    ir.tipo,
                    ir.marca,
                    ir.modelo,
                    '',
                    ir.nro_chasis,
                    '',
                    ir.nro_motor,
                    ir.serie,
                    CAST(ir.anio AS TEXT),
                    ir.color
                FROM inventory_records ir
                WHERE COALESCE(TRIM(ir.placa), '') <> ''
                   OR COALESCE(TRIM(ir.nro_motor), '') <> ''
                   OR COALESCE(TRIM(ir.nro_chasis), '') <> '';
            """
            cursor = self.db.cursor()
            cursor.execute(sql)
            self.db.commit()
            print("[OK] Tabla local 'vehiculos' sincronizada desde 'inventory_records'.")
        except Exception as e:
            self.db.rollback()
            print(f"[ERROR] al poblar tabla vehiculos: {e}")
