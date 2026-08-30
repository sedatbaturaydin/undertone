"""Aylık dinleme raporunun şekli (spec 2026-08-30).

Bu modeller HEM `listening_reports.payload_json`ın hem de API cevabının şekli.
Ayrı bir depolama tipi YOK: rapor çizime hazır saklanıyor, iki tip arasında
dönüşüm yazmak aynı veriyi iki kez tarif etmek olurdu.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ReportTag(BaseModel):
    """Sayılmış bir etiket.

    `artist_count` ekranda birebir yazılıyor ("slowcore — 5 sanatçı"); ağırlıklı
    bir skor yazılamazdı, kullanıcının okuyamadığı sayı raporda işe yaramaz.

    `sources` ekranda GÖSTERİLMİYOR: LLM istemine ve teşhise giriyor. Bir
    etiketin Spotify'dan mı Wikidata'dan mı geldiğini bilmek, tür listesi künt
    çıktığında (`pop music` gibi) nedenini söyleyen tek sinyal.
    """

    value: str
    artist_count: int
    sources: list[str] = Field(default_factory=list)


class ReportArtist(BaseModel):
    name: str
    rank: int
    image_url: str | None = None


class ReportTrack(BaseModel):
    """Kapak YOK: `top_tracks` öğelerinin metadata'sı albüm görseli taşımıyor
    (spec §2). Kapak koymak üretim başına ek Spotify çağrısı demekti."""

    name: str
    rank: int
    artist_name: str | None = None


class ReportPhrase(BaseModel):
    """LLM'in yazdığı serbest ifade ve dayandığı etiketler.

    `basis` boş olamaz ve her öğesi `ReportFacts`teki bir etiket olmak zorunda;
    doğrulama `services/report/phrases.py`de. Havada iddia riskini kapatan tek
    mekanizma bu.
    """

    text: str
    basis: list[str]


class ReportFacts(BaseModel):
    top_artists: list[ReportArtist] = Field(default_factory=list)
    top_tracks: list[ReportTrack] = Field(default_factory=list)
    genre_tags: list[ReportTag] = Field(default_factory=list)
    mood_tags: list[ReportTag] = Field(default_factory=list)


class ListeningReport(BaseModel):
    """`has_data=False` HATA DEĞİL: anlık görüntü henüz yok demek.

    Boş bir rapor gövdesi döndürmek "bu ay hiçbir şey dinlemedin" gibi okunurdu;
    bayrak, ekranın o durumu kendi cümlesiyle anlatmasına izin veriyor.
    """

    has_data: bool = False
    facts: ReportFacts = Field(default_factory=ReportFacts)
    phrases: list[ReportPhrase] = Field(default_factory=list)
    source_captured_at: datetime | None = None
    generated_at: datetime | None = None
