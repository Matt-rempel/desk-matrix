# Stocks and markets

The **Markets** shelf has two screens built on the **Stocks** block:

- **Market** shows one ticker at a time: name and change on top, the price,
  and today's chart against a dotted previous-close line. The line stops at
  the current time, so a morning chart fills only the left part of the panel.
  Tickers rotate every 8 seconds.
- **Watchlist** shows three tickers per page (ticker on the left, change or
  price on the right). More than three tickers page every 8 seconds, with
  small dots in the corner.

Gains are green and losses red; both colors can be changed in Customize. A
forced palette (for example the night look) uses the palette's colors instead.

## Choosing tickers

Customize › **Tickers** accepts up to 12 Yahoo Finance symbols, shown in list
order. **Add** looks the symbol up first and shows its name and latest price.

| What | Symbol |
| --- | --- |
| US stock or ETF | `AAPL`, `VOO` |
| TSX / TSX Venture | `SHOP.TO`, `RY.TO`, `XYZ.V` |
| Index | `^GSPTSE` (TSX), `^GSPC` (S&P 500), `^DJI`, `^IXIC` |
| Currency | `USDCAD=X` |
| Crypto | `BTC-USD`, `ETH-USD` |
| Futures | `GC=F` (gold), `CL=F` (oil) |

The panel shortens names: `SHOP.TO` shows as SHOP, `^GSPTSE` as TSX,
`BTC-USD` as BTC.

## What the corner labels mean

| Label | Meaning |
| --- | --- |
| CLOSED | The market's regular session is over; the last price and chart stay up. |
| STALE | The market is open but the newest quote is over 10 minutes old, or the last fetch failed. |
| LOADING | The Pi has not fetched this ticker yet (a new ticker appears within a minute). |
| NOT FOUND | Yahoo Finance has no quote for the symbol; check the exchange suffix. |
| OFFLINE | No quote has been fetched and the last attempt failed. |

## Data source and limits

Quotes come from Yahoo Finance's public chart data
(`query1.finance.yahoo.com/v8/finance/chart/<symbol>?range=1d&interval=5m`).
It needs no account or API key, but it is **unofficial and undocumented**: it
can change or start refusing requests without notice, and quotes for some
exchanges are delayed (typically 15 minutes for TSX and up to 20 for others).
Do not rely on the panel for trading decisions.

To stay polite the Pi fetches only tickers on screens that are playing or about
to play, one request per ticker:

- every **60 seconds** while that ticker's market is open,
- every **15 minutes** while it is closed, waking just before the next open,
- with the usual provider backoff (1 minute doubling to 30 minutes) after errors.

The last good quote is kept through errors and saved in `data.json`, so a
restart is not blank. The settings page's ticker check is cached for two
minutes and only runs when you add a ticker or open its editor.
