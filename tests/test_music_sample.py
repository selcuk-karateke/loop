"""Scene-sample ranking — no network."""

from pipeline.music_sample import (
    pick_sample_candidate,
    scene_music_query,
    score_sample_candidate,
)


def test_query_uses_scene_slots() -> None:
    q = scene_music_query(
        topic="Verborgene Flötenklänge",
        niche="ancient flute vibes",
        schauplatz="Ruhiger Garten",
        musik="Sanfte Flötenmelodie",
    )
    assert "Garten" in q
    assert "Flötenmelodie" in q
    assert "no drums" in q


def test_prefers_garden_melody_over_single_note() -> None:
    query = scene_music_query(
        topic="Verborgene Flötenklänge",
        schauplatz="Tempel Garten",
        musik="Flöte",
    )
    items = [
        {
            "id": "epidemic_sound:aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            "title": "Musical, Woodwind, Flute, High Note With Vibrato, Ancient",
            "duration_seconds": 8,
        },
        {
            "id": "epidemic_sound:bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "title": "Musical, Woodwind, Japanese Flute, Temple Garden, Short Melody 01",
            "duration_seconds": 21,
        },
    ]
    assert score_sample_candidate(items[0], query) < 0
    picked = pick_sample_candidate(items, query)
    assert picked["id"].endswith("bbbbbbbbbbbb")


def test_old_run_falls_back_to_geraeusche() -> None:
    q = scene_music_query(topic="Flötenklänge", geraeusche="Flöte")
    assert "Flöte" in q
    q2 = scene_music_query(
        topic="Flötenklänge", musik="Shakuhachi", geraeusche="Wind"
    )
    assert "Shakuhachi" in q2
    assert "Wind" not in q2


def test_flute_query_rejects_bagpipe() -> None:
    query = scene_music_query(topic="Flötenklänge", musik="Flöte")
    items = [
        {
            "id": "epidemic_sound:cccccccc-cccc-cccc-cccc-cccccccccccc",
            "title": "Horns, Traditional, Instrument, Bagpipe Jam",
            "duration_seconds": 64,
        },
        {
            "id": "epidemic_sound:dddddddd-dddd-dddd-dddd-dddddddddddd",
            "title": "Musical, Loop, Minor Melody, Flute, Solo, Middle Age",
            "duration_seconds": 26,
        },
    ]
    picked = pick_sample_candidate(items, query)
    assert "Flute" in picked["title"]
