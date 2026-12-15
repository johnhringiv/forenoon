import re

import lxml.html
import pytest
from lxml import etree

from app.extract import extract, sites

STORY = "Paragraph {} of the story, telling what happened at some length to the reader."


def paragraphs(n: int, start: int = 0) -> str:
    return "".join(f"<p>{STORY.format(i)}</p>" for i in range(start, start + n))


def test_a_sites_rules_are_read_from_its_file():
    rules = sites.parse(
        "# a comment\n\nstrip: //div[@class = 'ad']\nstrip_id_or_class: promo\nbody: //main\nnot_article: ^/video/\n"
    )
    assert len(rules.strip) == 2 and len(rules.body) == 1 and len(rules.not_article) == 1
    root = lxml.html.fromstring('<div><p class="big-promo">x</p><p id="promo-2">y</p><p>z</p></div>')
    assert len(rules.strip[1](root)) == 2


@pytest.mark.parametrize(
    "text",
    [
        "strip_text: Subscribe",
        "strip: //div[",
        "body:",
        "not_article: (",
        "strip_id_or_class: it's",
        "wrap_in(script): //div",
        "wrap_in(figure: //div",
        "caption: //p[",
    ],
)
def test_a_broken_rule_is_an_error(text):
    with pytest.raises((ValueError, etree.XPathError, re.error)):
        sites.parse(text)


def test_every_shipped_rules_file_reads():
    files = sorted(sites.SITES.glob("*.txt"))
    assert files
    for path in files:
        rules = sites.parse(path.read_text(encoding="utf-8"))
        assert rules.strip or rules.body or rules.not_article, path.name


def test_a_page_takes_its_hosts_rules_or_its_parent_domains():
    assert sites.rules_for("https://www.nytimes.com/2026/10/25/business/x.html").body
    assert sites.rules_for("https://cooking.nytimes.com/recipes/1").body  # a subdomain
    assert sites.rules_for("https://www.bbc.co.uk/news/videos/x").not_article
    assert sites.rules_for("https://example.com/post") == sites.Rules()
    assert sites.rules_for("https://notnytimes.com/a") == sites.Rules()
    assert sites.rules_for("http://[::1/x") == sites.Rules()  # an address that does not parse


def test_strip_drops_an_element_and_keeps_what_follows_it_or_only_a_text_node():
    rules = sites.parse(
        "strip: //span[@class = 'ad']\nstrip: //hr/following-sibling::text()[contains(., 'scraper load')]"
    )
    root = lxml.html.fromstring(
        '<div><p>Before <span class="ad">Buy now</span>after.</p><hr> The site is under high scraper load. <p>End.</p></div>'
    )
    sites.strip(root, rules)
    assert lxml.html.tostring(root, encoding="unicode") == "<div><p>Before  after.</p><hr><p>End.</p></div>"


def test_the_body_rule_gathers_its_boxes_without_the_text_between_them():
    rules = sites.parse("body: //section[@class = 'part']")
    page = lxml.html.fromstring(
        '<html><body><section class="part"><p>One.</p><section class="part"><p>Inner.</p></section></section>'
        'Page text.<aside>Menu</aside><section class="part"><p>Two.</p></section></body></html>'
    )
    box = sites.body(page, rules)
    assert lxml.html.tostring(box, encoding="unicode") == (
        '<div><section class="part"><p>One.</p><section class="part"><p>Inner.</p></section></section>'
        '<section class="part"><p>Two.</p></section></div>'
    )
    assert sites.body(page, sites.parse("body: //article")) is None


def test_a_page_a_site_rule_names_as_no_article_is_failed():
    result = extract("https://www.bbc.co.uk/news/videos/c8x23gegwz34o?at_medium=RSS", None, paragraphs(5))
    assert result.status == "failed" and result.reasons == ["not an article (site rule)"]
    assert extract("https://www.bbc.co.uk/news/articles/c8x23", None, paragraphs(5)).status != "failed"


def test_a_strip_rule_applies_to_the_feed_entry():
    feed = paragraphs(5) + '<p>Read the story on VTDigger here:  <a href="https://vtdigger.org/x/">A title</a>.</p>'
    result = extract("https://vtdigger.org/2026/10/30/x/", None, feed)
    assert result.method == "feed" and "Read the story" not in result.body.text_content()


def test_the_body_rule_keeps_a_paragraph_alone_in_its_own_column():
    column = '<div class="StoryBodyCompanionColumn"><div>{}</div></div>'
    lone = "<p>More recently, <a href='/a'>one</a> <a href='/b'>two</a> <a href='/c'>three</a> said so.</p>"
    page = (
        "<html><head><title>T</title></head><body><nav>" + "<a href='/s'>Section</a>" * 20 + "</nav>"
        '<article><section name="articleBody">'
        + column.format(paragraphs(6))
        + column.format(lone)
        + column.format(paragraphs(6, 6))
        + '<div id="story-ad-1-wrapper"><div id="story-ad-1-slug"><p>Advertisement</p></div></div>'
        "</section></article><footer>" + "<a href='/f'>Footer link</a>" * 20 + "</footer></body></html>"
    )
    result = extract("https://www.nytimes.com/2026/10/17/us/x.html", page, "")
    text = result.body.text_content()
    assert "More recently" in text and "Paragraph 11" in text
    assert "Advertisement" not in text and "Section" not in text and "Footer link" not in text


def test_a_body_rule_that_finds_too_little_leaves_the_pick_to_readability():
    page = (
        "<html><body><article>" + paragraphs(8) + '</article><section name="articleBody"><p>Two words.</p></section>'
        "</body></html>"
    )
    result = extract("https://www.nytimes.com/2026/10/17/us/x.html", page, "")
    assert "Paragraph 7" in result.body.text_content()


