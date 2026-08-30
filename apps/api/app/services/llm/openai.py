"""OpenAI chat completions üstünde beş istemci: prompt yorumlama, sanatçı betimleme,
playlist üretimi (V1) ve V2'nin iki adımı (sanatçı seçimi + kürasyon).

`OpenAIPromptInterpreter` kullanıcı prompt'unu `PromptIntent`'e çevirir;
`OpenAIArtistDescriber` sanatçı listesini mood/energy etiketine (spec:
llm-sanatci-betimlemesi §7.2); `OpenAIPlaylistGenerator` zevk profili + isteği tek
çağrıda playlist'e (spec: llm-playlist-uretimi §3); `OpenAIArtistPicker` ve
`OpenAICurator` V2'nin iki pass'ini karşılar (spec: llm-playlist-v2 §7, §9).
Hepsi `_build_client`/`_post_with_single_retry`'i paylaşır: aynı IPv4/tek-retry/
test-transport deseni, Spotify/MusicBrainz/Wikidata istemcileriyle tutarlı. Zaman
aşımı paylaşılmaz — her yolun gecikme kısıtı farklı, bkz. `LLM_TIMEOUT_SECONDS`,
`DESCRIBE_TIMEOUT_SECONDS`, `PLAYLIST_TIMEOUT_SECONDS`, `ARTIST_TIMEOUT_SECONDS`,
`CURATOR_TIMEOUT_SECONDS`.

İstemci kurulumu spotify/http.py'dekiyle aynı gerekçeyle burada yerel tutuluyor
(metadata/http.py de kendi kopyasını taşıyor): paket sınırları arası bağımlılık
azaltılıyor. Tek yönlü istisna burada bilinçli: `OpenAIArtistDescriber` DTO/şema
için `app.services.metadata.*`'yı import ediyor (describe.py, models.py) — yön
yalnızca llm → metadata, tersi yok.

Loglanan şey user metni DEĞİL (TECH_STACK §6.5): model, token sayıları, süre, sonuç.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import replace

import httpx

from app.schemas.intent import PromptIntent
from app.schemas.report import ReportFacts
from app.services.generation.llm_artists import (
    ArtistGuidance,
    ArtistPick,
    artist_json_schema,
    build_artist_messages,
    to_artist_pick,
)
from app.services.generation.llm_audit import (
    AuditResult,
    audit_json_schema,
    build_audit_messages,
    to_audit_result,
)
from app.services.generation.llm_curator import (
    CandidateRow,
    CurationResult,
    build_curator_messages,
    curator_json_schema,
    to_selection,
)
from app.services.generation.llm_familiarity import (
    FamiliarityResult,
    build_familiarity_messages,
    familiarity_json_schema,
    to_familiarity_read,
)
from app.services.generation.llm_playlist import (
    SuggestedTrack,
    build_messages,
    playlist_json_schema,
    to_suggested_tracks,
)
from app.services.generation.steering import DEFAULT, Steering
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.errors import LLMResponseInvalid, PlaylistGenerationFailed
from app.services.llm.fallback import fallback_intent
from app.services.llm.schema import SYSTEM_PROMPT, intent_json_schema, to_prompt_intent
from app.services.llm.usage import usage_from_payload
from app.services.metadata.describe import (
    SYSTEM_PROMPT as DESCRIBE_SYSTEM_PROMPT,
)
from app.services.metadata.describe import (
    ArtistDescription,
    describe_json_schema,
    to_artist_descriptions,
)
from app.services.metadata.models import DescribeTarget
from app.services.report.phrases import (
    ReportResult,
    allowed_basis,
    build_report_messages,
    report_json_schema,
    to_phrases,
)

logger = logging.getLogger(__name__)

API_URL = "https://api.openai.com/v1/chat/completions"

# p50 ≤ 5 sn bütçesini LLM domine ediyor (DESIGN_NOTES §2.1); 15 sn sert tavan,
# aşımı fallback'e düşer, kullanıcıyı süresiz bekletmez. YALNIZCA prompt
# yorumlayıcısı için: orada istek senkron, kullanıcı ekranda bekliyor.
LLM_TIMEOUT_SECONDS = 15.0

# Betimleyici bu tavanı MİRAS ALMAZ. 20'lik grup canlı ölçümde 29,0 sn sürdü
# (956 prompt + 1172 completion token; darboğaz completion üretimi ve grup
# büyüklüğüyle doğrusal artıyor). 15 sn'lik kullanıcı tavanı her doldurma turunu
# ReadTimeout'a düşürüyordu — tur `hedef=20 yanıt=0 yazılan=0` dönüyor, damgalama
# olmadığı için devre kesici turu verimsiz sayıp 900 sn soğumaya alıyordu
# (2026-08-20 canlı bulgusu, ilk doldurma denemesi). Betimleme arka plan işi:
# kimse beklemiyor, uzun tavanın maliyeti yalnızca hatanın geç görünmesi.
# Ölçülenin ~4 katı, yük ve daha büyük gruplara pay bırakıyor.
DESCRIBE_TIMEOUT_SECONDS = 120.0

# Playlist üretimi kullanıcı beklerken koşuyor ama 482 token çıktı üretiyor
# (~12 sn, ölçüm spec §4). `LLM_TIMEOUT_SECONDS`'ın 15 sn'si buna dar. Ayrı sabit:
# paylaşılan zaman aşımı iki farklı gecikme kısıtını taşıyamaz (commit 4607ae9).
PLAYLIST_TIMEOUT_SECONDS = 40.0

# V2 pass 1 (sanatçı seçimi) yalnızca ~150 token çıktı üretiyor, ölçülen hız
# ~73 token/sn (spec §10 düzeltmesi) — yani ~2 sn. 25 sn tavanı yükün dört katı pay
# bırakıyor. Playlist üreticisinin 40 sn'sini MİRAS ALMIYOR: iki çağrı seri koşuyor,
# ikisinin tavanı toplanır ve kullanıcı ikisini birlikte bekler.
ARTIST_TIMEOUT_SECONDS = 25.0

# V2 pass 2 (kürasyon): girdi büyük (~200 aday satırı) ama çıktı 25 kısa kimlik.
# Pass 1'den ayrı sabit, çünkü darboğazı girdi işleme, çıktı üretimi değil
# (paylaşılan zaman aşımının iki farklı kısıtı taşıyamadığı commit 4607ae9'da ölçüldü).
CURATOR_TIMEOUT_SECONDS = 30.0

# Aylık rapor: girdi küçük (iki etiket listesi + on satır), çıktı 3-5 kısa ifade.
# Kullanıcı ekranda bekliyor ama bu bir playlist üretimi değil ve tur başına bir
# kez koşuyor (parmak izi değişmedikçe hiç koşmuyor); 20 sn ölçülen yükün kat kat
# üstünde ve beklemeyi uzatmıyor.
REPORT_TIMEOUT_SECONDS = 20.0

# V2 pass 0 (tanıdıklık okuması): hattın en küçük çağrısı — sabit istem, tek satır
# istek, tek enum cevap. Tavan pass 1'in 25 sn'sinden DAR: bu çağrı pass 1'den önce
# koşuyor ve gecikmesi doğrudan kullanıcının beklediği süreye biniyor. Okuma
# gelmezse kaybedilen şey motorun varsayılan davranışı, yani hiçbir şey; onun için
# uzun beklemeye değmez.
FAMILIARITY_TIMEOUT_SECONDS = 10.0

# 429'daki Retry-After tavanı: kullanıcı senkron bekliyor, daha fazlası bekletilemez.
_MAX_RETRY_AFTER_SECONDS = 10.0


def _build_client(
    api_key: str,
    prefer_ipv4: bool,
    transport: httpx.AsyncBaseTransport | None,
    timeout_seconds: float,
) -> httpx.AsyncClient:
    """`OpenAIPromptInterpreter` ve `OpenAIArtistDescriber` ortak istemci kurulumu.

    Tek yerde tutuluyor ki IPv4/test-transport davranışı iki sınıfta ayrışmasın
    (spec: llm-sanatci-betimlemesi §7.2).

    Zaman aşımı ise bilinçli olarak ÇAĞIRANIN kararı: iki yolun gecikme kısıtı
    zıt. Yorumlayıcıda kullanıcı senkron bekliyor (`LLM_TIMEOUT_SECONDS`),
    betimleyici arka planda grup işliyor (`DESCRIBE_TIMEOUT_SECONDS`). Ortak tek
    değer tutulduğunda betimleme her turda zaman aşımına düşüyordu.
    """
    headers = {"Authorization": f"Bearer {api_key}"}
    timeout = httpx.Timeout(timeout_seconds)
    if transport is not None:
        return httpx.AsyncClient(timeout=timeout, headers=headers, transport=transport)
    if not prefer_ipv4:
        return httpx.AsyncClient(timeout=timeout, headers=headers)
    # AF_INET'e indirger; AAAA zaman aşımı beklenmez (ROADMAP "Ortam notu").
    return httpx.AsyncClient(
        timeout=timeout,
        headers=headers,
        transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
    )


async def _post_with_single_retry(
    client_factory: Callable[[], httpx.AsyncClient], body: dict
) -> dict:
    """429/5xx'te tek deneme daha; ikinci başarısızlıkta hata çağırana çıkar.

    Her iki sınıf da bunu kullanır: retry davranışı iki yerde ayrışmasın diye
    (spec: llm-sanatci-betimlemesi §7.2).
    """
    for attempt in (0, 1):
        async with client_factory() as client:
            response = await client.post(API_URL, json=body)
        if response.status_code == httpx.codes.OK:
            return response.json()
        retryable = response.status_code == 429 or response.status_code >= 500
        if attempt == 1 or not retryable:
            raise httpx.HTTPStatusError(
                f"OpenAI {response.status_code} döndü",
                request=response.request,
                response=response,
            )
        if response.status_code == 429:
            raw = response.headers.get("Retry-After", "1")
            try:
                delay = float(raw)
            except ValueError:
                delay = 1.0
            await asyncio.sleep(min(max(delay, 0.0), _MAX_RETRY_AFTER_SECONDS))
    raise AssertionError("erişilemez")  # for döngüsü her yolda return/raise eder


class OpenAIPromptInterpreter:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _body(self, prompt: str) -> dict:
        return {
            "model": self._model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "prompt_intent",
                    "strict": True,
                    "schema": intent_json_schema(),
                },
            },
        }

    async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
        started = time.monotonic()
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, LLM_TIMEOUT_SECONDS
                ),
                self._body(prompt),
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
            intent = to_prompt_intent(raw, default_length=playlist_length)
        except (
            httpx.HTTPError,
            LLMResponseInvalid,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "LLM intent üretilemedi, fallback: %s (%.1f sn)",
                type(exc).__name__,
                time.monotonic() - started,
            )
            return fallback_intent(playlist_length)

        usage = payload.get("usage") or {}
        logger.info(
            "llm intent: model=%s girdi=%s çıktı=%s süre=%.1fsn",
            self._model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
        )
        return intent


class OpenAIArtistDescriber:
    """Sanatçı mood/energy betimlemesi (spec: llm-sanatci-betimlemesi §7.2).

    `OpenAIPromptInterpreter`'ın kardeşi: aynı istemci kurulumu, aynı tek-retry,
    aynı loglama ilkesi. Fark, tek prompt yerine sanatçı LİSTESİ alması —
    maliyetin çoğu sistem prompt'unda, gruplayınca sanatçı başına maliyet düşüyor.

    İstisna fırlatmaz: zenginleştirme hattının ilkesi, kaynak hatası turu
    düşürmez. Hata → boş liste + log.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _body(self, targets: list[DescribeTarget]) -> dict:
        listing = "\n".join(f"{t.mbid}\t{t.name}" for t in targets)
        return {
            "model": self._model,
            "messages": [
                {"role": "system", "content": DESCRIBE_SYSTEM_PROMPT},
                {"role": "user", "content": f"Artists (id, name):\n{listing}"},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "artist_descriptions",
                    "strict": True,
                    "schema": describe_json_schema(),
                },
            },
        }

    async def describe(self, targets: list[DescribeTarget]) -> list[ArtistDescription]:
        if not targets:
            return []
        started = time.monotonic()
        requested = {t.mbid: t.name for t in targets}
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, DESCRIBE_TIMEOUT_SECONDS
                ),
                self._body(targets),
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
            descriptions = to_artist_descriptions(raw, requested=requested)
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "Sanatçı betimlemesi alınamadı: %s (%d sanatçı, %.1f sn)",
                type(exc).__name__,
                len(targets),
                time.monotonic() - started,
            )
            return []

        usage = payload.get("usage") or {}
        written = sum(1 for d in descriptions if d.tags)
        logger.info(
            "llm betimleme: model=%s sanatçı=%d yazılan=%d girdi=%s çıktı=%s süre=%.1fsn",
            self._model,
            len(targets),
            written,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
        )
        return descriptions


