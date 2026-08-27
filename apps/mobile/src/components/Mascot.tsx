/**
 * Maskot: yüzü LCD ekranında olan bir Discman.
 *
 * Referans Sony D-13x serisi (yuvarlatılmış kare gövde, dairesel kapak, sağ altta
 * LCD, kulaklık jakı solda); ifade BMO'dan geliyor — yüz cihazın ÇİZİLMİŞ bir
 * suratı değil, EKRANI. Bu yüzden üretim ekranında gözünü kırpması doğal duruyor:
 * ekran zaten değişen bir yüzey.
 *
 * **İki varyant, aynı maskot — optik boyut ayarı.** `detailed` kablo, kulaklıklar
 * ve üst düğmeleri taşıyor; 100px ve üstünde okunuyor. Başlıkta 22-28px'e inince
 * o detaylar lapaya dönüyordu, bu yüzden `compact` sürümde kablo ve düğmeler yok,
 * LCD gövdeye göre büyük, çizgiler kalın — 22px'te bile iki göz ve gülümseme
 * ayırt ediliyor.
 *
 * Renkler paletten (`deviceBody`, `screenInk`, …), yani maskot temayla birlikte
 * değişiyor ve bu dosya hiç hex görmüyor.
 */

import { Circle, Path, Rect, Svg } from 'react-native-svg';

import { useTheme } from '@/theme/ThemeProvider';

type MascotVariant = 'compact' | 'detailed';
export type MascotMood = 'idle' | 'blink' | 'listening';

interface MascotProps {
  size: number;
  variant?: MascotVariant;
  /**
   * `blink` gözleri çizgiye indiriyor, `listening` ağzı küçük bir "o" yapıyor.
   * Yüz LCD'de olduğu için ifade değişimi cihaz için de doğal.
   */
  mood?: MascotMood;
}

export function Mascot({ size, variant = 'compact', mood = 'idle' }: MascotProps) {
  const { palette } = useTheme();
  return variant === 'compact' ? (
    <CompactMascot size={size} mood={mood} palette={palette} />
  ) : (
    <DetailedMascot size={size} mood={mood} palette={palette} />
  );
}

type Palette = ReturnType<typeof useTheme>['palette'];

interface PartProps {
  size: number;
  mood: MascotMood;
  palette: Palette;
}

/** Göz ve ağız; iki varyant aynı yüzü farklı ölçekte çiziyor. */
function Face({
  cx,
  cy,
  scale,
  mood,
  color,
}: {
  cx: number;
  cy: number;
  scale: number;
  mood: MascotMood;
  color: string;
}) {
  const eyeDx = 8.5 * scale;
  const eyeR = 3.3 * scale;
  const mouthY = cy + 7 * scale;
  const mouthDx = 8.5 * scale;

  return (
    <>
      {mood === 'blink' ? (
        <>
          <Path
            d={`M${cx - eyeDx - eyeR} ${cy} H${cx - eyeDx + eyeR}`}
            stroke={color}
            strokeWidth={2 * scale}
            strokeLinecap="round"
          />
          <Path
            d={`M${cx + eyeDx - eyeR} ${cy} H${cx + eyeDx + eyeR}`}
            stroke={color}
            strokeWidth={2 * scale}
            strokeLinecap="round"
          />
        </>
      ) : (
        <>
          <Circle cx={cx - eyeDx} cy={cy} r={eyeR} fill={color} />
          <Circle cx={cx + eyeDx} cy={cy} r={eyeR} fill={color} />
        </>
      )}
      {mood === 'listening' ? (
        <Circle
          cx={cx}
          cy={mouthY}
          r={2.6 * scale}
          fill="none"
          stroke={color}
          strokeWidth={2 * scale}
        />
      ) : (
        <Path
          d={`M${cx - mouthDx} ${mouthY} Q ${cx} ${mouthY + 5.5 * scale}, ${cx + mouthDx} ${mouthY}`}
          fill="none"
          stroke={color}
          strokeWidth={2.5 * scale}
          strokeLinecap="round"
        />
      )}
    </>
  );
}

function CompactMascot({ size, mood, palette }: PartProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 100 92">
      <Rect
        x={6}
        y={6}
        width={88}
        height={80}
        rx={22}
        fill={palette.deviceBody}
        stroke={palette.text}
        strokeWidth={4}
      />
      <Circle cx={50} cy={34} r={22} fill="none" stroke={palette.deviceEdge} strokeWidth={3} />
      <Circle cx={50} cy={34} r={3.5} fill={palette.deviceEdge} />
      <Rect x={24} y={52} width={52} height={26} rx={5} fill={palette.screenBg} />
      <Face cx={50} cy={63} scale={1.4} mood={mood} color={palette.screenInk} />
    </Svg>
  );
}

function DetailedMascot({ size, mood, palette }: PartProps) {
  return (
    <Svg width={size} height={size} viewBox="0 0 152 152">
      {/* Kablolar iki kez kıvrılıyor: tek yaylı bir çizgi kuyruk gibi duruyordu. */}
      <Path
        d="M56 62 C 30 70, 40 96, 22 108 C 10 116, 12 126, 18 134"
        fill="none"
        stroke={palette.cable}
        strokeWidth={3}
        strokeLinecap="round"
      />
      <Path
        d="M56 66 C 36 84, 58 100, 50 118 C 45 130, 52 138, 60 142"
        fill="none"
        stroke={palette.cable}
        strokeWidth={3}
        strokeLinecap="round"
      />
      <Circle
        cx={17}
        cy={139}
        r={8.5}
        fill={palette.deviceBody}
        stroke={palette.text}
        strokeWidth={2.4}
      />
      <Circle cx={17} cy={139} r={3.2} fill={palette.cable} />
      <Circle
        cx={63}
        cy={145}
        r={8.5}
        fill={palette.deviceBody}
        stroke={palette.text}
        strokeWidth={2.4}
      />
      <Circle cx={63} cy={145} r={3.2} fill={palette.cable} />

      <Rect
        x={58}
        y={8}
        width={88}
        height={80}
        rx={23}
        fill={palette.deviceBody}
        stroke={palette.text}
        strokeWidth={2.6}
      />
      {/* Kulaklık jakı: kablonun gövdeden çıktığı yer belli olsun. */}
      <Rect x={55} y={56} width={7} height={10} rx={2} fill={palette.deviceEdge} />
      <Circle cx={102} cy={41} r={27} fill="none" stroke={palette.deviceEdge} strokeWidth={1.8} />
      <Circle cx={102} cy={41} r={3.4} fill={palette.deviceEdge} />
      <Rect x={81} y={57} width={42} height={23} rx={5} fill={palette.screenBg} />
      <Face cx={102} cy={66.5} scale={1} mood={mood} color={palette.screenInk} />
      <Rect x={68} y={18} width={12} height={5} rx={2.5} fill={palette.deviceEdge} />
      <Rect x={68} y={26} width={12} height={5} rx={2.5} fill={palette.deviceEdge} />
      <Circle cx={134} cy={69} r={4.8} fill={palette.deviceEdge} />
      <Circle cx={70} cy={69} r={4.8} fill={palette.deviceEdge} />
    </Svg>
  );
}
