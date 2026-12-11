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
