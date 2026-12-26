"""配置与模型注册表加载：运行期文件放用户可写目录，包内仅放只读模板。"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Dict, Optional

import yaml

from moma_billing.models import ModelSpec

APP_NAME = "MomaBilling"
ASSETS_DIR = Path(__file__).parent / "assets"


def default_config_dir() -> Path:
    env = os.environ.get("MOMA_BILLING_CONFIG_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path.home() / ".config" / APP_NAME


def ensure_defaults(config_dir: Optional[Path] = None) -> Path:
    """首次运行复制默认 config.yaml / models.yaml 到用户可写目录。"""
    cdir = Path(config_dir) if config_dir else default_config_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    for name in ("config.yaml", "models.yaml"):
        target = cdir / name
        if not target.exists():
            shutil.copyfile(ASSETS_DIR / name, target)
    return cdir


def load_config(config_path: Optional[Path] = None) -> Dict:
    cdir = ensure_defaults(config_path.parent if config_path else None)
    cfg_file = Path(config_path) if config_path else cdir / "config.yaml"
    with open(ASSETS_DIR / "config.yaml", encoding="utf-8") as f:
        defaults = yaml.safe_load(f) or {}
    if cfg_file.exists():
        with open(cfg_file, encoding="utf-8") as f:
            user = yaml.safe_load(f) or {}
        defaults.update(user)
    defaults["_config_dir"] = str(cdir)
    defaults["_config_file"] = str(cfg_file)
    defaults["_models_file"] = str(cdir / "models.yaml")
    return defaults


def load_models(config: Dict) -> Dict[str, ModelSpec]:
    path = Path(config.get("_models_file") or default_config_dir() / "models.yaml")
    if not path.exists():
        ensure_defaults(path.parent)
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    specs: Dict[str, ModelSpec] = {}
    for item in data.get("models", []):
        spec = ModelSpec(
            model_key=str(item["model_key"]),
            display_name=str(item.get("display_name") or item["model_key"]),
            bill_spec=str(item.get("bill_spec") or ""),
            order_id=str(item.get("order_id") or ""),
            discount=float(item.get("discount", 1.0)),
            pricing={k: float(v) for k, v in (item.get("pricing") or {}).items()},
            filename_keywords=list(item.get("filename_keywords") or []),
            header_keywords=list(item.get("header_keywords") or []),
            schema_version=int(data.get("schema_version", 1)),
        )
        specs[spec.model_key] = spec
        specs[spec.display_name] = spec
    return specs


def save_models(config: Dict, models: list) -> Path:
    path = Path(config.get("_models_file") or default_config_dir() / "models.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump({"schema_version": 1, "models": models}, f, allow_unicode=True, sort_keys=False)
    return path


def save_config(config: Dict, path: Optional[Path] = None) -> Path:
    target = Path(path or config.get("_config_file") or default_config_dir() / "config.yaml")
    clean = {k: v for k, v in config.items() if not k.startswith("_")}
    with open(target, "w", encoding="utf-8") as f:
        yaml.safe_dump(clean, f, allow_unicode=True, sort_keys=False)
    return target
