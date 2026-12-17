"""Cliente HTTP para el contrato de ApiManagerAcontarSac."""

from collections import deque
import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

import requests

def get_resilient_ssl_context():
    """
    Crea un contexto SSL cifrado tolerante a certificados expirados o autofirmados
    del servidor web, evitando que se corte la sincronización o carga de datos.
    """
    try:
        return ssl._create_unverified_context()
    except AttributeError:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

# Configurar fallback SSL a nivel de proceso
try:
    ssl._create_default_https_context = get_resilient_ssl_context
except AttributeError:
    pass

try:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass


_HTTP_TRACE_LOCK = threading.Lock()
_RECENT_HTTP_TRACES = deque(maxlen=400)
_HTTP_TRACE_LISTENERS = []
_TRACE_SEQ = 0


def register_http_trace_listener(callback):
    """Registra un callback(trace_dict) para recibir en tiempo real cada petición y respuesta HTTP."""
    with _HTTP_TRACE_LOCK:
        if callback not in _HTTP_TRACE_LISTENERS:
            _HTTP_TRACE_LISTENERS.append(callback)


def unregister_http_trace_listener(callback):
    """Elimina un callback previamente registrado."""
    with _HTTP_TRACE_LOCK:
        if callback in _HTTP_TRACE_LISTENERS:
            _HTTP_TRACE_LISTENERS.remove(callback)


def get_recent_http_traces() -> list[dict]:
    """Devuelve el historial reciente de peticiones/respuestas HTTP capturadas."""
    with _HTTP_TRACE_LOCK:
        return list(_RECENT_HTTP_TRACES)


def clear_recent_http_traces():
    """Limpia el historial de trazas HTTP en memoria."""
    with _HTTP_TRACE_LOCK:
        _RECENT_HTTP_TRACES.clear()


def _emit_http_trace(
    method: str,
    url: str,
    endpoint: str,
    request_payload,
    status_code,
    response_data,
    ok: bool,
    elapsed_ms: int,
):
    global _TRACE_SEQ
    with _HTTP_TRACE_LOCK:
        _TRACE_SEQ += 1
        trace = {
            "seq": _TRACE_SEQ,
            "timestamp": datetime.now().strftime("%H:%M:%S.%f")[:-3],
            "method": method,
            "url": url,
            "endpoint": endpoint,
            "request_payload": request_payload,
            "status_code": status_code,
            "response_data": response_data,
            "ok": bool(ok),
            "elapsed_ms": int(elapsed_ms),
        }
        _RECENT_HTTP_TRACES.append(trace)
        listeners = list(_HTTP_TRACE_LISTENERS)

    for cb in listeners:
        try:
            cb(trace)
        except Exception:
            pass


class ApiConnectionError(Exception):
    """La API no se pudo alcanzar o devolvió una respuesta no válida."""


