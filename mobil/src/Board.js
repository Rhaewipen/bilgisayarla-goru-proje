// Oynanabilir tahta: dokun-dokun ya da sürükle-bırak; terfi seçimi; en iyi hamle oku.
import { useEffect, useMemo, useRef, useState } from 'react';
import { Animated, Image, PanResponder, Pressable, StyleSheet, Text, View } from 'react-native';
import Svg, { Polygon } from 'react-native-svg';
import { C, PIECE_IMG } from './theme';
import { sqCoord, sqName } from './logic';

function mix(a, b, t) {
  const p = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return '#' + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, '0')).join('');
}

function pieceKey(p) {
  return p ? (p.color === 'w' ? p.type.toUpperCase() : p.type) : null;
}

// ekran (sütun, satır) <-> kare; çevrilmişse siyahlar aşağıda
const toSq = (c, r, flipped) => (flipped ? sqName(7 - c, 7 - r) : sqName(c, r));
const toDisp = (sq, flipped) => {
  const [f, r] = sqCoord(sq);
  return flipped ? [7 - f, 7 - r] : [f, r];
};

function arrowPoints(best, q, flipped) {
  const [f1, r1] = toDisp(best.slice(0, 2), flipped);
  const [f2, r2] = toDisp(best.slice(2, 4), flipped);
  let ax = f1 * q + q / 2, ay = r1 * q + q / 2;
  const bx = f2 * q + q / 2, by = r2 * q + q / 2;
  const L = Math.hypot(bx - ax, by - ay);
  if (L < 1) return null;
  const ux = (bx - ax) / L, uy = (by - ay) / L, nx = -uy, ny = ux;
  const shaft = q * 0.17, headW = q * 0.44, headL = q * 0.42;
  ax += ux * q * 0.18; ay += uy * q * 0.18;
  const hx = bx - ux * headL, hy = by - uy * headL;
  const pts = [
    [ax + (nx * shaft) / 2, ay + (ny * shaft) / 2], [hx + (nx * shaft) / 2, hy + (ny * shaft) / 2],
    [hx + (nx * headW) / 2, hy + (ny * headW) / 2], [bx, by],
    [hx - (nx * headW) / 2, hy - (ny * headW) / 2], [hx - (nx * shaft) / 2, hy - (ny * shaft) / 2],
    [ax - (nx * shaft) / 2, ay - (ny * shaft) / 2],
  ];
  return pts.map((p) => p.map((v) => v.toFixed(1)).join(',')).join(' ');
}

