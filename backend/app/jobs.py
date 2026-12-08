import threading


class Cancelled(Exception):
    pass


class CancelToken:
    def __init__(self):
        self.event = threading.Event()

    def check(self):
        if self.event.is_set():
            raise Cancelled("已停止当前任务")


def __getattr__(name):
    if name != "JobRunner":
        raise AttributeError(name)
    from .qt_jobs import JobRunner
    return JobRunner
