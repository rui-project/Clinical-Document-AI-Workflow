"""Local browser review for the existing SYN case files and Ollama adapter."""
import argparse
import json
import re
from copy import deepcopy
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter
from urllib.error import URLError
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
CASE_ID = re.compile(r"SYN-[0-9]+")
SOURCE_ID = re.compile(r"^\s*\[(S[1-9][0-9]*)\]\s+(.*)$")
FIELDS = (
    "Gesprächsdatum",
    "Anlass / berichtete Beschwerden",
    "Beginn / zeitlicher Verlauf",
    "Alltag / Belastungen",
    "Genanntes Anliegen",
)
SESSIONS = {}


def blank_draft():
    return [
        dict(id=f"D{i}", field=field, text="", source_ids=[], source_quotes={}, is_open=False)
        for i, field in enumerate(FIELDS, 1)
    ]


def open_case(case_id):
    if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
        raise ValueError("Choose a SYN case.")
    raw = (ROOT / "cases" / f"{case_id}.txt").read_text(encoding="utf-8-sig")
    segments = {}
    for line in raw.splitlines():
        match = SOURCE_ID.match(line)
        if match:
            source_id, text = match.groups()
            if source_id in segments:
                raise ValueError(f"Duplicate source ID: {source_id}.")
            segments[source_id] = text
    if not segments:
        raise ValueError("This case has no numbered [S1] source passages.")
    session_id = uuid4().hex
    session = dict(case=case_id, source=raw, segments=segments, baseline=blank_draft(),
                   origin="Manual", generated_seconds=None)
    SESSIONS[session_id] = session
    return dict(session=session_id, case=case_id, source=raw,
                segments=segments, records=session["baseline"])


def check_draft(records, segments, *, final=False):
    if not isinstance(records, list) or len(records) != len(FIELDS):
        raise ValueError("The draft must contain D1–D5.")
    for index, (record, field) in enumerate(zip(records, FIELDS), 1):
        if not isinstance(record, dict) or record.get("id") != f"D{index}" or record.get("field") != field:
            raise ValueError(f"D{index}: the field name or ID is incorrect.")
        ids, quotes = record.get("source_ids"), record.get("source_quotes")
        if (
            not isinstance(record.get("text"), str)
            or not isinstance(record.get("is_open"), bool)
            or not isinstance(ids, list)
            or not all(isinstance(item, str) for item in ids)
            or not isinstance(quotes, dict)
            or not all(isinstance(items, list) and all(isinstance(q, str) for q in items) for items in quotes.values())
        ):
            raise ValueError(f"D{index}: invalid draft structure.")
        if not final:
            continue
        if not record["text"].strip():
            raise ValueError(f"D{index}: enter the reviewed wording.")
        if len(ids) != len(set(ids)) or set(ids) != set(quotes):
            raise ValueError(f"D{index}: source IDs and quote keys must match.")
        if not ids and not record["is_open"]:
            raise ValueError(f"D{index}: add evidence or mark the field open.")
        for source_id in ids:
            if source_id not in segments or not quotes[source_id] or any(
                not quote.strip() or quote not in segments[source_id] for quote in quotes[source_id]
            ):
                raise ValueError(f"D{index}: check the verbatim quote for {source_id}.")


def store_baseline(session, records, origin, generation_seconds=None):
    check_draft(records, session["segments"])
    session.update(baseline=deepcopy(records), origin=origin, generated_seconds=generation_seconds)
    return {"records": records, "generation_seconds": generation_seconds}


def generate(session):
    try:
        from ai_draft import generate_draft
        from test_ollama_draft import call_model
    except ImportError as error:
        raise ValueError("Place the page beside the project's ai_draft.py and test_ollama_draft.py.") from error
    instructions = (ROOT / "SYN-06_prompt.txt").read_text(encoding="utf-8-sig")
    instructions = instructions.split("\nOriginalnotiz:", 1)[0].strip()
    started = perf_counter()
    records = generate_draft(session["source"], instructions, call_model)
    result = store_baseline(session, records, "Qwen3-4B", perf_counter() - started)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    filename = f'{session["case"]}_Web_Qwen3-4B_{stamp}_draft.json'
    with (ROOT / "cases" / filename).open("x", encoding="utf-8") as file:
        json.dump(records, file, ensure_ascii=False, indent=2)
        file.write("\n")
    result["filename"] = filename
    return result


def evidence(record):
    return ", ".join(record["source_ids"]) or "Keine Quellenstelle vorhanden."


