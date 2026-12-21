"""Regenerate the sanitized, read-only offline demo (力台教练详解-演示版.html) using offline.js."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.backend.release_guard import FORBIDDEN_RELEASE_TOKENS, verify_offline_html  # noqa: E402
from app.backend.server import WorkbenchService  # noqa: E402

FORBIDDEN_TOKENS = FORBIDDEN_RELEASE_TOKENS


def build_sanitized_snapshot(tmp_dir: Path) -> dict:
    db_path = tmp_dir / "sanitized_demo.db"
    svc = WorkbenchService(db_path=db_path, seed_demo=True, enrich_ath_d_overview=True)
    squad = svc.get_squad_overview()
    analyses = {r["athlete"]["id"]: svc.get_athlete_analysis(r["athlete"]["id"]) for r in squad["roster"]}
    return {"squad": squad, "analyses": analyses}


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        data_file = tmp / "data.json"
        data_file.write_text(
            json.dumps(build_sanitized_snapshot(tmp), ensure_ascii=False, allow_nan=False),
            encoding="utf-8",
        )

        node_script = tmp / "emit.js"
        node_script.write_text(
            f"""
const fs = require("node:fs/promises");
const path = require("node:path");
const {{ build }} = require(process.argv[2]);
const root = process.argv[3];
const data = JSON.parse(require("node:fs").readFileSync(process.argv[4], "utf8"));
const forbidden = {json.dumps(list(FORBIDDEN_TOKENS), ensure_ascii=False)};
const api = {{
  getSquad: async () => ({{ ok: true, data: data.squad }}),
  getAthleteAnalysis: async (id) => ({{ ok: Boolean(data.analyses[id]), data: data.analyses[id] }}),
}};
const readAsset = async (name) => {{
  const full = path.join(root, "app", "frontend", name);
  if (name.endsWith("ico")) return fs.readFile(full, "base64");
  return fs.readFile(full, "utf8");
}};
build(api, null, readAsset).then(async (html) => {{
  for (const tok of forbidden) {{
    if (html.includes(tok)) {{
      throw new Error("Sanitization check failed: forbidden token leaked: " + tok);
    }}
  }}
  const out = path.join(root, "力台教练详解-演示版.html");
  await fs.writeFile(out, html, "utf8");
  console.log("Wrote", out, Buffer.byteLength(html, "utf8"), "bytes");
}}).catch((err) => {{
  console.error(err);
  process.exit(1);
}});
""",
            encoding="utf-8",
        )
        subprocess.run(
            ["node", str(node_script), str(ROOT / "app/frontend/js/offline.js"), str(ROOT), str(data_file)],
            check=True,
        )
        out_html = ROOT / "力台教练详解-演示版.html"
        guard = verify_offline_html(out_html.read_text(encoding="utf-8"), context=out_html.name)
        if not guard["passed"]:
            raise RuntimeError(f"Offline demo HTML failed release guard: {guard['violations']}")


if __name__ == "__main__":
    main()
