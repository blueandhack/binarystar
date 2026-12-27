"""Run with python3 -m unittest discover -s gateway. Only the encoding test needs ffmpeg."""
import base64
import json
import runpy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import ANY, patch

import videos

H3 = "minimax-h3-nsfw"


@unittest.skipUnless(shutil.which("node"), "browser attachment test needs Node")
class TemporaryVideo(unittest.TestCase):
    def test_video_is_tool_input_and_never_document_text(self):
        # Mimic the browser's FileReader and the temporary composer, including
        # the second copy of each file that Open WebUI keeps on later turns.
        script = Path(__file__).parent / "open-webui/brand/temporary-chat.js"
        subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const {File, Blob} = require('node:buffer');
global.File = File;
global.crypto ??= require('node:crypto').webcrypto;
global.FileReader = class {
  async readAsText(file) { this.result = await file.text(); this.onload(); }
  async readAsDataURL(file) {
    this.result = 'data:' + file.type + ';base64,' + Buffer.from(await file.arrayBuffer()).toString('base64');
    this.onload();
  }
};
let hook;
global.window = {fetch: async () => {}, bstarFetch: {use: fn => {hook = fn;}}};
global.document = {documentElement: {classList: {toggle() {}}}, getElementById: () => true, addEventListener() {}};
global.MutationObserver = class {observe() {}};
global.addEventListener = global.setTimeout = global.setInterval = () => {};
require(process.argv[1]);
function attach(name, bytes) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({type:'text', name, file:'', url:'', id:'local', content:reader.result});
    reader.onerror = reject;
    reader.readAsText(new File([bytes], name));
  });
}
function send(body) {
  const req = {body: JSON.stringify(body)};
  return JSON.parse((hook('/api/chat/completions', req) || req).body);
}
(async () => {
  const bytes = Buffer.alloc(8000000, 0xff);
  const clip = await attach('test.MP4', bytes);
  const doc = await attach('notes.txt', 'waves');
  assert.equal(doc.content, 'waves');
  assert.ok(clip.content.length < 100);
  const body = {chat_id:'temporary:test', files:[clip, doc], user_message:{files:[clip, doc]},
    features:{video_generation:{model:'binarystar-wan:wan-2.2-v2v'}}};
  const result = send(body);
  assert.deepEqual(result.files, [doc]);
  const [source, note] = result.user_message.files;
  assert.equal(source.type, 'video');
  assert.equal(source.id, undefined);
  assert.ok(source.url.startsWith('data:video/mp4;base64,'));
  assert.ok(Buffer.from(source.url.split(',')[1], 'base64').equals(bytes));
  assert.deepEqual(note, doc);
  const picture = {type:'image', url:'data:image/png;base64,YQ=='};
  for (const model of ['wan-2.2-v2v-animate', 'wan-2.2-v2v-animate-2']) {
    const animation = send({...body, user_message:{files:[picture, clip]},
      features:{video_generation:{model:'binarystar-wan-loras:' + model}}});
    assert.deepEqual(animation.files, [doc]);
    assert.deepEqual(animation.user_message.files, [picture, source]);
  }
  const sound = await attach('test.wav', Buffer.from('sound'));
  const refs = send({...body, files:[sound], user_message:{files:[clip, sound, picture]},
    features:{video_generation:{model:'binarystar-video-nsfw:minimax-h3-singularity'}}});
  assert.deepEqual(refs.files, []);
  assert.equal(refs.user_message.files[1].url, 'data:audio/wav;base64,c291bmQ=');
  assert.deepEqual(refs.user_message.files.map(f => f.type), ['video', 'audio', 'image']);
  assert.deepEqual(send({...body, user_message:{}}).files, [doc]);
  assert.deepEqual(send({...body, features:{}}).user_message.files, [doc]);
  const saved = {...body, chat_id:'saved'};
  assert.deepEqual(send(saved), saved);
  Object.assign(document, {head:{append() {}}, createElement:()=>({})});
  require(process.argv[1].replace('temporary-chat.js', 'image-chips.js'));
  const selected = send({user_message:{content:'fox <@ref:props/ball/0|Prop · ball>'},
    features:{video_generation:{model:'minimax-h3', size:'480x480'}}});
  const choice = selected.features.video_generation;
  assert.deepEqual(choice.references, [{c:'props',id:'ball',v:0}]);
  assert.equal(choice.model, 'minimax-h3');
  assert.equal(choice.size, '480x480');
  assert.ok(choice.chips.note.includes('generate_video'));
  assert.equal(selected.features.image_generation, undefined);
})().catch(e => { console.error(e.message.slice(0, 200)); process.exitCode = 1; });
""", str(script.resolve())], check=True, timeout=20)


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

    @patch.object(videos, "control_frames", return_value=["frame"] * 17)
    @patch.object(videos, "h3_media", side_effect=["clip", "audio", ValueError("bad audio")])
    def test_reference_inputs_by_preset(self, convert, frames):
        pictures = [(b"a", "image/png"), (b"b", "image/jpeg")]
        for model, cfg in videos.MODELS.items():
            engine = cfg.get("engine", model)
            with self.subTest(model=model):
                if engine == videos.TEXT or engine in videos.ANIMATE_ENGINES:
                    self.assertEqual(videos.create(dict(prompt="waves", model=model, pictures=pictures))[0], 400)
                elif engine == videos.VIDEO:
                    self.start(model=model, pictures=pictures[:1])
                    self.assertNotIn("control_frames", self.requests[-1][1])
                    self.start(model=model, pictures=pictures[:1], input_video=b"video")
                    body = self.requests[-1][1]
                    self.assertEqual(body["control_frames"], frames.return_value)
                    self.assertIn("init_image", body)
                elif engine == videos.SINGULARITY:
                    self.start(model=model, pictures=pictures * 2, input_video=b"video", input_audio=b"sound")
                    body = self.requests[-1][1]
                    self.assertEqual(len(body["ref_images"]), 4)
                    self.assertEqual(body["ref_videos"], ["clip"])
                    self.assertEqual(body["ref_audios"], ["audio"])
                    self.assertNotIn("init_image", body)
                else:
                    self.start(model=model, pictures=pictures)
                    body = self.requests[-1][1]
                    self.assertEqual(body["init_image"], "data:image/png;base64,YQ==")
                    self.assertEqual(body["end_image"], "data:image/jpeg;base64,Yg==")
                for extra in ({"pictures": pictures * 3}, {"input_audio": "bad"}):
                    self.assertEqual(videos.create(dict(prompt="waves", model=model, **extra))[0], 400)

    def test_ordered_multipart_and_final_endpoint(self):
        def parts(field):
            return b"".join(b'--xyz\r\nContent-Disposition: form-data; name="' + field +
                            b'"; filename="f.jpg"\r\nContent-Type: image/jpeg\r\n\r\n' + value + b'\r\n'
                            for value in (b"a", b"b")) + b"--xyz--\r\n"
        headers = {"Content-Type": "multipart/form-data; boundary=xyz"}
        form = videos.parse_form(headers, parts(b"input_reference"))
        with self.assertRaises(ValueError):
            videos.parse_form(headers, parts(b"input_video"))
        vid = self.start(model=H3, seconds=15, **form)["id"]
        self.assertEqual(self.requests[0][1]["init_image"], "data:image/jpeg;base64,YQ==")
        for i in range(2):
            self.assertNotIn("end_image", self.requests[i][1])
            videos.check(vid)
        self.assertEqual(self.requests[2][1]["end_image"], "data:image/jpeg;base64,Yg==")
        self.assertEqual(self.requests[2][1]["video_frames"], 120)

    def test_limits(self):
        for model, size, requested, seconds, frames in [
            (None, None, None, 5, 120),
            ("minimax-h3", "640x352", 30, 10, 240),
            ("minimax-h3", "864x480", 30, 5, 120),
            (videos.SINGULARITY, "480x480", 30, 5, 120),
            ("ltx-2.5", "480x480", 30, 10, 241),
            ("wan-2.2", "480x480", 30, 5, 121),
            (H3, "480x480", None, 5, 120),
            (H3, "640x352", 60, 30, 124),
        ]:
            job = self.start(model=model, size=size, seconds=requested)
            self.assertEqual(job["seconds"], str(seconds))
            body = self.requests[-1][1]
            self.assertEqual(body["video_frames"], frames)
            self.assertEqual("lora" in body, model == H3)

    def test_singularity_reference_is_optional_and_never_a_keyframe(self):
        self.start(model=videos.SINGULARITY, size="864x480")
        engine, body = self.requests[-1]
        self.assertEqual(engine, videos.SINGULARITY)
        self.assertEqual((body["width"], body["height"]), videos.DEFAULT_SIZE)
        self.assertNotIn("ref_images", body)
        self.assertNotIn("init_image", body)
        job = self.start(model=videos.SINGULARITY, input_reference=b"picture",
                         input_reference_type="image/jpeg", lora=[{"path": "other"}], seconds=30)
        engine, body = self.requests[-1]
        self.assertEqual(body["ref_images"], ["data:image/jpeg;base64,cGljdHVyZQ=="])
        self.assertNotIn("init_image", body)
        self.assertNotIn("lora", body)
        self.assertEqual(videos.check(job["id"])[1]["status"], "completed")
        videos.to_mp4.assert_called_once_with(ANY, [5], silent=False)
        self.start(model="minimax-h3", input_reference=b"picture")
        self.assertIn("init_image", self.requests[-1][1])
        self.assertNotIn("ref_images", self.requests[-1][1])

    def test_singularity_rejects_bad_references_and_extra_adapters(self):
        for params in ({"input_video": "url"}, {"input_reference": "url"},
                       {"input_reference": b""}, {"prompt": "<LoRA:turbo:1>"}):
            code, _ = videos.create({"prompt": "waves", "model": videos.SINGULARITY, **params})
            self.assertEqual(code, 400)
        self.assertFalse(self.requests)

    def test_singularity_is_admin_only_and_keeps_flash_default(self):
        page = runpy.run_path(str(Path(__file__).with_name("webui-models.py")))
        self.assertEqual(page["SETTINGS"]["video_generation.default_model"], "binarystar-video:minimax-h3")
        self.assertEqual(videos.DEFAULT_MODEL, "minimax-h3")
        self.assertIn(videos.SINGULARITY, page["IMAGE_MODELS"])
        target, additions = page["VIDEO_ADDITIONS"]["binarystar.singularity_installed"]
        self.assertEqual(target, "binarystar-video-nsfw")
        for connection in page["VIDEO_CONNECTIONS"]:
            config = connection["config"]
            self.assertEqual(videos.SINGULARITY in config["model_ids"], connection["id"] == target)
            if connection["id"] == target:
                self.assertEqual(config["access_grants"], [])
                self.assertEqual(additions[videos.SINGULARITY], config["model_names"][videos.SINGULARITY])

    def test_wan_input_is_required_and_never_silently_dropped(self):
        for model, params in [
            (videos.ANIMATE_PICK, {"input_reference": b"picture"}),
            (videos.ANIMATE_PICK, {"input_video": b"clip"}),
            (videos.ANIMATE2_PICK, {"input_reference": b"picture"}),
            (videos.ANIMATE2_PICK, {"input_video": b"clip"}),
            (videos.REMIX, {}), (videos.REMIX, {"input_reference": b"picture", "input_video": b"clip"}),
            (videos.VIDEO, {}), (videos.IMAGE, {}), (videos.TEXT, {"input_reference": b"image"}),
            (videos.VIDEO, {"pictures": [(b"a", ""), (b"b", "")]}),
            (videos.WAN, {"input_video": b"clip"}), (videos.WAN, {"prompt": "<lora:other:1>"}),
        ]:
            code, _ = videos.create({"model": model, "prompt": "waves", **params})
            self.assertEqual(code, 400)
        self.assertFalse(self.requests)

    def test_wan_model_and_grants(self):
        page = runpy.run_path(str(Path(__file__).with_name("webui-models.py")))
        connections = {c["id"]: c["config"] for c in page["VIDEO_CONNECTIONS"]}
        self.assertEqual(set(connections["binarystar-wan"]["model_ids"]), {videos.WAN, videos.VIDEO})
        self.assertEqual(set(connections["binarystar-wan-loras"]["model_ids"]), set(videos.WAN_ADMIN))
        for config in connections.values():
            if config["access_grants"]:
                self.assertTrue(set(config["model_ids"]).isdisjoint(videos.WAN_ADMIN))
        for model in videos.WAN_ADMIN:
            self.assertIn(videos.MODELS[model]["engine"], page["IMAGE_MODELS"])
        self.start(model=videos.WAN, input_reference=b"image", lora=[{"path": "other"}])
        engine, body = self.requests[0]
        self.assertEqual(engine, videos.WAN)
        self.assertIn("init_image", body)
        self.assertNotIn("lora", body)

    @patch.object(videos, "control_frames", return_value=["frame"] * 33)
    def test_vace_preset_and_job_use_the_same_engine(self, decode):
        model = "wan-2.2-v2v-body"
        job = self.start(model=model, size="480x480", seconds=30, input_video=b"movie")
        decode.assert_called_once_with(b"movie", 480, 480, 5, raw=False)
        engine, body = self.requests[0]
        self.assertEqual(engine, videos.VIDEO)
        self.assertEqual((body["fps"], body["video_frames"], job["seconds"]), (16, 33, "2"))
        self.assertEqual(body["control_frames"], decode.return_value)
        self.assertNotIn("init_image", body)
        self.assertEqual([a["is_high_noise"] for a in body["lora"]], [True, False] * 2)
        self.assertIn("Lightning_T2V", body["lora"][0]["path"])
        self.assertIn("Body Shots - LOW", body["lora"][-1]["path"])
        _, done = videos.check(job["id"])
        self.assertEqual((done["model"], done["status"]), (model, "completed"))
        videos.loaded.assert_called_once_with(videos.VIDEO)
        videos.sd.assert_called_with(videos.VIDEO, "/sdcpp/v1/jobs/job_1")

    @patch.object(videos, "control_frames", return_value=[b"frame"] * 33)
    @patch.object(videos, "animate_start", return_value="abc")
    def test_animate_is_a_separate_engine(self, start, decode):
        vid = self.start(model=videos.ANIMATE_PICK, input_reference=b"picture", input_video=b"clip",
                         seconds=30, size="480x480")["id"]
        decode.assert_called_once_with(b"clip", 480, 480, 5, raw=True)
        start.assert_called_once_with(videos.ANIMATE, "waves", b"picture", decode.return_value, 480, 480)
        self.assertFalse(self.requests)
        self.assertIn(videos.ANIMATE_PICK, videos.WAN_ADMIN)
        done = {"status": {"status_str": "success"},
                "outputs": {"save": {"images": [{"filename": "movie.mp4", "subfolder": ""}]}}}
        with patch.object(videos, "sd", side_effect=[{}, {"abc": done}]) as comfy, \
                patch.object(videos.urllib.request, "urlopen") as fetch:
            fetch.return_value.__enter__.return_value.read.return_value = b"movie"
            self.assertEqual(videos.check(vid)[1]["status"], "in_progress")
            status = videos.check(vid)[1]
            self.assertEqual((status["status"], status["seconds"]), ("completed", "2"))
            comfy.assert_called_with(videos.ANIMATE, "/history/abc")
            self.assertIn("/upstream/wan-2.2-animate/view?", fetch.call_args.args[0])
            videos.to_mp4.assert_called_once_with([b"movie"], [2], silent=True)
            self.assertEqual(videos.check(vid)[1], status)

    @patch.object(videos, "control_frames", return_value=[b"frame"] * 17)
    @patch.object(videos, "animate_start", return_value="second")
    def test_animate_2_uses_motion_directly(self, start, decode):
        job = self.start(model=videos.ANIMATE2_PICK, input_reference=b"picture", input_video=b"clip")
        start.assert_called_once_with(videos.ANIMATE2, "waves", b"picture", decode.return_value, 640, 352)
        with patch.object(videos, "sd", return_value={}) as comfy:
            self.assertEqual(videos.check(job["id"])[1]["status"], "in_progress")
            comfy.assert_called_once_with(videos.ANIMATE2, "/history/second")
        graph = videos.animate_workflow(videos.ANIMATE2, "waves", "actor.png", "motion.mp4", 480, 480, 81)
        self.assertEqual(graph["animate"]["class_type"], "WanAnimate2ToVideo")
        self.assertEqual(graph["animate"]["inputs"]["pose_video"], ["frames", 0])
        self.assertEqual(graph["drive"]["inputs"]["image"], ["first", 0])
        self.assertEqual(graph["shift"]["inputs"]["model"], ["cache", 0])
        self.assertEqual(graph["sample"]["inputs"]["sampler_name"], "lcm")
        self.assertEqual(graph["sample"]["inputs"]["steps"], 10)
        self.assertNotIn("pose", graph)
        self.assertNotIn("distill", graph)

    def test_remix_uses_its_own_experts_without_lightning(self):
        job = self.start(model=videos.REMIX, input_reference=b"picture", seconds=30)
        engine, body = self.requests[0]
        self.assertEqual(engine, videos.REMIX)
        self.assertEqual((body["fps"], body["video_frames"], job["seconds"]), (16, 81, "5"))
        self.assertIn("init_image", body)
        self.assertNotIn("lora", body)
        self.assertEqual(videos.check(job["id"])[1]["status"], "completed")
        videos.sd.assert_called_with(videos.REMIX, "/sdcpp/v1/jobs/job_1")

    def test_wan_experts(self):
        self.start(model="wan-2.2-i2v", input_reference=b"frame")
        self.start(model="wan-2.2-t2v-nsfw")
        self.start(model="wan-2.2-t2v-innie")
        image, high, low = [body["lora"] for _, body in self.requests]
        self.assertEqual(len(image), 2)
        self.assertTrue(all("Lightning_I2V" in a["path"] for a in image))
        self.assertEqual((len(high), len(low)), (3, 3))
        self.assertTrue(high[-1]["is_high_noise"])
        self.assertFalse(low[-1]["is_high_noise"])

    def test_wan_progress_across_experts(self):
        job = self.start(model=videos.TEXT)
        for stage, n, expected in (("sampling", 1, 1), ("loading", 100, 2), ("sampling", 1, 3)):
            self.result = {"status": "generating", "progress": {"stage": stage, "completed": n}}
            _, status = videos.check(job["id"])
            self.assertEqual((status["step"], status["steps"]), (expected, 4))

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
    def test_video_to_video(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "source.mp4", Path(d) / "out.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x96:r=24",
                            "-t", "2", "-an", "-c:v", "libx264", src], check=True)
            frames = videos.control_frames(src.read_bytes(), 96, 96, 1)
            self.assertEqual(len(frames), 17)
            self.assertGreater(len(set(frames)), 10)
            self.assertEqual(frames[-1], frames[-2])
            self.assertTrue(frames[0].startswith("data:image/jpeg;base64,"))
            raw = videos.control_frames(src.read_bytes(), 96, 96, 1, raw=True)
            with patch.object(videos, "animate_upload", side_effect=["actor.png", "motion.mp4"]) as upload, \
                    patch.object(videos, "sd", return_value={"prompt_id": "abc"}) as comfy:
                self.assertEqual(videos.animate_start(videos.ANIMATE, "wave", raw[0], raw, 96, 96), "abc")
                self.assertEqual([c.args[2] for c in upload.call_args_list], [".png", ".mp4"])
                model, endpoint, payload = comfy.call_args.args
                self.assertEqual((model, endpoint), (videos.ANIMATE, "/prompt"))
                graph = payload["prompt"]
                self.assertEqual(graph["animate"]["class_type"], "WanAnimateToVideo")
                self.assertEqual(graph["animate"]["inputs"]["length"], 17)
                self.assertEqual(graph["picture"]["inputs"]["image"], "actor.png")
                self.assertEqual(graph["motion"]["inputs"]["file"], "motion.mp4")
                self.assertEqual(graph["animate"]["inputs"]["pose_video"], ["body", 0])
                self.assertEqual(graph["animate"]["inputs"]["face_video"], ["faces", 0])
            dst.write_bytes(videos.to_mp4([src.read_bytes()], [1], silent=True))
            streams = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-of", "json", "-show_streams", dst]))["streams"]
            self.assertEqual([s["codec_name"] for s in streams], ["h264"])
            self.assertEqual(float(streams[0]["duration"]), 1)

    def test_duration(self):
        with tempfile.TemporaryDirectory() as d:
            avi, mp4 = Path(d) / "test.avi", Path(d) / "out.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=96x64:r=24",
                            "-f", "lavfi", "-i", "sine=sample_rate=32000", "-t", "5.167", "-c:v", "mjpeg",
                            "-c:a", "pcm_s16le", "-ac", "2", avi], check=True)
            clip = avi.read_bytes()
            for audio, codecs in ((True, ["pcm_s16le"]), (False, ["mjpeg", "pcm_s16le"])):
                data = videos.h3_media(clip, 5, audio=audio)
                ref = Path(d) / ("ref.wav" if audio else "ref.avi")
                ref.write_bytes(base64.b64decode(data.split(",")[1]))
                streams = json.loads(subprocess.check_output(
                    ["ffprobe", "-v", "error", "-of", "json", "-show_streams", ref]))["streams"]
                self.assertEqual([s["codec_name"] for s in streams], codecs)
                self.assertAlmostEqual(float(streams[0]["duration"]), 5 if audio else 2, places=1)
                if not audio:
                    self.assertEqual(streams[0]["width"], 320)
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
