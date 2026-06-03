"""Fetch CSS Weekly issues and render source-oriented Markdown."""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urljoin, urlparse
from urllib.request import ProxyHandler, Request, build_opener, urlopen

DEFAULT_FEED_URL = "https://feedpress.me/cssweekly"
DEFAULT_ARCHIVE_URL = "https://css-weekly.com/archives"
DEFAULT_OUTPUT_DIR = Path("newsletters/css-weekly/weekly")
DEFAULT_USER_AGENT = "css-weekly-md/0.1 (+https://css-weekly.com/)"
BASE_URL = "https://css-weekly.com/"
VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}encoded"


@dataclass(frozen=True)
class IssueSource:
    title: str
    url: str
    description: str = ""
    author: str = ""
    published_at: datetime | None = None
    image_url: str | None = None
    issue_number: str = ""
    content_html: str = ""

    @property
    def slug_date(self) -> str:
        if self.published_at:
            return self.published_at.date().isoformat()
        raise ValueError(f"Cannot derive issue date from URL: {self.url}")


@dataclass
class ContentItem:
    kind: str
    text: str = ""
    url: str = ""
    language: str = ""


@dataclass
class Section:
    title: str
    items: list[ContentItem] = field(default_factory=list)
    level: int = 2


@dataclass
class ParsedArticle:
    title: str = ""
    description: str = ""
    author: str = ""
    published_at: datetime | None = None
    image_url: str | None = None
    issue_number: str = ""
    sections: list[Section] = field(default_factory=list)


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.times: list[datetime] = []
        self._title_parts: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = _attrs_dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = attrs_dict.get("property") or attrs_dict.get("name")
            content = attrs_dict.get("content")
            if key and content:
                self.meta[key] = content
        elif tag == "time":
            value = attrs_dict.get("datetime") or attrs_dict.get("dateTime")
            parsed = _parse_iso_datetime(value or "")
            if parsed:
                self.times.append(parsed)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)

    @property
    def title(self) -> str:
        return _normalize_inline("".join(self._title_parts))


class _ArchiveParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.issues: list[IssueSource] = []
        self.total_pages = 0
        self.current_page = 0
        self._pending: dict[str, str] | None = None
        self._capture = ""
        self._parts: list[str] = []
        self._script_depth = 0
        self._script_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = _attrs_dict(attrs)
        if tag == "script":
            self._script_depth = 1
            self._script_parts = []
            return
        if tag == "a":
            href = attrs_dict.get("href", "")
            match = re.search(r"/issue-(\d+)$", href)
            if match:
                issue_number = match.group(1)
                if not self._pending or self._pending["issue_number"] != issue_number:
                    self.finish_pending()
                    self._pending = {
                        "issue_number": issue_number,
                        "url": urljoin(BASE_URL, href),
                        "title": f"Issue #{issue_number}",
                        "date": "",
                        "description": "",
                    }
                self._capture = "anchor"
                self._parts = []
                return
        if self._pending and tag == "time":
            self._pending["date"] = attrs_dict.get("datetime") or attrs_dict.get("dateTime", "")
            self._capture = "time"
            self._parts = []
            return
        if self._pending and tag == "p" and not self._pending.get("description"):
            self._capture = "description"
            self._parts = []

    def handle_endtag(self, tag: str) -> None:
        if self._script_depth:
            if tag == "script":
                self._parse_script_metadata("".join(self._script_parts))
                self._script_depth = 0
            return
        if not self._pending or not self._capture:
            return
        if tag == "a" and self._capture == "anchor":
            text = _normalize_inline("".join(self._parts))
            match = re.search(r"Issue\s+#?\s*(\d+)", text)
            if match and match.group(1) == self._pending["issue_number"]:
                self._pending["title"] = f"Issue #{match.group(1)}"
            self._capture = ""
            self._parts = []
        elif tag == "time" and self._capture == "time":
            text = _normalize_inline("".join(self._parts))
            if not self._pending.get("date"):
                self._pending["date"] = text
            self._capture = ""
            self._parts = []
        elif tag == "p" and self._capture == "description":
            text = _normalize_inline("".join(self._parts))
            if not self._pending.get("date") and _parse_date_label(text):
                self._pending["date"] = text
                self._capture = ""
                self._parts = []
            elif text:
                self._pending["description"] = text
                self._finish_issue()
            else:
                self._capture = ""
                self._parts = []

    def handle_data(self, data: str) -> None:
        if self._script_depth:
            self._script_parts.append(data)
        elif self._capture:
            self._parts.append(data)

    def _finish_issue(self) -> None:
        if not self._pending:
            return
        published_at = _parse_date_label(self._pending.get("date", ""))
        if published_at:
            self.issues.append(
                IssueSource(
                    title=self._pending["title"],
                    url=self._pending["url"],
                    description=self._pending.get("description", ""),
                    published_at=published_at,
                    issue_number=self._pending["issue_number"],
                )
            )
        self._pending = None
        self._capture = ""
        self._parts = []

    def _parse_script_metadata(self, text: str) -> None:
        total_match = re.search(r'\\?"totalPages\\?":(\d+)', text)
        current_match = re.search(r'\\?"currentPage\\?":(\d+)', text)
        if total_match:
            self.total_pages = int(total_match.group(1))
        if current_match:
            self.current_page = int(current_match.group(1))

    def finish_pending(self) -> None:
        self._finish_issue()


