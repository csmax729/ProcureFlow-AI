# Policy retrieval evaluation

ProcureFlow indexes synthetic procurement policies and returns verbatim source excerpts. The default embedding provider is word TF-IDF. The optional `semantic` extra adds two CPU Sentence Transformers encoders. The neural models encode passages in batches of 16 and normalize their vectors. BGE applies its retrieval instruction to queries. [Sentence Transformers API](https://www.sbert.net/docs/package_reference/sentence_transformer/model.html) · [BGE retrieval guidance](https://huggingface.co/BAAI/bge-small-en-v1.5#using-sentence-transformers)

| Provider | Model revision |
| --- | --- |
| Word TF-IDF | `word-tfidf-v1` |
| Character-trigram TF-IDF | `char-trigram-tfidf-v1` |
| MiniLM | [sentence-transformers/all-MiniLM-L6-v2 at `1110a243`](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41) |
| BGE-small | [BAAI/bge-small-en-v1.5 at `5c38ec7c`](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a) |

## Run the CPU comparison

Use Python 3.11 or 3.12. The first run needs access to the public model registry and downloads the pinned weights. The lock uses the CPU PyTorch package index on Windows and Linux. Subsequent runs can use `--offline-models` to load only cached files. [uv CPU PyTorch configuration](https://docs.astral.sh/uv/guides/integration/pytorch/)

```powershell
uv sync --locked --extra semantic
$env:OMP_NUM_THREADS = '2'
$env:OPENBLAS_NUM_THREADS = '2'
uv run --locked --extra semantic python -m procureflow.evidence compare --split dev --models all --output reports/retrieval-neural-dev.json --markdown reports/retrieval-neural-dev.md
uv run --locked --extra semantic python -m procureflow.evidence compare --split held-out --models all --offline-models --select-from reports/retrieval-neural-dev.json --output reports/retrieval-neural-held-out.json --markdown reports/retrieval-neural-held-out.md
```

Both splits score two chunk strategies, two maximum sizes (256 and 512 characters), four embedding models, and two ranking modes, for 32 configurations. The first command selects a setting by development nDCG, then MRR and Recall@K, with exact ties resolved by grid order. The second command carries that setting into held-out evaluation and checks its dataset, cutoff, and index fingerprints. Use `compare` without `--models all` for the 16-setting lexical grid in a standard install. [Labeled queries](../data/policies/retrieval-cases.json)

The deterministic gate checks the 16 lexical settings against matching rows in the saved development run. It checks dataset, corpus, model, and configuration identity, then compares aggregate metrics and per-case ranking without using latency.

```powershell
uv run --locked python -m procureflow.evidence compare --split dev --baseline reports/retrieval-neural-dev.json --fail-on-regression
```

### Build and query a persistent index

```powershell
$index = Join-Path $env:TEMP 'procureflow-policy-index'
uv run --locked --extra semantic python -m procureflow.evidence build --embedding-model all-MiniLM-L6-v2 --persist-dir $index
uv run --locked --extra semantic python -m procureflow.evidence search 'The last shipment arrived with missing items.' --embedding-model all-MiniLM-L6-v2 --persist-dir $index --offline-models
```

The Chroma collection identity hashes the model revision and query setup, chunk strategy and size, index format, and source contents. Reranking can reuse the same vectors. Changing any indexed input creates a new collection in the same directory. Cached model weights and an in-process model cache reduce repeated model loading. Search ranks the stored vectors by exact cosine or applies maximum marginal relevance to the highest-similarity candidates. Exact scoring keeps this small experiment inspectable and reads more vectors as the collection grows.

For a native MCP service using the semantic extra, set `PROCUREFLOW_POLICY_EMBEDDING_MODEL` to a supported model, set `PROCUREFLOW_POLICY_INDEX_DIR` to a writable index directory, and optionally set `PROCUREFLOW_POLICY_LOCAL_FILES_ONLY=true` after warming the weight cache. Install the semantic extra and make its weights available in the same runtime that serves MCP. The standard Compose image uses its lightweight lexical setup. [MCP service factory](../procureflow/service.py)

## Metric definitions

Version 2 has 24 development and 24 held-out queries. Each split contains 21 answerable questions and 3 irrelevant questions. The source IDs are human-authored binary relevance labels for the synthetic corpus and include direct, paraphrased, ambiguous, difficult semantic, and multi-document cases.

| Metric | Calculation |
| --- | --- |
| Recall@K | Unique labeled sources in the first K chunks divided by all labeled sources for the question |
| Precision@K | Unique labeled sources in the first K chunks divided by K. Duplicate chunks consume a slot |
| MRR@K | Inverse rank of the first labeled source in the first K chunks, or zero for a miss |
| Hit rate@K | Share of answerable queries with at least one labeled source in the first K chunks |
| nDCG@K | Discount binary relevance of each source's first occurrence by `1 / log2(rank + 1)` and divide by the ideal ranking score |
| No-answer accuracy | Share of irrelevant queries for which the retriever returned no chunks. Irrelevant queries are excluded from the five ranking metrics above |
| Citation correctness | Micro-average over returned chunks. A citation needs a known source, matching chunk identifier and source revision, and the exact expected chunk text |
| Search latency | Median and p95 wall time across measured queries, after a warm-up query. Includes query encoding, reading the Chroma vectors, and ranking |
| Indexing time | Wall time to set up a fresh collection, prepare the encoder, and store its vectors. Both ranking settings share the same index-time observation |

Ranking scores use equal weight per answerable question. Citation correctness checks provenance even if the excerpt is unrelated to the question. The evaluation uses source-level labels and does not grade whether a specific excerpt contains every fact needed to answer the query. The query set is English and small. CPU timing depends on the host, model cache state, and thread settings. Similarity and MMR use the same minimum positive cosine cutoff. Irrelevant-query results expose the limitations of that cutoff without tuning against held-out cases.

## Measured results

The two reports contain 32 configurations each, run with Windows AMD64, Python 3.11.7, Sentence Transformers 5.7.0, and PyTorch 2.15.0+cpu. All returned citations matched their indexed source, revision, and chunk text. Every held-out configuration returned an excerpt for each of the three irrelevant queries, giving 0% no-answer accuracy on that subset. [Development JSON](../reports/retrieval-neural-dev.json) · [Development table](../reports/retrieval-neural-dev.md) · [Held-out JSON](../reports/retrieval-neural-held-out.json) · [Held-out table](../reports/retrieval-neural-held-out.md)

Each row uses that model's highest-ranked development setting and reports the held-out results for the same setting.

| Embedding | Selected settings | Development nDCG@5 | Held-out Recall@5 | Held-out MRR@5 | Held-out nDCG@5 | Held-out median search |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Word TF-IDF | Fixed 512, cosine | 0.8917 | 90.48% | 0.8492 | 0.8420 | 8.7 ms |
| Character-trigram TF-IDF | Fixed 512, MMR | 0.9436 | 80.95% | 0.8571 | 0.8203 | 13.1 ms |
| MiniLM | Recursive 256, cosine | 0.9039 | 97.62% | 0.8825 | 0.8944 | 106.0 ms |
| BGE-small | Fixed 512, cosine | 0.9435 | 92.86% | 0.8810 | 0.8754 | 121.7 ms |

Character-trigram TF-IDF with fixed 512-character chunks and MMR was the global development selection. The highest observed held-out nDCG was 0.8985 for MiniLM with recursive 256-character chunks and MMR. That held-out observation is exploratory. This dataset shows stronger held-out ranking for the neural settings in the table and lower measured search latency for the lexical settings.

The original reports came from the smaller version 1 dataset and a different policy corpus. Compare settings within a single dataset version. [Version 1 development](../reports/retrieval-dev.json) · [Version 1 held-out](../reports/retrieval-held-out.json)
