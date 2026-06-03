# CSS Weekly Markdown Archive Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python CLI that archives CSS Weekly newsletter issues as source-oriented Markdown.

**Architecture:** Use the JavaScript Weekly sibling repo as the local pattern: discover issue URLs, fetch each canonical issue page, parse stable semantic HTML into sections, write `YYYY-MM-DD.md`, and maintain a newest-first index. CSS Weekly differs by using FeedPress for latest issue discovery and paginated `/archives` pages for full backfill.

**Tech Stack:** Python 3.11+, standard library only, `unittest`, GitHub Actions on `ubuntu-latest`.

---

### Task 1: Package Scaffold and Parser Contract Tests

**Files:**
- Create: `pyproject.toml`
- Create: `css_weekly_md/__init__.py`
- Create: `css_weekly_md/archive.py`
- Create: `tests/test_css_weekly.py`

- [ ] Write tests for FeedPress newsletter filtering, archive page parsing, issue page parsing, and Markdown rendering.
- [ ] Run `python3 -m unittest discover -s tests` and confirm it fails because `css_weekly_md` does not exist.
- [ ] Add the minimal package scaffold and implementation to make the tests pass.
- [ ] Re-run the targeted tests and confirm they pass.

### Task 2: Collection and Index Contract

**Files:**
- Modify: `css_weekly_md/archive.py`
- Modify: `tests/test_css_weekly.py`

- [ ] Write tests for `collect_feed_issues`, `collect_archive_issues`, missing issue number probing, skip-existing behavior, and README index generation.
- [ ] Run the tests and confirm the new collection tests fail.
- [ ] Implement fetch, collection, gap probing, write, and index helpers.
- [ ] Re-run the targeted tests and confirm they pass.

### Task 3: Documentation and Workflow

**Files:**
- Create: `README.md`
- Create: `.github/workflows/css-weekly.yml`
- Create: `tests/test_workflow_contract.py`

- [ ] Write workflow contract tests before creating the workflow.
- [ ] Run the workflow tests and confirm they fail because the workflow file is missing.
- [ ] Add README and workflow matching the project scope.
- [ ] Re-run all tests and confirm they pass.

### Task 4: Live Smoke

**Files:**
- Generated: `newsletters/css-weekly/weekly/*.md`

- [ ] Run a single live issue fetch for `https://css-weekly.com/issue-639` into a temporary output directory.
- [ ] Verify the generated Markdown includes frontmatter, `Headlines`, and `Articles & Tutorials`.
- [ ] Run the full unit suite once more.