class _ArticleParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: list[Section] = []
        self._current_section: Section | None = None
        self._scope_depth = 0
        self._main_depth = 0
        self._found_newsletter_scope = False
        self._skip_depth = 0
        self._capture_kind = ""
        self._capture_tag = ""
        self._capture_parts: list[str] = []
        self._capture_url = ""
        self._inline_link_stack: list[str] = []
        self._list_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = _attrs_dict(attrs)
        classes = set(attrs_dict.get("class", "").split())
        if not self._enter_scope(tag, classes):
            return

        if self._skip_depth:
            if tag not in VOID_TAGS:
                self._skip_depth += 1
            return
        if tag in {"script", "style", "nav", "footer", "aside"}:
            self._skip_depth = 1
            return

        if tag in {"ul", "ol"}:
            self._list_stack.append(tag)
            return
        if tag == "br" and self._capture_kind:
            self._capture_parts.append("\n")
        elif tag == "h2":
            self._start_capture("section", tag)
        elif tag == "h3":
            self._start_capture("subheading", tag)
        elif tag == "p":
            self._start_capture("paragraph", tag)
        elif tag == "li":
            self._start_capture("ordered" if self._list_stack[-1:] == ["ol"] else "bullet", tag)
        elif tag == "blockquote":
            self._start_capture("quote", tag)
        elif tag == "pre":
            self._start_capture("code", tag)
        elif tag == "img":
            self._append_image(attrs_dict)
        elif tag == "a" and not self._capture_kind:
            href = urljoin(BASE_URL, attrs_dict.get("href", ""))
            if not _is_tag_url(href):
                self._start_capture("link", tag, url=href)
        elif self._capture_kind:
            self._handle_inline_start(tag, attrs_dict, classes)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        try:
            if self._scope_depth == 0 and self._main_depth == 0:
                return
            if self._skip_depth:
                self._skip_depth -= 1
                return
            if self._capture_kind and self._capture_kind != "code":
                self._handle_inline_end(tag)
            if self._capture_kind and tag == self._capture_tag:
                self._finish_capture()
            elif tag in {"ul", "ol"} and self._list_stack:
                self._list_stack.pop()
        finally:
            if tag not in VOID_TAGS:
                if self._scope_depth:
                    self._scope_depth -= 1
                elif self._main_depth:
                    self._main_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._scope_depth == 0 and self._main_depth == 0:
            return
        if self._skip_depth:
            return
        if self._capture_kind:
            self._capture_parts.append(data)

    def _enter_scope(self, tag: str, classes: set[str]) -> bool:
        if self._scope_depth:
            if tag not in VOID_TAGS:
                self._scope_depth += 1
            return True
        if self._found_newsletter_scope:
            return False
        if self._main_depth:
            if tag == "div" and "newsletter-content" in classes:
                self._found_newsletter_scope = True
                self._scope_depth = 1
                return False
            if tag not in VOID_TAGS:
                self._main_depth += 1
            return True
        if tag == "div" and "newsletter-content" in classes:
            self._found_newsletter_scope = True
            self._scope_depth = 1
            return False
        if tag == "main":
            self._main_depth = 1
            return False
        return False

    def _start_capture(self, kind: str, tag: str, url: str = "") -> None:
        if self._capture_kind:
            return
        self._capture_kind = kind
        self._capture_tag = tag
        self._capture_parts = []
        self._capture_url = url
        self._inline_link_stack = []

    def _finish_capture(self) -> None:
        kind = self._capture_kind
        text = "".join(self._capture_parts)
        url = self._capture_url
        self._capture_kind = ""
        self._capture_tag = ""
        self._capture_parts = []
        self._capture_url = ""
        self._inline_link_stack = []

        normalized = text.strip("\n") if kind == "code" else _normalize_inline(text)
        if not normalized or _is_noise_text(normalized):
            return

        if kind == "tag":
            self._tags_section().items.append(ContentItem(kind="tag", text=normalized, url=url))
            return
        if kind == "link":
            self._ensure_section().items.append(ContentItem(kind="link", text=normalized, url=url))
            return
        if kind == "section":
            self._current_section = Section(normalized)
            self.sections.append(self._current_section)
            return
        if kind == "subheading":
            self._ensure_section().items.append(ContentItem(kind="subheading", text=normalized))
            return
        self._ensure_section().items.append(ContentItem(kind=kind, text=normalized))

    def _ensure_section(self) -> Section:
        if self._current_section is None:
            self._current_section = Section("Overview")
            self.sections.append(self._current_section)
        return self._current_section

    def _tags_section(self) -> Section:
        for section in self.sections:
            if section.title == "Tags":
                self._current_section = section
                return section
        section = Section("Tags")
        self.sections.append(section)
        self._current_section = section
        return section

    def _append_image(self, attrs_dict: dict[str, str]) -> None:
        src = attrs_dict.get("src", "")
        if not src:
            return
        self._ensure_section().items.append(
            ContentItem(
                kind="image",
                text=_normalize_inline(attrs_dict.get("alt", "")),
                url=_normalize_image_url(src),
            )
        )

    def _handle_inline_start(
        self, tag: str, attrs_dict: dict[str, str], classes: set[str]
    ) -> None:
        if self._capture_kind == "code":
            return
        if tag == "a":
            self._capture_parts.append("[")
            self._inline_link_stack.append(urljoin(BASE_URL, attrs_dict.get("href", "")))
        elif tag in {"strong", "b"}:
            self._capture_parts.append("**")
        elif tag in {"em", "i", "cite"}:
            self._capture_parts.append("*")
        elif tag == "code":
            self._capture_parts.append("`")

    def _handle_inline_end(self, tag: str) -> None:
        if tag == "a" and self._inline_link_stack:
            href = self._inline_link_stack.pop()
            self._capture_parts.append(f"]({href})" if href else "]")
        elif tag in {"strong", "b"}:
            self._capture_parts.append("**")
        elif tag in {"em", "i", "cite"}:
            self._capture_parts.append("*")
        elif tag == "code":
            self._capture_parts.append("`")


