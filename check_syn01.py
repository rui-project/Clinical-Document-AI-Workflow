import argparse
import json
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from time import perf_counter


SOURCE_SEGMENT_PATTERN = re.compile(r"^\s*\[(S[1-9]\d*)\]\s+(.*)$")


def review_and_export(source_path, draft_path, *, source_text=None):
    """Review one saved draft and return the output path after confirmation."""
    case_id = source_path.stem
    if source_text is None:
        source_text = source_path.read_text(encoding="utf-8")

    source_segments = {}
    for line in source_text.splitlines():
        match = SOURCE_SEGMENT_PATTERN.match(line)
        if not match:
            continue
        source_id, original_text = match.groups()
        if source_id in source_segments:
            raise SystemExit(f"Doppelte Quellen-ID: {source_id}. Kein Export.")
        source_segments[source_id] = original_text

    try:
        draft_records = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SystemExit(f"Entwurf konnte nicht geladen werden: {error}. Kein Export.") from error

    expected_ids = ["D1", "D2", "D3", "D4", "D5"]
    if (
        not isinstance(draft_records, list)
        or any(not isinstance(record, dict) for record in draft_records)
        or [record.get("id") for record in draft_records] != expected_ids
    ):
        raise SystemExit("Der Entwurf muss D1 bis D5 enthalten. Kein Export.")

    for record in draft_records:
        item_id = record["id"]
        if (
            not isinstance(record.get("field"), str)
            or not isinstance(record.get("text"), str)
            or not record["text"].strip()
            or not isinstance(record.get("source_ids"), list)
            or any(not isinstance(source_id, str) for source_id in record["source_ids"])
            or not isinstance(record.get("source_quotes"), dict)
            or not isinstance(record.get("is_open"), bool)
        ):
            raise SystemExit(f"{item_id}: Ungültige Entwurfsstruktur. Kein Export.")
        source_ids = record["source_ids"]
        source_quotes = record.get("source_quotes", {})

        for source_id in source_ids:
            if source_id not in source_segments:
                raise SystemExit(f"{item_id}: Quelle {source_id} fehlt. Kein Export.")

        if set(source_ids) != set(source_quotes):
            raise SystemExit(
                f"{item_id}: Quellen-IDs und Zitate passen nicht zusammen. Kein Export."
            )

        if not source_ids and not record["is_open"]:
            raise SystemExit(f"{item_id}: Quellenbeleg fehlt. Kein Export.")

        for source_id, quotes in source_quotes.items():
            if (
                not isinstance(quotes, list)
                or not quotes
                or any(
                    not isinstance(quote, str)
                    or not quote.strip()
                    or quote not in source_segments[source_id]
                    for quote in quotes
                )
            ):
                raise SystemExit(
                    f"{item_id}: Quellenbeleg stimmt nicht überein ({source_id}). "
                    "Kein Export."
                )

    # 每行依次保存：条目编号、字段、正文、引用、是否仍待核实。
    draft_items = [
        (
            record["id"],
            record["field"],
            record["text"],
            record["source_ids"],
            record["is_open"],
        )
        for record in draft_records
    ]
    sections = []
    open_items = []
    revision_history = []

    for index, item in enumerate(draft_items):
        item_id, field, text, source_ids, is_open = item

        print(f"\n{item_id} – {field}\nEntwurf: {text}")
        for source_id in source_ids:
            print(f"Quelle {source_id}: {source_segments[source_id]}")
        if not source_ids:
            print("Keine Quellenstelle vorhanden.")

        edited_text = input("Korrektur eingeben oder Enter zum Beibehalten: ").strip()
        final_text = edited_text or text
        was_corrected = final_text != text
        print(f"Zur Prüfung: {final_text}")

        if is_open:
            question = "Diesen Text übernehmen und den Punkt offen belassen? [j/N]: "
            review_label = (
                "Korrigiert, offen belassen" if was_corrected
                else "Geprüft, offen belassen"
            )
        else:
            question = "Stimmt dieser Text mit der Quelle überein? [j/N]: "
            review_label = "Korrigiert und geprüft" if was_corrected else "Geprüft"

        if input(question).strip().lower() != "j":
            raise SystemExit(f"Prüfung bei {item_id} beendet. Kein Export.")

        if was_corrected:
            revision_history.append({
                "id": item_id,
                "before": text,
                "after": final_text,
                "source_ids": source_ids.copy(),
            })
            draft_items[index] = (item_id, field, final_text, source_ids, is_open)

        sources = ", ".join(source_ids) or "Keine Quellenstelle vorhanden."
        sections.append(
            f"## {item_id} · {field}\n\n{final_text}\n\n"
            f"- Prüfentscheidung: {review_label}\n- Quellen: {sources}"
        )
        if is_open:
            open_items.append(f"- **{item_id} · {field}** — {final_text}")

    print("\nOffene Punkte:\n" + "\n".join(open_items))
    if input("\nVersion V2 bestätigen und exportieren? [j/N]: ").strip().lower() != "j":
        raise SystemExit("Bestätigung abgebrochen. Kein Export.")

    confirmed_at = datetime.now().astimezone()
    confirmed_items = deepcopy(draft_items)
    revision_blocks = []

    for revision in revision_history:
        sources = ", ".join(revision["source_ids"]) or "Keine Quellenstelle vorhanden."
        revision_blocks.append(
            f"### {revision['id']}\n\n"
            f"- Vorher: {revision['before']}\n"
            f"- Nachher: {revision['after']}\n"
            f"- Quellen: {sources}"
        )

    revision_section = (
        "## Änderungsverlauf\n\n"
        + ("\n\n".join(revision_blocks) or "Keine Änderungen.")
    )

    export_status = "Geprüft – offene Punkte vorhanden" if open_items else "Nach Prüfung bestätigt"
    markdown = "\n\n".join([
        f"# {case_id} · {export_status}",
        "Synthetischer Fall – Demonstrationsprototyp",
        f"- Bestätigte Version: V2\n"
        f"- Geprüft durch: Rui (Demo-Rolle)\n"
        f"- Bestätigt am: {confirmed_at.isoformat(timespec='seconds')}",
        *sections,
        "## Offene Punkte\n\n" + ("\n".join(open_items) or "Keine offenen Punkte."),
        revision_section,
        "## Originalnotiz\n\n```text\n" + source_text.rstrip("\r\n") + "\n```",
    ])

    if draft_items != confirmed_items:
        raise SystemExit(
            "Der Entwurf wurde nach der Bestätigung geändert. Kein Export."
        )
    export_dir = Path(__file__).resolve().parent / "exports"
    export_dir.mkdir(exist_ok=True)
    timestamp = confirmed_at.strftime("%Y%m%d-%H%M%S-%f")
    export_path = export_dir / f"{case_id}_V2_{timestamp}.md"
    export_path.write_text(markdown + "\n", encoding="utf-8")
    return export_path


def main():
    parser = argparse.ArgumentParser(description="Manuelle Prüfung und Export")
    parser.add_argument("--case", default="SYN-06", help="Fall-ID, z. B. SYN-04")
    args = parser.parse_args()
    source_path = Path(__file__).resolve().parent / "cases" / f"{args.case}.txt"
    draft_path = source_path.with_name(f"{source_path.stem}_draft.json")
    source_text = source_path.read_text(encoding="utf-8")

    input("准备好后按 Enter，显示原文并开始手工计时。")
    started_at = perf_counter()
    print(f"\n{source_text}", flush=True)
    input(f"请填写并保存手工草稿 {draft_path}，完成后按 Enter。")

    export_path = review_and_export(source_path, draft_path, source_text=source_text)
    print(f"\nExport gespeichert: {export_path}")
    input("请打开导出的 Markdown，核对完毕后按 Enter 停止计时。")
    print(f"{source_path.stem}｜手工总用时：{perf_counter() - started_at:.1f} 秒")


if __name__ == "__main__":
    main()
