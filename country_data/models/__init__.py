"""Stock-level models, run only under the pre-registration in config/ml_prereg.toml.

    panel    the training panel: one row per company and month, features known at month end,
             target = next month's return (`python -m country_data ml-panel`)
    ladder   the model ladder (OLS-3, elastic net, LightGBM, neural net), its leakage checks and
             its metrics net of costs (`python -m country_data ml canaries|run|evaluate|combine`)

Paused since 7 Dec 2026 (the dataset comes first). The deep-learning tier is in scripts/models/dl/.
"""
