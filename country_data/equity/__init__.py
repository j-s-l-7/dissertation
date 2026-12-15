"""Company (equity) data: who is listed, daily prices, and the tables built from them.

Command groups: `python -m country_data equity ...`, `exchange ...`, `eod ...`, `india ...`,
`india-history ...`. Everything is written under data/curated/equity/.

    prices           the security master and full daily price history from Yahoo Finance;
                     read_prices() is the one safe way to read a price file
    exchanges        exchanges' own official files: B3 (Brazil), TWSE (Taiwan), BaoStock (China), FinMind
    exchange_eod     end-of-day files from MOEX, PSE, TSETMC, BVL, NGX and Nasdaq
    india_lake       India from the Scraper project's lake snapshot (2010 onward)
    india_history    India 1994-2010 from NSE daily files, spliced under the lake
    delisted         companies that stopped trading (the survivorship fix)
    classify         security type, listing type, sector, industry and size
    summaries        server-side summary tables (company_stats, monthly, coverage) for the viewer
    characteristics  monthly price-based characteristics (momentum, volatility, liquidity, beta)
    short_selling    short-sale volumes from FINRA (US) and the SFC (Hong Kong)
    twse_margin      Taiwan margin-trading balances
"""
