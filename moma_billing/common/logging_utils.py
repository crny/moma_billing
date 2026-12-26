"""日志配置与 api_key 脱敏。"""
from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path


def mask_api_key(key: str | None) -> str:
    """仅保留前后各 4 位，用于日志、告警与界面预览。"""
    if not key:
        return ""
    s = str(key).strip()
    if len(s) <= 8:
        return s[:2] + "****" + s[-2:] if len(s) > 4 else "****"
    return s[:4] + "****" + s[-4:]


def setup_logger(log_dir: Path | None = None, name: str = "moma_billing") -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")

    stream = logging.StreamHandler(sys.stdout)
    stream.setLevel(logging.INFO)
    stream.setFormatter(fmt)
    logger.addHandler(stream)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        fh = logging.FileHandler(log_dir / f"运行日志_{stamp}.log", encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    return logger
