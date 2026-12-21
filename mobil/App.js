// Satranç tahtası tanıma — mobil uygulama (Android + iOS, Expo)
// Model ve Stockfish bilgisayarındaki sunucuda çalışır; uygulama fotoğrafı gönderir, sonucu gösterir.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Modal, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View, useWindowDimensions } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { SafeAreaProvider, useSafeAreaInsets } from 'react-native-safe-area-context';
import * as ImagePicker from 'expo-image-picker';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as Clipboard from 'expo-clipboard';

import Board from './src/Board';
import GamesList from './src/GamesList';
import PhotoPanel from './src/PhotoPanel';
import { Icon } from './src/Icons';
import { Check, EvalBar, IconButton, Segmented, TextButton, Toast, Toggle } from './src/Widgets';
import { C } from './src/theme';
import * as api from './src/api';
import {
  buildFen, castlePossible, fenParts, gameStatus, isEmptyFen, moveLabel, moveToUci, replay, statusMessages, uciToMove,
} from './src/logic';

const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const MAX_SIDE = 1600;          // fotoğraf gönderilmeden önce uzun kenarı bu boyuta indirilir
const PAGE = 30;                // maç listesinde bir seferde gösterilen

export default function App() {
  return (
    <SafeAreaProvider>
      <Main />
    </SafeAreaProvider>
  );
}