class ApiManagerAcontarSacClient:
    BASE_URL = "https://api.acontarsac.com"
    PHOTOS_BASE_URL = "https://admin.acontarsac.com/public"

    ENDPOINTS = {
        "ping": "/query/response/ping",
        "initial_sync": "/query/response/initial_sync",
        "records_by_office": "/query/response/get_records_by_office",
        "dashboard": "/query/response/dashboard",
        "sync_records": "/query/response/sync_records",
        "sync_changes": "/query/response/sync_changes",
        # Esta es la ruta publicada actualmente por el servidor Laravel.
        "update_final_location": "/query/response/update_ubicacion_final",
        "uninventory_record": "/query/response/uninventory_record",
        "update_technical_details": "/query/response/update_technical_details",
        "create_location": "/query/response/create_or_update_location",
        "create_personnel": "/query/response/create_or_update_personnel",
        "create_surplus": "/query/response/create_or_update_surplus",
        "create_user": "/query/response/create_user",
        "login": "/query/response/login",
        "validate_credentials": "/query/response/validate_credentials",
        "upload_photo": "/query/response/upload_photo",
    }

    def __init__(self, base_url=None, photos_base_url=None, timeout=30):
        if not base_url or not photos_base_url:
            try:
                from utils.project_manager import ProjectManager
                active_proj = ProjectManager.get_active_project()
                base_url = base_url or active_proj.get("api_url")
                photos_base_url = photos_base_url or active_proj.get("photos_url")
            except Exception:
                pass
        self.base_url = (base_url or self.BASE_URL).rstrip("/")
        self.photos_base_url = (photos_base_url or self.PHOTOS_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.session = None

    def _ensure_session(self):
        """Garantiza que exista una sesión HTTP configurada con cabeceras JSON."""
        if not hasattr(self, "session") or self.session is None:
            self.session = requests.Session()
            self.session.headers.update({
                "Content-Type": "application/json",
                "Accept": "application/json",
            })

    def _post_json(self, endpoint_key: str, payload: dict) -> dict:
        """Envía una petición POST con JSON y devuelve {'status_code': int, 'data': dict}."""
        self._ensure_session()
        endpoint = self.ENDPOINTS.get(endpoint_key, endpoint_key)
        url = self.base_url + endpoint
        t0 = time.perf_counter()

        try:
            response = None
            for attempt in range(4):
                try:
                    response = self.session.post(url, json=payload, timeout=self.timeout)
                except requests.exceptions.RequestException as req_err:
                    if attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    err_data = {"message": f"Error de conexión HTTP: {req_err}"}
                    _emit_http_trace(
                        method="POST",
                        url=url,
                        endpoint=endpoint,
                        request_payload=payload,
                        status_code=None,
                        response_data=err_data,
                        ok=False,
                        elapsed_ms=int((time.perf_counter() - t0) * 1000),
                    )
                    return {
                        "status_code": None,
                        "network_error": True,
                        "data": err_data,
                    }

                if response.status_code != 429:
                    break
                retry_after = response.headers.get("Retry-After")
                try:
                    wait_secs = max(int(retry_after), 3) if retry_after else (4 * (attempt + 1))
                except (ValueError, TypeError):
                    wait_secs = 4 * (attempt + 1)
                if attempt < 3:
                    time.sleep(min(wait_secs, 30))
            try:
                data = response.json()
            except (json.JSONDecodeError, ValueError):
                data = {
                    "message": (
                        f"Respuesta no válida del servidor (HTTP {response.status_code}). "
                        f"Detalle: {response.text[:400]}"
                    ),
                    "raw_text": response.text[:1000],
                }
            api_ok = (
                (response.status_code in (200, 201))
                and (not isinstance(data, dict) or data.get("success", True) is not False)
                and (not isinstance(data, dict) or data.get("status") != "error")
            )
            _emit_http_trace(
                method="POST",
                url=url,
                endpoint=endpoint,
                request_payload=payload,
                status_code=response.status_code,
                response_data=data,
                ok=api_ok,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            return {
                "status_code": response.status_code,
                "network_error": False,
                "data": data,
            }
        except requests.exceptions.RequestException as e:
            err_data = {"message": f"Error de conexión HTTP: {e}"}
            _emit_http_trace(
                method="POST",
                url=url,
                endpoint=endpoint,
                request_payload=payload,
                status_code=None,
                response_data=err_data,
                ok=False,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            return {
                "status_code": None,
                "network_error": True,
                "data": err_data,
            }

    def get_photo_url(self, ruta_foto: str) -> str:
        """Devuelve la URL completa para descargar o visualizar la foto desde el servidor."""
        if not ruta_foto:
            return ""
        if ruta_foto.startswith("http://") or ruta_foto.startswith("https://"):
            return ruta_foto

        clean = ruta_foto.replace("\\", "/").lstrip("/")
        base = self.photos_base_url.rstrip("/")

        if clean.startswith("uploads/"):
            return f"{base}/{clean}"
        elif clean.startswith("photos/"):
            return f"{base}/uploads/{clean}"
        else:
            return f"{base}/uploads/photos/{clean}"

    def request(self, endpoint, payload=None):
        """Envía JSON y devuelve el sobre {success, message, data} de Laravel."""
        url = self.base_url + endpoint
        req_payload = payload or {}
        t0 = time.perf_counter()

        print("URL:", url)
        print("PAYLOAD:", req_payload)

        body = json.dumps(req_payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "PostmanRuntime/7.55.1",
            },
        )

        status_code = 200
        try:
            with urllib.request.urlopen(
                request,
                timeout=self.timeout,
                context=get_resilient_ssl_context(),
            ) as response:
                status_code = getattr(response, "status", 200)
                raw_response = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            raw_response = error.read().decode("utf-8", errors="replace")
            try:
                err_json = json.loads(raw_response)
            except Exception:
                err_json = {"message": self._message_from_response(raw_response), "raw_text": raw_response[:1000]}
            _emit_http_trace(
                method="POST",
                url=url,
                endpoint=endpoint,
                request_payload=req_payload,
                status_code=error.code,
                response_data=err_json,
                ok=False,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise ApiConnectionError(
                f"HTTP {error.code}: {self._message_from_response(raw_response)}"
            ) from error
        except (urllib.error.URLError, TimeoutError) as error:
            _emit_http_trace(
                method="POST",
                url=url,
                endpoint=endpoint,
                request_payload=req_payload,
                status_code=None,
                response_data={"message": f"No fue posible conectar: {error}"},
                ok=False,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise ApiConnectionError(f"No fue posible conectar: {error}") from error

        try:
            response_data = json.loads(raw_response)
        except json.JSONDecodeError as error:
            _emit_http_trace(
                method="POST",
                url=url,
                endpoint=endpoint,
                request_payload=req_payload,
                status_code=status_code,
                response_data={"message": "La API no devolvió JSON válido.", "raw_text": raw_response[:1000]},
                ok=False,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise ApiConnectionError("La API no devolvió JSON válido.") from error

        if not isinstance(response_data, dict) or "success" not in response_data:
            _emit_http_trace(
                method="POST",
                url=url,
                endpoint=endpoint,
                request_payload=req_payload,
                status_code=status_code,
                response_data=response_data,
                ok=False,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise ApiConnectionError("La respuesta no cumple el contrato de la API.")
        if not response_data["success"]:
            _emit_http_trace(
                method="POST",
                url=url,
                endpoint=endpoint,
                request_payload=req_payload,
                status_code=status_code,
                response_data=response_data,
                ok=False,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise ApiConnectionError(response_data.get("message", "La API rechazó la solicitud."))

        _emit_http_trace(
            method="POST",
            url=url,
            endpoint=endpoint,
            request_payload=req_payload,
            status_code=status_code,
            response_data=response_data,
            ok=True,
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
        )
        return response_data

    def ping(self):
        return self.request(self.ENDPOINTS["ping"])

    def initial_sync(self, limit=10):
        return self.request(self.ENDPOINTS["initial_sync"], {"limit": limit})

    def sync_changes(self, last_sync, limit=10):
        return self.request(
            self.ENDPOINTS["sync_changes"],
            {"last_sync": last_sync, "limit": limit},
        )

    def sync_records(self, records):
        return self.request(self.ENDPOINTS["sync_records"], {"records": records})

    def dashboard(self):
        return self.request(self.ENDPOINTS["dashboard"])

    def validate_credentials(self, usuario, password):
        """Valida credenciales en el servidor central."""
        return self.request(self.ENDPOINTS["validate_credentials"], {"usuario": usuario, "password": password})

    def login(self, usuario, password):
        """Autentica credenciales en la API Laravel."""
        return self.validate_credentials(usuario, password)

    def upload_photo(self, record_id: int, user_id: int, file_path: str) -> dict:
        """Sube una fotografía de un bien al servidor."""
        endpoint = self.ENDPOINTS.get("upload_photo", "/query/response/upload_photo")
        url = self.base_url + endpoint
        req_info = {"id": int(record_id), "user_id": int(user_id), "photo_file": file_path}
        t0 = time.perf_counter()
        try:
            with open(file_path, "rb") as f:
                files = {"photo": f}
                data = {"id": int(record_id), "user_id": int(user_id)}
                resp = requests.post(url, data=data, files=files, timeout=60, verify=False)
                try:
                    payload = resp.json()
                except Exception:
                    payload = {"message": resp.text[:400]}
                ok = (resp.status_code in (200, 201)) and (
                    not isinstance(payload, dict) or payload.get("success", True) is not False
                )
                _emit_http_trace(
                    method="POST (MULTIPART)",
                    url=url,
                    endpoint=endpoint,
                    request_payload=req_info,
                    status_code=resp.status_code,
                    response_data=payload,
                    ok=ok,
                    elapsed_ms=int((time.perf_counter() - t0) * 1000),
                )
                return {"status_code": resp.status_code, "data": payload}
        except Exception as e:
            err_payload = {"message": str(e)}
            _emit_http_trace(
                method="POST (MULTIPART)",
                url=url,
                endpoint=endpoint,
                request_payload=req_info,
                status_code=None,
                response_data=err_payload,
                ok=False,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            return {"status_code": None, "network_error": True, "data": err_payload}

    def update_ubicacion_final(self, record_id: int, codigo_ubicacion_final: str, user_id: int) -> dict:
        """Actualiza la ubicación final inventariada de un bien en el servidor."""
        payload = {
            "id": int(record_id),
            "codigo_ubicacion_final": str(codigo_ubicacion_final),
            "user_id": int(user_id),
        }
        return self._post_json("update_final_location", payload)

    def update_ultima_ubicacion(self, record_id: int, codigo_ubicacion_final: str, user_id: int) -> dict:
        """Compatibilidad semántica para actualizar la ubicación final vigente."""
        return self.update_ubicacion_final(record_id, codigo_ubicacion_final, user_id)

    def uninventory_record(self, record_id: int, user_id: int = 1) -> dict:
        """Des-inventaría un bien en el servidor, limpiando su ubicación final."""
        payload = {
            "id": int(record_id),
            "user_id": int(user_id or 1),
        }
        return self._post_json("uninventory_record", payload)

    def update_technical_details(self, payload: dict) -> dict:
        """Actualiza las especificaciones técnicas (marca, modelo, serie, color, estado, etc.) de un bien."""
        request_body = dict(payload or {})
        raw_user_id = request_body.get("user_id")
        try:
            clean_user_id = int(raw_user_id) if raw_user_id not in (None, "") else 1
        except (ValueError, TypeError):
            clean_user_id = 1
        request_body["user_id"] = clean_user_id if clean_user_id > 0 else 1
        return self._post_json("update_technical_details", request_body)

    def create_or_update_location(self, payload: dict) -> dict:
        """
        Crea o actualiza una ubicación en el servidor (POST /query/response/create_or_update_location).
        Si se incluye 'id' (int), el servidor actualiza el registro existente;
        si se omite o envía None/null, crea un nuevo registro.
        """
        def _opt_str(val):
            if val is None:
                return None
            s = str(val).strip()
            return s if s != "" else None

        raw_id = payload.get("id")
        clean_id = None
        if raw_id is not None and str(raw_id).strip() != "":
            try:
                clean_id = int(raw_id)
            except (ValueError, TypeError):
                clean_id = None

        request_body = {
            "id": clean_id,
            "codigo_ubicacion": str(payload.get("codigo_ubicacion") or "").strip(),
            "local": _opt_str(payload.get("local")),
            "area": _opt_str(payload.get("area")),
            "oficina": _opt_str(payload.get("oficina")),
            "piso": _opt_str(payload.get("piso")),
            "direccion": _opt_str(payload.get("direccion")),
            "codigo_personal": _opt_str(payload.get("codigo_personal")),
        }
        return self._post_json("create_location", request_body)

    def create_or_update_personnel(self, payload: dict) -> dict:
        """
        Crea o actualiza un registro de personal/responsable en el servidor
        (POST /query/response/create_or_update_personnel).
        Si se incluye 'id' (int), el servidor actualiza el registro existente (incluyendo su codigo_personal/DNI);
        si 'id' es None/null, crea o actualiza por codigo_personal.
        """
        raw_id = payload.get("id")
        clean_id = None
        if raw_id is not None and str(raw_id).strip() != "":
            try:
                clean_id = int(raw_id)
            except (ValueError, TypeError):
                clean_id = None

        request_body = {
            "id": clean_id,
            "codigo_personal": str(payload.get("codigo_personal") or "").strip(),
            "nombres": str(payload.get("nombres") or "").strip(),
            "apellidos": str(payload.get("apellidos") or "").strip(),
            "cargo": str(payload.get("cargo") or "").strip() or None,
            "oficina": str(payload.get("oficina") or "").strip() or None,
            "telefono": str(payload.get("telefono") or "").strip() or None,
            "email": str(payload.get("email") or "").strip() or None,
            "estado": str(payload.get("estado") if payload.get("estado") is not None else "1"),
        }
        return self._post_json("create_personnel", request_body)

    def create_or_update_surplus(self, payload: dict) -> dict:
        """Crea o actualiza un bien sobrante en el servidor."""
        return self._post_json("create_surplus", payload)

    def create_user(self, payload: dict) -> dict:
        """
        Crea un nuevo usuario en el servidor (POST /query/response/create_user).
        Payload esperado:
        {
            "apellidos": "MASIAS AZA",
            "correo": "kmat95174@gmail.com",
            "estado": 1,
            "nombres": "JHON",
            "password": "1234",
            "rol": "operador",
            "usuario": "jhon"
        }
        """
        request_body = {
            "apellidos": str(payload.get("apellidos") or "").strip(),
            "correo": str(payload.get("correo") or "").strip(),
            "estado": int(payload.get("estado", 1) if payload.get("estado") is not None else 1),
            "nombres": str(payload.get("nombres") or "").strip(),
            "password": str(payload.get("password") or ""),
            "rol": str(payload.get("rol") or "operador").strip().lower(),
            "usuario": str(payload.get("usuario") or "").strip(),
        }
        return self._post_json("create_user", request_body)

    @staticmethod
    def _message_from_response(raw_response):
        try:
            return json.loads(raw_response).get("message", raw_response)
        except json.JSONDecodeError:
            return raw_response[:300]


def current_sync_timestamp():
    """Formato que Laravel acepta para el campo last_sync."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
