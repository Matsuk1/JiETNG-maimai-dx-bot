"""Build standalone error pages after VitePress, even when the app is offline."""

import sys
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from languages.browser_errors import error_copy


def build(directory):
    env = Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"), autoescape=True)
    template = env.get_template("error.html")
    for status in (400, 401, 403, 404, 405, 408, 410, 413, 414, 429, 500, 502, 503, 504):
        copies = error_copy(status)
        html = template.render(offline=True, language="en", status=status, copy=copies["en"], translations=copies)
        (directory / f"{status}.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
