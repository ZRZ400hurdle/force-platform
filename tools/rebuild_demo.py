"""Regenerate the sanitized, read-only offline demo (力台教练详解-演示版.html) using offline.js."""
from __future__ import annotations

import contextlib
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.backend.server import WorkbenchService  # noqa: E402


ATH_D_EXTRA = {
    "sl_cmj_l_h_cm": 23,
    "sl_cmj_r_h_cm": 27,
    "hip_ext_iso_bw": 0.68,
    "hip_system_weight_n": 190,
    "ankle_ext_iso_bw": 3.47,
    "prone_press_peak_n": 142,
    "sl_imtp_l_n": 2050,
    "sl_imtp_r_n": 2240,
    "cmj_pf_l_n": 1290,
    "cmj_pf_r_n": 1242,
}


def build_sanitized_snapshot(tmp_dir: Path) -> dict:
    db_path = tmp_dir / "sanitized.db"
    svc = WorkbenchService(db_path=db_path)

    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("DELETE FROM test_sessions WHERE athlete_id = 'ATH_XIONG'")
        conn.execute("DELETE FROM athletes WHERE id = 'ATH_XIONG'")
        profiles = [
            ("ATH_" + k, "模拟队员 " + k, "#" + str(i).zfill(2), "模拟测试队", pos, "", "")
            for i, (k, pos) in enumerate(
                zip(
                    "ABCDEF",
                    (
                        "basketball_forward",
                        "basketball_guard",
                        "basketball_forward",
                        "basketball_guard",
                        "basketball_center",
                        "football",
                    ),
                ),
                1,
            )
        ]
        for aid, name, jersey, team, pos, tag, notes in profiles:
            conn.execute(
                "UPDATE athletes SET name=?, jersey=?, team=?, sport_position=?, profile_tag=?, notes=? WHERE id=?",
                (name, jersey, team, pos, tag, notes, aid),
            )
        # Enrich ATH_D's latest session so all 12 overview axes are populated in the offline preview
        row = conn.execute(
            "SELECT id, payload_json FROM test_sessions WHERE athlete_id='ATH_D' ORDER BY test_date DESC, id DESC LIMIT 1"
        ).fetchone()
        if row:
            payload = json.loads(row[1])
            payload.update(ATH_D_EXTRA)
            conn.execute(
                "UPDATE test_sessions SET payload_json=? WHERE id=?",
                (json.dumps(payload, ensure_ascii=False), row[0]),
            )
        conn.commit()

    squad = svc.get_squad_overview()
    analyses = {r["athlete"]["id"]: svc.get_athlete_analysis(r["athlete"]["id"]) for r in squad["roster"]}
    return {"squad": squad, "analyses": analyses}


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        data_file = tmp / "data.json"
        data_file.write_text(json.dumps(build_sanitized_snapshot(tmp), ensure_ascii=False, allow_nan=False), encoding="utf-8")

        node_script = tmp / "emit.js"
        node_script.write_text(
            """
const fs = require("node:fs/promises");
const path = require("node:path");
const { build } = require(process.argv[2]);
const root = process.argv[3];
const data = JSON.parse(require("node:fs").readFileSync(process.argv[4], "utf8"));
const api = {
  getSquad: async () => ({ ok: true, data: data.squad }),
  getAthleteAnalysis: async (id) => ({ ok: Boolean(data.analyses[id]), data: data.analyses[id] }),
};
const readAsset = async (name) => {
  const full = path.join(root, "app", "frontend", name);
  if (name.endsWith("ico")) return fs.readFile(full, "base64");
  const text = await fs.readFile(full, "utf8");
  return name === "js/app.js" ? text.replaceAll("ATH_XIONG", "ATH_D") : text;
};
build(api, null, readAsset).then(async (html) => {
  if (html.includes("熊教练") || html.includes("ATH_XIONG")) {
    throw new Error("Sanitization check failed: personal example leaked.");
  }
  const out = path.join(root, "力台教练详解-演示版.html");
  await fs.writeFile(out, html, "utf8");
  console.log("Wrote", out, Buffer.byteLength(html, "utf8"), "bytes");
}).catch((err) => {
  console.error(err);
  process.exit(1);
});
""",
            encoding="utf-8",
        )
        subprocess.run(
            ["node", str(node_script), str(ROOT / "app/frontend/js/offline.js"), str(ROOT), str(data_file)],
            check=True,
        )


if __name__ == "__main__":
    main()
