"""Sebep kodlarını üretimin koşullarıyla çapraz tablolar.

Çalıştırma:
    PYTHONPATH=. .venv/Scripts/python.exe scripts/measure_feedback.py <user_id>

**Neden var.** Sebep kodları motora bağlı DEĞİL (spec 2026-09-03 §1): tek
tüketicileri ölçüm. Bu script olmadan kolon write-only olur ve iş hiçbir soruya
cevap vermez.

Cevapladığı üç soru (spec §7):

1. `too_familiar` işaretli parçalar hangi `tanidiklik` okumasından geldi?
   `default` çıkıyorsa pass 0 o isteği yanlış okuyor.
2. `wrong_track` oranı yüksek `dolgu`lu üretimlerde daha yüksek mi? Öyleyse
   kota merdiveni kürasyonu gerçekten bozuyor.
3. `too_random` işaretli parçalar `sanatci_baskin > 0` turlarda toplanıyor mu?
   Öyleyse baskın kimlik kademesi (2026-09-03) sapıyor.

Düz `SELECT` kullanıyor: teşhis aracı, sırf onun için repo protokolüne metot
eklemek fazlalık olurdu. `measure_report.py` ile aynı kabuk.

**Metadata 0016'dan itibaren var.** Daha eski üretimlerin satırı boş; onlara ait
geri bildirim çapraz tabloda `?` altında toplanıyor. Bu bir kusur değil, o
turların koşulları hiç kaydedilmedi.
"""

from __future__ import annotations

import asyncio
import sys
from collections import Counter, defaultdict

from sqlalchemy import text

from app.db.session import get_sessionmaker

# `user_feedback` -> `generated_playlists` -> `generation_requests`. Köprü
# playlist: geri bildirim satırı `playlist_id` taşıyor, metadata ise üretim
# isteğinde duruyor.
_SQL = text(
    """
    SELECT f.feedback_type,
           f.reason,
           f.playlist_item_id IS NULL          AS liste_duzeyi,
           g.metadata_json ->> 'tanidiklik'    AS tanidiklik,
           (g.metadata_json ->> 'dolgu')::int   AS dolgu,
           (g.metadata_json ->> 'sanatci_baskin')::int AS sanatci_baskin
      FROM user_feedback f
      JOIN generated_playlists p ON p.id = f.playlist_id
      JOIN generation_requests g ON g.id = p.generation_request_id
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

    async with sessionmaker() as session:
        rows = [dict(r) for r in (await session.execute(_SQL, {"uid": user_id})).mappings()]

    if not rows:
        print("bu kullanicida geri bildirim yok")
        return

    downs = [r for r in rows if r["feedback_type"] == "down"]
    with_reason = [r for r in downs if r["reason"]]
    print(f"toplam geri bildirim: {len(rows)}  ·  down: {len(downs)}")
    if downs:
        # Atlama oraninin KENDISI de veri: sebep opsiyonel (spec §5) ve yuksek
        # atlama, kod setinin kullaniciya uymadiginin ilk isareti olurdu.
        print(
            f"sebep verilen: {len(with_reason)}/{len(downs)}"
            f" (%{len(with_reason) / len(downs) * 100:.0f})"
        )
    if not with_reason:
        print("\nhenuz sebepli geri bildirim yok; capraz tablolar bos")
        return

    print("\n=== sebep dagilimi")
    for reason, count in Counter(r["reason"] for r in with_reason).most_common():
        kapsam = sum(1 for r in with_reason if r["reason"] == reason and r["liste_duzeyi"])
        ek = f"  (liste duzeyi: {kapsam})" if kapsam else ""
        print(f"  {reason:<14} {count}{ek}")

    print("\n=== soru 1: sebep x tanidiklik okumasi")
    cross: dict[str, Counter] = defaultdict(Counter)
    for row in with_reason:
        cross[row["reason"]][row["tanidiklik"] or "?"] += 1
    for reason in sorted(cross):
        print(f"  {reason:<14} {dict(cross[reason])}")

    print("\n=== soru 2 ve 3: sebep x dolgu / baskin kimlik")
    for reason in sorted({r["reason"] for r in with_reason}):
        group = [r for r in with_reason if r["reason"] == reason]
        dolgu = [r["dolgu"] for r in group if r["dolgu"] is not None]
        baskin = [r["sanatci_baskin"] for r in group if r["sanatci_baskin"] is not None]
        dolgu_ort = f"{sum(dolgu) / len(dolgu):.1f}" if dolgu else "-"
        baskinli = f"{sum(1 for b in baskin if b > 0)}/{len(baskin)}" if baskin else "-"
        print(f"  {reason:<14} n={len(group):<3} dolgu_ort={dolgu_ort:<5} baskin>0: {baskinli}")

    eksik = sum(1 for r in with_reason if r["tanidiklik"] is None)
    if eksik:
        print(
            f"\nNOT: {eksik} satirin uretim metadata'si YOK (migration 0016'dan"
            " onceki turlar); onlar `?` altinda ve iki tabloda da paydaya girmiyor."
        )


if __name__ == "__main__":
    asyncio.run(main())
