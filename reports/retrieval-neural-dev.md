# Policy retrieval evaluation · dev

Dataset policy-retrieval-v2 · 2026-12-08T02:41:51+00:00 · 24 cases (21 answerable, 3 irrelevant).

Cutoff 5. See the JSON report for the full run manifest and per-case observations.

| Model | Chunking | Characters | Ranking | Recall | Precision | MRR | Hit rate | nDCG | Citation correctness | No-answer accuracy | Median ms | P95 ms | Index ms | Chunks |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| word-tfidf-v1 | fixed | 256 | similarity | 0.9286 | 0.2095 | 0.8071 | 0.9524 | 0.8178 | 1.0 | 0 | 10.686 | 12.001 | 1272.985 | 33 |
| word-tfidf-v1 | fixed | 256 | mmr | 0.9286 | 0.2095 | 0.8135 | 0.9524 | 0.8265 | 1.0 | 0 | 11.965 | 13.652 | 1272.985 | 33 |
| char-trigram-tfidf-v1 | fixed | 256 | similarity | 0.9524 | 0.219 | 0.9048 | 0.9524 | 0.9101 | 1.0 | 0 | 14.724 | 15.798 | 332.904 | 33 |
| char-trigram-tfidf-v1 | fixed | 256 | mmr | 0.9762 | 0.219 | 0.9087 | 1 | 0.906 | 1.0 | 0 | 15.242 | 16.255 | 332.904 | 33 |
| all-MiniLM-L6-v2 | fixed | 256 | similarity | 0.9048 | 0.2095 | 0.8095 | 0.9048 | 0.8345 | 1.0 | 0 | 52.921 | 63.534 | 63037.126 | 33 |
| all-MiniLM-L6-v2 | fixed | 256 | mmr | 0.9048 | 0.2095 | 0.8016 | 0.9048 | 0.8244 | 1.0 | 0 | 46.664 | 58.097 | 63037.126 | 33 |
| bge-small-en-v1.5 | fixed | 256 | similarity | 1.0 | 0.2286 | 0.869 | 1 | 0.8988 | 1.0 | 0 | 99.677 | 133.068 | 7057.16 | 33 |
| bge-small-en-v1.5 | fixed | 256 | mmr | 1.0 | 0.2286 | 0.8508 | 1 | 0.8842 | 1.0 | 0 | 122.835 | 195.509 | 7057.16 | 33 |
| word-tfidf-v1 | fixed | 512 | similarity | 0.9286 | 0.2095 | 0.9048 | 0.9524 | 0.8917 | 1.0 | 0 | 8.619 | 9.293 | 269.138 | 22 |
| word-tfidf-v1 | fixed | 512 | mmr | 0.9286 | 0.2095 | 0.8968 | 0.9524 | 0.8849 | 1.0 | 0 | 9.597 | 13.063 | 269.138 | 22 |
| char-trigram-tfidf-v1 | fixed | 512 | similarity | 1.0 | 0.2286 | 0.9302 | 1 | 0.9411 | 1.0 | 0 | 10.402 | 16.145 | 331.598 | 22 |
| char-trigram-tfidf-v1 | fixed | 512 | mmr | 1.0 | 0.2286 | 0.9381 | 1 | 0.9436 | 1.0 | 0 | 12.381 | 17.973 | 331.598 | 22 |
| all-MiniLM-L6-v2 | fixed | 512 | similarity | 0.9524 | 0.219 | 0.8452 | 0.9524 | 0.8667 | 1.0 | 0 | 48.681 | 66.076 | 1636.583 | 22 |
| all-MiniLM-L6-v2 | fixed | 512 | mmr | 0.9524 | 0.219 | 0.8373 | 0.9524 | 0.8663 | 1.0 | 0 | 54.064 | 72.563 | 1636.583 | 22 |
| bge-small-en-v1.5 | fixed | 512 | similarity | 1.0 | 0.2286 | 0.9286 | 1 | 0.9435 | 1.0 | 0 | 98.719 | 119.653 | 2529.196 | 22 |
| bge-small-en-v1.5 | fixed | 512 | mmr | 0.9762 | 0.219 | 0.9087 | 1 | 0.9131 | 1.0 | 0 | 93.631 | 123.324 | 2529.196 | 22 |
| word-tfidf-v1 | recursive | 256 | similarity | 0.9286 | 0.2095 | 0.7833 | 0.9524 | 0.8002 | 1.0 | 0 | 10.668 | 12.036 | 306.66 | 34 |
| word-tfidf-v1 | recursive | 256 | mmr | 0.9286 | 0.2095 | 0.7976 | 0.9524 | 0.8152 | 1.0 | 0 | 12.035 | 14.144 | 306.66 | 34 |
| char-trigram-tfidf-v1 | recursive | 256 | similarity | 0.9286 | 0.2095 | 0.8968 | 0.9524 | 0.8926 | 1.0 | 0 | 14.874 | 16.062 | 374.56 | 34 |
| char-trigram-tfidf-v1 | recursive | 256 | mmr | 1.0 | 0.2286 | 0.8984 | 1 | 0.9122 | 1.0 | 0 | 16.548 | 18.763 | 374.56 | 34 |
| all-MiniLM-L6-v2 | recursive | 256 | similarity | 0.9524 | 0.219 | 0.8929 | 0.9524 | 0.9039 | 1.0 | 0 | 50.948 | 62.764 | 1344.464 | 34 |
| all-MiniLM-L6-v2 | recursive | 256 | mmr | 0.9524 | 0.219 | 0.8905 | 0.9524 | 0.898 | 1.0 | 0 | 50.706 | 64.113 | 1344.464 | 34 |
| bge-small-en-v1.5 | recursive | 256 | similarity | 1.0 | 0.2286 | 0.8984 | 1 | 0.9194 | 1.0 | 0 | 100.939 | 120.355 | 2449.486 | 34 |
| bge-small-en-v1.5 | recursive | 256 | mmr | 1.0 | 0.2286 | 0.9087 | 1 | 0.9239 | 1.0 | 0 | 102.676 | 133.826 | 2449.486 | 34 |
| word-tfidf-v1 | recursive | 512 | similarity | 0.9048 | 0.2 | 0.8373 | 0.9524 | 0.8295 | 1.0 | 0 | 9.417 | 11.056 | 326.377 | 22 |
| word-tfidf-v1 | recursive | 512 | mmr | 0.9048 | 0.2 | 0.8373 | 0.9524 | 0.8256 | 1.0 | 0 | 9.62 | 13.323 | 326.377 | 22 |
| char-trigram-tfidf-v1 | recursive | 512 | similarity | 0.9524 | 0.219 | 0.881 | 0.9524 | 0.8923 | 1.0 | 0 | 10.627 | 16.197 | 325.511 | 22 |
| char-trigram-tfidf-v1 | recursive | 512 | mmr | 0.9762 | 0.219 | 0.9063 | 1 | 0.9051 | 1.0 | 0 | 12.381 | 16.371 | 325.511 | 22 |
| all-MiniLM-L6-v2 | recursive | 512 | similarity | 0.9524 | 0.219 | 0.869 | 0.9524 | 0.8931 | 1.0 | 0 | 49.431 | 54.07 | 1509.603 | 22 |
| all-MiniLM-L6-v2 | recursive | 512 | mmr | 0.9286 | 0.2095 | 0.8611 | 0.9524 | 0.8709 | 1.0 | 0 | 53.846 | 73.031 | 1509.603 | 22 |
| bge-small-en-v1.5 | recursive | 512 | similarity | 0.9524 | 0.219 | 0.8333 | 0.9524 | 0.8616 | 1.0 | 0 | 80.053 | 102.942 | 2153.927 | 22 |
| bge-small-en-v1.5 | recursive | 512 | mmr | 0.9286 | 0.2095 | 0.8095 | 0.9524 | 0.8366 | 1.0 | 0 | 86.25 | 114.454 | 2153.927 | 22 |

Configuration selected on development data

```json
{
  "chunking": "fixed",
  "chunk_size": 512,
  "embedding_model": "char-trigram-tfidf-v1",
  "retrieval": "mmr"
}
```
