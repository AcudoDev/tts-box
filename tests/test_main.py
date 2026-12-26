import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import history, main, voice_catalog
from app.providers.base import TTSProvider, Voice
from app.voice_catalog import option_id


class FakeAzure(TTSProvider):
    name = "azure"
    api_key_env = "AZURE_SPEECH_KEY"
    fail = False
    calls = 0

    async def list_models(self, *, refresh=False):
        return ["neural-standard"]

    async def list_voices(self, model):
        return [Voice(id="fr-FR-DeniseNeural", name="Denise", language="fr", gender="female"),
                Voice(id="de-DE-KatjaNeural", name="Katja", language="de")]

    async def synthesize(self, text, model, voice_id, language=None):
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        return b"WAVDATA", "audio/wav"


class Refused(FakeAzure):
    name = "murf"

    async def list_models(self, *, refresh=False):
        r = httpx.Response(401, json={"message": "bad key"}, request=httpx.Request("GET", "https://x"))
        r.raise_for_status()


DENISE = "azure|neural-standard|fr-FR-DeniseNeural"
DENISE_ID = option_id("azure", "neural-standard", "fr-FR-DeniseNeural")


@pytest.fixture
def azure(tmp_path, monkeypatch):
    provider = FakeAzure("k")
    monkeypatch.setattr(history, "OUTPUTS", tmp_path)
    monkeypatch.setattr(main, "PROVIDERS", {"azure": provider, "murf": Refused("k")})
    voice_catalog._cache.clear()
    voice_catalog.errors.clear()
    yield provider
    voice_catalog._cache.clear()
    voice_catalog.errors.clear()


@pytest.fixture
def client(azure):
    with TestClient(main.app) as c:     # one event loop, so background tasks can finish
        yield c


def _generate(client):
    s = client.post("/api/sessions", json={"text": "Bonjour", "language": "fr", "selected": [DENISE]})
    assert s.status_code == 200
    return _settled(client, s.json()["id"])


def _settled(client, sid):
    for _ in range(100):
        s = client.get(f"/api/sessions/{sid}").json()
        if all(c["status"] != "pending" for c in s["clips"]):
            return s
        time.sleep(0.01)
    raise AssertionError("still pending")


def test_index_serves_page_with_versioned_assets(client):
    r = client.get("/")
    assert r.status_code == 200 and "__V__" not in r.text
    assert client.get("/static/app.js").status_code == 200


def test_catalog_filters_by_language_with_price(client):
    data = client.get("/api/catalog?language=fr").json()
    [model] = data["models"]
    assert [v["name"] for v in model["voices"]] == ["Denise"]
    assert model["voices"][0] | {"oid": 0} == {
        "oid": 0, "id": "fr-FR-DeniseNeural", "name": "Denise", "gender": "female", "native": True}
    assert model["usd_per_1k"] > 0
    assert model["date"] is None       # a family of voices has no single release date
    assert data["sample"].startswith("Bonjour")


def test_catalog_tells_why_a_provider_is_missing(client):
    providers = {p["name"]: p for p in client.get("/api/catalog?language=fr").json()["providers"]}
    assert providers["Murf"]["error"] == "HTTP 401: bad key"
    assert providers["Azure Speech"]["error"] is None
    assert providers["OpenAI"]["configured"] is False


def test_generate_saves_and_serves_the_clip(client, tmp_path):
    s = _generate(client)
    [clip] = s["clips"]
    assert (clip["status"], clip["label"], clip["editor"]) == ("done", "Denise", "Azure Speech")
    assert clip["latency_ms"] is not None and clip["cost_usd"] > 0
    folder = next(tmp_path.glob(f"*_{s['id']}"))
    assert (folder / "texte.txt").read_text(encoding="utf-8") == "Bonjour"
    r = client.get(f"/audio/{s['id']}/{clip['id']}")
    assert r.content == b"WAVDATA" and r.headers["content-type"] == "audio/wav"
    assert client.get(f"/audio/{s['id']}/nope").status_code == 404
    assert [x["id"] for x in client.get("/api/sessions").json()] == [s["id"]]


