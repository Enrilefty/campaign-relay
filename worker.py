"""One isolated worker per review. The server remains up when this process dies."""

import os
import sys
import time
import uuid

import ledger
import production
from media import COPY, EXTRA, asset_name, digest, original_path, render
from review import inspect_assets
from settings import read_credentials

ORDER = ["site", "post", "poster", "spot", *EXTRA, "film", "email", "late"]
BUILD_STEPS = ("design", "produce_asset", "publish_draft")


def production_playbook(keys):
    yield ("design", "")
    for key in keys:
        yield ("produce_asset", key)
    revision = 0
    while True:
        yield ("publish_draft", str(revision) if revision else "")
        choice = yield ("brief", revision)
        if not isinstance(choice, dict):
            if not choice:
                return "cancelled"
            break
        yield ("produce_asset", choice["asset"])
        revision += 1
    return (yield from playbook())


def playbook():
    # This generator only consumes recorded activity results. All I/O is in activities.
    yield ("review_campaign", "")
    version = 0
    while True:
        selected = yield ("approval", version)
        if not isinstance(selected, dict):
            break
        version += 1
        if "asset" in selected:
            yield ("review_asset", selected["asset"])
        else:
            yield ("rescan", str(selected["rescan"]))
    if selected is None:
        return "cancelled"
    for asset in ORDER:
        if asset in selected:
            yield ("apply_edit", asset)
    added = yield ("check_additions", "")
    for asset in added:
        yield ("apply_edit", asset)
    yield ("verify_exports", "")
    return "done"


def withdraw_claim(ctx, run_id):
    return (yield from orchestrate(ctx, run_id, playbook()))


def produce_and_review(ctx, data):
    return (yield from orchestrate(ctx, data["id"], production_playbook(data["keys"])))


def decision_event(version):
    return f"decision-{version}" if version else "decision"


def brief_event(version):
    return f"brief-{version}" if version else "brief"


def brief_choice(job, version):
    additions = job.get("budget_additions", [])
    if version < len(additions):
        return {"asset": additions[version]}
    return job["submitted"]


def orchestrate(ctx, run_id, steps):
    item = next(steps)
    while True:
        action, arg = item
        if action == "brief":
            answer = yield ctx.wait_for_external_event(brief_event(arg))
        elif action == "approval":
            answer = yield ctx.wait_for_external_event(decision_event(arg))
        else:
            answer = yield ctx.call_activity(action, input={"id": run_id, "asset": arg})
        try:
            item = steps.send(answer)
        except StopIteration as finish:
            return finish.value


def refresh_review(run_id):
    """A restarted workflow may already be waiting at the approval gate."""
    state = ledger.get(run_id)
    if (
        state["decision"] != "pending"
        or ledger.review_key(state) not in state["checkpoints"]
        or set(state["assets"]) <= set(state["checked"])
    ):
        return
    with ledger.edit(run_id) as job:
        if job["decision"] != "pending" or job["status"] not in (
            "review",
            "recovering",
            "scanning",
        ):
            return
        job["status"] = "scanning"
        job["step"] = "Reviewing partner ad before approval"
        ledger.event(job, job["step"], "start", tool="review_additions")
    scan(run_id, False, refresh=True)


def waiting_for_approval(job):
    job["status"] = "paused" if job.get("hold") else "review"
    job["step"] = "Waiting for the revised brief" if job.get("hold") else "Waiting for approval"


def scan(run_id, late, refresh=False):
    state = ledger.get(run_id)
    # Include everything received before approval. Only post-approval additions
    # can use the already granted permission to apply the same withdrawal.
    assets = [k for k in state["assets"] if k not in state["checked"]]
    if not assets:
        with ledger.edit(run_id) as job:
            if not late and job["decision"] == "pending":
                waiting_for_approval(job)
                return list(job["plan"])
            ledger.event(job, "No new assets found", tool="check_additions")
        return []
    sources = {k: digest(original_path(k, state.get("edition"))) for k in assets}
    result = inspect_assets(state["brief"], assets, state["astra"], state.get("edition"))
    with ledger.edit(run_id) as job:
        if refresh and (
            job["decision"] != "pending"
            or job["status"] != "scanning"
            or job["generation"] != state["generation"]
        ):
            return []
        if not job.get("topic"):
            job["topic"] = result["topic"]
        job["checked"].extend(assets)
        job["last_scan"] = assets
        job.setdefault("source_hashes", {}).update(sources)
        job["plan"].update(result["matches"])
        usage = result["usage"]
        ledger.event(
            job,
            f"{usage['model']} reviewed {len(assets)} asset(s)"
            + (" including the partner ad" if "late" in assets else ""),
            "model",
            assets=assets,
            usage=usage,
            tool="classify_claim",
            started=result["model_start"],
            ended=result["model_end"],
        )
        ledger.event(
            job,
            f"Relate linked {len(result['matches'])} affected asset(s) to the request",
            "graph",
            tool="trace_sources",
            started=result["model_end"],
        )
        if "late" in assets:
            flagged = "flagged" if "late" in result["matches"] else "clear"
            ledger.event(job, f"Partner ad · {flagged}", "finding", asset="late")
        if not late:
            waiting_for_approval(job)
        else:
            job["selected"].extend(result["matches"])
        # Save the result in the same transaction as the review. The original
        # workflow activity stays immutable if we later append a new asset.
        step = "review_additions" if refresh else "check_additions" if late else ledger.review_key(job)
        value = list(result["matches"]) if late or refresh else list(job["plan"])
        job["checkpoints"][step] = value
        return value