def test_a_strip_leaves_the_words_on_either_side_apart():
    rules = sites.parse("strip: //span[@class = 'label']")
    root = lxml.html.fromstring(
        '<div><p>On Sept. 28<span class="label">Credit...</span>Finbarr</p>'
        '<p><b>Photo</b><span class="label">x</span>by</p><p>End<span class="label">x</span>.</p>'
        '<p><span>On Sept. 28</span><span><span class="label">Credit...</span><span>Finbarr</span></span></p></div>'
    )
    sites.strip(root, rules)
    texts = [" ".join(p.text_content().split()) for p in root.iter("p")]
    assert texts == ["On Sept. 28 Finbarr", "Photo by", "End.", "On Sept. 28 Finbarr"]


def test_a_strip_never_drops_the_page_itself():
    root = lxml.html.fromstring('<html><body class="post single-promo"><p>The article.</p></body></html>')
    sites.strip(root, sites.parse("strip_id_or_class: promo"))
    assert root.text_content() == "The article."


def test_every_shipped_rule_selects_nodes():
    page = lxml.html.fromstring("<html><body><section><p>Text <span>x</span></p><hr>tail</section></body></html>")
    for path in sorted(sites.SITES.glob("*.txt")):
        rules = sites.parse(path.read_text(encoding="utf-8"))
        for xpath in (*rules.strip, *rules.body, *rules.caption, *(xpath for _, xpath in rules.wrap)):
            assert isinstance(xpath(page), list), (path.name, xpath.path)


def test_a_page_that_is_no_article_is_not_fetched():
    from app import pipeline
    from app.config import Source
    from app.sources import Item

    class NoFetch:
        def get(self, url):
            raise AssertionError("fetched")

    item = Item("1", "https://www.bbc.co.uk/news/videos/c8x", Source("BBC"), "T", "", None, paragraphs(5))
    result = pipeline._extract(item, NoFetch(), None)
    assert result.status == "failed" and result.reasons == ["not an article (site rule)"]


def test_a_borrowed_configs_other_directives_are_ignored():
    rules = sites.parse("title: //h1\ntest_url: https://x.example/a\nstrip: //aside\nreplace_string(<p>): x\n")
    assert len(rules.strip) == 1


def test_a_host_written_with_its_final_dot_takes_its_rules():
    assert sites.rules_for("https://www.nytimes.com./2026/10/25/x.html").body


def test_figures_keep_the_numbers_the_page_gives_them_after_a_rule_drops_some():
    from app.extract import MARK, MARK_N, structure
    from app.extract.base import MARK_OF

    chart = "<figure><svg>" + "<rect/>" * 30 + "</svg></figure>"
    page = f"<html><body><figure data-testid='VideoBlock'>video</figure><figure>ad</figure>{chart}</body></html>"
    rules = sites.parse("strip: //figure[@data-testid = 'VideoBlock']")
    html, _ = structure._lift(page, "https://www.example.com/a", whole_page=True, rules=rules)
    marked = lxml.html.fromstring(html).xpath(f"//p[@{MARK}]")
    assert [(p.get(MARK_N), p.get(MARK_OF)) for p in marked] == [("2", "3")]


def test_a_rules_file_that_does_not_read_leaves_its_site_to_the_general_rules(tmp_path, monkeypatch):
    (tmp_path / "broken.example.txt").write_text("strip: //div[\n", encoding="utf-8")
    monkeypatch.setattr(sites, "SITES", tmp_path)
    sites._load.cache_clear()
    try:
        assert sites.rules_for("https://broken.example/a") == sites.Rules()
    finally:
        sites._load.cache_clear()


def test_a_guardian_live_blog_keeps_each_posts_heading_without_its_furniture():
    post = (
        '<article id="block-{n}" class="block"><header><div><a href="#block-{n}"><span>'
        '<gu-island name="RelativeTime"><time>2h ago</time></gu-island></span><span>04.31 EDT</span></a></div>'
        '<div><img src="https://i.example/reporter.png" alt="Reporter"></div>'
        "<h2>Heading of post {n}</h2></header>{text}</article>"
    )
    blocks = "".join(post.format(n=n, text=paragraphs(3, 3 * n)) for n in range(3))
    page = (
        '<html><body><main><div data-gu-name="standfirst"><p>Standfirst.</p></div>'
        '<div data-gu-name="body"><gu-island name="KeyEventsCarousel"><span>Key events</span><ul><li>'
        '<a href="?page=with%3Ablock-9#block-9"><div><time>3h ago</time></div><div>A post on a later page</div></a>'
        "</li></ul></gu-island>"
        f'<div id="liveblog-body">{blocks}</div>'
        '<aside data-spacefinder-type="model.dotcomrendering.pageElements.RichLinkBlockElement">Read more</aside>'
        '<div><span>Explore more on these topics</span><ul><li><a href="/world">World</a></li></ul></div>'
        "</div></main></body></html>"
    )
    result = extract("https://www.theguardian.com/world/live/2026/oct/23/x", page, "")
    text = result.body.text_content()
    assert all(f"Heading of post {n}" in text for n in range(3)) and "04.31 EDT" in text
    assert "A post on a later page" in text  # the Key events list stays, without its times
    for furniture in ("2h ago", "3h ago", "Read more", "Explore more"):
        assert furniture not in text, furniture
    assert not result.body.xpath("//img")


def test_a_bbc_newsletter_promotion_and_contact_form_are_dropped():
    page = (
        '<html><body><main><article><div data-block="text">' + paragraphs(6) + "</div>"
        '<div data-block="image"><figure><img src="https://i.example/b.png" alt="Thin, red banner promoting the'
        ' Politics Essential newsletter" width="1920" height="316"></figure></div>'
        '<div data-block="text"><p>Sign up for our Politics Essential newsletter. <a href="/newsletters/z7">Sign up</a></p></div>'
        '<div data-block="image"><figure><img src="https://i.example/p.jpg" alt="Protesters hold a banner">'
        "<figcaption>Image caption, Protesters in the square</figcaption></figure></div>"
        '<div data-block="uploaderEmbed"><p>Are you personally affected by the issues raised in this story?</p></div>'
        "</article></main></body></html>"
    )
    result = extract("https://www.bbc.co.uk/news/articles/c1", page, "")
    text = result.body.text_content()
    assert "newsletter" not in text and "personally affected" not in text
    root = lxml.html.fromstring(page)
    sites.strip(root, sites.rules_for("https://www.bbc.com/news/articles/c1"))
    assert [img.get("src") for img in root.iter("img")] == ["https://i.example/p.jpg"]  # a news photo stays


