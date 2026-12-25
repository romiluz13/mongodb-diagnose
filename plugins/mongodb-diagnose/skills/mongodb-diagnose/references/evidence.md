# What the evidence can and cannot show

## Each source has a blind spot

| Source | Shows | Cannot show |
|---|---|---|
| Collection counters | Totals since that member started | Which query, or when |
| Query statistics | Cost per query shape | All traffic: reads are sampled, old shapes fall out, a restart empties them |
| Index use counts | Uses on that member since `since` | TTL deletes, unique checks, a yearly job. Hiding or rebuilding an index resets them |
| Slow log | Queries over the threshold | Fast queries that run a million times, and many that only wait |
| Flight recorder | The whole server, each second, before anyone looked | Which query |
| `explain` | The plan for these values | Time, and the plan for other values |
| Performance Advisor | Ideas | The price of the index, or whether anything else needs it |

A total divided by its operations is an average, never a percentile. Zero on one member says nothing about the others.

## Comparing two windows

Compare only the same member, the same collection or shape, the same length, and similar traffic, with no restart between. Otherwise the answer is "no fair comparison", and that is worth saying. A change that came just before a slowdown is a lead: look for the read that would show it is innocent.

## When queries are not the cause

| Signs | Look at | Common wrong answer |
|---|---|---|
| The app is slow, the database is not | Pool size, checkout wait, new clients per request (`read` operations) | Add an index |
| Everything slows together | Flight recorder: tickets, cache, disk, CPU, in the order they peaked | Blame the query that is slowest during it |
| Slow only sometimes | A scheduled job, a checkpoint, an election, a different parameter | Average it away |
| Reads slow, few results | Skip-based paging, large documents, fields that grow without limit | A bigger machine |
| Memory-bound | Working set against cache, unused indexes on every write | Another index |
| Secondary reads differ | Lag, and counters on that member | Trust the primary's numbers |
| Totals look wrong, nothing slow | Mixed types in one field (`read` fields) | Tune the query |
| Search stages (`$search`, `$vectorSearch`) | Index state, filter fields, candidates against limit | A normal index |

## Index facts worth checking in the manual

Equality fields first, then sort, then range. A longer index can replace a shorter one only when the shorter is its exact start and has no rule of its own (unique, TTL, partial, sparse, collation). Hide before you drop.
