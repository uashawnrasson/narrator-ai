# Narrator - Claude Code Guide

This file helps Claude Code assist users with setting up and using Narrator.

## What is Narrator?

Narrator transforms meeting transcripts into flowing narrative prose documents. It reads transcript files (Read.ai JSON, VTT, or plain text) from a configurable input directory, processes them through a three-pass AI pipeline, and writes polished markdown documents to an output directory.

## Setup

Run `narrator init` to create the configuration file. It will ask for:

1. **Input directory** - where transcript files land (e.g., ~/meetings/inbox)
2. **Output directory** - where finished documents go (e.g., ~/meetings/narratives)
3. **LLM provider** - "openai" or "ollama"
4. **API key** - OpenAI API key (if using OpenAI)

This creates `narrator.yaml` in the current directory.

## Configuration Reference

The config file is `narrator.yaml`. All settings:

```yaml
input:
  dir: ~/meetings/inbox           # Where transcript files land
  formats: [txt, vtt, json]       # File types to process
  after_processing: move           # What to do after: move, delete, or keep
  processed_dir: ~/meetings/done   # Where to move processed files

output:
  adapter: local                   # Output adapter (local or custom)
  dir: ~/meetings/narratives       # Where documents go
  filename_format: "{date}-{topic}" # Filename template
  frontmatter: true                # Include YAML frontmatter

llm:
  provider: openai                 # openai or ollama
  model: gpt-4.1-mini             # Default model
  api_key: ${OPENAI_API_KEY}       # Env var reference for secrets
  base_url: null                   # Set for Ollama: http://localhost:11434/v1
  passes:                          # Per-pass model overrides
    structure: null
    speaker_id: null
    narrative: null
  reasoning:                       # Reasoning model support
    enabled: false
    model: o3-mini
    effort: medium                 # low, medium, high
    passes: [speaker_id]

dashboard:
  port: 8000
  host: 127.0.0.1
```

## Common Tasks

### Switch to Ollama
Edit narrator.yaml:
```yaml
llm:
  provider: ollama
  model: llama3
  base_url: http://localhost:11434/v1
```

### Change output directory
Edit narrator.yaml: `output.dir: /new/path`

### Force reprocess
`narrator run --force`

### Process a single file
`narrator run --file /path/to/transcript.json`

## Troubleshooting

### "Config not found"
Run `narrator init` first, or pass `--dir /path/to/dir` pointing to where narrator.yaml lives.

### "API key not set"
Set the OPENAI_API_KEY environment variable, or put the key directly in narrator.yaml under `llm.api_key`.

### "No files to process"
Check that your input directory contains files with supported extensions (.txt, .vtt, .json).

### Ollama connection refused
Make sure Ollama is running: `ollama serve`

## Architecture

```
Input Dir -> LocalInput -> Pipeline (3-pass) -> DocumentBuilder -> LocalOutput -> Output Dir
                               |
                          NarratorLLM (OpenAI/Ollama)
```

Key modules:
- `narrator/config.py` - Configuration loading
- `narrator/processor.py` - Top-level orchestrator
- `narrator/core/pipeline/` - Three-pass transformation
- `narrator/core/llm/` - LLM client
- `narrator/input/` - Input adapters
- `narrator/output/` - Output adapters
- `narrator/dashboard/` - Web UI
- `narrator/cli.py` - CLI commands
- `narrator/state.py` - Duplicate detection

## Testing

```bash
pytest              # Run all tests
pytest -v           # Verbose output
pytest tests/test_config.py  # Run specific test file
```
