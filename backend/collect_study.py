"""Collect local model responses without loading labels or the exchange verifier."""

import argparse
import asyncio
import hashlib
import json
import os
import re
from pathlib import Path
import sys

import httpx

from backend.extractors import Provider, extract, request

MODELS = {"qwen2.5:0.5b": (6, 10), "llama3.2:1b": (7, 10), "gemma2:2b": (8, 10)}
DEADLINE = 60


def unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Duplicate field")
    return obj


def documents(path):
    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if not isinstance(data, dict) or not data:
        raise ValueError("Expected a non-empty document map")
    seen = set()
    for key, row in data.items():
        if (not key.strip() or not isinstance(row, dict) or set(row) != {"layout", "text"}
                or not all(isinstance(v, str) and v.strip() for v in row.values())
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", row["layout"])
                or row["text"].strip() in seen):
            raise ValueError("Use distinct invoices with only text and layout fields")
        seen.add(row["text"].strip())
    return data


def fingerprint(data, model):
    payload = request(Provider("ollama", model, ""), "")[2]
    return hashlib.sha256(json.dumps([data, payload, DEADLINE, MODELS[model]]).encode()).hexdigest()


async def collect(client, data, model, output):
    provider = Provider("ollama", model, "")
    stamp = fingerprint(data, model)
    saved = {}
    if output.exists():
        saved = json.loads(output.read_bytes(), object_pairs_hook=unique)
        if saved["fingerprint"] != stamp:
            raise ValueError("Checkpoint does not match model, configuration or inputs")
        saved = saved["results"]
    if list(saved) != list(data)[:len(saved)]:
        raise ValueError("Invalid checkpoint order")
    if len(saved) == len(data):
        return
    warm = await client.post("http://127.0.0.1:11434/api/generate",
                             json={"model": model, "stream": False}, timeout=120)
    warm.raise_for_status()
    for key, row in data.items():
        if key in saved:
            continue
        result = await extract(client, provider, row["text"], DEADLINE)
        if result.status == "network_error":
            raise RuntimeError("Local model service unavailable. Resume from the same directory.")
        saved[key] = dict(status=result.status, elapsed_ms=result.elapsed_ms,
                          result=result.fields, tokens=result.tokens)
        temp = output.with_suffix(".tmp")
        with temp.open("w") as handle:
            json.dump(dict(fingerprint=stamp, results=saved), handle)
        temp.replace(output)
        if len(saved) % 10 == 0:
            print(model, len(saved), "/", len(data), file=sys.stderr, flush=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("documents", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", choices=MODELS)
    args = parser.parse_args()
    data = documents(args.documents)
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    async with httpx.AsyncClient(trust_env=False) as client:
        for model in MODELS:
            if args.model is None or args.model == model:
                await collect(client, data, model, args.output / (model.split(":")[0] + ".json"))


if __name__ == "__main__":
    os.umask(0o077)
    asyncio.run(main())
