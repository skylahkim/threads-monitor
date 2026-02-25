# threads-monitor

Monitor [Threads](https://www.threads.net/) profiles for new posts and get notified via Slack.

## How It Works

1. Fetches the Threads profile page using a mobile User-Agent (to get server-side rendered data).
2. Extracts post data from embedded `<script data-sjs>` JSON blobs.
3. Compares against previously seen post IDs stored in `state.json`.
4. Sends Slack notifications for new posts.

No API key or login is required — it parses publicly available profile pages.

## Quick Start — Local

```bash
git clone https://github.com/seoyeon6174/threads-monitor.git
cd threads-monitor
pip install -r requirements.txt
```

1. Edit `MONITOR_USERS` in `monitor_threads.py` to add the usernames you want to track.
2. Set the Slack webhook URL:
   ```bash
   export THREADS_SLACK_WEBHOOK="https://hooks.slack.com/services/YOUR/WEBHOOK/URL"
   ```
3. Run:
   ```bash
   python monitor_threads.py
   ```

## Quick Start — GitHub Actions

1. Fork this repository.
2. Go to **Settings → Secrets and variables → Actions** and add:
   - `THREADS_SLACK_WEBHOOK` — your Slack incoming webhook URL.
3. Edit `MONITOR_USERS` in `monitor_threads.py` with the usernames you want to monitor.
4. The workflow runs every 30 minutes automatically. You can also trigger it manually from the **Actions** tab.

## Configuration

### MONITOR_USERS

Edit the `MONITOR_USERS` list in `monitor_threads.py`:

```python
MONITOR_USERS = [
    "zuck",
    "openai",
]
```

### Environment Variables

| Variable                | Required | Description                |
| ----------------------- | -------- | -------------------------- |
| `THREADS_SLACK_WEBHOOK` | Yes      | Slack incoming webhook URL |

If `THREADS_SLACK_WEBHOOK` is not set, the monitor will print new posts to the console instead of sending Slack notifications.

## Content Filtering

Posts with fewer than 30 characters of text (after removing URLs) are excluded from notifications. This filters out posts that are just link shares or short numbering posts.

## State Management

The monitor tracks the last seen post ID per user in `state.json`. On GitHub Actions, this file is persisted between runs using the Actions cache.

On first run, only the most recent post per user triggers a notification (to prevent notification floods).

## Testing

```bash
pip install pytest
pytest test_monitor.py -v
```

## License

[MIT](LICENSE)
