"""Country-level research outputs built from the store.

    scorecard     a country scorecard in the "10 rules" format, with a backtest against later returns
    regimes       volatility clustering, fat tails and two-state regimes of each benchmark index
    dyads         country-pair history: alliances, conflicts, UN votes, trade, arms, investment
                  (the only one here that downloads: `dyads download`, then `dyads build`)
    compounders   US and India "consistent compounder" company metrics from annual figures

Each writes under data/curated/<name>/ and is run by the command of the same name.
"""
