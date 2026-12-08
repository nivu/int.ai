"""The worker must load every OpenAI resource module before any task thread runs."""

import sys


def test_importing_the_worker_preloads_openai_resources():
    import app.worker  # noqa: F401

    assert "openai.resources.embeddings" in sys.modules
    assert "openai.resources.chat.completions.completions" in sys.modules
