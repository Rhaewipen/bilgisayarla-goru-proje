// Vektör ikonlar (react-native-svg) — masaüstündeki ikonlarla aynı biçim
import Svg, { Path, Rect, Circle, Polygon, Line } from 'react-native-svg';

export function Icon({ name, size = 22, color = '#e8e6e3' }) {
  const s = { width: size, height: size, viewBox: '0 0 24 24' };
  const stroke = { stroke: color, strokeWidth: 2.2, strokeLinecap: 'round', strokeLinejoin: 'round', fill: 'none' };
  switch (name) {
    case 'ilk':
      return (
        <Svg {...s}>
          <Line x1="5" y1="5" x2="5" y2="19" {...stroke} />
          <Polygon points="19,5 11,12 19,19" fill={color} />
          <Polygon points="12,5 5.8,12 12,19" fill={color} />
        </Svg>
      );
    case 'önceki':
      return (
        <Svg {...s}>
          <Polygon points="16,5 7,12 16,19" fill={color} />
        </Svg>
      );
    case 'sonraki':
      return (
        <Svg {...s}>
          <Polygon points="8,5 17,12 8,19" fill={color} />
        </Svg>
      );
    case 'son':
      return (
        <Svg {...s}>
          <Line x1="19" y1="5" x2="19" y2="19" {...stroke} />
          <Polygon points="5,5 13,12 5,19" fill={color} />
          <Polygon points="12,5 18.2,12 12,19" fill={color} />
        </Svg>
      );
    case 'döndür':
      return (
        <Svg {...s}>
          <Path d="M18.4 8.2A7.2 7.2 0 1 0 19.2 13" {...stroke} />
          <Polygon points="19.8,3.6 20.2,9.6 14.4,8.6" fill={color} />
        </Svg>
      );
    case 'kopyala':
      return (
        <Svg {...s}>
          <Rect x="8.5" y="8.5" width="11" height="11" rx="2" {...stroke} />
          <Path d="M15.5 5.5V5a1.5 1.5 0 0 0-1.5-1.5H6A1.5 1.5 0 0 0 4.5 5v8A1.5 1.5 0 0 0 6 14.5h.5" {...stroke} />
        </Svg>
      );
    case 'kamera':
      return (
        <Svg {...s}>
          <Path d="M3.5 8.5a2 2 0 0 1 2-2h2.2l1.6-2.2h5.4l1.6 2.2h2.2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" {...stroke} />
          <Circle cx="12" cy="13" r="3.6" {...stroke} />
        </Svg>
      );
    case 'galeri':
      return (
        <Svg {...s}>
          <Rect x="3.5" y="4.5" width="17" height="15" rx="2.2" {...stroke} />
          <Path d="M5.5 17.5l4.5-5 3.2 3.4 2.3-2.3 3 3.9" {...stroke} />
          <Circle cx="15.5" cy="9" r="1.6" fill={color} />
        </Svg>
      );
    case 'tamam':
      return (
        <Svg {...s}>
          <Path d="M5 12.5l4.5 4.5L19 7.5" {...stroke} strokeWidth={3} />
        </Svg>
      );
    case 'ayar':
      return (
        <Svg {...s}>
          <Circle cx="12" cy="12" r="3.2" {...stroke} />
          <Path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7" {...stroke} />
        </Svg>
      );
    default:
      return null;
  }
}