export default function Board({ size, chess, playable, lastMove, best, onMove, flipped = false }) {
  const q = size / 8;
  const [selected, setSelected] = useState(null);
  const [dragFrom, setDragFrom] = useState(null);
  const [promo, setPromo] = useState(null);
  const pos = useRef(new Animated.ValueXY({ x: 0, y: 0 })).current;
  const drag = useRef(null);
  const live = useRef({});
  live.current = { chess, playable, selected, q, onMove, flipped };

  // konum değişince seçimi bırak
  const fen = chess ? chess.fen() : '';
  useEffect(() => {
    setSelected(null);
    setPromo(null);
  }, [fen]);

  const targetsOf = (sq) => {
    const { chess: c } = live.current;
    if (!c || !sq) return [];
    try {
      return c.moves({ square: sq, verbose: true });
    } catch (e) {
      return [];
    }
  };

  const tryMove = (from, to) => {
    const ms = targetsOf(from).filter((m) => m.to === to);
    if (!ms.length) return false;
    if (ms.some((m) => m.promotion)) {
      setPromo({ from, to, color: live.current.chess.turn() });
    } else {
      live.current.onMove({ from, to });
    }
    setSelected(null);
    return true;
  };

  const at = (x, y) => {
    const { q: qq, flipped: fl } = live.current;
    const c = Math.floor(x / qq), r = Math.floor(y / qq);
    return c >= 0 && c < 8 && r >= 0 && r < 8 ? toSq(c, r, fl) : null;
  };

  const responder = useMemo(
    () =>
      PanResponder.create({
        onStartShouldSetPanResponder: () => true,
        onMoveShouldSetPanResponder: () => true,
        onPanResponderTerminationRequest: () => false,
        onPanResponderGrant: (e) => {
          const { chess: c, playable: ok, selected: sel, q: qq } = live.current;
          const x = e.nativeEvent.locationX, y = e.nativeEvent.locationY;
          drag.current = null;
          if (!ok || !c) return;
          const sq = at(x, y);
          if (!sq) return;
          if (sel && sel !== sq && tryMove(sel, sq)) return;
          const p = c.get(sq);
          if (p && p.color === c.turn()) {
            drag.current = { from: sq, x0: x, y0: y, moved: false, wasSelected: sel === sq };
            setSelected(sq);
            pos.setValue({ x: x - qq / 2, y: y - qq / 2 });
          } else {
            setSelected(null);
          }
        },
        onPanResponderMove: (e, g) => {
          const d = drag.current;
          if (!d) return;
          const { q: qq } = live.current;
          if (!d.moved && Math.abs(g.dx) + Math.abs(g.dy) > 5) {
            d.moved = true;
            setDragFrom(d.from);
          }
          if (d.moved) pos.setValue({ x: d.x0 + g.dx - qq / 2, y: d.y0 + g.dy - qq / 2 });
        },
        onPanResponderRelease: (e, g) => {
          const d = drag.current;
          drag.current = null;
          setDragFrom(null);
          if (!d) return;
          if (d.moved) {
            const to = at(d.x0 + g.dx, d.y0 + g.dy);
            if (to && to !== d.from) tryMove(d.from, to);
          } else if (d.wasSelected) {
            setSelected(null);
          }
        },
        onPanResponderTerminate: () => {
          drag.current = null;
          setDragFrom(null);
        },
      }),
    []
  );

  const board = chess ? chess.board() : Array.from({ length: 8 }, () => Array(8).fill(null));
  const pieceAt = (sq) => { const [f, r] = sqCoord(sq); return board[r][f]; };
  const targets = new Set(targetsOf(selected).map((m) => m.to));
  let checkSq = null;
  if (chess && playable && chess.inCheck()) {
    for (let r = 0; r < 8; r++) for (let f = 0; f < 8; f++) {
      const p = board[r][f];
      if (p && p.type === 'k' && p.color === chess.turn()) checkSq = sqName(f, r);
    }
  }
  const arrow = best && playable ? arrowPoints(best, q, flipped) : null;
  const coordSize = Math.max(9, q * 0.2);

  const squares = [];
  for (let r = 0; r < 8; r++) {
    for (let f = 0; f < 8; f++) {
      const sq = toSq(f, r, flipped);
      const light = (f + r) % 2 === 0;
      let col = light ? C.light : C.dark;
      if (lastMove && (sq === lastMove.from || sq === lastMove.to)) col = mix(col, C.lastMove, 0.55);
      if (sq === selected) col = mix(col, C.select, 0.55);
      const other = light ? C.dark : C.light;
      squares.push(
        <View key={sq} style={{ position: 'absolute', left: f * q, top: r * q, width: q, height: q, backgroundColor: col }}>
          {sq === checkSq && (
            <View style={[StyleSheet.absoluteFill, { alignItems: 'center', justifyContent: 'center' }]}>
              <View style={{ width: q * 0.95, height: q * 0.95, borderRadius: q, backgroundColor: 'rgba(220,30,30,0.35)' }} />
              <View style={{ position: 'absolute', width: q * 0.6, height: q * 0.6, borderRadius: q, backgroundColor: 'rgba(220,30,30,0.45)' }} />
            </View>
          )}
          {f === 0 && <Text style={[s.coord, { color: other, fontSize: coordSize, left: 2, top: 1 }]}>{sq[1]}</Text>}
          {r === 7 && <Text style={[s.coord, { color: other, fontSize: coordSize, right: 3, bottom: 0 }]}>{sq[0]}</Text>}
        </View>
      );
    }
  }

  const pieces = [];
  for (let r = 0; r < 8; r++) {
    for (let f = 0; f < 8; f++) {
      const sq = toSq(f, r, flipped);
      const k = pieceKey(pieceAt(sq));
      if (!k) continue;
      pieces.push(
        <Image key={'p' + sq} source={PIECE_IMG[k]}
          style={{ position: 'absolute', left: f * q, top: r * q, width: q, height: q, opacity: sq === dragFrom ? 0.25 : 1 }} />
      );
    }
  }

  const dots = [...targets].map((sq) => {
    const [f, r] = toDisp(sq, flipped);
    const occupied = !!pieceAt(sq);
    return occupied ? (
      <View key={'t' + sq} style={{ position: 'absolute', left: f * q + q * 0.03, top: r * q + q * 0.03, width: q * 0.94, height: q * 0.94,
        borderRadius: q, borderWidth: Math.max(3, q * 0.08), borderColor: 'rgba(20,85,30,0.5)' }} />
    ) : (
      <View key={'t' + sq} style={{ position: 'absolute', left: f * q + q * 0.35, top: r * q + q * 0.35, width: q * 0.3, height: q * 0.3,
        borderRadius: q, backgroundColor: 'rgba(20,85,30,0.5)' }} />
    );
  });

  const dragKey = dragFrom && chess ? pieceKey(chess.get(dragFrom)) : null;

  return (
    <View style={{ width: size, height: size }}>
      <View style={{ width: size, height: size }} {...responder.panHandlers}>
        <View pointerEvents="none" style={StyleSheet.absoluteFill}>
          {squares}
          {pieces}
          {dots}
          {arrow && (
            <Svg width={size} height={size} style={StyleSheet.absoluteFill}>
              <Polygon points={arrow} fill={C.arrow} />
            </Svg>
          )}
          {dragKey && (
            <Animated.Image source={PIECE_IMG[dragKey]}
              style={{ position: 'absolute', width: q * 1.25, height: q * 1.25, marginLeft: -q * 0.125, marginTop: -q * 0.35,
                transform: pos.getTranslateTransform() }} />
          )}
        </View>
      </View>
      {promo && (
        <Pressable style={[StyleSheet.absoluteFill, s.promoBack]} onPress={() => setPromo(null)}>
          <View style={s.promoBox}>
            {['q', 'r', 'b', 'n'].map((t) => (
              <Pressable key={t} style={({ pressed }) => [s.promoBtn, pressed && { backgroundColor: C.select }]}
                onPress={() => { const p = promo; setPromo(null); onMove({ from: p.from, to: p.to, promotion: t }); }}>
                <Image source={PIECE_IMG[promo.color === 'w' ? t.toUpperCase() : t]} style={{ width: q * 1.1, height: q * 1.1 }} />
              </Pressable>
            ))}
          </View>
        </Pressable>
      )}
    </View>
  );
}

const s = StyleSheet.create({
  coord: { position: 'absolute', fontWeight: '700' },
  promoBack: { backgroundColor: 'rgba(0,0,0,0.55)', alignItems: 'center', justifyContent: 'center' },
  promoBox: { flexDirection: 'row', backgroundColor: C.light, borderRadius: 12, padding: 6, gap: 4 },
  promoBtn: { borderRadius: 8, padding: 2 },
});
