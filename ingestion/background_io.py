"""Frames read ahead and written behind in one thread each, for offline builds.

Compressing and unpacking a recording took about a third of a twin build, and zlib works outside the interpreter lock.
Order, content and errors stay those of the plain loop; only the moment an error shows can be a few frames later.
The live capture does not use this (it has core/async_recording.py, which counts what it drops; nothing is dropped here)."""
import queue,threading


def read_ahead(items,depth=4):
    """Yield from items, up to `depth` of them prepared in advance. Stopping early stops the reader too."""
    waiting=queue.Queue(maxsize=depth);stop=threading.Event();end=object()
    def put(entry):
        while not stop.is_set():
            try:waiting.put(entry,timeout=.1);return True
            except queue.Full:continue
        return False
    def work():
        try:
            for item in items:
                if not put((item,None)):return
            put((end,None))
        except BaseException as error:put((end,error))
    worker=threading.Thread(target=work,name='read-ahead',daemon=True);worker.start()
    try:
        while True:
            item,error=waiting.get()
            if error is not None:raise error
            if item is end:return
            yield item
    finally:stop.set();worker.join()


class WriteBehind:
    """A FrameRecorder whose compression runs in its own thread. A failed write is raised by the next write() or by close()."""
    def __init__(self,recorder,depth=4):
        self.recorder=recorder;self._waiting=queue.Queue(maxsize=depth);self._error=None;self._closed=False
        self._worker=threading.Thread(target=self._work,name='write-behind',daemon=True);self._worker.start()
    def _work(self):
        while True:
            frame=self._waiting.get()
            if frame is None:return
            if self._error is None:
                try:self.recorder.write(frame)
                except BaseException as error:self._error=error
    def _raise(self):
        if self._error is not None:error,self._error=self._error,None;self._failed=True;raise error
    def write(self,frame):
        if self._closed:raise RuntimeError('Recorder is closed')
        self._raise();self._waiting.put(frame)
    def close(self):
        if self._closed:return
        self._closed=True;self._waiting.put(None);self._worker.join()
        try:self.recorder.close()
        finally:self._raise()
    def __getattr__(self,name):return getattr(self.recorder,name)