def parse_feed(feed_xml: str) -> IssueSource:
    """Return the first CSS Weekly newsletter issue from the FeedPress feed."""
    issues = parse_feed_items(feed_xml)
    if not issues:
        raise ValueError("No CSS Weekly newsletter issue found in feed")
    return issues[0]


def parse_feed_items(feed_xml: str, year: int | None = None) -> list[IssueSource]:
    """Return every CSS Weekly newsletter issue visible in the FeedPress feed."""
    root = ET.fromstring(feed_xml)
    issues: list[IssueSource] = []
    for item in root.findall("./channel/item"):
        categories = [_xml_text(category) for category in item.findall("category")]
        guid = _xml_text(item, "guid")
        link = _xml_text(item, "link")
        url = guid if _is_issue_url(guid) else link
        if "Newsletter" not in categories or not _is_issue_url(url):
            continue

        issue_number = _issue_number_from_url(url)
        issue = IssueSource(
            title=_xml_text(item, "title") or f"Issue #{issue_number}",
            url=url,
            description=_xml_text(item, "description"),
            author=_xml_text(item, "author"),
            published_at=_parse_rfc2822_datetime(_xml_text(item, "pubDate")),
            image_url=_enclosure_url(item),
            issue_number=issue_number,
            content_html=_xml_raw_text(item, CONTENT_NS),
        )
        if year is None or _issue_year(issue) == year:
            issues.append(issue)
    return issues


