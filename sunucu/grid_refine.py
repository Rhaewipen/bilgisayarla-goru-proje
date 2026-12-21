"""Kaba köşelerden gerçek 8x8 ızgaraya oturtma (yalnız numpy; mobilde Dart'a çevrilebilir).

Köşe modeli bazen dış çerçevenin/minderin köşesini işaretler, bazen bir köşeyi kaçırır
(3 köşeden 4.sü tahmin edilir). Bu modül:
  1. Kaba dörtgenle görüntüyü yaklaşık kuşbakışına çevirir (taşma payıyla).
  2. Satranç tahtasının iç kesişim noktalarını (X-köşe: iki açık iki koyu kare buluşması)
     dönmeden bağımsız bir testle bulur.
  3. Bir tohum noktadan başlayıp komşu X-köşeleri izleyerek kafesi büyütür
     (her noktaya tamsayı (i, j) kafes koordinatı verir; perspektife uyum sağlar).
  4. Kafesin hangi 8x8 penceresinin tahta olduğunu seçer: X-köşelerin hepsi içte olmalı,
     pencere içindeki kareler dama deseni göstermeli, pencere dışı (çerçeve) göstermemeli,
     kaba köşelere yakınlık da hafif bir ipucu.
Sonuç tutarlı değilse None döner ve ilk dörtgen aynen kullanılır.
"""
from __future__ import annotations

import numpy as np

PP = 32          # kuşbakışı görüntüde (kaba) kare başına piksel
PAD = 2.5        # kaba dörtgenin dışına kaç kare taşabilir
BOARD = np.array([[0, 0], [8, 0], [8, 8], [0, 8]], dtype=np.float64)
LINE_SCORE = False   # pencere seçimi: sıra/sütun bazlı dama gücü (False: eski bütün-pencere ölçütü)


