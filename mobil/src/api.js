// Sunucu ile konuşma (bilgisayarındaki FastAPI sunucusu).
import AsyncStorage from '@react-native-async-storage/async-storage';

const KEY = 'sunucu_adresi';

export async function loadServer() {
  try {
    return (await AsyncStorage.getItem(KEY)) || '';
  } catch (e) {
    return '';
  }
}

export async function saveServer(url) {
  try {
    await AsyncStorage.setItem(KEY, url);
  } catch (e) {}
}

// "192.168.1.20" -> "http://192.168.1.20:8000"
export function normalizeServer(text) {
  let s = (text || '').trim().replace(/\/+$/, '');
  if (!s) return '';
  if (!/^https?:\/\//i.test(s)) s = 'http://' + s;
  if (!/:\d+$/.test(s.replace(/^https?:\/\//i, '')) && s.startsWith('http://')) s += ':8000';
  return s;
}

async function request(base, path, { method = 'GET', body, headers, timeout = 15000, signal } = {}) {
  if (!base) throw new Error('Sunucu adresi girilmedi.');
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  if (signal) signal.addEventListener('abort', () => ctrl.abort());
  try {
    const r = await fetch(base + path, { method, body, headers, signal: ctrl.signal });
    let data = null;
    try {
      data = await r.json();
    } catch (e) {}
    if (!r.ok) {
      const msg = data && data.detail ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : `HTTP ${r.status}`;
      const err = new Error(msg);
      err.status = r.status;
      throw err;
    }
    return data;
  } catch (e) {
    if (e.name === 'AbortError') {
      if (signal && signal.aborted) throw e;
      throw new Error('Sunucu yanıt vermedi (zaman aşımı).');
    }
    if (e.status) throw e;
    const why = e && e.message ? ` (${e.message})` : '';
    throw new Error('Sunucuya bağlanılamadı. Bilgisayardaki sunucu açık mı, telefon aynı Wi-Fi ağında mı?' + why);
  } finally {
    clearTimeout(timer);
  }
}

export const health = (base) => request(base, '/saglik', { timeout: 5000 });

// Fotoğraf JSON içinde base64 olarak gider (/analiz64). Dosya yükleme (multipart) bazı Android
// sürümlerinde sorun çıkardığı için kısa JSON isteklerinin çalıştığı yolu kullanıyoruz.
export function analyzePhoto(base, base64) {
  return request(base, '/analiz64', {
    method: 'POST',
    body: JSON.stringify({ foto: base64 }),
    headers: { 'Content-Type': 'application/json' },
    timeout: 90000,
  });
}

export const findGames = (base, fen, turn, signal) =>
  request(base, `/oyunlar?fen=${encodeURIComponent(fen.split(' ')[0])}&sira=${turn}&limit=200`, { signal });

export const getGame = (base, id) => request(base, `/oyun/${id}`);

export const engine = (base, fen, ms, signal) =>
  request(base, '/motor', {
    method: 'POST',
    body: JSON.stringify({ fen, ms }),
    headers: { 'Content-Type': 'application/json' },
    timeout: ms + 15000,
    signal,
  });
