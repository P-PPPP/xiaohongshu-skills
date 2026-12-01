"""当前登录用户的收藏 / 点赞列表。

小红书个人主页 Tab 数据统一放在 ``__INITIAL_STATE__.user.notes`` 中，
每个 Tab 对应一个数组，索引由 ``user.activeTab.index`` 指定：
收藏 = fav（子 Tab=note），点赞 = liked。
"""

from __future__ import annotations

import json
import logging
import time

from .cdp import Page
from .errors import NoFeedsError, NotLoggedInError, XHSError
from .types import Feed
from .urls import make_my_profile_tab_url

logger = logging.getLogger(__name__)

_GET_LOGIN_USER_JS = """
(() => {
    const u = (window.__INITIAL_STATE__ || {}).user || {};
    const ref = u.userInfo;
    const info = ref && (ref.value !== undefined ? ref.value : ref._value);
    if (!info || !info.userId) return "";
    return JSON.stringify({userId: info.userId, xsecToken: info.xsecToken || ""});
})()
"""

_GET_ACTIVE_TAB_JS = """
(() => {
    const u = (window.__INITIAL_STATE__ || {}).user || {};
    const ref = u.activeTab;
    const tab = ref && (ref.value !== undefined ? ref.value : ref._value);
    if (!tab || typeof tab.index !== "number") return -1;
    return tab.index;
})()
"""

_VALID_TABS = ("fav", "liked")


def _get_tab_notes_js(index: int) -> str:
    """构建提取指定 Tab 笔记数组的 JS。"""
    return f"""
(() => {{
    const u = (window.__INITIAL_STATE__ || {{}}).user || {{}};
    const ref = u.notes;
    const notes = ref && (ref.value !== undefined ? ref.value : ref._value);
    if (!notes || !notes[{index}] || !notes[{index}].length) return "";
    return JSON.stringify(notes[{index}]);
}})()
"""


def get_login_user(page: Page) -> tuple[str, str]:
    """读取当前登录用户的 userId 与 xsecToken。

    Returns:
        (userId, xsecToken)

    Raises:
        NotLoggedInError: 未登录。
    """
    result = page.evaluate(_GET_LOGIN_USER_JS)
    if not result:
        raise NotLoggedInError()
    data = json.loads(result)
    user_id = data.get("userId", "")
    if not user_id:
        raise NotLoggedInError()
    return user_id, data.get("xsecToken", "")


def list_my_collection(page: Page, tab: str, max_items: int = 100) -> list[Feed]:
    """获取登录用户指定 Tab 的笔记列表。

    Args:
        page: CDP / Bridge 页面对象。
        tab: "fav"（收藏）或 "liked"（点赞）。
        max_items: 最多返回条数，用于限制滚动加载次数。

    Raises:
        ValueError: tab 非法。
        NotLoggedInError: 未登录。
        NoFeedsError: 未捕获到笔记数据。
    """
    if tab not in _VALID_TABS:
        raise ValueError(f"不支持的 Tab: {tab}")

    user_id, xsec_token = get_login_user(page)
    page.navigate(make_my_profile_tab_url(user_id, xsec_token, tab))
    page.wait_for_load()
    page.wait_dom_stable()
    time.sleep(1)

    tab_index = page.evaluate(_GET_ACTIVE_TAB_JS)
    if not isinstance(tab_index, int) or tab_index < 0:
        raise NoFeedsError()
    notes_js = _get_tab_notes_js(tab_index)

    # 等待 Tab 数据加载
    raw = ""
    for _ in range(20):
        result = page.evaluate(notes_js)
        if result:
            raw = result
            break
        time.sleep(0.5)
    if not raw:
        raise NoFeedsError()

    feeds = [Feed.from_dict(f) for f in json.loads(raw)]

    # 滚动加载更多，直到达到上限或数据不再增加
    while len(feeds) < max_items:
        before = len(feeds)
        page.scroll_to_bottom()
        time.sleep(1.5)
        result = page.evaluate(notes_js)
        if not result:
            break
        feeds = [Feed.from_dict(f) for f in json.loads(result)]
        if len(feeds) <= before:
            break

    logger.info("Tab=%s 共获取 %d 条笔记", tab, min(len(feeds), max_items))
    return feeds[:max_items]


