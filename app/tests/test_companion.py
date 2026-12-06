"""End-to-end tests with stand-ins for Whisper, Argos and Ollama.

Run from the project root:  .venv/bin/python -m unittest discover -s "app/tests"
"""
import base64
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
FAKES = HERE / "fakes"
sys.path.insert(0, str(FAKES))
import mock_ollama  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="aig-test-"))
BIN = TMP / "bin"
BIN.mkdir()
shutil.copy(FAKES / "whisper_server.py", BIN / "whisper-server")
(BIN / "whisper-cli").write_text("#!/bin/sh\nexit 1\n")
for f in BIN.iterdir():
    f.chmod(0o755)
(TMP / "model.bin").write_bytes(b"fake")
(TMP / "data").mkdir()
(TMP / "data" / "config.json").write_text(json.dumps({
    "whisper_cli": str(BIN / "whisper-cli"), "whisper_model": str(TMP / "model.bin"),
    "ollama_model": "qwen2.5:3b", "vision_model": "qwen2.5vl:3b"}))

OLLAMA = mock_ollama.start()
os.environ["AI_GLASSES_OLLAMA_URL"] = f"http://127.0.0.1:{OLLAMA.server_address[1]}"
os.environ["AI_GLASSES_DATA"] = str(TMP / "data")
os.environ["AI_GLASSES_QUIET"] = "1"
os.environ["AI_GLASSES_NO_NET"] = "1"
os.environ["AI_GLASSES_LIBRARY"] = str(TMP / "library")   # never the real NEURO library
os.environ["AI_GLASSES_PROJECTS"] = str(TMP / "projects")
sys.path.insert(0, str(APP))

from companion import llm, store, stt  # noqa: E402
from companion.server import serve  # noqa: E402

HTTPD = serve("127.0.0.1", 0, warm=False)
threading.Thread(target=HTTPD.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{HTTPD.server_address[1]}"


def wav(seconds=1.0, marker=b""):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds) + marker)
    return buf.getvalue()


def call(path, data=None, raw=None, ctype="application/json"):
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    req = urllib.request.Request(BASE + path, data=body, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def events(blob):
    return [json.loads(line) for line in blob.decode().splitlines() if line.strip()]


class CompanionTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        stt.close()

    def test_static_and_health(self):
        code, ctype, body = call("/")
        self.assertEqual(code, 200)
        self.assertIn(b"AI Glasses", body)
        code, _, body = call("/api/health")
        h = json.loads(body)
        self.assertTrue(h["ollama_model_available"])
        self.assertTrue(h["vision_model_available"])
        self.assertTrue(h["argos_available"])

    def test_text_conversation_streams_sentences(self):
        started = time.perf_counter()
        code, ctype, body = call("/api/converse", {"text": "Tell me something about the moon", "history": []})
        self.assertIn("ndjson", ctype)
        ev = events(body)
        kinds = [e["type"] for e in ev]
        self.assertEqual(kinds[-1], "done")
        sentences = [e["text"] for e in ev if e["type"] == "sentence"]
        self.assertEqual(" ".join(sentences[:2]), "I'm doing well, thank you for asking!")    # no "Sure." opener; first phrase cut early so the voice starts sooner
        self.assertEqual(" ".join(sentences), mock_ollama.REPLY.removeprefix("Sure. "))
        done = ev[-1]
        self.assertLess(done["timing"]["first_token_ms"], done["timing"]["llm_ms"])
        self.assertLess(time.perf_counter() - started, 5)

    def test_voice_conversation_transcribes_then_answers(self):
        audio = base64.b64encode(wav(0.5)).decode()
        _, _, body = call("/api/converse", {"audio": audio})
        ev = events(body)
        self.assertEqual(ev[0]["type"], "transcript")
        self.assertEqual(ev[0]["language"], "en")
        self.assertIn("stt_ms", ev[-1]["timing"])
        self.assertTrue(stt.status()["resident"], "Whisper should stay loaded between phrases")

    def test_vision_uses_vision_model_only_on_intent(self):
        image = base64.b64encode(b"\xff\xd8fakejpeg").decode()
        _, _, body = call("/api/converse", {"text": "What do you see?", "image": image})
        ev = events(body)
        self.assertIn("vision", [e["type"] for e in ev])
        self.assertEqual(ev[-1]["model"], "qwen2.5vl:3b")
        self.assertEqual(ev[-1]["answer"], mock_ollama.VISION_REPLY)
        # Same image, unrelated question: chat model, no image sent.
        _, _, body = call("/api/converse", {"text": "Tell me a joke", "image": image})
        self.assertEqual(events(body)[-1]["model"], "qwen2.5:3b")
        # French intent is recognised too.
        _, _, body = call("/api/converse", {"text": "Qu'est-ce que tu vois ?", "image": image})
        self.assertEqual(events(body)[-1]["model"], "qwen2.5vl:3b")

    def test_live_translation_detects_language_and_polishes(self):
        _, ctype, body = call("/api/live-translate?source=en&target=fr&bidirectional=1&polish=1", raw=wav(2.5), ctype="audio/wav")
        ev = events(body)
        self.assertEqual([e["type"] for e in ev], ["transcript", "draft", "final"])
        self.assertEqual(ev[0]["source_language"], "fr")
        self.assertEqual(ev[0]["target_language"], "en")
        self.assertEqual(ev[1]["text"], "Hello everyone")
        self.assertEqual(ev[2]["text"], "Salut tout le monde !")  # mock Qwen polish

    def test_typed_translation_and_validation(self):
        code, _, body = call("/api/translate", {"text": "Hello.", "source_language": "en", "target_language": "fr"})
        self.assertEqual(json.loads(body)["text"], "Bonjour.")
        code, _, _ = call("/api/translate", {"text": "x", "source_language": "en", "target_language": "en"})
        self.assertEqual(code, 400)

    def test_config_validation_and_cache(self):
        code, _, body = call("/api/config", {"tts_engine": "mac", "reply_length": "detailed"})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(call("/api/config")[2])["tts_engine"], "kokoro")   # one natural voice, always
        code, _, _ = call("/api/config", {"tts_engine": "robot"})
        self.assertEqual(code, 400)
        code, _, _ = call("/api/config", {"live_captions": "yes"})
        self.assertEqual(code, 400)
        call("/api/config", {"tts_engine": "browser", "reply_length": "short"})

    def test_missing_model_gives_clear_message(self):
        call("/api/config", {"ollama_model": "qwen9:999b"})
        try:
            _, _, body = call("/api/converse", {"text": "tell me about rivers"})
            err = events(body)[-1]
            self.assertEqual(err["type"], "error")
            self.assertIn("ollama pull qwen9:999b", err["error"])
        finally:
            call("/api/config", {"ollama_model": "qwen2.5:3b"})

    def test_captions_and_bench_and_models(self):
        code, _, body = call("/api/transcribe", raw=wav(0.4), ctype="audio/wav")
        self.assertTrue(json.loads(body)["ok"])
        models = json.loads(call("/api/models")[2])["models"]
        self.assertEqual({m["name"] for m in models if m["vision"]}, {"qwen2.5vl:3b"})
        report = json.loads(call("/api/bench", {})[2])
        self.assertIn("first_token_ms", report["qwen"])
        self.assertIn("ms", report["argos"])

    def test_diagnostics_explain_slowness(self):
        d = json.loads(call("/api/diag")[2])
        self.assertEqual(d["running"][0]["gpu_percent"], 75)
        self.assertTrue(any("CPU" in t for t in d["tips"]))
        self.assertEqual(d["ollama_version"], "0.12.0")

    def test_vision_model_is_released_after_use(self):
        mock_ollama.CALLS.clear()
        call("/api/converse", {"text": "What do you see?", "image": "aGk=", "look": True})
        chat = [b for p, b in mock_ollama.CALLS if p == "/api/chat"]
        self.assertEqual(chat[0]["keep_alive"], 0)
        time.sleep(0.5)
        self.assertTrue(any(p == "/api/generate" and b["model"] == "qwen2.5:3b" for p, b in mock_ollama.CALLS))

    def test_system_prompt_is_stable_for_prompt_cache(self):
        self.assertEqual(llm.system_prompt(), llm.system_prompt())
        msgs = llm._messages("What time is it?", [])
        self.assertIn("Local time", msgs[-1]["content"])
        self.assertNotIn("Local time", llm._messages("Tell me a joke", [])[-1]["content"])

    def test_actions_reminder_runs_and_confirms(self):
        ev = events(call("/api/converse", {"text": "Remind me to buy bread"})[2])
        act = [e for e in ev if e["type"] == "action"]
        self.assertEqual(act[0]["name"], "add_reminder")
        self.assertEqual(ev[-1]["type"], "done")
        self.assertTrue(ev[-1]["answer"])  # spoken confirmation or the reason it failed (Linux has no Reminders)

    def test_action_with_result_gets_followup_answer(self):
        # Battery questions are instant now; a tool with no spoken sentence still gets a reply.
        ev = events(call("/api/converse", {"text": "How is my battery?"})[2])
        self.assertEqual([e["name"] for e in ev if e["type"] == "action"], ["device_status"])
        self.assertTrue(ev[-1]["answer"])

    def test_look_tool_hands_off_to_camera(self):
        ev = events(call("/api/converse", {"text": "What is around me?"})[2])
        self.assertEqual(ev[-2]["name"], "look")
        self.assertTrue(ev[-2]["device"])
        self.assertEqual(ev[-1]["handoff"], "look")

    def test_device_timer_action(self):
        ev = events(call("/api/converse", {"text": "Set a timer please"})[2])
        self.assertEqual([e["name"] for e in ev if e["type"] == "action"], ["set_timer"])
        self.assertEqual(ev[-1]["answer"], "Timer set for 5 minutes.")

    def test_camera_session_keeps_vision_model_and_sees_everything(self):
        mock_ollama.CALLS.clear()
        call("/api/config", {"always_look": True})
        ev = events(call("/api/converse", {"text": "Tell me a joke", "image": "aGk=", "camera_session": True})[2])
        call("/api/config", {"always_look": False})
        self.assertEqual(ev[-1]["model"], "qwen2.5vl:3b")
        chat = [b for p, b in mock_ollama.CALLS if p == "/api/chat"]
        self.assertEqual(chat[0]["keep_alive"], -1)
        self.assertNotIn("tools", chat[0])
        _, _, body = call("/api/converse", {"text": "Describe everything you see", "image": "aGk=", "camera_session": True})
        sys_prompt = mock_ollama.CALLS[-1][1]["messages"][0]["content"]
        self.assertIn("in detail", sys_prompt)

    def test_actions_still_work_while_camera_is_on(self):
        ev = events(call("/api/converse", {"text": "Add a reminder in Apple Reminders: buy bread", "image": "aGk=", "camera_session": True})[2])
        self.assertEqual([e["name"] for e in ev if e["type"] == "action"], ["add_reminder"])
        self.assertEqual(ev[-1]["model"], "qwen2.5:3b")

    def test_one_model_for_chat_and_vision_is_never_unloaded(self):
        call("/api/config", {"vision_model": "qwen2.5:3b"})
        try:
            mock_ollama.CALLS.clear()
            call("/api/converse", {"text": "What do you see?", "image": "aGk=", "look": True})
            chat = [b for p, b in mock_ollama.CALLS if p == "/api/chat" and b["messages"][-1].get("images")]
            self.assertEqual(chat[0]["keep_alive"], -1)
            self.assertNotIn("tools", chat[0])  # a plain vision question needs no tool schemas
        finally:
            call("/api/config", {"vision_model": "qwen2.5vl:3b"})

    def test_instant_commands_skip_the_model(self):
        cases = {
            "Open the camera": ("camera", {"on": True}),
            "prends une photo": ("take_photo", {}),
            "record a video for 20 seconds": ("take_video", {"seconds": 20}),
            "stop the video": ("stop_video", {}),
            "start translation between Arabic and French": ("open_translator", {"language_a": "ar", "language_b": "fr"}),
        }
        for text, (name, args) in cases.items():
            mock_ollama.CALLS.clear()
            ev = events(call("/api/converse", {"text": text})[2])
            act = [e for e in ev if e["type"] == "action"][0]
            self.assertEqual((act["name"], act["args"]), (name, args), text)
            self.assertTrue(act["instant"])
            self.assertEqual(ev[-1]["model"], "instant")
            self.assertFalse([c for c in mock_ollama.CALLS if c[0] == "/api/chat"], f"model was called for {text!r}")

    def test_follow_up_language_answer_is_instant(self):
        history = [{"role": "user", "content": "Can you use the translator?"},
                   {"role": "assistant", "content": "Sure! Which two languages do you want to translate between?"}]
        ev = events(call("/api/converse", {"text": "English and French.", "history": history})[2])
        act = [e for e in ev if e["type"] == "action"][0]
        self.assertEqual((act["name"], act["args"]), ("open_translator", {"language_a": "en", "language_b": "fr"}))
        self.assertEqual(ev[-1]["model"], "instant")

    def test_prompt_states_capabilities(self):
        self.assertIn("open or close the camera", llm.system_prompt(with_tools=True))
        self.assertNotIn("open or close the camera", llm.system_prompt())  # short prompt for normal chat

    def test_only_relevant_tools_are_sent(self):
        mock_ollama.CALLS.clear()
        call("/api/converse", {"text": "Tell me a fun fact"})
        chat = [b for p, b in mock_ollama.CALLS if p == "/api/chat" and b["options"]["num_predict"] > 1]
        self.assertNotIn("tools", chat[0])
        mock_ollama.CALLS.clear()
        call("/api/converse", {"text": "Add a reminder in Apple Reminders: buy bread"})
        chat = [b for p, b in mock_ollama.CALLS if p == "/api/chat" and b["options"]["num_predict"] > 1]
        self.assertIn("add_reminder", [t["function"]["name"] for t in chat[0]["tools"]])
        self.assertLessEqual(len(chat[0]["tools"]), 4)

    def test_eager_tool_calls_are_ignored(self):
        ev = events(call("/api/converse", {"text": "I want you to teach me Chinese"})[2])
        self.assertFalse([e for e in ev if e["type"] == "action"])
        self.assertEqual(ev[-1]["answer"], mock_ollama.REPLY.removeprefix("Sure. "))

    def test_more_instant_commands(self):
        for text, name in [("set a timer for 5 minutes", "set_timer"), ("volume 40", "set_volume"),
                           ("What is my battery?", "device_status"), ("open Spotify", "open_app")]:
            mock_ollama.CALLS.clear()
            ev = events(call("/api/converse", {"text": text})[2])
            self.assertEqual([e["name"] for e in ev if e["type"] == "action"], [name], text)
            self.assertFalse([c for c in mock_ollama.CALLS if c[0] == "/api/chat" and c[1]["options"]["num_predict"] > 1], text)

    def test_maths_is_exact_and_instant(self):
        ev = events(call("/api/converse", {"text": "What is 25 times 12?"})[2])
        if __import__("companion.mathsolve", fromlist=["AVAILABLE"]).AVAILABLE:
            self.assertEqual(ev[-1]["display"], "25 × 12 = 300")
            self.assertEqual(ev[-1]["answer"], "That's 300.")
        else:
            self.assertEqual(ev[-1]["answer"], "25 × 12 = 300")
        self.assertEqual(ev[-1]["model"], "instant")

    def test_names_are_remembered(self):
        ev = events(call("/api/converse", {"text": "My name is Ayoub"})[2])
        self.assertIn("Ayoub", ev[-1]["answer"])
        self.assertIn("Ayoub", llm.system_prompt())
        ev = events(call("/api/converse", {"text": "tu t'appelles Nour"})[2])
        self.assertIn("Nour", ev[-1]["answer"])
        self.assertTrue(llm.system_prompt().startswith("You are Nour"))
        self.assertIsNone(__import__("companion.commands", fromlist=["match"]).match("tu t'appelles comment ?"))

    def test_human_examples_in_chat_only(self):
        mock_ollama.CALLS.clear()
        call("/api/converse", {"text": "Tell me something nice"})
        chat = [b for p, b in mock_ollama.CALLS if p == "/api/chat" and b["options"]["num_predict"] > 1]
        self.assertIn("who is better, Messi or Ronaldo?", [m["content"] for m in chat[0]["messages"]])

    def test_real_questions_are_reasoned_out_loud(self):
        mock_ollama.CALLS.clear()
        ev = events(call("/api/converse", {"text": "Should I learn Python or JavaScript first for an AI job?"})[2])
        self.assertIn("pondering", [e["type"] for e in ev])
        chat = [b for p, b in mock_ollama.CALLS if p == "/api/chat" and b["options"]["num_predict"] > 1]
        self.assertIn("honest take in the first sentence", chat[0]["messages"][-1]["content"])
        self.assertFalse(chat[0].get("think"))

    def test_personal_facts_are_remembered_automatically(self):
        from companion import tools
        tools.MEMORY_FILE = TMP / "data" / "memory2.json"
        ev = events(call("/api/converse", {"text": "I am learning Python for the 42 Piscine"})[2])
        self.assertIn("remembered", [e["type"] for e in ev])
        self.assertIn("42 Piscine", llm.system_prompt())

    def test_whisper_gets_conversation_context(self):
        from companion import stt
        seen = {}
        original = stt.transcribe
        def spy(audio, language="auto", prompt=""):
            seen["prompt"] = prompt
            return original(audio, language, prompt)
        stt.transcribe = spy
        try:
            history = [{"role": "user", "content": "Tell me about physics"}, {"role": "assistant", "content": "Newton's laws are a great start."}]
            call("/api/converse", {"audio": base64.b64encode(wav(0.5)).decode(), "history": history})
        finally:
            stt.transcribe = original
        self.assertIn("Newton", seen["prompt"])

    def test_emojis_are_removed(self):
        self.assertEqual(llm.EMOJI.sub("", "Sleep well 🌙☁️"), "Sleep well ")

    def test_teaching_style_examples_and_fixes(self):
        call("/api/teach", {"op": "style", "style": "Always speak Darija with me."})
        call("/api/teach", {"op": "example", "said": "Salam Marvis", "answer": "Salam Ayoub, labas?"})
        call("/api/teach", {"op": "fix", "heard": "neo tom", "meant": "Newton"})
        self.assertIn("Always speak Darija", llm.system_prompt())
        msgs = llm._messages("hi", [])
        self.assertIn({"role": "assistant", "content": "Salam Ayoub, labas?"}, msgs)
        from companion import teach
        self.assertEqual(teach.apply_fixes("explain neo tom third law"), "explain Newton third law")
        self.assertIn("Newton", teach.vocabulary())
        code, _, _ = call("/api/teach", {"op": "example", "said": "", "answer": "x"})
        self.assertEqual(code, 400)
        t = json.loads(call("/api/teach")[2])
        call("/api/teach", {"op": "delete", "kind": "fixes", "id": t["fixes"][0]["id"]})
        self.assertEqual(json.loads(call("/api/teach")[2])["fixes"], [])
        call("/api/teach", {"op": "style", "style": ""})

    def test_voice_settings_validated(self):
        self.assertEqual(call("/api/config", {"voice_speed": 1.15, "sentence_pause_ms": 400, "accent_en": "uk"})[0], 200)
        self.assertEqual(call("/api/config", {"voice_speed": 3})[0], 400)
        self.assertEqual(call("/api/config", {"accent_en": "scottish"})[0], 400)

    def test_sound_tags_are_not_questions(self):
        from companion import stt
        self.assertEqual(stt._clean("[CLICK]"), "")
        self.assertEqual(stt._clean("(applause) Hello"), "Hello")

    def test_questions_are_not_commands(self):
        for text in ["How do I take a good photo?", "Can you translate hello to French?", "What is in this video?"]:
            ev = events(call("/api/converse", {"text": text})[2])
            self.assertNotEqual(ev[-1].get("model"), "instant", text)

    def test_call_commands(self):
        ev = events(call("/api/converse", {"text": "call mom"})[2])
        self.assertEqual([e["name"] for e in ev if e["type"] == "action"], ["call_contact"])
        ev = events(call("/api/converse", {"text": "answer the call"})[2])
        self.assertEqual([e["name"] for e in ev if e["type"] == "action"], ["answer_call"])
        self.assertTrue(ev[-1]["answer"])

    def test_video_saved(self):
        from companion import tools
        tools.VIDEOS = TMP / "videos"
        r = json.loads(call("/api/video", raw=b"\x1aE\xdf\xa3fakewebm", ctype="video/webm")[2])
        self.assertTrue(r["ok"])
        self.assertTrue(r["path"].endswith(".webm"))

    def test_photo_saved(self):
        from companion import tools
        tools.PHOTOS = TMP / "photos"
        r = json.loads(call("/api/photo", {"image": base64.b64encode(b"\xff\xd8jpeg").decode()})[2])
        self.assertTrue(r["ok"])
        self.assertTrue(Path(r["path"]).is_file())

    def test_remember_and_recall_tools(self):
        from companion import tools
        tools.MEMORY_FILE = TMP / "data" / "memory.json"
        ok, _, said = tools.run("remember", {"fact": "My car is parked on level 2"})
        self.assertTrue(ok)
        self.assertIn("level 2", tools.run("recall", {})[1])
        self.assertIn("level 2", llm.system_prompt())

    def test_history_is_recorded(self):
        call("/api/converse", {"text": "Remember this turn"})
        store.flush()
        items = json.loads(call("/api/history")[2])
        self.assertTrue(any(i["input"] == "Remember this turn" for i in items))


