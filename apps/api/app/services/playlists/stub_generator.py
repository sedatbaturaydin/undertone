"""Faz 1 sahte playlist üreticisi.

Gerçek boru hattı (LLM intent → aday üretimi → skorlama → sıralama) yerine, uçtan uca
akışı test edebilmek için sabit ama makul bir playlist döndürür. Faz 4-5'te gerçek
`PromptInterpreter` + recommendation engine ile değiştirilecektir.

Deterministik: aynı generation_id → aynı çıktı (Date.now/random kullanılmaz).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.schemas.generation import (
    Generation,
    GenerationStatus,
    Playlist,
    PlaylistItem,
)

# Sahte katalog — mobil tarafın gerçekçi bir liste render edebilmesi için.
_STUB_TRACKS: list[tuple[str, str, str]] = [
    ("Motion Sickness", "Phoebe Bridgers", "Stranger in the Alps"),
    ("Night Shift", "Lucy Dacus", "Historian"),
    ("Me and My Dog", "boygenius", "boygenius"),
    ("The Wire", "HAIM", "Days Are Gone"),
    ("Space Song", "Beach House", "Depression Cherry"),
    ("Two Slow Dancers", "Mitski", "Be the Cowboy"),
    ("Seventeen", "Sharon Van Etten", "Remind Me Tomorrow"),
    ("Andromeda", "Weyes Blood", "Titanic Rising"),
    ("Sunflower", "Rex Orange County", "Apricot Princess"),
    ("Cherry-coloured Funk", "Cocteau Twins", "Heaven or Las Vegas"),
    ("Punisher", "Phoebe Bridgers", "Punisher"),
    ("Kyoto", "Phoebe Bridgers", "Punisher"),
    ("Hot & Heavy", "Lucy Dacus", "Home Video"),
    ("Your Best American Girl", "Mitski", "Puberty 2"),
    ("Comeback Kid", "Sharon Van Etten", "Remind Me Tomorrow"),
    ("Myth", "Beach House", "Bloom"),
    ("Salt", "Bad Suns", "Language & Perspective"),
    ("Nara", "alt-J", "An Awesome Wave"),
    ("Fools", "Lauren Aquilina", "Isn't It Strange?"),
    ("Wait", "M83", "Hurry Up, We're Dreaming"),
]


def generate_stub(generation_id: str, prompt: str, playlist_length: int) -> Generation:
    length = max(10, min(playlist_length, len(_STUB_TRACKS)))
    items = [
        PlaylistItem(
            position=i + 1,
            track_name=name,
            artist_name=artist,
            album_name=album,
            provider_track_id=None,
            relevance_score=round(0.95 - i * 0.02, 3),
            explanation="Faz 1 sahte öneri — gerçek skorlama Faz 5'te gelir.",
        )
        for i, (name, artist, album) in enumerate(_STUB_TRACKS[:length])
    ]

    playlist = Playlist(
        # UUID formatı zorunlu: generated_playlists.id bir UUID kolonu. uuid5
        # deterministik olduğu için "aynı generation_id → aynı çıktı" garantisi korunur.
        id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"stub-playlist:{generation_id}")),
        title="Gece Yürüyüşü (Taslak)",
        description=f'"{prompt[:80]}" isteğinden üretilen örnek playlist.',
        items=items,
    )

    now = datetime.now(UTC)
    return Generation(
        id=generation_id,
        status=GenerationStatus.completed,
        prompt=prompt,
        created_at=now,
        completed_at=now,
        playlist=playlist,
        is_stub=True,
    )