def test_a_guardian_page_without_its_body_box_is_left_to_readability():
    page = (
        '<html><body><main><div data-gu-name="media"><figure><img src="https://i.example/l.jpg">'
        "<figcaption>" + "A long caption for the lead photo of this feature. " * 6 + "</figcaption></figure></div>"
        f"<article><div>{paragraphs(8)}</div></article></main></body></html>"
    )
    result = extract("https://www.theguardian.com/world/2026/oct/30/feature", page, "")
    assert "Paragraph 7" in result.body.text_content()


def test_a_guardian_pinned_post_goes_only_when_its_original_is_on_the_page():
    rules = sites.rules_for("https://www.theguardian.com/world/live/2026/oct/23/x")

    def page(pinned_to: str) -> str:
        return (
            '<html><body><div data-gu-name="body"><div id="pinned-post">'
            f'<a href="?page=with%3Ablock-{pinned_to}#block-{pinned_to}">10.02 EDT</a><p>Summary.</p></div>'
            '<div id="liveblog-body"><article id="block-1"><p>Summary.</p></article></div></div></body></html>'
        )

    for pinned_to, kept in (("1", False), ("7", True)):
        root = lxml.html.fromstring(page(pinned_to))
        sites.strip(root, rules)
        assert bool(root.xpath("//div[@id = 'pinned-post']")) == kept


def test_a_guardian_read_more_line_stays_without_its_card():
    root = lxml.html.fromstring("<html><body><p>Text.</p><p>Read more…</p><p>Next.</p></body></html>")
    sites.strip(root, sites.rules_for(GUARDIAN))
    assert "Read more…" in root.text_content()


def test_a_guardian_key_events_list_stays_when_it_links_to_a_post_not_in_the_book():
    rules = sites.rules_for("https://www.theguardian.com/world/live/2026/oct/23/x")
    root = lxml.html.fromstring(
        '<html><body><gu-island name="KeyEventsCarousel">Key events<a href="#block-1">A</a><a href="#block-9">B</a>'
        '</gu-island><div id="pinned-post"><a href="#block-2">10.02</a></div>'
        '<div id="liveblog-body"><article id="block-1"><p>Text.</p></article></div></body></html>'
    )
    sites.strip(root, rules)
    assert root.xpath("//gu-island[@name = 'KeyEventsCarousel']")


def test_the_bbc_rules_are_the_same_for_both_its_domains():
    assert (sites.SITES / "bbc.co.uk.txt").read_text() == (sites.SITES / "bbc.com.txt").read_text()


def test_a_bbc_photo_or_paragraph_that_mentions_a_banner_or_newsletter_stays():
    rules = sites.rules_for("https://www.bbc.co.uk/news/articles/c1")
    long = "A paragraph of the story that links to the newsletter archive among other things. " * 6
    root = lxml.html.fromstring(
        '<div><div data-block="image"><img src="https://i.example/p.jpg" alt="A protester holds a banner"'
        ' width="976" height="549"></div>'
        '<div data-block="image"><img src="https://i.example/b.png" alt="News Daily banner" width="1920"'
        ' height="316"></div>'
        f'<div data-block="text"><p>{long}<a href="/newsletters/z1">archive</a></p></div></div>'
    )
    sites.strip(root, rules)
    assert [img.get("src") for img in root.iter("img")] == ["https://i.example/p.jpg"]
    assert "newsletter archive" in root.text_content()


def test_a_guardian_lead_video_and_newsletter_lines_go():
    rules = sites.rules_for("https://www.theguardian.com/world/2026/oct/24/x")
    root = lxml.html.fromstring(
        '<html><body><div data-gu-name="media"><gu-island name="SelfHostedVideo"><figure><video></video>'
        "<figcaption>Demonstrators gather in Paris – video</figcaption></figure></gu-island></div>"
        '<div data-gu-name="media"><figure><img src="https://i.example/l.jpg"><figcaption>A photo</figcaption></figure></div>'
        '<div data-gu-name="body"><p>Text.</p>'
        '<figure data-spacefinder-type="model.dotcomrendering.pageElements.LinkBlockElement"><a href="https://'
        'www.theguardian.com/email-newsletters?CMP=copyembed">Sign up for the Breaking News Australia email</a></figure>'
        '<p><a href="https://www.theguardian.com/x?CMP=copyembed">Sign up for the Politics, really newsletter</a></p>'
        "</div></body></html>"
    )
    sites.strip(root, rules)
    assert "".join(root.text_content().split()) == "AphotoText."


GUARDIAN = "https://www.theguardian.com/world/2026/oct/24/x"
BBC = "https://www.bbc.co.uk/news/articles/c1"
SF = "model.dotcomrendering.pageElements."


