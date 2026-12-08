# ADR 0003 · Model configuration and reproducibility

**Status** The platform supports configured model providers and deterministic offline fixtures. The audit records where the model integration and benchmarks ran. [Verification record](../implementation-audit.md)

## Context

Offline checks need stable behavior in a new checkout and in CI. A live model can vary across provider revisions, infrastructure, and decoding conditions. Reproduction requires both a repeatable evaluation harness and records of the environment that produced a measurement.

## Decision

Provide deterministic model fixtures for the default offline checks. Exercise real-model execution through explicit local or cloud configuration. Supply credentials through environment configuration, use synthetic inputs, and opt into remote execution and tracing.

Record the code revision, dataset version and split, prompt version, model provider and identifier, decoding settings, tool schemas, and retrieval configuration with each experiment. Capture the provider response identifier or local model digest where available. Score runs against the same labeled cases and store measurements per component. Attribute a failure to the earliest observable cause with supporting evidence.

## Consequences

Offline results provide a stable regression gate for workflow decisions and fixture behavior. Live runs measure the configured model at the time of execution. Report unavailable provider runs and dependencies as such. Freeze a held-out split and report the model settings alongside live metrics so reviewers can interpret changes across runs.
