"""Exercise the real client with an in-memory HTTP transport. Never send anything externally."""

import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from functools import partial
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import buffer_client as buffer
import ledger
import media
import publisher as pub


class BufferStub:
    def __init__(self):
        self.created = []
        self.uploads = []
        self.failure = None
        self.channel_type = "business"

    def answer(self, req):
        assert req.headers["authorization"] == "Bearer test-only"
        if req.url.host == "uploads.buffer.com":
            assert req.url.path == "/uploads"
            assert int(req.headers["upload-length"]) == len(req.content)
            assert req.headers["tus-resumable"] == "1.0.0"
            assert "organizationId " in req.headers["upload-metadata"]
            self.uploads.append(req.content)
            return httpx.Response(201, json={"id": "media-id", "status": "ready"})
        assert str(req.url) == "https://api.buffer.com"
        data = json.loads(req.content)
        operation = data["query"]
        payload = data["variables"].get("input")
        if operation == buffer.ACCOUNT:
            result = {"account": {"organizations": [{"id": "org", "name": "Local tests"}]}}
        elif operation == buffer.CHANNELS:
            assert payload == {"organizationId": "org"}
            result = {
                "channels": [
                    {
                        "id": s,
                        "name": "Test " + s,
                        "service": s,
                        "type": self.channel_type if s == "instagram" else "profile",
                        "isDisconnected": False,
                        "isLocked": False,
                        "isQueuePaused": False,
                    }
                    for s in ("instagram", "linkedin", "other")
                ]
            }
        elif operation == buffer.CREATE:
            self.created.append(payload)
            if self.failure == "timeout":
                raise httpx.ReadTimeout("simulated lost confirmation")
            if self.failure == "reject":
                return httpx.Response(
                    200,
                    json={"data": {"createPost": {"__typename": "InvalidInputError", "message": "rejected"}}},
                )
            status = "draft" if payload["saveToDraft"] else "sending"
            result = {
                "createPost": {
                    "post": {
                        "id": "remote-id",
                        "channelId": payload["channelId"],
                        "schedulingType": "automatic",
                        "status": status,
                        "externalLink": None,
                    }
                }
            }
        elif operation == buffer.STATUS:
            assert payload == {"id": "remote-id"}
            result = {
                "post": {
                    "id": "remote-id",
                    "channelId": self.created[-1]["channelId"],
                    "status": "sent",
                    "schedulingType": "automatic",
                    "externalLink": "https://www.instagram.com/p/example",
                }
            }
        else:
            raise AssertionError(operation)
        return httpx.Response(200, json={"data": result})


class PublisherTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module, key, value in [
            (pub, "STORE", root),
            (pub, "TOKEN", root / "secret"),
            (pub, "OUTBOX", root / "out.sqlite3"),
            (pub, "CHANNELS", None),
            (ledger, "DB", root / "reviews.sqlite3"),
            (ledger, "RUNS", root / "runs"),
            (media, "ORIGINAL", root / "source"),
        ]:
            self.enterContext(patch.object(module, key, value))
        self.enterContext(patch.dict(os.environ, BUFFER_API_KEY="test-only"))
        ledger.init()
        self.run_id = "otr-123456789abc"
        (ledger.RUNS / self.run_id).mkdir(parents=True)
        media.ORIGINAL.mkdir()
        keys = ["film", "poster", "post", "story", "late", "site", "square"]
        j = {
            "id": self.run_id,
            "created": 1,
            "status": "done",
            "assets": keys,
            "brief": "Remove cold claims",
            "plan": {"poster": {}, "square": {}},
            "receipts": {"poster": {}},
            "verified_files": {},
        }
        for k in keys:
            path = media.original_path(k)
            path.write_bytes(b"original")
            if k == "poster":
                path = ledger.path_for(self.run_id, path.name)
                path.write_bytes(b"revised")
            j["verified_files"][k] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.job = j
        with closing(sqlite3.connect(ledger.DB)) as db, db:
            db.execute("INSERT INTO jobs VALUES (?,?)", (self.run_id, json.dumps(j)))
        self.stub = BufferStub()
        self.enterContext(
            patch.object(
                buffer, "connect", partial(buffer.connect, transport=httpx.MockTransport(self.stub.answer))
            )
        )
        self.client = self.enterContext(TestClient(pub.app, headers={"X-Publisher": "1"}))
        self.assertEqual(len(self.client.post("/api/connection", json={}).json()["channels"]), 2)

    def post(self, key="poster", service="instagram", mode="live"):
        return {
            "run": self.run_id,
            "asset": key,
            "sha": self.job["verified_files"][key],
            "network": service,
            "channel": service,
            "caption": "" if key == "story" else "Hello",
            "mode": mode,
        }

    def preview(self, **overrides):
        body = self.post(**overrides)
        response = self.client.post("/api/preview", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return {**body, "approval": response.json()["approval"]}

    def send(self, body):
        return self.client.post("/api/send", json=body)

    def test_only_verified_material_and_same_origin(self):
        self.assertEqual(self.client.get("/api/campaigns").json()[0]["id"], self.run_id)
        data = self.client.get("/api/campaigns/" + self.run_id).json()
        self.assertEqual({a["key"] for a in data["assets"]}, {"film", "post", "poster", "story"})
        for bad in ("square", "site", "late"):
            self.assertEqual(self.client.get("/media/" + self.run_id + "/" + bad).status_code, 409)
        self.assertEqual(self.client.get("/media/" + self.run_id + "/poster").content, b"revised")
        self.assertEqual(
            self.client.get("/api/connection", headers={"Origin": "https://other.test"}).status_code, 403
        )
        self.assertEqual(self.client.get("/api/connection", headers={"X-Publisher": "0"}).status_code, 403)
        self.assertNotIn("test-only", self.client.get("/api/connection").text)
        with ledger.edit(self.run_id) as j:
            j["status"] = "review"
        self.assertEqual(self.client.get("/api/campaigns").json(), [])

    def test_approved_post_and_recheck(self):
        body = self.preview()
        self.assertFalse(self.stub.uploads)
        self.assertEqual(self.send({**body, "caption": "Changed"}).status_code, 409)
        self.assertEqual(self.send({**body, "mode": "draft"}).status_code, 409)
        self.assertFalse(self.stub.uploads)
        receipt = self.send(body).json()
        self.assertEqual(receipt["status"], "sending")
        self.assertEqual(self.stub.uploads, [b"revised"])
        self.assertEqual(self.stub.created[0]["metadata"]["instagram"]["type"], "post")
        self.assertEqual(self.stub.created[0]["mode"], "shareNow")
        self.assertEqual(self.send(body).status_code, 409)
        fresh = self.client.post("/api/deliveries/" + receipt["fingerprint"] + "/refresh", json={}).json()
        self.assertEqual(fresh["status"], "sent")
        self.assertTrue(fresh["url"].startswith("https://www.instagram.com/"))
        self.assertEqual(len(self.stub.created), 1)

    def test_instagram_reel_and_story(self):
        for key, typ in [("film", "reel"), ("story", "story")]:
            self.assertEqual(self.send(self.preview(key=key)).status_code, 200)
            payload = self.stub.created[-1]
            self.assertEqual(payload["metadata"]["instagram"]["type"], typ)
            self.assertIn("video" if key == "film" else "image", payload["assets"][0])

    def test_linkedin_text_draft_and_video(self):
        self.assertEqual(
            self.send(self.preview(key="post", service="linkedin", mode="draft")).json()["status"], "draft"
        )
        self.assertEqual(self.stub.uploads, [])
        self.assertTrue(self.stub.created[-1]["saveToDraft"])
        self.assertEqual(self.stub.created[-1]["mode"], "addToQueue")
        self.assertEqual(self.send(self.preview(key="film", service="linkedin")).status_code, 200)
        self.assertNotIn("metadata", self.stub.created[-1])
        self.assertEqual(self.stub.created[-1]["assets"], [{"video": {"id": "media-id"}}])

    def test_changed_file_and_account_blocked(self):
        body = self.preview()
        self.stub.channel_type = "profile"
        self.assertEqual(self.send(body).status_code, 409)
        self.stub.channel_type = "business"
        ledger.path_for(self.run_id, "poster.png").write_bytes(b"changed")
        self.assertEqual(self.send(body).status_code, 409)
        self.assertFalse(self.stub.created)
        self.assertFalse(self.stub.uploads)

    def test_unknown_outcome_no_repeat(self):
        body = self.preview()
        self.stub.failure = "timeout"
        self.assertEqual(self.send(body).json()["status"], "unconfirmed")
        self.assertEqual(self.send(body).status_code, 409)
        self.assertEqual(len(self.stub.created), 1)
        self.assertEqual(self.client.get("/api/deliveries").json()[0]["status"], "unconfirmed")

    def test_rejected_can_retry_after_review(self):
        self.stub.failure = "reject"
        self.assertEqual(self.send(self.preview()).status_code, 422)
        self.stub.failure = None
        self.assertEqual(self.send(self.preview()).json()["status"], "sending")

    @unittest.skipUnless(os.name == "nt", "Windows credential storage")
    def test_local_connect_and_disconnect(self):
        with patch.dict(os.environ, BUFFER_API_KEY=""):
            result = self.client.post("/api/connection", json={"key": "test-only"})
            self.assertEqual(result.status_code, 200)
            self.assertTrue(result.json()["configured"])
            self.assertNotIn("test-only", result.text)
            self.assertNotIn(b"test-only", pub.TOKEN.read_bytes())
            self.assertEqual(pub.get_key(), "test-only")
            self.assertFalse(self.client.delete("/api/connection").json()["configured"])
            self.assertFalse(pub.TOKEN.exists())

    def test_missing_credentials(self):
        with patch.dict(os.environ, BUFFER_API_KEY=""):
            self.assertFalse(self.client.get("/api/connection").json()["configured"])
            self.assertEqual(self.send(self.preview()).status_code, 409)
            self.assertFalse(self.stub.created)
