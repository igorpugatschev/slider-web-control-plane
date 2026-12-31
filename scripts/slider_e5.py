"""Изолированное локальное сравнение ранжирования принятой базы Slider AI."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from slider_e5_setup import FILES, MODEL, REVISION, RUNTIME, verify
import slider_rag as rag


LIMIT = 1536 * 1024**2
PROFILE = f"{REVISION}:mean:l2:128:fragments:{rag.SCHEMA}"


def supervise(command, queries, limit=LIMIT):
    """Учитываем весь RSS процесса кодировщика и управляющего процесса."""
    if not RUNTIME.is_dir():
        raise RuntimeError("RUNTIME_MISSING")
    import psutil

    parent = psutil.Process()
    env = dict(os.environ, HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false",
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:
        source.write(json.dumps(queries).encode())
        source.seek(0)
        with subprocess.Popen(command, env=env, stdin=source, stdout=output) as child:
            peak = monitor(child, parent, limit)
        if child.returncode:
            raise RuntimeError(f"ENCODER_FAILED:{child.returncode}")
        output.seek(0)
        return json.load(output), peak


def monitor(child, parent, limit):
    import psutil

    peak = 0
    try:
        process = psutil.Process(child.pid)
        while child.poll() is None:
            peak = max(peak, parent.memory_info().rss + process.memory_info().rss)
            if peak >= limit:
                raise MemoryError(f"RSS_LIMIT: {peak}")
            time.sleep(0.01)
    except psutil.NoSuchProcess:
        child.wait()
    finally:
        if child.poll() is None:
            child.kill()
    return peak


class Encoder:
    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        for filename, spec in FILES.items():
            verify(MODEL / filename, spec)
        self.tokenizer = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=128)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("<pad>"), pad_token="<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        self.session = ort.InferenceSession(str(MODEL / "onnx/model.onnx"), options,
                                            providers=["CPUExecutionProvider"])

    def encode(self, texts):
        import numpy as np

        tokens = self.tokenizer.encode_batch(texts)
        ids = np.asarray([row.ids for row in tokens], dtype=np.int64)
        mask = np.asarray([row.attention_mask for row in tokens], dtype=np.int64)
        inputs = dict(input_ids=ids, attention_mask=mask, token_type_ids=np.zeros_like(ids))
        hidden = self.session.run(None, {x.name: inputs[x.name] for x in self.session.get_inputs()})[0]
        weights = mask[:, :, None].astype(np.float32)
        pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
        vectors = pooled / np.linalg.norm(pooled, axis=1, keepdims=True)
        if not np.isfinite(vectors).all():
            raise ValueError("INVALID_VECTOR")
        return vectors


def documents():
    root = rag.qa.QA_DOCS_PATH
    sha = rag.revision(root)
    index = rag.snapshot(rag.DOCS, root, sha)
    passages = {}
    for (path, blob), rows in index.items():
        if not rows:
            continue
        body = rag.git(root, "cat-file", "blob", blob).decode()
        for offset, (entry, fragment) in enumerate(rag.document_fragments(path, blob, body)):
            passages[(entry.path, offset)] = fragment
    if not passages or rag.revision(root) != sha:
        raise ValueError("SOURCE_CHANGED_OR_EMPTY")
    return sha, index, passages


def build(encoder, passages, previous):
    """Кэш живёт только в памяти, удалённые ключи не переносятся в новый снимок."""
    keys = {path: hashlib.sha256((PROFILE + text).encode()).hexdigest()
            for path, text in passages.items()}
    updated = {key: previous[key] for key in keys.values() if key in previous}
    pending = {keys[path]: text for path, text in passages.items() if keys[path] not in updated}
    names = sorted(pending, key=lambda k: len(pending[k]))
    for offset in range(0, len(names), 4):
        batch = names[offset:offset+4]
        vectors = encoder.encode(["passage: " + pending[key] for key in batch])
        updated.update(zip(batch, vectors, strict=True))
    return keys, updated


def lexical(index, query):
    hits = rag.rank(index, query, "STANDARD")
    hits.sort(key=lambda pair: (-pair[0], pair[1].kind == "reference", pair[1].path,
                                pair[1].start, -pair[1].end))
    return list(dict.fromkeys(row.path for _, row in hits))


def fuse(left, right):
    scores = {}
    for ranking in (left, right):
        for rank, path in enumerate(ranking, 1):
            scores[path] = scores.get(path, 0) + 1 / (60 + rank)
    return sorted(scores, key=lambda path: (-scores[path], path))


def experiment(queries):
    import numpy as np
    started = time.perf_counter()
    encoder = Encoder()
    loaded = time.perf_counter()
    sha, index, passages = documents()
    prepared = time.perf_counter()
    keys, cache = build(encoder, passages, {})
    built = time.perf_counter()
    fragments = list(passages)
    paths = list(dict.fromkeys(path for path, _ in fragments))
    matrix = np.stack([cache[keys[fragment]] for fragment in fragments])
    # Удаление и восстановление одного реального документа без изменения Git.
    removed = paths[0]
    reduced = {k: v for k, v in passages.items() if k[0] != removed}
    _, partial = build(encoder, reduced, cache)
    if set(partial) != {keys[k] for k in reduced}:
        raise ValueError("REMOVAL_FAILED")
    start = time.perf_counter()
    _, restored = build(encoder, passages, partial)
    update = time.perf_counter() - start
    if not all(np.allclose(restored[key], vector, atol=1e-5) for key, vector in cache.items()):
        raise ValueError("REBUILD_MISMATCH")
    rows = []
    for query in queries:
        t0 = time.perf_counter()
        base = lexical(index, query)
        t1 = time.perf_counter()
        vector = encoder.encode(["query: " + query])[0]
        scores = matrix @ vector
        semantic = list(dict.fromkeys(fragments[i][0] for i in np.argsort(-scores, kind="stable")))
        t2 = time.perf_counter()
        exact = bool(rag.IDENT.search(query) or query.isdigit() or query.startswith(("docs/", "tests/", "test_")))
        hybrid = base if exact else fuse(base, semantic)
        reranked = base if exact else sorted(base[:10], key=semantic.index)
        rows.append(dict(base=base[:10], semantic=semantic[:10], hybrid=hybrid[:10],
                         reranked=reranked[:10], exact=exact, lexical_ms=(t1-t0)*1000,
                         semantic_ms=(t2-t1)*1000, total_ms=(time.perf_counter()-t0)*1000))
    if rag.revision(rag.qa.QA_DOCS_PATH) != sha:
        raise ValueError("SOURCE_CHANGED")
    return dict(mode="EXPERIMENT", profile=PROFILE, sha=sha, documents=len(paths), fragments=len(fragments),
                unique_vectors=len(cache), restored_document=removed,
                dimensions=matrix.shape[1], vector_bytes=matrix.nbytes, load_s=loaded-started,
                parse_s=prepared-loaded, build_s=built-prepared, restore_s=update, rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("queries", type=Path)
    args = parser.parse_args()
    queries = json.loads(args.queries.read_text(encoding="utf-8"))
    if not isinstance(queries, list) or not 1 <= len(queries) <= 100 or not all(
            isinstance(q, str) and 0 < len(q.strip()) <= 500 for q in queries):
        parser.error("Ожидается JSON-массив из 1–100 непустых вопросов до 500 знаков")
    try:
        worker = ("import sys,json;sys.path.insert(0,sys.argv[1]);from slider_e5 import experiment;"
                  "print(json.dumps(experiment(json.load(sys.stdin))))")
        result, peak = supervise([sys.executable, "-c", worker, str(Path(__file__).resolve().parent)], queries)
        result["peak_rss_bytes"] = peak
    except (MemoryError, RuntimeError, ImportError, OSError, json.JSONDecodeError) as error:
        sha, index, _ = documents()
        result = dict(mode="LEXICAL_FALLBACK", gap=str(error), sha=sha,
                      rows=[{"base": lexical(index, q)[:10]} for q in queries])
    print(json.dumps(result))


if __name__ == "__main__":
    main()
