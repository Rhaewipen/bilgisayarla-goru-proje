// Konumun geçtiği maçlar (sunucudaki pgnmentor dizininden; en yüksek Elo'lu oyuncunun maçı önce)
import { memo } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { C } from './theme';

// "Caruana, Fabiano" -> "Caruana, F." (telefonda sığsın)
const short = (n) => {
  const m = /^([^,]+),\s*(\S)/.exec(n || '');
  return m ? `${m[1]}, ${m[2]}.` : n || '?';
};

const Row = memo(function Row({ g, active, onPress }) {
  const res = (g.sonuç || '*').replace(/1\/2/g, '½');
  const date = (g.tarih || '').replace(/\.\?\?/g, '');
  const moveNo = g.sıra === 'w' ? `${g.hamle_no}. hamle` : `${g.hamle_no}... hamle`;
  return (
    <Pressable onPress={() => onPress(g)} style={({ pressed }) => [s.row, active && s.rowActive, pressed && { backgroundColor: '#3d3b37' }]}>
      <View style={s.names}>
        {[['w', g.beyaz, g.beyaz_elo], ['b', g.siyah, g.siyah_elo]].map(([c, name, elo]) => (
          <View key={c} style={s.line}>
            <View style={[s.sq, { backgroundColor: c === 'w' ? '#f4f4f4' : '#111' }]} />
            <Text style={s.name} numberOfLines={1}>{short(name)}</Text>
            {!!elo && <Text style={s.elo}>{elo}</Text>}
          </View>
        ))}
      </View>
      <View style={s.mid}>
        <Text style={s.res}>{res}</Text>
        <Text style={s.small}>{date}</Text>
      </View>
      <View style={s.evt}>
        <Text style={s.event} numberOfLines={1}>{g.etkinlik || ''}</Text>
        <Text style={s.small}>{moveNo}</Text>
      </View>
    </Pressable>
  );
});

export default function GamesList({ state, activeId, onOpen, shown, onMore }) {
  const { loading, error, total, games } = state;
  let header;
  if (error) header = error;
  else if (total == null) header = 'Tahtada konum yok';
  else if (total === 0) header = 'Bu konum veritabanındaki maçlarda geçmedi';
  else header = `Bu konum ${total} maçta geçti` + (total > games.length ? `  (ilk ${games.length})` : '');
  const list = games.slice(0, shown);
  return (
    <View>
      <View style={s.head}>
        <Text style={[s.headText, !!error && { color: C.red, fontWeight: '400', fontSize: 13 }]}>{header}</Text>
        {loading && <ActivityIndicator size="small" color={C.muted} />}
      </View>
      {list.map((g, i) => (
        <View key={g.id + ':' + g.ply}>
          {i > 0 && <View style={s.sep} />}
          <Row g={g} active={g.id === activeId} onPress={onOpen} />
        </View>
      ))}
      {games.length > shown && (
        <Pressable onPress={onMore} style={({ pressed }) => [s.more, pressed && { backgroundColor: C.btnPress }]}>
          <Text style={s.moreText}>Daha fazla göster ({games.length - shown})</Text>
        </Pressable>
      )}
    </View>
  );
}

const s = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 12, paddingVertical: 9 },
  headText: { color: C.ink, fontWeight: '700', fontSize: 15, flex: 1 },
  row: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 10, paddingVertical: 7, gap: 8 },
  rowActive: { backgroundColor: '#3a4a2a' },
  sep: { height: 1, backgroundColor: C.line, marginHorizontal: 10, opacity: 0.6 },
  names: { flex: 1.35, gap: 3 },
  line: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  sq: { width: 10, height: 10, borderWidth: 1, borderColor: '#8a8680' },
  name: { color: C.ink, fontWeight: '700', fontSize: 13.5, flexShrink: 1 },
  elo: { color: C.muted, fontSize: 12, marginLeft: 'auto', paddingLeft: 4 },
  mid: { width: 74, gap: 3 },
  res: { color: C.ink, fontWeight: '700', fontSize: 13.5 },
  small: { color: C.muted, fontSize: 12 },
  evt: { flex: 1, gap: 3 },
  event: { color: C.muted, fontSize: 12.5 },
  more: { margin: 10, height: 40, borderRadius: 10, backgroundColor: C.btn, alignItems: 'center', justifyContent: 'center' },
  moreText: { color: C.ink, fontWeight: '700' },
});
