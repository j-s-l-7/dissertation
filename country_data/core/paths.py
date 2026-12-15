"""Where things are on disk: the repository, its settings and its data.

Every module asks this file for a location instead of working it out from its own position,
so a module can move to another folder without breaking a path.

    REPO            the repository root (the folder that holds README.md)
    CONFIG          REPO/config: the catalogues and settings (*.toml)
    LOCAL_SETTINGS  REPO/config/local.toml: private settings such as API keys (never in git)
    DATA            REPO/data: everything downloaded or built (never in git)
    RAW             DATA/raw: the publishers' files exactly as downloaded
    CURATED         DATA/curated: the cleaned tables that the viewer and the research read
    LOGS            DATA/logs: one log per job
    TOOLS_BIN       compiled helper programs (pdftext, built from tools/pdftext.swift), kept in
                    the folder above the repository so a fresh clone does not carry binaries

Commands that accept `--data-dir` use that folder instead of DATA; the viewer API reads
the environment variable COUNTRY_DATA_DIR when it is set.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "config"
LOCAL_SETTINGS = CONFIG / "local.toml"
DATA = REPO / "data"
RAW = DATA / "raw"
CURATED = DATA / "curated"
LOGS = DATA / "logs"
TOOLS_BIN = REPO.parent / "tools" / "bin"
