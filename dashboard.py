"""
dashboard.py
Terminal live dashboard using the `rich` library.
Polls the Store Intelligence API every 2 seconds and displays
a live table of metrics and anomalies.
"""

import time

import httpx
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text

API_BASE = "http://localhost:8080"
STORE_ID = "STORE_BLR_002"
POLL_INTERVAL = 2  # seconds


def build_table(metrics: dict | None, anomalies: dict | None, error: str | None) -> Table:
    """Build a Rich Table from the latest API data."""
    table = Table(
        title="🏬  Store Intelligence — Live Dashboard",
        title_style="bold cyan",
        border_style="bright_blue",
        show_lines=True,
        expand=True,
    )
    table.add_column("Store ID", style="bold white", width=18)
    table.add_column("Visitors", justify="right", style="bold green", width=10)
    table.add_column("Conversion %", justify="right", width=14)
    table.add_column("Queue Depth", justify="right", width=13)
    table.add_column("Active Anomalies", justify="right", width=18)

    if error:
        table.add_row(
            STORE_ID,
            Text("—", style="dim"),
            Text("—", style="dim"),
            Text("—", style="dim"),
            Text(error, style="bold red"),
        )
        return table

    visitors = str(metrics.get("unique_visitors", 0)) if metrics else "—"
    conv_rate = metrics.get("conversion_rate", 0) if metrics else 0
    conv_pct = f"{conv_rate * 100:.1f}%"
    queue = str(metrics.get("queue_depth", 0)) if metrics else "—"

    anomaly_count = len(anomalies.get("anomalies", [])) if anomalies else 0
    if anomaly_count > 0:
        anomaly_text = Text(str(anomaly_count), style="bold red")
    else:
        anomaly_text = Text("0", style="bold green")

    table.add_row(STORE_ID, visitors, conv_pct, queue, anomaly_text)

    # Show anomaly details below main row
    if anomalies and anomalies.get("anomalies"):
        for a in anomalies["anomalies"]:
            severity = a.get("severity", "INFO")
            sev_style = {"CRITICAL": "bold red", "WARN": "yellow", "INFO": "dim"}.get(
                severity, "white"
            )
            table.add_row(
                "",
                "",
                Text(f"[{severity}]", style=sev_style),
                Text(a.get("type", ""), style=sev_style),
                Text(a.get("suggested_action", "")[:40], style="dim"),
            )

    return table


def main():
    console = Console()
    console.print(
        "\n[bold cyan]Store Intelligence Dashboard[/bold cyan]  "
        "[dim]Press Ctrl+C to quit[/dim]\n"
    )

    with Live(console=console, refresh_per_second=1) as live:
        while True:
            metrics = None
            anomalies = None
            error = None

            try:
                r_metrics = httpx.get(
                    f"{API_BASE}/stores/{STORE_ID}/metrics", timeout=5
                )
                metrics = r_metrics.json()

                r_anomalies = httpx.get(
                    f"{API_BASE}/stores/{STORE_ID}/anomalies", timeout=5
                )
                anomalies = r_anomalies.json()
            except httpx.ConnectError:
                error = "API OFFLINE"
            except Exception as exc:
                error = f"Error: {exc}"

            table = build_table(metrics, anomalies, error)
            live.update(table)

            time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n👋 Dashboard stopped.")