def parse_archive_items(archive_html: str, year: int | None = None) -> list[IssueSource]:
    """Return issue links listed on one CSS Weekly archive page."""
    parser = _ArchiveParser()
    parser.feed(archive_html)
    parser.finish_pending()
    issues = parser.issues
    if year is not None:
        issues = [issue for issue in issues if _issue_year(issue) == year]
    return issues


def archive_total_pages(archive_html: str) -> int:
    parser = _ArchiveParser()
    parser.feed(archive_html)
    parser.finish_pending()
    return parser.total_pages or 1


def parse_article(html: str) -> ParsedArticle:
    meta_parser = _MetaParser()
    meta_parser.feed(html)
    meta = meta_parser.meta

    article_parser = _ArticleParser()
    article_parser.feed(html)
    sections = [section for section in article_parser.sections if section.items]

    title = meta.get("og:title") or meta.get("twitter:title") or meta_parser.title
    issue_number = _issue_number_from_text(title) or _issue_number_from_text(html)
    published_at = (
        _parse_iso_datetime(meta.get("article:published_time", ""))
        or (meta_parser.times[0] if meta_parser.times else None)
    )
    image_url = meta.get("og:image") or meta.get("twitter:image") or _first_image_url(sections)
    return ParsedArticle(
        title=_normalize_title(title, issue_number),
        description=meta.get("description") or meta.get("og:description") or meta.get("twitter:description") or "",
        author=meta.get("author") or "",
        published_at=published_at,
        image_url=image_url,
        issue_number=issue_number,
        sections=sections,
    )


def issue_from_article(url: str, article: ParsedArticle) -> IssueSource:
    issue_number = article.issue_number or _issue_number_from_url(url)
    return IssueSource(
        title=article.title or f"Issue #{issue_number}",
        url=url,
        description=article.description,
        author=article.author,
        published_at=article.published_at,
        image_url=article.image_url,
        issue_number=issue_number,
    )


def build_markdown(
    issue: IssueSource,
    article: ParsedArticle,
    fetched_at: datetime | None = None,
) -> str:
    fetched = fetched_at or datetime.now(timezone.utc)
    title = issue.title or article.title
    description = issue.description or article.description
    published = issue.published_at or article.published_at
    author = issue.author or article.author
    image_url = issue.image_url or article.image_url
    issue_number = issue.issue_number or article.issue_number

    lines: list[str] = [
        "---",
        f"title: {_yaml_scalar(title)}",
        f"url: {_yaml_scalar(issue.url)}",
    ]
    if issue_number:
        lines.append(f"issue_number: {_yaml_scalar(issue_number)}")
    lines.extend(
        [
            f"published_at: {_yaml_scalar(_isoformat(published))}",
            f"fetched_at: {_yaml_scalar(_isoformat(fetched))}",
            f"description: {_yaml_scalar(description)}",
        ]
    )
    if author:
        lines.append(f"author: {_yaml_scalar(author)}")
    if image_url:
        lines.append(f"image: {_yaml_scalar(image_url)}")
    lines.extend(["---", "", f"# {title}", ""])

    if description:
        lines.extend([f"> {description}", ""])
    for section in article.sections:
        lines.extend(_render_section(section))
    return "\n".join(lines).rstrip() + "\n"


