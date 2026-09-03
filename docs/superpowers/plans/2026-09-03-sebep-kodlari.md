# Geri bildirim sebep kodları — uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `down` geri bildirimine opsiyonel bir sebep kodu eklemek, böylece bir
parçanın neden beğenilmediği hattın hangi katmanına işaret ettiği ölçülebilsin.

**Architecture:** `user_feedback` tablosuna nullable `reason` kolonu + iki CHECK.
API'de opsiyonel alan, iki ayrı `Literal` (item beş kod, playlist dört). Mobilde
aynı `Modal` içinde ikinci adım. Motor sebepleri OKUMUYOR — bu iş bir ölçüm
aleti; kapanışı `scripts/measure_feedback.py`.

**Tech Stack:** FastAPI + pydantic v2, SQLAlchemy 2 (async) + Alembic, Postgres
(Supabase), React Native / Expo Router + React Query.

**Spec:** `docs/superpowers/specs/2026-09-03-sebep-kodlari-design.md`

## Global Constraints

- **Motor sebepleri okumaz.** Hiçbir task `services/generation/` altına
  dokunmuyor. `TasteProfile`, pass 1 istemi ve kota merdiveni bu işte değişmez.
- **Kod seti değişmez:** `wrong_stance`, `wrong_track`, `too_familiar`,
  `too_random`, `not_for_me`. Playlist düzeyi bu setin `wrong_track` hariç hâli.
- **Arayüz etiketleri** (birebir, küçük harf): `isteğime uymadı`,
  `sanatçı doğru, şarkı yanlış`, `bunu zaten dinliyorum`, `alakasız geldi`,
  `sadece sevmedim`, `sebep belirtmeden geç`.
- **Toggle istemcide.** PUT saf "bu değere ayarla"; `value=None` siler. Hiçbir
  task sunucuya toggle koymaz.
- **Mobilde test altyapısı yok** (proje kararı). Mobil task'ların doğrulaması
  `npx tsc --noEmit` + `npx eslint` + elle.
- **Mobil ekran/bileşen dosyalarında hex renk YOK**; renkler `src/theme/tokens.ts`.
- Backend komutları `apps/api` içinden: `uv run pytest`, `uv run ruff`.
- SQL entegrasyon testleri `TEST_DATABASE_URL` yoksa ATLANIYOR. Bu makinede
  ayarlı değil; task 3'ün SQL testi yazılır, yerelde `skipped` görünür.

---

### Task 1: Şema ve API sözleşmesi (saf katman)

Ağ yok, DB yok. Sebep kodlarının tipi, hangi ucun hangi kodu kabul ettiği ve
"sebep yalnızca `down` ile gelir" kuralı burada.

**Files:**
- Modify: `apps/api/app/schemas/feedback.py`
- Test: `apps/api/tests/test_feedback_schema.py` (yeni dosya)

