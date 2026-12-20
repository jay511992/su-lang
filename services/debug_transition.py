"""原生调试器生命周期任务。工作线程不访问界面对象。"""

from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event, Thread
from typing import Literal


@dataclass
class DebugTransition:
    action: Literal["启动", "重启", "停止"]
    done: Event = field(default_factory=Event)
    cancelled: Event = field(default_factory=Event)
    error: str = ""

    def start(self, operation: Callable[[], None]) -> None:
        def run() -> None:
            try:
                operation()
            except Exception as error:  # noqa: BLE001
                # 线程异常必须交给界面报告，不能把异常结束当作成功。
                self.error = str(error) or type(error).__name__
            finally:
                self.done.set()

        Thread(target=run, name="SuLang-DebugTransition", daemon=False).start()
