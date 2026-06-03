import textwrap
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from css_weekly_md.archive import (
    ContentItem,
    IssueSource,
    ParsedArticle,
    Section,
    build_markdown,
    collect_archive_issues,
    collect_feed_issues,
    parse_archive_items,
    parse_article,
    parse_feed,
    parse_feed_items,
)


class CSSWeeklyTests(unittest.TestCase):
    def test_markdown_renderer_separates_lists_from_following_paragraphs(self):
        rendered = build_markdown(
            IssueSource(
                title="Issue #639",
                url="https://css-weekly.com/issue-639",
                issue_number="639",
                published_at=datetime(2026, 4, 23, tzinfo=timezone.utc),
            ),
            ParsedArticle(
                sections=[
                    Section(
                        "What Have I Been up Tp",
                        items=[
                            ContentItem(
                                kind="bullet",
                                text="**[Build better Claude Code Playgrounds](https://youtu.be/example)**",
                            ),
                            ContentItem(
                                kind="paragraph",
                                text="Just as well, I’ve been much more active on LinkedIn lately.",
                            ),
                        ],
                    )
                ]
            ),
            fetched_at=datetime(2026, 6, 3, 1, 0, 0, tzinfo=timezone.utc),
        )

        self.assertIn(
            "- **[Build better Claude Code Playgrounds](https://youtu.be/example)**\n\n"
            "Just as well, I’ve been much more active on LinkedIn lately.",
            rendered,
        )

    def test_parse_feed_selects_latest_newsletter_item(self):
        feed_xml = textwrap.dedent(
            """\
            <?xml version="1.0" encoding="UTF-8"?>
            <rss xmlns:content="http://purl.org/rss/1.0/modules/content/">
              <channel>
                <title>CSS Weekly</title>
                <item>
                  <title>Single Prompt to Fully Functional Websites Using Mobirise AI</title>
                  <link>https://feedpress.me/link/24028/17349320/video</link>
                  <guid isPermaLink="true">https://css-weekly.com/videos/mobirise-ai</guid>
                  <pubDate>Tue, 26 May 2026 00:00:00 GMT</pubDate>
                  <category>Video</category>
                </item>
                <item>
                  <title>Issue #639</title>
                  <link>https://feedpress.me/link/24028/17324734/issue-639</link>
                  <guid isPermaLink="true">https://css-weekly.com/issue-639</guid>
                  <description>Learn how to use lazy loading without hurting web performance.</description>
                  <pubDate>Thu, 23 Apr 2026 00:00:00 GMT</pubDate>
                  <author>Zoran Jambor</author>
                  <enclosure url="https://css-weekly.com/issues/issue-639/images/hero.jpg" type="image/jpeg"/>
                  <category>Newsletter</category>
                  <content:encoded><![CDATA[
                    <h2>Headlines</h2>
                    <h3><a href="https://example.com/article">How to Use Lazy Loading</a></h3>
                    <p>Jakub explains lazy loading trade-offs.</p>
                  ]]></content:encoded>
                </item>
              </channel>
            </rss>
            """
        )

        issue = parse_feed(feed_xml)

        self.assertEqual(issue.title, "Issue #639")
        self.assertEqual(issue.url, "https://css-weekly.com/issue-639")
        self.assertEqual(issue.issue_number, "639")
        self.assertEqual(issue.slug_date, "2026-04-23")
        self.assertEqual(issue.author, "Zoran Jambor")
        self.assertEqual(issue.image_url, "https://css-weekly.com/issues/issue-639/images/hero.jpg")
        self.assertIn("How to Use Lazy Loading", issue.content_html)

    def test_parse_feed_items_filters_newsletters_by_year(self):
        feed_xml = textwrap.dedent(
            """\
            <rss>
              <channel>
                <item>
                  <title>Issue #639</title>
                  <guid isPermaLink="true">https://css-weekly.com/issue-639</guid>
                  <pubDate>Thu, 23 Apr 2026 00:00:00 GMT</pubDate>
                  <category>Newsletter</category>
                </item>
                <item>
                  <title>Issue #630</title>
                  <guid isPermaLink="true">https://css-weekly.com/issue-630</guid>
                  <pubDate>Wed, 03 Dec 2025 00:00:00 GMT</pubDate>
                  <category>Newsletter</category>
                </item>
                <item>
                  <title>CSS Video</title>
                  <guid isPermaLink="true">https://css-weekly.com/videos/css-video</guid>
                  <pubDate>Tue, 26 May 2026 00:00:00 GMT</pubDate>
                  <category>Video</category>
                </item>
              </channel>
            </rss>
            """
        )

        issues = parse_feed_items(feed_xml, year=2026)

        self.assertEqual([issue.issue_number for issue in issues], ["639"])
        self.assertEqual([issue.url for issue in issues], ["https://css-weekly.com/issue-639"])

    def test_parse_archive_items_reads_page_links_dates_and_metadata(self):
        archive_html = textwrap.dedent(
            """\
            <main>
              <a href="/issue-639">Issue #639</a>
              <time dateTime="2026-04-23">April 23, 2026</time>
              <p>Learn how to use lazy loading without hurting web performance.</p>
              <a href="/issue-638">Issue #638</a>
              <time datetime="2026-03-24">March 24, 2026</time>
              <p>Find out how to build masonry layouts.</p>
              <a href="/videos/not-newsletter">Issue #999</a>
            </main>
            """
        )

        issues = parse_archive_items(archive_html, year=2026)

        self.assertEqual([issue.issue_number for issue in issues], ["639", "638"])
        self.assertEqual(
            [issue.url for issue in issues],
            ["https://css-weekly.com/issue-639", "https://css-weekly.com/issue-638"],
        )
        self.assertEqual([issue.slug_date for issue in issues], ["2026-04-23", "2026-03-24"])
        self.assertEqual(
            issues[0].description,
            "Learn how to use lazy loading without hurting web performance.",
        )

    def test_parse_archive_items_handles_css_weekly_card_structure(self):
        archive_html = textwrap.dedent(
            """\
            <main>
              <div class="card">
                <a class="relative aspect" href="/issue-639">
                  <img alt="Issue #639 cover" src="/cover.jpg">
                </a>
                <div>
                  <h3><a href="/issue-639"><span>Issue #639</span></a></h3>
                  <p>April 23, 2026</p>
                  <p><span>Learn how to use lazy loading without hurting web performance.</span></p>
                  <a href="/issue-639"><span>Read Issue</span></a>
                </div>
              </div>
              <div class="card">
                <a class="relative aspect" href="/issue-638">
                  <img alt="Issue #638 cover" src="/cover-638.jpg">
                </a>
                <div>
                  <h3><a href="/issue-638"><span>Issue #638</span></a></h3>
                  <p>March 24, 2026</p>
                  <p><span>Learn how corner-shape property works.</span></p>
                </div>
              </div>
            </main>
            """
        )

        issues = parse_archive_items(archive_html, year=2026)

        self.assertEqual([issue.issue_number for issue in issues], ["639", "638"])
        self.assertEqual([issue.slug_date for issue in issues], ["2026-04-23", "2026-03-24"])
        self.assertEqual(
            issues[0].description,
            "Learn how to use lazy loading without hurting web performance.",
        )

    def test_article_parser_keeps_newsletter_sections_links_images_and_text(self):
        issue_html = textwrap.dedent(
            """\
            <html>
              <head>
                <title>Issue #639 - CSS Weekly</title>
                <meta name="description" content="Learn how to use lazy loading without hurting web performance.">
                <meta name="author" content="Zoran Jambor">
                <meta property="og:image" content="https://css-weekly.com/issues/issue-639/images/hero.jpg">
              </head>
              <body>
                <nav><a href="/archives">Archives</a></nav>
                <main>
                  <div class="newsletter-content">
                    <h1>Issue #639</h1>
                    <time dateTime="2026-04-23">April 23, 2026</time>
                    <p>Learn how to use lazy loading without hurting web performance.</p>
                    <section>
                      <h2><span>Headlines</span></h2>
                      <article>
                        <a href="https://example.com/lazy"><img src="/issues/issue-639/images/lazy.png" alt="How to Use Lazy Loading Without Hurting Web Performance"></a>
                        <h3><a href="https://example.com/lazy">How to Use Lazy Loading Without Hurting Web Performance</a></h3>
                        <p>Jakub explains when lazy loading improves performance, when it backfires, and how it impacts <code>LCP</code>.</p>
                        <p><a href="https://example.com/lazy">Read more -></a></p>
                      </article>
                    </section>
                    <section>
                      <h2>Articles &amp; Tutorials</h2>
                      <article>
                        <h3><a href="https://web.dev/dialog">dialog and popover: Baseline layered UI patterns</a></h3>
                        <p>David shows how to build UI patterns with dialog and popover.</p>
                      </article>
                    </section>
                    <section>
                      <h2>Until Next Week</h2>
                      <p>Happy coding,<br><a href="https://zoranjambor.com">Zoran Jambor</a></p>
                    </section>
                  </div>
                </main>
                <footer>Curated insights</footer>
              </body>
            </html>
            """
        )

        article = parse_article(issue_html)
        rendered = build_markdown(
            IssueSource(
                title="Issue #639",
                url="https://css-weekly.com/issue-639",
                issue_number="639",
                published_at=datetime(2026, 4, 23, tzinfo=timezone.utc),
            ),
            article,
            fetched_at=datetime(2026, 6, 3, 1, 0, 0, tzinfo=timezone.utc),
        )

        self.assertIn("issue_number: \"639\"", rendered)
        self.assertIn("published_at: \"2026-04-23T00:00:00+00:00\"", rendered)
        self.assertIn("![How to Use Lazy Loading Without Hurting Web Performance](https://css-weekly.com/issues/issue-639/images/lazy.png)", rendered)
        self.assertIn(
            "### [How to Use Lazy Loading Without Hurting Web Performance](https://example.com/lazy)",
            rendered,
        )
        self.assertIn("## Articles & Tutorials", rendered)
        self.assertIn("impacts `LCP`.", rendered)
        self.assertIn("[Zoran Jambor](https://zoranjambor.com)", rendered)
        self.assertNotIn("Archives", rendered)
        self.assertNotIn("Curated insights", rendered)
        self.assertNotIn("Read more", rendered)

    def test_article_parser_keeps_standalone_cta_links_without_blog_tags(self):
        issue_html = textwrap.dedent(
            """\
            <html>
              <head>
                <title>Issue #639 - CSS Weekly</title>
                <meta name="description" content="Learn how to use lazy loading without hurting web performance.">
              </head>
              <body>
                <main>
                  <div class="newsletter-content">
                    <div><a href="https://g0wkbq.short.gy/276vPQ">Sponsored by Crazy Egg</a></div>
                    <h1>Issue #639</h1>
                    <time dateTime="2026-04-23">April 23, 2026</time>
                    <section>
                      <h2>From Our Sponsor</h2>
                      <article>
                        <h3><a href="https://g0wkbq.short.gy/276vPQ">One CSS change broke checkout.</a></h3>
                        <p>Crazy Egg shows you if users actually click the button you centered.</p>
                        <div class="mt-1"><a href="https://g0wkbq.short.gy/276vPQ">Start your free 30-day Crazy Egg trial</a></div>
                      </article>
                    </section>
                    <section>
                      <h2>CSS Weekly on YouTube</h2>
                      <article>
                        <h3><a href="https://youtu.be/example">Frontend News #22</a></h3>
                        <p>Find out how to detect at-rule support in CSS.</p>
                        <div class="mt-1"><a href="https://youtu.be/example">Watch video</a></div>
                      </article>
                      <article>
                        <h3><a href="https://youtu.be/example-two">Frontend News #23</a></h3>
                        <p>Find out how to use container queries.</p>
                        <div class="mt-1"><a href="https://youtu.be/example-two">Watch video</a></div>
                      </article>
                    </section>
                    <section>
                      <h2>Tools</h2>
                      <article>
                        <h3><a href="https://chrome.dev/view-transitions-toolkit/">View Transitions Toolkit</a></h3>
                        <p>A collection of utility functions.</p>
                        <div class="mt-1"><a href="https://chrome.dev/view-transitions-toolkit/">Check it out</a></div>
                      </article>
                    </section>
                    <section>
                      <h2>Inspiration</h2>
                      <article>
                        <h3><a href="https://codepen.io/ivorjetski/pen/qEaRjBw">CodePen TV - 100% Pure CSS</a></h3>
                        <p>Ben Evans created another stunning piece of art in pure CSS.</p>
                        <div class="mt-1"><a href="https://codepen.io/ivorjetski/pen/qEaRjBw">Get inspired</a></div>
                      </article>
                    </section>
                    <div>
                      <a href="/blog?tag=claude%20code">claude code</a>
                      <a href="/blog?tag=lazy%20loading">lazy loading</a>
                    </div>
                  </div>
                </main>
              </body>
            </html>
            """
        )

        article = parse_article(issue_html)
        rendered = build_markdown(
            IssueSource(
                title="Issue #639",
                url="https://css-weekly.com/issue-639",
                issue_number="639",
                published_at=datetime(2026, 4, 23, tzinfo=timezone.utc),
            ),
            article,
            fetched_at=datetime(2026, 6, 3, 1, 0, 0, tzinfo=timezone.utc),
        )

        self.assertIn("[Sponsored by Crazy Egg](https://g0wkbq.short.gy/276vPQ)", rendered)
        self.assertIn("- [Start your free 30-day Crazy Egg trial](https://g0wkbq.short.gy/276vPQ)", rendered)
        self.assertIn("- [Watch video](https://youtu.be/example)", rendered)
        self.assertIn("- [Watch video](https://youtu.be/example)\n\n### [Frontend News #23]", rendered)
        self.assertIn("- [Check it out](https://chrome.dev/view-transitions-toolkit/)", rendered)
        self.assertIn("- [Get inspired](https://codepen.io/ivorjetski/pen/qEaRjBw)", rendered)
        self.assertNotIn("## Tags", rendered)
        self.assertNotIn("claude code", rendered)
        self.assertNotIn("lazy loading](https://css-weekly.com/blog?tag=lazy%20loading)", rendered)

    def test_article_parser_ignores_main_content_after_newsletter_scope(self):
        issue_html = textwrap.dedent(
            """\
            <html>
              <body>
                <main>
                  <div class="newsletter-content">
                    <h1>Issue #639</h1>
                    <time dateTime="2026-04-23">April 23, 2026</time>
                    <section>
                      <h2>Until Next Week</h2>
                      <p>Happy coding,<br><a href="https://zoranjambor.com">Zoran Jambor</a></p>
                    </section>
                    <div>
                      <a href="/blog?tag=lazy%20loading">lazy loading</a>
                    </div>
                  </div>
                  <section>
                    <h3><a href="https://g0wkbq.short.gy/276vPQ">One CSS change broke checkout.</a></h3>
                    <p>Sidebar advertisement outside the newsletter content.</p>
                    <a href="https://g0wkbq.short.gy/276vPQ">Start your free 30-day Crazy Egg trial</a>
                  </section>
                </main>
              </body>
            </html>
            """
        )

        article = parse_article(issue_html)
        rendered = build_markdown(
            IssueSource(
                title="Issue #639",
                url="https://css-weekly.com/issue-639",
                issue_number="639",
                published_at=datetime(2026, 4, 23, tzinfo=timezone.utc),
            ),
            article,
            fetched_at=datetime(2026, 6, 3, 1, 0, 0, tzinfo=timezone.utc),
        )

        self.assertIn("## Until Next Week", rendered)
        self.assertNotIn("## Tags", rendered)
        self.assertNotIn("Sidebar advertisement outside the newsletter content.", rendered)
        self.assertNotIn("Start your free 30-day Crazy Egg trial", rendered)

    def test_collect_feed_issues_fetches_canonical_issue_page(self):
        feed_xml = textwrap.dedent(
            """\
            <rss><channel>
              <item>
                <title>Issue #639</title>
                <guid isPermaLink="true">https://css-weekly.com/issue-639</guid>
                <pubDate>Thu, 23 Apr 2026 00:00:00 GMT</pubDate>
                <category>Newsletter</category>
                <content:encoded xmlns:content="http://purl.org/rss/1.0/modules/content/">Feed body only</content:encoded>
              </item>
            </channel></rss>
            """
        )
        issue_page = self._issue_page(639, "2026-04-23", "Canonical Issue Page Item")

        def fake_fetch(url: str, **kwargs):
            if url == "https://feedpress.me/cssweekly":
                return feed_xml
            if url == "https://css-weekly.com/issue-639":
                return issue_page
            raise AssertionError(f"unexpected fetch: {url}")

        with TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            with patch("css_weekly_md.archive.fetch_text", side_effect=fake_fetch):
                paths = collect_feed_issues(
                    output_dir=output_dir,
                    year=2026,
                    fetched_at=datetime(2026, 6, 3, 1, 0, 0, tzinfo=timezone.utc),
                )

            self.assertEqual([path.name for path in paths], ["2026-04-23.md"])
            rendered = (output_dir / "2026-04-23.md").read_text(encoding="utf-8")
            self.assertIn("Canonical Issue Page Item", rendered)
            self.assertNotIn("Feed body only", rendered)
            self.assertTrue((output_dir / "README.md").exists())

    def test_collect_archive_issues_paginates_and_probes_number_gaps(self):
        pages = {
            "https://css-weekly.com/archives": self._archive_page(
                [(639, "2026-04-23"), (637, "2026-03-05")],
                total_pages=2,
                current_page=1,
            ),
            "https://css-weekly.com/archives?page=2": self._archive_page(
                [(636, "2026-02-19")],
                total_pages=2,
                current_page=2,
            ),
            "https://css-weekly.com/issue-638": self._issue_page(
                638,
                "2026-03-24",
                "Gap Issue Item",
            ),
            "https://css-weekly.com/issue-639": self._issue_page(
                639,
                "2026-04-23",
                "Latest Issue Item",
            ),
            "https://css-weekly.com/issue-637": self._issue_page(
                637,
                "2026-03-05",
                "Listed Issue Item",
            ),
            "https://css-weekly.com/issue-636": self._issue_page(
                636,
                "2026-02-19",
                "Older Issue Item",
            ),
        }

        def fake_fetch(url: str, **kwargs):
            try:
                return pages[url]
            except KeyError as error:
                raise AssertionError(f"unexpected fetch: {url}") from error

        with TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            with patch("css_weekly_md.archive.fetch_text", side_effect=fake_fetch):
                paths = collect_archive_issues(
                    output_dir=output_dir,
                    year=2026,
                    fetched_at=datetime(2026, 6, 3, 1, 0, 0, tzinfo=timezone.utc),
                    probe_missing=True,
                )

            self.assertEqual(
                [path.name for path in paths],
                ["2026-04-23.md", "2026-03-05.md", "2026-02-19.md", "2026-03-24.md"],
            )
            self.assertIn(
                "Gap Issue Item",
                (output_dir / "2026-03-24.md").read_text(encoding="utf-8"),
            )
            index = (output_dir / "README.md").read_text(encoding="utf-8")
            self.assertIn("# CSS Weekly Archive", index)
            self.assertLess(index.index("2026-04-23"), index.index("2026-02-19"))

    def _archive_page(
        self,
        issues: list[tuple[int, str]],
        total_pages: int = 1,
        current_page: int = 1,
    ) -> str:
        rows = []
        for issue_number, iso_date in issues:
            label = datetime.fromisoformat(iso_date).strftime("%B %-d, %Y")
            rows.append(
                f"""
                <article>
                  <a href="/issue-{issue_number}">Issue #{issue_number}</a>
                  <time dateTime="{iso_date}">{label}</time>
                  <p>Description for issue {issue_number}.</p>
                </article>
                """
            )
        return (
            "<main>"
            + "\n".join(rows)
            + f'<script>self.__next_f.push(["archive",{{\\"totalPages\\":{total_pages},\\"currentPage\\":{current_page}}}])</script>'
            + "</main>"
        )

    def _issue_page(self, issue_number: int, iso_date: str, item_title: str) -> str:
        return textwrap.dedent(
            f"""\
            <html>
              <head>
                <title>Issue #{issue_number} - CSS Weekly</title>
                <meta name="description" content="Description for issue {issue_number}.">
                <meta name="author" content="Zoran Jambor">
              </head>
              <body>
                <main>
                  <div class="newsletter-content">
                    <h1>Issue #{issue_number}</h1>
                    <time dateTime="{iso_date}">{iso_date}</time>
                    <p>Description for issue {issue_number}.</p>
                    <section>
                      <h2>Headlines</h2>
                      <article>
                        <h3><a href="https://example.com/{issue_number}">{item_title}</a></h3>
                        <p>Article description for issue {issue_number}.</p>
                      </article>
                    </section>
                  </div>
                </main>
              </body>
            </html>
            """
        )


if __name__ == "__main__":
    unittest.main()
