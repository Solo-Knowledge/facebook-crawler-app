"""Attachment parser adapter for Facebook posts and comments."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from playwright.async_api import Locator

from fbcrawler.core.domain.observations import AttachmentDraft

EXTRACT_ATTACHMENTS_JS = """
(root, pageUrl) => {
    const results = [];

    // Find all images and video elements inside owner, but exclude those inside nested comments or child articles
    const mediaEls = Array.from(root.querySelectorAll('img, video')).filter(el => {
        const commentAncestor = el.closest('div[role="article"], div[aria-label^="Comment by" i], div[aria-label^="Bình luận của" i]');
        return !commentAncestor || commentAncestor === root || !root.contains(commentAncestor);
    });

    for (const el of mediaEls) {
        const src = el.getAttribute('src') || el.getAttribute('data-src') || '';
        if (!src) continue;

        // Filter out UI icons, emojis, profile avatars, stickers/sprites
        const lowerSrc = src.toLowerCase();
        const alt = (el.getAttribute('alt') || '').toLowerCase();
        if (
            lowerSrc.includes('rsrc.php') ||
            lowerSrc.includes('emoji') ||
            lowerSrc.includes('like.png') ||
            lowerSrc.includes('heart.png') ||
            alt === 'thích' ||
            alt === 'like' ||
            (el.hasAttribute('width') && el.hasAttribute('height') && parseInt(el.getAttribute('width') || '0', 10) <= 40 && parseInt(el.getAttribute('height') || '0', 10) <= 40)
        ) {
            continue;
        }

        // Find wrapping anchor link for photo/video ID
        const anchor = el.closest('a');
        const href = anchor?.getAttribute('href') || '';
        let fbid = null;
        let kind = 'photo';
        if (el.tagName.toLowerCase() === 'video') {
            kind = 'video';
        }
        if (src.startsWith('blob:')) {
            kind = 'unsupported';
        }

        try {
            if (href) {
                const parsedHref = new URL(href, 'https://www.facebook.com');
                fbid = parsedHref.searchParams.get('fbid') || parsedHref.searchParams.get('story_fbid');
                if (!fbid) {
                    const pathMatch = parsedHref.pathname.match(/\\/photo\\/\\?fbid=(\\d+)/) || parsedHref.pathname.match(/\\/posts\\/(\\d+)/) || parsedHref.pathname.match(/\\/videos\\/(\\d+)/);
                    if (pathMatch) fbid = pathMatch[1];
                }
            }
        } catch {}

        // Fallback: extract fbid from image src URL parameters
        if (!fbid) {
            try {
                const parsedSrc = new URL(src, 'https://www.facebook.com');
                const parts = parsedSrc.pathname.split('/');
                for (const part of parts) {
                    if (/^\\d{8,20}$/.test(part)) {
                        fbid = part;
                        break;
                    }
                }
                if (!fbid) {
                    const match = parsedSrc.pathname.match(/_(\\d+)_n\\./);
                    if (match) fbid = match[1];
                }
            } catch {}
        }

        let cleanPath = '';
        try {
            cleanPath = new URL(src, 'https://www.facebook.com').pathname;
        } catch {
            cleanPath = (src || '').split('?')[0];
        }
        let pathHash = 0;
        for (let i = 0; i < cleanPath.length; i++) {
            pathHash = ((pathHash << 5) - pathHash) + cleanPath.charCodeAt(i);
            pathHash |= 0;
        }
        const hashStr = Math.abs(pathHash).toString(16).padStart(8, '0');

        const confidence = fbid ? 'HIGH' : 'FALLBACK';
        const identityKey = fbid ? `facebook:${kind}:${fbid}` : `facebook:${kind}:hash_${hashStr}`;
        const variantKey = el.hasAttribute('data-thumb') || lowerSrc.includes('/s100x100/') || lowerSrc.includes('_s.') ? 'thumbnail' : 'original';

        // Parse oe expiry timestamp if present in query params
        let expiresAtStr = null;
        try {
            const parsedSrc = new URL(src, 'https://www.facebook.com');
            const oe = parsedSrc.searchParams.get('oe');
            if (oe && /^[0-9a-fA-F]+$/.test(oe)) {
                const timestamp = parseInt(oe, 16);
                if (!isNaN(timestamp) && timestamp > 1000000000) {
                    expiresAtStr = new Date(timestamp * 1000).toISOString();
                }
            }
        } catch {}

        results.push({
            sourceAttachmentId: fbid,
            kind: kind,
            filename: null,
            variantKey: variantKey,
            sourceUrl: src,
            expiresAt: expiresAtStr,
            identityKey: identityKey,
            confidence: confidence,
        });
    }
    return results;
}
"""


async def extract_attachments(owner: Locator, owner_url: str) -> list[AttachmentDraft]:
    """Extract owner-scoped media or document attachments from a post or comment element."""
    raw_list: list[dict[str, Any]] = await owner.evaluate(EXTRACT_ATTACHMENTS_JS, owner_url)

    attachments: list[AttachmentDraft] = []
    for item in raw_list:
        expires_at = datetime.fromisoformat(item["expiresAt"]) if item["expiresAt"] else None
        attachments.append(
            AttachmentDraft(
                source_identity_key=item["identityKey"],
                identity_confidence=item["confidence"],
                source_attachment_id=item["sourceAttachmentId"],
                kind=item["kind"],
                filename=item["filename"],
                variant_key=item["variantKey"],
                revision_key="initial",
                source_url=item["sourceUrl"],
                expires_at=expires_at,
                source_page_url=owner_url,
            )
        )
    return attachments
