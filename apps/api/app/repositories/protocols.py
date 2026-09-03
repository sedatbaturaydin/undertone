"""Veri erişim arayüzleri.

Endpoint'ler yalnızca bu Protocol'leri bilir, SQLAlchemy'yi bilmez
(bkz. docs/TECH_STACK.md §3.4). İki implementasyon vardır: memory.py ve sql.py.

Sınır tipi olarak şimdilik `app.schemas.generation.Generation` kullanılıyor. Bu, API
modeliyle domain modelini ayırma kuralına (§15.6) geçici bir istisna: Faz 1'de sahte
üretici zaten bu şekli üretiyor ve tek kullanıcısı olan bir domain modeli kopyası
çıkarmak YAGNI olurdu. Faz 4'te gerçek öneri motoru domain modelini getirdiğinde
repository imzaları o modele geçecek.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.schemas.credits import Bucket, LedgerKind
from app.schemas.feedback import (
    FeedbackValue,
    ItemDownReason,
    PlaylistDownReason,
    PlaylistFeedback,
    PlaylistVerdict,
)
from app.schemas.generation import Generation, Playlist
from app.schemas.integration import ProviderConnection
from app.schemas.listening import Snapshot, SnapshotType
from app.schemas.report import ListeningReport
from app.services.catalog.models import CatalogMatch
from app.services.metadata.models import (
    ArtistMetadata,
    ArtistRef,
    CachedArtist,
    DescribeTarget,
    EnrichmentJobRecord,
    ResolvedArtist,
    SweepState,
    Tag,
)
from app.services.music.models import TimeRange


class UserRepository(Protocol):
    async def ensure_user(self, user_id: str, email: str | None) -> None:
        """Kullanıcı kaydını oluşturur veya e-postasını günceller. Idempotent."""
        ...

    async def delete_user(self, user_id: str) -> bool:
        """Kullanıcıyı ve bağlı tüm verisini siler. Kayıt yoksa False döner."""
        ...


class GenerationRepository(Protocol):
    async def create(
        self,
        user_id: str,
        generation: Generation,
        metadata: dict[str, object] | None = None,
    ) -> Generation:
        """`metadata` hattın teşhis sözlüğü; saklanıyor ama DÖNMÜYOR.

        `Generation` şemasında karşılığı YOK ve bilinçli: o şema API yanıtı,
        motorun iç sayaçları ise istemcinin sözleşmesi değil. Ayrı parametre
        olmasının sebebi bu — şemaya alan eklemek onları yanıta sızdırırdı.

        Tüketicisi `scripts/measure_feedback.py`: sebep kodlarını üretimin
        koşullarıyla eşleştiren çapraz tablo (spec 2026-09-03 §7).
        """
        ...

    async def get(self, user_id: str, generation_id: str) -> Generation | None: ...

    async def list_for_user(self, user_id: str) -> list[Generation]:
        """En yeniden eskiye sıralı döner."""
        ...

    async def delete(self, user_id: str, generation_id: str) -> bool:
        """Üretimi ve bağlı playlist'i siler. Kayıt yoksa ya da başkasınınsa False."""
        ...


class StreamingConnectionRepository(Protocol):
    async def upsert(self, user_id: str, connection: ProviderConnection) -> ProviderConnection:
        """Bağlantıyı oluşturur veya günceller.

        Yeniden bağlanmada `disconnected_at` temizlenir; kullanıcı başına sağlayıcı
        başına tek satır tutulur.
        """
        ...

    async def get(self, user_id: str, provider: str) -> ProviderConnection | None:
        """Kopmuş bağlantılar da döner; çağıran `is_active`'e bakar."""
        ...

    async def store_access_token(
        self,
        user_id: str,
        provider: str,
        encrypted_access_token: str,
        expires_at: datetime,
    ) -> None:
        """Yenilenen access token'ı yazar. Refresh token'a dokunmaz."""
        ...

    async def mark_disconnected(self, user_id: str, provider: str) -> bool:
        """`disconnected_at` yazar ve iki token kolonunu da NULL'lar. Kayıt yoksa False."""
        ...


class ListeningSnapshotRepository(Protocol):
    async def replace(self, user_id: str, provider: str, snapshots: list[Snapshot]) -> None:
        """Verilen snapshot'ları yazar; aynı (tip, aralık) anahtarındaki eskileri siler.

        Tek transaction: yarım yazılmış bir profil, hiç yazılmamış olmaktan kötüdür.
        """
        ...

    async def get(
        self,
        user_id: str,
        provider: str,
        snapshot_type: SnapshotType,
        time_range: TimeRange | None,
    ) -> Snapshot | None: ...

    async def last_captured_at(self, user_id: str, provider: str) -> datetime | None:
        """Kullanıcının tüm snapshot'larındaki en büyük captured_at. Kayıt yoksa None."""
        ...


