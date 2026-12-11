"""Machine listening for the audio rubric.

pron.py        compare a Tamil ASR transcript with the script, flag likely mispronunciations
script_text.py pull the spoken lines (and their emotion marks) out of a series script .md
pod_server.py  runs ON a RunPod GPU pod: IndicConformer ASR + Qwen3-Omni judge behind a small HTTP API
runpod_job.py  runs on the laptop: starts a pod, sends the audio, saves results, always deletes the pod
score.py       turns the machine results into AUDIO_V1 criterion scores, calibrated to the benchmark reel
"""
