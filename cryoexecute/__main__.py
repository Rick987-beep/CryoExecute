#!/usr/bin/env python3
"""
CLI entry point: cryoexecute --config execute.toml buy SYMBOL QTY

Runs phased limit-order execution (see ``execution.preset`` in config).
``buy`` / ``sell`` block for minutes — typically ~7 min with option ``default``,
~3 min with ``perp_default``, ~1 min with ``fast`` / ``perp_fast``.
Use ``market`` for immediate futures/perp fills.

Example::

    cryoexecute --config execute.toml buy BTC-28MAR26-100000-C 0.5
    cryoexecute --config execute.toml sell BTC-28MAR26-100000-C 0.5 --reduce-only
    cryoexecute --config execute.coincall-main.toml buy BTCUSD-28MAR26-100000-C 0.01
"""

from __future__ import annotations

import argparse
import json
import sys


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Phased limit-order buy/sell (Deribit or Coincall). "
            "Blocks for preset duration (~7 min option default, ~3 min perp_default)."
        ),
    )
    parser.add_argument(
        "--config", "-c",
        default="execute.toml",
        help="Path to execute.toml (default: execute.toml)",
    )
    parser.add_argument(
        "--no-dotenv",
        action="store_true",
        help="Do not load .env from the config directory",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    buy_p = sub.add_parser("buy", help="Buy contracts")
    buy_p.add_argument("symbol", help="Option instrument name")
    buy_p.add_argument("qty", type=float, help="Contract quantity")

    sell_p = sub.add_parser("sell", help="Sell contracts")
    sell_p.add_argument("symbol", help="Option instrument name")
    sell_p.add_argument("qty", type=float, help="Contract quantity")
    sell_p.add_argument(
        "--reduce-only",
        action="store_true",
        help="Reduce-only (close existing long)",
    )

    args = parser.parse_args(argv)

    from cryoexecute import executor_from_config, load_config

    cfg = load_config(args.config, load_dotenv=not args.no_dotenv)
    ex = executor_from_config(cfg)

    if args.command == "buy":
        result = ex.buy(args.symbol, args.qty)
    else:
        result = ex.sell(
            args.symbol,
            args.qty,
            reduce_only=True if args.reduce_only else None,
        )

    print(json.dumps({
        "status": result.status,
        "symbol": result.symbol,
        "side": result.side,
        "requested_qty": result.requested_qty,
        "filled_qty": result.filled_qty,
        "avg_price_btc": result.avg_price_btc,
        "fee_btc": result.fee_btc,
        "avg_price": result.avg_price,
        "price_currency": result.price_currency,
        "fee": result.fee,
        "fee_currency": result.fee_currency,
        "order_id": result.order_id,
        "elapsed_sec": round(result.elapsed_sec, 2),
        "error": result.error,
    }, indent=2))

    return 0 if result.success else 1


if __name__ == "__main__":
    sys.exit(main())