function Main() {
  const insets = useSafeAreaInsets();
  const { width: winW } = useWindowDimensions();
  const pad = 8;
  const boardSize = Math.floor(Math.min(winW, 560) - pad * 2);
  const scrollRef = useRef(null);

  // ---- sunucu
  const [server, setServer] = useState(null);           // null = yükleniyor
  const [serverOk, setServerOk] = useState(null);
  const [serverInfo, setServerInfo] = useState(null);
  const [dialog, setDialog] = useState(false);
  const [toast, setToast] = useState('');
  const toastTimer = useRef(null);
  const say = useCallback((t, ms = 2600) => {
    setToast(t);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(''), ms);
  }, []);

  useEffect(() => {
    api.loadServer().then((s) => {
      setServer(s);
      if (!s) setDialog(true);
    });
  }, []);

  const checkServer = useCallback(async (base) => {
    if (!base) return setServerOk(false);
    try {
      const h = await api.health(base);
      setServerInfo(h);
      setServerOk(true);
    } catch (e) {
      setServerOk(false);
    }
  }, []);
  useEffect(() => {
    if (server == null) return;
    checkServer(server);
    const t = setInterval(() => checkServer(server), 15000);
    return () => clearInterval(t);
  }, [server]);

  // ---- oyun durumu (kök konum + hamleler + gösterilen ply)
  const [rootFen, setRootFen] = useState(START_FEN);
  const [moves, setMoves] = useState([]);                // UCI
  const [ply, setPly] = useState(0);
  const [gameMeta, setGameMeta] = useState(null);
  const chess = useMemo(() => replay(rootFen, moves.map(uciToMove), ply), [rootFen, moves, ply]);
  const fen = chess ? chess.fen() : rootFen;
  const empty = isEmptyFen(rootFen);
  const msgs = useMemo(() => (empty ? [] : statusMessages(rootFen)), [rootFen]);
  const playable = !empty && msgs.length === 0;
  const over = playable && chess && chess.isGameOver();
  const { placement, turn, castling } = fenParts(fen);
  const possible = castlePossible(placement);

  const setRoot = (f, mv = [], p = 0, meta = null) => {
    setRootFen(f);
    setMoves(mv);
    setPly(p);
    setGameMeta(meta);
  };

  const play = (m) => {
    const next = [...moves.slice(0, ply), moveToUci(m)];
    setMoves(next);
    setPly(next.length);
  };
  const go = (where) => {
    const n = moves.length;
    setPly({ ilk: 0, önceki: Math.max(0, ply - 1), sonraki: Math.min(n, ply + 1), son: n }[where]);
  };

  // Hamle sırası / rok ayarı: gösterilen konum yeni kök olur, geçmiş sıfırlanır
  const changeSettings = (t, c) => setRoot(buildFen(placement, t, c));

  // ---- fotoğraf
  const [photo, setPhoto] = useState(null);
  const [result, setResult] = useState(null);
  const [rot, setRot] = useState(0);
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState('');
  const [tab, setTab] = useState('foto');

  const pick = async (camera) => {
    try {
      if (camera) {
        const perm = await ImagePicker.requestCameraPermissionsAsync();
        if (!perm.granted) return say('Kamera izni verilmedi (telefon ayarlarından açabilirsin).', 3500);
      }
      const opts = { mediaTypes: ['images'], quality: 1, allowsEditing: false };
      const res = camera ? await ImagePicker.launchCameraAsync(opts) : await ImagePicker.launchImageLibraryAsync(opts);
      if (res.canceled || !res.assets || !res.assets.length) return;
      const a = res.assets[0];
      // uzun kenar en fazla MAX_SIDE; JPEG + base64 (sunucuya JSON ile gider)
      const ctx = ImageManipulator.manipulate(a.uri);
      if (Math.max(a.width, a.height) > MAX_SIDE) ctx.resize(a.width >= a.height ? { width: MAX_SIDE } : { height: MAX_SIDE });
      const out = await (await ctx.renderAsync()).saveAsync({ format: SaveFormat.JPEG, compress: 0.85, base64: true });
      const img = { uri: out.uri, width: out.width, height: out.height, base64: out.base64 };
      setPhoto({ uri: img.uri, width: img.width, height: img.height });
      setResult(null);
      setInfo('');
      setTab('foto');
      await analyze(img);
    } catch (e) {
      say('Fotoğraf alınamadı: ' + e.message, 3500);
    }
  };

  const analyze = async (img) => {
    if (!server) return setDialog(true);
    setBusy(true);
    const t0 = Date.now();
    try {
      const data = await api.analyzePhoto(server, img.base64);
      setServerOk(true);
      setResult(data);
      setRot(0);
      const dt = ((Date.now() - t0) / 1000).toFixed(1);
      if (data.ok && data.yönler.length) {
        const y = data.yönler[0];
        const n = [...y.dizilim].filter((ch) => /[a-z]/i.test(ch)).length;
        const lines = [`${dt} sn  ·  ${n} taş bulundu`];
        if (y.düzeltmeler.length) lines.push('Kural düzeltmesi: ' + y.düzeltmeler.join('; '));
        setInfo(lines.join('\n'));
        setRoot(buildFen(y.dizilim, 'w'));
      } else {
        setInfo(`${dt} sn  ·  ${data.hata || 'Tahta bulunamadı.'}`);
      }
    } catch (e) {
      setServerOk(false);
      say(e.message, 4000);
    } finally {
      setBusy(false);
    }
  };

  const [flipped, setFlipped] = useState(false);     // tahtayı çevir (Lichess gibi): siyahlar aşağıda

  const rotate = () => {
    if (!(result && result.ok)) return say('Döndürmek için önce bir fotoğraf incelet.');
    const r = (rot + 1) % 4;
    setRot(r);
    setRoot(buildFen(result.yönler[r].dizilim, fenParts(rootFen).turn));
  };

  const loadFen = (txt) => {
    const f = txt.trim();
    const parts = f.split(/\s+/);
    const full = parts.length >= 2 ? [...parts, '-', '-', '0', '1'].slice(0, 6).join(' ') : buildFen(parts[0], 'w');
    if (!replay(full, [], 0) || !/^([prnbqkPRNBQK1-8]+\/){7}[prnbqkPRNBQK1-8]+$/.test(parts[0])) return say('Bu FEN okunamadı.');
    setRoot(full);
  };

  const copyFen = async () => {
    await Clipboard.setStringAsync(fen);
    say('FEN panoya kopyalandı ✓', 1600);
  };

  // ---- Stockfish (sunucuda)
  const [analysisOn, setAnalysisOn] = useState(true);
  const [ev, setEv] = useState(null);
  const [engineMsg, setEngineMsg] = useState('');
  useEffect(() => {
    if (!analysisOn || !playable || !server) {
      setEv(null);
      setEngineMsg('');
      return;
    }
    if (over) {
      const mate = chess.isCheckmate();
      const winW = mate && chess.turn() === 'b';
      setEv({ fen, oran: mate ? (winW ? 1 : 0) : 0.5, metin: mate ? (winW ? '1-0' : '0-1') : '½', en_iyi: null });
      setEngineMsg('');
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      for (const ms of [350, 2000]) {          // önce hızlı, sonra derin
        try {
          const r = await api.engine(server, fen, ms, ctrl.signal);
          if (ctrl.signal.aborted) return;
          setEv({ ...r, fen });
          const sc = r.metin.startsWith('M') && r.mat < 0 ? '-' + r.metin : r.metin;
          setEngineMsg(`${(r.motor || 'Stockfish').replace('Stockfish', 'SF')} · derinlik ${r.derinlik} · ${sc}   ${r.devam}`);
        } catch (e) {
          if (ctrl.signal.aborted) return;
          setEngineMsg(e.status === 404 ? 'Stockfish sunucuda yok → sunucu/stockfish klasörüne koy (BENIOKU)' : e.message);
          return;
        }
      }
    }, 120);
    return () => {
      ctrl.abort();
      clearTimeout(t);
    };
  }, [fen, analysisOn, playable, server]);
  const evNow = ev && ev.fen === fen ? ev : null;

  // ---- konumun geçtiği maçlar
  const [games, setGames] = useState({ loading: false, error: '', total: null, games: [] });
  const [shown, setShown] = useState(PAGE);
  useEffect(() => {
    setShown(PAGE);
    if (!server || isEmptyFen(fen)) {
      setGames({ loading: false, error: '', total: null, games: [] });
      return;
    }
    const ctrl = new AbortController();
    setGames((g) => ({ ...g, loading: true }));
    const t = setTimeout(async () => {
      try {
        const r = await api.findGames(server, fen, turn, ctrl.signal);
        if (!ctrl.signal.aborted) setGames({ loading: false, error: '', total: r.toplam, games: r.oyunlar });
      } catch (e) {
        if (ctrl.signal.aborted) return;
        const msg = e.status === 404 ? 'Maç veritabanı yok: sunucuda pgn_dizinle çalıştır (BENIOKU)' : e.message;
        setGames({ loading: false, error: msg, total: null, games: [] });
      }
    }, 250);
    return () => {
      ctrl.abort();
      clearTimeout(t);
    };
  }, [placement, turn, server, serverOk]);

  const openGame = async (row) => {
    try {
      const g = await api.getGame(server, row.id);
      const ok = [];
      const c = replay(g.başlangıç_fen, [], 0);
      for (const u of g.hamleler) {
        try {
          c.move(uciToMove(u));
          ok.push(u);
        } catch (e) {
          break;
        }
      }
      setRoot(g.başlangıç_fen, ok, Math.min(row.ply, ok.length), { ...g, id: row.id, hamleler: ok });
      scrollRef.current && scrollRef.current.scrollTo({ y: 0, animated: true });
    } catch (e) {
      say('Maç alınamadı: ' + e.message, 3500);
    }
  };

  // ---- tahtanın altındaki satırlar
  let posLine = '', posColor = C.red;
  if (msgs.length) posLine = '⚠ Konum kurallara uygun değil, oynanamaz: ' + msgs.join('; ');
  else if (playable) posLine = gameStatus(chess);
  const label = moveLabel(rootFen, moves.map(uciToMove), ply);
  const moveLine = ply > 0 ? `${label}  (${ply}/${moves.length})` : moves.length ? `Başlangıç (0/${moves.length})` : '';
  let gameLine = '';
  if (gameMeta) {
    const same = moves.slice(0, ply).join() === gameMeta.hamleler.slice(0, ply).join();
    gameLine = `${gameMeta.beyaz} – ${gameMeta.siyah} · ${gameMeta.etkinlik} · ${(gameMeta.tarih || '').replace(/\.\?\?/g, '')} · ` +
      `${(gameMeta.sonuç || '').replace(/1\/2/g, '½')}${same ? '' : '  · maçtan ayrıldın'}`;
  }
  const last = ply > 0 ? uciToMove(moves[ply - 1]) : null;
  const tabs = [['foto', 'Fotoğraf'], ['konum', 'Konum'], ['maclar', games.total ? `Maçlar (${games.total})` : 'Maçlar']];

  return (
    <View style={[s.root, { paddingTop: insets.top }]}>
      <StatusBar style="light" />
      {/* üst çubuk */}
      <View style={s.top}>
        <TextButton icon="kamera" text="Kamera" accent onPress={() => pick(true)} disabled={busy || Platform.OS === 'web'} />
        <TextButton icon="galeri" text="Galeri" onPress={() => pick(false)} disabled={busy} />
        <Pressable style={s.server} onPress={() => setDialog(true)} hitSlop={8}>
          <Text style={s.serverLbl}>Sunucu: </Text>
          <Text style={[s.serverLbl, { color: serverOk ? C.green : C.red, fontWeight: '700' }]}>
            {serverOk == null ? '…' : serverOk ? 'Bağlı' : 'Bağlı Değil'}
          </Text>
        </Pressable>
      </View>

      <ScrollView ref={scrollRef} contentContainerStyle={{ paddingHorizontal: pad, paddingBottom: insets.bottom + 30 }}
        keyboardShouldPersistTaps="handled">
        <View style={{ alignSelf: 'center', width: boardSize }}>
          {/* analiz çubuğu + aç/kapa */}
          <View style={s.evalRow}>
            <View style={{ flex: 1 }}>
              <EvalBar width={boardSize - 58} ev={evNow} enabled={analysisOn && playable} flipped={flipped} />
            </View>
            <Toggle value={analysisOn} onChange={setAnalysisOn} />
          </View>
          <Board size={boardSize} chess={chess} playable={playable} lastMove={last}
            best={analysisOn && evNow ? evNow.en_iyi : null} onMove={play} flipped={flipped} />
          {/* gezinme */}
          <View style={s.nav}>
            {['ilk', 'önceki', 'döndür', 'sonraki', 'son'].map((k) => (
              <IconButton key={k} icon={k} accent={k === 'döndür'} style={{ flex: 1 }} label={k === 'döndür' ? 'Tahtayı çevir' : k}
                onPress={k === 'döndür' ? () => setFlipped((f) => !f) : () => go(k)}
                disabled={k === 'döndür' ? false : (k === 'ilk' || k === 'önceki') ? ply === 0 : ply >= moves.length} />
            ))}
          </View>
          {!!posLine && <Text style={[s.line, { color: posColor, fontWeight: '700' }]}>{posLine}</Text>}
          {!!(moveLine || gameLine) && <Text style={s.line}>{[moveLine, gameLine].filter(Boolean).join('   ')}</Text>}
          {analysisOn && !!engineMsg && playable && <Text style={s.engine} numberOfLines={2}>{engineMsg}</Text>}
        </View>

        {/* alt panel */}
        <View style={[s.panel, { width: boardSize, alignSelf: 'center' }]}>
          <View style={s.tabs}>
            {tabs.map(([k, t]) => (
              <Pressable key={k} onPress={() => setTab(k)} style={[s.tab, tab === k && s.tabOn]}>
                <Text style={[s.tabText, tab === k && { color: '#fff' }]}>{t}</Text>
              </Pressable>
            ))}
          </View>
          {tab === 'foto' && (
            <View style={{ padding: 10 }}>
              <PhotoPanel width={boardSize - 20} photo={photo} result={result} rot={rot} busy={busy} info={info}
                fen={empty ? '' : fen} onFenSubmit={loadFen} onCopy={copyFen} onRotate={rotate} />
            </View>
          )}
          {tab === 'konum' && (
            <View style={{ padding: 12, gap: 14 }}>
              <Text style={s.h}>Hamle sırası</Text>
              <Segmented options={[['w', 'Hamle Beyazda'], ['b', 'Hamle Siyahta']]} value={turn}
                onChange={(t) => t !== turn && changeSettings(t, castling)} />
              <Text style={s.h}>Rok Atma</Text>
              {[['Beyaz', 'K', 'Q'], ['Siyah', 'k', 'q']].map(([name, k, qk]) => (
                <View key={name} style={s.castleRow}>
                  <Text style={s.castleName}>{name}</Text>
                  <Check label="O-O" value={castling[k]} disabled={!possible[k]}
                    onChange={(v) => changeSettings(turn, { ...castling, [k]: v })} />
                  <Check label="O-O-O" value={castling[qk]} disabled={!possible[qk]}
                    onChange={(v) => changeSettings(turn, { ...castling, [qk]: v })} />
                </View>
              ))}
              <Text style={s.note}>Tahtada oynanan hamleler bu ayarlara uyar. Şah ya da kale yerinde değilse o rok seçilemez.</Text>
              <TextButton text="Başlangıç konumu" onPress={() => setRoot(START_FEN)} style={{ alignSelf: 'flex-start' }} />
            </View>
          )}
          {tab === 'maclar' && (
            <GamesList state={games} activeId={gameMeta && gameMeta.id} onOpen={openGame} shown={shown}
              onMore={() => setShown((n) => n + PAGE)} />
          )}
        </View>
      </ScrollView>

      <ServerDialog visible={dialog} initial={server || ''} info={serverInfo} ok={serverOk}
        onClose={() => setDialog(false)}
        onSave={async (url) => {
          const u = api.normalizeServer(url);
          await api.saveServer(u);
          setServer(u);
          setDialog(false);
          try {
            await api.health(u);
            setServerOk(true);
            say('Sunucuya bağlanıldı ✓');
          } catch (e) {
            setServerOk(false);
            say(e.message, 4000);
          }
        }} />
      <Toast text={toast} />
    </View>
  );
}

