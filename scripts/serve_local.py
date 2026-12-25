#!/usr/bin/env python3
"""Serve the PRM web interface strictly on localhost (127.0.0.1).

In `synthetic_demo` mode (default), all endpoints are read-only.
In `local_private` mode (`--local` or `--data-file data/curated/dataset.json`),
safe local curation, mbox import (including extensionless files), and dry-run
sync endpoints are enabled strictly on 127.0.0.1.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import json
import re
import shutil
import socketserver
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_contacts import audit_contacts  # noqa: E402
from build_curated import build_curated  # noqa: E402
from build_index import build_sqlite_index  # noqa: E402
from export_data import export_contacts_payload, export_emails_payload  # noqa: E402
from export_sync import export_dry_run_sync  # noqa: E402
from import_mbox import ingest_mbox_directory, is_mbox_file  # noqa: E402
from rules_loader import active_rule_summaries, load_rule_set  # noqa: E402

VALID_STATUSES = {"discovered", "candidate", "curated", "ignored"}
VALID_SYNC_TARGETS = {"iphone", "google", "carddav"}
VALID_NAME_ORDERS = {"given_family", "family_given"}
NAME_STRING_FIELDS = ("display_name", "given_name", "middle_name", "family_name", "nickname", "photo_tag")
CURATION_ROUTE_RE = re.compile(r"^/api/contacts/([A-Za-z0-9_-]+)/curation$")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
MAX_UPLOAD_BYTES = 512 * 1024 * 1024  # 512 MiB per uploaded mbox file
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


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


def sanitize_upload_filename(raw_name: str) -> str:
    """Return a safe single-segment filename while preserving extensionless names."""
    base = unquote(raw_name or "").replace("\\", "/").split("/")[-1].strip()
    base = SAFE_NAME_RE.sub("_", base).strip("._")
    if not base:
        raise ValueError("Invalid or empty filename.")
    return base[:128]


def sanitize_account_subdir(account: str) -> str:
    """Return a safe folder name for grouping uploaded backups by email account."""
    cleaned = SAFE_NAME_RE.sub("-", account.strip().lower().replace("@", "-at-")).strip("-._")
    return cleaned[:80]


def empty_local_dataset(rules_dir: Path) -> dict[str, Any]:
    """Return a valid empty dataset payload when local_private workspace has no imports yet."""
    return {
        "dataset_mode": "local_private",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "notice": "Local private workspace (no backups imported yet — never commit data/).",
        "summary": {
            "contacts_total": 0,
            "curated_count": 0,
            "iphone_synced_count": 0,
            "candidate_count": 0,
            "conflict_count": 0,
            "ignored_noise_count": 0,
            "unique_messages": 0,
            "photo_events": 0,
            "backups_ingested": 0,
        },
        "contacts": [],
        "edges": [],
        "ingestion_runs": [],
        "photo_events": [],
        "active_rules": active_rule_summaries(rules_dir),
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def store_raw_mbox_file(
    temp_path: Path,
    raw_filename: str,
    raw_email_dir: Path,
    account: str = "",
) -> tuple[Path, bool]:
    """Validate and immutably store an uploaded mbox file under raw_email_dir.

    Returns `(saved_path, already_existed_with_same_hash)`.
    Never overwrites an existing file with different content.
    """
    if not is_mbox_file(temp_path, allow_header_sniff=True):
        # Also reject empty or non-mbox payloads even if named *.mbox
        raise ValueError(
            "File does not appear to be an mbox archive (expected first line starting with 'From ')."
        )
    # Extra header guard even when filename ends in .mbox
    with temp_path.open("rb") as handle:
        first_non_empty = b""
        for _ in range(8):
            line = handle.readline(4096)
            if not line:
                break
            if line.strip():
                first_non_empty = line
                break
    if not first_non_empty.startswith(b"From "):
        raise ValueError(
            "File does not appear to be an mbox archive (expected first line starting with 'From ')."
        )

    safe_name = sanitize_upload_filename(raw_filename)
    target_dir = raw_email_dir
    if account.strip():
        slug = sanitize_account_subdir(account)
        if slug:
            target_dir = raw_email_dir / slug
    target_dir.mkdir(parents=True, exist_ok=True)

    file_hash = _sha256_file(temp_path)
    dest = target_dir / safe_name

    if dest.exists():
        if _sha256_file(dest) == file_hash:
            return dest, True
        stem = dest.stem
        suffix = dest.suffix
        dest = target_dir / f"{stem}-{file_hash[:8]}{suffix}"
        if dest.exists() and _sha256_file(dest) == file_hash:
            return dest, True

    shutil.move(str(temp_path), str(dest))
    return dest, False


def run_mbox_import_and_rebuild(
    repo_root: Path,
    rules_dir: Path,
    data_file: Path,
    account: str = "",
    only_files: list[Path] | None = None,
) -> dict[str, Any]:
    """Run incremental mbox ingestion, rebuild curated dataset, and refresh SQLite index."""
    raw_email_dir = repo_root / "data" / "raw" / "email"
    parsed_dir = repo_root / "data" / "parsed"
    state_dir = repo_root / "data" / "state"
    curated_dir = data_file.parent

    raw_email_dir.mkdir(parents=True, exist_ok=True)
    stats = ingest_mbox_directory(
        input_dir=raw_email_dir,
        output_dir=parsed_dir / "email",
        manifest_path=state_dir / "email-manifest.json",
        account=account or None,
        only_files=only_files,
    )
    summary = build_curated(
        parsed_dir=parsed_dir,
        state_dir=state_dir,
        out_dir=curated_dir,
        rules_dir=rules_dir,
        dataset_mode="local_private",
    )
    db_path = state_dir / "prm.sqlite"
    index_stats = build_sqlite_index(parsed_dir, curated_dir, db_path)
    return {
        "import": stats,
        "summary": summary,
        "index": index_stats,
    }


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

    decision_entry: dict[str, Any] = {
        "status": new_status,
        "sync_targets": cleaned_targets,
    }

    for field in NAME_STRING_FIELDS:
        if field in payload:
            if not isinstance(payload[field], str):
                raise ValueError(f"{field} must be a string")
            cleaned = payload[field].strip()
            if field == "display_name" and not cleaned:
                raise ValueError("display_name cannot be empty")
            target_contact[field] = cleaned
            decision_entry[field] = cleaned

    if "name_order" in payload:
        order = str(payload["name_order"]).strip()
        if order not in VALID_NAME_ORDERS:
            raise ValueError(f"Invalid name_order '{order}'")
        target_contact["name_order"] = order
        decision_entry["name_order"] = order

    if "aliases" in payload:
        raw_aliases = payload["aliases"]
        if not isinstance(raw_aliases, list):
            raise ValueError("aliases must be a list")
        cleaned_aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
        target_contact["aliases"] = cleaned_aliases
        decision_entry["aliases"] = cleaned_aliases

    if "is_self" in payload:
        if not isinstance(payload["is_self"], bool):
            raise ValueError("is_self must be a boolean")
        target_contact["is_self"] = payload["is_self"]
        decision_entry["is_self"] = payload["is_self"]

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
    existing = decisions.get(contact_id, {})
    if isinstance(existing, dict):
        merged_decision = dict(existing)
        merged_decision.update(decision_entry)
    else:
        merged_decision = decision_entry
    decisions[contact_id] = merged_decision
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

    def _load_active_dataset(self) -> dict[str, Any]:
        if self._data_file.exists():
            return json.loads(self._data_file.read_text(encoding="utf-8"))
        if self._mode == "local_private":
            return empty_local_dataset(self._rules_dir)
        raise FileNotFoundError(f"Dataset file not found: {self._data_file}")

    def _send_json_download(self, payload: Any, filename: str) -> None:
        body = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        safe_file = SAFE_NAME_RE.sub("-", filename).strip("-._") or "export.json"
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{safe_file}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed_url = urlparse(self.path)
        parsed_path = parsed_url.path
        query_params = parse_qs(parsed_url.query)

        if parsed_path == "/api/dataset":
            try:
                data = self._load_active_dataset()
            except FileNotFoundError:
                self.send_error(404, "Dataset file not found")
                return
            self._send_json(200, data)
            return

        if parsed_path == "/api/meta":
            self._send_json(
                200,
                {
                    "mode": self._mode,
                    "source": self._data_file.name,
                    "writable": self._mode == "local_private",
                    "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
                },
            )
            return

        if parsed_path == "/api/audit":
            try:
                data = self._load_active_dataset()
            except FileNotFoundError:
                self._send_json(404, {"error": "Dataset file not found"})
                return
            curation_rules = load_rule_set("curation", self._rules_dir)
            report = audit_contacts(data.get("contacts", []), curation_rules)
            self._send_json(200, report)
            return

        if parsed_path == "/api/export/emails":
            if self._mode != "local_private":
                self._send_json(403, {"error": "Email export endpoint is disabled in synthetic_demo mode."})
                return
            account = (query_params.get("account", [""])[0] or "").strip() or None
            messages_path = self._repo_root / "data" / "parsed" / "email" / "messages.jsonl"
            payload = export_emails_payload(messages_path, account=account)
            slug = sanitize_account_subdir(account) if account else "all"
            self._send_json_download(payload, f"prm-emails-{slug}.json")
            return

        if parsed_path == "/api/export/contacts":
            if self._mode != "local_private":
                self._send_json(403, {"error": "Contact export endpoint is disabled in synthetic_demo mode."})
                return
            account = (query_params.get("account", [""])[0] or "").strip() or None
            data = self._load_active_dataset()
            messages_path = self._repo_root / "data" / "parsed" / "email" / "messages.jsonl"
            payload = export_contacts_payload(data.get("contacts", []), messages_path, account=account)
            slug = sanitize_account_subdir(account) if account else "all"
            self._send_json_download(payload, f"prm-contacts-{slug}.json")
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

        if parsed_path == "/api/import/mbox/upload":
            raw_name = self.headers.get("X-PRM-Filename", "")
            account = unquote(self.headers.get("X-PRM-Account", "")).strip()
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length header."})
                return
            if length <= 0:
                self._send_json(400, {"error": "Empty upload body."})
                return
            if length > MAX_UPLOAD_BYTES:
                self._send_json(
                    413,
                    {
                        "error": (
                            f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB upload limit. "
                            "Copy it directly into data/raw/email/ and use Scan Folder."
                        )
                    },
                )
                return

            tmp_path: Path | None = None
            try:
                raw_email_dir = self._repo_root / "data" / "raw" / "email"
                raw_email_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(delete=False, dir=str(self._repo_root / "data" / "state")) as tmp:
                    tmp_path = Path(tmp.name)
                    remaining = length
                    while remaining > 0:
                        chunk = self.rfile.read(min(65536, remaining))
                        if not chunk:
                            break
                        tmp.write(chunk)
                        remaining -= len(chunk)
                if remaining > 0:
                    raise ValueError("Upload interrupted before all bytes were received.")

                saved_path, already_existed = store_raw_mbox_file(
                    temp_path=tmp_path,
                    raw_filename=raw_name,
                    raw_email_dir=raw_email_dir,
                    account=account,
                )
                tmp_path = None  # moved or reused

                result = run_mbox_import_and_rebuild(
                    repo_root=self._repo_root,
                    rules_dir=self._rules_dir,
                    data_file=self._data_file,
                    account=account,
                    only_files=[saved_path],
                )
                result["saved_as"] = saved_path.relative_to(raw_email_dir).as_posix()
                result["already_present"] = already_existed
                self._send_json(200, result)
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            finally:
                if tmp_path is not None and tmp_path.exists():
                    tmp_path.unlink()
            return

        if parsed_path == "/api/import/mbox/scan":
            try:
                body = self._read_json_body()
                account = str(body.get("account", "")).strip()
                result = run_mbox_import_and_rebuild(
                    repo_root=self._repo_root,
                    rules_dir=self._rules_dir,
                    data_file=self._data_file,
                    account=account,
                )
                self._send_json(200, result)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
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
        "--local",
        action="store_true",
        help="Shorthand for --data-file data/curated/dataset.json (enables local curation & import).",
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        default=Path("examples/curated/demo-dataset.json"),
        help="Path to dataset JSON (defaults to synthetic demo data).",
    )
    args = parser.parse_args()

    repo_root = Path.cwd()
    web_dir = repo_root / "web"
    chosen_data = Path("data/curated/dataset.json") if args.local else args.data_file
    data_file = chosen_data if chosen_data.is_absolute() else (repo_root / chosen_data)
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