@pytest.mark.parametrize(
    ("url", "junk"),
    [
        (GUARDIAN, '<div id="the-caption"><figcaption>JUNK caption shown on a tap</figcaption></div>'),
        (
            GUARDIAN,
            f'<figure data-spacefinder-type="{SF}YoutubeBlockElement"><figcaption>JUNK – video</figcaption></figure>',
        ),
        (
            GUARDIAN,
            '<gu-island name="SelfHostedVideo"><figure><figcaption>JUNK – video</figcaption></figure></gu-island>',
        ),
        (GUARDIAN, f'<figure data-spacefinder-type="{SF}NewsletterSignupBlockElement">JUNK</figure>'),
        (GUARDIAN, f'<figure data-spacefinder-type="{SF}ReporterCalloutBlockElement">JUNK</figure>'),
        (GUARDIAN, "<p>Listen to our podcasts here and sign up to the long read weekly email here. JUNK</p>"),
        (
            GUARDIAN,
            (
                '<div id="pinned-post"><div><div>From JUNK <gu-island name="RelativeTime"><time>1h ago</time>'
                '</gu-island></div></div><div id="collapsible-body"><p>KEEP</p></div></div>'
            ),
        ),
        (GUARDIAN, f'<p>Read more JUNK</p><figure data-spacefinder-type="{SF}RichLinkBlockElement">JUNK</figure>'),
        (
            GUARDIAN,
            (
                '<gu-island name="KeyEventsCarousel">JUNK Key events<a href="?page=with%3Ablock-1#block-1">A</a>'
                '<a href="#block-2">B</a></gu-island><div id="pinned-post"><a href="#block-2">10.02</a><p>KEEP</p></div>'
                '<div id="liveblog-body"><article id="block-1"><p>KEEP</p></article></div>'
            ),
        ),
        (GUARDIAN, '<aside data-gu-name="pullquote"><blockquote>JUNK a sentence of the article</blockquote></aside>'),
        (
            GUARDIAN,
            (
                '<div id="pinned-post"><div id="collapsible-body"><article><header><img src="https://i.example/JUNK.png">'
                "</header><p>KEEP</p></article></div></div>"
            ),
        ),
        (
            GUARDIAN,
            (
                '<div id="pinned-post"><div>JUNK <gu-island name="RelativeTime"><time>1h ago</time></gu-island></div>'
                '<div id="collapsible-body"><p>KEEP</p></div></div>'
            ),
        ),
        (
            BBC,
            '<div data-block="text"><p>Get our flagship newsletter JUNK. <a href="/newsletters/z1">Sign up</a></p></div>',
        ),
        (BBC, '<div data-block="text"><p>Go to BBCAfrica.com for more news JUNK</p></div>'),
        (BBC, '<div data-block="text"><p>What do you want BBC Verify to investigate?</p></div>'),
        (BBC, "<p>If there are issues JUNK, you can get in touch via BBC Your Voice.</p>"),
        (BBC, '<div data-block="topicList">JUNK</div><div data-block="promoList">JUNK</div>'),
        (BBC, '<div data-block="links">JUNK</div><div data-block="eventPromo">JUNK</div>'),
        (BBC, '<div data-testid="links-grid">JUNK www.bbc.co.uk</div>'),
        (BBC, '<div data-block="uploaderEmbed"><p>Are you personally affected? JUNK</p></div>'),
        (BBC, '<div data-block="image"><img src="https://i.example/v.png" alt="BBC Verify logo"></div>'),
        (
            BBC,
            '<figure><div data-testid="image"><img src="https://i.example/y.png" alt="Your Voice banner JUNK"></div></figure>',
        ),
        (
            BBC,
            '<figure><div data-testid="image"><img src="https://i.example/n.png" alt="A banner promoting JUNK"></div></figure>',
        ),
        (
            BBC,
            "<p>This breaking news story is being updated JUNK</p><p>You can receive Breaking News on a smartphone JUNK</p>",
        ),
        (
            BBC,
            '<figure><div data-testid="image"><img src="https://i.example/b.png" alt="Thin, red banner JUNK"></div></figure>',
        ),
        (BBC, '<p class="Paragraph-styles__P">Sign up JUNK <a href="/newsletters/z7">here</a></p>'),
        (BBC, '<p class="Paragraph-styles__P">If it is safe to do so, you can also get in touch JUNK</p>'),
        (BBC, '<div class="TagList-styles__TagListStyled">JUNK</div>'),
    ],
)
def test_each_guardian_and_bbc_strip_rule_drops_its_furniture(url, junk):
    root = lxml.html.fromstring(f"<html><body><main><p>KEEP the article.</p>{junk}</main></body></html>")
    before = lxml.html.tostring(root, encoding="unicode")
    sites.strip(root, sites.rules_for(url))
    after = lxml.html.tostring(root, encoding="unicode")
    assert after != before and "JUNK" not in after and "KEEP" in after


def test_bbc_iplayer_and_sounds_pages_are_not_articles():
    rules = sites.rules_for(BBC)
    assert sites.not_article("https://www.bbc.co.uk/iplayer/episode/m0033jlx", rules)
    assert sites.not_article("https://www.bbc.co.uk/sounds/play/m002", rules)


def test_guardian_podcast_and_video_pages_are_not_articles():
    rules = sites.rules_for(GUARDIAN)
    assert sites.not_article("https://www.theguardian.com/news/audio/2026/oct/23/x-podcast", rules)
    assert sites.not_article("https://www.theguardian.com/world/video/2026/oct/23/x", rules)
    assert not sites.not_article(GUARDIAN, rules)


def test_a_guardian_articles_lead_picture_is_taken_with_its_box():
    page = (
        '<html><body><main><div data-gu-name="media"><figure><img src="https://i.example/lead.jpg">'
        "<figcaption>The lead photo's caption</figcaption></figure></div>"
        f'<div data-gu-name="body">{paragraphs(6)}</div></main></body></html>'
    )
    result = extract(GUARDIAN, page, "")
    assert "The lead photo's caption" in result.body.text_content()


def test_a_politico_europe_article_set_in_several_boxes_is_taken_whole():
    def box(n: int) -> str:
        return (
            "<div class='sidebar-grid__container'><div class='sidebar-grid__content article__content'>"
            f"{paragraphs(3, n)}</div></div><div class='ad-slot'><p>Advertisement</p></div>"
        )

    page = lxml.html.fromstring(
        "<html><body><article><header><div class='hero article__hero'><h1>Title</h1></div></header>"
        + box(0)
        + box(3)
        + box(6)
        + "</article></body></html>"
    )
    found = sites.body(page, sites.rules_for("https://www.politico.eu/article/x/"))
    text = found.text_content()
    assert "Paragraph 0" in text and "Paragraph 8" in text and "Advertisement" not in text and "Title" not in text


def test_a_politico_europe_newsletter_is_left_to_readability():
    page = lxml.html.fromstring(
        "<html><body class='single single-newsletter'><div class='article__content'><div id='pl-nh-sponsor'>"
        "PRESENTED BY</div><p>The issue.</p></div></body></html>"
    )
    assert sites.body(page, sites.rules_for("https://www.politico.eu/newsletter/brussels-playbook/x/")) is None


