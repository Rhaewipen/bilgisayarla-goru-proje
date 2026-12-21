"""Satranç tahtası tanıma - masaüstü uygulaması (istemci).

Fotoğrafı sunucuya gönderir; sunucudaki model taşları ve tahtayı bulup dizilimi döndürür.
Solda oynanabilir dijital tahta (cburnett taşları, tüm satranç kuralları: python-chess) ve Stockfish
değerlendirme çubuğu; sağda fotoğraf, FEN, konum ayarları (hamle sırası, rok) ve konumun geçtiği maçlar.

Çalıştırma:
    pip install -r requirements.txt
    python satranc.py                        # sunucu: ayarlar.json'daki adres, yoksa http://127.0.0.1:8000
    python satranc.py --sunucu http://192.168.1.20:8000 --foto tahta.jpg
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import chess
import chess.engine
import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont, ImageTk

HERE = Path(__file__).resolve().parent
AYAR = HERE / "ayarlar.json"
VARSAYILAN_SUNUCU = "http://127.0.0.1:8000"

BG, PANEL, BAR = "#262421", "#302e2b", "#1f1e1c"
INK, MUTED = "#e8e6e3", "#9c9893"
GREEN, RED = "#629924", "#d64f4f"
LIGHT, DARK = (240, 217, 181), (181, 136, 99)          # lichess kahverengi tahta
LASTMOVE = (205, 210, 106)                              # son hamle vurgusu (karışım hedefi)
SELECT = (20, 85, 30)


# ---------------------------------------------------------------- yardımcılar
def homography(src, dst):
    a = []
    for (x, y), (u, v) in zip(src, dst):
        a.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
        a.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    _, _, vt = np.linalg.svd(np.asarray(a, float))
    h = vt[-1].reshape(3, 3)
    return h / h[2, 2]


def apply_h(h, pts):
    p = np.c_[np.asarray(pts, float), np.ones(len(pts))] @ h.T
    return p[:, :2] / p[:, 2:3]


def load_settings():
    try:
        return json.loads(AYAR.read_text(encoding="utf-8"))
    except Exception:
        return {}


def blend(a, b, t):
    return tuple(int(round(x * (1 - t) + y * t)) for x, y in zip(a, b))


def _font(size):
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            pass
    return ImageFont.load_default()


# python-chess 1.x ve 2.x sürümlerindeki durum bayrakları -> Türkçe açıklama
_STATUS_TR = [
    ("NO_WHITE_KING", "Beyaz şah yok"), ("NO_BLACK_KING", "Siyah şah yok"),
    ("MISSING_KING", "Şahlardan biri eksik"), ("TOO_MANY_KINGS", "Bir tarafta birden fazla şah var"),
    ("TOO_MANY_WHITE_PAWNS", "Beyazın 8'den fazla piyonu var"), ("TOO_MANY_BLACK_PAWNS", "Siyahın 8'den fazla piyonu var"),
    ("TOO_MANY_WHITE_PIECES", "Beyazın 16'dan fazla taşı var"), ("TOO_MANY_BLACK_PIECES", "Siyahın 16'dan fazla taşı var"),
    ("TOO_MUCH_MATERIAL", "Bir tarafta olabileceğinden fazla taş var"),
    ("PAWNS_ON_BACKRANK", "1. veya 8. sırada piyon var"),
    ("OPPOSITE_CHECK", "Hamle sırası olmayan tarafın şahı tehdit altında: hamle sırasını değiştir"),
    ("TOO_MANY_CHECKERS", "Mümkün olmayan bir şah çekme durumu var"),
    ("IMPOSSIBLE_CHECK", "Mümkün olmayan bir şah çekme durumu var"),
    ("EMPTY", "Tahta boş"), ("EMPTY_BOARD", "Tahta boş"),
]


def status_messages(board: chess.Board):
    st = board.status()
    out = []
    for name, msg in _STATUS_TR:
        flag = getattr(chess, "STATUS_" + name, None)
        if flag and st & flag and msg not in out:
            out.append(msg)
    if "Şahlardan biri eksik" in out:       # 2.x: hangisi eksik, kendimiz söyleyelim
        out.remove("Şahlardan biri eksik")
        for color, nm in ((chess.WHITE, "Beyaz"), (chess.BLACK, "Siyah")):
            if not board.pieces(chess.KING, color):
                out.insert(0, f"{nm} şah yok")
    return out


class PieceImages:
    """cburnett taşları (taslar/*.png); boyuta göre önbellekli PIL ve Tk görüntüleri."""

    def __init__(self, folder: Path):
        self.src = {}
        for p in folder.glob("*.png"):
            color, kind = p.stem[0], p.stem[1]
            self.src[kind.upper() if color == "w" else kind.lower()] = Image.open(p).convert("RGBA")
        self.pil, self.tk = {}, {}

    def get(self, symbol: str, size: int):
        key = (symbol, size)
        if key not in self.pil:
            self.pil[key] = self.src[symbol].resize((size, size), Image.LANCZOS)
        return self.pil[key]

    def tkimg(self, symbol: str, size: int):
        key = (symbol, size)
        if key not in self.tk:
            self.tk[key] = ImageTk.PhotoImage(self.get(symbol, size))
        return self.tk[key]


# ---------------------------------------------------------------- Stockfish
def find_stockfish():
    """masaustu/stockfish/ klasöründe (alt klasörler dahil) ya da PATH'te Stockfish'i bulur."""
    folder = HERE / "stockfish"
    if folder.exists():
        cands = sorted(folder.rglob("stockfish*.exe" if os.name == "nt" else "stockfish*"))
        cands = [c for c in cands if c.is_file() and (os.name == "nt" or os.access(c, os.X_OK))]
        if cands:
            return str(cands[0])
    return shutil.which("stockfish") or (shutil.which("/usr/games/stockfish") if os.name != "nt" else None)


def win_chance(cp: float) -> float:
    """Lichess'in değerlendirme -> kazanma şansı dönüşümü (-1..1)."""
    return 2 / (1 + math.exp(-0.00368208 * cp)) - 1


class Analyzer:
    """Arka planda Stockfish analizi. set_position() ile konum verilir; sonuçlar on_info(dict) ile döner."""

    MAX_DEPTH = 24

    def __init__(self, on_info):
        self.on_info = on_info
        self.path = find_stockfish()
        self.engine = None
        self.name = ""
        self.error = None if self.path else "Stockfish bulunamadı"
        self._board = None
        self._version = 0
        self._cond = threading.Condition()
        self._stop = False
        if self.path:
            threading.Thread(target=self._run, daemon=True).start()

    def set_position(self, board: chess.Board | None):
        with self._cond:
            self._board = board.copy(stack=False) if board is not None else None
            self._version += 1
            self._cond.notify()

    def close(self):
        with self._cond:
            self._stop = True
            self._version += 1
            self._cond.notify()

    def _run(self):
        try:
            kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
            self.engine = chess.engine.SimpleEngine.popen_uci(self.path, **kw)
            self.name = self.engine.id.get("name", "Stockfish")
            try:
                self.engine.configure({"Threads": max(1, (os.cpu_count() or 2) // 2), "Hash": 128})
            except Exception:
                pass
        except Exception as ex:
            self.error = f"Stockfish başlatılamadı: {ex}"
            self.on_info({"error": self.error})
            return
        self.on_info({"ready": self.name})
        seen = -1
        while True:
            with self._cond:
                while self._version == seen and not self._stop:
                    self._cond.wait()
                if self._stop:
                    break
                seen, board = self._version, self._board
            if board is None:
                continue
            last = 0.0
            try:
                with self.engine.analysis(board, chess.engine.Limit(depth=self.MAX_DEPTH)) as an:
                    for info in an:
                        if self._version != seen:
                            break
                        if "score" not in info or time.perf_counter() - last < 0.12:
                            continue
                        last = time.perf_counter()
                        self.on_info(self._pack(board, info, seen))
                    if self._version == seen and an.info.get("score") is not None:
                        self.on_info(self._pack(board, an.info, seen, final=True))
            except Exception as ex:
                self.on_info({"error": f"Analiz hatası: {ex}"})
        try:
            self.engine.quit()
        except Exception:
            pass

    @staticmethod
    def _pack(board, info, version, final=False):
        sc = info["score"].white()
        pv_san = []
        b = board.copy(stack=False)
        for mv in info.get("pv", [])[:6]:
            try:
                pv_san.append(b.san(mv))
                b.push(mv)
            except Exception:
                break
        num, white = board.fullmove_number, board.turn == chess.WHITE
        parts = []
        for i, san in enumerate(pv_san):
            if white:
                parts.append(f"{num}. {san}")
            elif i == 0:
                parts.append(f"{num}... {san}")
            else:
                parts.append(san)
            if not white:
                num += 1
            white = not white
        if sc.is_mate():
            m = sc.mate()
            frac = 1.0 if m > 0 else 0.0
            text = f"M{abs(m)}" if m != 0 else "#"
            sign = 1 if m > 0 else -1
        else:
            cp = sc.score()
            frac = 0.5 + 0.5 * win_chance(cp)
            text = f"{cp / 100:+.1f}".replace("+0.0", "0.0").replace("-0.0", "0.0")
            sign = 1 if cp >= 0 else -1
        return {"version": version, "frac": frac, "text": text, "sign": sign, "depth": info.get("depth", 0),
                "pv": " ".join(parts), "final": final,
                "best": info.get("pv", [None])[0]}


# ---------------------------------------------------------------- panel parçaları
class Check(tk.Frame):
    """Yeşil kutulu onay kutusu (lichess tarzı)."""

    def __init__(self, master, text, variable: tk.BooleanVar, command=None, bg=PANEL):
        super().__init__(master, bg=bg, cursor="hand2")
        self.var, self.command, self.enabled = variable, command, True
        self.cv = tk.Canvas(self, width=24, height=24, bg=bg, highlightthickness=0)
        self.cv.pack(side=tk.LEFT)
        self.lbl = tk.Label(self, text=text, bg=bg, fg=INK, font=("TkDefaultFont", 11))
        self.lbl.pack(side=tk.LEFT, padx=(6, 0))
        for w in (self, self.cv, self.lbl):
            w.bind("<Button-1>", self.toggle)
        variable.trace_add("write", lambda *a: self.draw())
        self.draw()

    def toggle(self, e=None):
        if self.enabled:
            self.var.set(not self.var.get())
            if self.command:
                self.command()

    def set_enabled(self, on: bool):
        self.enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self.draw()

    def draw(self):
        c = self.cv
        c.delete("all")
        on = self.var.get()
        if on:
            fill = GREEN if self.enabled else "#4d5a3a"
            outline = fill
        else:
            fill, outline = "#3a3835", ("#7a7670" if self.enabled else "#4a4845")
        r, x0, y0, x1, y1 = 5, 2, 2, 22, 22
        c.create_polygon(x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
                         x0, y1, x0, y1 - r, x0, y0 + r, x0, y0, smooth=True, fill=fill, outline=outline, width=2)
        if on:
            c.create_line(7, 12, 11, 16, 18, 8, fill="white" if self.enabled else "#9aa38c", width=3,
                          capstyle="round", joinstyle="round")
        self.lbl.configure(fg=INK if self.enabled else "#6f6b66")


def ui_font(size=10, weight="normal"):
    fam = "Segoe UI" if os.name == "nt" else "DejaVu Sans"
    return (fam, size, weight)


def round_rect(cv: tk.Canvas, x0, y0, x1, y1, r, **kw):
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
           x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return cv.create_polygon(pts, smooth=True, **kw)


def draw_icon(cv: tk.Canvas, name, cx, cy, s, color, tags):
    """Basit vektör simgeler (yazı tipinden bağımsız)."""
    w = max(2, s * 0.14)
    if name in ("ilk", "son"):
        d = -1 if name == "ilk" else 1
        for off in (-0.22, 0.22):
            x = cx + off * s
            cv.create_polygon(x - d * 0.24 * s, cy - 0.3 * s, x + d * 0.24 * s, cy, x - d * 0.24 * s, cy + 0.3 * s,
                              fill=color, outline="", tags=tags)
        bx = cx + d * 0.5 * s
        cv.create_line(bx, cy - 0.3 * s, bx, cy + 0.3 * s, fill=color, width=w, capstyle="round", tags=tags)
    elif name in ("önceki", "sonraki"):
        d = -1 if name == "önceki" else 1
        cv.create_polygon(cx - d * 0.26 * s, cy - 0.32 * s, cx + d * 0.3 * s, cy, cx - d * 0.26 * s, cy + 0.32 * s,
                          fill=color, outline="", tags=tags)
    elif name == "döndür":
        r = 0.34 * s
        cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=110, extent=290, style="arc", outline=color,
                      width=w, tags=tags)
        ax, ay = cx + r * math.cos(math.radians(110)), cy - r * math.sin(math.radians(110))
        cv.create_polygon(ax - 0.2 * s, ay - 0.13 * s, ax + 0.06 * s, ay - 0.02 * s, ax - 0.13 * s, ay + 0.2 * s,
                          fill=color, outline=color, tags=tags)
    elif name == "kopyala":
        k = 0.22 * s
        round_rect(cv, cx - k - 0.06 * s, cy - k - 0.06 * s, cx + k - 0.06 * s, cy + k - 0.06 * s, 3,
                   fill="", outline=color, width=max(1.5, w * 0.8), tags=tags)
        round_rect(cv, cx - k + 0.1 * s, cy - k + 0.1 * s, cx + k + 0.1 * s, cy + k + 0.1 * s, 3,
                   fill=BTN, outline=color, width=max(1.5, w * 0.8), tags=tags)
    elif name == "foto":
        cv.create_rectangle(cx - 0.38 * s, cy - 0.28 * s, cx + 0.38 * s, cy + 0.28 * s, outline=color,
                            width=max(1.5, w * 0.8), tags=tags)
        cv.create_polygon(cx - 0.3 * s, cy + 0.2 * s, cx - 0.08 * s, cy - 0.06 * s, cx + 0.06 * s, cy + 0.08 * s,
                          cx + 0.16 * s, cy - 0.02 * s, cx + 0.3 * s, cy + 0.2 * s, fill=color, outline="", tags=tags)
        cv.create_oval(cx + 0.12 * s, cy - 0.2 * s, cx + 0.24 * s, cy - 0.08 * s, fill=color, outline="", tags=tags)
    elif name == "kamera":
        round_rect(cv, cx - 0.38 * s, cy - 0.22 * s, cx + 0.38 * s, cy + 0.3 * s, 4, fill="", outline=color,
                   width=max(1.5, w * 0.8), tags=tags)
        cv.create_rectangle(cx - 0.12 * s, cy - 0.32 * s, cx + 0.12 * s, cy - 0.22 * s, fill=color, outline="",
                            tags=tags)
        cv.create_oval(cx - 0.14 * s, cy - 0.1 * s, cx + 0.14 * s, cy + 0.18 * s, outline=color,
                       width=max(1.5, w * 0.8), tags=tags)


BTN, BTN_HOVER, BTN_PRESS = "#3a3835", "#4a4844", "#2f2d2a"


class TextVar:
    """Tahtanın altındaki satırlar için Label benzeri (configure/cget) metin tutucu; değişince yeniden çizer."""

    def __init__(self, app):
        self.app, self.d = app, {"text": "", "fg": None}

    def configure(self, **kw):
        self.d.update(kw)
        bv = getattr(self.app, "board_view", None)
        if bv is not None:
            bv.draw_lines()

    def cget(self, k):
        return self.d.get(k)


class RoundButton(tk.Canvas):
    """Yuvarlak köşeli, üzerine gelince açılan modern buton (simge ve/veya yazı)."""

    def __init__(self, master, text="", icon=None, command=None, width=None, height=38, bg=BAR, accent=False):
        self.text, self.icon, self.command = text, icon, command
        self.h = height
        font = ui_font(10, "bold")
        tw = tk.font.Font(font=font).measure(text) if text else 0
        self.w = width or (tw + (height if icon else 0) + (28 if text else 0) + (0 if text else height))
        super().__init__(master, width=self.w, height=self.h, bg=bg, highlightthickness=0, cursor="hand2")
        self.base = GREEN if accent else BTN
        self.hover = "#73ad2b" if accent else BTN_HOVER
        self.enabled, self._font = True, font
        self.bind("<Enter>", lambda e: self._paint(self.hover))
        self.bind("<Leave>", lambda e: self._paint(self.base))
        self.bind("<ButtonPress-1>", lambda e: self._paint(BTN_PRESS))
        self.bind("<ButtonRelease-1>", self._click)
        self._paint(self.base)

    def _paint(self, fill):
        if not self.enabled:
            fill = "#2f2d2a"
        self.delete("all")
        round_rect(self, 1, 1, self.w - 1, self.h - 1, 9, fill=fill, outline="")
        col = INK if self.enabled else "#6f6b66"
        x = 14 if self.text else self.w / 2
        if self.icon:
            ic = self.h * 0.62
            draw_icon(self, self.icon, (x + ic / 2 - 2) if self.text else x, self.h / 2, ic, col, "ic")
            x += ic + 4
        if self.text:
            self.create_text(x, self.h / 2, text=self.text, fill=col, font=self._font, anchor="w")

    def _click(self, e):
        inside = 0 <= e.x <= self.w and 0 <= e.y <= self.h
        self._paint(self.hover if inside else self.base)
        if inside and self.enabled and self.command:
            self.command()

    def set_enabled(self, on):
        self.enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self._paint(self.base)


class GamesList(tk.Frame):
    """Konumun geçtiği maçlar: her maç iki satır (□ beyaz oyuncu / ■ siyah oyuncu · sonuç, tarih · etkinlik,
    hamle). Yalnız bu alan kayar. Tıklanan maç tahtada açılır."""

    ROW = 50

    def __init__(self, master, app):
        super().__init__(master, bg=PANEL)
        self.app = app
        self.rows, self.hover = [], -1
        self.head = tk.Label(self, text="Maçlar", bg=PANEL, fg=INK, font=ui_font(11, "bold"), anchor="w")
        self.head.pack(fill=tk.X, padx=(4, 0), pady=(0, 6))
        body = tk.Frame(self, bg=PANEL)
        body.pack(fill=tk.BOTH, expand=True)
        self.cv = tk.Canvas(body, bg="#2a2825", highlightthickness=0)
        self.sb = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.cv.yview, style="Dark.Vertical.TScrollbar")
        self.cv.configure(yscrollcommand=self.sb.set)
        self.cv.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.cv.bind("<Configure>", lambda e: self.draw())
        self.cv.bind("<Motion>", self._motion)
        self.cv.bind("<Leave>", lambda e: self._set_hover(-1))
        self.cv.bind("<Button-1>", self._click)
        self.cv.bind("<Enter>", lambda e: self._wheel(True))
        self.cv.bind("<Leave>", lambda e: (self._wheel(False), self._set_hover(-1)), add="+")
        self.message = ""
        self._version, self._after = 0, None
        self.f_name, self.f_small = ui_font(10, "bold"), ui_font(9)
        self._m = tk.font.Font(font=self.f_name)
        self._s = tk.font.Font(font=self.f_small)

    # ---- kaydırma yalnız bu alanda
    def _wheel(self, on):
        if on:
            self.cv.bind_all("<MouseWheel>", lambda e: self.cv.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units"))
            self.cv.bind_all("<Button-4>", lambda e: self.cv.yview_scroll(-1, "units"))
            self.cv.bind_all("<Button-5>", lambda e: self.cv.yview_scroll(1, "units"))
        else:
            for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.cv.unbind_all(ev)

    def _row_at(self, y):
        i = int(self.cv.canvasy(y) // self.ROW)
        return i if 0 <= i < len(self.rows) else -1

    def _motion(self, e):
        self._set_hover(self._row_at(e.y))

    def _set_hover(self, i):
        if i != self.hover:
            self.hover = i
            self.cv.configure(cursor="hand2" if i >= 0 else "")
            self.draw()

    def _click(self, e):
        i = self._row_at(e.y)
        if i >= 0:
            g = self.rows[i]
            self.app.open_game(g["id"], g["ply"])

    # ---- sorgu
    def refresh(self):
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(250, self._query)

    def _query(self):
        self._after = None
        b = self.app.board()
        if not b.piece_map():
            self.show(None, "")
            return
        self._version += 1
        v = self._version
        params = {"fen": b.board_fen(), "limit": 200, "sira": "w" if b.turn == chess.WHITE else "b"}

        def work():
            try:
                r = requests.get(self.app.server + "/oyunlar", params=params, timeout=20)
                if r.status_code == 404:
                    data, err = None, "Maç veritabanı yok (BENIOKU: pgnmentor dosyaları)."
                else:
                    r.raise_for_status()
                    data, err = r.json(), None
            except requests.exceptions.ConnectionError:
                data, err = None, "Sunucuya bağlanılamadı."
            except Exception as ex:
                data, err = None, f"Hata: {ex}"
            self.after(0, lambda: v == self._version and self.show(data, err))

        threading.Thread(target=work, daemon=True).start()

    def show(self, data, err):
        if err or not data:
            self.rows = []
            self.head.configure(text="Maçlar")
            self.message = err or ""
        else:
            n = data["toplam"]
            self.rows = data["oyunlar"]
            more = f"  (ilk {len(self.rows)})" if len(self.rows) < n else ""
            self.head.configure(text=(f"Bu konum {n} maçta geçti{more}" if n else "Bu konum maçlarda geçmedi"))
            self.message = "" if n else "Veritabanındaki maçlarda bu dizilim yok."
        self.hover = -1
        self.cv.yview_moveto(0)
        self.draw()

    # ---- çizim
    def _fit(self, text, font, width):
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def draw(self):
        cv = self.cv
        cv.delete("all")
        w = cv.winfo_width()
        if w < 50:
            return
        if not self.rows:
            cv.create_text(12, 14, text=self.message, fill=MUTED, font=self.f_small, anchor="nw", width=w - 24)
            cv.configure(scrollregion=(0, 0, w, cv.winfo_height()))
            return
        date_w = self._s.measure("2025.10.10") + 16
        name_w = int((w - date_w) * 0.62) - 28
        x_res = 28 + name_w + 10
        x_evt = x_res + date_w
        elo_w = self._m.measure("2888") + 8
        current = (self.app.game_meta or {}).get("id")
        for i, g in enumerate(self.rows):
            y = i * self.ROW
            fill = "#3d4a2c" if g["id"] == current else ("#36342f" if i == self.hover else
                                                          ("#2a2825" if i % 2 == 0 else "#2e2c29"))
            cv.create_rectangle(0, y, w, y + self.ROW, fill=fill, outline="")
            y1, y2 = y + 15, y + 35
            for yy, sq_fill, name, elo in ((y1, "#f2f2f2", g["beyaz"], g["beyaz_elo"]),
                                           (y2, "#141414", g["siyah"], g["siyah_elo"])):
                cv.create_rectangle(10, yy - 5, 20, yy + 5, fill=sq_fill, outline="#8a8680")
                cv.create_text(28, yy, text=self._fit(name, self._m, name_w - (elo_w if elo else 0)), fill=INK,
                               font=self.f_name, anchor="w")
                if elo:
                    cv.create_text(28 + name_w, yy, text=str(elo), fill=MUTED, font=self.f_small, anchor="e")
            cv.create_text(x_res, y1, text=g["sonuç"].replace("1/2", "½"), fill=INK, font=self.f_name, anchor="w")
            cv.create_text(x_res, y2, text=g["tarih"].replace(".??", ""), fill=MUTED, font=self.f_small, anchor="w")
            hamle = f"{g['hamle_no']}{'.' if g['sıra'] == 'w' else '...'} hamle"
            cv.create_text(x_evt, y1, text=self._fit(g["etkinlik"] or "-", self._s, w - x_evt - 10), fill=MUTED,
                           font=self.f_small, anchor="w")
            cv.create_text(x_evt, y2, text=hamle, fill=MUTED, font=self.f_small, anchor="w")
        cv.configure(scrollregion=(0, 0, w, len(self.rows) * self.ROW))


# ---------------------------------------------------------------- oynanabilir tahta
class BoardView(tk.Canvas):
    """Sol üste yaslı tahta + sağında değerlendirme çubuğu (altında Stockfish anahtarı) + altında gezinme
    butonları (tahta genişliğinde). Tıkla-tıkla ya da sürükle-bırak ile oynanır. Beyaz her zaman altta."""

    def __init__(self, master, app, pieces: PieceImages):
        super().__init__(master, bg=BG, highlightthickness=0)
        self.app, self.pieces = app, pieces
        self.selected = None
        self.drag = None
        self.q, self.ox, self.oy = 60, 0, 0
        self.size = 480
        self._bg = None
        self.eval = None
        self.best = None          # Stockfish'in en iyi hamlesi (sıradaki taraf için), okla gösterilir
        self._arrow = None
        self.bar = None
        self.flipped = False      # True: siyahlar aşağıda (Lichess'teki "tahtayı çevir")
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonPress-1>", self.on_press)
        self.bind("<B1-Motion>", self.on_motion)
        self.bind("<ButtonRelease-1>", self.on_release)

    # ---- koordinat
    def disp(self, sq):
        """Karenin ekrandaki (sütun, satır) yeri; satır 0 = üst. Çevrilmişse siyahlar aşağıda."""
        f, rank = chess.square_file(sq), chess.square_rank(sq)
        return (7 - f, rank) if self.flipped else (f, 7 - rank)

    def sq_xy(self, sq):
        c, r = self.disp(sq)
        return self.ox + c * self.q, self.oy + r * self.q

    def sq_at(self, x, y):
        if not (self.ox <= x < self.ox + self.size and self.oy <= y < self.oy + self.size):
            return None
        c, r = int((x - self.ox) // self.q), int((y - self.oy) // self.q)
        return chess.square(7 - c, r) if self.flipped else chess.square(c, 7 - r)

    def flip(self):
        self.flipped = not self.flipped
        self.redraw()

    # ---- çizim
    def redraw(self):
        W, H = self.winfo_width(), self.winfo_height()
        if W < 120 or H < 120:
            return
        side_w, gap = 50, 10
        nav_h = int(min(54, max(38, H * 0.06)))
        size = min(W - side_w - gap, H - nav_h - 12 - 62) // 8 * 8
        self.size, self.q = size, size // 8
        self.ox, self.oy = 0, 0
        bar_w = max(18, int(size * 0.035))
        self.bar = (size + gap + (side_w - bar_w) // 2, 0, bar_w, size)
        board, last = self.app.board(), self.app.last_move()
        q = self.q
        img = Image.new("RGB", (size, size), LIGHT)
        d = ImageDraw.Draw(img, "RGBA")
        font = _font(max(9, int(q * 0.17)))
        check_sq = board.king(board.turn) if board.is_check() else None
        targets = set()
        if self.selected is not None:
            targets = {m.to_square for m in board.legal_moves if m.from_square == self.selected}
        for sq in chess.SQUARES:
            f, r = self.disp(sq)
            x0, y0 = f * q, r * q
            light = (f + r) % 2 == 0
            col = LIGHT if light else DARK
            if last and sq in (last.from_square, last.to_square):
                col = blend(col, LASTMOVE, 0.55)
            if sq == self.selected:
                col = blend(col, SELECT, 0.5)
            d.rectangle([x0, y0, x0 + q - 1, y0 + q - 1], fill=col)
            if sq == check_sq:
                for k in range(8, 0, -1):
                    rr = q * 0.5 * k / 8
                    d.ellipse([x0 + q / 2 - rr, y0 + q / 2 - rr, x0 + q / 2 + rr, y0 + q / 2 + rr],
                              fill=(220, 30, 30, int(40 + 25 * (8 - k))))
            other = DARK if light else LIGHT
            if f == 0:                         # sol sütun: sıra numarası, alt satır: sütun harfi
                d.text((x0 + q * 0.05, y0 + q * 0.03), str(chess.square_rank(sq) + 1), fill=other, font=font)
            if r == 7:
                d.text((x0 + q - q * 0.17, y0 + q - q * 0.24), "abcdefgh"[chess.square_file(sq)], fill=other, font=font)
        for sq in targets:
            f, r = self.disp(sq)
            cx, cy = f * q + q / 2, r * q + q / 2
            if board.piece_at(sq):
                d.ellipse([cx - q * 0.48, cy - q * 0.48, cx + q * 0.48, cy + q * 0.48],
                          outline=(20, 85, 30, 130), width=max(3, int(q * 0.08)))
            else:
                d.ellipse([cx - q * 0.15, cy - q * 0.15, cx + q * 0.15, cy + q * 0.15], fill=(20, 85, 30, 130))
        self._bg = ImageTk.PhotoImage(img)
        self.delete("all")
        self.create_image(self.ox, self.oy, image=self._bg, anchor="nw")
        ps = int(q * 0.96)
        for sq, piece in board.piece_map().items():
            x, y = self.sq_xy(sq)
            self.create_image(x + q / 2, y + q / 2, image=self.pieces.tkimg(piece.symbol(), ps),
                              tags=("piece", f"sq{sq}"))
        self.draw_arrow()
        self.draw_eval()
        self.draw_nav(nav_h, side_w, gap)
        self.lines_y = self.size + 12 + nav_h + 10
        self.draw_lines()

    def draw_arrow(self):
        """En iyi hamle oku (Lichess'teki gibi yarı saydam yeşil), taşların üstünde."""
        self.delete("arrow")
        mv, q = self.best, getattr(self, "q", 0)
        if mv is None or not q:
            return
        k = 2                                   # yumuşak kenar için 2 kat büyük çiz, sonra küçült
        fx, fy = self.sq_xy(mv.from_square)
        tx, ty = self.sq_xy(mv.to_square)
        x0, y0 = min(fx, tx), min(fy, ty)
        w, h = abs(tx - fx) + q, abs(ty - fy) + q
        ax, ay = (fx - x0 + q / 2) * k, (fy - y0 + q / 2) * k
        bx, by = (tx - x0 + q / 2) * k, (ty - y0 + q / 2) * k
        L = math.hypot(bx - ax, by - ay)
        if L < 1:
            return
        ux, uy = (bx - ax) / L, (by - ay) / L
        nx, ny = -uy, ux
        shaft, head_w, head_l = q * 0.16 * k, q * 0.42 * k, q * 0.42 * k
        ax, ay = ax + ux * q * 0.18 * k, ay + uy * q * 0.18 * k        # başlangıç karesinin ortasından biraz ileri
        hx, hy = bx - ux * head_l, by - uy * head_l
        poly = [(ax + nx * shaft / 2, ay + ny * shaft / 2), (hx + nx * shaft / 2, hy + ny * shaft / 2),
                (hx + nx * head_w / 2, hy + ny * head_w / 2), (bx, by),
                (hx - nx * head_w / 2, hy - ny * head_w / 2), (hx - nx * shaft / 2, hy - ny * shaft / 2),
                (ax - nx * shaft / 2, ay - ny * shaft / 2)]
        img = Image.new("RGBA", (int(w * k), int(h * k)), (0, 0, 0, 0))
        ImageDraw.Draw(img).polygon(poly, fill=(21, 120, 27, 165))
        img = img.resize((int(w), int(h)), Image.LANCZOS)
        self._arrow = ImageTk.PhotoImage(img)
        self.create_image(x0, y0, image=self._arrow, anchor="nw", tags="arrow")
        self.tag_raise("arrow", "piece")

    def draw_lines(self):
        """Gezinme butonlarının altındaki bilgi satırları (konum durumu, hamle + maç, Stockfish)."""
        self.delete("lines")
        y = getattr(self, "lines_y", None)
        if y is None:
            return
        for text, color, font in self.app.info_lines():
            if not text:
                continue
            t = self.create_text(0, y, text=text, fill=color, font=font, anchor="nw", width=self.size + 60, tags="lines")
            bb = self.bbox(t)
            y = (bb[3] if bb else y + 18) + 3

    def draw_nav(self, nav_h, side_w, gap):
        """Tahtanın altında: << < ⟳ > >> (tahta genişliğine yayılır); çubuğun altında açma/kapama anahtarı."""
        self.delete("nav")
        y0 = self.size + 12
        names = ("ilk", "önceki", "döndür", "sonraki", "son")
        bgap = 8
        bw = (self.size - bgap * 4) / 5
        cmds = {"ilk": lambda: self.app.go("ilk"), "önceki": lambda: self.app.go("önceki"),
                "döndür": self.flip, "sonraki": lambda: self.app.go("sonraki"), "son": lambda: self.app.go("son")}
        for i, name in enumerate(names):
            x0 = i * (bw + bgap)
            tag = f"nav_{name}"
            fill = "#3d4a2c" if name == "döndür" else BTN
            item = round_rect(self, x0, y0, x0 + bw, y0 + nav_h, 10, fill=fill, outline="", tags=("nav", tag, tag + "_bg"))
            draw_icon(self, name, x0 + bw / 2, y0 + nav_h / 2, nav_h * 0.62, INK, ("nav", tag))
            hover = "#4d5d37" if name == "döndür" else BTN_HOVER
            self.tag_bind(tag, "<Enter>", lambda e, it=item, h=hover: (self.itemconfigure(it, fill=h), self.configure(cursor="hand2")))
            self.tag_bind(tag, "<Leave>", lambda e, it=item, f=fill: (self.itemconfigure(it, fill=f), self.configure(cursor="")))
            self.tag_bind(tag, "<ButtonRelease-1>", lambda e, c=cmds[name]: c())
        # Stockfish anahtarı (çubuğun tam altında)
        on = self.app.analysis_var.get()
        sw, sh = 44, 24
        cx = self.bar[0] + self.bar[2] / 2
        cy = y0 + nav_h / 2
        tag = "nav_toggle"
        round_rect(self, cx - sw / 2, cy - sh / 2, cx + sw / 2, cy + sh / 2, sh / 2,
                   fill=GREEN if on else "#4a4844", outline="", tags=("nav", tag))
        kx = cx + (sw / 2 - sh / 2) * (1 if on else -1)
        self.create_oval(kx - sh / 2 + 3, cy - sh / 2 + 3, kx + sh / 2 - 3, cy + sh / 2 - 3, fill="white",
                         outline="", tags=("nav", tag))
        self.tag_bind(tag, "<Enter>", lambda e: self.configure(cursor="hand2"))
        self.tag_bind(tag, "<Leave>", lambda e: self.configure(cursor=""))
        self.tag_bind(tag, "<ButtonRelease-1>", lambda e: self.app.toggle_analysis())

    def draw_eval(self):
        self.delete("evalbar")
        if not self.bar:
            return
        x, y, bw, hh = self.bar
        on = self.app.analysis_var.get()
        round_rect(self, x, y, x + bw, y + hh, 4, fill="#403d39" if on else "#33312e", outline="", tags="evalbar")
        ev = self.eval if on else None
        if ev is None:
            return
        white_h = hh * min(1.0, max(0.0, ev["frac"]))
        if white_h > 0:
            wy0, wy1 = (y, y + white_h) if self.flipped else (y + hh - white_h, y + hh)   # beyaz, beyazın tarafından dolar
            round_rect(self, x, wy0, x + bw, wy1, 4 if white_h > 8 else 0, fill="#f2f2f2",
                       outline="", tags="evalbar")
        if 0.02 < ev["frac"] < 0.98:
            self.create_line(x, y + hh / 2, x + bw, y + hh / 2, fill=RED, width=2, tags="evalbar")
        fs = max(7, int(bw * 0.36))
        white_end = y + 10 if self.flipped else y + hh - 10
        black_end = y + hh - 10 if self.flipped else y + 10
        if ev["sign"] >= 0:
            self.create_text(x + bw / 2, white_end, text=ev["text"], fill="#403d39", font=ui_font(fs, "bold"),
                             tags="evalbar")
        else:
            self.create_text(x + bw / 2, black_end, text=ev["text"], fill="#f2f2f2", font=ui_font(fs, "bold"),
                             tags="evalbar")

    # ---- etkileşim
    def can_move_from(self, sq):
        b = self.app.board()
        p = b.piece_at(sq) if sq is not None else None
        return self.app.playable() and p is not None and p.color == b.turn

    def on_press(self, e):
        sq = self.sq_at(e.x, e.y)
        if sq is None:
            return
        if self.selected is not None and sq != self.selected and self.try_move(self.selected, sq):
            return
        if self.can_move_from(sq):
            self.selected = sq
            self.redraw()
            items = self.find_withtag(f"sq{sq}")
            if items:
                self.tag_raise(items[0])
                self.drag = (items[0], sq)
        elif self.selected is not None:
            self.selected = None
            self.redraw()

    def on_motion(self, e):
        if self.drag:
            self.coords(self.drag[0], e.x, e.y)

    def on_release(self, e):
        if not self.drag:
            return
        item, src = self.drag
        self.drag = None
        dst = self.sq_at(e.x, e.y)
        if dst is not None and dst != src and self.try_move(src, dst):
            return
        self.redraw()

    def try_move(self, src, dst):
        b = self.app.board()
        cands = [m for m in b.legal_moves if m.from_square == src and m.to_square == dst]
        if not cands:
            return False
        if len(cands) > 1 or cands[0].promotion:
            self.ask_promotion(cands, dst)
            return True
        self.selected = None
        self.app.play(cands[0])
        return True

    def ask_promotion(self, cands, dst):
        b = self.app.board()
        m = tk.Menu(self, tearoff=0, bg=PANEL, fg=INK, activebackground="#4a4845")
        size = max(36, int(self.q * 0.7))
        for pt, name in ((chess.QUEEN, "Vezir"), (chess.ROOK, "Kale"), (chess.BISHOP, "Fil"), (chess.KNIGHT, "At")):
            mv = next((c for c in cands if c.promotion == pt), None)
            if mv is None:
                continue
            sym = chess.piece_symbol(pt).upper() if b.turn == chess.WHITE else chess.piece_symbol(pt)
            m.add_command(label=f"  {name}", image=self.pieces.tkimg(sym, size), compound="left",
                          command=lambda mv=mv: (setattr(self, "selected", None), self.app.play(mv)))
        x, y = self.sq_xy(dst)
        try:
            m.tk_popup(self.winfo_rootx() + int(x), self.winfo_rooty() + int(y))
        finally:
            m.grab_release()
        self.redraw()


# ---------------------------------------------------------------- uygulama
class App(tk.Tk):
    def __init__(self, server: str | None):
        super().__init__()
        self.title("Satranç tahtası tanıma")
        self.geometry("1440x900")
        self.minsize(1120, 720)
        if os.name == "nt":
            try:
                self.state("zoomed")          # Windows'ta tam ekran açıl (pencere çubuğu kalır)
            except tk.TclError:
                pass
        self.configure(bg=BG)
        self.server = (server or load_settings().get("sunucu") or VARSAYILAN_SUNUCU).rstrip("/")
        self.pieces = PieceImages(HERE / "taslar")
        self.img = None
        self.result = None
        self.rot = 0
        self.root_board = chess.Board(None)
        self.moves: list[chess.Move] = []
        self.ply = 0
        self.fen_var = tk.StringVar()
        self.turn_var = tk.StringVar(value="Hamle Beyazda")
        self.castle_vars = {k: tk.BooleanVar(value=False) for k in ("K", "Q", "k", "q")}
        self.analysis_var = tk.BooleanVar(value=True)
        self.game_meta = None
        self._syncing = False
        self._build()
        self.analyzer = Analyzer(lambda d: self.after(0, lambda: self.on_engine(d)))
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh()
        self.after(300, self.check_server)

    # ---------- oyun durumu
    def board(self) -> chess.Board:
        b = self.root_board.copy(stack=False)
        for m in self.moves[: self.ply]:
            b.push(m)
        return b

    def last_move(self):
        return self.moves[self.ply - 1] if self.ply > 0 else None

    def playable(self):
        b = self.root_board
        return bool(b.piece_map()) and b.is_valid()

    def play(self, move: chess.Move):
        del self.moves[self.ply:]
        self.moves.append(move)
        self.ply += 1
        self.refresh()

    def go(self, where):
        n = len(self.moves)
        self.ply = {"ilk": 0, "önceki": max(0, self.ply - 1), "sonraki": min(n, self.ply + 1), "son": n}[where]
        self.board_view.selected = None
        self.refresh()

    def set_position(self, placement: str | None, keep_turn=True):
        self.game_meta = None
        turn = self.root_board.turn if keep_turn else chess.WHITE
        b = chess.Board(None)
        if placement:
            try:
                b.set_board_fen(placement)
            except ValueError:
                b = chess.Board(None)
        b.turn = turn
        b.castling_rights = chess.BB_CORNERS
        b.castling_rights = b.clean_castling_rights()
        self.root_board, self.moves, self.ply = b, [], 0
        self.board_view.selected = None
        self.refresh()

    # ---------- arayüz
    def _build(self):
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Dark.Vertical.TScrollbar", background="#4a4844", troughcolor="#2a2825", bordercolor="#2a2825",
                        arrowcolor=INK, lightcolor="#4a4844", darkcolor="#4a4844", gripcount=0)
        style.map("Dark.Vertical.TScrollbar", background=[("active", "#5a5853")])
        style.configure("Fen.TEntry", fieldbackground="#2a2825", foreground=INK, insertcolor=INK,
                        bordercolor="#4a4844", lightcolor="#4a4844", darkcolor="#4a4844", padding=6)

        # üst çubuk
        bar = tk.Frame(self, bg=BAR)
        bar.pack(side=tk.TOP, fill=tk.X)
        inner = tk.Frame(bar, bg=BAR)
        inner.pack(fill=tk.X, padx=14, pady=9)
        self.buttons = [RoundButton(inner, "Fotoğraf aç", icon="foto", command=self.open_image, accent=True),
                        RoundButton(inner, "Kamera", icon="kamera", command=self.open_camera)]
        for b in self.buttons:
            b.pack(side=tk.LEFT, padx=(0, 8))
        self.server_state = tk.Label(inner, text="…", bg=BAR, fg=MUTED, font=ui_font(10, "bold"))
        self.server_state.pack(side=tk.RIGHT)
        tk.Label(inner, text="Sunucu:", bg=BAR, fg="white", font=ui_font(10)).pack(side=tk.RIGHT, padx=(0, 4))

        main = tk.Frame(self, bg=BG)
        main.pack(fill=tk.BOTH, expand=True, padx=14, pady=12)
        main.columnconfigure(0, weight=1, uniform="c")
        main.columnconfigure(1, weight=1, uniform="c")
        main.rowconfigure(0, weight=1)

        # sol: tahta (+ çubuk + gezinme) ve altında durum satırları
        left = tk.Frame(main, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        self.board_view = BoardView(left, self, self.pieces)
        self.board_view.grid(row=0, column=0, sticky="nsew")
        # tahtanın altındaki satırlar tuvale çizilir (tahtaya yapışık dursun); metinleri burada tutulur
        self.pos_msg = TextVar(self)
        self.move_lbl = TextVar(self)
        self.game_lbl = TextVar(self)
        self.engine_lbl = TextVar(self)
        for key, where in (("<Left>", "önceki"), ("<Right>", "sonraki"), ("<Home>", "ilk"), ("<End>", "son")):
            self.bind(key, lambda e, w=where: None if isinstance(e.widget, (ttk.Entry, tk.Entry)) else self.go(w))
        self.bind("<f>", lambda e: None if isinstance(e.widget, (ttk.Entry, tk.Entry)) else self.board_view.flip())

        # sağ: fotoğraf / süre / FEN / (ayarlar | maçlar)
        right = tk.Frame(main, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=5)
        right.rowconfigure(3, weight=4)
        self.photo_cv = tk.Canvas(right, bg=BAR, highlightthickness=0)
        self.photo_cv.grid(row=0, column=0, sticky="nsew")
        self.photo_cv.bind("<Configure>", lambda e: (self.draw_photo(),
                                                     self.info.configure(wraplength=max(200, e.width - 20))))
        self.info = tk.Label(right, text="", bg=BG, fg=MUTED, font=ui_font(10), justify=tk.CENTER)
        self.info.grid(row=1, column=0, pady=(6, 4))
        fen_row = tk.Frame(right, bg=BG)
        fen_row.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        tk.Label(fen_row, text="FEN", bg=BG, fg=INK, font=ui_font(10, "bold")).pack(side=tk.LEFT, padx=(0, 8))
        fen_entry = ttk.Entry(fen_row, textvariable=self.fen_var, font=("Consolas", 11), style="Fen.TEntry")
        fen_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        fen_entry.bind("<Return>", self.load_fen)
        RoundButton(fen_row, icon="kopyala", command=self.copy_fen, height=34, bg=BG).pack(side=tk.LEFT, padx=(8, 0))

        panel = tk.Frame(right, bg=PANEL)
        panel.grid(row=3, column=0, sticky="nsew")
        panel.columnconfigure(0, weight=1, uniform="p")
        panel.columnconfigure(1, weight=2, uniform="p")
        panel.rowconfigure(0, weight=1)
        settings = tk.Frame(panel, bg=PANEL)
        settings.grid(row=0, column=0, sticky="nsew", padx=(14, 10), pady=12)
        self.turn_box = tk.Menubutton(settings, textvariable=self.turn_var, bg="#3a3835", fg=INK,
                                      activebackground="#46433f", activeforeground=INK, relief=tk.FLAT, anchor="w",
                                      padx=10, pady=6, font=ui_font(10, "bold"), indicatoron=True, cursor="hand2",
                                      highlightthickness=1, highlightbackground="#55524d")
        menu = tk.Menu(self.turn_box, tearoff=0, bg="#3a3835", fg=INK, activebackground=GREEN,
                       activeforeground="white", font=ui_font(10))
        for v in ("Hamle Beyazda", "Hamle Siyahta"):
            menu.add_radiobutton(label=v, value=v, variable=self.turn_var, command=self.settings_changed)
        self.turn_box["menu"] = menu
        self.turn_box.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 12))
        tk.Label(settings, text="Rok Atma", bg=PANEL, fg=INK, font=ui_font(10, "bold")).grid(row=1, column=0,
                                                                                         columnspan=3, sticky="w", pady=(0, 6))
        self.castle_checks = {}
        for row, (name, kk, qq) in enumerate((("Beyaz", "K", "Q"), ("Siyah", "k", "q")), start=2):
            tk.Label(settings, text=name, bg=PANEL, fg=INK, font=ui_font(10)).grid(row=row, column=0, sticky="w", pady=4)
            for col, (key, txt) in enumerate(((kk, "O-O"), (qq, "O-O-O")), start=1):
                c = Check(settings, txt, self.castle_vars[key], command=self.settings_changed)
                c.grid(row=row, column=col, sticky="w", padx=(10, 0), pady=4)
                self.castle_checks[key] = c
        settings.columnconfigure(0, weight=1)
        self.games = GamesList(panel, self)
        self.games.grid(row=0, column=1, sticky="nsew", padx=(4, 12), pady=12)

    def info_lines(self):
        move = self.move_lbl.cget("text")
        game = self.game_lbl.cget("text")
        return [(self.pos_msg.cget("text"), self.pos_msg.cget("fg") or RED, ui_font(10, "bold")),
                ((move + ("   " if move and game else "") + game).strip(), INK, ui_font(10)),
                (self.engine_lbl.cget("text"), MUTED, ("Consolas", 10))]

    # ---------- konum ayarları <-> tahta
    def settings_changed(self):
        if self._syncing:
            return
        b = self.board()
        b.turn = chess.WHITE if self.turn_var.get() == "Hamle Beyazda" else chess.BLACK
        mask = 0
        for key, sq in (("K", chess.H1), ("Q", chess.A1), ("k", chess.H8), ("q", chess.A8)):
            if self.castle_vars[key].get():
                mask |= chess.BB_SQUARES[sq]
        b.castling_rights = mask
        b.castling_rights = b.clean_castling_rights()
        b.ep_square = None
        self.game_meta = None
        self.root_board, self.moves, self.ply = b.copy(stack=False), [], 0
        self.board_view.selected = None
        self.refresh()

    def sync_panel(self, b: chess.Board):
        self._syncing = True
        self.turn_var.set("Hamle Beyazda" if b.turn == chess.WHITE else "Hamle Siyahta")
        home = {"K": (chess.E1, chess.H1, chess.WHITE), "Q": (chess.E1, chess.A1, chess.WHITE),
                "k": (chess.E8, chess.H8, chess.BLACK), "q": (chess.E8, chess.A8, chess.BLACK)}
        for key, (ksq, rsq, color) in home.items():
            possible = (b.piece_at(ksq) == chess.Piece(chess.KING, color) and
                        b.piece_at(rsq) == chess.Piece(chess.ROOK, color))
            self.castle_vars[key].set(bool(b.castling_rights & chess.BB_SQUARES[rsq]))
            self.castle_checks[key].set_enabled(possible)
        self._syncing = False

    def refresh(self):
        b = self.board()
        self.sync_panel(b)
        has = bool(b.piece_map())
        self.fen_var.set(b.fen() if has else "")
        msgs = status_messages(self.root_board) if has else []
        game = ""
        if has and not msgs:
            out = b.outcome()
            if out:
                game = {chess.Termination.CHECKMATE: "Şah mat! Kazanan: " + ("Beyaz" if out.winner else "Siyah"),
                        chess.Termination.STALEMATE: "Pat: oyun berabere.",
                        chess.Termination.INSUFFICIENT_MATERIAL: "Yetersiz taş: oyun berabere.",
                        }.get(out.termination, "Oyun berabere.")
            elif b.is_check():
                game = "Şah!"
        if msgs:
            self.pos_msg.configure(text="⚠ Konum kurallara uygun değil, oynanamaz: " + "; ".join(msgs), fg=RED)
        else:
            self.pos_msg.configure(text=game, fg=RED if game else INK)
        n = len(self.moves)
        if self.ply > 0:
            prev = self.board()
            prev.pop()
            mv = self.moves[self.ply - 1]
            num, san = prev.fullmove_number, prev.san(mv)
            label = f"{num}. {san}" if prev.turn == chess.WHITE else f"{num}... {san}"
            self.move_lbl.configure(text=f"{label}  ({self.ply}/{n})")
        else:
            self.move_lbl.configure(text=f"Başlangıç (0/{n})" if n else "")
        self.board_view.redraw()
        self.draw_photo()
        self.update_analysis(b, has and not msgs)
        self.update_game_label()
        self.games.refresh()

    def load_fen(self, e=None):
        txt = self.fen_var.get().strip()
        try:
            b = chess.Board(txt)
        except ValueError:
            messagebox.showerror("FEN", "Bu FEN okunamadı.")
            return
        self.root_board, self.moves, self.ply = b, [], 0
        self.game_meta = None
        self.board_view.selected = None
        self.refresh()

    # ---------- maçlar
    def open_game(self, gid, ply):
        def work():
            try:
                r = requests.get(f"{self.server}/oyun/{gid}", timeout=20)
                r.raise_for_status()
                g, err = r.json(), None
            except Exception as ex:
                g, err = None, f"Maç alınamadı: {ex}"
            self.after(0, lambda: self._load_game(g, ply, err))

        threading.Thread(target=work, daemon=True).start()

    def _load_game(self, g, ply, err):
        if err:
            messagebox.showerror("Maç", err)
            return
        b = chess.Board(g["başlangıç_fen"])
        moves = []
        for u in g["hamleler"]:
            mv = chess.Move.from_uci(u)
            if mv not in b.legal_moves:
                break
            moves.append(mv)
            b.push(mv)
        self.root_board, self.moves, self.ply = chess.Board(g["başlangıç_fen"]), moves, min(ply, len(moves))
        self.game_meta = dict(g, hamleler=[m.uci() for m in moves])
        self.board_view.selected = None
        self.refresh()

    def update_game_label(self):
        g = self.game_meta
        if not g:
            self.game_lbl.configure(text="")
            return
        same = [m.uci() for m in self.moves[: self.ply]] == g["hamleler"][: self.ply]
        extra = "" if same else "  · maçtan ayrıldın"
        self.game_lbl.configure(text=f"{g['beyaz']} – {g['siyah']} · {g['etkinlik']} · "
                                     f"{g['tarih'].replace('.??', '')} · {g['sonuç'].replace('1/2', '½')}{extra}")

    # ---------- Stockfish
    def update_analysis(self, b: chess.Board, valid: bool):
        bv = self.board_view
        if bv.best is not None and (not self.analysis_var.get() or not valid or bv.best not in b.legal_moves
                                    or getattr(self, "_arrow_fen", None) != b.fen()):
            bv.best = None
            bv.draw_arrow()
        if not self.analysis_var.get():
            self.analyzer.set_position(None)
            self.engine_lbl.configure(text="")
            bv.draw_eval()
            return
        if not valid:
            bv.eval = None
            self.analyzer.set_position(None)
            self.engine_lbl.configure(text="")
        elif b.is_game_over():
            out = b.outcome()
            if out and out.winner is not None:
                bv.eval = {"frac": 1.0 if out.winner else 0.0, "text": "1-0" if out.winner else "0-1",
                           "sign": 1 if out.winner else -1}
            else:
                bv.eval = {"frac": 0.5, "text": "½", "sign": 1}
            self.analyzer.set_position(None)
            self.engine_lbl.configure(text="")
        elif self.analyzer.error:
            bv.eval = None
            self.engine_lbl.configure(text=self.analyzer.error + " → masaustu/stockfish klasörüne koy (BENIOKU)")
        else:
            self.analyzer.set_position(b)
        bv.draw_eval()

    def on_engine(self, d):
        if "error" in d:
            self.engine_lbl.configure(text=d["error"])
            return
        if "ready" in d:
            self.refresh()
            return
        if d["version"] != self.analyzer._version or not self.analysis_var.get():
            return
        self.board_view.eval = d
        self.board_view.draw_eval()
        b = self.board()
        best = d.get("best")
        best = best if best is not None and best in b.legal_moves else None
        if best != self.board_view.best:
            self.board_view.best = best
            self._arrow_fen = b.fen()
            self.board_view.draw_arrow()
        name = self.analyzer.name.replace("Stockfish", "SF").strip()
        sc = ("-" + d["text"]) if d["text"].startswith("M") and d["sign"] < 0 else d["text"]
        self.engine_lbl.configure(text=f"{name} · derinlik {d['depth']} · {sc}   {d['pv']}")

    def toggle_analysis(self):
        self.analysis_var.set(not self.analysis_var.get())
        if not self.analysis_var.get():
            self.board_view.eval = None
        self.refresh()

    def on_close(self):
        try:
            self.analyzer.close()
        finally:
            self.destroy()

    # ---------- sunucu
    def check_server(self):
        def work():
            try:
                ok = requests.get(self.server + "/saglik", timeout=4).ok
            except Exception:
                ok = False
            self.after(0, lambda: self.server_state.configure(text="Bağlı" if ok else "Bağlı Değil",
                                                              fg=GREEN if ok else RED))

        threading.Thread(target=work, daemon=True).start()
        self.after(15000, self.check_server)

    # ---------- fotoğraf
    def open_image(self):
        f = filedialog.askopenfilename(filetypes=[("Görüntü", "*.jpg *.jpeg *.png *.bmp *.webp"), ("Tümü", "*.*")])
        if f:
            img = cv2.imdecode(np.fromfile(f, dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                messagebox.showerror("Hata", "Görüntü okunamadı.")
                return
            self.process(img)

    def open_camera(self):
        CameraWindow(self, on_capture=self.process)

    def process(self, img):
        s = 2048 / max(img.shape[:2])
        if s < 1:
            img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        self.img, self.result, self.rot = img, None, 0
        self.info.configure(text="Sunucuya gönderiliyor…")
        self.set_position(None, keep_turn=False)
        for b in self.buttons:
            b.set_enabled(False)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])

        def work():
            t0 = time.perf_counter()
            try:
                r = requests.post(self.server + "/analiz", files={"foto": ("foto.jpg", buf.tobytes(), "image/jpeg")},
                                  timeout=120)
                r.raise_for_status()
                data, err = r.json(), None
            except requests.exceptions.ConnectionError:
                data, err = None, "Sunucuya bağlanılamadı. Sunucu penceresi (sunucu_baslat.bat) açık mı?"
            except Exception as ex:
                data, err = None, f"Sunucu hatası: {ex}"
            dt = time.perf_counter() - t0
            self.after(0, lambda: self._done(data, err, dt))

        threading.Thread(target=work, daemon=True).start()

    def _done(self, data, err, dt):
        for b in self.buttons:
            b.set_enabled(True)
        if err:
            self.info.configure(text="")
            self.server_state.configure(text="Bağlı Değil", fg=RED)
            messagebox.showerror("Sunucu", err)
            return
        self.server_state.configure(text="Bağlı", fg=GREEN)
        self.result = data
        n = (sum(ch.isalpha() for ch in data["yönler"][0]["dizilim"]) if data["ok"] and data["yönler"]
             else sum(1 for b in data["kutular"] if b["sınıf"] < 12))
        lines = [f"{dt:.1f} sn  ·  {n} taş bulundu"]
        if data["ok"]:
            y = data["yönler"][0]
            if y["düzeltmeler"]:
                lines.append("Kural düzeltmesi: " + "; ".join(y["düzeltmeler"]))
            self.info.configure(text="\n".join(lines))
            self.set_position(y["dizilim"], keep_turn=False)
        else:
            lines.append(data.get("hata") or "Tahta bulunamadı.")
            self.info.configure(text="\n".join(lines))
            self.refresh()

    def rotate(self):
        if self.result and self.result.get("ok"):
            self.rot = (self.rot + 1) % 4
            self.set_position(self.result["yönler"][self.rot]["dizilim"], keep_turn=True)

    def draw_photo(self):
        cv_ = self.photo_cv
        w, h = cv_.winfo_width(), cv_.winfo_height()
        cv_.delete("all")
        if self.img is None or w < 50 or h < 50:
            cv_.create_text(w // 2, h // 2, text="Fotoğraf yok", fill="#6f6b66", font=ui_font(12))
            return
        s = min(w / self.img.shape[1], h / self.img.shape[0])
        vis = cv2.resize(self.img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        if self.result and self.result.get("ok"):
            corners = np.array(self.result["yönler"][self.rot]["köşeler"], float) * s
            hm = homography([(0, 0), (8, 0), (8, 8), (0, 8)], corners)
            for i in range(9):
                for a, b in (([i, 0], [i, 8]), ([0, i], [8, i])):
                    p = apply_h(hm, [a, b]).astype(int)
                    cv2.line(vis, tuple(p[0]), tuple(p[1]), (80, 220, 80), 1, cv2.LINE_AA)
            for name, (x, y) in zip(("a8", "h8", "h1", "a1"), corners):
                for col, th in (((0, 0, 0), 3), ((255, 120, 255), 1)):
                    cv2.putText(vis, name, (int(x) + 3, int(y) - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, th, cv2.LINE_AA)
        self._tk_photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)))
        cv_.create_image(w // 2, h // 2, image=self._tk_photo)
        if self.result and self.result.get("ok"):
            # fotoğraftaki yön yanlış okunduysa: konumu 90° çevir (tahtayı çevirmekten farklı)
            bw_, bx, by = 38, w - 26, 26
            tag = "yon_btn"
            round_rect(cv_, bx - bw_ / 2, by - bw_ / 2, bx + bw_ / 2, by + bw_ / 2, 10, fill="#3d4a2c", outline="",
                       tags=(tag, "yon_bg"))
            draw_icon(cv_, "döndür", bx, by, bw_ * 0.6, INK, (tag,))
            cv_.create_text(bx - bw_ / 2 - 8, by, text="Yön yanlışsa", anchor="e", fill="#f2f2f2",
                            font=ui_font(9, "bold"), tags=("yon_txt",))
            cv_.tag_bind(tag, "<Enter>", lambda e: (cv_.itemconfigure("yon_bg", fill="#4d5d37"), cv_.configure(cursor="hand2")))
            cv_.tag_bind(tag, "<Leave>", lambda e: (cv_.itemconfigure("yon_bg", fill="#3d4a2c"), cv_.configure(cursor="")))
            cv_.tag_bind(tag, "<ButtonRelease-1>", lambda e: self.rotate())

    def copy_fen(self):
        if self.fen_var.get():
            self.clipboard_clear()
            self.clipboard_append(self.fen_var.get())
            old = self.info.cget("text")
            self.info.configure(text="FEN panoya kopyalandı ✓")
            self.after(1500, lambda: self.info.configure(text=old))


class CameraWindow(tk.Toplevel):
    """Web kamerası önizlemesi + 'Çek' butonu."""

    def __init__(self, master, on_capture, index=0):
        super().__init__(master)
        self.title("Kamera")
        self.on_capture = on_capture
        self.cap = cv2.VideoCapture(index)
        if not self.cap.isOpened():
            messagebox.showerror("Kamera", "Kamera açılamadı.", parent=master)
            self.destroy()
            return
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        self.lbl = ttk.Label(self)
        self.lbl.pack()
        ttk.Button(self, text="📸 Çek ve tanı", command=self.capture).pack(pady=6)
        self.frame = None
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.loop()

    def loop(self):
        if self.cap is None:
            return
        ok, frame = self.cap.read()
        if ok:
            self.frame = frame
            s = 720 / max(frame.shape[:2])
            small = cv2.resize(frame, None, fx=s, fy=s)
            self._img = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)))
            self.lbl.configure(image=self._img)
        self.after(30, self.loop)

    def capture(self):
        if self.frame is not None:
            img = self.frame.copy()
            self.close()
            self.on_capture(img)

    def close(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None
        self.destroy()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sunucu", default=None, help="sunucu adresi (ör. http://127.0.0.1:8000)")
    ap.add_argument("--foto", type=Path, default=None, help="açılışta işlenecek fotoğraf")
    a = ap.parse_args()
    app = App(a.sunucu)
    if a.foto:
        app.after(600, lambda: app.process(cv2.imdecode(np.fromfile(str(a.foto), dtype=np.uint8), cv2.IMREAD_COLOR)))
    app.mainloop()


if __name__ == "__main__":
    main()
