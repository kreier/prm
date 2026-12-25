#!/usr/bin/env python3
"""Serve the PRM web interface strictly on localhost (127.0.0.1)."""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import socketserver
from pathlib import Path


class PRMRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, data_file: Path, mode: str, **kwargs):
        self._data_file = data_file
        self._mode = mode
        super().__init__(*args, **kwargs)

    def do_GET(self) -> None:
        if self.path == "/api/dataset":
            if not self._data_file.exists():
                self.send_error(404, "Dataset file not found")
                return
            payload = self._data_file.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if self.path == "/api/meta":
            body = json.dumps({"mode": self._mode, "source": self._data_file.name}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        super().do_GET()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the PRM web UI on localhost.")
    parser.add_argument("--port", type=int, default=8080, help="Port on 127.0.0.1.")
    parser.add_argument(
        "--data-file",
        type=Path,
        default=Path("examples/curated/demo-dataset.json"),
        help="Path to dataset JSON (defaults to synthetic demo data).",
    )
    args = parser.parse_args()

    repo_root = Path.cwd()
    web_dir = repo_root / "web"
    data_file = args.data_file if args.data_file.is_absolute() else (repo_root / args.data_file)
    mode = "synthetic_demo" if "examples" in data_file.parts else "local_private"

    handler = functools.partial(
        PRMRequestHandler,
        directory=str(web_dir),
        data_file=data_file,
        mode=mode,
    )

    with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"PRM UI running at http://127.0.0.1:{args.port} (mode: {mode})")
        print("Press Ctrl+C to stop.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
