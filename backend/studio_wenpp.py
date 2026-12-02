"""Automated WenPP (http://www.wenpipi.com/sim) similarity check via Ego Lite."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any

WENPP_URL = "http://www.wenpipi.com/sim"
DEFAULT_THRESHOLD = 10.0
DEFAULT_EGO_PATH = Path(r"C:\Users\m1368\.local\share\ego\active_version_dir\ego-browser.exe")

_EGO_SCRIPT = r'''
import fs from "node:fs/promises";
import path from "node:path";

const payloadPath = __PAYLOAD_PATH__;
const rawPayload = JSON.parse(await fs.readFile(payloadPath, "utf8"));
const { url, sourceText, candidateText, evidencePath, timeoutMs = 45000 } = rawPayload;

let task = null;
const result = {
  status: "error",
  similarity: null,
  flagged_phrases: [],
  raw_result_text: "",
  message: "",
};

try {
  task = await taskSpace(`wenpp-check-${Date.now()}`);
  const page = task.page("p1");
  await page.goto(url, { waitUntil: "commit", timeout: 30000 });
  await page.waitForSelector("#content1", { timeout: 20000 });
  await page.waitForSelector("#content2", { timeout: 20000 });

  await page.evaluate(({ left, right }) => {
    const c1 = document.querySelector("#content1");
    const c2 = document.querySelector("#content2");
    if (!c1 || !c2) throw new Error("未找到文PP输入框 #content1 / #content2");
    c1.value = left;
    c2.value = right;
    c1.dispatchEvent(new Event("input", { bubbles: true }));
    c1.dispatchEvent(new Event("change", { bubbles: true }));
    c2.dispatchEvent(new Event("input", { bubbles: true }));
    c2.dispatchEvent(new Event("change", { bubbles: true }));
  }, { left: sourceText, right: candidateText });

  await page.waitForTimeout(400);
  await page.evaluate(() => {
    const btn = document.querySelector("button.jianceBtC") || document.querySelector("button[onclick*='StartHetuEngine']");
    if (btn) btn.click();
    else if (typeof window.StartHetuEngine === "function") window.StartHetuEngine();
    else throw new Error("未找到文PP开始检测按钮");
  });

  const startedAt = Date.now();
  while (Date.now() - startedAt < timeoutMs) {
    await page.waitForTimeout(1200);
    const probe = await page.evaluate(() => {
      const bodyText = (document.body?.innerText || "").trim();
      const dialogs = Array.from(document.querySelectorAll(".dialogBox, .layui-layer, .modal, [role='dialog']"))
        .filter((el) => {
          const style = window.getComputedStyle(el);
          return style.display !== "none" && style.visibility !== "hidden" && el.offsetHeight > 20;
        })
        .map((el) => (el.innerText || "").trim())
        .join("\n");

      const checkText = `${dialogs}\n${bodyText.slice(0, 2000)}`;
      if (/请先登录|扫码登录|微信登录|人机验证|滑块验证|输入验证码/.test(dialogs) || /请先登录|扫码登录/.test(bodyText)) {
        return { state: "needs_user_action", reason: dialogs || "文PP需要人工登录或验证码验证" };
      }

      // Look for actual similarity output in result containers or page text
      const simMatch = bodyText.match(/(?:文本)?相似度[：:\s]*(\d+(?:\.\d+)?)\s*[%％]/);
      const resultNode = document.querySelector("#resultDivId, #resultDiv, .sim-result, #simResult, .result-box, #compareResult");
      const resultText = (resultNode?.innerText || "").trim();
      const hasComputing = /正在检测|检测中|计算中|请稍候/.test(bodyText);

      if (simMatch && !hasComputing) {
        return {
          state: "done",
          similarity: Number(simMatch[1]),
          resultText: resultText || bodyText.slice(0, 3000),
        };
      }
      return { state: "pending", hasComputing };
    });

    if (probe.state === "needs_user_action") {
      result.status = "needs_user_action";
      result.message = probe.reason || "文PP页面需要人工登录或验证码";
      break;
    }

    if (probe.state === "done") {
      // Expand full result view if available
      await page.evaluate(() => {
        if (typeof window.ShowTotalResult === "function") {
          try { window.ShowTotalResult(); } catch (_) {}
        } else {
          const btn = document.querySelector("button[onclick*='ShowTotalResult']");
          if (btn) btn.click();
        }
      });
      await page.waitForTimeout(800);

      const extracted = await page.evaluate(() => {
        const bodyText = (document.body?.innerText || "").trim();
        const simMatch = bodyText.match(/(?:文本)?相似度[：:\s]*(\d+(?:\.\d+)?)\s*[%％]/);
        const flagged = [];
        const seen = new Set();
        const candidates = document.querySelectorAll(
          "#resultDivId span, #resultDivId font, #resultDiv span, #resultDiv font, .sim-result span, .sim-result font, .red, .same, [style*='color:red'], [style*='color: red'], [style*='#ff'], [style*='rgb(255']"
        );
        for (const el of candidates) {
          const style = window.getComputedStyle(el);
          const color = (style.color || "").toLowerCase();
          const bg = (style.backgroundColor || "").toLowerCase();
          const attrStyle = (el.getAttribute("style") || "").toLowerCase();
          const cls = (el.className || "").toString().toLowerCase();
          const isHighlight =
            cls.includes("red") ||
            cls.includes("same") ||
            attrStyle.includes("red") ||
            attrStyle.includes("#ff") ||
            /rgb\(\s*(?:2[0-5]\d|1[89]\d)\s*,\s*(?:[0-9]|[1-8]\d)\s*,\s*(?:[0-9]|[1-8]\d)/.test(color) ||
            /rgb\(\s*255\s*,\s*(?:1\d\d|2[0-3]\d)/.test(bg);
          if (!isHighlight) continue;
          const t = (el.innerText || "").replace(/\s+/g, " ").trim();
          if (t.length >= 4 && !/^\d+(?:\.\d+)?%$/.test(t) && !seen.has(t)) {
            seen.add(t);
            flagged.push(t);
          }
        }
        return {
          similarity: simMatch ? Number(simMatch[1]) : null,
          flagged_phrases: flagged.slice(0, 60),
          raw_result_text: bodyText.slice(0, 3000),
        };
      });

      result.status = "completed";
      result.similarity = extracted.similarity;
      result.flagged_phrases = extracted.flagged_phrases;
      result.raw_result_text = extracted.raw_result_text;
      result.message = "文PP检测完成";
      break;
    }
  }

  if (result.status === "error" && !result.message) {
    result.message = "文PP检测超时，未读取到相似度结果";
  }

  if (evidencePath) {
    await fs.mkdir(path.dirname(evidencePath), { recursive: true });
    await page.screenshot({ path: evidencePath, fullPage: true });
  }
} catch (err) {
  result.status = "error";
  result.message = err?.message || String(err);
} finally {
  if (task) {
    try { await task.finish({ keep: [] }); } catch (_) {}
  }
}

console.log("__WENPP_RESULT_JSON__" + JSON.stringify(result));
'''


def find_ego_browser() -> str | None:
    """Locate ego-browser executable from PATH or default Windows install dir."""
    found = shutil.which("ego-browser")
    if found:
        return found
    if DEFAULT_EGO_PATH.is_file():
        return str(DEFAULT_EGO_PATH)
    return None


def _sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_wenpp_result(
    raw_payload: dict[str, Any],
    *,
    source_sha256: str,
    copy_sha256: str,
    evidence_path: Path | None = None,
    threshold: float = DEFAULT_THRESHOLD,
) -> dict[str, Any]:
    """Normalize and validate raw WenPP browser output against strict < 10% threshold."""
    status = str(raw_payload.get("status") or "error").strip()
    raw_sim = raw_payload.get("similarity")
    similarity: float | None = None
    if isinstance(raw_sim, (int, float)) and not isinstance(raw_sim, bool):
        val = float(raw_sim)
        if 0.0 <= val <= 100.0:
            similarity = round(val, 2)

    flagged = [
        str(item).strip()
        for item in (raw_payload.get("flagged_phrases") or [])
        if str(item).strip()
    ]
    checked_at = datetime.now(timezone.utc).isoformat()
    ev_path_str = str(evidence_path) if evidence_path and evidence_path.is_file() else ""
    ev_hash = _sha256_file(evidence_path) if evidence_path and evidence_path.is_file() else ""

    if status == "completed" and similarity is None:
        status = "error"
        message = "文PP页面未返回有效相似度数值，请人工核对截图"
    else:
        message = str(raw_payload.get("message") or "").strip()

    passed = bool(status == "completed" and similarity is not None and similarity < threshold)
    return {
        "status": status,
        "metric": "相似度",
        "threshold": threshold,
        "similarity": similarity,
        "passed": passed,
        "flagged_phrases": flagged,
        "checked_at": checked_at,
        "source_sha256": source_sha256,
        "copy_sha256": copy_sha256,
        "evidence_path": ev_path_str,
        "evidence_sha256": ev_hash,
        "message": message or ("文PP检测通过" if passed else "文PP检测未通过"),
    }


def run_wenpp_check(
    source_text: str,
    candidate_text: str,
    *,
    evidence_path: Path | str | None = None,
    url: str = WENPP_URL,
    threshold: float = DEFAULT_THRESHOLD,
    timeout_sec: int = 60,
) -> dict[str, Any]:
    """Execute real WenPP similarity check in a background Ego Lite task space."""
    src = str(source_text or "").strip()
    cand = str(candidate_text or "").strip()
    if not src or not cand:
        raise ValueError("原文和待检文案都不能为空")

    source_sha = _sha256_text(src)
    copy_sha = _sha256_text(cand)
    ego_bin = find_ego_browser()
    if not ego_bin:
        return parse_wenpp_result(
            {"status": "error", "message": "未找到本机 ego-browser，请确认已安装 Ego Lite"},
            source_sha256=source_sha,
            copy_sha256=copy_sha,
            threshold=threshold,
        )

    ev_path = Path(evidence_path).resolve() if evidence_path else None
    with tempfile.TemporaryDirectory(prefix="wenpp-ego-") as tmp_dir:
        tmp = Path(tmp_dir)
        payload_file = tmp / "input.json"
        script_file = tmp / "run.mjs"
        payload_file.write_text(
            json.dumps(
                {
                    "url": url,
                    "sourceText": src,
                    "candidateText": cand,
                    "evidencePath": str(ev_path) if ev_path else "",
                    "timeoutMs": max(15000, (timeout_sec - 10) * 1000),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        script_src = _EGO_SCRIPT.replace("__PAYLOAD_PATH__", json.dumps(str(payload_file)))
        script_file.write_text(script_src, encoding="utf-8")

        import_uri = script_file.resolve().as_uri()
        try:
            proc = subprocess.run(
                [ego_bin, "nodejs", "-e", f"await import('{import_uri}')"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
            )
        except subprocess.TimeoutExpired:
            return parse_wenpp_result(
                {"status": "error", "message": f"Ego Lite 执行文PP检测超时（{timeout_sec} 秒）"},
                source_sha256=source_sha,
                copy_sha256=copy_sha,
                evidence_path=ev_path,
                threshold=threshold,
            )

        combined = f"{proc.stdout or ''}\n{proc.stderr or ''}"
        marker = "__WENPP_RESULT_JSON__"
        idx = combined.rfind(marker)
        if idx < 0:
            err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            return parse_wenpp_result(
                {"status": "error", "message": f"文PP脚本未返回结构化结果：{err_tail or '未知错误'}"},
                source_sha256=source_sha,
                copy_sha256=copy_sha,
                evidence_path=ev_path,
                threshold=threshold,
            )
        json_line = combined[idx + len(marker) :].splitlines()[0].strip()
        try:
            raw_payload = json.loads(json_line)
        except (ValueError, TypeError) as exc:
            return parse_wenpp_result(
                {"status": "error", "message": f"文PP结果解析失败：{exc}"},
                source_sha256=source_sha,
                copy_sha256=copy_sha,
                evidence_path=ev_path,
                threshold=threshold,
            )

        return parse_wenpp_result(
            raw_payload,
            source_sha256=source_sha,
            copy_sha256=copy_sha,
            evidence_path=ev_path,
            threshold=threshold,
        )
