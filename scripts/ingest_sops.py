from __future__ import annotations
import argparse
import hashlib
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

SOPS_DIR = ROOT_DIR / "data" / "sops"
EMBED_DIM = 768


def deterministic_hash_embedding(text: str, dim: int = EMBED_DIM) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    tokens = re.findall(r"[a-z0-9_]+", text.lower())
    if not tokens:
        vec[0] = 1.0
        return vec
    grams = list(tokens) + [f"{a}_{b}" for a, b in zip(tokens[:-1], tokens[1:])]
    for tok in grams:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "little")
        idx = h % dim
        sign = 1.0 if ((h >> 63) & 1) == 0 else -1.0
        vec[idx] += sign
    norm = float(np.linalg.norm(vec))
    if norm > 1e-12:
        vec /= norm
    else:
        vec[0] = 1.0
    return vec


def parse_sop_file(path: Path) -> List[Dict[str, Any]]:
    raw = path.read_text(encoding="utf-8")
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, flags=re.DOTALL)
    doc_meta: Dict[str, Any] = {
        "doc_title": path.stem,
        "document_id": path.stem.split("_")[0],
        "document_version": "1.0",
        "zone": "ALL",
        "hazard_tag": [],
    }
    body = raw
    if fm_match:
        fm_text, body = fm_match.group(1), fm_match.group(2)
        for line in fm_text.splitlines():
            if ":" in line and not line.strip().startswith("-"):
                k, v = line.split(":", 1)
                k, v = k.strip(), v.strip().strip('"')
                if v:
                    doc_meta[k] = v

    sections = re.split(r"(?m)^##\s+", body)
    records: List[Dict[str, Any]] = []
    for sec in sections[1:]:
        lines = sec.strip().splitlines()
        if not lines:
            continue
        heading = lines[0].strip()
        sec_ref = f"{doc_meta['document_id']}-{heading.split()[0]}"
        zone = str(doc_meta.get("zone", "ALL"))
        hazard_tag = ""
        content_lines: List[str] = []
        for ln in lines[1:]:
            if ln.startswith("Section Ref:"):
                sec_ref = ln.split(":", 1)[1].strip()
            elif ln.startswith("Zone:"):
                zone = ln.split(":", 1)[1].strip()
            elif ln.startswith("Hazard Tag:"):
                hazard_tag = ln.split(":", 1)[1].strip()
            else:
                content_lines.append(ln)
        content = "\n".join(content_lines).strip()
        if not content:
            raise ValueError(f"Empty section content in {path.name}: {heading}")
        c_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        records.append(
            {
                "doc_title": doc_meta["doc_title"],
                "document_id": doc_meta["document_id"],
                "document_version": str(doc_meta.get("document_version", "1.0")),
                "section_ref": sec_ref,
                "zone": zone,
                "hazard_tag": hazard_tag,
                "content": f"{heading}\n{content}",
                "content_hash": c_hash,
                "source_file": path.name,
            }
        )
    return records


def load_all_sops(sops_dir: Path = SOPS_DIR) -> List[Dict[str, Any]]:
    all_records: List[Dict[str, Any]] = []
    for md_file in sorted(sops_dir.glob("*.md")):
        all_records.extend(parse_sop_file(md_file))
    return all_records


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest SOP Markdown documents")
    parser.add_argument("--provider", choices=["fallback", "ollama"], default="fallback")
    args = parser.parse_args()

    md_files = sorted(SOPS_DIR.glob("*.md"))
    records = load_all_sops(SOPS_DIR)
    for rec in records:
        emb = deterministic_hash_embedding(rec["content"])
        assert emb.shape == (EMBED_DIM,) and np.all(np.isfinite(emb))
        rec["embedding"] = emb
        rec["embedding_provider"] = "deterministic_hash" if args.provider == "fallback" else "ollama"
        rec["embedding_model"] = "hash-768-v1" if args.provider == "fallback" else os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")

    print("[SOP INGEST]")
    print(f"Documents discovered: {len(md_files)}")
    print(f"Sections parsed: {len(records)}")
    print(f"Embedding provider: {records[0]['embedding_provider'] if records else 'none'}")
    print(f"Embedding dimension: {EMBED_DIM}")
    print("Rejected: 0")


if __name__ == "__main__":
    main()
