import queue
import threading


class CommandQueue(queue.Queue):
    """Unbounded command queue that releases pending payloads on shutdown."""

    def __init__(self):
        super().__init__()
        self._submission_lock = threading.Lock()
        self._closed = False

    def put(self, item, block=True, timeout=None):
        with self._submission_lock:
            if self._closed:
                return False
            super().put(item, block, timeout)
            return True

    def close(self, wake_worker=False):
        with self._submission_lock:
            if self._closed:
                return
            self._closed = True
            while True:
                try:
                    self.get_nowait()
                except queue.Empty:
                    break
                self.task_done()
            if wake_worker:
                super().put(("shutdown", None))


class CommandBus:
    def __init__(self, command_queue=None, priority_command_queue=None):
        self.command_queue = command_queue or CommandQueue()
        self.priority_command_queue = priority_command_queue or CommandQueue()

    def close(self, wake_worker=False):
        self.priority_command_queue.close()
        self.command_queue.close(wake_worker)

    def put(self, command):
        self.command_queue.put(command)

    def put_priority(self, command):
        self.priority_command_queue.put(command)

    def get_next(self, timeout):
        try:
            return self.priority_command_queue.get_nowait()
        except queue.Empty:
            pass
        try:
            return self.command_queue.get(timeout=timeout)
        except queue.Empty:
            return None, None


class CommandDispatcher:
    def __init__(self):
        self._handlers = {}

    def register(self, command_name, handler):
        self._handlers[str(command_name)] = handler

    def dispatch(self, command_name, context, data):
        handler = self._handlers.get(command_name)
        if handler is None:
            return False
        handler(context, data)
        return True
