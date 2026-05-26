"""
Core services for the AutoCode GPT Image2 desktop app.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import requests
import yaml


APP_NAME = "AutoCode GPT Image2"
DEFAULT_BASE_URL = "https://hd4.auto-code.net/v1"
DEFAULT_CONFIG = {
    "app_settings": {
        "language": "zh-CN",
        "base_url": DEFAULT_BASE_URL,
        "api_key": "",
        "responses_model": "gpt-5.5",
        "image_model": "gpt-image-2",
        "timeout": 300,
        "output_dir": "",
    },
    "generation_defaults": {
        "endpoint_mode": "images",
        "size": "1024x1024",
        "custom_width": 1024,
        "custom_height": 1024,
        "quality": "high",
        "background": "auto",
        "output_format": "png",
        "output_compression": 90,
        "moderation": "auto",
        "n": 1,
        "store": True,
        "stream": True,
        "tool_choice": "auto",
        "previous_response_id": "",
    },
}


@dataclass(frozen=True)
class AppPaths:
    app_dir: Path
    resource_dir: Path
    config_path: Path
    data_dir: Path
    output_dir: Path
    history_dir: Path
    references_dir: Path


def ensure_dirs(paths: AppPaths) -> None:
    paths.config_path.parent.mkdir(parents=True, exist_ok=True)
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    paths.output_dir.mkdir(parents=True, exist_ok=True)
    paths.history_dir.mkdir(parents=True, exist_ok=True)
    paths.references_dir.mkdir(parents=True, exist_ok=True)


def deep_merge(base: dict, override: dict) -> dict:
    merged = json.loads(json.dumps(base, ensure_ascii=False))
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(paths: AppPaths) -> dict:
    ensure_dirs(paths)
    if not paths.config_path.exists():
        save_config(paths, DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))

    try:
        with open(paths.config_path, "r", encoding="utf-8") as f:
            loaded = yaml.safe_load(f) or {}
        if not isinstance(loaded, dict):
            loaded = {}
        config = deep_merge(DEFAULT_CONFIG, loaded)
        prune_obsolete_config(config)
        if config != loaded:
            save_config(paths, config)
        return config
    except Exception:
        save_config(paths, DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))


def prune_obsolete_config(config: dict) -> None:
    config.pop("pricing", None)
    app_settings = config.get("app_settings")
    if isinstance(app_settings, dict):
        app_settings.pop("group_multiplier", None)


def save_config(paths: AppPaths, config: dict) -> None:
    ensure_dirs(paths)
    with open(paths.config_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, allow_unicode=True, sort_keys=False)


def public_config(config: dict) -> dict:
    safe = json.loads(json.dumps(config, ensure_ascii=False))
    api_key = safe.get("app_settings", {}).get("api_key") or ""
    safe["app_settings"]["api_key_saved"] = bool(api_key)
    safe["app_settings"]["api_key"] = mask_api_key(api_key)
    return safe


def mask_api_key(api_key: str) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 10:
        return "*" * len(api_key)
    return f"{api_key[:6]}...{api_key[-4:]}"


def normalize_base_url(base_url: str) -> str:
    base_url = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    if not base_url.endswith("/v1"):
        base_url = f"{base_url}/v1"
    return base_url


def sanitize_filename(value: str, fallback: str = "image") -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", value or "").strip(" ._")
    return value[:80] or fallback


def mime_for_path(path: Path, default: str = "image/png") -> str:
    mime, _ = mimetypes.guess_type(str(path))
    return mime or default


def file_to_data_url(path: str) -> str:
    p = Path(path)
    raw = p.read_bytes()
    mime = mime_for_path(p)
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def decode_data_url_or_b64(value: str) -> bytes:
    if not value:
        return b""
    if value.startswith("data:"):
        value = value.split(",", 1)[1]
    return base64.b64decode(value)


def build_size(payload: dict) -> str:
    size = payload.get("size") or "auto"
    if size == "custom":
        width = int(payload.get("custom_width") or 1024)
        height = int(payload.get("custom_height") or 1024)
        return f"{width}x{height}"
    return size


def validate_size(size: str) -> None:
    if size == "auto":
        return
    if not re.match(r"^\d+x\d+$", size):
        raise ValueError("尺寸格式应为 auto 或 WIDTHxHEIGHT")
    width, height = [int(x) for x in size.split("x", 1)]
    if width <= 0 or height <= 0 or width > 3840 or height > 3840:
        raise ValueError("宽高必须大于 0 且不超过 3840")
    if width % 16 != 0 or height % 16 != 0:
        raise ValueError("宽高必须是 16 的倍数")
    ratio = max(width, height) / min(width, height)
    if ratio > 3:
        raise ValueError("长短边比例不能超过 3:1")


def clean_generation_payload(payload: dict, config: dict) -> dict:
    defaults = config.get("generation_defaults", {})
    app_settings = config.get("app_settings", {})
    merged = {**defaults, **(payload or {})}
    prompt = str(merged.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("请输入绘图提示词")

    size = build_size(merged)
    validate_size(size)
    n = max(1, min(4, int(merged.get("n") or 1)))
    compression = max(0, min(100, int(merged.get("output_compression") or 90)))

    return {
        "endpoint_mode": merged.get("endpoint_mode") or "images",
        "prompt": prompt,
        "negative_prompt": str(merged.get("negative_prompt") or "").strip(),
        "model": merged.get("model") or app_settings.get("image_model") or "gpt-image-2",
        "responses_model": merged.get("responses_model") or app_settings.get("responses_model") or "gpt-5.5",
        "size": size,
        "quality": merged.get("quality") or "auto",
        "background": merged.get("background") or "auto",
        "output_format": merged.get("output_format") or "png",
        "output_compression": compression,
        "moderation": merged.get("moderation") or "auto",
        "response_format": "b64_json",
        "n": n,
        "store": bool(merged.get("store", True)),
        "stream": bool(merged.get("stream", True)),
        "tool_choice": merged.get("tool_choice") or "auto",
        "previous_response_id": str(merged.get("previous_response_id") or "").strip(),
        "reference_images": list(merged.get("reference_images") or []),
        "mask_image": str(merged.get("mask_image") or "").strip(),
    }


def auth_headers(config: dict) -> dict:
    api_key = config.get("app_settings", {}).get("api_key") or ""
    if not api_key:
        raise ValueError("请先在设置中填写 API Key")
    return {"Authorization": f"Bearer {api_key}"}


def save_output_image(paths: AppPaths, image_bytes: bytes, output_format: str, prompt: str, index: int) -> dict:
    ensure_dirs(paths)
    ext = (output_format or "png").lower()
    if ext == "jpg":
        ext = "jpeg"
    filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{sanitize_filename(prompt[:32])}_{index + 1}.{ext}"
    out_path = paths.output_dir / filename
    out_path.write_bytes(image_bytes)
    return {
        "path": str(out_path),
        "name": filename,
        "data_url": f"data:image/{ext};base64,{base64.b64encode(image_bytes).decode('ascii')}",
    }


def save_history(paths: AppPaths, record: dict) -> dict:
    ensure_dirs(paths)
    history_path = paths.history_dir / "history.json"
    items = []
    if history_path.exists():
        try:
            items = json.loads(history_path.read_text(encoding="utf-8"))
            if not isinstance(items, list):
                items = []
        except Exception:
            items = []
    items.insert(0, record)
    items = items[:200]
    history_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def load_history(paths: AppPaths) -> list:
    history_path = paths.history_dir / "history.json"
    if not history_path.exists():
        return []
    try:
        items = json.loads(history_path.read_text(encoding="utf-8"))
        return items if isinstance(items, list) else []
    except Exception:
        return []


def clear_history(paths: AppPaths) -> None:
    history_path = paths.history_dir / "history.json"
    if history_path.exists():
        history_path.write_text("[]", encoding="utf-8")


class Image2Client:
    def __init__(self, paths: AppPaths, config: dict, progress: Callable[[dict], None] | None = None):
        configured_output = str(config.get("app_settings", {}).get("output_dir") or "").strip()
        if configured_output:
            output_dir = Path(configured_output)
            if not output_dir.is_absolute():
                output_dir = paths.app_dir / output_dir
            self.paths = AppPaths(
                app_dir=paths.app_dir,
                resource_dir=paths.resource_dir,
                config_path=paths.config_path,
                data_dir=paths.data_dir,
                output_dir=output_dir,
                history_dir=paths.history_dir,
                references_dir=paths.references_dir,
            )
        else:
            self.paths = paths
        self.config = config
        self.progress = progress or (lambda event: None)
        self.base_url = normalize_base_url(config.get("app_settings", {}).get("base_url"))
        self.timeout = int(config.get("app_settings", {}).get("timeout") or 300)

    def generate(self, payload: dict) -> dict:
        params = clean_generation_payload(payload, self.config)
        mode = params["endpoint_mode"]
        if mode == "responses":
            result = self._responses(params)
        elif params["reference_images"] or params["mask_image"] or mode == "edits":
            result = self._edits(params)
        else:
            result = self._generations(params)

        record = {
            "id": f"img_{int(time.time() * 1000)}",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "prompt": params["prompt"],
            "params": {k: v for k, v in params.items() if k not in {"reference_images"}},
            "reference_images": params["reference_images"],
            "outputs": result.get("outputs", []),
            "response_id": result.get("response_id", ""),
            "revised_prompt": result.get("revised_prompt", ""),
        }
        save_history(self.paths, record)
        result["record"] = record
        return result

    def _generations(self, params: dict) -> dict:
        self.progress({"type": "status", "message": "正在请求 Images API 文生图..."})
        body = {
            "model": params["model"],
            "prompt": self._joined_prompt(params),
            "n": params["n"],
            "size": params["size"],
            "quality": params["quality"],
            "background": params["background"],
            "output_format": params["output_format"],
            "output_compression": params["output_compression"],
            "moderation": params["moderation"],
            "response_format": "b64_json",
        }
        response = requests.post(
            f"{self.base_url}/images/generations",
            headers={**auth_headers(self.config), "Content-Type": "application/json"},
            json=body,
            timeout=self.timeout,
        )
        data = self._parse_response(response)
        outputs = self._save_images_api_outputs(data, params)
        return {
            "success": True,
            "message": f"生成完成，共 {len(outputs)} 张",
            "outputs": outputs,
            "raw": self._thin_raw(data),
            "revised_prompt": self._first_revised_prompt(data),
        }

    def _edits(self, params: dict) -> dict:
        refs = [str(p) for p in params.get("reference_images") or [] if str(p).strip()]
        if not refs:
            raise ValueError("图生图/编辑模式需要至少一张参考图")
        for image_path in refs:
            if not Path(image_path).exists():
                raise ValueError(f"参考图不存在: {image_path}")
        if params["mask_image"] and not Path(params["mask_image"]).exists():
            raise ValueError(f"蒙版不存在: {params['mask_image']}")

        self.progress({"type": "status", "message": "正在上传参考图并请求 Images edits..."})
        files = []
        handles = []
        try:
            for image_path in refs:
                p = Path(image_path)
                h = open(p, "rb")
                handles.append(h)
                field_name = "image" if not files else "image[]"
                files.append((field_name, (p.name, h, mime_for_path(p))))
            if params["mask_image"]:
                p = Path(params["mask_image"])
                h = open(p, "rb")
                handles.append(h)
                files.append(("mask", (p.name, h, mime_for_path(p))))

            form = {
                "model": params["model"],
                "prompt": self._joined_prompt(params),
                "n": str(params["n"]),
                "size": params["size"],
                "quality": params["quality"],
                "background": params["background"],
                "output_format": params["output_format"],
                "output_compression": str(params["output_compression"]),
                "response_format": "b64_json",
            }
            response = requests.post(
                f"{self.base_url}/images/edits",
                headers=auth_headers(self.config),
                data=form,
                files=files,
                timeout=self.timeout,
            )
        finally:
            for handle in handles:
                handle.close()

        data = self._parse_response(response)
        outputs = self._save_images_api_outputs(data, params)
        return {
            "success": True,
            "message": f"编辑完成，共 {len(outputs)} 张",
            "outputs": outputs,
            "raw": self._thin_raw(data),
            "revised_prompt": self._first_revised_prompt(data),
        }

    def _responses(self, params: dict) -> dict:
        self.progress({"type": "status", "message": "正在请求 Responses image_generation..."})
        tool = {
            "type": "image_generation",
            "model": params["model"],
            "size": params["size"],
            "quality": params["quality"],
            "output_format": params["output_format"],
            "output_compression": params["output_compression"],
            "background": params["background"],
        }
        body = {
            "model": params["responses_model"],
            "stream": params["stream"],
            "store": params["store"],
            "tool_choice": params["tool_choice"],
            "input": [
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": self._joined_prompt(params)}],
                }
            ],
            "tools": [tool],
        }
        if params["previous_response_id"]:
            body["previous_response_id"] = params["previous_response_id"]

        if params["stream"]:
            return self._responses_stream(body, params)

        response = requests.post(
            f"{self.base_url}/responses",
            headers={**auth_headers(self.config), "Content-Type": "application/json"},
            json=body,
            timeout=self.timeout,
        )
        data = self._parse_response(response)
        outputs = self._save_response_outputs(data, params)
        return {
            "success": True,
            "message": f"Responses 生成完成，共 {len(outputs)} 张",
            "outputs": outputs,
            "raw": self._thin_raw(data),
            "response_id": data.get("id", ""),
        }

    def _responses_stream(self, body: dict, params: dict) -> dict:
        response = requests.post(
            f"{self.base_url}/responses",
            headers={**auth_headers(self.config), "Content-Type": "application/json"},
            json=body,
            stream=True,
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            self._parse_response(response)

        final_items = []
        completed = None
        response_id = ""
        current_event = ""
        data_lines = []

        def flush_event() -> None:
            nonlocal completed, response_id, data_lines, current_event, final_items
            if not data_lines:
                return
            raw_data = "\n".join(data_lines).strip()
            data_lines = []
            if raw_data == "[DONE]":
                return
            try:
                event_data = json.loads(raw_data)
            except Exception:
                return

            event_type = event_data.get("type") or current_event
            if event_type == "response.created":
                response_id = event_data.get("response", {}).get("id", response_id)
                self.progress({"type": "status", "message": "响应已创建，等待图片工具输出..."})
            elif event_type == "response.image_generation_call.partial_image":
                preview = event_data.get("partial_image_b64")
                if preview:
                    self.progress({"type": "partial_image", "image": f"data:image/{params['output_format']};base64,{preview}"})
            elif event_type == "response.output_item.done":
                item = event_data.get("item") or {}
                if item.get("type") == "image_generation_call" and item.get("result"):
                    final_items.append(item)
                    self.progress({"type": "status", "message": "收到最终图片，正在等待完成事件..."})
            elif event_type in {"response.completed", "response.done"}:
                completed = event_data.get("response") or event_data
                response_id = completed.get("id", response_id)
            elif event_type == "response.failed":
                error = event_data.get("response", {}).get("error", {})
                raise RuntimeError(error.get("message") or "Responses 生成失败")

        for raw_line in response.iter_lines(decode_unicode=True):
            if raw_line is None:
                continue
            line = raw_line.strip()
            if not line:
                flush_event()
                current_event = ""
                continue
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        flush_event()

        if completed:
            for item in completed.get("output") or []:
                if item.get("type") == "image_generation_call" and item.get("result"):
                    final_items.append(item)

        unique_items = []
        seen = set()
        for item in final_items:
            key = item.get("id") or item.get("result", "")[:32]
            if key not in seen:
                seen.add(key)
                unique_items.append(item)

        if not unique_items:
            raise RuntimeError("Responses 已结束，但未收到 image_generation_call.result 最终图片")

        outputs = []
        for index, item in enumerate(unique_items):
            image_bytes = decode_data_url_or_b64(item.get("result") or "")
            outputs.append(save_output_image(self.paths, image_bytes, item.get("output_format") or params["output_format"], params["prompt"], index))

        return {
            "success": True,
            "message": f"Responses 流式生成完成，共 {len(outputs)} 张",
            "outputs": outputs,
            "response_id": response_id,
        }

    def _joined_prompt(self, params: dict) -> str:
        if params.get("negative_prompt"):
            return f"{params['prompt']}\n\n避免: {params['negative_prompt']}"
        return params["prompt"]

    def _parse_response(self, response: requests.Response) -> dict:
        try:
            data = response.json()
        except Exception:
            data = {"error": {"message": response.text[:1000]}}
        if response.status_code >= 400:
            error = data.get("error") if isinstance(data, dict) else None
            message = error.get("message") if isinstance(error, dict) else response.text
            raise RuntimeError(f"HTTP {response.status_code}: {message}")
        return data

    def _save_images_api_outputs(self, data: dict, params: dict) -> list:
        outputs = []
        for index, item in enumerate(data.get("data") or []):
            b64 = item.get("b64_json") or item.get("url", "")
            if not b64:
                continue
            image_bytes = decode_data_url_or_b64(b64)
            outputs.append(save_output_image(self.paths, image_bytes, params["output_format"], params["prompt"], index))
            self.progress({"type": "final_image", "image": outputs[-1]["data_url"], "path": outputs[-1]["path"]})
        if not outputs:
            raise RuntimeError("接口未返回 data[].b64_json 图片结果")
        return outputs

    def _save_response_outputs(self, data: dict, params: dict) -> list:
        response_obj = data.get("response") if "response" in data else data
        outputs = []
        for item in response_obj.get("output") or []:
            if item.get("type") == "image_generation_call" and item.get("result"):
                image_bytes = decode_data_url_or_b64(item["result"])
                outputs.append(save_output_image(self.paths, image_bytes, item.get("output_format") or params["output_format"], params["prompt"], len(outputs)))
        if not outputs:
            raise RuntimeError("Responses 响应中未找到 output[].image_generation_call.result")
        return outputs

    def _thin_raw(self, data: dict) -> dict:
        raw = json.loads(json.dumps(data, ensure_ascii=False))
        for item in raw.get("data") or []:
            if isinstance(item, dict) and item.get("b64_json"):
                item["b64_json"] = f"<base64 {len(item['b64_json'])} chars>"
        output = raw.get("output") or raw.get("response", {}).get("output") or []
        for item in output:
            if isinstance(item, dict) and item.get("result"):
                item["result"] = f"<base64 {len(item['result'])} chars>"
        return raw

    def _first_revised_prompt(self, data: dict) -> str:
        for item in data.get("data") or []:
            if item.get("revised_prompt"):
                return item["revised_prompt"]
        return ""
