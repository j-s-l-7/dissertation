"""Whole-file downloads, kept exactly as the publisher sends them, under data/raw/<source>/.

    downloads      `python -m country_data bulk <job>`: SEC data sets, BIS and IMF bulk files,
                   ESEF reports, Taiwan MOPS zips, Cboe, FINRA, PortWatch and more. A file is
                   fetched once and skipped when present, so a rerun only adds what is new.
    macro_builds   macro-investing (Track C) builds that need a whole bulk file or many requests:
                   BIS banking flows, CFTC positioning, data vintages, market breadth.

The catalogue fetchers in country_data/sources then read the small files these write.
"""
