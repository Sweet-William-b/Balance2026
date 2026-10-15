"""一键跑全部回归测试。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\run_all.py

每个测试都在**临时库**上跑，跑完自动清理，不碰 data/ 下的真实数据。
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parent.parent

#: (脚本相对路径, 说明)
SUITE = (
    ("db/verify_schema.py",       "P0 · 表结构、约束、触发器"),
    ("db/verify_migrate.py",      "P0 · 连接层、迁移、事务、备份"),
    ("tests/verify_picker.py",    "P1 · 文件对话框（位置不可用那个 bug）"),
    ("tests/verify_ui_style.py",  "P1 · 视觉规范：微软雅黑 + 对比度"),
    ("tests/verify_ui_static.py", "P1 · 前端静态一致性 + 权限矩阵"),
    ("tests/test_ui_behavior.py", "前端记录切换与视频隔离"),
    ("tests/verify_p1_auth.py",   "P1 · 认证、会话、越权、人员管理"),
    ("tests/verify_p1_seed.py",   "P1 · 内置初始账户"),
    ("tests/verify_p1_http.py",   "P1 · 真实 HTTP 端到端"),
    ("tests/test_workbench.py",   "配置、九次草稿、迁移与任务可靠性"),
    ("tests/test_review_workflow.py", "判定、放行、提交复核与受控更正"),
    ("tests/test_review_http.py", "复核状态机真实 HTTP 与独立 Cookie"),
    ("tests/test_query_export_audit.py", "组合查询、正式 PDF、审计权限与失败重试"),
    ("tests/test_ui_features.py", "真实浏览器查询、审计与 PDF 下载"),
)


def main() -> int:
    python = sys.executable
    results: list[tuple[str, bool, float, str]] = []

    for relative, title in SUITE:
        script = APP / relative
        print(f"\n{'━' * 76}")
        print(f"▶ {title}")
        print(f"  {relative}")
        print("━" * 76)

        started = time.time()
        completed = subprocess.run(
            [python, "-X", "utf8", str(script)],
            cwd=str(APP), capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        elapsed = time.time() - started
        output = (completed.stdout or "") + (completed.stderr or "")

        # 只回显失败行和最后的统计，避免刷屏
        for line in output.splitlines():
            if "❌" in line or "通过 " in line or "Traceback" in line or "Error" in line:
                print(f"  {line.strip()}")
        if "❌" not in output and "通过 " not in output:
            print(output[-1200:])

        results.append((title, completed.returncode == 0, elapsed, relative))

    print(f"\n{'═' * 76}")
    print("汇总")
    print("═" * 76)
    ok_count = 0
    for title, ok, elapsed, relative in results:
        mark = "✅" if ok else "❌"
        if ok:
            ok_count += 1
        print(f"  {mark}  {title:<38} {elapsed:6.1f}s")
    print("─" * 76)
    print(f"  {ok_count}/{len(results)} 个测试脚本通过")
    print("═" * 76)
    return 0 if ok_count == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
