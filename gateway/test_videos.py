"""Run with python3 -m unittest discover -s gateway. Only the encoding test needs ffmpeg."""
import base64
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import videos

H3 = "minimax-h3-nsfw"


class VideoJobs(unittest.TestCase):
    def setUp(self):
        self.addCleanup(videos.JOBS.clear)
        self.requests = []
        self.result = {"status": "completed", "result": {"b64_json": "YQ=="}}

        def server(model, path, body=None, timeout=None):
            if body is not None:
                self.assertEqual(path, "/sdcpp/v1/vid_gen")
                self.requests.append((model, body.copy()))
                return {"id": f"job_{len(self.requests)}"}
            self.assertEqual(path, f"/sdcpp/v1/jobs/job_{len(self.requests)}")
            return self.result

        for name, options in (("sd", {"side_effect": server}), ("loaded", {"return_value": True}),
                              ("next_frame", {"return_value": "next"}), ("to_mp4", {"return_value": b"mp4"})):
            mock = patch.object(videos, name, **options)
            mock.start()
            self.addCleanup(mock.stop)

    def start(self, **form):
        code, job = videos.create({"prompt": "waves", **form})
        self.assertEqual(code, 200)
        return job

    def test_limits(self):
        for model, size, requested, seconds, frames in [
            (None, None, None, 5, 120),
            ("minimax-h3", "640x352", 30, 10, 240),
            ("minimax-h3", "864x480", 30, 5, 120),
            ("ltx-2.5", "480x480", 30, 10, 241),
            (H3, "480x480", None, 5, 120),
            (H3, "640x352", 60, 30, 124),
        ]:
            job = self.start(model=model, size=size, seconds=requested)
            self.assertEqual(job["seconds"], str(seconds))
            body = self.requests[-1][1]
            self.assertEqual(body["video_frames"], frames)
            self.assertEqual("lora" in body, model == H3)

    def test_continuation(self):
        job = self.start(model=H3, seconds="30", input_reference=b"start")
        vid = job["id"]
        for n in range(6):
            model, body = self.requests[n]
            self.assertEqual(model, H3)
            self.assertEqual(body["prompt"], "waves")
            self.assertEqual(body["lora"], videos.MODELS[H3]["lora"])
            self.assertEqual(body["video_frames"], 124)
            self.assertEqual(body["init_image"], "next" if n else "data:image/png;base64,c3RhcnQ=")
            _, status = videos.check(vid)
            self.assertEqual(status["id"], vid)
            if n < 5:
                self.assertEqual((status["step"], status["steps"]), (8 * (n + 1), 48))
        self.assertEqual(status["status"], "completed")
        self.assertEqual(videos.check(vid)[1], status)
        self.assertEqual(len(self.requests), 6)
        videos.to_mp4.assert_called_once()
        self.assertFalse(videos.JOBS[vid]["clips"])
        self.assertIsNone(videos.JOBS[vid]["body"])

    def test_progress_across_cut_and_unload(self):
        vid = self.start(model=H3, seconds=10)["id"]
        complete = self.result
        self.result = {"status": "generating", "progress": {"stage": "vae_decode"}}
        self.assertEqual(videos.check(vid)[1]["step"], 8)
        self.result = complete
        videos.check(vid)
        for stage, done, expected in [("loading", 100, 8), ("sampling", 1, 9)]:
            self.result = {"status": "generating", "progress": {"stage": stage, "completed": done}}
            _, status = videos.check(vid)
            self.assertEqual((status["step"], status["steps"]), (expected, 16))
        videos.loaded.return_value = False
        self.assertEqual(videos.check(vid)[1]["status"], "failed")
        self.assertFalse(videos.JOBS[vid]["clips"])
        self.assertIsNone(videos.JOBS[vid]["body"])

    def test_unequal_lengths_and_failure(self):
        vid = self.start(model=H3, seconds=11)["id"]
        self.assertEqual(videos.JOBS[vid]["lengths"], [4, 4, 3])
        videos.check(vid)
        videos.check(vid)
        self.assertEqual([b["video_frames"] for _, b in self.requests], [100, 100, 76])
        self.result = {"status": "failed", "error": {"message": "decode failed"}}
        _, status = videos.check(vid)
        self.assertEqual(status["error"]["message"], "decode failed")
        self.assertEqual(videos.check(vid)[1]["status"], "failed")
        self.assertFalse(videos.JOBS[vid]["clips"])
        videos.to_mp4.assert_not_called()


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")
class Encoding(unittest.TestCase):
    def test_duration(self):
        with tempfile.TemporaryDirectory() as d:
            avi, mp4 = Path(d) / "test.avi", Path(d) / "out.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=96x64:r=24",
                            "-f", "lavfi", "-i", "sine=sample_rate=32000", "-t", "5.167", "-c:v", "mjpeg",
                            "-c:a", "pcm_s16le", "-ac", "2", avi], check=True)
            clip = avi.read_bytes()
            frame = videos.next_frame(clip, 5)
            self.assertTrue(base64.b64decode(frame.split(",")[1]).startswith(b"\x89PNG"))
            mp4.write_bytes(videos.to_mp4([clip] * 6, [5] * 6))
            streams = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-of", "json", "-show_streams", mp4]))["streams"]
            self.assertEqual([s["codec_name"] for s in streams], ["h264", "aac"])
            self.assertEqual(int(streams[0]["nb_frames"]), 720)
            self.assertEqual(streams[1]["channels"], 2)
            for stream in streams:
                self.assertAlmostEqual(float(stream["duration"]), 30, delta=0.025)
