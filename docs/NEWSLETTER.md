# Nishkarsh: running the weekly newsletter

Nishkarsh is built from this database every week and goes out without anyone touching a laptop. The plan behind it
is in the research report "Nishkarsh weekly newsletter automation" (outside this repository). Code:
`country_data/newsletter/`; wording, sections and rows: `config/newsletter.toml`; the weekly job:
`.github/workflows/nishkarsh.yml`.

## What runs by itself

| When (UTC) | India time | What happens |
|---|---|---|
| Friday 20:17 | Saturday 01:47 | **Preview run.** Fetches the ~40 series the issue prints from their publishers, builds the issue, runs every check, and sends a preview to the owner only. |
| Saturday 02:47 | Saturday 08:17 | **Send run.** Does all of that again, reads any hold or note, then publishes the web edition at `jayeshluthra.com/nishkarsh/<date>/`, waits until the page answers, and sends the email through Kit. |

- **Fails closed.** A failed check, a missing web page or a send error stops the issue. The owner then gets an alert with a link to the run. The run keeps only the check results (`status.json`, `fetch.json`): runs of a public repository can be opened by anyone with a GitHub account, so the issue itself is not attached.
- **Dry runs until launch.** Until `go_live` in `config/newsletter.toml` (now 6 February 2027), the send run publishes nothing and sends only the owner's preview.
- **No double sends.** Before sending, the run checks Kit for a broadcast with the same subject, so a re-run never sends an issue twice.
- **Published issues never change.** An issue already on the site is never overwritten.

## The owner's weekly controls (GitHub app on the phone)

In this repository, open an issue:

- **`HOLD 2027-02-13`** stops that Saturday's issue.
- **`NOTE 2027-02-13`** adds an opening note to that issue. Write the note as the issue's text, up to 60 words. The note gets the same compliance check as the rest of the issue, and a note that fails the check is dropped with an alert.

Only open issues opened by the repository's owner count: closing a HOLD issue releases the hold. Anyone can open issues in a public repository, but a stranger's issue is ignored. A hold or note can only stop an issue or add the owner's words; neither can make an issue go out. On the Mac, the same note can sit in `data/newsletter/<date>/notes.toml` as `opening = "..."`.

Both are public, like the repository: a NOTE can be read before Saturday, and so can the run logs, which print the week's lead sentence.

## Languages

English is the source. Every other language comes from a file, `config/newsletter.<code>.toml`, that gives the same phrases in that language. The keys it needs are listed in `country_data/newsletter/i18n.py`. The phrases are whole sentences with slots such as `{level}` and `{date}`, so a translator can follow the language's own word order. Code fills in every figure and never translates one.

To add a language:

1. Have a native reviewer write or approve the file.
2. Add the language's code to `languages` in `config/newsletter.toml`.

From then on, each build makes the edition in `data/newsletter/<date>/<code>/` and checks three things:

- every phrase has a translation;
- the edition prints exactly the numbers the English edition prints;
- no English words are left, apart from names and the file's `latin_ok` list.

A language that fails a check is held, and English goes out regardless. Sending and publishing language editions (a Kit tag per language, and `/nishkarsh/<code>/<date>/`) is the next stage. The plan is in the research report "Nishkarsh multilingual editions".

## Set up once

Every step can wait: the weekly job skips whatever is not set up yet.

1. **Test the fetch on GitHub.** Go to Actions → "Nishkarsh weekly" → Run workflow with mode `probe`, and do it on two different days. Each series prints `ok` or the reason it failed. A 403 is recorded and the series is held back; it is never worked around.
2. **Set up the site.**
   - Create a public repository named `nishkarsh`, ticking "Add a README" so it has a `main` branch, and turn on Pages for it: deploy from the branch `main`, root folder. GitHub then serves it at `jayeshluthra.com/nishkarsh/`, because the domain is already set on the user site.
   - Make a deploy key on the Mac with `ssh-keygen -t ed25519 -f nishkarsh_deploy -N ""`.
   - Add `nishkarsh_deploy.pub` to the `nishkarsh` repository as a deploy key with write access.
   - Add the private key, `nishkarsh_deploy`, to this repository as the secret `NISHKARSH_DEPLOY_KEY`. Then delete both files from the Mac.
