"""Stream recorded workflow events to Nasiko over OTLP, then reconcile its returned spans."""

import hashlib
import json
import threading
import time

import httpx
from dotenv import dotenv_values
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from opentelemetry.proto.common.v1.common_pb2 import AnyValue, KeyValue
from opentelemetry.proto.trace.v1.trace_pb2 import Span, Status

import ledger
from settings import DATA

# See setup_nasiko.py. Never send the local development credentials to an external endpoint.
HOST = "http://127.0.0.1:8181"
COLLECTOR = "http://127.0.0.1:14318/v1/traces"
NASIKO = DATA / "nasiko"
LOCK = threading.Lock()


def enabled():
    return (NASIKO / "otr.yml").exists() and (NASIKO / ".env").exists()


def trace_id(job):
    return hashlib.sha256(job["id"].encode()).hexdigest()[:32]


def attrs(values):
    return [
        KeyValue(key=k, value=AnyValue(int_value=v) if isinstance(v, int) else AnyValue(string_value=str(v)))
        for k, v in values.items()
    ]


def make_trace(job):
    """Use event timestamps and deterministic IDs so even a crash before an activity ACK is observable."""
    export = ExportTraceServiceRequest()
    resource = export.resource_spans.add()
    resource.resource.attributes.extend(attrs({"service.name": "off-the-record"}))
    scope = resource.scope_spans.add()
    scope.scope.name = "off-the-record"
    session = job["id"]

    def add(key, parent, name, start, end, fields, failed=False):
        tags = {
            "session.id": session,
            "gen_ai.conversation.id": session,
            "gen_ai.agent.name": "Off the Record",
            "workflow.engine": job["engine"],
            "workflow.id": session,
            **fields,
        }
        scope.spans.append(
            Span(
                trace_id=bytes.fromhex(trace_id(job)),
                span_id=identifier(session, key),
                parent_span_id=identifier(session, parent) if parent else b"",
                name=name,
                kind=Span.SPAN_KIND_INTERNAL,
                start_time_unix_nano=int(start * 1e9),
                end_time_unix_nano=int(end * 1e9),
                attributes=attrs(tags),
                status=Status(code=Status.STATUS_CODE_ERROR if failed else Status.STATUS_CODE_OK),
            )
        )

    log = job["log"]
    add(
        "run",
        "",
        "Produce and review campaign" if job.get("production") else "Withdraw campaign claim",
        job["created"],
        log[-1]["time"],
        {"gen_ai.operation.name": "invoke_agent"},
        job["status"] == "error",
    )
    for n in range(1, job["generation"] + 1):
        events = [(idx, evt) for idx, evt in enumerate(log) if evt["generation"] == n]
        if not events:
            continue
        parent = f"worker-{n}"
        add(
            parent,
            "run",
            "Original worker" if n == 1 else f"Restart {n - 1}",
            events[0][1]["time"],
            events[-1][1]["time"],
            {"worker.generation": n},
            any(evt["kind"] in ("crash", "error") for _, evt in events),
        )
        for idx, evt in events:
            kind = evt["kind"]
            tags = {"worker.generation": n, "event.kind": kind}
            if "sha" in evt:
                tags["artifact.sha256"] = evt["sha"]
            if "asset" in evt:
                tags["asset.id"] = evt["asset"]
            if "amount" in evt:
                tags["demo.budget.usd"] = evt["amount"]
            if "usage" in evt:
                usage = evt["usage"]
                tags.update(
                    {
                        "gen_ai.operation.name": "chat" if job["astra"] else "embeddings",
                        "gen_ai.provider.name": "openai" if job["astra"] else "onnxruntime",
                        "gen_ai.request.model": usage["model"],
                        "gen_ai.response.model": usage["model"],
                        "gen_ai.usage.input_tokens": usage["input"],
                        "gen_ai.usage.output_tokens": usage["output"],
                    }
                )
            elif "tool" in evt and kind != "start":
                tags.update(
                    {
                        "gen_ai.operation.name": "execute_tool",
                        "tool.name": evt["tool"],
                        "gen_ai.tool.name": evt["tool"],
                        "tool.arguments": json.dumps({"asset": evt.get("asset", "")}),
                    }
                )
            name = evt["message"]
            start = evt.get("started", evt["time"])
            add(
                str(idx), parent, name, start, evt.get("ended", evt["time"]), tags, kind in ("crash", "error")
            )
    return export


def login(client):
    cfg = dotenv_values(NASIKO / ".env", interpolate=False)
    result = client.post(
        "/api/auth/login", json={"username": cfg["ADMIN_USERNAME"], "password": cfg["ADMIN_PASSWORD"]}
    )
    result.raise_for_status()
    client.headers["Authorization"] = "Bearer " + result.json()["token"]


def identifier(session, key):
    return hashlib.sha256((session + "/" + key).encode()).digest()[:8]


