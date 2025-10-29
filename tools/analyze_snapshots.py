"""
City Sim v2 — Snapshot Analysis & Visualization Tool
----------------------------------------------------

Provides:
 • Console analytics (summary statistics)
 • CSV / JSON export
 • Single-city time-series plotting
 • Multi-city comparison plotting with averages
 • Live refresh mode with rolling-average smoothing
 • Optional save-to-file (PNG/PDF)

All visual modes require explicit flags (--plot, --compare, --save-plot).
Matplotlib is imported lazily to save resources on headless servers.
"""

from __future__ import annotations
import asyncio
import csv
import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.db import Database, DBConfig


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
async def fetch_snapshots(db: Database, player_id: Optional[str] = None) -> List[Dict[str, Any]]:
    query = "SELECT * FROM city_snapshots"
    params: tuple = ()
    if player_id:
        query += " WHERE player_id = ?" if db.cfg.driver == "sqlite" else " WHERE player_id = $1"
        params = (player_id,)
    query += " ORDER BY tick ASC"
    return await db.fetch_all(query, params)


async def fetch_players(db: Database) -> List[str]:
    rows = await db.fetch_all("SELECT DISTINCT player_id FROM city_snapshots")
    return [r["player_id"] for r in rows]


def smooth(values: List[float], window: int = 5) -> List[float]:
    """Apply simple rolling average smoothing."""
    if window < 2 or len(values) <= window:
        return values
    half = window // 2
    smoothed = []
    for i in range(len(values)):
        start = max(0, i - half)
        end = min(len(values), i + half + 1)
        smoothed.append(statistics.mean(values[start:end]))
    return smoothed


# --------------------------------------------------------------------------- #
# Console Analytics / Export
# --------------------------------------------------------------------------- #
async def analyze_snapshots(db: Database, player_id: Optional[str]) -> None:
    rows = await fetch_snapshots(db, player_id)
    if not rows:
        print("No snapshots found.")
        return

    pop = [r["population"] for r in rows]
    caps = [r["cap"] for r in rows]
    happy = [r["happiness"] for r in rows]
    prod = [r["productivity"] for r in rows]

    def mean(v): return round(statistics.mean(v), 3)
    print("\n📊 City Snapshot Analysis")
    print("-" * 40)
    print(f"ticks: {len(rows)}")
    print(f"population min/max/avg : {min(pop)} / {max(pop)} / {mean(pop)}")
    print(f"cap avg                : {mean(caps)}")
    print(f"happiness avg          : {mean(happy)}")
    print(f"productivity avg       : {mean(prod)}")
    print("-" * 40)


async def export_csv(db: Database, outfile: Path, player_id: Optional[str]) -> None:
    rows = await fetch_snapshots(db, player_id)
    if not rows:
        print("No data to export.")
        return
    with outfile.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"✅ Exported {len(rows)} rows → {outfile}")


async def export_json(db: Database, outfile: Path, player_id: Optional[str]) -> None:
    rows = await fetch_snapshots(db, player_id)
    if not rows:
        print("No data to export.")
        return
    outfile.write_text(json.dumps(rows, indent=2))
    print(f"✅ Exported {len(rows)} rows → {outfile}")


# --------------------------------------------------------------------------- #
# Visualization
# --------------------------------------------------------------------------- #
def _import_matplotlib():
    import matplotlib.pyplot as plt
    return plt


def draw_single(rows: List[Dict[str, Any]], player_id: Optional[str],
                avg_window: int, plt) -> None:
    ticks = [r["tick"] for r in rows]
    pop = smooth([r["population"] for r in rows], avg_window)
    cap = [r["cap"] for r in rows]
    happy = smooth([r["happiness"] for r in rows], avg_window)
    prod = smooth([r["productivity"] for r in rows], avg_window)

    plt.clf()
    plt.subplot(2, 1, 1)
    plt.plot(ticks, pop, label="Population", linewidth=2)
    plt.plot(ticks, cap, label="Cap", linestyle="--")
    plt.title(f"Population Growth ({player_id or 'All Cities'})")
    plt.xlabel("Tick")
    plt.ylabel("Population")
    plt.legend()

    plt.subplot(2, 1, 2)
    plt.plot(ticks, happy, label="Happiness", color="goldenrod")
    plt.plot(ticks, prod, label="Productivity", color="green")
    plt.xlabel("Tick")
    plt.ylabel("Values")
    plt.legend()
    plt.tight_layout()
    plt.pause(0.001)


