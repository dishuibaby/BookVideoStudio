"""Exercise the real PCM pipeline and control Whisper responses without a server."""
import asyncio
import sys
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

workspace = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(workspace / "backend"))

import whisper_chunked as chunked
from app.jobs import Cancelled, CancelToken


def make_recording(path, seconds):
    rate = 22050
    voice = (b"\x00\x30\x00\xd0" * rate)[:rate * 2]
    silence = b"\0" * (rate * 2)
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        for second in range(seconds):
            wav.writeframesraw(silence if second % 180 == 179 or second >= seconds - 3 else voice)


async def check_recording(root, seconds):
    source = root / f"{seconds}.wav"
    make_recording(source, seconds)
    frames = []

    async def recognize(path, *, prepared_duration_us, **_):
        with wave.open(str(path), "rb") as audio:
            assert (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) == (16000, 1, 2)
            count = audio.getnframes()
        frames.append(count)
        duration = count * 1_000_000 // 16000
        assert abs(prepared_duration_us - duration) <= 1
        # The final cue deliberately extends beyond the chunk, as a model may round timestamps.
        return {"text": str(len(frames)),
                "segments": [{"text": "tail", "start_us": duration - 15_000, "end_us": duration + 50_000}],
                "words": [{"word": "末", "start_us": duration - 8_000, "end_us": duration + 20_000}],
                "duration_us": duration}

    with patch.object(chunked, "transcribe_local_whisper", side_effect=recognize):
        output = await chunked.transcribe_local_whisper_chunked(source)
    assert output["duration_us"] == seconds * 1_000_000
    assert sum(frames) == seconds * 16000
    if seconds > 210:
        assert output["chunk_count"] == len(frames) > 1
        assert 179 * 16000 <= frames[0] <= 180 * 16000
        for kind in ("words", "segments"):
            timestamps = output[kind]
            assert len(timestamps) == len(frames)
            for item in timestamps:
                assert 0 <= item["start_us"] < item["end_us"] <= output["duration_us"]
            assert timestamps[-1]["end_us"] == output["duration_us"]
            assert all(a["end_us"] <= b["start_us"] for a, b in zip(timestamps, timestamps[1:]))
    else:
        assert len(frames) == 1


async def check_cancel_and_silence(root):
    source = root / "600.wav"
    token = CancelToken()

    async def cancel(*_, **__):
        token.event.set()
        token.check()

    with patch.object(chunked, "transcribe_local_whisper", side_effect=cancel) as asr:
        try:
            await chunked.transcribe_local_whisper_chunked(source, token=token)
        except Cancelled:
            assert asr.call_count == 1
        else:
            raise AssertionError("cancelled recognition did not propagate")

    with patch.object(chunked, "transcribe_local_whisper",
                      side_effect=ValueError("未识别出有效语音内容")) as asr:
        try:
            await chunked.transcribe_local_whisper_chunked(source)
        except ValueError as exc:
            assert "未识别出有效语音内容" in str(exc)
            assert asr.call_count == 4
        else:
            raise AssertionError("all-silent recording unexpectedly succeeded")


async def main():
    with tempfile.TemporaryDirectory(prefix="long-recording-", dir=workspace / "tmp") as tmp:
        for seconds in (60, 210, 211, 600, 1800):
            await check_recording(Path(tmp), seconds)
        await check_cancel_and_silence(Path(tmp))
    print("PASS: 1/10/30-minute recordings, threshold, sample continuity, silence, and cancellation")


if __name__ == "__main__":
    asyncio.run(main())
