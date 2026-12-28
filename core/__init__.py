"""Pure geometry modules must be usable without initializing provider settings."""
from core.session import ChatSession

__all__ = ["_config", "ChatSession"]


def __getattr__(name):
    if name == "_config":
        from importlib import import_module
        return import_module(".config", __name__)
    raise AttributeError(name)
