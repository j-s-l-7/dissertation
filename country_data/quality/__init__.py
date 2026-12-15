"""Checks on the data, and how complete it is.

    verify       cross-checks between sources (prices, indices, FX, series), run as local
                 processes; writes data/curated/verify/ (`python -m country_data verify`)
    completion   per-country completeness, what is still to come and how long it will take;
                 served at /api/completion and shown on the viewer's Completion tab

Known data problems are listed in config/known_issues.toml (viewer: Data quality tab).
"""
