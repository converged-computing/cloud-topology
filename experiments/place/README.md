# The place experiment: words to a placement

Given a request for compute in words, does an agent arrive where the engine does, and
what does that cost? The agent (`IngestTask` in ingest-agent) gets only the words. It
reads them, writes the request as a jobspec, matches it against the cloud graphs with
the engine, up to six times, and records where the request should run. The engine alone,
handed the same request already structured, answers in about 20 ms.

## The requests

`requests.jsonl` holds 65 requests (`requests.py` draws them, seed 1):

- 60 real request shapes: 20 jobscripts without a GPU, 10 with, 15 Kubernetes workloads
  without, 15 with. Each is reduced to what the cloud graphs can be asked: how many
  nodes, and per node the cores, GPUs and memory. A pod is taken as one node, part of a
  core is rounded up to one, memory to whole GB. No request appears twice.
- 5 more jobscript shapes that nothing in the catalog can hold, to see whether the agent
  says so.

The words are written by templates, not by people: the same numbers phrased four ways,
one of which gives the cores as a total over the nodes. See Limits.

## What is measured

For every run, against the engine's answer for the request as drawn:

- **request read**: does the request the agent settled on have the nodes, cores, GPUs
  and memory the words state (exact, exact with constraints it added, more, less)
- **cheapest**, **fits, not the cheapest** (and how much more it costs), **wrong** (the
  offer does not hold the request, or the agent says nothing fits when something does),
  **right: nothing fits**
- with `--repeat 3`: whether a request gets the same answer every time
- seconds, turns, matches used, tokens in and out, cost; and the engine's time

Runs that differ from the engine are written to `differences.jsonl` with the agent's
stated reason, to be read by hand: a different answer is not always a worse one.

## Run it

```bash
pip install -e "ingest-agent[aws]"        # from the repository root
cd experiments/place
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --limit 5       # pilot: 5 requests
python3 score.py                                                                   # look at report.md
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --repeat 3 --budget 60
python3 score.py
```

It needs the graph database (`google/graphdb/graph.lbug`) and the price files under
`aws/projects/` and `google/projects/`; `truth.py` finds them. A stopped run picks up
where it left off; `--retry-errors` runs failed requests again. Add
`| tee results/<model>.log` to keep the model's own messages.

To draw the requests again (not needed to run): `python3 requests.py --jobscripts
<jobscript-harvester> --manifests <harvester>`.

## Cost

Not measured yet on these requests: run the pilot and read the cost it prints. The
earlier ingest experiment, with the same task on seven hand-written requests, cost $0.11
to $0.26 a run on Opus 5.5 and took 18 to 38 seconds. At about $0.20 a run:

| model | 65 requests, once | three passes (195 runs) |
|---|---|---|
| Opus 5.5 | about $13 | about $40 |
| Sonnet 5.5 | about $7 | about $20 |

Costs are worked out from token counts at list price; check them against the bill.

## Limits

- The words come from templates. They are unambiguous and carry every number, so this
  measures the pipeline on clear requests, not how the agent handles vague ones.
- The requests ask only for nodes, cores, GPUs and memory. The engine can also match
  networks, placement and storage; the earlier ingest experiment has those.
- "GPU" is any accelerator the graphs count, which includes inference chips. An agent
  that leaves those out is listed as "fits, not the cheapest", with its reason.
- The agent calls the engine, so this does not test whether a model can match. The
  [pick experiment](../pick/) does.

## Scored twice

`python3 score.py --as-run` scores against the engine as it was when the runs were made,
when it counted AWS Inferentia and Trainium chips as GPUs (86.2% the engine's cheapest;
all 27 differences are the agent refusing those machines). `python3 score.py` scores
against the engine as corrected since (100%). The runs themselves are the same.
