# css-weekly-md

Archive CSS Weekly newsletter issues as source-oriented Markdown.

## Scope

This project only does the following:

- Reads `https://feedpress.me/cssweekly` to find recent CSS Weekly newsletter issues.
- Filters FeedPress items to `category=Newsletter` and canonical `https://css-weekly.com/issue-N` GUIDs.
- Reads `https://css-weekly.com/archives` and paginated archive pages to discover issue URLs for `--all`.
- Probes numeric issue gaps after archive discovery, because the current archive omits some reachable year-in-review issues.
- Fetches each canonical issue page before rendering Markdown.
- Saves issue files under `newsletters/css-weekly/weekly/YYYY-MM-DD.md`.
- Maintains `newsletters/css-weekly/weekly/README.md` as a newest-first archive index.

It does not translate issues, publish downstream posts, or call model services.

## Local Usage

Fetch the latest newsletter issue discovered from the FeedPress feed:

```bash
python3 -m css_weekly_md.archive
```

Fetch every archive-listed issue. Existing files are skipped, so this is also the normal incremental command after the initial backfill:

```bash
python3 -m css_weekly_md.archive --all
```

Fetch every archive-listed 2026 issue:

```bash
python3 -m css_weekly_md.archive --all --year 2026
```

Fetch a specific issue:

```bash
python3 -m css_weekly_md.archive \
  --url https://css-weekly.com/issue-639
```

Existing issue files are left unchanged by default. Use `--force` when you intentionally want to regenerate an existing Markdown file.

## Tests

```bash
python3 -m unittest discover -s tests
```

## GitHub Actions

`.github/workflows/css-weekly.yml` is written for normal external GitHub Actions, not an internal or self-hosted runner.

- Runner: `ubuntu-latest`
- Network: public outbound internet from the GitHub-hosted runner
- Push trigger: archives every archive-listed CSS Weekly issue when pushed to `main`; existing files are skipped
- Schedule: every Tuesday at 13:45 UTC, using the same archive-listed incremental path
- Manual inputs: `newsletter_url` for one issue, or `archive_year` for archive-listed issues from a different year
- Secrets: none
- Commit scope: generated issue Markdown files and the archive index
