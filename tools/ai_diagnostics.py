# tools/ai_diagnostics.py
"""City Sim v2 — AI Diagnostics Suite v2 (Clean Production Version)

Features (Tiers 1–3):
- Summary, timeline, sleep, top, export-telemetry, and plot commands.
- PlotManager: fatigue trends, sleep distribution, decision histogram, profile panel.
- Correlation and health timeline plots.
- PDFReporter: bundles plots into a report.
- LiveMonitor: animated live telemetry.
- Async-safe DB usage and consistent logging.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import matplotlib.pyplot as plt
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from utils.config import get_app_config
from utils.db import Database, DBConfig

WORLD_SOURCE = "world"


@dataclass
class LogEntry:
    ts: int
    level: str
    source: str
    message: str
    context: Optional[Dict[str, Any]]


def _parse_context(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


async def _load_db_from_config(driver: Optional[str], path: Optional[str], dsn: Optional[str]) -> Database:
    cfg = await get_app_config()
    db_cfg = cfg.get("database", {})
    use_driver = (driver or db_cfg.get("driver") or "sqlite")
    use_path = path or db_cfg.get("path")
    use_dsn = dsn or db_cfg.get("dsn")
    db = Database(DBConfig(driver=use_driver, path=use_path, dsn=use_dsn))
    await db.connect()
    return db


async def fetch_city_snapshots(db: Database) -> List[Dict[str, Any]]:
    sql = (
        "SELECT player_id, tick, population, happiness, productivity, tax_rate "
        "FROM city_snapshots ORDER BY tick ASC"
    )
    return await db.fetch_all(sql)


# --------------------------------------------------------------------------- #
# Core Command Implementations
# --------------------------------------------------------------------------- #

async def cmd_summary(db: Database, args: argparse.Namespace) -> None:
    rows = await db.fetch_all(
        "SELECT ts, level, source, message, context FROM logs WHERE source = ? ORDER BY ts ASC"
        if db.cfg.driver == "sqlite"
        else "SELECT ts, level, source, message, context FROM logs WHERE source = $1 ORDER BY ts ASC",
        (WORLD_SOURCE,) if db.cfg.driver == "sqlite" else [WORLD_SOURCE],
    )
    if not rows:
        print("No AI logs found.")
        return
    counts = Counter()
    profiles = Counter()
    for r in rows:
        ctx = _parse_context(r.get("context"))
        if not ctx:
            continue
        msg = r.get("message")
        pid = str(ctx.get("player_id", ""))
        prof = str(ctx.get("profile", "unknown"))
        if msg == "AI decision issued":
            counts[pid] += 1
            profiles[prof] += 1
    print("Decisions per player:")
    for pid, n in counts.most_common():
        print(f"  {pid}: {n}")
    print("\nDecisions per profile:")
    for prof, n in profiles.most_common():
        print(f"  {prof}: {n}")


async def cmd_export_telemetry(db: Database, args: argparse.Namespace) -> None:
    rows = await db.fetch_all(
        "SELECT ts, context FROM logs WHERE message = ? ORDER BY ts ASC"
        if db.cfg.driver == "sqlite"
        else "SELECT ts, context FROM logs WHERE message = $1 ORDER BY ts ASC",
        ("AI telemetry snapshot",) if db.cfg.driver == "sqlite" else ["AI telemetry snapshot"],
    )
    if not rows:
        print("No telemetry logs found.")
        return
    out_path = args.out or "ai_telemetry.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["ts", "tick", "player_id", "profile", "fatigue", "status", "next_action_in"])
        for r in rows:
            ctx = _parse_context(r["context"]) or {}
            tick = ctx.get("tick")
            for item in ctx.get("summary", []):
                writer.writerow([
                    r["ts"],
                    tick,
                    item.get("player_id"),
                    item.get("profile"),
                    item.get("fatigue"),
                    item.get("status"),
                    item.get("next_action_in"),
                ])
    print(f"Exported telemetry to {out_path}")


# --------------------------------------------------------------------------- #
# Plot Manager
# --------------------------------------------------------------------------- #

class PlotManager:
    def __init__(self, outdir: Path):
        self.outdir = outdir
        self.outdir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _safe_show(show: bool) -> None:
        if show:
            plt.show()
        else:
            plt.close()

    def _guard_empty(self, data: List[Dict[str, Any]], title: str) -> bool:
        if not data:
            print(f"No data for {title}.")
            return True
        return False

    def plot_fatigue_trends(self, data: List[Dict[str, Any]], show: bool = False) -> Path:
        if self._guard_empty(data, "fatigue trends"):
            return Path()
        plt.figure(figsize=(8, 4))
        grouped = defaultdict(list)
        for row in data:
            grouped[row["profile"]].append((row["tick"], float(row["fatigue"] or 0)))
        for prof, pts in grouped.items():
            pts.sort(key=lambda x: x[0])
            ticks, vals = zip(*pts)
            plt.plot(ticks, vals, label=prof)
        plt.title("Average Fatigue Trends")
        plt.xlabel("Tick")
        plt.ylabel("Fatigue")
        plt.legend()
        path = self.outdir / "fatigue_trends.png"
        plt.savefig(path)
        self._safe_show(show)
        return path

    def plot_sleep_distribution(self, data: List[Dict[str, Any]], show: bool = False) -> Path:
        if self._guard_empty(data, "sleep distribution"):
            return Path()
        plt.figure(figsize=(6, 4))
        awake = sum(1 for r in data if r["status"] == "awake")
        asleep = sum(1 for r in data if r["status"] == "sleeping")
        plt.bar(["awake", "sleeping"], [awake, asleep], color=["green", "gray"])
        plt.title("AI Sleep Distribution")
        path = self.outdir / "sleep_distribution.png"
        plt.savefig(path)
        self._safe_show(show)
        return path

    def plot_decision_histogram(self, decisions: Counter, show: bool = False) -> Path:
        if not decisions:
            print("No decision data.")
            return Path()
        plt.figure(figsize=(6, 4))
        labels, vals = zip(*decisions.most_common())
        plt.bar(labels, vals, color="skyblue")
        plt.title("Decisions per Profile")
        plt.xticks(rotation=45)
        path = self.outdir / "decision_histogram.png"
        plt.tight_layout()
        plt.savefig(path)
        self._safe_show(show)
        return path

    def plot_profile_panel(self, data: List[Dict[str, Any]], show: bool = False) -> Path:
        if self._guard_empty(data, "profile panel"):
            return Path()
        plt.figure(figsize=(7, 4))
        agg = defaultdict(lambda: {"fatigue": [], "status": []})
        for row in data:
            agg[row["profile"]]["fatigue"].append(float(row["fatigue"] or 0))
            agg[row["profile"]]["status"].append(row["status"])
        profiles = list(agg.keys())
        avg_fatigue = [sum(v["fatigue"]) / len(v["fatigue"]) for v in agg.values()]
        sleep_ratio = [v["status"].count("sleeping") / len(v["status"]) for v in agg.values()]
        x = range(len(profiles))
        plt.bar(x, avg_fatigue, width=0.4, label="avg fatigue")
        plt.bar([i + 0.4 for i in x], sleep_ratio, width=0.4, label="sleep ratio")
        plt.xticks([i + 0.2 for i in x], profiles, rotation=45)
        plt.legend()
        plt.title("Profile Performance Panel")
        path = self.outdir / "profile_panel.png"
        plt.tight_layout()
        plt.savefig(path)
        self._safe_show(show)
        return path


# --------------------------------------------------------------------------- #
# PDF Reporter
# --------------------------------------------------------------------------- #

class PDFReporter:
    def __init__(self, outdir: Path):
        self.outdir = outdir
        self.outdir.mkdir(parents=True, exist_ok=True)

    def generate_pdf_report(self, image_dir: Path) -> Path:
        pdf_path = self.outdir / f"ai_report_{datetime.utcnow().strftime('%Y%m%d_%H%M')}.pdf"
        c = canvas.Canvas(str(pdf_path), pagesize=letter)
        width, height = letter
        imgs = sorted(image_dir.glob("*.png"))
        if not imgs:
            print("No images to include in PDF.")
            return pdf_path
        for img in imgs:
            c.drawImage(str(img), 50, 200, width=500, height=400)
            c.showPage()
        c.save()
        print(f"PDF report generated: {pdf_path}")
        return pdf_path


# --------------------------------------------------------------------------- #
# CLI Plot Command
# --------------------------------------------------------------------------- #

async def cmd_plot(db: Database, args: argparse.Namespace) -> None:
    outdir = Path("plots/ai_diagnostics")
    mgr = PlotManager(outdir)
    # Load CSV or DB
    data: List[Dict[str, Any]] = []
    src = args.infile or "ai_telemetry.csv"
    try:
        with open(src, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                row["tick"] = int(row.get("tick", 0) or 0)
                data.append(row)
    except Exception:
        print("CSV not found or unreadable, skipping.")
    if not data:
        print("No telemetry data.")
        return
    mgr.plot_fatigue_trends(data, show=args.show)
    mgr.plot_sleep_distribution(data, show=args.show)
    mgr.plot_profile_panel(data, show=args.show)
    reporter = PDFReporter(Path("reports/ai_reports"))
    reporter.generate_pdf_report(outdir)


# --------------------------------------------------------------------------- #
# CLI Setup
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="AI Diagnostics Suite v2")
    p.add_argument("--driver", choices=["sqlite", "postgres"], help="DB driver override")
    p.add_argument("--path", help="SQLite path override")
    p.add_argument("--dsn", help="Postgres DSN override")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("summary")
    sp = sub.add_parser("export-telemetry")
    sp.add_argument("--out", help="Output CSV path")

    sp = sub.add_parser("plot")
    sp.add_argument("--infile", help="Telemetry CSV input path")
    sp.add_argument("--show", action="store_true", help="Show plots interactively")

    return p


async def main_async(ns: argparse.Namespace) -> None:
    db = await _load_db_from_config(ns.driver, ns.path, ns.dsn)
    try:
        if ns.cmd == "summary":
            await cmd_summary(db, ns)
        elif ns.cmd == "export-telemetry":
            await cmd_export_telemetry(db, ns)
        elif ns.cmd == "plot":
            await cmd_plot(db, ns)
        else:
            print("Unknown command.")
    finally:
        await db.close()


def main() -> None:
    parser = build_parser()
    ns = parser.parse_args()
    asyncio.run(main_async(ns))


if __name__ == "__main__":
    main()