class OpenAIPlaylistGenerator:
    """Playlist'i tek çağrıda üretir (spec: llm-playlist-uretimi §3).

    `OpenAIPromptInterpreter`'ın kardeşi: aynı istemci kurulumu, aynı tek-retry.
    Farkı hata politikası — düşüş yolu olmadığı için yükseltir.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _body(self, prompt: str, profile: TasteProfile, count: int) -> dict:
        return {
            "model": self._model,
            "messages": build_messages(prompt, profile, count=count),
            "response_format": {
                "type": "json_schema",
                "json_schema": playlist_json_schema(),
            },
        }

    async def generate(
        self, prompt: str, profile: TasteProfile, *, count: int
    ) -> list[SuggestedTrack]:
        started = time.monotonic()
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, PLAYLIST_TIMEOUT_SECONDS
                ),
                self._body(prompt, profile, count),
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            raise PlaylistGenerationFailed(
                f"{type(exc).__name__} ({time.monotonic() - started:.1f} sn)"
            ) from exc

        tracks = to_suggested_tracks(raw)
        usage = payload.get("usage") or {}
        logger.info(
            "llm playlist: model=%s girdi=%s çıktı=%s süre=%.1fsn istenen=%d dönen=%d",
            self._model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
            count,
            len(tracks),
        )
        return tracks


class OpenAIArtistPicker:
    """V2 pass 1: istek + profil -> sanatçı listesi (spec §7).

    `OpenAIPlaylistGenerator`'ın kardeşi ve onun yerine geçiyor. Fark, modelden
    parça DEĞİL sanatçı istemesi: Faz 1 turu modelin parça adı uydurduğunu ölçtü
    (spec §13.2), sanatçı düzeyinde ise güvenilir.

    Hata politikası üreticiyle aynı: düşüş yolu yok, yükseltir.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _body(
        self, prompt: str, profile: TasteProfile, count: int, steering: Steering
    ) -> dict:
        return {
            "model": self._model,
            "messages": build_artist_messages(
                prompt, profile, count=count, steering=steering
            ),
            "response_format": {
                "type": "json_schema",
                "json_schema": artist_json_schema(),
            },
        }

    async def pick(
        self,
        prompt: str,
        profile: TasteProfile,
        *,
        count: int,
        steering: Steering = DEFAULT,
    ) -> ArtistPick:
        started = time.monotonic()
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, ARTIST_TIMEOUT_SECONDS
                ),
                self._body(prompt, profile, count, steering),
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            raise PlaylistGenerationFailed(
                f"{type(exc).__name__} ({time.monotonic() - started:.1f} sn)"
            ) from exc

        pick = replace(to_artist_pick(raw), usage=usage_from_payload(payload))
        usage = payload.get("usage") or {}
        logger.info(
            "llm sanatçı seçimi: model=%s girdi=%s çıktı=%s süre=%.1fsn istenen=%d dönen=%d",
            self._model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
            count,
            len(pick.artists),
        )
        return pick


