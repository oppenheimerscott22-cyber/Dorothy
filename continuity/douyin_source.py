"""Optional read-only observation of a dedicated Douyin account, never a message bridge."""

import math
from contextlib import contextmanager
from pathlib import Path
import re

_HOME = "https://www.douyin.com/"
_SELF = _HOME + "user/self"
_FEED = _HOME + "?recommend=1"
_MARK = ".dorothy-douyin-watch-v1"
_MISSING = "抖音观察组件未就绪，请检查独立 Playwright 环境。"
_PRIVATE = "请先在全新独立目录登录抖音专号。"
_ID = "专号身份未确认，请重新扫码并检查本人主页。"
_PAUSED = "抖音推荐页或播放状态未确认，本轮已停止。"
_ERROR = "抖音专用浏览器或观察流程异常，本轮已停止。"


class _Stop(Exception):
    pass


class _Problem(Exception):
    pass


def _check(allowed):
    if not allowed():
        raise _Stop


def _profile(path, create):
    path = Path(path).absolute()
    stamp = path / _MARK
    child = path / "browser"
    if path.resolve() != path or path == path.parent:
        raise _Problem(_PRIVATE)
    if create:
        path.mkdir(parents=True, exist_ok=True)
        if not any(path.iterdir()):
            with stamp.open("x", encoding="ascii") as f:
                f.write(_MARK)
    if (not stamp.is_file() or stamp.resolve() != stamp or stamp.stat().st_size != len(_MARK)
            or stamp.read_text("ascii") != _MARK or child.resolve() != child
            or any(p not in (stamp, child) for p in path.iterdir())
            or (not create and not child.is_dir())):
        raise _Problem(_PRIVATE)
    return child


@contextmanager
def _browser(path, visible):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise _Problem(_MISSING) from None
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(path), channel="msedge", headless=not visible, accept_downloads=False,
            viewport={"width": 1280, "height": 840}, timeout=18000,
        )
        try:
            if len(ctx.pages) > 1:
                raise _Problem(_PAUSED)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_default_timeout(8000)
            yield page
        finally:
            ctx.close()


def login(profile: Path):
    """Open the dedicated login window; closing the window does not prove identity."""
    try:
        with _browser(_profile(profile, True), True) as page:
            page.goto(_SELF, wait_until="domcontentloaded")
            page.context.wait_for_event("close", timeout=0)
    except _Problem as exc:
        raise RuntimeError(str(exc)) from None
    except Exception:
        raise RuntimeError(_ERROR) from None


_COMMON = r"""
() => {
    const visible = e => {
        const r = e.getBoundingClientRect(), style = getComputedStyle(e);
        return e.isConnected && r.width > 1 && r.height > 1 && r.top < innerHeight &&
            r.left < innerWidth && r.right > 0 && r.bottom > 0 &&
            !e.closest('[hidden],[aria-hidden=true]') && style.visibility === 'visible' &&
            Number(style.opacity) > 0 && (!e.checkVisibility ||
                e.checkVisibility({opacityProperty:true,visibilityProperty:true}));
    };
    const all = (s, root=document) => Array.from(root.querySelectorAll(s)).filter(visible);
    const clean = e => (e.innerText || '').trim();
    if (location.origin !== 'https://www.douyin.com' || window.top !== window ||
        location.hash || all('[role=dialog],dialog,iframe[src*="captcha"],iframe[src*="passport"],' +
        '[data-e2e*="login-modal"],[id*="captcha"],[class*="captcha"]').length ||
        all('button,[role=button],[data-e2e*="login"]').some(e =>
            /^(登录|立即登录|登录抖音|重新登录|扫码登录|登录[/]注册|请登录)$/.test(clean(e)))) return false;
"""

# No generic span/text fallback: a nickname or bio can look like a real account label.
_OWNER = _COMMON + r"""
    if (!/^\/user\/[A-Za-z0-9_-]+\/?$/.test(location.pathname)) return false;
    const roots = all('[data-e2e="user-info"],[data-e2e="user-info-container"]');
    const labels = all('[data-e2e="user-info-id"],[data-e2e="user-id"]');
    if (!roots.length || !labels.length) return null;
    if (labels.length !== 1) return false;
    const label = labels[0];
    const outside = '[data-e2e*="comment"],[data-e2e*="feed"],[data-e2e*="recommend"],' +
        '[data-e2e*="post-list"],[data-e2e*="nickname"],[data-e2e*="signature"]';
    if (label.closest(outside)) return false;
    const own = roots.some(root => root.contains(label) &&
        all('button,[role=button],[data-e2e="edit-profile"],[data-e2e="edit-user"]', root)
        .some(e => !e.closest(outside) && /^编辑(资料|个人资料|主页|个人信息|个人主页)$/.test(clean(e))));
    return own ? clean(label) : null;
}
"""

