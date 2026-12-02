import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from admet.engines.acquisition.camera.acquisition import CameraAcquisitionThread
from admet.engines.acquisition.recording import RecordingRun, _frame_limit, _positive_or_none
from admet.engines.acquisition.settings import RECORDING_SETTINGS
from admet.workflows.operations import OPERATIONS


class FakeCamera:
    def start_grabbing(self, **_kwargs) -> None:
        pass

    def stop_grabbing(self) -> None:
        pass

    def grab_frame(self):
        return None


class FakeWriter:
    def __init__(self) -> None:
        self.frame_count = 0

    def start(self) -> bool:
        return True

    def write(self, _frame) -> bool:
        self.frame_count += 1
        return True

    def stop(self) -> None:
        pass


def _thread() -> tuple[CameraAcquisitionThread, FakeWriter]:
    return CameraAcquisitionThread(FakeCamera()), FakeWriter()


FRAME = np.zeros((4, 4), dtype=np.uint8)


class RecordingLimitTests(unittest.TestCase):
    def test_max_frames_stops_the_recording(self):
        thread, writer = _thread()
        thread.start_recording(writer, max_frames=10)

        for _ in range(50):
            thread.process_frame(FRAME)

        self.assertEqual(writer.frame_count, 10)
        self.assertFalse(thread.recording)

    def test_zero_and_missing_limits_mean_unlimited(self):
        self.assertIsNone(_positive_or_none(0))
        self.assertIsNone(_positive_or_none(None))
        self.assertIsNone(_positive_or_none("nonsense"))
        self.assertEqual(_positive_or_none(2.5), 2.5)
        self.assertEqual(_frame_limit(100_000), 100_000)
        self.assertIsInstance(_frame_limit(100_000), int)


class FakeControl:
    def start_recording(self, _settings) -> str:
        return "fluidics.csv"

    def stop_recording(self) -> None:
        pass


class RecordingStopTests(unittest.TestCase):
    def test_a_recording_has_no_frame_limit_unless_one_is_set(self):
        operation = next(op for op in OPERATIONS if op.id == "start_recording")
        operation_default = next(p.default for p in operation.params if p.name == "recording_max_frames")
        self.assertEqual(operation_default, 0)
        default = RECORDING_SETTINGS.defaults()["recording_max_frames"]
        self.assertEqual(default, 0)
        thread, writer = _thread()
        thread.start_recording(writer, max_frames=_frame_limit(default))

        for _ in range(1000):
            thread.process_frame(FRAME)

        self.assertTrue(thread.recording)
        self.assertEqual(writer.frame_count, 1000)

    def test_a_recording_stopped_by_its_limit_says_so(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        thread = CameraAcquisitionThread(FakeCamera())
        run = RecordingRun(root, thread, FakeControl(), writer_factory=lambda *_args: FakeWriter())

        with self.assertLogs("admet.engines.acquisition.camera.acquisition", "WARNING"):
            run.start_recording("limited", width=4, height=4, fps=24.0, max_frames=2)
            for _ in range(5):
                thread.process_frame(FRAME)

        self.assertEqual(run.recordings[-1]["stopped_by"], "frame_limit")
        self.assertEqual(run.recordings[-1]["frames_recorded"], 2)

        run.start_recording("by_hand", width=4, height=4, fps=24.0)
        thread.process_frame(FRAME)
        self.assertEqual(run.stop_recording().stopped_by, "stop")


class RecordingPauseTests(unittest.TestCase):
    def test_pause_stops_writing_and_resume_continues_same_recording(self):
        thread, writer = _thread()
        thread.start_recording(writer)
        for _ in range(5):
            thread.process_frame(FRAME)

        thread.pause_recording()
        for _ in range(1000):
            thread.process_frame(FRAME)
        paused_total = writer.frame_count

        thread.resume_recording()
        thread.process_frame(FRAME)

        self.assertEqual(paused_total, 5)
        self.assertEqual(writer.frame_count, 6)
        self.assertTrue(thread.recording)
        self.assertIs(thread.writer, writer)

    def test_new_recording_does_not_inherit_a_pause(self):
        thread, writer = _thread()
        thread.start_recording(writer)
        thread.pause_recording()
        thread.stop_recording()

        second = FakeWriter()
        thread.start_recording(second)
        thread.process_frame(FRAME)

        self.assertFalse(thread.recording_paused)
        self.assertEqual(second.frame_count, 1)


if __name__ == "__main__":
    unittest.main()
