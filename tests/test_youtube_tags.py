"""YouTube tag padding must stay on-topic."""

from pipeline.publish.youtube_metadata import ensure_min_tags


def test_flute_topic_does_not_get_rain_fireplace_tags() -> None:
    tags, _fixes = ensure_min_tags(
        ["Ancient Flute Vibes", "Flute", "Meditation"],
        topic="Verborgene Flötenklänge",
    )
    blob = " ".join(tags).lower()
    assert "rain" not in blob
    assert "fireplace" not in blob
    assert "kamin" not in blob
    assert "regen" not in blob
    assert len(tags) >= 10
