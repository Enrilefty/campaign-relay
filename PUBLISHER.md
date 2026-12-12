# Campaign Relay Publisher

This local companion reads completed Campaign Relay campaigns on your PC. It does not start a Diagrid worker, edit a campaign, change the hackathon app, or add controls to the shared guest link.

## Run on Windows

Open **Start Publisher.cmd** in this checkout. Visit [the publisher](http://127.0.0.1:8142/) and keep that command window running. You can also run `python publisher.py` in Campaign Relay's Python environment. The publisher binds to the loopback interface. Keep it private on your machine.

## Connect your Buffer account

1. In [Buffer Channels](https://publish.buffer.com/settings/channels), connect the Instagram or LinkedIn account you control. Use Instagram Business or Creator for automatic publishing. This publisher limits Instagram Stories to Business channels.
2. In [Buffer API settings](https://publish.buffer.com/settings/api), create a personal key with `account:read`, `posts:read`, `posts:write` and `assets:write`.
3. Select **Connect Buffer** in the publisher. Paste the key there, then choose **Connect Buffer** in the dialog. The app verifies channel access and encrypts the key using your Windows user account. **Buffer settings → Refresh channels** picks up changes. An alternative is the server environment variable `BUFFER_API_KEY`.
4. Choose a campaign, destination account and one creative. Review the final media and caption. Manually typed text does not go through the campaign's AI review. The preview is approximate, and network formatting and cropping can vary.
5. Start with **Save to drafts → Save draft**. That sends the selected content to Buffer as a draft. Publish that draft from Buffer when ready. For a new immediate post, choose **Review post → Publish now**. Confirm the account and exact content before sending.
6. Open **History → Check status** for the current Buffer status. A link appears if the network provides one. An accepted request can still fail later.

## Behavior and recovery

- Only completed exports with matching SHA-256 hashes are eligible. Revised files take precedence. A skipped flagged asset is excluded. Partner ads, website files, private email and audio-only files are excluded.
- Instagram supports one feed image, Reel or Story. LinkedIn supports text, one image or a video. The publisher uses Buffer's single-request uploads, capped at 10 MB for images and 100 MB for video. The launch film is landscape. Check its fit before posting a Reel.
- The app verifies the channel and file again at confirmation. It records a delivery intent in SQLite before requesting post creation. A repeated payload on the same channel is blocked across restarts and between draft and live modes. An explicit provider rejection permits a corrected retry.
- If confirmation is lost, **Delivery unconfirmed** means you must check Buffer and the destination account. The publisher will not retry a possibly successful post automatically. The local record cannot resolve a lost post ID by itself. An interrupted upload can leave unattached media in Buffer.
- The credential file and delivery database are under `%LOCALAPPDATA%\OffTheRecord\publisher` by default. Delivery history includes captions and account names. **Disconnect** removes the locally stored key. Revoke a key in Buffer to invalidate it. Remove an environment-provided key outside the app.
- Run `python -m unittest -v test_publisher` for isolated tests using a mock HTTP transport.

See Buffer's guides to [account access](https://developers.buffer.com/guides/getting-started.html), [media uploads](https://developers.buffer.com/guides/hosting-media.html), and [posts](https://developers.buffer.com/guides/posts-and-scheduling.html).
