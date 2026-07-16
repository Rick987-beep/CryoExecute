"""
Deribit exchange adapters for cryoexecute.

Provides auth, market data, and order execution for Deribit BTC options.
All limit-order prices are BTC-denominated (Deribit native).
"""

from cryoexecute.exchanges.deribit.urls import DERIBIT_URLS, get_deribit_base_url
from cryoexecute.order_manager import OrderStatus

# Deribit order_state (string) → internal OrderStatus
DERIBIT_STATE_MAP = {
    "open": OrderStatus.LIVE,
    "filled": OrderStatus.FILLED,
    "cancelled": OrderStatus.CANCELLED,
    "rejected": OrderStatus.REJECTED,
    "untriggered": OrderStatus.LIVE,
}


def build_deribit(
    client_id: str,
    client_secret: str,
    environment: str = "testnet",
    base_url: str = None,
):
    """Construct Deribit auth, market data, executor, and account instances."""
    from cryoexecute.exchanges.deribit.account import DeribitAccountManager
    from cryoexecute.exchanges.deribit.auth import DeribitAuth
    from cryoexecute.exchanges.deribit.executor import DeribitExecutorAdapter
    from cryoexecute.exchanges.deribit.market_data import DeribitMarketDataAdapter

    auth = DeribitAuth(
        client_id=client_id,
        client_secret=client_secret,
        base_url=base_url,
        environment=environment,
    )
    market_data = DeribitMarketDataAdapter(auth)
    return {
        "auth": auth,
        "market_data": market_data,
        "executor": DeribitExecutorAdapter(auth, market_data=market_data),
        "account": DeribitAccountManager(auth),
        "state_map": DERIBIT_STATE_MAP,
    }