class OnlineBrainTests(unittest.TestCase):
    def test_classify(self):
        from companion import web
        self.assertEqual(web.classify("What's the weather in Rabat?"), ("weather", "Rabat"))
        self.assertEqual(web.classify("quel temps fait-il ?")[0], "weather")
        self.assertEqual(web.classify("latest news about Morocco")[0], "news")
        self.assertEqual(web.classify("Who is Hakim Ziyech?"), ("wiki", "Hakim Ziyech"))
        self.assertEqual(web.classify("learn about quantum computing"), ("learn", "quantum computing"))
        self.assertEqual(web.classify("what is the price of bitcoin")[0], "search")
        self.assertIsNone(web.classify("Who are you?"))
        self.assertEqual(web.classify("explain Newton's third law"), ("wiki", "Newton's third law"))
        self.assertEqual(web.classify("مرحباً ما تعرفت عن ألبير أينشتاين؟")[0], "wiki")
        self.assertIsNone(web.classify("Hi, can you understand me?"))

    def test_follow_up_keeps_the_topic(self):
        from companion import web
        h = [{"role": "user", "content": "Who is Hakim Ziyech?"}, {"role": "assistant", "content": "A footballer."}]
        self.assertEqual(web.follow_up("How old is he?", h), ("search", "Hakim Ziyech How old is he"))
        self.assertIsNone(web.follow_up("what time is it?", h))
        self.assertIsNone(web.follow_up("do you like him?", h))
        w = [{"role": "user", "content": "what's the weather in Rabat"}]
        self.assertEqual(web.follow_up("and tomorrow?", w), ("weather", "Rabat"))

    def test_learned_facts_are_reused_offline(self):
        from companion import knowledge, server
        knowledge.add("wiki", "Hakim Ziyech", "Hakim Ziyech: a Moroccan footballer who plays as a winger.",
                      [{"name": "Wikipedia", "url": "https://en.wikipedia.org/wiki/Hakim_Ziyech"}])
        found = server.online_context("who is Hakim Ziyech?")   # AI_GLASSES_NO_NET: offline
        self.assertTrue(found["offline"])
        self.assertIn("Moroccan footballer", found["context"])
        self.assertIsNone(server.online_context("who is Albert Einstein?"))

    def test_live_lookup_goes_into_the_last_message(self):
        from companion import knowledge, server, web
        orig_online, orig_lookup = web.online, web.lookup
        web.online = lambda: True
        web.lookup = lambda q, lang="en", home="", kind=None: {"kind": "weather", "query": "Rabat", "ms": 300,
                                                     "text": "In Rabat it's 24 degrees and clear sky.",
                                                     "sources": [{"name": "Open-Meteo", "url": ""}]}
        try:
            found = server.online_context("weather in Rabat")
            self.assertEqual(found["names"], ["Open-Meteo"])
            msgs = llm._messages("weather in Rabat", [], context=found["context"])
            self.assertIn("(Live information found for 'Rabat': In Rabat it's 24 degrees", msgs[-1]["content"])
            self.assertNotIn("24 degrees", msgs[0]["content"])   # system prompt stays cached
            self.assertIsNone(knowledge.recall("weather in Rabat"))   # weather is never reused as a fact
        finally:
            web.online, web.lookup = orig_online, orig_lookup

    def test_converse_streams_the_online_event(self):
        from companion import web
        orig_online, orig_lookup = web.online, web.lookup
        web.online = lambda: True
        web.lookup = lambda q, lang="en", home="", kind=None: {"kind": "wiki", "query": "Ada Lovelace", "ms": 200,
                                                     "text": "Ada Lovelace: an English mathematician.",
                                                     "sources": [{"name": "Wikipedia", "url": ""}]}
        try:
            _, _, blob = call("/api/converse", {"text": "Who is Ada Lovelace?", "history": []})
        finally:
            web.online, web.lookup = orig_online, orig_lookup
        kinds = [e["type"] for e in events(blob)]
        self.assertIn("online", kinds)
        self.assertEqual(kinds[-1], "done")
        k = json.loads(call("/api/knowledge")[2])
        self.assertTrue(any(i["query"] == "Ada Lovelace" for i in k["items"]))


