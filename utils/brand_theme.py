"""
Identidad visual corporativa sutil (Opción 4: Acentos y Tinte Suave) para AcontarSoft.
Color corporativo principal: #E30613
- Filete superior fino (2 px) en todas las ventanas.
- Foco en campos activos en #E30613.
- Pestañas activas en #B91C1C y selección suave de tablas en #FDE8E8.
- Etiquetas/píldoras informativas en tinte rubí ultra-suave (#FFF5F5 / #FECACA).
- Sin botones rojos chillones (acciones principales sobrias en grafito/neutro).
"""

import tkinter as tk
from tkinter import ttk

BRAND_RED = "#E30613"
BRAND_RED_DARK = "#B91C1C"
BRAND_RED_TEXT = "#991B1B"
BRAND_RED_SOFT = "#FFF5F5"
BRAND_RED_SELECT = "#FDE8E8"
BRAND_RED_BORDER = "#FECACA"
BRAND_SLATE_BTN = "#1E293B"
BRAND_SLATE_BTN_HOVER = "#0F172A"

_HOOK_INSTALADO = False


def aplicar_estilos_opcion4(widget=None):
    """
    Aplica estilos ttk consistentes con la Opción 4 (Acentos y Tinte Suave):
    - Pestaña activa de Notebook en tono rubí oscuro (#B91C1C) negrita.
    - Selección suave de filas en Treeview (#FDE8E8 con texto oscuro legible).
    """
    try:
        style = ttk.Style(widget) if widget is not None else ttk.Style()
        style.configure(
            "TNotebook.Tab",
            padding=(10, 4),
            font=("Segoe UI", 9),
            foreground="#475569",
        )
        style.map(
            "TNotebook.Tab",
            foreground=[("selected", BRAND_RED_DARK), ("active", "#0f172a")],
        )
        style.map(
            "Treeview",
            background=[("selected", BRAND_RED_SELECT)],
            foreground=[("selected", "#0f172a")],
        )
    except Exception:
        pass


def aplicar_foco_rojo_entry(entry_widget, border_idle: str = "#cbd5e1"):
    """
    Resalta sutilmente un `tk.Entry` con borde #E30613 al recibir foco.
    """
    try:
        entry_widget.configure(
            highlightbackground=border_idle,
            highlightcolor=BRAND_RED,
            highlightthickness=1,
            relief="solid",
            bd=0,
        )
        entry_widget.bind(
            "<FocusIn>",
            lambda _e, w=entry_widget: w.configure(highlightthickness=2, highlightcolor=BRAND_RED),
            add="+",
        )
        entry_widget.bind(
            "<FocusOut>",
            lambda _e, w=entry_widget, b=border_idle: w.configure(highlightthickness=1, highlightbackground=b),
            add="+",
        )
    except Exception:
        pass


def envolver_ttk_con_foco(parent, entry_factory, bg: str = "#ffffff", border_idle: str = "#cbd5e1"):
    """
    Envuelve un `ttk.Entry` (u otro widget ttk) dentro de un marco fino de 1 px que
    cambia suavemente a borde #E30613 cuando el campo recibe foco.
    Retorna `(frame_wrapper, widget)`.
    """
    wrap = tk.Frame(
        parent,
        bg=bg,
        highlightbackground=border_idle,
        highlightcolor=BRAND_RED,
        highlightthickness=1,
        bd=0,
    )
    widget = entry_factory(wrap)
    widget.pack(fill="both", expand=True)

    def _on_in(_e):
        try:
            wrap.configure(highlightbackground=BRAND_RED, highlightcolor=BRAND_RED, highlightthickness=2)
        except Exception:
            pass

    def _on_out(_e):
        try:
            wrap.configure(highlightbackground=border_idle, highlightcolor=BRAND_RED, highlightthickness=1)
        except Exception:
            pass

    widget.bind("<FocusIn>", _on_in, add="+")
    widget.bind("<FocusOut>", _on_out, add="+")
    return wrap, widget


def estilizar_pildora_suave(label_widget):
    """Aplica el estilo de etiqueta/píldora con tinte rubí suave (#FFF5F5 / #B91C1C)."""
    try:
        label_widget.configure(
            bg=BRAND_RED_SOFT,
            fg=BRAND_RED_DARK,
            highlightbackground=BRAND_RED_BORDER,
            highlightthickness=1,
            bd=0,
            relief="flat",
        )
    except Exception:
        pass


def aplicar_acento_ventana(win, altura: int = 2):
    """
    Coloca un filete superior muy sutil (2 px) en el color corporativo #E30613
    sobre una ventana Tk o Toplevel usando `place()` para no interferir con
    layouts basados en `pack()` o `grid()`.
    Omite popups sin bordes (`overrideredirect(True)`), como autocompletados y tooltips.
    """
    if win is None:
        return

    def _dibujar():
        try:
            if not win.winfo_exists():
                return
            if bool(win.overrideredirect()):
                return
            if getattr(win, "_brand_accent_bar", None) is not None:
                bar = win._brand_accent_bar
                if bar.winfo_exists():
                    bar.lift()
                    return
            bar = tk.Frame(win, bg=BRAND_RED, height=altura, bd=0, highlightthickness=0)
            bar.place(relx=0.0, rely=0.0, relwidth=1.0, height=altura)
            bar.lift()
            win._brand_accent_bar = bar
        except Exception:
            pass

    try:
        win.after_idle(_dibujar)
        win.after(120, _dibujar)
    except Exception:
        pass


def agregar_acento_izquierdo(parent, ancho: int = 3, padx=(0, 10), pady=1):
    """Helper opcional para una fina barra vertical corporativa (#E30613)."""
    bar = tk.Frame(parent, bg=BRAND_RED, width=ancho, bd=0, highlightthickness=0)
    bar.pack(side="left", fill="y", padx=padx, pady=pady)
    return bar


def instalar_acento_global_toplevel(altura: int = 2):
    """
    Aplica automáticamente el filete superior corporativo (#E30613) y los estilos
    de Opción 4 a todas las ventanas secundarias (`tk.Toplevel`) de la aplicación.
    """
    global _HOOK_INSTALADO
    if _HOOK_INSTALADO:
        return
    _HOOK_INSTALADO = True

    orig_init = tk.Toplevel.__init__

    def _patched_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        aplicar_acento_ventana(self, altura=altura)
        try:
            self.after_idle(lambda w=self: aplicar_estilos_opcion4(w) if w.winfo_exists() else None)
        except Exception:
            pass

    tk.Toplevel.__init__ = _patched_init