# ─── 导出当前页面已加载的数据（不重新导航） ───────────────────────────


_EXPORT_HELPERS = """
  function unwrap(v) {
    return (v && typeof v === 'object' && '__v_isRef' in v) ? v._value : v;
  }
  function slim(f) {
    var nc = f.noteCard || {};
    var iu = nc.interactInfo || {};
    var u = nc.user || {};
    return {
      id: f.id || nc.noteId || "",
      xsecToken: f.xsecToken || nc.xsecToken || "",
      index: f.index || 0,
      displayTitle: nc.displayTitle || "",
      type: nc.type || "",
      user: {userId: u.userId || "", nickname: u.nickname || u.nick_name || ""},
      interactInfo: {
        likedCount: iu.likedCount || "",
        collectedCount: iu.collectedCount || "",
        commentCount: iu.commentCount || "",
        sharedCount: iu.sharedCount || ""
      },
      cover: (nc.cover || {}).urlDefault || (nc.cover || {}).url || ""
    };
  }
"""

_GET_LOADED_TAB_JS = "(() => {" + _EXPORT_HELPERS + """
  var u = (window.__INITIAL_STATE__ || {}).user || {};
  var tab = unwrap(u.activeTab) || {};
  var notes = unwrap(u.notes) || [];
  var data = notes[tab.index] || [];
  return JSON.stringify({url: location.href, query: tab.query, total: data.length});
})()"""

_GET_LOADED_BATCH_JS = "(() => {" + _EXPORT_HELPERS + """
  var u = (window.__INITIAL_STATE__ || {}).user || {};
  var tab = unwrap(u.activeTab) || {};
  var notes = unwrap(u.notes) || [];
  var data = notes[tab.index] || [];
  return JSON.stringify({
    url: location.href,
    query: tab.query,
    total: data.length,
    feeds: data.slice(START, END).map(slim)
  });
})()"""


def _evaluate_with_retry(page: Page, js: str, attempts: int = 4) -> dict:
    """执行 JS，扩展断连后等待自动重连并重试。"""
    for attempt in range(attempts):
        try:
            raw = page.evaluate(js)
            return json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            if attempt == attempts - 1:
                raise
            logger.warning("扩展连接中断，等待重连（第 %d 次）", attempt + 1)
            time.sleep(2)
    raise XHSError("扩展持续断开，无法读取页面数据")


def export_loaded_tab(page: Page, output: str, batch_size: int = 80) -> dict:
    """导出当前页面已加载的 Tab 数据到 JSON 文件（不重新导航）。

    分批读取以规避桥接服务的 1MB 单消息限制，适用于用户已手动
    滚动加载大量内容、不希望重新抓取的场景。

    Args:
        page: CDP / Bridge 页面对象。
        output: 输出 JSON 文件路径。
        batch_size: 每批条数，默认 80。

    Returns:
        含 count / output / tab 等字段的结果字典。
    """
    from datetime import datetime
    from pathlib import Path

    probe = _evaluate_with_retry(page, _GET_LOADED_TAB_JS)
    total = probe.get("total", 0)
    if not total:
        raise NoFeedsError()
    tab = probe.get("query", "")
    logger.info("当前 Tab=%s，已加载 %d 条，开始导出", tab, total)

    feeds: list[dict] = []
    for start in range(0, total, batch_size):
        end = min(start + batch_size, total)
        js = _GET_LOADED_BATCH_JS.replace("START", str(start)).replace("END", str(end))
        chunk = _evaluate_with_retry(page, js)
        if chunk.get("query") != tab or chunk.get("total") != total:
            raise XHSError("页面状态发生变化，导出已中止")
        feeds.extend(chunk.get("feeds", []))

    result = {
        "exported_from": "当前浏览器页面内存（直接读取，未重新导航）",
        "page_url": probe.get("url", ""),
        "tab": tab,
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "count": len(feeds),
        "output": str(Path(output).resolve()),
    }
    payload = {**result, "feeds": feeds}
    Path(output).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("已导出 %d 条到 %s", len(feeds), result["output"])
    return result
