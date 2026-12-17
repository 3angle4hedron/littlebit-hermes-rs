"""The media layer: generators LittleBit can delegate to, and a job store for them.

LittleBit is a text model. Image, speech, music and video generation each need
their own weights and their own stack (diffusers, transformers, faster-whisper),
so nothing here imports a generator: `media/entries.json` is the manifest, every
model runs in the interpreter named by `LITTLEBIT_MEDIA_PYTHON`, and a job is one
JSON file in `media/jobs/` plus one file in `media/outputs/`.

`python3 -m media list | run | jobs | show` is the CLI; the console exposes the
same store at `/api/media/catalog`, `/api/media/generate`, `/api/media/jobs`.
"""
