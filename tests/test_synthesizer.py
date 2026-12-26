import asyncio

from app.providers.base import TTSProvider
from app.synthesizer import Synthesizer
from app.voice_catalog import Selection


class FakeProvider(TTSProvider):
    name = "fake_synth"
    api_key_env = "FAKE_SYNTH_KEY"

    def __init__(self, fail: bool = False, delay: float = 0):
        super().__init__(api_key="k")
        self._fail = fail
        self._delay = delay

    async def list_models(self, *, refresh=False): return ["m"]
    async def list_voices(self, model): return []

    async def synthesize(self, text, model, voice_id, language=None):
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._fail:
            raise RuntimeError("boom")
        return (b"AUDIO", "audio/mpeg")


def _sel(oid):
    return Selection(id=oid, label="Voice", provider="fake_synth", model="m", voice="v", language=None)


async def _run(*jobs):
    """Run (option id, provider) jobs to the end; return {option id: result}."""
    results = {}
    synth = Synthesizer(on_result=lambda sid, sel, res: results.update({sel.id: res}))
    for oid, provider in jobs:
        synth.start("s", "hello", _sel(oid), provider)
    await asyncio.gather(*synth._tasks.values())
    assert not synth.is_running("s", jobs[0][0])
    return results


async def test_result_carries_audio_and_latency():
    r = (await _run(("o1", FakeProvider())))["o1"]
    assert (r.status, r.audio, r.mime) == ("done", b"AUDIO", "audio/mpeg")
    assert r.latency_ms is not None


async def test_error_does_not_affect_others():
    results = await _run(("ok", FakeProvider()), ("ko", FakeProvider(fail=True)))
    assert results["ok"].status == "done"
    assert results["ko"].status == "error" and "boom" in results["ko"].error_msg


async def test_running_clip_is_not_started_twice():
    calls = []
    synth = Synthesizer(on_result=lambda *a: calls.append(a))
    slow = FakeProvider(delay=0.01)
    synth.start("s", "hello", _sel("o1"), slow)
    synth.start("s", "hello", _sel("o1"), slow)
    assert synth.is_running("s", "o1")
    await asyncio.gather(*synth._tasks.values())
    assert len(calls) == 1


async def test_failing_save_does_not_leave_clip_running():
    def explode(*a):
        raise OSError("disk full")

    synth = Synthesizer(on_result=explode)
    synth.start("s", "hello", _sel("o1"), FakeProvider())
    await asyncio.gather(*synth._tasks.values())
    assert not synth.is_running("s", "o1")


def test_format_error_non_dict_json_body():
    # A JSON list body used to raise inside the except handler, leaving the card pending forever.
    import httpx

    from app.synthesizer import format_error
    req = httpx.Request("POST", "https://x")
    err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(400, json=["bad"], request=req))
    assert format_error(err) == "HTTP 400: ['bad']"
