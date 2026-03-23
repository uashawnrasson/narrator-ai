"""Shared test fixtures."""

import os
from pathlib import Path

import pytest


@pytest.fixture
def tmp_config(tmp_path: Path) -> Path:
    """Create a temporary narrator.yaml config file."""
    config_file = tmp_path / "narrator.yaml"
    config_file.write_text("""
input:
  dir: /tmp/test-inbox
  formats: [txt, vtt, json]
  after_processing: keep

output:
  adapter: local
  dir: /tmp/test-output
  filename_format: "{date}-{topic}"
  frontmatter: true

llm:
  provider: openai
  model: gpt-4.1-mini
  api_key: test-key-123
  base_url: null
  passes:
    structure: null
    speaker_id: null
    narrative: null
  reasoning:
    enabled: false
    model: o3-mini
    effort: medium
    passes: [speaker_id]

dashboard:
  port: 8000
  host: 127.0.0.1
""")
    return config_file