_VIDEO = _COMMON + r"""
    if (!/^\/(recommend\/?)?$/.test(location.pathname) ||
        !['','?recommend=1'].includes(location.search) || document.hidden ||
        all('[data-e2e*="live-player"],[data-e2e="comment-list"],[data-e2e="video-detail"]').length)
        return false;
    const videos = all('video').filter(v => {
        const r = v.getBoundingClientRect();
        return r.width > 150 && r.height > 150 && r.top < innerHeight/2 && r.bottom > innerHeight/2;
    });
    if (!videos.length) return null;
    if (videos.length !== 1) return false;
    const v = videos[0];
    const root = v.closest('[data-e2e="feed-active-video"],[data-e2e="feed-item"]');
    if (!root || !visible(root) || root.closest('[data-e2e*="comment"],[data-e2e*="live"]') ||
        all('[data-e2e*="advert"],[data-e2e="ad-tag"],[data-e2e*="live-card"]', root).length)
        return false;
    if (v.paused || v.ended || v.seeking || v.readyState < 2 || !v.videoWidth || !v.currentSrc)
        return null;
    if (!Number.isFinite(v.duration) || v.duration <= 0 || v.duration > 600) return false;
    const ids = new Set();
    const attr = root.getAttribute('data-aweme-id');
    if (attr) ids.add(attr);
    for (const link of all('a[href*="/video/"]', root)) {
        const u = new URL(link.href);
        const m = u.pathname.match(/^\/video\/(\d+)\/?$/);
        if (u.origin === location.origin && m) ids.add(m[1]);
    }
    if (!ids.size) return null;
    if (ids.size !== 1) return false;
    const text = sel => all(sel,root).filter(e => !e.closest('[data-e2e*="comment"]')).map(clean);
    const title = text('[data-e2e="video-desc"],[data-e2e="feed-video-desc"],[data-e2e="video-title"]')[0];
    const subs = text('[data-e2e="subtitle"],[data-e2e="video-subtitle"]');
    for (const track of Array.from(v.textTracks || [])) {
        if (['subtitles','captions'].includes(track.kind)) {
            for (const cue of Array.from(track.activeCues || [])) if (cue.text) subs.push(cue.text);
        }
    }
    return {id: [...ids][0], t:v.currentTime, duration:v.duration,
            title:(title || '').slice(0,320), subs:subs.join(' ').slice(0,400)};
}
"""


def _read(page, script, allowed, reason):
    _check(allowed)
    if len(page.context.pages) != 1:
        raise _Problem(reason)
    data = page.evaluate(script)
    if data is False:
        raise _Problem(reason)
    return data


def _wait(page, allowed, ms):
    _check(allowed)
    page.wait_for_timeout(ms)


def _verify(page, account, allowed):
    _check(allowed)
    page.goto(_SELF, wait_until="domcontentloaded")
    for _ in range(20):
        label = _read(page, _OWNER, allowed, _ID)
        if label is not None:
            match = re.fullmatch(r"抖音号\s*[:：]\s*([a-zA-Z0-9_.-]{1,64})", label)
            if match and match[1] == account:
                return
            break
        _wait(page, allowed, 400)
    raise _Problem(_ID)


def _clip(page, seen, allowed):
    first = last = None
    title = ""
    subs = []
    for _ in range(22):
        item = _read(page, _VIDEO, allowed, _PAUSED)
        if item is None or item["id"] in seen:
            if first is not None:
                break
            _wait(page, allowed, 350)
            continue
        t, duration = item["t"], item["duration"]
        if not (re.fullmatch(r"[0-9]{15,22}", item["id"]) and math.isfinite(duration)
                and 0 <= t <= duration <= 600):
            break
        if first is None:
            first = item
        elif (item["id"] != first["id"] or duration != first["duration"]
              or not 0 <= t - last <= 2):
            break
        last = t
        title = title or item["title"].strip()
        caption = item["subs"].strip()
        if caption and caption not in subs:
            subs.append(caption)
        if t - first["t"] >= 2:
            return item["id"], title, " ".join(subs)[:1000]
        _wait(page, allowed, 500)
    raise _Problem(_PAUSED)


def watch(profile: Path, account: str, allowed, emit) -> int:
    """One bounded session. A permission change is a normal early stop."""
    count = 0
    try:
        _check(allowed)
        if not isinstance(account, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", account):
            raise _Problem(_ID)
        with _browser(_profile(profile, False), False) as page:
            _verify(page, account, allowed)
            _check(allowed)
            page.goto(_FEED, wait_until="domcontentloaded")
            seen = set()
            for i in range(3):
                if i:
                    _check(allowed)
                    page.mouse.move(560, 420)
                    _check(allowed)
                    page.mouse.wheel(0, 800)
                    _wait(page, allowed, 700)
                video_id, title, subtitles = _clip(page, seen, allowed)
                seen.add(video_id)
                if title or subtitles:
                    _check(allowed)
                    emit(video_id, title, subtitles)
                    count += 1
    except _Stop:
        pass
    except _Problem as exc:
        raise RuntimeError(str(exc)) from None
    except Exception:
        raise RuntimeError(_ERROR) from None
    return count
