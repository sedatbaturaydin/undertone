"""Playlist üretimi endpoint'leri.

Faz 4B: prompt önce intent'e çevriliyor, sonra intent gerçek üretim hattına
(`app/services/generation/pipeline.py`) veriliyor. Hata çevirisi burada yapılıyor:
servis katmanı `HTTPException` fırlatmaz, `SpotifyNotConnected`, `SpotifyReauthRequired`
ve `NoListeningData` bu dosyada duruma çevrilir (`integrations.py` ile aynı ilke).

Rate limit LLM çağrısından ÖNCE: korunan şey maliyet (TECH_STACK §6.5). Limiter
süreç içi ve modül seviyesinde — istekler arasında yaşamalı; dev-mode tek süreç
için yeterli, gerçek dağıtık limit Faz 6'nın işi.

Kredi zorlaması (Task 7, spec 2026-08-24): motor seçiminden ÖNCE 1 kredi
düşülüyor -- yoksa kredisi olmayan bir kullanıcı için LLM çağrısı yapılır ve
kredi bir tavan olmaktan çıkardı. `credits_enforced=False` bloğu kaldırıyor ama
ölçümü kaldırmıyor: `spend` her zaman çağrılıyor, yalnızca 402 atılmıyor.
Ucuz korumalar (Spotify yapılandırması, dinleme verisi) kredi bloğundan ÖNCE
çalışıyor (kontrolör bulgusu 3): bunlar LLM'e hiç gitmeyen yerel/DB okumaları,
Spotify'a hiç bağlanmamış bir kullanıcının her denemesi spend+refund çifti
yazmamalı.

`Idempotency-Key`: aynı anahtarla gelen bir tekrar isteği anahtarın bağlı
olduğu `generation_id`ye çözülüp orijinal üretim yeniden ücretlendirmeden/hat
yeniden koşturulmadan döndürülüyor (kontrolör bulgusu 2 -- `generation_id` her
istekte taze üretildiği için `CreditService.spend`in kendi retry kontrolü bu
endpoint'ten hiç tetiklenmiyordu).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status

from app.api.dependencies import (
    ArtistMetadataRepoDep,
    ArtistPickerDep,
    ArtistTrackCacheDep,
    CatalogMatchRepoDep,
    CreditServiceDep,
    CurrentUser,
    FamiliarityReaderDep,
    FeedbackRepoDep,
    GenerationRepoDep,
    ListeningSnapshotRepoDep,
    LocaleDep,
    PlaylistCuratorDep,
    PlaylistGeneratorDep,
    PromptInterpreterDep,
    SelectionAuditorDep,
    SettingsDep,
    SpotifyTokenManagerDep,
    WikidataLookupDep,
)
from app.core.errors import AppError
from app.core.i18n import DEFAULT_LOCALE, Locale, Msg, translate
from app.core.ratelimit import SlidingWindowLimiter
from app.schemas.credits import Bucket
from app.schemas.generation import (
    Generation,
    GenerationCreate,
    GenerationRetry,
    GenerationStatus,
    Playlist,
    RetryVariant,
)
from app.schemas.listening import SnapshotType
from app.services.catalog.resolver import TrackResolver
from app.services.credits import IdempotencyKeyConflict, InsufficientCredits
from app.services.generation.errors import NoListeningData
from app.services.generation.llm_artists import ArtistGuidance
from app.services.generation.llm_curator import CandidateRow, CurationResult
from app.services.generation.llm_familiarity import FamiliarityResult
from app.services.generation.llm_pipeline import run_llm_pipeline
from app.services.generation.llm_pipeline_v2 import run_llm_pipeline_v2
from app.services.generation.pipeline import run as run_pipeline
from app.services.generation.steering import (
    DEFAULT,
    Steering,
    excluded_song_keys,
    for_familiarity,
    for_note,
    for_variant,
)
from app.services.generation.taste_profile import build_taste_profile
from app.services.llm.errors import PlaylistGenerationFailed
from app.services.llm.fallback import fallback_intent
from app.services.llm.protocols import FamiliarityReader
from app.services.metadata.collect import collect_artist_refs
from app.services.metadata.jit import jit_enrich
from app.services.music.models import TimeRange
from app.services.spotify.catalog import SpotifyCatalogProvider
from app.services.spotify.errors import SpotifyNotConnected, SpotifyReauthRequired

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/generations", tags=["generations"])

_limiter = SlidingWindowLimiter(limit=5, window_seconds=60.0)

PROVIDER = "spotify"


class _NoCurator:
    """Kürasyonsuz `llm_v2`: havuz sırası listenin kendisi olur.

    `curator` yalnızca anahtar yokken None gelir ve o durumda `llm_v2` yolu zaten
    seçilmiyor; bu sınıf `picker` varken `curator`ın None olmasını tipte imkânsız
    kılmak yerine davranışta güvenli kılıyor (hat kürasyonsuz çalışabiliyor).
    """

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
        return CurationResult()


# Hattın `metadata`'sı loga bu **beyaz liste** üzerinden yazılıyor, `metadata` bütünüyle
# değil: hat ileride bir alan eklerse (prompt parçası, sanatçı adı, kullanıcı kimliği)
# sessizce kişisel veri loglanmasın. API şemasına alan eklenmiyor — mobil sözleşmesi
# değişmeden, sessiz aday açlığının teşhis edilebilir olması yeterli.
_LOGGED_METADATA_KEYS = (
    "candidate_count",
    "filtered",
    "artist_quota_skipped",
    "album_quota_skipped",
    "source_cap_relaxed",
    "artist_gap_relaxed",
    "short_by",
    "average_confidence",
    "reason",
    "from_reference_artist",
    "from_deep_cut",
    "from_saved",
    "from_reference_neighbor",
    "from_taste_neighbor",
    "from_wildcard",
    "source_errors",
    "spotify_calls",
    "budget_exhausted",
    "tagged_candidate_ratio",
    "allocations",
    "final_source_distribution",
    "coverage_swaps",
    "coverage_deficit_before",
    "coverage_deficit_after",
    # LLM yolu (`run_llm_pipeline`): istenen/dönen/çözülen sayısı, kısa kalma miktarı,
    # tanıdıklık ölçümü (spec §3.3, §4 — Task 8).
    "istenen",
    "donen",
    "cozulen",
    "kisa_kaldi",
    "tanidik",
    "tanidik_orani",
    "tanidik_sanatci",
    "tanidik_sanatci_orani",
    # Faz 0 ölçüm turu (V2 spec §3): çeşitlilik tabanı ve gecikme kırılımı. Hepsi
    # sayısal, beyaz listenin gizlilik amacı korunuyor. Bu alanlar olmadan ölçüm
    # turu kör: V1'in gecikme tahmini hangi katmanda tuttu/tutmadı görünmüyor.
    "tekil_sanatci",
    "tekil_album",
    # V2 hattı (`run_llm_pipeline_v2`): havuz sayaçları, kürasyon ve kota
    # gevşemeleri. Gevşeme görünmezse kalite iddiası doğrulanamaz (V2 spec §8).
    "sanatci_istenen",
    "sanatci_dondu",
    "sanatci_hata",
    "havuz",
    "havuz_tanidik",
    "kurator_secti",
    "kurator_dustu",
    "dolgu",
    "album_kotasi_gevsedi",
    "sanatci_kotasi_gevsedi",
    "tanidik_tavani_gevsedi",
    "komsuluk_gevsedi",
    # Yeniden üretme (spec 2026-08-29 §3.3). Bunlar loglanmazsa "tekrar süzgeci
    # gevşedi" sinyali hiçbir yere ulaşmaz ve varyantın gerçekten farklı bir liste
    # verip vermediği canlıda ölçülemez -- tam olarak bu dosyanın reddettiği
    # sessiz gevşeme.
    "dislanan_tekrar",
    "tekrar_suzgeci_gevsedi",
    # Çapa sınırı (spec 2026-08-29). Bu iki alan loglanmazsa "listede kaç tanıdık
    # sanatçı vardı" sorusu yine yalnızca `tanidik_sanatci_orani`dan okunur ve
    # süzgecin mi yoksa modelin mi iş yaptığı ayırt edilemez.
    "dusen_tanidik_sanatci",
    "capa_siniri_gevsedi",
    # Pass 0 okuması (spec 2026-08-30). Kolun HANGİ SEBEPLE bastığı yalnızca burada
    # görünüyor: `dusen_tanidik_sanatci` süzgecin iş yaptığını söylüyor ama onu
    # kullanıcının cümlesinin mi yoksa bir varyant düğmesinin mi tetiklediğini
    # söylemiyor. Sınıflandırmanın canlıda ne sıklıkta keşif okuduğu -- ve yanlış
    # okuyup okumadığı -- bu alan olmadan ölçülemez.
    "tanidiklik",
    # Kademe kırılımı (2026-08-29). Toplam `sanatci_dondu` "kaçı çözüldü" diyor
    # ama hangi KADEMENİN kaybolduğunu söylemiyor: çapa çözülemezse liste
    # kullanıcıya olan bağını kaybeder, keşif çözülemezse gövdesi zayıflar.
    "capa_sayisi",
    "kesif_sayisi",
    "capa_katalog_basarili",
    "kesif_katalog_basarili",
    # Duruş denetimi (pass 3). `denetim_dusen` sıfırsa denetim ya hiç koşmadı ya
    # da hiçbir şey bulmadı; `denetim_ms` ikisini ayırıyor. Üçlü yargı sayaçları
    # orta basamağın ne sıklıkta kullanıldığını gösteriyor — yüksek
    # `denetim_kirik` denetimin yeniden kürasyona döndüğünün işareti.
    "denetim_dusen",
    "denetim_saglam",
    "denetim_kabul",
    "denetim_kirik",
    "denetim_ms",
    "pass1_ms",
    "arama_ms",
    "pass2_ms",
    "sanatci_yavas",
    "sanatci_atlandi",
    "atilan_tekrar",
    "atilan_album_kotasi",
    "atilan_sanatci_kotasi",
    "atilan_tanidik_tavani",
    "llm_girdi_token",
    "llm_cikti_token",
    "uretim_ms",
    "cozumleme_ms",
    "katalog_ms",
)

# `reason` dışındaki her alan sayısal/boolean. `reason` kodun kendi ürettiği sabit bir
# sebep kodu ("no_candidates", "all_filtered"), kullanıcı metni değil.
_LOGGED_METADATA_TYPES = (bool, int, float, str)

# Bu iki sözlük yalnızca kod-üretimi enum adları ve tam sayılar içerir; canlı
# çağrı-dağılımı regresyonlarını teşhis için loglanır (V2 spec §28). Beyaz listenin
# gizlilik amacı korunuyor: yalnızca bu iki whitelisted anahtar dict olarak geçebilir,
# `metadata`'ya ileride eklenecek rastgele bir sözlük yine sessizce düşer.
_LOGGED_METADATA_DICT_KEYS = frozenset({"allocations", "final_source_distribution"})


def _loggable_metadata(metadata: dict[str, object]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key in _LOGGED_METADATA_KEYS:
        if key not in metadata:
            continue
        value = metadata[key]
        if isinstance(value, _LOGGED_METADATA_TYPES):
            result[key] = value
        elif key in _LOGGED_METADATA_DICT_KEYS and isinstance(value, dict):
            result[key] = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return result


# Profil bu üç snapshot'tan kuruluyor; `listening.py` de aynı üçlüyü okuyor.
_PROFILE_SNAPSHOTS = (
    (SnapshotType.top_artists, TimeRange.short_term),
    (SnapshotType.top_artists, TimeRange.medium_term),
    (SnapshotType.top_artists, TimeRange.long_term),
    (SnapshotType.top_tracks, TimeRange.short_term),
    (SnapshotType.top_tracks, TimeRange.medium_term),
    (SnapshotType.top_tracks, TimeRange.long_term),
    (SnapshotType.recently_played, None),
)


async def _run_generation(
    *,
    prompt: str,
    playlist_length: int,
    steering: Steering = DEFAULT,
    retry_of: str | None = None,
    retry_variant: RetryVariant | None = None,
    user: CurrentUser,
    generations: GenerationRepoDep,
    interpreter: PromptInterpreterDep,
    generator: PlaylistGeneratorDep,
    picker: ArtistPickerDep,
    curator: PlaylistCuratorDep,
    auditor: SelectionAuditorDep,
    artist_cache: ArtistTrackCacheDep,
    tokens: SpotifyTokenManagerDep,
    snapshots: ListeningSnapshotRepoDep,
    artists_repo: ArtistMetadataRepoDep,
    settings: SettingsDep,
    wikidata_lookup: WikidataLookupDep,
    matches: CatalogMatchRepoDep,
    credits: CreditServiceDep,
    feedback: FeedbackRepoDep,
    idempotency_key: str | None,
    familiarity_reader: FamiliarityReader | None = None,
    # Yalnızca playlist AÇIKLAMASI için: o metin Spotify'a yazılıyor, yani
    # uygulamadan dışarı çıkıyor ve kullanıcının dilinde olmak zorunda. Hata
    # metinleri bu parametreye ihtiyaç duymuyor (anahtar olarak fırlatılıyor,
    # çeviri `main.py`teki işleyicide).
    locale: Locale = DEFAULT_LOCALE,
) -> Generation:
    """`POST /generations` ve `POST /generations/{id}/retry`'ın ORTAK gövdesi.

    Ayrı bir fonksiyon, çünkü yeniden üretim bu gövdenin HER ADIMINA ihtiyaç
    duyuyor: ucuz korumalar, kredi bloğu, motor seçimi, iade/settle. Kopyalamak
    kredi mantığının ikinci bir kopyası demek olurdu ve bu dosyanın geçmişi tam
    olarak bunun neden kabul edilemez olduğunu gösteriyor -- kredi turunda altı
    gerçek para hatası incelemeden çıkmıştı (spec 2026-08-24), hiçbiri plandan.

    İki ucun tek farkı parametrede: `prompt`, `playlist_length`, `steering` ve
    yeniden üretim izi. Rate limiter de PAYLAŞILIYOR: yeniden üretim de bir
    üretim, ayrı bir kova açmak dakikada 5 sınırını sessizce 10'a çıkarırdı.

    `familiarity_reader` (spec 2026-08-30) YALNIZCA `POST /generations`ten
    geliyor, yeniden üretim onu geçmiyor ve geçmemeli: kullanıcı "daha tanıdık"
    düğmesine bastıysa karar verilmiştir, kaynak promptu yeniden okumak o kararı
    ezerdi (kaynak prompt keşif cümlesi taşıyorsa düğme sessizce tersine dönerdi).
    Kablonun yönü tipte değil, çağrı yerinde tutuluyor -- retry ucu parametreyi
    hiç doldurmadığı için ezme YAPI GEREĞİ imkânsız.
    """
    if not _limiter.allow(user.id):
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            Msg.GENERATION_RATE_LIMITED,
        )

    # --- Idempotency-Key replay -----------------------------------------------
    #
    # 429'dan hemen sonra, HER ŞEYDEN önce: bu bir replay ise ne Spotify'a ne
    # krediye ne de LLM'e dokunulmalı, doğrudan orijinal üretim dönmeli.
    if idempotency_key is not None:
        original_id = await credits.generation_for_idempotency_key(user.id, idempotency_key)
        if original_id is not None:
            # Kontrolör bulgusu A: `refund` bir satır EKLER, `spend` satırını
            # SİLMEZ -- yani anahtar hâlâ bu `generation_id`ye çözülür. 502 sonrası
            # (ya da bayat onarımdan geçmiş) bir harcamayı "silinmiş" sanıp 409
            # dönmek, kullanıcının HİÇ yapmadığı bir silme işlemini ona fatura
            # eder ve tam olarak bu bulgunun düzeltmeye çalıştığı kilitlenmeyi
            # (retry-after-502 asla başarılı olamaz) YENİDEN üretir. Doğrudan
            # `refund` ile bayat-onarım `refund`u aynı `LedgerKind.refund`ı
            # yazıyor, `spend_was_refunded` ikisini de kapsıyor.
            refunded = await credits.spend_was_refunded(user.id, original_id)
            if not refunded:
                original = await generations.get(user.id, original_id)
                if original is None:
                    # Harcama hâlâ AYAKTA (settle edilmiş ya da henüz kapanmamış)
                    # ama üretim yok -- gerçekten kullanıcı DELETE etmiş. Sessizce
                    # yeniden ücretlendirip hattı yeniden koşturmak "aynı anahtar
                    # asla iki kez ücretlendirmez" sözünü bozar; 500 de yanlış --
                    # bu beklenen, teşhis edilebilir bir durum. İstemciye açıkça
                    # söylüyoruz: bu anahtarla devam edemez, yeni bir anahtar
                    # gerekir.
                    raise AppError(
                        status.HTTP_409_CONFLICT,
                        Msg.GENERATION_IDEMPOTENCY_GONE,
                    )
                return original
            # Anahtarın koruyacağı ödenmiş bir sonuç KALMADI -- kredi geri
            # verildiği an anahtarın görevi bitti. İstek YENİ bir üretim olarak
            # devam ediyor. `idempotency_key`i `None`a çekiyoruz: `(user_id,
            # idempotency_key)` UNIQUE olduğu için aynı anahtarla ikinci bir
            # `spend` satırı YAZILAMAZ, ve bu anahtar zaten bir kez "harcanmış"
            # -- ikinci kullanımı reddetmek değil, yok saymak doğru olan (aksi
            # hâlde bu istek IdempotencyKeyConflict'e düşerdi). Destek talebinde
            # "neden iki kez ücretlendim" sorusuna cevap verilebilsin diye
            # logluyoruz.
            logger.info(
                "Idempotency-Key %r daha önce iade edilmiş bir üretime (generation_id=%s) "
                "bağlıydı; istek yeni bir üretim olarak ikinci kez ücretlendiriliyor "
                "(user_id=%s)",
                idempotency_key,
                original_id,
                user.id,
            )
            idempotency_key = None

    # --- Ucuz korumalar: kredi bloğundan ÖNCE ----------------------------------
    #
    # Token kontrolü, erişim tokenı, dinleme verisi -- hiçbiri LLM'e gitmiyor,
    # hepsi yerel/DB okuması. Kredi bloğu bunlardan SONRA gelirse Spotify'a hiç
    # bağlanmamış bir kullanıcının her denemesi boşuna bir spend+refund çifti
    # yazmaz, ve "kredin yok" yerine "Spotify'ı bağla" gibi zaten hiç
    # çalışamayacak bir istek için doğru hata öne çıkar.
    if tokens is None:
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            Msg.SPOTIFY_NOT_CONFIGURED,
        )

    try:
        access_token = await tokens.get_access_token(user.id)
    except SpotifyNotConnected as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            Msg.GENERATION_NEEDS_SPOTIFY,
        ) from exc
    except SpotifyReauthRequired as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            Msg.SPOTIFY_RECONNECT,
        ) from exc

    stored = [
        snapshot
        for snapshot in [
            await snapshots.get(user.id, PROVIDER, snapshot_type, time_range)
            for snapshot_type, time_range in _PROFILE_SNAPSHOTS
        ]
        if snapshot is not None
    ]

    # İki motor da bu korumayı paylaşıyor (final inceleme Bulgu 1, spec §3.1: "Snapshot
    # yoksa ... mevcut akışın verdiği hata korunur"). Skorlama yolu bunu `pipeline.py`
    # içinde `NoListeningData` ile yapıyordu; LLM yolunun eşdeğeri yoktu ve boş profil
    # modelin 30 parçayı hiçbir şey bilmeden uydurmasına yol açıyordu — çıktı sessizce
    # "doğru" görünüyor. Guard burada, ortak: hangi motor seçilirse seçilsin aynı 409.
    if not stored:
        raise AppError(
            status.HTTP_409_CONFLICT,
            Msg.GENERATION_NO_LISTENING_DATA,
        )

    # --- Kredi bloğu: motor seçiminden ÖNCE -------------------------------------
    #
    # Yoksa kredisi olmayan kullanıcı için LLM/interpreter çağrısı yapılır ve
    # kredi bir tavan olmaktan çıkardı.
    generation_id = str(uuid.uuid4())
    spent_from: Bucket | None = None
    try:
        spent_from = await credits.spend(
            user.id, generation_id=generation_id, idempotency_key=idempotency_key
        )
    except InsufficientCredits as exc:
        if settings.credits_enforced:
            raise HTTPException(
                status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "code": "insufficient_credits",
                    "free_balance": exc.balance.free_balance,
                    "paid_balance": exc.balance.paid_balance,
                    "next_refresh_at": exc.balance.next_refresh_at.isoformat(),
                },
            ) from exc
        # Kaçış kapısı AÇIK (`credits_enforced=False`): blok kalkıyor ama ölçüm
        # kaybolmuyor görünmemeli. Bakiyesi olmayan bir hesap için burada zaten bir
        # satır YAZILAMADI (DB CHECK negatif bakiyeyi reddeder) -- kalan tek şey bunu
        # teşhis edilebilir bırakmak. `spent_from` None kalıyor: settle/refund
        # çağrılmayacak, tıpkı ücretsiz düşülemeyen bir üretim gibi.
        logger.warning(
            "credits_enforced=false: kullanıcı %s kredisiz üretim yaptı (ölçülmedi)",
            user.id,
        )
    except IdempotencyKeyConflict as exc:
        # İstemci hatası: aynı Idempotency-Key BAŞKA bir generation_id için zaten
        # kullanılmış (yukarıdaki replay kontrolü orijinali BULAMADIĞI için buraya
        # düşülüyor -- normalde aynı anahtar ikinci kez `spend`e hiç gelmemeli,
        # bu ancak `generation_for_idempotency_key` ile `spend` arasında bir yarış
        # ya da tutarsız bir istemci ile mümkün). 409 -- bu anahtar zaten farklı bir
        # kaynağa (üretime) bağlı, bu bir Conflict, gövde hatası (400) değil.
        raise AppError(
            status.HTTP_409_CONFLICT,
            Msg.GENERATION_IDEMPOTENCY_CONFLICT,
        ) from exc

    # "Bu sanatçıdan daha az öner" denenler. Üretim başına tek indeksli sorgu;
    # istem bloğuna ve pass 1 süzgecine `TasteProfile` üzerinden giriyor
    # (geri bildirim spec §5.1). Ücret kesiminden SONRA: kredi akışının sırası
    # değişmiyor.
    avoided = await feedback.avoided_artists(user.id)

    try:
        llm_v2_ready = settings.playlist_engine == "llm_v2" and picker is not None
        if llm_v2_ready or (settings.playlist_engine == "llm" and generator is not None):
            # Intent yorumlayıcısı bu yolda çağrılmıyor: `PromptIntent`'in tek müşterisi
            # skorlamaydı (spec §2). Üretmek 3-4 sn ve bir çağrı bedeli, karşılığı yok.
            intent = None
        else:
            if settings.playlist_engine == "llm_v2" and picker is None:
                logger.warning(
                    "PLAYLIST_ENGINE=llm_v2 ama OpenAI anahtarı yok: skorlama motoruna düşülüyor"
                )
            if settings.playlist_engine == "llm" and generator is None:
                # Sessiz düşüş: anahtar yokken `get_playlist_generator` None döner ve
                # endpoint fark ettirmeden skorlama motoruna (bu dalın var oluş sebebi
                # onu kurtarmamak) düşer. Canlıdaki semptom teşhis edilemez bir "playlist'ler
                # yine kötüleşti" olur (final inceleme Bulgu 4).
                logger.warning(
                    "PLAYLIST_ENGINE=llm ama OpenAI anahtarı yok: skorlama motoruna düşülüyor"
                )
            if interpreter is None:
                # Anahtarsız kurulum: dev akışı LLM'siz de çalışır (Faz 1'den beri süren ilke).
                intent = fallback_intent(playlist_length)
            else:
                intent = await interpreter.interpret(prompt, playlist_length=playlist_length)

        catalog = SpotifyCatalogProvider(access_token, prefer_ipv4=settings.prefer_ipv4_egress)
        if intent is None:
            try:
                if llm_v2_ready:
                    # V2: parça çözümleyicisi YOK. Havuz katalogtan okunuyor, uydurma
                    # parça adı diye bir kategori kalmıyor (V2 spec §7 düzeltmesi).
                    assert picker is not None
                    # --- Pass 0: isteğin tanıdıklık talebi (spec 2026-08-30) ------
                    #
                    # Hız sınırı ve kredi bloğunun ARDINDA: reddedilecek bir istek
                    # için LLM çağrısı yapmak, 429 yiyen istemcinin faturayı
                    # kabartması demekti.
                    #
                    # Okuma pass 1'den ÖNCE koşmak zorunda: `familiar_artists`
                    # pass 1'in istemini KURARKEN biliniyor olmalı (`_familiar_rule`
                    # çapa listesini baştan kapatıyor). Sonradan sorup çapaları
                    # budamak, modelin profili davet eden bir istemle seçtiği
                    # listeyi kırpmak olurdu.
                    familiarity: FamiliarityResult | None = None
                    if familiarity_reader is not None:
                        familiarity = await familiarity_reader.read(prompt)
                        steering = for_familiarity(familiarity.read)
                    result = await run_llm_pipeline_v2(
                        picker,
                        catalog,
                        curator or _NoCurator(),
                        prompt=prompt,
                        profile=replace(build_taste_profile(stored), avoided_artists=avoided),
                        cache=artist_cache,
                        steering=steering,
                        auditor=auditor,
                        # 2026-08-29'da eklendi. Öncesinde `target` HİÇ
                        # geçilmiyordu: `GenerationCreate.playlist_length` 10-50
                        # arasını kabul ediyor, MVP §6.4 bunu "kısa/uzun" hızlı
                        # kontrolü olarak sayıyor, ama canlı motor her zaman
                        # 25 üretiyordu. Sessiz yok sayma -- 40 isteyen kullanıcı
                        # neden 25 aldığını hiçbir yerde göremiyordu.
                        target=playlist_length,
                        familiarity=familiarity,
                    )
                else:
                    # `generator is not None` yukarıdaki dallanmanın değişmezi: `intent`
                    # yalnızca o kontrol geçtiğinde None kalıyor.
                    assert generator is not None
                    result = await run_llm_pipeline(
                        generator,
                        TrackResolver(catalog, matches),
                        catalog,
                        prompt=prompt,
                        profile=replace(build_taste_profile(stored), avoided_artists=avoided),
                        # V2 ile aynı düzeltme: bu yol da `playlist_length`i yok
                        # sayıyordu.
                        target=playlist_length,
                    )
            except PlaylistGenerationFailed as exc:
                # Boş playlist döndürmek sessiz başarısızlık olurdu; hata görünür olmalı.
                raise AppError(
                    status.HTTP_502_BAD_GATEWAY,
                    Msg.GENERATION_FAILED,
                ) from exc
        else:
            # Etiket zenginleştirme yalnızca skorlama yoluna özgü: LLM yolu sanatçı
            # etiketlerine hiç bakmıyor (spec §2), burada koşarsa sonucu atılan bir
            # Wikidata ağ turu olurdu (gecikme tavanını boşuna kötüleştirir).
            refs = collect_artist_refs(stored, PROVIDER)
            artist_ids = [ref.provider_artist_id for ref in refs]
            tags_by_artist = await artists_repo.tags_by_provider_id(PROVIDER, artist_ids)
            confidence_by_artist = await artists_repo.confidence_by_provider_id(
                PROVIDER, artist_ids
            )

            # Etiketsiz sanatçıları best-effort tamamla: taze hesapta worker'a yetişme şansı
            # tanımadan üretim yapılırsa prompt'un dokunabileceği etiket kalmıyor (spec §4.4).
            missing = [ref for ref in refs if ref.provider_artist_id not in tags_by_artist]
            if missing and wikidata_lookup is not None:
                resolved = await jit_enrich(missing, artists_repo, lookup=wikidata_lookup)
                if resolved:
                    ids = sorted(resolved)
                    tags_by_artist.update(await artists_repo.tags_by_provider_id(PROVIDER, ids))
                    confidence_by_artist.update(
                        await artists_repo.confidence_by_provider_id(PROVIDER, ids)
                    )

            try:
                result = await run_pipeline(
                    catalog,
                    stored,
                    tags_by_artist,
                    confidence_by_artist,
                    intent,
                    # Profil dışı aday sanatçıların etiketleri küresel cache'ten, orada da
                    # yoksa canlı JIT'le tamamlanır.
                    artists=artists_repo,
                    lookup=wikidata_lookup,
                    provider=PROVIDER,
                )
            except NoListeningData as exc:
                raise AppError(
                    status.HTTP_409_CONFLICT,
                    Msg.GENERATION_NO_LISTENING_DATA,
                ) from exc

        # Hattın topladığı teşhis verisinin tek tüketicisi burası: bütçe tükenmesi, kaynak
        # kırılımı ve kısa liste sebebi loga yazılmazsa "sessizce az aday" canlıda hiçbir
        # sinyal üretmeden aylarca sürebilir. LLM yolunda da aynı sözlük geliyor
        # (istenen/dönen/çözülen/kısa_kaldı/tanıdık/tanıdık_oranı), whitelist ortak.
        logger.info(
            "Üretim tamamlandı: generation_id=%s metadata=%s",
            generation_id,
            _loggable_metadata(result.metadata),
        )

        now = datetime.now(UTC)
        generation = Generation(
            id=generation_id,
            status=GenerationStatus.completed,
            prompt=prompt,
            created_at=now,
            completed_at=now,
            playlist=Playlist(
                # UUID zorunlu: generated_playlists.id bir UUID kolonu. uuid5 deterministik.
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"playlist:{generation_id}")),
                title=prompt[:60],
                description=translate(
                    locale, Msg.SPOTIFY_PLAYLIST_DESCRIPTION, prompt=prompt[:80]
                ),
                items=result.playlist_items,
            ),
            parsed_intent=intent,
            is_stub=False,
            retry_of=retry_of,
            retry_variant=retry_variant,
        )
        # Teşhis sözlüğü loga YAZILDIĞI GİBİ satıra da yazılıyor (2026-09-03).
        # Yalnızca loglamak, sebep kodlarını üretimin koşullarıyla eşleştirmeyi
        # imkânsız kılıyordu: "wrong_track oranı yüksek `dolgu`lu üretimlerde mi
        # yükseliyor" sorusu grep'le cevaplanamaz. Whitelist AYNI — satıra da
        # yalnızca loglanabilir alanlar giriyor, ham sözlük değil.
        created = await generations.create(user.id, generation, _loggable_metadata(result.metadata))
    except BaseException:
        # `Exception` değil `BaseException`: `asyncio.CancelledError` dahil hiçbir
        # hata krediyi yakmamalı. Kontrolör düzeltmesi -- asıl tetikleyici bir HTTP
        # istemcisinin bağlantıyı kesmesi DEĞİL (uvicorn'da bir handler `Request.
        # receive()`'i awaitlemediği sürece disconnect'i hiç görmez, bu handler
        # görmüyor, ve `app/main.py`'de bir timeout middleware'i yok): gerçek
        # tetikleyici graceful shutdown (SIGTERM, worker restart/deploy) -- süreç
        # kapanırken bekleyen task'lar iptal edilir ve o an tam ortasında olan bir
        # üretim krediyi yakmış kalmamalı.
        if spent_from is not None:
            # `asyncio.shield`: bu handler'ın kendisi İKİNCİ bir iptalle karşılaşırsa
            # (aynı graceful shutdown'ın bir sonraki turu) `refund` çağrısı yarım
            # kesilmemeli -- tam da bu handler'ın önlemeye çalıştığı "kredi yanık
            # kaldı" durumunu bu kez iade sırasında yeniden üretirdi. `shield`
            # dıştaki iptali refund'a YANSITMAZ, refund arka planda tamamlanana
            # kadar sürer.
            #
            # NOT (kontrolör bulgusu C, bilerek düzeltilmedi -- bu tur bunu kabul
            # etti): bu ikinci iptal `await asyncio.shield(...)`e bir
            # `CancelledError` olarak geri döner ve aşağıdaki `except BaseException`
            # onu YUTAR -- ama `shield`lenen `refund` task'ı burada `await`
            # EDİLMEDEN arka planda bırakılmış olur. `SqlCreditRepository` altında
            # bu task'ın kullandığı istek-kapsamlı `AsyncSession` tam o sırada
            # (endpoint fonksiyonu dönüp `Depends` context manager'ı kapanınca)
            # elinin altından kapatılabilir. Yani bu ikinci-iptal yolunda "kredi
            # her zaman yanar" durumu "genelde iade edilir"e düşer -- "garanti
            # edilir"e DEĞİL. Gerçek bir garanti, iade işini isteğin ömründen
            # bağımsız bir arka plan kuyruğuna taşımayı gerektirir; bu round'da
            # kapsam dışı bırakıldı.
            #
            # `except BaseException` (refund'ın kendisi için): iadenin BAŞARISIZ
            # olması (veya ikinci iptalin `shield`in dışına sızması) orijinal
            # hatanın yerine geçmemeli -- kullanıcı asıl 502/409/vb'yi görmeli,
            # iade başarısızlığı sessizce yutulup loglanmalı. Aksi hâlde çağıran
            # hem playlist'i alamaz hem de neden alamadığını hiç öğrenemez.
            try:
                await asyncio.shield(
                    credits.refund(user.id, generation_id=generation_id, bucket=spent_from)
                )
            except BaseException:
                logger.exception(
                    "Kredi iadesi başarısız: generation_id=%s user_id=%s -- kredi yanık "
                    "kalmış olabilir, elle incelenmeli",
                    generation_id,
                    user.id,
                )
        raise

    if spent_from is not None:
        # `settle` bilerek `try/except` İÇİNDE: bu satıra gelindiğinde üretim
        # kaydı (`generations.create`) ZATEN COMMIT EDİLMİŞ ve playlist
        # kullanıcının arşivinde duruyor. `settle` ayrı bir session/transaction
        # kullanıyor -- yani üretim kaydıyla aynı transaction'da DEĞİL, ve o
        # pencere kabul edilmiş bir açık uç (tasarım notu §4.1 buna göre
        # düzeltildi). Kabul EDİLMEYEN şey, hatanın isteği düşürmesiydi: sarmasız
        # hâlde bu istisna yukarıdaki `except BaseException`in DIŞINDA kalıyordu,
        # yani ne iade ne log çalışıyor, istemci teslim edilmiş bir playlist için
        # 500 alıyor ve on dakika sonra bayat onarım bu çıplak `spend` satırını
        # (ölmüş bir süreçten ayırt edilemez) iade edip üretimi BEDAVAYA
        # çeviriyordu.
        #
        # TELAFİ DENENMİYOR (ne yeniden deneme ne iade): `settle` yalnızca bir
        # denetim kaydı, bakiyeyi değiştirmiyor (`delta=0`). Buradaki tek doğru
        # davranış hatayı GÜRÜLTÜLÜ loglayıp 201'i teslim etmek; elle inceleme
        # için gereken her şey logda.
        #
        # `Exception`, `BaseException` DEĞİL: `CancelledError` bir "settle
        # hatası" değil, isteğin kendisinin iptali (graceful shutdown). Onu yutup
        # 201 döndürmek kapanışı geciktirir ve zaten teslim edilemeyecek bir
        # yanıtı teslim edilmiş gibi gösterir.
        try:
            await credits.settle(user.id, generation_id=generation_id, bucket=spent_from)
        except Exception:
            logger.exception(
                "Kredi settle satırı yazılamadı: generation_id=%s user_id=%s bucket=%s -- "
                "playlist teslim edildi, harcama ledger'da AÇIK kaldı; 10 dakika sonra "
                "bayat onarım bunu iade eder ve üretim bedavaya gelir, elle incelenmeli",
                generation_id,
                user.id,
                spent_from.value,
            )
    return created


@router.post("", response_model=Generation, status_code=status.HTTP_201_CREATED)
async def create_generation(
    payload: GenerationCreate,
    user: CurrentUser,
    generations: GenerationRepoDep,
    interpreter: PromptInterpreterDep,
    generator: PlaylistGeneratorDep,
    picker: ArtistPickerDep,
    curator: PlaylistCuratorDep,
    auditor: SelectionAuditorDep,
    familiarity_reader: FamiliarityReaderDep,
    artist_cache: ArtistTrackCacheDep,
    tokens: SpotifyTokenManagerDep,
    snapshots: ListeningSnapshotRepoDep,
    artists_repo: ArtistMetadataRepoDep,
    settings: SettingsDep,
    wikidata_lookup: WikidataLookupDep,
    matches: CatalogMatchRepoDep,
    credits: CreditServiceDep,
    feedback: FeedbackRepoDep,
    locale: LocaleDep,
    # `min_length=1`: boş `Idempotency-Key:` başlığı normal bir değer gibi
    # bağlanırdı -- her zaman boş gönderen bir istemci sonsuza kadar aynı
    # üretimi "replay" ederdi (kontrolör bulgusu B). `max_length=128`: sütunun
    # genişliği (`credit_ledger.idempotency_key`, `String(128)`); daha uzunu
    # sessizce kırpılıp başka bir isteğin anahtarıyla çakışabilirdi. İkisi de
    # FastAPI/pydantic tarafından otomatik 422'ye çevriliyor.
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)
    ] = None,
) -> Generation:
    return await _run_generation(
        prompt=payload.prompt,
        playlist_length=payload.playlist_length,
        user=user,
        generations=generations,
        interpreter=interpreter,
        generator=generator,
        picker=picker,
        curator=curator,
        auditor=auditor,
        artist_cache=artist_cache,
        tokens=tokens,
        snapshots=snapshots,
        artists_repo=artists_repo,
        settings=settings,
        wikidata_lookup=wikidata_lookup,
        matches=matches,
        credits=credits,
        feedback=feedback,
        idempotency_key=idempotency_key,
        locale=locale,
        # Yalnızca BU uçtan geçiyor: yeniden üretimde kolu kullanıcının düğmesi
        # seçiyor, promptu yeniden okumak o kararı ezerdi (`_run_generation` notu).
        familiarity_reader=familiarity_reader,
    )


@router.post(
    "/{generation_id}/retry",
    response_model=Generation,
    status_code=status.HTTP_201_CREATED,
)
async def retry_generation(
    generation_id: str,
    payload: GenerationRetry,
    user: CurrentUser,
    generations: GenerationRepoDep,
    interpreter: PromptInterpreterDep,
    generator: PlaylistGeneratorDep,
    picker: ArtistPickerDep,
    curator: PlaylistCuratorDep,
    auditor: SelectionAuditorDep,
    artist_cache: ArtistTrackCacheDep,
    tokens: SpotifyTokenManagerDep,
    snapshots: ListeningSnapshotRepoDep,
    artists_repo: ArtistMetadataRepoDep,
    settings: SettingsDep,
    wikidata_lookup: WikidataLookupDep,
    matches: CatalogMatchRepoDep,
    credits: CreditServiceDep,
    feedback: FeedbackRepoDep,
    locale: LocaleDep,
) -> Generation:
    """Aynı promptu bir varyantla yeniden üretir (MVP §4.5, spec 2026-08-29).

    YENİ bir üretim yaratıyor, kaynağı DEĞİŞTİRMİYOR: eski liste arşivde kalıyor
    ve kullanıcı ikisini karşılaştırabiliyor. Yerine yazmak, beğenilmiş bir
    listeyi geri alınamaz biçimde yok etme riski olurdu.

    `Idempotency-Key` KABUL EDİLMİYOR (`idempotency_key=None`): mobil istemci bu
    başlığı zaten hiç göndermiyor ve anahtarın yeniden üretimdeki doğru
    davranışı ("aynı anahtar + farklı varyant" ne demek?) tanımlanmış değil.
    Tanımsız bir semantiği para yolunda desteklemektense kabul etmemek doğru.
    """
    source = await generations.get(user.id, generation_id)
    if source is None:
        # Kayıt yok ile başkasının kaydı AYNI 404: varlık sızdırılmaz
        # (GET/DELETE ile aynı ilke).
        raise AppError(status.HTTP_404_NOT_FOUND, Msg.GENERATION_NOT_FOUND)

    # `GenerationRetry` tam olarak birinin dolu olmasını garanti ediyor.
    steering = (
        for_variant(payload.variant)
        if payload.variant is not None
        else for_note(payload.note or "")
    )
    if source.playlist is not None:
        # Kaynak listenin şarkıları havuzdan düşüyor: yeniden üretimin tek sert
        # değişiklik garantisi bu (spec §3.3).
        steering = steering.with_excluded(excluded_song_keys(source.playlist.items))
        # Uzunluk kaynaktan devralınıyor; kullanıcı 40'lık bir liste ürettiyse
        # varyantı 25'e düşürmek sessiz bir sürpriz olurdu. Kırpma şemanın
        # sınırlarına: eski bir kayıt aralık dışı kalmış olabilir.
        length = min(50, max(10, len(source.playlist.items)))
    else:
        # Playlist'siz üretim (eski/başarısız kayıt): dışlayacak şarkı yok.
        length = 25

    return await _run_generation(
        prompt=source.prompt,
        playlist_length=length,
        steering=steering,
        retry_of=source.id,
        retry_variant=payload.variant,
        user=user,
        generations=generations,
        interpreter=interpreter,
        generator=generator,
        picker=picker,
        curator=curator,
        auditor=auditor,
        artist_cache=artist_cache,
        tokens=tokens,
        snapshots=snapshots,
        artists_repo=artists_repo,
        settings=settings,
        wikidata_lookup=wikidata_lookup,
        matches=matches,
        credits=credits,
        feedback=feedback,
        idempotency_key=None,
        locale=locale,
    )


@router.get("", response_model=list[Generation])
async def list_generations(user: CurrentUser, generations: GenerationRepoDep) -> list[Generation]:
    return await generations.list_for_user(user.id)


@router.get("/{generation_id}", response_model=Generation)
async def get_generation(
    generation_id: str, user: CurrentUser, generations: GenerationRepoDep
) -> Generation:
    generation = await generations.get(user.id, generation_id)
    if generation is None:
        raise AppError(status.HTTP_404_NOT_FOUND, Msg.GENERATION_NOT_FOUND)
    return generation


@router.delete("/{generation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_generation(
    generation_id: str, user: CurrentUser, generations: GenerationRepoDep
) -> None:
    """Üretimi geçmişten siler; Spotify'a aktarılmış kopyaya dokunmaz (spec 2026-08-15).

    Kayıt yok ile başkasının kaydı aynı 404: varlık sızdırılmaz (GET ile aynı ilke).
    """
    if not await generations.delete(user.id, generation_id):
        raise AppError(status.HTTP_404_NOT_FOUND, Msg.GENERATION_NOT_FOUND)
