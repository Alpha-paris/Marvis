# Changelog

## 3.23 — Maths & physics first
- New companion/science_data.py → library/science.db (SQLite full-text): CODATA physical constants (355, NIST),
  OEIS integer sequences (403,014), and arXiv titles+abstracts of all maths and physics papers (~1.5 M, harvested
  politely from arXiv's OAI-PMH, resumes after stops). Searched in milliseconds alongside the ZIM library.
- Maths/physics ZIMs moved to the front of the queue: Wikipedia Mathematics & Physics, Math/Physics Stack Exchange,
  MathOverflow, LibreTexts Maths/Physics/Statistics, Cross Validated, Astronomy, History of Science & Maths,
  Proof Assistants (Lean/Coq), Computational Science, Theoretical CS, ProofWiki, Chemistry, Engineering…
- Maths/physics questions now always consult the library; arXiv abstracts only when the title really matches.
- Tests use their own empty library (AI_GLASSES_LIBRARY).

## 3.22 — Thinks by himself, connects fields, 149 sources
- Daydream (companion/daydream.py): after 10 quiet minutes, every 20 min he opens a random page of his library, links it
  to what he knows about the user, and writes one original thought to data/thoughts.json. "What's on your mind?",
  "any ideas?", "surprise me", "teach me something"... bring his own thoughts into the conversation. Setting: daydream.
- Answers mix two different books when both are relevant (e.g. Wikipedia + a Stack Exchange expert answer).
- 149 sources: + Simple English Wikipedia, 25 DevDocs (Python, Rust, Go, C++, TypeScript, React, Node, Docker,
  Kubernetes, PostgreSQL, NumPy, pandas, PyTorch, TensorFlow, scikit-learn, Django, FastAPI, OpenCV, Arduino…),
  more Stack Exchange, Vikidia, WikEM, Appropedia, Energypedia, OpenStreetMap wiki, Explain xkcd, World Factbook.

## 3.21 — Massive offline library (RAG only)
- 101 sources: Wikipedia, Wikibooks, Wikiversity, Wiktionary, Wikivoyage, Wikiquote, Wikisource, Wikinews, Wikispecies,
  wikiHow, MDWiki (medicine), LibreTexts (maths, physics, chemistry, biology, engineering, medicine, social sciences,
  humanities, business, statistics), freeCodeCamp, DevDocs (Python, JavaScript, C, Bash, Git), iFixit, Project Gutenberg,
  and ~70 Stack Exchange sites (Stack Overflow, maths, physics, electronics, 3D printing, drones, robotics, AI, data science…).
- Sources Kiwix doesn't offer are skipped instead of retried. 5 downloads at a time; always keeps 80 GB free on NEURO.
- All books are searched at the same time with a 0.7 s limit, so a big library never slows the answer.
- Training-data download removed (RAG only).

## 3.20 — Offline library (Wikipedia on the NEURO drive)
- New companion/offline_library.py: downloads Kiwix ZIM files to ai-glasses/library/ in the background (resumes after any stop):
  Wikipedia English full text (2026-06, 52.7 GB), then Wikibooks and Wikiversity.
- Factual questions ("explain…", "who is…", "what is…", "the theory of…") are answered from the best 2–3 passages of the
  library (search in milliseconds, nothing big loaded into memory), naming the article. Internet search stays for news/prices.
- Setting: library_enabled. Progress: [library] lines in logs/launcher.log, or POST /api/library/offline.

## 3.19 — Talk button, no more answering himself, self-test, self-reload
- Talk button (bottom centre): hides the chat, starts the voice conversation; "Back to chat" returns.
- Marvis never hears his own voice: the Mac mic ignores sound while his reply plays (server knows each sentence's length).
- Self-test with the user's own recorded voice after each start (logs/selftest.json): ~2.2–3 s from the end of your sentence to his voice.
- The server restarts itself when its code changes and nobody is talking (no more Restart Marvis.command).
- Waits 0.72 s of silence before answering, so a short pause mid-sentence is not cut.

## 3.18 — Voice as fast as typing
- The Mac microphone is opened once and stays open (one shared stream); windows just subscribe. No more reopen / "busy" / hardware errors, no more fighting windows.
- Ends your sentence after 0.55 s of silence (was 0.65 s).
- Speech recognition set to English (stt_language "en"): no language guessing, faster and fewer empty results.
- Cloud with no credit is set aside for 12 h (saved); the local brain is only put to sleep when the cloud really answered lately.
- Short of memory: downloads and switches to qwen3.5:2b by itself, and keeps only one brain loaded.

## 3.17 — Hears you in one window, calmer and quicker
- Only the newest Marvis window uses the Mac microphone (several windows used to fight over it: "microphone is busy").
- One microphone stream stays open; macOS audio hiccups are retried quietly.
- Calm personality, short replies, much shorter system prompt (about half) so the first word comes sooner; voice speed 1.0; no "Mm-hm." sounds.
- The hologram no longer follows the mouse.
- Logs show what Marvis heard: [heard] lines in logs/launcher.log.

## 3.16 — Always-on conversation
- Marvis starts listening as soon as he opens (the hologram builds itself), and answers by voice every time you speak. He no longer goes to sleep after a silence. Tap him or the lens to mute / unmute. Setting: always_listen.

## 3.15 — Always answers, new voice
- The cloud brain said "no credit" (HTTP 402) on every question, and Marvis kept putting the local brain to sleep because of it, so each answer had to wake Qwen first (up to 30+ s). A cloud service that refuses is now set aside for 30 minutes, so the local brain stays awake and answers at once.
- With the Mac microphone, the mic is released while Marvis talks (it cannot tell his voice from yours) and comes back right after.
- New voice option: ElevenLabs "George" (British, calm, deep), fast Flash model. Needs elevenlabs_key in data/config.json; falls back to Kokoro if missing or out of credit.

## 3.14 — Hears you, answers like a person
- Short answers ("yeah", "no", "okay", "thanks") right after Marvis asks you something are no longer thrown away as noise.
- Instant human reaction: a small "Mm-hm." / "Right." / "Yeah." about a quarter second after you finish a real sentence, pre-rendered so it plays at once (setting: backchannel).
- The voice starts sooner: the first short phrase is spoken while the rest is still being written.
- Barge-in on by default: talk over him and he stops to listen.
- Notices you've finished a bit faster (540 ms of silence instead of 600).

## 3.13 — 2026-12-06

**Marvis talks like a real person, about anything (always in English)**
- New character in `companion/llm.py`: a close friend, a mentor who pushes Ayoub toward his goals, a companion who can
  talk about any subject, and a sharp assistant when needed. Curious and energetic, warm and funny, calm and wise,
  confident and direct — chosen by the moment. Consistent tastes and opinions; fair on political topics; honest that he
  is an AI while talking like a person.
- Human conversation: reacts first, varies length, light humour, genuine follow-up questions (not every turn), brings
  back what Ayoub told him, follows up on plans, slows down when he's tired or sad. Old "answer then stop / composed AI"
  rules removed; anti-robot phrases kept.
- Always replies in English (understands Darija, French and Arabic). Config key `reply_language` ("english" by default).
- New examples across subjects (greeting, feeling tired, football, science, procrastination, a joke).
- Memory: up to 20 remembered facts in the prompt (was 10). Removed a wrong fact ("The user wants to be called Marvis")
  and a stray note; backups in `legacy/personality-before/`. Tests updated: 144 pass.

## 3.12 — 2026-12-06

**Lip sync: the mouth speaks like a human**
- New mouth: outer and inner lip contours, lip fill, mouth corners, upper and lower teeth, tongue.
- 15 mouth shapes (visemes): rest, P/B/M (pressed), F/V (lower lip tucked), TH (tongue between teeth), T/D and N/L
  (tongue tip up), K/G, SH/CH/J (lips forward), S/Z (teeth together, lips spread), R, A (jaw open), E, I/EE (smile),
  O (round), OO/U/W (pucker). The jaw and chin move with the mouth.
- Letters to sounds for English and French spellings (th, sh, ch, ph, qu, ng, oo, ou, eau, oi, é, ç, silent e, soft c…).
- Timing from the real audio: voice.js now emits 'utterance' (text, decoded audio, start time); the avatar finds where
  the voice actually is (loudness envelope), lays the sounds on the voiced parts in order, keeps pauses closed, scales the
  opening by the real loudness, blends each shape into the next (coarticulation, P/B/M held shut) and moves the lips
  ~45 ms ahead of the sound, like real speech. Non-Latin text or no text: shapes read from the sound's frequency bands.

## 3.11 — 2026-12-06

- New start: no orb and no Big Bang. Marvis waits as a voice wave in the middle (four soft strands of light) that moves
  with your voice and his. Tap: the particles leave the wave and build him from left to right, following a sweeping
  light line, each one swooping onto its place. Sleeping reverses it, right side first, back into the wave.
- Settings → Avatar → "Voice wave only": keep the wave (it reacts to listening and speaking) and never build the body.

## 3.10 — 2026-12-06

- Face sharper: higher defined cheekbones with a hollow under them, straighter jaw to a narrower slightly square chin,
  flatter sides, soft temples, fine jawline and cheekbone lines. Eye detail dimmed at normal distance (full when zoomed).
- From the neck down the lines are straight: vertical lines on the torso that follow the 3D surface (front, lighter back)
  and meridian lines down the arms over round shoulder caps. Face and neck keep their rounded rings.
- Electrons: bright points with a fading trail flowing up the body lines toward the head; faster and brighter while
  speaking, thinking or hearing you. Curved chest-plate lines removed; collarbones and sternum kept.

## 3.9 — 2026-12-06

**Eyes (step 1 of the part-by-part work)**
- Anatomy: a real 3D eyeball in the socket; white of the eye visible only between the lids; iris of radial fibres
  with a bright collarette, gold flecks and a dark limbal ring; a pupil edge that dilates/constricts; a corneal catchlight
  that stays put; a thicker upper lid margin, lower lid, wet line, lid crease; curled upper lashes (longer at the outer
  corner) and short lower lashes; the pink inner corner.
- Behaviour: eyes lead and the head follows; fast saccades and micro-saccades; switching between your two eyes while
  listening; fixations when the mouse rests; lids follow the gaze; realistic blinks (fast close, slower open, with big
  glances, sometimes double); pupils wider when listening, narrower when speaking, natural pulse; eye smile while speaking,
  squint and frown while thinking, raised brows when listening and a "hello" lift when he appears.
- Zoom: scroll over him to zoom toward his face (1x to 3.6x).

## 3.8 — 2026-12-06

**Human face**
- Robot faceplate, slit eyes, mouth line, ear modules and shoulder-joint rings replaced by human features drawn in the same
  particle lines: almond eyes (upper and lower lids, crease, iris, pupil, catchlight) that blink and look toward the mouse,
  eyebrows, nose (bridge, tip, wings, nostrils), philtrum, lips with a Cupid's bow that part with the voice (jaw moves
  more than the upper lip), and ears (helix, antihelix).
- Proportions: wider-set eyes, wider mouth and nose, smaller back of the skull, stronger nose and brow; softer eye glow;
  orange core dimmed so the face reads.

## 3.7 — 2026-12-06

**3D humanoid body**
- The hologram is now real 3D (perspective, fresnel edge glow, dimmer back side) and the head follows the mouse
  on a spring (neck bends, body turns a little, natural head tilt; drifts back after 4 s, looks up-aside when thinking).
- Anatomical humanoid shape: skull profile (forehead, temples, cheekbones, jaw angle, chin, deeper back of skull),
  face relief (nose, brow, eye sockets, lips), robot faceplate seams, glowing eye slits that blink, a mouth line that opens
  with the voice, ear modules; segmented neck with tendons and Adam's apple; sloping trapezius, round deltoids with
  shoulder-joint rings, upper arms, collarbones, chest plates and sternum seam. Core, veins, waves and assembly unchanged.

## 3.6 — 2026-12-06

- Background: realistic deep space — a faint Milky Way band with dark dust lanes, far and near stars in real star colours,
  tiny distant galaxies, and two star layers slowly flowing outward from behind him (expanding universe).
- Big Bang: when you tap, a flash, light rays and a shockwave burst out of the orb, then the particle stream builds him.
- Body sharper: lighter bloom, crisper particles, less haze. (Galaxy, nebula and aurora tried and removed.)

## 3.5 — 2026-12-06

- Stage shows only the hologram: no clock, status line, pills, dock buttons, captions, halo or HUD brackets.
- Camera and voice on/off buttons moved into the chat header (round glass icons), "New chat" is now a "+" icon.
- Server: backlog raised from 5 to 128 connections (`companion/server.py`). The page loads ~30 files at once and some
  were dropped (connection reset), which sometimes made the avatar fall back to the classic lens. Restart Marvis to apply.

## 3.4 — 2026-12-06

**Futuristic hologram + liquid-glass chat**
- Hologram: holo-projector base (three spinning rings of light), a beam of light rising from it, a perspective light-grid
  floor flowing toward you, a halo orbiting above the head, HUD corner brackets and a side ruler, a scan beam sweeping
  down every 7 s, colour from cyan (top) to violet (bottom), and the body fading into the projector light.
  Rings and halo spin faster while thinking and with the voice.
- Chat (desktop): a smaller floating liquid-glass panel (296 px) over the scene — frosted blur, glass highlights, a slowly
  moving sheen, pill-shaped input, smaller glass bubbles. Hide collapses it to its header. The hologram re-centres in the
  free space. Mobile keeps the bottom drawer.

## 3.3 — 2026-12-06

**Assembling hologram (new default avatar)**
- `app/web/js/holo.js`: no image, no model — about 47k particles placed by code. A glowing orb waits ("TAP TO CREATE");
  a tap sends a stream of particles sweeping up from the orb to build the head and shoulders ("ASSEMBLING… n%", then "ONLINE"),
  then Marvis starts listening.
- Contour lines on the head, field lines on the shoulders, a cyan outline, an orange core in the face, orange veins
  in the neck that pulse upward, and a spray of dust above the head.
- Alive: breathing; the outline swells with your voice while listening; the core swirls while thinking; while speaking,
  waves run through the head lines and strongly through the core, driven by the real voice.
- After 3 quiet minutes he dissolves back into the orb; any conversation rebuilds him.
- Settings → Avatar: Hologram / Human hologram / Holographic body / Living image / Classic lens.

## 3.2 — 2026-12-06

**Human hologram avatar (new default)**
- `app/web/js/human.js`: Marvis is now a man made of light, from a real portrait (`assets/human/marvis_human.png`).
  The portrait and ~60–150k particles sampled from its pixels share one motion field: breathing, head sway,
  nods on stressed syllables, blinks (sometimes double), eye glances / eye contact, jaw and smile driven by the real voice.
- Heartbeat glow behind the sternum, light ripple in front of the mouth while speaking, dust at the edges,
  a slow wave of light re-forming the body, and an animated deep-space background (nebula, halo, light rays, stars).
- Landmarks (eyes, mouth, head, neck, chest, framing) in `assets/human/landmarks.json`: a new portrait only needs a new JSON.
- Settings → Avatar: Human hologram / Holographic body / Living image / Classic lens. Old files in `legacy/avatar-before-human/`.

## Unreleased — 2026-12-06

**Holographic body, built from scratch (default avatar)**
- Marvis is now a 3D hologram body made of points of light, generated in code (`app/web/js/body/anatomy.js`): head with jaw, lips, ice-blue irises with catchlights, lashes, eyelids, ears, fine hair strands, gold cheek glow; neck; torso with a spine and a gold chest heart that pulses like a heartbeat; arms, hands and fingers; faint glowing veins. No image, no model file, no grid lines or panels.
- Skinned to a 24-bone skeleton (`body/body.js`): breathing, weight shift, head turns, eye glances, blinks, listening lean, thinking pose, open-palm gestures while explaining.
- Lip sync from the real sound the lens already analyses: loud = mouth open, low sounds round the lips, high sounds spread them. Checked with `mapping` tests in the browser; this is audio analysis, not a neural lip-sync model.
- Chat is a 320 px collapsible panel on the right (button "Hide" / "Chat").
- Settings → Assistant → Avatar: "Holographic body" (default), "Living image" (the reference picture), "Classic lens".
- Falls back to the classic lens if WebGL fails. Pauses when the window is hidden.

## Unreleased — 2026-12-05

**Holographic avatar (step 2: idle only)**
- The lens can now be the glowing avatar from `app/web/assets/marvis_reference.png`, animated in a shader (Three.js + bloom, offline). Settings → Assistant → Avatar: "3D hologram avatar" or "Classic lens".
- Breathing, head sway, blinks, eye glances, floating motes, glowing cores. The mouth movement is ready for lip sync (step 3).
- Libraries vendored in `app/web/vendor/` (three 0.187.0, three-vrm 3.6.1 kept for a future VRM model). Falls back to the classic lens if WebGL or the picture fails.
- Old lens files backed up to `legacy/lens-ui/`.

**New icon**
- Marvis and AI Glasses use the new neon-blue AI head icon (`AppIcon.icns` in both apps and in `/Applications/Marvis.app`).
- Old icons kept in `legacy/icons-old/`.

## 2.1 — 2026-10-25

**Organised**
- `AI Glasses Advanced/` → `app/`; setup scripts → `scripts/`; requirement files → `requirements/`; old zip and empty skeleton → `legacy/`.
- Every path in code, scripts and docs updated; 116 automated checks pass.

**Works on any Mac account**
- Removed hard-coded `/Users/neuroai/...` paths from the saved config.
- Whisper finds its libraries next to its binary wherever the project lives (no rebuild needed).
- `scripts/repair_and_setup.command`: rebuilds `.venv` (Python 3.12), `.venv-kokoro` / `.venv-conversation` (3.11),
  Argos packs (en↔fr, en↔ar), Whisper links, the self-evolving agent's MLX env, and installs the brain.
- The launcher repairs itself automatically the first time it runs on a new account.
- `self_evolving_agent/run_on_mac.sh` rebuilds a `.venv` made on another account.

**Smarter**
- Brain: **Qwen 3.5 4B** for chat and camera (`qwen3:4b` added to the model catalog as a text-only fallback).
- On an 8 GB Mac the Kokoro voice starts with its int8 model, and switches to it live when memory drops under 10 %.

**Pro tools**
- `AI Glasses.app` with its own icon.
- `scripts/doctor.command` + `tools/doctor.py`: end-to-end check of every part on a private copy of your data,
  report in `logs/doctor.md`.
