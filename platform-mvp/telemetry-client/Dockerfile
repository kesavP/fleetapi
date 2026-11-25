# fleet-mcp, the MCP server over the read API. Build with this directory (platform-mvp/telemetry-client) as the context.
FROM golang:1.26-alpine AS builder
ARG VERSION=dev
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -buildvcs=false \
      -ldflags "-s -w -X github.com/sojoner/kro-lab/platform-mvp/telemetry-client/internal/mcpserver.Version=${VERSION}" \
      -o /out/fleet-mcp ./cmd/fleet-mcp

FROM gcr.io/distroless/static:nonroot
COPY --from=builder /out/fleet-mcp /fleet-mcp
USER nonroot:nonroot
EXPOSE 8090
ENTRYPOINT ["/fleet-mcp"]
CMD ["http", "--listen", ":8090"]
