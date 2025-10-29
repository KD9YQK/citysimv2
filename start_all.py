"""
Development orchestrator for City Sim v2.

Runs both the API (FastAPI via start.py)
and the world engine (start_world.py) concurrently.

Gracefully stops both on Ctrl+C.
"""

from __future__ import annotations

import asyncio
import signal
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent


async def _spawn(label: str, *args: str) -> asyncio.subprocess.Process:
    """
    Start a subprocess and stream its stdout/stderr with a prefix label.
    """
    print(f"[orchestrator] Launching {label}: {' '.join(args)}")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        cwd=str(ROOT),
    )

    async def _reader():
        assert proc.stdout
        async for line in proc.stdout:
            sys.stdout.write(f"[{label}] {line.decode(errors='ignore')}")
    asyncio.create_task(_reader())

    return proc


async def main() -> None:
    """
    Launch API and world concurrently and keep them alive
    until interrupted.
    """
    api_proc = await _spawn("api", "start_api.py")
    world_proc = await _spawn("world", "start_world.py")

    stop_evt = asyncio.Event()

    def _stop_signal(*_):
        print("\n[orchestrator] Received stop signal, terminating...")
        stop_evt.set()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop_signal)
        except NotImplementedError:
            pass

    await stop_evt.wait()

    # Terminate both processes
    for label, proc in (("api", api_proc), ("world", world_proc)):
        if proc.returncode is None:
            print(f"[orchestrator] Stopping {label}...")
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                print(f"[orchestrator] {label} did not exit cleanly; killing.")
                proc.kill()

    print("[orchestrator] All processes stopped. Goodbye.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[orchestrator] Interrupted by user.")
