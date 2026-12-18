from dataclasses import dataclass, field


@dataclass(frozen=True)
class StaticPathConfig:
    url_path: str
    path: str
    cache_headers: bool = True


class HomeAssistantView:
    url: str | None = None
    name: str | None = None
    requires_auth: bool = True
    extra_urls: list[str] = field(default_factory=list) if False else []
