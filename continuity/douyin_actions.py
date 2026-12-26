"""Experimental one-shot public interactions. Callers must deduplicate durable intents.

No action retry: losing the receipt after submission means manual reconciliation.
Imports without Playwright; actual launches use douyin_source's dedicated Edge profile.
"""

from pathlib import Path
import re
import unicodedata

import douyin_source as source


class Uncertain(Exception):
    """Submission may have happened. Never automatically replay it."""


_REFUSED = "专号、权限、公开作品或唯一操作控件未核实，已停止。"
_UNCERTAIN = "操作回执不确定，请人工核对，禁止自动重试。"
_TARGET = '[data-e2e="video-detail"]'
_FIELD = _TARGET + ' [data-e2e="comment-editor"] [data-e2e="comment-input"]'

# The anonymous probe may have a normal login link, but never a dialog or a challenge.
# Both probes demand the same actual public player, numeric work ID and unique author.
_PROBE = source._COMMON.replace("() => {", "({vid, action, phase, expected, text}) => {", 1).replace(
    "all('button,[role=button]", "phase !== 'public' && all('button,[role=button]", 1
) + r"""
    if (location.pathname !== '/video/'+vid || location.search || document.hidden) return false;
    const one = xs => xs.length === 1 ? xs[0] : null;
    const detail = one(all('[data-e2e="video-detail"]'));
    const video = one(all('video'));
    if (!detail || !video || !detail.contains(video)) return null;
    if (detail.getAttribute('data-aweme-id') !== vid ||
        all('[data-e2e*="private"],[data-e2e*="live-player"],[data-e2e*="paywall"]').length ||
        video.error) return false;
    if (!video.currentSrc || !video.videoWidth || video.readyState < 2 ||
        !(video.duration > 0 && video.duration <= 600)) return null;
    const excluded = '[data-e2e*="reply"],[data-e2e="comment-item"],[data-e2e*="recommend"],' +
        '[data-e2e*="feed"],[data-e2e*="live"]';
    const author = one(all('[data-e2e="video-author"]', detail));
    if (!author || author.closest(excluded)) return false;
    const anchor = one(all('a[href*="/user/"]', author));
    if (!anchor) return false;
    const url = new URL(anchor.href);
    if (url.origin !== location.origin || !/^\/user\/[a-zA-Z0-9_-]+$/.test(url.pathname) ||
        url.pathname === '/user/self' || (expected && expected !== url.pathname)) return false;
    if (phase === 'public') return url.pathname;

    // Only the action's own button is eligible; never infer from a generic icon, count or color.
    let scope, selector, state;
    if (action === 'like') {
        scope = one(all('[data-e2e="video-actions"]', detail));
        selector = '[data-e2e="like-icon"],[data-e2e="video-like"]';
    } else if (action === 'follow') {
        scope = author;
        selector = '[data-e2e="follow-button"],[data-e2e="follow-btn"]';
    } else {
        scope = one(all('[data-e2e="comment-editor"]', detail));
        selector = '[data-e2e="comment-submit"]';
    }
    if (!scope || scope.closest(excluded)) return false;
    const button = one(all(selector, scope));
    if (!button || !button.matches('button,[role=button]') || button.closest(excluded) ||
        button.closest('a,form,[inert]')) return false;
    if (action === 'comment') {
        const field = one(all('[data-e2e="comment-input"]', scope));
        if (!field || field.closest(excluded) || field.readOnly || field.disabled ||
            !field.matches('textarea,[contenteditable="true"]') ||
            all('[data-e2e*="reply"]',scope).length ||
            /回复|^@/.test(field.placeholder || field.getAttribute('data-placeholder') || '') ||
            !/^(发送|发布评论)$/.test(clean(button))) return false;
        const value = 'value' in field ? field.value : field.innerText;
        const notices = all('[role=status],[data-e2e="toast"]').filter(e =>
            !e.closest(excluded) && /^(评论成功|评论发送成功|评论发布成功)$/.test(clean(e)));
        if (phase === 'receipt') return notices.length===1 && !value.trim() ? 'on' : 'pending';
        if (notices.length || value !== (phase === 'prepare' ? '' : text)) return false;
        state = 'off';
    } else {
        const label = (button.getAttribute('aria-label') || clean(button)).trim();
        const pressed = button.getAttribute('aria-pressed');
        const off = action === 'like' ? label === '点赞' : label === '关注';
        const on = action === 'like' ? /^(已点赞|取消点赞)$/.test(label)
                                     : /^(已关注|互相关注|取消关注)$/.test(label);
        if ((!off && !on) || (pressed !== null && pressed !== String(on))) return false;
        state = on ? 'on' : 'off';
    }
    if (phase !== 'submit' || state !== 'off') return state;
    const r = button.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);
    if (button.matches(':disabled,[aria-disabled=true]') || !hit || !button.contains(hit))
        return false;
    // Check and activate the identical visible control in one task. No coordinates,
    // forced clicks, keyboard shortcuts, network replay or fallback actions.
    button.click();
    return 'attempted';
}
"""


