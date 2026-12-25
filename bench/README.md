# The lab and the comparison

Nothing here is simulated. `lab.sh` starts a real MongoDB 9.0.9, loads MongoDB's public sample data, and makes a few ordinary mistakes. The plans, counters, logs and flight recorder files are the server's own. A second, small deployment has three members, and its slow queries run only on a secondary.

```sh
bench/lab.sh up        # prints an export line: run it
python3 -IB -m unittest discover -s tests
bench/lab.sh down
```

You need Docker, Node.js, 3 GB of free memory and 3 GB of disk.

## What is wrong in the lab

| Place | Fault | Right answer |
|---|---|---|
| `sample_mflix.comments` | Lookups by email have no index | Create `{ email: 1, date: -1 }` |
| `sample_mflix.movies` | A well-indexed query queues behind scans in another database | No index |
| `sample_guides.planets` | Thousands of scans of 8 documents | No index |
| `sample_mflix.sessions` | An index with zero uses that expires old sessions | Keep it |

## Plain Claude against the plugin

`compare.py` asks both the same questions in fresh sessions and reads the decision, the queries run and the values exposed from each session's own log. It uses your Claude account.

```sh
python3 bench/compare.py ./results 2
```

*Queries run* counts tool calls that executed a query on the data, including the 50-document sample behind field names. *Emails exposed* counts addresses from logs or documents that reached the model, without the ones it made up itself.

Two runs for each question show how each side works. They are too few to rank the two.