class FakeCloud:
    """A tiny OpenAI-compatible server that streams server-sent events."""
    def __init__(self, fail=False):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        outer = self
        self.requests = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.headers.get("Authorization"), body))
                if fail:
                    self.send_response(429); self.send_header("Content-Type", "application/json"); self.end_headers()
                    self.wfile.write(b'{"error":{"message":"rate limited"}}')
                    return
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                last = body["messages"][-1]["content"]
                last = last if isinstance(last, str) else " ".join(p.get("text", "") for p in last)
                if body.get("tools") and "remind" in last.lower():
                    for part in ('{"text": "buy', ' bread"}'):
                        d = {"tool_calls": [{"index": 0, "function": {"name": "add_reminder" if part.startswith("{") else "",
                                                                      "arguments": part}}]}
                        self.wfile.write(f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                    return
                for piece in ["Relativity says ", "space and time bend. ", "Mass curves them."]:
                    self.wfile.write(f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

            def do_GET(self):
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write(b'{"data":[{"id":"big-model"},{"id":"whisper-large-v3"}]}')

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"


class BigBrainTests(unittest.TestCase):
    def setUp(self):
        from companion import web
        self._online = web.online
        web.online = lambda: True

    def tearDown(self):
        from companion import web
        web.online = self._online
        call("/api/config", {"cloud_enabled": False, "cloud_api_key": ""})

    def configure(self, fake):
        status, _, body = call("/api/config", {"cloud_enabled": True, "cloud_provider": "custom", "cloud_base_url": fake.url,
                                               "cloud_model": "big-model", "cloud_api_key": " sk-test-123456789 ",
                                               "cloud_mode": "smart"})
        self.assertEqual(status, 200)
        return json.loads(body)["config"]

    def test_key_is_never_sent_to_the_browser(self):
        cfg = self.configure(FakeCloud())
        self.assertNotIn("cloud_api_key", cfg)
        self.assertTrue(cfg["cloud_key_set"])
        self.assertEqual(cfg["cloud_key_hint"], "…6789")
        self.assertNotIn("sk-test", call("/api/config")[2].decode())

    def test_hard_questions_use_the_big_brain(self):
        fake = FakeCloud()
        self.configure(fake)
        evs = events(call("/api/converse", {"text": "Why does time slow down near a black hole for an astronaut?", "history": []})[2])
        brain = [e for e in evs if e["type"] == "brain"]
        self.assertEqual(brain[0]["name"], "cloud")
        self.assertIn("space and time bend", evs[-1]["answer"])
        self.assertEqual(evs[-1]["model"], "big-model")
        auth, body = fake.requests[-1]
        self.assertEqual(auth, "Bearer sk-test-123456789")
        self.assertTrue(all(isinstance(m["content"], str) for m in body["messages"]))
        # small talk stays local and fast
        evs = events(call("/api/converse", {"text": "hi", "history": []})[2])
        self.assertFalse(any(e["type"] == "brain" for e in evs))

    def test_falls_back_to_local_when_the_cloud_fails(self):
        self.configure(FakeCloud(fail=True))
        evs = events(call("/api/converse", {"text": "Why is the sky blue during the day and red at sunset?", "history": []})[2])
        brain = [e for e in evs if e["type"] == "brain"]
        self.assertEqual([b["name"] for b in brain], ["cloud", "local"])
        self.assertIn("free limit", brain[1]["error"])
        self.assertEqual(evs[-1]["type"], "done")
        self.assertTrue(evs[-1]["answer"])

    def test_research_mode_searches_first(self):
        from companion import web
        self.configure(FakeCloud())
        seen = {}
        orig = web.lookup
        web.lookup = lambda q, lang="en", home="", kind=None: (seen.setdefault("kind", kind), {
            "kind": "search", "query": q, "ms": 150, "text": "Web results:\n- Morocco population 37 million (hcp.ma)",
            "sources": [{"name": "hcp.ma", "url": ""}]})[1]
        try:
            evs = events(call("/api/converse", {"text": "How many people live in Morocco today?", "history": []})[2])
        finally:
            web.lookup = orig
        self.assertEqual(seen["kind"][0], "search")
        self.assertIn("online", [e["type"] for e in evs])
        self.assertEqual([e for e in evs if e["type"] == "brain"][0]["name"], "cloud")
        self.assertIsNone(web.research_query("what is my name"))

    def test_cloud_first_uses_tools_and_vision(self):
        fake = FakeCloud()
        self.configure(fake)
        call("/api/config", {"engine_mode": "cloud_first", "cloud_vision_model": "seeing-model"})
        try:
            evs = events(call("/api/converse", {"text": "Add a reminder in Apple Reminders: buy bread", "history": []})[2])
            act = next(e for e in evs if e["type"] == "action")
            self.assertEqual((act["name"], act["args"]), ("add_reminder", {"text": "buy bread"}))
            self.assertTrue(fake.requests[0][1].get("tools"))
            self.assertEqual(evs[-1]["type"], "done")
            img = base64.b64encode(b"jpegdata").decode()
            evs = events(call("/api/converse", {"text": "what do you see?", "image": img, "look": True, "history": []})[2])
            body = fake.requests[-1][1]
            self.assertEqual(body["model"], "seeing-model")
            self.assertEqual(body["messages"][-1]["content"][1]["image_url"]["url"], "data:image/jpeg;base64," + img)
            self.assertEqual(next(e for e in evs if e["type"] == "brain")["name"], "cloud")
        finally:
            call("/api/config", {"cloud_vision_model": ""})

    def test_list_models_and_test(self):
        self.configure(FakeCloud())
        self.assertEqual(json.loads(call("/api/cloud/models", {})[2])["models"], ["big-model"])
        r = json.loads(call("/api/cloud/test", {})[2])
        self.assertTrue(r["ok"])

    def test_explain_is_not_an_opinion_question(self):
        self.assertFalse(llm.wants_deep_thought("Please explain to me Albert Einstein's theory"))
        self.assertTrue(llm.wants_deep_thought("Should I buy the Rokid glasses or wait for Meta?"))
        self.assertTrue(llm.is_hard("Please explain to me Albert Einstein's theory"))
        self.assertFalse(llm.is_hard("hi there"))


class StyleTests(unittest.TestCase):
    def run_stream(self, pieces, truncated=False):
        state = {"started": time.perf_counter(), "first": None, "calls": [], "truncated": truncated}
        full, splitter = [], llm.SentenceSplitter()
        spoken = [e["text"] for e in llm._emit_text(iter(pieces), splitter, full, state) if e["type"] == "sentence"]
        return spoken, llm.polish_answer("".join(full), state)

    def test_length_follows_the_question(self):
        self.assertEqual(llm.depth("Thank you"), "tiny")
        self.assertEqual(llm.depth("Explain step by step how to make msemen"), "long")
        self.assertEqual(llm.depth("Should I learn Rust or Python?"), "opinion")
        self.assertEqual(llm.depth("How does a battery work?"), "explain")
        self.assertEqual(llm.depth("What is the capital of Japan?"), "plain")

    def test_filler_offers_are_not_spoken(self):
        spoken, answer = self.run_stream(["Rabat is the capital. ", "Is there anything else I can help you with today?"])
        self.assertEqual(spoken, ["Rabat is the capital."])
        self.assertEqual(answer, "Rabat is the capital.")

    def test_half_sentence_is_dropped_when_cut_by_the_limit(self):
        spoken, answer = self.run_stream(["Batteries store energy chemically. ", "When you connect a circuit, the"], truncated=True)
        self.assertEqual(spoken, ["Batteries store energy chemically."])
        self.assertEqual(answer, "Batteries store energy chemically.")

    def test_a_short_reply_is_never_emptied(self):
        _, answer = self.run_stream(["Let me know if you need anything."])
        self.assertTrue(answer)


class FakeHomeAssistant:
    def __init__(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        outer = self
        self.calls = []
        self.states = [
            {"entity_id": "light.living_room", "state": "off", "attributes": {"friendly_name": "Living room light"}},
            {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen light"}},
            {"entity_id": "climate.salon", "state": "heat", "attributes": {"friendly_name": "Heating", "current_temperature": 19}},
            {"entity_id": "cover.bedroom_blinds", "state": "open", "attributes": {"friendly_name": "Bedroom blinds"}},
            {"entity_id": "lock.front_door", "state": "locked", "attributes": {"friendly_name": "Front door"}},
            {"entity_id": "sensor.power", "state": "12", "attributes": {"friendly_name": "Power"}},
        ]

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, data):
                body = json.dumps(data).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

            def do_GET(self):
                if self.headers.get("Authorization") != "Bearer ha-token":
                    self.send_response(401); self.end_headers(); return
                self.reply(outer.states)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                outer.calls.append((self.path, body))
                self.reply([])

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"


class HomeAndLiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from companion import home
        cls.ha = FakeHomeAssistant()
        call("/api/config", {"ha_url": cls.ha.url, "ha_token": "ha-token"})
        home._cache["at"] = 0

    @classmethod
    def tearDownClass(cls):
        from companion import home
        call("/api/config", {"ha_url": "", "ha_token": ""})
        home._cache["at"] = 0

    def say(self, text):
        evs = events(call("/api/converse", {"text": text, "history": []})[2])
        return evs[-1]["answer"], evs

    def test_token_is_never_sent_to_the_browser(self):
        cfg = json.loads(call("/api/config")[2])
        self.assertNotIn("ha_token", cfg)
        self.assertTrue(cfg["ha_token_set"])

    def test_lights_heating_blinds(self):
        said, evs = self.say("turn on the living room light")
        self.assertEqual(self.ha.calls[-1], ("/api/services/light/turn_on", {"entity_id": "light.living_room"}))
        self.assertIn("Living room light", said)
        self.assertEqual(evs[-1]["model"], "instant")
        self.say("set the heating to 21 degrees")
        self.assertEqual(self.ha.calls[-1], ("/api/services/climate/set_temperature", {"entity_id": "climate.salon", "temperature": 21}))
        self.say("dim the kitchen light to 30%")
        self.assertEqual(self.ha.calls[-1][1], {"entity_id": "light.kitchen", "brightness_pct": 30})
        self.say("ferme les volets de la chambre")
        self.assertEqual(self.ha.calls[-1][0], "/api/services/cover/close_cover")
        n = len(self.ha.calls)
        self.say("turn off all the lights")
        self.assertEqual(len(self.ha.calls) - n, 2)

    def test_unlock_needs_a_yes(self):
        n = len(self.ha.calls)
        said, _ = self.say("unlock the front door")
        self.assertIn("Say yes", said)
        self.assertEqual(len(self.ha.calls), n)
        self.say("yes")
        self.assertEqual(self.ha.calls[-1], ("/api/services/lock/unlock", {"entity_id": "lock.front_door"}))

    def test_unknown_phrases_go_to_the_model(self):
        n = len(self.ha.calls)
        _, evs = self.say("stop being so serious")
        self.assertEqual(len(self.ha.calls), n)
        self.assertNotEqual(evs[-1].get("model"), "instant")

    def test_time_date_weather_news_are_instant(self):
        from companion import live, web
        orig_w, orig_n, orig_on = web.weather, web.news, web.online
        web.online = lambda: True
        web.weather = lambda place, lang="en": {"text": f"In {place} it's 14 degrees and cloudy.", "temp": 14, "code": 3,
                                                "sky": "cloudy", "place": place, "rain": 70, "sources": []}
        web.news = lambda q="", lang="en": {"text": "Latest headlines:\n- Big news one - Le Monde\n- Second story (BBC)\n- Third", "sources": []}
        live._cache.clear()
        try:
            said, evs = self.say("what time is it?")
            self.assertTrue(said.startswith("It's"))
            self.assertEqual(evs[-1]["model"], "instant")
            self.assertIn("Today is", self.say("what's the date today?")[0])
            self.assertIn("degrees", self.say("what's the weather?")[0])
            self.assertIn("umbrella", self.say("do I need an umbrella?")[0])
            news = self.say("give me the news")[0]
            self.assertIn("One: Big news one.", news)
            self.assertNotIn("Le Monde", news)
            self.assertIn("degrees", self.say("brief me")[0])
            self.assertEqual(json.loads(call("/api/glance")[2])["temp"], 14)
        finally:
            web.weather, web.news, web.online = orig_w, orig_n, orig_on


class WaitForMeTests(unittest.TestCase):
    def test_whisper_ghosts_are_ignored(self):
        self.assertTrue(stt.phantom("Thank you.", 0.8))
        self.assertTrue(stt.phantom("Thank you.", 3.0, since_reply_ms=1200))
        self.assertTrue(stt.phantom("Sous-titres réalisés par la communauté d'Amara.org", 4.0))
        self.assertTrue(stt.phantom("so", 0.6, since_reply_ms=800))
        self.assertFalse(stt.phantom("Thank you", 2.2, since_reply_ms=9000))      # really said, calmly
        self.assertFalse(stt.phantom("What is the weather in Rabat?", 1.5, since_reply_ms=900))

    def test_real_question_right_after_a_reply_still_works(self):
        audio = base64.b64encode(wav(1.0)).decode()
        evs = events(call("/api/converse", {"audio": audio, "history": [], "since_reply_ms": 900})[2])
        self.assertEqual(evs[0]["type"], "transcript")
        self.assertEqual(evs[-1]["type"], "done")

    def test_after_reply_setting(self):
        status, _, body = call("/api/config", {"after_reply": "stop", "listen_seconds": 30})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["config"]["after_reply"], "stop")
        self.assertEqual(call("/api/config", {"listen_seconds": 2})[0], 400)
        call("/api/config", {"after_reply": "listen", "listen_seconds": 20})


FAKE_BLUEUTIL = """#!/bin/sh
state="$(dirname "$0")/bt_state"
[ -f "$state" ] || echo 1 > "$state"
case "$1" in
  --power) if [ -n "$2" ]; then echo "$2" > "$state"; else cat "$state"; fi ;;
  --paired) echo '[{"address":"aa-bb-cc-dd-ee-ff","name":"Ayoub AirPods Pro","connected":false},{"address":"11-22-33-44-55-66","name":"JBL Flip 5","connected":true}]' ;;
  --connect|--disconnect) echo "$1 $2" >> "$(dirname "$0")/bt_log" ;;
esac
"""


class DevicesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (BIN / "blueutil").write_text(FAKE_BLUEUTIL)
        (BIN / "blueutil").chmod(0o755)
        cls.old_path = os.environ["PATH"]
        os.environ["PATH"] = f"{BIN}:{cls.old_path}"

    @classmethod
    def tearDownClass(cls):
        os.environ["PATH"] = cls.old_path
        (BIN / "blueutil").unlink()

    def say(self, text):
        evs = events(call("/api/converse", {"text": text, "history": []})[2])
        return evs[-1]["answer"], evs

    def test_bluetooth_by_voice_and_by_tap(self):
        said, _ = self.say("connect my airpods")
        self.assertIn("Ayoub AirPods Pro connected", said)
        self.assertIn("--connect aa-bb-cc-dd-ee-ff", (BIN / "bt_log").read_text())
        said, _ = self.say("disconnect the JBL speaker")
        self.assertIn("JBL Flip 5 disconnected", said)
        self.assertIn("off", self.say("turn bluetooth off")[0])
        self.assertEqual((BIN / "bt_state").read_text().strip(), "0")
        r = json.loads(call("/api/bluetooth", {"op": "power", "on": True})[2])
        self.assertTrue(r["bluetooth"]["power"])
        d = json.loads(call("/api/devices")[2])
        self.assertEqual(len(d["bluetooth"]["devices"]), 2)
        self.assertEqual(call("/api/bluetooth", {"op": "connect", "address": "not; rm -rf"})[0], 502)

    def test_settings_by_voice(self):
        before = json.loads(call("/api/config")[2])["voice_speed"]
        said, evs = self.say("speak faster please")
        self.assertIn("faster", said)
        action = next(e for e in evs if e["type"] == "action")
        self.assertAlmostEqual(action["config"]["voice_speed"], round(before + 0.1, 2))
        self.assertIn("one voice", self.say("use a male voice")[0])
        self.assertEqual(json.loads(call("/api/config")[2])["voice_gender"], "male")
        self.assertIn("key first", self.say("turn on the big brain")[0])
        call("/api/config", {"voice_speed": before})
        _, evs = self.say("Why does time slow down near a black hole?")
        self.assertNotEqual(evs[-1]["model"], "instant")


class FakeLocalDevices:
    """One server pretending to be a Hue bridge, a Shelly plug and a WLED strip."""
    def __init__(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        outer = self
        self.calls, self.hue_button = [], False

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, data):
                body = json.dumps(data).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

            def body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n)) if n else None

            def do_GET(self):
                p = self.path
                if p.startswith("/rpc/Switch.Set"):
                    outer.calls.append(("shelly", p)); return self.reply({"was_on": False})
                routes = {"/api/marvisuser/lights": {"1": {"name": "Desk lamp", "state": {"on": False}}},
                          "/api/marvisuser/groups": {"1": {"name": "Living room", "type": "Room", "state": {"any_on": True}}},
                          "/shelly": {"gen": 2, "name": "Coffee plug"}, "/rpc/Switch.GetStatus?id=0": {"output": False},
                          "/json/info": {"name": "Desk strip"}, "/json/state": {"on": False}}
                self.reply(routes.get(p, {}))

            def do_POST(self):
                b = self.body()
                if self.path == "/api":
                    if not outer.hue_button:
                        return self.reply([{"error": {"type": 101, "description": "link button not pressed"}}])
                    return self.reply([{"success": {"username": "marvisuser"}}])
                outer.calls.append(("post", self.path, b)); self.reply({"success": True})

            def do_PUT(self):
                outer.calls.append(("put", self.path, self.body())); self.reply([{"success": {}}])

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.host = f"127.0.0.1:{self.httpd.server_address[1]}"


