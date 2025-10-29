# 🧮 City Sim v2 — Snapshot Analysis & Visualization Tool

A standalone analytics and visualization suite for monitoring **City Sim v2** simulation data.
It reads from the `city_snapshots` database table and provides live charts, exports, and statistical summaries.

---

## ✨ Features

### Core Analytics
- Summarizes city population, capacity, happiness, and productivity over time.
- Works per-city or across all cities.
- Supports both **SQLite** and **Postgres** databases via `config/app.yaml`.

### Exporting
- Export all snapshot data to **CSV** or **JSON** for external analysis.
- Lightweight and compatible with data visualization tools like Excel or Grafana.

### Visualization
- **Single-City Mode**: Displays population, happiness, and productivity over time.
- **Multi-City Compare**: Visualizes population and happiness trends for all players.
- **Global Averages**: Shows overall civilization-wide averages.
- **Rolling Average Smoothing**: Removes noise for easier trend interpretation.

### Live Monitoring
- Optional **live refresh mode** (`--refresh 10`) for real-time chart updates while the world simulation runs.
- **Dynamic Matplotlib import** keeps resource usage low until charts are requested.

### Output Control
- Save charts to **PNG** or **PDF** using `--save-plot`.
- Runs safely in headless mode (no GUI unless explicitly requested).
- Gracefully handles `Ctrl+C` exits during live plotting.

---

## 🚀 Usage

Run from the project root:

```bash
python tools/analyze_snapshots.py [OPTIONS]
```

### Console Analytics

Print per-city or aggregate summaries directly in the terminal.

```bash
python tools/analyze_snapshots.py
python tools/analyze_snapshots.py --player u_1234
```

### Export Data

```bash
python tools/analyze_snapshots.py --csv out.csv
python tools/analyze_snapshots.py --json out.json
```

### Visualization Modes

#### Single-City Plot
```bash
python tools/analyze_snapshots.py --plot --player u_1234
```

#### Save Chart to File
```bash
python tools/analyze_snapshots.py --plot --save-plot pop_trend.png
```

#### Multi-City Comparison
```bash
python tools/analyze_snapshots.py --compare
```

#### Live Refresh Mode
```bash
python tools/analyze_snapshots.py --compare --refresh 10
```

#### Apply Rolling Average Smoothing
```bash
python tools/analyze_snapshots.py --plot --avg 10
```

---

## 🧭 Command Reference

| Option | Description |
|--------|--------------|
| `--player` | Filter by player ID |
| `--csv <file>` | Export all data to CSV |
| `--json <file>` | Export all data to JSON |
| `--plot` | Show single-city population/happiness/productivity chart |
| `--compare` | Show all players’ cities in a shared comparison plot |
| `--save-plot <file>` | Save plot image (PNG, PDF, etc.) |
| `--refresh <seconds>` | Enable live refresh interval |
| `--avg <ticks>` | Apply rolling average smoothing (default: 5) |

---

## 🧠 Technical Notes

- Uses asynchronous DB access for efficiency.
- Reads `config/app.yaml` for database connection details.
- Matplotlib loads **only when plotting is requested**.
- Safe for CI/headless execution.
- Clean, PEP 8–compliant Python.

---

## 🧩 Example Workflow

Run your simulation as usual, then in a separate terminal:

```bash
python tools/analyze_snapshots.py --compare --refresh 15 --avg 10
```

This will continuously display all player populations and happiness curves, updating every 15 seconds — ideal for watching civilization evolve in real time.

---

## 🛠️ Dependencies

- Python ≥ 3.10
- [Matplotlib](https://matplotlib.org/) *(only required for plotting)*
- [PyYAML](https://pyyaml.org/)
- Async database dependencies (from City Sim v2 core)

Install plotting deps manually if needed:

```bash
pip install matplotlib
```

---

## 📄 License

Part of **City Sim v2**.  
© 2025 Simulation Systems. All rights reserved.

---
