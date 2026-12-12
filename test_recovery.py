"""Offline regression tests, including a real subprocess exit in the receipt/ACK gap."""

import hashlib
import io
import os
import time
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main, skipUnless
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

import campaign_generator
import ledger
import media
import production
import server
import studio
import traces
from settings import DATA
from setup_model import FILES


class RecoveryTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        data = Path(directory.name)
        runs = data / "runs"
        runs.mkdir()
        for file in FILES:
            (data / file).write_bytes((DATA / file).read_bytes())
        self.enterContext(patch.dict(os.environ, OTR_DATA=str(data)))
        self.enterContext(patch.object(ledger, "RUNS", runs))
        self.enterContext(patch.object(ledger, "DB", data / "reviews.sqlite3"))
        self.enterContext(patch.object(media, "DATA", data))
        self.enterContext(patch.object(media, "ORIGINAL", data / media.ORIGINAL.name))
        self.enterContext(patch.object(server, "ORIGINAL", media.ORIGINAL))
        self.enterContext(patch.object(traces, "enabled", return_value=False))
        self.client = self.enterContext(TestClient(server.app, headers={"X-OTR": "1"}))
        self.originals = {key: media.digest(media.original_path(key)) for key in media.CATALOG}

    def post(self, action, **args):
        result = self.client.post(self.run_url, json=dict(action=action, **args))
        self.assertEqual(result.status_code, 200, result.text[:500])
        return result.json()

    def wait(self, status):
        end = time.monotonic() + 65
        while time.monotonic() < end:
            job = self.client.get(self.run_url).json()
            if job["status"] == status:
                return job
            if job["status"] == "error":
                break
            time.sleep(0.18)
        self.fail(f"Expected {status}, got {job['status']} at {job['step']}")

    def begin(self, brief=media.BRIEF, edition_id=None):
        response = self.client.post(
            "/api/runs",
            json={
                "brief": brief,
                "cloud": False,
                "astra": False,
                "edition_id": edition_id,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.run_id = response.json()["id"]
        self.run_url = "/api/runs/" + self.run_id
        return self.wait("review")

    @skipUnless(campaign_generator.available(), "Run setup_voice.py to exercise generation.")
    def test_live_choice_preserves_correct_originals(self):
        response = self.client.post("/api/editions", json={"factor": 7})
        self.assertEqual(response.status_code, 200)
        ed = response.json()
        self.assertIn("600%", ed["copy"]["poster"][0])
        self.assertIn("seven hours", ed["copy"]["spot"][1])
        self.assertEqual(self.client.get("/api/editions/" + ed["id"]).json(), ed)
        prefix = "/files/" + ed["id"] + "/"
        self.assertNotEqual(
            self.client.get(prefix + "spot").content,
            self.client.get("/files/original/spot").content,
        )
        job = self.begin(ed["brief"], ed["id"])
        self.assertEqual(set(job["plan"]), {"film", "spot", "poster", "post", "site"})
        self.post("approve", selected=list(job["plan"]), auto=True)
        self.wait("interrupted")
        self.post("add")
        self.post("restart")
        done = self.wait("done")
        self.assertEqual(done["receipts"]["film"]["generation"], 1)
        self.assertEqual(done["receipts"]["late"]["generation"], 2)
        self.assertIn("seven integrations", " ".join(done["receipts"]["spot"]["parts"]))
        bundle = ZipFile(io.BytesIO(self.client.get(self.run_url + "/export").content))
        self.assertEqual(bundle.read("email.html"), self.client.get(prefix + "email").content)
        self.assertIn(b"7 integrations.", bundle.read("email.html"))
        self.assertTrue(all(media.digest(media.original_path(k)) == v for k, v in self.originals.items()))

    def test_crash_and_new_asset(self):
        reviewed = self.begin()
        self.assertEqual(set(reviewed["plan"]), {"site", "post", "poster", "spot", "film"})
        self.post("approve", selected=list(reviewed["plan"]), auto=True)
        killed = self.wait("interrupted")
        self.assertEqual(len(killed["receipts"]), 5)
        self.assertNotIn("apply_edit/film", killed["checkpoints"])
        self.assertEqual(self.client.get(self.run_url + "/export").status_code, 409)
        self.post("add")
        self.post("restart")
        job = self.wait("done")
        self.assertEqual(job["generation"], 2)
        self.assertEqual(job["attempts"]["apply_edit/film"], 2)
        self.assertEqual(job["attempts"]["review_campaign"], 1)
        self.assertEqual(job["receipts"]["film"], killed["receipts"]["film"])
        self.assertEqual(job["receipts"]["late"]["generation"], 2)
        self.assertEqual(sum(e["kind"] == "write" for e in job["log"]), 6)
        self.assertEqual(sum(e["kind"] == "reuse" for e in job["log"]), 1)
        self.assertTrue(all(media.digest(media.original_path(k)) == v for k, v in self.originals.items()))
        bundle = ZipFile(io.BytesIO(self.client.get(self.run_url + "/export").content))
        self.assertEqual(len(bundle.namelist()), 7)
        self.assertEqual(
            hashlib.sha256(bundle.read("email.html")).hexdigest(),
            self.originals["email"],
        )
        self.assertNotIn(b"half a day", bundle.read("site.html"))
        self.assertIn(b"Quick answers", bundle.read("site.html"))
        self.assertEqual(bundle.read("site.html").count(b"<summary>"), 2)
        self.assertIn(b"Feature spotlight", bundle.read("email.html"))
        self.assertIn(b"See it in practice", bundle.read("email.html"))
        self.assertNotIn(b"ten hours", bundle.read("post.txt"))
        for k, receipt in job["receipts"].items():
            self.assertEqual(
                hashlib.sha256(bundle.read(media.original_path(k).name)).hexdigest(),
                receipt["sha"],
            )
        with wave.open(io.BytesIO(bundle.read("spot.wav"))) as audio:
            self.assertAlmostEqual(
                audio.getnframes() / audio.getframerate(),
                sum(media.DURATIONS["spot"]) - media.DURATIONS["spot"][1],
                places=4,
            )
        self.assertLess(
            len(self.client.get("/files/" + self.run_id + "/spot?duplicate=1").content),
            len(bundle.read("spot.wav")),
        )
        self.assertEqual(
            self.client.get("/files/" + self.run_id + "/spot").content,
            bundle.read("spot.wav"),
        )
        film = ledger.path_for(self.run_id, "film.mp4")
        media.ffmpeg("-i", film, "-f", "null", "-")
        spans = traces.make_trace(job).resource_spans[0].scope_spans[0].spans
        self.assertEqual(len({span.trace_id for span in spans}), 1)
        self.assertEqual(len({span.span_id for span in spans}), len(spans))

    def test_html_copy_removal_keeps_section_boundaries(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "site.html"
            copy = list(media.COPY["site"])
            copy[1] = "Disallowed description"
            copy[3] = "Disallowed detail"
            copy[6] = "Disallowed question"
            copy[9] = "Disallowed answer"
            media.render("site", copy, [0, 1, 3, 6, 9], "Clean & clear", path)
            page = path.read_text(encoding="utf8")
            self.assertNotIn("Disallowed", page)
            self.assertIn("Clean &amp; clear", page)
            self.assertIn(copy[5], page)
            self.assertNotIn('href="#questions"', page)
            self.assertNotIn("<summary>", page)
            email = list(media.COPY["email"])
            email[2] = "<script>test()</script>"
            media.render("email", email, [0, 1], "A fresh start", path)
            letter = path.read_text(encoding="utf8")
            self.assertNotIn(email[0], letter)
            self.assertNotIn(email[1], letter)
            self.assertIn("&lt;script&gt;", letter)
            self.assertIn("<span>Subject</span><b>A fresh start</b>", letter)
            self.assertIn(email[4], letter)

    def test_kill_before_approval_and_cancel(self):
        self.begin("Remove references to our ten integrations.")
        self.post("interrupt")
        self.wait("interrupted")
        self.post("restart")
        saved = self.wait("review")
        self.assertIn("email", saved["plan"])
        self.assertEqual(saved["attempts"]["review_campaign"], 1)
        self.post("cancel")
        self.assertFalse(self.wait("cancelled")["receipts"])

    def test_pause_then_edit_brief_stays_in_one_run(self):
        response = self.client.post("/api/runs", json={"brief": media.BRIEF, "cloud": False})
        self.run_id = response.json()["id"]
        self.run_url = "/api/runs/" + self.run_id
        self.post("pause")
        held = self.wait("paused")
        self.assertFalse(held["receipts"])
        self.assertIn("site", held["plan"])
        self.assertEqual(self.client.post(self.run_url, json={"action": "approve"}).status_code, 409)
        resumed = self.post("resume", brief=held["brief"])
        self.assertEqual(resumed["status"], "review")
        self.assertEqual(resumed["plan"], held["plan"])
        self.post("pause")
        self.post("interrupt")
        self.post("restart")
        self.wait("paused")
        self.post("resume", brief="Remove references to our ten integrations.")
        updated = self.wait("review")
        self.assertEqual(updated["id"], held["id"])
        self.assertEqual(updated["attempts"]["review_campaign"], 1)
        self.assertEqual(updated["attempts"]["rescan/1"], 1)
        self.assertIn("email", updated["plan"])
        self.assertNotIn("poster", updated["plan"])
        self.assertEqual(updated["source_hashes"], held["source_hashes"])
        self.assertEqual(self.client.post(self.run_url, json={"action": "approve"}).status_code, 409)
        self.post("approve", selected=["email"], review_version=1)
        done = self.wait("done")
        self.assertEqual(list(done["receipts"]), ["email"])
        self.assertEqual(len([e for e in done["log"] if e.get("usage")]), 2)
        self.assertCountEqual(done["verified_files"], done["assets"])
        self.assertEqual(self.client.get(self.run_url + "/export").status_code, 200)
        media.original_path("site").write_bytes(b"changed")
        self.assertEqual(self.client.get(self.run_url + "/export").status_code, 409)

    def test_ad_arrives_during_interrupted_scan(self):
        response = self.client.post("/api/runs", json={"brief": media.BRIEF, "cloud": False, "astra": False})
        self.assertEqual(response.status_code, 200)
        self.run_id = response.json()["id"]
        self.run_url = "/api/runs/" + self.run_id
        self.assertFalse(self.post("interrupt")["checked"])
        self.post("add")
        self.post("restart")
        review = self.wait("review")
        self.assertCountEqual(review["assets"], review["checked"])
        self.assertIn("late", review["plan"])
        self.assertNotIn("email", review["plan"])
        self.assertEqual(len([e for e in review["log"] if e.get("usage")]), 1)
        self.post("approve", selected=list(review["plan"]), auto=True)
        self.wait("interrupted")
        self.post("restart")
        done = self.wait("done")
        self.assertEqual(done["attempts"]["apply_edit/late"], 1)
        self.assertEqual(len([e for e in done["log"] if e.get("usage")]), 1)

    def test_ad_arrives_at_approval_gate(self):
        original = self.begin()
        self.post("interrupt")
        self.post("add")
        self.post("restart")
        review = self.wait("review")
        self.assertCountEqual(review["assets"], review["checked"])
        self.assertEqual(
            review["checkpoints"]["review_campaign"],
            original["checkpoints"]["review_campaign"],
        )
        self.assertEqual(review["checkpoints"]["review_additions"], ["late"])
        self.assertIn("late", review["plan"])
        self.assertEqual(review["decision"], "pending")
        self.assertEqual(review["selected"], [])
        # Deselecting the new match must also skip it in the final additions check.
        self.post("approve", selected=["poster"])
        done = self.wait("done")
        self.assertEqual(list(done["receipts"]), ["poster"])
        self.assertEqual(sum(e["kind"] == "model" for e in done["log"]), 2)

    def test_presenter_failure_before_final_edit(self):
        reviewed = self.begin()
        self.assertTrue(self.post("stage_failure", phase="edits", auto=True)["edit_crash"])
        self.assertFalse(self.post("stage_failure", phase="edits", auto=False)["edit_crash"])
        self.post("stage_failure", phase="edits", auto=True)
        self.post("approve", selected=list(reviewed["plan"]))
        killed = self.wait("interrupted")
        self.assertEqual(len(killed["receipts"]), len(killed["approved"]) - 1)
        self.assertNotIn("film", killed["receipts"])
        self.assertFalse(killed["edit_crash"])
        self.post("add")
        self.post("restart")
        done = self.wait("done")
        self.assertEqual(done["attempts"]["apply_edit/spot"], 2)
        self.assertEqual(done["attempts"]["apply_edit/film"], 1)
        self.assertEqual(done["receipts"]["spot"], killed["receipts"]["spot"])
        self.assertEqual(done["receipts"]["late"]["generation"], 2)
        self.assertEqual(len(done["receipts"]), len(killed["approved"]) + 1)

    def start_cached_production(self, budget, crash):
        from PIL import Image

        spec = production.plan(studio.Product(product="Test coffee", budget=budget, crash=crash))
        folder = media.originals(spec)
        folder.mkdir(parents=True)
        concept = {k: "Fresh coffee" for k in studio.Concept.model_fields}
        concept.update(
            brand="Roast",
            layout="marquee",
            palette="honey",
            extra_headlines=["Coffee at home"] * 6,
            keep="24 hours",
            claim="24 cups",
            poster=media.COPY["poster"][0],
            partner=media.COPY["late"][0],
            email=media.COPY["email"][0],
            site=media.COPY["site"][0],
        )
        studio.save_json(
            folder / "concept.json",
            {"data": concept, "usage": {"model": "fixture", "input": 0, "output": 0}},
        )
        Image.new("RGB", (512, 512), "tan").save(folder / "hero.jpg")
        for sample in media.SOURCE.glob("*.wav"):
            (folder / sample.name).write_bytes(sample.read_bytes())
        with (
            patch.object(production, "plan", return_value=spec),
            patch.dict(os.environ, OPENAI_API_KEY="offline"),
        ):
            response = self.client.post(
                "/api/runs",
                json={
                    "cloud": False,
                    "astra": True,
                    "product": {
                        "product": "Test coffee",
                        "budget": budget,
                        "crash": crash,
                    },
                },
            )
        self.assertEqual(response.status_code, 200)
        self.run_id = response.json()["id"]
        self.run_url = "/api/runs/" + self.run_id

    @skipUnless(campaign_generator.available(), "Run setup_voice.py to exercise generation.")
    def test_live_budget_additions_and_staged_failure(self):
        self.start_cached_production(35, False)
        self.post("stage_failure", phase="production", auto=True)
        self.post("increase_budget", asset="email")
        killed = self.wait("interrupted")
        self.assertEqual(len(killed["purchases"]), 3)
        self.assertEqual(killed["exit_code"], 82)
        self.assertEqual(killed["production"]["budget"], 45)
        self.post("increase_budget", asset="site")
        self.assertEqual(
            self.client.post(self.run_url, json={"action": "increase_budget", "asset": "site"}).status_code,
            409,
        )
        self.post("restart")
        draft = self.wait("draft")
        self.assertEqual(len(draft["purchases"]), 5)
        self.assertEqual(draft["purchases"]["poster"], killed["purchases"]["poster"])
        self.assertEqual(draft["attempts"]["produce_asset/poster"], 2)
        self.post("increase_budget", asset="post")
        draft = self.wait("draft")
        self.assertEqual(draft["production"]["keys"], list(studio.OUTPUTS[:6]))
        self.assertEqual(draft["edition"]["budget"], 65)
        self.assertEqual(draft["assets"], draft["edition"]["keys"])
        self.assertEqual(draft["attempts"]["design"], 1)
        self.assertEqual(sum(e.get("amount", 0) for e in draft["log"]), 60)
        self.assertEqual(
            len(ZipFile(io.BytesIO(self.client.get(self.run_url + "/export").content)).namelist()),
            6,
        )
        self.post("cancel")
        self.wait("cancelled")
        self.assertEqual(
            self.client.post(self.run_url, json={"action": "increase_budget", "asset": "story"}).status_code,
            409,
        )

    @skipUnless(campaign_generator.available(), "Run setup_voice.py to exercise generation.")
    def test_add_during_review_and_reopen(self):
        self.start_cached_production(20, False)
        self.wait("draft")
        with ledger.edit(self.run_id) as job:
            job["astra"] = False
        self.post("scan", brief=media.BRIEF)
        first = self.wait("review")
        self.post("increase_budget", asset="poster")
        poster = self.wait("review")
        self.assertIn("poster", poster["plan"])
        self.assertEqual(poster["production"]["budget"], 30)
        self.assertEqual(production.initial_keys(poster), first["assets"])
        self.assertEqual(poster["generation"], first["generation"])
        self.assertEqual(
            self.client.post(self.run_url, json={"action": "approve", "asset_count": 2}).status_code, 409
        )
        self.post("add")
        ad = self.wait("review")
        self.assertIn("late", ad["plan"])
        self.assertEqual(ad["purchases"], poster["purchases"])
        self.assertEqual(ad["plan"]["poster"], poster["plan"]["poster"])
        self.assertEqual(self.client.post(self.run_url, json={"action": "add"}).status_code, 409)
        self.post("increase_budget", asset="email")
        email = self.wait("review")
        self.assertNotIn("email", email["plan"])
        self.assertEqual(email["generation"], first["generation"])
        self.assertEqual(email["review_version"], 0)
        self.assertEqual(
            [e["assets"] for e in email["log"] if e.get("tool") == "classify_claim"],
            [first["assets"], ["poster"], ["late"], ["email"]],
        )
        self.post("interrupt")
        self.post("restart")
        self.wait("review")
        self.post("approve", selected=["poster"])
        done = self.wait("done")
        self.assertEqual(list(done["receipts"]), ["poster"])
        self.assertEqual(sum(e.get("amount", 0) for e in done["log"]), 40)
        self.assertEqual(done["attempts"]["review_campaign"], 1)
        self.assertEqual(done["attempts"]["review_asset/poster"], 1)
        self.assertEqual(len(done["verified_files"]), 5)
        original = done["edition"]["id"]
        self.begin(edition_id=original)
        self.post("pause")
        self.post("resume", brief="Remove references to our ten integrations.")
        self.wait("review")
        self.post("increase_budget", asset="site", review_version=1)
        fork = self.wait("review")
        self.assertNotEqual(original, fork["edition"]["id"])
        self.assertEqual(media.load_edition(original)["budget"], 40)
        self.assertEqual(media.load_edition(fork["edition"]["id"])["budget"], 50)
        self.assertEqual(list(fork["purchases"]), ["site"])
        self.assertEqual(fork["review_events"], [{"rescan": 1}, {"asset": "site"}])
        self.assertEqual(
            [e["assets"] for e in fork["log"] if e.get("tool") == "classify_claim"][-1], ["site"]
        )
        self.post("approve", selected=[], review_version=1)
        self.assertEqual(len(self.wait("done")["verified_files"]), 5)
        self.assertEqual(self.client.get(self.run_url + "/export").status_code, 200)

    @skipUnless(campaign_generator.available(), "Run setup_voice.py to exercise generation.")
    def test_production_retry_preserves_budget(self):
        for amount, count in ((10, 1), (29, 2), (60, 6), (85, 8), (120, 12)):
            spec = production.plan(studio.Product(product="Test coffee", budget=amount, crash=True))
            self.assertEqual(len(spec["keys"]), count)
        self.start_cached_production(120, True)
        killed = self.wait("interrupted")
        self.assertEqual(len(killed["purchases"]), 11)
        self.assertEqual(self.client.post(self.run_url, json={"action": "add"}).status_code, 409)
        self.post("restart")
        draft = self.wait("draft")
        self.assertEqual(
            self.client.post(
                self.run_url, json={"action": "increase_budget", "asset": "display"}
            ).status_code,
            409,
        )
        self.assertEqual(sum(e.get("amount", 0) for e in draft["log"]), 120)
        self.assertEqual(draft["attempts"]["produce_asset/cover"], 2)
        self.assertEqual(draft["purchases"]["cover"], killed["purchases"]["cover"])
        self.assertEqual(draft["purchases"]["display"]["generation"], 2)
        self.assertEqual(sum(e["kind"] == "saved" for e in draft["log"]), 1)
        bundle = ZipFile(io.BytesIO(self.client.get(self.run_url + "/export").content))
        self.assertEqual(len(bundle.namelist()), 12)
        self.assertIn(b"Roast", bundle.read("site.html"))
        self.assertNotIn(b"Glide", bundle.read("email.html")[:1000])
        self.post("cancel")
        self.wait("cancelled")


if __name__ == "__main__":
    main()