def test_podcast_video_and_document_pages_are_not_articles():
    for url, other in (
        ("https://www.politico.eu/podcast/brussels-playbook-podcast/x/", "https://www.politico.eu/article/x/"),
        ("https://aeon.co/videos/x", "https://aeon.co/essays/x"),
        ("https://www.govinfo.gov/app/details/CRPT-119srpt176", "https://www.govinfo.gov/content/pkg/x/html/x.htm"),
        ("https://apnews.com/projects/elections-2026/x/", "https://apnews.com/projects/a-feature/"),
    ):
        assert sites.not_article(url, sites.rules_for(url)), url
        assert not sites.not_article(other, sites.rules_for(other)), other


def test_a_forummagnum_post_is_taken_from_its_box_on_both_sites():
    page = (
        "<html><body><div class='PostsPage-postInfo'>by A. Writer</div>"
        "<div class='PostsPage-postContent instapaper_body'><p>The post.</p></div>"
        "<div class='CommentsSection'><p>A comment.</p></div></body></html>"
    )
    for url in ("https://www.lesswrong.com/posts/x/y", "https://www.alignmentforum.org/posts/x/y"):
        box = sites.body(lxml.html.fromstring(page), sites.rules_for(url))
        assert box is not None and box.text_content() == "The post."


def x_post(handle: str, text: str, own: bool, inner: str = "", status: str = "1") -> str:
    """An article as an X post's page writes it: avatar, name, time, text, counts."""
    current = " aria-current='page'" if own else ""
    return (
        f"<article><a href='/{handle}'{current}><img alt='@{handle}' src='https://pbs.twimg.com/profile_images/1/a.jpg'></a>"
        f"<a href='/{handle}'{current}><div>{handle.title()} Name</div></a><a href='/{handle}'{current}>@{handle}</a>"
        f"<a href='/{handle}/status/{status}'>Oct 2</a><div dir='auto' class='whitespace-pre-wrap'>{text}</div>{inner}"
        f"<div role='group'><a href='/compose/post?in_reply_to={status}'>137</a></div></article>"
    )


def test_an_x_post_comes_with_its_thread_and_quote_but_not_the_replies():
    words = "words in the post about the subject, going on at some length " * 4
    page = (
        "<html><head><title>Author on X</title></head><body><h1 class='sr-only'>Author on X: the post</h1><main>"
        + x_post(
            "author",
            f"The post opens.\n\nIts second paragraph, {words}",
            True,
            x_post("other", "The quoted post.", False),
        )
        + x_post("author", f"The thread goes on, {words}", True, status="2")
        + x_post("replier", "A reply from someone else.", False, status="3")
        + x_post("author", "The author answering the reply.", True, status="4")
        + "</main></body></html>"
    )
    result = extract("https://x.com/author/status/1", page, "")
    text = " ".join(result.body.text_content().split())
    assert "The post opens." in text and "The thread goes on" in text
    assert "Other Name" in text and "@other" in text and "The quoted post." in text
    for gone in ("A reply", "answering the reply", "Author Name", "@author", "Oct 2", "137"):
        assert gone not in text
    assert result.body.find(".//br") is not None


def test_an_x_page_without_the_authors_marked_links_keeps_its_posts():
    # If X stops marking the author's links, the posts are left to the general rules, not all dropped.
    words = "words in the post about the subject, going on at some length " * 6
    page = (
        "<html><body><main>"
        + x_post("author", f"The post, {words}", False)
        + x_post("replier", "A reply.", False, status="3")
        + "</main></body></html>"
    )
    result = extract("https://x.com/author/status/1", page, "")
    assert result.body is not None and "The post," in result.body.text_content()


NPR = "https://www.npr.org/2026/10/23/nx-s1-5995508/x"
NYPOST = "https://nypost.com/2026/10/24/business/x/"
GALLUP = "https://news.gallup.com/poll/708614/x.aspx"
GN = "https://gamersnexus.net/news-features/x"


@pytest.mark.parametrize(
    ("url", "junk"),
    [
        (
            NPR,
            (
                '<div class="credit-caption"><div class="caption-wrap"><div class="caption"><p>KEEP the caption. '
                '<b class="credit">KEEP Photo/AP</b><b class="hide-caption"><b>JUNK hide caption</b></b></p></div>'
                '<button class="toggle-caption"><b>JUNK toggle caption</b></button></div>'
                '<span class="credit">JUNK Photo/AP</span></div>'
            ),
        ),
        (NPR, '<p>📲 <em>JUNK Get the latest in the </em><a href="https://npr.app/stqe/x"><em>NPR App</em></a></p>'),
        (NYPOST, '<div class="inline-module inline-module--newsletter"><h3>JUNK Start your day</h3></div>'),
        (
            NYPOST,
            (
                '<figure><a href="#"><img src="https://i.example/a.jpg"><span class="nyp-slideshow-modal-image__icon">'
                "JUNK 5</span></a><figcaption>KEEP</figcaption></figure>"
            ),
        ),
        (GALLUP, "<div data-embeddable-marker>###JUNK###</div>"),
        (GALLUP, '<div class="c-additional-steps"><p>Explore more about JUNK</p></div>'),
        (
            GN,
            (
                '<figure><img src="https://i.example/t.jpg"><figcaption>Grab a <a href="https://store.gamersnexus.net/t">'
                "JUNK Toolkit</a> to support our AD-FREE reviews</figcaption></figure>"
            ),
        ),
        (
            GN,
            (
                '<figure><a href="https://store.gamersnexus.net/g"><img src="https://i.example/g.jpg"></a><figcaption>JUNK '
                "Glasses. Purchases keep us ad-free and directly support our reviews!</figcaption></figure>"
            ),
        ),
        (NPR, '<div class="caption-wrap"><button class="toggle-caption"><b>JUNK toggle caption</b></button></div>'),
        (GALLUP, "<p><em>Stay up to date with the latest insights by following @Gallup JUNK</em></p>"),
        (GALLUP, '<p><em><span style="display:none">Top of Form</span></em></p>'),
        (
            GN,
            (
                '<figure><a href="https://store.gamersnexus.net/products/x"><img src="https://i.example/m.jpg"></a>'
                "<figcaption>Grab a JUNK Modmat. Purchases directly fund our work!</figcaption></figure>"
            ),
        ),
        (
            GN,
            (
                '<figure><a href="https://www.patreon.com/gamersnexus"><img src="https://i.example/p.jpg"></a>'
                "<figcaption>Visit our Patreon page JUNK</figcaption></figure>"
            ),
        ),
        (
            "https://duckdb.org/2026/10/21/x.html",
            '<p><img src="/a-light.svg" class="lightmode-img"><img src="/JUNK-dark.svg" class="darkmode-img"> KEEP</p>',
        ),
        (GN, '<div class="col-md-2 credits"><h4>Credits</h4><h5>JUNK Host</h5><p>JUNK Steve</p></div>'),
    ],
)
def test_each_npr_nypost_gallup_gamersnexus_and_duckdb_strip_rule_drops_its_furniture(url, junk):
    root = lxml.html.fromstring(f"<html><body><main><p>KEEP the article.</p>{junk}</main></body></html>")
    before = lxml.html.tostring(root, encoding="unicode")
    sites.strip(root, sites.rules_for(url))
    after = lxml.html.tostring(root, encoding="unicode")
    assert after != before and "JUNK" not in after and "KEEP" in after


