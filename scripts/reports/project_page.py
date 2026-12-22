"""Write the static Project page (country_data/app/project_page.py), for sharing by link: <out>/index.html. The same
facts as the viewer's Project page, frozen now; no script, no data files, no local paths.

    ../venv/bin/python scripts/reports/project_page.py --out <folder>    # e.g. the site repository's project/ folder
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from country_data.app.project import overview  # noqa: E402
from country_data.app.project_page import html  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description="Write the static Project page.")
    p.add_argument("--out", type=Path, required=True, help="folder for index.html")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(html(overview()), encoding="utf-8")
    print(f"{a.out / 'index.html'}")


if __name__ == "__main__":
    main()