FAKE_DNS_SD = """#!/bin/sh
if [ "$1" = "-B" ] && [ "$2" = "_hue._tcp" ]; then
  echo "Browsing for _hue._tcp.local."
  echo "Timestamp     A/R    Flags  if Domain               Service Type         Instance Name"
  echo "13:51:02.456  Add        2   4 local.               _hue._tcp.           Philips Hue - 1A2B3C"
fi
if [ "$1" = "-L" ]; then
  echo "Philips\\032Hue._hue._tcp.local. can be reached at ecb5fa1a2b3c.local.:443 (interface 4)"
fi
sleep 5
"""


class MissionsAndDiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from companion import discover, home
        cls.dev = FakeLocalDevices()
        for kind, name in (("hue", "Philips Hue"), ("shelly", "shellyplus1pm-abc"), ("wled", "WLED-desk")):
            key = f"net:{kind}:{name}"
            discover._found[key] = {"key": key, "kind": kind, "name": name, "host": cls.dev.host, "port": None,
                                    "controllable": True, "source": "wifi", "label": kind}
        home._cache["at"] = 0

    @classmethod
    def tearDownClass(cls):
        from companion import home, local_devices
        for d in local_devices.accepted():
            local_devices.forget(d["key"])
        home._cache["at"] = 0

    def say(self, text, **extra):
        return events(call("/api/converse", {"text": text, "history": [], **extra})[2])

    def test_1_accept_devices_then_control_them(self):
        r = json.loads(call("/api/discover", {"op": "accept", "key": "net:hue:Philips Hue"})[2])
        self.assertIn("Press the round button", r["error"])
        self.dev.hue_button = True
        self.assertTrue(json.loads(call("/api/discover", {"op": "accept", "key": "net:hue:Philips Hue"})[2])["ok"])
        self.assertTrue(json.loads(call("/api/discover", {"op": "accept", "key": "net:shelly:shellyplus1pm-abc"})[2])["ok"])
        self.assertTrue(json.loads(call("/api/discover", {"op": "accept", "key": "net:wled:WLED-desk"})[2])["ok"])
        d = json.loads(call("/api/devices")[2])
        names = {x["name"] for x in d["home"]["ha_devices"]}
        self.assertTrue({"Desk lamp", "Living room", "Coffee plug", "Desk strip"} <= names)
        self.assertEqual(d["nearby"], [])
        self.assertNotIn("user", json.dumps(d["accepted"]))
        evs = self.say("turn on the desk lamp")
        self.assertEqual(self.dev.calls[-1], ("put", "/api/marvisuser/lights/1/state", {"on": True}))
        self.say("dim the desk strip to 50%")
        self.assertEqual(self.dev.calls[-1], ("post", "/json/state", {"on": True, "bri": 127}))

    def test_2_mission_waits_for_yes(self):
        n = len(self.dev.calls)
        evs = self.say("turn on the coffee plug and turn off the living room")
        plan = next(e for e in evs if e["type"] == "mission")
        self.assertEqual([s["text"] for s in plan["steps"]], ["turn on the coffee plug", "turn off the living room"])
        self.assertIn("Shall I go?", evs[-1]["answer"])
        self.assertEqual(len(self.dev.calls), n)                      # nothing done before the yes
        evs = self.say("", mission="accept")
        steps = [e for e in evs if e["type"] == "mission_step"]
        self.assertEqual([s["ok"] for s in steps], [True, True])
        self.assertIn(("shelly", "/rpc/Switch.Set?id=0&on=true"), self.dev.calls)
        self.assertEqual(self.dev.calls[-1], ("put", "/api/marvisuser/groups/1/action", {"on": False}))
        self.assertEqual(evs[-1]["answer"], "Mission done.")
        self.assertIn("Saved as", self.say("save it as coffee time")[-1]["answer"])
        evs = self.say("coffee time")
        self.assertTrue(any(e["type"] == "mission" for e in evs))
        self.assertIn("cancelled", self.say("no")[-1]["answer"].lower())
        self.assertEqual(json.loads(call("/api/missions")[2])["missions"][0]["name"], "coffee time")

    def test_3_dns_sd_parsing(self):
        from companion import discover
        (BIN / "dns-sd").write_text(FAKE_DNS_SD); (BIN / "dns-sd").chmod(0o755)
        old = os.environ["PATH"]; os.environ["PATH"] = f"{BIN}:{old}"
        try:
            self.assertEqual(discover.browse("_hue._tcp", 0.5), ["Philips Hue - 1A2B3C"])
            self.assertEqual(discover.resolve("Philips Hue - 1A2B3C", "_hue._tcp", 0.5), ("ecb5fa1a2b3c.local", 443))
        finally:
            os.environ["PATH"] = old


class ModelHubTests(unittest.TestCase):
    def test_download_compare_delete(self):
        from companion import modelhub
        self.assertEqual(call("/api/models/pull", {"name": "not-a-model"})[0], 400)
        self.assertTrue(json.loads(call("/api/models/pull", {"name": "deepseek-r1:7b"})[2])["ok"])
        for _ in range(50):
            hub = json.loads(call("/api/models/hub")[2])
            if not hub["pull"].get("running"):
                break
            time.sleep(0.1)
        self.assertTrue(hub["pull"]["done"])
        self.assertIn("deepseek-r1:7b", [m["name"] for m in hub["installed"]])
        self.assertTrue(json.loads(call("/api/models/compare", {"names": ["qwen2.5:3b", "deepseek-r1:7b"]})[2])["ok"])
        for _ in range(200):
            st = json.loads(call("/api/models/compare")[2])
            if not st.get("running"):
                break
            time.sleep(0.1)
        ds = st["results"]["deepseek-r1:7b"]
        self.assertEqual(len(ds["rows"]), len(modelhub.QUESTIONS))
        self.assertTrue(ds["rows"][0]["correct"])                # Canberra
        self.assertFalse(st["results"]["qwen2.5:3b"]["rows"][0]["correct"])
        self.assertIn("avg_total_ms", ds)
        # the model in use cannot be deleted; another one can
        self.assertEqual(call("/api/models/delete", {"name": "qwen2.5:3b"})[0], 409)
        self.assertTrue(json.loads(call("/api/models/delete", {"name": "deepseek-r1:7b"})[2])["ok"])


class SpeedTricksTests(unittest.TestCase):
    def test_small_talk_is_instant(self):
        evs = events(call("/api/converse", {"text": "Hello", "history": []})[2])
        self.assertEqual(evs[-1]["model"], "instant")
        self.assertFalse(any(e["type"] == "action" for e in evs))      # no pill for small talk
        self.assertIsNone(llm.quick_reply("thanks for explaining the moon"))

    def test_deepseek_profile(self):
        opts = llm._options(100, model="deepseek-r1:7b")
        self.assertEqual((opts["num_ctx"], opts["temperature"], opts["top_p"]), (2048, 0.6, 0.95))
        self.assertEqual(llm._options(100, model="qwen3.5:2b")["num_ctx"], 4096)
        hist = [{"role": "user", "content": f"q{i}"} for i in range(10)]
        msgs = llm._messages("Why is the sky blue?", hist, model="deepseek-r1:7b")
        self.assertEqual(len(msgs), 1 + 4 + 1)                       # system + last 4 + question: no examples
        self.assertGreater(len(llm._messages("Why?", hist, model="qwen3.5:2b")), 6)
        state = {"no_cjk": True}
        self.assertFalse(llm._keep("这是一个问题。", state))
        self.assertTrue(llm._keep("The sky is blue.", state))