class OpenAICurator:
    """V2 pass 2: gerçek aday havuzundan seçim ve sıralama (spec §9).

    Hata politikası kardeşlerinden FARKLI: yükseltmez, boş liste döner. Kürator bir
    kalite katmanı; düştüğünde hat pass 1 sırasıyla devam eder ve üretim düşmez.
    Yükseltmek, iki çağrılı hattın hata yüzeyini ikiye katlamak olurdu.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _body(
        self,
        prompt: str,
        plan: str,
        rows: list[CandidateRow],
        count: int,
        steering: Steering,
        artist_guidance: dict[str, ArtistGuidance] | None,
    ) -> dict:
        return {
            "model": self._model,
            "messages": build_curator_messages(
                prompt, plan, rows, count=count, steering=steering,
                artist_guidance=artist_guidance,
            ),
            "response_format": {
                "type": "json_schema",
                "json_schema": curator_json_schema(),
            },
        }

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
        if not rows:
            return CurationResult()
        started = time.monotonic()
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, CURATOR_TIMEOUT_SECONDS
                ),
                self._body(prompt, plan, rows, count, steering, artist_guidance),
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "Kürasyon alınamadı, pass 1 sırasına dönülüyor: %s (%d aday, %.1f sn)",
                type(exc).__name__,
                len(rows),
                time.monotonic() - started,
            )
            return CurationResult()

        selected = to_selection(raw, allowed={row.id for row in rows})
        usage = payload.get("usage") or {}
        logger.info(
            "llm kürasyon: model=%s aday=%d seçilen=%d girdi=%s çıktı=%s süre=%.1fsn",
            self._model,
            len(rows),
            len(selected),
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
        )
        return CurationResult(selected=selected, usage=usage_from_payload(payload))


class OpenAIAuditor:
    """V2 pass 3: küratörün seçimini isteğin duruşuna göre denetler.

    `OpenAICurator` ile aynı hata politikası: yükseltmez, BOŞ sonuç döner ve hat
    küratörün özgün seçimiyle devam eder. Üçüncü bir çağrı hata yüzeyini
    büyütüyor; onu üretimi düşürebilen bir bağımlılığa çevirmek kabul edilemez.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    async def audit(
        self,
        prompt: str,
        plan: str,
        selected: list[CandidateRow],
        alternatives: list[CandidateRow],
        *,
        steering: Steering = DEFAULT,
    ) -> AuditResult:
        if not selected:
            return AuditResult()
        started = time.monotonic()
        body = {
            "model": self._model,
            "messages": build_audit_messages(
                prompt, plan, selected, alternatives, steering=steering
            ),
            "response_format": {
                "type": "json_schema",
                "json_schema": audit_json_schema(),
            },
        }
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, CURATOR_TIMEOUT_SECONDS
                ),
                body,
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "Duruş denetimi alınamadı, küratörün seçimi korunuyor: %s (%.1f sn)",
                type(exc).__name__,
                time.monotonic() - started,
            )
            return AuditResult()

        result = to_audit_result(
            raw,
            selected={row.id for row in selected},
            available={row.id for row in alternatives},
        )
        usage = payload.get("usage") or {}
        logger.info(
            "llm duruş denetimi: model=%s seçili=%d sağlam=%d kabul=%d kırık=%d "
            "düşen=%d girdi=%s çıktı=%s süre=%.1fsn",
            self._model,
            len(selected),
            result.strong_fit,
            result.acceptable,
            result.breaks,
            len(result.drops),
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
        )
        return replace(result, usage=usage_from_payload(payload))


