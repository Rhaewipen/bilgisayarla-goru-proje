"""Satranç FEN sunucusu: fotoğraf al -> taşları ve tahtayı bul -> FEN döndür.

Çalıştırma (bilgisayarında):
    pip install -r requirements.txt
    python sunucu.py                 # http://0.0.0.0:8000 (aynı ağdaki telefon da erişebilir)

Uç noktalar:
    GET  /saglik   -> sunucu, model, maç veritabanı ve Stockfish bilgisi
    POST /analiz   -> form alanı 'foto' (jpg/png). Yanıt: JSON (aşağıda analiz() içinde açıklandı)
    GET  /oyunlar  -> konumun geçtiği maçlar;  GET /oyun/{id} -> bir maç
    POST /analiz64 -> /analiz ile aynı, fotoğraf JSON'da base64 ({"foto": ...}); mobil uygulama bunu kullanır
    POST /motor    -> {"fen": ..., "ms": 1000}: Stockfish değerlendirmesi ve en iyi hamle (mobil uygulama için)

Model: bu dosyanın yanındaki model/ klasörü (model_meta.json + .onnx dosyaları).
Yeni model gelince yalnızca model/ klasörünün içeriği değiştirilir; uygulamalar her zaman sunucudaki
modeli kullanır.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile

from chess_fen import (BOARD_CLASS, CLASS_NAMES, FEN_LETTER, Detection, detections_to_fen)
from mobile_reference import Model
from motor import Motor
from pgn_veritabani import GameDB

SURUM = "1.0"
MODEL_DIR = Path(os.environ.get("SATRANC_MODEL", Path(__file__).with_name("model")))
MAX_SIDE = 2048            # daha büyük fotoğraflar küçültülür (model zaten 1024'te çalışır)


def _load():
    meta_p = MODEL_DIR / "model_meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}

    def pick(key, pattern):
        name = (meta.get(key) or {}).get("onnx")
        if name and (MODEL_DIR / name).exists():
            return MODEL_DIR / name
        found = sorted(MODEL_DIR.glob(pattern))
        if not found:
            raise FileNotFoundError(f"{MODEL_DIR} içinde {pattern} bulunamadı")
        return found[0]

    pieces_p, corners_p = pick("pieces", "pieces*.onnx"), pick("corners", "corners*.onnx")
    cfg = dict(piece_conf=float(meta.get("piece_conf", 0.1)), board_conf=float(meta.get("board_conf", 0.25)),
               foot_shift=float(meta.get("foot_shift", 0.35)), color_weight=float(meta.get("color_weight", 6.0)))
    pieces = Model(str(pieces_p), int((meta.get("pieces") or {}).get("imgsz", 1024)), board=False)
    corners = Model(str(corners_p), int((meta.get("corners") or {}).get("imgsz", 640)), board=True)
    info = dict(taş_modeli=pieces_p.name, köşe_modeli=corners_p.name, taş_boyutu=pieces.size,
                köşe_boyutu=corners.size, **cfg)
    return pieces, corners, cfg, info


try:
    PIECES, CORNERS, CFG, INFO = _load()
except FileNotFoundError as ex:
    raise SystemExit(f"\n✖ Model bulunamadı: {ex}\n"
                     f"  Drive'daki satranc_proje/mobil_model_kendi klasörünün içindeki dosyaları\n"
                     f"  {MODEL_DIR} klasörüne kopyala ve tekrar çalıştır.\n")
DB = GameDB(Path(os.environ.get("SATRANC_PGN_DB", Path(__file__).with_name("pgn_dizin.sqlite"))))
MOTOR = Motor()
LOCK = threading.Lock()          # ONNX oturumları tek tek çalışsın (aynı anda gelen isteklerde bellek sabit)
app = FastAPI(title="Satranç FEN sunucusu", version=SURUM)
# Uygulamanın web sürümü (tarayıcı) de bağlanabilsin; telefondaki uygulama için gerekmez
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/saglik")
def saglik():
    return {"durum": "hazır", "sürüm": SURUM, "model": INFO, "maç_sayısı": DB.count(),
            "motor": bool(MOTOR.available())}


@app.post("/motor")
def motor(fen: str = Body(..., embed=True), ms: int = Body(1000, embed=True)):
    """Stockfish analizi (en fazla 3 sn). Yanıt: {bitti, derinlik, cp, mat, oran (beyazın kazanma payı 0..1),
    metin (+0.3 / M2), en_iyi (UCI), en_iyi_san, devam, motor}. Değerler beyazın gözünden."""
    if not MOTOR.available():
        raise HTTPException(404, "Stockfish yok: sunucu/stockfish klasörüne koy (BENIOKU).")
    try:
        return MOTOR.analyse(fen, ms)
    except ValueError as ex:
        raise HTTPException(400, str(ex) or "Geçersiz FEN.")
    except Exception as ex:
        raise HTTPException(500, f"Stockfish hatası: {ex}")


@app.get("/oyunlar")
def oyunlar(fen: str = Query(..., description="FEN ya da yalnız dizilim (FEN'in ilk alanı)"),
            sira: str | None = Query(None, description="w / b; boşsa hamle sırasına bakılmaz"),
            limit: int = Query(100, ge=1, le=1000)):
    """Bu dizilimin geçtiği maçlar (en yüksek Elo'lu oyuncunun maçı önce). Yanıt: {toplam, oyunlar: [...]}"""
    if not DB.available():
        raise HTTPException(404, "Maç veritabanı yok: sunucu klasöründe 'python pgn_veritabani.py' çalıştır.")
    try:
        total, rows = DB.find(fen.strip().split(" ")[0], sira if sira in ("w", "b") else None, limit)
    except ValueError:
        raise HTTPException(400, "Geçersiz FEN.")
    return {"toplam": total, "oyunlar": rows}


@app.get("/oyun/{gid}")
def oyun(gid: int):
    """Bir maçın başlıkları ve hamleleri (UCI)."""
    if not DB.available():
        raise HTTPException(404, "Maç veritabanı yok.")
    g = DB.game(gid)
    if g is None:
        raise HTTPException(404, "Maç bulunamadı.")
    return g


def _box(d: Detection):
    return {"sınıf": int(d.cls), "harf": FEN_LETTER[CLASS_NAMES[d.cls]] if d.cls < BOARD_CLASS else "",
            "ad": CLASS_NAMES[d.cls], "güven": round(float(d.conf), 3),
            "kutu": [round(float(d.x1), 1), round(float(d.y1), 1), round(float(d.x2), 1), round(float(d.y2), 1)]}


@app.post("/analiz")
async def analiz(foto: UploadFile = File(...)):
    """Yanıt:
    ok, hata, uyarılar, süre_ms, görüntü {genişlik, yükseklik, ölçek},
    kutular [{sınıf, harf, ad, güven, kutu[x1,y1,x2,y2]}]     (görüntü pikseli, gönderilen boyutta)
    yönler: 4 elemanlı liste, her biri {dizilim (FEN'in ilk alanı), köşeler [[x,y] a8,h8,h1,a1], düzeltmeler}
            yönler[0] sunucunun seçtiği yön; 'Tahtayı döndür' sırayla 1, 2, 3'ü gösterir.
    """
    return _analyze_bytes(await foto.read())


@app.post("/analiz64")
def analiz64(foto: str = Body(..., embed=True)):
    """/analiz ile aynı; fotoğraf JSON içinde base64 olarak gelir ({"foto": "..."}). Mobil uygulama bunu kullanır
    (telefonlarda dosya yükleme / multipart bazı cihazlarda sorun çıkarabiliyor)."""
    import base64
    try:
        data = base64.b64decode(foto.split(",", 1)[-1], validate=False)
    except Exception:
        raise HTTPException(400, "Fotoğraf (base64) okunamadı.")
    return _analyze_bytes(data)


def _analyze_bytes(data: bytes):
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "Görüntü okunamadı (jpg/png gönder).")
    h0, w0 = img.shape[:2]
    s = min(1.0, MAX_SIDE / max(h0, w0))
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    t0 = time.perf_counter()
    with LOCK:
        dets = PIECES.detect(img) + CORNERS.detect(img)
    t_model = time.perf_counter() - t0
    res = detections_to_fen(dets, gray, piece_conf=CFG["piece_conf"], board_conf=CFG["board_conf"],
                            foot_shift=CFG["foot_shift"], color_weight=CFG["color_weight"])
    back = 1.0 / s           # yanıttaki koordinatlar gönderilen görüntünün boyutunda
    boxes = []
    for d in dets:
        if (d.cls < BOARD_CLASS and d.conf >= CFG["piece_conf"]) or (d.cls == BOARD_CLASS and d.conf >= CFG["board_conf"]):
            b = _box(d)
            b["kutu"] = [round(v * back, 1) for v in b["kutu"]]
            boxes.append(b)
    out = {"ok": bool(res.ok), "hata": res.error, "uyarılar": list(res.warnings),
           "görüntü": {"genişlik": w0, "yükseklik": h0},
           "kutular": boxes, "yönler": [], "ızgara_oturtuldu": bool(res.grid_refined)}
    if res.ok:
        # Diğer 3 yön: oturtulmuş köşeler sabit tutulup yön zorlanır (ızgara yeniden aranmaz -> hızlı)
        fixed = [d for d in dets if d.cls < BOARD_CLASS] + [
            Detection(BOARD_CLASS, 1.0, x - 4, y - 4, x + 4, y + 4) for x, y in res.corners]
        for j in range(4):
            r = res if j == 0 else detections_to_fen(
                fixed, gray, piece_conf=CFG["piece_conf"], board_conf=0.5, foot_shift=CFG["foot_shift"],
                color_weight=CFG["color_weight"], force_rotation=(res.rotation + j) % 4, refine=False)
            out["yönler"].append({"dizilim": r.placement,
                                  "köşeler": [[round(float(x) * back, 1), round(float(y) * back, 1)] for x, y in r.corners],
                                  "düzeltmeler": list(r.corrections)})
    out["süre_ms"] = {"model": round(t_model * 1000), "toplam": round((time.perf_counter() - t0) * 1000)}
    return out


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    print(f"Model: {INFO['taş_modeli']} + {INFO['köşe_modeli']}  ->  http://0.0.0.0:{port}")
    print(f"Maç veritabanı: {DB.count()} maç" if DB.available() else
          "Maç veritabanı yok (isteğe bağlı): pgn/ klasörüne dosya koyup 'python pgn_veritabani.py' çalıştır.")
    print(f"Stockfish: {MOTOR.path}" if MOTOR.available() else
          "Stockfish yok (isteğe bağlı, mobil analiz için): sunucu/stockfish klasörüne koy.")
    uvicorn.run(app, host="0.0.0.0", port=port)
