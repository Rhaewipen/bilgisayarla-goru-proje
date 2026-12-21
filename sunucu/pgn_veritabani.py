"""PGN maç veritabanı: her maçtaki her konumu dizine ekler, bir konumun geçtiği maçları bulur.

Dizin oluşturma (sunucu bilgisayarında, bir kez; yeni dosya ekleyince tekrar - yalnız yeniler işlenir):
    python pgn_veritabani.py                 # sunucu/pgn/ klasöründeki .pgn ve .zip dosyaları
    python pgn_veritabani.py --klasor D:/pgn

Konum anahtarı: taşların dizilimi (FEN'in ilk alanı). Model yalnız dizilimi gördüğü için eşleşme dizilime göre
yapılır; hamle sırası isteğe bağlı ikinci bir filtredir. Bir konum bir maçta birden çok kez geçerse ilk
geçtiği hamle kaydedilir.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

import chess
import chess.pgn

HERE = Path(__file__).resolve().parent
VARSAYILAN_KLASOR = HERE / "pgn"
VARSAYILAN_DB = HERE / "pgn_dizin.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, path TEXT UNIQUE, size INTEGER, mtime REAL, games INTEGER);
CREATE TABLE IF NOT EXISTS games(id INTEGER PRIMARY KEY, file INTEGER, white TEXT, black TEXT, white_elo INTEGER,
    black_elo INTEGER, event TEXT, site TEXT, date TEXT, round TEXT, result TEXT, eco TEXT, start_fen TEXT,
    moves TEXT, plies INTEGER);
CREATE TABLE IF NOT EXISTS positions(key INTEGER, game INTEGER, ply INTEGER, PRIMARY KEY(key, game)) WITHOUT ROWID;
"""


def position_key(board_fen: str) -> int:
    """Dizilim -> 64 bit işaretli tamsayı (SQLite INTEGER)."""
    return int.from_bytes(hashlib.blake2b(board_fen.encode(), digest_size=8).digest(), "big", signed=True)


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def iter_pgn_sources(folder: Path):
    """(görünen ad, metin akışı) üretir: .pgn dosyaları ve .zip içindeki .pgn'ler."""
    for p in sorted(folder.rglob("*")):
        if p.suffix.lower() == ".pgn":
            yield p, lambda p=p: open(p, encoding="utf-8", errors="replace")
        elif p.suffix.lower() == ".zip":
            yield p, lambda p=p: _zip_reader(p)


def _zip_reader(p: Path):
    z = zipfile.ZipFile(p)
    names = [n for n in z.namelist() if n.lower().endswith(".pgn")]
    data = b"\n\n".join(z.read(n) for n in names)
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", errors="replace")


def build(folder: Path = VARSAYILAN_KLASOR, db_path: Path = VARSAYILAN_DB, verbose=True):
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=OFF")
    done = {r[0]: (r[1], r[2]) for r in con.execute("SELECT path, size, mtime FROM files")}
    total_new = 0
    for path, opener in iter_pgn_sources(folder):
        st = path.stat()
        key = str(path.relative_to(folder))
        if done.get(key) == (st.st_size, st.st_mtime):
            continue
        if key in done:                          # dosya değişmiş: eski kayıtlarını sil
            fid = con.execute("SELECT id FROM files WHERE path=?", (key,)).fetchone()[0]
            con.execute("DELETE FROM positions WHERE game IN (SELECT id FROM games WHERE file=?)", (fid,))
            con.execute("DELETE FROM games WHERE file=?", (fid,))
            con.execute("DELETE FROM files WHERE id=?", (fid,))
        cur = con.execute("INSERT INTO files(path, size, mtime, games) VALUES (?,?,?,0)", (key, st.st_size, st.st_mtime))
        fid = cur.lastrowid
        t0, n, rows = time.perf_counter(), 0, []
        with opener() as f:
            while True:
                try:
                    game = chess.pgn.read_game(f)
                except Exception:
                    continue
                if game is None:
                    break
                h = game.headers
                board = game.board()
                start_fen = board.fen() if h.get("FEN") else None
                moves, seen = [], {}
                seen[position_key(board.board_fen())] = 0
                try:
                    for ply, mv in enumerate(game.mainline_moves(), start=1):
                        board.push(mv)
                        moves.append(mv.uci())
                        k = position_key(board.board_fen())
                        if k not in seen:
                            seen[k] = ply
                except Exception:
                    pass
                if not moves:
                    continue
                gid = con.execute(
                    "INSERT INTO games(file, white, black, white_elo, black_elo, event, site, date, round, result, eco,"
                    " start_fen, moves, plies) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (fid, h.get("White", "?"), h.get("Black", "?"), _int(h.get("WhiteElo")), _int(h.get("BlackElo")),
                     h.get("Event", ""), h.get("Site", ""), h.get("Date", ""), h.get("Round", ""),
                     h.get("Result", "*"), h.get("ECO", ""), start_fen, " ".join(moves), len(moves))).lastrowid
                rows.extend((k, gid, p) for k, p in seen.items())
                n += 1
                if len(rows) > 200_000:
                    con.executemany("INSERT OR IGNORE INTO positions VALUES (?,?,?)", rows)
                    rows.clear()
        con.executemany("INSERT OR IGNORE INTO positions VALUES (?,?,?)", rows)
        con.execute("UPDATE files SET games=? WHERE id=?", (n, fid))
        con.commit()
        total_new += n
        if verbose:
            print(f"  {key}: {n} maç ({time.perf_counter() - t0:.1f} sn)", flush=True)
    games = con.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    con.close()
    if verbose:
        print(f"Bitti: {total_new} yeni maç eklendi, veritabanında toplam {games} maç.")
    return games


