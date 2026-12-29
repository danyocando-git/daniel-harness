"""
Voice layer — text to speech (ElevenLabs) and what it costs.

Usage:
    from core.voice import Voice

    for voice_id, name, category in Voice.list_voices(search="spanish"):   # pick a voice once
        print(voice_id, name, category)

    voz = Voice(voice_id="...")                       # reads ELEVENLABS_API_KEY from the environment
    voz.speak("Bienvenidos al curso de Excel.", "data/leccion.mp3")
    print(voz.last_chars, voz.last_usd, voz.total_usd)

Only the HTTP API is used (requests), so no extra dependency.
API reference (read 2026-12-29): POST /v1/text-to-speech/{voice_id}, header xi-api-key, body {text, model_id},
query output_format (default mp3_44100_128); the response body is the audio file. Voices: GET /v2/voices.
"""

import os
from typing import Optional

import requests

API_URL = "https://api.elevenlabs.io"
DEFAULT_MODEL = "eleven_multilingual_v2"  # good Spanish; the API default

# USD per 1,000 characters, pay-as-you-go. Source: elevenlabs.io/pricing/api, read 2026-12-27.
# Prices change: re-check before quoting. Cost here is an estimate (characters × price), not the invoice.
PRICES_PER_1K = {
    "eleven_v4": 0.08,
    "eleven_v3": 0.08,
    "eleven_multilingual_v2": 0.08,
    "eleven_v4_turbo": 0.04,
    "eleven_v3_conversational": 0.04,
    "eleven_flash_v2_5": 0.04,
    "eleven_flash_v2": 0.04,  # English only
}

# Characters per request. Source: elevenlabs.io/docs/models, read 2026-12-29.
MAX_CHARS = {
    "eleven_v4": 100_000,
    "eleven_v3": 5_000,
    "eleven_multilingual_v2": 10_000,
    "eleven_flash_v2_5": 40_000,
    "eleven_flash_v2": 30_000,
}


def _key(api_key: Optional[str]) -> str:
    key = api_key or os.getenv("ELEVENLABS_API_KEY")
    if not key:
        raise ValueError("Missing ElevenLabs key: set ELEVENLABS_API_KEY in .env (and call load_dotenv()).")
    return key


class Voice:
    def __init__(
        self,
        voice_id: str,
        model: str = DEFAULT_MODEL,
        api_key: Optional[str] = None,
        output_format: str = "mp3_44100_128",
        timeout: int = 120,
    ):
        self.voice_id = voice_id
        self.model = model
        self.output_format = output_format
        self.timeout = timeout
        self._api_key = _key(api_key)
        self.last_chars = 0
        self.last_usd = 0.0
        self.total_chars = 0
        self.total_usd = 0.0

    def speak(self, text: str, path: str) -> str:
        """Turn `text` into audio and save it at `path`. Returns the path. Raises on any API error."""
        text = text.strip()
        if not text:
            raise ValueError("Nothing to say: the text is empty.")
        limit = MAX_CHARS.get(self.model)
        if limit and len(text) > limit:
            raise ValueError(f"{len(text)} characters is over the {limit} limit of {self.model}: split the text.")

        resp = requests.post(
            f"{API_URL}/v1/text-to-speech/{self.voice_id}",
            params={"output_format": self.output_format},
            headers={"xi-api-key": self._api_key, "Content-Type": "application/json"},
            json={"text": text, "model_id": self.model},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"ElevenLabs {resp.status_code}: {resp.text[:300]}")

        # Count the spend first: the API already charged, even if saving the file fails below.
        self.last_chars = len(text)
        self.last_usd = len(text) / 1000 * PRICES_PER_1K.get(self.model, 0.0)  # unknown model → 0 (estimate only)
        self.total_chars += self.last_chars
        self.total_usd += self.last_usd

        # Write to a temporary file and swap it in, so a failure never leaves a half-written or lost audio.
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        tmp = f"{path}.tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(resp.content)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return path

    @staticmethod
    def list_voices(search: Optional[str] = None, api_key: Optional[str] = None, page_size: int = 100) -> list:
        """Voices your account can use: [(voice_id, name, category)]. category: premade, cloned, generated...

        Follows the pagination (has_more / next_page_token) until every page is read.
        """
        key = _key(api_key)
        params = {"page_size": page_size}
        if search:
            params["search"] = search
        voices = []
        while True:
            resp = requests.get(f"{API_URL}/v2/voices", params=params, headers={"xi-api-key": key}, timeout=30)
            if resp.status_code != 200:
                raise RuntimeError(f"ElevenLabs {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            voices += [(v["voice_id"], v["name"], v.get("category")) for v in data.get("voices", [])]
            if not data.get("has_more") or not data.get("next_page_token"):
                return voices
            params = {**params, "next_page_token": data["next_page_token"]}