class ArtistMetadataRepository(Protocol):
    """Sanatçı kimliği ve semantik metadata cache'i.

    Sınır tipi olarak API şeması değil `app.services.metadata.models` dataclass'ları
    kullanılıyor: bunlar gerçek domain modelleri, `TECH_STACK §15.6`'nın istediği şey de
    bu. `Generation`'daki geçici istisna buraya taşınmıyor.

    **Bu depo kullanıcı kapsamlı değil.** Metotların hiçbiri `user_id` almıyor çünkü
    sanatçı metadata'sı kullanıcılar arasında paylaşılıyor (spec §5).
    """

    async def known_provider_ids(self, provider: str, provider_artist_ids: list[str]) -> set[str]:
        """Kimliği daha önce denenmiş sağlayıcı id'leri.

        Bulunamamış olanlar da dahil: negatif cache sayesinde aynı sanatçı her senkronda
        yeniden aranmıyor.
        """
        ...

    async def save_identity(self, ref: ArtistRef, resolved: ResolvedArtist) -> None:
        """Kimlik sonucunu yazar veya günceller. Idempotent."""
        ...

    async def save_metadata(self, metadata: ArtistMetadata) -> None:
        """MBID anahtarlı metadata'yı yazar veya günceller. Idempotent."""
        ...

    async def save_identities(self, resolutions: list[tuple[ArtistRef, ResolvedArtist]]) -> None:
        """Toplu kimlik upsert'i — tek round-trip/transaction.

        Satır başına commit (save_identity) toplu akışlarda darboğazdı: JIT 4 sn
        bütçesini yazımda tüketiyor, süpürme dilimi onlarca dakika sürüyordu
        (ölçüm 2026-08-15). Aynı sanatçı listede iki kez varsa son kazanır.
        """
        ...

    async def save_metadata_bulk(self, items: list[ArtistMetadata]) -> None:
        """Toplu metadata upsert'i — tek round-trip/transaction. Aynı MBID'de son kazanır."""
        ...

    async def get_metadata(self, mbid: str) -> ArtistMetadata | None: ...

    async def tags_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[Tag]]:
        """Sağlayıcı sanatçı id'sinden ontology etiketlerine.

        Kimliği çözülmemiş veya metadata'sı henüz yazılmamış id'ler sonuçta yer almaz;
        eksik anahtar "bu sanatçı henüz zenginleştirilmedi" demektir.
        """
        ...

    async def raw_genres_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[str]]:
        """Sağlayıcı sanatçı id'sinden HAM Wikidata türlerine.

        `tags_by_provider_id` ile aynı join, farklı kolon — `confidence_by_provider_id`
        ile aynı gerekçeyle ayrı metot. Fark anlamsal: o metot EŞLENMİŞ ontoloji
        etiketini veriyor (`grindcore` -> `metal`), bu metot kaynaktaki tür adını.
        Aylık rapor spesifik adı gösteriyor; eşlenmiş etiket ekranda künt kalırdı
        (spec 2026-08-30 §6).

        Metadata'sı yazılmamış id'ler sonuçta yer almaz.
        """
        ...

    async def artists_matching_tags(
        self, provider: str, tags: list[str], *, limit: int
    ) -> list[CachedArtist]:
        """Verilen etiketlerden en az birini taşıyan, etiketli cache sanatçıları.

        Benzer-sanatçı aday kaynağının SQL tarafı: duygu/tema süzgeci burada,
        zevk-vektörü sıralaması saf katmanda (`select_similar_seeds`). Sıra
        deterministik (provider_artist_id). `limit` savunma tavanı — popüler bir
        etiket binlerce satır döndürebilir.
        """
        ...

    async def cached_artists_by_name(
        self, provider: str, names: list[str]
    ) -> dict[str, CachedArtist]:
        """Ada göre (büyük/küçük harf duyarsız) etiketli cache sanatçıları.

        Anahtar, İSTENEN ad (çağıranın verdiği biçimiyle); prompt'taki referans
        sanatçıların ("BCNR gibi") vektörlerine ulaşmak için. Etiketsiz sanatçı
        sonuçta yer almaz — referans vektörü kurulamaz.
        """
        ...

    async def confidence_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, float]:
        """Sağlayıcı sanatçı id'sinden metadata confidence'ına.

        `tags_by_provider_id` ile **aynı** join, farklı kolon. Ayrı metot olması kasıtlı:
        birleşik bir dönüş tipi (tag + confidence tuple'ı) iki çağıranı da ilgilenmediği
        veriyi taşımaya zorlardı — `listening.py` yalnızca etiket istiyor.

        Dönen değer `artist_metadata.confidence`, `artist_identities.confidence` DEĞİL:
        motorun ihtiyacı "bu sanatçının etiketleri ne kadar güvenilir", "kimliği ne kadar
        güvenilir" değil. İkincisi zaten birincinin çarpanı (2C `enrichment.py`).

        Metadata'sı yazılmamış id'ler sonuçta yer almaz.
        """
        ...

    async def low_resolution_artists(
        self, *, limit: int, min_distinct: int
    ) -> list[DescribeTarget]:
        """Ayırt edici etiketi `min_distinct`ten az olan, henüz denenmemiş sanatçılar."""
        ...

    async def save_llm_description(
        self, mbid: str, *, tags: list[Tag], descriptors: dict, familiarity: str
    ) -> None:
        """Birleştirilmiş etiketleri ve betimleme izlerini yazar; denendi olarak damgalar."""
        ...

    async def llm_attempts_since(self, moment: datetime) -> int:
        """Günlük tavan için: `moment`tan beri denenmiş sanatçı sayısı."""
        ...


