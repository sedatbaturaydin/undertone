# Playlist Silme Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kullanıcı üretim geçmişindeki bir playlist'i API ve mobil üzerinden silebilsin.

**Architecture:** `DELETE /api/v1/generations/{id}` → repo `delete(user_id, id)` → DB cascade (FK'ler 0001'de hazır, şema değişikliği yok). Mobilde geçmiş listesi + sonuç ekranına onaylı silme. Spotify'daki export edilmiş playlist'e DOKUNULMAZ (kullanıcı kararı, spec §1).

**Tech Stack:** FastAPI + SQLAlchemy (mevcut), React Native / Expo + TanStack Query (mevcut). Yeni bağımlılık YOK.

**Spec:** `docs/superpowers/specs/2026-08-15-playlist-silme-design.md`

## Global Constraints

- Kayıt yok VEYA başkasının → **404** (varlık sızdırılmaz, `GET /{id}` ile aynı ilke).
- Onay metni Spotify kopyasının durduğunu söyler: "Bu playlist uygulamadan silinecek. Spotify'a aktardıysan oradaki kopyası durur."
- Testler ağa/DB'ye çıkmaz (SQL testleri `TEST_DATABASE_URL` kapılı); komutlar apps/api içinden `uv run python -m pytest`; mobilde `pnpm lint` + `pnpm typecheck`.
- Yorumlar/commit Türkçe; commit sonuna: `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`

---

### Task 1: Repo `delete` — protocol + memory + SQL

**Files:**
- Modify: `apps/api/app/repositories/protocols.py` (GenerationRepository)
- Modify: `apps/api/app/repositories/memory.py` (InMemoryGenerationRepository)
- Modify: `apps/api/app/repositories/sql.py` (SqlGenerationRepository)
- Test: `apps/api/tests/test_repositories_generations.py` (varsa oraya, yoksa yeni; SQL testi mevcut skipif deseniyle)

**Interfaces:**
- Produces: `async delete(self, user_id: str, generation_id: str) -> bool` — silindiyse True; kayıt yok/başkasının/geçersiz id → False. Task 2 buna bağlanır.