@pytest.mark.parametrize(
    ("url", "kept"),
    [
        # A caption without its credit in it keeps the credit under it.
        (
            NPR,
            '<div class="credit-caption"><div class="caption"><p>The caption.</p></div><span class="credit">KEEP</span></div>',
        ),
        (
            NPR,
            (
                '<p><a href="https://npr.app/x">KEEP a paragraph that links only to the app but goes on long enough '
                "to be the article's own words about the app and what it does for readers.</a></p>"
            ),
        ),
        (
            NPR,
            '<p>Read <a href="https://npr.app/x">our app</a> and <a href="https://www.npr.org/y">KEEP the story</a>.</p>',
        ),
        (
            GN,
            '<figure><a href="https://gamersnexus.net/u/chart.png"><img src="https://i.example/c.png"></a>KEEP</figure>',
        ),
        (
            GN,
            (
                '<figure><a href="https://store.gamersnexus.net/products/x"><img src="https://i.example/mat.jpg"></a>'
                "<figcaption>KEEP the new modmat, shown flat.</figcaption></figure>"
            ),
        ),
        # A quote in a figure, its caption about the store, but no picture: not an ad.
        (
            GN,
            (
                '<figure><blockquote>KEEP what the reader wrote</blockquote><figcaption>A reader on <a href="https://'
                'store.gamersnexus.net/">our store</a>, which helps fund our work</figcaption></figure>'
            ),
        ),
    ],
)
def test_what_looks_like_furniture_on_those_sites_but_is_not_stays(url, kept):
    root = lxml.html.fromstring(f"<html><body><main>{kept}</main></body></html>")
    sites.strip(root, sites.rules_for(url))
    assert "KEEP" in root.text_content()


def test_a_gallup_chart_and_its_survey_methods_come_with_the_article():
    page = (
        "<html><head><title>T</title></head><body><main><article><div class='article-content'>"
        + paragraphs(3)
        + '<div class="sggt-image"><img alt="" src="https://asset.gallup.com/p/POLL/chart.png"></div>'
        + paragraphs(3, 3)
        + "</div><section class='section-rel--methodology'><h2>Survey Methods</h2><p>These results are based on "
        "interviews with approximately 144,000 adults.</p></section></article><aside>"
        + "<a href='/r'>Related</a>" * 20
        + "</aside></main></body></html>"
    )
    result = extract(GALLUP, page, "")
    assert [img.get("src") for img in result.body.iter("img")] == ["https://asset.gallup.com/p/POLL/chart.png"]
    assert "144,000 adults" in result.body.text_content() and "Related" not in result.body.text_content()


def test_an_npr_sections_front_page_is_no_article_but_a_story_under_it_is():
    rules = sites.rules_for(NPR)
    assert sites.not_article("https://www.npr.org/sections/technology/", rules)
    assert not sites.not_article("https://www.npr.org/sections/health-shots/2026/10/20/nx-s1-1/x", rules)
    assert not sites.not_article(NPR, rules)


def test_gallups_survey_methods_alone_are_not_taken_for_the_article():
    page = (
        "<html><head><title>T</title></head><body><main><article><div class='story-body'>"
        + paragraphs(8)
        + "</div><section class='section-rel--methodology'><h2>Survey Methods</h2><p>"
        + "These results are based on interviews with approximately 144,000 adults in many countries. " * 5
        + "</p></section></article></main></body></html>"
    )
    assert "Paragraph 7" in extract(GALLUP, page, "").body.text_content()


def test_wrap_in_boxes_a_photo_and_its_caption_after_the_strips():
    rules = sites.parse(
        "strip: //a[@class = 'enlarge']\nwrap_in(figure): //div[@class = 'photo']\n"
        "wrap_in(figcaption): //div[@class = 'photo']/div[@class = 'words']"
    )
    root = lxml.html.fromstring(
        '<div><p>Before.</p><div class="photo"><img src="a.jpg"><a class="enlarge">Enlarge</a>'
        '<div class="words">The caption.</div></div> After.<p>End.</p></div>'
    )
    sites.strip(root, rules)
    assert lxml.html.tostring(root, encoding="unicode") == (
        '<div><p>Before.</p><figure><div class="photo"><img src="a.jpg"> '
        '<figcaption><div class="words">The caption.</div></figcaption></div></figure> After.<p>End.</p></div>'
    )


