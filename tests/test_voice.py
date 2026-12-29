"""core.voice — offline: the HTTP calls are faked."""

import pytest

import core.voice as voice
from core.voice import Voice


class _Resp:
    def __init__(self, status_code=200, content=b"ID3fake-mp3", json_data=None, text=""):
        self.status_code = status_code
        self.content = content
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json


def test_speak_writes_audio_and_counts_cost(tmp_path, monkeypatch):
    calls = {}

    def fake_post(url, params, headers, json, timeout):
        calls.update(url=url, params=params, headers=headers, json=json)
        return _Resp()

    monkeypatch.setattr(voice.requests, "post", fake_post)
    voz = Voice(voice_id="abc", api_key="k")
    out = voz.speak("  Hola, bienvenidos.  ", str(tmp_path / "audio" / "l1.mp3"))

    assert (tmp_path / "audio" / "l1.mp3").read_bytes() == b"ID3fake-mp3"
    assert out.endswith("l1.mp3")
    assert calls["url"].endswith("/v1/text-to-speech/abc")
    assert calls["headers"]["xi-api-key"] == "k"
    assert calls["json"] == {"text": "Hola, bienvenidos.", "model_id": "eleven_multilingual_v2"}
    assert voz.last_chars == len("Hola, bienvenidos.")
    assert voz.last_usd == pytest.approx(len("Hola, bienvenidos.") / 1000 * 0.08)
    voz.speak("Otra.", str(tmp_path / "l2.mp3"))
    assert voz.total_chars == len("Hola, bienvenidos.") + len("Otra.")


def test_api_error_raises_and_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(voice.requests, "post", lambda *a, **k: _Resp(status_code=401, text="invalid api key"))
    with pytest.raises(RuntimeError, match="401"):
        Voice(voice_id="abc", api_key="k").speak("Hola", str(tmp_path / "x.mp3"))
    assert not (tmp_path / "x.mp3").exists()


def test_guards_empty_text_too_long_and_missing_key(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        Voice(voice_id="abc")
    voz = Voice(voice_id="abc", api_key="k", model="eleven_v3")
    with pytest.raises(ValueError, match="empty"):
        voz.speak("   ", "x.mp3")
    with pytest.raises(ValueError, match="5000"):
        voz.speak("a" * 5001, "x.mp3")


def test_write_failure_still_counts_spend_and_keeps_old_audio(tmp_path, monkeypatch):
    monkeypatch.setattr(voice.requests, "post", lambda *a, **k: _Resp(content=b"new"))
    old = tmp_path / "l1.mp3"
    old.write_bytes(b"old")

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(voice.os, "replace", broken_replace)
    voz = Voice(voice_id="abc", api_key="k")
    with pytest.raises(OSError):
        voz.speak("Hola", str(old))
    assert voz.total_chars == 4  # the API charged: the spend is counted
    assert old.read_bytes() == b"old"  # the previous audio survives
    assert not (tmp_path / "l1.mp3.tmp").exists()  # no leftovers


def test_list_voices_follows_pages(monkeypatch):
    pages = [
        {"voices": [{"voice_id": "v1", "name": "A"}], "has_more": True, "next_page_token": "t2"},
        {"voices": [{"voice_id": "v2", "name": "B"}], "has_more": False},
    ]
    seen = []

    def fake_get(url, params, headers, timeout):
        seen.append(params.get("next_page_token"))
        return _Resp(json_data=pages[len(seen) - 1])

    monkeypatch.setattr(voice.requests, "get", fake_get)
    assert Voice.list_voices(api_key="k") == [("v1", "A", None), ("v2", "B", None)]
    assert seen == [None, "t2"]


def test_list_voices(monkeypatch):
    data = {"voices": [{"voice_id": "v1", "name": "Lucía", "category": "premade"}]}
    monkeypatch.setattr(voice.requests, "get", lambda *a, **k: _Resp(json_data=data))
    assert Voice.list_voices(api_key="k") == [("v1", "Lucía", "premade")]
