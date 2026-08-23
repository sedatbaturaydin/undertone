"""Sürüm tekilleştirmesi: aynı şarkının nötr sürümlerini tek adaya indirger.

`candidates.py`'de doğdu (eski skorlama motorunun aday toplayıcısı) ve V2'nin
katalog havuzu da aynı kurala ihtiyaç duyduğu için buraya taşındı. Katalog
katmanında duruyor çünkü kural sağlayıcı verisinin şekliyle ilgili, öneri
politikasıyla değil — ve LLM yolu bayrakla kapatılabilen skorlama motorundan
import etmemeli (V1 spec §2).

`provider_track_id` tekilleştirmesi tek başına yetmiyor: remaster ile orijinal, ya
da derleme albümündeki tekrar, farklı kimlik taşıdığından oradan kaçıyor.
"""

from __future__ import annotations

from app.services.catalog.matching import extract_version_signals, name_key
from app.services.music.models import ProviderTrack


def version_rank(album_type: str | None) -> int:
    """Sürüm rütbesi: aynı şarkının hangi sürümü hem albüm kesmesinde hem dedup'ta
    kazanır.

    Tek fonksiyon iki yerden kullanılıyor (`_ordered_albums` ve `dedup_by_version`) ki
    ikisi ayrışmasın: albüm kesmesi zaten en iyi sürümü tutmazsa, dedup'ın hangi sürümü
    seçtiğinin önemi kalmaz — spec §5.4'ün "albüm kazanır" kuralı iki noktada da geçerli.
    Küçük değer kazanır; compilation ve single genelde aynı kaydın tekrarı.
    """
    return {"album": 0, "single": 1, "compilation": 2}.get(album_type or "", 3)


def dedup_key(track: ProviderTrack) -> tuple[str, frozenset[str]]:
    """İkinci kademe dedup anahtarı: ad + **semantik** sürüm sinyalleri.

    `name_key` tek başına yetmiyor: `strip_version_suffix` semantik ekleri de attığı için
    "Creep", "Creep - Acoustic" ve "Creep (Live)" aynı anahtara çöküyordu ve kazanan
    yalnızca `album_type` rütbesiyle, prompt'tan bağımsız seçiliyordu. Spec §5.4 dedup'ı
    "remaster ile orijinal" için istiyor, yani **nötr** ekler için.

    `extract_version_signals` tam bu ayrımı yapıyor: remaster/deluxe/radio edit/mono boş
    küme döndürüyor (→ aynı aday), acoustic/live/remix/instrumental/demo dolu (→ ayrı aday).
    """
    artist_name = track.artist_names[0] if track.artist_names else ""
    return (
        name_key(artist_name, track.name),
        extract_version_signals(track.name, track.album_name),
    )


def dedup_by_version(tracks: list[ProviderTrack]) -> list[ProviderTrack]:
    """İkinci kademe tekilleştirme: aynı şarkının nötr sürümlerini tek adaya indirger.

    Birinci kademe (`provider_track_id`) yalnızca birebir aynı Spotify kaydını yakalar;
    remaster ile orijinal, ya da derleme albümündeki tekrar, farklı `provider_track_id`
    taşıdığından oradan kaçar (spec §5.4). Gruplama sırası önemsiz: kazanan her grupta
    `(rütbe, provider_track_id)` ile belirleniyor, dolayısıyla girdi sırasından bağımsız
    deterministik.
    """
    groups: dict[tuple[str, frozenset[str]], list[ProviderTrack]] = {}
    for track in tracks:
        groups.setdefault(dedup_key(track), []).append(track)
    return [
        min(group, key=lambda t: (version_rank(t.album_type), t.provider_id))
        for group in groups.values()
    ]