def write_issue(
    output_dir: Path,
    issue: IssueSource,
    article: ParsedArticle,
    fetched_at: datetime | None = None,
    overwrite: bool = False,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{issue.slug_date}.md"
    if output_path.exists() and not overwrite:
        update_index(output_dir)
        return output_path
    output_path.write_text(build_markdown(issue, article, fetched_at), encoding="utf-8")
    update_index(output_dir)
    return output_path


def update_index(output_dir: Path, index_name: str = "README.md") -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for markdown_path in output_dir.glob("*.md"):
        if markdown_path.name == index_name:
            continue
        frontmatter = _read_frontmatter(markdown_path)
        if not frontmatter:
            continue
        entries.append(
            {
                "path": markdown_path,
                "date": markdown_path.stem,
                "title": frontmatter.get("title", markdown_path.stem),
                "url": frontmatter.get("url", ""),
                "published_at": frontmatter.get("published_at", ""),
                "description": frontmatter.get("description", ""),
            }
        )

    entries.sort(key=lambda item: (item["date"], item["published_at"]), reverse=True)
    lines = [
        "# CSS Weekly Archive",
        "",
        "Generated Markdown archive from CSS Weekly issue pages.",
        "",
    ]
    if entries:
        for entry in entries:
            description = f" - {entry['description']}" if entry["description"] else ""
            lines.append(
                f"- [{entry['date']} - {entry['title']}]({entry['path'].name}){description}"
            )
    else:
        lines.append("_No issues have been generated yet._")
    lines.append("")

    index_path = output_dir / index_name
    index_path.write_text("\n".join(lines), encoding="utf-8")
    return index_path


def fetch_text(url: str, user_agent: str = DEFAULT_USER_AGENT, timeout: int = 30) -> str:
    try:
        return _fetch_text_once(url, user_agent=user_agent, timeout=timeout)
    except URLError as error:
        if not _is_proxy_tunnel_forbidden(error):
            raise
        print(
            f"Default proxy rejected {url}; retrying without proxy.",
            file=sys.stderr,
        )
        return _fetch_text_once(
            url,
            user_agent=user_agent,
            timeout=timeout,
            ignore_proxy=True,
        )


def collect_issue(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    url: str = "",
    feed_url: str = DEFAULT_FEED_URL,
    fetched_at: datetime | None = None,
    user_agent: str = DEFAULT_USER_AGENT,
    overwrite: bool = False,
) -> Path:
    if url:
        article_html = fetch_text(url, user_agent=user_agent)
        article = parse_article(article_html)
        issue = issue_from_article(url, article)
    else:
        issue = parse_feed(fetch_text(feed_url, user_agent=user_agent))
        article = parse_article(fetch_text(issue.url, user_agent=user_agent))
    return write_issue(output_dir, issue, article, fetched_at=fetched_at, overwrite=overwrite)


def collect_feed_issues(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    feed_url: str = DEFAULT_FEED_URL,
    year: int | None = None,
    fetched_at: datetime | None = None,
    user_agent: str = DEFAULT_USER_AGENT,
    overwrite: bool = False,
) -> list[Path]:
    issues = parse_feed_items(fetch_text(feed_url, user_agent=user_agent), year=year)
    return _collect_issue_pages(
        issues=issues,
        output_dir=output_dir,
        fetched_at=fetched_at,
        user_agent=user_agent,
        overwrite=overwrite,
    )


def collect_archive_issues(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    archive_url: str = DEFAULT_ARCHIVE_URL,
    year: int | None = None,
    fetched_at: datetime | None = None,
    user_agent: str = DEFAULT_USER_AGENT,
    overwrite: bool = False,
    probe_missing: bool = True,
) -> list[Path]:
    issues = collect_archive_sources(
        archive_url=archive_url,
        year=year,
        user_agent=user_agent,
        probe_missing=probe_missing,
    )
    return _collect_issue_pages(
        issues=issues,
        output_dir=output_dir,
        fetched_at=fetched_at,
        user_agent=user_agent,
        overwrite=overwrite,
    )


def collect_archive_sources(
    archive_url: str = DEFAULT_ARCHIVE_URL,
    year: int | None = None,
    user_agent: str = DEFAULT_USER_AGENT,
    probe_missing: bool = True,
) -> list[IssueSource]:
    first_page_html = fetch_text(archive_url, user_agent=user_agent)
    total_pages = archive_total_pages(first_page_html)
    issues = parse_archive_items(first_page_html, year=year)
    for page_number in range(2, total_pages + 1):
        page_url = _archive_page_url(archive_url, page_number)
        issues.extend(parse_archive_items(fetch_text(page_url, user_agent=user_agent), year=year))

    deduped = _dedupe_issues(issues)
    if probe_missing:
        deduped.extend(
            _probe_missing_issues(
                issues=deduped,
                year=year,
                user_agent=user_agent,
            )
        )
    return _dedupe_issues(deduped)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch CSS Weekly and save issues as structured Markdown."
    )
    parser.add_argument(
        "--url",
        default="",
        help="Specific newsletter URL. If omitted, the latest FeedPress newsletter issue is used.",
    )
    parser.add_argument("--feed-url", default=DEFAULT_FEED_URL)
    parser.add_argument("--archive-url", default=DEFAULT_ARCHIVE_URL)
    parser.add_argument(
        "--all",
        action="store_true",
        help="Archive every CSS Weekly issue currently listed on the archive pages.",
    )
    parser.add_argument(
        "--year",
        type=int,
        default=None,
        help="When used with --all, archive only archive-listed issues from this year.",
    )
    parser.add_argument(
        "--no-probe-missing",
        action="store_true",
        help="Do not probe numeric issue gaps that are missing from the archive list.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Markdown output directory. Default: {DEFAULT_OUTPUT_DIR}",
    )
    parser.add_argument(
        "--fetched-at",
        default="",
        help="ISO timestamp override for reproducible output.",
    )
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing issue file instead of leaving it unchanged.",
    )
    args = parser.parse_args(argv)

    if args.url and args.all:
        parser.error("--url and --all cannot be used together")

    fetched_at = _parse_iso_datetime(args.fetched_at) if args.fetched_at else None
    if args.all:
        output_paths = collect_archive_issues(
            output_dir=args.output_dir,
            archive_url=args.archive_url,
            year=args.year,
            fetched_at=fetched_at,
            user_agent=args.user_agent,
            overwrite=args.force,
            probe_missing=not args.no_probe_missing,
        )
        for output_path in output_paths:
            print(output_path)
    else:
        output_path = collect_issue(
            output_dir=args.output_dir,
            url=args.url,
            feed_url=args.feed_url,
            fetched_at=fetched_at,
            user_agent=args.user_agent,
            overwrite=args.force,
        )
        print(output_path)
    return 0