class GameDB:
    """Sunucunun kullandığı salt okunur erişim."""

    def __init__(self, db_path: Path = VARSAYILAN_DB):
        self.path = db_path

    def available(self):
        return self.path.exists()

    def _con(self):
        con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        return con

    def count(self):
        if not self.available():
            return 0
        with self._con() as con:
            return con.execute("SELECT COUNT(*) FROM games").fetchone()[0]

    def find(self, placement: str, turn: str | None = None, limit: int = 100):
        """placement: FEN'in ilk alanı. turn: 'w' / 'b' / None. Döner: (toplam, [maç]).
        Sıralama: maçtaki en yüksek Elo'lu oyuncu önce (eşitse en yeni maç)."""
        board = chess.Board(None)
        board.set_board_fen(placement)          # geçersizse ValueError
        key = position_key(board.board_fen())
        par = 0 if turn == "w" else 1 if turn == "b" else None
        # hamle sırası: standart başlangıçta çift ply = beyaz; FEN'le siyahın başladığı maçlarda tersi
        cond = "" if par is None else (f" AND (CASE WHEN g.start_fen IS NOT NULL AND instr(g.start_fen, ' b ') > 0"
                                       f" THEN 1 - (p.ply % 2) ELSE p.ply % 2 END) = {par}")
        with self._con() as con:
            total = con.execute(f"SELECT COUNT(*) FROM positions p JOIN games g ON g.id = p.game WHERE p.key=?{cond}",
                                (key,)).fetchone()[0]
            rows = con.execute(
                f"SELECT g.id, g.white, g.black, g.white_elo, g.black_elo, g.event, g.site, g.date, g.round, g.result,"
                f" g.eco, g.plies, g.start_fen, p.ply FROM positions p JOIN games g ON g.id = p.game"
                f" WHERE p.key=?{cond} ORDER BY MAX(COALESCE(g.white_elo, 0), COALESCE(g.black_elo, 0)) DESC,"
                f" g.date DESC, g.id DESC LIMIT ?", (key, limit)).fetchall()
        out = []
        for r in rows:
            start_black = bool(r["start_fen"]) and r["start_fen"].split()[1] == "b"
            black_to_move = (r["ply"] % 2 == 1) != start_black
            out.append({"id": r["id"], "beyaz": r["white"], "siyah": r["black"], "beyaz_elo": r["white_elo"],
                        "siyah_elo": r["black_elo"], "etkinlik": r["event"], "yer": r["site"], "tarih": r["date"],
                        "tur": r["round"], "sonuç": r["result"], "eco": r["eco"], "ply": r["ply"],
                        "hamle_no": r["ply"] // 2 + 1, "sıra": "b" if black_to_move else "w",
                        "toplam_ply": r["plies"]})
        return total, out

    def game(self, gid: int):
        with self._con() as con:
            r = con.execute("SELECT * FROM games WHERE id=?", (gid,)).fetchone()
        if r is None:
            return None
        return {"id": r["id"], "beyaz": r["white"], "siyah": r["black"], "beyaz_elo": r["white_elo"],
                "siyah_elo": r["black_elo"], "etkinlik": r["event"], "yer": r["site"], "tarih": r["date"],
                "tur": r["round"], "sonuç": r["result"], "eco": r["eco"],
                "başlangıç_fen": r["start_fen"] or chess.STARTING_FEN, "hamleler": r["moves"].split()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--klasor", type=Path, default=VARSAYILAN_KLASOR)
    ap.add_argument("--db", type=Path, default=VARSAYILAN_DB)
    a = ap.parse_args()
    print(f"PGN klasörü: {a.klasor}\nVeritabanı: {a.db}")
    if not any(a.klasor.rglob("*.pgn")) and not any(a.klasor.rglob("*.zip")):
        a.klasor.mkdir(parents=True, exist_ok=True)
        sys.exit(f"Klasörde .pgn / .zip yok. pgnmentor.com'dan indirdiğin dosyaları {a.klasor} içine koy.")
    build(a.klasor, a.db)