def apply_edit(run_id, key):
    started = time.time()
    job = ledger.get(run_id)
    edit = job["plan"][key]
    filename = original_path(key).name
    output = ledger.path_for(run_id, filename)
    receipt = job["receipts"].get(key)
    if receipt and output.exists() and receipt["sha"] == digest(output):
        with ledger.edit(run_id) as current:
            ledger.event(
                current,
                f"{asset_name(key, job.get('edition'))} · verified existing file, skipped render",
                "reuse",
                tool="verify_receipt",
                asset=key,
                started=started,
                sha=receipt["sha"],
            )
        return receipt["sha"]
    tmp = output.with_stem(uuid.uuid4().hex)
    try:
        edition = job.get("edition")
        copy = edition["copy"] if edition else COPY
        parts = render(key, copy[key], edit["omit"], edit["replacement"], tmp, edition)
        checksum = digest(tmp)
        os.replace(tmp, output)
    finally:
        tmp.unlink(missing_ok=True)
    with ledger.edit(run_id) as current:
        current["receipts"][key] = {
            "sha": checksum,
            "parts": parts,
            "size": output.stat().st_size,
            "generation": current["generation"],
        }
        ledger.event(
            current,
            f"{asset_name(key, job.get('edition'))} · export saved",
            "write",
            tool="write_export",
            asset=key,
            sha=checksum,
            started=started,
        )
        # Use the count from the receipt transaction, including the edit just saved.
        remaining = len(current["approved"]) - len(current["receipts"])
        crash = current["armed"] and (
            remaining == current["stop_remaining"]
            if current.get("stop_remaining") is not None
            else key == current["crash_at"]
        )
        if crash:
            current["armed"] = False
            current["edit_crash"] = False
            ledger.event(
                current,
                "Worker killed between file commit and acknowledgement",
                "crash",
            )
    if crash:
        os._exit(82)
    return checksum


def verify(run_id):
    started = time.time()
    job = ledger.get(run_id)
    if set(job["checked"]) != set(job["assets"]) or set(job["receipts"]) != set(job["selected"]):
        raise RuntimeError("The campaign changed during verification.")
    verified = {}
    for key in job["assets"]:
        source = original_path(key, job.get("edition"))
        original = digest(source)
        if original != job.get("source_hashes", {}).get(key, original):
            raise ValueError("An original changed after review")
        if key in job["receipts"]:
            output = ledger.path_for(run_id, source.name)
            if digest(output) != job["receipts"][key]["sha"]:
                raise ValueError("Export checksum mismatch")
            verified[key] = job["receipts"][key]["sha"]
        else:
            verified[key] = original
    with ledger.edit(run_id) as current:
        current["verified_files"] = verified
        ledger.event(
            current,
            f"{len(verified)} files verified · {len(job['receipts'])} revised · {len(verified) - len(job['receipts'])} unchanged",
            "success",
            tool="verify_exports",
            started=started,
        )
    return len(job["receipts"])


def perform(run_id, action, arg):
    step = action + ("/" + arg if arg else "")
    name = (
        asset_name(arg, ledger.get(run_id).get("edition"))
        if action in ("produce_asset", "apply_edit", "review_asset")
        else ""
    )
    label = {
        "design": "Writing campaign and scripts",
        "produce_asset": "Producing " + name,
        "publish_draft": "Finalizing campaign",
        "review_campaign": "Scanning campaign",
        "review_asset": "Checking only " + name,
        "rescan": "Checking the revised brief",
        "check_additions": "Checking for new assets",
        "verify_exports": "Verifying files",
        "apply_edit": "Editing " + name,
    }[action]
    with ledger.edit(run_id) as job:
        if step in job["checkpoints"]:
            return job["checkpoints"][step]
        job["step"] = label
        job["status"] = (
            "building"
            if action in BUILD_STEPS
            else "scanning"
            if action in ("review_campaign", "rescan", "review_asset")
            else "repairing"
        )
        attempt = job["attempts"][step] = job["attempts"].get(step, 0) + 1
        ledger.event(
            job,
            label + (f" · attempt {attempt}" if attempt > 1 else ""),
            "start",
            tool=step,
        )
        if action == "check_additions":
            job["sealed"] = True
    if action == "design":
        value = production.design(run_id)
    elif action == "produce_asset":
        value = production.produce(run_id, arg)
    elif action == "publish_draft":
        value = production.publish_draft(run_id, int(arg or 0))
    elif action == "apply_edit":
        value = apply_edit(run_id, arg)
    elif action == "verify_exports":
        value = verify(run_id)
    else:
        if action == "review_asset" and arg != "late":
            production.produce_review_asset(run_id, arg)
        value = scan(run_id, action == "check_additions")
    with ledger.edit(run_id) as job:
        job["checkpoints"][step] = value
    return value