def export_record(session, records, accepted):
    check_draft(records, session["segments"], final=True)
    if accepted != [record["id"] for record in records]:
        raise ValueError("Confirm all five fields before exporting.")
    sections, open_items, changes = [], [], []
    confirmed_at = datetime.now().astimezone()
    for before, record in zip(session["baseline"], records):
        label = f'{record["id"]} · {record["field"]}'
        changed = any(before[k] != record[k] for k in ("text", "source_ids", "source_quotes", "is_open"))
        decision = "Korrigiert und geprüft" if changed else "Geprüft"
        if record["is_open"]:
            decision += ", offen belassen"
            open_items.append(f'- **{label}** — {record["text"]}')
        sections.append(f'## {label}\n\n{record["text"]}\n\n'
                        f'- Prüfentscheidung: {decision}\n- Quellen: {evidence(record)}')
        if changed:
            changes.append(
                f'### {record["id"]}\n\n'
                f'- Vorher: {before["text"] or "(leer)"}\n- Nachher: {record["text"]}\n'
                f'- Quellen vorher: {evidence(before)}\n- Quellen nachher: {evidence(record)}\n'
                f'- Offen: {"ja" if before["is_open"] else "nein"} → {"ja" if record["is_open"] else "nein"}'
            )
            if before["source_quotes"] != record["source_quotes"]:
                for name, item in (("Zitate vorher", before), ("Zitate nachher", record)):
                    quotes = "; ".join(f'{sid}: ' + " / ".join(values) for sid, values in item["source_quotes"].items())
                    changes[-1] += f'\n- {name}: {quotes or "(keine)"}'
    heading = "Geprüft – offene Punkte vorhanden" if open_items else "Nach Prüfung bestätigt"
    stamp = confirmed_at.strftime("%Y%m%d-%H%M%S-%f")
    case = session["case"]
    filename = f"{case}_Web_V2_{stamp}.md"
    source = session["source"].rstrip("\r\n")
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", source)), default=0))
    markdown = "\n\n".join([
        f"# {case} · {heading}",
        "Synthetischer Fall – Demonstrationsprototyp",
        f'- Bestätigte Version: V2\n- Bestätigt am: {confirmed_at.isoformat(timespec="seconds")}\n'
        f'- Entwurf: {session["origin"]}',
        *sections,
        "## Offene Punkte\n\n" + ("\n".join(open_items) or "Keine offenen Punkte."),
        "## Änderungsverlauf\n\n" + ("\n\n".join(changes) or "Keine Änderungen."),
        f"## Originalnotiz\n\n{fence}text\n{source}\n{fence}",
    ]) + "\n"
    dest = ROOT / "exports"
    dest.mkdir(exist_ok=True)
    with (dest / filename).open("x", encoding="utf-8") as file:
        file.write(markdown)
    return dict(filename=filename, markdown=markdown)


class ReviewHandler(BaseHTTPRequestHandler):
    def send_content(self, status, mime, data):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, obj):
        self.send_content(status, "application/json; charset=utf-8",
                          json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        if self.path == "/":
            self.send_content(200, "text/html; charset=utf-8", (ROOT / "review_web.html").read_bytes())
        elif self.path == "/api/cases":
            self.send_json(200, {"cases": sorted(
                file.stem for file in (ROOT / "cases").glob("*.txt")
                if file.is_file() and CASE_ID.fullmatch(file.stem)
            )})
        else:
            self.send_error(404)

    def do_POST(self):
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a JSON request.")
            origin = self.headers.get("Origin")
            if origin and origin != f"http://127.0.0.1:{self.server.server_port}":
                raise ValueError("Use the local address printed by the review server.")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 2_000_000:
                raise ValueError("Invalid request size.")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object.")
            if self.path == "/api/open":
                result = open_case(data.get("case"))
            else:
                session_id = data.get("session")
                session = SESSIONS.get(session_id) if isinstance(session_id, str) else None
                if session is None:
                    raise ValueError("Open the case again to start a review session.")
                if self.path == "/api/generate":
                    result = generate(session)
                elif self.path == "/api/import":
                    result = store_baseline(session, data.get("records"), "Imported JSON")
                elif self.path == "/api/export":
                    result = export_record(session, data.get("records"), data.get("accepted"))
                else:
                    self.send_error(404)
                    return
            self.send_json(200, result)
        except URLError as error:
            self.send_json(503, {"error": f"Ollama could not respond. Check the local Ollama service. {error.reason}"})
        except (ValueError, OSError) as error:
            self.send_json(400, {"error": str(error)})


def main():
    parser = argparse.ArgumentParser(description="Local source and draft review")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), ReviewHandler) as server:
        print(f"Review page: http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
