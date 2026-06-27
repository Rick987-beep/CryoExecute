"""Deribit REST base URLs — owned by this package, not global config."""

DERIBIT_URLS = {
    "testnet": "https://test.deribit.com",
    "production": "https://www.deribit.com",
}


def get_deribit_base_url(environment: str) -> str:
    """Resolve the Deribit REST base URL for testnet or production."""
    key = environment.lower()
    if key not in DERIBIT_URLS:
        raise ValueError(
            f"Unknown Deribit environment '{environment}'. "
            f"Use one of: {sorted(DERIBIT_URLS)}"
        )
    return DERIBIT_URLS[key]
