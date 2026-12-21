"""Nesne tespiti çıktısından (taş kutuları + tahta köşeleri) FEN üretimi.

Hat (pipeline) — iki model:
  1) Taş modeli (YOLO26, tespit): 12 sınıf (6 taş x 2 renk) -> sınıf 0..11.
     Köşe modeli (YOLO26, tespit): 1 sınıf 'board-corner' -> sınıf 12. Her köşe ayrı bir
       kutu, kutunun merkezi = köşe noktası. (Pose modeli — 'board' kutusu + 4 anahtar
       nokta — da desteklenir ama denemede daha kötüydü.)
  2) 4 köşe saat yönünde sıralanır (tespit modunda 3 köşe varsa 4.'sü tamamlanır).
  3) Tahta düzlemi -> görüntü homografisi kurulur (4 nokta DLT).
  4) Yön belirsizliği (4 olası döndürme) iki ipucuyla çözülür:
       a) Kare renkleri: a8 / h1 açık, a1 / h8 koyu kare (klasik görüntü işleme).
       b) Taş yerleşimi: beyaz taşlar 1-2. sıraya, siyahlar 7-8. sıraya yakın,
          piyonlar 1. veya 8. sırada olamaz.
  5) Her taşın "ayak noktası" (kutu alt-orta noktası, tahta düzleminde kameradan
     uzağa doğru ~0.35 kare kaydırılır) tahta karesine eşlenir.
  6) 8x8 ızgara -> FEN.

Bu dosya yalnızca numpy kullanır; mobil uygulamada (Dart/Swift/Kotlin) aynı adımlar
birebir yeniden yazılabilsin diye OpenCV fonksiyonlarına bağımlı değildir.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# ---------------------------------------------------------------------------
# Sınıflar
# ---------------------------------------------------------------------------
CLASS_NAMES = [
    "white-pawn", "white-knight", "white-bishop", "white-rook", "white-queen", "white-king",
    "black-pawn", "black-knight", "black-bishop", "black-rook", "black-queen", "black-king",
    "board-corner",   # köşe modeli çıktısı
]
BOARD_CLASS = 12
FEN_LETTER = {
    "white-pawn": "P", "white-knight": "N", "white-bishop": "B",
    "white-rook": "R", "white-queen": "Q", "white-king": "K",
    "black-pawn": "p", "black-knight": "n", "black-bishop": "b",
    "black-rook": "r", "black-queen": "q", "black-king": "k",
}
LETTER_TO_CLASS = {FEN_LETTER[n]: i for i, n in enumerate(CLASS_NAMES[:12])}
FILES = "abcdefgh"

# Tahta düzlemi koordinatları: (0,0)=a8 dış köşesi, (8,0)=h8, (8,8)=h1, (0,8)=a1.
# Kare (sütun c=0..7 -> a..h, satır r=0..7 -> 8..1) merkezi (c+0.5, r+0.5).
BOARD_PTS = np.array([[0, 0], [8, 0], [8, 8], [0, 8]], dtype=np.float64)


@dataclass
class Detection:
    cls: int
    conf: float
    x1: float
    y1: float
    x2: float
    y2: float
    kpts: np.ndarray | None = None   # (4, 3): x, y, güven — yalnızca 'board' sınıfında
    probs: np.ndarray | None = None  # 12 sınıf skoru (varsa) - kural düzeltmesi için

    @property
    def center(self) -> tuple[float, float]:
        return (self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0


@dataclass
class FenResult:
    ok: bool
    fen: str | None = None                   # tam FEN (sıra bilgisi varsayılan 'w')
    placement: str | None = None             # yalnızca taş dizilimi kısmı
    grid: list[list[str]] | None = None      # 8x8, '' = boş; grid[0] = 8. sıra
    corners: np.ndarray | None = None        # 4x2, sıra: a8, h8, h1, a1 (görüntü pikseli)
    homography: np.ndarray | None = None     # tahta -> görüntü
    rotation: int | None = None              # seçilen döndürme indeksi (0..3)
    orientation_scores: list[float] = field(default_factory=list)
    color_score: float | None = None
    board_conf: float | None = None
    corners_estimated: bool = False          # 3 köşeden 4. tamamlandıysa True
    corner_kpt_conf: list[float] = field(default_factory=list)
    piece_squares: list[tuple[int, str, float, float]] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)   # tahta dışı / çakışma yüzünden atılanlar
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    grid_refined: bool = False               # köşeler ızgara desenine oturtulduysa True
    corrections: list[str] = field(default_factory=list)  # satranç kuralıyla yapılan sınıf düzeltmeleri
    refine_info: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Geometri
# ---------------------------------------------------------------------------
def homography_4pt(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """4 nokta eşlemesinden 3x3 homografi (DLT, h33=1). cv2.getPerspectiveTransform ile aynı."""
    a = np.zeros((8, 8))
    b = np.zeros(8)
    for i in range(4):
        x, y = src[i]
        u, v = dst[i]
        a[2 * i] = [x, y, 1, 0, 0, 0, -u * x, -u * y]
        a[2 * i + 1] = [0, 0, 0, x, y, 1, -v * x, -v * y]
        b[2 * i], b[2 * i + 1] = u, v
    h = np.linalg.solve(a, b)
    return np.append(h, 1.0).reshape(3, 3)


def apply_h(h: np.ndarray, pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    p = np.hstack([pts, np.ones((len(pts), 1))]) @ h.T
    return p[:, :2] / p[:, 2:3]


def order_clockwise(pts: np.ndarray) -> np.ndarray:
    """Noktaları ağırlık merkezine göre ekranda saat yönünde sıralar (y aşağı)."""
    pts = np.asarray(pts, dtype=np.float64)
    c = pts.mean(axis=0)
    ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
    return pts[np.argsort(ang)]


# ---------------------------------------------------------------------------
# Yön belirleme ipuçları
# ---------------------------------------------------------------------------
def complete_fourth_corner(three: np.ndarray) -> np.ndarray:
    """3 köşeden paralelkenar varsayımıyla 4. köşeyi kestirir (kaba yaklaşım)."""
    p = np.asarray(three, dtype=np.float64)
    pairs = [(0, 1), (0, 2), (1, 2)]
    i, j = pairs[int(np.argmax([np.linalg.norm(p[a] - p[b]) for a, b in pairs]))]  # en uzak çift = köşegen
    k = 3 - i - j                                                                     # ortadaki köşe
    return np.vstack([p, p[i] + p[j] - p[k]])


def dedupe_corners(corners: list[Detection], min_dist: float) -> list[Detection]:
    keep: list[Detection] = []
    for d in sorted(corners, key=lambda d: -d.conf):
        if all(np.hypot(d.center[0] - k.center[0], d.center[1] - k.center[1]) > min_dist for k in keep):
            keep.append(d)
    return keep


def _sample_square_brightness(gray: np.ndarray, h: np.ndarray, n: int = 5, inner: float = 0.4) -> np.ndarray:
    """Her karenin merkezindeki küçük bölgeden medyan parlaklık (8x8)."""
    hh, ww = gray.shape[:2]
    offs = (np.linspace(-inner / 2, inner / 2, n))
    gx, gy = np.meshgrid(offs, offs)
    local = np.stack([gx.ravel(), gy.ravel()], axis=1)
    out = np.full((8, 8), np.nan)
    for r in range(8):
        for c in range(8):
            pts = apply_h(h, local + [c + 0.5, r + 0.5])
            xs = np.round(pts[:, 0]).astype(int)
            ys = np.round(pts[:, 1]).astype(int)
            m = (xs >= 0) & (xs < ww) & (ys >= 0) & (ys < hh)
            if m.sum() >= max(3, n):
                out[r, c] = float(np.median(gray[ys[m], xs[m]]))
    return out


def color_parity_score(gray: np.ndarray, h: np.ndarray, occupied: np.ndarray) -> float:
    """+1'e yakın: (c+r) çift olan kareler (a8, h1 ...) açık renk -> bu yön doğru.
    -1'e yakın: 90 derece döndürülmüş. Boş karelerden ölçülür."""
    b = _sample_square_brightness(gray, h)
    rr, cc = np.mgrid[0:8, 0:8]
    light_mask = ((rr + cc) % 2 == 0) & ~occupied & ~np.isnan(b)
    dark_mask = ((rr + cc) % 2 == 1) & ~occupied & ~np.isnan(b)
    if light_mask.sum() < 3 or dark_mask.sum() < 3:
        light_mask = ((rr + cc) % 2 == 0) & ~np.isnan(b)
        dark_mask = ((rr + cc) % 2 == 1) & ~np.isnan(b)
        if light_mask.sum() < 3 or dark_mask.sum() < 3:
            return 0.0
    diff = np.median(b[light_mask]) - np.median(b[dark_mask])
    spread = np.std(b[~np.isnan(b)]) + 1e-6
    return float(np.tanh(diff / spread))


