"""Foundations every other part uses.

    paths       where the repository, config and data folders are
    store       the parquet store of country time series: write and read observations
    catalogue   the series list (config/series*.toml) and the country ranking (config/countries.toml)
    universe    which economies and stock markets are covered; writes config/series_universe.toml
    taxonomy    domain > category > subcategory labels for every series (a test fails on an unlabelled one)
    viewdata    reads the store for the viewer and the research: unit and currency conversion, profiles

Nothing in core downloads anything except universe probes, which ask a publisher whether a
series exists before a catalogue row is written for it.
"""
