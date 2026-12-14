# Operator guide

Start explicitly from a trusted application checkout with Python 3.11+, POSIX file locking, HTTPS support,
and the MongoDB MCP server already set up with read-only access and least privilege. The skill
does not need your connection string. Never paste it. Review the packet and the host guarantees
in `references/harnesses.md`. The private local run directory contains sensitive operational metadata.

Review scope.json and inventory.json outside the model. Verify the actual server, stable deployment alias,
member list or configured hostless identity, intended databases, collections, application roots, roles,
and all optional data permissions. Confirm a read-only connection independently. In a separate
interactive terminal controlled by you, use the exact installed path printed at install:

```sh
python3 -I RUN/tools/diag.py approve
```

Check the displayed scope and type the exact challenge only if you agree. Do not let an assistant
operate that terminal. This checks an interactive local operator, not a cryptographic human identity.
For hostless recovery reconfirm the same scope. For one proposed costly read, inspect the actual
operation, cost and decision and approve separately. Consent expires and is never inherited.
Decline by not approving. Abandon seals the record without granting more access.

Reports are advisory. Test proposed changes independently on a copy under your own controls.
For a new comparison invoke verification explicitly. Do not send raw run folders to other products.