def _collect_issue_pages(
    issues: list[IssueSource],
    output_dir: Path,
    fetched_at: datetime | None,
    user_agent: str,
    overwrite: bool,
) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    if not issues:
        update_index(output_dir)
        return []

    output_paths: list[Path] = []
    for issue in issues:
        output_path = output_dir / f"{issue.slug_date}.md"
        if output_path.exists() and not overwrite:
            output_paths.append(output_path)
            continue
        article = parse_article(fetch_text(issue.url, user_agent=user_agent))
        output_paths.append(
            write_issue(
                output_dir,
                _issue_with_article_defaults(issue, article),
                article,
                fetched_at=fetched_at,
                overwrite=overwrite,
            )
        )
    update_index(output_dir)
    return output_paths


def _probe_missing_issues(
    issues: list[IssueSource],
    year: int | None,
    user_agent: str,
) -> list[IssueSource]:
    numbers = sorted(int(issue.issue_number) for issue in issues if issue.issue_number)
    if not numbers:
        return []
    known = set(numbers)
    missing: list[IssueSource] = []
    for number in range(min(numbers), max(numbers) + 1):
        if number in known:
            continue
        url = urljoin(BASE_URL, f"issue-{number}")
        try:
            article = parse_article(fetch_text(url, user_agent=user_agent))
        except HTTPError as error:
            if error.code == 404:
                continue
            raise
        issue = issue_from_article(url, article)
        if year is None or _issue_year(issue) == year:
            missing.append(issue)
    return missing


def _dedupe_issues(issues: Iterable[IssueSource]) -> list[IssueSource]:
    deduped: dict[str, IssueSource] = {}
    for issue in issues:
        key = issue.issue_number or issue.url
        deduped.setdefault(key, issue)
    return list(deduped.values())


def _archive_page_url(archive_url: str, page_number: int) -> str:
    return f"{archive_url}?page={page_number}"


def _issue_with_article_defaults(issue: IssueSource, article: ParsedArticle) -> IssueSource:
    return IssueSource(
        title=issue.title or article.title,
        url=issue.url,
        description=issue.description or article.description,
        author=issue.author or article.author,
        published_at=issue.published_at or article.published_at,
        image_url=issue.image_url or article.image_url,
        issue_number=issue.issue_number or article.issue_number,
        content_html=issue.content_html,
    )


