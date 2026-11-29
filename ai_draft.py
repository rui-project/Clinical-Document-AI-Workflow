import json


def generate_draft(source_text, instructions, call_model):
    prompt = f"{instructions}\n\nOriginalnotiz:\n{source_text}"
    response_text = call_model(prompt)

    try:
        records = json.loads(response_text)
    except json.JSONDecodeError as error:
        raise ValueError("Das Modell hat kein gültiges JSON zurückgegeben.") from error

    if not isinstance(records, list) or len(records) != 5:
        raise ValueError("Der Entwurf muss genau fünf Einträge enthalten.")

    for index, record in enumerate(records, start=1):
        item_id = f"D{index}"

        if not isinstance(record, dict) or record.get("id") != item_id:
            raise ValueError(f"Der Eintrag {item_id} fehlt oder ist falsch angeordnet.")

        if (
            not isinstance(record.get("field"), str)
            or not isinstance(record.get("text"), str)
            or not record["text"].strip()
            or not isinstance(record.get("source_ids"), list)
            or not isinstance(record.get("source_quotes"), dict)
            or not isinstance(record.get("is_open"), bool)
        ):
            raise ValueError(f"{item_id}: Ungültige Entwurfsstruktur.")

    return records