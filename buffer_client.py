"""Small server-side adapter for Buffer channels, asset uploads and post delivery."""

import base64
from contextlib import contextmanager

import httpx

ACCOUNT = "query Workspace { account { organizations { id name } } }"
CHANNELS = """
query Destinations($input: ChannelsInput!) {
  channels(input: $input) {
    id name service type isDisconnected isLocked isQueuePaused
  }
}"""
CREATE = """
mutation Publish($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id channelId status schedulingType externalLink } }
    ... on MutationError { message }
  }
}"""
STATUS = """
query Delivery($input: PostInput!) {
  post(input: $input) { id channelId status schedulingType externalLink }
}"""


class BufferError(Exception):
    """Safe to display. Never relay provider bodies, secrets or headers."""


class Rejected(BufferError):
    """Buffer explicitly rejected the create request without creating a post."""


@contextmanager
def connect(key, *, transport=None):
    with httpx.Client(
        headers={"Authorization": "Bearer " + key},
        timeout=httpx.Timeout(80, connect=8),
        trust_env=False,
        follow_redirects=False,
        transport=transport,
    ) as client:
        yield client


def request(client, url, **kwargs):
    try:
        response = client.post(url, **kwargs)
        if response.status_code in (401, 403):
            raise Rejected("Buffer denied access. Check your API key, scopes and channel permissions.")
        if response.status_code == 429:
            raise Rejected("Buffer's request limit has been reached. Try again later.")
        if response.status_code == 413:
            raise Rejected("This file exceeds Buffer's upload limit.")
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BufferError("Buffer did not return a usable response.") from exc
    if not isinstance(data, dict):
        raise BufferError("Unexpected response from Buffer.")
    return data


def graphql(client, query, fields=None):
    variables = {} if fields is None else {"input": fields}
    result = request(client, "https://api.buffer.com", json={"query": query, "variables": variables})
    if result.get("errors") or not isinstance(result.get("data"), dict):
        raise BufferError("Buffer could not complete the request. Check the API permissions and connection.")
    return result["data"]


def destinations(client):
    result = []
    for org in graphql(client, ACCOUNT)["account"]["organizations"]:
        for ch in graphql(client, CHANNELS, {"organizationId": org["id"]})["channels"]:
            if ch["service"] not in ("instagram", "linkedin"):
                continue
            reason = ""
            if ch["isDisconnected"] or ch["isLocked"]:
                reason = "Reconnect or unlock this channel in Buffer."
            elif ch["service"] == "instagram" and ch["type"] == "profile":
                reason = "Switch Instagram to a Business or Creator account for automatic posting."
            elif ch["isQueuePaused"]:
                reason = "Resume this channel's queue in Buffer before publishing."
            result.append(
                {
                    "id": ch["id"],
                    "org": org["id"],
                    "workspace": org["name"],
                    "name": ch["name"],
                    "service": ch["service"],
                    "type": ch["type"],
                    "reason": reason,
                }
            )
    return result


def upload(client, org, filename, content):
    def enc(value):
        return base64.b64encode(value.encode()).decode("ascii")

    asset = request(
        client,
        "https://uploads.buffer.com/uploads",
        content=content,
        headers={
            "Tus-Resumable": "1.0.0",
            "Content-Type": "application/offset+octet-stream",
            "Upload-Length": str(len(content)),
            "Upload-Metadata": f"filename {enc(filename)},organizationId {enc(org)}",
        },
    )
    if asset.get("status") != "ready" or not asset.get("id"):
        raise BufferError("Buffer did not finish processing the media. No post was requested.")
    return asset["id"]


def create(client, channel, kind, text, asset_id, draft):
    fields = {
        "channelId": channel["id"],
        "text": text,
        "schedulingType": "automatic",
        "mode": "addToQueue" if draft else "shareNow",
        "saveToDraft": draft,
        "needsApproval": False,
        "aiAssisted": True,
        "assets": [],
    }
    if asset_id:
        fields["assets"] = [{"video" if kind == "video" else "image": {"id": asset_id}}]
    if channel["service"] == "instagram":
        fields["metadata"] = {
            "instagram": {
                "type": {"video": "reel", "image": "post", "story": "story"}[kind],
                "shouldShareToFeed": kind != "story",
                "isAiGenerated": True,
            }
        }
    result = graphql(client, CREATE, fields)["createPost"]
    if not result.get("post"):
        if result.get("message"):
            code = result.get("__typename", "MutationError")
            if not isinstance(code, str) or not code.isidentifier() or len(code) > 64:
                code = "MutationError"
            raise Rejected(f"Buffer rejected this post ({code}). Check your account, format and caption.")
        raise BufferError("Buffer did not confirm a post ID.")
    return result["post"]


def status(client, post_id):
    return graphql(client, STATUS, {"id": post_id})["post"]
