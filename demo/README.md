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

## Demo video

| File | What |
|---|---|
| `video/Demo_Walkthrough.mp4` | Five-minute recorded walkthrough of the web app (Playground, assistant, Deployments, Monitor), for anyone who misses the live demo (handbook §10) |
| `video/Demo_walkthrough.srt` | Its subtitles, 28 cues, about 5 min 5 s |

`demo/` is outside the Docker image (`.dockerignore` is an allowlist), `make check` and the pipeline, so the files change nothing else. Keep the file under about 20 MB; upload it where the hackathon channel says.

## ShelfGuard live demo

The demo can be shown in the web app (see [`service/README.md`](../service/README.md)) or from
the command line, which needs no database:

```
make data SEED=42 OUT=data/out
make demo DATA_DIR=data/out                      # dry run: all 27 steps, nothing written
uv run python -m usecase.run usecase/usecase.yaml --no-dry-run --approve ask --data-dir data/out
cat outbox/dispute_D0004.md                      # one case filed automatically
grep D0060 outbox/analyst_queue.csv              # one sent to the analyst: OVER_LIMIT
```
