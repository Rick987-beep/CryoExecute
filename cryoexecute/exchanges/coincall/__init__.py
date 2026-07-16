"""
Coincall exchange adapters for cryoexecute.

Provides auth, market data, and order execution for Coincall BTC options.
All limit-order prices are USD-denominated (Coincall native).
"""

from cryoexecute.exchanges.coincall.urls import COINCALL_URLS, get_coincall_base_url
from cryoexecute.order_manager import OrderStatus

# Coincall order state (int) → internal OrderStatus
COINCALL_STATE_MAP = {
    0: OrderStatus.LIVE,
    1: OrderStatus.FILLED,
    2: OrderStatus.PARTIAL,
    3: OrderStatus.CANCELLED,
    4: OrderStatus.CANCELLED,
    5: OrderStatus.CANCELLED,
    6: OrderStatus.REJECTED,
    10: OrderStatus.EXPIRED,
}


def build_coincall(
    api_key: str,
    api_secret: str,
    environment: str = "testnet",
    base_url: str = None,
):
    """Construct Coincall auth, market data, executor, and account instances."""
    from cryoexecute.exchanges.coincall.account import CoincallAccountManager
    from cryoexecute.exchanges.coincall.auth import CoincallAuth
    from cryoexecute.exchanges.coincall.executor import CoincallExecutorAdapter
    from cryoexecute.exchanges.coincall.market_data import CoincallMarketDataAdapter

    auth = CoincallAuth(
        api_key=api_key,
        api_secret=api_secret,
        base_url=base_url,
        environment=environment,
    )
    return {
        "auth": auth,
        "market_data": CoincallMarketDataAdapter(auth),
        "executor": CoincallExecutorAdapter(auth),
        "account": CoincallAccountManager(auth),
        "state_map": COINCALL_STATE_MAP,
    }
