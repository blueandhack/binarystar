---
title: "Local LLM experiments planned for Binary Star"
description: "Explore proposed tests for local coding agents, retrieval over documents, LoRA fine-tuning and redaction. Find links to completed benchmark results."
---

# Experiments

Ideas for future tests. For completed work, see [benchmark results](speed.md) and [design decisions](decisions.md).

- Local redaction for [keepmum](https://keepmum.app): a local LLM or small PII model against Apple Foundation Models for removing secrets from prompts
- [Limbowatch](https://limbo.watch/) triage: a local model reads advisories and changelogs and flags likely security fixes
- Local coding agent: Qwen4 35B through the gateway against cloud models on real tasks
- Fine-tuning: a LoRA on your own data with AMD's LLaMA Factory playbook
- RAG over your own docs and notes, served from pollux with `qwen3-embedding-0.6b`
- Benchmark harness: `bench/` against each new model release
