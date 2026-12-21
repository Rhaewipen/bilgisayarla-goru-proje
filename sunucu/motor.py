"""Sunucudaki Stockfish: mobil uygulama analiz çubuğu ve en iyi hamle okunu buradan alır.

Stockfish'in yeri (ilk bulunan):
    1) SATRANC_STOCKFISH ortam değişkeni
    2) bu klasördeki stockfish/ klasörü (içindeki stockfish*.exe / stockfish* dosyası, alt klasörler dahil)
    3) masaüstü uygulamasının ../masaustu/stockfish/ klasörü
    4) PATH'teki 'stockfish'
"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import threading
from pathlib import Path

import chess
import chess.engine

HERE = Path(__file__).resolve().parent
MAX_MS = 3000
MAX_DEPTH = 30


def find_stockfish() -> str | None:
    env = os.environ.get("SATRANC_STOCKFISH")
    if env and Path(env).is_file():
        return env
    for folder in (HERE / "stockfish", HERE.parent / "masaustu" / "stockfish"):
        if folder.is_dir():
            pats = ["stockfish*.exe"] if os.name == "nt" else ["stockfish*"]
            for pat in pats:
                for p in sorted(folder.rglob(pat)):
                    if p.is_file() and (os.name == "nt" or os.access(p, os.X_OK)):
                        return str(p)
    for name in ("stockfish", "/usr/games/stockfish"):
        p = shutil.which(name) or (name if Path(name).is_file() else None)
        if p:
            return p
    return None


def win_chance(cp: float) -> float:
    """Lichess formülü: -1 (siyah kazanır) .. +1 (beyaz kazanır)."""
    return 2 / (1 + math.exp(-0.00368208 * cp)) - 1


class Motor:
    def __init__(self):
        self.path = find_stockfish()
        self.engine = None
        self.name = ""
        self.lock = threading.Lock()

    def available(self) -> bool:
        return self.path is not None

    def _start(self):
        kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        self.engine = chess.engine.SimpleEngine.popen_uci(self.path, **kw)
        self.name = self.engine.id.get("name", "Stockfish")
        try:
            self.engine.configure({"Threads": max(1, (os.cpu_count() or 2) // 2), "Hash": 128})
        except Exception:
            pass

    def analyse(self, fen: str, ms: int = 1000) -> dict:
        board = chess.Board(fen)               # ValueError -> 400
        if not board.is_valid():
            raise ValueError("Kurallara uygun olmayan konum.")
        if board.is_game_over():
            out = board.outcome()
            w = out.winner if out else None
            return {"bitti": True, "metin": "1-0" if w is True else "0-1" if w is False else "½-½",
                    "oran": 1.0 if w is True else 0.0 if w is False else 0.5,
                    "en_iyi": None, "en_iyi_san": None, "devam": [], "derinlik": 0, "motor": self.name}
        ms = max(100, min(MAX_MS, int(ms)))
        with self.lock:
            for attempt in (1, 2):
                try:
                    if self.engine is None:
                        self._start()
                    info = self.engine.analyse(board, chess.engine.Limit(time=ms / 1000, depth=MAX_DEPTH))
                    break
                except (chess.engine.EngineTerminatedError, chess.engine.EngineError, OSError):
                    self.engine = None          # motor çöktüyse bir kez yeniden başlat
                    if attempt == 2:
                        raise
        sc = info["score"].white()
        pv = info.get("pv", [])
        san, b = [], board.copy(stack=False)
        for mv in pv[:8]:
            try:
                san.append(b.san(mv))
                b.push(mv)
            except Exception:
                break
        if sc.is_mate():
            m = sc.mate()
            oran, metin, cp, mat = (1.0 if m > 0 else 0.0), f"M{abs(m)}", None, m
        else:
            cp = sc.score()
            oran, metin, mat = (win_chance(cp) + 1) / 2, f"{cp / 100:+.1f}", None
        # devam: hamle numaralı SAN ("12... Nf6 13. d3 ...")
        parts, n, white = [], board.fullmove_number, board.turn
        for i, s in enumerate(san):
            if white:
                parts.append(f"{n}. {s}")
            else:
                parts.append(f"{n}... {s}" if i == 0 else s)
                n += 1
            white = not white
        return {"bitti": False, "derinlik": int(info.get("depth", 0)), "cp": cp, "mat": mat,
                "oran": round(oran, 4), "metin": metin,
                "en_iyi": pv[0].uci() if pv else None, "en_iyi_san": san[0] if san else None,
                "devam": " ".join(parts), "motor": self.name}

    def close(self):
        if self.engine is not None:
            try:
                self.engine.quit()
            except Exception:
                pass
