# Deployment evidence: where the system has run

Recorded Dec 24 2026. This is evidence that the stack starts and answers. It is not a benchmark: one question, not an eval case.

| Environment | Docker Compose? | Model | Result |
|---|---|---|---|
| Teammate's laptop, Dec 24 | **yes, the whole stack** | Qwen 2.5 3B, CPU | **passed**, two reported runs |
| Google Colab, Tesla T4 | **no**, Colab has no Docker | Qwen 2.5 3B, GPU | evaluation runs completed |
| CI (GitHub Actions), every PR | yes, without the two Ollama services | fake model | passed |
| Maro's laptop | yes | Qwen 2.5 3B, CPU | **did not succeed**: inference timeouts, as reported by Maro |

## 1. Teammate's laptop: successful Docker deployment

![Terminal with service status, loaded model and smoke test](../screenshots/deployment/teammate_laptop_smoke_20261224.png)

The screenshot is cropped to the terminal, and the local folder path is covered. Nothing else is changed.

**Seen in the screenshot (9:00 PM Cairo time)**
- Commit `02c6f22`, which was `main` at the time. The runtime is the same as at the tag `final-freeze`.
- `app`, `mcp`, `ollama` and `otel-lgtm` (the Grafana stack) are up and healthy; `ollama-pull` exited with 0.
- All four services had started within the last 4 minutes. The app came up last, about when the model step finished, which is
  the order `docker-compose.yml` sets.
- Model `qwen2.5:3b`, id `357c53fb659c`, 100% CPU, context 8192. Colab used the same id for the held-out run
  (`results/environment/env_m10_20261222T160548Z.txt`).
- Memory in use: `ollama` 2.829 GiB, `otel-lgtm` 1.352 GiB, `mcp` 120 MiB. Docker's limit is 9.581 GiB. The `app` row is cut off.

| Smoke test (`python -m scripts.smoke_qa` in the app container) | Run in the screenshot | Run typed by Maro, no output kept |
|---|---|---|
| Workflow, status | qa, answered | QA, answered |
| Answer | 15 January 2027 (correct) | 15 January 2027 (correct) |
| Citation | `inv.pdf` p.1 | `inv.pdf`, page 1 |
| Confidence, errors | 1.0, none | 1.0, none |
| Tokens | 917 | 917 |
| Latency | 22.469 s | 25.312 s |
| Result | SMOKE OK | SMOKE OK |

**Not shown**
- The start command. Maro sent the teammate a command list with `docker compose up -d --build`. That is what was asked, not a log
  of what ran.
- A first start from nothing. The list begins with a fresh clone, but the `ollama` and `otel-lgtm` containers were 3 days old, so this
  was an existing installation brought to `02c6f22`, with images and models already there.
- Data in Grafana. Maro reported later that evening that Grafana showed "no data" on this laptop; see section 6.

## 2. Colab: successful model runs, not a deployment

Colab ran the agent and a native Ollama directly in Python on a Tesla T4. There was no Docker, app container or Grafana. It produced the
final held-out run (`c504cc2`, 20 cases x 5 runs per prompt) and the other GPU experiments. Maro also reports a Colab smoke test that passed
in 12.43 s; no output of it is stored in the repository. It proves that the frozen agent works
on that machine; it says nothing about `docker compose up`.

## 3. Maro's laptop: unsuccessful, kept as a compatibility limitation

**Reported by Maro:** with the real model, inference timed out on this laptop, where Docker has about 3.675 GiB of memory. No terminal output or
commit was kept.

**Inferred, not confirmed:** too little memory. On the teammate's laptop, three of the four services alone used about 4.3 GiB, more than
this laptop gives Docker. That comparison fits the timeouts but does not prove the cause; a slow CPU could also contribute. The same laptop did run the
compose stack with the fake model on Dec 21, for the alert experiments (`docs/experiments/m9_simulation.md`).

**Requirement we state:** give Docker at least 6 GiB for the real model. This is our estimate from the figures above. Only
9.581 GiB has been tested.

## 4. Is the one-command start met?

The rubric asks for "One-command startup via `docker compose up`".

| Part | Shown by |
|---|---|
| A fresh clone starts with one command and answers with a citation | CI job `clean-machine`, fake model. It leaves out `ollama` and `ollama-pull` |
| The full stack runs with the real model and answers with a citation | Teammate's laptop, section 1 |
| No `.env` file is needed first | `docker compose config` gives the same output with and without `.env.example` copied to `.env` (checked Dec 24 on a fresh clone); CI job `compose` starts the stack without a `.env`. Copying the file is optional |
| The start command on that laptop | `docker compose up -d --build` was in the list sent to the teammate; **the run itself was not captured** |
| The first-time model download inside the full stack | **not recorded** |

We count it as met: together the two runs cover every service. The safest proof is the restart in section 5, recorded
from the command to the answer.

## 5. To complete the record, on the teammate's laptop

```powershell
docker compose down                 # keeps the models and data; never add -v here
docker compose up -d --build
docker compose ps -a
docker compose exec -T app python -m scripts.smoke_qa
docker compose --profile sim run --rm --build --entrypoint python simulator -m simulator.run --seed 42 --quiet --sessions 300 --fault-rate 0.15 --concurrency 4 --out /srv/data/simulated
docker compose exec -T app python -m scripts.grafana_check --url http://otel-lgtm:3000
docker stats --no-stream
```

Expected: four services healthy, `ollama-pull` exited 0, `SMOKE OK`, `"sessions": 300` in the simulator summary, and most dashboard
panels marked `data`. Then open <http://localhost:3000/d/aidoc-overview> (admin / admin) and take a screenshot.

## 6. Troubleshooting

| Symptom | What we know | What to do |
|---|---|---|
| Grafana says "No data" | Checked Dec 24 on the compose stack with the fake model: after the smoke test alone, 38 dashboard queries are empty. After 300 simulated sessions, 7 are (feedback, drift, model errors, 1-hour baseline). Panels show the last 30 minutes. **On the teammate's laptop this is the likely cause, not yet confirmed** | Run the simulator command in section 5, wait for `results -> ...`, then open the dashboard within 30 minutes. Set the traffic source to All |
| Nearly every simulated session fails | Happens with the plain `docker compose --profile sim run --rm simulator`. That form uses the shared `mcp` service, limited to 1 CPU and 1 GiB, while the simulator allows 1 second per tool call. CI shows it too: 267 of 300 sessions failed | Use the command in section 5: each session runs the tools inside the simulator container. Result in our check: 41 of 300 failed, with faults injected in 61 |
| Answers time out | Reported on the laptop with 3.675 GiB | Close other programs, give Docker more memory if the machine has it, or use another machine. See `docker stats --no-stream` |
| Port 11434 in use | The Windows Ollama app is running | Quit it and its tray icon, then `docker compose up -d` |
| First answer is slow | The model is loading | Wait 30 to 60 seconds and run the smoke test once before showing anything |
| Slow package downloads | | `docker compose build --build-arg PIP_INDEX_URL=<mirror>/simple` |

The settings behind the second row are in the frozen configuration and were not changed. The simulated sessions use the fake model, so these numbers
describe the monitoring check, never the agent's quality.