**Interfaces:**
- Consumes: yok (ilk task)
- Produces:
  - `ItemDownReason = Literal["wrong_stance", "wrong_track", "too_familiar", "too_random", "not_for_me"]`
  - `PlaylistDownReason = Literal["wrong_stance", "too_familiar", "too_random", "not_for_me"]`
  - `ItemFeedbackWrite(value: FeedbackValue | None, reason: ItemDownReason | None)`
  - `PlaylistFeedbackWrite(value: PlaylistVerdict | None, reason: PlaylistDownReason | None)`
  - `PlaylistFeedback(playlist, playlist_reason, items, item_reasons)`
  - `ALL_REASONS: tuple[str, ...]` — CHECK ve migration'ın okuduğu tek kaynak

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_feedback_schema.py`:

```python
"""Sebep kodlarının API sözleşmesi (spec 2026-09-03 §5).

Test edilen şey doğrulamanın YERİ: kural pydantic'te duruyor, uçta değil.
Sebep yalnızca `down` ile anlamlı ve yanlış gövde SESSİZCE düşürülmüyor.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.feedback import (
    ALL_REASONS,
    ItemFeedbackWrite,
    PlaylistFeedback,
    PlaylistFeedbackWrite,
)


def test_down_sebebiyle_kabul_ediliyor() -> None:
    write = ItemFeedbackWrite(value="down", reason="wrong_track")

    assert write.reason == "wrong_track"


def test_sebep_OPSIYONEL() -> None:
    """Zorunlu olsaydı kullanıcı ya vazgeçer ya rastgele seçerdi; `down` tek
    başına da sinyal (spec §5)."""
    assert ItemFeedbackWrite(value="down").reason is None


def test_up_ile_sebep_REDDEDILIYOR() -> None:
    with pytest.raises(ValidationError):
        ItemFeedbackWrite(value="up", reason="wrong_track")


def test_less_artist_ile_sebep_REDDEDILIYOR() -> None:
    with pytest.raises(ValidationError):
        ItemFeedbackWrite(value="less_artist", reason="wrong_stance")


def test_KALDIRMA_ile_sebep_REDDEDILIYOR() -> None:
    """Kaldırılan bir geri bildirimin sebebi olamaz."""
    with pytest.raises(ValidationError):
        ItemFeedbackWrite(value=None, reason="not_for_me")


def test_playlist_ucu_wrong_track_KABUL_ETMIYOR() -> None:
    """Bir liste için "sanatçı doğru, şarkı yanlış" anlamsız (spec §3)."""
    with pytest.raises(ValidationError):
        PlaylistFeedbackWrite(value="down", reason="wrong_track")


def test_playlist_ucu_diger_dort_kodu_kabul_ediyor() -> None:
    for reason in ("wrong_stance", "too_familiar", "too_random", "not_for_me"):
        assert PlaylistFeedbackWrite(value="down", reason=reason).reason == reason


def test_okuma_govdesi_sebepleri_AYRI_sozlukte_tasiyor() -> None:
    """`items` bugün `dict[int, FeedbackValue]` ve arayüz onu doğrudan okuyor;
    değeri nesneye çevirmek üç çağrı yerini ve mobil tipleri değiştirirdi."""
    body = PlaylistFeedback(
        playlist="down",
        playlist_reason="too_random",
        items={3: "down"},
        item_reasons={3: "wrong_track"},
    )

    assert body.items[3] == "down"
    assert body.item_reasons[3] == "wrong_track"


def test_okuma_govdesinin_varsayilani_bos() -> None:
    body = PlaylistFeedback()

    assert body.playlist is None
    assert body.playlist_reason is None
    assert body.items == {}
    assert body.item_reasons == {}


def test_ALL_REASONS_bes_kodu_tasiyor() -> None:
    """Migration ve CHECK bu diziyi okuyor: iki yerde iki liste tutmak birinin
    sessizce eskimesiyle sonuçlanırdı."""
    assert ALL_REASONS == (
        "wrong_stance",
        "wrong_track",
        "too_familiar",
        "too_random",
        "not_for_me",
    )
```

- [ ] **Step 2: Testi koş, kırmızı olduğunu gör**

Run: `uv run pytest tests/test_feedback_schema.py -q`
Expected: FAIL — `ImportError: cannot import name 'ALL_REASONS'`

- [ ] **Step 3: Şemayı yaz**

`apps/api/app/schemas/feedback.py` içine, `PlaylistVerdict` tanımından sonra:

```python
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
```

`typing` importunu genişlet:

```python
from typing import Literal, get_args
```

İki yazma modelini değiştir:

```python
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
```

Doğrulayıcıyı iki modelin ÜSTÜNE ekle:

```python
_ReasonWrite = TypeVar("_ReasonWrite", bound="BaseModel")


def _check_reason(write: _ReasonWrite) -> _ReasonWrite:
    """Sebep yalnızca `down` ile gelir; aksi hâlde 422.

    Sessizce düşürmek bu projenin reddettiği şey: istemci yanlış gövde
    gönderiyorsa bunu ÖĞRENMELİ (spec §5). Kural pydantic'te çünkü iki uç da
    aynı kuralı istiyor ve şemada CHECK olarak zaten ikinci kez duruyor.
    """
    if write.reason is not None and write.value != "down":
        raise ValueError("reason yalnızca value='down' ile gönderilebilir")
    return write
```

Import satırını genişlet:

```python
from typing import Literal, TypeVar, get_args

from pydantic import BaseModel, Field, model_validator
```

Okuma gövdesini genişlet:

```python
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
```

- [ ] **Step 4: Testi koş, yeşil olduğunu gör**

Run: `uv run pytest tests/test_feedback_schema.py -q`
Expected: PASS (11 test)

Sonra takımın tamamı: `uv run pytest -q` → mevcut testler bozulmamalı.

- [ ] **Step 5: Lint + commit**

```bash
uv run ruff format app/schemas/feedback.py tests/test_feedback_schema.py
uv run ruff check app/schemas/feedback.py tests/test_feedback_schema.py
git add apps/api/app/schemas/feedback.py apps/api/tests/test_feedback_schema.py
git commit -m "feat(geri-bildirim): sebep kodu API sozlesmesi

Bes kod, iki ayri Literal (playlist ucu wrong_track kabul etmiyor) ve
'sebep yalnizca down ile' kurali pydantic'te. Yanlis govde sessizce
dusurulmuyor, 422 donuyor."
```

---

### Task 2: ORM modeli ve migration 0015

**Files:**
- Modify: `apps/api/app/models/feedback.py`
- Create: `apps/api/migrations/versions/0015_feedback_reason.py`

**Interfaces:**
- Consumes: `ALL_REASONS` (Task 1)
- Produces: `UserFeedback.reason` (`Mapped[str | None]`), CHECK isimleri
  `reason_valid` ve `reason_only_for_down`

- [ ] **Step 1: Modele kolonu ve iki CHECK'i ekle**

`apps/api/app/models/feedback.py`, `artist_name` kolonundan sonra:

```python
    # `down` satırlarının sebebi (spec 2026-09-03). NULL = kullanıcı sebep
    # belirtmedi; sebep OPSIYONEL ve atlama oranının kendisi de veri.
    #
    # Kod listesi `schemas/feedback.ALL_REASONS`ten geliyor: CHECK metnini elle
    # yazmak, kod seti değişirse sessizce eskiyen ikinci bir liste olurdu.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
```

`__table_args__` içine, mevcut CHECK'lerin ardına:

```python
        # `feedback_type`in TEXT + CHECK deseni: native enum yerine bu, CHECK
        # değiştirmek düz bir işlem (modül notu).
        CheckConstraint(
            "reason IS NULL OR reason IN (" + ", ".join(f"'{r}'" for r in ALL_REASONS) + ")",
            name="reason_valid",
        ),
        # `artist_key_only_for_less_artist`in aynadaki eşi: `down` -> `up`
        # geçişinde bayat sebep kalmasın. Repo silip yeniden yazıyor, ama bu
        # garanti repoda bir hata olsa bile duruyor.
        CheckConstraint(
            "reason IS NULL OR feedback_type = 'down'",
            name="reason_only_for_down",
        ),
```

Import ekle (dosyanın en üstündeki import bloğuna):

```python
from app.schemas.feedback import ALL_REASONS
```

- [ ] **Step 2: Import döngüsü olmadığını doğrula**

Run: `uv run python -c "import app.models.feedback"`
Expected: çıktı yok (başarı). Hata alırsan `ALL_REASONS`i modele elle yazmak
YERINE `app/schemas/feedback.py`den `models`e bağımlılığı kır: sabit listeyi
`app/schemas/feedback.py`de bırak ve modelde `from app.schemas.feedback import
ALL_REASONS` yerine modül seviyesinde lazy import kullan.

- [ ] **Step 3: Migration'ı yaz**

`apps/api/migrations/versions/0015_feedback_reason.py`:

```python
"""feedback reason

Revision ID: 0015
Revises: 0014
Create Date: 2026-09-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0015'
down_revision: str | None = '0014'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `app.schemas.feedback.ALL_REASONS` ile AYNI liste. Migration'lar uygulama
# kodundan import ETMIYOR (uygulanmış bir migration'ın anlamı, kod sonradan
# değişse bile sabit kalmalı); kayma `test_feedback_migration_kod_setiyle_ayni`
# ile yakalanıyor.
_REASONS = ('wrong_stance', 'wrong_track', 'too_familiar', 'too_random', 'not_for_me')


def upgrade() -> None:
    # Nullable: mevcut satırlar sebepsiz kalıyor. Geçmiş `down` işaretleri
    # geriye dönük etiketlenmiyor (spec §9) -- yeni veri baştan toplanacak.
    op.add_column('user_feedback', sa.Column('reason', sa.Text(), nullable=True))
    op.create_check_constraint(
        'reason_valid',
        'user_feedback',
        "reason IS NULL OR reason IN (" + ", ".join(f"'{r}'" for r in _REASONS) + ")",
    )
    op.create_check_constraint(
        'reason_only_for_down',
        'user_feedback',
        "reason IS NULL OR feedback_type = 'down'",
    )


