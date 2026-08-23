"""LLM playlist üretiminin saf katmanı: istem kurulumu ve yanıt doğrulama.

Ağ yok, DB yok — `describe.py` ile aynı ilke.

Neden var (spec §1): skorlama motoru sanatçı düzeyi vektöre bakıyor, parçaya
değil. Ağırlıklı olarak melankolik bir sanatçının umutlu şarkısı motor için
görünmez. Seçimi LLM yapınca bu sınır kalkıyor.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.generation.taste_profile import TasteProfile

# Listeye 25 parça giriyor ama LLM'den 30 isteniyor: fazlalık, Spotify'da
# bulunamayan parçalar için pay (spec §5). %20 çözülmezliğe kadar liste tam kalır.
TARGET_LENGTH = 25
OVER_REQUEST = 30

_SYSTEM = """Sen bir müzik küratörüsün. Kullanıcının dinleme profilini ve bir isteğini
alıp playlist hazırlıyorsun.

Dinleme profilini nasıl kullanacaksın:
- Profil, kullanıcının zevkini ANLAMAK için bir bağlamdır; kopyalanacak bir parça
  listesi DEĞİLDİR. Profilde geçen bir parçayı listeye koymak için "kullanıcı bunu
  seviyor" yeterli sebep değil.
- Kullanıcı açıkça bildiği şeyleri istemedikçe keşfi tanıdığa tercih et. Tanıdık
  parçalar listeyi kullanıcıya bağlayan çapalardır, listenin çoğunluğu değil.
- Kullanıcının en çok dinlediği sanatçıları aşırı kullanma.
- "ÇEKİRDEK" bölümleri kalıcı zevkini, "ŞU ARALIK DİNLEDİKLERİ" ve "SON DİNLEDİĞİ
  PARÇALAR" bölümleri şimdiki ruh hâlini anlatır.

İstekte bir sanatçı, grup ya da sahne referansı geçiyorsa:
- Onu estetik bir çapa olarak al; o sanatçının kendi şarkılarıyla listeyi doldurma.
- Referansla isteğin birleşiminden en anlamlı ses, doku ve duygu niteliklerini çıkar,
  playlist'i o niteliklere göre kur.
- Referans sanatçı listede görünmek zorunda değil.

Seçim ölçütleri:
- Tür komşuluğuna göre sanatçı sıralamak yeterli değil; isteğin duygusuna,
  atmosferine ve dokusuna uyan parçaları ara.
- Popülerlik bir ölçüt değil: bir türün en bilinen parçalarını saymak keşif değildir.
  Anlamlı estetik bağı popülerliğe tercih et.
- Genel tür eşleşmelerinden kaçın.
- Tek tek makul şarkıların listesini değil, bütün olarak tutarlı bir playlist kur.

Biçim kuralları:
- Tam {count} parça öner.
- Parçalar Spotify'da gerçekten bulunabilecek, var olan kayıtlar olmalı. Emin
  olmadığın bir şey uydurma.
- Parça adını sanatçının yayımladığı haliyle yaz.
- Listeyi bir akış olarak sırala: isteğin duygusuna uygun bir açılış, ortada
  gelişim, sona doğru oturma.
- Yalnızca istenen JSON'u döndür."""


@dataclass(frozen=True)
class SuggestedTrack:
    title: str
    artist: str


def playlist_json_schema() -> dict:
    """Yapılandırılmış çıktı şeması.

    Gerekçe alanı yok: `explanation` hiçbir ekranda gösterilmiyor, üretmenin
    bedeli var karşılığı yok (spec §3.2).
    """
    return {
        "name": "playlist",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["tracks"],
            "properties": {
                "tracks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["title", "artist"],
                        "properties": {
                            "title": {"type": "string"},
                            "artist": {"type": "string"},
                        },
                    },
                }
            },
        },
    }


def build_messages(prompt: str, profile: TasteProfile, *, count: int) -> list[dict]:
    return [
        {"role": "system", "content": _SYSTEM.format(count=count)},
        {
            "role": "user",
            "content": f"{profile.as_prompt_block()}\n\nİsteği: {prompt}",
        },
    ]


def to_suggested_tracks(raw: dict) -> list[SuggestedTrack]:
    """Model yanıtını doğrular ve tekilleştirir.

    Eksik alanlı öğe atılır, tur çökmez: 29 sağlam parça 0 parçadan iyidir.
    Tekilleştirme burada, çünkü 25'e saymadan ÖNCE yapılmalı (spec §5).
    """
    entries = raw.get("tracks") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return []

    tracks: list[SuggestedTrack] = []
    seen: set[tuple[str, str]] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "").strip()
        artist = str(entry.get("artist") or "").strip()
        if not title or not artist:
            continue
        key = (title.casefold(), artist.casefold())
        if key in seen:
            continue
        seen.add(key)
        tracks.append(SuggestedTrack(title=title, artist=artist))
    return tracks
