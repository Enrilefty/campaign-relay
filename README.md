# Campaign Relay

Campaign Relay builds marketing campaigns and helps teams withdraw claims across video, audio, ads, email and landing pages. A reviewer approves the matches, then a worker rebuilds the affected video, audio, images and text. The ZIP contains revised files alongside unchanged originals.

What happens if the worker dies just after saving an edit? Diagrid resumes the workflow under the same run ID. The retried step checks a saved receipt and the file’s SHA-256 hash before deciding whether to render again. A partner ad that arrives during the interruption gets its own review.

**[Reproduce the interruption](#reproduce-the-interruption) · [Recorded results](#recorded-results) · [New product campaigns](#live-campaign)**

## Start

On the configured Windows laptop, double-click **start.cmd**. It reopens an existing editor or starts a new one. Keep Docker Desktop running for the local Nasiko stack. If that stack is stopped, start it with the commands below. The editor can run independently.

For a fresh checkout, use Python 3.12 in a virtual environment. The commands below assume an activated environment. First launch downloads checksum-pinned MiniLM weights and renders the originals. Voice recordings, source art, scripts, type and icons are included.

```sh
python -m pip install -r requirements.txt
python start.py
```

After startup, open [Client view](http://127.0.0.1:8140/) and [Presenter view](http://127.0.0.1:8140/?view=demo&follow=1&tab=trace) in separate tabs on the same computer. The editor listens on 127.0.0.1 only. In presenter view, use the gear to select **Local rehearsal** or connect a Diagrid application with workflow enabled. Use a dedicated application ID and a single worker. The setup form saves the four Dapr connection fields to the local app data directory, encrypted with DPAPI on Windows. The server also accepts the standard DAPR_APP_ID, DAPR_HTTP_ENDPOINT, DAPR_GRPC_ENDPOINT and DAPR_API_TOKEN environment variables. Keep credentials out of source control.

## Reproduce the interruption

1. Start with the supplied Glide campaign. The included files and **MiniLM · on device** let you try the review without an OpenAI key or the voice installer. In presenter settings, choose **Diagrid** for the durable workflow and save. The **Local rehearsal** option runs the same sequence using SQLite alone. Start the [Nasiko stack](#nasiko) first to collect a verified trace.
2. In the client tab, enter “Remove every claim that Glide makes teams 10× more productive.” Press **Scan campaign**. Review the flagged content. The feature email about ten integrations should stay clear.
3. In the presenter tab, keep **Following new runs** on. Copy the run ID from **Run trace**. Choose **Fail with 1 edit left** and approve the matches. The worker exits after saving the next-to-last edit and its receipt, before Diagrid receives confirmation. For a single edit, use **Fail after save**.
4. When **Worker interrupted** appears, press **Restart worker**. Compare the same run ID across two worker processes. Look for two attempts at the interrupted step, one export and a matching checksum. Optionally choose **Add partner ad** before the restart to see one new review of the incoming ad.
5. Return to **Campaign** and compare the film before and after. Download the ZIP. In **Run trace**, compare model calls, tool calls, tokens and exports. The UI identifies whether totals come from Nasiko or the local event log.

### Recorded results

In a separate live Diagrid rehearsal, the reviewer changed the request to “Remove references to our ten integrations.” The match count changed from five to two. The worker exited after saving the email. Nasiko verified 31 spans for run `otr-bc4b3104763a` across both processes.

| Measurement | Before restart | After restart |
| --- | ---: | ---: |
| MiniLM calls | 2 | 0 |
| Tool calls | 4 | 3 |
| Embedding input tokens | 1,344 | 0 |
| New exports | 2 | 0 |
| Saved exports reused | 0 | 1 |

The two scans covered different requests. The retry reused the email and delivered two revised files and four untouched originals. The table reports the local embedding model’s inputs. A run using a different model or a late ad will have different totals.

### Where recovery happens

- [worker.py](worker.py) registers the Dapr workflows with Diagrid. `cloud` checks for the original instance before scheduling. `orchestrate` waits for human decisions and schedules activities including `apply_edit` and `verify_exports`.
- [ledger.py](ledger.py) stores receipts, checksums, review versions and the event log in SQLite. [production.py](production.py) applies the same recovery pattern to `produce_asset` and its illustrative charge.
- [server.py](server.py) starts the worker as a separate process. [traces.py](traces.py) exports events to Nasiko and checks the returned trace against the receipts.

### Client and presenter views

The client sees the budget, assets, approvals and downloads. **My campaigns → Presenter view** adds worker controls, settings and traces for the same workflow. Both views use the same local server and permissions. Starting work in client view leaves failure simulation off.

Leave the presenter on **Following new runs** to switch automatically when a new product campaign or review starts. Opening a saved run from **Run history** pins it. Choose **Follow latest** to rejoin. Once production shows its progress, you can close the browser. Leave the computer awake and the server running. Reopen the client to see the finished draft or resume an interrupted job.

Before approving edits, choose **Pause & edit**. An active scan can finish while the workflow waits for your decision. The same browser remembers draft text and unchecked items per review version. **Resume review** keeps the matches. **Update & rescan** reviews the originals under the new request, clears previous choices and requires fresh approval. Closing the tab alone lets server work continue.

### Live campaign

#### Try a live change to the budget

1. From [New product](http://127.0.0.1:8140/?studio=1), enter an insulated water bottle, a 24-hour cooling promise, a 24-ounce capacity and an $85 demo budget. Leave the optional upfront failure switch off. Start generating eight assets.
2. In Presenter view, choose **Fail with 1 asset left** during generation. **Cancel failure** disarms it. After seven saves the worker exits with $70 recorded. **Stop now** instead interrupts the current operation immediately.
3. Click **Add asset · +$10** during the outage. The budget grows to $95 and the print poster joins the queue. **Restart worker**. The worker verifies the seventh receipt and finishes the two remaining assets. Check **Run trace** for one reused file, nine originals in total and $5 left.
4. **Add asset** also works during generation, on the finished draft and at **Awaiting approval**. Each click creates the next format from existing artwork and copy, up to 12 formats and $120. In review the workflow records a new event, scans only that file and returns to approval with the earlier results and selections intact. **New review** on a finished product keeps the old campaign intact and carries its budget forward. Changing the withdrawal request triggers a full rescan.
5. Scan and use **Fail with 1 edit left** to demonstrate a second interruption. You can arm this during scanning, before approval or during active edits. Choose **Add partner ad** while interrupted and restart. Compare **Restart 1 · Production** with **Restart 2 · Edits**. This presenter control simulates a reseller sending an existing ad for $0 in demo charges. You can also use it once at **Awaiting approval** for an immediate, single-file scan without any interruption. Save it for the outage if you want to show an ad arriving during downtime.

**New product** runs production and review within one Diagrid workflow. Give Astra a product and optional claim and protected detail. GPT Image renders new hero art. The renderer combines one image with narration, a soundtrack, type and motion across the campaign. In either view, the demo budget ranges from $10 to $120 in whole dollars, buying 1–12 assets at $10 each. The inputs are illustrative. Separate paid OpenAI calls use the server’s configured credentials. The production crash test stops after the next-to-last receipt, when at least two assets fit. The late reseller ad belongs to the review and carries no production fee. You can download originals before review and the revised ZIP afterwards.

Before generating new products, run `python setup_voice.py` and configure `OPENAI_API_KEY` on the server using the environment or an untracked `.env.local` file. Restart the server after configuration. The voice setup installs a separate Kokoro environment and checksum-verified weights for local narration. It is optional for the prepared 10× campaign. Choose **Generate campaign** to render a new Glide campaign from templates. Pick a multiplier from two to nine or give Astra a custom fictional product claim. A generated campaign has its own originals and review history. The partner ad is prepared with the other assets and enters the workflow only when added.

With a server-side OpenAI key configured, the microphone beside **Scan campaign** can record a withdrawal request for up to 15 seconds and send it to OpenAI for transcription. Review or type the request before scanning. The New product workflow traces generation and review. Legacy Glide generation and microphone transcription happen separately.

### Nasiko

With Git and Docker Desktop installed, run the following once or after stopping the stack.

```sh
python setup_nasiko.py
```

The first build downloads and compiles [Nasiko's open-source server](https://github.com/Nasiko-Labs/nasiko/tree/380e7a8296410cf4e31a5a77a2c72fac9573da7f). It can take several minutes and several GB. The isolated Compose project `otr-nasiko` exposes the UI/API on localhost port 8181, OTLP/HTTP on 14318 and Tempo on 13200. Nasiko handles observability. Its own container-deployment runtime is disabled using its simulated setting, with no Docker socket mounted. The real campaign worker runs on the laptop with Diagrid orchestration. To stop the observability stack, run `python setup_nasiko.py stop`.

The server streams completed events to the local collector over OTLP as the worker runs. Worker and root spans close at the end. The trace is reconciled with local receipts and the browser distinguishes local data, live Nasiko data and a verified final trace. One trace groups all worker generations. No prompt or media is included in these spans. The server opens a local Nasiko session and reads back its [trace](https://docs.nasiko.com/dashboard/sessions-and-traces) through `/api/observability/trace/{trace_id}`. It checks session identity, span count, model/tool calls, usage, receipts and writes. When these agree, **Run trace** uses Nasiko's totals and links the returned JSON. The timeline below is the original event log. If the collector is offline, the app labels the local totals and offers a retry. Production and editing totals are available separately for the two-stop demonstration.

## What the demo actually does

- **Campaign.** Glide is a fictional software brand with six prepared assets and one optional late ad. A simple natural-language request removes “10× faster”, “900% more productive” and equivalent promises while preserving an unrelated “10 integrations” email.
- **Review.** A CrewAI Flow uses local MiniLM similarity against example topics for the supplied scripts, scene copy and creative layers. The editable prompt works best with productivity, integrations or shared-workspace requests. It is a bounded classifier. Token counts are actual non-padding tokenizer inputs including reference examples. A second call reviews only the added asset.
- **Optional OpenAI review.** When a server-side key is configured, the model selector offers [GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra). It sends the request, segment IDs, copy, audio, ad images and one frame per film scene to the Responses API. This path uses model-reported input and output tokens and can incur API costs. Edits are deterministic renders from the original source layers in both modes.
- **Impact.** Relate traverses `Asset → Segment → Claim` to find the affected files. Ads that arrive before approval join the review, and the reviewer can deselect individual matches. If an ad arrives after approval, the worker checks it separately and applies the approved withdrawal only if it matches.
- **Recovery.** A Dapr workflow on Diagrid schedules review, waits for the human decision, edits the approved assets, checks additions and verifies output hashes. The web server owns a separate worker process. The scheduled interruption calls `os._exit(82)` after the atomic write and SQLite receipt commit, before the activity returns. The retried activity verifies SHA-256 and skips rendering. A kill before a receipt commits can require redoing an unfinished render. An unacknowledged model request can also run again.
- **Verification.** The worker checks review coverage, export receipts for the approved set and any matching late ad, SHA-256 hashes of the originals, and the bytes of each revised file against its receipt. Verified runs repeat the integrity check on ZIP download. The reviewer judges the actual copy.
- **Delivery.** FFmpeg renders a narrated motion graphic from stills, a WAV edit, and image templates. The archive includes the updated assets and unchanged originals. The intentionally broken duplicate cut uses a separate in-memory WAV copy. There is no publishing, arbitrary upload pipeline, or automatic recall of already distributed files.

The Windows data directory is `%LOCALAPPDATA%\OffTheRecord`. Elsewhere it defaults to `~/OffTheRecord`. Set `OTR_DATA` before launch to change it. The local database and original campaign sources must survive the worker crash. This prototype does not recover a lost disk.

## Tests

```sh
python setup_model.py
python -m unittest -v test_recovery
```

Tests include a 12-asset budget recovery using offline fixtures. They start isolated local worker processes, interrupt and resume them, verify exports and unchanged originals, check the retry counterexample and cancel a second run. For the live Diagrid and Nasiko test, use [the walkthrough](#reproduce-the-interruption).

## Credits

Created for Durable Agents Hack Day. Architecture references include the [event starter](https://github.com/jpadams/durable-agents-starter-repo), [Diagrid](https://www.diagrid.io/) and [Nasiko](https://github.com/Nasiko-Labs/nasiko). Original generated campaign artwork and synthetic vocal tracks (Kokoro) are included. Fonts and icons use [Inter](campaign/font.LICENSE) and [Lucide](web/lucide.LICENSE). The local semantic model is [MiniLM-L6-v2](https://huggingface.co/Xenova/all-MiniLM-L6-v2).
