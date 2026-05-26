"""
pywebview entry point and JavaScript API bridge.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

import webview

from core import (
    APP_NAME,
    AppPaths,
    Image2Client,
    clear_history,
    load_config,
    load_history,
    public_config,
    save_config,
)


if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR)).resolve()
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    RESOURCE_DIR = APP_DIR

PATHS = AppPaths(
    app_dir=APP_DIR,
    resource_dir=RESOURCE_DIR,
    config_path=APP_DIR / "config" / "setting.yaml",
    data_dir=APP_DIR / "data",
    output_dir=APP_DIR / "data" / "output",
    history_dir=APP_DIR / "data" / "history",
    references_dir=APP_DIR / "data" / "references",
)
WEBUI_INDEX = RESOURCE_DIR / "webui" / "index.html"


class AppApi:
    def __init__(self):
        self._window = None
        self._job_lock = threading.Lock()
        self._busy = False

    def _emit(self, event: dict) -> None:
        if not self._window:
            return
        payload = json.dumps(event, ensure_ascii=False)
        try:
            self._window.evaluate_js(f"window.__image2FromPython && window.__image2FromPython({payload});")
        except Exception as exc:
            print(f"emit failed: {exc}")

    def get_initial_state(self, payload=None) -> dict:
        try:
            config = load_config(PATHS)
            return {
                "success": True,
                "data": {
                    "config": public_config(config),
                    "history": load_history(PATHS),
                    "paths": {
                        "app_dir": str(PATHS.app_dir),
                        "output_dir": str(PATHS.output_dir),
                        "config_path": str(PATHS.config_path),
                    },
                },
            }
        except Exception as exc:
            return {"success": False, "message": f"初始化失败: {exc}"}

    def save_settings(self, payload: dict) -> dict:
        try:
            if not isinstance(payload, dict):
                return {"success": False, "message": "设置参数无效"}
            config = load_config(PATHS)

            app_settings = payload.get("app_settings")
            if isinstance(app_settings, dict):
                current_key = config.get("app_settings", {}).get("api_key", "")
                for key, value in app_settings.items():
                    if key == "api_key" and (not value or str(value).startswith("*") or "..." in str(value)):
                        value = current_key
                    config.setdefault("app_settings", {})[key] = value

            defaults = payload.get("generation_defaults")
            if isinstance(defaults, dict):
                config.setdefault("generation_defaults", {}).update(defaults)

            save_config(PATHS, config)
            return {"success": True, "message": "设置已保存", "data": {"config": public_config(config)}}
        except Exception as exc:
            return {"success": False, "message": f"保存设置失败: {exc}"}

    def pick_reference_images(self, payload=None) -> dict:
        try:
            if self._window is None:
                return {"success": False, "message": "窗口未初始化"}
            files = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=True,
                file_types=("图片文件 (*.png;*.jpg;*.jpeg;*.webp)", "所有文件 (*.*)"),
            )
            return {"success": True, "data": {"files": [str(f) for f in files] if files else []}}
        except Exception as exc:
            return {"success": False, "message": f"选择图片失败: {exc}"}

    def pick_mask_image(self, payload=None) -> dict:
        try:
            if self._window is None:
                return {"success": False, "message": "窗口未初始化"}
            files = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("图片文件 (*.png;*.jpg;*.jpeg;*.webp)", "所有文件 (*.*)"),
            )
            return {"success": True, "data": {"file": str(files[0]) if files else ""}}
        except Exception as exc:
            return {"success": False, "message": f"选择蒙版失败: {exc}"}

    def choose_output_dir(self, payload=None) -> dict:
        try:
            if self._window is None:
                return {"success": False, "message": "窗口未初始化"}
            folders = self._window.create_file_dialog(webview.FOLDER_DIALOG)
            if not folders:
                return {"success": True, "data": {"output_dir": ""}}
            config = load_config(PATHS)
            config.setdefault("app_settings", {})["output_dir"] = str(folders[0])
            save_config(PATHS, config)
            return {"success": True, "data": {"output_dir": str(folders[0])}}
        except Exception as exc:
            return {"success": False, "message": f"选择输出目录失败: {exc}"}

    def generate_image(self, payload: dict) -> dict:
        if not self._job_lock.acquire(blocking=False):
            return {"success": False, "message": "已有生成任务正在运行"}
        try:
            self._busy = True
            config = load_config(PATHS)
            self._emit({"type": "job_started"})
            client = Image2Client(PATHS, config, self._emit)
            result = client.generate(payload or {})
            self._emit({"type": "job_done", "result": result})
            return result
        except Exception as exc:
            result = {"success": False, "message": str(exc)}
            self._emit({"type": "job_failed", "message": str(exc)})
            return result
        finally:
            self._busy = False
            self._job_lock.release()

    def get_history(self, payload=None) -> dict:
        try:
            return {"success": True, "data": {"history": load_history(PATHS)}}
        except Exception as exc:
            return {"success": False, "message": f"读取历史失败: {exc}"}

    def clear_history(self, payload=None) -> dict:
        try:
            clear_history(PATHS)
            return {"success": True, "message": "历史已清空"}
        except Exception as exc:
            return {"success": False, "message": f"清空历史失败: {exc}"}

    def reveal_path(self, payload: dict) -> dict:
        try:
            path = Path((payload or {}).get("path") or PATHS.output_dir).resolve()
            target = path if path.exists() else path.parent
            if not target.exists():
                return {"success": False, "message": f"路径不存在: {path}"}
            if sys.platform.startswith("win"):
                flags = subprocess.CREATE_NO_WINDOW
                if path.exists() and path.is_file():
                    subprocess.Popen(["explorer", f"/select,{str(path)}"], creationflags=flags)
                else:
                    subprocess.Popen(["explorer", str(target)], creationflags=flags)
            else:
                subprocess.Popen(["xdg-open", str(target)])
            return {"success": True, "message": "已打开位置"}
        except Exception as exc:
            return {"success": False, "message": f"打开位置失败: {exc}"}


def ensure_config_exists() -> None:
    load_config(PATHS)


def main() -> None:
    ensure_config_exists()
    api = AppApi()
    window = webview.create_window(
        APP_NAME,
        url=str(WEBUI_INDEX),
        js_api=api,
        width=1320,
        height=860,
        min_size=(1040, 680),
        text_select=True,
    )
    api._window = window
    webview.start(debug=False)


if __name__ == "__main__":
    main()
