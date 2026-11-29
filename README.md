# Clinical-Document-AI-Workflow

# AI-assisted workflow: first, launch Ollama and prepare a local model.
ollama pull qwen3:4b-q4_K_M
python test_ollama_draft.py --case SYN-06

# Manual process
Copy-Item examples/SYN-06/blank-draft.json cases/SYN-06_draft.json
python check_syn01.py --case SYN-06

# Browser Audit
python review_web.py
# Open http://127.0.0.1:8765
