import os
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import messagebox as mb, ttk
import cv2
from PIL import Image, ImageTk

try:
    from pyzbar.pyzbar import decode as pyzbar_decode
    HAS_PYZBAR = True
except Exception:
    pyzbar_decode = None
    HAS_PYZBAR = False

try:
    import winsound
    HAS_WINSOUND = True
except Exception:
    winsound = None
    HAS_WINSOUND = False

from db.query import agregar_foto_bien, buscar_bien
from funciones.data_exif import insertar_metadatos
from utils.helpers import resource_path


def play_sound_async(sound_file="./sound/beep.mp3"):
    """Reproduce el sonido de confirmación en un hilo separado sin bloquear la interfaz."""
    def _worker():
        full_path = resource_path(sound_file) if not os.path.exists(sound_file) else sound_file
        if os.path.exists(full_path):
            try:
                os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
                import pygame
                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                pygame.mixer.music.load(full_path)
                pygame.mixer.music.play()
                return
            except Exception:
                pass
        if HAS_WINSOUND:
            try:
                winsound.Beep(1350, 100)
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True).start()


class EmbeddedScannerWidget(ttk.LabelFrame):
    """
    Widget de escáner integrado en gui_app.py que recorta la imagen de la cámara
    exclusivamente al área rectangular de una etiqueta patrimonial (formato visor de etiqueta).
    """

    # Dimensiones del visor recortado al tamaño de una etiqueta patrimonial
    LABEL_VIEW_W = 230
    LABEL_VIEW_H = 82

    def __init__(self, parent, frame_app=None, on_close=None):
        super().__init__(
            parent,
            text=" 🏷️ Visor de Etiqueta (Cámara) ",
            style="Card.TLabelframe",
            padding=(6, 4),
        )
        self.frame_app = frame_app
        self.on_close = on_close

        self.camera = None
        self.is_running = False
        self.is_paused = False
        self._frame_count = 0
        self._last_full_frame = None
        self._last_crop_frame = None
        self._last_code = ""
        self._last_scan_ts = 0.0
        self._cooldown_sec = 2.5
        self._flash_frames = 0
        self._after_id = None
        self._camaras_detectadas = False

        # Detectores de OpenCV y filtro CLAHE
        self._qr_detector = cv2.QRCodeDetector()
        self._cv_barcode_detector = None
        if hasattr(cv2, "barcode") and hasattr(cv2.barcode, "BarcodeDetector"):
            try:
                self._cv_barcode_detector = cv2.barcode.BarcodeDetector()
            except Exception:
                self._cv_barcode_detector = None
        self._clahe = cv2.createCLAHE(clipLimit=2.4, tileGridSize=(8, 8))

        # Variables de control
        self.nun_cam = tk.StringVar(value="Cám. 0")
        self.zoom_var = tk.DoubleVar(value=1.0)
        self.modo_accion_var = tk.StringVar(value="Registrar")
        self.modo_continuo_var = tk.BooleanVar(value=True)
        self.auto_foto_var = tk.BooleanVar(value=False)

        self.estado_var = tk.StringVar(value="⏳ Iniciando...")
        self.info_resumen_var = tk.StringVar(value="Encuadre la etiqueta en la ranura")
        self.info_cod_var = tk.StringVar(value="")

        self._build_ui()

    def _build_ui(self):
        container = tk.Frame(self, bg="#ffffff", width=self.LABEL_VIEW_W + 6)
        container.pack(fill="both", expand=True)

        # 1. Fila superior: Selector de cámara, recarga, zoom, estado y cerrar
        top_bar = tk.Frame(container, bg="#ffffff")
        top_bar.pack(side="top", fill="x", pady=(0, 3))

        self.cbxCam = ttk.Combobox(
            top_bar,
            textvariable=self.nun_cam,
            width=7,
            state="readonly",
            font=("Segoe UI", 8),
        )
        self.cbxCam.pack(side="left", padx=(0, 2))
        self.cbxCam.bind("<<ComboboxSelected>>", lambda _e: self.init_camera())

        btn_reload = ttk.Button(
            top_bar,
            text="🔄",
            width=2,
            command=self.init_camera,
        )
        btn_reload.pack(side="left", padx=(0, 3))

        for z_val, z_txt in ((1.0, "1x"), (1.5, "1.5x"), (2.0, "2x")):
            rb = tk.Radiobutton(
                top_bar,
                text=z_txt,
                variable=self.zoom_var,
                value=z_val,
                bg="#ffffff",
                fg="#334155",
                selectcolor="#eff6ff",
                activebackground="#ffffff",
                font=("Segoe UI", 7, "bold"),
                indicatoron=False,
                padx=3,
                pady=0,
                bd=1,
                relief="solid",
            )
            rb.pack(side="left", padx=1)

        btn_cerrar = tk.Label(
            top_bar,
            text="✕",
            bg="#fee2e2",
            fg="#b91c1c",
            font=("Segoe UI", 8, "bold"),
            padx=5,
            pady=1,
            cursor="hand2",
            relief="solid",
            bd=1,
        )
        btn_cerrar.pack(side="right", padx=(2, 0))
        btn_cerrar.bind("<Button-1>", lambda _e: self.detener_y_ocultar())

        self.lbl_estado = tk.Label(
            top_bar,
            textvariable=self.estado_var,
            bg="#f1f5f9",
            fg="#0284c7",
            font=("Segoe UI", 8, "bold"),
            padx=4,
            pady=1,
        )
        self.lbl_estado.pack(side="right", padx=2)

        # 2. Ranura de cámara recortada exactamente al tamaño de una etiqueta (230 x 82 px)
        slot_outer = tk.Frame(container, bg="#ffffff")
        slot_outer.pack(side="top", pady=3)

        self.video_card = tk.Frame(
            slot_outer,
            bg="#0f172a",
            bd=2,
            relief="solid",
            width=self.LABEL_VIEW_W,
            height=self.LABEL_VIEW_H,
        )
        self.video_card.pack()
        self.video_card.pack_propagate(False)

        self.opencv_label = tk.Label(
            self.video_card,
            text="🏷️ Iniciando visor de etiqueta...",
            bg="#0f172a",
            fg="#94a3b8",
            font=("Segoe UI", 8),
        )
        self.opencv_label.pack(fill="both", expand=True)

        # 3. Cintillo de lectura en vivo
        info_strip = tk.Frame(container, bg="#eff6ff", bd=1, relief="solid", padx=4, pady=2)
        info_strip.pack(side="top", fill="x", pady=2)

        self.lbl_resumen = tk.Label(
            info_strip,
            textvariable=self.info_resumen_var,
            bg="#eff6ff",
            fg="#1e3a8a",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        self.lbl_resumen.pack(fill="x")

        # 4. Controles inferiores compactos
        bot_bar = tk.Frame(container, bg="#ffffff")
        bot_bar.pack(side="top", fill="x", pady=(2, 0))

        self.btn_pausa = ttk.Button(
            bot_bar,
            text="⏸ Pausa",
            width=7,
            command=self.toggle_pausa,
        )
        self.btn_pausa.pack(side="left", padx=(0, 2))

        self.btn_foto_manual = ttk.Button(
            bot_bar,
            text="📸 Foto",
            width=6,
            command=self.capturar_foto_manual,
        )
        self.btn_foto_manual.pack(side="left", padx=(0, 3))

        cbx_accion = ttk.Combobox(
            bot_bar,
            textvariable=self.modo_accion_var,
            values=["Registrar", "Consultar"],
            state="readonly",
            width=8,
            font=("Segoe UI", 8),
        )
        cbx_accion.pack(side="left", padx=(0, 2))

        tk.Checkbutton(
            bot_bar,
            text="Cont.",
            variable=self.modo_continuo_var,
            bg="#ffffff",
            fg="#334155",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=0)

        tk.Checkbutton(
            bot_bar,
            text="Foto",
            variable=self.auto_foto_var,
            bg="#ffffff",
            fg="#334155",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=0)

    # -------------------------------------------------------------------------
    # ENCENDIDO / APAGADO DEL WIDGET INTEGRADO
    # -------------------------------------------------------------------------
    def activar(self):
        if not self._camaras_detectadas:
            threading.Thread(target=self._detectar_camaras_bg, daemon=True).start()
        elif not self.is_running:
            self.init_camera()

    def detener_y_ocultar(self):
        self._detener_loop()
        self._liberar_camara()
        if callable(self.on_close):
            self.on_close()

    def _abrir_captura_cv(self, cam_index):
        if os.name == "nt" and hasattr(cv2, "CAP_DSHOW"):
            cap = cv2.VideoCapture(cam_index, cv2.CAP_DSHOW)
            if cap is not None and cap.isOpened():
                return cap
        return cv2.VideoCapture(cam_index)

    def _detectar_camaras_bg(self):
        encontradas = []
        for idx in range(4):
            try:
                if self.is_running and self.camera is not None and idx == self._indice_camara_actual():
                    encontradas.append(f"Cám. {idx}")
                    continue
                cap = self._abrir_captura_cv(idx)
                if cap is not None and cap.isOpened():
                    encontradas.append(f"Cám. {idx}")
                    cap.release()
                elif cap is not None:
                    cap.release()
            except Exception:
                pass

        self._camaras_detectadas = True

        def _actualizar_ui():
            if not self.winfo_exists():
                return
            if not encontradas:
                self.cbxCam["values"] = ["Cám. 0"]
                self.nun_cam.set("Cám. 0")
                self.estado_var.set("⚠️ Sin cám.")
            else:
                self.cbxCam["values"] = encontradas
                if self.nun_cam.get() not in encontradas:
                    self.nun_cam.set(encontradas[0])
                if not self.is_running:
                    self.init_camera()

        try:
            self.after(0, _actualizar_ui)
        except Exception:
            pass

    def _indice_camara_actual(self):
        raw = str(self.nun_cam.get() or "0").strip()
        for token in raw.replace(".", " ").split():
            if token.isdigit():
                return int(token)
        return 0

    def init_camera(self):
        cam_idx = self._indice_camara_actual()
        self._detener_loop()
        self._liberar_camara()

        self.estado_var.set(f"⏳ Cám. {cam_idx}")
        self.update_idletasks()

        try:
            self.camera = self._abrir_captura_cv(cam_idx)
            if self.camera is None or not self.camera.isOpened():
                self.estado_var.set("❌ Error")
                return

            self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            self.camera.set(cv2.CAP_PROP_AUTOFOCUS, 1)

            self.is_running = True
            self.is_paused = False
            self.btn_pausa.config(text="⏸ Pausa")
            self.estado_var.set("🟢 Activo")
            self.show_frame()
        except Exception:
            self.estado_var.set("❌ Error")

    def toggle_pausa(self):
        if not self.is_running:
            self.init_camera()
            return
        self.is_paused = not self.is_paused
        if self.is_paused:
            self.btn_pausa.config(text="▶ Seguir")
            self.estado_var.set("⏸ Pausa")
        else:
            self.btn_pausa.config(text="⏸ Pausa")
            self.estado_var.set("🟢 Activo")

    # -------------------------------------------------------------------------
    # RECORTE EXCLUSIVO AL TAMAÑO DE LA ETIQUETA (FRANJA CENTRAL)
    # -------------------------------------------------------------------------
    def _recortar_zona_etiqueta(self, frame):
        """
        Recorta únicamente la franja central del fotograma con proporción de etiqueta (~2.8:1),
        descartando todo el entorno innecesario de la cámara.
        """
        h, w = frame.shape[:2]
        zoom = float(self.zoom_var.get() or 1.0)

        # Franja horizontal central (proporción etiqueta de código de barras)
        # Con zoom 1x toma el 62% del ancho central y 28% del alto central
        frac_w = min(0.75, 0.62 / max(1.0, zoom * 0.75))
        frac_h = min(0.40, 0.26 / max(1.0, zoom * 0.75))

        crop_w = max(140, int(w * frac_w))
        crop_h = max(55, int(h * frac_h))

        x1 = max(0, (w - crop_w) // 2)
        y1 = max(0, (h - crop_h) // 2)
        crop = frame[y1:y1 + crop_h, x1:x1 + crop_w]
        return crop.copy()

    def show_frame(self):
        if not self.is_running or not self.winfo_exists():
            return

        if not self.is_paused and self.camera is not None:
            ret, frame = self.camera.read()
            if ret and frame is not None:
                self._last_full_frame = frame.copy()
                self._frame_count += 1

                # Recortar la cámara únicamente al tamaño/forma de la etiqueta
                label_crop = self._recortar_zona_etiqueta(frame)
                self._last_crop_frame = label_crop.copy()

                annotated_crop, detections = self.process_label_crop(label_crop)

                if detections:
                    codigo_detectado = detections[0]["data"]
                    ahora = time.time()
                    es_repetido_reciente = (
                        codigo_detectado == self._last_code
                        and (ahora - self._last_scan_ts) < self._cooldown_sec
                    )
                    if not es_repetido_reciente:
                        self._last_code = codigo_detectado
                        self._last_scan_ts = ahora
                        self._flash_frames = 7
                        self._manejar_codigo_detectado(codigo_detectado, self._last_full_frame)

                self._render_crop_en_label(annotated_crop)

        self._after_id = self.after(20, self.show_frame)

    def _decodificar_imagen(self, img):
        resultados = []
        if HAS_PYZBAR and pyzbar_decode is not None:
            try:
                for obj in pyzbar_decode(img):
                    texto = obj.data.decode("utf-8", errors="ignore").strip()
                    if texto:
                        x, y, w, h = obj.rect
                        resultados.append({
                            "data": texto,
                            "type": str(getattr(obj, "type", "BARCODE")),
                            "rect": (x, y, w, h),
                        })
            except Exception:
                pass

        if not resultados and self._qr_detector is not None:
            try:
                data, bbox, _ = self._qr_detector.detectAndDecode(img)
                if data and str(data).strip() and bbox is not None:
                    pts = bbox[0].astype(int)
                    x_min, y_min = int(pts[:, 0].min()), int(pts[:, 1].min())
                    x_max, y_max = int(pts[:, 0].max()), int(pts[:, 1].max())
                    resultados.append({
                        "data": str(data).strip(),
                        "type": "QR",
                        "rect": (x_min, y_min, max(10, x_max - x_min), max(10, y_max - y_min)),
                    })
            except Exception:
                pass

        if not resultados and self._cv_barcode_detector is not None:
            try:
                res_bc = self._cv_barcode_detector.detectAndDecode(img)
                if isinstance(res_bc, tuple) and len(res_bc) >= 3:
                    retval, decoded_info, points = res_bc[0], res_bc[1], res_bc[-1]
                    if retval and decoded_info:
                        for idx, txt in enumerate(decoded_info):
                            if txt and str(txt).strip():
                                rect = (10, 10, 120, 40)
                                if points is not None and idx < len(points):
                                    pts = points[idx].astype(int)
                                    x_min, y_min = int(pts[:, 0].min()), int(pts[:, 1].min())
                                    x_max, y_max = int(pts[:, 0].max()), int(pts[:, 1].max())
                                    rect = (x_min, y_min, max(10, x_max - x_min), max(10, y_max - y_min))
                                resultados.append({
                                    "data": str(txt).strip(),
                                    "type": "BARCODE",
                                    "rect": rect,
                                })
            except Exception:
                pass

        return resultados

    def process_label_crop(self, crop_bgr):
        """Decodifica sobre el recorte de la etiqueta y dibuja la línea guía tipo láser."""
        ch, cw = crop_bgr.shape[:2]
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)

        # Paso 1: Decodificar recorte directo
        detections = self._decodificar_imagen(gray)

        # Paso 2: Realce CLAHE y ampliación 1.5x del recorte de etiqueta
        if not detections:
            enhanced = self._clahe.apply(gray)
            detections = self._decodificar_imagen(enhanced)

            if not detections and (self._frame_count % 2 == 0):
                up = cv2.resize(enhanced, None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC)
                up_dets = self._decodificar_imagen(up)
                for d in up_dets:
                    dx, dy, dw, dh = d["rect"]
                    d["rect"] = (int(dx / 1.6), int(dy / 1.6), int(dw / 1.6), int(dh / 1.6))
                detections = up_dets

            if not detections and (self._frame_count % 3 == 0):
                thresh = cv2.adaptiveThreshold(
                    enhanced, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 25, 6
                )
                detections = self._decodificar_imagen(thresh)

        # Línea láser central y marco de etiqueta
        leido = bool(detections) or self._flash_frames > 0
        if self._flash_frames > 0:
            self._flash_frames -= 1

        mid_y = ch // 2
        if leido:
            # Marco verde de confirmación
            cv2.rectangle(crop_bgr, (2, 2), (cw - 3, ch - 3), (34, 197, 94), 3)
            cv2.line(crop_bgr, (12, mid_y), (cw - 12, mid_y), (34, 197, 94), 1)
        else:
            # Línea guía láser roja sutil en el centro de la ranura
            overlay = crop_bgr.copy()
            cv2.line(overlay, (14, mid_y), (cw - 14, mid_y), (0, 60, 255), 1)
            cv2.addWeighted(overlay, 0.55, crop_bgr, 0.45, 0, crop_bgr)

        for det in detections:
            x, y, bw, bh = det["rect"]
            texto = det["data"]
            cv2.rectangle(crop_bgr, (x, y), (x + bw, y + bh), (0, 230, 118), 2)
            cv2.putText(
                crop_bgr,
                texto,
                (max(4, x), max(14, y - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 255, 140),
                2,
            )

        return crop_bgr, detections

    def _render_crop_en_label(self, crop_bgr):
        try:
            crop_rgb = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)
            img = Image.fromarray(crop_rgb)
            img = img.resize((self.LABEL_VIEW_W, self.LABEL_VIEW_H), Image.Resampling.BILINEAR)

            imgtk = ImageTk.PhotoImage(image=img)
            self.opencv_label.imgtk = imgtk
            self.opencv_label.configure(image=imgtk, text="")
        except Exception:
            pass

    def _manejar_codigo_detectado(self, barcode_info, frame_capturado=None):
        codigo = str(barcode_info or "").strip()
        if not codigo:
            return

        play_sound_async()
        self.info_cod_var.set(codigo)

        data = buscar_bien(codigo, 1)
        existe = bool(data)
        if existe:
            fila = data[0]
            denom = str(fila[0] or "SIN DENOMINACIÓN")
            inv_actual = str(fila[1] or "").strip()
        else:
            denom = "No encontrado"
            inv_actual = ""

        if self.auto_foto_var.get() and frame_capturado is not None:
            self._guardar_y_asociar_foto(codigo, frame_capturado.copy(), data)

        estado_hist = "Consultado"
        if self.frame_app is not None:
            try:
                self.frame_app.codi.set(codigo)
                if existe:
                    self.frame_app.buscar_cod(silencioso=True)

                if self.modo_accion_var.get() == "Registrar":
                    ficha_actual = self.frame_app.valor.get().strip()
                    if not ficha_actual:
                        estado_hist = "⚠️ Sin Ficha"
                    elif not existe:
                        estado_hist = "❌ No existe"
                    elif inv_actual:
                        estado_hist = f"ℹ️ Ya en F.{inv_actual}"
                    else:
                        self.frame_app.id.set(codigo)
                        self.frame_app.registrar(ficha_actual, codigo)
                        estado_hist = f"✅ F.{ficha_actual}"
                else:
                    estado_hist = f"🔍 F.{inv_actual}" if inv_actual else "🔍 Libre"
            except Exception:
                estado_hist = "⚠️ Error"

        denom_corta = (denom[:18] + "…") if len(denom) > 19 else denom
        self.info_resumen_var.set(f"{estado_hist} | [{codigo}] {denom_corta}")

        if not self.modo_continuo_var.get() and not self.is_paused:
            self.toggle_pausa()
            self.estado_var.set("⏸ Leído")
        else:
            self.estado_var.set(f"✅ {codigo}")

    def capturar_foto_manual(self):
        frame_guardar = self._last_full_frame if self._last_full_frame is not None else self._last_crop_frame
        if frame_guardar is None:
            mb.showwarning("Cámara no lista", "Aún no hay imagen disponible.", parent=self)
            return

        codigo = self.info_cod_var.get().strip()
        if not codigo and self.frame_app is not None:
            codigo = self.frame_app.codi.get().strip() or self.frame_app.id.get().strip()

        if not codigo:
            mb.showinfo(
                "Seleccione un bien",
                "Escanee un código o seleccione un bien en la tabla principal.",
                parent=self,
            )
            return

        data = buscar_bien(codigo, 1)
        ruta = self._guardar_y_asociar_foto(codigo, frame_guardar.copy(), data)
        if ruta:
            play_sound_async()
            self.info_resumen_var.set(f"📸 Foto guardada [{codigo}]")

    def _guardar_y_asociar_foto(self, codigo, frame_bgr, data_bien=None):
        try:
            if data_bien:
                denom = str(data_bien[0][0] or "---")[:55]
                lugar = str(data_bien[0][12] or "---")[:55]
                cod_pat = str(data_bien[0][15] or codigo)
            else:
                denom = "---"
                lugar = "---"
                cod_pat = codigo

            h, w = frame_bgr.shape[:2]
            overlay = frame_bgr.copy()
            cv2.rectangle(overlay, (0, h - 68), (w, h), (15, 23, 42), -1)
            cv2.addWeighted(overlay, 0.72, frame_bgr, 0.28, 0, frame_bgr)

            fecha_txt = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            cv2.putText(
                frame_bgr,
                f"ID: {cod_pat} ({codigo})   |   {fecha_txt}",
                (10, h - 46),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (56, 189, 248),
                1,
            )
            cv2.putText(
                frame_bgr,
                f"Bien: {denom}",
                (10, h - 26),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.46,
                (255, 255, 255),
                1,
            )
            cv2.putText(
                frame_bgr,
                f"Ubic: {lugar}",
                (10, h - 8),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.44,
                (203, 213, 225),
                1,
            )

            photos_dir = (
                getattr(self.frame_app, "photos_dir", None)
                if self.frame_app is not None
                else None
            ) or os.path.abspath("./photos")
            os.makedirs(photos_dir, exist_ok=True)

            ts_suffix = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_code = "".join(c for c in str(codigo) if c.isalnum() or c in ("-", "_"))
            image_name = os.path.join(photos_dir, f"code_{safe_code}_{ts_suffix}.jpg")
            cv2.imwrite(image_name, frame_bgr)

            try:
                insertar_metadatos(codigo, image_name)
            except Exception:
                pass

            if data_bien:
                try:
                    agregar_foto_bien(codigo, image_name, photos_dir=photos_dir)
                    if self.frame_app is not None:
                        self.frame_app._cargar_fotos_bien_sutil()
                        self.frame_app._refrescar_celda_foto_en_tree(
                            codigo, len(self.frame_app.fotos_bien_actual)
                        )
                except Exception:
                    pass

            return image_name
        except Exception as e:
            print(f"⚠️ Error al guardar foto de cámara: {e}")
            return None

    def _detener_loop(self):
        self.is_running = False
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _liberar_camara(self):
        if self.camera is not None:
            try:
                self.camera.release()
            except Exception:
                pass
            self.camera = None


class Window_scanner(tk.Toplevel):
    """Respaldo en ventana flotante con el mismo recorte al tamaño de la etiqueta."""

    def __init__(self, frame_app=None, root=None):
        parent = root or (getattr(frame_app, "root", None) if frame_app else None)
        super().__init__(parent)
        self.title("🏷️ Escáner de Etiqueta")
        self.geometry("260x185")
        self.configure(bg="#f8fafc")
        self.widget = EmbeddedScannerWidget(self, frame_app=frame_app, on_close=self.destroy)
        self.widget.pack(fill="both", expand=True, padx=4, pady=4)
        self.protocol("WM_DELETE_WINDOW", self.widget.detener_y_ocultar)
        self.widget.activar()