def piece_layout_score(squares: list[tuple[int, int, int]]) -> float:
    """squares: (sınıf, sütun, satır). Beyazlar alt (satır büyük), siyahlar üst."""
    w = [r for k, c, r in squares if k < 6]
    b = [r for k, c, r in squares if 6 <= k < 12]
    score = 0.0
    if w and b:
        score += (np.mean(w) - np.mean(b))          # [-7, 7]
    elif w:
        score += np.mean(w) - 3.5
    elif b:
        score += 3.5 - np.mean(b)
    for k, c, r in squares:                          # piyon 1. / 8. sırada olamaz
        if k in (0, 6) and r in (0, 7):
            score -= 2.0
    return float(score)


# ---------------------------------------------------------------------------
# Taş -> kare
# ---------------------------------------------------------------------------
def foot_point_board(d: Detection, h_inv: np.ndarray, shift: float) -> np.ndarray:
    """Kutunun alt-orta noktasını tahta düzlemine taşır, sonra görüntüde 'yukarı'
    yöne karşılık gelen tahta doğrultusunda `shift` kare kaydırır (taban merkezine)."""
    cx = (d.x1 + d.x2) / 2.0
    bottom = np.array([[cx, d.y2], [cx, d.y2 - max(2.0, 0.05 * (d.y2 - d.y1))]])
    pb = apply_h(h_inv, bottom)
    v = pb[1] - pb[0]
    n = np.linalg.norm(v)
    if not np.isfinite(n) or n < 1e-9:
        return pb[0]
    return pb[0] + v / n * shift