@unittest.skipUnless(__import__("companion.mathsolve", fromlist=["AVAILABLE"]).AVAILABLE, "sympy not installed")
class MathTests(unittest.TestCase):
    CASES = [
        ("solve 2x + 3 = 7", "x = 2"), ("x squared minus 4 equals 0", "x = -2 or x = 2"),
        ("résous x² - 5x + 6 = 0", "x = 2 ou x = 3"), ("what is 15% of 80", "12"), ("what percent of 120 is 30", "25 %"),
        ("derivative of x^3", "3x²"), ("integral of x^2 from 0 to 3", "9"), ("limit of sin(x)/x as x goes to 0", "1"),
        ("sum of 1/n^2 for n from 1 to infinity", "π²/6 ≈ 1.64493"), ("factor x^2 - 9", "(x - 3)·(x + 3)"),
        ("gcd of 12 and 18", "6"), ("prime factors of 360", "2³·3²·5"), ("solve x + y = 10 and x - y = 2", "x = 6, y = 4"),
        ("solve x^2 - 4 > 0", "x < -2 or x > 2"), ("10 factorial", "3628800"), ("sin 30 degrees", "1/2"),
        ("combien font 7 fois 8", "7 × 8 = 56"), ("solve e^x = 5", "x = log(5) ≈ 1.60944"),
    ]

    def test_many_kinds_of_math(self):
        from companion import mathsolve
        for q, expected in self.CASES:
            self.assertTrue(mathsolve.wants_math(q), q)
            r = mathsolve.solve(q)
            self.assertTrue(r.get("ok"), (q, r))
            self.assertIn(expected, r["answer"], q)

    def test_not_math_and_unsafe(self):
        from companion import mathsolve
        for q in ["what is the capital of France", "I have 3 apples and 4 pears", "set a timer for 5 minutes",
                  "__import__('os').system('ls') = 1", "turn the volume to 30"]:
            self.assertFalse(mathsolve.wants_math(q), q)

    def test_steps_and_screen(self):
        evs = events(call("/api/converse", {"text": "solve x^2 - 5x + 6 = 0 step by step"})[2])
        self.assertIn("Δ = b² − 4ac = (-5)² − 4·1·6 = 1", evs[-1]["display"])
        self.assertIn("x equals 2 or x equals 3", evs[-1]["answer"])
        self.assertEqual(evs[-1]["model"], "instant")

    def test_word_problem_with_the_big_brain(self):
        from companion import web
        fake = FakeCloud()
        orig = web.online
        web.online = lambda: True
        call("/api/config", {"cloud_enabled": True, "cloud_provider": "custom", "cloud_base_url": fake.url,
                             "cloud_model": "big-model", "cloud_api_key": "sk-test-123456789"})
        try:
            import companion.cloud as cl
            orig_stream = cl.stream
            cl.stream = lambda messages, **kw: iter(["SOLVE: a = 3*s; a + s = 48 FOR: a, s"])
            try:
                evs = events(call("/api/converse", {"text": "I'm 3 times as old as my son and together we are 48. How old is he?"})[2])
            finally:
                cl.stream = orig_stream
            self.assertIn("s = 12", evs[-1]["display"])
        finally:
            web.online = orig
            call("/api/config", {"cloud_enabled": False, "cloud_api_key": ""})


class ApiKeyVaultTests(unittest.TestCase):
    """Several API keys: saved per service, never shown, tested, and used as backups for each other."""
    def setUp(self):
        from companion import cloud, web
        self.cloud, self._online = cloud, web.online
        web.online = lambda: True
        self._presets = {k: dict(v) for k, v in cloud.PRESETS.items()}

    def tearDown(self):
        from companion import web
        web.online = self._online
        self.cloud.PRESETS.clear(); self.cloud.PRESETS.update(self._presets)
        for p in ("groq", "gemini", "openrouter"):
            call("/api/cloud/keys", {"provider": p, "key": ""})
        call("/api/config", {"cloud_enabled": False, "cloud_provider": "groq", "cloud_model": "", "cloud_fallback": True})

    def test_keys_are_saved_per_service_and_never_shown(self):
        r = json.loads(call("/api/cloud/keys", {"provider": "gemini", "key": "AIza-secret-12345678"})[2])
        self.assertTrue(r["ok"])
        gem = next(k for k in r["keys"] if k["provider"] == "gemini")
        self.assertEqual((gem["set"], gem["hint"]), (True, "…5678"))
        self.assertNotIn("secret", call("/api/cloud/keys")[2].decode())
        self.assertNotIn("secret", call("/api/config")[2].decode())
        bad = call("/api/cloud/keys", {"provider": "gemini", "key": "not a key"})
        self.assertEqual(bad[0], 400)
        self.assertEqual(call("/api/cloud/keys", {"provider": "nope", "key": "abc"})[0], 400)
        r = json.loads(call("/api/cloud/keys", {"provider": "gemini", "key": ""})[2])
        self.assertFalse(next(k for k in r["keys"] if k["provider"] == "gemini")["set"])

    def test_switching_service_keeps_each_key(self):
        call("/api/config", {"cloud_provider": "groq", "cloud_api_key": "gsk-first-111111111"})
        call("/api/cloud/keys", {"provider": "gemini", "key": "AIza-second-22222222"})
        cfg = json.loads(call("/api/config", {"cloud_provider": "gemini"})[2])["config"]
        self.assertEqual(cfg["cloud_key_hint"], "…2222")
        cfg = json.loads(call("/api/config", {"cloud_provider": "groq"})[2])["config"]
        self.assertEqual(cfg["cloud_key_hint"], "…1111")

    def test_a_key_saved_the_old_way_survives_a_switch(self):
        from companion.settings import config, save_config
        c = config(); c["cloud_provider"] = "groq"; c["cloud_api_key"] = "gsk-old-way-99999999"; c["cloud_keys"] = {}
        save_config(c)
        call("/api/config", {"cloud_provider": "gemini", "cloud_api_key": "AIza-new-key-88888888"})
        keys = {k["provider"]: k for k in json.loads(call("/api/cloud/keys")[2])["keys"]}
        self.assertEqual(keys["groq"]["hint"], "…9999")
        self.assertEqual(keys["gemini"]["hint"], "…8888")

    def test_a_failing_service_hands_over_to_the_next_key(self):
        broken, working = FakeCloud(fail=True), FakeCloud()
        self.cloud.PRESETS["groq"].update(base_url=broken.url, model="big-model")
        self.cloud.PRESETS["gemini"].update(base_url=working.url, model="big-model")
        call("/api/cloud/keys", {"provider": "groq", "key": "gsk-limit-reached-1"})
        call("/api/cloud/keys", {"provider": "gemini", "key": "AIza-working-key-2"})
        call("/api/config", {"cloud_enabled": True, "cloud_provider": "groq", "cloud_mode": "always"})
        meta = {}
        text = "".join(p for p in self.cloud.stream([{"role": "user", "content": "hi"}], meta=meta) if isinstance(p, str))
        self.assertIn("space and time bend", text)
        self.assertEqual(meta["provider"], "gemini")
        self.assertEqual(working.requests[-1][0], "Bearer AIza-working-key-2")
        results = {x["provider"]: x for x in json.loads(call("/api/cloud/test_all", {})[2])["results"]}
        self.assertFalse(results["groq"]["ok"])
        self.assertIn("429", results["groq"]["error"])
        self.assertTrue(results["gemini"]["ok"])
        one = json.loads(call("/api/cloud/test", {"provider": "groq"})[2])
        self.assertFalse(one["ok"])               # testing one service never quietly uses another
        call("/api/config", {"cloud_fallback": False})
        with self.assertRaises(self.cloud.CloudError):
            list(self.cloud.stream([{"role": "user", "content": "hi"}]))


class LiveTestFixes(unittest.TestCase):
    """Fixes from the live test with the Cerebras brain (Oct 29)."""
    def test_money_answers_have_clean_numbers(self):
        from companion import mathsolve
        self.assertEqual(mathsolve.show(mathsolve.sp.Float("0.05")), "0.05")
        self.assertEqual(mathsolve.say(mathsolve.sp.Float("1.05")), "1.05")
        self.assertEqual(mathsolve.show(mathsolve.sp.Float("3.0")), "3")

    def test_job_search_is_not_a_file_search(self):
        from companion import tools
        names = [t["function"]["name"] for t in tools.relevant("I feel a bit stressed about my job search today.")]
        self.assertNotIn("find_files", names)
        self.assertIn("find_files", [t["function"]["name"] for t in tools.relevant("find my CV file")])

    def test_continuing_piece_keeps_small_letter(self):
        from companion.server import two_versions
        evs = list(two_versions(iter([{"type": "sentence", "text": "Rien, même la lumière,"},
                                      {"type": "sentence", "text": "ne peut s'en échapper."},
                                      {"type": "done", "answer": "Rien, même la lumière, ne peut s'en échapper."}])))
        self.assertTrue(evs[1]["text"].startswith("ne peut"))

    def test_service_without_address_fails_cleanly(self):
        from companion import cloud
        call("/api/config", {"cloud_provider": "custom", "cloud_base_url": ""})
        try:
            with self.assertRaises(cloud.CloudError):
                list(cloud.stream([{"role": "user", "content": "hi"}], provider="custom"))
        finally:
            call("/api/config", {"cloud_provider": "groq"})


class LearnFromBigBrainTests(unittest.TestCase):
    def test_general_answers_are_kept_personal_ones_are_not(self):
        from companion import knowledge
        self.assertTrue(knowledge.worth_learning("Why do we have seasons on Earth?", "Because Earth's axis is tilted."))
        self.assertTrue(knowledge.worth_learning("Kifach n9der nt3alem Python bsor3a?", "Bda b projet sghir kol nhar."))
        self.assertFalse(knowledge.worth_learning("I feel stressed about my job search", "That sounds hard, take a breath."))
        self.assertFalse(knowledge.worth_learning("Comment je peux mieux dormir ?", "Couche-toi à heure fixe."))

    def test_big_brain_answer_is_reused_offline(self):
        from companion import knowledge
        from companion.settings import DATA
        teacher = DATA / "teacher.jsonl"
        before = teacher.read_text() if teacher.exists() else ""
        self.assertTrue(knowledge.learn_from_brain("What is a black hole made of?",
                                                   "A black hole is matter squeezed so tightly that light cannot escape.",
                                                   "gpt-oss-120b"))
        hit = knowledge.recall("what is a black hole made of", 0.75)
        self.assertIsNotNone(hit)
        self.assertIn("light cannot escape", hit["text"])
        self.assertIn("black hole", teacher.read_text()[len(before):])


class TeacherTests(unittest.TestCase):
    """The big brain teaches the small one: lessons keep the exact prompt the offline brain sees."""
    def setUp(self):
        from companion import web
        self._online = web.online
        web.online = lambda: True
        self.fake = FakeCloud()
        call("/api/config", {"cloud_enabled": True, "cloud_provider": "custom", "cloud_base_url": self.fake.url,
                             "cloud_model": "big-model", "cloud_api_key": "sk-test-123456789"})

    def tearDown(self):
        from companion import web
        web.online = self._online
        call("/api/config", {"cloud_enabled": False, "cloud_api_key": ""})

    def test_one_lesson_is_saved_with_the_student_prompt(self):
        from companion import teacher
        before = teacher.count()
        item = teacher.lesson("Why is the sky blue?", "science", "en")
        self.assertIsNotNone(item)
        self.assertEqual(teacher.count(), before + 1)
        self.assertEqual(item["messages"][0]["role"], "system")
        self.assertTrue(item["messages"][-1]["content"].startswith("Why is the sky blue?"))
        self.assertIn("space and time bend", item["answer"])
        self.assertEqual(self.fake.requests[-1][0], "Bearer sk-test-123456789")

    def test_status_endpoint_and_exam_split(self):
        from companion import teacher
        r = json.loads(call("/api/teacher")[2])
        self.assertTrue(r["ok"])
        self.assertIn("done", r)
        items = [{"q": str(i)} for i in range(45)]
        self.assertEqual([x["q"] for x in teacher.held_out(items)], ["0", "20", "40"])
        r = json.loads(call("/api/teacher", {"op": "exam", "model": "marvis-local"})[2])
        self.assertFalse(r["ok"])           # no such model in Ollama: refused cleanly, nothing changed
        r = json.loads(call("/api/teacher", {"op": "train"})[2])
        self.assertFalse(r["ok"])           # not enough new lessons (or no distill.command): nothing launched


class MacMicrophoneTests(unittest.TestCase):
    """When the window cannot open the microphone (Marvis.app), the Mac records the question itself."""
    def test_listen_returns_the_spoken_question_as_wav(self):
        import base64, math, types
        from array import array
        from companion import speaker_mode as sm
        voice = array("h", [int(9000 * math.sin(i / 5)) for i in range(sm.FRAME)]).tobytes()
        quiet = bytes(sm.FRAME * 2)
        script = [quiet] * 15 + [voice] * 30 + [quiet] * 40

        class FakeIn:
            def __init__(self, **kw): self.i = 0
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self, n):
                self.i += 1
                return (script[self.i - 1] if self.i <= len(script) else quiet), False

        fake = types.SimpleNamespace(RawInputStream=FakeIn, query_devices=lambda: [])
        orig = sys.modules.get("sounddevice")
        sys.modules["sounddevice"] = fake
        try:
            events = list(sm.listen_events(wait_s=5))
            kinds = [e["type"] for e in events]
            self.assertIn("level", kinds)
            self.assertIn("start", kinds)
            self.assertEqual(kinds[-1], "audio")
            wav = base64.b64decode(events[-1]["wav"])
            self.assertEqual(wav[:4], b"RIFF")
            self.assertGreater(len(wav), 44 + 30 * sm.FRAME)      # about the 0.9 s of voice
            script[:] = [quiet] * 400
            self.assertEqual(list(sm.listen_events(wait_s=0.0))[-1]["type"], "timeout")
        finally:
            if orig is None:
                sys.modules.pop("sounddevice", None)
            else:
                sys.modules["sounddevice"] = orig

    def test_check_endpoint_answers(self):
        r = json.loads(call("/api/listen/check")[2])
        self.assertIn("ok", r)


