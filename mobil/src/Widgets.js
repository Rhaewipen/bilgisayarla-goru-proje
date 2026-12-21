// Küçük arayüz parçaları: analiz çubuğu, aç/kapa düğmesi, butonlar, onay kutusu, bildirim
import { useEffect, useRef } from 'react';
import { Animated, Pressable, StyleSheet, Text, View } from 'react-native';
import { C } from './theme';
import { Icon } from './Icons';

// Yatay analiz çubuğu (Lichess mobil gibi): soldan beyaz dolar
export function EvalBar({ width, ev, enabled, flipped = false }) {
  const frac = ev && enabled ? Math.min(1, Math.max(0, ev.oran)) : 0.5;
  const anim = useRef(new Animated.Value(frac)).current;
  useEffect(() => {
    Animated.timing(anim, { toValue: frac, duration: 350, useNativeDriver: false }).start();
  }, [frac]);
  const w = anim.interpolate({ inputRange: [0, 1], outputRange: [0, width] });
  const white = frac >= 0.5;
  return (
    <View style={[s.bar, { width, opacity: enabled ? 1 : 0.35 }]}>
      {/* beyaz, beyazın tarafından dolar: normalde soldan, tahta çevrilince sağdan */}
      <Animated.View style={[{ position: 'absolute', top: 0, bottom: 0, width: w, backgroundColor: '#f4f4f4' },
        flipped ? { right: 0 } : { left: 0 }]} />
      <View style={s.mid} />
      {enabled && ev && (
        <Text style={[s.barText, white === !flipped ? { left: 6 } : { right: 6 }, { color: white ? '#333' : '#ddd' }]}>
          {ev.metin}
        </Text>
      )}
    </View>
  );
}

export function Toggle({ value, onChange, disabled }) {
  const anim = useRef(new Animated.Value(value ? 1 : 0)).current;
  useEffect(() => {
    Animated.timing(anim, { toValue: value ? 1 : 0, duration: 160, useNativeDriver: false }).start();
  }, [value]);
  const left = anim.interpolate({ inputRange: [0, 1], outputRange: [3, 21] });
  const bg = anim.interpolate({ inputRange: [0, 1], outputRange: ['#55524d', C.green] });
  return (
    <Pressable onPress={() => !disabled && onChange(!value)} hitSlop={10} accessibilityRole="switch"
      accessibilityState={{ checked: value }} accessibilityLabel="Stockfish analizi">
      <Animated.View style={[s.toggle, { backgroundColor: bg, opacity: disabled ? 0.4 : 1 }]}>
        <Animated.View style={[s.knob, { left }]} />
      </Animated.View>
    </Pressable>
  );
}

export function IconButton({ icon, onPress, disabled, accent, style, size = 22, label }) {
  return (
    <Pressable onPress={onPress} disabled={disabled} accessibilityLabel={label}
      style={({ pressed }) => [s.btn, accent && { backgroundColor: pressed ? C.greenDark : '#3f5a24' },
        !accent && pressed && { backgroundColor: C.btnPress }, disabled && { opacity: 0.4 }, style]}>
      <Icon name={icon} size={size} color={accent ? '#e9f5da' : C.ink} />
    </Pressable>
  );
}

export function TextButton({ icon, text, onPress, disabled, accent, style }) {
  return (
    <Pressable onPress={onPress} disabled={disabled}
      style={({ pressed }) => [s.tbtn, accent && { backgroundColor: pressed ? C.greenDark : C.green },
        !accent && pressed && { backgroundColor: C.btnPress }, disabled && { opacity: 0.45 }, style]}>
      {icon && <Icon name={icon} size={19} color="#fff" />}
      <Text style={s.tbtnText}>{text}</Text>
    </Pressable>
  );
}

export function Check({ value, onChange, label, disabled }) {
  return (
    <Pressable onPress={() => !disabled && onChange(!value)} style={[s.check, disabled && { opacity: 0.35 }]} hitSlop={6}
      accessibilityRole="checkbox" accessibilityState={{ checked: value, disabled }}>
      <View style={[s.box, value && { backgroundColor: C.green, borderColor: C.green }]}>
        {value && <Icon name="tamam" size={16} color="#fff" />}
      </View>
      <Text style={s.checkText}>{label}</Text>
    </Pressable>
  );
}

export function Segmented({ options, value, onChange }) {
  return (
    <View style={s.seg}>
      {options.map(([k, label]) => (
        <Pressable key={k} onPress={() => onChange(k)} style={[s.segItem, value === k && s.segOn]}>
          <Text style={[s.segText, value === k && { color: '#fff' }]}>{label}</Text>
        </Pressable>
      ))}
    </View>
  );
}

export function Toast({ text }) {
  if (!text) return null;
  return (
    <View pointerEvents="none" style={s.toastWrap}>
      <View style={s.toast}>
        <Text style={s.toastText}>{text}</Text>
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  bar: { height: 16, backgroundColor: '#403d39', borderRadius: 4, overflow: 'hidden', justifyContent: 'center' },
  mid: { position: 'absolute', left: '50%', top: 0, bottom: 0, width: 1, backgroundColor: 'rgba(128,128,128,0.6)' },
  barText: { position: 'absolute', fontSize: 10.5, fontWeight: '700' },
  toggle: { width: 46, height: 28, borderRadius: 14, justifyContent: 'center' },
  knob: { position: 'absolute', width: 22, height: 22, borderRadius: 11, backgroundColor: '#fff' },
  btn: { height: 44, borderRadius: 10, backgroundColor: C.btn, alignItems: 'center', justifyContent: 'center' },
  tbtn: { flexDirection: 'row', alignItems: 'center', gap: 7, height: 38, paddingHorizontal: 13, borderRadius: 10, backgroundColor: C.btn },
  tbtnText: { color: '#fff', fontWeight: '700', fontSize: 14 },
  check: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 4 },
  box: { width: 24, height: 24, borderRadius: 6, borderWidth: 2, borderColor: '#6d6a64', alignItems: 'center', justifyContent: 'center' },
  checkText: { color: C.ink, fontSize: 15 },
  seg: { flexDirection: 'row', backgroundColor: C.panel2, borderRadius: 10, padding: 3 },
  segItem: { flex: 1, paddingVertical: 8, alignItems: 'center', borderRadius: 8 },
  segOn: { backgroundColor: C.btn },
  segText: { color: C.muted, fontWeight: '700', fontSize: 14 },
  toastWrap: { position: 'absolute', left: 0, right: 0, bottom: 28, alignItems: 'center' },
  toast: { backgroundColor: 'rgba(20,20,20,0.92)', paddingHorizontal: 16, paddingVertical: 10, borderRadius: 12, maxWidth: '90%' },
  toastText: { color: '#fff', fontSize: 14, textAlign: 'center' },
});