def _render_section(section: Section) -> list[str]:
    lines = [f"## {section.title}", ""]
    previous_was_list = False
    for item in section.items:
        if previous_was_list and item.kind not in {"bullet", "ordered", "tag"}:
            lines.append("")
        if item.kind == "subheading":
            lines.extend([f"### {item.text}", ""])
        elif item.kind == "paragraph":
            lines.extend([item.text, ""])
        elif item.kind == "bullet":
            lines.append(f"- {item.text}")
        elif item.kind == "ordered":
            lines.append(f"1. {item.text}")
        elif item.kind == "quote":
            lines.extend([f"> {item.text}", ""])
        elif item.kind == "code":
            lines.extend(["```", item.text, "```", ""])
        elif item.kind == "image":
            alt = item.text or "Image"
            lines.extend([f"![{alt}]({item.url})", ""])
        elif item.kind == "link":
            lines.extend([f"- [{item.text}]({item.url})", ""])
        elif item.kind == "tag":
            lines.append(f"- [{item.text}]({item.url})")
        previous_was_list = item.kind in {"bullet", "ordered", "tag"}
    if lines[-1] != "":
        lines.append("")
    return lines


def _normalize_image_url(src: str) -> str:
    parsed = urlparse(src)
    if parsed.path == "/_next/image":
        image_values = parse_qs(parsed.query).get("url", [])
        if image_values:
            src = unquote(image_values[0])
    return urljoin(BASE_URL, src)


def _is_noise_text(text: str) -> bool:
    plain = re.sub(r"\[[^\]]+\]\([^)]+\)", lambda match: match.group(0).split("]")[0][1:], text)
    return plain.strip().lower().startswith(("read more", "view details"))


def _attrs_dict(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
    return {key: value or "" for key, value in attrs}


def _normalize_inline(text: str) -> str:
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return text.strip()


def _normalize_title(title: str, issue_number: str) -> str:
    if issue_number:
        return f"Issue #{issue_number}"
    return title.removesuffix(" - CSS Weekly").strip()


def _is_issue_url(url: str) -> bool:
    return bool(re.search(r"https?://css-weekly\.com/issue-\d+$", url or ""))


def _is_tag_url(url: str) -> bool:
    return "css-weekly.com/blog?tag=" in (url or "")


def _issue_number_from_url(url: str) -> str:
    match = re.search(r"/issue-(\d+)$", url or "")
    return match.group(1) if match else ""


def _issue_number_from_text(text: str) -> str:
    match = re.search(r"Issue\s+#?\s*(\d+)", text or "")
    return match.group(1) if match else ""


def _issue_year(issue: IssueSource) -> int | None:
    return issue.published_at.year if issue.published_at else None


def _parse_rfc2822_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_iso_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_date_label(value: str) -> datetime | None:
    parsed = _parse_iso_datetime(value)
    if parsed:
        return parsed
    for fmt in ("%B %d, %Y", "%B %-d, %Y"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _isoformat(value: datetime | None) -> str:
    return value.isoformat() if value else ""


def _yaml_scalar(value: str) -> str:
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _xml_text(element: ET.Element, name: str | None = None) -> str:
    target = element.find(name) if name else element
    if target is None or target.text is None:
        return ""
    return target.text.strip()


def _xml_raw_text(element: ET.Element, name: str) -> str:
    target = element.find(name)
    if target is None or target.text is None:
        return ""
    return target.text


def _enclosure_url(item: ET.Element) -> str | None:
    enclosure = item.find("enclosure")
    if enclosure is None:
        return None
    return enclosure.attrib.get("url")


def _first_image_url(sections: list[Section]) -> str | None:
    for section in sections:
        for item in section.items:
            if item.kind == "image" and item.url:
                return item.url
    return None


def _read_frontmatter(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}
    frontmatter: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        frontmatter[key.strip()] = value.strip().strip('"')
    return frontmatter


def _fetch_text_once(
    url: str,
    user_agent: str,
    timeout: int,
    ignore_proxy: bool = False,
) -> str:
    request = Request(url, headers={"User-Agent": user_agent})
    if ignore_proxy:
        opener = build_opener(ProxyHandler({}))
        with opener.open(request, timeout=timeout) as response:
            return response.read().decode("utf-8")
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def _is_proxy_tunnel_forbidden(error: URLError) -> bool:
    reason = getattr(error, "reason", "")
    return "Tunnel connection failed: 403" in str(reason)


if __name__ == "__main__":
    raise SystemExit(main())
