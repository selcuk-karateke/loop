"""Custom-niche complete-look: name from keywords, no network."""

from pipeline import llm


def test_sensible_label_rejects_glued_junk() -> None:
    assert llm.niche_label_is_sensible("Regen und Kamin")
    assert not llm.niche_label_is_sensible("FreFantasy")
    assert not llm.niche_label_is_sensible("Ananas, Mananas")
    assert not llm.niche_label_is_sensible("Solo")


def test_fallback_label_uses_keyword_chunk() -> None:
    assert llm.fallback_niche_label("Regen am Fenster, Kaminfeuer") == "Regen am Fenster"


def test_complete_replaces_bad_model_name(monkeypatch) -> None:
    monkeypatch.setattr(llm, "openrouter_api_key", lambda: "test-key")

    def fake_chat(messages, **kwargs):
        return {
            "ok": True,
            "model": "test",
            "content": (
                '{"look":"Warmes Kaminfeuer neben einem Fenster mit Regen.",'
                '"label_de":"FreFantasy",'
                '"keywords":["regen","kamin"],'
                '"notes_de":"Regen und Kamin zum Schlafen."}'
            ),
        }

    monkeypatch.setattr(llm, "chat_completion", fake_chat)
    result = llm.complete_custom_niche_look(
        keywords="Regen am Fenster, Kaminfeuer",
        name="FreFantasy",
        fill_name=True,
    )
    assert result["ok"] is True
    assert result["label_de"] == "Regen am Fenster"
    assert "Kaminfeuer" in result["look"] or "Kamin" in result["look"]


def test_complete_keeps_existing_good_name(monkeypatch) -> None:
    monkeypatch.setattr(llm, "openrouter_api_key", lambda: "test-key")

    def fake_chat(messages, **kwargs):
        user = messages[1]["content"]
        assert "Nordlicht Cabin" in user
        return {
            "ok": True,
            "model": "test",
            "content": (
                '{"look":"Ruhige Holzhütte unter Polarlicht.",'
                '"keywords":["polarlicht","huette"],'
                '"notes_de":"Nordlicht über der Hütte."}'
            ),
        }

    monkeypatch.setattr(llm, "chat_completion", fake_chat)
    result = llm.complete_custom_niche_look(
        keywords="Polarlicht über Holzhütte",
        name="Nordlicht Cabin",
        fill_name=False,
    )
    assert result["ok"] is True
    assert result["label_de"] == "Nordlicht Cabin"
