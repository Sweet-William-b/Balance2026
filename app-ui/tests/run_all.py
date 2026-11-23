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
    ("tests/verify_visual_prefill.py", "视觉候选预填 · 分组、精度、人工核对与提交"),
    ("tests/verify_task_cancel.py", "任务中止 · 排队、进程终止、权限与并发"),
    ("tests/verify_video_preview.py", "选中视频预览 · 鉴权、Range、识别期间与恢复"),
    ("tests/verify_acceptance.py", "验收缺陷 · 业务拦截、核对、历史版本、PDF、迁移"),
    ("db/verify_schema.py",       "P0 · 表结构、约束、触发器"),
    ("db/verify_migrate.py",      "P0 · 连接层、迁移、事务、备份"),
    ("tests/verify_picker.py",    "P1 · 文件对话框（位置不可用那个 bug）"),
    ("tests/verify_ui_style.py",  "P1 · 视觉规范：微软雅黑 + 对比度"),
    ("tests/verify_ui_static.py", "P1 · 前端静态一致性 + 权限矩阵"),
    ("tests/verify_p1_auth.py",   "P1 · 认证、会话、越权、人员管理"),
    ("tests/verify_p1_seed.py",   "P1 · 内置初始账户"),
    ("tests/verify_p1_admin.py",  "P1 · 人员管理 / 审计查询 / 备份"),
    ("tests/verify_p3_records.py", "P3/P4/P5 · 记录、判定与复核"),
    ("tests/verify_p2_workflow.py", "P2 · 使用前条件与受控更正"),
    ("tests/verify_p6_balance.py", "P6 · 天平清单与砝码套装"),
    ("tests/verify_v1_api.py",    "手机接口 · /api/v1 协议与任务"),
    ("tests/verify_media.py",     "视频查看 · Range/HEAD/鉴权"),
    ("tests/verify_p1_http.py",   "P1 · 真实 HTTP 端到端"),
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
