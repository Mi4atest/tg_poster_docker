"""Ошибка VK 807: загрузка видео временно недоступна."""
from __future__ import annotations

from typing import Any, Optional

from app.utils.vk_client import vk_api_error_code

VK_VIDEO_UPLOAD_LIMIT_CODE = 807


def is_vk_video_upload_limit_error(exc_or_message: Any) -> bool:
    """True, если VK отказал в video.save кодом 807."""
    if exc_or_message is None:
        return False
    raw_code = getattr(exc_or_message, "code", None)
    try:
        if raw_code is not None and int(raw_code) == VK_VIDEO_UPLOAD_LIMIT_CODE:
            return True
    except (TypeError, ValueError):
        pass
    if isinstance(exc_or_message, BaseException):
        code = vk_api_error_code(exc_or_message)
        if code == VK_VIDEO_UPLOAD_LIMIT_CODE:
            return True
        message = str(exc_or_message)
    else:
        message = str(exc_or_message)
    low = message.lower()
    return (
        "[807]" in message
        or "error 807" in low
        or "code=807" in low
        or "code 807" in low
    )


def vk_video_limit_code(exc: BaseException) -> Optional[int]:
    return vk_api_error_code(exc)