# ---------------------------------------------------------------- yardımcılar
def homography_n(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """N>=4 nokta için normalize DLT."""
    def norm(p):
        m = p.mean(0)
        s = np.sqrt(2) / max(np.mean(np.linalg.norm(p - m, axis=1)), 1e-9)
        return np.array([[s, 0, -s * m[0]], [0, s, -s * m[1]], [0, 0, 1]]), (p - m) * s
    ts, s = norm(np.asarray(src, float))
    td, d = norm(np.asarray(dst, float))
    a = np.zeros((2 * len(s), 9))
    a[0::2, 0:2], a[0::2, 2] = -s, -1
    a[0::2, 6:8], a[0::2, 8] = s * d[:, :1], d[:, 0]
    a[1::2, 3:5], a[1::2, 5] = -s, -1
    a[1::2, 6:8], a[1::2, 8] = s * d[:, 1:], d[:, 1]
    _, _, vt = np.linalg.svd(a)
    h = np.linalg.inv(td) @ vt[-1].reshape(3, 3) @ ts
    return h / h[2, 2]


def apply_h(h: np.ndarray, p: np.ndarray) -> np.ndarray:
    p = np.atleast_2d(np.asarray(p, float))
    q = np.c_[p, np.ones(len(p))] @ h.T
    return q[:, :2] / q[:, 2:3]


def _sample(g: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bilineer örnekleme; dışarısı NaN."""
    hh, ww = g.shape
    bad = (~np.isfinite(x)) | (~np.isfinite(y))
    x, y = np.nan_to_num(x, nan=-1.0), np.nan_to_num(y, nan=-1.0)
    bad |= (x < 0) | (x > ww - 1) | (y < 0) | (y > hh - 1)
    x = np.clip(x, 0, ww - 1.001)
    y = np.clip(y, 0, hh - 1.001)
    x0, y0 = x.astype(int), y.astype(int)
    fx, fy = x - x0, y - y0
    v = (g[y0, x0] * (1 - fx) * (1 - fy) + g[y0, x0 + 1] * fx * (1 - fy)
         + g[y0 + 1, x0] * (1 - fx) * fy + g[y0 + 1, x0 + 1] * fx * fy)
    v[bad] = np.nan
    return v


def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    r = max(1, int(3 * sigma))
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * sigma ** 2))
    k /= k.sum()
    p = np.pad(a, r, mode="edge")
    out = sum(k[i] * p[i:i + a.shape[0], :] for i in range(2 * r + 1))
    out = sum(k[i] * out[:, i:i + a.shape[1]] for i in range(2 * r + 1))
    return out


# ---------------------------------------------------------------- 1-2) X-köşeler
def warp(gray: np.ndarray, h_board_to_img: np.ndarray) -> np.ndarray:
    n = int(round((8 + 2 * PAD) * PP))
    u = (np.arange(n) + 0.5) / PP - PAD
    uu, vv = np.meshgrid(u, u)
    xy = apply_h(h_board_to_img, np.c_[uu.ravel(), vv.ravel()])
    return _sample(gray.astype(np.float32), xy[:, 0], xy[:, 1]).reshape(n, n)


def xcorners(w: np.ndarray, max_n: int = 400):
    """Kuşbakışı görüntüde X-köşe adayları: (noktalar[N,2], skor[N])."""
    nanm = np.isnan(w)
    f = np.where(nanm, np.nanmean(w) if (~nanm).any() else 0, w)
    g = _blur(f, 0.07 * PP)
    ixx = g[1:-1, 2:] - 2 * g[1:-1, 1:-1] + g[1:-1, :-2]
    iyy = g[2:, 1:-1] - 2 * g[1:-1, 1:-1] + g[:-2, 1:-1]
    ixy = (g[2:, 2:] - g[2:, :-2] - g[:-2, 2:] + g[:-2, :-2]) / 4
    det = np.zeros_like(g)
    det[1:-1, 1:-1] = np.maximum(0, -(ixx * iyy - ixy ** 2))
    det[_blur(nanm.astype(float), 2) > 0.01] = 0
    r = int(0.25 * PP)
    p = np.pad(det, r, constant_values=0)
    mx = det.copy()
    n = det.shape[0]
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dy or dx:
                mx = np.maximum(mx, p[r + dy:r + dy + n, r + dx:r + dx + n])
    ys, xs = np.nonzero((det >= mx) & (det > 0))
    if len(xs) == 0:
        return np.zeros((0, 2)), np.zeros(0)
    order = np.argsort(-det[ys, xs])[: max_n * 2]
    xs, ys = xs[order].astype(float), ys[order].astype(float)
    # dönmeden bağımsız doğrulama: çember üzerinde 2. harmonik baskın olmalı
    ang = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    rad = 0.22 * PP
    cx = xs[:, None] + rad * np.cos(ang)[None]
    cy = ys[:, None] + rad * np.sin(ang)[None]
    v = _sample(f, cx.ravel(), cy.ravel()).reshape(cx.shape)
    ok = ~np.isnan(v).any(1)
    v = np.nan_to_num(v - np.nanmean(v, 1, keepdims=True))
    f1 = np.abs((v * np.exp(-1j * ang)[None]).sum(1))
    f2 = np.abs((v * np.exp(-2j * ang)[None]).sum(1))
    energy = np.sqrt((v ** 2).sum(1) * len(ang) / 2) + 1e-6
    q = f2 / energy
    std = v.std(1)
    good = ok & (q > 0.62) & (f2 > 1.5 * f1) & (std > 6)
    pts = np.c_[xs[good], ys[good]]
    sc = q[good] * np.minimum(std[good] / 25, 1.0)
    o = np.argsort(-sc)[:max_n]
    return pts[o], sc[o]


# ---------------------------------------------------------------- 3) kafes büyütme
def grow_lattice(pts: np.ndarray, seed: int) -> dict:
    """Tohumdan başlayarak X-köşelere tamsayı kafes koordinatı verir. {(i,j): nokta_indeksi}"""
    d = np.linalg.norm(pts - pts[seed], axis=1)
    cand = [c for c in np.argsort(d)[1:9] if 0.45 * PP < d[c] < 1.6 * PP]
    if len(cand) < 2:
        return {}
    v1 = pts[cand[0]] - pts[seed]
    v2 = None
    for c in cand[1:]:
        v = pts[c] - pts[seed]
        cosang = abs(v @ v1) / (np.linalg.norm(v) * np.linalg.norm(v1))
        ratio = np.linalg.norm(v) / np.linalg.norm(v1)
        if cosang < 0.45 and 0.6 < ratio < 1.7:
            v2 = v
            break
    if v2 is None:
        return {}
    grid = {(0, 0): seed}
    basis = {(0, 0): (v1, v2)}
    used = {seed}
    queue = [(0, 0)]
    while queue:
        ij = queue.pop(0)
        p = pts[grid[ij]]
        b1, b2 = basis[ij]
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nij = (ij[0] + di, ij[1] + dj)
            if nij in grid:
                continue
            opp = (ij[0] - di, ij[1] - dj)
            step = p - pts[grid[opp]] if opp in grid else di * b1 + dj * b2
            pred = p + step
            dd = np.linalg.norm(pts - pred, axis=1)
            k = int(np.argmin(dd))
            if dd[k] < 0.3 * np.linalg.norm(step) and k not in used:
                grid[nij] = k
                used.add(k)
                nb1 = (pts[k] - p) * di if di else b1
                nb2 = (pts[k] - p) * dj if dj else b2
                basis[nij] = (nb1, nb2)
                queue.append(nij)
    return grid


def _fit_lattice(grid: dict, pts: np.ndarray):
    """Kafes koordinatı -> nokta homografisi; tutarsız noktaları atarak."""
    keys = list(grid)
    src = np.array(keys, float)
    dst = pts[[grid[k] for k in keys]]
    m = np.ones(len(keys), bool)
    h, res = None, None
    for _ in range(3):
        if m.sum() < 6:
            return None, None, None
        h = homography_n(src[m], dst[m])
        res = np.linalg.norm(apply_h(h, src) - dst, axis=1) / PP
        m = res < 0.18
    if m.sum() < 6:
        return None, None, None
    return h, src[m], float(np.sqrt(np.mean(res[m] ** 2)))


# ---------------------------------------------------------------- 4) pencere seçimi
def _cell_means(w: np.ndarray, hl: np.ndarray, i0: int, j0: int, n: int) -> np.ndarray:
    """Kafes hücreleri [j, i] (i0..i0+n-1, j0..j0+n-1) için merkez çevresi ortalama parlaklık."""
    off = np.array([(a, b) for a in (-0.2, 0, 0.2) for b in (-0.2, 0, 0.2)])
    ii, jj = np.meshgrid(np.arange(n), np.arange(n))
    centers = np.c_[ii.ravel() + i0 + 0.5, jj.ravel() + j0 + 0.5]
    allp = (centers[:, None, :] + off[None]).reshape(-1, 2)
    xy = apply_h(hl, allp)
    v = _sample(w, xy[:, 0], xy[:, 1]).reshape(len(centers), len(off))
    cnt = np.isfinite(v).sum(1)
    with np.errstate(all="ignore"):
        m = np.nansum(v, 1) / np.maximum(cnt, 1)
    m[cnt < 5] = np.nan
    return m.reshape(n, n)


def _alt(block: np.ndarray) -> float:
    if block.size == 0:
        return np.nan
    par = (np.add.outer(np.arange(block.shape[0]), np.arange(block.shape[1])) % 2).astype(bool)
    a, b = block[par], block[~par]
    a, b = a[np.isfinite(a)], b[np.isfinite(b)]
    if len(a) < 6 or len(b) < 6:
        return np.nan
    return float(abs(np.median(a) - np.median(b)))


def _line_alt(v: np.ndarray) -> float:
    """Bir hücre sırasının dama (sıralı açık-koyu) gücü: |medyan((-1)^k (v_k - v_k+1))|.
    Çerçeve şeridi (tekdüze) ~0, gerçek tahta sırası yüksek; üzerinde taş olsa da medyan dayanıklı."""
    v = np.asarray(v, float)
    d = (v[:-1] - v[1:]) * np.where(np.arange(len(v) - 1) % 2 == 0, 1.0, -1.0)
    d = d[np.isfinite(d)]
    if len(d) < 3:
        return np.nan
    return float(abs(np.median(d)))


def _window_score_lines(cm: np.ndarray, r0: int, c0: int) -> float:
    """Pencere içindeki 16 sıra/sütunun dama gücü toplamı - dışındaki 4 komşu şeridin 2 katı."""
    n = cm.shape[0]
    if r0 < 1 or c0 < 1 or r0 + 9 > n or c0 + 9 > n:
        return -1e9
    inside = [_line_alt(cm[r0 + k, c0:c0 + 8]) for k in range(8)] + \
             [_line_alt(cm[r0:r0 + 8, c0 + k]) for k in range(8)]
    ring = [_line_alt(cm[r0 - 1, c0:c0 + 8]), _line_alt(cm[r0 + 8, c0:c0 + 8]),
            _line_alt(cm[r0:r0 + 8, c0 - 1]), _line_alt(cm[r0:r0 + 8, c0 + 8])]
    ins = [x for x in inside if np.isfinite(x)]
    if len(ins) < 8:
        return -1e9
    ring = [x for x in ring if np.isfinite(x)]
    return float(np.sum(ins) * 16 / len(ins) - 2.0 * np.sum(ring))


def _window_score(cm: np.ndarray, r0: int, c0: int) -> float:
    """cm[j, i]: genişletilmiş hücre ortalamaları; (r0, c0) pencerenin sol üst hücresi.
    Pencere içi dama karşıtlığı - pencereyi çevreleyen halkanın dama karşıtlığı."""
    inside = _alt(cm[r0:r0 + 8, c0:c0 + 8])
    if not np.isfinite(inside):
        return -1e9
    ring = []
    for blk in (cm[r0 - 1:r0, c0:c0 + 8], cm[r0 + 8:r0 + 9, c0:c0 + 8],
                cm[r0:r0 + 8, c0 - 1:c0].T, cm[r0:r0 + 8, c0 + 8:c0 + 9].T):
        if blk.size and r0 >= 1 and c0 >= 1:
            v = blk.ravel()
            # halkadaki ardışık hücreler arasındaki fark: çerçevede küçük, tahtada büyük
            dv = np.abs(np.diff(v))
            dv = dv[np.isfinite(dv)]
            if len(dv) >= 3:
                ring.append(float(np.median(dv)))
    outside = float(np.mean(ring)) if ring else 0.0
    return inside - outside


PIECE_W = 6.0   # pencere içindeki her güvenilir taş için puan (taşlar tahtanın üstündedir)


def refine_quad(gray: np.ndarray, quad: np.ndarray, min_points: int = 12, feet: np.ndarray | None = None):
    """quad: kaba 4 köşe (görüntü pikseli, saat yönünde). Döner: (yeni_quad | None, bilgi).
    feet: güvenilir taş tespitlerinin ayak noktaları (kaba tahta koordinatında, Nx2) - pencere
    seçiminde 'taşlar tahtanın üstünde olmalı' ipucu (başlangıç dizilişi gibi kenar sıraların taşla
    dolu olduğu, dama deseninin görünmediği durumlarda belirleyici)."""
    info = dict(ok=False)
    q = np.asarray(quad, dtype=np.float64)
    try:
        h0 = homography_n(BOARD, q)
    except np.linalg.LinAlgError:
        return None, info
    w = warp(gray, h0)
    pts, sc = xcorners(w)
    info["xcorners"] = int(len(pts))
    if len(pts) < min_points:
        return None, info
    best = {}
    for seed in range(min(10, len(pts))):
        g = grow_lattice(pts, seed)
        if len(g) > len(best):
            best = g
        if len(best) >= 40:
            break
    info["lattice"] = len(best)
    if len(best) < min_points:
        return None, info
    hl, keys, rms = _fit_lattice(best, pts)
    if hl is None or len(keys) < min_points:
        return None, info
    info["rms"] = rms
    imin, jmin = keys.min(0).astype(int)
    imax, jmax = keys.max(0).astype(int)
    info["span"] = (int(imax - imin), int(jmax - jmin))
    if imax - imin > 8 or jmax - jmin > 8:
        return None, info          # 9x9'dan geniş: başka desen / yanlış eşleşme
    # hücre ortalamaları: olası tüm pencereleri + 1 hücrelik halkayı kapsayan alan
    i0, j0 = int(imax) - 8 - 1, int(jmax) - 8 - 1
    ni, nj = int(imin) + 8 + 1 - i0 + 1, int(jmin) + 8 + 1 - j0 + 1
    nn = max(ni, nj)
    cm = _cell_means(w, hl, i0, j0, nn)
    rough_l = apply_h(np.linalg.inv(hl), (BOARD + PAD) * PP - 0.5)   # kaba köşeler kafes koordinatında
    feet_l = apply_h(np.linalg.inv(hl), (np.asarray(feet, float) + PAD) * PP - 0.5) if feet is not None and len(feet) else np.zeros((0, 2))
    cands = []
    for oi in range(int(imax) - 8, int(imin) + 1):
        for oj in range(int(jmax) - 8, int(jmin) + 1):
            # X-köşeler pencerenin içinde ya da kenarında (kenar-çerçeve birleşimi) olmalı
            s = _window_score_lines(cm, oj - j0, oi - i0) / 8.0 if LINE_SCORE else _window_score(cm, oj - j0, oi - i0)
            win = BOARD + (oi, oj)
            dist = min(np.mean(np.linalg.norm(np.roll(ww_, k, 0) - rough_l, axis=1))
                       for ww_ in (win, win[::-1]) for k in range(4))
            n_in = int(np.sum((feet_l[:, 0] >= oi) & (feet_l[:, 0] <= oi + 8) & (feet_l[:, 1] >= oj) & (feet_l[:, 1] <= oj + 8)))
            cands.append((s - 6.0 * max(0.0, dist - 0.8) + PIECE_W * n_in, oi, oj, s, dist))
    if not cands:
        return None, info
    cands.sort(reverse=True)
    info["cands"] = [(round(c[0], 1), c[1] - int(imin), c[2] - int(jmin), round(c[3], 1), round(c[4], 2)) for c in cands[:6]]
    tot, oi, oj, s, dist = cands[0]
    info.update(window=(oi - int(imin), oj - int(jmin)), window_score=round(float(s), 1),
                prior_dist=round(float(dist), 2), n_windows=len(cands),
                margin=round(float(tot - cands[1][0]), 1) if len(cands) > 1 else 99.0)
    if s < 12:
        return None, info          # pencere içinde belirgin dama deseni yok
    corners_w = apply_h(hl, BOARD + (oi, oj))
    corners_b = (corners_w + 0.5) / PP - PAD
    info["ok"] = True
    return apply_h(h0, corners_b), info
