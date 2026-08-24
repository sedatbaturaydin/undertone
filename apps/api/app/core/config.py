"""Uygulama yapılandırması.

Tüm ayarlar environment / .env üzerinden okunur. Hiçbir dış servis anahtarı zorunlu
değildir; anahtarlar gelene kadar uygulama development modunda stub davranışıyla boot
eder. Bkz. docs/TECH_STACK.md §14 (secret'lar client'a yazılmaz, yalnızca backend).
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Genel ---
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # --- Supabase / Auth (opsiyonel; yoksa dev-mode auth) ---
    supabase_url: str | None = None
    supabase_anon_key: str | None = None
    supabase_service_role_key: str | None = None
    supabase_jwt_secret: str | None = None

    # --- Spotify (opsiyonel; Faz 2) ---
    spotify_client_id: str | None = None
    spotify_client_secret: str | None = None
    # Mobil, platformuna göre farklı redirect_uri kullanıyor (web'de loopback adresi,
    # native'de custom scheme). Backend, callback'te gelen değeri bu listeye karşı
    # doğrular — code'un başka bir istemciye yönlendirilmesine karşı ikinci savunma.
    spotify_redirect_uris: list[str] = Field(default_factory=list)

    # --- LLM (Faz 3: prompt analizi) ---
    llm_provider: str = "openai"
    llm_model: str | None = None
    openai_api_key: str | None = None

    # --- JIT zenginleştirme (spec 2026-08-15 §4.4) ---
    # Test suite'i conftest'te kapatır: ağa sessizce çıkan test olmasın.
    jit_enrichment_enabled: bool = True

    # --- Metadata sağlayıcıları (Faz 2C) ---
    # Last.fm artık kullanılmıyor: verisi yalnızca ticari olmayan kullanıma açık
    # (bkz. docs/superpowers/specs/2026-08-03-faz2c-metadata-enrichment-design.md §3.1).
    # Yerine MusicBrainz core + Wikidata geldi; ikisi de CC0 ve anahtar istemiyor.
    # MusicBrainz yalnızca User-Agent'ta tanımlanabilir bir iletişim adresi bekliyor;
    # bu boşsa zenginleştirme işçisi hiç başlamaz.
    musicbrainz_contact_email: str | None = None
    metadata_worker_enabled: bool = True
    # Wikidata batch SPARQL'inin tur boyutu; MusicBrainz 1 istek/sn olduğu için tur
    # süresini o belirliyor, bu değer yalnızca kaç sanatçının tek sorguda sorulacağı.
    metadata_batch_size: int = 25

    # --- Wikidata süpürmesi (spec 2026-08-15 §4.6) ---
    # Varsayılan KAPALI: WDQS agresif limitleyebiliyor (canlı ölçüm 2026-08-15);
    # ilk koşu gözetimli yapılıp ölçülecek, production'a bilinçli açılır.
    wikidata_sweep_enabled: bool = False
    wikidata_sweep_interval_days: int = 7
    wikidata_sweep_query_interval_seconds: float = 10.0
    wikidata_sweep_max_artists: int = 500_000

    # --- LLM sanatçı betimlemesi (spec: llm-sanatci-betimlemesi) ---
    # Varsayılan KAPALI: OpenAI çağrısı maliyetli, önce ölçülüp bilinçli açılır.
    llm_describe_enabled: bool = False
    llm_describe_batch_size: int = 20
    llm_describe_daily_limit: int = 2000
    llm_describe_min_distinct_tags: int = 3
    # Devre kesici (spec: llm-sanatci-betimlemesi son inceleme §Fix 1): günlük tavan
    # yalnızca DAMGALANAN hedefleri sayar, ÇAĞRILANI değil — model sistematik olarak
    # kimseyi damgalamazsa tavan hiç dolmaz. Ardışık bu kadar verimsiz turdan sonra
    # betimleme durur, soğuma süresi dolunca tek bir deneme daha yapılır.
    llm_describe_max_idle_rounds: int = 3
    llm_describe_cooldown_seconds: float = 900.0

    # --- Playlist üretim motoru (spec 2026-08-22 §8, V2 spec 2026-08-23 §11) ---
    # "llm": V1 — playlist'i tek LLM çağrısı üretir, parça adları Spotify'da aranır.
    # "llm_v2": V2 — LLM sanatçı seçer, parçalar katalogtan okunur, LLM kürasyon yapar.
    #   Uydurma parça adı sorununu inşa gereği kapatıyor (V2 spec §13.2 ölçümü:
    #   V1 istemi keşfe itildiğinde çözülmezlik %60'a çıkıyor).
    # "scoring": eski skorlama motoru. Geri dönüş yolu; motor silinmedi.
    # `Literal`: `str` iken "LLM" (büyük harf) ya da bir yazım hatası sessizce
    # `scoring`e düşüyordu (final inceleme Bulgu 5) — artık boot anında pydantic
    # reddediyor.
    # Varsayılan `llm_v2`: Faz 2 turu (V2 spec §13.3) her metrikte V1'i geçti —
    # çözülmezlik %60 -> %0, tanıdıklık 0,09 -> 0,20 (hedef bandı), tekil sanatçı
    # 12 -> 19. `llm` geri dönüş yolu olarak duruyor ama V2 istemiyle birlikte
    # 4-19 parçalık listeler üretiyor; tek başına seçilmemeli.
    playlist_engine: Literal["llm", "llm_v2", "scoring"] = "llm_v2"

    # --- Kredi sistemi (spec 2026-08-24) ---
    # Kaçış kapısı: bu özellik hatalı davranırsa BÜTÜN kullanıcıları üründen
    # kilitler. `false` iken ledger yine yazılır, yalnızca 402 atılmaz — yani
    # kapatmak veriyi bozmuyor. Global; kullanıcı bazlı muafiyet bilinçli olarak
    # YOK (production'a sızan bedava kredi kod yolu olmasın, spec §6.2).
    credits_enforced: bool = True
    credits_welcome_amount: int = 15
    credits_monthly_amount: int = 10

    # --- Altyapı (opsiyonel) ---
    # Bazı Windows/DNS yapılandırmalarında AF_UNSPEC çözümlemesi AAAA sorgusu zaman
    # aşımına uğrayana kadar (~12 sn) bekliyor ve her dış servis çağrısı bu kadar
    # gecikiyor. Bu açıkken giden HTTP bağlantıları IPv4'e sabitlenir. Production'da
    # kapalı olmalı; orada çözümleme normal çalışıyor ve IPv6 gerekebilir.
    prefer_ipv4_egress: bool = False
    database_url: str | None = None
    token_encryption_key: str | None = None
    sentry_dsn: str | None = None

    @property
    def is_dev(self) -> bool:
        return self.app_env.lower() in {"development", "dev", "local", "test"}

    @property
    def has_database(self) -> bool:
        return bool(self.database_url)

    @property
    def has_spotify(self) -> bool:
        return bool(
            self.spotify_client_id and self.spotify_client_secret and self.spotify_redirect_uris
        )

    @property
    def has_token_encryption(self) -> bool:
        return bool(self.token_encryption_key)

    @property
    def supabase_jwks_url(self) -> str | None:
        """Supabase'in asimetrik JWT imzalama anahtarlarının adresi.

        Yeni Supabase projeleri varsayılan olarak ES256 ile imzalar; doğrulama için
        paylaşılan bir secret değil, bu JWKS endpoint'i kullanılır.
        """
        if not self.supabase_url:
            return None
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
