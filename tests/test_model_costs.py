"""Run against isolated workbench data and mocked provider responses."""
import asyncio
from decimal import Decimal
import os
from pathlib import Path
import sys
import tempfile

workspace = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(workspace / "backend"))
(workspace / "tmp").mkdir(exist_ok=True)
root = tempfile.mkdtemp(prefix="model-costs-test-", dir=workspace / "tmp")
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = root

import server
from app import model_costs
from app.core import Project, Store
from app.jobs import CancelToken
from app.providers import API, ProviderError
from fastapi.testclient import TestClient
import httpx


def setup_price(provider, model, kind, unit, price, currency="CNY"):
    return {"provider": provider, "model": model, "kind": kind, "unit": unit,
            "price": price, "currency": currency}


def amount(row, expected, *, count=None, pending=None, historical=None):
    assert Decimal(row["total"]) == Decimal(expected), row
    for key, value in (("count", count), ("pending", pending), ("historical", historical)):
        if value is not None:
            assert row[key] == value, row


def run_tests():
    store = server.store
    project = Project(title="成本原项目", original_text="同一份原稿", working_text="已生成稿")
    other = Project(title="采用稿件的视频")
    store.save(project)
    store.save(other)
    prices = [
        {**setup_price("text", "text-model", "llm", "million_tokens", "", "USD"), "input": "2", "output": "4"},
        setup_price("images", "image-model", "image", "image", "0.7"),
        setup_price("voice", "voice-model", "tts", "thousand_characters", "3"),
        setup_price("voice", "minute-model", "tts", "minute", "0.4"),
        setup_price("doubao-asr", "resource", "asr", "minute", "0.5"),
        setup_price("images", "free-image", "image", "image", "0"),
    ]
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        settings_path = "/api/settings/model-costs"
        assert client.get(settings_path).raise_for_status().json()["usd_to_cny"] == "6.7"
        assert client.put(settings_path, json={"usd_to_cny": "0", "prices": prices}).status_code == 400
        assert client.put(settings_path, json={"usd_to_cny": "6.7", "prices": prices + prices[:1]}).status_code == 400
        client.put(settings_path, json={"usd_to_cny": "6.7", "prices": prices}).raise_for_status()

        legacy = Store.attempt(store, "llm", project.id, {"model": "text-model"}, "text")
        store.update_attempt(legacy, "succeeded", usage={"prompt_tokens": 1_000_000, "completion_tokens": 0})
        task_context = server.bridge.active_task.set({"id": "intake-test", "type": "intake", "project_id": project.id})
        try:
            asr = store.attempt("asr", project.id + "/intake-asr", {"model": "resource"}, "doubao-asr")
            store.update_attempt(asr, "waiting_remote", remote_id="remote-asr")
            store.update_attempt(asr, "succeeded", billing_usage={"duration_us": 120_000_000})
        finally:
            server.bridge.active_task.reset(task_context)
        project.intake_info["transcription_cost_attempts"] = [asr]
        store.save(project)
        sent = client.post(f"/api/projects/{project.id}/copy-library/send",
                           json={"updated": project.updated}).raise_for_status().json()
        doc_id = sent["document_id"]
        api = API(store, {"provider": "openai", "id": "text", "kind": "llm", "name": "Test model",
                         "model": "text-model", "base_url": "https://test.invalid/v1"}, CancelToken(),
                  transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
                      "id": "response-id",
                      "choices": [{"message": {"content": ""}, "finish_reason": "stop"}],
                      "usage": {"prompt_tokens": 100_000, "completion_tokens": 200_000},
                  })))
        try:
            asyncio.run(api.llm("system", "user", f"{doc_id}/book-recreation/write_draft"))
        except ProviderError:
            pass
        else:
            raise AssertionError("Empty output should fail the application call")

        in_flight = store.attempt("llm", doc_id + "/book-recreation/review", {"model": "text-model"}, "text")
        client.put(settings_path, json={"usd_to_cny": "8", "prices": prices}).raise_for_status()
        store.update_attempt(in_flight, "succeeded", usage={"input_tokens": 100_000, "output_tokens": 200_000})
        new = store.attempt("llm", doc_id + "/book-recreation/review", {"model": "text-model"}, "text")
        store.update_attempt(new, "succeeded", usage={"input_tokens": 100_000, "output_tokens": 200_000})
        unknown = store.attempt("llm", project.id + "/unclear", {"model": "text-model"}, "text")
        store.update_attempt(unknown, "succeeded", usage={"total_tokens": 200})

        image = store.attempt("image", project.id + "/shot", {"model": "image-model"}, "images")
        store.update_attempt(image, "waiting_remote", remote_id="remote-image",
                             billing_confirmed=True, billing_usage={"images": 1})
        store.update_attempt(image, "failed")
        store.update_attempt(image, "succeeded", result={"path": "recovered.png"})
        free_image = store.attempt("image", project.id + "/shot", {"model": "free-image"}, "images")
        store.update_attempt(free_image, "succeeded")
        for char in ("甲", "乙"):
            voice = store.attempt("tts", project.id + "/shot", {"model": "voice-model", "text": char * 100}, "voice")
            store.update_attempt(voice, "succeeded")
        voice = store.attempt("tts", project.id + "/shot", {"model": "minute-model"}, "voice")
        store.update_attempt(voice, "succeeded", billing_usage={"duration_us": 30_000_000})
        offline = store.attempt("asr", project.id + "/shot", {"model": "whisper"}, "local-whisper")
        store.update_attempt(offline, "succeeded")
        tool = store.attempt("llm", "tool", {"model": "text-model"}, "text")
        store.update_attempt(tool, "succeeded", usage={"input_tokens": 1_000_000, "output_tokens": 0})

        doc = client.get(f"/api/copy-library/{doc_id}").raise_for_status().json()["project"]
        amount(doc["cost"], "22.4", count=4)
        amount(doc["cost"]["transcription"], "1")
        amount(doc["cost"]["recreation"], "21.4", count=3)
        listing = client.get("/api/copy-library").raise_for_status().json()["documents"]
        assert listing[0]["cost"] == doc["cost"], (listing[0]["cost"], doc["cost"])
        endpoint = "/api/copy-library/association"
        choices = client.get(endpoint, params={"anchor": doc_id}).raise_for_status().json()
        client.put(endpoint, json={"anchor": doc_id, "target": other.id,
                                   "revision": choices["revision"]}).raise_for_status()
        adopted = client.post(f"/api/projects/{other.id}/copy-library/adopt", json={
            "updated": other.updated, "document_id": doc_id, "document_updated": doc["updated"],
            "use_working_draft": True,
        }).raise_for_status().json()["project"]
        amount(adopted["cost"], "0", count=0)
        amount(adopted["cost"]["related"], "22.4", count=4)
        origin = client.get(f"/api/costs/projects/{project.id}").raise_for_status().json()
        amount(origin, "23.9", count=10, pending=1, historical=1)
        amount(origin["recreation"], "21.4", count=3)
        amount(origin["by_kind"]["image"], "0.7", count=2)
        amount(origin["by_kind"]["tts"], "0.8", count=3)
        for url in ("/api/projects/page?page_size=1", "/api/projects/page?q=missing", "/api/projects"):
            totals = client.get(url).raise_for_status().json()["cost"]
            amount(totals, "23.9", count=10, pending=1, historical=1)

    validated = model_costs.validate_settings({"usd_to_cny": "6.7", "prices": prices})
    assert validated["prices"][-1]["price"] == "0"
    print("PASS: model cost settings, usage, FX snapshots, recovery, copy attribution and global totals")


if __name__ == "__main__":
    run_tests()