def downgrade() -> None:
    op.drop_constraint('reason_only_for_down', 'user_feedback', type_='check')
    op.drop_constraint('reason_valid', 'user_feedback', type_='check')
    op.drop_column('user_feedback', 'reason')
```

- [ ] **Step 4: Kayma testini yaz ve koş**

`apps/api/tests/test_feedback_schema.py` sonuna:

```python
def test_migration_kod_setiyle_AYNI() -> None:
    """Migration uygulama kodundan import etmiyor (uygulanmış bir migration'ın
    anlamı sabit kalmalı), o yüzden kaymayı test tutuyor."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "migrations/versions/0015_feedback_reason.py"
    spec = importlib.util.spec_from_file_location("m0015", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module._REASONS == ALL_REASONS
```

Run: `uv run pytest tests/test_feedback_schema.py -q`
Expected: PASS (12 test)

- [ ] **Step 5: Dev veritabanına uygula**

```bash
uv run alembic upgrade head
uv run alembic current
```
Expected: `0015 (head)`

- [ ] **Step 6: Lint + commit**

```bash
uv run ruff format app/models/feedback.py migrations/versions/0015_feedback_reason.py tests/test_feedback_schema.py
uv run ruff check app/models/feedback.py migrations/versions/0015_feedback_reason.py
git add apps/api/app/models/feedback.py apps/api/migrations/versions/0015_feedback_reason.py apps/api/tests/test_feedback_schema.py
git commit -m "feat(geri-bildirim): reason kolonu + migration 0015

Nullable kolon + iki CHECK: gecerli kod listesi ve 'yalnizca down ile'.
Ikincisi artist_key_only_for_less_artist'in aynadaki esi -- down -> up
gecisinde bayat sebep kalmasin. Migration uygulama kodundan import
etmiyor; kaymayi test tutuyor."
```

---

### Task 3: Repo katmanı (protokol + iki implementasyon)

**Files:**
- Modify: `apps/api/app/repositories/protocols.py:452-490` (FeedbackRepository)
- Modify: `apps/api/app/repositories/memory.py:877-935` (InMemoryFeedbackRepository)
- Modify: `apps/api/app/repositories/sql.py:1046-1140` (SqlFeedbackRepository)
- Test: `apps/api/tests/test_feedback_service.py` (bellek içi)
- Test: `apps/api/tests/sql/test_feedback_repo.py` (gerçek Postgres)

**Interfaces:**
- Consumes: `PlaylistFeedback`, `ItemDownReason`, `PlaylistDownReason` (Task 1);
  `UserFeedback.reason` (Task 2)
- Produces:
  - `set_playlist(user_id, playlist_id, value, reason=None) -> None`
  - `set_item(user_id, playlist_id, position, value, artist, reason=None) -> None`
  - `get_for_playlist` artık `playlist_reason` ve `item_reasons` dolduruyor

- [ ] **Step 1: Failing test yaz (bellek içi)**

`apps/api/tests/test_feedback_service.py` sonuna:

```python
async def test_sebep_yaziliyor_ve_geri_donuyor() -> None:
    repo = InMemoryFeedbackRepository()

    await repo.set_item("u1", "p1", 3, "down", None, "wrong_track")

    state = await repo.get_for_playlist("u1", "p1")
    assert state.items[3] == "down"
    assert state.item_reasons[3] == "wrong_track"


async def test_sebepsiz_down_sozlukte_YER_TUTMUYOR() -> None:
    """Atlama oranı ölçülebilsin diye NULL, boş string değil."""
    repo = InMemoryFeedbackRepository()

    await repo.set_item("u1", "p1", 3, "down", None, None)

    state = await repo.get_for_playlist("u1", "p1")
    assert state.items[3] == "down"
    assert 3 not in state.item_reasons


async def test_down_dan_up_a_gecis_sebebi_TEMIZLIYOR() -> None:
    """CHECK'in koruduğu şey: bayat sebep kalmamalı."""
    repo = InMemoryFeedbackRepository()
    await repo.set_item("u1", "p1", 3, "down", None, "too_random")

    await repo.set_item("u1", "p1", 3, "up", None, None)

    state = await repo.get_for_playlist("u1", "p1")
    assert state.items[3] == "up"
    assert 3 not in state.item_reasons


async def test_kaldirma_sebebi_de_siliyor() -> None:
    repo = InMemoryFeedbackRepository()
    await repo.set_item("u1", "p1", 3, "down", None, "not_for_me")

    await repo.set_item("u1", "p1", 3, None, None, None)

    state = await repo.get_for_playlist("u1", "p1")
    assert state.items == {}
    assert state.item_reasons == {}


async def test_playlist_duzeyi_sebep_tasiyor() -> None:
    repo = InMemoryFeedbackRepository()

    await repo.set_playlist("u1", "p1", "down", "too_familiar")

    state = await repo.get_for_playlist("u1", "p1")
    assert state.playlist == "down"
    assert state.playlist_reason == "too_familiar"
```

Dosyanın import bloğunda `InMemoryFeedbackRepository` yoksa ekle:

```python
from app.repositories.memory import InMemoryFeedbackRepository
```

- [ ] **Step 2: Testi koş, kırmızı olduğunu gör**

Run: `uv run pytest tests/test_feedback_service.py -q`
Expected: FAIL — `set_item() takes 6 positional arguments but 7 were given`

- [ ] **Step 3: Protokolü genişlet**

`apps/api/app/repositories/protocols.py`, `FeedbackRepository` içinde:

```python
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
```

`set_item`in docstring'ine bir paragraf ekle:

```
        `reason` yalnızca `value="down"` iken dolu olabilir (şemada CHECK).
        Varsayılanı `None`: sebep opsiyonel ve atlama oranının kendisi de veri.
```

Import satırını genişlet:

```python
from app.schemas.feedback import (
    FeedbackValue,
    ItemDownReason,
    PlaylistDownReason,
    PlaylistFeedback,
    PlaylistVerdict,
)
```

- [ ] **Step 4: Bellek içi repoyu genişlet**

`apps/api/app/repositories/memory.py`, `InMemoryFeedbackRepository.__init__`e:

```python
        # Sebepler AYRI sözlükte, değerin yanına demet olarak değil: SQL tarafı
        # da ayrı kolon ve iki implementasyonun şekli aynı kalmalı.
        self._playlist_reasons: dict[tuple[str, str], PlaylistDownReason] = {}
        self._item_reasons: dict[tuple[str, str, int], ItemDownReason] = {}