def test_generate_refuses_empty_or_unknown_selection(client, tmp_path):
    for body in ({"text": " ", "selected": [DENISE]}, {"text": "a", "selected": ["ghost|m|v"]},
                 {"text": "a", "selected": []}):
        assert client.post("/api/sessions", json={"language": "fr"} | body).status_code == 422
    assert not list(tmp_path.iterdir())


def test_retry_failed_clip_only(client, azure):
    azure.fail = True
    s = _generate(client)
    assert s["clips"][0]["status"] == "error" and "boom" in s["clips"][0]["error"]
    azure.fail = False
    client.post(f"/api/sessions/{s['id']}/retry/{DENISE_ID}")
    s = _settled(client, s["id"])
    assert s["clips"][0]["status"] == "done" and s["clips"][0]["error"] is None
    client.post(f"/api/sessions/{s['id']}/retry/{DENISE_ID}")   # already done: not paid again
    assert azure.calls == 2


def test_opinion_is_kept_on_disk(client):
    s = _generate(client)
    url = f"/api/sessions/{s['id']}/opinion"
    assert client.put(url, json={"ratings": {DENISE_ID: 4}, "duels": [["a", "b", 0.5]]}).status_code == 204
    s = client.get(f"/api/sessions/{s['id']}").json()
    assert s["ratings"] == {DENISE_ID: 4} and s["duels"] == [["a", "b", 0.5]]
    assert client.put(url, json={"ratings": {DENISE_ID: 9}, "duels": []}).status_code == 422
    assert client.put("/api/sessions/nope/opinion", json={"ratings": {}, "duels": []}).status_code == 404


def test_folder_saved_before_session_json(client, tmp_path):
    folder = tmp_path / "2026-12-19_102850_be40c530"
    folder.mkdir()
    (folder / "texte.txt").write_text("Bonjour", encoding="utf-8")
    (folder / f"{DENISE_ID}__Denise-azure-neural-standard.mp3").write_bytes(b"A")
    (folder / "0123456789ab__Marie-Lou-openrouter-old-model.mp3").write_bytes(b"B")
    [s] = client.get("/api/sessions").json()
    assert s["date"] == "2026-12-19T10:28:50" and s["text"] == "Bonjour"
    clips = {c["id"]: c for c in s["clips"]}
    assert clips[DENISE_ID]["voice"] == "fr-FR-DeniseNeural"          # found in the catalogue
    gone = clips["0123456789ab"]                                      # voice no longer offered
    assert (gone["label"], gone["provider"], gone["model"]) == ("Marie-Lou", "openrouter", "old-model")


def test_clip_pending_when_server_stopped_becomes_an_error(client, tmp_path):
    sel = voice_catalog.Selection(DENISE_ID, "Denise", "azure", "neural-standard", "fr-FR-DeniseNeural", "fr")
    history.create("abc", "Bonjour", "fr", [sel])
    clip = client.get("/api/sessions/abc").json()["clips"][0]
    assert (clip["status"], clip["error"]) == ("error", "interrupted")


def test_download_name_readable_and_cross_os_safe():
    name = history.download_name
    assert name("Rachel", "elevenlabs", "mp3") == "Rachel-elevenlabs.mp3"
    assert name("Roger - Laid-Back, Casual", "elevenlabs", "mp3") == "Roger - Laid-Back Casual-elevenlabs.mp3"
    assert name("Évariste", "azure", "wav") == "Évariste-azure.wav"
    assert not set("/:") & set(name("google/gemini: v3", "openrouter", "wav"))


def test_past_comparisons_do_not_wait_for_the_providers(client, azure, monkeypatch):
    _generate(client)
    voice_catalog._cache.clear()

    async def offline(*_, **__):
        raise AssertionError("the catalogue was read")

    monkeypatch.setattr(voice_catalog, "fetch_all", offline)
    [s] = client.get("/api/sessions").json()
    assert s["clips"][0]["label"] == "Denise"


async def test_concurrent_reads_fetch_the_catalog_once():
    class Counting(FakeAzure):
        listed = 0

        async def list_voices(self, model):
            Counting.listed += 1
            await asyncio.sleep(0)
            return await super().list_voices(model)

    voice_catalog._cache.clear()
    providers = {"azure": Counting("k")}
    await asyncio.gather(*(voice_catalog.fetch_all(providers) for _ in range(3)))
    voice_catalog._cache.clear()
    assert Counting.listed == 1
