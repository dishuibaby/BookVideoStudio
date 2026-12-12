"""Isolated unit & route integration tests for Alibaba Cloud Bailian ASR."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import wave

import httpx
from fastapi.testclient import TestClient

workspace = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(workspace / "backend"))
(workspace / "tmp").mkdir(exist_ok=True)
root = tempfile.mkdtemp(prefix="bailian-asr-test-", dir=workspace / "tmp")
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = root

import server
from app import bailian_asr
from app.core import Project, Secrets, Shot
from app.jobs import CancelToken
from app.whisper_asr import build_ruled_cues


def make_silent_wav(path: Path, duration_sec: float = 0.4, sample_rate: int = 16000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(duration_sec * sample_rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * frames)
    return path


def wait_task(client: TestClient, task_id: str) -> dict:
    for _ in range(100):
        res = client.get(f"/api/tasks/{task_id}").raise_for_status().json()
        task = res.get("task") or res
        if task["status"] in ("succeeded", "failed", "cancelled"):
            return task
        asyncio.run(asyncio.sleep(0.05))
    raise AssertionError(f"Task {task_id} did not finish")


def run_tests():
    # Isolate Secrets in memory so Windows Credential Manager is never touched.
    mem_secrets: dict[str, str] = {}
    Secrets.get = staticmethod(lambda key: mem_secrets.get(key, ""))
    Secrets.set = staticmethod(lambda key, val: mem_secrets.__setitem__(key, val))

    store = server.store
    wav_file = make_silent_wav(Path(root) / "sample.wav")

    # 1. Settings save/read, origin-change guard & audit log sanitization
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()

        s0 = client.get("/api/settings").raise_for_status().json()
        assert s0["intake_config"]["has_bailian_key"] is False
        assert s0["bailian_asr_base_url"] == bailian_asr.DEFAULT_BAILIAN_BASE_URL
        assert len(s0["bailian_asr_models"]) >= 10

        saved = client.put("/api/settings", json={
            "default_asr_engine": "bailian",
            "bailian_asr_api_key": "sk-test-bailian-secret",
            "bailian_asr_base_url": "https://ws-123.cn-beijing.maas.aliyuncs.com",
            "bailian_asr_model": "qwen-audio-3.1-asr-flash",
        }).raise_for_status().json()
        assert saved["default_asr_engine"] == "bailian"
        assert saved["bailian_asr_base_url"] == "https://ws-123.cn-beijing.maas.aliyuncs.com/api/v1"
        assert saved["bailian_asr_model"] == "qwen-audio-3.1-asr-flash"
        assert saved["intake_config"]["has_bailian_key"] is True
        assert "sk-test-bailian-secret" not in json.dumps(saved)
        assert mem_secrets[bailian_asr.BAILIAN_ASR_SECRET_REF] == "sk-test-bailian-secret"

        # Changing origin without supplying new key must fail with 400
        bad_origin = client.put("/api/settings", json={
            "bailian_asr_base_url": "https://dashscope.aliyuncs.com/api/v1",
        })
        assert bad_origin.status_code == 400

        # Audit payload sanitizer drops secrets
        assert server._sanitize_audit_payload({"bailian_asr_api_key": "sk-secret", "mode": "ok"}) == {"mode": "ok"}

        # Reset base_url with key
        client.put("/api/settings", json={
            "bailian_asr_api_key": "sk-test-bailian-secret",
            "bailian_asr_base_url": "https://dashscope.aliyuncs.com/api/v1",
        }).raise_for_status()

    # 2. Sync qwen-audio-3.1-asr-flash protocol + word timestamps + build_ruled_cues
    seen_sync_requests = []

    def sync_handler(request: httpx.Request) -> httpx.Response:
        seen_sync_requests.append((str(request.url), dict(request.headers), json.loads(request.content)))
        return httpx.Response(200, json={
            "request_id": "req-1",
            "output": {
                "text": "你好世界，今天读书。",
                "sentence": {
                    "sentence_id": 1,
                    "begin_time": 100,
                    "end_time": 2100,
                    "text": "你好世界，今天读书。",
                    "words": [
                        {"begin_time": 100, "end_time": 600, "text": "你好", "punctuation": ""},
                        {"begin_time": 600, "end_time": 1100, "text": "世界", "punctuation": "，"},
                        {"begin_time": 1100, "end_time": 1600, "text": "今天", "punctuation": ""},
                        {"begin_time": 1600, "end_time": 2100, "text": "读书", "punctuation": "。"},
                    ],
                },
            },
            "usage": {"duration": 2, "input_tokens": 50, "output_tokens": 12, "total_tokens": 62},
        })

    sync_res = asyncio.run(bailian_asr.transcribe_bailian_sync_chunk(
        wav_file,
        api_key="sk-test-bailian-secret",
        base_url="https://dashscope.aliyuncs.com/api/v1",
        model="qwen-audio-3.1-asr-flash",
        language="zh",
        transport=httpx.MockTransport(sync_handler),
    ))
    url, hdrs, body = seen_sync_requests[0]
    assert url == "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
    assert hdrs["authorization"] == "Bearer sk-test-bailian-secret"
    assert hdrs["x-dashscope-sse"] == "disable"
    assert body["model"] == "qwen-audio-3.1-asr-flash"
    assert body["input"]["messages"][0]["content"][0]["type"] == "input_audio"
    assert body["input"]["messages"][0]["content"][0]["input_audio"]["data"].startswith("data:audio/wav;base64,")
    assert body["parameters"]["format"] == "wav"
    assert body["parameters"]["sample_rate"] == "16000"
    assert body["parameters"]["language_hints"] == ["zh"]
    assert [w["word"] for w in sync_res["words"]] == ["你好", "世界", "今天", "读书"]
    assert sync_res["words"][0]["start_us"] == 100_000
    assert sync_res["words"][1]["end_us"] == 1_100_000
    cues = build_ruled_cues(sync_res, max_chars=9, single_line=True, strip_punct=True)
    assert len(cues) >= 1 and "".join(c["text"] for c in cues)

    # 3. Sync qwen3-asr-flash protocol + timestamp restriction check
    q3_requests = []

    def qwen3_handler(request: httpx.Request) -> httpx.Response:
        q3_requests.append(json.loads(request.content))
        return httpx.Response(200, json={
            "output": {
                "choices": [{"message": {"content": [{"text": "千问三纯文本识别结果"}]}}],
            },
            "usage": {"duration": 2},
        })

    q3_res = asyncio.run(bailian_asr.transcribe_bailian_sync_chunk(
        wav_file,
        api_key="sk-test-bailian-secret",
        model="qwen3-asr-flash",
        language="zh",
        transport=httpx.MockTransport(qwen3_handler),
    ))
    assert q3_res["text"] == "千问三纯文本识别结果"
    assert q3_requests[0]["input"]["messages"][0]["content"][0]["audio"].startswith("data:audio/wav;base64,")
    assert q3_requests[0]["parameters"]["asr_options"]["language"] == "zh"

    try:
        asyncio.run(bailian_asr.transcribe_bailian_local_file(
            store, wav_file, model="qwen3-asr-flash", require_timestamps=True
        ))
    except ValueError as exc:
        assert "词级时间戳" in str(exc)
    else:
        raise AssertionError("qwen3-asr-flash should reject require_timestamps=True")

    # 4. Async filetrans protocol (qwen-audio-3.1-asr-flash-filetrans & qwen3-asr-flash-filetrans)
    async_calls = []
    poll_count = {"n": 0}

    def filetrans_handler(request: httpx.Request) -> httpx.Response:
        async_calls.append((request.method, str(request.url)))
        if request.url.path.endswith("/services/audio/asr/transcription"):
            req_body = json.loads(request.content)
            async_calls.append(("submit_body", req_body))
            assert request.headers.get("x-dashscope-async") == "enable"
            return httpx.Response(200, json={"output": {"task_id": "task-ft-1", "task_status": "PENDING"}})
        if request.url.path.endswith("/tasks/task-ft-1"):
            poll_count["n"] += 1
            if poll_count["n"] == 1:
                return httpx.Response(200, json={"output": {"task_id": "task-ft-1", "task_status": "RUNNING"}})
            return httpx.Response(200, json={
                "output": {
                    "task_id": "task-ft-1",
                    "task_status": "SUCCEEDED",
                    "results": [{
                        "subtask_status": "SUCCEEDED",
                        "transcription_url": "https://mock-oss.invalid/result.json",
                    }],
                },
                "usage": {"duration": 5, "input_tokens": 80, "output_tokens": 20, "total_tokens": 100},
            })
        if "mock-oss.invalid/result.json" in str(request.url):
            return httpx.Response(200, json={
                "properties": {"original_duration_in_milliseconds": 5200},
                "transcripts": [{
                    "channel_id": 0,
                    "text": "异步转写成功。",
                    "sentences": [{
                        "begin_time": 120,
                        "end_time": 4900,
                        "text": "异步转写成功。",
                        "words": [{"begin_time": 120, "end_time": 1000, "text": "异步", "punctuation": ""}],
                    }],
                }],
            })
        return httpx.Response(404)

    proj = Project(title="百炼测试项目", source_url="https://example.com/v/1", original_text="异步转写成功。")
    store.save(proj)
    shot_audio = make_silent_wav(store.project_dir(proj) / "audio" / "shot1.wav")
    proj.shots = [Shot(text="异步转写成功", audio=str(shot_audio), duration_us=400_000)]
    store.save(proj)

    ft_res = asyncio.run(bailian_asr.transcribe_bailian_filetrans(
        store,
        "https://example.com/audio.wav",
        CancelToken(),
        lambda msg: None,
        model="qwen-audio-3.1-asr-flash-filetrans",
        project_dir=Path(root) / "ft_proj",
        project_id=proj.id,
        poll_interval_sec=0.01,
        transport=httpx.MockTransport(filetrans_handler),
    ))
    assert ft_res["text"] == "异步转写成功。"
    assert ft_res["duration_us"] == 5_200_000
    submit_payload = next(item[1] for item in async_calls if item[0] == "submit_body")
    assert submit_payload["input"]["file_urls"] == ["https://example.com/audio.wav"]
    assert "parameters" in submit_payload

    # Check qwen3-asr-flash-filetrans uses singular file_url
    poll_count["n"] = 0
    async_calls.clear()
    ft3_res = asyncio.run(bailian_asr.transcribe_bailian_filetrans(
        store,
        "https://example.com/audio3.wav",
        CancelToken(),
        lambda msg: None,
        model="qwen3-asr-flash-filetrans",
        project_dir=Path(root) / "ft_proj3",
        poll_interval_sec=0.01,
        transport=httpx.MockTransport(filetrans_handler),
    ))
    assert ft3_res["text"] == "异步转写成功。"
    submit_payload3 = next(item[1] for item in async_calls if item[0] == "submit_body")
    assert submit_payload3["input"]["file_url"] == "https://example.com/audio3.wav"

    # 5. Route-level selection dispatch: /api/tools/subtitle/transcribe, /audio/align-upload, /subtitles/align
    recorded_dispatch = []

    async def fake_bailian_local(store_arg, src_path, **kwargs):
        recorded_dispatch.append((str(Path(src_path).name), kwargs.get("model"), kwargs.get("require_timestamps")))
        return {
            "text": "异步转写成功",
            "words": [
                {"word": "异步", "start_us": 20_000, "end_us": 120_000},
                {"word": "转写", "start_us": 120_000, "end_us": 240_000},
                {"word": "成功", "start_us": 240_000, "end_us": 360_000},
            ],
            "segments": [{"text": "异步转写成功", "start_us": 20_000, "end_us": 360_000}],
            "duration_us": 400_000,
            "model": kwargs.get("model"),
            "usage": {"duration": 1},
        }

    orig_bailian_local = server.transcribe_bailian_local_file
    server.transcribe_bailian_local_file = fake_bailian_local
    try:
        with TestClient(server.app, base_url="http://127.0.0.1") as client:
            client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()

            # Reset default engine to local_whisper so explicit model selection is truly tested
            client.put("/api/settings", json={"default_asr_engine": "local_whisper"}).raise_for_status()

            # 5a. SubtitleToolPage endpoint
            with wav_file.open("rb") as fh:
                r1 = client.post(
                    "/api/tools/subtitle/transcribe",
                    files={"file": ("clip.wav", fh, "audio/wav")},
                    data={"asr_engine": "bailian", "model": "fun-asr-flash-2026-06-15", "cal_mode": "none"},
                ).raise_for_status().json()
            t1 = wait_task(client, r1["task_id"])
            assert t1["status"] == "succeeded", t1
            assert recorded_dispatch[-1][1] == "fun-asr-flash-2026-06-15"

            # 5b. Full-audio alignment upload endpoint
            with wav_file.open("rb") as fh:
                r2 = client.post(
                    f"/api/projects/{proj.id}/audio/align-upload",
                    files={"file": ("full.wav", fh, "audio/wav")},
                    data={"asr_engine": "bailian", "model": "qwen-audio-3.0-asr-flash", "cal_mode": "none"},
                ).raise_for_status().json()
            t2 = wait_task(client, r2["task_id"])
            assert t2["status"] == "succeeded", t2
            assert recorded_dispatch[-1][1] == "qwen-audio-3.0-asr-flash"

            # 5c. Shot subtitle align endpoint
            r3 = client.post(
                f"/api/projects/{proj.id}/subtitles/align",
                json={"shot_id": proj.shots[0].id, "asr_engine": "bailian", "asr_model": "qwen-audio-3.1-asr-flash"},
            ).raise_for_status().json()
            t3 = wait_task(client, r3["task_id"])
            assert t3["status"] == "succeeded", t3
            assert recorded_dispatch[-1][1] == "qwen-audio-3.1-asr-flash"
    finally:
        server.transcribe_bailian_local_file = orig_bailian_local

    print("OK: all bailian ASR tests passed")


if __name__ == "__main__":
    run_tests()