- [ ] **Step 1: Failing testleri yaz** (memory koşulsuz; SQL için mevcut `TEST_DATABASE_URL` kapılı dosya desenini izle — cascade iddiası: silinen üretimin playlist item'ları da gider)

```python
async def test_delete_removes_generation() -> None:
    repo = InMemoryGenerationRepository()
    gen = await repo.create("u1", make_generation("g1"))  # dosyadaki mevcut fabrika/fixture'ı kullan

    assert await repo.delete("u1", gen.id) is True
    assert await repo.get("u1", gen.id) is None
    assert await repo.list_for_user("u1") == []


async def test_delete_foreign_or_missing_returns_false() -> None:
    repo = InMemoryGenerationRepository()
    gen = await repo.create("u1", make_generation("g1"))

    assert await repo.delete("u2", gen.id) is False   # başkasının
    assert await repo.delete("u1", "yok") is False    # hiç yok
    assert await repo.get("u1", gen.id) is not None   # kayıt durdu
```

- [ ] **Step 2: FAIL doğrula** — `uv run python -m pytest tests/ -k delete_removes -v` → AttributeError/failed
- [ ] **Step 3: Implement**

`protocols.py::GenerationRepository`:

```python
    async def delete(self, user_id: str, generation_id: str) -> bool:
        """Üretimi ve bağlı playlist'i siler. Kayıt yoksa ya da başkasınınsa False."""
        ...
```

`memory.py`:

```python
    async def delete(self, user_id: str, generation_id: str) -> bool:
        return self._store.get(user_id, {}).pop(generation_id, None) is not None
```

`sql.py` (`get`'teki geçersiz-id savunmasının aynısı; cascade DB'de):

```python
    async def delete(self, user_id: str, generation_id: str) -> bool:
        try:
            request_id = _to_uuid(generation_id)
        except ValueError:
            # Geçersiz formatlı id "yok" demektir; 500 değil.
            return False
        result = await self.session.execute(
            delete(GenerationRequest).where(
                GenerationRequest.id == request_id,
                GenerationRequest.user_id == _to_uuid(user_id),
            )
        )
        await self.session.commit()
        return cast(CursorResult[Any], result).rowcount > 0
```

- [ ] **Step 4: PASS doğrula** — `uv run python -m pytest -q` tam suite
- [ ] **Step 5: Commit** — `feat(api): GenerationRepository.delete - sahiplik kontrollu silme`

---

### Task 2: `DELETE /generations/{id}` endpoint'i

**Files:**
- Modify: `apps/api/app/api/v1/generations.py`
- Test: `apps/api/tests/test_generations.py` (mevcut auth/fixture desenini kullan)

**Interfaces:**
- Consumes: Task 1 `delete(user_id, generation_id) -> bool`.
- Produces: `DELETE /api/v1/generations/{generation_id}` → 204 / 404. Task 3 bunu çağırır.

- [ ] **Step 1: Failing testleri yaz** (dosyadaki mevcut üretim-oluşturma fixture'larıyla)

```python
def test_delete_generation_removes_it(...) -> None:
    # üretim oluştur → DELETE → 204 → GET aynı id 404 → listede yok

def test_delete_missing_generation_404(...) -> None:
    # var olmayan id → 404

def test_delete_foreign_generation_404_and_survives(...) -> None:
    # kullanıcı A üretir; kullanıcı B DELETE eder → 404; A hâlâ GET edebilir
    # (auth override'ı iki kullanıcıyı nasıl ayırıyorsa o desenle)
```

- [ ] **Step 2: FAIL doğrula** — 405 Method Not Allowed görülür
- [ ] **Step 3: Implement** (`get_generation`'ın altına):

```python
@router.delete("/{generation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_generation(
    generation_id: str, user: CurrentUser, generations: GenerationRepoDep
) -> None:
    # Kayıt yok ile başkasının kaydı aynı 404: varlık sızdırılmaz (GET ile aynı ilke).
    if not await generations.delete(user.id, generation_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Üretim bulunamadı")
```

- [ ] **Step 4: PASS + tam doğrulama** — `uv run python -m pytest -q && uv run ruff check . && uv run pyright`
- [ ] **Step 5: Commit** — `feat(api): DELETE /generations/{id} - uretim gecmisinden silme`

---

### Task 3: Mobil silme akışı

**Files:**
- Modify: `apps/mobile/src/lib/api.ts`
- Modify: `apps/mobile/src/app/index.tsx`
- Modify: `apps/mobile/src/app/result/[id].tsx`

**Interfaces:**
- Consumes: Task 2 endpoint'i; `request<void>` 204'te `undefined` döndürüyor (`api.ts:62`).
- Produces: `api.deleteGeneration(id: string): Promise<void>`.

- [ ] **Step 1: `api.ts`'e ekle** (`listGenerations`'ın altına):

```ts
  deleteGeneration: (id: string) =>
    request<void>(`/generations/${id}`, { method: 'DELETE' }),
```

- [ ] **Step 2: Ortak onay yardımcısı** — `index.tsx` içinde (iki ekran da küçükken paylaşım için `lib`e taşımak YAGNI; result kendi kopyasını alır, metin sabiti aynı):

```tsx
const DELETE_CONFIRM_MESSAGE =
  "Bu playlist uygulamadan silinecek. Spotify'a aktardıysan oradaki kopyası durur.";

function confirmDelete(onConfirm: () => void) {
  if (Platform.OS === 'web') {
    // RN Web'de Alert.alert butonları desteklemiyor; window.confirm tek seçenek.
    if (window.confirm(DELETE_CONFIRM_MESSAGE)) onConfirm();
    return;
  }
  Alert.alert('Playlist silinsin mi?', DELETE_CONFIRM_MESSAGE, [
    { text: 'Vazgeç', style: 'cancel' },
    { text: 'Sil', style: 'destructive', onPress: onConfirm },
  ]);
}
```

- [ ] **Step 3: `index.tsx` geçmiş öğesine çöp eylemi** — mevcut `historyItem` Pressable'ının satırına sağda bir `Pressable` (`Text` ile "Sil" ya da 🗑); mutation:

```tsx
  const removeGeneration = useMutation({
    mutationFn: api.deleteGeneration,
    onSuccess: () => history.refetch(),
    onError: (err) => {
      // Zaten silinmişse (404) sessizce tazele; diğer hatalar mevcut hata metni deseniyle.
      if (err instanceof ApiError && err.status === 404) {
        history.refetch();
        return;
      }
      setDeleteError('Silinemedi, tekrar dene.');
    },
  });
```

(`deleteError` için mevcut hata `Text` stilini kullan; `ApiError` `lib/api.ts`'ten import.)

- [ ] **Step 4: `result/[id].tsx`'e "Sil"** — export kutusunun altına ikincil (kırmızı metinli) buton; onay sonrası:

```tsx
  const removeMutation = useMutation({
    mutationFn: () => api.deleteGeneration(id as string),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['generations'] });
      router.replace('/');
    },
  });
```

(`router` importu `expo-router`'dan; ekranda zaten `useLocalSearchParams` var, deseni izle. Ekrandaki `id` üretim id'si — `getGeneration(id)` ile aynı değeri kullan.)

- [ ] **Step 5: Doğrula** — `pnpm --filter mobile lint && pnpm --filter mobile typecheck`; Expo web'de elle: geçmişten sil → liste düşer; sonuç ekranından sil → ana ekrana döner.
- [ ] **Step 6: Commit** — `feat(mobile): playlist silme - gecmis listesi ve sonuc ekrani`

---

## Self-Review Notları

- Spec §2.1 → Task 1+2; §2.2 → Task 3; §2.3 → Task 1/2 test adımları + Task 3 lint/typecheck. Kapsam dışılar (Spotify, undo, toplu) hiçbir task'te yok.
- `delete(user_id, generation_id) -> bool` imzası üç task'te tutarlı; onay metni sabiti iki ekranda birebir aynı.
- `test_generations.py`'deki iki-kullanıcı senaryosu dosyanın mevcut auth override desenine bağlı — implementer dosyayı okuyup uyarlar (fixture adları koddan doğrulanmadan kopyalanmadı).
