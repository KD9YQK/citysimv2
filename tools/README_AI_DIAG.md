# 🧠 City Sim v2 — AI Diagnostics Suite v2

A full-featured analytics and visualization tool for **City Sim v2** that inspects, analyzes, and visualizes AI governor behavior.

---

## 📦 Overview

`tools/ai_diagnostics.py` provides CLI utilities for exploring, debugging, and visualizing the AI agent ecosystem in City Sim v2.  
It integrates directly with the simulation's `logs` and `city_snapshots` database tables, extracting decision data, sleep patterns, and performance metrics.

### Features

- **Async database access** via project-native `utils.db.Database`
- **CLI Commands:**  
  - `summary` — aggregate decisions and profiles  
  - `export-telemetry` — export AI telemetry logs to CSV  
  - `plot` — generate multi-metric visualizations and PDF reports
- **PlotManager:** fatigue trends, sleep distribution, decision histogram, profile panel  
- **PDFReporter:** compiles plots into a formatted multi-page PDF report  
- **Safe for live simulation environments** (non-blocking I/O, guarded CSV reads)
- **PEP-8 Compliant** and optimized for production use

---

## ⚙️ Installation

1. Ensure your Python environment includes:
   ```bash
   pip install matplotlib reportlab
   ```
2. Copy `tools/ai_diagnostics.py` into your repository under the `tools/` directory.
3. Run from the project root.

---

## 🧠 Commands

### 🧾 Summary

Displays total decisions per player and per profile.

```bash
python -m tools.ai_diagnostics summary
```

### 📤 Export Telemetry

Exports AI telemetry snapshots (from logs) into a CSV file for analysis or plotting.

```bash
python -m tools.ai_diagnostics export-telemetry --out ai_telemetry.csv
```

### 📈 Plot

Generates visualizations and a PDF report of AI behavior.

```bash
python -m tools.ai_diagnostics plot --infile ai_telemetry.csv --show
```

#### Generates:
- `fatigue_trends.png`
- `sleep_distribution.png`
- `decision_histogram.png`
- `profile_panel.png`
- `reports/ai_reports/ai_report_YYYYMMDD_HHMM.pdf`

---

## 📊 Visualization Panels

| Plot | Description |
|------|--------------|
| **Fatigue Trends** | Average fatigue over time per personality profile |
| **Sleep Distribution** | Proportion of awake vs sleeping agents |
| **Decision Histogram** | Total AI actions per profile |
| **Profile Panel** | Combined fatigue & sleep ratio by profile |

---

## 🧩 File Output Structure

```
plots/
  ai_diagnostics/
    fatigue_trends.png
    sleep_distribution.png
    decision_histogram.png
    profile_panel.png
reports/
  ai_reports/
    ai_report_YYYYMMDD_HHMM.pdf
```

---

## 🧠 Developer Notes

- Works seamlessly with the async world logger (`AsyncDBLogger`)  
- Compatible with SQLite and PostgreSQL backends  
- Uses project config from `config/app.yaml` for DB connection  
- Safe guards for empty data and missing logs  
- PDF reports sort plots alphabetically for consistent layout  
- Async database connections are properly opened and closed each run

---

## 📜 Example Workflow

```bash
# 1. Run world simulation normally to accumulate logs
python world.py

# 2. Export telemetry
python -m tools.ai_diagnostics export-telemetry --out ai_telemetry.csv

# 3. Generate plots + PDF report
python -m tools.ai_diagnostics plot --infile ai_telemetry.csv
```

---

## 🧩 Maintenance

- Update plot styles or thresholds inside `PlotManager` as new AI metrics appear.  
- Extend `fetch_city_snapshots()` to correlate city performance (population, happiness, etc.) with AI activity.  
- Add future command categories (e.g., `combat`, `trade`, `espionage`) by expanding the histogram logic.

---

**Author:** Ada for City Sim v2  
**Version:** Diagnostics Suite v2.0  
**License:** MIT
