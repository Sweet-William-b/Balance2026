"""同一数据目录只允许一个服务进程，避免把活跃任务误判为中断。"""
import os
from db import data_dir


class InstanceLock:
    def __init__(self):
        directory = data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        self.file = (directory / ".service.lock").open("a+b")
        self.file.seek(0, 2)
        if self.file.tell() == 0:
            self.file.write(b"0"); self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise RuntimeError("该数据目录已有服务运行，请关闭旧服务后重试")

    def close(self):
        self.file.close()
