from __future__ import annotations

import logging
import re
import sys

from core.config import get_settings

# Matches Indian phone numbers (10-digit starting 6-9, or +91/91 prefixed)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{9})(?!\d)")


def mask_phones_in_text(text: str) -> str:
    return _PHONE_RE.sub(lambda m: f"******{m.group(1)[-4:]}", text)


class PhoneMaskingFilter(logging.Filter):
    """Privacy filter: automatically masks caller phone numbers in all logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask_phones_in_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    mask_phones_in_text(a) if isinstance(a, str) else a
                    for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: mask_phones_in_text(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def setup_logging(name: str = "seva_sahayak") -> logging.Logger:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        handler.addFilter(PhoneMaskingFilter())
        root.addHandler(handler)
    root.setLevel(level)

    logger = logging.getLogger(name)
    logger.setLevel(level)
    return logger
