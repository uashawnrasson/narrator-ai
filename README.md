# Narrator

Transform meeting transcripts into flowing narrative prose.

Narrator takes raw meeting transcripts (from Read.ai webhooks, local files, or any source) and transforms them into polished, readable narrative documents using AI.

## Quick Start

```bash
pip install narrator-ai
narrator init
narrator run
```

## Features

- **Multiple input formats** - Read.ai JSON, VTT subtitles, plain text transcripts
- **Smart processing** - Three-pass pipeline: structure identification, speaker mapping, narrative generation
- **Flexible output** - Configurable output directory with YAML frontmatter
- **Model flexibility** - OpenAI and Ollama (local models) via single config
- **Web dashboard** - Three-tab UI with real-time processing progress
- **Duplicate detection** - SQLite-backed state tracking
- **Resilient processing** - Per-chunk retry with partial failure tolerance

## Setup

### Install

```bash
pip install narrator-ai
# or
uv pip install narrator-ai
```

### Configure

```bash
narrator init
```

This creates `narrator.yaml` with your settings:
- Where transcript files land (input directory)
- Where finished documents go (output directory)
- Which LLM to use (OpenAI or Ollama)

See [narrator.yaml.example](narrator.yaml.example) for all options.

### Using with Claude Code

Narrator includes a `CLAUDE.md` file that helps Claude Code assist with setup and configuration. Just open the project directory and ask Claude Code to help you get started.

## Usage

### CLI

```bash
narrator run                    # Process all pending files
narrator run --file meeting.json  # Process a specific file
narrator run --force            # Reprocess already-processed files
narrator dashboard              # Start the web dashboard
narrator status                 # Show config summary
```

### Dashboard

```bash
narrator dashboard
```

Opens a web UI at http://127.0.0.1:8000 with:
- **Process tab** - Select files, choose model, process with live progress
- **History tab** - View past processing runs
- **Settings tab** - Edit configuration

### Input Formats

**Read.ai JSON** (primary) - Structured meeting data from Read.ai webhooks:
```json
{
  "session_id": "...",
  "title": "Weekly Standup",
  "participants": [{"name": "Alice"}, {"name": "Bob"}],
  "transcript": {"speaker_blocks": [...]},
  "summary": "..."
}
```

**VTT** - WebVTT subtitle files with timestamps and speaker labels.

**Plain text** - Raw transcript text with speaker labels.

### Output Format

Markdown with YAML frontmatter:

```markdown
---
date: 2026-03-22
title: "Weekly Standup"
participants: [Alice, Bob]
source_file: standup.json
model: gpt-4.1-mini
---

# Weekly Standup

[Flowing narrative prose...]
```

## Configuration

All settings in `narrator.yaml`:

```yaml
input:
  dir: ~/meetings/inbox
  formats: [txt, vtt, json]
  after_processing: move
  processed_dir: ~/meetings/done

output:
  dir: ~/meetings/narratives
  frontmatter: true

llm:
  provider: openai          # or "ollama"
  model: gpt-4.1-mini
  api_key: ${OPENAI_API_KEY}
  # base_url: http://localhost:11434/v1  # for Ollama
```

### Using with Ollama

```yaml
llm:
  provider: ollama
  model: llama3
  base_url: http://localhost:11434/v1
```

### Reasoning Models

```yaml
llm:
  provider: openai
  model: gpt-4.1-mini
  reasoning:
    enabled: true
    model: o3-mini
    effort: medium
    passes: [speaker_id]
```

### Custom Output Adapters

Implement the `OutputAdapter` protocol:

```python
from narrator.output.base import OutputAdapter
from narrator.core.document.models import MeetingDocument

class MyAdapter:
    async def save(self, document: MeetingDocument) -> str: ...
    async def exists(self, filename: str) -> bool: ...
```

## Development

```bash
git clone https://github.com/shawnrasson/narrator-ai.git
cd narrator-ai
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest
```

## License

MIT
