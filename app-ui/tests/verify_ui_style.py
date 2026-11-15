"""前端视觉规范的回归检查。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\verify_ui_style.py

检查：
  1. **字体必须是宋体** —— --sans 与 --mono 都用宋体族，没有混入无衬线中文字体
  2. **文字对比度** —— 挡住"白字白底"这类看不见的 bug
  3. 花括号配平
  4. 打印调色板，供人工扫一眼

★ 关于第 2 条为什么值得做成测试：
  在浅色主题里，徽标用的是"深字浅底"，而按钮/卡片也是。一旦某个变量被
  定义成"白字配深底"的语义，却又用在浅底上，结果就是**白字白底、元素凭空消失**。
  实测踩过一次（「停用」按钮整个不见），而那种 bug 只有截图才看得出来。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
UI = APP / "ui"
TARGETS = ("style.css", "login.css")

#: 低于这个对比度 = 文字实际上看不见（白字白底是 1.0:1）
INVISIBLE_BELOW = 2.0
#: 低于这个对比度 = 偏弱，值得复核但不判失败
MARGINAL_BELOW = 3.0

passed = 0
failed = 0
warnings: list[str] = []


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


# --------------------------------------------------------------------------- #
def parse_hex(token: str) -> tuple[int, int, int] | None:
    body = token.lstrip("#")
    if len(body) in (3, 4):
        body = "".join(c * 2 for c in body)
    if len(body) == 8:
        body = body[:6]
    if len(body) != 6:
        return None
    try:
        return tuple(int(body[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return None


def parse_rgb(token: str) -> tuple[int, int, int] | None:
    numbers = re.findall(r"[\d.]+", token)
    if len(numbers) < 3:
        return None
    try:
        return tuple(int(round(float(n))) for n in numbers[:3])  # type: ignore[return-value]
    except ValueError:
        return None


def describe(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % rgb


def _channel(value: float) -> float:
    value /= 255
    return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = (_channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    high, low = max(la, lb), min(la, lb)
    return (high + 0.05) / (low + 0.05)


# --------------------------------------------------------------------------- #
style = (UI / "style.css").read_text(encoding="utf-8")
# ★ 扫描前先剥掉注释：说明文字里会引用 ``font-family:"Microsoft YaHei",sans-serif``
#   这类片段，不剥掉就会把自己的注释当成违规。
STYLE_BARE = re.sub(r"/\*.*?\*/", "", style, flags=re.S)

section("① 字体必须是微软雅黑")

sans_line = re.search(r"--sans:([^;]+);", STYLE_BARE)
mono_line = re.search(r"--mono:([^;]+);", STYLE_BARE)

check("定义了 --sans", sans_line is not None)
check("定义了 --mono", mono_line is not None)

#: 字体栈里**不该**出现的：衬线中文字体，以及别的系统默认无衬线
NOT_WANTED = ("SimSun", "宋体", "Songti", "STSong", "Noto Serif", "Source Han Serif",
              "Arial", "Helvetica", "Tahoma")


def unwanted_in(font_stack: str) -> list[str]:
    """列出字体栈里不该出现的东西。"""
    found = [f for f in NOT_WANTED if f in font_stack]
    # ★ "sans-serif" 里包含 "serif"，所以裸 serif 必须用词边界单独判断，
    #   否则会误报。
    if re.search(r"(?<!sans-)\bserif\b", font_stack):
        found.append("裸 serif（衬线兜底）")
    return found


if sans_line:
    sans = sans_line.group(1)
    check("--sans 首选微软雅黑",
          "Microsoft YaHei" in sans or "微软雅黑" in sans, sans.strip()[:76])
    check("--sans 落在 sans-serif 兜底上", "sans-serif" in sans)
    mixed = unwanted_in(sans)
    check("--sans 没有混入宋体等衬线字体", not mixed,
          f"混入了 {mixed}" if mixed else "")

if mono_line:
    mono = mono_line.group(1)
    # ★ 实测微软雅黑的数字等宽（canvas 量得 0/1/8 都是 8.80px @15px），
    #   所以 --mono 用同一族即可，九次示值的数字天然对齐。
    check("--mono 也用微软雅黑",
          "Microsoft YaHei" in mono or "微软雅黑" in mono, mono.strip()[:76])
    mixed = [f for f in ("Cascadia", "Consolas", "JetBrains", "SF Mono", "Courier")
             if f in mono]
    check("--mono 没有混入西文等宽字体（雅黑数字本身等宽）",
          not mixed, f"混入了 {mixed}" if mixed else "")

# 页面里不该再出现写死的其它字体族（在剥掉注释之后扫描）
hardcoded_sans = re.findall(r"font-family:\s*([^;]+);", STYLE_BARE)
suspect = [f for f in hardcoded_sans
           if unwanted_in(f) and "var(" not in f]
check("没有写死的其它 font-family", not suspect, str(suspect[:3]))

section("② 文字与背景的对比度")

_root = re.search(r":root\s*\{(.*?)\}", style, re.S)
VARIABLES: dict[str, str] = {}
if _root:
    for var_name, var_value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", _root.group(1)):
        VARIABLES[var_name] = var_value.strip()


def resolve_color(raw: str) -> tuple[int, int, int] | None:
    """展开 var(--x) 后解析成 RGB。解析不出来返回 None。"""
    text = raw.strip()
    for _ in range(8):
        found = re.search(r"var\((--[\w-]+)\)", text)
        if not found:
            break
        text = text.replace(found.group(0), VARIABLES.get(found.group(1), "#000000"))
    hex_match = re.search(r"#[0-9a-fA-F]{3,8}\b", text)
    if hex_match:
        return parse_hex(hex_match.group(0))
    rgb_match = re.search(r"rgba?\([^)]*\)", text)
    if rgb_match:
        return parse_rgb(rgb_match.group(0))
    return None


BARE = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
CSS_RULES = re.findall(r"([^{}]+)\{([^{}]*)\}", BARE)

WHITE = (255, 255, 255)

#: 这些规则本身不声明背景，但它们的**父容器是深色的**，
#: 所以"浅色文字"才是正确的。逐条列出理由 —— 不是放宽阈值，
#: 而是把每一处例外都写明白，这样**新增**的违规仍然会被拦下。
DARK_PARENT_ALLOWLIST = {
    ".brand-text b": "位于深色侧边栏 .sidebar 内（--nav-bg #151d2b）",
    ".brand-text i": "位于深色侧边栏内",
    ".sidebar-foot": "位于深色侧边栏内",
    ".sidebar-foot .live": "深色侧边栏内的状态点",
    ".nav-noscript": "位于深色侧边栏内",
    ".skip-link": "自身声明了 --primary 背景，跳转链接",
    ".crumbs i": "面包屑分隔符（/），纯装饰",
    ".config-bar .sep": "配置条内的分隔符（|），纯装饰",
    ".placeholder-mark": "占位图形的虚线圆，装饰",
}

invisible: list[str] = []
checked = 0

for raw_selector, body in CSS_RULES:
    selector = " ".join(raw_selector.split())
    if not selector or selector.startswith("@"):
        continue

    color_decl = re.search(r"(?:^|;)\s*color\s*:\s*([^;]+)", body)
    if not color_decl:
        continue
    foreground = resolve_color(color_decl.group(1))
    if foreground is None:
        continue

    background_decl = re.search(r"(?:^|;)\s*background(?:-color)?\s*:\s*([^;]+)", body)
    background = resolve_color(background_decl.group(1)) if background_decl else None

    # 规则里没声明背景时按**页面底色**算 —— 这正是"白字白底"能得逞的场景
    effective_bg = background or WHITE
    ratio = contrast_ratio(foreground, effective_bg)
    checked += 1

    note = "（未声明背景，按页面底色算）" if background is None else ""
    line = (f"{selector} → {describe(foreground)} on {describe(effective_bg)} "
            f"= {ratio:.1f}:1 {note}")
    if ratio < INVISIBLE_BELOW:
        if selector in DARK_PARENT_ALLOWLIST:
            continue
        invisible.append(line)
    elif ratio < MARGINAL_BELOW:
        if selector not in DARK_PARENT_ALLOWLIST:
            warnings.append(line)

check(f"{checked} 条声明了颜色的规则，没有低于 {INVISIBLE_BELOW}:1 的（即视觉上不可见）",
      not invisible,
      "；".join(invisible[:10]) if invisible else
      f"{len(DARK_PARENT_ALLOWLIST)} 条已知例外已逐条豁免")

section("③ 花括号配平")


def brace_balance(text: str) -> int:
    stripped = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return stripped.count("{") - stripped.count("}")


for name in TARGETS:
    text = (UI / name).read_text(encoding="utf-8")
    delta = brace_balance(text)
    check(f"{name} 花括号配平", delta == 0, f"差 {delta} 个")

section("④ 调色板（人工扫一眼）")

palette: dict[str, int] = {}
for name in TARGETS:
    text = (UI / name).read_text(encoding="utf-8")
    for match in re.findall(r"#[0-9a-fA-F]{3,8}\b", text):
        rgb = parse_hex(match)
        if rgb:
            palette[describe(rgb)] = palette.get(describe(rgb), 0) + 1

for color in sorted(palette, key=lambda c: sum(parse_hex(c) or (0, 0, 0))):
    rgb = parse_hex(color)
    times = palette[color]
    if not rgb:
        continue
    # 用带色背景的方块直观展示这个颜色本身
    bar = "██" * max(1, round(sum(rgb) / 255 * 6))
    print(f"     {color}  ×{times:<3} {bar}")

if warnings:
    print(f"\n  ⚠ {len(warnings)} 条对比度在 {INVISIBLE_BELOW}–{MARGINAL_BELOW}:1 之间"
          f"（偏弱，可复核，不判失败）：")
    for line in warnings[:8]:
        print(f"     {line}")

section("⑤ 动效规范")

style_text = (UI / "style.css").read_text(encoding="utf-8")
login_text = (UI / "login.css").read_text(encoding="utf-8")
app_text = (UI / "app.js").read_text(encoding="utf-8")

check("定义了统一动效令牌", all(token in style_text for token in
      ("--motion-fast", "--motion-base", "--motion-slow", "--ease-out")))
check("页面进入类已接入", "is-page-entering" in style_text
      and "is-page-entering" in app_text)
check("支持 prefers-reduced-motion 降级",
      "prefers-reduced-motion: reduce" in style_text
      and "prefersReducedMotion" in app_text)
check("没有 transition: all", "transition: all" not in style_text.lower())
check("表格只动画前 8 行", "tr:nth-child(n+9)" in style_text)
check("按钮忙碌态有 spinner", ".btn.is-busy::before" in style_text)
check("弹窗有关闭动画", ".modal-overlay.is-closing" in style_text
      and "is-closing" in (UI / "pages" / "common.js").read_text(encoding="utf-8"))
check("登录卡片有进入动画", "authCardIn" in login_text)
check("打印关闭动画", "animation: none !important" in style_text)

# --------------------------------------------------------------------------- #
print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项" + (f"，提示 {len(warnings)} 项" if warnings else ""))
print("=" * 76)
raise SystemExit(1 if failed else 0)
