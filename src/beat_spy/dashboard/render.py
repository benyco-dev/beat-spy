"""Render a self-contained bilingual HTML dashboard from a beat-spy report dict."""

from __future__ import annotations

import json
from pathlib import Path

TEMPLATE_PATH = Path(__file__).with_name("template.html")
PLACEHOLDER = "__BEAT_SPY_DATA__"


def _safe_json_for_script(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    # Prevent closing </script> tags or JS line-separator syntax errors
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_html(report: dict, template_path: Path = TEMPLATE_PATH) -> str:
    """Embed report JSON safely into the single-file interactive HTML dashboard."""
    tpl = template_path.read_text(encoding="utf-8")
    if PLACEHOLDER not in tpl:
        raise ValueError(f"Template missing {PLACEHOLDER}")
    return tpl.replace(PLACEHOLDER, _safe_json_for_script(report), 1)


def write_dashboard(report: dict, out_dir: Path, filename: str = "index.html") -> tuple[Path, Path]:
    """Write both data.json and a self-contained HTML file into `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "data.json"
    html_path = out_dir / filename
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )
    html_path.write_text(render_html(report), encoding="utf-8")
    return html_path, json_path
