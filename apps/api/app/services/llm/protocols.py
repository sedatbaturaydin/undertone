"""Prompt yorumlama arayüzü (TECH_STACK §6.2).

Endpoint'ler yalnızca bu Protocol'ü bilir; sağlayıcının yanıt şekli sınırın dışına
çıkmaz. `AnthropicPromptInterpreter`/Gemini eklenirse aynı imzayla gelir ve geçiş
golden set ölçümüyle yapılır (§6.3).
"""

from __future__ import annotations

from typing import Protocol

from app.schemas.intent import PromptIntent
from app.schemas.report import ReportFacts
from app.services.generation.llm_artists import ArtistGuidance, ArtistPick
from app.services.generation.llm_audit import AuditResult
from app.services.generation.llm_curator import CandidateRow, CurationResult
from app.services.generation.llm_familiarity import FamiliarityResult
from app.services.generation.llm_playlist import SuggestedTrack
from app.services.generation.steering import DEFAULT, Steering
from app.services.generation.taste_profile import TasteProfile
from app.services.report.phrases import ReportResult


class PromptInterpreter(Protocol):
    async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
        """Serbest metni intent'e çevirir.

        Hata fırlatmaz: sağlayıcı hatası / zaman aşımı / şema ihlalinde
        `source="fallback"` işaretli deterministik intent döner — üretim akışı LLM
        yüzünden düşmez (MVP §8.10).
        """
        ...


class PlaylistGenerator(Protocol):
    async def generate(
        self, prompt: str, profile: TasteProfile, *, count: int
    ) -> list[SuggestedTrack]:
        """İstek ve zevk profilinden playlist üretir.

        Başarısızlıkta `PlaylistGenerationFailed` yükseltir — bu Protocol'ün
        kardeşlerinden kasıtlı farkı (bkz. errors.py).
        """
        ...


class ReportWriter(Protocol):
    async def write(self, facts: ReportFacts) -> ReportResult:
        """Aylık raporun serbest ifadeleri (spec 2026-08-30 §4).

        `PlaylistCurator`/`SelectionAuditor` ile aynı hata politikası: yükseltmez,
        BOŞ sonuç döner. Rapor ifadesiz de üretiliyor — sayılmış döküm tek başına
        ayakta duruyor, LLM onun üstüne yazıyor.
        """
        ...


class FamiliarityReader(Protocol):
    async def read(self, prompt: str) -> FamiliarityResult:
        """V2 pass 0: isteğin TANIDIKLIK talebini okur (spec 2026-08-30).

        Profil almıyor: cevaplanan soru "bu cümle keşif mi istiyor", kullanıcının
        ne dinlediği o cevabı değiştirmiyor.

        `PlaylistCurator`/`SelectionAuditor` ile aynı hata politikası: yükseltmez,
        `default` okumasıyla döner ve hat bugünkü davranışıyla koşar. Bir kalite
        katmanı için üretim düşürmek kabul edilemez -- üstelik burada düşülen yer
        motorun zaten doğru olan varsayılanı.
        """
        ...


class ArtistPicker(Protocol):
    async def pick(
        self,
        prompt: str,
        profile: TasteProfile,
        *,
        count: int,
        steering: Steering = DEFAULT,
    ) -> ArtistPick:
        """V2 pass 1: istek ve profilden SANATÇI listesi üretir.

        `steering` yeniden üretme varyantını taşır (spec 2026-08-29): çapa sanatçı
        tavanı ve yönlendirme cümlesi. Varsayılanlı — normal üretim yolu ve mevcut
        sahte nesneler imzayı bilmek zorunda değil.

        Parça istemiyor — model parça adı uydurduğu ölçüldü (V2 spec §13.2).
        Başarısızlıkta `PlaylistGenerationFailed` yükseltir: havuz kurulamadan
        playlist üretilemez, sessizce boş liste dönmek kullanıcı için gizli hata olur.
        """
        ...


class PlaylistCurator(Protocol):
    async def curate(
        self,
        prompt: str,
        plan: str,
        rows: list[CandidateRow],
        *,
        count: int,
        steering: Steering = DEFAULT,
        artist_guidance: dict[str, ArtistGuidance] | None = None,
    ) -> CurationResult:
        """V2 pass 2: gerçek aday havuzundan `count` aday kimliği seçer ve sıralar.

        `steering` burada da gerekli: ruh hâli ekseninin (enerjik/karanlık)
        deterministik kolu yok, havuzdan hangi parçanın seçileceğine bu pass karar
        veriyor — yönlendirmeyi yalnızca pass 1'e vermek varyantı yarım bırakırdı.

        Kardeşlerinden farkı: hata fırlatmaz, **boş seçim** döner. Kürator bir kalite
        katmanı, bir bağımlılık değil — düştüğünde hat pass 1 sırasıyla devam eder
        (V2 spec §9).
        """
        ...


class SelectionAuditor(Protocol):
    async def audit(
        self,
        prompt: str,
        plan: str,
        selected: list[CandidateRow],
        alternatives: list[CandidateRow],
        *,
        steering: Steering = DEFAULT,
    ) -> AuditResult:
        """V2 pass 3: küratörün seçimini isteğin duruşuna göre denetler.

        `PlaylistCurator` ile aynı hata politikası: yükseltmez, BOŞ sonuç döner.
        Denetim bir kalite katmanı — düştüğünde hat küratörün özgün seçimiyle
        devam eder. Üçüncü bir çağrıyı üretimi düşürebilen bir bağımlılığa
        çevirmek, kazandırdığı kaliteden pahalıya gelir.
        """
        ...
