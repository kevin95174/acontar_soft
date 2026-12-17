import sqlite3
import os
import configparser
from datetime import datetime
from sqlite3 import Error
from db.conex import iniciar_conexion_sqlite
from services.db_mirror import (
    mirror_inventario,
    mirror_detalles,
    mirror_sobrante,
    mirror_delete_sobrante,
    mirror_personal,
    mirror_delete_personal,
    mirror_usuario,
    mirror_vehiculo,
    sincronizar_cola_completa,
    disparar_sincronizacion_background,
)

def exportar_data(tabla):
    conn_sqlite = iniciar_conexion_sqlite()
    slq = f""" SELECT * FROM {tabla} """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(slq)
        column_names = [description[0] for description in cur.description]
        books = cur.fetchall()
        lista = [column_names, books]
        return lista
    except Error as e:
        print("Error selecting exportar_data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def _acta_where_vals(acta):
    """Devuelve tupla (texto, valor_numerico_o_texto) para usar índices SQLite independientemente de TEXT/INTEGER."""
    s = str(acta or "").strip()
    if s.isdigit():
        return (s, int(s))
    return (s, s)


def _codigo_where_params(codigo):
    """Devuelve (cod_str, cod_str, cod_int_o_menos1) para búsqueda indexada por CodPat, CodInt o id."""
    s = str(codigo or "").strip()
    id_val = int(s) if s.isdigit() else -1
    return (s, s, id_val)


def mostrar_datos(acta):
    conn_sqlite = None
    cursor = None
    try:
        conn_sqlite = iniciar_conexion_sqlite()
        acta_str, acta_num = _acta_where_vals(acta)
        if not acta_str or acta_str == "0":
            return []
        sql = """
            SELECT
                COALESCE(ir.codigo_patrimonial, ''),
                CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER),
                COALESCE(ir.denominacion, ''),
                CAST(COALESCE(ir.codigo_ubicacion_inicial, '') AS TEXT),
                COALESCE(l.local, ''),
                COALESCE(l.area, ''),
                COALESCE(l.oficina, p.oficina, ''),
                TRIM(COALESCE(p.nombres, '') || ' ' || COALESCE(p.apellidos, '') || ' ' || COALESCE(p.apellido_mat, '')) AS fullName,
                COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, ''),
                COALESCE(ir.dimension, ''),
                COALESCE(ir.marca, ''),
                COALESCE(ir.modelo, ''),
                COALESCE(ir.serie, ''),
                COALESCE(ir.color, ''),
                COALESCE(ir.tipo, ''),
                printf("%.2f", COALESCE(ir.val_adq, 0.0)),
                COALESCE(ir.observacion, ''),
                COALESCE(ir.otros, ''),
                COALESCE(ir.situacion, ''),
                COALESCE(ir.fecha_inventariado, ''),
                COALESCE(
                    NULLIF(ir.inventariador_local, ''),
                    NULLIF(TRIM(COALESCE(u.nombres, '') || ' ' || COALESCE(u.apellidos, '')), ''),
                    CAST(ir.user_id AS TEXT),
                    ''
                ),
                COALESCE(NULLIF(ir.equipo_local, ''), l.team_id, '')
            FROM inventory_records ir
            LEFT JOIN locations l ON l.codigo_ubicacion = CAST(ir.codigo_ubicacion_inicial AS TEXT)
            LEFT JOIN personnel p ON p.codigo_personal = l.codigo_personal
            LEFT JOIN users u ON u.id = ir.user_id
            WHERE COALESCE(ir.inventariado, 0) = 1
              AND ir.codigo_ubicacion_final IN (?, ?)
            ORDER BY COALESCE(ir.fecha_inventariado, '') ASC;
        """
        cursor = conn_sqlite.cursor()
        cursor.execute(sql, (acta_str, acta_num))
        registros = cursor.fetchall()
        return registros if registros is not None else []
    except Exception as e:
        print(f"Error en mostrar_datos: {e}")
        return []  # Devolver siempre una lista para evitar 'NoneType' object is not iterable
    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass
        if conn_sqlite:
            try:
                conn_sqlite.close()
            except Exception:
                pass

def filtro_acta(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT CodPat, CodInt, DenBien, ActaAnt, personal.local, personal.area, personal.oficina, 
                personal.nombre ||' '|| personal.apellidoPat ||' '|| personal.apellidoMat AS fullName, Estado, Dimension, Marca, Modelo, 
                Serie, Color, printf("%.2f", ValAdq), Obs, FechInv
                FROM personal INNER JOIN bienes ON bienes.Inv = personal.Acta WHERE bienes.Inv = "{Acta}" ORDER BY bienes.FechInv"""
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_datos_criterio(Acta, criterio, campo):
    conn_sqlite = iniciar_conexion_sqlite()
    
    sql_sqlite = f"""SELECT CodPat, CodInt, DenBien, ActaAnt, personal.local, personal.area, personal.oficina, 
                personal.nombre ||' '|| personal.apellidoPat ||' '|| personal.apellidoMat AS fullName, Estado, Dimension, Marca, Modelo,
                Serie, Color, Tipo, printf("%.2f", ValAdq), Obs, Otros, Situacion, FechInv, Inventariador, Equipo
                FROM personal INNER JOIN bienes ON bienes.ActaAnt = personal.Acta WHERE Inv = "{Acta}" AND {criterio} LIKE "%{campo}%" ORDER BY bienes.FechInv """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_datos_criterio_val1(Acta, criterio, campo):
    conn_sqlite = iniciar_conexion_sqlite()
    
    sql_sqlite = f"""SELECT CodPat, CodInt, DenBien, ActaAnt, personal.local, personal.area, personal.oficina, 
                personal.nombre ||' '|| personal.apellidoPat ||' '|| personal.apellidoMat AS fullName, Estado, Dimension, Marca, Modelo,
                Serie, Color, Tipo, printf("%.2f", ValAdq), Obs, Otros, Situacion, FechInv, Inventariador, Equipo
                FROM personal INNER JOIN bienes ON bienes.ActaAnt = personal.Acta WHERE Inv = "{Acta}" AND {criterio} LIKE "{campo}" ORDER BY bienes.FechInv """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def ordenar_datos(Acta, campo):
    conn_sqlite = iniciar_conexion_sqlite()
    
    sql_sqlite = f"""SELECT CodPat, CodInt, DenBien, ActaAnt, personal.local, personal.area, personal.oficina, 
                personal.nombre ||' '|| personal.apellidoPat ||' '|| personal.apellidoMat AS fullName, Estado, Dimension, Marca, Modelo,
                Serie, Color, printf("%.2f", ValAdq), Obs, Otros, Situacion, FechInv, Inventariador, Equipo
                FROM personal INNER JOIN bienes ON bienes.ActaAnt = personal.Acta WHERE Inv = "{Acta}" ORDER BY {campo} """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_datos_bienes():
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT * FROM bienes """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_datos_print(codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str = str(codigo or "").strip()
    sql_sqlite = """
        SELECT
            bienes.DenBien,
            bienes.CodInt,
            bienes.CodPat,
            CASE
                WHEN bienes.Inv IS NOT NULL AND TRIM(CAST(bienes.Inv AS TEXT)) != ''
                THEN COALESCE(
                    bienes.Inv || ' - ' || COALESCE(pu.local, '') || ' - ' || COALESCE(pu.area, '') || ' - ' || COALESCE(pu.oficina, ''),
                    CAST(bienes.Inv AS TEXT)
                )
                ELSE 'No Inventariado'
            END AS ubicacionActual,
            COALESCE(
                bienes.ActaAnt || ' - ' || COALESCE(pa.local, '') || ' - ' || COALESCE(pa.area, '') || ' - ' || COALESCE(pa.oficina, ''),
                CAST(bienes.ActaAnt AS TEXT),
                '---'
            ) AS ubicacionAnterior
        FROM bienes
        LEFT JOIN personal pa ON TRIM(CAST(bienes.ActaAnt AS TEXT)) = TRIM(CAST(pa.Acta AS TEXT))
        LEFT JOIN personal pu ON TRIM(CAST(bienes.Inv AS TEXT)) = TRIM(CAST(pu.Acta AS TEXT))
        WHERE TRIM(CAST(bienes.CodInt AS TEXT)) = ? OR TRIM(CAST(bienes.CodPat AS TEXT)) = ?
        LIMIT 1
    """
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (cod_str, cod_str))
        books = cur.fetchone()
        if not books:
            print(f"[DB][mostrar_datos_print] No se encontró ningún registro para el código: '{cod_str}'")
        return books
    except Error as e:
        print(f"[DB][ERROR en mostrar_datos_print] Código='{cod_str}': {e}")
        return None
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def mostrar_datos_test(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str, cod_str2, cod_id = _codigo_where_params(Acta)
    sql_sqlite = """
        SELECT
            COALESCE(ir.codigo_patrimonial, ''),
            CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER),
            COALESCE(ir.denominacion, ''),
            CAST(COALESCE(ir.codigo_ubicacion_inicial, '') AS TEXT),
            COALESCE(l.local, ''),
            COALESCE(l.area, ''),
            COALESCE(l.oficina, p.oficina, ''),
            TRIM(COALESCE(p.nombres, '') || ' ' || COALESCE(p.apellidos, '') || ' ' || COALESCE(p.apellido_mat, '')) AS fullName,
            COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, ''),
            COALESCE(ir.dimension, ''),
            COALESCE(ir.marca, ''),
            COALESCE(ir.modelo, ''),
            COALESCE(ir.serie, ''),
            COALESCE(ir.color, ''),
            COALESCE(ir.tipo, ''),
            printf("%.2f", COALESCE(ir.val_adq, 0.0)),
            COALESCE(ir.observacion, ''),
            COALESCE(ir.otros, ''),
            COALESCE(ir.situacion, ''),
            CASE WHEN COALESCE(ir.inventariado, 0) = 1 THEN COALESCE(ir.fecha_inventariado, '') ELSE '' END,
            CASE
                WHEN COALESCE(ir.inventariado, 0) = 1 THEN COALESCE(
                    NULLIF(ir.inventariador_local, ''),
                    NULLIF(TRIM(COALESCE(u.nombres, '') || ' ' || COALESCE(u.apellidos, '')), ''),
                    CAST(ir.user_id AS TEXT),
                    ''
                )
                ELSE ''
            END,
            COALESCE(NULLIF(ir.equipo_local, ''), l.team_id, '')
        FROM inventory_records ir
        LEFT JOIN locations l ON l.codigo_ubicacion = CAST(ir.codigo_ubicacion_inicial AS TEXT)
        LEFT JOIN personnel p ON p.codigo_personal = l.codigo_personal
        LEFT JOIN users u ON u.id = ir.user_id
        WHERE ir.codigo_patrimonial = ?
           OR ir.codigo_interno = ?
           OR (COALESCE(ir.codigo_interno, '') = '' AND ir.id = ?)
        ORDER BY COALESCE(ir.fecha_inventariado, '')
    """
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (cod_str, cod_str2, cod_id))
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def mostrar_datos_sobrante(item):
    conn_sqlite = iniciar_conexion_sqlite()
    item_str = str(item or "").strip()
    sql_sqlite = """SELECT local, area, oficina, den FROM sobrantes WHERE TRIM(CAST(item AS TEXT)) = ?"""
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (item_str,))
        books = cur.fetchone()
        if not books:
            print(f"[DB][mostrar_datos_sobrante] No se encontró sobrante para item: '{item_str}'")
        return books
    except Error as e:
        print(f"[DB][ERROR en mostrar_datos_sobrante] item='{item_str}': {e}")
        return None
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def val_acta_ant(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str = str(Acta or "").strip()
    sql_sqlite = """SELECT CodPat, CodInt, DenBien, ActaAnt FROM bienes WHERE TRIM(CAST(CodPat AS TEXT)) = ? OR TRIM(CAST(CodInt AS TEXT)) = ?"""
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (cod_str, cod_str))
        books = cur.fetchall()
        return books
    except Error as e:
        print(f"[DB][ERROR en val_acta_ant] Código='{cod_str}': {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def buscar_bien(codigo, valor):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str, cod_str2, cod_id = _codigo_where_params(codigo)
    
    if valor == 1:
        # Búsqueda directa indexada sobre inventory_records (evita FULL SCAN de vistas)
        sql_sqlite = """
            SELECT
                COALESCE(ir.denominacion, ''),
                CASE
                    WHEN COALESCE(ir.inventariado, 0) = 1
                         AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0')
                    THEN CAST(ir.codigo_ubicacion_final AS TEXT)
                    ELSE ''
                END AS Inv,
                CAST(COALESCE(ir.codigo_ubicacion_inicial, '') AS TEXT) AS ActaAnt,
                COALESCE(ir.marca, ''),
                COALESCE(ir.serie, ''),
                COALESCE(ir.modelo, ''),
                COALESCE(ir.fech_adq, ''),
                COALESCE(ir.nro_doc_adq, ''),
                COALESCE(ir.color, ''),
                COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, ''),
                COALESCE(ir.dimension, ''),
                COALESCE(ir.observacion, ''),
                COALESCE(
                    NULLIF(TRIM(COALESCE(l.local, '') || ' ' || COALESCE(l.area, '') || ' ' || COALESCE(l.oficina, p.oficina, '')), ''),
                    'SIN UBICACIÓN ASIGNADA'
                ) AS ubicacion,
                COALESCE(ir.otros, ''),
                COALESCE(ir.situacion, ''),
                COALESCE(ir.codigo_patrimonial, ''),
                COALESCE(ir.nota, ''),
                COALESCE(ir.tipo, '')
            FROM inventory_records ir
            LEFT JOIN locations l ON l.codigo_ubicacion = CAST(ir.codigo_ubicacion_inicial AS TEXT)
            LEFT JOIN personnel p ON p.codigo_personal = l.codigo_personal
            WHERE ir.codigo_patrimonial = ?
               OR ir.codigo_interno = ?
               OR (COALESCE(ir.codigo_interno, '') = '' AND ir.id = ?);
        """
        params = (cod_str, cod_str2, cod_id)

    elif valor == 2:
        sql_sqlite = """
            SELECT
                CASE
                    WHEN COALESCE(ir.inventariado, 0) = 1
                         AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0')
                    THEN COALESCE(
                        CAST(ir.codigo_ubicacion_final AS TEXT) || ' - ' ||
                        COALESCE(l.local, '') || ' ' || COALESCE(l.area, '') || ' ' || COALESCE(l.oficina, p.oficina, ''),
                        CAST(ir.codigo_ubicacion_final AS TEXT)
                    )
                    ELSE ''
                END AS ubicacion
            FROM inventory_records ir
            LEFT JOIN locations l ON l.codigo_ubicacion = CAST(ir.codigo_ubicacion_final AS TEXT)
            LEFT JOIN personnel p ON p.codigo_personal = l.codigo_personal
            WHERE ir.codigo_patrimonial = ?
               OR ir.codigo_interno = ?
               OR (COALESCE(ir.codigo_interno, '') = '' AND ir.id = ?);
        """
        params = (cod_str, cod_str2, cod_id)

    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, params)
        books = cur.fetchall()
        return books
    except Exception as e:
        print("❌ Error selecting: " + str(e))
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def buscar_bien_d(valor, codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str, cod_str2, cod_id = _codigo_where_params(codigo)
    if valor == 1:
        sql_sqlite = """
            SELECT
                COALESCE(ir.denominacion, ''),
                CASE
                    WHEN COALESCE(ir.inventariado, 0) = 1
                         AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0')
                    THEN CAST(ir.codigo_ubicacion_final AS TEXT)
                    ELSE ''
                END,
                COALESCE(
                    CAST(ir.codigo_ubicacion_inicial AS TEXT) || ' - ' ||
                    COALESCE(l.local, '') || ' ' || COALESCE(l.area, '') || ' ' || COALESCE(l.oficina, p.oficina, ''),
                    CAST(COALESCE(ir.codigo_ubicacion_inicial, '') AS TEXT),
                    ''
                ) AS ubicacion,
                COALESCE(ir.marca, ''),
                COALESCE(ir.serie, ''),
                COALESCE(ir.modelo, ''),
                COALESCE(ir.fech_adq, ''),
                COALESCE(ir.nro_doc_adq, ''),
                COALESCE(ir.color, ''),
                COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, ''),
                COALESCE(ir.dimension, ''),
                COALESCE(ir.observacion, ''),
                COALESCE(ir.otros, ''),
                COALESCE(ir.situacion, ''),
                COALESCE(ir.codigo_patrimonial, ''),
                COALESCE(ir.nota, ''),
                COALESCE(ir.tipo, ''),
                COALESCE(ir.val_adq, 0.0),
                COALESCE(ir.cuenta_contable || ' - ' || ir.denominacion_cuenta, ir.cuenta_contable, ''),
                CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER),
                CASE
                    WHEN COALESCE(ir.inventariado, 0) = 1
                         AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0')
                    THEN COALESCE(
                        NULLIF(TRIM(lf.oficina), ''),
                        NULLIF(TRIM(pf.oficina), ''),
                        NULLIF(TRIM(lf.area), ''),
                        NULLIF(TRIM(lf.local), ''),
                        ''
                    )
                    ELSE ''
                END AS oficina_inv
            FROM inventory_records ir
            LEFT JOIN locations l ON TRIM(CAST(l.codigo_ubicacion AS TEXT)) = TRIM(CAST(ir.codigo_ubicacion_inicial AS TEXT))
            LEFT JOIN personnel p ON TRIM(CAST(p.codigo_personal AS TEXT)) = TRIM(CAST(l.codigo_personal AS TEXT))
            LEFT JOIN locations lf ON TRIM(CAST(lf.codigo_ubicacion AS TEXT)) = TRIM(CAST(ir.codigo_ubicacion_final AS TEXT))
            LEFT JOIN personnel pf ON TRIM(CAST(pf.codigo_personal AS TEXT)) = TRIM(CAST(lf.codigo_personal AS TEXT))
            WHERE ir.codigo_patrimonial = ?
               OR ir.codigo_interno = ?
               OR (COALESCE(ir.codigo_interno, '') = '' AND ir.id = ?)
        """
        params = (cod_str, cod_str2, cod_id)
    elif valor == 2:
        sql_sqlite = """
            SELECT
                COALESCE(ir.marca, ''),
                COALESCE(ir.modelo, ''),
                COALESCE(ir.color, ''),
                COALESCE(ir.serie, ''),
                COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, ''),
                COALESCE(ir.dimension, ''),
                COALESCE(ir.tipo, '')
            FROM inventory_records ir
            WHERE ir.codigo_patrimonial = ?
               OR ir.codigo_interno = ?
               OR (COALESCE(ir.codigo_interno, '') = '' AND ir.id = ?)
        """
        params = (cod_str, cod_str2, cod_id)
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, params)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def actualizar_registro(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        inv_val = data[0] if len(data) > 0 else ""
        fech_val = data[1] if len(data) > 1 else None
        inv_user = data[2] if len(data) > 2 else ""
        equipo_val = data[3] if len(data) > 3 else ""
        mirror_inventario(
            cur,
            id_str,
            inv_val,
            fech_inv=fech_val,
            inventariador=inv_user,
            equipo=equipo_val,
        )
        inv_clean = str(inv_val or "").strip()
        if inv_clean and inv_clean != "0":
            guardar_ultima_ficha_inventariada(inv_clean, conn=conn_sqlite)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()



def cabecera(id):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT local, area, oficina, dni, nombre ||' '|| apellidoPat ||' '|| apellidoMat AS fullName
                FROM personal WHERE Acta = {id}"""    
    
    try: 
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        r = cur.fetchone()
        return(r)
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def registrar_codpat(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        inv_val = data[0] if isinstance(data, (list, tuple)) else data
        mirror_inventario(cur, id_str, inv_val)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def registrar_codint(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        inv_val = data[0] if isinstance(data, (list, tuple)) else data
        mirror_inventario(cur, id_str, inv_val)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def reportes(Acta, valor):
    conn_sqlite = iniciar_conexion_sqlite()
    if valor == 1:
        sql_sqlite = f"""SELECT ROW_NUMBER() OVER(ORDER BY CodInt) Num, CodInt||' - '||CodPat, DenBien,
                Marca, Modelo, Tipo, Color, Serie, Dimension, Otros, Situacion, Estado, 
                Obs FROM bienes Where Inv = "{Acta}" """
    elif valor == 2:
        sql_sqlite = f"""SELECT 
                ROW_NUMBER() OVER(ORDER BY CodInt) AS Num, 
                CodInt || ' - ' || CodPat AS CodIntCodPat, 
                DenBien,
                CASE 
                    WHEN Marca <> '' THEN 'Marca: ' || Marca || ' '
                    ELSE ''
                END ||
                CASE 
                    WHEN Modelo <> '' THEN 'Modelo: ' || Modelo || ' '
                    ELSE ''
                END ||
                CASE 
                    WHEN Tipo <> '' THEN 'Tipo: ' || Tipo || ' '
                    ELSE ''
                END ||
                CASE 
                    WHEN Color <> '' THEN 'Color: ' || Color || ' '
                    ELSE ''
                END ||
                CASE 
                    WHEN Serie <> '' THEN 'Serie: ' || Serie || ' '
                    ELSE ''
                END ||
                CASE 
                    WHEN Dimension <> '' THEN 'Dimension: ' || Dimension || ' '
                    ELSE ''
                END ||
                CASE 
                    WHEN Otros <> '' THEN 'Otros: ' || Otros || ' '
                    ELSE ''
                END AS DetallesTecnicos,
                '',
                '',
                '',
                '',
                '',
                '',
                Situacion, 
                Estado, 
                Obs,
                COALESCE(Nota, '') AS Nota
            FROM bienes 
            WHERE Inv = '{Acta}' """
    else:
        sql_sqlite = f"""SELECT ROW_NUMBER() OVER(ORDER BY CodInt) Num, CodPat, DenBien,
                Marca, Modelo, Tipo, Color, Serie, Dimension, Otros, Situacion, Estado, 
                Obs FROM bienes Where Inv = "{Acta}" """

    # sql_sqlite = f"""SELECT ROW_NUMBER() OVER(ORDER BY CodInt) Num, SUBSTR(CodPat, 1, 12), SUBSTR(DenBien, 1, 35),
    #         SUBSTR(Marca, 1, 14), SUBSTR(Modelo, 1, 14), SUBSTR(Tipo, 1, 10), SUBSTR(Color, 1, 10),
    #         SUBSTR(Serie, 1, 14), SUBSTR(Dimension, 1, 10), SUBSTR(Otros, 1, 7), Situacion, Estado, 
    #         SUBSTR(Obs, 1, 9) FROM bienes Where Inv = "{Acta}" """
    
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def reporte_faltantes(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT ROW_NUMBER() OVER(ORDER BY CodInt) Num, CodInt, CodPat, SUBSTR(DenBien, 1, 32),  Estado, 
            Dimension, Marca, Modelo, Serie, SUBSTR(Color, 1, 9), printf("%.2f", ValAdq), SUBSTR(Obs, 1, 9) FROM bienes Where ActaAnt = "{Acta}" AND Inv = '' """
    
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def reportes_sobrantes(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    # sql_sqlite = f"""SELECT ROW_NUMBER() OVER(ORDER BY item) Num, "", den, marca, 
    #         modelo, tipo, color, serie, dim, otros, situacion, estado, 
    #         obs FROM sobrantes Where acta = "{Acta}" """

    sql_sqlite = f"""SELECT 
            ROW_NUMBER() OVER (ORDER BY item) AS Num,
            '',
            den,
            CASE 
                WHEN Marca <> '' THEN 'Marca: ' || Marca || ' '
                ELSE ''
            END ||
            CASE 
                WHEN Modelo <> '' THEN 'Modelo: ' || Modelo || ' '
                ELSE ''
            END ||
            CASE 
                WHEN tipo <> '' THEN 'Tipo: ' || tipo || ' '
                ELSE ''
            END ||
            CASE 
                WHEN color <> '' THEN 'Color: ' || color || ' '
                ELSE ''
            END ||
            CASE 
                WHEN serie <> '' THEN 'Serie: ' || serie || ' '
                ELSE ''
            END ||
            CASE 
                WHEN dim <> '' THEN 'Dim: ' || dim || ' '
                ELSE ''
            END ||
            CASE
                WHEN otros <> '' THEN 'Otros: ' || otros || ''
                ELSE ''
            END AS concatenados,
            '',
                '',
                '',
                '',
                '',
                '',
            situacion,
            estado,
            obs,
            COALESCE(nota, '') AS nota
        FROM 
            sobrantes 
        WHERE 
            acta = "{Acta}"; """
    
    # sql_sqlite = f"""SELECT ROW_NUMBER() OVER(ORDER BY item) Num, estado, SUBSTR(den, 1, 35), SUBSTR(dim, 1, 10), 
    #         SUBSTR(modelo, 1, 14), SUBSTR(tipo, 1, 10), SUBSTR(color, 1, 10), SUBSTR(serie, 1, 10),
    #         SUBSTR(marca, 1, 14), otros, situacion, estado, SUBSTR(obs, 1, 9) FROM sobrantes Where acta = "{Acta}" """

    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def reportes_bienes_inv(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT ROW_NUMBER() OVER(ORDER BY CodInt) Num, CodInt, SUBSTR(CodPat, 1, 12), SUBSTR(DenBien, 1, 35),
            SUBSTR(Marca, 1, 14), SUBSTR(Modelo, 1, 14), SUBSTR(Tipo, 1, 10), SUBSTR(Color, 1, 10),
            SUBSTR(Serie, 1, 14), SUBSTR(Dimension, 1, 10), Estado, printf("%.2f", ValAdq), Obs FROM bienes Where Inv = "{Acta}" """
    
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def preview_acta(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    # sql_sqlite = f"""SELECT CodInt, CodPat, DenBien, Estado, Dimension, Marca, Modelo, 
    #         Serie, Color, printf("%.2f", ValAdq), Obs FROM bienes Where Inv = "{Acta}" """

    sql_sqlite = f"""
        SELECT CodInt, CodPat, DenBien, Estado, Dimension, Marca, Modelo, Serie, Color, printf("%.2f", ValAdq), Obs FROM bienes Where Inv = "{Acta}"
            UNION
        SELECT "", "", "-SOBRANTES-", "", "", "", "", "", "", "", ""
            UNION
        SELECT "", "", den, estado, dim, marca, modelo, serie, color,"",  obs FROM sobrantes Where acta = "{Acta}"
    """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def buscar_criterio_acta(Acta, criterio, campo):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT CodInt, CodPat, DenBien, Estado, Dimension, Marca, Modelo, 
            Serie, Color, printf("%.2f", ValAdq), Obs FROM bienes Where Inv = "{Acta}" AND {criterio} LIKE "%{campo}%" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def buscar_criterio_acta_ant(Acta, criterio, campo):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT ActaAnt, Inv, CodInt, CodPat, DenBien, Estado, Dimension, Marca, Modelo, 
            Serie, Color, printf("%.2f", ValAdq), Obs FROM bienes Where ActaAnt = "{Acta}" AND {criterio} LIKE "%{campo}%" AND Inv="" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()


def buscar_data(criterio, campo, filtro_fotos="TODOS", filtro_estado_inv="TODOS"):
    """
    Búsqueda global multipalabra o por criterio específico en toda la BD (`inventory_records`).
    - `criterio="TODOS"` busca cada palabra simultáneamente en serie, códigos, denominación,
      marca, modelo, color, tipo, dimensión, otros, observación, nota, cuenta, estado y ubicación.
    - `filtro_fotos`: "TODOS" | "CON_FOTOS" | "SIN_FOTOS"
    - `filtro_estado_inv`: "TODOS" | "PENDIENTES" | "INVENTARIADOS"
    """
    conn_sqlite = iniciar_conexion_sqlite()

    inv_expr = (
        "CASE WHEN COALESCE(ir.inventariado, 0) = 1 "
        "AND TRIM(CAST(COALESCE(ir.codigo_ubicacion_final, '') AS TEXT)) NOT IN ('', '0') "
        "THEN TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)) ELSE '' END"
    )
    codint_expr = "TRIM(CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS TEXT))"
    estado_expr = "COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '')"

    col_map = {
        "CodInt": codint_expr,
        "ActaAnt": "COALESCE(CAST(ir.codigo_ubicacion_inicial AS TEXT), '')",
        "Inv": inv_expr,
        "CodPat": "COALESCE(ir.codigo_patrimonial, '')",
        "DenBien": "COALESCE(ir.denominacion, '')",
        "Estado": estado_expr,
        "Situacion": "COALESCE(ir.situacion, '')",
        "Dimension": "COALESCE(ir.dimension, '')",
        "Marca": "COALESCE(ir.marca, '')",
        "Modelo": "COALESCE(ir.modelo, '')",
        "Serie": "COALESCE(ir.serie, '')",
        "Color": "COALESCE(ir.color, '')",
        "Tipo": "COALESCE(ir.tipo, '')",
        "CtaCont": "COALESCE(ir.cuenta_contable, '')",
        "ValAdq": "printf('%.2f', COALESCE(ir.val_adq, 0.0))",
        "Obs": "(COALESCE(ir.observacion, '') || ' ' || COALESCE(ir.nota, '') || ' ' || COALESCE(ir.otros, ''))",
        "Ubicacion": "(COALESCE(l.local, '') || ' ' || COALESCE(l.area, '') || ' ' || COALESCE(l.oficina, '') || ' ' || COALESCE(lf.oficina, ''))",
    }

    global_expr = (
        f"({codint_expr} || ' ' || "
        "COALESCE(ir.codigo_patrimonial, '') || ' ' || "
        "COALESCE(ir.denominacion, '') || ' ' || "
        "COALESCE(ir.marca, '') || ' ' || "
        "COALESCE(ir.modelo, '') || ' ' || "
        "COALESCE(ir.serie, '') || ' ' || "
        "COALESCE(ir.color, '') || ' ' || "
        "COALESCE(ir.tipo, '') || ' ' || "
        "COALESCE(ir.dimension, '') || ' ' || "
        "COALESCE(ir.otros, '') || ' ' || "
        "COALESCE(ir.observacion, '') || ' ' || "
        "COALESCE(ir.nota, '') || ' ' || "
        "COALESCE(ir.cuenta_contable, '') || ' ' || "
        f"{estado_expr} || ' ' || "
        "COALESCE(ir.situacion, '') || ' ' || "
        "COALESCE(CAST(ir.codigo_ubicacion_inicial AS TEXT), '') || ' ' || "
        f"{inv_expr} || ' ' || "
        "COALESCE(l.local, '') || ' ' || COALESCE(l.area, '') || ' ' || COALESCE(l.oficina, '') || ' ' || "
        "COALESCE(lf.oficina, ''))"
    )

    where_clauses = ["ir.deleted_at IS NULL"]
    params = []

    campo_str = str(campo or "").strip()
    if campo_str:
        crit_key = str(criterio or "TODOS").strip()
        target_expr = global_expr if crit_key.upper() in ("TODOS", "", "ALL") else col_map.get(crit_key, global_expr)
        tokens = [t for t in campo_str.split() if t]
        for tok in tokens:
            where_clauses.append(f"{target_expr} LIKE ?")
            params.append(f"%{tok}%")

    if filtro_fotos == "SIN_FOTOS":
        where_clauses.append("COALESCE(fp.total_fotos, 0) = 0")
    elif filtro_fotos == "CON_FOTOS":
        where_clauses.append("COALESCE(fp.total_fotos, 0) > 0")

    if filtro_estado_inv == "PENDIENTES":
        where_clauses.append(f"({inv_expr}) = ''")
    elif filtro_estado_inv == "INVENTARIADOS":
        where_clauses.append(f"({inv_expr}) <> ''")

    where_sql = " AND ".join(where_clauses)

    sql_sqlite = f"""
        WITH fotos_por_bien AS (
            SELECT
                CAST(COALESCE(
                    NULLIF(TRIM(CAST(ap.codigo_interno AS TEXT)), ''),
                    NULLIF(TRIM(CAST(ast.codigo_interno AS TEXT)), ''),
                    CAST(ap.asset_id AS TEXT)
                ) AS TEXT) AS cod_int_key,
                COUNT(*) AS total_fotos
            FROM asset_photos ap
            LEFT JOIN assets ast ON ast.id = ap.asset_id
            WHERE ap.deleted_at IS NULL
              AND COALESCE(TRIM(ap.ruta_foto), '') <> ''
            GROUP BY cod_int_key
        )
        SELECT
            {codint_expr} AS CodInt,
            COALESCE(CAST(ir.codigo_ubicacion_inicial AS TEXT), '') AS ActaAnt,
            {inv_expr} AS Inv,
            COALESCE(ir.codigo_patrimonial, '') AS CodPat,
            COALESCE(ir.denominacion, '') AS DenBien,
            {estado_expr} AS Estado,
            COALESCE(ir.dimension, '') AS Dimension,
            COALESCE(ir.marca, '') AS Marca,
            COALESCE(ir.modelo, '') AS Modelo,
            COALESCE(ir.serie, '') AS Serie,
            COALESCE(ir.color, '') AS Color,
            COALESCE(ir.cuenta_contable, '') AS CtaCont,
            printf("%.2f", COALESCE(ir.val_adq, 0.0)) AS ValAdq,
            COALESCE(ir.observacion, '') AS Obs,
            COALESCE(fp.total_fotos, 0) AS TotalFotos,
            CASE
                WHEN ({inv_expr}) <> ''
                THEN COALESCE(
                    NULLIF(TRIM(lf.oficina), ''),
                    NULLIF(TRIM(pf.oficina), ''),
                    NULLIF(TRIM(lf.area), ''),
                    NULLIF(TRIM(lf.local), ''),
                    ''
                )
                ELSE ''
            END AS OficinaInv,
            COALESCE(
                NULLIF(TRIM(l.oficina), ''),
                NULLIF(TRIM(p.oficina), ''),
                NULLIF(TRIM(l.area), ''),
                NULLIF(TRIM(l.local), ''),
                ''
            ) AS OficinaAnt
        FROM inventory_records ir
        LEFT JOIN fotos_por_bien fp ON fp.cod_int_key = {codint_expr}
        LEFT JOIN locations l ON TRIM(CAST(l.codigo_ubicacion AS TEXT)) = TRIM(CAST(ir.codigo_ubicacion_inicial AS TEXT))
        LEFT JOIN personnel p ON TRIM(CAST(p.codigo_personal AS TEXT)) = TRIM(CAST(l.codigo_personal AS TEXT))
        LEFT JOIN locations lf ON TRIM(CAST(lf.codigo_ubicacion AS TEXT)) = TRIM(CAST(ir.codigo_ubicacion_final AS TEXT))
        LEFT JOIN personnel pf ON TRIM(CAST(pf.codigo_personal AS TEXT)) = TRIM(CAST(lf.codigo_personal AS TEXT))
        WHERE {where_sql}
        ORDER BY CASE WHEN ({inv_expr}) = '' THEN 0 ELSE 1 END, ir.fecha_inventariado DESC, ir.id ASC
    """
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, params)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting buscar_data: " + str(e))
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def obtener_fotos_bien(codigo):
    """
    Devuelve la lista de fotografías activas en `asset_photos` para el bien indicado
    (por `CodInt` o `CodPat`), ordenadas de la más reciente a la más antigua.
    Cada elemento es un dict: `{'id', 'asset_id', 'codigo_interno', 'ruta_foto', 'fecha', 'sincronizado'}`.
    """
    codigo_str = str(codigo or "").strip()
    if not codigo_str:
        return []
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cod_s1, cod_s2, cod_id = _codigo_where_params(codigo_str)
        cur.execute("""
            SELECT id, asset_id, codigo_interno, codigo_patrimonial
            FROM inventory_records
            WHERE codigo_interno = ?
               OR codigo_patrimonial = ?
               OR (COALESCE(codigo_interno, '') = '' AND id = ?)
            LIMIT 1
        """, (cod_s1, cod_s2, cod_id))
        row_inv = cur.fetchone()
        cod_int = str(row_inv[2]) if (row_inv and row_inv[2] is not None and str(row_inv[2]).strip() != "") else codigo_str
        inv_id = int(row_inv[0]) if (row_inv and row_inv[0]) else -1
        ast_id = int(row_inv[1]) if (row_inv and row_inv[1]) else -1

        # Consultas separadas por índice (UNION) para evitar FULL TABLE SCAN sobre 30k+ fotos
        cur.execute("""
            SELECT id, asset_id, cod_int, ruta_foto, fecha, sincronizado
            FROM (
                SELECT
                    ap.id AS id,
                    COALESCE(ap.asset_id, 0) AS asset_id,
                    COALESCE(NULLIF(TRIM(ap.codigo_interno), ''), ?) AS cod_int,
                    COALESCE(ap.ruta_foto, '') AS ruta_foto,
                    COALESCE(ap.fecha, ap.created_at, '') AS fecha,
                    COALESCE(ap.sincronizado, 0) AS sincronizado
                FROM asset_photos ap
                WHERE ap.codigo_interno = ?
                  AND ap.deleted_at IS NULL
                  AND COALESCE(TRIM(ap.ruta_foto), '') <> ''
                UNION
                SELECT
                    ap.id AS id,
                    COALESCE(ap.asset_id, 0) AS asset_id,
                    COALESCE(NULLIF(TRIM(ap.codigo_interno), ''), ?) AS cod_int,
                    COALESCE(ap.ruta_foto, '') AS ruta_foto,
                    COALESCE(ap.fecha, ap.created_at, '') AS fecha,
                    COALESCE(ap.sincronizado, 0) AS sincronizado
                FROM asset_photos ap
                WHERE ap.asset_id IN (?, ?)
                  AND ap.asset_id > 0
                  AND ap.deleted_at IS NULL
                  AND COALESCE(TRIM(ap.ruta_foto), '') <> ''
                UNION
                SELECT
                    ap.id AS id,
                    COALESCE(ap.asset_id, 0) AS asset_id,
                    COALESCE(NULLIF(TRIM(ap.codigo_interno), ''), ast.codigo_interno, ?) AS cod_int,
                    COALESCE(ap.ruta_foto, '') AS ruta_foto,
                    COALESCE(ap.fecha, ap.created_at, '') AS fecha,
                    COALESCE(ap.sincronizado, 0) AS sincronizado
                FROM assets ast
                INNER JOIN asset_photos ap ON ap.asset_id = ast.id
                WHERE ast.codigo_interno = ?
                  AND ap.deleted_at IS NULL
                  AND COALESCE(TRIM(ap.ruta_foto), '') <> ''
            )
            ORDER BY id DESC
        """, (cod_int, cod_int, cod_int, inv_id, ast_id, cod_int, cod_int))
        filas = cur.fetchall()
        return [
            {
                "id": r[0],
                "asset_id": r[1],
                "codigo_interno": str(r[2] or cod_int),
                "ruta_foto": str(r[3] or ""),
                "fecha": str(r[4] or ""),
                "sincronizado": int(r[5] or 0),
            }
            for r in filas
        ]
    except Exception as e:
        print(f"Error en obtener_fotos_bien: {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def agregar_foto_bien(codigo, ruta_origen, photos_dir=None):
    """
    Copia una imagen a la carpeta local `photos/`, la registra en `asset_photos`
    vinculada al bien (`codigo_interno` y `asset_id`), actualiza `foto_url` y dispara
    la sincronización en segundo plano hacia el servidor.
    """
    import shutil
    conn_sqlite = iniciar_conexion_sqlite()
    codigo_str = str(codigo or "").strip()
    if not codigo_str:
        raise ValueError("Debe seleccionar un bien válido para asociar la fotografía.")
    if not ruta_origen or not os.path.exists(ruta_origen):
        raise ValueError("El archivo de imagen seleccionado no existe.")

    if not photos_dir:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        photos_dir = os.path.normpath(os.path.join(base_dir, "..", "photos"))
    os.makedirs(photos_dir, exist_ok=True)

    try:
        cur = conn_sqlite.cursor()
        cur.execute("""
            SELECT id, asset_id, codigo_interno
            FROM inventory_records
            WHERE CAST(codigo_interno AS TEXT) = ? OR codigo_patrimonial = ?
            LIMIT 1
        """, (codigo_str, codigo_str))
        row_inv = cur.fetchone()

        cur.execute("""
            SELECT id, codigo_interno
            FROM assets
            WHERE CAST(codigo_interno AS TEXT) = ? OR codigo_patrimonial = ?
            LIMIT 1
        """, (codigo_str, codigo_str))
        row_ast = cur.fetchone()

        cod_int = (
            str(row_inv[2]).strip()
            if (row_inv and row_inv[2] is not None and str(row_inv[2]).strip())
            else (str(row_ast[1]).strip() if (row_ast and row_ast[1]) else codigo_str)
        )
        asset_id = (
            row_ast[0]
            if row_ast
            else (row_inv[1] if (row_inv and row_inv[1]) else (row_inv[0] if row_inv else None))
        )

        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
        nombre_limpio = os.path.basename(ruta_origen).replace(" ", "_")
        nombre_destino = f"code_{cod_int}_{ts}_{nombre_limpio}"
        ruta_final = os.path.join(photos_dir, nombre_destino)
        shutil.copy2(ruta_origen, ruta_final)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            INSERT INTO asset_photos (
                asset_id, codigo_interno, ruta_foto, fecha, sincronizado, created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, 0, ?, ?, NULL)
        """, (asset_id, cod_int, nombre_destino, now_str, now_str, now_str))
        nuevo_id = cur.lastrowid

        cur.execute("""
            UPDATE inventory_records
            SET foto_url = COALESCE(NULLIF(TRIM(foto_url), ''), ?), updated_at = ?
            WHERE CAST(codigo_interno AS TEXT) = ?
        """, (nombre_destino, now_str, cod_int))
        cur.execute("""
            UPDATE assets
            SET foto_url = COALESCE(NULLIF(TRIM(foto_url), ''), ?), updated_at = ?
            WHERE CAST(codigo_interno AS TEXT) = ?
        """, (nombre_destino, now_str, cod_int))

        conn_sqlite.commit()
        disparar_sincronizacion_background()
        return {
            "id": nuevo_id,
            "asset_id": asset_id,
            "codigo_interno": cod_int,
            "ruta_foto": nombre_destino,
            "fecha": now_str,
            "sincronizado": 0,
        }
    except Exception as e:
        conn_sqlite.rollback()
        raise e
    finally:
        if conn_sqlite:
            conn_sqlite.close()


def eliminar_foto_bien(photo_id):
    """
    Marca una fotografía como eliminada (`deleted_at = CURRENT_TIMESTAMP`) en `asset_photos`.
    """
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            UPDATE asset_photos
            SET deleted_at = ?, updated_at = ?
            WHERE id = ?
        """, (now_str, now_str, int(photo_id)))
        conn_sqlite.commit()
        return cur.rowcount > 0
    except Exception as e:
        conn_sqlite.rollback()
        print(f"Error en eliminar_foto_bien: {e}")
        return False
    finally:
        if conn_sqlite:
            conn_sqlite.close()


def obtener_mapa_conteo_fotos():
    """
    Devuelve un diccionario `{str(codigo_interno): int(total_fotos)}` con el conteo
    de fotografías activas en `asset_photos` para uso rápido en tablas de inventario.
    """
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        cur.execute("""
            SELECT
                CAST(COALESCE(
                    NULLIF(TRIM(CAST(ap.codigo_interno AS TEXT)), ''),
                    NULLIF(TRIM(CAST(ast.codigo_interno AS TEXT)), ''),
                    CAST(ap.asset_id AS TEXT)
                ) AS TEXT) AS cod_int_key,
                COUNT(*) AS total_fotos
            FROM asset_photos ap
            LEFT JOIN assets ast ON ast.id = ap.asset_id
            WHERE ap.deleted_at IS NULL
              AND COALESCE(TRIM(ap.ruta_foto), '') <> ''
            GROUP BY cod_int_key
        """)
        return {str(r[0]).strip(): int(r[1] or 0) for r in cur.fetchall() if r[0] is not None}
    except Exception as e:
        print(f"Error en obtener_mapa_conteo_fotos: {e}")
        return {}
    finally:
        if conn_sqlite:
            conn_sqlite.close()


def obtener_conteo_fotos_bien(codigo_interno) -> int:
    """Cuenta rápidamente las fotos activas de UN solo bien usando índice (evita escanear toda la tabla)."""
    cod_str = str(codigo_interno or "").strip()
    if not cod_str:
        return 0
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute("""
            SELECT COUNT(*)
            FROM asset_photos
            WHERE deleted_at IS NULL
              AND COALESCE(TRIM(ruta_foto), '') <> ''
              AND codigo_interno = ?
        """, (cod_str,))
        row = cur.fetchone()
        cnt = int(row[0] or 0) if row else 0
        if cnt > 0:
            return cnt
        # Fallback rápido por asset_id solo si no tenía codigo_interno directo
        cur.execute("""
            SELECT COUNT(*)
            FROM asset_photos ap
            INNER JOIN assets ast ON ast.id = ap.asset_id
            WHERE ap.deleted_at IS NULL
              AND COALESCE(TRIM(ap.ruta_foto), '') <> ''
              AND ast.codigo_interno = ?
        """, (cod_str,))
        row2 = cur.fetchone()
        return int(row2[0] or 0) if row2 else 0
    except Exception as e:
        print(f"Error en obtener_conteo_fotos_bien: {e}")
        return 0
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def obtener_mapa_conteo_fotos_para_codigos(codigos_internos) -> dict:
    """
    Devuelve `{str(cod_int): int(total_fotos)}` únicamente para los códigos solicitados,
    usando el índice `idx_asset_photos_cod_int` en lugar de escanear las 30k+ fotos de toda la BD.
    """
    cods = list({str(c).strip() for c in (codigos_internos or []) if str(c or "").strip()})
    if not cods:
        return {}
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    mapa = {}
    try:
        cur = conn_sqlite.cursor()
        # Consultar en bloques de 400 para respetar el límite de variables SQLite
        for i in range(0, len(cods), 400):
            bloque = cods[i:i + 400]
            ph = ",".join(["?"] * len(bloque))
            cur.execute(f"""
                SELECT codigo_interno, COUNT(*)
                FROM asset_photos
                WHERE deleted_at IS NULL
                  AND COALESCE(TRIM(ruta_foto), '') <> ''
                  AND codigo_interno IN ({ph})
                GROUP BY codigo_interno
            """, bloque)
            for k, v in cur.fetchall():
                if k is not None:
                    ks = str(k).strip()
                    mapa[ks] = mapa.get(ks, 0) + int(v or 0)

            # Complementar fotos enlazadas solo por asset_id (sin codigo_interno poblado)
            cur.execute(f"""
                SELECT ast.codigo_interno, COUNT(*)
                FROM assets ast
                INNER JOIN asset_photos ap ON ap.asset_id = ast.id
                WHERE ap.deleted_at IS NULL
                  AND COALESCE(TRIM(ap.ruta_foto), '') <> ''
                  AND COALESCE(TRIM(CAST(ap.codigo_interno AS TEXT)), '') = ''
                  AND ast.codigo_interno IN ({ph})
                GROUP BY ast.codigo_interno
            """, bloque)
            for k, v in cur.fetchall():
                if k is not None:
                    ks = str(k).strip()
                    mapa[ks] = mapa.get(ks, 0) + int(v or 0)
        return mapa
    except Exception as e:
        print(f"Error en obtener_mapa_conteo_fotos_para_codigos: {e}")
        return {}
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()
        
def registrar_sobrantes(a, b, c, d, e, f, g, h, i, j, k, l, m="", n="", o="", p=""):
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        new_id = mirror_sobrante(cur, None, a, b, c, d, e, f, g, h, i, j, k, l, m, n, o, p)
        guardar_ultima_ficha_inventariada(a, conn=conn_sqlite)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
        return new_id
    except Error as e:
        print("Error updating data: " + str(e))
        raise
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def obtener_denominaciones_sugeridas() -> list[str]:
    """
    Devuelve una lista deduplicada y ordenada de denominaciones reales del inventario
    y catálogo para autocompletado instantáneo al registrar bienes sobrantes.
    """
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        vistos = set()
        if _tabla_existe(cur, "inventory_records"):
            cur.execute("""
                SELECT DISTINCT TRIM(denominacion)
                FROM inventory_records
                WHERE denominacion IS NOT NULL AND TRIM(denominacion) <> ''
            """)
            for (d,) in cur.fetchall() or []:
                if d:
                    vistos.add(str(d).strip().upper())
        if _tabla_existe(cur, "surplus"):
            cur.execute("""
                SELECT DISTINCT TRIM(denominacion)
                FROM surplus
                WHERE deleted_at IS NULL AND denominacion IS NOT NULL AND TRIM(denominacion) <> ''
            """)
            for (d,) in cur.fetchall() or []:
                if d:
                    vistos.add(str(d).strip().upper())
        if _tabla_existe(cur, "catalogo"):
            try:
                cur.execute("PRAGMA table_info(catalogo)")
                cols_cat = [c[1] for c in cur.fetchall() or []]
                col_den = next((c for c in cols_cat if "den" in c.lower() or "desc" in c.lower()), None)
                if col_den:
                    cur.execute(f'SELECT DISTINCT TRIM("{col_den}") FROM catalogo WHERE "{col_den}" IS NOT NULL')
                    for (d,) in cur.fetchall() or []:
                        if d:
                            vistos.add(str(d).strip().upper())
            except Exception:
                pass
        return sorted(vistos)
    except Exception as e:
        print(f"Error en obtener_denominaciones_sugeridas: {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def mostrar_sobrantes(acta, valor):
    conn_sqlite = iniciar_conexion_sqlite()
    if valor == 1:
        sql_sqlite = f"""SELECT item, acta, local, area, oficina, den, estado, 
                marca, modelo, serie, tipo, color, dim, otros, situacion, obs, nota FROM sobrantes Where acta = "{acta}" """
    elif valor == 2:
        sql_sqlite = f"""SELECT item, acta, local, area, oficina, den, estado, 
                marca, modelo, serie, tipo, color, dim, otros, situacion, obs, nota FROM sobrantes """

    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_sobrantes_test(item):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT item, acta, local, area, oficina, den, estado, 
                dim, marca, modelo, serie, color, obs FROM sobrantes Where item = {item} """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()
        
def delete_sobrante(id):
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        mirror_delete_sobrante(cur, int(id))
        conn_sqlite.commit()
        return True
    except Error as e:
        print("Error Deleting book:" + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_personal():
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = """
        SELECT * FROM (
            SELECT
                COALESCE(NULLIF(CAST(l.codigo_ubicacion AS TEXT), ''), CAST(l.id AS TEXT)) AS Acta,
                COALESCE(l.dep, '') AS dep,
                COALESCE(l.prov, '') AS prov,
                COALESCE(l.dist, '') AS dist,
                COALESCE(l.local, '') AS local,
                COALESCE(l.area, '') AS area,
                COALESCE(l.oficina, p.oficina, '') AS oficina,
                COALESCE(p.codigo_personal, l.codigo_personal, '') AS dni,
                COALESCE(p.nombres, '') AS nombre,
                COALESCE(p.apellidos, '') AS apellidoPat,
                COALESCE(p.apellido_mat, '') AS apellidoMat,
                COALESCE(NULLIF(l.team_id, ''), p.cargo, '') AS EquiInv,
                l.id AS loc_id,
                COALESCE(l.piso, '') AS piso,
                COALESCE(l.direccion, '') AS direccion,
                p.id AS per_id
            FROM locations l
            LEFT JOIN personnel p ON TRIM(CAST(l.codigo_personal AS TEXT)) = TRIM(CAST(p.codigo_personal AS TEXT))
            UNION ALL
            SELECT
                '' AS Acta,
                '' AS dep,
                '' AS prov,
                '' AS dist,
                '' AS local,
                '' AS area,
                COALESCE(p2.oficina, '') AS oficina,
                COALESCE(p2.codigo_personal, '') AS dni,
                COALESCE(p2.nombres, '') AS nombre,
                COALESCE(p2.apellidos, '') AS apellidoPat,
                COALESCE(p2.apellido_mat, '') AS apellidoMat,
                COALESCE(p2.cargo, '') AS EquiInv,
                NULL AS loc_id,
                '' AS piso,
                '' AS direccion,
                p2.id AS per_id
            FROM personnel p2
            WHERE NOT EXISTS (
                SELECT 1 FROM locations l2
                WHERE TRIM(CAST(l2.codigo_personal AS TEXT)) = TRIM(CAST(p2.codigo_personal AS TEXT))
            )
        )
        ORDER BY CASE WHEN Acta = '' THEN 1 ELSE 0 END ASC,
                 CAST(Acta AS INTEGER) ASC,
                 loc_id ASC,
                 per_id ASC
    """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        data = cur.fetchall()
        return data
    except Error as e:
        print("Error showing personal: "+ str(e))
        return []
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()


def buscar_personnel_por_dni(dni):
    """Busca un registro en la tabla `personnel` por `codigo_personal` (DNI) y devuelve (id, codigo_personal, nombres, apellidos, apellido_mat, cargo, oficina)."""
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        dni_clean = str(dni or "").strip()
        if not dni_clean:
            return None
        cur.execute("""
            SELECT id, codigo_personal, COALESCE(nombres, ''), COALESCE(apellidos, ''), COALESCE(apellido_mat, ''), COALESCE(cargo, ''), COALESCE(oficina, '')
            FROM personnel
            WHERE TRIM(CAST(codigo_personal AS TEXT)) = ?
            LIMIT 1
        """, (dni_clean,))
        return cur.fetchone()
    except Error as e:
        print("Error en buscar_personnel_por_dni: " + str(e))
        return None
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def guardar_ubicacion_en_servidor(
    codigo_ubicacion,
    local="",
    area="",
    oficina="",
    piso="",
    direccion="",
    codigo_personal="",
    id_ubicacion=None,
    dep="",
    prov="",
    dist="",
    nombre="",
    apellido_pat="",
    apellido_mat="",
    equi_inv="",
    es_nuevo=True,
    api_client=None,
    id_personal=None,
    old_dni=None,
) -> dict:
    """
    Invoca los endpoints POST `create_or_update_personnel` y `create_or_update_location`
    en el servidor del proyecto activo y sincroniza el registro localmente en `locations` y `personnel`.
    Permite crear o modificar tanto la ubicación como el `codigo_personal` (DNI) y datos de `personnel`.
    """
    from utils.api_client import ApiManagerAcontarSacClient
    from utils.project_manager import ProjectManager

    cod_ubi_str = str(codigo_ubicacion or "").strip()
    dni_str = str(codigo_personal or "").strip()
    old_dni_str = str(old_dni or "").strip()

    if not cod_ubi_str and not dni_str:
        return {
            "success": False,
            "status": "error",
            "message": "Ingrese al menos el Código de Ubicación (Ficha / Acta) o el Cód. Personal / DNI.",
            "data": None,
        }

    clean_id = None
    if not es_nuevo and cod_ubi_str:
        if id_ubicacion is not None and str(id_ubicacion).strip() != "":
            try:
                clean_id = int(id_ubicacion)
            except (ValueError, TypeError):
                clean_id = None

        if clean_id is None:
            conn_lookup = iniciar_conexion_sqlite()
            if conn_lookup:
                try:
                    cur_l = conn_lookup.cursor()
                    cur_l.execute(
                        "SELECT id FROM locations WHERE CAST(codigo_ubicacion AS TEXT) = ? LIMIT 1",
                        (cod_ubi_str,),
                    )
                    row_l = cur_l.fetchone()
                    if row_l and row_l[0] is not None:
                        clean_id = int(row_l[0])
                except Exception:
                    pass
                finally:
                    conn_lookup.close()

    clean_per_id = None
    if id_personal is not None and str(id_personal).strip() != "":
        try:
            clean_per_id = int(id_personal)
        except (ValueError, TypeError):
            clean_per_id = None

    dep_str = str(dep or "").strip()
    prov_str = str(prov or "").strip()
    dist_str = str(dist or "").strip()
    dir_explicit = str(direccion or "").strip()
    direccion_final = dir_explicit if dir_explicit else " - ".join(p for p in [dep_str, prov_str, dist_str] if p)

    local_str = str(local or "").strip()
    area_str = str(area or "").strip()
    oficina_str = str(oficina or "").strip()
    piso_str = str(piso or "").strip()
    nombre_str = str(nombre or "").strip()
    apat_str = str(apellido_pat or "").strip()
    amat_str = str(apellido_mat or "").strip()
    apellidos_full = " ".join(p for p in [apat_str, amat_str] if p).strip()
    equi_str = str(equi_inv or "").strip()

    client = api_client
    if client is None:
        try:
            active_proj = ProjectManager.get_active_project()
            client = ApiManagerAcontarSacClient(
                base_url=active_proj.get("api_url"),
                photos_base_url=active_proj.get("photos_url"),
                timeout=8,
            )
        except Exception:
            client = ApiManagerAcontarSacClient(timeout=8)

    # 1. ESCRITURA LOCAL INMEDIATA (Offline-First): guardar en `locations` y `personnel`
    #    y encolar en `sync_mutations_outbox` antes de cualquier llamada de red.
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        mirror_personal(
            cur,
            acta=cod_ubi_str,
            dep=dep_str,
            prov=prov_str,
            dist=dist_str,
            local=local_str,
            area=area_str,
            oficina=oficina_str,
            dni=dni_str,
            nombre=nombre_str,
            apellido_pat=apat_str,
            apellido_mat=amat_str,
            equi_inv=equi_str,
            piso=piso_str,
            direccion=direccion_final,
            location_id=clean_id,
            es_nuevo=es_nuevo,
            encolar_ubicacion=bool(cod_ubi_str),
            personnel_id=clean_per_id,
            old_dni=old_dni_str,
            encolar_personal=bool(dni_str),
        )
        conn_sqlite.commit()
    except Error as e:
        conn_sqlite.rollback()
        return {
            "success": False,
            "status": "error",
            "message": f"Error al guardar en base de datos local: {e}",
            "data": None,
            "offline": True,
        }
    finally:
        if conn_sqlite:
            conn_sqlite.close()

    # 2. Disparar sincronización de la cola local en segundo plano (sin bloquear la interfaz si no hay internet)
    try:
        disparar_sincronizacion_background(client)
    except Exception:
        pass

    return {
        "success": True,
        "status": "success",
        "message": (
            "Registro guardado localmente y enviado a la cola de sincronización."
            if es_nuevo
            else "Datos de personal / ubicación actualizados localmente y enviados a la cola de sincronización."
        ),
        "data": None,
        "offline": False,
    }

def actualizar_personal(id, data, piso="", direccion="", location_id=None):
    # data: [nombre, apellidoPat, apellidoMat, dni, dep, prov, dist, local, area, oficina, EquiInv]
    return guardar_ubicacion_en_servidor(
        codigo_ubicacion=id,
        local=data[7] if len(data) > 7 else "",
        area=data[8] if len(data) > 8 else "",
        oficina=data[9] if len(data) > 9 else "",
        piso=piso,
        direccion=direccion,
        codigo_personal=data[3] if len(data) > 3 else "",
        id_ubicacion=location_id,
        dep=data[4] if len(data) > 4 else "",
        prov=data[5] if len(data) > 5 else "",
        dist=data[6] if len(data) > 6 else "",
        nombre=data[0] if len(data) > 0 else "",
        apellido_pat=data[1] if len(data) > 1 else "",
        apellido_mat=data[2] if len(data) > 2 else "",
        equi_inv=data[10] if len(data) > 10 else "",
        es_nuevo=False,
    )

def registrar_personal(a, b, c, d, e, f, g, h, i, j, k, l="", piso="", direccion=""):
    return guardar_ubicacion_en_servidor(
        codigo_ubicacion=a,
        dep=b,
        prov=c,
        dist=d,
        local=e,
        area=f,
        oficina=g,
        codigo_personal=h,
        nombre=i,
        apellido_pat=j,
        apellido_mat=k,
        equi_inv=l,
        piso=piso,
        direccion=direccion,
        id_ubicacion=None,
        es_nuevo=True,
    )

def delete_personal(id):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        mirror_delete_personal(cur, id_str)
        conn_sqlite.commit()
        print("Item eliminado")
        return True
    except Error as e:
        print("Error Deleting personal:" + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_d_personal(id):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT Acta, local, area, oficina, dni, nombre ||' '|| apellidoPat ||' '|| apellidoMat AS fullName, EquiInv FROM personal WHERE Acta = "{id}" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        data = cur.fetchall()
        return data
    except Error as e:
        print("Error showing personal: "+ str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def buscar_oficinas_predictivo(termino="", limite=40):
    """
    Busca fichas/ubicaciones por nombre de oficina (o área, local, responsable, N° de ficha)
    con coincidencia insensible a mayúsculas y tildes, ordenando primero las coincidencias
    más relevantes en el nombre de la oficina.
    Devuelve una lista de tuplas: (Acta, local, area, oficina, dni, fullName)
    """
    import unicodedata

    def _norm(texto):
        if not texto:
            return ""
        s = str(texto).strip().lower()
        return "".join(
            c for c in unicodedata.normalize("NFD", s)
            if unicodedata.category(c) != "Mn"
        )

    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = """
        SELECT
            TRIM(CAST(Acta AS TEXT)) AS Acta,
            TRIM(COALESCE(local, '')) AS local,
            TRIM(COALESCE(area, '')) AS area,
            TRIM(COALESCE(oficina, '')) AS oficina,
            TRIM(COALESCE(dni, '')) AS dni,
            TRIM(COALESCE(nombre, '') || ' ' || COALESCE(apellidoPat, '') || ' ' || COALESCE(apellidoMat, '')) AS fullName
        FROM personal
        WHERE TRIM(COALESCE(Acta, '')) <> ''
    """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        filas = cur.fetchall() or []
    except Error as e:
        print("Error searching oficinas predictivo: " + str(e))
        return []
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

    q = _norm(termino)
    tokens = [t for t in q.split() if t]

    resultados = []
    for fila in filas:
        acta, local, area, oficina, dni, full_name = fila
        ofi_norm = _norm(oficina)
        area_norm = _norm(area)
        local_norm = _norm(local)
        resp_norm = _norm(full_name)
        acta_norm = _norm(acta)

        if not tokens:
            # Sin término: priorizar las que tienen nombre de oficina y ordenar alfabéticamente
            prioridad = (0 if ofi_norm else 1, ofi_norm or area_norm, acta_norm)
            resultados.append((prioridad, fila))
            continue

        # Verificar coincidencia en oficina o en combinación (oficina + área + local + responsable + acta)
        en_oficina = all(t in ofi_norm for t in tokens)
        texto_completo = f"{ofi_norm} {area_norm} {local_norm} {resp_norm} {acta_norm}"
        en_completo = all(t in texto_completo for t in tokens)

        if not en_oficina and not en_completo:
            continue

        palabras_ofi = ofi_norm.split()
        if ofi_norm == q:
            rango = 0
        elif ofi_norm.startswith(q):
            rango = 1
        elif any(p.startswith(tokens[0]) for p in palabras_ofi) and en_oficina:
            rango = 2
        elif en_oficina:
            rango = 3
        else:
            rango = 4

        prioridad = (rango, ofi_norm, area_norm, acta_norm)
        resultados.append((prioridad, fila))

    resultados.sort(key=lambda item: item[0])
    if limite and limite > 0:
        resultados = resultados[:limite]
    return [item[1] for item in resultados]

def data_label(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str = str(Acta or "").strip()
    sql_sqlite = """
        SELECT CodInt, CodPat, DenBien, Inv
        FROM bienes
        WHERE TRIM(CAST(CodPat AS TEXT)) = ? OR TRIM(CAST(CodInt AS TEXT)) = ?
        ORDER BY CASE WHEN TRIM(CAST(CodInt AS TEXT)) = ? THEN 0 ELSE 1 END
        LIMIT 1
    """
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (cod_str, cod_str, cod_str))
        books = cur.fetchall()
        if not books:
            print(f"[DB][data_label] No se encontraron datos en vista 'bienes' para código='{cod_str}'")
        return books
    except Error as e:
        print(f"[DB][ERROR en data_label] Código='{cod_str}': {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def data_label_nc(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str = str(Acta or "").strip()
    sql_sqlite = """SELECT CodInt, CodPat, DenBien FROM bienes WHERE TRIM(CAST(CodInt AS TEXT)) = ?"""
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (cod_str,))
        books = cur.fetchall()
        if not books:
            print(f"[DB][data_label_nc] No se encontraron datos para CodInt='{cod_str}'")
        return books
    except Error as e:
        print(f"[DB][ERROR en data_label_nc] CodInt='{cod_str}': {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def data_label_ubi(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    acta_str = str(Acta or "").strip()
    sql_sqlite = """SELECT oficina AS ubicacion, COALESCE(local, '') AS local, COALESCE(area, '') AS area FROM personal WHERE TRIM(CAST(Acta AS TEXT)) = ?"""
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (acta_str,))
        books = cur.fetchall()
        if not books:
            print(f"[DB][data_label_ubi] No se encontró oficina en 'personal' para Acta='{acta_str}'")
        return books
    except Error as e:
        print(f"[DB][ERROR en data_label_ubi] Acta='{acta_str}': {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def query_codpat(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str = str(Acta or "").strip()
    sql_sqlite = """SELECT CodPat FROM bienes WHERE TRIM(CAST(CodInt AS TEXT)) = ?"""
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (cod_str,))
        books = cur.fetchall()
        return books
    except Error as e:
        print(f"[DB][ERROR en query_codpat] CodInt='{cod_str}': {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def query_codint(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str = str(Acta or "").strip()
    sql_sqlite = """SELECT CodInt FROM bienes WHERE TRIM(CAST(CodInt AS TEXT)) = ? OR TRIM(CAST(CodPat AS TEXT)) = ?"""
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (cod_str, cod_str))
        books = cur.fetchall()
        return books
    except Error as e:
        print(f"[DB][ERROR en query_codint] Código='{cod_str}': {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def total_bienes(total):
    conn_sqlite = iniciar_conexion_sqlite()
    acta_str, acta_num = _acta_where_vals(total)
    sql_sqlite = """
        SELECT COUNT(*)
        FROM inventory_records
        WHERE codigo_ubicacion_inicial IN (?, ?)
    """
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (acta_str, acta_num))
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
        return [(0,)]
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def total_bienes_f(total):
    conn_sqlite = iniciar_conexion_sqlite()
    acta_str, acta_num = _acta_where_vals(total)
    sql_sqlite = """
        SELECT COUNT(*)
        FROM inventory_records
        WHERE codigo_ubicacion_inicial IN (?, ?)
          AND (
              COALESCE(inventariado, 0) = 0
              OR COALESCE(TRIM(CAST(codigo_ubicacion_final AS TEXT)), '') IN ('', '0')
          )
    """
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (acta_str, acta_num))
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
        return [(0,)]
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def total_bienes_s(total):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT count(acta) FROM sobrantes Where acta = "{total}" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchone()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def detalle_bienes(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT ActaAnt, Inv, CodInt, CodPat, DenBien, Estado, Dimension, Marca, Modelo, 
            Serie, Color, printf("%.2f", ValAdq), Obs FROM bienes Where ActaAnt = "{Acta}" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def detalle_bienes_faltantes(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT ActaAnt, Inv, CodInt, CodPat, DenBien, Estado, Dimension, Marca, Modelo, 
            Serie, Color, printf("%.2f", ValAdq), Obs FROM bienes Where ActaAnt = "{Acta}" AND Inv = '' """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def imp_eti_fal(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT CodPat FROM bienes Where ActaAnt = "{Acta}" AND Inv = '' """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def login(user, passw):
    try:
        conn_sqlite = iniciar_conexion_sqlite()
        u_clean = str(user or "").strip()
        p_clean = str(passw or "").strip()
        sql_sqlite = """
            SELECT id, password_hash
            FROM users
            WHERE UPPER(TRIM(usuario)) = UPPER(?) AND password_hash = ?
            LIMIT 1
        """
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (u_clean, p_clean))
        books = cur.fetchall()
        if books:
            return 1
        return 2
    except Error as e:
        print("Error selecting: " + str(e))
        return 2
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()


def login_user(user, passw=None):
    try:
        conn_sqlite = iniciar_conexion_sqlite()
        u_clean = str(user or "").strip()
        sql_sqlite = """
            SELECT
                TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || CASE WHEN COALESCE(TRIM(apellido_mat), '') <> '' THEN ' ' || TRIM(apellido_mat) ELSE '' END) AS name,
                COALESCE(NULLIF(TRIM(usuario), ''), NULLIF(TRIM(dni), CAST(id AS TEXT)), '') AS dni,
                COALESCE(TRIM(rol), '') AS equipo,
                id
            FROM users
            WHERE UPPER(TRIM(usuario)) = UPPER(?)
        """
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (u_clean,))
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
        return []
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()


def autenticar_usuario_offline(user, passw) -> bool:
    """
    Autentica a un usuario en modo sin conexión (Offline-First):
    - Si la contraseña coincide con `password_hash` en SQLite, retorna True.
    - Si el usuario existe en `users` (descargado en Initial Sync) pero su `password_hash`
      estaba vacío o era un hash bcrypt del servidor (`$2y$...`) y no hay conexión a internet,
      valida su existencia en `users`, guarda la contraseña localmente para futuros accesos
      offline y retorna True.
    """
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        u_clean = str(user or "").strip()
        p_clean = str(passw or "").strip()
        if not u_clean or not p_clean:
            return False

        cur.execute("""
            SELECT id, COALESCE(TRIM(password_hash), ''), COALESCE(estado, 1)
            FROM users
            WHERE UPPER(TRIM(usuario)) = UPPER(?)
            LIMIT 1
        """, (u_clean,))
        row = cur.fetchone()
        if not row:
            return False

        uid, stored_pwd, estado_val = row
        if str(estado_val) == "0":
            return False

        if stored_pwd == p_clean:
            return True

        # Si venía de initial_sync sin contraseña en texto plano (vacía o hash bcrypt $2y$/$2b$),
        # permitir el ingreso offline y persistir la contraseña localmente.
        if stored_pwd == "" or stored_pwd.startswith("$2y$") or stored_pwd.startswith("$2b$") or stored_pwd.startswith("$2a$"):
            cur.execute("UPDATE users SET password_hash = ? WHERE id = ?", (p_clean, uid))
            conn_sqlite.commit()
            return True

        return False
    except Exception as e:
        print(f"Error en autenticar_usuario_offline: {e}")
        return False
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def guardar_credenciales_locales_usuario(user_data: dict, usuario_login: str, password_plana: str):
    """Guarda o actualiza en la tabla local `users` las credenciales de un usuario tras login o initial_sync."""
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        u_str = str(user_data.get("usuario") or usuario_login or "").strip()
        dni_str = str(user_data.get("dni") or u_str).strip()
        mirror_usuario(
            cur,
            usuario=u_str,
            password=str(password_plana or ""),
            nombres=str(user_data.get("nombres") or ""),
            apat=str(user_data.get("apellidos") or ""),
            amat="",
            dni=dni_str,
            equipo=str(user_data.get("rol") or "operador"),
            correo=str(user_data.get("correo") or ""),
            estado=1 if user_data.get("estado") is None else user_data.get("estado"),
            user_id=user_data.get("id"),
            encolar=False,
        )
        conn_sqlite.commit()
    except Exception as e:
        print(f"Error en guardar_credenciales_locales_usuario: {e}")
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def inventariador():
    
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = """
        SELECT TRIM(COALESCE(Nombres, '') || ' ' || COALESCE(APat, '') || CASE WHEN COALESCE(TRIM(AMat), '') <> '' THEN ' ' || TRIM(AMat) ELSE '' END) AS name
        FROM usuarios
        WHERE COALESCE(TRIM(Nombres), '') <> '' OR COALESCE(TRIM(APat), '') <> ''
    """
    
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def registrar_usuario(a, b, c, d, e, f):
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        mirror_usuario(cur, a, b, c, d, e, f, "OPERADOR")
        conn_sqlite.commit()
    except Error as e:
        print("Error al ingresar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def login_register(
    usuario,
    password,
    nombres,
    apellidos="",
    amat="",
    dni="",
    rol="operador",
    correo="",
    estado=1,
    api_client=None,
):
    """
    Crea un nuevo usuario en el servidor mediante POST `/query/response/create_user`
    con el formato:
    {
        "apellidos": "MASIAS AZA",
        "correo": "kmat95174@gmail.com",
        "estado": 1,
        "nombres": "JHON",
        "password": "1234",
        "rol": "operador",
        "usuario": "jhon"
    }
    y sincroniza el registro en la tabla local `users`.
    """
    from utils.api_client import ApiManagerAcontarSacClient
    from utils.project_manager import ProjectManager

    usr_str = str(usuario or "").strip()
    pwd_str = str(password or "").strip()
    nom_str = str(nombres or "").strip()
    apat_str = str(apellidos or "").strip()
    amat_str = str(amat or "").strip()
    apellidos_full = " ".join(p for p in [apat_str, amat_str] if p).strip()
    dni_str = str(dni or usr_str).strip()
    rol_str = str(rol or "operador").strip().lower()
    correo_str = str(correo or "").strip()
    estado_int = int(estado if estado is not None else 1)

    payload = {
        "apellidos": apellidos_full,
        "correo": correo_str,
        "estado": estado_int,
        "nombres": nom_str,
        "password": pwd_str,
        "rol": rol_str,
        "usuario": usr_str,
    }

    # 1. ESCRITURA LOCAL INMEDIATA (Offline-First): guardar primero en SQLite (`users`)
    #    y encolar en `sync_mutations_outbox` para que pueda iniciar sesión sin internet de inmediato.
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        mirror_usuario(
            cur,
            usuario=usr_str,
            password=pwd_str,
            nombres=nom_str,
            apat=apellidos_full,
            amat="",
            dni=dni_str,
            equipo=rol_str,
            correo=correo_str,
            estado=estado_int,
            user_id=None,
            encolar=True,
        )
        conn_sqlite.commit()
    except Error as e:
        if conn_sqlite:
            conn_sqlite.rollback()
        print("Error en login_register (local): " + str(e))
        return {
            "success": False,
            "synced": False,
            "message": f"Error al guardar usuario en SQLite: {e}",
        }
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

    # 2. Intentar sincronizar con el servidor en segundo plano
    client = api_client
    if client is None:
        try:
            active_proj = ProjectManager.get_active_project()
            client = ApiManagerAcontarSacClient(
                base_url=active_proj.get("api_url"),
                photos_base_url=active_proj.get("photos_url"),
                timeout=6,
            )
        except Exception:
            client = ApiManagerAcontarSacClient(timeout=6)

    try:
        disparar_sincronizacion_background(client)
    except Exception:
        pass

    return {
        "success": True,
        "synced": False,
        "id": None,
        "payload": payload,
        "message": "Usuario guardado localmente (listo para ingresar con o sin internet) y enviado a la cola del servidor.",
    }

def registrar_codpat_test(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        inv_val = data[0] if len(data) > 0 else ""
        fech_val = data[1] if len(data) > 1 else None
        inv_user = data[2] if len(data) > 2 else ""
        equipo_val = data[3] if len(data) > 3 else ""
        mirror_inventario(
            cur,
            id_str,
            inv_val,
            fech_inv=fech_val,
            inventariador=inv_user,
            equipo=equipo_val,
        )
        inv_clean = str(inv_val or "").strip()
        if inv_clean and inv_clean != "0":
            guardar_ultima_ficha_inventariada(inv_clean, conn=conn_sqlite)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def val_codpat_test(id):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT Inv FROM bienes WHERE CodPat = {id} AND Inv = '' """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        if books:
            return 1
        else:
            return 2
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def registrar_codint_test(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        inv_val = data[0] if len(data) > 0 else ""
        fech_val = data[1] if len(data) > 1 else None
        inv_user = data[2] if len(data) > 2 else ""
        equipo_val = data[3] if len(data) > 3 else ""
        mirror_inventario(
            cur,
            id_str,
            inv_val,
            fech_inv=fech_val,
            inventariador=inv_user,
            equipo=equipo_val,
        )
        inv_clean = str(inv_val or "").strip()
        if inv_clean and inv_clean != "0":
            guardar_ultima_ficha_inventariada(inv_clean, conn=conn_sqlite)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def val_codint_test(id):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT Inv FROM bienes WHERE CodInt = {id} AND Inv = '' """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        if books:
            return 1
        else:
            return 2
        
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def val_bien_nuevo(id):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT Inv FROM bienes WHERE CodInt = {id} AND Inv = '' AND ActaAnt = '' """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        if books:
            return 1
        else:
            return 2
        
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def registro_fecha(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        inv_val = data[0] if len(data) > 0 else ""
        fech_val = data[1] if len(data) > 1 else None
        mirror_inventario(cur, id_str, inv_val, fech_val)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def seleccionar_todo(tabla):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT * FROM "{tabla}" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        data = cur.fetchall()
        return data
    except Error as e:
        print("Error selecting data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def val_codigo(cod):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str, cod_str2, cod_id = _codigo_where_params(cod)
    if not cod_str:
        if conn_sqlite:
            conn_sqlite.close()
        return 2
    sql = """
        SELECT 1
        FROM inventory_records
        WHERE codigo_patrimonial = ?
           OR codigo_interno = ?
           OR (COALESCE(codigo_interno, '') = '' AND id = ?)
        LIMIT 1
    """
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql, (cod_str, cod_str2, cod_id))
        return 1 if cur.fetchone() else 2
    except Error as e:
        print("Error validando data: " + str(e))
        return 2
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

def val_acta(cod):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT * FROM personal WHERE Acta = "{cod}" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        data = cur.fetchall()
        if data:
            return 1
        else:
            return 2
    except Error as e:
        print("Error selecting data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def delete_table(tabla):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f" DELETE FROM '{tabla}' "

    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        conn_sqlite.commit()
    except Error as e:
        print("Error deleting data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def actualizar_detalles(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        mirror_detalles(cur, id_str, {
            "marca": data[0] if len(data) > 0 else "",
            "modelo": data[1] if len(data) > 1 else "",
            "color": data[2] if len(data) > 2 else "",
            "serie": data[3] if len(data) > 3 else "",
            "estado": data[4] if len(data) > 4 else "",
            "dimension": data[5] if len(data) > 5 else "",
            "observacion": data[6] if len(data) > 6 else "",
            "otros": data[7] if len(data) > 7 else "",
            "situacion": data[8] if len(data) > 8 else "",
            "fech_adq": data[9] if len(data) > 9 else "",
            "nro_doc_adq": data[10] if len(data) > 10 else "",
            "nota": data[11] if len(data) > 11 else "",
            "tipo": data[12] if len(data) > 12 else "",
        })
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def estado_inventario():
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = """
        WITH b_ant AS (
            SELECT
                CAST(codigo_ubicacion_inicial AS TEXT) AS acta_key,
                COUNT(*) AS total_bienes,
                SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN 1 ELSE 0 END) AS total_faltantes
            FROM inventory_records
            GROUP BY CAST(codigo_ubicacion_inicial AS TEXT)
        ),
        b_inv AS (
            SELECT
                CAST(codigo_ubicacion_final AS TEXT) AS acta_key,
                COUNT(*) AS total_inv
            FROM inventory_records
            WHERE COALESCE(inventariado, 0) = 1
              AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0')
            GROUP BY CAST(codigo_ubicacion_final AS TEXT)
        ),
        s_agg AS (
            SELECT
                CAST(codigo_ubicacion AS TEXT) AS acta_key,
                COUNT(*) AS total_sobr
            FROM surplus
            GROUP BY CAST(codigo_ubicacion AS TEXT)
        )
        SELECT
            p.Acta,
            p.local,
            p.area,
            p.oficina,
            COALESCE(ba.total_bienes, 0) AS TBienes,
            COALESCE(bi.total_inv, 0) AS TInventariados,
            COALESCE(ba.total_faltantes, 0) AS TFaltantes,
            COALESCE(sa.total_sobr, 0) AS TSobrantes
        FROM personal p
        LEFT JOIN b_ant ba ON ba.acta_key = CAST(p.Acta AS TEXT)
        LEFT JOIN b_inv bi ON bi.acta_key = CAST(p.Acta AS TEXT)
        LEFT JOIN s_agg sa ON sa.acta_key = CAST(p.Acta AS TEXT)
    """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        data = cur.fetchall()
        return data
    except Error as e:
        print("Error selecting data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def buscar_estado(criterio, campo):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""
        WITH b_ant AS (
            SELECT
                CAST(codigo_ubicacion_inicial AS TEXT) AS acta_key,
                COUNT(*) AS total_bienes,
                SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN 1 ELSE 0 END) AS total_faltantes
            FROM inventory_records
            GROUP BY CAST(codigo_ubicacion_inicial AS TEXT)
        ),
        b_inv AS (
            SELECT
                CAST(codigo_ubicacion_final AS TEXT) AS acta_key,
                COUNT(*) AS total_inv
            FROM inventory_records
            WHERE COALESCE(inventariado, 0) = 1
              AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0')
            GROUP BY CAST(codigo_ubicacion_final AS TEXT)
        ),
        s_agg AS (
            SELECT
                CAST(codigo_ubicacion AS TEXT) AS acta_key,
                COUNT(*) AS total_sobr
            FROM surplus
            GROUP BY CAST(codigo_ubicacion AS TEXT)
        )
        SELECT
            p.Acta,
            p.local,
            p.area,
            p.oficina,
            COALESCE(ba.total_bienes, 0) AS TBienes,
            COALESCE(bi.total_inv, 0) AS TInventariados,
            COALESCE(ba.total_faltantes, 0) AS TFaltantes,
            COALESCE(sa.total_sobr, 0) AS TSobrantes
        FROM personal p
        LEFT JOIN b_ant ba ON ba.acta_key = CAST(p.Acta AS TEXT)
        LEFT JOIN b_inv bi ON bi.acta_key = CAST(p.Acta AS TEXT)
        LEFT JOIN s_agg sa ON sa.acta_key = CAST(p.Acta AS TEXT)
        WHERE "{criterio}" LIKE "%{campo}%"
    """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def actualizar_sobrante(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        mirror_sobrante(cur, int(id), *data)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def update_inventario(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        inv_val = data[0] if isinstance(data, (list, tuple)) else data
        mirror_inventario(cur, id_str, inv_val)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def importar_inventario(data):
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        for row in data:
            if len(row) >= 19:
                codint = row[18]
                inv_val = row[0]
                fech_inv = str(row[2] or "").lstrip("'")
                inv_usr = row[15]
                equipo_val = row[16]
                mirror_inventario(
                    cur,
                    codint,
                    inv_val,
                    fech_inv=fech_inv,
                    inventariador=inv_usr,
                    equipo=equipo_val,
                )
                mirror_detalles(cur, codint, {
                    "denominacion": row[1],
                    "marca": row[3],
                    "modelo": row[4],
                    "serie": row[5],
                    "color": row[6],
                    "tipo": row[7],
                    "estado": row[8],
                    "dimension": row[9],
                    "observacion": row[10],
                    "otros": row[11],
                    "situacion": row[12],
                    "nro_doc_adq": row[13],
                    "fech_adq": row[14],
                    "nota": row[17],
                })
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_inventario(id):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT 
                    Inv, DenBien, "'"||FechInv AS FechInv, Marca, Modelo, Serie, Color, Tipo, Estado, Dimension, Obs, Otros, Situacion,
                    NroDocAdq, FechAdq, Inventariador, Equipo, Nota, CodInt
                        FROM bienes
                WHERE Inv = "{id}"
                """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def test_inventario():
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT 
                    Inv, DenBien, FechInv, Marca, Modelo, Serie, Color, Estado, Dimension, Obs, CodInt
                        FROM bienes
                WHERE Inv != ""
                """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_catalogo():
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT * FROM catalogo """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def mostrar_catalogo_criterio(criterio, dato):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT * FROM catalogo WHERE {criterio} LIKE "%{dato}%" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def reporte_bienes_ubi(Acta):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT CodPat, CodInt, DenBien, ActaAnt, personal.local, personal.area, personal.oficina, 
                personal.nombre, personal.apellidoPat, personal.apellidoMat, Estado, Dimension, Marca, Modelo, 
                Serie, Color, printf("%.2f", ValAdq), Obs, Otros, Situacion, FechInv, Inventariador, Equipo
                FROM personal INNER JOIN bienes ON bienes.Inv = personal.Acta WHERE bienes.Inv = "{Acta}" ORDER BY bienes.FechInv"""
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def validad_inv():
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT CodInt, Inv FROM bienes"""
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def analisis_1(valor):
    conn_sqlite = iniciar_conexion_sqlite()
    # 1. Por ubicación (optimizado con CTEs de una sola pasada sobre inventory_records y surplus)
    if valor == 1:
        sql_sqlite = """
            WITH b_ant AS (
                SELECT
                    CAST(codigo_ubicacion_inicial AS TEXT) AS acta_key,
                    COUNT(*) AS total_bienes,
                    SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN 1 ELSE 0 END) AS total_faltantes
                FROM inventory_records
                GROUP BY CAST(codigo_ubicacion_inicial AS TEXT)
            ),
            b_inv AS (
                SELECT
                    CAST(codigo_ubicacion_final AS TEXT) AS acta_key,
                    COUNT(*) AS total_inv
                FROM inventory_records
                WHERE COALESCE(inventariado, 0) = 1
                  AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0')
                GROUP BY CAST(codigo_ubicacion_final AS TEXT)
            ),
            s_agg AS (
                SELECT
                    CAST(codigo_ubicacion AS TEXT) AS acta_key,
                    COUNT(*) AS total_sobr
                FROM surplus
                GROUP BY CAST(codigo_ubicacion AS TEXT)
            )
            SELECT
                p.Acta,
                p.local,
                p.area,
                p.oficina,
                COALESCE(ba.total_bienes, 0) AS TBienes,
                COALESCE(bi.total_inv, 0) AS TInventariados,
                COALESCE(ba.total_faltantes, 0) AS TFaltantes,
                COALESCE(sa.total_sobr, 0) AS TSobrantes
            FROM personal p
            LEFT JOIN b_ant ba ON ba.acta_key = CAST(p.Acta AS TEXT)
            LEFT JOIN b_inv bi ON bi.acta_key = CAST(p.Acta AS TEXT)
            LEFT JOIN s_agg sa ON sa.acta_key = CAST(p.Acta AS TEXT)
        """
    # 2. Por cuenta contable (1 sola pasada con agregación condicional en lugar de 4 subconsultas correlacionadas)
    elif valor == 2:
        sql_sqlite = """
            SELECT
                SUBSTR(COALESCE(cuenta_contable, ''), 1, 4) AS Cuenta,
                COALESCE(cuenta_contable, '') AS CtaCont,
                COALESCE(denominacion_cuenta, '') AS DenCta,
                printf("%.2f", COALESCE(SUM(COALESCE(val_adq, 0)), 0)) AS ValorPat,
                COUNT(*) AS CantPat,
                printf("%.2f", COALESCE(SUM(CASE WHEN COALESCE(inventariado, 0) = 1 AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0') THEN COALESCE(val_adq, 0) ELSE 0 END), 0)) AS SumaValAdq,
                SUM(CASE WHEN COALESCE(inventariado, 0) = 1 AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0') THEN 1 ELSE 0 END) AS CuentaBInv,
                printf("%.2f", COALESCE(SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN COALESCE(val_adq, 0) ELSE 0 END), 0)) AS SumaFalt,
                SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN 1 ELSE 0 END) AS CuentaFalt
            FROM inventory_records
            GROUP BY COALESCE(cuenta_contable, '');
        """
    # 3. Por denominación del bien (1 sola pasada con agregación condicional)
    elif valor == 3:
        sql_sqlite = """
            SELECT
                COALESCE(denominacion, '') AS DenBien,
                printf("%.2f", COALESCE(SUM(COALESCE(val_adq, 0)), 0)) AS ValorPat,
                COUNT(*) AS CantPat,
                printf("%.2f", COALESCE(SUM(CASE WHEN COALESCE(inventariado, 0) = 1 AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0') THEN COALESCE(val_adq, 0) ELSE 0 END), 0)) AS SumaValAdq,
                SUM(CASE WHEN COALESCE(inventariado, 0) = 1 AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0') THEN 1 ELSE 0 END) AS CuentaBInv,
                printf("%.2f", COALESCE(SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN COALESCE(val_adq, 0) ELSE 0 END), 0)) AS SumaFalt,
                SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN 1 ELSE 0 END) AS CuentaFalt
            FROM inventory_records
            GROUP BY COALESCE(denominacion, '');
        """
    # 4. Por usuario / responsable (optimizado con CTEs de una sola pasada)
    elif valor == 4:
        sql_sqlite = """
            WITH b_ant AS (
                SELECT
                    CAST(codigo_ubicacion_inicial AS TEXT) AS acta_key,
                    COUNT(*) AS total_bienes,
                    SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN 1 ELSE 0 END) AS total_faltantes
                FROM inventory_records
                GROUP BY CAST(codigo_ubicacion_inicial AS TEXT)
            ),
            b_inv AS (
                SELECT
                    CAST(codigo_ubicacion_final AS TEXT) AS acta_key,
                    COUNT(*) AS total_inv
                FROM inventory_records
                WHERE COALESCE(inventariado, 0) = 1
                  AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0')
                GROUP BY CAST(codigo_ubicacion_final AS TEXT)
            ),
            s_agg AS (
                SELECT
                    CAST(codigo_ubicacion AS TEXT) AS acta_key,
                    COUNT(*) AS total_sobr
                FROM surplus
                GROUP BY CAST(codigo_ubicacion AS TEXT)
            )
            SELECT
                p.nombre || ' ' || p.apellidoPat || ' ' || p.apellidoMat AS usuario,
                p.local,
                p.area,
                p.oficina,
                SUM(COALESCE(ba.total_bienes, 0)) AS TBienes,
                SUM(COALESCE(bi.total_inv, 0)) AS TInventariados,
                SUM(COALESCE(ba.total_faltantes, 0)) AS TFaltantes,
                SUM(COALESCE(sa.total_sobr, 0)) AS TSobrantes
            FROM personal p
            LEFT JOIN b_ant ba ON ba.acta_key = CAST(p.Acta AS TEXT)
            LEFT JOIN b_inv bi ON bi.acta_key = CAST(p.Acta AS TEXT)
            LEFT JOIN s_agg sa ON sa.acta_key = CAST(p.Acta AS TEXT)
            GROUP BY usuario
        """

    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def reporte_01(valor):
    conn_sqlite = iniciar_conexion_sqlite()
    if valor == 3: # Bienes que no coinciden con la descripción (comparativa O(N) assets vs inventory_records)
        cur = None
        try:
            cur = conn_sqlite.cursor()
            cur.execute("SELECT id, TRIM(CAST(COALESCE(codigo_interno, '') AS TEXT)), TRIM(COALESCE(denominacion, '')) FROM assets")
            by_id, by_ci = {}, {}
            for a_id, a_ci, a_den in cur.fetchall() or []:
                if a_id is not None:
                    by_id[a_id] = a_den
                if a_ci:
                    by_ci[a_ci] = a_den
            cur.execute("""
                SELECT
                    ir.asset_id,
                    TRIM(CAST(COALESCE(ir.codigo_interno, '') AS TEXT)) AS CodInt,
                    COALESCE(ir.codigo_patrimonial, '') AS CodPat,
                    COALESCE(l.local || ' - ' || l.area || ' - ' || l.oficina, CAST(ir.codigo_ubicacion_final AS TEXT), '') AS Ubicacion,
                    COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '') AS Estado,
                    TRIM(COALESCE(ir.denominacion, '')) AS DenCorregida
                FROM inventory_records ir
                LEFT JOIN locations l
                    ON l.codigo_ubicacion = TRIM(CAST(CASE WHEN COALESCE(ir.inventariado, 0) = 1 THEN ir.codigo_ubicacion_final ELSE ir.codigo_ubicacion_inicial END AS TEXT))
                WHERE ir.deleted_at IS NULL
                ORDER BY CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER)
            """)
            out = []
            for aid, ci, cp, ubi, est, den_c in cur.fetchall() or []:
                den_a = by_id.get(aid) if aid in by_id else by_ci.get(ci)
                if den_a is not None and den_a.strip() != den_c.strip():
                    out.append((ci, cp, den_a, ubi, est, den_c))
            return out
        except Error as e:
            print("Error selecting mostrar datos: " + str(e))
            return []
        finally:
            if cur:
                cur.close()
            if conn_sqlite:
                conn_sqlite.close()

    if valor == 11: # Bienes que requieren actualización técnica (comparativa O(N) assets vs inventory_records)
        cur = None
        try:
            cur = conn_sqlite.cursor()
            cur.execute("""
                SELECT
                    id,
                    TRIM(CAST(COALESCE(codigo_interno, '') AS TEXT)),
                    TRIM(COALESCE(denominacion, '')),
                    TRIM(COALESCE(NULLIF(estado_conservacion, ''), estado, '')),
                    TRIM(COALESCE(marca, '')),
                    TRIM(COALESCE(modelo, '')),
                    TRIM(COALESCE(tipo, '')),
                    TRIM(COALESCE(serie, '')),
                    TRIM(COALESCE(color, '')),
                    TRIM(COALESCE(dimension, '')),
                    TRIM(COALESCE(observacion, ''))
                FROM assets
            """)
            by_id, by_ci = {}, {}
            for row_a in cur.fetchall() or []:
                a_id, a_ci = row_a[0], row_a[1]
                vals_a = row_a[2:]
                if a_id is not None:
                    by_id[a_id] = vals_a
                if a_ci:
                    by_ci[a_ci] = vals_a

            cur.execute("""
                SELECT
                    ir.asset_id,
                    COALESCE(NULLIF(TRIM(CAST(ir.codigo_interno AS TEXT)), ''), CAST(ir.id AS TEXT)) AS CodInt,
                    COALESCE(ir.codigo_patrimonial, '') AS CodPat,
                    TRIM(COALESCE(ir.denominacion, '')),
                    TRIM(COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '')),
                    TRIM(COALESCE(ir.marca, '')),
                    TRIM(COALESCE(ir.modelo, '')),
                    TRIM(COALESCE(ir.tipo, '')),
                    TRIM(COALESCE(ir.serie, '')),
                    TRIM(COALESCE(ir.color, '')),
                    TRIM(COALESCE(ir.dimension, '')),
                    TRIM(COALESCE(ir.observacion, ''))
                FROM inventory_records ir
                WHERE ir.deleted_at IS NULL
                ORDER BY CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER)
            """)
            etiquetas = ("Denom.", "Estado", "Marca", "Modelo", "Tipo", "Serie", "Color", "Dim.", "Obs.")
            out = []
            for row_ir in cur.fetchall() or []:
                aid, ci, cp = row_ir[0], row_ir[1], row_ir[2]
                vals_ir = row_ir[3:]
                vals_a = by_id.get(aid) if aid in by_id else by_ci.get(ci)
                if vals_a is None:
                    continue
                diffs = [etiquetas[i] for i in range(9) if vals_ir[i] != vals_a[i]]
                if diffs:
                    out.append((ci, cp, vals_ir[0], f"CORREGIDO ({' '.join(diffs)})", *vals_ir[1:]))
                    out.append((ci, cp, vals_a[0], "ORIGINAL (assets)", *vals_a[1:]))
            return out
        except Error as e:
            print("Error selecting mostrar datos: " + str(e))
            return []
        finally:
            if cur:
                cur.close()
            if conn_sqlite:
                conn_sqlite.close()

    if valor == 1: #Bienes ubicados
        sql_sqlite = f"""SELECT CodInt, CodPat, DenBien, Marca, Modelo, Serie, Color, Tipo, Dimension, Estado, personal.local||' - '||personal.area||' - '||personal.oficina AS Ubicacion 
            FROM bienes
            LEFT JOIN personal ON personal.Acta = bienes.Inv 
            WHERE Inv <> "" ORDER BY CodInt
                    """
    elif valor == 2: # Bienes de otras entidades
        sql_sqlite = f"""SELECT CodPat, denBienA, personal.local ||" - "|| personal.area ||" - "|| personal.oficina AS Ubicacion, estado, afectante 
                    FROM bienesAfec INNER JOIN personal ON personal.Acta=bienesAfec.acta ORDER BY (denBienA)
                    """
    elif valor == 4: # Bienes para actualización de valor neto
        sql_sqlite = f"""SELECT CodInt, CodPat, DenBien, CtaCont, DenCta, NroDocAdq, FechAdq, printf("%.2f", ValAdq) AS ValorAdq, printf("%.2f", DepAcum) AS DepAcum, printf("%.2f", ValNeto) AS ValNeto FROM bienes WHERE bienes.Inv <> '' AND ValNeto = 1
                    """
    elif valor == 5: # Bienes en desuso o depositos
        sql_sqlite = f"""SELECT CodInt, CodPat, DenBien, personal.local ||" - "|| personal.area ||" - "|| personal.oficina AS Ubicacion, Estado, Marca, Modelo, Serie, Color, Situacion
                    FROM bienes INNER JOIN personal ON personal.Acta=bienes.Inv WHERE bienes.Situacion = 'D' 
                    """
    elif valor == 6: # Bienes afectados en uso o prestamo
        sql_sqlite = """
            SELECT
                COALESCE(CAST(item AS TEXT), '') AS CodInt,
                COALESCE(CodPat, '') AS CodPat,
                COALESCE(denBienA, '') AS DenBien,
                COALESCE(estado, '') AS Estado,
                COALESCE(marca, '') AS Marca,
                COALESCE(modelo, '') AS Modelo,
                COALESCE(serie, '') AS Serie,
                COALESCE(tipo, '') AS Color,
                COALESCE(afectante, '') AS Afectante
            FROM bienesAfec
            ORDER BY afectante, denBienA
        """
    elif valor == 7: # Bienes Faltantes
        sql_sqlite =f"""SELECT CodInt, CodPat, DenBien, Marca, Modelo, Serie, Color, Tipo, Dimension, Estado, personal.local ||" - "|| personal.area ||" - "|| personal.oficina AS UltUbicacion
                    FROM bienes INNER JOIN personal ON personal.Acta=bienes.ActaAnt WHERE bienes.Inv = '' ORDER BY CodInt
                    """
    elif valor == 8: # Bienes Sobrantes
        sql_sqlite =f"""SELECT local ||" - "|| area ||" - "|| oficina AS Ubicacion, den, estado, marca, modelo, serie, tipo, color, dim FROM sobrantes
                    """
    elif valor == 9: # Bienes dados de bajo sin disposición
        sql_sqlite =f"""SELECT CodInt, CodPat, DenBien, local ||" - "|| area ||" - "|| oficina AS Ubicacion, Estado, Marca, Modelo, Serie, Color, Tipo, Resolucion FROM baja INNER JOIN personal ON personal.Acta = baja.Inv
                    """
    elif valor == 10: # Conciliacion de Inventario
        sql_sqlite = """
            SELECT
                SUBSTR(COALESCE(cuenta_contable, ''), 1, 4) AS Cuenta,
                COALESCE(cuenta_contable, '') AS CtaCont,
                COALESCE(denominacion_cuenta, '') AS DenCta,
                printf("%.2f", COALESCE(SUM(COALESCE(val_adq, 0)), 0)) AS ValorPat,
                COUNT(*) AS CantPat,
                printf("%.2f", COALESCE(SUM(CASE WHEN COALESCE(inventariado, 0) = 1 AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0') THEN COALESCE(val_adq, 0) ELSE 0 END), 0)) AS SumaValAdq,
                SUM(CASE WHEN COALESCE(inventariado, 0) = 1 AND COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') NOT IN ('', '0') THEN 1 ELSE 0 END) AS CuentaBInv,
                printf("%.2f", COALESCE(SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN COALESCE(val_adq, 0) ELSE 0 END), 0)) AS SumaFalt,
                SUM(CASE WHEN COALESCE(inventariado, 0) = 0 OR COALESCE(CAST(codigo_ubicacion_final AS TEXT), '') IN ('', '0') THEN 1 ELSE 0 END) AS CuentaFalt
            FROM inventory_records
            GROUP BY COALESCE(cuenta_contable, '');
        """
        
    elif valor == 11: # Bienes que requieren actualización tecnica (comparando assets vs inventory_records)
        sql_sqlite = """
            WITH diff_pairs AS (
                SELECT
                    CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER) AS cod_ord,
                    COALESCE(ir.codigo_interno, CAST(ir.id AS TEXT)) AS CodInt,
                    COALESCE(ir.codigo_patrimonial, '') AS CodPat,
                    COALESCE(ir.denominacion, '') AS ir_den,
                    COALESCE(a.denominacion, '') AS a_den,
                    COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '') AS ir_est,
                    COALESCE(NULLIF(a.estado_conservacion, ''), a.estado, '') AS a_est,
                    COALESCE(ir.marca, '') AS ir_marca,
                    COALESCE(a.marca, '') AS a_marca,
                    COALESCE(ir.modelo, '') AS ir_modelo,
                    COALESCE(a.modelo, '') AS a_modelo,
                    COALESCE(ir.tipo, '') AS ir_tipo,
                    COALESCE(a.tipo, '') AS a_tipo,
                    COALESCE(ir.serie, '') AS ir_serie,
                    COALESCE(a.serie, '') AS a_serie,
                    COALESCE(ir.color, '') AS ir_color,
                    COALESCE(a.color, '') AS a_color,
                    COALESCE(ir.dimension, '') AS ir_dim,
                    COALESCE(a.dimension, '') AS a_dim,
                    COALESCE(ir.observacion, '') AS ir_obs,
                    COALESCE(a.observacion, '') AS a_obs,
                    TRIM(
                        (CASE WHEN TRIM(COALESCE(ir.denominacion, '')) <> TRIM(COALESCE(a.denominacion, '')) THEN 'Denom. ' ELSE '' END) ||
                        (CASE WHEN TRIM(COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '')) <> TRIM(COALESCE(NULLIF(a.estado_conservacion, ''), a.estado, '')) THEN 'Estado ' ELSE '' END) ||
                        (CASE WHEN TRIM(COALESCE(ir.marca, '')) <> TRIM(COALESCE(a.marca, '')) THEN 'Marca ' ELSE '' END) ||
                        (CASE WHEN TRIM(COALESCE(ir.modelo, '')) <> TRIM(COALESCE(a.modelo, '')) THEN 'Modelo ' ELSE '' END) ||
                        (CASE WHEN TRIM(COALESCE(ir.tipo, '')) <> TRIM(COALESCE(a.tipo, '')) THEN 'Tipo ' ELSE '' END) ||
                        (CASE WHEN TRIM(COALESCE(ir.serie, '')) <> TRIM(COALESCE(a.serie, '')) THEN 'Serie ' ELSE '' END) ||
                        (CASE WHEN TRIM(COALESCE(ir.color, '')) <> TRIM(COALESCE(a.color, '')) THEN 'Color ' ELSE '' END) ||
                        (CASE WHEN TRIM(COALESCE(ir.dimension, '')) <> TRIM(COALESCE(a.dimension, '')) THEN 'Dim. ' ELSE '' END) ||
                        (CASE WHEN TRIM(COALESCE(ir.observacion, '')) <> TRIM(COALESCE(a.observacion, '')) THEN 'Obs.' ELSE '' END)
                    ) AS campos_cambiados
                FROM inventory_records ir
                INNER JOIN assets a
                    ON a.id = ir.asset_id OR (
                        COALESCE(TRIM(CAST(a.codigo_interno AS TEXT)), '') <> ''
                        AND TRIM(CAST(a.codigo_interno AS TEXT)) = TRIM(CAST(ir.codigo_interno AS TEXT))
                    )
                WHERE TRIM(COALESCE(ir.denominacion, '')) <> TRIM(COALESCE(a.denominacion, ''))
                   OR TRIM(COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '')) <> TRIM(COALESCE(NULLIF(a.estado_conservacion, ''), a.estado, ''))
                   OR TRIM(COALESCE(ir.marca, '')) <> TRIM(COALESCE(a.marca, ''))
                   OR TRIM(COALESCE(ir.modelo, '')) <> TRIM(COALESCE(a.modelo, ''))
                   OR TRIM(COALESCE(ir.tipo, '')) <> TRIM(COALESCE(a.tipo, ''))
                   OR TRIM(COALESCE(ir.serie, '')) <> TRIM(COALESCE(a.serie, ''))
                   OR TRIM(COALESCE(ir.color, '')) <> TRIM(COALESCE(a.color, ''))
                   OR TRIM(COALESCE(ir.dimension, '')) <> TRIM(COALESCE(a.dimension, ''))
                   OR TRIM(COALESCE(ir.observacion, '')) <> TRIM(COALESCE(a.observacion, ''))
            )
            SELECT
                CodInt,
                CodPat,
                ir_den,
                CASE WHEN ord_fila = 1 THEN 'CORREGIDO (' || campos_cambiados || ')' ELSE 'ORIGINAL (assets)' END,
                ir_est, ir_marca, ir_modelo, ir_tipo, ir_serie, ir_color, ir_dim, ir_obs
            FROM (
                SELECT 1 AS ord_fila, * FROM diff_pairs
                UNION ALL
                SELECT 2 AS ord_fila, cod_ord, CodInt, CodPat, a_den, a_den, a_est, a_est, a_marca, a_marca, a_modelo, a_modelo, a_tipo, a_tipo, a_serie, a_serie, a_color, a_color, a_dim, a_dim, a_obs, a_obs, 'ORIGINAL' AS campos_cambiados
                FROM diff_pairs
            )
            ORDER BY cod_ord ASC, ord_fila ASC
        """
    elif valor == 12: # Ubicados
        sql_sqlite =f""" SELECT CodInt, CodPat, DenBien, CtaCont, DenCta, NroDocAdq, FechAdq, printf("%,.2f", ValAdq) FROM bienes WHERE Inv <> "" ORDER BY CtaCont, NroDocAdq, CodInt """

    elif valor == 13: # Faltantes
        sql_sqlite =f""" SELECT CodInt, CodPat, DenBien, CtaCont, DenCta, NroDocAdq, FechAdq, printf("%,.2f", ValAdq) FROM bienes WHERE Inv = "" ORDER BY CtaCont, NroDocAdq, CodInt """

    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def rep_vehiculos():
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT vehiculos.CodInt, bienes.Inv, personal.local||' - '||personal.area||' - '||personal.local AS Ubicacion, 
                Entidad, vehiculos.CodPat, vehiculos.DenBien, vehiculos.NroPlaca, Carroceria, vehiculos.Marca, 
                vehiculos.Modelo, Categoria, vehiculos.NroChasis, vehiculos.NroEjes, vehiculos.NroMotor, 
                vehiculos.NroSerie, vehiculos.AFab, vehiculos.Color, Combustible, Transm, Cilindrada, Kilometraje, NroTarjVehi
            FROM vehiculos
            LEFT JOIN bienes ON bienes.CodInt = vehiculos.CodInt 
            LEFT JOIN personal ON personal.Acta = bienes.Inv
            """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting rep_vehiculos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def registrar_vehiculo(codigo, data):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""UPDATE vehiculos SET
                        SistMotor=?, SistFrenos=?, SistRefri=?, SistElect=?, SistTrans=?, SistDirec=?, SistSusp=?,
                        Crreria=?, Accesorios=?, OtrCarac=?, Apreciacion=?
                        WHERE CodPat = '{codigo}' OR CodInt = '{codigo}' """
    try: 
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, data)
        conn_sqlite.commit()
    except Error as e:
        print("Error al ingresar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def selec_vehiculos(codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT SistMotor, SistFrenos, SistRefri, SistElect, SistTrans, SistDirec, SistSusp,
                        Crreria, Accesorios, OtrCarac, Apreciacion FROM vehiculos WHERE CodPat = '{codigo}' OR CodInt = '{codigo}' """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def selec_vehiculos_tab1(codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT Entidad, DenBien, NroPlaca, Carroceria, Marca, Modelo, Categoria, NroChasis, NroEjes,
            NroMotor, NroSerie, AFab, Color, Combustible, Transm, Cilindrada, Kilometraje,
            NroTarjVehi FROM vehiculos WHERE CodPat = '{codigo}' OR CodInt = '{codigo}' """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()
        
def actualizar_vehiculo(codigo, data):
    conn_sqlite = iniciar_conexion_sqlite()
    codigo_str = str(codigo).strip()
    sql_sqlite = """
        UPDATE vehiculos SET 
            Entidad=?, DenBien=?, NroPlaca=?, Carroceria=?, Marca=?, Modelo=?, Categoria=?, NroChasis=?, NroEjes=?,
            NroMotor=?, NroSerie=?, AFab=?, Color=?, Combustible=?, Transm=?, Cilindrada=?, Kilometraje=?,
            NroTarjVehi=?
        WHERE CodPat = ? OR CAST(CodInt AS TEXT) = ?
    """
    try: 
        cur = conn_sqlite.cursor()
        params = list(data) + [codigo_str, codigo_str]
        cur.execute(sql_sqlite, params)
        if cur.rowcount == 0:
            # Si aún no existía en la tabla vehiculos, lo creamos buscando su CodInt/CodPat desde bienes
            cur.execute(
                "SELECT CodInt, CodPat FROM bienes WHERE CodPat = ? OR CAST(CodInt AS TEXT) = ? LIMIT 1",
                (codigo_str, codigo_str),
            )
            b_row = cur.fetchone()
            cod_int_val = b_row[0] if b_row else codigo_str
            cod_pat_val = b_row[1] if b_row else codigo_str
            cur.execute("""
                INSERT OR REPLACE INTO vehiculos (
                    CodInt, CodPat, Entidad, DenBien, NroPlaca, Carroceria, Marca, Modelo,
                    Categoria, NroChasis, NroEjes, NroMotor, NroSerie, AFab, Color,
                    Combustible, Transm, Cilindrada, Kilometraje, NroTarjVehi
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, [cod_int_val, cod_pat_val] + list(data))
        mirror_vehiculo(cur, codigo_str, data)
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error al ingresar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()
    
def detalle_analisis(valor, criterio):
    conn_sqlite = iniciar_conexion_sqlite()
    criterio_str = str(criterio or "").strip()
    estado_expr = """
        CASE 
            WHEN COALESCE(TRIM(Inv), '') NOT IN ('', '0') THEN 
                (CASE 
                    WHEN TRIM(CAST(Inv AS TEXT)) = TRIM(CAST(ActaAnt AS TEXT)) THEN '✅ Inventariado' 
                    ELSE '✅ Reubicado [' || Inv || ']' 
                END)
            ELSE '⚠️ Faltante' 
        END AS EstadoInv
    """
    if valor == 1:
        sql_sqlite = f"""
            SELECT CodInt, {estado_expr}, CodPat, DenBien, Estado, Dimension, Marca, Modelo, Serie, Color, printf("%.2f", ValAdq) AS ValorAdq, Obs 
            FROM bienes WHERE TRIM(CAST(ActaAnt AS TEXT)) = ? ORDER BY (DenBien)
        """
    elif valor == 2:
        sql_sqlite = f"""
            SELECT CtaCont, CodInt, {estado_expr}, CodPat, DenBien, FechAdq, NroDocAdq, printf("%.2f", ValAdq) AS ValorAdq 
            FROM bienes WHERE TRIM(CAST(CtaCont AS TEXT)) = ? ORDER BY (DenBien)
        """
    elif valor == 3:
        sql_sqlite = f"""
            SELECT CodInt, {estado_expr}, CodPat, DenBien, Estado, Dimension, Marca, Modelo, Serie, Color, printf("%.2f", ValAdq) AS ValorAdq, Obs 
            FROM bienes WHERE TRIM(CAST(DenBien AS TEXT)) = ? ORDER BY (DenBien)
        """
    elif valor == 4:
        estado_expr_usr = """
            CASE 
                WHEN COALESCE(TRIM(bienes.Inv), '') NOT IN ('', '0') THEN 
                    (CASE 
                        WHEN TRIM(CAST(bienes.Inv AS TEXT)) = TRIM(CAST(bienes.ActaAnt AS TEXT)) THEN '✅ Inventariado' 
                        ELSE '✅ Reubicado [' || bienes.Inv || ']' 
                    END)
                ELSE '⚠️ Faltante' 
            END AS EstadoInv
        """
        sql_sqlite = f"""  
            SELECT bienes.CodInt, {estado_expr_usr}, bienes.CodPat, bienes.DenBien, bienes.Estado, bienes.Dimension, bienes.Marca, bienes.Modelo, bienes.Serie, bienes.Color, printf("%.2f", bienes.ValAdq) AS ValorAdq, bienes.Obs
            FROM bienes
            JOIN personal ON bienes.ActaAnt = personal.Acta
            WHERE TRIM(COALESCE(nombre, '') || ' ' || COALESCE(apellidoPat, '') || ' ' || COALESCE(apellidoMat, '')) = ?
            ORDER BY (bienes.DenBien)
        """

    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (criterio_str,))
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def detalle_analisis_crit(valor, criterio, buscar):
    conn_sqlite = iniciar_conexion_sqlite()
    estado_expr = """
        CASE 
            WHEN COALESCE(TRIM(Inv), '') NOT IN ('', '0') THEN 
                (CASE 
                    WHEN TRIM(CAST(Inv AS TEXT)) = TRIM(CAST(ActaAnt AS TEXT)) THEN '✅ Inventariado' 
                    ELSE '✅ Reubicado [' || Inv || ']' 
                END)
            ELSE '⚠️ Faltante' 
        END AS EstadoInv
    """
    criterio_col = str(criterio or "").strip().replace('"', '')
    if valor == 1:
        sql_sqlite = f"""SELECT CtaCont, CodInt, {estado_expr}, CodPat, DenBien, FechAdq, NroDocAdq, printf("%.2f", ValAdq) AS ValorAdq FROM bienes WHERE "{criterio_col}" = ? ORDER BY (DenBien) """
    elif valor == 2:
        sql_sqlite = f"""SELECT CodInt, {estado_expr}, CodPat, DenBien, Estado, Dimension, Marca, Modelo, Serie, Color, printf("%.2f", ValAdq) AS ValorAdq, Obs FROM bienes WHERE "{criterio_col}" = ? ORDER BY (DenBien) """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (str(buscar or "").strip(),))
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def cambio_detalles(codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT * FROM bienes WHERE CodInt = {codigo} """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchone()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def insertar_tabla2(row):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" INSERT INTO cambios_det (CodInt, ActaAnt, Inv, CodPat, DenBien, NroDocAdq, FechAdq, ValAdq, DepAcum, ValNeto, CtaCont,      
                                        DenCta, Estado, Marca, Modelo, Tipo, Color, Serie, Dimension, Placa, NroMotor,
                                        NroChasis, Matricula, AñoFab, Nota, Obs, FechInv, Otros, Situacion, Inventariador, Equipo)
                                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                                                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                                                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
    try: 
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, row)
        conn_sqlite.commit()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def ficha_levantamiento(acta):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f"""SELECT 1 as sort_index, ROW_NUMBER() OVER(ORDER BY CodInt) Num, CodInt, CodPat, DenBien, Marca, Modelo, Tipo, Color, Serie, Dimension, Otros,
                    Situacion, Estado, Obs, COALESCE(Nota, '') AS Nota FROM bienes WHERE Inv = '{acta}'
            UNION
                SELECT 2 as sort_index, "", "-SOBRANTES-", "", "", "", "", "", "", "", "", "", "", "", "", ""
            UNION
                SELECT 3 as sort_index, ROW_NUMBER() OVER(ORDER BY den) Num, '', '', den, marca, modelo, tipo, color, serie, dim, otros, situacion, 
                    estado, obs, COALESCE(nota, '') AS Nota FROM sobrantes WHERE acta = '{acta}'
            ORDER BY sort_index, Num
            """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def analisis_ficha(acta):
    conn_sqlite = iniciar_conexion_sqlite()
    acta_s = str(acta or "").strip()
    sql_sqlite = """
        SELECT
            COUNT(*) AS CantBienes,
            SUM(CASE WHEN UPPER(TRIM(COALESCE(Estado,''))) IN ('N','NUEVO') THEN 1 ELSE 0 END) AS Nuevos,
            SUM(CASE WHEN UPPER(TRIM(COALESCE(Estado,''))) IN ('B','BUENO') THEN 1 ELSE 0 END) AS Buenos,
            SUM(CASE WHEN UPPER(TRIM(COALESCE(Estado,''))) IN ('R','REGULAR') THEN 1 ELSE 0 END) AS Regulares,
            SUM(CASE WHEN UPPER(TRIM(COALESCE(Estado,''))) IN ('M','MALO','C','X','CHATARRA','A','Y','RAEE') THEN 1 ELSE 0 END) AS Malos,
            SUM(CASE WHEN UPPER(TRIM(COALESCE(Situacion,''))) IN ('U','USO','EN USO') THEN 1 ELSE 0 END) AS En_uso,
            SUM(CASE WHEN UPPER(TRIM(COALESCE(Situacion,''))) IN ('D','DESUSO','EN DESUSO') THEN 1 ELSE 0 END) AS En_desuso,
            (SELECT COUNT(*) FROM bienes WHERE TRIM(COALESCE(ActaAnt,'')) = ?) AS Inv_anterior,
            SUM(CASE WHEN TRIM(COALESCE(ActaAnt,'')) <> ? THEN 1 ELSE 0 END) AS Inv_de_otras_areas,
            (SELECT COUNT(*) FROM bienes WHERE TRIM(COALESCE(ActaAnt,'')) = ? AND TRIM(COALESCE(Inv,'')) <> '' AND TRIM(COALESCE(Inv,'')) <> ?) AS Inv_en_otras_areas,
            (SELECT COUNT(*) FROM bienes WHERE TRIM(COALESCE(ActaAnt,'')) = ? AND TRIM(COALESCE(Inv,'')) = '') AS Faltantes,
            (SELECT COUNT(*) FROM sobrantes WHERE TRIM(COALESCE(CAST(acta AS TEXT),'')) = ?) AS Sobrantes,
            COUNT(*) AS CantInv,
            SUM(CASE WHEN UPPER(TRIM(COALESCE(Estado,''))) IN ('N','NUEVO','B','BUENO','R','REGULAR','M','MALO','C','X','CHATARRA','A','Y','RAEE') THEN 1 ELSE 0 END) AS TotalEstado,
            SUM(CASE WHEN UPPER(TRIM(COALESCE(Situacion,''))) IN ('U','USO','EN USO','D','DESUSO','EN DESUSO') THEN 1 ELSE 0 END) AS TotalSituacion,
            SUM(CASE WHEN TRIM(COALESCE(Estado,'')) = '' THEN 1 ELSE 0 END) AS SinEstado,
            SUM(CASE WHEN TRIM(COALESCE(Situacion,'')) = '' THEN 1 ELSE 0 END) AS SinSituacion
        FROM bienes WHERE TRIM(COALESCE(Inv,'')) = ?
    """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (acta_s, acta_s, acta_s, acta_s, acta_s, acta_s, acta_s))
        row = cur.fetchone()
        if not row:
            return (0,) * 17
        return tuple(int(v or 0) for v in row)
    except Error as e:
        print("Error selecting analisis_ficha: " + str(e))
        return (0,) * 17
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()


def listar_fichas_centro() -> list[dict]:
    """
    Retorna el catálogo completo de fichas/oficinas con sus estadísticas consolidadas
    (bienes ubicados, sobrantes, faltantes, desuso, estados, equipo, inventariador y custodia OCP)
    en una sola pasada rápida O(N) para el Centro de Generación de Fichas.
    """
    conn = iniciar_conexion_sqlite()
    if not conn:
        return []
    try:
        cur = conn.cursor()

        # 1. Cargar mapa de ubicaciones / fichas desde locations + personnel
        cur.execute("""
            SELECT
                COALESCE(NULLIF(TRIM(CAST(l.codigo_ubicacion AS TEXT)), ''), CAST(l.id AS TEXT)) AS acta,
                COALESCE(l.local, '') AS local,
                COALESCE(l.area, '') AS area,
                COALESCE(l.oficina, p.oficina, '') AS oficina,
                COALESCE(p.codigo_personal, l.codigo_personal, '') AS dni,
                TRIM(
                    COALESCE(p.nombres, '') || ' ' ||
                    COALESCE(p.apellidos, '') || ' ' ||
                    COALESCE(p.apellido_mat, '')
                ) AS responsable,
                COALESCE(NULLIF(TRIM(l.team_id), ''), '') AS equipo
            FROM locations l
            LEFT JOIN personnel p ON TRIM(CAST(l.codigo_personal AS TEXT)) = TRIM(CAST(p.codigo_personal AS TEXT))
            WHERE COALESCE(l.deleted_at, '') = ''
        """)
        fichas_map = {}
        for acta, loc, area, ofi, dni, resp, eq in cur.fetchall():
            a_key = str(acta or "").strip()
            if not a_key:
                continue
            if a_key not in fichas_map:
                fichas_map[a_key] = {
                    "acta": a_key,
                    "local": str(loc or "").strip(),
                    "area": str(area or "").strip(),
                    "oficina": str(ofi or "").strip(),
                    "dni": str(dni or "").strip(),
                    "responsable": " ".join(str(resp or "").split()),
                    "equipo": str(eq or "").strip(),
                    "inventariador": "",
                    "cant_bienes": 0,
                    "cant_sobrantes": 0,
                    "cant_faltantes": 0,
                    "cant_bueno": 0,
                    "cant_regular": 0,
                    "cant_malo": 0,
                    "cant_uso": 0,
                    "cant_desuso": 0,
                    "tiene_tag_ocp": False,
                    "es_ocp": False,
                }

        # 2. Agregar estadísticas desde bienes en una sola pasada
        cur.execute("""
            SELECT
                TRIM(COALESCE(Inv, '')) AS inv,
                TRIM(COALESCE(ActaAnt, '')) AS acta_ant,
                UPPER(TRIM(COALESCE(Estado, ''))) AS est,
                UPPER(TRIM(COALESCE(Situacion, ''))) AS sit,
                TRIM(COALESCE(Nota, '')) AS nota,
                TRIM(COALESCE(Inventariador, '')) AS inv_user,
                TRIM(COALESCE(Equipo, '')) AS eq_b
            FROM bienes
        """)
        for inv, acta_ant, est, sit, nota, inv_user, eq_b in cur.fetchall():
            if inv:
                if inv not in fichas_map:
                    fichas_map[inv] = {
                        "acta": inv,
                        "local": "",
                        "area": "",
                        "oficina": f"Ficha {inv}",
                        "dni": "",
                        "responsable": "",
                        "equipo": eq_b,
                        "inventariador": inv_user,
                        "cant_bienes": 0,
                        "cant_sobrantes": 0,
                        "cant_faltantes": 0,
                        "cant_bueno": 0,
                        "cant_regular": 0,
                        "cant_malo": 0,
                        "cant_uso": 0,
                        "cant_desuso": 0,
                        "tiene_tag_ocp": False,
                        "es_ocp": False,
                    }
                f = fichas_map[inv]
                f["cant_bienes"] += 1
                if est in ("B", "BUENO", "N", "NUEVO"):
                    f["cant_bueno"] += 1
                elif est in ("R", "REGULAR"):
                    f["cant_regular"] += 1
                elif est in ("M", "MALO", "C", "X", "CHATARRA", "A", "Y", "RAEE"):
                    f["cant_malo"] += 1
                if sit in ("U", "USO", "EN USO"):
                    f["cant_uso"] += 1
                elif sit in ("D", "DESUSO", "EN DESUSO"):
                    f["cant_desuso"] += 1
                if "[OCP_DESUSO:" in nota.upper():
                    f["tiene_tag_ocp"] = True
                if inv_user and not f["inventariador"]:
                    f["inventariador"] = inv_user
                if eq_b and not f["equipo"]:
                    f["equipo"] = eq_b
            elif acta_ant and acta_ant in fichas_map:
                fichas_map[acta_ant]["cant_faltantes"] += 1

        # 3. Contar sobrantes por ficha
        try:
            cur.execute("""
                SELECT TRIM(COALESCE(CAST(acta AS TEXT), '')) AS act, COUNT(*),
                       MAX(CASE WHEN UPPER(COALESCE(nota, '')) LIKE '%[OCP_DESUSO:%' THEN 1 ELSE 0 END)
                FROM sobrantes
                GROUP BY TRIM(COALESCE(CAST(acta AS TEXT), ''))
            """)
            for act, cnt_s, has_tag in cur.fetchall():
                if not act:
                    continue
                if act in fichas_map:
                    fichas_map[act]["cant_sobrantes"] = int(cnt_s or 0)
                    if has_tag:
                        fichas_map[act]["tiene_tag_ocp"] = True
        except Exception:
            pass

        # 4. Detectar Custodia OCP y ordenar naturalmente por número de ficha
        ocp_kw = ("OCP", "UFCP", "CONTROL PATRIMONIAL", "ALMACEN PATRIMONIAL", "ALMACÉN PATRIMONIAL")
        resultado = []
        for f in fichas_map.values():
            ubi_u = f"{f['local']} {f['area']} {f['oficina']}".upper()
            f["es_ocp"] = bool(f["tiene_tag_ocp"] or any(k in ubi_u for k in ocp_kw))
            resultado.append(f)

        def _sort_key(item):
            a = item["acta"]
            return (0, int(a), a) if a.isdigit() else (1, 0, a)

        resultado.sort(key=_sort_key)
        return resultado
    except Exception as e:
        print(f"Error en listar_fichas_centro: {e}")
        return []
    finally:
        if conn:
            conn.close()

def select_inventariador(user):
    try:
        conn_sqlite = iniciar_conexion_sqlite()
        user_clean = str(user or "").strip()
        sql_sqlite = """
            SELECT
                COALESCE(NULLIF(TRIM(usuario), ''), NULLIF(TRIM(dni), CAST(id AS TEXT)), '') AS dni,
                COALESCE(NULLIF(TRIM(equipo_nombre), ''), TRIM(rol), '')
            FROM users
            WHERE UPPER(TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || CASE WHEN COALESCE(TRIM(apellido_mat), '') <> '' THEN ' ' || TRIM(apellido_mat) ELSE '' END)) = UPPER(?)
               OR UPPER(TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, ''))) = UPPER(?)
               OR UPPER(TRIM(usuario)) = UPPER(?)
            LIMIT 1
        """
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (user_clean, user_clean, user_clean))
        books = cur.fetchone()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def select_equipo(equi):
    try:
        conn_sqlite = iniciar_conexion_sqlite()
        equi_clean = str(equi or "").strip()
        sql_sqlite = """
            SELECT
                TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || CASE WHEN COALESCE(TRIM(apellido_mat), '') <> '' THEN ' ' || TRIM(apellido_mat) ELSE '' END) AS full_name,
                COALESCE(NULLIF(TRIM(usuario), ''), NULLIF(TRIM(dni), CAST(id AS TEXT)), '') AS dni,
                COALESCE(NULLIF(TRIM(equipo_nombre), ''), TRIM(rol), '') AS equipo
            FROM users
            WHERE UPPER(TRIM(COALESCE(equipo_nombre, ''))) = UPPER(?)
               OR UPPER(TRIM(CAST(rol AS TEXT))) = UPPER(?)
        """
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (equi_clean, equi_clean))
        books = cur.fetchall()
        if not books and equi_clean:
            # Intentar resolver desde la tabla teams (capturador_id y auxiliar_id -> users)
            cur.execute("""
                SELECT
                    TRIM(COALESCE(u.nombres, '') || ' ' || COALESCE(u.apellidos, '') || CASE WHEN COALESCE(TRIM(u.apellido_mat), '') <> '' THEN ' ' || TRIM(u.apellido_mat) ELSE '' END) AS full_name,
                    COALESCE(NULLIF(TRIM(u.usuario), ''), NULLIF(TRIM(u.dni), CAST(u.id AS TEXT)), '') AS dni,
                    COALESCE(t.nombre, CAST(t.id AS TEXT)) AS equipo
                FROM teams t
                JOIN users u ON u.id IN (t.capturador_id, t.auxiliar_id)
                WHERE TRIM(CAST(t.id AS TEXT)) = ? OR TRIM(UPPER(t.nombre)) = UPPER(?)
            """, (equi_clean, equi_clean))
            books = cur.fetchall()
        return books
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def obtener_inventariador_ficha(n_acta=None):
    """
    Resuelve (nombre, dni, equipo) del inventariador para una ficha:
    1. Desde el equipo asignado a la ubicación (personal.EquiInv -> usuarios / teams).
    2. Desde los bienes inventariados en esa ficha (inventory_records.inventariador_local / user_id).
    3. Desde el usuario con sesión activa en app_config (logged_user_name, logged_user_dni, logged_user_team).
    4. Desde el primer usuario registrado en `usuarios`.
    """
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        acta_str = str(n_acta or "").strip()

        # 1. Intentar por equipo asignado a la ubicación
        if acta_str:
            cur.execute("SELECT EquiInv FROM personal WHERE CAST(Acta AS TEXT) = ? LIMIT 1", (acta_str,))
            row_p = cur.fetchone()
            if row_p and row_p[0] and str(row_p[0]).strip():
                eq_rows = select_equipo(str(row_p[0]).strip())
                if eq_rows and len(eq_rows) > 0 and str(eq_rows[0][0] or "").strip():
                    return (
                        str(eq_rows[0][0] or "").strip(),
                        str(eq_rows[0][1] or "").strip(),
                        str(eq_rows[0][2] or "").strip(),
                    )

            # 2. Intentar desde los bienes inventariados en esa ficha (inventory_records)
            cur.execute("""
                SELECT
                    COALESCE(
                        NULLIF(TRIM(ir.inventariador_local), ''),
                        (SELECT TRIM(COALESCE(u.nombres, '') || ' ' || COALESCE(u.apellidos, '') || CASE WHEN COALESCE(TRIM(u.apellido_mat), '') <> '' THEN ' ' || TRIM(u.apellido_mat) ELSE '' END)
                         FROM users u WHERE u.id = ir.user_id)
                    ) AS inv_name,
                    (SELECT COALESCE(NULLIF(TRIM(u.usuario), ''), NULLIF(TRIM(u.dni), CAST(u.id AS TEXT)), '')
                     FROM users u
                     WHERE u.id = ir.user_id
                        OR UPPER(TRIM(COALESCE(u.nombres, '') || ' ' || COALESCE(u.apellidos, ''))) = UPPER(TRIM(ir.inventariador_local))
                     LIMIT 1) AS inv_dni,
                    COALESCE(
                        NULLIF(TRIM(ir.equipo_local), ''),
                        (SELECT COALESCE(u.rol, '') FROM users u WHERE u.id = ir.user_id LIMIT 1),
                        ''
                    ) AS inv_team
                FROM inventory_records ir
                WHERE (CAST(ir.codigo_ubicacion_final AS TEXT) = ? OR CAST(ir.codigo_ubicacion_inicial AS TEXT) = ?)
                  AND (COALESCE(TRIM(ir.inventariador_local), '') <> '' OR COALESCE(ir.user_id, 0) > 0)
                ORDER BY CASE WHEN CAST(ir.codigo_ubicacion_final AS TEXT) = ? THEN 0 ELSE 1 END,
                         ir.fecha_inventariado DESC
                LIMIT 1
            """, (acta_str, acta_str, acta_str))
            row_ir = cur.fetchone()
            if row_ir and row_ir[0] and str(row_ir[0]).strip():
                inv_name = str(row_ir[0]).strip()
                inv_dni = str(row_ir[1] or "").strip()
                inv_team = str(row_ir[2] or "").strip()
                if not inv_dni:
                    info_usr = select_inventariador(inv_name)
                    if info_usr:
                        inv_dni = str(info_usr[0] or "").strip()
                        inv_team = inv_team or str(info_usr[1] or "").strip()
                return (inv_name, inv_dni, inv_team)

        # 3. Intentar desde el usuario logueado en app_config (usando `usuario` de la tabla `users` como DNI)
        try:
            cur.execute("SELECT key, value FROM app_config WHERE key IN ('logged_user_name', 'logged_user_dni', 'logged_user_team')")
            cfg = {k: (v or "").strip() for k, v in cur.fetchall()}
            if cfg.get("logged_user_name"):
                nom_log = cfg.get("logged_user_name", "")
                dni_log = cfg.get("logged_user_dni", "")
                eq_log = cfg.get("logged_user_team", "")
                info_u = select_inventariador(nom_log)
                if info_u:
                    if info_u[0]:
                        dni_log = str(info_u[0]).strip()
                    if info_u[1] and not eq_log:
                        eq_log = str(info_u[1]).strip()
                return (nom_log, dni_log, eq_log)
        except Exception:
            pass

        # 4. Respaldo: primer usuario disponible directamente en la tabla `users` (usando `usuario` como DNI)
        cur.execute("""
            SELECT
                TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || CASE WHEN COALESCE(TRIM(apellido_mat), '') <> '' THEN ' ' || TRIM(apellido_mat) ELSE '' END) AS name,
                COALESCE(NULLIF(TRIM(usuario), ''), NULLIF(TRIM(dni), CAST(id AS TEXT)), ''),
                COALESCE(TRIM(rol), '')
            FROM users
            WHERE COALESCE(TRIM(nombres), '') <> '' OR COALESCE(TRIM(apellidos), '') <> ''
            LIMIT 1
        """)
        row_u = cur.fetchone()
        if row_u:
            return (
                str(row_u[0] or "").strip(),
                str(row_u[1] or "").strip(),
                str(row_u[2] or "").strip(),
            )
    except Exception as e:
        print("Error en obtener_inventariador_ficha: " + str(e))
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()
    return ("", "", "")


def listar_usuarios_inventariadores():
    """
    Devuelve todos los usuarios directamente desde la tabla `users` como lista de diccionarios
    (tomando la columna `usuario` como el DNI del inventariador):
    [{"id": int, "nombre": str, "dni": str, "equipo": str, "usuario": str}, ...]
    """
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute("""
            SELECT
                id,
                TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || CASE WHEN COALESCE(TRIM(apellido_mat), '') <> '' THEN ' ' || TRIM(apellido_mat) ELSE '' END) AS nombre_completo,
                COALESCE(NULLIF(TRIM(usuario), ''), NULLIF(TRIM(dni), CAST(id AS TEXT)), '') AS dni,
                COALESCE(NULLIF(TRIM(equipo_nombre), ''), TRIM(rol), '') AS equipo,
                COALESCE(TRIM(usuario), '') AS usuario
            FROM users
            WHERE COALESCE(TRIM(nombres), '') <> '' OR COALESCE(TRIM(apellidos), '') <> '' OR COALESCE(TRIM(usuario), '') <> ''
            ORDER BY id ASC
        """)
        rows = cur.fetchall()
        resultado = []
        for r in rows:
            nom = str(r[1] or r[4] or "").strip()
            if not nom:
                continue
            resultado.append({
                "id": r[0],
                "nombre": nom,
                "dni": str(r[2] or "").strip(),
                "equipo": str(r[3] or "").strip(),
                "usuario": str(r[4] or "").strip(),
            })
        return resultado
    except Exception as e:
        print("Error en listar_usuarios_inventariadores: " + str(e))
        return []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def guardar_inventariadores_seleccionados(lista_inv):
    """
    Persiste la selección de inventariadores en `app_config` ('selected_inventariadores_json')
    y actualiza el DNI en la tabla `users` si fue editado por el usuario.
    """
    import json
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS app_config (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        limpios = []
        for item in (lista_inv or []):
            if not isinstance(item, dict):
                continue
            nom = str(item.get("nombre") or "").strip()
            if not nom:
                continue
            dni_val = str(item.get("dni") or "").strip()
            eq_val = str(item.get("equipo") or "").strip()
            uid = item.get("id")
            limpios.append({
                "id": uid,
                "nombre": nom,
                "dni": dni_val,
                "equipo": eq_val,
            })
            if dni_val and uid is not None:
                try:
                    cur.execute("UPDATE users SET dni = ? WHERE id = ?", (dni_val, uid))
                except Exception:
                    pass

        payload_json = json.dumps(limpios, ensure_ascii=False)
        cur.execute(
            "INSERT OR REPLACE INTO app_config (key, value) VALUES ('selected_inventariadores_json', ?)",
            (payload_json,),
        )
        conn_sqlite.commit()
        return True
    except Exception as e:
        print("Error en guardar_inventariadores_seleccionados: " + str(e))
        return False
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def obtener_inventariadores_seleccionados(n_acta=None, default_count=2):
    """
    Obtiene la lista de inventariadores seleccionados para la ficha.
    1. Si existe una selección guardada en `app_config` ('selected_inventariadores_json'), la devuelve
       (sincronizando DNIs actualizados desde `usuarios`).
    2. Si no hay selección previa, selecciona por defecto hasta `default_count` (estándar = 2)
       inventariadores de la tabla `users`, priorizando al inventariador principal de la ficha/sesión.
    """
    import json
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    guardados = []
    try:
        cur = conn_sqlite.cursor()
        cur.execute("SELECT value FROM app_config WHERE key = 'selected_inventariadores_json' LIMIT 1")
        row = cur.fetchone()
        if row and row[0]:
            parsed = json.loads(row[0])
            if isinstance(parsed, list) and len(parsed) > 0:
                guardados = [x for x in parsed if isinstance(x, dict) and str(x.get("nombre") or "").strip()]
    except Exception:
        guardados = []
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

    todos_users = listar_usuarios_inventariadores()
    mapa_por_nombre = {u["nombre"].upper(): u for u in todos_users}
    mapa_por_usuario = {u["usuario"].upper(): u for u in todos_users if u.get("usuario")}
    mapa_por_id = {str(u["id"]): u for u in todos_users if u.get("id") is not None}

    if guardados:
        for g in guardados:
            clave_nom = str(g.get("nombre") or "").strip().upper()
            u_match = (
                mapa_por_id.get(str(g.get("id")))
                or mapa_por_nombre.get(clave_nom)
                or mapa_por_usuario.get(clave_nom)
            )
            if u_match:
                # Siempre priorizar el DNI disponible en la tabla `users`
                if u_match.get("dni"):
                    g["dni"] = u_match["dni"]
                if u_match.get("equipo") and not g.get("equipo"):
                    g["equipo"] = u_match["equipo"]
                if g.get("id") is None:
                    g["id"] = u_match.get("id")
        return guardados

    # Construir selección estándar (por defecto 2 inventariadores según tabla users)
    seleccion = []
    nombres_vistos = set()

    nom_prin, dni_prin, eq_prin = obtener_inventariador_ficha(n_acta)
    if nom_prin:
        u_match = mapa_por_nombre.get(nom_prin.upper())
        seleccion.append({
            "id": u_match.get("id") if u_match else None,
            "nombre": nom_prin,
            "dni": dni_prin or (u_match.get("dni", "") if u_match else ""),
            "equipo": eq_prin or (u_match.get("equipo", "") if u_match else ""),
        })
        nombres_vistos.add(nom_prin.upper())

    for u in todos_users:
        if len(seleccion) >= default_count:
            break
        clave = u["nombre"].upper()
        if clave not in nombres_vistos:
            seleccion.append({
                "id": u.get("id"),
                "nombre": u["nombre"],
                "dni": u.get("dni", ""),
                "equipo": u.get("equipo", ""),
            })
            nombres_vistos.add(clave)

    return seleccion
        
def datos_iniciales():
    """Devuelve (id, entidad, periodo, fecha) desde la BD. Si la tabla datos esta vacia, lee config.ini."""
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = """ SELECT * FROM datos """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        books = cur.fetchone()
        if books and (books[1] or books[2]):
            return books
    except Error as e:
        print("Error selecting mostrar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

    # Respaldo: leer desde config.ini si la tabla datos esta vacia
    cfg_path = "config.ini"
    if os.path.exists(cfg_path):
        try:
            cfg = configparser.ConfigParser()
            cfg.read(cfg_path, encoding="utf-8")
            if "Settings" in cfg:
                ent = cfg["Settings"].get("entidad", "")
                per = cfg["Settings"].get("periodo", "")
                if ent or per:
                    return ("1", ent, per, "")
        except Exception:
            pass
    return ("1", "", "", "")

def actualizar_datos(codigo, data):
    """Guarda entidad, periodo y fecha. Usa INSERT OR REPLACE para manejar BD vacias.
    Tambien sincroniza config.ini para que label_gen pueda leerlo como respaldo."""
    entidad = str(data[0]) if len(data) > 0 else ""
    periodo = str(data[1]) if len(data) > 1 else ""
    fecha   = str(data[2]) if len(data) > 2 else ""

    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = """INSERT OR REPLACE INTO datos (id, entidad, periodo, fecha) VALUES (?, ?, ?, ?)"""
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (str(codigo), entidad, periodo, fecha))
        conn_sqlite.commit()
    except Error as e:
        print("Error al actualizar datos: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

    # Sincronizar config.ini como respaldo para label_gen
    cfg_path = "config.ini"
    try:
        cfg = configparser.ConfigParser()
        if os.path.exists(cfg_path):
            cfg.read(cfg_path, encoding="utf-8")
        if "Settings" not in cfg:
            cfg["Settings"] = {}
        cfg["Settings"]["entidad"] = entidad
        cfg["Settings"]["periodo"] = periodo
        with open(cfg_path, "w", encoding="utf-8") as f:
            cfg.write(f)
    except Exception as e:
        print(f"Advertencia: no se pudo sincronizar config.ini: {e}")

def datos_exif(codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    conn_sqlite.row_factory = sqlite3.Row  # Asegura que las filas sean accesibles como diccionarios
    sql_sqlite = f""" SELECT * FROM bienes WHERE CodInt = '{codigo}' OR CodPat = '{codigo}' """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        fila = cur.fetchone()  # Obtener una sola fila
        if fila:
            resultado = dict(fila)  # Convertir la fila a un diccionario
            return resultado
        else:
            return None  # O maneja el caso donde no hay resultados
    except sqlite3.Error as e:
        print("Error al seleccionar y mostrar datos: " + str(e))
        return None
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def datos_telefono(codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    conn_sqlite.row_factory = sqlite3.Row  # Asegura que las filas sean accesibles como diccionarios
    sql_sqlite = f""" SELECT CodInt, DenBien, personal.area||' - '||personal.local AS Ubicacion, Marca, Modelo, Serie, Color, Tipo, Dimension, Estado, Situacion FROM personal INNER JOIN bienes ON bienes.ActaAnt = personal.Acta WHERE CodPat = "{codigo}" OR CodInt = "{codigo}" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        fila = cur.fetchone()  # Obtener una sola fila
        if fila:
            resultado = dict(fila)  # Convertir la fila a un diccionario
            return resultado
        else:
            return None  # O maneja el caso donde no hay resultados
    except sqlite3.Error as e:
        print("Error al seleccionar y mostrar datos: " + str(e))
        return None
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def actualizar_detalles_app(id, data):
    conn_sqlite = iniciar_conexion_sqlite()
    id_str = str(id).strip()
    try:
        cur = conn_sqlite.cursor()
        mirror_detalles(cur, id_str, {
            "marca": data[0] if len(data) > 0 else "",
            "modelo": data[1] if len(data) > 1 else "",
            "serie": data[2] if len(data) > 2 else "",
            "tipo": data[3] if len(data) > 3 else "",
            "color": data[4] if len(data) > 4 else "",
            "dimension": data[5] if len(data) > 5 else "",
            "estado": data[6] if len(data) > 6 else "",
            "situacion": data[7] if len(data) > 7 else "",
        })
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def validar(cod):
    conn_sqlite = iniciar_conexion_sqlite()
    sql_sqlite = f""" SELECT * FROM bienes WHERE CodInt = {cod} OR CodPat = {cod} """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        data = cur.fetchone()
        if data:
            return data
        else:
            return 2
    except Error as e:
        print("Error selecting data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def registrar_en_inventario(codigo, data):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str = str(codigo).strip()
    try:
        cur = conn_sqlite.cursor()
        inv_val = data[0] if len(data) > 0 else ""
        fech_val = data[1] if len(data) > 1 else None
        inv_usr = data[2] if len(data) > 2 else ""
        equipo_val = data[3] if len(data) > 3 else ""
        mirror_inventario(
            cur,
            cod_str,
            inv_val,
            fech_inv=fech_val,
            inventariador=inv_usr,
            equipo=equipo_val,
        )
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error selecting: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def datos_ficha(ficha):
    conn_sqlite = iniciar_conexion_sqlite()  # Suponiendo que esta función maneja la conexión a la base de datos
    conn_sqlite.row_factory = sqlite3.Row  # Asegura que las filas sean accesibles como diccionarios

    sql_sqlite = f"""SELECT bienes.CodPat, bienes.CodInt, bienes.DenBien, personal.local, personal.area, 
                    personal.oficina, personal.nombre ||' '|| personal.apellidoPat ||' '|| personal.apellidoMat AS Responsable, 
                    bienes.Estado, bienes.Dimension, bienes.Marca, bienes.Modelo, bienes.Serie, bienes.Color, bienes.Tipo,
                    printf("%.2f", bienes.ValAdq) AS Valor, bienes.Obs, bienes.Otros, bienes.Situacion,
                    bienes.FechInv AS Fecha, bienes.Inventariador, bienes.Equipo
            FROM personal 
            INNER JOIN bienes ON bienes.ActaAnt = personal.Acta 
            WHERE bienes.Inv = "{ficha}" 
            ORDER BY bienes.FechInv"""

    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        filas = cur.fetchall()  # Obtener todas las filas

        if filas:
            # Crear una lista de bienes
            bienes = []
            for fila in filas:
                bien = dict(fila)
                bienes.append(bien)

            resultado = {"Bienes": bienes}
            return resultado
        else:
            return None  # Maneja el caso donde no hay resultados
    except sqlite3.Error as e:
        print("Error al seleccionar y mostrar datos: " + str(e))
        return None
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def datos_responsable(ficha):
    conn_sqlite = iniciar_conexion_sqlite()
    conn_sqlite.row_factory = sqlite3.Row
    sql_sqlite = f"""SELECT local, area, oficina, nombre ||' '|| apellidoPat ||' '|| apellidoMat AS fullName FROM personal WHERE Acta = "{ficha}" """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite)
        fila = cur.fetchone()
        if fila:
            resultado = dict(fila)
            return resultado
        else:
            return None
    except Error as e:
        print("Error showing personal: "+ str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def datos_codigo(codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    conn_sqlite.row_factory = sqlite3.Row
    cod_str = str(codigo).strip()
    sql_sqlite = """
        SELECT CodInt, CodPat, DenBien, 
               COALESCE(personal.local || ' ' || personal.area || ' ' || personal.oficina, '') AS Ubicacion,
               Marca, Modelo, Serie, Color, Tipo, Dimension, Estado, Situacion
        FROM bienes
        LEFT JOIN personal ON bienes.ActaAnt = personal.Acta
        WHERE CAST(bienes.CodInt AS TEXT) = ? OR bienes.CodPat = ?
    """
    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (cod_str, cod_str))
        fila = cur.fetchone()
        if fila:
            resultado = dict(fila)
            return resultado
        else:
            return None
    except Error as e:
        print("Error showing personal: "+ str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def update_codigo(codigo, data):
    conn_sqlite = iniciar_conexion_sqlite()
    cod_str = str(codigo).strip()
    try:
        cur = conn_sqlite.cursor()
        mirror_detalles(cur, cod_str, {
            "marca": data[0] if len(data) > 0 else "",
            "modelo": data[1] if len(data) > 1 else "",
            "serie": data[2] if len(data) > 2 else "",
            "color": data[3] if len(data) > 3 else "",
            "tipo": data[4] if len(data) > 4 else "",
            "dimension": data[5] if len(data) > 5 else "",
            "estado": data[6] if len(data) > 6 else "",
            "situacion": data[7] if len(data) > 7 else "",
        })
        conn_sqlite.commit()
        disparar_sincronizacion_background()
    except Error as e:
        print("Error updating data: " + str(e))
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def datos_combinados(ficha):
    conn_sqlite = iniciar_conexion_sqlite()
    conn_sqlite.row_factory = sqlite3.Row  # Asegura que las filas sean accesibles como diccionarios
    
    sql_sqlite = f"""
    SELECT 
        personal.local, 
        personal.area, 
        personal.oficina, 
        personal.nombre || ' ' || personal.apellidoPat || ' ' || personal.apellidoMat AS Responsable, 
        bienes.CodPat, 
        bienes.CodInt, 
        bienes.DenBien, 
        bienes.Estado, 
        bienes.Dimension, 
        bienes.Marca, 
        bienes.Modelo, 
        bienes.Serie, 
        bienes.Color, 
        bienes.Tipo, 
        printf("%.2f", bienes.ValAdq) AS Valor, 
        bienes.Obs, 
        bienes.Otros, 
        bienes.Situacion, 
        bienes.FechInv AS Fecha, 
        bienes.Inventariador, 
        bienes.Equipo
    FROM 
        bienes
    INNER JOIN 
        personal 
    ON 
        bienes.ActaAnt = personal.Acta 
    WHERE 
        bienes.Inv = ?
    ORDER BY 
        bienes.FechInv
    """

    try:
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (ficha,))
        filas = cur.fetchall()  # Obtener todas las filas

        if filas:
            # Crear una lista de bienes
            bienes = []
            for fila in filas:
                bien = dict(fila)
                bienes.append(bien)

            # Tomar los primeros datos de personal para el resultado final
            local = filas[0]['local']
            area = filas[0]['area']
            oficina = filas[0]['oficina']
            responsable = filas[0]['Responsable']

            resultado = {
                "Local": local,
                "Area": area,
                "Oficina": oficina,
                "Responsable": responsable,
                "Bienes": bienes
            }
            return resultado
        else:
            return None  # Maneja el caso donde no hay resultados
    except sqlite3.Error as e:
        print("Error al seleccionar y mostrar datos: " + str(e))
        return None
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def login_user_1(user, passw):
    try:
        conn_sqlite = iniciar_conexion_sqlite()
        sql_sqlite = """SELECT Nombres ||' '|| APat ||' '|| AMat AS name, equipo 
                FROM usuarios 
                WHERE usuario = ? AND password = ?"""
        cur = conn_sqlite.cursor()
        cur.execute(sql_sqlite, (user, passw))
        result = cur.fetchone()  # Usar fetchone ya que solo se espera un único resultado
        
        if result:
            response = {
                "Message": 1,
                "Usuario": result[0],  # nombre completo
                "Equipo": result[1]    # equipo
            }
        else:
            response = {
                "Message": 2
            }
        return response
    except Error as e:
        print(f"Error al seleccionar: {e}")
        return {"Message": "Error", "Details": str(e)}
    finally:
        if conn_sqlite:
            cur.close()
            conn_sqlite.close()

def save_assets(self, assets):
    cursor = self.db.connection.cursor()
    for asset in assets:
        cursor.execute("""
            INSERT OR REPLACE INTO assets(
                id,
                codigo_interno,
                codigo_patrimonial,
                denominacion,
                nro_doc_adq,
                fech_adq,
                val_adq,
                estado,
                situacion,
                estado_conservacion,
                marca,
                modelo,
                tipo,
                color,
                serie,
                dimension,
                placa,
                nro_motor,
                nro_chasis,
                matricula,
                anio,
                nota,
                observacion,
                otros,
                codigo_ubicacion,
                codigo_personal,
                created_at,
                updated_at,
                deleted_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            asset.get("id"),
            asset["codigo_interno"],
            asset["codigo_patrimonial"],
            asset["denominacion"],
            asset.get("nro_doc_adq"),
            asset.get("fech_adq"),
            asset.get("val_adq"),
            asset.get("estado"),
            asset.get("situacion"),
            asset["estado_conservacion"],
            asset.get("marca"),
            asset.get("modelo"),
            asset.get("tipo"),
            asset.get("color"),
            asset.get("serie"),
            asset.get("dimension"),
            asset.get("placa"),
            asset.get("nro_motor"),
            asset.get("nro_chasis"),
            asset.get("matricula"),
            asset.get("anio"),
            asset.get("nota"),
            asset.get("observacion"),
            asset.get("otros"),
            asset.get("codigo_ubicacion"),
            asset.get("codigo_personal"),
            asset.get("created_at"),
            asset.get("updated_at"),
            asset.get("deleted_at")
        ))

    self.db.connection.commit()

def save_locations(self, locations):
    cursor = self.db.connection.cursor()
    for location in locations:
        cursor.execute("""
            INSERT OR REPLACE INTO locations(
                id,
                codigo_ubicacion,
                local,
                area,
                oficina,
                piso,
                direccion,
                codigo_personal,
                created_at,
                updated_at,
                deleted_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            location.get("id"),
            location.get("codigo_ubicacion"),
            location.get("local"),
            location.get("area"),
            location.get("oficina"),
            location.get("piso"),
            location.get("direccion"),
            location.get("codigo_personal"),
            location.get("created_at"),
            location.get("updated_at"),
            location.get("deleted_at")
        ))

    self.db.connection.commit()

def save_personnel(self, personnel_list):
    cursor = self.db.connection.cursor()
    for person in personnel_list:
        cursor.execute("""
            INSERT OR REPLACE INTO personnel(
                id,
                codigo_personal,
                nombres,
                apellidos,
                cargo,
                oficina,
                telefono,
                email,
                estado,
                created_at,
                updated_at,
                deleted_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            person.get("id"),
            person["codigo_personal"],
            person["nombres"],
            person["apellidos"],
            person.get("cargo"),
            person.get("oficina"),
            person.get("telefono"),
            person.get("email"),
            person.get("estado", 1),
            person.get("created_at"),
            person.get("updated_at"),
            person.get("deleted_at")
        ))

    self.db.connection.commit()

def save_inventory_records(self, records):
    cursor = self.db.connection.cursor()
    for record in records:
        cursor.execute("""
            INSERT OR REPLACE INTO inventory_records(
                id,
                asset_id,
                codigo_interno,
                codigo_patrimonial,
                denominacion,
                marca,
                modelo,
                tipo,
                color,
                serie,
                dimension,
                otros,
                situacion,
                estado_conservacion,
                observacion,
                codigo_personal,
                codigo_ubicacion_inicial,
                codigo_ubicacion_final,
                user_id,
                foto_url,
                fecha_inventariado,
                inventariado,
                fecha_servidor,
                created_at,
                updated_at,
                deleted_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            record.get("id"),
            record["asset_id"],
            record["codigo_interno"],
            record["codigo_patrimonial"],
            record["denominacion"],
            record.get("marca"),
            record.get("modelo"),
            record.get("tipo"),
            record.get("color"),
            record.get("serie"),
            record.get("dimension"),
            record.get("otros"),
            record.get("situacion"),
            record["estado_conservacion"],
            record.get("observacion"),
            record.get("codigo_personal"),
            record.get("codigo_ubicacion_inicial"),
            record.get("codigo_ubicacion_final"),
            record["user_id"],
            record.get("foto_url"),
            record["fecha_inventariado"],
            record.get("inventariado", 0),
            record.get("fecha_servidor"),
            record.get("created_at"),
            record.get("updated_at"),
            record.get("deleted_at")
        ))

    self.db.connection.commit()

def save_surplus(self, surplus_list):
    cursor = self.db.connection.cursor()
    for item in surplus_list:
        cursor.execute("""
            INSERT OR REPLACE INTO surplus(
                id,
                codigo_ubicacion,
                codigo_personal,
                denominacion,
                marca,
                modelo,
                tipo,
                color,
                serie,
                dimension,
                otros,
                situacion,
                estado_conservacion,
                observacion,
                created_at,
                updated_at,
                deleted_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            item.get("id"),
            item.get("codigo_ubicacion"),
            item.get("codigo_personal"),
            item["denominacion"],
            item.get("marca"),
            item.get("modelo"),
            item.get("tipo"),
            item.get("color"),
            item.get("serie"),
            item.get("dimension"),
            item.get("otros"),
            item.get("situacion"),
            item.get("estado_conservacion"),
            item.get("observacion"),
            item.get("created_at"),
            item.get("updated_at"),
            item.get("deleted_at")
        ))

    self.db.connection.commit()

def obtener_id_inventory_record(codigo):
    conn_sqlite = iniciar_conexion_sqlite()
    codigo_str = str(codigo).strip()
    try:
        cur = conn_sqlite.cursor()
        cur.execute("""
            SELECT id 
            FROM inventory_records 
            WHERE codigo_patrimonial = ? OR CAST(codigo_interno AS TEXT) = ? 
            LIMIT 1
        """, (codigo_str, codigo_str))
        
        row = cur.fetchone()
        return row[0] if row else None
    except Exception as e:
        print(f"❌ Error al buscar ID en inventory_records: {e}")
        return None
    finally:
        conn_sqlite.close()


def registrar_inventario_local_pendiente(codigo, record_id, acta_destino, fecha,
                                         usuario, equipo, user_id):
    """Registra un inventario directamente sobre `inventory_records` y lo encola en `inventory_sync_outbox`."""
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        codigo_str = str(codigo).strip()
        cur.execute("""
            SELECT COALESCE(inventariado, 0) FROM inventory_records
            WHERE id = ? OR codigo_patrimonial = ? OR CAST(codigo_interno AS TEXT) = ?
            LIMIT 1
        """, (int(record_id or 0), codigo_str, codigo_str))
        row = cur.fetchone()
        if not row:
            raise ValueError("No se encontró el registro local de inventario.")
        if int(row[0] or 0) == 1:
            raise ValueError("El bien ya fue registrado localmente.")

        affected = mirror_inventario(
            cur,
            codigo_str,
            acta_destino,
            fech_inv=fecha,
            user_id=int(user_id or 1),
            inventariador=str(usuario or ""),
            equipo=str(equipo or ""),
        )
        if affected == 0:
            raise ValueError("No se pudo actualizar el registro en inventory_records.")

        guardar_ultima_ficha_inventariada(acta_destino, conn=conn_sqlite)
        conn_sqlite.commit()
        return {"success": True}
    except Exception as error:
        conn_sqlite.rollback()
        print(f"❌ Error al registrar el inventario localmente: {error}")
        return {"success": False, "message": str(error)}
    finally:
        conn_sqlite.close()


def sincronizar_inventarios_pendientes(api_client, limite=50):
    """Envía toda la cola local pendiente (inventario, detalles, sobrantes, ubicaciones, personal y fotos)."""
    return sincronizar_cola_completa(api_client, limite=limite)


def buscar_nombre_por_dni(dni):
    """Busca el nombre completo asociado a un DNI en `personnel` o `users`."""
    if not dni:
        return ""
    dni_str = str(dni).strip()
    conn_sqlite = iniciar_conexion_sqlite()
    try:
        cur = conn_sqlite.cursor()
        # 1. Buscar en personnel
        cur.execute("""
            SELECT TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || ' ' || COALESCE(apellido_mat, ''))
            FROM personnel
            WHERE TRIM(CAST(codigo_personal AS TEXT)) = ?
            LIMIT 1
        """, (dni_str,))
        row = cur.fetchone()
        if row and row[0] and str(row[0]).strip():
            return str(row[0]).strip()

        # 2. Buscar en users
        cur.execute("""
            SELECT TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, ''))
            FROM users
            WHERE TRIM(CAST(dni AS TEXT)) = ? OR UPPER(TRIM(usuario)) = UPPER(?)
            LIMIT 1
        """, (dni_str, dni_str))
        row_u = cur.fetchone()
        if row_u and row_u[0] and str(row_u[0]).strip():
            return str(row_u[0]).strip()

        return ""
    except Exception as e:
        print(f"[DB][WARN] Error en buscar_nombre_por_dni: {e}")
        return ""
    finally:
        if conn_sqlite:
            conn_sqlite.close()


_KEY_ULTIMA_FICHA = "ultima_ficha_inventariada"


def _ficha_existe_en_bd(cur, acta_str: str) -> bool:
    if not acta_str or acta_str == "0":
        return False
    try:
        if _tabla_existe(cur, "locations"):
            cur.execute(
                "SELECT 1 FROM locations WHERE TRIM(CAST(codigo_ubicacion AS TEXT)) = ? LIMIT 1",
                (acta_str,),
            )
            if cur.fetchone():
                return True
        if _tabla_existe(cur, "personal"):
            cur.execute(
                "SELECT 1 FROM personal WHERE TRIM(CAST(Acta AS TEXT)) = ? LIMIT 1",
                (acta_str,),
            )
            if cur.fetchone():
                return True
    except Exception:
        pass
    return False


def guardar_ultima_ficha_inventariada(acta, conn=None) -> bool:
    """
    Persiste en `app_config` (global por proyecto/BD) el número de la última ficha
    donde realmente se inventarió un bien o se registró un sobrante.
    """
    acta_str = str(acta or "").strip()
    if not acta_str or acta_str == "0":
        return False

    propia = conn is None
    conn_sqlite = iniciar_conexion_sqlite() if propia else conn
    cur = None
    try:
        cur = conn_sqlite.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS app_config (
                key TEXT PRIMARY KEY,
                value TEXT
            );
        """)
        cur.execute(
            "INSERT OR REPLACE INTO app_config (key, value) VALUES (?, ?)",
            (_KEY_ULTIMA_FICHA, acta_str),
        )
        if propia:
            conn_sqlite.commit()
        return True
    except Exception as e:
        print(f"[DB][WARN] No se pudo guardar última ficha inventariada '{acta_str}': {e}")
        return False
    finally:
        if cur:
            cur.close()
        if propia and conn_sqlite:
            conn_sqlite.close()


def obtener_ultima_ficha_inventariada() -> str:
    """
    Recupera de `app_config` la última ficha inventariada en la BD activa.
    Si aún no existe memoria guardada, consulta como respaldo el último bien
    inventariado o sobrante registrado en la base de datos.
    """
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn_sqlite.cursor()
        # 1. Leer memoria explícita en app_config (global del proyecto/BD)
        if _tabla_existe(cur, "app_config"):
            cur.execute("SELECT value FROM app_config WHERE key = ? LIMIT 1", (_KEY_ULTIMA_FICHA,))
            row = cur.fetchone()
            if row and row[0]:
                acta_mem = str(row[0]).strip()
                if _ficha_existe_en_bd(cur, acta_mem):
                    return acta_mem

        # 2. Respaldo automático: último bien inventariado o sobrante registrado
        candidatos = []
        if _tabla_existe(cur, "inventory_records"):
            cols_ir = {r[1] for r in cur.execute("PRAGMA table_info(inventory_records)").fetchall()}
            order_cols = []
            if "updated_at" in cols_ir:
                order_cols.append("COALESCE(updated_at, '')")
            if "fecha_inventariado" in cols_ir:
                order_cols.append("COALESCE(fecha_inventariado, '')")
            ts_expr = f"MAX({', '.join(order_cols)})" if len(order_cols) > 1 else (order_cols[0] if order_cols else "''")
            del_cond = "AND deleted_at IS NULL" if "deleted_at" in cols_ir else ""
            cur.execute(f"""
                SELECT TRIM(CAST(codigo_ubicacion_final AS TEXT)) AS acta,
                       {ts_expr} AS ts
                FROM inventory_records
                WHERE COALESCE(inventariado, 0) = 1
                  {del_cond}
                  AND TRIM(CAST(COALESCE(codigo_ubicacion_final, '') AS TEXT)) NOT IN ('', '0')
                ORDER BY ts DESC, id DESC
                LIMIT 1
            """)
            r_ir = cur.fetchone()
            if r_ir and r_ir[0]:
                candidatos.append((str(r_ir[1] or ""), str(r_ir[0]).strip()))

        if _tabla_existe(cur, "surplus"):
            cols_s = {r[1] for r in cur.execute("PRAGMA table_info(surplus)").fetchall()}
            ts_col = "COALESCE(updated_at, created_at, '')" if {"updated_at", "created_at"}.issubset(cols_s) else "''"
            del_cond = "AND deleted_at IS NULL" if "deleted_at" in cols_s else ""
            cur.execute(f"""
                SELECT TRIM(CAST(codigo_ubicacion AS TEXT)) AS acta,
                       {ts_col} AS ts
                FROM surplus
                WHERE TRIM(CAST(COALESCE(codigo_ubicacion, '') AS TEXT)) NOT IN ('', '0')
                  {del_cond}
                ORDER BY ts DESC, id DESC
                LIMIT 1
            """)
            r_s = cur.fetchone()
            if r_s and r_s[0]:
                candidatos.append((str(r_s[1] or ""), str(r_s[0]).strip()))

        candidatos.sort(key=lambda x: x[0], reverse=True)
        for _ts, acta_cand in candidatos:
            if _ficha_existe_en_bd(cur, acta_cand):
                return acta_cand

        return ""
    except Exception as e:
        print(f"[DB][WARN] Error en obtener_ultima_ficha_inventariada: {e}")
        return ""
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()


def actualizar_dni_desde_ficha(n_acta=None, dni_resp="", nombre_resp="", lista_inventariadores=None):
    """
    Actualiza directamente desde la generación de Ficha:
    1. El DNI (`codigo_personal`) y nombre del Usuario Responsable en `personnel` y `locations` (si se editó).
    2. El DNI de los Usuarios Inventariadores en la tabla `users` y en `app_config` (si se editó).
    """
    conn_sqlite = iniciar_conexion_sqlite()
    cur = None
    hubo_cambios_servidor = False
    try:
        cur = conn_sqlite.cursor()
        acta_str = str(n_acta or "").strip()
        dni_r = str(dni_resp or "").strip()
        nom_r = str(nombre_resp or "").strip()

        # 1. Actualizar DNI / nombre del responsable de la ficha en locations + personnel
        if acta_str and (dni_r or nom_r):
            cur.execute("""
                SELECT l.id, COALESCE(l.dep, ''), COALESCE(l.prov, ''), COALESCE(l.dist, ''),
                       COALESCE(l.local, ''), COALESCE(l.area, ''), COALESCE(l.oficina, ''),
                       COALESCE(l.codigo_personal, ''), COALESCE(l.team_id, ''),
                       COALESCE(l.piso, ''), COALESCE(l.direccion, ''),
                       p.id, COALESCE(p.nombres, ''), COALESCE(p.apellidos, ''), COALESCE(p.apellido_mat, '')
                FROM locations l
                LEFT JOIN personnel p ON TRIM(CAST(l.codigo_personal AS TEXT)) = TRIM(CAST(p.codigo_personal AS TEXT))
                WHERE CAST(l.codigo_ubicacion AS TEXT) = ?
                LIMIT 1
            """, (acta_str,))
            row_loc = cur.fetchone()
            if row_loc:
                loc_id, dep_v, prov_v, dist_v, local_v, area_v, ofi_v, old_dni, team_v, piso_v, dir_v, per_id, p_nom, p_apat, p_amat = row_loc
                old_dni_str = str(old_dni or "").strip()
                dni_final = dni_r if dni_r else old_dni_str
                full_actual = " ".join(p for p in [p_nom, p_apat, p_amat] if p).strip()

                if dni_final and (dni_final != old_dni_str or (nom_r and nom_r != full_actual)):
                    # Si no se pasó un nombre pero el DNI cambió o ya existía un nombre previo, preservarlo
                    if not nom_r and full_actual:
                        nom_r = full_actual
                    elif not nom_r and dni_final:
                        # Buscar si este DNI ya tiene un nombre en personnel o users
                        cur.execute("""
                            SELECT TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || ' ' || COALESCE(apellido_mat, ''))
                            FROM personnel
                            WHERE TRIM(CAST(codigo_personal AS TEXT)) = ? AND id != COALESCE(?, 0)
                            LIMIT 1
                        """, (dni_final, per_id))
                        row_p_match = cur.fetchone()
                        if row_p_match and row_p_match[0] and str(row_p_match[0]).strip():
                            nom_r = str(row_p_match[0]).strip()

                    # Si el usuario editó el nombre completo en un solo campo y antes no coincidía, conservar o separar
                    if nom_r and nom_r != full_actual:
                        partes = nom_r.split()
                        if len(partes) >= 3:
                            p_nom = " ".join(partes[:-2])
                            p_apat = partes[-2]
                            p_amat = partes[-1]
                        elif len(partes) == 2:
                            p_nom = partes[0]
                            p_apat = partes[1]
                            p_amat = ""
                        else:
                            p_nom = nom_r
                    mirror_personal(
                        cur,
                        acta=acta_str,
                        dep=dep_v,
                        prov=prov_v,
                        dist=dist_v,
                        local=local_v,
                        area=area_v,
                        oficina=ofi_v,
                        dni=dni_final,
                        nombre=p_nom,
                        apellido_pat=p_apat,
                        apellido_mat=p_amat,
                        equi_inv=team_v,
                        piso=piso_v,
                        direccion=dir_v,
                        location_id=loc_id,
                        es_nuevo=False,
                        encolar_ubicacion=True,
                        personnel_id=per_id,
                        old_dni=old_dni_str,
                        encolar_personal=True,
                    )
                    hubo_cambios_servidor = True

        # 2. Actualizar DNI de los usuarios inventariadores en la tabla `users`
        if isinstance(lista_inventariadores, list) and len(lista_inventariadores) > 0:
            for item in lista_inventariadores:
                if not isinstance(item, dict):
                    continue
                nom_inv = str(item.get("nombre") or "").strip()
                dni_inv = str(item.get("dni") or "").strip()
                uid = item.get("id")
                if not dni_inv:
                    continue
                if uid is not None:
                    cur.execute("UPDATE users SET dni = ? WHERE id = ?", (dni_inv, uid))
                elif nom_inv:
                    cur.execute("""
                        UPDATE users
                        SET dni = ?
                        WHERE TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || CASE WHEN COALESCE(TRIM(apellido_mat), '') <> '' THEN ' ' || TRIM(apellido_mat) ELSE '' END) = ?
                           OR TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '')) = ?
                           OR TRIM(usuario) = ?
                    """, (dni_inv, nom_inv, nom_inv, nom_inv))

        conn_sqlite.commit()
    except Exception as e:
        print(f"Error en actualizar_dni_desde_ficha: {e}")
    finally:
        if cur:
            cur.close()
        if conn_sqlite:
            conn_sqlite.close()

    if isinstance(lista_inventariadores, list) and len(lista_inventariadores) > 0:
        try:
            guardar_inventariadores_seleccionados(lista_inventariadores)
        except Exception:
            pass

    if hubo_cambios_servidor:
        try:
            disparar_sincronizacion_background()
        except Exception:
            pass


def obtener_catalogos_filtros_reporte() -> dict:
    """
    Devuelve los catálogos reales de la BD activa para poblar los filtros dinámicos
    del Generador de Reportes Personalizados (Local, Área, Oficina, Responsable,
    Inventariador, Estado, Situación, Cuenta Contable y Equipo).
    """
    conn = iniciar_conexion_sqlite()
    cur = None
    resultado = {
        "locales": [],
        "ubicaciones": [],       # lista de dicts {acta, local, area, oficina, dni, responsable}
        "responsables": [],
        "inventariadores": [],
        "estados": [],
        "situaciones": [],
        "cuentas": [],
        "equipos": [],
    }
    try:
        cur = conn.cursor()

        # 1. Ubicaciones (Local / Área / Oficina / Responsable)
        cur.execute("""
            SELECT
                TRIM(COALESCE(NULLIF(CAST(l.codigo_ubicacion AS TEXT), ''), CAST(l.id AS TEXT))) AS acta,
                TRIM(COALESCE(l.local, '')) AS local,
                TRIM(COALESCE(l.area, '')) AS area,
                TRIM(COALESCE(l.oficina, p.oficina, '')) AS oficina,
                TRIM(COALESCE(p.codigo_personal, l.codigo_personal, '')) AS dni,
                TRIM(COALESCE(p.nombres, '') || ' ' || COALESCE(p.apellidos, '') || ' ' || COALESCE(p.apellido_mat, '')) AS responsable
            FROM locations l
            LEFT JOIN personnel p ON TRIM(CAST(l.codigo_personal AS TEXT)) = TRIM(CAST(p.codigo_personal AS TEXT))
            WHERE l.deleted_at IS NULL
            ORDER BY l.local, l.area, l.oficina
        """)
        locales_set = set()
        resp_set = set()
        for acta, loc, area, ofi, dni, resp in cur.fetchall() or []:
            resultado["ubicaciones"].append({
                "acta": acta,
                "local": loc,
                "area": area,
                "oficina": ofi,
                "dni": dni,
                "responsable": resp,
            })
            if loc:
                locales_set.add(loc)
            if resp:
                resp_set.add(resp)

        # También incorporar personal registrado aunque no tenga oficina asignada
        cur.execute("""
            SELECT DISTINCT TRIM(COALESCE(nombres, '') || ' ' || COALESCE(apellidos, '') || ' ' || COALESCE(apellido_mat, ''))
            FROM personnel
            WHERE deleted_at IS NULL
        """)
        for (r_nom,) in cur.fetchall() or []:
            if r_nom and r_nom.strip():
                resp_set.add(r_nom.strip())

        resultado["locales"] = sorted(locales_set, key=lambda x: x.upper())
        resultado["responsables"] = sorted(resp_set, key=lambda x: x.upper())

        # 2. Inventariadores reales
        cur.execute("""
            SELECT DISTINCT TRIM(
                COALESCE(
                    NULLIF(ir.inventariador_local, ''),
                    NULLIF(TRIM(COALESCE(u.nombres, '') || ' ' || COALESCE(u.apellidos, '')), ''),
                    ''
                )
            ) AS inv_nom
            FROM inventory_records ir
            LEFT JOIN users u ON u.id = ir.user_id
            WHERE ir.deleted_at IS NULL
        """)
        invs = sorted({r[0] for r in (cur.fetchall() or []) if r and r[0] and str(r[0]).strip()}, key=lambda x: x.upper())
        resultado["inventariadores"] = invs

        # 3. Estados reales
        cur.execute("""
            SELECT DISTINCT TRIM(COALESCE(NULLIF(estado_conservacion, ''), estado, ''))
            FROM inventory_records
            WHERE deleted_at IS NULL
        """)
        resultado["estados"] = sorted({r[0] for r in (cur.fetchall() or []) if r and r[0] and str(r[0]).strip()}, key=lambda x: x.upper())

        # 4. Situaciones reales
        cur.execute("""
            SELECT DISTINCT TRIM(COALESCE(situacion, ''))
            FROM inventory_records
            WHERE deleted_at IS NULL
        """)
        resultado["situaciones"] = sorted({r[0] for r in (cur.fetchall() or []) if r and r[0] and str(r[0]).strip()}, key=lambda x: x.upper())

        # 5. Cuentas contables reales
        cur.execute("""
            SELECT DISTINCT TRIM(COALESCE(cuenta_contable, ''))
            FROM inventory_records
            WHERE deleted_at IS NULL
        """)
        resultado["cuentas"] = sorted({r[0] for r in (cur.fetchall() or []) if r and r[0] and str(r[0]).strip()})

        # 6. Equipos reales
        cur.execute("""
            SELECT DISTINCT TRIM(COALESCE(NULLIF(ir.equipo_local, ''), l.team_id, ''))
            FROM inventory_records ir
            LEFT JOIN locations l ON l.codigo_ubicacion = CAST(ir.codigo_ubicacion_inicial AS TEXT)
            WHERE ir.deleted_at IS NULL
        """)
        resultado["equipos"] = sorted({r[0] for r in (cur.fetchall() or []) if r and r[0] and str(r[0]).strip()}, key=lambda x: x.upper())

        return resultado
    except Exception as e:
        print(f"Error en obtener_catalogos_filtros_reporte: {e}")
        return resultado
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def consultar_reporte_personalizado(filtros: dict = None) -> list[dict]:
    """
    Consulta bienes aplicando combinaciones flexibles de filtros:
    - condicion: 'todos' | 'ubicados' | 'faltantes' | 'desplazados'
    - local, area, oficina, acta, responsable, inventariador, estado, situacion, cuenta, equipo
    - texto: búsqueda libre en código patrimonial/interno, denominación, marca, modelo, serie, obs
    - orden: clave de ordenamiento
    Devuelve una lista de diccionarios normalizados listos para tabla, Excel y PDF.
    """
    f = filtros or {}
    conn = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn.cursor()

        ubic_expr = """
            CASE
                WHEN COALESCE(ir.inventariado, 0) = 1
                     AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0')
                THEN CAST(ir.codigo_ubicacion_final AS TEXT)
                ELSE CAST(COALESCE(ir.codigo_ubicacion_inicial, '') AS TEXT)
            END
        """
        resp_expr = "TRIM(COALESCE(p.nombres, '') || ' ' || COALESCE(p.apellidos, '') || ' ' || COALESCE(p.apellido_mat, ''))"
        inv_expr = """
            CASE
                WHEN COALESCE(ir.inventariado, 0) = 1 THEN TRIM(COALESCE(
                    NULLIF(ir.inventariador_local, ''),
                    NULLIF(TRIM(COALESCE(u.nombres, '') || ' ' || COALESCE(u.apellidos, '')), ''),
                    CAST(ir.user_id AS TEXT),
                    ''
                ))
                ELSE ''
            END
        """
        est_expr = "TRIM(COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, ''))"
        eq_expr = "TRIM(COALESCE(NULLIF(ir.equipo_local, ''), l.team_id, ''))"
        ofi_expr = "TRIM(COALESCE(l.oficina, p.oficina, ''))"

        where_clauses = ["ir.deleted_at IS NULL"]
        params = []

        cond = str(f.get("condicion") or "todos").strip().lower()
        if cond == "ubicados":
            where_clauses.append("COALESCE(ir.inventariado, 0) = 1 AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0')")
        elif cond == "faltantes":
            where_clauses.append("(COALESCE(ir.inventariado, 0) = 0 OR COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') IN ('', '0'))")
        elif cond == "desplazados":
            where_clauses.append(
                "COALESCE(ir.inventariado, 0) = 1 "
                "AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0') "
                "AND TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)) <> TRIM(CAST(COALESCE(ir.codigo_ubicacion_inicial, '') AS TEXT))"
            )

        if f.get("local"):
            where_clauses.append("UPPER(TRIM(COALESCE(l.local, ''))) = UPPER(?)")
            params.append(str(f["local"]).strip())

        if f.get("area"):
            where_clauses.append("UPPER(TRIM(COALESCE(l.area, ''))) = UPPER(?)")
            params.append(str(f["area"]).strip())

        if f.get("oficina"):
            where_clauses.append(f"UPPER({ofi_expr}) = UPPER(?)")
            params.append(str(f["oficina"]).strip())

        if f.get("acta"):
            where_clauses.append(f"TRIM({ubic_expr}) = ?")
            params.append(str(f["acta"]).strip())

        if f.get("responsable"):
            where_clauses.append(f"UPPER({resp_expr}) = UPPER(?)")
            params.append(str(f["responsable"]).strip())

        if f.get("inventariador"):
            where_clauses.append(f"UPPER({inv_expr}) = UPPER(?)")
            params.append(str(f["inventariador"]).strip())

        if f.get("estado"):
            where_clauses.append(f"UPPER({est_expr}) = UPPER(?)")
            params.append(str(f["estado"]).strip())

        if f.get("situacion"):
            where_clauses.append("UPPER(TRIM(COALESCE(ir.situacion, ''))) = UPPER(?)")
            params.append(str(f["situacion"]).strip())

        if f.get("cuenta"):
            where_clauses.append("TRIM(COALESCE(ir.cuenta_contable, '')) = ?")
            params.append(str(f["cuenta"]).strip())

        if f.get("equipo"):
            where_clauses.append(f"UPPER({eq_expr}) = UPPER(?)")
            params.append(str(f["equipo"]).strip())

        texto = str(f.get("texto") or "").strip()
        if texto:
            like_val = f"%{texto}%"
            where_clauses.append(
                "(COALESCE(ir.codigo_patrimonial, '') LIKE ? "
                "OR CAST(COALESCE(ir.codigo_interno, ir.id) AS TEXT) LIKE ? "
                "OR COALESCE(ir.denominacion, '') LIKE ? "
                "OR COALESCE(ir.marca, '') LIKE ? "
                "OR COALESCE(ir.modelo, '') LIKE ? "
                "OR COALESCE(ir.serie, '') LIKE ? "
                "OR COALESCE(ir.observacion, '') LIKE ?)"
            )
            params.extend([like_val] * 7)

        orden_map = {
            "cod_int": "CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER) ASC",
            "cod_pat": "COALESCE(ir.codigo_patrimonial, '') ASC",
            "denominacion": "COALESCE(ir.denominacion, '') ASC",
            "ubicacion": f"COALESCE(l.local, '') ASC, COALESCE(l.area, '') ASC, {ofi_expr} ASC, COALESCE(ir.denominacion, '') ASC",
            "responsable": f"{resp_expr} ASC, COALESCE(ir.denominacion, '') ASC",
            "estado": f"{est_expr} ASC, COALESCE(ir.denominacion, '') ASC",
            "val_adq_desc": "COALESCE(ir.val_adq, 0.0) DESC",
            "fecha_inv": "COALESCE(ir.fecha_inventariado, '') DESC",
            "cuenta_contable": "COALESCE(ir.cuenta_contable, '') ASC, COALESCE(ir.denominacion, '') ASC",
        }
        order_sql = orden_map.get(str(f.get("orden") or "cod_int"), orden_map["cod_int"])

        sql = f"""
            SELECT
                CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER) AS cod_int,
                COALESCE(ir.codigo_patrimonial, '') AS cod_pat,
                COALESCE(ir.denominacion, '') AS denominacion,
                COALESCE(ir.marca, '') AS marca,
                COALESCE(ir.modelo, '') AS modelo,
                COALESCE(ir.serie, '') AS serie,
                COALESCE(ir.tipo, '') AS tipo,
                COALESCE(ir.color, '') AS color,
                COALESCE(ir.dimension, '') AS dimension,
                {est_expr} AS estado,
                TRIM(COALESCE(ir.situacion, '')) AS situacion,
                TRIM({ubic_expr}) AS acta,
                CAST(COALESCE(ir.codigo_ubicacion_inicial, '') AS TEXT) AS acta_ant,
                TRIM(COALESCE(l.local, '')) AS local,
                TRIM(COALESCE(l.area, '')) AS area,
                {ofi_expr} AS oficina,
                {resp_expr} AS responsable,
                TRIM(COALESCE(p.codigo_personal, l.codigo_personal, '')) AS dni,
                TRIM(COALESCE(ir.cuenta_contable, '')) AS cuenta_contable,
                TRIM(COALESCE(ir.denominacion_cuenta, '')) AS den_cuenta,
                COALESCE(ir.val_adq, 0.0) AS val_adq,
                COALESCE(ir.valor_neto, 0.0) AS valor_neto,
                CASE WHEN COALESCE(ir.inventariado, 0) = 1 THEN COALESCE(ir.fecha_inventariado, '') ELSE '' END AS fecha_inv,
                {inv_expr} AS inventariador,
                {eq_expr} AS equipo,
                COALESCE(ir.observacion, '') AS obs,
                CASE
                    WHEN COALESCE(ir.inventariado, 0) = 1
                         AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0')
                    THEN 'UBICADO'
                    ELSE 'FALTANTE'
                END AS condicion
            FROM inventory_records ir
            LEFT JOIN locations l ON l.codigo_ubicacion = TRIM({ubic_expr})
            LEFT JOIN personnel p ON TRIM(CAST(l.codigo_personal AS TEXT)) = TRIM(CAST(p.codigo_personal AS TEXT))
            LEFT JOIN users u ON u.id = ir.user_id
            WHERE {' AND '.join(where_clauses)}
            ORDER BY {order_sql}
        """

        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        filas = []
        for idx, row in enumerate(cur.fetchall() or [], 1):
            rec = dict(zip(cols, row))
            rec["item"] = str(idx)
            rec["val_adq_num"] = float(rec.get("val_adq") or 0.0)
            rec["valor_neto_num"] = float(rec.get("valor_neto") or 0.0)
            rec["val_adq"] = f"{rec['val_adq_num']:,.2f}"
            rec["valor_neto"] = f"{rec['valor_neto_num']:,.2f}"
            filas.append(rec)
        return filas
    except Exception as e:
        print(f"Error en consultar_reporte_personalizado: {e}")
        return []
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def _normalizar_estado_mef(valor) -> str:
    """Mapea valores de estado (largos o cortos) a las 5 categorías oficiales MEF."""
    s = str(valor or "").strip().upper()
    if s in ("BUENO", "B", "NUEVO", "N"):
        return "Bueno"
    if s in ("REGULAR", "R"):
        return "Regular"
    if s in ("MALO", "M"):
        return "Malo"
    if s in ("CHATARRA", "C"):
        return "Chatarra"
    if s in ("RAEE", "A"):
        return "RAEE"
    return "Sin especificar"


def _normalizar_situacion_mef(valor) -> str:
    s = str(valor or "").strip().upper()
    if s in ("USO", "EN USO", "U"):
        return "Uso"
    if s in ("DESUSO", "EN DESUSO", "D"):
        return "Desuso"
    return "Sin especificar"


def _tabla_existe(cur, nombre_tabla: str) -> bool:
    cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (nombre_tabla,),
    )
    return cur.fetchone() is not None


def obtener_resultados_mef() -> dict:
    """
    Calcula las cantidades exactas de los 11 cuadros de resultados del Informe Final
    de Inventario Patrimonial (Directiva N° 0006-2021-EF/54.01 — MEF / DGA)
    a partir de los datos actuales de SQLite.
    """
    conn = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn.cursor()

        # 1..4 y 6, 10, 11 sobre inventory_records + locations
        cur.execute("""
            SELECT
                COALESCE(ir.inventariado, 0) AS inv_flag,
                TRIM(CAST(COALESCE(ir.codigo_ubicacion_final, '') AS TEXT)) AS ub_fin,
                TRIM(CAST(COALESCE(ir.codigo_ubicacion_inicial, '') AS TEXT)) AS ub_ini,
                TRIM(COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '')) AS estado,
                TRIM(COALESCE(ir.situacion, '')) AS situacion,
                COALESCE(ir.val_adq, 0.0) AS val_adq,
                COALESCE(ir.dep_acumulada, 0.0) AS dep_acum,
                COALESCE(ir.valor_neto, 0.0) AS val_neto,
                UPPER(COALESCE(ir.observacion, '') || ' ' || COALESCE(ir.otros, '') || ' ' || COALESCE(ir.nota, '')) AS txt_notas,
                UPPER(COALESCE(l.local, '') || ' ' || COALESCE(l.area, '') || ' ' || COALESCE(l.oficina, '')) AS txt_ubi
            FROM inventory_records ir
            LEFT JOIN locations l ON l.codigo_ubicacion = TRIM(CAST(
                CASE
                    WHEN COALESCE(ir.inventariado, 0) = 1
                         AND COALESCE(TRIM(CAST(ir.codigo_ubicacion_final AS TEXT)), '') NOT IN ('', '0')
                    THEN ir.codigo_ubicacion_final
                    ELSE ir.codigo_ubicacion_inicial
                END AS TEXT
            ))
            WHERE ir.deleted_at IS NULL
        """)

        ubicados_fisica = 0
        ubicados_digital = 0
        faltantes = 0
        est_ubic = {"Bueno": 0, "Regular": 0, "Malo": 0, "Chatarra": 0, "RAEE": 0}
        est_ubic_sin = 0
        sit_ubic = {"Uso": 0, "Desuso": 0}
        sit_ubic_sin = 0
        teletrabajo = 0
        total_depreciados = 0
        hay_datos_deprec = False
        ocp_baja = 0
        ocp_mant = 0
        ocp_disp = 0

        for inv_flag, ub_fin, _ub_ini, est_raw, sit_raw, val_adq, dep_acum, val_neto, txt_notas, txt_ubi in cur.fetchall() or []:
            es_ubicado = (int(inv_flag or 0) == 1) and (ub_fin not in ("", "0"))
            va = float(val_adq or 0.0)
            da = float(dep_acum or 0.0)
            vn = float(val_neto or 0.0)
            if da > 0 or vn > 0:
                hay_datos_deprec = True

            if es_ubicado:
                ubicados_fisica += 1
                est_norm = _normalizar_estado_mef(est_raw)
                if est_norm in est_ubic:
                    est_ubic[est_norm] += 1
                else:
                    est_ubic_sin += 1

                sit_norm = _normalizar_situacion_mef(sit_raw)
                if sit_norm in sit_ubic:
                    sit_ubic[sit_norm] += 1
                else:
                    sit_ubic_sin += 1

                if "TELETRABAJO" in txt_notas:
                    teletrabajo += 1

                # Ambientes bajo custodia de la OCP (detección por nombre de oficina/área)
                es_ocp = any(k in txt_ubi for k in ("OCP", "CONTROL PATRIMONIAL", "ALMACEN PATRIMONIAL", "ALMACÉN PATRIMONIAL"))
                if es_ocp:
                    if est_norm in ("Malo", "Chatarra", "RAEE") or "BAJA" in txt_notas:
                        ocp_baja += 1
                    elif "MANTENIMIENTO" in txt_notas or "REPARACION" in txt_notas or "REPARACIÓN" in txt_notas:
                        ocp_mant += 1
                    else:
                        ocp_disp += 1
            else:
                faltantes += 1

            # Totalmente depreciados (evita falsos positivos cuando dep_acumulada aún no fue cargada)
            if va > 0 and da > 0 and (vn <= 1.0 or (va - da) <= 1.0):
                total_depreciados += 1
            elif va > 1.0 and abs(vn - 1.0) < 0.001:
                total_depreciados += 1

        # 5. Sobrantes por estado de conservación (surplus) + Sobrantes en custodia OCP
        est_sob = {"Bueno": 0, "Regular": 0, "Malo": 0, "Chatarra": 0, "RAEE": 0}
        est_sob_sin = 0
        ocp_sobrantes = 0
        if _tabla_existe(cur, "surplus"):
            cur.execute("""
                SELECT
                    TRIM(COALESCE(s.estado_conservacion, '')) AS est,
                    UPPER(COALESCE(l.local, '') || ' ' || COALESCE(l.area, '') || ' ' || COALESCE(l.oficina, '')) AS txt_ubi
                FROM surplus s
                LEFT JOIN locations l ON TRIM(CAST(l.codigo_ubicacion AS TEXT)) = TRIM(CAST(s.codigo_ubicacion AS TEXT))
                WHERE s.deleted_at IS NULL
            """)
            for est_s, txt_u in cur.fetchall() or []:
                en = _normalizar_estado_mef(est_s)
                if en in est_sob:
                    est_sob[en] += 1
                else:
                    est_sob_sin += 1
                if any(k in txt_u for k in ("OCP", "CONTROL PATRIMONIAL", "ALMACEN PATRIMONIAL", "ALMACÉN PATRIMONIAL")):
                    ocp_sobrantes += 1

        # 7. Actos de administración (bienesAfec)
        act_ent_afec = 0
        act_rec_afec = 0
        act_ent_ces = 0
        if _tabla_existe(cur, "bienesAfec"):
            cur.execute("SELECT COUNT(*) FROM bienesAfec")
            act_rec_afec = int((cur.fetchone() or [0])[0] or 0)

        # 8. Dados de baja sin disposición (tabla baja)
        baja_ubic = 0
        baja_no_ubic = 0
        if _tabla_existe(cur, "baja"):
            cur.execute("SELECT TRIM(COALESCE(CAST(Inv AS TEXT), '')) FROM baja")
            for (inv_b,) in cur.fetchall() or []:
                if inv_b and inv_b != "0":
                    baja_ubic += 1
                else:
                    baja_no_ubic += 1

        # 9. Erróneamente registrados (assets.denominacion <> inventory_records.denominacion)
        # Búsqueda O(N) en memoria para evitar el producto cartesiano de un JOIN con OR en SQLite
        err_denom = 0
        err_terceros = 0
        err_otros = 0
        if _tabla_existe(cur, "assets"):
            cur.execute("SELECT id, TRIM(CAST(COALESCE(codigo_interno, '') AS TEXT)), TRIM(COALESCE(denominacion, '')) FROM assets")
            assets_by_id = {}
            assets_by_ci = {}
            for a_id, a_ci, a_den in cur.fetchall() or []:
                if a_den:
                    if a_id is not None:
                        assets_by_id[a_id] = a_den
                    if a_ci:
                        assets_by_ci[a_ci] = a_den
            cur.execute("""
                SELECT asset_id, TRIM(CAST(COALESCE(codigo_interno, '') AS TEXT)), TRIM(COALESCE(denominacion, ''))
                FROM inventory_records
                WHERE deleted_at IS NULL
            """)
            for ir_aid, ir_ci, ir_den in cur.fetchall() or []:
                if not ir_den:
                    continue
                a_den = assets_by_id.get(ir_aid) or assets_by_ci.get(ir_ci)
                if a_den and a_den.upper() != ir_den.upper():
                    err_denom += 1

        tot_c1 = ubicados_fisica + ubicados_digital
        tot_c2 = sum(est_ubic.values()) + est_ubic_sin
        tot_c3 = sum(sit_ubic.values()) + sit_ubic_sin
        tot_c5 = sum(est_sob.values()) + est_sob_sin
        tot_c7 = act_ent_afec + act_rec_afec + act_ent_ces
        tot_c8 = baja_ubic + baja_no_ubic
        tot_c9 = err_denom + err_terceros + err_otros
        tot_c11 = ocp_baja + ocp_mant + ocp_disp + ocp_sobrantes

        filas_c2 = [
            ("Bueno", est_ubic["Bueno"]),
            ("Regular", est_ubic["Regular"]),
            ("Malo", est_ubic["Malo"]),
            ("Chatarra", est_ubic["Chatarra"]),
            ("RAEE", est_ubic["RAEE"]),
        ]
        if est_ubic_sin > 0:
            filas_c2.append(("Sin especificar", est_ubic_sin))
        filas_c2.append(("Total", tot_c2))

        filas_c3 = [
            ("Uso", sit_ubic["Uso"]),
            ("Desuso", sit_ubic["Desuso"]),
        ]
        if sit_ubic_sin > 0:
            filas_c3.append(("Sin especificar", sit_ubic_sin))
        filas_c3.append(("Total", tot_c3))

        filas_c5 = [
            ("Bueno", est_sob["Bueno"]),
            ("Regular", est_sob["Regular"]),
            ("Malo", est_sob["Malo"]),
            ("Chatarra", est_sob["Chatarra"]),
            ("RAEE", est_sob["RAEE"]),
        ]
        if est_sob_sin > 0:
            filas_c5.append(("Sin especificar", est_sob_sin))
        filas_c5.append(("Total", tot_c5))

        cuadros = [
            {
                "num": 1,
                "titulo": "Bienes muebles patrimoniales ubicados por tipo de verificación",
                "encabezados": ["Descripción", "Cantidad\n(Verificación física)", "Cantidad\n(Verificación digital)", "Total"],
                "filas": [("Ubicados", ubicados_fisica, ubicados_digital, tot_c1)],
                "total": tot_c1,
                "nota": "En Fase 1 todos los registros inventariados se contabilizan en Verificación física.",
            },
            {
                "num": 2,
                "titulo": "Bienes muebles patrimoniales ubicados por estado de conservación",
                "encabezados": ["Descripción", "Cantidad"],
                "filas": filas_c2,
                "total": tot_c2,
                "nota": "Los bienes registrados como 'Nuevo' se consolidan en 'Bueno' conforme al formato MEF.",
            },
            {
                "num": 3,
                "titulo": "Bienes muebles patrimoniales por situación de uso",
                "encabezados": ["Descripción", "Cantidad"],
                "filas": filas_c3,
                "total": tot_c3,
                "nota": "Calculado sobre el universo de bienes ubicados en el inventario.",
            },
            {
                "num": 4,
                "titulo": "Bienes muebles patrimoniales faltantes",
                "encabezados": ["Descripción", "Cantidad"],
                "filas": [("Faltantes", faltantes)],
                "total": faltantes,
                "nota": "Bienes del padrón patrimonial no localizados durante el levantamiento.",
            },
            {
                "num": 5,
                "titulo": "Bienes muebles sobrantes por estado de conservación",
                "encabezados": ["Descripción", "Cantidad"],
                "filas": filas_c5,
                "total": tot_c5,
                "nota": "Obtenido desde el registro activo de bienes sobrantes del inventario.",
            },
            {
                "num": 6,
                "titulo": "Bienes muebles patrimoniales que se encuentran asignados en teletrabajo",
                "encabezados": ["Descripción", "Cantidad"],
                "filas": [("Asignado en teletrabajo", teletrabajo)],
                "total": teletrabajo,
                "nota": "Detecta bienes que indiquen 'TELETRABAJO' en Observaciones, Otros o Nota.",
            },
            {
                "num": 7,
                "titulo": "Bienes muebles patrimoniales con actos de administración",
                "encabezados": ["Descripción (*)", "Cantidad"],
                "filas": [
                    ("Entregados en afectación en uso", act_ent_afec),
                    ("Recibidos en afectación en uso", act_rec_afec),
                    ("Entregados en cesión en uso", act_ent_ces),
                    ("Total", tot_c7),
                ],
                "total": tot_c7,
                "nota": "(*) En el listado se debe precisar el afectante y beneficiarios (afectatario y cesionario) según corresponda.",
            },
            {
                "num": 8,
                "titulo": "Bienes muebles patrimoniales dados de baja sin disposición",
                "encabezados": ["Descripción", "Cantidad\n(ubicados)", "Cantidad\n(no ubicados)", "Total"],
                "filas": [("Dados de baja sin disposición", baja_ubic, baja_no_ubic, tot_c8)],
                "total": tot_c8,
                "nota": "Obtenido desde el registro de bienes dados de baja, diferenciando ubicados y no ubicados.",
            },
            {
                "num": 9,
                "titulo": "Bienes muebles patrimoniales erróneamente registrados",
                "encabezados": ["Descripción", "Cantidad"],
                "filas": [
                    ("Denominación incorrecta", err_denom),
                    ("Adquiridos para terceros", err_terceros),
                    ("Otros", err_otros),
                    ("Total", tot_c9),
                ],
                "total": tot_c9,
                "nota": "'Denominación incorrecta' compara la denominación registrada originalmente frente a la verificada en campo.",
            },
            {
                "num": 10,
                "titulo": "Bienes muebles patrimoniales totalmente depreciados",
                "encabezados": ["Descripción", "Cantidad"],
                "filas": [("Bienes muebles totalmente depreciados", total_depreciados)],
                "total": total_depreciados,
                "nota": (
                    "Bienes con valor neto <= S/ 1.00 y depreciación acumulada registrada."
                    if hay_datos_deprec
                    else "Aviso: La BD actual aún no tiene cargados los valores de depreciación acumulada / valor neto del SIGA."
                ),
            },
            {
                "num": 11,
                "titulo": "Bienes muebles ubicados en el(los) ambiente(s) bajo custodia de la OCP",
                "encabezados": ["Descripción", "Cantidad"],
                "filas": [
                    ("Propuestos para baja", ocp_baja),
                    ("Propuestos para mantenimiento", ocp_mant),
                    ("Disponible para asignación en uso", ocp_disp),
                    ("Sobrantes", ocp_sobrantes),
                    ("Total", tot_c11),
                ],
                "total": tot_c11,
                "nota": "Detecta bienes y sobrantes ubicados en oficinas/áreas identificadas como OCP o Control Patrimonial.",
            },
        ]

        return {"cuadros": cuadros, "hay_datos_deprec": hay_datos_deprec}
    except Exception as e:
        print(f"Error en obtener_resultados_mef: {e}")
        return {"cuadros": [], "hay_datos_deprec": False}
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def obtener_anexo_mef(numero_cuadro: int) -> dict:
    """
    Devuelve el listado detallado (Anexo) correspondiente a uno de los 11 cuadros MEF
    con columnas normalizadas listas para vista previa, Excel y PDF editorial B/N.
    """
    n = int(numero_cuadro)
    res_all = obtener_resultados_mef()
    cuadro_meta = next((c for c in res_all.get("cuadros", []) if c["num"] == n), None)

    conn = iniciar_conexion_sqlite()
    cur = None
    try:
        cur = conn.cursor()

        # Cuadros 1, 2, 3, 4: reutilizan nuestra consulta enriquecida
        if n in (1, 2, 3):
            orden = "estado" if n == 2 else ("ubicacion" if n == 1 else "cod_pat")
            regs = consultar_reporte_personalizado({"condicion": "ubicados", "orden": orden})
            agrup = "oficina" if n == 1 else ("estado" if n == 2 else "situacion")
            return {
                "num": n,
                "cuadro": cuadro_meta,
                "registros": regs,
                "agrupar_por": agrup,
                "tipo": "bienes_std",
            }

        if n == 4:
            regs = consultar_reporte_personalizado({"condicion": "faltantes", "orden": "ubicacion"})
            return {
                "num": n,
                "cuadro": cuadro_meta,
                "registros": regs,
                "agrupar_por": "oficina",
                "tipo": "bienes_std",
            }

        if n == 5:
            regs = []
            if _tabla_existe(cur, "surplus"):
                cur.execute("""
                    SELECT
                        COALESCE(s.codigo_interno, CAST(s.id AS TEXT), '') AS cod_int,
                        COALESCE(s.codigo_patrimonial, 'SOBRANTE') AS cod_pat,
                        COALESCE(s.denominacion, '') AS denominacion,
                        COALESCE(s.marca, '') AS marca,
                        COALESCE(s.modelo, '') AS modelo,
                        COALESCE(s.serie, '') AS serie,
                        COALESCE(s.tipo, '') AS tipo,
                        COALESCE(s.color, '') AS color,
                        COALESCE(s.dimension, '') AS dimension,
                        COALESCE(s.estado_conservacion, '') AS estado,
                        COALESCE(s.situacion, '') AS situacion,
                        COALESCE(l.local, '') AS local,
                        COALESCE(l.area, '') AS area,
                        COALESCE(l.oficina, '') AS oficina,
                        TRIM(COALESCE(p.nombres, '') || ' ' || COALESCE(p.apellidos, '') || ' ' || COALESCE(p.apellido_mat, '')) AS responsable,
                        COALESCE(s.observacion, '') AS obs
                    FROM surplus s
                    LEFT JOIN locations l ON TRIM(CAST(l.codigo_ubicacion AS TEXT)) = TRIM(CAST(s.codigo_ubicacion AS TEXT))
                    LEFT JOIN personnel p ON TRIM(CAST(l.codigo_personal AS TEXT)) = TRIM(CAST(p.codigo_personal AS TEXT))
                    WHERE s.deleted_at IS NULL
                    ORDER BY s.estado_conservacion, s.denominacion
                """)
                cols = [d[0] for d in cur.description]
                for idx, r in enumerate(cur.fetchall() or [], 1):
                    d = dict(zip(cols, r))
                    d["item"] = str(idx)
                    d["val_adq"] = "0.00"
                    d["val_adq_num"] = 0.0
                    d["estado_mef"] = _normalizar_estado_mef(d.get("estado"))
                    regs.append(d)
            return {"num": n, "cuadro": cuadro_meta, "registros": regs, "agrupar_por": "estado_mef", "tipo": "bienes_std"}

        if n == 6:
            # Filtramos por IDs que mencionen TELETRABAJO en observacion, otros o nota
            cur.execute("""
                SELECT TRIM(CAST(COALESCE(NULLIF(codigo_interno, ''), id) AS TEXT))
                FROM inventory_records
                WHERE deleted_at IS NULL
                  AND COALESCE(inventariado, 0) = 1
                  AND TRIM(CAST(COALESCE(codigo_ubicacion_final, '') AS TEXT)) NOT IN ('', '0')
                  AND UPPER(COALESCE(observacion, '') || ' ' || COALESCE(otros, '') || ' ' || COALESCE(nota, '')) LIKE '%TELETRABAJO%'
            """)
            cods_tt = {r[0] for r in cur.fetchall() or [] if r and r[0]}
            regs = []
            if cods_tt:
                regs = [
                    r for r in consultar_reporte_personalizado({"condicion": "ubicados", "orden": "responsable"})
                    if str(r.get("cod_int") or "").strip() in cods_tt
                ]
            return {"num": n, "cuadro": cuadro_meta, "registros": regs, "agrupar_por": "responsable", "tipo": "bienes_std"}

        if n == 7:
            regs = []
            if _tabla_existe(cur, "bienesAfec"):
                cur.execute("""
                    SELECT
                        COALESCE(CodPat, '') AS cod_pat,
                        COALESCE(denBienA, '') AS denominacion,
                        COALESCE(estado, '') AS estado,
                        COALESCE(marca, '') AS marca,
                        COALESCE(modelo, '') AS modelo,
                        COALESCE(serie, '') AS serie,
                        COALESCE(local, '') AS local,
                        COALESCE(area, '') AS area,
                        COALESCE(oficina, '') AS oficina,
                        COALESCE(afectante, '') AS afectante,
                        'Recibido en afectación en uso' AS tipo_acto,
                        COALESCE(obs, '') AS obs
                    FROM bienesAfec
                    ORDER BY afectante, denBienA
                """)
                cols = [d[0] for d in cur.description]
                for idx, r in enumerate(cur.fetchall() or [], 1):
                    d = dict(zip(cols, r))
                    d["item"] = str(idx)
                    regs.append(d)
            return {"num": n, "cuadro": cuadro_meta, "registros": regs, "agrupar_por": "tipo_acto", "tipo": "actos"}

        if n == 8:
            regs = []
            if _tabla_existe(cur, "baja"):
                cur.execute("""
                    SELECT
                        COALESCE(CodInt, '') AS cod_int,
                        COALESCE(CodPat, '') AS cod_pat,
                        COALESCE(DenBien, '') AS denominacion,
                        COALESCE(Resolucion, '') AS resolucion,
                        COALESCE(Estado, '') AS estado,
                        COALESCE(Marca, '') AS marca,
                        COALESCE(Modelo, '') AS modelo,
                        COALESCE(Serie, '') AS serie,
                        CASE WHEN TRIM(COALESCE(CAST(Inv AS TEXT), '')) NOT IN ('', '0') THEN 'UBICADO' ELSE 'NO UBICADO' END AS condicion_baja,
                        COALESCE(Obs, '') AS obs
                    FROM baja
                    ORDER BY condicion_baja, DenBien
                """)
                cols = [d[0] for d in cur.description]
                for idx, r in enumerate(cur.fetchall() or [], 1):
                    d = dict(zip(cols, r))
                    d["item"] = str(idx)
                    regs.append(d)
            return {"num": n, "cuadro": cuadro_meta, "registros": regs, "agrupar_por": "condicion_baja", "tipo": "baja"}

        if n == 9:
            regs = []
            if _tabla_existe(cur, "assets"):
                cur.execute("SELECT id, TRIM(CAST(COALESCE(codigo_interno, '') AS TEXT)), TRIM(COALESCE(denominacion, '')) FROM assets")
                assets_by_id = {}
                assets_by_ci = {}
                for a_id, a_ci, a_den in cur.fetchall() or []:
                    if a_den:
                        if a_id is not None:
                            assets_by_id[a_id] = a_den
                        if a_ci:
                            assets_by_ci[a_ci] = a_den
                cur.execute("""
                    SELECT
                        ir.asset_id,
                        TRIM(CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS TEXT)) AS cod_int,
                        COALESCE(ir.codigo_patrimonial, '') AS cod_pat,
                        TRIM(COALESCE(ir.denominacion, '')) AS den_corregida,
                        COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '') AS estado,
                        TRIM(COALESCE(l.local, '') || ' - ' || COALESCE(l.oficina, '')) AS ubicacion
                    FROM inventory_records ir
                    LEFT JOIN locations l ON l.codigo_ubicacion = TRIM(CAST(
                        CASE WHEN COALESCE(ir.inventariado, 0) = 1 THEN ir.codigo_ubicacion_final ELSE ir.codigo_ubicacion_inicial END AS TEXT
                    ))
                    WHERE ir.deleted_at IS NULL
                    ORDER BY CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER)
                """)
                idx = 0
                for ir_aid, cod_int, cod_pat, den_corr, est, ubi in cur.fetchall() or []:
                    if not den_corr:
                        continue
                    den_reg = assets_by_id.get(ir_aid) or assets_by_ci.get(cod_int)
                    if den_reg and den_reg.upper() != den_corr.upper():
                        idx += 1
                        regs.append({
                            "item": str(idx),
                            "cod_int": cod_int,
                            "cod_pat": cod_pat,
                            "den_registrada": den_reg,
                            "den_corregida": den_corr,
                            "estado": est,
                            "ubicacion": ubi,
                            "tipo_error": "Denominación incorrecta",
                        })
            return {"num": n, "cuadro": cuadro_meta, "registros": regs, "agrupar_por": "tipo_error", "tipo": "errores"}

        if n == 10:
            regs = []
            cur.execute("""
                SELECT
                    CAST(COALESCE(NULLIF(ir.codigo_interno, ''), ir.id) AS INTEGER) AS cod_int,
                    COALESCE(ir.codigo_patrimonial, '') AS cod_pat,
                    COALESCE(ir.denominacion, '') AS denominacion,
                    COALESCE(ir.cuenta_contable, '') AS cuenta_contable,
                    COALESCE(ir.fech_adq, '') AS fech_adq,
                    COALESCE(ir.val_adq, 0.0) AS val_adq,
                    COALESCE(ir.dep_acumulada, 0.0) AS dep_acum,
                    COALESCE(ir.valor_neto, 0.0) AS valor_neto,
                    COALESCE(NULLIF(ir.estado_conservacion, ''), ir.estado, '') AS estado
                FROM inventory_records ir
                WHERE ir.deleted_at IS NULL
                  AND (
                      (COALESCE(ir.val_adq, 0) > 0 AND COALESCE(ir.dep_acumulada, 0) > 0 AND (COALESCE(ir.valor_neto, 0) <= 1.0 OR (COALESCE(ir.val_adq, 0) - COALESCE(ir.dep_acumulada, 0)) <= 1.0))
                      OR (COALESCE(ir.val_adq, 0) > 1.0 AND ABS(COALESCE(ir.valor_neto, 0) - 1.0) < 0.001)
                  )
                ORDER BY ir.cuenta_contable, ir.denominacion
            """)
            cols = [d[0] for d in cur.description]
            for idx, r in enumerate(cur.fetchall() or [], 1):
                d = dict(zip(cols, r))
                d["item"] = str(idx)
                d["val_adq_num"] = float(d["val_adq"] or 0.0)
                d["val_adq"] = f"{d['val_adq_num']:,.2f}"
                d["dep_acum"] = f"{float(d['dep_acum'] or 0.0):,.2f}"
                d["valor_neto"] = f"{float(d['valor_neto'] or 0.0):,.2f}"
                regs.append(d)
            return {"num": n, "cuadro": cuadro_meta, "registros": regs, "agrupar_por": "cuenta_contable", "tipo": "depreciados"}

        if n == 11:
            regs = []
            for r in consultar_reporte_personalizado({"condicion": "ubicados", "orden": "ubicacion"}):
                txt_u = f"{r.get('local', '')} {r.get('area', '')} {r.get('oficina', '')}".upper()
                if any(k in txt_u for k in ("OCP", "CONTROL PATRIMONIAL", "ALMACEN PATRIMONIAL", "ALMACÉN PATRIMONIAL")):
                    est_n = _normalizar_estado_mef(r.get("estado"))
                    obs_u = str(r.get("obs") or "").upper()
                    if est_n in ("Malo", "Chatarra", "RAEE") or "BAJA" in obs_u:
                        r["destino_ocp"] = "Propuestos para baja"
                    elif "MANTENIMIENTO" in obs_u or "REPARACION" in obs_u or "REPARACIÓN" in obs_u:
                        r["destino_ocp"] = "Propuestos para mantenimiento"
                    else:
                        r["destino_ocp"] = "Disponible para asignación en uso"
                    regs.append(r)
            if _tabla_existe(cur, "surplus"):
                cur.execute("""
                    SELECT
                        COALESCE(s.codigo_interno, CAST(s.id AS TEXT), '') AS cod_int,
                        COALESCE(s.codigo_patrimonial, 'SOBRANTE') AS cod_pat,
                        COALESCE(s.denominacion, '') AS denominacion,
                        COALESCE(s.marca, '') AS marca,
                        COALESCE(s.modelo, '') AS modelo,
                        COALESCE(s.serie, '') AS serie,
                        COALESCE(s.tipo, '') AS tipo,
                        COALESCE(s.color, '') AS color,
                        COALESCE(s.dimension, '') AS dimension,
                        COALESCE(s.estado_conservacion, '') AS estado,
                        COALESCE(s.situacion, '') AS situacion,
                        COALESCE(l.local, '') AS local,
                        COALESCE(l.area, '') AS area,
                        COALESCE(l.oficina, '') AS oficina,
                        TRIM(COALESCE(p.nombres, '') || ' ' || COALESCE(p.apellidos, '') || ' ' || COALESCE(p.apellido_mat, '')) AS responsable,
                        COALESCE(s.observacion, '') AS obs
                    FROM surplus s
                    LEFT JOIN locations l ON TRIM(CAST(l.codigo_ubicacion AS TEXT)) = TRIM(CAST(s.codigo_ubicacion AS TEXT))
                    LEFT JOIN personnel p ON TRIM(CAST(l.codigo_personal AS TEXT)) = TRIM(CAST(p.codigo_personal AS TEXT))
                    WHERE s.deleted_at IS NULL
                """)
                cols = [d[0] for d in cur.description]
                for r in cur.fetchall() or []:
                    d = dict(zip(cols, r))
                    txt_u = f"{d.get('local', '')} {d.get('area', '')} {d.get('oficina', '')}".upper()
                    if any(k in txt_u for k in ("OCP", "CONTROL PATRIMONIAL", "ALMACEN PATRIMONIAL", "ALMACÉN PATRIMONIAL")):
                        d["val_adq"] = "0.00"
                        d["val_adq_num"] = 0.0
                        d["destino_ocp"] = "Sobrantes"
                        regs.append(d)
            for idx, r in enumerate(regs, 1):
                r["item"] = str(idx)
            return {"num": n, "cuadro": cuadro_meta, "registros": regs, "agrupar_por": "destino_ocp", "tipo": "bienes_std"}

        return {"num": n, "cuadro": cuadro_meta, "registros": [], "agrupar_por": "", "tipo": "bienes_std"}
    except Exception as e:
        print(f"Error en obtener_anexo_mef({numero_cuadro}): {e}")
        return {"num": n, "cuadro": cuadro_meta, "registros": [], "agrupar_por": "", "tipo": "bienes_std"}
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