def _goto(page, vid, allowed):
    source._check(allowed)
    page.goto(source._HOME + "video/" + vid, wait_until="domcontentloaded", timeout=8000)


def _probe(page, args, phase, allowed):
    source._check(allowed)
    if len(page.context.pages) != 1:
        raise ValueError
    result = page.evaluate(_PROBE, {**args, "phase": phase})
    if result is False:
        raise ValueError
    return result


def _ready(page, args, phase, allowed):
    for _ in range(14):
        value = _probe(page, args, phase, allowed)
        if value is not None:
            return value
        source._wait(page, allowed, 350)
    raise ValueError


def _public(page, vid, allowed):
    """Require the same video and author to be independently visible when signed out."""
    source._check(allowed)
    other = page.context.browser.new_context(accept_downloads=False)
    try:
        probe = other.new_page()
        _goto(probe, vid, allowed)
        author = _ready(probe, {"vid": vid}, "public", allowed)
        if not isinstance(author, str) or not re.fullmatch(r"/user/[a-zA-Z0-9_-]+", author):
            raise ValueError
        return author
    finally:
        other.close()


def perform(profile: Path, account: str, action: str, video_id: str, text: str, allowed) -> str:
    """Return 'already' or 'confirmed'. A submission with no proof raises Uncertain."""
    submitted = False
    try:
        if (action not in ("like", "follow", "comment") or not isinstance(text, str)
                or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", account)
                or not re.fullmatch(r"[0-9]{15,22}", video_id)):
            raise ValueError
        if action == "comment":
            if (not 1 <= len(text) <= 100 or text != text.strip()
                    or any(unicodedata.category(c)[0] == "C" or c in "\u2028\u2029" for c in text)):
                raise ValueError
        elif text:
            raise ValueError

        source._check(allowed)
        with source._browser(source._profile(profile, False), False) as page:
            source._verify(page, account, allowed)
            author = _public(page, video_id, allowed)
            _goto(page, video_id, allowed)
            args = dict(vid=video_id, action=action, expected=author, text=text)
            state = _ready(page, args, "prepare", allowed)
            if state == "on" and action != "comment":
                return "already"
            if state != "off":
                raise ValueError
            if action == "comment":
                source._check(allowed)
                page.locator(_FIELD).fill(text, timeout=3000)
            if _probe(page, args, "check", allowed) != "off":
                raise ValueError
            if len(page.context.pages) != 1:
                raise ValueError
            source._check(allowed)
            submitted = True
            result = page.evaluate(_PROBE, {**args, "phase": "submit"})
            if result == "on" and action != "comment":
                submitted = False
                return "already"
            if result is False or result is None:
                submitted = False  # Probe rejected before the only click site.
                raise ValueError
            if result != "attempted":
                raise ValueError
            for _ in range(16):
                source._wait(page, allowed, 250)
                if _probe(page, args, "receipt", allowed) == "on":
                    if action != "comment":
                        # Reopen the detail page; a transient optimistic toggle is not proof.
                        _goto(page, video_id, allowed)
                        if _ready(page, args, "receipt", allowed) != "on":
                            raise ValueError
                    return "confirmed"
            raise ValueError
    except Exception:
        if submitted:
            raise Uncertain(_UNCERTAIN) from None
        raise ValueError(_REFUSED) from None
