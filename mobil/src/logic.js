// Satranç durum mantığı: konum kurma, kurallara uygunluk, hamle geçmişi.
// Kural motoru: chess.js (hamle üretimi, şah/mat/pat).
import { Chess } from 'chess.js';

export const FILES = 'abcdefgh';
export const EMPTY_PLACEMENT = '8/8/8/8/8/8/8/8';

// Kare adı <-> (sütun, satır) — satır 0 = 8. sıra (ekranda üstte)
export const sqName = (f, r) => FILES[f] + (8 - r);
export const sqCoord = (sq) => [FILES.indexOf(sq[0]), 8 - Number(sq[1])];

// FEN'in ilk alanından 8x8 dizi (null ya da 'K','p'...)
export function parsePlacement(placement) {
  const rows = placement.split('/');
  if (rows.length !== 8) return null;
  const grid = [];
  for (const row of rows) {
    const out = [];
    for (const ch of row) {
      if (/[1-8]/.test(ch)) for (let i = 0; i < Number(ch); i++) out.push(null);
      else if (/[prnbqkPRNBQK]/.test(ch)) out.push(ch);
      else return null;
    }
    if (out.length !== 8) return null;
    grid.push(out);
  }
  return grid;
}

const HOME = { K: ['e1', 'h1', 'K', 'R'], Q: ['e1', 'a1', 'K', 'R'], k: ['e8', 'h8', 'k', 'r'], q: ['e8', 'a8', 'k', 'r'] };

// Rok hakkı yalnız şah ve kale başlangıç karesindeyse mümkün
export function castlePossible(placement) {
  const g = parsePlacement(placement) || parsePlacement(EMPTY_PLACEMENT);
  const at = (sq) => { const [f, r] = sqCoord(sq); return g[r][f]; };
  const out = {};
  for (const [k, [ks, rs, kp, rp]] of Object.entries(HOME)) out[k] = at(ks) === kp && at(rs) === rp;
  return out;
}

// Dizilim + sıra + rok seçimleri -> FEN (olanaksız rok hakları atılır)
export function buildFen(placement, turn = 'w', castling = { K: true, Q: true, k: true, q: true }, ep = '-') {
  const poss = castlePossible(placement);
  const c = ['K', 'Q', 'k', 'q'].filter((k) => castling[k] && poss[k]).join('') || '-';
  return `${placement} ${turn} ${c} ${ep} 0 1`;
}

export function fenParts(fen) {
  const [placement, turn = 'w', castling = '-'] = fen.trim().split(/\s+/);
  return { placement, turn, castling: { K: castling.includes('K'), Q: castling.includes('Q'), k: castling.includes('k'), q: castling.includes('q') } };
}

// Konumun kurallara uygunluğu (masaüstündeki python-chess status() kontrollerinin karşılığı); boş liste = uygun
export function statusMessages(fen) {
  const { placement, turn } = fenParts(fen);
  const g = parsePlacement(placement);
  if (!g) return ['Dizilim okunamadı'];
  const all = g.flat();
  const count = (p) => all.filter((x) => x === p).length;
  const out = [];
  if (!all.some(Boolean)) return ['Tahta boş'];
  if (count('K') === 0) out.push('Beyaz şah yok');
  if (count('k') === 0) out.push('Siyah şah yok');
  if (count('K') > 1 || count('k') > 1) out.push('Bir tarafta birden fazla şah var');
  if ([...g[0], ...g[7]].some((x) => x === 'P' || x === 'p')) out.push('1. veya 8. sırada piyon var');
  // her başlangıç fazlası taş bir piyonun terfisinden gelmiş olmalı
  for (const white of [true, false]) {
    const L = (ch) => (white ? ch.toUpperCase() : ch);
    let lightB = 0, darkB = 0;
    g.forEach((row, r) => row.forEach((x, f) => { if (x === L('b')) ((f + r) % 2 === 0 ? lightB++ : darkB++); }));
    const promoted = Math.max(count(L('k')) - 1, 0) + Math.max(count(L('q')) - 1, 0) + Math.max(count(L('r')) - 2, 0) +
      Math.max(count(L('n')) - 2, 0) + Math.max(lightB - 1, 0) + Math.max(darkB - 1, 0);
    if (count(L('p')) + promoted > 8) { out.push('Bir tarafta olabileceğinden fazla taş var'); break; }
  }
  if (!out.length) {
    try {
      const other = new Chess(fen.replace(` ${turn} `, ` ${turn === 'w' ? 'b' : 'w'} `), { skipValidation: true });
      if (other.inCheck()) out.push('Hamle sırası olmayan tarafın şahı tehdit altında: hamle sırasını değiştir');
      const c = new Chess(fen, { skipValidation: true });
      if (c.inCheck()) {
        let ksq = null;
        g.forEach((row, r) => row.forEach((x, f) => { if (x === (turn === 'w' ? 'K' : 'k')) ksq = sqName(f, r); }));
        const chk = c.attackers(ksq, turn === 'w' ? 'b' : 'w');
        const steppers = chk.filter((sq) => 'pnk'.includes(c.get(sq).type)).length;
        if (chk.length > 2 || steppers > 1) out.push('Mümkün olmayan bir şah çekme durumu var');
      }
    } catch (e) {
      out.push('Konum okunamadı');
    }
  }
  return out;
}