class EnrichmentJobRepository(Protocol):
    """Zenginleştirme kuyruğu (docs/DESIGN_NOTES.md §2.4).

    Kuyruk veritabanında: süreç yeniden başlarsa iş kaybolmuyor ve Redis gerekmiyor.
    """

    async def enqueue(self, refs: list[ArtistRef]) -> int:
        """İş oluşturur, yazılan satır sayısını döner.

        Aynı sanatçı için halihazırda bekleyen/işlenen bir iş varsa yenisi yazılmaz.
        """
        ...

    async def claim(self, limit: int, *, now: datetime | None = None) -> list[EnrichmentJobRecord]:
        """En fazla `limit` işi talep eder ve `running` işaretler.

        SQL implementasyonu `FOR UPDATE SKIP LOCKED` kullanır: birden fazla süreç aynı
        işi almaz.
        """
        ...

    async def complete(self, job_id: str) -> None: ...

    async def reschedule(self, job_id: str, *, delay_seconds: float, error: str) -> None:
        """Geçici hata: deneme sayısını artırır ve işi ileri bir zamana alır."""
        ...

    async def fail(self, job_id: str, error: str) -> None:
        """Kalıcı hata: iş bırakılır, `last_error` saklanır."""
        ...

    async def recover_stale(self, *, older_than_seconds: float, now: datetime | None = None) -> int:
        """Süreç ortasında kalmış `running` işleri `pending`'e döndürür."""
        ...

    async def status_counts(self, provider: str, provider_entity_ids: list[str]) -> dict[str, int]:
        """Verilen sanatçılar için durum → sayı. Sıfır olan durumlar yer almaz."""
        ...


class PlaylistRepository(Protocol):
    """Üretilmiş playlist'e kimliğiyle erişim ve export durumu.

    `GenerationRepository`'den ayrı: o arayüz üretim yaşam döngüsünü (oluştur, listele,
    oku) modelliyor. Sınır tipi olarak yine `app.schemas.generation.Playlist`
    kullanılıyor — bu dosyanın başındaki geçici istisnanın aynısı, Faz 4'te ikisi
    birlikte domain modeline geçecek.
    """

    async def get(self, user_id: str, playlist_id: str) -> Playlist | None:
        """Sahiplik kontrollü okuma. Başkasının playlist'i `None` döner."""
        ...

    async def save_resolutions(self, playlist_id: str, resolutions: dict[int, str]) -> None:
        """`position` → `provider_track_id`. İkinci export anında olsun diye yazılıyor."""
        ...

    async def set_provider_playlist_id(
        self, playlist_id: str, provider_playlist_id: str
    ) -> None: ...


class CatalogMatchRepository(Protocol):
    """Katalog çözümleme cache'i. Kullanıcı kapsamlı **değil**."""

    async def get_many(self, provider: str, lookup_keys: list[str]) -> dict[str, CatalogMatch]:
        """Bulunan anahtarları döndürür; eksik anahtar "hiç denenmemiş" demek.

        Negatif cache satırı da **bulunmuş** sayılır: `provider_track_id is None` olan
        bir `CatalogMatch` döner, çünkü "arandı, çıkmadı" da bir cevap.
        """
        ...

    async def save(self, provider: str, matches: list[CatalogMatch]) -> None:
        """Toplu upsert; `(provider, lookup_key)` çakışmasında satır güncellenir."""
        ...


