| model | corpus | files | failed | read exactly | groups | tasks | cores | gpus | memory_mib | duration_seconds | $ a file | s a file | parser, ms a file |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| us.anthropic.claude-haiku-5-5 | hpc | 500 | 4 | 61.7% | 92.3% | 93.7% | 70.2% | 92.3% | 89.2% | 99.8% | 0.0009 | 5.1 | 0.103 |
| us.anthropic.claude-haiku-5-5 | k8s | 500 | 0 | 90.0% | 96.4% | 100.0% | 94.6% | 97.2% | 94.0% | 100.0% | 0.0009 | 5.3 | 3.79 |
| us.anthropic.claude-opus-5-5 | hpc | 500 | 0 | 87.0% | 96.5% | 98.3% | 94.1% | 99.4% | 98.4% | 100.0% | 0.0282 | 8.1 | 0.103 |
| us.anthropic.claude-opus-5-5 | k8s | 500 | 1 | 89.4% | 94.4% | 100.0% | 93.6% | 98.6% | 93.2% | 100.0% | 0.0325 | 8.7 | 3.79 |
| us.anthropic.claude-sonnet-5-5 | hpc | 500 | 0 | 80.2% | 95.8% | 99.0% | 95.2% | 99.4% | 97.7% | 100.0% | 0.0137 | 5.1 | 0.103 |
| us.anthropic.claude-sonnet-5-5 | k8s | 500 | 0 | 92.2% | 96.1% | 100.0% | 97.4% | 100.0% | 96.9% | 100.0% | 0.0167 | 5.8 | 3.79 |

Per total: the share the model got right of those the parser found stated in the file.
496 disagreements are listed in disagreements.jsonl.
