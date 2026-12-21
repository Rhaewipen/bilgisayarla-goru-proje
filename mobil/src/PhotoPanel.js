// Fotoğraf + bulunan ızgara, süre/taş sayısı ve FEN satırı (kopyala butonuyla)
import { useState } from 'react';
import { ActivityIndicator, Image, Platform, StyleSheet, Text, TextInput, View } from 'react-native';
import Svg, { Line, Text as SvgText } from 'react-native-svg';
import { C } from './theme';
import { homography } from './logic';
import { IconButton } from './Widgets';

function GridOverlay({ corners, scale, ox, oy, w, h }) {
  const pts = corners.map(([x, y]) => [x * scale + ox, y * scale + oy]);
  const H = homography([[0, 0], [8, 0], [8, 8], [0, 8]], pts);
  const lines = [];
  for (let i = 0; i <= 8; i++) {
    for (const [a, b] of [[[i, 0], [i, 8]], [[0, i], [8, i]]]) {
      const [x1, y1] = H(a), [x2, y2] = H(b);
      lines.push(<Line key={`${i}-${a[0]}-${a[1]}`} x1={x1} y1={y1} x2={x2} y2={y2} stroke="#50dc50" strokeWidth={1} />);
    }
  }
  return (
    <Svg width={w} height={h} style={StyleSheet.absoluteFill} pointerEvents="none">
      {lines}
      {['a8', 'h8', 'h1', 'a1'].map((n, i) => (
        <SvgText key={n} x={pts[i][0] + 3} y={pts[i][1] - 3} fill="#ff78ff" stroke="#000" strokeWidth={0.6}
          fontSize={12} fontWeight="bold">{n}</SvgText>
      ))}
    </Svg>
  );
}

export default function PhotoPanel({ width, photo, result, rot, busy, info, fen, onFenSubmit, onCopy, onRotate }) {
  const [edit, setEdit] = useState(null);
  const boxW = width;
  let boxH = 120, img = null;
  if (photo) {
    boxH = Math.min(boxW * (photo.height / photo.width), 300);
    const sc = Math.min(boxW / photo.width, boxH / photo.height);
    const dw = photo.width * sc, dh = photo.height * sc;
    const ox = (boxW - dw) / 2, oy = (boxH - dh) / 2;
    const y = result && result.ok && result.yönler[rot];
    // sunucunun koordinatları gönderdiğimiz (küçültülmüş) görüntünün boyutunda
    const k = result && result.görüntü ? photo.width / result.görüntü.genişlik : 1;
    img = (
      <>
        <Image source={{ uri: photo.uri }} style={{ position: 'absolute', left: ox, top: oy, width: dw, height: dh }} />
        {y && <GridOverlay corners={y.köşeler} scale={sc * k} ox={ox} oy={oy} w={boxW} h={boxH} />}
        {y && (
          // fotoğraftaki yön yanlış okunduysa: konumu 90° çevir (tahtayı çevirmekten farklı)
          <View style={s.yon}>
            <Text style={s.yonText}>Yön yanlışsa</Text>
            <IconButton icon="döndür" accent onPress={onRotate} style={{ width: 40, height: 40 }} size={20} label="Fotoğraftaki yönü düzelt" />
          </View>
        )}
      </>
    );
  }
  return (
    <View style={{ gap: 8 }}>
      <View style={[s.photo, { width: boxW, height: boxH }]}>
        {img || <Text style={s.empty}>Kamera ya da galeri ile bir tahta fotoğrafı seç</Text>}
        {busy && (
          <View style={[StyleSheet.absoluteFill, s.busy]}>
            <ActivityIndicator size="large" color="#fff" />
            <Text style={s.busyText}>Sunucu fotoğrafı inceliyor…</Text>
          </View>
        )}
      </View>
      {!!info && <Text style={s.info}>{info}</Text>}
      <View style={s.fenRow}>
        <Text style={s.fenLabel}>FEN</Text>
        <TextInput
          style={s.fen}
          value={edit ?? fen}
          onChangeText={setEdit}
          onFocus={() => setEdit(fen)}
          onBlur={() => setEdit(null)}
          onSubmitEditing={() => { if (edit != null) onFenSubmit(edit); setEdit(null); }}
          placeholder="FEN yapıştır ve Enter"
          placeholderTextColor={C.muted}
          autoCapitalize="none"
          autoCorrect={false}
          returnKeyType="done"
          selectTextOnFocus
        />
        <IconButton icon="kopyala" onPress={onCopy} disabled={!fen} style={{ width: 44, height: 40 }} size={20} label="FEN'i kopyala" />
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  photo: { backgroundColor: '#1f1d1b', borderRadius: 10, overflow: 'hidden', alignItems: 'center', justifyContent: 'center' },
  empty: { color: C.muted, fontSize: 14, textAlign: 'center', paddingHorizontal: 20 },
  busy: { backgroundColor: 'rgba(0,0,0,0.55)', alignItems: 'center', justifyContent: 'center', gap: 10 },
  busyText: { color: '#fff', fontSize: 14 },
  yon: { position: 'absolute', top: 8, right: 8, flexDirection: 'row', alignItems: 'center', gap: 6 },
  yonText: { color: '#fff', fontSize: 12, fontWeight: '700', backgroundColor: 'rgba(0,0,0,0.55)', paddingHorizontal: 6,
    paddingVertical: 3, borderRadius: 6, overflow: 'hidden' },
  info: { color: C.muted, fontSize: 13, textAlign: 'center' },
  fenRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  fenLabel: { color: C.ink, fontWeight: '700', fontSize: 13 },
  fen: { flex: 1, height: 40, backgroundColor: '#1f1d1b', color: C.ink, borderRadius: 8, paddingHorizontal: 10,
    fontFamily: Platform.select({ ios: 'Menlo', default: 'monospace' }), fontSize: 12, borderWidth: 1, borderColor: C.line },
});
