"""前端静态一致性检查。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\verify_ui_static.py

检查三件事：
  1. JS 里 ``$('id')`` / ``getElementById('id')`` 引用的 id，必须在对应 HTML 里存在
  2. HTML 里 ``<link>`` / ``<script>`` 引用的文件必须真的存在
  3. 服务端权限矩阵里出现的菜单 key，必须和前端的一致

★ 这一类检查能抓到"改名漏改"——例如把 ``btn-exit`` 改成 ``btn-logout``
  却只在 HTML 里改了。运行时才报 ``Cannot read properties of null``，
  而且要点到那个按钮才触发。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

UI = APP / "ui"

#: (JS 文件, 对应 HTML)
PAIRS = (("app.js", "index.html"), ("login.js", "login.html"), ("workbench.js", "index.html"), ("review-flow.js", "index.html"), ("record-tools.js", "index.html"))

passed = 0
failed = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global passed, failed
    if ok:
        passed += 1
        print(f"  ✅ {label}" + (f"  —— {detail}" if detail else ""))
    else:
        failed += 1
        print(f"  ❌ {label}" + (f"  —— {detail}" if detail else ""))


def section(title: str) -> None:
    print("\n" + "=" * 76)
    print(title)
    print("=" * 76)


def ids_in_html(text: str) -> set[str]:
    return set(re.findall(r'\bid="([^"]+)"', text))


def ids_used_in_js(text: str) -> set[str]:
    return (set(re.findall(r"\$\('([^']+)'\)", text))
            | set(re.findall(r"\bq\('([^']+)'\)", text))
            | set(re.findall(r"getElementById\('([^']+)'\)", text)))


# --------------------------------------------------------------------------- #
section("① JS 引用的 id 必须存在于对应 HTML")

for js_name, html_name in PAIRS:
    js_path, html_path = UI / js_name, UI / html_name
    if not js_path.is_file() or not html_path.is_file():
        check(f"{js_name} / {html_name} 都存在", False, "文件缺失")
        continue

    used = ids_used_in_js(js_path.read_text(encoding="utf-8"))
    defined = ids_in_html(html_path.read_text(encoding="utf-8"))
    missing = sorted(used - defined)

    check(f"{js_name} 引用的 {len(used)} 个 id 都在 {html_name} 里",
          not missing,
          f"缺失：{missing}" if missing else f"{html_name} 共定义 {len(defined)} 个 id")

    # 反过来：JS 里出现但 HTML 里没有的 id 字符串（宽松检查，只提示）
    orphans = sorted(i for i in re.findall(r"'([a-z][a-z0-9-]{2,})'", js_path.read_text(encoding="utf-8"))
                     if i in defined and i not in used)
    if orphans:
        print(f"     （{html_name} 里未被 JS 直接引用的 id：{len(orphans)} 个）")


section("② HTML 引用的静态文件必须存在")

for html_name in ("index.html", "login.html"):
    html_path = UI / html_name
    text = html_path.read_text(encoding="utf-8")
    refs = (re.findall(r'<link[^>]+href="([^"#]+)"', text)
            + re.findall(r'<script[^>]+src="([^"#]+)"', text)
            + re.findall(r'<img[^>]+src="([^"#]+)"', text))
    refs = [r for r in refs if not r.startswith(("http://", "https://", "//", "data:"))]
    refs = [r.split("?", 1)[0] for r in refs]
    missing = [r for r in refs if not (UI / r).is_file()]
    check(f"{html_name} 引用的 {len(refs)} 个文件都存在",
          not missing,
          f"缺失：{missing}" if missing else ", ".join(refs))


section("③ 前端菜单 key 与服务端权限矩阵一致")

from services import security  # noqa: E402

server_keys = {item["key"] for group in security.MENU_GROUPS for item in group["items"]}
app_js = (UI / "app.js").read_text(encoding="utf-8")
front_implemented = set(re.findall(r"IMPLEMENTED_PAGES\s*=\s*new Set\(\[([^\]]*)\]\)", app_js))
if front_implemented:
    keys = set(re.findall(r"'([^']+)'", front_implemented.pop()))
else:
    keys = set()

check("前端标为「已实现」的 key 都在服务端目录里",
      keys <= server_keys,
      f"多出来的：{sorted(keys - server_keys)}" if keys - server_keys else str(sorted(keys)))

section("④ 三个角色的目录结构必须完全相同（FR-AUTH-02）")

menus = {role: security.build_menu(role) for role in security.ROLE_ORDER}
shapes = set()
for role, menu in menus.items():
    shapes.add(tuple((g["key"], tuple(i["key"] for i in g["items"])) for g in menu))
check("三个角色的分组与条目完全一致", len(shapes) == 1, f"{len(shapes)} 种不同结构")
check("分组顺序是 工作台 / 复核 / 配置",
      [g["key"] for g in menus["admin"]] == ["workbench", "review", "config"])
check("每个角色都有默认入口",
      all(security.landing_route(r).startswith("#/") for r in security.ROLE_ORDER))

section("⑤ 服务端每个受保护接口都声明了权限")

from api import routes as api_routes  # noqa: E402

undeclared = [f"{r.method} {r.pattern}" for r in api_routes.ROUTES
              if not r.public and not r.permissions and not r.any_authenticated]
check("没有「权限未声明」的接口（要么有权限，要么显式标记 any_authenticated）",
      not undeclared,
      f"以下接口未声明：{undeclared}" if undeclared else
      f"{len(api_routes.ROUTES)} 个接口，公开 {len(api_routes.public_routes())} 个，"
      f"登录即可 {sum(1 for r in api_routes.ROUTES if r.any_authenticated)} 个")

# 每个声明过的权限都必须真的被某个角色拥有，否则是永远打不开的死接口
all_permissions = {p for r in api_routes.ROUTES for p in r.permissions}
granted = set().union(*security.PERMISSIONS.values())
check("声明的权限都有角色拥有",
      all_permissions <= granted,
      f"无人拥有的权限：{sorted(all_permissions - granted)}" if all_permissions - granted
      else f"{len(all_permissions)} 个权限")

section("⑥ 公开接口清单（人工核对，防止敏感接口被暴露）")

for route in api_routes.public_routes():
    print(f"     {route.method:5} {route.pattern}")

# --------------------------------------------------------------------------- #
print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项")
print("=" * 76)
raise SystemExit(1 if failed else 0)
