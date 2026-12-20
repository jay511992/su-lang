"""调试器协议行可靠传递，普通输出按行数与字符数保留最近记录。"""

import queue
import re
from collections import OrderedDict, deque
from collections.abc import Callable, Iterator
from threading import Condition


def mi_output(line: str) -> bool:
    return line.startswith("[调试输出] ") or re.match(r'^\d*[@~&]"', line) is not None


class ResponseQueue:
    MAX_LINES = 4096
    MAX_CHARS = 1024 * 1024

    def __init__(self, is_output: Callable[[str], bool] = mi_output) -> None:
        self._is_output = is_output
        self._ready = Condition()
        self.clear()

    def clear(self) -> None:
        self._lines: OrderedDict[int, str] = OrderedDict()
        self._output: deque[int] = deque()
        self._serial = self._chars = self._lost = 0
        self._closed = self.drained = False

    def __iter__(self) -> Iterator[str]:
        with self._ready:
            return iter(tuple(self._lines.values()))

    def finish(self) -> None:
        with self._ready:
            self._closed = True
            self._ready.notify_all()

    def put(self, line: str) -> None:
        with self._ready:
            if self._closed:
                return
            output = self._is_output(line)
            if output and len(line) > self.MAX_CHARS:
                self._lost += 1
                self._ready.notify()
                return
            self._serial += 1
            self._lines[self._serial] = line
            if output:
                self._output.append(self._serial)
                self._chars += len(line)
                # 按序号直接删除最早的输出，避免扫描或挤掉穿插其中的协议通知。
                while len(self._output) > self.MAX_LINES or self._chars > self.MAX_CHARS:
                    self._chars -= len(self._lines.pop(self._output.popleft()))
                    self._lost += 1
            self._ready.notify()

    def empty(self) -> bool:
        with self._ready:
            return not (self._lines or self._lost)

    def _take(self, *, report: bool = True) -> str | None:
        if report and self._lost:
            lost, self._lost = self._lost, 0
            return f"[调试输出] 输出积压，已省略 {lost} 行"
        if self._lines:
            key, line = self._lines.popitem(last=False)
            if self._output and self._output[0] == key:
                self._output.popleft()
                self._chars -= len(line)
            return line
        self.drained = self._closed
        return None

    def available(self, limit: int = 512) -> Iterator[str]:
        # 一次取出快照，释放锁后再交给界面解析。
        with self._ready:
            batch = []
            for _ in range(limit):
                line = self._take()
                if line is None:
                    break
                batch.append(line)
        return iter(batch)

    def response(self, remaining: float) -> str:
        with self._ready:
            if not self._ready.wait_for(lambda: bool(self._lines or self._closed), remaining):
                raise queue.Empty
            line = self._take(report=False)
            if line is None:
                raise ValueError("调试器输出已关闭")
            return line