def activity(action):
    def invoke(ctx, data):
        return perform(data["id"], action, data["asset"])

    invoke.__name__ = action
    return invoke


def local(run_id):
    job = ledger.get(run_id)
    steps = production_playbook(production.initial_keys(job)) if job.get("production") else playbook()
    stage = next(steps)
    while True:
        action, arg = stage
        if action == "brief":
            while (value := brief_choice(ledger.get(run_id), arg)) is None:
                time.sleep(0.15)
        elif action == "approval":
            while True:
                state = ledger.get(run_id)
                events = ledger.review_events(state)
                if arg < len(events):
                    value = events[arg]
                    break
                if state["decision"] != "pending":
                    value = None if state["decision"] == "cancel" else state["approved"]
                    break
                time.sleep(0.15)
        else:
            value = perform(run_id, action, arg)
        try:
            stage = steps.send(value)
        except StopIteration as finish:
            return finish.value


def cloud(run_id):
    os.environ.update(read_credentials())
    import dapr.ext.workflow as wf

    runtime = wf.WorkflowRuntime(worker_ready_timeout=18)
    runtime.register_workflow(withdraw_claim)
    runtime.register_workflow(produce_and_review)
    for name in (
        *BUILD_STEPS,
        "review_campaign",
        "review_asset",
        "rescan",
        "apply_edit",
        "check_additions",
        "verify_exports",
    ):
        runtime.register_activity(activity(name), name=name)
    runtime.start()
    client = wf.DaprWorkflowClient()
    try:
        prior = client.get_workflow_state(run_id)
        if prior is None:
            if ledger.get(run_id)["scheduled"]:
                raise RuntimeError("The original Diagrid instance could not be found.")
            spec = ledger.get(run_id).get("production")
            if spec:
                client.schedule_new_workflow(
                    produce_and_review,
                    input={
                        "id": run_id,
                        "keys": production.initial_keys(ledger.get(run_id)),
                    },
                    instance_id=run_id,
                )
            else:
                client.schedule_new_workflow(withdraw_claim, input=run_id, instance_id=run_id)
        with ledger.edit(run_id) as job:
            job["scheduled"] = True
            ledger.event(
                job,
                "Diagrid · " + ("reconnected to " if prior else "scheduled ") + run_id,
                "cloud",
            )
        sent = False
        while True:
            state = ledger.get(run_id)
            if state.get("production") and not state.get("brief_sent"):
                revision = state.get("budget_sent", 0)
                choice = brief_choice(state, revision)
                if choice is not None:
                    client.raise_workflow_event(run_id, brief_event(revision), data=choice)
                    with ledger.edit(run_id) as job:
                        if isinstance(choice, dict):
                            job["budget_sent"] = revision + 1
                        else:
                            job["brief_sent"] = True
            events = ledger.review_events(state)
            version = len(events)
            sent_version = state.get("sent_version", 0)
            if sent_version < version:
                client.raise_workflow_event(
                    run_id,
                    decision_event(sent_version),
                    data=events[sent_version],
                )
                with ledger.edit(run_id) as job:
                    job["sent_version"] = sent_version + 1
            elif not sent and state["decision"] != "pending":
                value = None if state["decision"] == "cancel" else state["approved"]
                if not state.get("decision_sent"):
                    client.raise_workflow_event(run_id, decision_event(version), data=value)
                    with ledger.edit(run_id) as job:
                        job["decision_sent"] = True
                sent = True
            remote = client.get_workflow_state(run_id)
            if remote:
                status = remote.runtime_status.name.upper()
                if status == "COMPLETED":
                    return (
                        "cancelled"
                        if state["decision"] == "cancel" or state.get("submitted") is False
                        else "done"
                    )
                if status in {"FAILED", "TERMINATED", "STALLED"}:
                    raise RuntimeError("Diagrid run " + status)
            time.sleep(0.75)
    finally:
        client.close()
        runtime.shutdown()


def main(run_id):
    current = ledger.get(run_id)
    try:
        refresh_review(run_id)
        outcome = cloud(run_id) if current["engine"] == "Diagrid" else local(run_id)
        with ledger.edit(run_id) as job:
            job["status"] = outcome
            job["step"] = "Campaign ready" if outcome == "done" else "Review cancelled"
            ledger.event(job, job["engine"] + " · " + job["step"], "success")
    except Exception as exc:
        with ledger.edit(run_id) as job:
            job["status"] = "error"
            job["step"] = "Worker error · " + type(exc).__name__
            ledger.event(job, job["step"], "error")
        raise


if __name__ == "__main__":
    main(sys.argv[1])