def test_the_caption_rule_makes_a_caption_set_apart_the_lead_pictures_own():
    rules = sites.parse("body: //div[@class = 'hero'] | //div[@class = 'text']\ncaption: //p[@class = 'hero-caption']")
    page = (
        '<html><body><div class="hero"><figure><img src="a.jpg"></figure></div>'
        '<aside><p class="hero-caption">The caption.</p> beside</aside><div class="text"><p>Text.</p></div></body></html>'
    )
    box = sites.body(lxml.html.fromstring(page), rules)
    assert lxml.html.tostring(box, encoding="unicode") == (
        '<div><div class="hero"><figure><img src="a.jpg"><figcaption class="hero-caption">The caption.</figcaption>'
        '</figure></div><div class="text"><p>Text.</p></div></div>'
    )
    # Not into a figure with a caption of its own, nor a first box with several pictures or none,
    # nor one whose picture comes after words.
    for hero in (
        '<figure><img src="a.jpg"><figcaption>Its own.</figcaption></figure>',
        '<figure><img src="a.jpg"></figure><figure><img src="b.jpg"></figure>',
        "<p>No picture.</p>",
        '<p>Words first.</p><figure><img src="a.jpg"></figure>',
    ):
        box = sites.body(lxml.html.fromstring(page.replace('<figure><img src="a.jpg"></figure>', hero)), rules)
        assert "The caption." not in box.text_content()
    # Nor one of the boxes taken, which stays where it is.
    box = sites.body(lxml.html.fromstring(page), sites.parse("body: //div\ncaption: //div[@class = 'text']"))
    assert box.find(".//figcaption") is None and "Text." in box[1].text_content()


def test_wrap_in_never_nests_a_figure_or_leaves_a_caption_outside_one():
    rules = sites.parse(
        "wrap_in(figure): //div[@class = 'photo']\nwrap_in(figure): //div[@class = 'photo']/img\n"
        "wrap_in(figure): //section\nwrap_in(figcaption): //p[@class = 'words']"
    )
    root = lxml.html.fromstring(
        '<div><div class="photo"><img src="a.jpg"><p class="words">One.</p><p class="words">Two.</p></div>'
        '<p class="words">Loose.</p><section><figure><img src="b.jpg"></figure></section></div>'
    )
    sites.strip(root, rules)
    assert lxml.html.tostring(root, encoding="unicode") == (
        '<div><figure><div class="photo"><img src="a.jpg"><figcaption><p class="words">One.</p></figcaption>'
        '<p class="words">Two.</p></div></figure><p class="words">Loose.</p>'
        '<section><figure><img src="b.jpg"></figure></section></div>'
    )


def test_the_caption_rule_takes_words_after_the_picture_for_no_bar():
    rules = sites.parse("body: //div[@class = 'hero'] | //div[@class = 'text']\ncaption: //p[@class = 'hero-caption']")
    page = lxml.html.fromstring(
        '<html><body><div class="hero"><div><figure><img src="a.jpg"></figure></div>Photo essay</div>'
        '<p class="hero-caption">The caption.</p><div class="text"><p>Text.</p></div></body></html>'
    )
    assert sites.body(page, rules).find(".//figcaption").text == "The caption."


def npr_broadcast(summary_words: int) -> str:
    return (
        "<html><head><title>T</title></head><body class='news has-transcript'><main><article class='story'>"
        f"<div id='storytext' class='storytext'><p>{'Summary ' * summary_words}of the segment.</p></div>"
        f"<div class='transcript storytext'>{paragraphs(8)}</div></article></main></body></html>"
    )


def test_an_npr_broadcasts_transcript_is_left_to_readability_whatever_its_summarys_length():
    for words in (10, 60):
        assert sites.body(lxml.html.fromstring(npr_broadcast(words)), sites.rules_for(NPR)) is None
        assert "Paragraph 7" in extract(NPR, npr_broadcast(words), "").body.text_content()


def test_an_npr_storys_correction_comes_with_it():
    page = (
        "<html><head><title>T</title></head><body class='news no-transcript'><main><article class='story'>"
        f"<div id='storytext' class='storytext'>{paragraphs(6)}</div><div class='correction'><h5>Correction</h5>"
        "<p>A previous version of this story misstated a name.</p></div></article></main></body></html>"
    )
    assert "misstated a name" in extract(NPR, page, "").body.text_content()


PBS = "https://www.pbs.org/newshour/health/x"


def pbs_page(hero: str) -> str:
    return (
        "<html><head><title>T</title></head><body><main><article class='post__article'>"
        f"<div class='post__hero'>{hero}</div><div class='post__col'><aside class='post__aside'>"
        "<p class='post__hero-caption'><svg><use></use></svg><span>Left:</span> The lead photo's caption. Photo by A/Reuters</p>"
        "</aside><div class='post__col-right'><h1>Title</h1><article><div class='body-text'>"
        + paragraphs(3)
        + "<p><a href='/newshour/x'><strong>READ MORE:</strong> JUNK another story</a></p>"
        + "<div class='newsletter-inline style-yellow'><h2>JUNK Grow your mind</h2><p>JUNK Subscribe.</p></div>"
        + paragraphs(3, 3)
        + "<p><strong>WATCH:</strong> <a href='/newshour/y'>JUNK a video</a></p>"
        + "<div class='article-text'><p><strong><a href='/newshour/z'>READ MORE: JUNK nested</a></strong></p></div>"
        + "<ul><li><a href='/newshour/w'><strong>WATCH:</strong> JUNK in a list</a></li></ul>"
        + "<p><strong>2026 ELECTION COVERAGE:</strong> <a href='/a'>JUNK Results</a> | <a href='/b'>JUNK Map</a></p>"
        + "<div class='inline-invite inline-invite-type__funding'><div class='invite_heading'>JUNK A free press is a "
        "cornerstone of a healthy democracy.</div></div></div></article></div></div></article></main></body></html>"
    )


def test_a_pbs_story_opens_with_its_lead_photo_and_caption_and_loses_its_promotions():
    result = extract(PBS, pbs_page("<figure><img src='https://i.example/lead-photo-of-the-story.jpg'></figure>"), "")
    text = " ".join(result.body.text_content().split())
    figure = result.body.find(".//figure")
    assert figure.find(".//img").get("src") == "https://i.example/lead-photo-of-the-story.jpg"
    assert " ".join(figure.find("figcaption").text_content().split()) == "The lead photo's caption. Photo by A/Reuters"
    assert "JUNK" not in text and "Left:" not in text and "Paragraph 0" in text and "Paragraph 5" in text


