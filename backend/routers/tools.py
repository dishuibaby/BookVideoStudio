"""Standalone lab & tool routes (image, audio, subtitle) sharing studio engines."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile

import core_bridge as bridge
from app.core import uid
from app.providers import API


def create_tools_router(d: SimpleNamespace) -> APIRouter:
    router = APIRouter()
    store = d.store
    tasks = d.tasks
    prompts = d.prompts

    @router.post("/api/lab/image")
    @d.queue_dispatch.operation("lab_image", "model prompt ratio resolution style_id reference")
    async def api_lab_image(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        prompt_text = str(payload.get("prompt") or "").strip()
        if not prompt_text:
            raise HTTPException(status_code=400, detail="请先输入绘图提示词")
        ratio = str(payload.get("ratio") or "9:16").strip()
        resolution = str(payload.get("resolution") or "2K").strip()
        style_id = str(payload.get("style_id") or "none").strip()
        raw_ref = str(payload.get("reference") or "").strip()
        ref_path = d.managed_file(raw_ref, "lab", "uploads", "projects") if raw_ref else ""

        async def work(token, update):
            cfg = bridge.resolve_model("image", str(payload.get("model") or ""))
            style = prompts.style(style_id, store.setting("custom_styles", []))
            composed = prompts.compose(prompt_text, style)
            neg = style.get("negativePrompt", "")
            update("正在实验室生图…", stage=0, percent=30)
            api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
            info = await d.limited(
                "image", api.image,
                composed,
                neg,
                ratio,
                resolution,
                store.root / "lab" / "images",
                "lab/image/" + uid()[:8],
                reference=ref_path,
                force=True,
            )
            store.lab_add("image", info["path"], {**info, "source": {
                "prompt": prompt_text, "ratio": ratio, "resolution": resolution, "style": style_id, "model": cfg["model"],
            }})
            update("实验室生图完成", stage=1, percent=100)
            return info

        rec = tasks.submit("lab_image", work, initial_message="正在生成测试图片…")
        return d.task_submission(rec)

    @router.post("/api/lab/tts")
    @d.queue_dispatch.operation("lab_tts", "model speed text voice_id")
    async def api_lab_tts(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        text = str(payload.get("text") or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="请先输入配音文案")
        voice_id = str(payload.get("voice_id") or "male-qn-qingse").strip()
        speed = float(payload.get("speed") or 1.0)

        async def work(token, update):
            cfg = bridge.resolve_model("tts", str(payload.get("model") or ""))
            update("正在等待配音模型返回音频", stage=0, percent=30, phase="tts_render")
            api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
            info = await d.limited(
                "tts", api.synthesize,
                text,
                voice_id,
                speed,
                store.root / "lab" / "audio",
                "lab/tts/" + uid()[:8],
                force=True,
            )
            update("正在写入配音结果", phase="write")
            store.lab_add("tts", info["path"], {**info, "source": {
                "text": text, "voice": voice_id, "speed": speed, "model": cfg["model"],
            }})
            update("实验室配音完成", stage=1, percent=100)
            return info

        rec = tasks.submit("lab_tts", work, phase="prepare", initial_message="正在合成测试配音…")
        return d.task_submission(rec)

    @router.post("/api/tools/image/generate")
    async def api_tools_image_generate(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        mapped = dict(payload)
        if "aspect_ratio" in payload and "ratio" not in payload:
            mapped["ratio"] = payload["aspect_ratio"]
        if "style" in payload and "style_id" not in payload:
            mapped["style_id"] = payload["style"]
        return await api_lab_image(mapped)

    @router.post("/api/tools/audio/generate")
    async def api_tools_audio_generate(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        mapped = dict(payload)
        if "voice" in payload and "voice_id" not in payload:
            mapped["voice_id"] = payload["voice"]
        return await api_lab_tts(mapped)

    @router.post("/api/tools/subtitle/transcribe")
    async def api_tools_subtitle_transcribe(
        file: UploadFile = File(...),
        asr_engine: str = Form(""),
        model: str = Form(""),
        language: str = Form("zh"),
        max_chars: int = Form(9),
        single_line: bool = Form(True),
        strip_punct: bool | None = Form(None),
        remove_punctuation: bool | None = Form(None),
        cal_mode: str = Form(""),
        calibration_mode: str = Form(""),
        calibrate_mode: str = Form(""),
        ref_text: str = Form(""),
        reference_text: str = Form(""),
        llm_profile_id: str = Form(""),
        llm_model: str = Form(""),
        project_id: str = Form(""),
        merge_short_sec: float = Form(0),
    ) -> dict[str, Any]:
        eff_strip = strip_punct if strip_punct is not None else (remove_punctuation if remove_punctuation is not None else True)
        eff_cal = (calibration_mode or calibrate_mode or cal_mode or "none").strip()
        eff_ref = (reference_text or ref_text or "").strip()
        return await d.api_whisper_transcribe(
            file=file,
            asr_engine=asr_engine,
            model=model,
            language=language,
            max_chars=max_chars,
            single_line=single_line,
            strip_punct=bool(eff_strip),
            cal_mode=eff_cal,
            ref_text=eff_ref,
            llm_profile_id=llm_profile_id,
            llm_model=llm_model,
            project_id=project_id,
            merge_short_sec=merge_short_sec,
        )

    @router.post("/api/tools/subtitle/calibrate")
    async def api_tools_subtitle_calibrate(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        mapped = dict(payload)
        if "reference_text" in payload and "ref_text" not in payload:
            mapped["ref_text"] = payload["reference_text"]
        if "remove_punctuation" in payload and "strip_punct" not in payload:
            mapped["strip_punct"] = payload["remove_punctuation"]
        return await d.api_whisper_calibrate(mapped)

    @router.post("/api/tools/subtitle/resegment")
    def api_subtitle_resegment(payload: dict[str, Any] = Body(...)):
        rows = payload.get("cues")
        if not isinstance(rows, list) or not rows:
            raise HTTPException(status_code=400, detail="没有可重新断句的字幕")
        try:
            limit = min(24, max(4, int(payload.get("max_chars", 18))))
            short = round(max(0.0, min(3.0, float(payload.get("merge_short_sec", 0)))) * 1_000_000)
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="断句参数无效") from exc
        groups = []
        cursor = 0
        for index, row in enumerate(rows):
            a, b, text = (row.get(k) for k in ("start_us", "end_us", "text")) if isinstance(row, dict) else (None, None, None)
            if type(a) is not int or type(b) is not int or not cursor <= a < b or not isinstance(text, str) or not text.strip():
                raise HTTPException(status_code=400, detail=f"第 {index + 1} 条字幕时间或文字无效")
            cursor = b
            text = text.strip()
            if payload.get("strip_punct"):
                text = text.rstrip("，。；、,!?！？") or text
            if groups and a - groups[-1][1] <= 200_000 and min(b - a, groups[-1][1] - groups[-1][0]) < short:
                combined = groups[-1][2] + " " + text
                if len(combined) <= limit:
                    groups[-1] = (groups[-1][0], b, combined)
                    continue
            groups.append((a, b, text))
        cues = []
        for start_us, end_us, text in groups:
            cues.extend(d.split_timed_cues(text, start_us, end_us, limit, "resegmented"))
        return {"cues": cues}

    return router
