"""Tell which articles of a scope are comments of the wanted post."""

from __future__ import annotations

from playwright.async_api import Locator

from fbcrawler.core.adapters.browser.facebook.comment_parser import (
    COMMENT_SELECTOR,
    IS_MARKED_JS,
)

SCOPE_ATTRIBUTE = "data-fbc-scope"
# Set on the article of the wanted post, when the page has one that can be it.
OWN_POST_ATTRIBUTE = "data-fbc-post"
# "comment": to be read. "foreign": a comment of another post. "post": a post, not a comment.
# "unknown": an article that cannot be told apart. "outside": in some other dialog.
# Only numeric ids are compared: one post can have both a pfbid and a numeric id.
_KINDS_JS = f"""(elements, [selector, postId, scopeAttribute, ownAttribute]) => {{
    const marked = {IS_MARKED_JS};
    const scope = document.querySelector(`[${{scopeAttribute}}]`);
    const own = document.querySelector(`[${{ownAttribute}}]`);
    const numeric = /^\\d+$/.test(postId);
    const body = 'div[dir="auto"], [data-ad-rendering-role="story_message"], '
        + 'div[data-ad-preview="message"]';
    const ownLinks = node => Array.from(node.querySelectorAll('a[href]'))
        .filter(a => a.closest(selector) === node);
    const named = a => {{
        const href = a.getAttribute('href');
        return (/\\/(?:posts|permalink)\\/(\\d+)(?=[/?#]|$)/.exec(href)
            || /[?&]story_fbid=(\\d+)(?=[&#]|$)/.exec(href))?.[1];
    }};
    const isCommentLink = a => /comment_id=/.test(a.getAttribute('href'));
    // Links written in a text may point anywhere, so those beside the text are what counts.
    const namesOther = links => {{
        const ids = links.map(named).filter(Boolean);
        return numeric && ids.length > 0 && !ids.includes(postId);
    }};
    const commentNamesOther = node => {{
        const links = ownLinks(node).filter(isCommentLink);
        const beside = links.filter(a => !a.closest(body));
        return namesOther(beside.length ? beside : links);
    }};
    const postNamesOther = node =>
        namesOther(ownLinks(node).filter(a => !isCommentLink(a) && !a.closest(body)));
    // Whether an article or feed item around a comment belongs to some other post.
    const otherPost = node => node !== own && !node.contains(own);
    const insideOtherPost = chain => {{
        if (chain.some(node => !marked(node, selector) && otherPost(node))) return true;
        const item = chain[0].parentElement?.closest('[aria-posinset]');
        return !!item && otherPost(item);
    }};
    // The dialog of a post can hold a second one with the post in it.
    const inScope = dialog => !!scope.closest('[role="dialog"]') && scope.contains(dialog);
    return elements.map(element => {{
        const dialog = element.closest('[role="dialog"]');
        if (dialog && scope && !dialog.contains(scope) && !inScope(dialog)) return 'outside';
        const chain = [];
        for (let node = element; node; node = node.parentElement?.closest(selector)) {{
            chain.push(node);
        }}
        if (chain.some(node => marked(node, selector))) {{
            const foreign = insideOtherPost(chain) || chain.some(node => marked(node, selector)
                ? commentNamesOther(node) : postNamesOther(node));
            return foreign ? 'foreign' : 'comment';
        }}
        const story = Array.from(element.querySelectorAll(
            '[data-ad-rendering-role="story_message"], div[data-ad-preview="message"]'
        )).some(found => found.closest(selector) === element);
        if (story || ownLinks(element).some(named)) return 'post';
        return element.checkVisibility() ? 'unknown' : 'outside';
    }});
}}"""


async def article_kinds(scope: Locator, post_id: str) -> list[str]:
    """Classify, in document order, the elements the comment parser would look at."""
    kinds: list[str] = await scope.locator(COMMENT_SELECTOR).evaluate_all(
        _KINDS_JS, [COMMENT_SELECTOR, post_id, SCOPE_ATTRIBUTE, OWN_POST_ATTRIBUTE]
    )
    return kinds


async def count_comments(scope: Locator, post_id: str) -> int:
    """Count the comments and replies of the post on screen."""
    return (await article_kinds(scope, post_id)).count("comment")