3. **Set up Kit.**
   - Create a free account. Make an API key and add it as the secret `KIT_API_KEY`.
   - Run the workflow with mode `draft`. A draft appears in Kit and nothing is sent; this is the test that the free plan's API works.
   - Optional: create an email template whose HTML is only `{{ message_content }}` and add its id as `KIT_TEMPLATE_ID`. With it, the issue is sent in its own design rather than inside Kit's default one.
   - Optional: tag yourself and add a `subscriber_filter` that picks only that tag, as JSON, in `KIT_PREVIEW_FILTER`. Previews and dry runs need it. Then run mode `draft` again and check in Kit that the draft's recipients are you alone: a filter of the wrong shape would send the Friday preview to every reader.
   - Send that draft to yourself from Kit once, to see how the issue looks inside Kit's default template when `KIT_TEMPLATE_ID` is not set.
4. **Authenticate the sender.**
   - Verify a sending domain in Kit, for example `mail.jayeshluthra.com`, by adding the SPF and DKIM records Kit shows at GoDaddy.
   - Add a DMARC TXT record at `_dmarc.jayeshluthra.com`: `v=DMARC1; p=none; rua=mailto:<a mailbox you read>`.
   - For the postal address Kit puts in every footer, use a PO box or a registered mailbox, never a home address.
5. **Set up the monitor and alerts.**
   - Create a free healthchecks.io check with the cron schedule `30 3 * * 6` (UTC; 09:00 IST Saturday) and a 3-hour grace period. Add its ping URL as `HEALTHCHECK_URL`.
   - Install the ntfy app, subscribe to a long random topic name, and add that name as `NTFY_TOPIC`.
6. **Open sign-ups.**
   - Build a Kit form or landing page with a short consent notice (what the email address is used for, and how to leave), and turn on double opt-in.
   - Put its URL in `subscribe_url` in `config/newsletter.toml`.
7. **Ask a securities lawyer** whether SEBI's 30-day price-data rule (circular of 8 May 2026) reaches currency, yield and commodity series. Do this before the first public send.
8. **Go live.** Three Saturday dry runs to the owner come first. After them, leave `go_live` as it is, or move it.

| Secret (Settings → Secrets and variables → Actions) | What it is |
|---|---|
| `NISHKARSH_DEPLOY_KEY` | private half of the deploy key that can write to the `nishkarsh` repository only |
| `KIT_API_KEY` | Kit API key |
| `KIT_TEMPLATE_ID` | optional: Kit template whose HTML is only `{{ message_content }}` |
| `KIT_PREVIEW_FILTER` | optional: Kit `subscriber_filter` JSON selecting only the owner |
| `HEALTHCHECK_URL` | healthchecks.io ping URL |
| `NTFY_TOPIC` | ntfy topic name for failure alerts |

## Keep it running

- **The 60-day rule.** GitHub turns off scheduled workflows in a public repository after 60 days without activity in it. Any commit to this repository counts; put a reminder in the calendar every 50 days.
- **When an alert comes.** Open the run link in it. The log says which check or step failed, and the built issue is attached to the run.
- **Reaching the data series.** If a publisher starts refusing GitHub's machines, the issue goes out without that series (the gate holds it back). Do not work around a refusal; the Mac can still build an issue by hand with `make newsletter`.

## By hand on the Mac

```bash
make newsletter                                                     # preview: data/newsletter/<Saturday>/
../venv/bin/python scripts/reports/newsletter.py fetch              # only the series the issue prints
../venv/bin/python scripts/reports/newsletter.py build              # links and images at the published URLs
../venv/bin/python scripts/reports/newsletter.py publish --site ../nishkarsh    # a clone of the site repository
KIT_API_KEY=... ../venv/bin/python scripts/reports/newsletter.py send --mode draft
```