async def plot_single(db: Database, player_id: Optional[str],
                      save_path: Optional[Path], refresh: Optional[int],
                      avg_window: int) -> None:
    plt = _import_matplotlib()
    plt.ion()
    try:
        while True:
            rows = await fetch_snapshots(db, player_id)
            if not rows:
                await asyncio.sleep(refresh or 5)
                continue
            draw_single(rows, player_id, avg_window, plt)
            if save_path:
                plt.savefig(save_path, dpi=200)
                print(f"💾 Saved plot → {save_path}")
                break
            if not refresh:
                plt.ioff()
                plt.show()
                break
            print(f"🔄 Refreshed at {time.strftime('%H:%M:%S')}  (ticks: {len(rows)})")
            await asyncio.sleep(refresh)
    except KeyboardInterrupt:
        plt.ioff()
        plt.show()
        print("\n⏹️  Live plot stopped.")


async def plot_compare(db: Database, save_path: Optional[Path],
                       refresh: Optional[int], avg_window: int) -> None:
    plt = _import_matplotlib()
    plt.ion()
    try:
        while True:
            players = await fetch_players(db)
            if not players:
                await asyncio.sleep(refresh or 5)
                continue
            plt.clf()

            # --- Population
            plt.subplot(2, 1, 1)
            all_ticks, pop_curves = set(), {}
            for pid in players:
                rows = await fetch_snapshots(db, pid)
                if not rows:
                    continue
                ticks = [r["tick"] for r in rows]
                pops = smooth([r["population"] for r in rows], avg_window)
                plt.plot(ticks, pops, label=f"{pid[:6]}…")
                pop_curves[pid] = pops
                all_ticks.update(ticks)

            if pop_curves:
                ticks_sorted = sorted(all_ticks)
                avg_curve = []
                for i in range(len(ticks_sorted)):
                    vals = [p[i] for p in pop_curves.values() if i < len(p)]
                    if vals:
                        avg_curve.append(statistics.mean(vals))
                plt.plot(ticks_sorted[:len(avg_curve)], avg_curve, "k--", lw=2, label="Average")

            plt.title("Population Comparison Across Cities")
            plt.xlabel("Tick")
            plt.ylabel("Population")
            plt.legend(fontsize=8)

            # --- Happiness
            plt.subplot(2, 1, 2)
            for pid in players:
                rows = await fetch_snapshots(db, pid)
                if not rows:
                    continue
                ticks = [r["tick"] for r in rows]
                happies = smooth([r["happiness"] for r in rows], avg_window)
                plt.plot(ticks, happies, label=f"{pid[:6]}…")
            plt.title("Happiness Comparison Across Cities")
            plt.xlabel("Tick")
            plt.ylabel("Happiness")
            plt.legend(fontsize=8)
            plt.tight_layout()

            if save_path:
                plt.savefig(save_path, dpi=200)
                print(f"💾 Saved comparison plot → {save_path}")
                break

            plt.pause(0.001)
            if not refresh:
                plt.ioff()
                plt.show()
                break
            print(f"🔄 Comparison refreshed at {time.strftime('%H:%M:%S')}")
            await asyncio.sleep(refresh)
    except KeyboardInterrupt:
        plt.ioff()
        plt.show()
        print("\n⏹️  Live comparison stopped.")


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
async def main() -> None:
    import argparse
    import yaml

    parser = argparse.ArgumentParser(description="Analyze or visualize city_snapshots data.")
    parser.add_argument("--player", help="Player ID filter", default=None)
    parser.add_argument("--csv", help="Export results to CSV file", default=None)
    parser.add_argument("--json", help="Export results to JSON file", default=None)
    parser.add_argument("--plot", help="Display single-city plot", action="store_true")
    parser.add_argument("--compare", help="Compare all player cities", action="store_true")
    parser.add_argument("--save-plot", help="Save plot image to file (PNG/PDF)", default=None)
    parser.add_argument("--refresh", type=int, help="Live refresh interval (seconds)", default=None)
    parser.add_argument("--avg", type=int, help="Rolling average window size", default=5)
    args = parser.parse_args()

    cfg = yaml.safe_load(Path("./config/app.yaml").read_text())
    db_cfg = cfg.get("database", {})
    db = Database(DBConfig(
        driver=db_cfg.get("driver", "sqlite"),
        path=db_cfg.get("path"),
        dsn=db_cfg.get("dsn"),
    ))
    await db.connect()

    try:
        if args.csv:
            await export_csv(db, Path(args.csv), args.player)
        elif args.json:
            await export_json(db, Path(args.json), args.player)
        elif args.compare:
            await plot_compare(db, Path(args.save_plot) if args.save_plot else None,
                               args.refresh, args.avg)
        elif args.plot or args.save_plot or args.refresh:
            await plot_single(db, args.player,
                              Path(args.save_plot) if args.save_plot else None,
                              args.refresh, args.avg)
        else:
            await analyze_snapshots(db, args.player)
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