def test_a_pbs_page_without_a_lead_photo_is_left_to_readability_but_still_loses_its_promotions():
    # A video in the photo's place (a broadcast segment): no body rule, the strips still apply.
    assert (
        sites.body(
            lxml.html.fromstring(pbs_page("<iframe src='https://player.example/v'></iframe>")), sites.rules_for(PBS)
        )
        is None
    )
    result = extract(PBS, pbs_page("<iframe src='https://player.example/v'></iframe>"), "")
    text = result.body.text_content()
    assert "JUNK" not in text and "Paragraph 0" in text and "Paragraph 5" in text


def test_a_pbs_paragraph_that_only_opens_with_such_a_label_stays():
    root = lxml.html.fromstring(
        "<html><body><div class='body-text'><p><strong>WATCH:</strong> KEEP what the reporter says of "
        "<a href='/newshour/y'>the video</a> in the story's own words.</p></div></body></html>"
    )
    sites.strip(root, sites.rules_for(PBS))
    assert "KEEP" in root.text_content()


def test_an_npr_storys_photos_come_as_figures_with_their_captions():
    page = (
        "<html><head><title>T</title></head><body><main><article class='story'><div id='storytext' class='storytext'>"
        + paragraphs(3)
        + "<div class='bucketwrap image large'><div class='imagewrap'><picture><img src='https://media.example/photo-one.jpg'>"
        "</picture><div class='enlarge-options'><a class='enlargelink' href='https://media.example/big.jpg'>JUNK Enlarge "
        "this image</a></div></div><div class='credit-caption'><div class='caption-wrap'><div class='caption'><p>The photo's "
        "caption. <b class='credit'>A. Photographer/AP</b><b class='hide-caption'><b>JUNK hide caption</b></b></p></div>"
        "<button class='toggle-caption'><b>JUNK toggle caption</b></button></div><span class='credit'>JUNK A. Photographer/AP"
        "</span></div></div>"
        + "<aside class='ad-wrap secondary' id='ad-secondary'><p>JUNK Sponsor Message</p></aside>"
        + "<div class='bucketwrap internallink insettwocolumn inset2col'><a href='/x'>JUNK another story</a></div>"
        + "<div class='bucketwrap statichtml'><p data-pym-loader data-child-src='https://apps.npr.org/g/'> JUNK Loading... </p></div>"
        + "<blockquote><div><p><a href='https://www.npr.org/newsletter/health'>JUNK Subscribe to NPR's Health newsletter.</a></p></div></blockquote>"
        + paragraphs(3, 3)
        + "<blockquote><p>KEEP what she said, with <a href='https://www.npr.org/2026/11/01/a-story'>a link</a>.</p></blockquote>"
        + "</div></article></main></body></html>"
    )
    result = extract(NPR, page, "")
    text = " ".join(result.body.text_content().split())
    figure = result.body.find(".//figure")
    assert figure.find(".//img").get("src") == "https://media.example/photo-one.jpg"
    assert " ".join(figure.find(".//figcaption").text_content().split()) == "The photo's caption. A. Photographer/AP"
    assert "JUNK" not in text and "KEEP" in text and "Paragraph 0" in text and "Paragraph 5" in text


def test_an_npr_chart_box_with_a_picture_in_it_stays():
    root = lxml.html.fromstring(
        "<html><body><div id='storytext'><div class='bucketwrap statichtml'><p data-pym-loader>Loading...</p>"
        "<img src='https://media.example/chart.png' alt='KEEP'></div></div></body></html>"
    )
    sites.strip(root, sites.rules_for(NPR))
    assert root.find(".//img") is not None


NAUTILUS = "https://nautil.us/a-story-1286508/"
NYT_STORY = "https://www.nytimes.com/2026/11/08/us/politics/x.html"


@pytest.mark.parametrize(
    ("url", "junk"),
    [
        (
            NAUTILUS,
            '<p>KEEP its last sentence. <img alt="" src="https://lede-admin.nautil.us/nautilus/nautilus-favicon-14.png?fm=png" class="JUNK"></p>',
        ),
        (
            NAUTILUS,
            '<p><strong>Read more:</strong> “<a href="https://nautil.us/another-1/">JUNK Another Story</a>”</p>',
        ),
        (
            NAUTILUS,
            (
                '<div class="wp-block-cover"><div class="wp-block-cover__inner-container"><p>This story is from “The Hot '
                'Issue,” JUNK.<br>To get it in print, <a href="https://nautil.us/hotissue">join by Nov 30</a>.</p></div></div>'
            ),
        ),
        (
            NYT_STORY,
            (
                '<section data-testid="inline-interactive"><div><section class="multi-embed-component embed-header eln-1">'
                '<h2>JUNK Live Election Results</h2></section><section class="multi-embed-component eln-1 first-desktop">'
                '<a href="https://www.nytimes.com/r"><div>JUNK Miss. Senate</div><div>JUNK &gt;95% in</div></a></section></div></section>'
            ),
        ),
        (NYT_STORY, '<section class="multi-embed-component eln-1"><div>JUNK Alaska Senate</div></section>'),
    ],
)
def test_each_nautilus_and_election_night_strip_rule_drops_its_furniture(url, junk):
    root = lxml.html.fromstring(f"<html><body><main><p>KEEP the article.</p>{junk}</main></body></html>")
    before = lxml.html.tostring(root, encoding="unicode")
    sites.strip(root, sites.rules_for(url))
    after = lxml.html.tostring(root, encoding="unicode")
    assert after != before and "JUNK" not in after and "KEEP" in after


@pytest.mark.parametrize(
    "kept",
    [
        "<p>Read more: KEEP the author says this of the book, at length, without a link to any other story.</p>",
        "<div class=\"wp-block-cover\"><p>KEEP a cover block of the article's own, with a picture's words over it.</p></div>",
        '<p>KEEP a sentence with a picture <img src="https://nautil.us/uploads/a-chart.png"> in it.</p>',
    ],
)
def test_what_looks_like_nautilus_furniture_but_is_not_stays(kept):
    root = lxml.html.fromstring(f"<html><body><main>{kept}</main></body></html>")
    before = lxml.html.tostring(root, encoding="unicode")
    sites.strip(root, sites.rules_for(NAUTILUS))
    assert lxml.html.tostring(root, encoding="unicode") == before
