from .base import Adapter, AdapterContext, classify_backend_failure
from .instagram import InstagramAdapter
from .reddit import RedditAdapter
from .telegram import TelegramAdapter

__all__ = [
    "Adapter",
    "AdapterContext",
    "InstagramAdapter",
    "RedditAdapter",
    "TelegramAdapter",
    "classify_backend_failure",
]