```

`get_for_playlist`i değiştir:

```python
    async def get_for_playlist(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        items: dict[int, FeedbackValue] = {
            position: value
            for (owner, pid, position), value in self._items.items()
            if owner == user_id and pid == playlist_id
        }
        item_reasons: dict[int, ItemDownReason] = {
            position: reason
            for (owner, pid, position), reason in self._item_reasons.items()
            if owner == user_id and pid == playlist_id
        }
        return PlaylistFeedback(
            playlist=self._playlists.get((user_id, playlist_id)),
            playlist_reason=self._playlist_reasons.get((user_id, playlist_id)),
            items=items,
            item_reasons=item_reasons,
        )
```

`set_playlist`i değiştir:

```python
    async def set_playlist(
        self,
        user_id: str,
        playlist_id: str,
        value: PlaylistVerdict | None,
        reason: PlaylistDownReason | None = None,
    ) -> None:
        key = (user_id, playlist_id)
        # Önce sebebi düş: `down` -> `up` geçişinde bayat sebep kalmasın
        # (SQL'deki `reason_only_for_down` CHECK'inin karşılığı).
        self._playlist_reasons.pop(key, None)
        if value is None:
            self._playlists.pop(key, None)
            return
        self._playlists[key] = value
        if value == "down" and reason is not None:
            self._playlist_reasons[key] = reason
```

`set_item`i değiştir:

```python
    async def set_item(
        self,
        user_id: str,
        playlist_id: str,
        position: int,
        value: FeedbackValue | None,
        artist: tuple[str, str] | None,
        reason: ItemDownReason | None = None,
    ) -> None:
        key = (user_id, playlist_id, position)
        # Önce sil: hedef başına tek satır (SQL'deki kısmi tekil indeksin karşılığı)
        # ve `less_artist` -> `down` geçişinde sanatçı işareti de düşmeli.
        self._items.pop(key, None)
        self._artists.pop(key, None)
        self._item_reasons.pop(key, None)
        if value is None:
            return
        self._items[key] = value
        if value == "less_artist" and artist is not None:
            self._artists[key] = artist
        if value == "down" and reason is not None:
            self._item_reasons[key] = reason
```

Import bloğuna `ItemDownReason`, `PlaylistDownReason` ekle.

- [ ] **Step 5: Bellek içi testleri koş**

Run: `uv run pytest tests/test_feedback_service.py -q`
Expected: PASS

- [ ] **Step 6: SQL repoyu genişlet**

`apps/api/app/repositories/sql.py`, `SqlFeedbackRepository.get_for_playlist`:

```python
    async def get_for_playlist(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        result = await self.session.execute(
            select(
                UserFeedback.feedback_type,
                UserFeedback.reason,
                GeneratedPlaylistItem.position,
            )
            .outerjoin(
                GeneratedPlaylistItem,
                GeneratedPlaylistItem.id == UserFeedback.playlist_item_id,
            )
            .where(
                UserFeedback.user_id == _to_uuid(user_id),
                UserFeedback.playlist_id == _to_uuid(playlist_id),
            )
        )
        playlist: PlaylistVerdict | None = None
        playlist_reason: PlaylistDownReason | None = None
        items: dict[int, FeedbackValue] = {}
        item_reasons: dict[int, ItemDownReason] = {}
        for feedback_type, reason, position in result:
            if position is None:
                playlist = cast(PlaylistVerdict, feedback_type)
                if reason is not None:
                    playlist_reason = cast(PlaylistDownReason, reason)
            else:
                items[position] = cast(FeedbackValue, feedback_type)
                if reason is not None:
                    item_reasons[position] = cast(ItemDownReason, reason)
        return PlaylistFeedback(
            playlist=playlist,
            playlist_reason=playlist_reason,
            items=items,
            item_reasons=item_reasons,
        )
```

`set_playlist`in imzasına `reason` ekle ve `UserFeedback(...)` çağrısına:

```python
                    feedback_type=value,
                    reason=reason if value == "down" else None,
```

`set_item` aynı biçimde:

```python
                    feedback_type=value,
                    artist_key=artist[0] if value == "less_artist" and artist else None,
                    artist_name=artist[1] if value == "less_artist" and artist else None,
                    # `value != "down"` iken None: CHECK aksi hâlde yazmayı
                    # reddederdi ve şema hatası, kullanıcıya 500 olarak dönerdi.
                    reason=reason if value == "down" else None,
```

Import bloğuna `ItemDownReason`, `PlaylistDownReason` ekle.

- [ ] **Step 7: SQL testini yaz**

`apps/api/tests/sql/test_feedback_repo.py` sonuna (mevcut fixture'ları kullanarak,
dosyadaki diğer testlerin desenini birebir izle):

```python
@requires_db
async def test_sebep_gercek_postgreste_yaziliyor(sessionmaker, seeded) -> None:
    async with sessionmaker() as session:
        repo = SqlFeedbackRepository(session)
        await repo.set_item(seeded.user_id, seeded.playlist_id, 1, "down", None, "wrong_track")

    async with sessionmaker() as session:
        state = await SqlFeedbackRepository(session).get_for_playlist(
            seeded.user_id, seeded.playlist_id
        )
    assert state.item_reasons[1] == "wrong_track"


@requires_db
async def test_CHECK_up_ile_sebep_yazmayi_REDDEDIYOR(sessionmaker, seeded) -> None:
    """Bu garanti uygulama kodunda değil ŞEMADA: repo'da bir hata olsa bile
    tutarsız satır oluşmuyor."""
    async with sessionmaker() as session:
        await session.execute(
            text(
                "INSERT INTO user_feedback (id, user_id, playlist_id, feedback_type, reason)"
                " VALUES (:id, :uid, :pid, 'up', 'wrong_stance')"
            ),
            {"id": uuid.uuid4(), "uid": seeded.user_id, "pid": seeded.playlist_id},
        )
        with pytest.raises(IntegrityError):
            await session.commit()


@requires_db
async def test_down_dan_up_a_gecis_sebebi_temizliyor_SQL(sessionmaker, seeded) -> None:
    async with sessionmaker() as session:
        repo = SqlFeedbackRepository(session)
        await repo.set_item(seeded.user_id, seeded.playlist_id, 1, "down", None, "too_random")
        await repo.set_item(seeded.user_id, seeded.playlist_id, 1, "up", None, None)

    async with sessionmaker() as session:
        state = await SqlFeedbackRepository(session).get_for_playlist(
            seeded.user_id, seeded.playlist_id
        )
    assert state.items[1] == "up"
    assert 1 not in state.item_reasons
```

**Not:** `sessionmaker`/`seeded` fixture adları dosyada zaten ne ise onu kullan;
yukarıdaki adlar tahmin. Dosyayı aç, mevcut bir testin ilk üç satırını kopyala.

- [ ] **Step 8: Testleri koş**

Run: `uv run pytest tests/test_feedback_service.py tests/sql/test_feedback_repo.py -q`
Expected: bellek içi testler PASS; SQL testleri `skipped` (`TEST_DATABASE_URL`
yok). Sonra `uv run pytest -q` → tamamı yeşil.

- [ ] **Step 9: Lint + commit**

```bash
uv run ruff format app/repositories/protocols.py app/repositories/memory.py app/repositories/sql.py tests/test_feedback_service.py tests/sql/test_feedback_repo.py
uv run ruff check app/repositories tests
git add apps/api/app/repositories apps/api/tests/test_feedback_service.py apps/api/tests/sql/test_feedback_repo.py
git commit -m "feat(geri-bildirim): sebep repo katmaninda

Protokol + iki implementasyon. Bellek ici repo sebebi ayri sozlukte
tutuyor (SQL'deki ayri kolonun karsiligi) ve down -> up gecisinde
dusuruyor. SQL testi CHECK'i gercek Postgres'e karsi dogruluyor."
```

---

### Task 4: Servis ve uçlar

**Files:**
- Modify: `apps/api/app/services/feedback/service.py`
- Modify: `apps/api/app/api/v1/feedback.py:49-76`
- Test: `apps/api/tests/test_feedback_api.py`

**Interfaces:**
- Consumes: Task 1 şemaları, Task 3 repo imzaları
- Produces:
  - `FeedbackService.set_playlist(user_id, playlist_id, value, reason=None)`
  - `FeedbackService.set_item(user_id, playlist, position, value, reason=None)`

- [ ] **Step 1: Failing test yaz**

`apps/api/tests/test_feedback_api.py` sonuna (dosyadaki mevcut client/auth
fixture desenini birebir izle):

```python
def test_sebep_kaydediliyor_ve_GET_te_donuyor(client, playlist_id) -> None:
    response = client.put(
        f"/api/v1/playlists/{playlist_id}/items/1/feedback",
        json={"value": "down", "reason": "wrong_track"},
    )

    assert response.status_code == 200
    assert response.json()["item_reasons"]["1"] == "wrong_track"

    again = client.get(f"/api/v1/playlists/{playlist_id}/feedback")
    assert again.json()["item_reasons"]["1"] == "wrong_track"


def test_up_ile_sebep_422(client, playlist_id) -> None:
    response = client.put(
        f"/api/v1/playlists/{playlist_id}/items/1/feedback",
        json={"value": "up", "reason": "wrong_track"},
    )

    assert response.status_code == 422


def test_playlist_ucu_wrong_track_422(client, playlist_id) -> None:
    response = client.put(
        f"/api/v1/playlists/{playlist_id}/feedback",
        json={"value": "down", "reason": "wrong_track"},
    )

    assert response.status_code == 422


def test_playlist_duzeyi_sebep_kaydediliyor(client, playlist_id) -> None:
    response = client.put(
        f"/api/v1/playlists/{playlist_id}/feedback",
        json={"value": "down", "reason": "too_familiar"},
    )

    assert response.status_code == 200
    assert response.json()["playlist_reason"] == "too_familiar"


def test_sebepsiz_down_hala_calisiyor(client, playlist_id) -> None:
    """Sebep opsiyonel: eski istemci gövdesi aynen çalışmalı."""
    response = client.put(
        f"/api/v1/playlists/{playlist_id}/items/1/feedback",
        json={"value": "down"},
    )

    assert response.status_code == 200
    assert response.json()["items"]["1"] == "down"
    assert response.json()["item_reasons"] == {}
```

- [ ] **Step 2: Testi koş, kırmızı olduğunu gör**

Run: `uv run pytest tests/test_feedback_api.py -q`
Expected: FAIL — `KeyError: 'item_reasons'` ve 422 beklenen yerde 200

- [ ] **Step 3: Servisi genişlet**

`apps/api/app/services/feedback/service.py`:

```python
    async def set_playlist(
        self,
        user_id: str,
        playlist_id: str,
        value: PlaylistVerdict | None,
        reason: PlaylistDownReason | None = None,
    ) -> PlaylistFeedback:
        await self._repo.set_playlist(user_id, playlist_id, value, reason)
        return await self._repo.get_for_playlist(user_id, playlist_id)

    async def set_item(
        self,
        user_id: str,
        playlist: Playlist,
        position: int,
        value: FeedbackValue | None,
        reason: ItemDownReason | None = None,
    ) -> PlaylistFeedback:
        item = next((i for i in playlist.items if i.position == position), None)
        if item is None:
            raise UnknownPosition(position)
        # `normalize()` seçildi, `name_key()` değil: ikincisi artist|track çifti
        # üretiyor, burada parça alakasız (spec §3.3). Gösterim adı da yazılıyor;
        # istem bloğuna normalize anahtar değil okunabilir ad girmeli.
        artist = (
            (normalize(item.artist_name), item.artist_name) if value == "less_artist" else None
        )
        # `reason` DOĞRULANMIYOR: "yalnızca down ile" kuralı şemada
        # (`_check_reason`) ve tabloda (CHECK) duruyor. Üçüncü bir kopya
        # eklemek, üçünün ayrışabileceği bir yer daha yaratırdı.
        await self._repo.set_item(user_id, playlist.id, position, value, artist, reason)
        return await self._repo.get_for_playlist(user_id, playlist.id)
```

Import satırını genişlet:

```python
from app.schemas.feedback import (
    FeedbackValue,
    ItemDownReason,
    PlaylistDownReason,
    PlaylistFeedback,
    PlaylistVerdict,
)
```

- [ ] **Step 4: Uçları genişlet**

`apps/api/app/api/v1/feedback.py`, iki PUT gövdesinde son satırı değiştir:

```python
    return await FeedbackService(feedback).set_playlist(
        user.id, playlist_id, payload.value, payload.reason
    )
```

```python
        return await FeedbackService(feedback).set_item(
            user.id, playlist, position, payload.value, payload.reason
        )
```

`set_playlist_feedback`in yorumuna bir cümle ekle:

```python
    # Gövde tipi `less_artist`i kabul etmiyor: playlist düzeyinde hangi sanatçı
    # olduğu belli değil. Aynı gerekçeyle `wrong_track` sebebini de kabul
    # etmiyor: bir liste için "sanatçı doğru, şarkı yanlış" anlamsız.
    # 422 pydantic'ten geliyor, şemada da CHECK var.
```

- [ ] **Step 5: Testleri koş**

Run: `uv run pytest tests/test_feedback_api.py -q`
Expected: PASS

Sonra `uv run pytest -q` → tamamı yeşil.

- [ ] **Step 6: Lint + commit**

```bash
uv run ruff format app/services/feedback/service.py app/api/v1/feedback.py tests/test_feedback_api.py
uv run ruff check app/services/feedback app/api/v1/feedback.py tests/test_feedback_api.py
git add apps/api/app/services/feedback/service.py apps/api/app/api/v1/feedback.py apps/api/tests/test_feedback_api.py
git commit -m "feat(geri-bildirim): sebep uclardan gecip GET'te donuyor

Servis sebebi DOGRULAMIYOR: kural semada ve tabloda duruyor, ucuncu bir
kopya ucunun ayrisabilecegi bir yer daha olurdu."
```

---

### Task 5: Mobil — sebep adımı

**Files:**
- Modify: `apps/mobile/src/lib/types.ts:186-196`
- Modify: `apps/mobile/src/lib/api.ts:134-148`
- Modify: `apps/mobile/src/components/TrackFeedbackSheet.tsx`
- Modify: `apps/mobile/src/app/result/[id].tsx:414-425` (sheet bağlantısı)

**Interfaces:**
- Consumes: Task 1'in JSON gövdesi (`reason`, `item_reasons`, `playlist_reason`)
- Produces: `TrackFeedbackSheet` `onSelect(value, reason)` ile çağırıyor

- [ ] **Step 1: Tipleri ekle**

`apps/mobile/src/lib/types.ts`, `PlaylistVerdict`ten sonra:

```typescript
/**
 * `down` sinyalinin sebebi (spec 2026-09-03). Kodlar katman adı değil belirti:
 * kullanıcı hattın katmanlarını bilemez ama "sanatçı doğru şarkı yanlış"
 * diyebilir. Motor bunları OKUMUYOR — bu bir ölçüm alanı.
 */
export type ItemDownReason =
  | 'wrong_stance'
  | 'wrong_track'
  | 'too_familiar'
  | 'too_random'
  | 'not_for_me';
/** Playlist düzeyi = aynı set eksi `wrong_track` (bir liste için anlamsız). */
export type PlaylistDownReason = Exclude<ItemDownReason, 'wrong_track'>;
```

`PlaylistFeedback`i genişlet:

```typescript
export interface PlaylistFeedback {
  playlist: PlaylistVerdict | null;
  playlist_reason: PlaylistDownReason | null;
  /** Anahtar `position` (JSON nesne anahtarı olduğu için string). */
  items: Record<string, FeedbackValue>;
  /** Sebepler ayrı sözlükte: `items` şekli değişmedi, çağrı yerleri de. */
  item_reasons: Record<string, ItemDownReason>;
}
```

- [ ] **Step 2: API istemcisini genişlet**

`apps/mobile/src/lib/api.ts`:

```typescript
  setPlaylistFeedback: (
    playlistId: string,
    value: PlaylistVerdict | null,
    reason?: PlaylistDownReason | null,
  ) =>
    request<PlaylistFeedback>(`/playlists/${playlistId}/feedback`, {
      method: 'PUT',
      // `reason` yalnızca `down` ile gönderiliyor; sunucu aksini 422 ile
      // reddediyor (sessizce düşürmüyor).
      body: JSON.stringify(value === 'down' && reason ? { value, reason } : { value }),
    }),
  setTrackFeedback: (
    playlistId: string,
    position: number,
    value: FeedbackValue | null,
    reason?: ItemDownReason | null,
  ) =>
    request<PlaylistFeedback>(`/playlists/${playlistId}/items/${position}/feedback`, {
      method: 'PUT',
      body: JSON.stringify(value === 'down' && reason ? { value, reason } : { value }),
    }),
```

Import satırına `ItemDownReason`, `PlaylistDownReason` ekle.

- [ ] **Step 3: `TrackFeedbackSheet`e sebep adımını ekle**

`apps/mobile/src/components/TrackFeedbackSheet.tsx`. Modül docstring'ine ekle:

```
 * "beğenmedim" seçilince AYNI `Modal` sebep adımına geçiyor. İç içe `Modal`
 * YOK: bu bileşende zaten bir kez ısırdı (zeminin `accessibilityRole` taşıması
 * RN Web'de iç içe `<button>` üretmiş, Android'de kart `clickable` çıkıp
 * başlıkları yutmuş, dokunuşlar ara sıra hiç kaydedilmemişti). Adım değişimi
 * bileşenin kendi state'i.
```

`OPTIONS`in altına:

```typescript
/**
 * Sebep kodları. Etiketler kodun kendisi kadar sabit: değiştirmek toplanmış
 * veriyi böler (spec §3).
 */
const REASONS: { value: ItemDownReason; label: string }[] = [
  { value: 'wrong_stance', label: 'isteğime uymadı' },
  { value: 'wrong_track', label: 'sanatçı doğru, şarkı yanlış' },
  { value: 'too_familiar', label: 'bunu zaten dinliyorum' },
  { value: 'too_random', label: 'alakasız geldi' },
  { value: 'not_for_me', label: 'sadece sevmedim' },
];

const REASON_LABEL: Record<ItemDownReason, string> = Object.fromEntries(
  REASONS.map((r) => [r.value, r.label]),
) as Record<ItemDownReason, string>;
```

Props'u değiştir:

```typescript
interface TrackFeedbackSheetProps {
  visible: boolean;
  trackName: string;
  artistName: string;
  current: FeedbackValue | null;
  /** Seçili `down`un sebebi; menüde yalnızca GÖSTERİLİYOR. */
  currentReason: ItemDownReason | null;
  onSelect: (value: FeedbackValue | null, reason?: ItemDownReason | null) => void;
  onClose: () => void;
}
```

Bileşenin gövdesine state ve sıfırlama ekle:

```typescript
  // Sebep adımı bileşenin kendi durumu: dışarısı tek bir PUT görüyor.
  const [askReason, setAskReason] = useState(false);

  // Sayfa kapanıp yeniden açıldığında ilk adımdan başlaması gerekiyor;
  // aksi hâlde bir sonraki parçanın menüsü sebep adımında açılırdı.
  useEffect(() => {
    if (!visible) setAskReason(false);
  }, [visible]);
```

Seçenek listesinin `onPress`ini değiştir:

```typescript
                  onPress={() => {
                    // Seçili seçeneğe tekrar dokunmak `null` gönderiyor: toggle
                    // kararı burada, çünkü o an hangi değerin seçili olduğunu
                    // bilen taraf bu. Sunucuda toggle olsaydı PUT idempotent
                    // olmazdı.
                    if (selected) {
                      onSelect(null);
                      return;
                    }
                    // `down` sebebi soruyor; diğer ikisi doğrudan yazıyor.
                    if (option.value === 'down') {
                      setAskReason(true);
                      return;
                    }
                    onSelect(option.value);
                  }}
```

Seçili `down`un sebebini satırda göster: `option.label` yerine

```typescript
                  <Text
                    style={[type.body, { color: selected ? palette.text : palette.textMuted }]}
                  >
                    {selected && option.value === 'down' && currentReason
                      ? `${option.label} · ${REASON_LABEL[currentReason]}`
                      : option.label}
                  </Text>
```

Kartın içeriğini adıma göre değiştir — seçenek listesi + "vazgeç" bloğunu şu
koşulla sar:

```typescript
            {askReason ? (
              <>
                {REASONS.map((reason) => (
                  <Pressable
                    key={reason.value}
                    accessibilityRole="button"
                    style={styles.option}
                    onPress={() => onSelect('down', reason.value)}
                  >
                    <Text style={[type.body, { color: palette.textMuted }]}>{reason.label}</Text>
                  </Pressable>
                ))}
                <Pressable
                  accessibilityRole="button"
                  style={styles.option}
                  onPress={() => onSelect('down', null)}
                >
                  <Text style={[type.small, { color: palette.textFaint }]}>
                    sebep belirtmeden geç
                  </Text>
                </Pressable>
              </>
            ) : (
              <>{/* mevcut OPTIONS.map(...) ve "vazgeç" satırı buraya */}</>
            )}
```

Import satırlarını genişlet:

```typescript
import { useEffect, useState } from 'react';
...
import type { FeedbackValue, ItemDownReason } from '@/lib/types';
```

- [ ] **Step 4: Sonuç ekranını bağla**

`apps/mobile/src/app/result/[id].tsx`. `trackFeedback` mutation'ının girdisine
`reason` ekle (mutation'ın `mutationFn`i `api.setTrackFeedback` çağırıyor;
üçüncü argümanı geçir). Sheet çağrısı:

```typescript
        <TrackFeedbackSheet
          visible
          trackName={sheetTrack.track_name}
          artistName={sheetTrack.artist_name}
          current={feedback.data?.items[String(sheetTrack.position)] ?? null}
          currentReason={feedback.data?.item_reasons[String(sheetTrack.position)] ?? null}
          onSelect={(value, reason) => {
            trackFeedback.mutate({ position: sheetTrack.position, value, reason });
            setSheetPosition(null);
          }}
          onClose={() => setSheetPosition(null)}
        />
```

`onMutate`in iyimser güncellemesi `item_reasons`ı da yazmalı, yoksa satırdaki
sebep bir tur gecikir. `next(previous)` fonksiyonunu bul ve `item_reasons`
sözlüğünü de güncelle.

- [ ] **Step 5: Tip ve lint kontrolü**

```bash
cd apps/mobile
npx tsc --noEmit
npx eslint src
```
Expected: ikisi de çıktısız

- [ ] **Step 6: Emülatörde elle doğrula**

Emülatör kurulumu için `[[android-emulator-kurulumu]]` hafıza notundaki sıra.
Kontrol listesi:

1. Bir listede `⋯` → "beğenmedim" → sebep adımı açılıyor, 5 satır + geç
2. Bir sebep seç → sayfa kapanıyor, satırda `✕` görünüyor
3. `⋯` tekrar aç → "beğenmedim · <sebep>" yazıyor
4. "beğenmedim"e dokun → işaret kalkıyor (toggle bozulmamış)
5. `⋯` → "beğenmedim" → "sebep belirtmeden geç" → işaret var, sebep yok
6. Açık ve koyu temada okunuyor
7. Menüyü arka arkaya iki kez aç-kapa: dokunuşlar kaydediliyor (iç içe
   `<button>` regresyonunun nöbetçisi)

- [ ] **Step 7: Commit**

```bash
git add apps/mobile/src
git commit -m "feat(mobil): geri bildirim sebep adimi

'begenmedim' ayni Modal icinde sebep adimina geciyor -- ic ice Modal YOK,
o desen bu bilesende bir kez isirdi. Toggle sozlesmesi degismedi: secili
down'a tekrar dokunmak hala kaldiriyor, sebep yalnizca gosteriliyor."
```

---

### Task 6: Ölçüm scripti

Bu iş olmadan kodlar yazılıp okunmaz; script kapsamın parçası (spec §7).

**Files:**
- Create: `apps/api/scripts/measure_feedback.py`

**Interfaces:**
- Consumes: `user_feedback.reason` (Task 2), `generations.metadata` (mevcut)
- Produces: yok (uç nokta bir script)

- [ ] **Step 1: Scripti yaz**

`apps/api/scripts/measure_feedback.py`:

```python
"""Sebep kodlarını üretim metadata'sıyla çapraz tablolar.

Çalıştırma:
    PYTHONPATH=. .venv/Scripts/python.exe scripts/measure_feedback.py <user_id>

**Neden var.** Sebep kodları motora bağlı DEĞİL (spec §1): tek tüketicileri
ölçüm. Bu script olmadan kolon write-only olur ve iş hiçbir soruya cevap vermez.

Cevapladığı üç soru (spec §7):
1. `too_familiar` işaretli parçalar hangi `tanidiklik` okumasından geldi?
   `default` çıkıyorsa pass 0 o isteği yanlış okuyor.
2. `wrong_track` oranı yüksek `dolgu`lu üretimlerde daha yüksek mi? Öyleyse
   kota merdiveni kürasyonu gerçekten bozuyor.
3. `too_random` işaretli parçalar `sanatci_baskin > 0` turlarda toplanıyor mu?
   Öyleyse baskın kimlik kademesi sapıyor.

Düz `SELECT` kullanıyor: teşhis aracı, sırf onun için repo protokolüne metot
eklemek fazlalık olurdu. `measure_report.py` ile aynı kabuk.
"""

from __future__ import annotations

import asyncio
import sys
from collections import Counter, defaultdict

from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_sessionmaker

# Geri bildirim satırını üretimin metadata'sına bağlayan sorgu. `playlist_id`
# köprü: `user_feedback.playlist_id` -> `generated_playlists.id` ->
# `generations.playlist_id`.
_SQL = text(
    """
    SELECT f.feedback_type,
           f.reason,
           g.metadata_json ->> 'tanidiklik'      AS tanidiklik,
           (g.metadata_json ->> 'dolgu')::int    AS dolgu,
           (g.metadata_json ->> 'sanatci_baskin')::int AS sanatci_baskin
      FROM user_feedback f
      JOIN generated_playlists p ON p.id = f.playlist_id
      JOIN generations g ON g.playlist_id = p.id
     WHERE f.user_id = :uid
    """
)


async def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print("kullanim: measure_feedback.py <user_id>")
        raise SystemExit(2)
    user_id = args[0]

    sessionmaker = get_sessionmaker()
    if sessionmaker is None:
        print("veritabani yapilandirilmamis (DATABASE_URL yok)")
        raise SystemExit(1)

    get_settings()
    async with sessionmaker() as session:
        rows = list((await session.execute(_SQL, {"uid": user_id})).mappings())

    if not rows:
        print("bu kullanicida geri bildirim yok")
        return

    downs = [r for r in rows if r["feedback_type"] == "down"]
    with_reason = [r for r in downs if r["reason"]]
    print(f"toplam geri bildirim: {len(rows)}  ·  down: {len(downs)}")
    if downs:
        oran = len(with_reason) / len(downs)
        print(f"sebep verilen: {len(with_reason)}/{len(downs)} (%{oran * 100:.0f})")

    print("\n=== sebep dagilimi")
    for reason, count in Counter(r["reason"] for r in with_reason).most_common():
        print(f"  {reason:<14} {count}")

    print("\n=== sebep x tanidiklik (soru 1)")
    cross: dict[str, Counter] = defaultdict(Counter)
    for row in with_reason:
        cross[row["reason"]][row["tanidiklik"] or "?"] += 1
    for reason, counts in cross.items():
        print(f"  {reason:<14} {dict(counts)}")

    print("\n=== sebep x dolgu / sanatci_baskin (soru 2 ve 3)")
    for reason in sorted({r["reason"] for r in with_reason}):
        group = [r for r in with_reason if r["reason"] == reason]
        dolgu = [r["dolgu"] for r in group if r["dolgu"] is not None]
        baskin = [r["sanatci_baskin"] for r in group if r["sanatci_baskin"] is not None]
        dolgu_ort = sum(dolgu) / len(dolgu) if dolgu else 0
        baskinli = sum(1 for b in baskin if b > 0)
        print(
            f"  {reason:<14} n={len(group):<3} dolgu_ort={dolgu_ort:.1f}"
            f"  baskin>0 olan tur: {baskinli}/{len(baskin)}"
        )


if __name__ == "__main__":
    asyncio.run(main())
```

- [ ] **Step 2: Şema adlarını doğrula**

Sorgu üç tablo ve bir JSONB kolon adı varsayıyor. Koşmadan önce doğrula:

```bash
uv run python -c "from app.models.generation import Generation; print([c.name for c in Generation.__table__.columns])"
```

`metadata_json` ya da `playlist_id` farklı adlanmışsa sorguyu düzelt. Aynı
kontrolü `generated_playlists` için de yap.

- [ ] **Step 3: Koş**

```bash
PYTHONPATH=. .venv/Scripts/python.exe scripts/measure_feedback.py 2179e599-4dad-4905-80bf-37012aa161b2
```
Expected: mevcut (sebepsiz) `down` satırları için "sebep verilen: 0/N" —
kolon yeni, geçmiş satırlar geriye dönük etiketlenmiyor (spec §9).

- [ ] **Step 4: Lint + commit**

```bash
uv run ruff format scripts/measure_feedback.py
uv run ruff check scripts/measure_feedback.py
git add apps/api/scripts/measure_feedback.py
git commit -m "feat(olcum): sebep kodlari x uretim metadata capraz tablosu

Bu script olmadan kolon write-only olur. Uc soru: too_familiar hangi
tanidiklik okumasindan geldi, wrong_track yuksek dolguyla mi geliyor,
too_random baskin kimlik turlarinda mi toplaniyor."
```

---

### Task 7: Belge güncellemesi ve kapanış

**Files:**
- Modify: `docs/superpowers/specs/2026-09-03-sebep-kodlari-design.md` (§11)
- Modify: `docs/ONERI_MOTORU_LLM_V2.md` (§11 açık işler)

- [ ] **Step 1: Spec §11'i ölçülenle doldur**

Uygulama sonrası bölümüne: ilk sebep dağılımı (yeni veri yoksa "henüz veri yok"
ve nedenini yaz), atlama oranı, ve emülatörde doğrulanan akış. `DENENMEDİ:`
işaretlerini dürüstçe koy.

- [ ] **Step 2: V2 belgesinin açık iş maddesini güncelle**

`docs/ONERI_MOTORU_LLM_V2.md` §11'deki "Hiçbir liste dinlenmedi" maddesinde
sebep kodlarının artık VAR olduğunu, eksik olanın veri olduğunu yaz.

- [ ] **Step 3: Commit + main'e merge**

```bash
git add docs
git commit -m "docs: sebep kodlari uygulandi, olculenler yazildi"
git checkout main
git merge --no-ff feat/sebep-kodlari -m "merge: geri bildirim sebep kodlari"
git push origin main
git branch -d feat/sebep-kodlari
```

---

## Self-review notları

**Spec kapsaması:** §1 (motor okumaz) → Global Constraints + Task 4'ün
yorumu · §2-3 (kod seti) → Task 1 · §4 (migration) → Task 2 · §5 (API) →
Task 1 + 4 · §6 (mobil) → Task 5 · §7 (ölçüm) → Task 6 · §8 (test) → her
task'ın kendi adımları · §9-10 → Global Constraints ve Task 2'nin nullable
kararı · §11 → Task 7.

**Bilinen belirsizlikler** (uygulayıcı doğrulayacak, planda işaretli):
- Task 3 Step 7: `tests/sql/test_feedback_repo.py`ın fixture adları
- Task 5 Step 4: `result/[id].tsx`teki `onMutate` iyimser güncelleme fonksiyonu
- Task 6 Step 2: `generations` tablosunun kolon adları
