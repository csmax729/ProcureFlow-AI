# ProcureFlow AI release notes

## Evaluation and retrieval

- Added pinned CPU versions of MiniLM and BGE-small through Sentence Transformers alongside both lexical baselines. Persistent Chroma collections identify the encoder, chunking, and source content.
- Expanded the golden benchmark to physically separated development and held-out files, captured component scores and recoveries, and added per-case regression checks. The version-one dataset and gate remain available for historical comparisons.
- Added a dashboard that reads run reports, shows comparable live-model populations, and presents retrieval configuration, latency, evidence, authorization, and regression results.

## Authentication, reliability, and tracing

- Bound API access tokens to the configured browser client, bounded request bodies, moved graph serialization to session locks, and tightened tool transport regression coverage.
- Added a reproducible Keycloak device-flow and Docker restart demonstration with safe replay checks and a credentials-free result file.
- Added opt-in LangSmith metadata-only spans and score publication. Local experiments run independently using saved reports.

The locked base installation retains Python 3.11 and 3.12. Use the optional `semantic` extra for neural retrieval on CPU. The original standard-library path and its checks remain available on Python 3.14. The platform and its procurement records are synthetic. [Setup](../README.md) · [Measured results and release status](implementation-audit.md)
