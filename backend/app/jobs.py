import asyncio, threading
from PyQt6.QtCore import QThread, pyqtSignal
from .diagnostics import log_exception


class Cancelled(Exception):
    pass


class CancelToken:
    def __init__(self):
        self.event = threading.Event()

    def check(self):
        if self.event.is_set():
            raise Cancelled("已停止当前任务")


class JobRunner(QThread):
    progress = pyqtSignal(str)
    done = pyqtSignal(object)
    failed = pyqtSignal(object)
    idle = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.loop = None
        self.ready = threading.Event()
        self.token = None
        self.busy = False
        self._task = None

    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.ready.set()
        self.loop.run_forever()
        self.loop.close()

    def submit(self, work):
        if self.busy:
            raise ValueError("请等待当前任务完成")
        self.ready.wait(3)
        if self.loop is None:
            raise ValueError("后台工作线程尚未就绪")
        self.busy = True
        self.token = CancelToken()

        async def execute():
            self._task = asyncio.current_task()
            try:
                result = await work(self.token, self.progress.emit)
                self.done.emit(result)
            except asyncio.CancelledError:
                self.failed.emit(Cancelled("已立即停止当前任务"))
            except Exception as e:
                store = getattr(self.parent(), "store", None)
                if store:
                    log_exception(store.root, e, "background_job")
                self.failed.emit(e)
            finally:
                self._task = None
                self.busy = False
                self.idle.emit()

        asyncio.run_coroutine_threadsafe(execute(), self.loop)

    def cancel(self):
        if self.token:
            self.token.event.set()
        if self.loop and not self.loop.is_closed():
            def _cancel_task():
                if self._task and not self._task.done():
                    self._task.cancel()
            try:
                self.loop.call_soon_threadsafe(_cancel_task)
            except RuntimeError:
                pass

    def shutdown(self):
        if self.busy:
            self.cancel()
            return False
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.loop.stop)
        stopped = self.wait(3000)
        if stopped:
            self.loop = None
        return stopped