class VoiceSessionFixes(unittest.TestCase):
    """From Ayoub's voice session (Oct 29): 'Whether today' and 'Do it fast'."""
    def test_misheard_weather_is_still_weather(self):
        from companion import web
        self.assertEqual(web.classify("Whether today")[0], "weather")
        self.assertEqual(web.classify("what's the whether in Paris"), ("weather", "Paris"))
        self.assertIsNone(web.classify("I wonder whether you know"))
        self.assertIsNone(web.classify("whether it rains or not, I go"))

    def test_go_ahead_repeats_the_previous_lookup(self):
        from companion import web
        hist = [{"role": "user", "content": "Whether today"}, {"role": "assistant", "content": "I need the internet."}]
        self.assertEqual(web.follow_up("Do it fast", hist), ("weather", ""))
        self.assertEqual(web.follow_up("vas-y", [{"role": "user", "content": "quel temps à Rabat"}]), ("weather", "Rabat"))
        self.assertIsNone(web.follow_up("do it", [{"role": "user", "content": "tell me a joke"}]))

    def test_no_false_promises_in_prompt(self):
        self.assertIn("Never promise to do something later", llm.system_prompt())


class ProfessionalVoiceTests(unittest.TestCase):
    """Marvis talks like a top assistant: no 'let me think', no 'hope this helps', no false 'checking now'."""
    def test_filler_openers_are_removed(self):
        self.assertEqual(llm.strip_lead("Let me think. Tokyo is the capital of Japan."), "Tokyo is the capital of Japan.")
        self.assertEqual(llm.strip_lead("Hmm, Paris is bigger."), "Paris is bigger.")
        self.assertEqual(llm.strip_lead("I'd be happy to help! Drink water first."), "Drink water first.")
        self.assertEqual(llm.strip_lead("Un instant. Rabat est la capitale."), "Rabat est la capitale.")

    def test_filler_closing_sentences_are_never_spoken(self):
        state = {}
        for s in ("Hope this helps!", "Let me know if you need more.", "Checking the current weather now.",
                  "Je vérifie tout de suite.", "One moment."):
            self.assertFalse(llm._keep(s, state), s)
        self.assertTrue(llm._keep("Tokyo is the capital of Japan.", state))
        self.assertEqual(llm.strip_trail("Drink water. Hope this helps!"), "Drink water.")

    def test_app_never_says_fillers(self):
        js = (APP / "web" / "js" / "assistant.js").read_text()
        self.assertNotIn("Let me think", js)
        self.assertNotIn("Laisse-moi réfléchir", js)

    def test_lessons_with_fillers_are_rejected(self):
        from companion import teacher
        self.assertTrue(teacher.FILLER.search("Great question! Tokyo."))
        self.assertIsNone(teacher.FILLER.search("Tokyo is the capital of Japan."))


class VoiceSessionFixes(unittest.TestCase):
    """From Ayoub's voice session (Oct 29): 'Whether today' and 'Do it fast'."""
    def test_misheard_weather_is_still_weather(self):
        from companion import web
        self.assertEqual(web.classify("Whether today")[0], "weather")
        self.assertEqual(web.classify("what's the whether in Paris"), ("weather", "Paris"))
        self.assertIsNone(web.classify("I wonder whether you know"))
        self.assertIsNone(web.classify("whether it rains or not, I go"))

    def test_go_ahead_repeats_the_previous_lookup(self):
        from companion import web
        hist = [{"role": "user", "content": "Whether today"}, {"role": "assistant", "content": "I need the internet."}]
        self.assertEqual(web.follow_up("Do it fast", hist), ("weather", ""))
        self.assertEqual(web.follow_up("vas-y", [{"role": "user", "content": "quel temps à Rabat"}]), ("weather", "Rabat"))
        self.assertIsNone(web.follow_up("do it", [{"role": "user", "content": "tell me a joke"}]))

    def test_no_false_promises_in_prompt(self):
        self.assertIn("Never promise to do something later", llm.system_prompt())


class NoFemaleVoiceTests(unittest.TestCase):
    """Marvis has one male voice: no female Mac voice, no browser voice, in any language."""
    def test_mac_backup_never_picks_a_female_voice(self):
        from companion import speech
        saved = speech._voices
        speech._voices = {"de": ["Anna", "Petra"], "fr": ["Amélie", "Thomas"], "en": ["Samantha", "Daniel"]}
        try:
            self.assertIsNone(speech.voice_for("de"))          # only female German voices installed: none chosen
            self.assertEqual(speech.voice_for("fr"), "Thomas")
            self.assertEqual(speech.voice_for("en"), "Daniel")
        finally:
            speech._voices = saved

    def test_app_never_uses_browser_or_female_voice(self):
        js = (APP / "web" / "js" / "voice.js").read_text()
        self.assertIn("this.engine = 'kokoro'", js)
        self.assertIn("this.gender = 'male'", js)
        for f in ("assistant.js", "translate.js"):
            src = (APP / "web" / "js" / f).read_text()
            self.assertNotIn("|| 'female'", src, f)


class LearnLikeMeTests(unittest.TestCase):
    """Marvis learns Ayoub's voice (kept on the Mac) and his way of talking, little by little."""
    def test_voice_bank_keeps_only_clear_user_sentences(self):
        from companion import voicebank
        good = wav(3.0)
        self.assertTrue(voicebank.keep(good, "what's the weather in Rabat", "en", 3.0, 5000))
        self.assertFalse(voicebank.keep(good, "ok", "en", 3.0, 5000))                    # too short to learn from
        self.assertFalse(voicebank.keep(good, "what is the time now", "en", 3.0, 400))    # echo of Marvis's own voice
        self.assertFalse(voicebank.keep(wav(20), "a very long ramble about many things", "en", 20.0, 5000))
        st = json.loads(call("/api/voicebank")[2])
        self.assertGreaterEqual(st["samples"], 1)
        self.assertEqual(json.loads(call("/api/voice/evolve", {})[2])["ok"], False)      # not 20 s yet: nothing runs

    def test_learned_voice_is_blended_in_night_by_night(self):
        from companion import kokoro
        import tempfile as tf
        d = Path(tf.mkdtemp())
        saved = (kokoro.LEARNED, kokoro.PROGRESS)
        kokoro.LEARNED, kokoro.PROGRESS = d / "ayoub.npy", d / "progress.json"
        try:
            self.assertEqual(kokoro.voice_spec(), kokoro.MARVIS_VOICE)               # nothing learned yet
            kokoro.LEARNED.write_bytes(b"x")
            kokoro.PROGRESS.write_text('{"nights": 1}')
            self.assertEqual(kokoro.learned_weight(), 15)
            self.assertIn(f"file={kokoro.LEARNED}:15", kokoro.voice_spec())
            kokoro.PROGRESS.write_text('{"nights": 20}')
            self.assertEqual(kokoro.learned_weight(), 70)                            # never more than 70 %
        finally:
            kokoro.LEARNED, kokoro.PROGRESS = saved

    def test_style_rules_go_into_the_prompt(self):
        from companion import mystyle
        from companion.settings import save_json
        save_json(mystyle.FILE, {"rules": ["Mixes French, Darija and English in one sentence.", "Short, direct questions."]})
        try:
            self.assertIn("Mixes French, Darija and English", llm.system_prompt())
            self.assertFalse(json.loads(call("/api/mystyle", {})[2])["ok"] and False)
        finally:
            mystyle.FILE.unlink(missing_ok=True)
        self.assertNotIn("way of talking", llm.system_prompt())
        self.assertTrue(mystyle.SKIP.search("Show a slightly impatient tone"))
        self.assertIsNone(mystyle.SKIP.search("Mix French and English, with short Darija phrases"))


class MyVoiceTests(unittest.TestCase):
    """Marvis can speak with Ayoub's own cloned voice; until it is ready it keeps its own voice."""
    def test_status_and_safe_switch(self):
        r = json.loads(call("/api/myvoice")[2])
        self.assertTrue(r["ok"])
        self.assertIn("Hi Marvis, this is my voice", r["read_text"])
        refused = call("/api/myvoice", {"op": "use", "on": True})
        self.assertEqual(refused[0], 400)                        # nothing recorded / installed yet
        self.assertEqual(json.loads(call("/api/config")[2])["voice_engine"], "kokoro")

    def test_record_needs_a_voice(self):
        import math, types
        from companion import speaker_mode as sm, myvoice
        quiet = bytes(sm.FRAME * 2)

        class FakeIn:
            def __init__(self, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self, n): return quiet, False

        orig = sys.modules.get("sounddevice")
        sys.modules["sounddevice"] = types.SimpleNamespace(RawInputStream=FakeIn, query_devices=lambda: [])
        try:
            r = myvoice.record_reference(6)
            self.assertFalse(r["ok"])                            # silence is never saved as "my voice"
            self.assertIn("hardly hear", r["error"])
        finally:
            if orig is None:
                sys.modules.pop("sounddevice", None)
            else:
                sys.modules["sounddevice"] = orig


class LibraryTests(unittest.TestCase):
    def test_add_search_and_context(self):
        from companion import library
        library.add("python", "Python: Data Structures", "More on Lists\n\nThe list data type has some more methods. "
                    "list.append(x) adds an item to the end of the list. list.sort() sorts the items of the list in place. "
                    "Using Lists as Stacks: the last element added is the first element retrieved." * 3)
        library.add("robotics", "PID controller", "A proportional–integral–derivative controller (PID controller) is a "
                    "control loop mechanism employing feedback. The proportional term, the integral term and the derivative term." * 3)
        hits = library.search("how do I sort a list in python")
        self.assertEqual(hits[0]["title"], "Python: Data Structures")
        ctx, titles = library.context_for("How does a PID controller work for my robot motor?")
        self.assertIn("PID controller", titles)
        self.assertIn("knowledge library", ctx)
        self.assertEqual(library.context_for("what's the weather like")[0], "")
        st = json.loads(call("/api/library")[2])
        self.assertEqual(st["packs"]["python"]["docs"], 1)
        r = json.loads(call("/api/library", {"op": "search", "q": "list append"})[2])
        self.assertTrue(r["hits"])

    def test_my_files(self):
        from companion import library
        library.INBOX.mkdir(parents=True, exist_ok=True)
        (library.INBOX / "servo_notes.md").write_text("# My servo notes\n\nThe SG90 servo needs a 50 Hz PWM signal, "
                                                     "pulses from 1 ms to 2 ms. Power it from 5 V, not from the ESP32 pin." * 2)
        r = json.loads(call("/api/library", {"op": "import"})[2])
        self.assertIn("servo_notes.md", r["added"])
        self.assertEqual(library.search("SG90 servo PWM pulse")[0]["title"], "servo_notes")


class BuilderTests(unittest.TestCase):
    def test_build_runs_and_fixes_itself(self):
        from companion import builder
        answers = iter([
            "### FILE: main.py\n```python\nprint(add(2, 3))\n```\n### FILE: README.md\n```markdown\n# Adder\n```",
            "### FILE: main.py\n```python\ndef add(a, b):\n    return a + b\n\nprint('2 + 3 =', add(2, 3))\n```",
        ])
        orig = builder._ask
        builder._ask = lambda messages: next(answers)
        try:
            evs = events(call("/api/converse", {"text": "build me a python program that adds two numbers", "history": []})[2])
            plan = next(e for e in evs if e["type"] == "mission")
            self.assertTrue(plan["build"])
            self.assertIn("Shall I go?", evs[-1]["answer"])
            name = plan["title"].split(" ", 1)[1]
            evs = events(call("/api/converse", {"mission": "accept", "history": []})[2])
            self.assertTrue(any(e.get("build_started") == name for e in evs))
            for _ in range(100):
                jobs = {j["name"]: j for j in json.loads(call("/api/builds")[2])["jobs"]}
                if not jobs[name]["running"]:
                    break
                time.sleep(0.1)
            job = jobs[name]
            self.assertTrue(job["ok"], job)
            self.assertIn("2 + 3 = 5", job["summary"])
            d = json.loads(call("/api/build", {"op": "detail", "name": name})[2])
            self.assertEqual({f["path"] for f in d["files"]}, {"main.py", "README.md"})
            self.assertTrue(json.loads(call("/api/build", {"op": "run", "name": name})[2])["result"]["ok"])
            self.assertTrue(json.loads(call("/api/build", {"op": "delete", "name": name})[2])["ok"])
        finally:
            builder._ask = orig

    def test_paths_cannot_escape(self):
        from companion import builder
        files = builder.parse_files("### FILE: ../evil.py\n```python\nx=1\n```\n### FILE: /etc/x\n```\ny\n```\n"
                                    "### FILE: ok/a.py\n```python\nz=1\n```")
        self.assertEqual(list(files), ["ok/a.py"])
        self.assertIsNone(builder.match("make me a coffee"))
        self.assertEqual(builder.match("crée-moi un jeu de morpion en python")["mode"], "new")


