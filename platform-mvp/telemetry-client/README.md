# telemetry-client

A client for the hub's read API (telemetry-ingest): the logs, traces and metrics that the platform's agents sent. It has three parts:

| Part | What |
|---|---|
| `api/openapi.json` | The same description as OpenAPI 3.0.3, the one to publish and generate other languages' clients from. Converted from `swagger.json` by `api/openapi3.py` (`make generate`); do not edit by hand. |
| `api/swagger.json` | The API description (Swagger 2.0): the contract. telemetry-ingest's tests check that the server answers every operation in it and that every logs/traces/metrics route it serves is in it. |
| `client/`, `models/` | The Go client, **generated** from the spec by go-swagger (`make generate`) and committed. Do not edit by hand. |
| `fleet/` | A thin wrapper: `fleet.New(hub, project, key)` gives `.Logs`, `.Traces`, `.Metrics`, `.Export` (bulk export, with an export key), plus `Since`, `Match`, `Explain`. |
| `cmd/fleetctl` | A command-line tool on top, also used by the Claude Code skill `fleet-telemetry`. |
| `cmd/fleet-mcp` | An MCP server on top: the same reads as MCP tools, for Claude Code (stdio) and for Azure AI Foundry agents or any remote MCP client (HTTP). |

The node-agent stores nothing: it pushes to the hub, so this client reads from the hub, for every node and cluster of a project.

## The key

Every call takes one project's **read key** (`X-API-Key`): it reads that project only and cannot change anything. `fleetctl` reads it from
the file named by `FLEET_READ_KEY_FILE` (or from `FLEET_READ_KEY`), never from a flag, and never prints it.

## fleetctl

```sh
go install github.com/sojoner/kro-lab/platform-mvp/telemetry-client/cmd/fleetctl@latest
export FLEET_HUB=https://hub.example.com FLEET_PROJECT=shop FLEET_READ_KEY_FILE=~/.config/fleet/shop.key

fleetctl whoami
fleetctl logs --service /k8s/shop/checkout --severity error --since 1h
fleetctl logs services
fleetctl traces --service /k8s/shop/checkout --status error --min-duration 500ms
fleetctl trace 4bf92f3577b34da6a3ce929d0e0e4736
fleetctl metrics
fleetctl series container_resources_cpu_usage_seconds_total --match container_id=/k8s/shop/checkout-7d9f8-x2bq4/app
fleetctl query container_resources_cpu_usage_seconds_total --match container_id=... --step 60 --rate --since 3h
```

`-o json` prints compact JSON (one array); `--fields a,b` or `--fields all` chooses what is in it. Exit codes: 0, 1 when the hub refused
(its message on stderr), 2 for a wrong command line or configuration.

## fleet-mcp

The read API as eight read-only MCP tools: `whoami`, `list_services`, `search_logs`, `search_spans`, `get_trace` (a tree, with depths),
`list_metrics`, `list_series` and `query_metric` (each series summarized: min, max, avg, last, and the points unless `summary_only`). The
answers have the same fields as `fleetctl -o json` (`internal/view`), and the server gives the client instructions on how to use them
(narrow first, errors → failing spans → one trace, absolute UTC times).

**Local, for Claude Code (stdio).** It runs as you, with your key file, like fleetctl:

```sh
go install github.com/sojoner/kro-lab/platform-mvp/telemetry-client/cmd/fleet-mcp@latest
claude mcp add fleet -e FLEET_HUB=https://hub.example.com -e FLEET_PROJECT=shop \
  -e FLEET_READ_KEY_FILE="$HOME/.config/fleet/shop.key" -- fleet-mcp stdio
```

**Remote, for Azure AI Foundry (HTTP).** `fleet-mcp http` serves Streamable HTTP at `/mcp` (stateless, JSON answers) and `/healthz`. It
**holds no key**: each request brings a project's read key in `X-API-Key` (or `Authorization: Bearer`), and the server passes it to the
hub for that request only, so the hub decides what each caller may read. A request may name its project in `X-Fleet-Project`; otherwise
`--project` applies. The hub is fixed by `--hub`; a caller cannot send the server elsewhere. A request without a key is refused (401)
before it reaches the MCP server, cross-site browser requests are refused, and the logs have the tool, the project and the time, never a
header. Deploy it with the hub chart (`fleetMcp`, below), behind TLS: the keys travel in headers.

In Foundry (Agent Service), add an MCP tool whose server URL is `https://<host>/mcp` and give it the headers `X-API-Key: <the project's
read key>` and `X-Fleet-Project: <project>`. Keep the key in a project connection or Key Vault, not in code. With the Python SDK
(`azure-ai-agents`) this looks like the following; check Microsoft's current MCP tool docs, the API has been changing:

```python
from azure.ai.agents.models import McpTool

fleet = McpTool(server_label="fleet", server_url="https://mcp.example.com/mcp",
                allowed_tools=["whoami", "list_services", "search_logs", "search_spans", "get_trace",
                               "list_metrics", "list_series", "query_metric"])
fleet.update_headers("X-API-Key", read_key)        # from Key Vault
fleet.update_headers("X-Fleet-Project", "shop")
fleet.set_approval_mode("never")                   # every tool only reads
agent = project.agents.create_agent(model="<deployment>", name="fleet-sre", tools=fleet.definitions,
                                    instructions="Answer questions about the shop project's logs, traces and metrics.")
run = project.agents.runs.create(thread_id=thread.id, agent_id=agent.id, tool_resources=fleet.resources)
```

Foundry calls the server from Azure's network, so the endpoint must be reachable from there (a public host with TLS, or private
networking if your Foundry setup has it). Use a read key only: it cannot change anything, and a key that leaks reads one project.

## The Go API

See `fleet/example_test.go`. The generated services have the go-swagger shape: `c.Logs.SearchLogs(logs.NewSearchLogsParams()...)`.
Metric label matchers are a repeated `match=label=value` (`fleet.Match`).

## Changing the API

1. Change the handler in telemetry-ingest and `api/swagger.json`.
2. `make generate` here, and commit `client/` and `models/` (`make check-generated` fails when they differ from the spec).
3. In telemetry-ingest: `go test ./server -run APISpec -update-fixtures` rewrites `testdata/` from the real handlers; this module's tests
   decode them.
