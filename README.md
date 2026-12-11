# tamil-story-lab

Collect Tamil storytelling videos, label each one a hit or flop against its own channel's normal, and test whether the script rubric (from the step-1 playbook) predicts which is which.

## Pipeline

| Step | Command | Output |
|---|---|---|
| 1. Creators | `config/creators.yaml` (25 YouTube + 1 Instagram, picked by Claude); `python -m tsl.discover --verify --search` | verified list + new candidates |
| 2. Collect | `python -m tsl.youtube_api --max 100` (needs `YOUTUBE_API_KEY` or `Youtube_Key`) | `data/raw/youtube_api/` |
| 3. Label | `python -m tsl.outliers` | `data/processed/videos.csv` |
| 4. Captions | `python -m tsl.transcripts --sample 6` (run on a home connection) | `data/transcripts/` |
| 5. Score | score openings against `tsl/rubric.py`, save to `data/scores/*.csv` | |
| 6. Calibrate | `python -m tsl.calibrate data/scores/<file>.csv` | `reports/calibration_*.md` |

`data/raw/channels/` holds rows pulled through Firecrawl/ScrapeCreators; `tsl.outliers` merges them with API rows (API wins).

Tests: `python3 -m unittest discover tests`

## Status

Pilot findings: [reports/2026-12-11_step2_pilot.md](reports/2026-12-11_step2_pilot.md)

Never commit API keys. The key lives in the cloud environment only.

Whisper on Ani's laptop: set `HF_HUB_OFFLINE=1` (models tiny/small/medium/large-v3 are already downloaded; the online update check hangs) and use greedy decoding to avoid loops on speech over music.

## Machine listening (audio rubric ear criteria)

`tsl/listen/` scores emotion, delivery, hook energy and pronunciation with two models on a RunPod GPU:
AI4Bharat IndicConformer (Tamil ASR, compared word by word with the script to flag ழ/ள/ல, ற/ர, ண/ன/ந slips)
and Qwen3-Omni-30B-A3B-Instruct (audio judge). Run from the laptop:

    python -m tsl.listen.runpod_job config/listen_flood.json --out data/scores/audio/listen_flood.json
    python -m tsl.listen.score data/scores/audio/listen_flood.json --report reports/listen_flood.md

Keys stay on the laptop: `~/.runpod/api_key` (or `RUNPOD_API_KEY`) and the Hugging Face token from
`huggingface-cli login` (the AI4Bharat model is gated). The pod is deleted at the end of every run, and it
stops itself if left idle for 20 minutes. Qwen3-Omni does not list Tamil among its speech languages, so its
scores are only used relative to the benchmark reel, and only if it ranks a flatter take lower.