class SweepStateRepository(Protocol):
    """Wikidata süpürmesinin tek satırlık ilerleme durumu."""

    async def get(self) -> SweepState:
        """Satır yoksa varsayılanla oluşturur ve döndürür."""
        ...

    async def save(self, state: SweepState) -> None:
        """Durumu günceller. Satırın `get()` ile önceden var edilmiş olmasını varsayar;
        satır yoksa sessizce hiçbir şey yazmaz."""
        ...


@dataclass(frozen=True)
class AccountRow:
    user_id: str
    free_balance: int
    paid_balance: int
    period_key: str


@dataclass(frozen=True)
class LedgerEntry:
    user_id: str
    delta: int
    bucket: Bucket
    kind: LedgerKind
    generation_id: str | None = None
    period_key: str | None = None
    idempotency_key: str | None = None
    reason: str | None = None


class CreditRepository(Protocol):
    async def lock_account(self, user_id: str) -> AccountRow | None:
        """Hesabı satır kilidiyle okur (SQL'de `SELECT ... FOR UPDATE`).

        Kilit, çağıranın transaction'ı bitene kadar sürer. Kilitsiz okuma 1 kredili
        kullanıcının paralel isteklerle birden çok üretim almasına izin verir.
        """
        ...

    async def create_account(self, user_id: str, period_key: str) -> AccountRow:
        """Hesabı sıfır bakiyeyle açar ve kilitli döner. Varsa mevcut olanı döner."""
        ...

    async def insert_entry(self, entry: LedgerEntry) -> bool:
        """Ledger satırı yazar. Unique index çakışırsa False döner (satır zaten var)."""
        ...

    async def update_balances(self, user_id: str, *, free: int, paid: int) -> None:
        """Bakiyeleri yazar. Negatifse `ValueError`, hesap yoksa `LookupError`."""
        ...

    async def set_period(self, user_id: str, period_key: str) -> None:
        """Hesabın dönem damgasını günceller. Bakiyeye dokunmaz. Hesap yoksa `LookupError`."""
        ...

    async def stale_spends(self, user_id: str, *, older_than: datetime) -> list[tuple[str, Bucket]]:
        """`settle` ve `refund` satırı olmayan, verilen andan eski `spend`'ler.

        `(generation_id, bucket)` çiftleri döner; iade harcamanın çıktığı kovaya
        geri gitmeli.
        """
        ...

    async def spend_bucket(self, user_id: str, generation_id: str) -> Bucket | None:
        """Verilen `generation_id`nin `spend` satırındaki kova. Satır yoksa `None`.

        Retry idempotency'si için: `insert_entry` bir `spend`i unique index'e
        çarptığı için reddederse (aynı üretim zaten harcanmış), çağıran hangi
        kovanın yakıldığını BURADAN öğrenmeli. Güncel bakiyeden yeniden tahmin
        etmek yanlış: iki çağrı arasında `free_balance` tükenmiş olabilir ve
        aslında `free`den yakılmış bir harcama `paid` olarak raporlanır --
        sonraki bir `refund` o zaman yanlış kovaya kredi yazar.
        """
        ...

    async def generation_id_for_idempotency_key(
        self, user_id: str, idempotency_key: str
    ) -> str | None:
        """`idempotency_key`nin ilk bağlandığı `generation_id` (`spend` satırından).

        Task 7 kontrolör bulgusu 2: `POST /generations` `generation_id`yi HER
        istekte taze üretiyor, yani `spend_bucket(user_id, generation_id)` ile
        aynı üretimin retry'ını yakalayan yol bu endpoint'ten hiç tetiklenmiyor.
        İstemci aynı `Idempotency-Key`'i tekrar gönderdiğinde endpoint bunu
        ANAHTARDAN çözüp orijinal üretimi yeniden ücretlendirmeden/hattı yeniden
        koşturmadan döndürmeli (spec: "aynı anahtarla gelen tekrar isteği yeni
        kredi harcamadan orijinal üretimi döndürür"). Anahtar hiç kullanılmamışsa
        `None`.
        """
        ...

    async def spend_was_refunded(self, user_id: str, generation_id: str) -> bool:
        """Verilen `generation_id`nin `spend` satırı sonradan `refund` edildi mi.

        Task 7 kontrolör bulgusu A: bir `spend`, ya doğrudan `CreditService.refund`
        ile (üretim 502/409/vb ile başarısız oldu) ya da `_repair_stale` ile
        (üretim hiç kapanmadan bayatladı) `refund` satırı alabilir -- ikisi de
        aynı `LedgerKind.refund` kind'ini yazıyor, o yüzden burası ikisini de
        tek sorguyla kapsıyor. Bir `Idempotency-Key` REFUNDED bir `spend`e
        çözülüyorsa bu anahtarın koruyacağı ödenmiş bir sonuç KALMAMIŞTIR --
        endpoint bunu bir replay olarak değil YENİ bir üretim/ücretlendirme
        olarak ele almalı (aksi hâlde `generations.get` `None` döner, ki bu
        `refund` sonrası hep böyledir çünkü üretim hiç `generations.create`'e
        ulaşmadı, ve istemci "silinmiş" denilerek sonsuza dek kilitlenirdi).
        """
        ...

    async def ledger_totals(self, user_id: str) -> tuple[int, int]:
        """`(free_toplam, paid_toplam)` — invariant testi için."""
        ...

    async def commit(self) -> None:
        """Transaction'ı kapatır ve kilidi bırakır."""
        ...

    async def rollback(self) -> None:
        """Transaction'ı geri alır ve kilidi bırakır.

        Hata yolunun `commit` karşılığı: `lock_account`/`create_account` ile
        `commit` arasında bir istisna fırlarsa çağıran bunu çağırmalı, yoksa
        bellek implementasyonunda kilit sonsuza kadar tutulur.
        """
        ...