def assign_squares(pieces: list[Detection], h_inv: np.ndarray, shift: float, margin: float = 0.3):
    """Her taşı bir kareye atar. Çakışmada en yüksek güvenli taş kalır."""
    best: dict[tuple[int, int], tuple[Detection, np.ndarray]] = {}
    dropped = []
    for d in pieces:
        p = foot_point_board(d, h_inv, shift)
        if not np.all(np.isfinite(p)) or p.min() < -margin or p.max() > 8 + margin:
            dropped.append(f"{CLASS_NAMES[d.cls]} tahta dışında")
            continue
        c, r = int(np.clip(np.floor(p[0]), 0, 7)), int(np.clip(np.floor(p[1]), 0, 7))
        if (c, r) in best:
            other = best[(c, r)][0]
            loser = d if d.conf <= other.conf else other
            dropped.append(f"{CLASS_NAMES[loser.cls]} {FILES[c]}{8 - r} karesinde çakışma")
            if d.conf <= other.conf:
                continue
        best[(c, r)] = (d, p)
    return best, dropped


def _iou(a: Detection, b: Detection) -> float:
    ix = max(0.0, min(a.x2, b.x2) - max(a.x1, b.x1))
    iy = max(0.0, min(a.y2, b.y2) - max(a.y1, b.y1))
    inter = ix * iy
    u = (a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - inter
    return inter / u if u > 0 else 0.0


def rule_correct(assign: dict, all_dets: list[Detection], min_alt: float = 0.05):
    """Satranç kurallarıyla sınıf düzeltmesi. Aynı taş için modelin ikinci tercihlerini
    (aynı kutuya IoU>0.5 ile denk gelen diğer sınıf tespitleri) kullanır:
      * 1. ve 8. sırada piyon olamaz -> en iyi piyon olmayan alternatif
      * her rengin tam bir şahı olmalı (0 ise en güçlü şah adayı, >1 ise fazlası değişir)
      * bir renkte 8'den fazla piyon olamaz
    assign: {(c, r): (Detection, nokta)} (r=0 -> 8. sıra). Değiştirilmiş kopya + açıklamalar döner."""
    alts = {}
    for sq, (d, _) in assign.items():
        sc = {}
        if d.probs is not None:
            for k, v in enumerate(np.asarray(d.probs)[:12]):
                if v >= 0.001:
                    sc[k] = float(v)
        for o in all_dets:
            if o.cls < 12 and o.conf >= min_alt and (o is d or _iou(o, d) > 0.5):
                sc[o.cls] = max(sc.get(o.cls, 0.0), o.conf)
        alts[sq] = sc
    cls = {sq: d.cls for sq, (d, _) in assign.items()}
    conf = {sq: d.conf for sq, (d, _) in assign.items()}
    notes = []

    def name(sq):
        return f"{FILES[sq[0]]}{8 - sq[1]}"

    def switch(sq, allowed, why):
        cands = [(v, k) for k, v in alts[sq].items() if k in allowed and k != cls[sq] and v >= 0.001]
        if not cands:
            return False
        v, k = max(cands)
        notes.append(f"{name(sq)}: {FEN_LETTER[CLASS_NAMES[cls[sq]]]}->{FEN_LETTER[CLASS_NAMES[k]]} ({why})")
        cls[sq], conf[sq] = k, v
        return True

    for white in (True, False):
        pawn, king = (0, 5) if white else (6, 11)
        same = set(range(0, 6)) if white else set(range(6, 12))
        # piyon 1./8. sırada
        for sq in list(cls):
            if cls[sq] == pawn and sq[1] in (0, 7):
                switch(sq, same - {pawn}, "1./8. sırada piyon olamaz")
        # şah sayısı
        kings = [sq for sq in cls if cls[sq] == king]
        if len(kings) > 1:
            kings.sort(key=lambda q: -conf[q])
            for sq in kings[1:]:
                switch(sq, same - {king}, "ikinci şah olamaz")
        elif not kings:
            cands = [(alts[sq].get(king, 0.0), sq) for sq in cls if cls[sq] in same and sq not in ()]
            cands = [c for c in cands if c[0] >= 0.005]
            if cands:
                v, sq = max(cands)
                notes.append(f"{name(sq)}: {FEN_LETTER[CLASS_NAMES[cls[sq]]]}->"
                             f"{FEN_LETTER[CLASS_NAMES[king]]} (şah eksikti)")
                cls[sq], conf[sq] = king, v
        # 8'den fazla piyon
        pawns = sorted([sq for sq in cls if cls[sq] == pawn], key=lambda q: conf[q])
        for sq in pawns[:max(0, len(pawns) - 8)]:
            switch(sq, same - {pawn, king}, "8'den fazla piyon")
    out = {}
    for sq, (d, p) in assign.items():
        nd = d if cls[sq] == d.cls else Detection(cls[sq], conf[sq], d.x1, d.y1, d.x2, d.y2, d.kpts, d.probs)
        out[sq] = (nd, p)
    return out, notes


def grid_to_placement(grid: list[list[str]]) -> str:
    rows = []
    for r in range(8):
        s, e = "", 0
        for c in range(8):
            if grid[r][c]:
                if e:
                    s += str(e)
                    e = 0
                s += grid[r][c]
            else:
                e += 1
        if e:
            s += str(e)
        rows.append(s)
    return "/".join(rows)


def placement_to_grid(placement: str) -> list[list[str]]:
    grid = []
    for row in placement.split(" ")[0].split("/"):
        g = []
        for ch in row:
            g.extend([""] * int(ch)) if ch.isdigit() else g.append(ch)
        grid.append(g)
    return grid


def rotate_grid(grid: list[list[str]], k: int) -> list[list[str]]:
    """Izgarayı k*90 derece saat yönünde döndürür (yön hatası analizi için)."""
    a = np.array(grid, dtype=object)
    return np.rot90(a, -k).tolist()


def sanity_warnings(grid: list[list[str]]) -> list[str]:
    flat = [p for row in grid for p in row if p]
    w = []
    if flat.count("K") != 1:
        w.append(f"beyaz şah sayısı {flat.count('K')}")
    if flat.count("k") != 1:
        w.append(f"siyah şah sayısı {flat.count('k')}")
    if flat.count("P") > 8 or flat.count("p") > 8:
        w.append("8'den fazla piyon")
    if any(p in ("P", "p") for p in grid[0] + grid[7]):
        w.append("1. veya 8. sırada piyon")
    return w


# ---------------------------------------------------------------------------
# Ana fonksiyon
# ---------------------------------------------------------------------------
def detections_to_fen(
    detections: list[Detection],
    gray: np.ndarray | None = None,
    piece_conf: float = 0.35,
    board_conf: float = 0.25,
    foot_shift: float = 0.35,
    color_weight: float = 6.0,
    force_rotation: int | None = None,
    side_to_move: str = "w",
    rules: bool = True,
    refine: bool = True,
    manual_corners: bool = False,
) -> FenResult:
    """Tespitlerden FEN üretir.

    gray: gri tonlu görüntü (H, W) - kare rengi ipucu için. None ise yalnız taşlar kullanılır.
    force_rotation: 0..3 verilirse otomatik yön belirleme yerine bu kullanılır
                    (mobil uygulamada kullanıcının 'tahtayı döndür' butonu).
    refine: köşe modelinin kaba köşelerini görüntüdeki dama ızgarasına oturt (grid_refine).
    manual_corners: köşeler kullanıcıdan geldi (ızgaraya oturtma yine denenir, sonuç
                    kullanıcının köşelerinden en fazla ~1 kare uzaksa kabul edilir).
    """
    pieces = [d for d in detections if d.cls < 12 and d.conf >= piece_conf]
    res = FenResult(ok=False)
    boards = [d for d in detections if d.cls == BOARD_CLASS and d.conf >= board_conf]
    kp_boards = [d for d in boards if d.kpts is not None]
    if kp_boards:
        # (a) pose tahta modeli: tahta kutusu + 4 köşe anahtar noktası
        b = max(kp_boards, key=lambda d: d.conf)
        kp = np.asarray(b.kpts, dtype=np.float64)
        pts = kp[:4, :2]
        res.board_conf = b.conf
        if kp.shape[1] > 2:
            res.corner_kpt_conf = [float(v) for v in kp[:4, 2]]
            if min(res.corner_kpt_conf) < 0.5:
                res.warnings.append("bazı köşeler görünmüyor / düşük güven")
    else:
        # (b) köşe tespit modeli: her köşe ayrı bir kutu, merkezi = köşe noktası
        if boards:
            med = float(np.median([d.x2 - d.x1 for d in boards]))
            boards = dedupe_corners(boards, min_dist=0.5 * med)[:4]
        if len(boards) < 3:
            res.error = "Tahta köşeleri bulunamadı. Tahtanın tamamı kadrajda olacak şekilde tekrar çek."
            return res
        pts = np.array([d.center for d in boards])
        res.board_conf = float(np.mean([d.conf for d in boards]))
        res.corner_kpt_conf = [d.conf for d in boards]
        if len(pts) == 3:
            pts = complete_fourth_corner(pts)
            res.corners_estimated = True
            res.warnings.append("yalnızca 3 köşe bulundu, 4. köşe tahmin edildi: sonuç güvenilmez")
    quad = order_clockwise(pts)
    if refine and gray is not None:
        from grid_refine import refine_quad
        try:
            h_rough_inv = np.linalg.inv(homography_4pt(BOARD_PTS, quad))
            feet = np.array([foot_point_board(d, h_rough_inv, foot_shift) for d in detections
                             if d.cls < BOARD_CLASS and d.conf >= max(0.3, piece_conf)]).reshape(-1, 2)
            nq, info = refine_quad(gray, quad, feet=feet)
        except Exception as e:                      # ızgara oturtma asla hattı bozmasın
            nq, info = None, dict(ok=False, error=repr(e))
        res.refine_info = info
        if nq is not None and (not manual_corners or info.get("prior_dist", 9) < 1.2):
            quad = order_clockwise(nq)
            res.grid_refined = True
            if res.corners_estimated:
                res.warnings = [w for w in res.warnings if "4. köşe tahmin" not in w]

    # Dört olası yön için homografi ve puan
    cands = []
    for k in range(4):
        q = np.roll(quad, -k, axis=0)       # q[0]=a8, q[1]=h8, q[2]=h1, q[3]=a1
        try:
            h = homography_4pt(BOARD_PTS, q)
            h_inv = np.linalg.inv(h)
        except np.linalg.LinAlgError:
            cands.append(None)
            continue
        assign, dropped = assign_squares(pieces, h_inv, foot_shift)
        squares = [(d.cls, c, r) for (c, r), (d, _) in assign.items()]
        occ = np.zeros((8, 8), dtype=bool)
        for (c, r) in assign:
            occ[r, c] = True
        cs = color_parity_score(gray, h, occ) if gray is not None else 0.0
        ps = piece_layout_score(squares)
        cands.append(dict(q=q, h=h, assign=assign, dropped=dropped, cs=cs, ps=ps,
                          score=color_weight * cs + ps))

    valid = [i for i, c in enumerate(cands) if c is not None]
    if not valid:
        res.error = "Homografi kurulamadı (köşeler dejenere)."
        return res
    if force_rotation is not None and cands[force_rotation % 4] is not None:
        k = force_rotation % 4
    else:
        k = max(valid, key=lambda i: cands[i]["score"])
    best = cands[k]
    if rules:
        best["assign"], res.corrections = rule_correct(best["assign"], detections)

    grid = [["" for _ in range(8)] for _ in range(8)]
    piece_squares = []
    for (c, r), (d, p) in best["assign"].items():
        grid[r][c] = FEN_LETTER[CLASS_NAMES[d.cls]]
        piece_squares.append((d.cls, f"{FILES[c]}{8 - r}", float(p[0]), float(p[1])))

    placement = grid_to_placement(grid)
    res.ok = True
    res.placement = placement
    res.fen = f"{placement} {side_to_move} - - 0 1"
    res.grid = grid
    res.corners = best["q"]
    res.homography = best["h"]
    res.rotation = k
    res.orientation_scores = [c["score"] if c else float("-inf") for c in cands]
    res.color_score = best["cs"]
    res.piece_squares = piece_squares
    res.dropped = best["dropped"]
    res.warnings += sanity_warnings(grid)
    return res


def compare_placements(pred: str, gt: str) -> dict:
    """Kare bazında karşılaştırma + yön hatası (döndürülmüş hali doğru mu?)."""
    gp, gg = placement_to_grid(pred), placement_to_grid(gt)
    wrong = sum(gp[r][c] != gg[r][c] for r in range(8) for c in range(8))
    per_rot = [sum(rg[r][c] != gg[r][c] for r in range(8) for c in range(8))
               for rg in (rotate_grid(gp, k) for k in range(4))]
    best_rot_wrong = min(per_rot)
    return dict(square_errors=wrong, exact=wrong == 0,
                square_errors_any_rotation=best_rot_wrong,
                orientation_error=(best_rot_wrong < wrong),
                rotation_off=int(np.argmin(per_rot)) * 90 if best_rot_wrong < wrong else 0)


# ---------------------------------------------------------------------------
# Ultralytics yardımcıları
# ---------------------------------------------------------------------------
def detections_from_ultralytics(result, board_model: bool = False) -> list[Detection]:
    """Ultralytics sonucunu Detection listesine çevirir. board_model=True: sınıf 0 -> 12 (board)."""
    b = result.boxes
    xyxy = b.xyxy.cpu().numpy()
    cls = b.cls.cpu().numpy().astype(int)
    conf = b.conf.cpu().numpy()
    kp = result.keypoints.data.cpu().numpy() if getattr(result, "keypoints", None) is not None else None
    out = []
    for i, (box, c, s) in enumerate(zip(xyxy, cls, conf)):
        if not board_model and c >= BOARD_CLASS:
            continue
        c = BOARD_CLASS if board_model else int(c)
        k = kp[i] if (kp is not None and board_model) else None
        out.append(Detection(c, float(s), *map(float, box), kpts=k))
    return out


def draw_result(img_bgr: np.ndarray, dets: list[Detection], res: FenResult):
    """Görselleştirme (OpenCV gerekir): kutular, tahta ızgarası, kare adları."""
    import cv2

    out = img_bgr.copy()
    s = max(1, int(round(max(out.shape[:2]) / 800)))
    for d in dets:
        if d.cls == BOARD_CLASS:
            if d.kpts is not None:
                for x, y, *_ in np.asarray(d.kpts):
                    cv2.circle(out, (int(x), int(y)), 6 * s, (0, 200, 255), -1)
            else:
                cv2.rectangle(out, (int(d.x1), int(d.y1)), (int(d.x2), int(d.y2)), (0, 200, 255), 2 * s)
            continue
        color = (255, 255, 255) if d.cls < 6 else (40, 40, 40)
        cv2.rectangle(out, (int(d.x1), int(d.y1)), (int(d.x2), int(d.y2)), color, 2 * s)
        if d.cls < 12:
            cv2.putText(out, FEN_LETTER[CLASS_NAMES[d.cls]], (int(d.x1), int(d.y1) - 3 * s),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6 * s, (0, 0, 255), 2 * s)
    if res.ok:
        h = res.homography
        for i in range(9):
            for a, b in (([i, 0], [i, 8]), ([0, i], [8, i])):
                p = apply_h(h, np.array([a, b], dtype=float)).astype(int)
                cv2.line(out, tuple(p[0]), tuple(p[1]), (0, 255, 0), s)
        for name, pt in zip(("a8", "h8", "h1", "a1"), res.corners):
            cv2.putText(out, name, (int(pt[0]), int(pt[1])), cv2.FONT_HERSHEY_SIMPLEX,
                        0.9 * s, (255, 0, 255), 2 * s)
    return out


def render_board_svg(placement: str, size: int = 320) -> str:
    """FEN'den basit 2B tahta (SVG) - not defterinde göstermek için."""
    glyph = {"K": "♔", "Q": "♕", "R": "♖", "B": "♗", "N": "♘", "P": "♙",
             "k": "♚", "q": "♛", "r": "♜", "b": "♝", "n": "♞", "p": "♟"}
    q = size / 8
    g = placement_to_grid(placement)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}">']
    for r in range(8):
        for c in range(8):
            fill = "#f0d9b5" if (r + c) % 2 == 0 else "#b58863"
            parts.append(f'<rect x="{c*q}" y="{r*q}" width="{q}" height="{q}" fill="{fill}"/>')
            if g[r][c]:
                parts.append(f'<text x="{c*q+q/2}" y="{r*q+q*0.78}" font-size="{q*0.8}" '
                             f'text-anchor="middle">{glyph[g[r][c]]}</text>')
    parts.append("</svg>")
    return "".join(parts)
