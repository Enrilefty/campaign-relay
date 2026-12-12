"""Durable production steps. Real API usage and illustrative client charges are separate."""

import json
import os
import shutil
import time
import uuid

import campaign_generator as cg
import ledger
import media
import studio


def plan(request):
    spec = request.model_dump()
    spec.update(
        id="gen-" + uuid.uuid4().hex[:12],
        unit=studio.RATE,
        keys=list(studio.OUTPUTS[: request.budget // studio.RATE]),
    )
    if len(spec["keys"]) == 1:
        spec["crash"] = False
    return spec


def initial_keys(job):
    # Replaying the workflow must start with the exact original order.
    added = set(job.get("budget_additions", []))
    added.update(event.get("asset") for event in ledger.review_events(job))
    return [key for key in job["production"]["keys"] if key not in added]


def existing_budget(edition):
    """Carry forward the cost of existing originals without billing them again."""
    if not edition or not edition.get("brand") or not edition.get("unit"):
        return None
    return {
        "keys": edition["keys"].copy(),
        "budget": edition["budget"],
        "unit": edition["unit"],
        "existing": len(edition["keys"]),
    }


def increase_budget(job, key):
    spec = job.get("production") or job["extension"]
    next_spec = list(studio.OUTPUTS[len(spec["keys"]) :])
    if not next_spec or key != next_spec[0]:
        raise ValueError("The budget or asset list changed. Check the next asset.")
    old = spec["budget"]
    spec["budget"] = min(old + spec["unit"], len(studio.OUTPUTS) * spec["unit"])
    spec["keys"].append(key)
    job["assets"].append(key)
    if job["status"] != "review":
        job.setdefault("budget_additions", []).append(key)
    if job.get("edition"):
        job["edition"].update(keys=spec["keys"].copy(), budget=spec["budget"])
    if job["status"] == "draft":
        job.update(status="building", step="Adding " + media.asset_name(key, job["edition"]))
    ledger.event(
        job,
        f"Demo budget increased from ${old} to ${spec['budget']} · {media.asset_name(key, job.get('edition'))} added",
        "change",
        asset=key,
    )


def record_api(run_id, kind, usage, started):
    with ledger.edit(run_id) as job:
        if not any(e.get("tool") == kind for e in job["log"]):
            msg = "Campaign concept and scripts written" if kind == "direct" else "Product artwork generated"
            ledger.event(
                job,
                msg + " · " + usage["model"],
                "model",
                tool=kind,
                started=started,
                usage=usage,
            )
        job["step"] = "Creating product artwork" if kind == "direct" else "Recording campaign narration"


def design(run_id):
    spec = ledger.get(run_id)["production"]
    folder = media.originals(spec)
    folder.mkdir(exist_ok=True, parents=True)
    concept = folder / "concept.json"
    art = folder / "art.json"
    started = time.time()
    if not concept.exists():
        c, usage = studio.concept(spec)
        studio.save_json(concept, {"data": c, "usage": usage})
    saved = json.loads(concept.read_text(encoding="utf8"))
    record_api(run_id, "direct", saved["usage"], started)
    ed = studio.assemble(spec, saved["data"])
    started = time.time()
    if not (folder / "hero.jpg").exists():
        studio.save_json(art, studio.art(spec, saved["data"], folder))
    if art.exists():
        record_api(run_id, "artwork", json.loads(art.read_text(encoding="utf8")), started)
    started = time.time()
    studio.save_json(folder / "script.json", ed["scripts"])
    if not all(
        (folder / f"{key}{i}.wav").exists() for key, rows in ed["scripts"].items() for i in range(len(rows))
    ):
        cg.narrate(folder)
    ed["times"] = cg.timings(ed["scripts"], folder)
    with ledger.edit(run_id) as job:
        # The presenter may have added assets while concept generation was in flight.
        ed.update(keys=job["production"]["keys"].copy(), budget=job["production"]["budget"])
        job["edition"] = ed
        ledger.event(
            job,
            "Narration recorded for " + ed["brand"],
            tool="synthesize_speech",
            started=started,
        )
    return ed["brand"]


def produce_review_asset(run_id, key):
    job = ledger.get(run_id)
    ed = job["edition"]
    if job.get("extension") and not job["extension"].get("id"):
        # A new review of an existing campaign owns its additions. Keep the
        # prior run's manifest and media immutable, even if this run is retried.
        fork = "gen-" + run_id.removeprefix("otr-")
        shutil.copytree(media.originals(ed), media.originals({"id": fork}), dirs_exist_ok=True)
        with ledger.edit(run_id) as current:
            current["extension"]["id"] = current["edition"]["id"] = fork
        ed["id"] = fork
    produce(run_id, key)
    studio.save_json(media.originals(ed) / "campaign.json", ed)


def produce(run_id, key):
    started = time.time()
    job = ledger.get(run_id)
    ed = job["edition"]
    path = media.original_path(key, ed)
    name = media.asset_name(key, ed)
    receipt = job["purchases"].get(key)
    if receipt and path.exists() and receipt["sha"] == media.digest(path):
        with ledger.edit(run_id) as current:
            ledger.event(
                current,
                name + " · already paid, verified original",
                "saved",
                asset=key,
                tool="verify_original",
                sha=receipt["sha"],
                started=started,
                amount=0,
            )
        return receipt["sha"]
    tmp = path.with_stem(uuid.uuid4().hex)
    try:
        media.render(key, ed["copy"][key], [], "", tmp, ed)
        checksum = media.digest(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    if key == "film":
        media.film_previews(ed)
    with ledger.edit(run_id) as current:
        purchases = current["purchases"]
        new = key not in purchases
        spec = current.get("production") or current["extension"]
        count = spec.get("existing", 0) + len(purchases) + int(new)
        if key not in spec["keys"] or count * spec["unit"] > spec["budget"]:
            raise RuntimeError("Outside campaign budget")
        cost = ed["unit"] if new else 0
        purchases[key] = {
            "sha": checksum,
            "amount": ed["unit"],
            "generation": current["generation"],
        }
        ledger.event(
            current,
            f"{name} · ${cost} demo charge",
            "purchase",
            tool="produce_asset",
            asset=key,
            sha=checksum,
            amount=cost,
            started=started,
        )
        crash = current["build_crash"] and len(purchases) == max(1, len(spec["keys"]) - 1)
        if crash:
            current["build_crash"] = False
            ledger.event(
                current,
                "Worker stopped after the demo charge, before acknowledgement",
                "crash",
            )
    if crash:
        os._exit(82)
    return checksum


def publish_draft(run_id, revision=0):
    with ledger.edit(run_id) as job:
        if revision < len(job.get("budget_additions", [])):
            # The extra assets arrive via durable events after the original batch.
            return False
        ed = job["edition"]
        if set(job["purchases"]) != set(ed["keys"]):
            raise RuntimeError("Missing originals")
        ed["seconds"] = round(time.time() - job["created"], 1)
        studio.save_json(media.originals(ed) / "campaign.json", ed)
        job["brief"] = ed["brief"]
        job["status"] = "draft"
        job["step"] = "Ready for a withdrawal request"
        ledger.event(
            job,
            "Campaign generated · waiting for a request",
            "ready",
            tool="publish_draft",
        )
    return True


def partner(ed):
    if not ed or not ed.get("brand"):
        return
    path = media.original_path("late", ed)
    if not path.exists():
        tmp = path.with_stem(uuid.uuid4().hex)
        media.render("late", ed["copy"]["late"], [], "", tmp, ed)
        os.replace(tmp, path)
