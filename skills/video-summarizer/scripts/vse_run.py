"""Headless entry for the OCR engine (run with the *engine's* interpreter).

Invoked by ``scripts/video_ocr.py`` as::

    <tools/vse/.venv python> scripts/vse_run.py <video> <ymin> <ymax> <xmin> <xmax>

with the working directory and ``PYTHONPATH`` set to ``tools/vse``. It replaces
the engine's own ``backend/main.py`` entry, which is interactive and — at
v2.2.0 — broken on the command line: ``run()`` calls ``self.manage_process(pid)``
on a method declared without ``self``, which raises ``TypeError`` right after
the OCR worker process was started and leaves that worker orphaned (it then
sits on its queues forever, holding GPU memory). The patch below fixes that
call without touching the upstream checkout.

This file must stay importable by the spawned worker: it re-executes this
script as ``__mp_main__``, so everything lives under the ``__main__`` guard.
"""

import multiprocessing
import sys

USAGE = "usage: vse_run.py <video> <ymin> <ymax> <xmin> <xmax>"


def main() -> None:
    if len(sys.argv) != 6:
        sys.exit(USAGE)
    video_path, *area = sys.argv[1:]
    multiprocessing.set_start_method("spawn")

    from backend.bean.subtitle_area import SubtitleArea
    from backend.main import SubtitleExtractor

    # Upstream bug (see module docstring): the call site passes the pid to an
    # instance method that takes none. The body is a no-op in upstream too.
    SubtitleExtractor.manage_process = staticmethod(lambda _pid: None)

    extractor = SubtitleExtractor(video_path)
    extractor.sub_area = SubtitleArea(*map(int, area))
    # With a subtitle area set, run() never prompts on stdin.
    extractor.run()


if __name__ == "__main__":
    main()