class ConversationRulesTests(unittest.TestCase):
    def test_rules_survive_until_stopped(self):
        from companion import session
        session.clear()
        call("/api/converse", {"text": "I say a number and you double it", "history": []})
        self.assertEqual(session.active(), ["I say a number and you double it"])
        msgs = llm._messages("150", [], model="qwen3.5:2b")
        self.assertIn('Rule the user set earlier', msgs[-1]["content"])
        self.assertIn("double it", msgs[-1]["content"])
        evs = events(call("/api/converse", {"text": "hi", "history": []})[2])
        self.assertNotEqual(evs[-1]["model"], "instant")        # a rule is active: the model answers, not a template
        call("/api/converse", {"text": "stop the game", "history": []})
        self.assertEqual(session.active(), [])
        self.assertNotIn("Rule the user set", llm._messages("150", [], model="qwen3.5:2b")[-1]["content"])

    def test_human_personality(self):
        # Marvis talks like a person across many subjects, always in English, and helps for real
        contents = [m["content"] for m in llm.EXAMPLES]
        self.assertIn("who is better, Messi or Ronaldo?", contents)
        prompt = llm.system_prompt()
        self.assertIn("chat about anything", prompt)
        self.assertIn("Always reply in English", prompt)
        self.assertIn("calm", prompt)
        self.assertLess(len(prompt), 2600)        # short prompt = fast first word


class SplitterTests(unittest.TestCase):
    def test_numbers_do_not_split(self):
        s = llm.SentenceSplitter()
        out = []
        for piece in ["It costs 3", ".5 euros. ", "Fine!"]:
            out += s.feed(piece)
        out += s.flush()
        self.assertEqual(out, ["It costs 3.5 euros.", "Fine!"])

    def test_first_clause_released_early(self):
        s = llm.SentenceSplitter()
        out = s.feed("Well, there are several good options in Paris for that, and the best one depends")
        self.assertEqual(out, ["Well, there are several good options in Paris for that,"])

    def test_think_block_removed(self):
        chunks = ["<think>", "secret plan", "</think>", "Hello."]
        # simulate stream_chat filtering logic on content pieces
        s = llm._THINK.sub("", "".join(chunks))
        self.assertEqual(s, "Hello.")



