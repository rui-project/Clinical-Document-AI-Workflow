import argparse
import json
from datetime import datetime
from pathlib import Path
from time import perf_counter
from urllib.error import URLError
from urllib.request import Request, urlopen

from ai_draft import generate_draft
from check_syn01 import review_and_export


def call_model(prompt):
    payload = {
        "model": "qwen3:4b-q4_K_M",
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "format": {
            "type": "array",
            "minItems": 5,
            "maxItems": 5,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "field": {"type": "string"},
                    "text": {"type": "string"},
                    "source_ids": {"type": "array", "items": {"type": "string"}},
                    "source_quotes": {
                        "type": "object",
                        "additionalProperties": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "is_open": {"type": "boolean"},
                },
                "required": [
                    "id", "field", "text",
                    "source_ids", "source_quotes", "is_open",
                ],
            },
        },
        "options": {"temperature": 0, "num_predict": 2048},
    }
    request = Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=300) as response:
        result = json.load(response)

    done_reason = result.get("done_reason")
    print("模型结束原因：", done_reason, flush=True)
    if done_reason == "length":
        raise ValueError("模型输出达到长度上限，草稿可能不完整。")
    return result["message"]["content"]


def run_timed_ai_review(source_path, source_text, instructions, model_call):
    file_prefix = f"{source_path.stem}_AI-Qwen3-4B"
    raw_path = source_path.with_name(f"{file_prefix}_draft.json")
    review_path = source_path.with_name(f"{file_prefix}_review_draft.json")
    if raw_path.exists() or review_path.exists():
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        raw_path = source_path.with_name(f"{file_prefix}_{timestamp}_draft.json")
        review_path = source_path.with_name(f"{file_prefix}_{timestamp}_review_draft.json")

    input("准备好后按 Enter，显示原文并开始 AI 辅助计时。")
    started_at = perf_counter()
    print(f"\n{source_text}", flush=True)
    print(f"正在用本地 Qwen3-4B 生成 {source_path.stem} 草稿……", flush=True)

    generation_started_at = perf_counter()
    try:
        records = generate_draft(source_text, instructions, model_call)
    except (URLError, TimeoutError, ValueError) as error:
        raise SystemExit(f"AI 草稿生成失败：{error}。未导出。") from error
    generation_seconds = perf_counter() - generation_started_at

    draft_json = json.dumps(records, ensure_ascii=False, indent=2) + "\n"
    for path in (raw_path, review_path):
        with path.open("x", encoding="utf-8") as draft_file:
            draft_file.write(draft_json)

    print("生成的条目：", [record["id"] for record in records])
    print(f"AI 初稿：{raw_path}")
    print(f"审核副本：{review_path}")
    input("如需修改引用或开放状态，请修改并保存审核副本，然后按 Enter 进入逐项审核。")

    export_path = review_and_export(source_path, review_path, source_text=source_text)
    print(f"\nExport gespeichert: {export_path}")
    input("请打开导出的 Markdown，核对完毕后按 Enter 停止计时。")
    elapsed_seconds = perf_counter() - started_at
    print(f"{source_path.stem}｜模型生成与解析：{generation_seconds:.1f} 秒")
    print(f"{source_path.stem}｜AI 辅助总用时：{elapsed_seconds:.1f} 秒")


def main():
    parser = argparse.ArgumentParser(description="AI 草稿生成、审核和计时")
    parser.add_argument("--case", default="SYN-06", help="案例编号，例如 SYN-04")
    args = parser.parse_args()
    project_dir = Path(__file__).resolve().parent
    source_path = project_dir / "cases" / f"{args.case}.txt"
    prompt_path = project_dir / "SYN-06_prompt.txt"
    source_text = source_path.read_text(encoding="utf-8")
    prompt_text = prompt_path.read_text(encoding="utf-8")
    instructions = prompt_text.split("\nOriginalnotiz:", maxsplit=1)[0].strip()

    run_timed_ai_review(source_path, source_text, instructions, call_model)


if __name__ == "__main__":
    main()