def stream(run_id, proc):
    """Follow the durable log even without an open browser. Never block the workflow."""
    if not enabled():
        return

    def follow():
        last = None
        while True:
            current = ledger.get(run_id)
            stopped = proc.poll() is not None
            if last != current["revision"]:
                try:
                    collect(current)
                    last = current["revision"]
                except (ValueError, OSError, KeyError, httpx.HTTPError):
                    if not stopped:
                        time.sleep(1)
            if stopped:
                return
            time.sleep(0.35)

    threading.Thread(target=follow, daemon=True, name="nasiko-" + run_id).start()


def collect(job):
    """Send only new spans. End the worker and root spans on completion."""
    key = trace_id(job)
    path = ledger.path_for(job["id"], "trace.json")
    final = job["status"] in ("done", "cancelled", "error")
    with LOCK:
        # A request queued behind another export may refer to an earlier revision.
        if path.exists():
            cached = json.loads(path.read_text(encoding="utf8"))
            if cached["id"] != key or cached["project_session_id"] != job["id"]:
                raise ValueError("Unexpected trace identity")
        else:
            cached = None
        export = make_trace(job)
        spans = export.resource_spans[0].scope_spans[0].spans
        if not final:
            for idx in range(len(spans) - 1, -1, -1):
                if not spans[idx].parent_span_id or spans[idx].parent_span_id == identifier(job["id"], "run"):
                    del spans[idx]
        expected = {s.span_id.hex() for s in spans}
        sent = {s["span_id"] for s in cached["span_lookup"].values()} if cached else set()
        if cached and expected <= sent:
            return cached
        for idx in range(len(spans) - 1, -1, -1):
            if spans[idx].span_id.hex() in sent:
                del spans[idx]
        with httpx.Client(base_url=HOST, timeout=4, trust_env=False) as client:
            login(client)
            if not cached:
                client.post("/api/chat/sessions", json={"session_id": job["id"]})
            response = client.post(
                COLLECTOR,
                content=export.SerializeToString(),
                headers={"Content-Type": "application/x-protobuf"},
            )
            response.raise_for_status()
            for _ in range(20 if final else 8):
                time.sleep(0.25)
                response = client.get("/api/observability/trace/" + key)
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                result = response.json()["data"]["trace"]
                if result["project_session_id"] != job["id"] or result["id"] != key:
                    raise ValueError("The returned trace belongs to a different session.")
                if not expected <= {s["span_id"] for s in result["span_lookup"].values()}:
                    continue
                compare(job, result)
                temp = path.with_suffix(".new")
                temp.write_text(json.dumps(result), encoding="utf8")
                temp.replace(path)
                return result
        raise TimeoutError("Still waiting for the collector.")


def compare(job, result):
    if result["id"] != trace_id(job) or result["project_session_id"] != job["id"]:
        raise ValueError("Trace identity mismatch")
    lookup = result["span_lookup"]
    # Event spans can arrive before their still-running parent is closed.
    owners = {
        identifier(job["id"], str(i)).hex(): e["generation"]
        for i, e in enumerate(job["log"])
        if e["generation"]
    }
    boundary = next(
        (i for i, e in enumerate(job["log"]) if e["message"] == "Withdrawal request recorded"),
        len(job["log"]),
    )
    indices = {identifier(job["id"], str(i)).hex(): i for i, e in enumerate(job["log"])}

    def report(first, last):
        return summarize(
            job,
            lookup,
            {k: v for k, v in owners.items() if first <= indices[k] < last},
            job["log"][first:last],
        )

    size = len(job["log"])
    return {
        "id": result["id"],
        "spans": result["num_spans"],
        "workers": report(0, size),
        "production": report(0, boundary),
        "edits": report(boundary, size),
        "live": job["status"] not in ("done", "cancelled", "error"),
        "revision": job["revision"],
    }


def summarize(job, lookup, owners, log):
    totals = []
    for generation in range(1, max(2, job["generation"]) + 1):
        rows = [
            row
            for row in lookup.values()
            if row["span_id"] in owners and owners[row["span_id"]] == generation
        ]
        totals.append(
            {
                "calls": sum(row["operation"] in ("chat", "embeddings") for row in rows),
                "tokens": sum(row["token_count_total"] for row in rows),
                "tools": sum(row["operation"] == "execute_tool" for row in rows),
                "writes": sum(row["name"].startswith(("write_export", "produce_asset")) for row in rows),
                "reused": sum(row["name"].startswith(("verify_receipt", "verify_original")) for row in rows),
            }
        )
        events = [evt for evt in log if evt["generation"] == generation]
        calls = [evt["usage"] for evt in events if "usage" in evt]
        if totals[-1] != {
            "calls": len(calls),
            "tokens": sum(call["input"] + call["output"] for call in calls),
            "tools": sum("tool" in evt and "usage" not in evt and evt["kind"] != "start" for evt in events),
            "writes": sum(evt["kind"] in ("write", "purchase") for evt in events),
            "reused": sum(evt["kind"] in ("reuse", "saved") for evt in events),
        }:
            raise ValueError("Trace totals do not match the recorded events")
    return totals