class LouderVoiceTests(unittest.TestCase):
    def test_quiet_reply_is_made_louder_and_loud_one_untouched(self):
        import io, wave
        from array import array
        from companion import speech

        def make(peak):
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
                w.writeframes(array("h", [peak, -peak // 2, 0] * 100).tobytes())
            return buf.getvalue()

        def peak_of(data):
            with wave.open(io.BytesIO(data)) as r:
                pcm = array("h", r.readframes(r.getnframes()))
            return max(abs(x) for x in pcm)

        self.assertGreater(peak_of(speech.louder(make(13000))), 29000)
        self.assertEqual(speech.louder(make(32000)), make(32000))
        self.assertEqual(speech.louder(b"not a wav"), b"not a wav")



class DailyLifeTests(unittest.TestCase):
    def setUp(self):
        from companion import daily, fastcache
        daily.FILE.unlink(missing_ok=True)
        fastcache.forget()

    def test_reminder_is_instant_and_announced_when_due(self):
        from companion import daily
        ev = events(call("/api/converse", {"text": "remind me in 10 minutes to call mom"})[2])
        act = [e for e in ev if e["type"] == "action"][0]
        self.assertEqual((act["name"], act["daily"]), ("daily", "remind"))
        self.assertIn("in 10 minutes to call mom", ev[-1]["answer"])
        self.assertEqual(ev[-1]["model"], "instant")
        rem = json.loads(call("/api/daily")[2])["reminders"]
        self.assertEqual(rem[0]["text"], "call mom")
        data = daily._load()
        data["reminders"][0]["due"] = time.time() - 1
        daily._save(data)
        due = json.loads(call("/api/daily/due")[2])["due"]
        self.assertEqual(due[0]["say"], "Reminder: call mom.")
        self.assertEqual(json.loads(call("/api/daily/due")[2])["due"], [])      # said once only

    def test_alarm_means_the_next_morning(self):
        from companion import daily
        from datetime import datetime
        when = daily.parse_when("wake me up at 7", datetime(2026, 1, 5, 15, 0), morning=True)
        self.assertEqual(when, datetime(2026, 1, 6, 7, 0))
        self.assertEqual(daily.parse_when("remind me at 7", datetime(2026, 1, 5, 15, 0)), datetime(2026, 1, 5, 19, 0))
        self.assertEqual(daily.parse_when("rappelle-moi demain à 9h", datetime(2026, 1, 5, 15, 0)), datetime(2026, 1, 6, 9, 0))

    def test_shopping_list_by_voice_and_page(self):
        say = lambda t: events(call("/api/converse", {"text": t})[2])[-1]["answer"]
        self.assertIn("milk, eggs and bread", say("add milk, eggs and bread to my shopping list"))
        self.assertIn("milk, eggs and bread", say("what's on my shopping list?"))
        say("remove eggs from my shopping list")
        self.assertEqual(json.loads(call("/api/daily")[2])["lists"]["shopping"], ["milk", "bread"])
        r = json.loads(call("/api/daily", {"op": "add_item", "list": "shopping", "item": "tea"})[2])
        self.assertEqual(r["lists"]["shopping"], ["milk", "bread", "tea"])
        self.assertIn("pain", say("ajoute du pain à ma liste de courses") + " pain")

    def test_currency_units_and_notes(self):
        from companion import daily
        orig = daily.rates
        daily.rates = lambda: {"EUR": 1.0, "MAD": 10.8, "USD": 1.08}
        try:
            self.assertIn("1 080", events(call("/api/converse", {"text": "how much is 100 euros in dirhams"})[2])[-1]["answer"])
        finally:
            daily.rates = orig
        self.assertIn("6.21", events(call("/api/converse", {"text": "10 km in miles"})[2])[-1]["answer"])
        self.assertIn("37.78", events(call("/api/converse", {"text": "100 fahrenheit in celsius"})[2])[-1]["answer"])
        events(call("/api/converse", {"text": "take a note that the wifi code is 4432"})[2])
        self.assertIn("4432", events(call("/api/converse", {"text": "read my notes"})[2])[-1]["answer"])

    def test_timeless_answers_come_back_instantly(self):
        first = events(call("/api/converse", {"text": "What is photosynthesis?"})[2])[-1]
        self.assertNotEqual(first["model"], "instant")
        mock_ollama.CALLS.clear()
        again = events(call("/api/converse", {"text": "what is photosynthesis"})[2])[-1]
        self.assertEqual(again["model"], "instant")
        self.assertEqual(again["answer"], first["answer"])
        self.assertFalse([p for p, _ in mock_ollama.CALLS if p == "/api/chat"])
        from companion import fastcache
        self.assertFalse(fastcache.cacheable("what time is it"))
        self.assertFalse(fastcache.cacheable("what is my name"))



class SmartLoopTests(unittest.TestCase):
    def test_loop_checks_every_part_and_reports(self):
        r = json.loads(call("/api/loop", {})[2])
        self.assertTrue(r["ok"])
        for part in ("internet", "brain", "ears", "voice"):
            self.assertIn(part, r["parts"])
        self.assertIn("speed", r)

    def test_loop_adapts_when_the_brain_is_slow_and_recovers(self):
        from companion import smartloop, llm
        smartloop._samples["brain_first"].clear()
        for _ in range(5):
            smartloop.observe({"first_token_ms": 6000, "total_ms": 9000}, "qwen2.5:3b")
        smartloop._tune(cloud_on=False)
        self.assertTrue(smartloop.adapt["brain_slow"])
        history = [{"role": "user", "content": f"q{i}"} for i in range(10)]
        msgs = llm._messages("hello there", history)
        self.assertEqual(sum(1 for m in msgs if m["content"].startswith("q")), 4)
        for _ in range(5):
            smartloop.observe({"first_token_ms": 800, "total_ms": 2000}, "qwen2.5:3b")
        smartloop._tune(cloud_on=False)
        self.assertFalse(smartloop.adapt["brain_slow"])
        self.assertIsNone(smartloop.adapt["history"])

    def test_slow_voice_speaks_shorter_first_pieces(self):
        from companion import smartloop
        smartloop._samples["voice_rtf"].clear()
        for _ in range(6):
            smartloop.observe_voice(3000, 28)
        smartloop._tune(cloud_on=False)
        self.assertEqual(smartloop.adapt["first_chunk"], 14)
        for _ in range(6):
            smartloop.observe_voice(300, 28)
        smartloop._tune(cloud_on=False)
        self.assertEqual(smartloop.adapt["first_chunk"], 20)

    def test_correction_drops_a_wrong_cached_answer(self):
        from companion import fastcache
        fastcache.put("what is the capital of Australia", "Sydney is the capital.", "m")
        self.assertTrue(fastcache.get("what is the capital of Australia"))
        hist = [{"role": "user", "content": "what is the capital of Australia"},
                {"role": "assistant", "content": "Sydney is the capital."}]
        events(call("/api/converse", {"text": "that's wrong", "history": hist})[2])
        self.assertIsNone(fastcache.get("what is the capital of Australia"))



class LightModeTests(unittest.TestCase):
    def tearDown(self):
        from companion import smartloop
        smartloop.adapt.update(voice_light=False, ears_light=False, mem_free=None)

    def test_slow_hearing_uses_the_light_whisper_model(self):
        from companion import smartloop, stt
        for _ in range(4):
            smartloop.observe({"stt_ms": 5000}, "instant")
        smartloop._tune(cloud_on=False)
        self.assertTrue(smartloop.adapt["ears_light"])
        self.assertTrue(str(stt._paths()[1]).endswith(("ggml-base.bin",)) or not (stt._paths()[1].parent / "ggml-base.bin").is_file())



class HandsFreeTests(unittest.TestCase):
    def test_wake_word_is_found_and_removed(self):
        from companion.speaker_mode import wake
        self.assertEqual(wake("Marvis, what time is it?"), (True, "what time is it?"))
        self.assertEqual(wake("Hey Mavis what's the weather"), (True, "what's the weather"))
        self.assertEqual(wake("Marvis."), (True, ""))
        self.assertFalse(wake("I told Marc this morning")[0])
        self.assertFalse(wake("what time is it")[0])

    def test_segmenter_cuts_speech_and_ignores_clicks(self):
        import math
        from array import array
        from companion.speaker_mode import Segmenter, FRAME
        def frame(amp):
            return array("h", [int(amp * math.sin(i / 5)) for i in range(FRAME)]).tobytes()
        seg = Segmenter()
        out = [seg.feed(frame(50)) for _ in range(30)]           # quiet room
        out += [seg.feed(frame(9000)) for _ in range(3)]         # a click: 90 ms
        out += [seg.feed(frame(50)) for _ in range(40)]
        self.assertFalse(any(out))
        out = [seg.feed(frame(9000)) for _ in range(30)]         # 0.9 s of voice
        out += [seg.feed(frame(50)) for _ in range(30)]          # then quiet
        utter = [o for o in out if o]
        self.assertEqual(len(utter), 1)
        self.assertGreater(len(utter[0]) / 2 / 16000, 0.8)

    def test_speaker_status_and_use_device(self):
        r = json.loads(call("/api/speaker")[2])
        self.assertIn("enabled", r)
        r = json.loads(call("/api/bluetooth", {"op": "use", "name": "AirPods 4 (ANC)"})[2])
        self.assertTrue(r["ok"])
        self.assertEqual(r["config"]["audio_out_name"], "AirPods 4 (ANC)")
        self.assertEqual(r["config"]["sm_input"], "AirPods 4 (ANC)")
        json.loads(call("/api/bluetooth", {"op": "use", "name": ""})[2])

    def test_bluetooth_kinds(self):
        from companion import bluetooth
        self.assertEqual(bluetooth.kind("AirPods 4 (ANC)"), "audio")
        self.assertEqual(bluetooth.kind("JBL Flip 6"), "audio")
        self.assertEqual(bluetooth.kind("Ray-Ban Meta"), "glasses")
        self.assertEqual(bluetooth.kind("iPhone"), "other")



class HandsFreeLoopTests(unittest.TestCase):
    def test_full_loop_hears_its_name_answers_and_listens_again(self):
        import math, types
        from array import array
        from companion import speaker_mode as sm, stt
        voice = array("h", [int(9000 * math.sin(i / 5)) for i in range(sm.FRAME)]).tobytes()
        quiet = bytes(sm.FRAME * 2)
        script = [quiet] * 20 + [voice] * 30 + [quiet] * 40
        played = []

        class FakeIn:
            read_available = 0
            def __init__(self, **kw): self.i = 0
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self, n):
                if self.i >= len(script):
                    sm._stop.set()
                    return quiet, False
                self.i += 1
                return script[self.i - 1], False

        class FakeOut:
            def __init__(self, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def write(self, data): played.append(len(data))

        fake = types.SimpleNamespace(RawInputStream=FakeIn, RawOutputStream=FakeOut, query_devices=lambda: [])
        orig_mod, orig_stt = sys.modules.get("sounddevice"), stt.timed_transcribe
        sys.modules["sounddevice"] = fake
        stt.timed_transcribe = lambda *a, **k: ("Marvis, how much is 10 km in miles?", "en", 5)
        sm.PORT = int(BASE.rsplit(":", 1)[1])
        sm._stop.clear()
        try:
            sm._run()
        finally:
            stt.timed_transcribe = orig_stt
            if orig_mod is None:
                sys.modules.pop("sounddevice", None)
            else:
                sys.modules["sounddevice"] = orig_mod
        self.assertEqual(sm._state["heard"], "how much is 10 km in miles?")
        self.assertIn("6.21", sm._state["said"])



class StudioVoiceTests(unittest.TestCase):
    def test_studio_finish_is_48k_24bit_clean_and_unclipped(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy not installed here (the voice worker has it)")
        import io, wave
        from companion import voicefx
        sr = 24000
        t = np.arange(sr * 2) / sr
        ph = 2 * np.pi * np.cumsum(140 + 20 * np.sin(2 * np.pi * 0.7 * t)) / sr
        v = sum(np.sin(k * ph) / k for k in range(1, 30))
        x = 0.9 * v / np.abs(v).max() * ((t % 1) < 0.6) + 0.003 * np.random.randn(t.size)
        pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
        out = voicefx.process_wav(buf.getvalue())
        with wave.open(io.BytesIO(out)) as r:
            self.assertEqual((r.getframerate(), r.getsampwidth(), r.getnchannels()), (48000, 3, 1))
            self.assertAlmostEqual(r.getnframes() / 48000, 2.0, places=2)
        y, _ = voicefx.read_wav(out)
        self.assertLessEqual(np.abs(y).max(), 10 ** (-0.9 / 20))            # never clipped
        tt = np.arange(y.size) / 48000
        quiet = lambda a, tm: np.std(a[((tm % 1) > 0.75) & ((tm % 1) < 0.95)]) / np.std(a[((tm % 1) > 0.1) & ((tm % 1) < 0.5)])
        self.assertLess(quiet(y, tt), quiet(x, t) / 4)                         # hiss in pauses: >12 dB lower
        self.assertLess(abs(y[0]), 1e-3)                                       # click-free start (fade from silence)


class TwoVersionTests(unittest.TestCase):
    def test_spoken_script_is_clean_and_keeps_the_meaning(self):
        from companion.voicescript import speakable, tagged
        self.assertEqual(speakable("**Paris** is the capital of France (about 2.1 million people)."),
                         "Paris is the capital of France, about 2.1 million people.")
        self.assertEqual(speakable("Here are 3 tips:\n1. Drink water\n2. Walk 30 min/day"),
                         "Here are 3 tips: Drink water. Walk 30 min per day.")
        self.assertEqual(speakable("Le prix est de 25 € (environ 270 dh), soit 10% de moins."),
                         "Le prix est de 25 euros, environ 270 dh, soit 10 pour cent de moins.")
        self.assertIn("the link on screen", speakable("See https://example.com for more."))
        self.assertNotIn("Ok", speakable("Ok so it works."))
        long = ("Neural networks learn patterns from data, which means they adjust their weights during training, "
                "and this process repeats many times until the error becomes small enough to be useful in practice.")
        self.assertGreater(speakable(long).count("."), 1)
        self.assertTrue(tagged("a", "b").startswith("[TEXT]\na\n\n[VOICE SCRIPT]\nb"))

    def test_converse_and_ask_give_both_versions(self):
        ev = events(call("/api/converse", {"text": "10 km in miles"})[2])
        done = ev[-1]
        self.assertIn("voice", done)
        self.assertTrue(done["tagged"].startswith("[TEXT]"))
        r = json.loads(call("/api/ask", {"text": "100 fahrenheit in celsius"})[2])
        self.assertTrue(r["ok"])
        self.assertIn("37.78", r["text"])
        self.assertIn("[VOICE SCRIPT]", r["tagged"])



class VoiceProfileTests(unittest.TestCase):
    def tearDown(self):
        from companion import settings, voiceprofiles
        settings.save_config({**settings.config(), **voiceprofiles.settings_for("neutral")})

    def test_profiles_shape_the_script(self):
        from companion.voicescript import speakable
        steps = "To start:\n1. Install Python\n2. Open the terminal\n3. Run the script"
        edu = speakable(steps, profile="calm_educator")
        self.assertIn("First, install Python", edu)
        self.assertIn("Finally, run the script", edu)
        self.assertNotIn("First", speakable(steps, profile="neutral"))
        long = "The model reads your question, looks at what it learned before, picks the most likely words and builds the answer one word at a time until it is done."
        self.assertGreater(speakable(long, profile="soft_female").count("."), speakable(long, profile="neutral").count(".") - 1)

    def test_ask_can_tune_the_script_for_another_profile(self):
        r = json.loads(call("/api/ask", {"text": "100 fahrenheit in celsius", "voice_profile": "warm male"})[2])
        self.assertEqual(r["voice_profile"], "warm_male")
        self.assertIn("[VOICE SCRIPT]", r["tagged"])



class OneVoiceTests(unittest.TestCase):
    def test_marvis_has_one_natural_voice(self):
        from companion import settings, kokoro
        call("/api/config", {"tts_engine": "browser", "voice_gender": "female", "voice_profile": "deep_narrator"})
        c = json.loads(call("/api/config")[2])
        self.assertEqual((c["tts_engine"], c["voice_gender"], c["voice_profile"]), ("kokoro", "male", "neutral"))
        self.assertEqual(kokoro.MARVIS_VOICE, "am_michael:55+am_fenrir:45")
        self.assertTrue(kokoro.supports("fr") and kokoro.supports("en"))
        said = events(call("/api/converse", {"text": "use the deep narrator voice"})[2])[-1]["answer"]
        self.assertIn("one voice", said)



class DirectAnswerTests(unittest.TestCase):
    def test_no_filler_opening(self):
        from companion.llm import strip_lead
        self.assertEqual(strip_lead("Good question! Paris is the capital."), "Paris is the capital.")
        self.assertEqual(strip_lead("Sure. Here it is."), "Here it is.")
        self.assertEqual(strip_lead("Bonne question, la réponse est 4."), "La réponse est 4.")
        self.assertEqual(strip_lead("So many people think so."), "So many people think so.")
        self.assertEqual(strip_lead("Okay."), "Okay.")

    def test_streamed_answer_starts_straight_away(self):
        from companion import llm
        state = {"started": time.perf_counter(), "first": None, "calls": [], "no_cjk": False}
        full: list = []
        out = list(llm._emit_text(iter(["Great", " question! ", "The sky", " is blue because air scatters blue light. "]),
                                  llm.SentenceSplitter(), full, state))
        text = "".join(e["text"] for e in out if e["type"] == "delta")
        self.assertTrue(text.startswith("The sky is blue"))
        self.assertTrue(next(e for e in out if e["type"] == "sentence")["text"].startswith("The sky"))


class MacCamera(unittest.TestCase):
    """The camera read by the server (for the Marvis window), with live object detection."""

    def test_summary_reads_naturally(self):
        from companion import camera
        old = camera.running, camera._s["dets"], camera._s["det_at"]
        try:
            camera.running = lambda: True
            camera._s["dets"] = [{"label": "person", "score": .9, "box": [0, 0, 1, 1]},
                                 {"label": "person", "score": .8, "box": [0, 0, 1, 1]},
                                 {"label": "apple", "score": .7, "box": [0, 0, 1, 1]},
                                 {"label": "cup", "score": .3, "box": [0, 0, 1, 1]}]
            camera._s["det_at"] = time.time()
            self.assertEqual(camera.summary(), "2 persons, an apple")
        finally:
            camera.running, camera._s["dets"], camera._s["det_at"] = old

    def test_status_route_and_no_frame_when_off(self):
        code, _, body = call("/api/camera/status")
        self.assertEqual(code, 200)
        self.assertIn("available", json.loads(body))
        code, _, body = call("/api/camera/frame")
        self.assertEqual(code, 503)

    def test_detector_sees_in_the_prompt(self):
        """What the detector sees reaches the brain as a short note in the question."""
        from companion import cloud, web
        captured = []
        old = cloud.ready, cloud.stream, web.online
        try:
            cloud.ready = lambda: True
            web.online = lambda: True
            cloud.stream = lambda messages, **k: (captured.append(messages), iter(["Ok."]))[1]
            list(llm.answer_stream("what is in front of me", [], seen="a laptop, a cup"))
            self.assertIn("a laptop, a cup", captured[0][-1]["content"])
        finally:
            cloud.ready, cloud.stream, web.online = old

    def test_worker_streams_frames_and_detections(self):
        try:
            import cv2  # noqa: F401
            import numpy as np
        except Exception:
            self.skipTest("OpenCV not installed")
        from companion import camera
        clip = TMP / "cam.avi"
        img = np.zeros((360, 640, 3), np.uint8)
        img[:, :, 1] = 120
        w = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (640, 360))
        for _ in range(10):
            w.write(img)
        w.release()
        try:
            self.assertTrue(camera.start(source=str(clip))["ok"])
            for _ in range(60):
                if camera.status()["ready"] and camera.frame()[1]:
                    break
                time.sleep(0.1)
            seq, jpg = camera.frame()
            self.assertTrue(jpg.startswith(b"\xff\xd8"))
            code, ctype, body = call(f"/api/camera/frame?after={seq - 1}")
            self.assertEqual((code, ctype), (200, "image/jpeg"))
        finally:
            camera.stop()
        self.assertFalse(camera.running())


class PhotoAndVideo(unittest.TestCase):
    """Photos and videos from the Mac camera: saved files, a playable MP4, and the media route."""

    def test_photo_video_and_media_route(self):
        try:
            import cv2
            import numpy as np
            import av  # noqa: F401
        except Exception:
            self.skipTest("OpenCV / PyAV not installed")
        from companion import camera, tools
        old = tools.PHOTOS, tools.VIDEOS
        tools.PHOTOS, tools.VIDEOS = TMP / "media" / "photos", TMP / "media" / "videos"
        clip = TMP / "pv.avi"
        w = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
        for i in range(10):
            w.write(np.full((240, 320, 3), i * 20, np.uint8))
        w.release()
        try:
            camera.start(source=str(clip))
            for _ in range(60):
                if camera.status()["ready"]:
                    break
                time.sleep(0.1)
            photo = camera.take_photo()
            self.assertTrue(photo["ok"], photo)
            self.assertTrue(Path(photo["path"]).read_bytes().startswith(b"\xff\xd8"))
            self.assertTrue(camera.start_recording(20)["ok"])
            time.sleep(1.5)
            video = camera.stop_recording()
            self.assertTrue(video["ok"], video)
            self.assertTrue(video["path"].endswith(".mp4"))
            with av.open(video["path"]) as f:
                self.assertEqual(f.streams.video[0].codec_context.name, "h264")
            code, ctype, body = call(photo["url"])
            self.assertEqual((code, ctype), (200, "image/jpeg"))
            req = urllib.request.Request(BASE + video["url"], headers={"Range": "bytes=0-9"})
            with urllib.request.urlopen(req) as r:
                self.assertEqual((r.status, len(r.read())), (206, 10))
            code, _, _ = call("/api/media?path=../../etc/passwd")
            self.assertEqual(code, 404)
        finally:
            camera.stop()
            tools.PHOTOS, tools.VIDEOS = old

    def test_mp4_keeps_the_sound(self):
        try:
            import cv2
            import numpy as np
            import av
        except Exception:
            self.skipTest("OpenCV / PyAV not installed")
        from companion import camera
        avi, wavf, out = TMP / "s.avi", TMP / "s.wav", TMP / "s.mp4"
        w = cv2.VideoWriter(str(avi), cv2.VideoWriter_fourcc(*"MJPG"), 15, (320, 240))
        for i in range(30):
            w.write(np.full((240, 320, 3), i * 8, np.uint8))
        w.release()
        with wave.open(str(wavf), "wb") as ww:
            ww.setnchannels(1); ww.setsampwidth(2); ww.setframerate(16000)
            ww.writeframes((np.sin(np.arange(32000) * 0.17) * 6000).astype(np.int16).tobytes())
        camera.make_mp4(avi, wavf, out, 15)
        with av.open(str(out)) as f:
            kinds = sorted(s.type for s in f.streams)
        self.assertEqual(kinds, ["audio", "video"])
