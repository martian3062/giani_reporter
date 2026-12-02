"""Publish a local video file as an Instagram Reel (one-off / trial posts).

Uses Instagram's resumable upload, so the file needs no public URL:

1. POST /{ig-user-id}/media  media_type=REELS, upload_type=resumable  -> container id + upload uri
2. POST {uri} (rupload.facebook.com) with the file bytes
3. Poll the container until FINISHED, then POST /{ig-user-id}/media_publish

Reads META_* / INSTAGRAM_* from env/.env and signs every Graph call with
appsecret_proof via the app's own InstagramClient. This posts PUBLICLY.

    python scripts/instagram_test_post.py path/to/video.mp4 --caption "..."
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))


def load_env() -> None:
    for line in (ROOT / "env" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


async def publish(video: Path, caption: str) -> None:
    from newsroom_api.config import Settings
    from newsroom_api.instagram import InstagramClient, InstagramError

    settings = Settings.from_env()
    client = InstagramClient(settings)
    account = await client.account()
    print(f"account   @{account.get('username')} ({client.user_id})")

    created = await client._request(
        "POST", f"{client.user_id}/media",
        params={"media_type": "REELS", "upload_type": "resumable", "caption": caption, "share_to_feed": "true"},
    )
    container_id, upload_uri = created.get("id"), created.get("uri")
    if not container_id or not upload_uri:
        raise SystemExit(f"Instagram did not return an upload slot: {created}")
    print(f"container {container_id}")

    data = video.read_bytes()
    async with httpx.AsyncClient(timeout=300) as http:
        response = await http.post(
            upload_uri, content=data,
            headers={
                "Authorization": f"OAuth {settings.instagram_access_token.strip()}",
                "offset": "0",
                "file_size": str(len(data)),
            },
        )
    if response.status_code >= 400:
        raise SystemExit(f"upload failed: HTTP {response.status_code} {response.text[:300]}")
    print(f"uploaded  {len(data) / 1e6:.1f} MB")

    try:
        await client.wait_for_container(container_id)
    except InstagramError as exc:
        raise SystemExit(f"Instagram could not process the video: {exc}") from exc
    print("processed FINISHED")

    media_id = await client.publish(container_id)
    details = await client.media_details(media_id)
    print(f"published {media_id}")
    print(f"permalink {details.get('permalink')}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("video", type=Path)
    parser.add_argument("--caption", default="Pipeline test.")
    args = parser.parse_args()
    if not args.video.is_file():
        print(f"no such file: {args.video}")
        return 1
    load_env()
    asyncio.run(publish(args.video, args.caption))
    return 0


if __name__ == "__main__":
    sys.exit(main())
