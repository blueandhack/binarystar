---
title: "Generate songs locally with ACE Music V1 Flash"
description: "Create songs and instrumental tracks in Open WebUI with ACE Music. Supply lyrics and style, choose a duration and save the result as a stereo MP3."
---

# Music

Ask a chat model for a song: "write me a short pop song about the two boxes, about a minute". It writes the lyrics and calls the `generate_music` tool, and the song shows in the reply with a player. There is no **+** menu toggle as there is for pictures and video: any chat model that calls tools natively can make one when you ask. Songs come from ACE Music V1 Flash on pollux, as 48 kHz stereo MP3s, with vocals in many languages or instrumental (no lyrics).

A song takes about 1.25 times its length: a minute's song about 75 s, a 4-minute song about 5 minutes, plus about 25 s when the model has to load first. The message shows the percent and the time left while it runs ([Progress and time left](images.md#progress-and-time-left)): first the music tokens (`token 1200 of 5964`), then the 15 steps that turn them into sound. Songs are 10 s to 4 minutes; 2 minutes when the chat model gives no length.

Admins can make songs, and other users need Open WebUI's **Video** permission (Admin → Users → Groups), off by default, because a song takes pollux for minutes, as a video does. A temporary chat can make songs too: they stay in memory while the chat is open ([Temporary chats](temporary-chats.md)).

## What the model sends

The tool takes four things, which the chat model writes from your request:

- **style**, in English: genre, mood, tempo in BPM, key, the singer (male or female voice and its language) or no vocals, the instruments and the production. `Upbeat indie pop, 118 BPM, 4/4, C major, warm female English vocals, jangly guitars, punchy drums, catchy chorus`.
- **lyrics**, in any language, each section headed by a tag on its own line: `[Verse]`, `[Chorus]`, `[Bridge]`, `[Outro]`. Empty for instrumental music. The style and lyrics together can be up to 4,096 characters.
- **title**: the song's name in the player, and its file's name when you save it.
- **seconds**: the length.

You can say any of these yourself ("in Mandarin", "no vocals", "90 BPM", "3 minutes"), or give your own lyrics.

## Listening

A song in a reply plays in Binary Star's player (`gateway/open-webui/brand/music-player.js`), which has its full height before anything loads, so the chat doesn't jump. It shows the title, the style it was made in, and the song's waveform once the player is in view. The browser keeps the waveform for the next time.

- The large square plays and pauses. Tap or drag the waveform to seek; the played part is dark.
- **Loop** (off by default) and **Save**. On a phone, **Save** opens the share sheet; elsewhere it downloads the MP3 under the song's title. The browser remembers Loop.
- Keys while the player has focus: Space or K play and pause, left and right go 5 s, Home and End, L loop.
- One song or video plays at a time. A song keeps playing when you scroll it out of view, so you can read the lyrics.
- **ACE Music ↗** links to [acemusic.ai](https://acemusic.ai). Its license asks for that link wherever its music is played.

## The model

See [ACE Music credits and files](../reference/model-credits.md#video-and-music) for the original model card and the checkpoint used here.

`ace-music` in `llm/config/pollux.yaml`: ACE Music V1 Flash as Comfy-Org's int8 checkpoint, one 6.9 GB file with the language model, the diffusion model and the decoder. Run `./models/pull.sh music` on pollux. It runs on ComfyUI (v0.49.0 or later), started by `halogen-ctl` like the image models on ComfyUI. Open WebUI sends the workflow in `gateway/comfyui/ace-music.json`, Comfy-Org's own template:

1. The language model writes a plan and a score (ABC notation) from the style and lyrics.
2. It writes the song's music tokens, about 25 a second of music, at about 44 a second.
3. The diffusion model turns them into sound in 15 steps, and the decoder into audio.

It needs 7 GiB loaded and 28 GiB at its peak, a 4-minute song's 15 steps. It keeps that much until it unloads, after 15 idle minutes ([Sharing memory](../architecture/memory.md)). That fits beside Everyday on pollux, but of the image models only Z-Image Turbo fits as a third. It has **Load** and **Unload** buttons on the hub, and unloading it during a song loses the song.

`gateway/open-webui/music.py` is the tool: Open WebUI has video and pictures but no music, so `patch.py` adds it to the built-in tools. It runs the workflow through llama-swap (`/upstream/ace-music`, which loads the model as for any request), follows ComfyUI's progress, and saves the MP3 as a file of the reply, like a video.

## License

ACE Music's community license sets these conditions:

- Show an "ACE Music" link to acemusic.ai where people make or play its music (the player does), and on an about page if there is one.
- Don't use its songs to train other models.
- The people using it must be bound by terms at least as protective as ACE Music's Acceptable Use Policy, and a hosted service needs a way to report abuse. Binary Star is a private home lab, but read that policy before giving others access.
- A service whose main purpose is making music needs a separate license; music inside an assistant, as here, does not. An organization making over $500,000 a year needs one too.

[ACE Music test results](../knowledge/ace-music.md).