function ServerDialog({ visible, initial, onClose, onSave, info, ok }) {
  const [text, setText] = useState(initial);
  useEffect(() => {
    if (visible) setText(initial.replace(/^http:\/\//, '').replace(/:8000$/, ''));
  }, [visible]);
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={s.modalBack}>
        <View style={s.modal}>
          <Text style={s.modalTitle}>Sunucu adresi</Text>
          <Text style={s.note}>
            Bilgisayarında sunucuyu başlat (sunucu_baslat.bat). Aynı bilgisayarda komut isteminde{' '}
            <Text style={{ fontWeight: '700', color: C.ink }}>ipconfig</Text> yaz, "IPv4 Address" satırındaki adresi buraya gir.
            Telefon ve bilgisayar aynı Wi-Fi ağında olmalı.
          </Text>
          <TextInput style={s.input} value={text} onChangeText={setText} placeholder="örn. 192.168.1.20"
            placeholderTextColor={C.muted} autoCapitalize="none" autoCorrect={false} keyboardType="url"
            onSubmitEditing={() => text.trim() && onSave(text)} />
          {ok && info && (
            <Text style={s.note}>Bağlı · model {info.model?.taş_modeli} · {info.maç_sayısı} maç · Stockfish {info.motor ? 'var' : 'yok'}</Text>
          )}
          <View style={{ flexDirection: 'row', gap: 10, justifyContent: 'flex-end' }}>
            {!!initial && <TextButton text="Vazgeç" onPress={onClose} />}
            <TextButton text="Kaydet" accent onPress={() => text.trim() && onSave(text)} disabled={!text.trim()} />
          </View>
        </View>
      </View>
    </Modal>
  );
}

const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: C.bg },
  top: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 10, paddingVertical: 8 },
  server: { marginLeft: 'auto', flexDirection: 'row', alignItems: 'center' },
  serverLbl: { color: '#fff', fontSize: 14 },
  evalRow: { flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 8 },
  nav: { flexDirection: 'row', gap: 6, marginTop: 8 },
  line: { color: C.ink, fontSize: 13.5, marginTop: 6 },
  engine: { color: C.muted, fontSize: 12, marginTop: 4, fontFamily: Platform.select({ ios: 'Menlo', default: 'monospace' }) },
  panel: { marginTop: 12, backgroundColor: C.panel, borderRadius: 12, overflow: 'hidden' },
  tabs: { flexDirection: 'row', backgroundColor: C.panel2, padding: 4, gap: 4 },
  tab: { flex: 1, paddingVertical: 9, alignItems: 'center', borderRadius: 8 },
  tabOn: { backgroundColor: C.btn },
  tabText: { color: C.muted, fontWeight: '700', fontSize: 14 },
  h: { color: C.ink, fontWeight: '700', fontSize: 15 },
  castleRow: { flexDirection: 'row', alignItems: 'center', gap: 18 },
  castleName: { color: C.ink, width: 52, fontSize: 15 },
  note: { color: C.muted, fontSize: 13, lineHeight: 18 },
  modalBack: { flex: 1, backgroundColor: 'rgba(0,0,0,0.6)', justifyContent: 'center', padding: 22 },
  modal: { backgroundColor: C.panel, borderRadius: 14, padding: 18, gap: 12 },
  modalTitle: { color: '#fff', fontSize: 18, fontWeight: '700' },
  input: { height: 46, backgroundColor: '#1f1d1b', borderRadius: 10, color: C.ink, paddingHorizontal: 12, fontSize: 16,
    borderWidth: 1, borderColor: C.line },
});