export function isEmptyFen(fen) {
  return !fen || fen.split(' ')[0] === EMPTY_PLACEMENT;
}

// Kök FEN + hamle listesinden ply'deki konum (chess.js nesnesi). Geçersiz kökte null.
export function replay(rootFen, moves, ply) {
  let c;
  try {
    c = new Chess(rootFen, { skipValidation: true });
  } catch (e) {
    return null;
  }
  for (let i = 0; i < ply && i < moves.length; i++) {
    try {
      c.move(moves[i]);
    } catch (e) {
      break;
    }
  }
  return c;
}

// "12. Nf3" / "12... Nf6" etiketi
export function moveLabel(rootFen, moves, ply) {
  if (ply <= 0) return '';
  const prev = replay(rootFen, moves, ply - 1);
  if (!prev) return '';
  const n = prev.moveNumber();
  let san = '';
  try {
    san = new Chess(prev.fen(), { skipValidation: true }).move(moves[ply - 1]).san;
  } catch (e) {
    return '';
  }
  return prev.turn() === 'w' ? `${n}. ${san}` : `${n}... ${san}`;
}

export function gameStatus(c) {
  if (!c) return '';
  if (c.isCheckmate()) return 'Şah mat! Kazanan: ' + (c.turn() === 'w' ? 'Siyah' : 'Beyaz');
  if (c.isStalemate()) return 'Pat: oyun berabere.';
  if (c.isInsufficientMaterial()) return 'Yetersiz taş: oyun berabere.';
  if (c.inCheck()) return 'Şah!';
  return '';
}

export const uciToMove = (u) => ({ from: u.slice(0, 2), to: u.slice(2, 4), promotion: u.length > 4 ? u[4] : undefined });
export const moveToUci = (m) => m.from + m.to + (m.promotion || '');

// Basit homografi (4 nokta) — fotoğraf üstüne ızgara çizmek için
export function homography(src, dst) {
  const A = [], b = [];
  for (let i = 0; i < 4; i++) {
    const [x, y] = src[i], [u, v] = dst[i];
    A.push([x, y, 1, 0, 0, 0, -u * x, -u * y]); b.push(u);
    A.push([0, 0, 0, x, y, 1, -v * x, -v * y]); b.push(v);
  }
  const n = 8;
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    [A[c], A[p]] = [A[p], A[c]]; [b[c], b[p]] = [b[p], b[c]];
    for (let r = 0; r < n; r++) {
      if (r === c) continue;
      const k = A[r][c] / A[c][c];
      for (let j = c; j < n; j++) A[r][j] -= k * A[c][j];
      b[r] -= k * b[c];
    }
  }
  const h = b.map((v, i) => v / A[i][i]);
  return ([x, y]) => {
    const w = h[6] * x + h[7] * y + 1;
    return [(h[0] * x + h[1] * y + h[2]) / w, (h[3] * x + h[4] * y + h[5]) / w];
  };
}
