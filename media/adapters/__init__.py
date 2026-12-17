"""Adapters: one module per generator stack, each exposing `run(job, report)`.

An adapter is imported by `media.runner` inside the interpreter named by
`LITTLEBIT_MEDIA_PYTHON`, so it may import torch / diffusers / transformers at
function level. Nothing in this package is imported by the console.
"""
