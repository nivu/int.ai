#!/usr/bin/env python3
"""
Celery worker starter with automatic daily restart using schedule library.
This is a more reliable cross-platform solution than bash scripts.

It also probes the worker over the broker every few minutes and restarts it
when it stops answering. A worker whose Redis connection was dropped by the
proxy can sit alive but deaf for hours (2026-10-19, 2026-12-09); a process
poll cannot see that, only a ping through the broker can.
"""

import os
import signal
import subprocess
import sys
import time
from datetime import datetime

import schedule

LIVENESS_INTERVAL_MINUTES = 5
LIVENESS_PING_TIMEOUT_SECONDS = 20
LIVENESS_FAILURES_BEFORE_RESTART = 2


class CeleryWorkerManager:
    def __init__(self):
        self.worker_process = None
        self.liveness_failures = 0
        self.script_dir = os.path.dirname(os.path.abspath(__file__))

        # Find celery command - try venv first, then system
        self.celery_cmd = "celery"
        venv_celery = os.path.join(self.script_dir, ".venv", "bin", "celery")
        if os.path.exists(venv_celery):
            self.celery_cmd = venv_celery

    def start_worker(self):
        """Start the Celery worker process."""
        if self.worker_process:
            print(f"[{datetime.now()}] Worker already running with PID: {self.worker_process.pid}")
            return

        print(f"[{datetime.now()}] Starting Celery worker...")
        print(f"[{datetime.now()}] Using celery: {self.celery_cmd}")

        self.worker_process = subprocess.Popen(
            [self.celery_cmd, "-A", "app.worker", "worker", "--loglevel=info", "--concurrency=4"],
            stdout=sys.stdout,
            stderr=sys.stderr,
            cwd=self.script_dir,
        )
        self.liveness_failures = 0
        print(f"[{datetime.now()}] Celery worker started with PID: {self.worker_process.pid}")

    def stop_worker(self):
        """Stop the Celery worker process gracefully."""
        if not self.worker_process:
            print(f"[{datetime.now()}] No worker process to stop")
            return

        print(f"[{datetime.now()}] Stopping Celery worker (PID: {self.worker_process.pid})...")
        try:
            # Send SIGTERM for graceful shutdown
            self.worker_process.terminate()
            # Wait up to 30 seconds for graceful shutdown
            self.worker_process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            print(f"[{datetime.now()}] Worker didn't stop gracefully, forcing shutdown...")
            self.worker_process.kill()
            self.worker_process.wait()

        self.worker_process = None
        print(f"[{datetime.now()}] Celery worker stopped")

    def restart_worker(self):
        """Restart the Celery worker."""
        print(f"[{datetime.now()}] Restarting Celery worker...")
        self.stop_worker()
        time.sleep(2)  # Brief pause between stop and start
        self.start_worker()

    def worker_responds(self) -> bool:
        """Ping the worker through the broker from a fresh connection.

        `celery inspect ping` exits 0 when at least one worker answers within
        the timeout and non-zero (69) when none does.
        """
        try:
            result = subprocess.run(
                [
                    self.celery_cmd,
                    "-A",
                    "app.worker",
                    "inspect",
                    "ping",
                    "-t",
                    str(LIVENESS_PING_TIMEOUT_SECONDS),
                ],
                cwd=self.script_dir,
                capture_output=True,
                text=True,
                timeout=LIVENESS_PING_TIMEOUT_SECONDS + 30,
            )
        except subprocess.TimeoutExpired:
            print(f"[{datetime.now()}] Liveness ping itself timed out")
            return False
        return result.returncode == 0

    def check_liveness(self):
        """Restart the worker after consecutive unanswered pings."""
        if not self.worker_process:
            return
        if self.worker_responds():
            if self.liveness_failures:
                print(f"[{datetime.now()}] Worker answering again")
            self.liveness_failures = 0
            return

        self.liveness_failures += 1
        print(
            f"[{datetime.now()}] Worker did not answer ping "
            f"({self.liveness_failures}/{LIVENESS_FAILURES_BEFORE_RESTART})"
        )
        if self.liveness_failures >= LIVENESS_FAILURES_BEFORE_RESTART:
            print(f"[{datetime.now()}] Worker unresponsive, restarting...")
            self.restart_worker()

    def cleanup(self, signum=None, frame=None):
        """Cleanup handler for graceful shutdown."""
        print(f"\n[{datetime.now()}] Received shutdown signal, cleaning up...")
        self.stop_worker()
        sys.exit(0)


def main():
    manager = CeleryWorkerManager()

    # Register signal handlers for graceful shutdown
    signal.signal(signal.SIGINT, manager.cleanup)
    signal.signal(signal.SIGTERM, manager.cleanup)

    # Start the worker initially
    manager.start_worker()

    # Schedule daily restart at 3:00 AM
    schedule.every().day.at("03:00").do(manager.restart_worker)

    # Probe the worker over the broker; restart it when it stops answering
    schedule.every(LIVENESS_INTERVAL_MINUTES).minutes.do(manager.check_liveness)

    print(f"[{datetime.now()}] Worker manager started. Daily restart scheduled at 03:00 AM")
    print(
        f"[{datetime.now()}] Liveness ping every {LIVENESS_INTERVAL_MINUTES} min, "
        f"restart after {LIVENESS_FAILURES_BEFORE_RESTART} misses"
    )
    print(f"[{datetime.now()}] Press Ctrl+C to stop")

    # Keep the script running and check schedule
    try:
        while True:
            schedule.run_pending()
            time.sleep(60)  # Check every minute

            # Check if worker process is still alive
            if manager.worker_process and manager.worker_process.poll() is not None:
                print(f"[{datetime.now()}] Worker process died unexpectedly, restarting...")
                manager.worker_process = None
                manager.start_worker()
    except KeyboardInterrupt:
        manager.cleanup()


if __name__ == "__main__":
    main()
