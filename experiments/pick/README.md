# The pick experiment: the agent as the matcher

Can a language model do the matching itself, with no engine to call? The agent gets a
structured request and every offer in the cloud graphs as one table (1,721 rows:
provider, machine type, cores, GPUs, memory, how many nodes can be had, price), and has
to find the cheapest offer that holds the request by reading the table. It has one tool,
to record its choice. The engine answers the same requests in about 20 ms.

The requests are the 65 of the [place experiment](../place/): 60 real request shapes
drawn from the jobscript and Kubernetes corpora, and 5 that nothing in the catalog can
hold. Here the agent is given the numbers, not the words, so nothing is lost in reading.

## What is measured

For every run, against the engine's answer:

- **cheapest**: the offer holds the request and none that does costs less
- **fits, not the cheapest**: it holds the request; how much more it costs is recorded
- **wrong**: the offer does not hold the request (the report says what it is short of:
  cores, GPUs, memory or nodes), or the agent says nothing fits when something does
- **right: nothing fits**, for the 5 requests nothing can hold

and per run: seconds, turns, tokens in and out, and cost. With `--repeat`, whether the
same request gets the same answer every time.

The rule the agent is told is the engine's rule. `requests.py` in the place experiment
was used to check this: applying the rule to the table gives the engine's set of offers
for all 65 requests.

## Run it

Install the library with the Bedrock backend, from the repository root:

```bash
pip install -e "ingest-agent[aws]"
```

It needs the graph database (`google/graphdb/graph.lbug`) and the two price files under
`aws/projects/` and `google/projects/`, which `../place/truth.py` finds by itself.

```bash
cd experiments/pick
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --limit 5      # pilot: 5 requests
python3 score.py                                                                  # look at report.md
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --budget 30    # the rest; resumes
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --repeat 3 --budget 45   # two more passes
python3 score.py
```

A stopped run picks up where it left off. `--retry-errors` runs failed requests again.
Add `| tee results/<model>.log` to keep the model's own messages; only its choice and
the usage are saved otherwise.

## Cost

Not measured yet: run the pilot first and read the cost it prints. The estimate is from
the size of the prompt. The table is about 68,000 characters, roughly 25,000 to 35,000
tokens, and a run is two model turns that each carry it, so about 60,000 input tokens a
run unless the backend caches the prompt.

| model | a run | 65 requests, once | three passes |
|---|---|---|---|
| Opus 5.5 | about $0.25 | about $16 | about $50 |
| Sonnet 5.5 | about $0.13 | about $8 | about $25 |
| Haiku 5.5 | under $0.01 | about $0.50 | about $1.50 |

Costs are worked out from token counts at list price; check them against the bill.

## Limits

- The request has four numbers and the rule has four lines. Real matching also has
  networks, placement groups, storage and time; this is the easy case for the agent.
- "GPU" here is any accelerator the graphs count, which includes inference chips.
- Three shared-core Google machine types have no price in the price file and are shown
  with a blank price; the engine and the rule both rank them last.

## The catalog was corrected after the first run

The first run (kept in `results-catalog-v1/`, scored by `python3 score.py --as-run`) used
a catalog table with a `gpus` count and no accelerator name, and an engine that counted
AWS Inferentia and Trainium chips as GPUs. The place experiment exposed that: the agent
there refused those machines for GPU requests. The engine no longer counts them
(`ingest_agent/query.py`, `NOT_GPUS`), the table now has an `accelerator` column, and the
rule in the prompt says which accelerators are not GPUs. `results/` is for runs on this
catalog. As run, the first pass gave the engine's answer for 64 of 65 requests; against
the corrected engine the same answers are right for 56, because 8 of them are `inf1`
machines.

The rerun on the corrected catalog (`results/`, 65 runs, 99 thousand input tokens each)
gave the engine's answer for all 65: the cheapest offer for the 60 requests that have
one and "nothing fits" for the other 5. No run failed. Median 10.7 s and $0.41 a run,
$26.77 in all.
