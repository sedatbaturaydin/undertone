/**
 * Kendi ikon setimiz (yön: `DESIGN.md` §6).
 *
 * **Neden hazır kütüphane yok:** tek bir ikon kütüphanesinin tanınmış görünümü
 * (ince çizgi, yuvarlak köşe) her arayüzü birbirine benzetiyor ve ikonlar ürün
 * hakkında hiçbir şey söylemiyor.
 *
 * **Neden metin glifi de yok:** ekranlar `⚙ ▤ ◷ ⋯ ♥ ✕ ↓` glifleriyle
 * çiziliyordu. Glif, yazı tipinin sağladığı şey: platforma göre farklı çiziliyor,
 * satır içinde farklı hizalanıyor, boyutu yazı ölçeğine bağlı ve renkli emoji
 * varyantına düşme riski taşıyor. Bir ikon, çizgi kalınlığını ve optik boyutunu
 * bizim seçtiğimiz bir çizim olmalı.
 *
 * Dil: 24 birim kare, 1,7 çizgi, hafif yuvarlatılmış DİKDÖRTGEN geometri, yani
 * maskotun (discman) gövdesiyle aynı dil.
 *
 * İki ikon üründen türüyor, genel bir glif değil:
 * - `archive`: kılıf + içinde disk + arkada bir kılıf daha. Arşiv gerçekten üst
 *   üste duran listeler.
 * - `report`: bir dilimi dolu disk. Hem ayın bir "payı" hem de uygulamanın nesnesi.
 */

import { Circle, Path, Rect, Svg } from 'react-native-svg';

export type IconName =
  | 'back'
  | 'settings'
  | 'archive'
  | 'report'
  | 'more'
  | 'check'
  | 'heart'
  | 'cross'
  | 'arrowDown'
  | 'chevronDown'
  | 'chevronUp';

interface IconProps {
  name: IconName;
  /** Optik boyut. Başlık satırında 20, satır içi işaretlerde 15. */
  size?: number;
  color: string;
  /** `heart` için: verilmiş bir beğeni dolu, verilmemiş olan boş çiziliyor. */
  filled?: boolean;
}

const STROKE = 1.7;

export function Icon({ name, size = 20, color, filled = false }: IconProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      {shape(name, color, filled)}
    </Svg>
  );
}

function shape(name: IconName, color: string, filled: boolean) {
  const line = {
    stroke: color,
    strokeWidth: STROKE,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
  };

  switch (name) {
    case 'back':
      return (
        <>
          <Path d="M19 12 H5.6" {...line} />
          <Path d="M11.6 5.8 L5.4 12 L11.6 18.2" {...line} />
        </>
      );

    // Sürgü: ayarlar ekranı bir tercih listesi, dişli çarktan çok "ayarlanan
    // değerler" bunu anlatıyor. Ayrıca dişli tek yuvarlak nesne olurdu.
    case 'settings':
      return (
        <>
          <Path d="M4 9 H20" {...line} />
          <Path d="M4 15 H20" {...line} />
          <Circle cx={15.5} cy={9} r={2.4} fill={color} />
          <Circle cx={8.5} cy={15} r={2.4} fill={color} />
        </>
      );

    case 'archive':
      return (
        <>
          {/* Arkadaki kılıfın yalnızca üst kenarı görünüyor: öndeki kutuyu sayfa
              rengiyle kesmek gerekmesin. Zemin bileşene göre değişiyor
              (`bg` mi `surface` mi), o rengi burada varsaymak yanlış olurdu. */}
          <Path d="M7.5 5.5 H16.5" {...line} />
          <Rect x={4.5} y={8.5} width={15} height={11} rx={2.6} {...line} />
          <Circle cx={12} cy={14} r={2.3} {...line} />
        </>
      );

    case 'report':
      return (
        <>
          <Circle cx={12} cy={12} r={7.6} {...line} />
          <Path d="M12 12 L12 4.4 A7.6 7.6 0 0 1 19.6 12 Z" fill={color} />
          <Circle cx={12} cy={12} r={1.3} fill={color} />
        </>
      );

    case 'more':
      return (
        <>
          <Circle cx={5.7} cy={12} r={1.6} fill={color} />
          <Circle cx={12} cy={12} r={1.6} fill={color} />
          <Circle cx={18.3} cy={12} r={1.6} fill={color} />
        </>
      );

    case 'check':
      return <Path d="M5 12.6 L9.8 17.4 L19 7" {...line} />;

    case 'heart':
      return (
        <Path
          d="M12 19.2 L5.6 12.6 C4.1 11.1 4.3 8.3 6.6 7.2 C8.6 6.3 11 7.4 12 9.3 C13 7.4 15.4 6.3 17.4 7.2 C19.7 8.3 19.9 11.1 18.4 12.6 Z"
          {...line}
          fill={filled ? color : 'none'}
        />
      );

    case 'cross':
      return (
        <>
          <Path d="M6.6 6.6 L17.4 17.4" {...line} />
          <Path d="M17.4 6.6 L6.6 17.4" {...line} />
        </>
      );

    case 'arrowDown':
      return (
        <>
          <Path d="M12 5 V18.4" {...line} />
          <Path d="M6 12.6 L12 18.6 L18 12.6" {...line} />
        </>
      );

    case 'chevronDown':
      return <Path d="M6 9.5 L12 15.5 L18 9.5" {...line} />;

    case 'chevronUp':
      return <Path d="M6 14.5 L12 8.5 L18 14.5" {...line} />;
  }
}
