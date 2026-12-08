# Policy retrieval evaluation · held-out

Dataset policy-retrieval-v2 · 2026-12-08T02:44:14+00:00 · 24 cases (21 answerable, 3 irrelevant).

Cutoff 5. See the JSON report for the full run manifest and per-case observations.

| Model | Chunking | Characters | Ranking | Recall | Precision | MRR | Hit rate | nDCG | Citation correctness | No-answer accuracy | Median ms | P95 ms | Index ms | Chunks |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| word-tfidf-v1 | fixed | 256 | similarity | 0.9048 | 0.2095 | 0.8548 | 0.9524 | 0.8471 | 1.0 | 0 | 10.032 | 11.171 | 656.757 | 33 |
| word-tfidf-v1 | fixed | 256 | mmr | 0.9048 | 0.2095 | 0.8571 | 0.9524 | 0.8475 | 1.0 | 0 | 11.598 | 12.781 | 656.757 | 33 |
| char-trigram-tfidf-v1 | fixed | 256 | similarity | 0.8571 | 0.2 | 0.8452 | 0.9048 | 0.8204 | 1.0 | 0 | 18.434 | 26.37 | 448.101 | 33 |
| char-trigram-tfidf-v1 | fixed | 256 | mmr | 0.881 | 0.2095 | 0.8548 | 0.9524 | 0.8375 | 1.0 | 0 | 14.476 | 16.251 | 448.101 | 33 |
| all-MiniLM-L6-v2 | fixed | 256 | similarity | 0.9762 | 0.2381 | 0.8929 | 1 | 0.8941 | 1.0 | 0 | 58.083 | 89.843 | 60492.198 | 33 |
| all-MiniLM-L6-v2 | fixed | 256 | mmr | 0.9762 | 0.2381 | 0.869 | 1 | 0.8827 | 1.0 | 0 | 62.365 | 80.503 | 60492.198 | 33 |
| bge-small-en-v1.5 | fixed | 256 | similarity | 0.9048 | 0.219 | 0.8667 | 0.9524 | 0.8512 | 1.0 | 0 | 137.02 | 220.157 | 4927.767 | 33 |
| bge-small-en-v1.5 | fixed | 256 | mmr | 0.9524 | 0.2286 | 0.8889 | 1 | 0.8804 | 1.0 | 0 | 113.997 | 142.249 | 4927.767 | 33 |
| word-tfidf-v1 | fixed | 512 | similarity | 0.9048 | 0.2095 | 0.8492 | 0.9524 | 0.842 | 1.0 | 0 | 8.671 | 10.043 | 254.367 | 22 |
| word-tfidf-v1 | fixed | 512 | mmr | 0.9048 | 0.2095 | 0.8571 | 0.9524 | 0.8482 | 1.0 | 0 | 10.706 | 15.485 | 254.367 | 22 |
| char-trigram-tfidf-v1 | fixed | 512 | similarity | 0.881 | 0.2095 | 0.8762 | 0.9524 | 0.8462 | 1.0 | 0 | 11.351 | 12.646 | 287.567 | 22 |
| char-trigram-tfidf-v1 | fixed | 512 | mmr | 0.8095 | 0.1905 | 0.8571 | 0.8571 | 0.8203 | 1.0 | 0 | 13.072 | 17.434 | 287.567 | 22 |
| all-MiniLM-L6-v2 | fixed | 512 | similarity | 0.9762 | 0.2381 | 0.8413 | 1 | 0.8512 | 1.0 | 0 | 73.572 | 125.767 | 1862.922 | 22 |
| all-MiniLM-L6-v2 | fixed | 512 | mmr | 0.9762 | 0.2381 | 0.8492 | 1 | 0.8626 | 1.0 | 0 | 57.622 | 77.592 | 1862.922 | 22 |
| bge-small-en-v1.5 | fixed | 512 | similarity | 0.9286 | 0.2286 | 0.881 | 0.9524 | 0.8754 | 1.0 | 0 | 121.718 | 143.682 | 3088.215 | 22 |
| bge-small-en-v1.5 | fixed | 512 | mmr | 0.9286 | 0.2286 | 0.8651 | 0.9524 | 0.8616 | 1.0 | 0 | 114.424 | 146.351 | 3088.215 | 22 |
| word-tfidf-v1 | recursive | 256 | similarity | 0.9048 | 0.2095 | 0.8548 | 0.9524 | 0.8433 | 1.0 | 0 | 9.335 | 14.938 | 303.603 | 34 |
| word-tfidf-v1 | recursive | 256 | mmr | 0.8571 | 0.2 | 0.8492 | 0.9048 | 0.8319 | 1.0 | 0 | 10.894 | 13.309 | 303.603 | 34 |
| char-trigram-tfidf-v1 | recursive | 256 | similarity | 0.9048 | 0.2095 | 0.8508 | 0.9524 | 0.8383 | 1.0 | 0 | 12.969 | 15.49 | 328.926 | 34 |
| char-trigram-tfidf-v1 | recursive | 256 | mmr | 0.8571 | 0.2 | 0.8492 | 0.9048 | 0.8281 | 1.0 | 0 | 15.39 | 23.651 | 328.926 | 34 |
| all-MiniLM-L6-v2 | recursive | 256 | similarity | 0.9762 | 0.2381 | 0.8825 | 1 | 0.8944 | 1.0 | 0 | 106.007 | 228.708 | 2140.364 | 34 |
| all-MiniLM-L6-v2 | recursive | 256 | mmr | 0.9762 | 0.2381 | 0.8849 | 1 | 0.8985 | 1.0 | 0 | 91.153 | 136.875 | 2140.364 | 34 |
| bge-small-en-v1.5 | recursive | 256 | similarity | 0.9048 | 0.219 | 0.881 | 0.9524 | 0.8537 | 1.0 | 0 | 125.648 | 164.818 | 3244.863 | 34 |
| bge-small-en-v1.5 | recursive | 256 | mmr | 0.9524 | 0.2286 | 0.9087 | 1 | 0.8817 | 1.0 | 0 | 134.976 | 161.229 | 3244.863 | 34 |
| word-tfidf-v1 | recursive | 512 | similarity | 0.8333 | 0.1905 | 0.819 | 0.9048 | 0.7926 | 1.0 | 0 | 8.776 | 10.383 | 313.102 | 22 |
| word-tfidf-v1 | recursive | 512 | mmr | 0.8333 | 0.1905 | 0.8111 | 0.9048 | 0.7902 | 1.0 | 0 | 11.284 | 17.323 | 313.102 | 22 |
| char-trigram-tfidf-v1 | recursive | 512 | similarity | 0.8571 | 0.2 | 0.8492 | 0.9048 | 0.8237 | 1.0 | 0 | 11.303 | 13.41 | 442.733 | 22 |
| char-trigram-tfidf-v1 | recursive | 512 | mmr | 0.881 | 0.2 | 0.8508 | 0.9524 | 0.8295 | 1.0 | 0 | 14.492 | 18.888 | 442.733 | 22 |
| all-MiniLM-L6-v2 | recursive | 512 | similarity | 0.9762 | 0.2381 | 0.8651 | 1 | 0.8842 | 1.0 | 0 | 83.023 | 138.1 | 2262.175 | 22 |
| all-MiniLM-L6-v2 | recursive | 512 | mmr | 0.9762 | 0.2381 | 0.873 | 1 | 0.8846 | 1.0 | 0 | 69.275 | 97.675 | 2262.175 | 22 |
| bge-small-en-v1.5 | recursive | 512 | similarity | 0.9524 | 0.2286 | 0.8548 | 1 | 0.8465 | 1.0 | 0 | 119.858 | 172.759 | 2776.223 | 22 |
| bge-small-en-v1.5 | recursive | 512 | mmr | 0.881 | 0.2095 | 0.8452 | 0.9524 | 0.8173 | 1.0 | 0 | 112.303 | 136.911 | 2776.223 | 22 |

Configuration selected on development data

```json
{
  "chunking": "fixed",
  "chunk_size": 512,
  "embedding_model": "char-trigram-tfidf-v1",
  "retrieval": "mmr"
}
```