class FeedbackRepository(Protocol):
    """Playlist ve parça geri bildirimi; hedef başına TEK satır.

    `set_*` çağrıları upsert; `value=None` satırı siler. "Aynı değere tekrar
    dokunma" diye bir kavram YOK: toggle kararı istemcide (spec §3.2), burada
    yazma saf "bu değere ayarla" kalıyor ki ağ tekrarı geri bildirimi sessizce
    silmesin.
    """

    async def get_for_playlist(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        """Sahiplik kontrolü YOK: çağıran playlist'i zaten `PlaylistRepository.get`
        ile okumuş oluyor ve o okuma `user_id` filtreliyor. Yine de sorgu `user_id`
        filtreler -- başkasının işareti sızmamalı."""
        ...

    async def set_playlist(
        self,
        user_id: str,
        playlist_id: str,
        value: PlaylistVerdict | None,
        reason: PlaylistDownReason | None = None,
    ) -> None: ...

    async def set_item(
        self,
        user_id: str,
        playlist_id: str,
        position: int,
        value: FeedbackValue | None,
        artist: tuple[str, str] | None,
        reason: ItemDownReason | None = None,
    ) -> None:
        """`artist` = (normalize anahtar, gösterim adı); yalnızca `less_artist` iken dolu.

        `reason` yalnızca `value="down"` iken dolu olabilir (şemada CHECK).
        Varsayılanı `None`: sebep opsiyonel ve atlama oranının kendisi de veri
        (spec 2026-09-03 §5).

        Gösterim adı da parametre çünkü SQL implementasyonu onu item satırından
        okuyabilirdi ama o zaman iki implementasyon iki ayrı kaynaktan beslenir ve
        davranış eşitliği testi gerçek bir şey kanıtlamaz olurdu. Çağıran zaten
        elinde tutuyor (playlist'i okumuş durumda).

        Olmayan `position` sessizce yok sayılıyor; uç bunu 404'e çeviriyor.
        """
        ...

    async def avoided_artists(self, user_id: str, limit: int = 50) -> list[str]:
        """ "Daha az öner" denen sanatçıların GÖSTERİM adları, en yeniden eskiye.

        Aynı sanatçının birden çok işareti tek ada iniyor (`artist_key` üzerinden).
        İstem bloğuna yazıldığı için normalize anahtar değil okunabilir ad dönüyor
        (spec §3.3).
        """
        ...


@dataclass(frozen=True)
class StoredReport:
    """Saklanan rapor ve dayandığı pencerenin izi (spec 2026-08-30 §5).

    İz raporun İÇİNDE değil YANINDA: `ListeningReport` kullanıcıya giden gövde
    ve iz onun bir parçası değil — istemcinin görmesi gereken bir şey değil,
    sunucunun yeniden üretim kararı.
    """

    fingerprint: str
    report: ListeningReport


class ListeningReportRepository(Protocol):
    async def get(self, user_id: str) -> StoredReport | None:
        """Kullanıcının saklanan raporu; hiç üretilmediyse None."""
        ...

    async def save(self, user_id: str, fingerprint: str, report: ListeningReport) -> None:
        """Raporu yazar ya da ÜZERİNE yazar — kullanıcı başına tek satır (§5)."""
        ...
