# Ingestion job

`cronjob.yaml` runs the scouts image on a schedule (every six hours) and writes new cards to a snapshot on a persistent volume. Apply it with `kubectl apply -f jobs/ingestion/cronjob.yaml` after the Tool Layer service named `tools` exists.

`snapshots/cards.jsonl` is the snapshot kept in the repository: one JSON card per line, produced by `python -m scouts.cli run` (see `services/scouts/README.md`). It shows the collected data and its sources for the evaluation.