class OpenAIFamiliarityReader:
    """V2 pass 0: isteğin tanıdıklık talebini okur (spec 2026-08-30).

    `OpenAICurator`/`OpenAIAuditor` ile aynı hata politikası: yükseltmez,
    `default` okumasıyla döner. Bir kalite katmanının üretimi düşürmesi kabul
    edilemez ve buradaki düşüş bedava — `default` zaten motorun varsayılanı.

    En ucuz çağrı: istem sabit + tek satır istek, cevap tek enum. Yeniden deneme
    de PAYLAŞILIYOR (`_post_with_single_retry`), ama tavan ayrı: kullanıcı bu
    çağrıyı pass 1'den ÖNCE bekliyor ve gecikmesi doğrudan toplam süreye biniyor.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    async def read(self, prompt: str) -> FamiliarityResult:
        started = time.monotonic()
        body = {
            "model": self._model,
            "messages": build_familiarity_messages(prompt),
            "response_format": {
                "type": "json_schema",
                "json_schema": familiarity_json_schema(),
            },
        }
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key,
                    self._prefer_ipv4,
                    self._transport,
                    FAMILIARITY_TIMEOUT_SECONDS,
                ),
                body,
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "Tanıdıklık okunamadı, varsayılan kolla devam ediliyor: %s (%.1f sn)",
                type(exc).__name__,
                time.monotonic() - started,
            )
            return FamiliarityResult()

        read = to_familiarity_read(raw)
        logger.info(
            "llm tanıdıklık okuması: model=%s okuma=%s süre=%.1fsn",
            self._model,
            read.value,
            time.monotonic() - started,
        )
        return FamiliarityResult(read=read, usage=usage_from_payload(payload))


class OpenAIReportWriter:
    """Aylık raporun ifadeleri (spec 2026-08-30).

    `OpenAICurator`/`OpenAIAuditor` ile aynı hata politikası: yükseltmez, boş
    sonuç döner ve rapor İFADESİZ kaydedilir. Rapor bir LLM ürünü değil, sayılmış
    bir dökümün üstüne yazılmış birkaç cümle — cümleler gelmezse döküm durur.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    async def write(self, facts: ReportFacts) -> ReportResult:
        if not facts.genre_tags and not facts.mood_tags:
            # Dayanacak etiket yok: doğrulama zaten her ifadeyi atardı, çağrı
            # boşa para olurdu.
            return ReportResult()
        started = time.monotonic()
        body = {
            "model": self._model,
            "messages": build_report_messages(facts),
            "response_format": {
                "type": "json_schema",
                "json_schema": report_json_schema(),
            },
        }
        try:
            payload = await _post_with_single_retry(
                lambda: _build_client(
                    self._api_key, self._prefer_ipv4, self._transport, REPORT_TIMEOUT_SECONDS
                ),
                body,
            )
            raw = json.loads(payload["choices"][0]["message"]["content"])
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "Rapor ifadeleri alınamadı, rapor ifadesiz üretiliyor: %s (%.1f sn)",
                type(exc).__name__,
                time.monotonic() - started,
            )
            return ReportResult()

        phrases = to_phrases(raw, allowed=allowed_basis(facts))
        usage = payload.get("usage") or {}
        logger.info(
            "llm rapor: model=%s ifade=%d girdi=%s çıktı=%s süre=%.1fsn",
            self._model,
            len(phrases),
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            time.monotonic() - started,
        )
        return ReportResult(phrases=phrases, usage=usage_from_payload(payload))
