"""Geri bildirim API modelleri.

`items` anahtarı `position`: parça, listedeki sırasıyla adresleniyor (spec §4.2).
`provider_track_id` null olabiliyor ve item UUID'si API şemasında hiç açık değil;
`position` ise `uq_playlist_position` ile kararlı ve yanıtta zaten var. Böylece
`Playlist` şeması ve okuma yolu bu işte hiç değişmiyor.
"""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel, Field, model_validator

# Parça düzeyinde üç seçenek TEK EKSENDE: menüde de birbirini dışlıyorlar (spec §3.5).
FeedbackValue = Literal["up", "down", "less_artist"]
# Playlist düzeyinde `less_artist` anlamsız: hangi sanatçı?
PlaylistVerdict = Literal["up", "down"]

# Sebep kodları: `down` sinyalinin hangi KATMANA işaret ettiğini okumak için
# (spec 2026-09-03). Kodlar katman adı değil BELİRTİ -- dinleyici hattın
# katmanlarını bilemez, ama "sanatçı doğru şarkı yanlış" diyebilir ve o cümle
# pass 2'yi izole eder. Belirti->katman eşlemesi spec §3'te, kodda değil:
# bir yorum ve ölçümle değişebilir.
ItemDownReason = Literal[
    "wrong_stance",
    # Setin en değerli kodu: sanatçı seçiciyi küratörden ayıran tek sinyal.
    "wrong_track",
    "too_familiar",
    "too_random",
    # KUSUR DEĞİL, kaçış kapısı. Olmazsa kusur olmayan bir duygu teşhis
    # kodlarından birine sızar ve veriyi kirletir. Atlamaktan da farklı:
    # atlama "söylemedim", bu "söylüyorum, sizin hatanız değil".
    "not_for_me",
]

# Playlist düzeyi = aynı set eksi `wrong_track`. `PlaylistVerdict`in
# `less_artist`i dışlamasıyla aynı desen: sözleşme tipte duruyor, 422'yi
# pydantic veriyor.
PlaylistDownReason = Literal["wrong_stance", "too_familiar", "too_random", "not_for_me"]

# CHECK kısıtının ve migration'ın okuduğu tek kaynak. İki yerde iki liste
# tutmak birinin sessizce eskimesiyle sonuçlanır.
ALL_REASONS: tuple[str, ...] = get_args(ItemDownReason)


def _check_reason[W: BaseModel](write: W) -> W:
    """Sebep yalnızca `down` ile gelir; aksi hâlde 422.

    Sessizce düşürmek bu projenin reddettiği şey: istemci yanlış gövde
    gönderiyorsa bunu ÖĞRENMELİ (spec §5). Kural pydantic'te çünkü iki uç da
    aynı kuralı istiyor; şemada CHECK olarak zaten ikinci kez duruyor.
    """
    if getattr(write, "reason", None) is not None and getattr(write, "value", None) != "down":
        raise ValueError("reason yalnızca value='down' ile gönderilebilir")
    return write


class PlaylistFeedback(BaseModel):
    """Bir listenin bütün geri bildirimi; üç ucun da döndürdüğü gövde."""

    playlist: PlaylistVerdict | None = None
    playlist_reason: PlaylistDownReason | None = None
    items: dict[int, FeedbackValue] = Field(default_factory=dict)
    # Sebepler `items`in içine gömülü bir nesneye DEĞİL ayrı sözlüğe konuyor:
    # `items` bugün `dict[int, FeedbackValue]` ve arayüz onu doğrudan okuyor
    # (`feedback.data?.items[String(position)]`). Değeri nesneye çevirmek üç
    # çağrı yerini ve mobil tipleri değiştirirdi; ayrı sözlük hiçbirine
    # dokunmuyor (spec §5).
    item_reasons: dict[int, ItemDownReason] = Field(default_factory=dict)


class PlaylistFeedbackWrite(BaseModel):
    # `None` = geri bildirimi kaldır. Toggle İSTEMCİDE: PUT saf "bu değere ayarla"
    # kalıyor, aksi hâlde ağ tekrarı geri bildirimi sessizce silerdi (spec §3.2).
    value: PlaylistVerdict | None = None
    reason: PlaylistDownReason | None = None

    @model_validator(mode="after")
    def _reason_only_for_down(self) -> PlaylistFeedbackWrite:
        return _check_reason(self)


class ItemFeedbackWrite(BaseModel):
    value: FeedbackValue | None = None
    reason: ItemDownReason | None = None

    @model_validator(mode="after")
    def _reason_only_for_down(self) -> ItemFeedbackWrite:
        return _check_reason(self)
