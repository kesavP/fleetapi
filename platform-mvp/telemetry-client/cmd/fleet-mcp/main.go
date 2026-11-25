// fleet-mcp serves a project's logs, traces and metrics as MCP tools (package internal/mcpserver), read only.
//
//	fleet-mcp stdio     for a local client such as Claude Code; reads FLEET_HUB, FLEET_PROJECT and the read key from
//	                    FLEET_READ_KEY_FILE (or FLEET_READ_KEY), like fleetctl
//	fleet-mcp http      for a remote client such as an Azure AI Foundry agent: Streamable HTTP at /mcp. It holds no key: every request
//	                    brings the project's read key (X-API-Key or Authorization: Bearer) and may name the project (X-Fleet-Project)
//
// Serve HTTP behind TLS (an ingress or a gateway): the keys travel in headers.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/internal/mcpserver"
)

const usage = `fleet-mcp serves a project's logs, traces and metrics as MCP tools, read only.

Usage:
  fleet-mcp stdio    for a local client (Claude Code). Environment: FLEET_HUB, FLEET_PROJECT,
                     FLEET_READ_KEY_FILE (or FLEET_READ_KEY)
  fleet-mcp http     for a remote client (an Azure AI Foundry agent): Streamable HTTP at /mcp.
                     Each request sends the project's read key (X-API-Key, or Authorization: Bearer)
                     and may name its project (X-Fleet-Project). Flags:
                       --listen ADDR    (default 127.0.0.1:8090; :8090 in a container)
                       --hub URL        (FLEET_HUB)  the hub every request goes to
                       --project NAME   (FLEET_PROJECT) the project when a request names none
`

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stderr, nil)) // stdout is the stdio transport
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, os.Args[1:], os.Getenv, log, os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, "fleet-mcp:", err)
		os.Exit(2)
	}
}

func run(ctx context.Context, args []string, getenv func(string) string, log *slog.Logger, stdout io.Writer) error {
	if len(args) == 0 || args[0] == "-h" || args[0] == "--help" || args[0] == "help" {
		fmt.Fprint(stdout, usage)
		return nil
	}
	switch args[0] {
	case "stdio":
		return runStdio(ctx, args[1:], getenv, log)
	case "http":
		return runHTTP(ctx, args[1:], getenv, log)
	}
	return fmt.Errorf("unknown mode %q (stdio or http)", args[0])
}

func runStdio(ctx context.Context, args []string, getenv func(string) string, log *slog.Logger) error {
	if len(args) > 0 {
		return errors.New("stdio takes no arguments: set FLEET_HUB, FLEET_PROJECT and FLEET_READ_KEY_FILE")
	}
	hub, project := strings.TrimSpace(getenv("FLEET_HUB")), strings.TrimSpace(getenv("FLEET_PROJECT"))
	if hub == "" || project == "" {
		return errors.New("set FLEET_HUB (the hub's URL) and FLEET_PROJECT")
	}
	key, err := readKey(getenv("FLEET_READ_KEY_FILE"), getenv("FLEET_READ_KEY"))
	if err != nil {
		return err
	}
	s, err := mcpserver.New(mcpserver.Config{Hub: hub, Project: project, Key: key, Log: log})
	if err != nil {
		return err
	}
	return s.Run(ctx, &mcp.StdioTransport{})
}

// readKey reads the read key from its file, or takes it from FLEET_READ_KEY. Its value never appears in an error.
func readKey(file, value string) (string, error) {
	if file = strings.TrimSpace(file); file != "" {
		b, err := os.ReadFile(file)
		if err != nil {
			return "", fmt.Errorf("cannot read the key file %s: %v", file, errors.Unwrap(err))
		}
		if k := strings.TrimSpace(string(b)); k != "" {
			return k, nil
		}
		return "", fmt.Errorf("the key file %s is empty", file)
	}
	if k := strings.TrimSpace(value); k != "" {
		return k, nil
	}
	return "", errors.New("no read key: set FLEET_READ_KEY_FILE to a file holding the project's read key (or FLEET_READ_KEY)")
}

// maxBody is the largest request accepted: a tool call's arguments are small.
const maxBody = 1 << 20

func runHTTP(ctx context.Context, args []string, getenv func(string) string, log *slog.Logger) error {
	fs := flag.NewFlagSet("fleet-mcp http", flag.ContinueOnError)
	listen := fs.String("listen", "127.0.0.1:8090", "address to listen on")
	hub := fs.String("hub", getenv("FLEET_HUB"), "the hub's URL (FLEET_HUB)")
	project := fs.String("project", getenv("FLEET_PROJECT"), "the project when a request names none (FLEET_PROJECT)")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return fmt.Errorf("unexpected %q", strings.Join(fs.Args(), " "))
	}
	if getenv("FLEET_READ_KEY_FILE") != "" || getenv("FLEET_READ_KEY") != "" {
		log.Warn("FLEET_READ_KEY_FILE and FLEET_READ_KEY are ignored over HTTP: every request brings its own key")
	}
	h, err := Handler(mcpserver.Config{Hub: *hub, Project: *project, Log: log}, log)
	if err != nil {
		return err
	}
	srv := &http.Server{Addr: *listen, Handler: h, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 30 * time.Second,
		WriteTimeout: 90 * time.Second, IdleTimeout: 2 * time.Minute, MaxHeaderBytes: 64 << 10}
	errc := make(chan error, 1)
	go func() { errc <- srv.ListenAndServe() }()
	log.Info("listening", "addr", *listen, "hub", *hub, "mcp", "/mcp")
	select {
	case err := <-errc:
		return err
	case <-ctx.Done():
		shut, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		return srv.Shutdown(shut)
	}
}

// Handler is the HTTP server: /mcp (a request without a key is refused before it reaches the MCP server) and /healthz.
func Handler(cfg mcpserver.Config, log *slog.Logger) (http.Handler, error) {
	cfg.Key = "" // over HTTP the server never holds a key
	s, err := mcpserver.New(cfg)
	if err != nil {
		return nil, err
	}
	mcpHandler := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return s },
		&mcp.StreamableHTTPOptions{Stateless: true, JSONResponse: true, MaxRequestBodyBytes: maxBody})
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) { w.Write([]byte("ok\n")) })
	mux.Handle("/mcp", http.NewCrossOriginProtection().Handler(requireKey(mcpHandler)))
	return logRequests(mux, log), nil
}

func requireKey(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if mcpserver.KeyOf(r.Header) == "" {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusUnauthorized)
			json.NewEncoder(w).Encode(map[string]string{"error": "send the project's read key in the X-API-Key header (or Authorization: Bearer)"})
			return
		}
		next.ServeHTTP(w, r)
	})
}

type statusWriter struct {
	http.ResponseWriter
	status int
}

func (w *statusWriter) WriteHeader(s int) { w.status = s; w.ResponseWriter.WriteHeader(s) }
func (w *statusWriter) Flush() {
	if f, ok := w.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}

// logRequests logs every request's method, path, status and time; never a header.
func logRequests(next http.Handler, log *slog.Logger) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		sw := &statusWriter{ResponseWriter: w, status: 200}
		next.ServeHTTP(sw, r)
		if r.URL.Path != "/healthz" {
			log.Info("http", "method", r.Method, "path", r.URL.Path, "status", sw.status, "ms", time.Since(start).Milliseconds())
		}
	})
}
