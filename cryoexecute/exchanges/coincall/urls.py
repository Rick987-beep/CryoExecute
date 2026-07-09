"""Coincall REST base URLs — owned by this package, not global config."""

COINCALL_URLS = {
    "testnet": {
        "base_url": "https://betaapi.coincall.com",
    },
    "production": {
        "base_url": "https://api.coincall.com",
    },
}


def get_coincall_base_url(environment: str) -> str:
    """Resolve the Coincall REST base URL for testnet or production."""
    key = environment.lower()
    if key not in COINCALL_URLS:
        raise ValueError(
            f"Unknown Coincall environment '{environment}'. "
            f"Use one of: {sorted(COINCALL_URLS)}"
        )
    return COINCALL_URLS[key]["base_url"]
