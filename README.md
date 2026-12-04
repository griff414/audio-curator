# Audio Curator

A bot that finds interesting, relevant and trending podcasts and YouTube clips every
day and publishes them as a private podcast feed. You subscribe once in your podcast
app, and new picks show up in CarPlay like any other show.

## How it works

Every morning, GitHub Actions runs `python -m curator.main`:

1. **Gather** about 250 to 300 candidates published in the last few days from:
   - Apple Podcasts genre charts (News, Business, Marketing, Tech, Science…): what's trending
   - your favorite shows
   - podcast episode search and YouTube "this week" search for your topics
   - YouTube channels you follow
   - plus Google News and Hacker News headlines, so Claude knows what's in the news today
2. **Pick**: Claude reads your profile, the headlines and the candidates, then chooses
   the day's picks (plus backups), each with a one-line reason for choosing it.
3. **Publish**: podcast episodes link straight to the publisher's MP3. YouTube picks are
   downloaded as audio and uploaded to a GitHub Release. `docs/feed.xml` is updated
   and served by GitHub Pages.

Each episode's show notes start with **Why:**, Claude's reason for picking it.

## Setup (about 10 minutes)

1. **Create a GitHub repo** (for example `audio-curator`) and push this folder to it.
   The repo must be **public**: GitHub Pages and release downloads on private repos
   need sign-in, which podcast apps can't do. Nobody will find the feed unless you share
   the URL, but `config.yaml` and the feed are publicly readable, so keep personal
   details out of them.
2. **Add your Anthropic API key**: repo → Settings → Secrets and variables → Actions →
   New repository secret named `ANTHROPIC_API_KEY`. (Get a key at console.anthropic.com.)
3. **Turn on Pages**: Settings → Pages → Source: *Deploy from a branch* → `main` / `/docs`.
4. **Run it once**: Actions → *Daily audio picks* → *Run workflow*.
5. **Subscribe** to `https://<your-github-username>.github.io/<repo>/feed.xml`:
   - **Overcast**: + → Add URL
   - **Pocket Casts**: Discover → paste the URL in search
   - **Apple Podcasts** (Mac): File → Follow a Show by URL… (syncs to your iPhone)

## Add something yourself

Found a speech or episode you want to hear later? Send the link to the bot, and in about
two minutes it's in the feed. Manual adds skip Claude, so they're free.

It accepts YouTube (and most video sites: Vimeo, X, SoundCloud…), Apple Podcasts episode
links and direct `.mp3`/`.m4a` links.

- **Open an issue** in the repo with the link in the title. Anything else you write
  becomes the episode's note. The bot adds it and closes the issue. Only issues you open
  count. Issues on a public repo are public, so don't put anything personal in them.
- **One tap from the share sheet (iPhone):** make a Shortcut that receives URLs from the
  share sheet, URL-encodes the input, and opens
  `https://github.com/<you>/<repo>/issues/new?title=<encoded URL>`. Then tap
  *Submit* on GitHub.
- **Actions tab:** *Add to feed* → *Run workflow* → paste the link.
- **Locally:** `.venv/bin/python -m curator.add "<url>" --note "why"`.

## Tuning

Everything lives in [`config.yaml`](config.yaml): your profile in plain English,
picks per day, length limits, favorite shows, YouTube channels, search terms and chart
genres. The more specific the profile, the better the picks. Edit it on GitHub and the
next run uses it.

Cost: one Claude call per day with about 25k input tokens. On Opus 5.5 that's roughly
$0.10 a day; set `model: claude-sonnet-5-5` to cut that in half.

## Run locally

```bash
uv venv -p 3.12 .venv && uv pip install --python .venv -r requirements.txt
export ANTHROPIC_API_KEY=...
.venv/bin/python -m curator.main --dry-run   # print today's picks without changing anything
```

## Backup trigger from a Mac

GitHub's scheduler is unreliable and sometimes never fires for a repo. As a backup, a
launchd job on a Mac runs [`scripts/mac-trigger.sh`](scripts/mac-trigger.sh) at 5:00am and 1:07pm
local time. If the Mac is asleep then, the job runs when it wakes. The script uses the
Mac's `gh` sign-in to start the workflow with `only_once_a_day`, so the run does nothing
if that morning or afternoon batch is already in. The job lives in
`~/Library/LaunchAgents/com.audio-curator.trigger.plist` and logs to
`~/Library/Logs/audio-curator-trigger.log`. To remove it:
`launchctl bootout gui/$(id -u)/com.audio-curator.trigger` and delete the plist.

## Known limitation: YouTube blocking

YouTube sometimes blocks downloads from cloud servers ("Sign in to confirm you're not a
bot"). When that happens the bot skips the YouTube pick and uses a backup podcast pick,
so the feed still fills. If it happens a lot, export your YouTube cookies (Netscape
format, for example with the "Get cookies.txt LOCALLY" browser extension) and save the
file contents as a repo secret named `YT_COOKIES`. Ideally use a throwaway Google account.
