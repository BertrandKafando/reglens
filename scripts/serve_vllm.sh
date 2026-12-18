#!/usr/bin/env bash
# Serve the open model with vLLM (OpenAI-compatible API on :8000). Runs on the GPU host:
# Linux or WSL2 with an NVIDIA GPU (e.g. a laptop RTX 4060, 8 GB), not on Windows itself.
#
#   sudo apt-get install -y python3.12-dev   # Python.h: Triton compiles a small C module at startup
#   uv venv ~/reglens-vllm && VIRTUAL_ENV=~/reglens-vllm uv pip install vllm
#   VLLM_ENV=~/reglens-vllm scripts/serve_vllm.sh
#
# Then in .env: GENERATOR=vllm, VLLM_MODEL=$MODEL, VLLM_BASE_URL=http://localhost:8000/v1
# 8 GB of VRAM: a 7B model quantized to 4 bits (AWQ, ~5.5 GB) with an 8k-token context
# (RegLens prompts: 5 chunks + question, well under that). Raise both on a bigger GPU.
# --generation-config vllm: ignore the sampling defaults shipped with the model
# (top_p, repetition_penalty), so temperature 0 from RegLens means plain greedy decoding.
# --max-num-seqs: concurrent requests (vLLM default 256). On 8 GB the activations and CUDA
# graphs for 256 sequences leave no room for the KV cache; a demo needs a few.
# --max-num-batched-tokens: tokens processed per step; long prompts are split into chunks
# (chunked prefill). Smaller steps = smaller activations = room for the KV cache on 8 GB.
# --disable-extensible-kv-cache: vLLM 0.35 reserves the KV cache in virtual device memory by
# default; under WSL2 its estimate leaves 0 blocks on 8 GB. The classic sizing works.
set -euo pipefail

VLLM_ENV="${VLLM_ENV:-$HOME/reglens-vllm}"
MODEL="${MODEL:-Qwen/Qwen2.5-7B-Instruct-AWQ}"
MAX_MODEL_LEN="${MAX_MODEL_LEN:-8192}"
GPU_MEMORY_UTILIZATION="${GPU_MEMORY_UTILIZATION:-0.85}"  # Windows keeps ~1.1 GB of VRAM (display)
MAX_NUM_SEQS="${MAX_NUM_SEQS:-8}"
MAX_NUM_BATCHED_TOKENS="${MAX_NUM_BATCHED_TOKENS:-2048}"
PORT="${PORT:-8000}"

exec "$VLLM_ENV/bin/vllm" serve "$MODEL" \
  --host 0.0.0.0 --port "$PORT" \
  --max-model-len "$MAX_MODEL_LEN" \
  --gpu-memory-utilization "$GPU_MEMORY_UTILIZATION" \
  --max-num-seqs "$MAX_NUM_SEQS" \
  --max-num-batched-tokens "$MAX_NUM_BATCHED_TOKENS" \
  --disable-extensible-kv-cache \
  --generation-config vllm \
  ${VLLM_API_KEY:+--api-key "$VLLM_API_KEY"}
