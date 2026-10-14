"""文件选择对话框的回归验证。

    ..\\.venv\\Scripts\\python.exe -X utf8 tests\\verify_picker.py

★ 这个测试是为一个具体故障写的：

    每次点「选择视频」都弹「位置不可用：...\\.cache\\home\\Desktop 不可用」

  根因：``start-server.ps1`` 把服务进程自己的 ``USERPROFILE`` 指向了
  ``.cache\\home``（本意是让 Paddle 缓存别落到 C 盘）。但 Windows 的通用文件
  对话框会用 ``%USERPROFILE%`` 下的外壳文件夹去填左侧导航栏，那个目录里
  只有缓存、没有 Desktop。实测 .NET 的 ``GetFolderPath('Desktop')``
  在这种情况下**直接返回空字符串**，对话框就崩在那儿。

  修法两条，这里各验一条：
    ① **启动脚本不再改 USERPROFILE**（这是真正的修复；引擎子进程由
       ``_build_env()`` 单独设置，那里才是需要它的地方）
    ② 对话框显式给一个**确定存在**的 initialdir，不依赖外壳文件夹兜底

  ⚠️ ② 是**体验改进**，不是 ① 的解药：外壳文件夹枚举不出来这件事，
     picker 兜不住 —— 只能靠 ① 解决。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

import picker                                              # noqa: E402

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


# --------------------------------------------------------------------------- #
section("① 启动脚本不得改 USERPROFILE / HOME")

ps1 = (APP / "start-server.ps1")
check("start-server.ps1 存在", ps1.is_file())

if ps1.is_file():
    text = ps1.read_text(encoding="utf-8-sig")
    body = re.sub(r"^\s*#.*$", "", text, flags=re.M)      # 去掉注释行再查

    # ★ 注释里会提到 USERPROFILE（解释为什么不能改），所以必须在剥掉注释后查
    check("没有 $env:USERPROFILE 赋值",
          not re.search(r"\$env:USERPROFILE\s*=", body),
          "找到了赋值语句" if re.search(r"\$env:USERPROFILE\s*=", body) else "")
    check("没有 $env:HOME 赋值",
          not re.search(r"\$env:HOME\s*=", body),
          "找到了赋值语句" if re.search(r"\$env:HOME\s*=", body) else "")
    check("仍然重定向 TEMP / TMP（这个不影响对话框）",
          all(k in body for k in ("TMPDIR", "TEMP", "TMP")))

    # PS 5.1 对无 BOM 的 UTF-8 .ps1 会按 GBK 解码，中文注释会变乱码
    raw = ps1.read_bytes()
    check("文件带 UTF-8 BOM（PS 5.1 需要）",
          raw[:3] == b"\xef\xbb\xbf", f"前 3 字节 {raw[:3].hex()}")

    # 引擎子进程仍然需要重定向 —— 那是在 _build_env() 里做的，别被误删
    recognizer_src = (APP.parent / "recognition-api" / "recognition_api"
                      / "recognizer.py")
    if recognizer_src.is_file():
        rtext = recognizer_src.read_text(encoding="utf-8")
        check("引擎子进程仍然重定向 USERPROFILE（_build_env）",
              'env["USERPROFILE"]' in rtext)

section("② 对话框必须拿到一个确定存在的初始目录")

default = picker._default_video_dir()
check("_default_video_dir() 返回了路径", bool(default), str(default))
check("  而且这个目录真实存在",
      bool(default) and Path(default).is_dir(), str(default))

section("③ 就算 USERPROFILE 指向一个「残缺的主目录」也不能出错")

# 造一个像 .cache\home 那样、只有缓存没有外壳文件夹的假主目录
fake_home = APP / ".cache" / "picker-test" / "home"
(fake_home / ".paddlex").mkdir(parents=True, exist_ok=True)

saved = {k: os.environ.get(k) for k in ("USERPROFILE", "HOME")}
try:
    os.environ["USERPROFILE"] = str(fake_home)
    os.environ["HOME"] = str(fake_home)

    fallen_back = picker._default_video_dir()
    check("仍然返回了一个路径（不会返回空）", bool(fallen_back), str(fallen_back))
    check("  而且它真实存在",
          bool(fallen_back) and Path(fallen_back).is_dir(), str(fallen_back))
    # ★ 注意这里**不**断言"不能返回伪主目录本身"。
    #   伪主目录只要存在，它就是一个合法的起始目录 —— 返回它不算错。
    #   真正让对话框崩掉的是"外壳文件夹（Desktop 等）枚举不出来"，
    #   那只能靠**不改 USERPROFILE** 解决，不是 picker 能兜住的。
    #   这里只保证一件事：对话框不会拿到空路径。
    check("  返回的不是空字符串（对话框不会因此退化）",
          bool(fallen_back and fallen_back.strip()), repr(fallen_back))
finally:
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

section("④ 对话框脚本能被编译，并且认识 initialdir")

code = picker._DIALOG_CODE
try:
    compile(code, "<dialog>", "exec")
    check("_DIALOG_CODE 语法正确", True)
except SyntaxError as exc:
    check("_DIALOG_CODE 语法正确", False, str(exc))

check("脚本从 sys.argv[1] 取初始目录", "sys.argv[1]" in code)
check("把 initialdir 传给了 askopenfilename", "initialdir" in code)
check("仍然限制了文件类型（.mp4 / 全部）",
      "*.mp4" in code and "所有文件" in code)

section("⑤ 初始目录会被当作参数传给子进程")

import inspect                                             # noqa: E402

source = inspect.getsource(picker.choose_video)
check("choose_video 里调用了 _default_video_dir()",
      "_default_video_dir()" in source)
check("命令里追加了初始目录", "command.append(initial)" in source)

# --------------------------------------------------------------------------- #
print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项")
print("=" * 76)
raise SystemExit(1 if failed else 0)
