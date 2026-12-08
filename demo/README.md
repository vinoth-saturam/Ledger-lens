# demo/

Anything that helps you show your use case: a Streamlit or Gradio app, a notebook,
slides, a script that replays a run record, an agent framework (LangChain, CrewAI,
LangGraph, and so on).

Rules:

- **Anything goes here, and only here.** Frameworks and UI libraries may be used in
  `demo/` but never in `blocks/` or `contract/`.
- **Nothing here is plugged into the product.** Only `blocks/` is. If the demo needs
  logic that matters, put it in a block and call the block from the demo.
- Call your use case the same way the runner does, so the demo shows the real thing:

```python
from pathlib import Path
from usecase.run import run_usecase

result = run_usecase(Path("usecase/usecase.yaml"), approve="auto")   # dry run
for step_id, output in result.outputs.items():
    print(step_id, output.model_dump_json(indent=2)[:500])
```

- `make demo` is a dry run: approval steps are shown and recorded as "pending
  approval", nothing is written. To show a real approval, run
  `uv run python -m usecase.run usecase/usecase.yaml --no-dry-run --approve ask`.
- Add your demo's extra packages with `uv add --group demo <package>` so they stay
  out of the main dependencies.
- `demo/` is not linted, type-checked or tested by `make check`.

## ShelfGuard live demo (Studio UI)

`demo/studio/` is the ROIzor Studio front end from the starter repo, with one added page, `/shelfguard`.
`demo/server.py` is a small standard-library API that runs the real use case for it.

```
uv run python demo/server.py                 # the runner API on http://127.0.0.1:8765
cd demo/studio && npm install && npm run dev  # http://localhost:5173/shelfguard
```

- **1. Plan a run** is a dry run: all 18 steps, nothing written.
- **2. File the disputes for real** is the same run with `--no-dry-run`: it writes a dispute pack per auto-filed
  case to `outbox/` and sends the rest to `outbox/analyst_queue.csv`. It asks for a yes first.
- **Break it on purpose** points the run at a missing data folder to show a failure that writes nothing.
- If a block ever sets `needs_approval`, the run pauses and the page shows Approve / Deny.
