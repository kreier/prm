#!/usr/bin/env python3
"""Serve the PRM web interface strictly on localhost (127.0.0.1).

In `synthetic_demo` mode (default), all endpoints are read-only.
In `local_private` mode (`--data-file data/curated/dataset.json`), safe local
curation and dry-run sync endpoints are enabled strictly on 127.0.0.1.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import socketserver
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_contacts import audit_contacts  # noqa: E402
from export_sync import export_dry_run_sync  # noqa: E402
from rules_loader import load_rule_set  # noqa: E402

VALID_STATUSES = {"discovered", "candidate", "curated", "ignored"}
VALID_SYNC_TARGETS = {"iphone", "google", "carddav"}
CURATION_ROUTE_RE = re.compile(r"^/api/contacts/([A-Za-z0-9_-]+)/curation$")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def _is_loopback_host(host_header: str) -> bool:
    if not host_header:
        return False
    host = host_header.split(":", 1)[0].strip().lower()
    return host in ALLOWED_HOSTS


def apply_contact_curation_update(
    contact_id: str,
    payload: dict[str, Any],
    data_file: Path,
    decisions_file: Path,
) -> dict[str, Any]:
    """Validate and atomically persist a human curation decision locally."""
    if not data_file.exists():
        raise FileNotFoundError(f"Dataset file not found: {data_file}")

    dataset = json.loads(data_file.read_text(encoding="utf-8"))
    contacts = dataset.get("contacts", [])
    target_contact = next((c for c in contacts if c.get("id") == contact_id), None)
    if target_contact is None:
        raise KeyError(f"Unknown contact id: {contact_id}")

    new_status = payload.get("status", target_contact.get("status"))
    if new_status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{new_status}'")

    if "sync_targets" in payload:
        raw_targets = payload["sync_targets"]
        if not isinstance(raw_targets, list):
            raise ValueError("sync_targets must be a list")
        cleaned_targets = sorted({str(t) for t in raw_targets if str(t) in VALID_SYNC_TARGETS})
    else:
        cleaned_targets = list(target_contact.get("sync_targets", []))

    # Enforce ADR-0005: non-curated contacts can never stay opted in for external sync
    if new_status != "curated":
        cleaned_targets = []

    target_contact["status"] = new_status
    target_contact["sync_targets"] = cleaned_targets

    summary = dataset.setdefault("summary", {})
    summary["contacts_total"] = len(contacts)
    summary["curated_count"] = sum(1 for c in contacts if c.get("status") == "curated")
    summary["iphone_synced_count"] = sum(
        1 for c in contacts if "iphone" in (c.get("sync_targets") or [])
    )
    summary["candidate_count"] = sum(1 for c in contacts if c.get("status") == "candidate")
    summary["conflict_count"] = sum(1 for c in contacts if c.get("conflicts"))
    summary["ignored_noise_count"] = sum(1 for c in contacts if c.get("status") == "ignored")

    _atomic_write_json(data_file, dataset)

    master_file = data_file.parent / "contacts" / "master.json"
    if master_file.exists():
        _atomic_write_json(master_file, contacts)

    decisions: dict[str, Any] = {}
    if decisions_file.exists():
        decisions = json.loads(decisions_file.read_text(encoding="utf-8"))
        if not isinstance(decisions, dict):
            decisions = {}
    decisions[contact_id] = {
        "status": new_status,
        "sync_targets": cleaned_targets,
    }
    _atomic_write_json(decisions_file, decisions)
    return target_contact


class PRMRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(
        self,
        *args,
        data_file: Path,
        mode: str,
        repo_root: Path,
        rules_dir: Path,
        **kwargs,
    ):
        self._data_file = data_file
        self._mode = mode
        self._repo_root = repo_root
        self._rules_dir = rules_dir
        super().__init__(*args, **kwargs)

    def _send_json(self, status_code: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 65536:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Request body must be a JSON object")
        return data

    def do_GET(self) -> None:
        parsed_path = urlparse(self.path).path

        if parsed_path == "/api/dataset":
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

        if parsed_path == "/api/meta":
            self._send_json(
                200,
                {
                    "mode": self._mode,
                    "source": self._data_file.name,
                    "writable": self._mode == "local_private",
                },
            )
            return

        if parsed_path == "/api/audit":
            if not self._data_file.exists():
                self._send_json(404, {"error": "Dataset file not found"})
                return
            data = json.loads(self._data_file.read_text(encoding="utf-8"))
            curation_rules = load_rule_set("curation", self._rules_dir)
            report = audit_contacts(data.get("contacts", []), curation_rules)
            self._send_json(200, report)
            return

        super().do_GET()

    def do_POST(self) -> None:
        if self._mode != "local_private":
            self._send_json(403, {"error": "Write endpoints are disabled in synthetic_demo mode."})
            return
        if not _is_loopback_host(self.headers.get("Host", "")):
            self._send_json(403, {"error": "Invalid Host header for local write endpoint."})
            return

        parsed_path = urlparse(self.path).path
        match = CURATION_ROUTE_RE.match(parsed_path)
        if match:
            contact_id = match.group(1)
            try:
                body = self._read_json_body()
                decisions_file = self._repo_root / "data" / "state" / "curation-decisions.json"
                updated = apply_contact_curation_update(
                    contact_id=contact_id,
                    payload=body,
                    data_file=self._data_file,
                    decisions_file=decisions_file,
                )
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(200, {"contact": updated})
            return

        if parsed_path == "/api/sync/dry-run":
            try:
                body = self._read_json_body()
                target = str(body.get("target", "iphone"))
                if target not in {"iphone", "google"}:
                    raise ValueError(f"Unsupported sync target: {target}")
                contacts_path = self._data_file.parent / "contacts" / "master.json"
                if not contacts_path.exists():
                    contacts_path = self._data_file
                sources_path = self._repo_root / "data" / "parsed" / "contacts" / "sources.jsonl"
                out_dir = self._data_file.parent / "sync"
                report = export_dry_run_sync(
                    contacts_path=contacts_path,
                    sources_path=sources_path,
                    out_dir=out_dir,
                    rules_dir=self._rules_dir,
                    target=target,
                )
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            except FileNotFoundError as exc:
                self._send_json(404, {"error": str(exc)})
                return
            self._send_json(200, report)
            return

        self._send_json(404, {"error": "Unknown API endpoint"})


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
        repo_root=repo_root,
        rules_dir=repo_root / "rules",
    )

    with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
        print(
            f"PRM UI running at http://127.0.0.1:{args.port} "
            f"(mode: {mode}, writable: {mode == 'local_private'})"
        )
        print("Press Ctrl+C to stop.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
