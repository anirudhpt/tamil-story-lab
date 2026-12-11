import os

# Ani saved the key as "Youtube_Key"; the playbook asked for YOUTUBE_API_KEY. Accept either.
_NAMES = ("YOUTUBE_API_KEY", "Youtube_Key", "YOUTUBE_KEY")


def youtube_key():
    for n in _NAMES:
        v = os.environ.get(n)
        if v:
            return v.strip()
    raise SystemExit(
        "No YouTube API key found. Set one of %s in the cloud environment, "
        "then start a new session." % ", ".join(_NAMES)
    )
