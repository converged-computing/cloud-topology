# The read experiment

Can a language model read a real batch script or Kubernetes manifest and write down the
request it makes, and what does that cost next to a parser?

The agent is `ingest-agent read` (the `ReadTask` in [ingest-agent](../../ingest-agent)): it
is handed one file and records, once, the request as a Flux jobspec and the totals it read
(nodes or pods, tasks, cores, GPUs, memory, run time), with null for whatever the file does
not state. The yardstick is the two harvesters' parsers, which read the same files by
fixed rules. Nothing here touches a cloud; the model calls are the only cost.

## The files

`sample.py` draws 1,000 files, fixed by its seed: from each corpus 450 files whose shape
requests something and 50 that request nothing, to see whether the model invents a
request. Only files with exactly one shape are used (a script for one scheduler, a
manifest with one workload) and files over 20 KB are left out. They average 1,900
characters (jobscripts) and 2,900 (manifests).

```bash
python3 sample.py --jobscripts ../../container-database/jobscript-harvester --manifests ../../harvester
```

`samples.jsonl` holds the files' text, which is other people's, so it is not committed;
the same command writes the same file again.

## Run

```bash
pip install -e "../../ingest-agent[aws]"          # the agent with the Bedrock backend
export AWS_REGION=us-east-1                       # plus AWS credentials, as for the other experiments

# 1. Pilot: ten files. Look at the cost per file it prints before going on.
python3 run.py --backend aws --model us.anthropic.claude-haiku-5-5 --limit 10
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --limit 10

# 2. Everything, one model at a time. Safe to stop and start again.
python3 run.py --backend aws --model us.anthropic.claude-haiku-5-5
python3 run.py --backend aws --model us.anthropic.claude-sonnet-5-5
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --budget 55

# 3. Score.
python3 score.py
```

The model ids are Bedrock inference profiles; use the ones your account lists
(`aws bedrock list-inference-profiles`). Each result is appended to
`results/<model>.jsonl` as it finishes, with that file's tokens, seconds and cost; files
already read are skipped, `--retry-errors` tries the failed ones again, and `--budget`
stops a run before it passes an amount. After every file the run prints what has been
spent and what the whole set will cost at that rate.

## What it costs

Measured in a pilot of ten files (2026-12-03, Bedrock): a file is read in two model
turns, about 7,000 input tokens and 800 to 1,100 output tokens in all.

| Model | Price per million tokens (in / out) | A file | 1,000 files | Seconds a file |
|---|---|---|---|---|
| Claude Haiku 5.5 | $0.10 / $0.50 | $0.0013 | about $1.30 | 5.8 |
| Claude Opus 5.5 | $4 / $20 | $0.043 | about $43 | 9.1 |
| Claude Sonnet 5.5 | $2 / $10 | not yet run | about $21 by the same tokens | |

Prices are Anthropic's list prices, which the run applies to the tokens Bedrock
reports; Bedrock sets its own, so check the bill. Ten files is a small pilot: the
figure printed during the full run is the one to trust.

## What is recorded

For every file, in `results/<model>.jsonl`: the status, the request the model recorded
(jobspec and totals), how many times it called the tool, and its usage: model turns,
input, output and cached tokens, seconds inside the API, wall-clock seconds, the cost
and how the cost was worked out, plus the time it finished and the versions of the
agent libraries. The model's own messages go to the terminal, not to the file; run with
`| tee results/<model>.log` to keep them.

`parser_time.py` times the parsers on the same files (no model, no cost), and
`score.py` puts that beside the models:

```bash
python3 parser_time.py --jobscripts ../../container-database/jobscript-harvester --manifests ../../harvester
```

Each file is read once per model. Reading a file twice with the same model, to see how
often the answer changes, is not part of the plan.

## Scoring

`score.py` compares each total of each file with the parser's:

| Verdict | Meaning |
|---|---|
| right | the parser found it in the file and the model gives the same number (within 1%) |
| missed | the parser found it and the model gives null |
| wrong | both give a number and they differ |
| unstated | the parser did not find it and the model gives null |
| default | the parser had to assume it, and the model gives the parser's default |
| invented | the parser did not find it and the model gives another number |

A file is read exactly when every total is right, unstated or default. `report.md` has,
per model and corpus, the share read exactly, the share right for each total, and the
cost and seconds per file.

A difference is a disagreement between two readers, not proof that the model is wrong.
The parsers have gaps of their own (a variable they cannot resolve, a directive they do
not know). `disagreements.jsonl` lists every one with the file's id; reading a sample of
them by hand is part of the experiment, and decides how the result may be worded.

## When a parser is fixed

The models read the files once; the parser's answer can be read again for free. After a
parser change, rebuild that corpus's shapes and run

```bash
python3 sample.py --refresh --jobscripts <jobscript-harvester> --manifests <harvester>
python3 score.py
```

The same 1,000 files are kept, so every model result still applies. This was done on
2026-12-03, after the hand read of the disagreements found the jobscript parser did not
read memory written as `8GB` (Slurm) or `8G` (PBS), nor a job-wide PBS `ncpus`, and the
manifest parser did not read deadlines on Pods and CronJobs. `samples.parser-v1.jsonl`
is the sample as the models were first scored against.
