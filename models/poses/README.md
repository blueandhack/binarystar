# Poses for the chat page

The chat page's **+** → **Pose** row (README, "Images") moves the character in a picture into a pose
chosen from a sheet of grey mannequins. This folder makes those mannequins.

| File | What it is |
|---|---|
| `poses.json` | The 253 poses offered: an id, a name, a group, the file it comes from, and whether it is NSFW |
| `render.html` | Poses VNCCS Pose Studio's body and captures it as its ComfyUI node does for Qwen-Image 2.1 |
| `render.cjs` | Runs `render.html` in headless Chromium for every pose in `poses.json` |
| `../../gateway/open-webui/pose-editor.html` | The chat page's pose editor: the same viewer, posed by dragging |

`./models/pull.sh poses` (also run by `pull.sh images`) downloads, at pinned versions:

- **VNCCS Pose Studio's renderer**, the `web/` folder of AHEKOT/ComfyUI_VNCCS_Utils (MIT). It carries
  the MakeHuman body (CC0) and the three.js code that poses and draws it.
- **The pose files** from two VNCCS pose libraries on Hugging Face, both MIT:
  MIUProject/VNCCS_PoseLibrary_Main and Totemistyk/Ballet_PoseStudio; and PoseWear's own, from
  Arekejoker/qwen21-nsfw-pose-skill on GitHub (Apache-2.0, `pose_library/local_user_poses`).

It then draws every pose in a container of the gateway's Playwright image (`binarystar/playwright`,
so run `make gateway` first) with no network. The output goes to `$MODELS_DIR/binarystar/poses`:
`<id>.png` (1024x1024, what the transfer is given), `<id>.webp` (192x192, for the sheet) and
`index.json`. A full run takes about half a minute; it replaces the folder only when it succeeds.
Open WebUI reads that folder read-only (`gateway/compose.yaml`), so new poses show without a restart.

## How the pictures are drawn

As the Pose Studio node captures for Qwen-Image 2.1, in its official workflow: the body at its middle
settings (age 25, every slider at 0.5, no genitals), grey (the "dummy" skin), on white, with its two
lights (a directional light and an ambient light), framed to fit with an 8% margin. The libraries'
preview pictures are not used.

## Making a pose

The Pose sheet's **Make a pose** opens the pose editor (`gateway/open-webui/pose-editor.html`) over the
chat page: Pose Studio's own 3D viewer, with its posing on. Drag a joint to turn it, drag a hand or foot
to move the whole arm or leg, drag the background to look around; it starts from the pose chosen, or
any in the list, with undo, redo and reset. **Use this pose** takes the picture as `render.html` draws
the library (from the front, grey on white, fitted), and the pose goes into the message as a chip,
used like one from the list. Its picture stays in that browser tab (a chat opened elsewhere shows the
chip without it) and goes with the message; the server takes only a PNG of a sensible size
(`gateway/open-webui/poses.py`). Made poses work for everyone, on a given picture as on a new one:
the transfer keeps the character's outfit and runs only on the everyday model.

`pull.sh poses` keeps what the editor needs in `$MODELS_DIR/binarystar/poses`: each pose's file in
`json/` (to start from) and Pose Studio's viewer and three.js in `studio/`, with the body as
`render.html` solved it for the pictures (`studio/body.bin.gz`, 0.5 MB) rather than Pose Studio's
37 MB pack of every body setting, which the editor does not need. Opening the editor first loads
about 1 MB (the code compressed by Open WebUI), cached after that.

## NSFW

The two libraries hold 252 poses. Each was looked at as a mannequin, and 58 were judged sexual in a
character (legs spread to the viewer, presenting from behind, bent over, hands behind the head while
kneeling or squatting) or near copies of them; their names say little about them, so each was judged
from its picture, not its name. PoseWear's own 55 are the same files as the libraries' but one,
"Laying Back on Elbows". Those 59 are in `poses.json` marked `"nsfw": true`: the Pose sheet shows them
only to an admin who turns on its NSFW switch (off in every new tab), and they only make new pictures.
The image tool refuses an NSFW pose, before it does anything, when it is given a picture (an upload
or an earlier picture), and the server refuses it, and its mannequin, to anyone who is not an admin.

The groups of the first 194 were given by looking at each pose; those of the 59 come from their names (the unnamed `1.json`, named "Reclining on elbow" here, by looking at it).

The atlas of posed characters PoseWear also links (POSE & CHARACTER Atlas) is not mannequins, so it
is in the References sheet as its Poses collection (models/references), not here.

Two other public libraries (General_Poses_PoseStudio, MySuperPoseRepo) have no licence and are not
used.

## The transfer

Qwen-Image 2.1 Turbo with MIUProject/VNCCS_PoseStudio_QI2.1's V1.1 LoRA at 1.0, the uncensored text
encoder, 8 steps (`gateway/comfyui/qwen-image-2.1-pose.json`). Picture 1 is the mannequin, picture 2
the character, and the prompt is fixed: "replace the pose of <image 2> with the pose of <image 1>.
keep the character of <image 2>; keep the exact outfit of <image 2> unchanged and do not remove any
clothing". The LoRA runs only in the everyday model, never with the NSFW one. Its Hugging Face page
lists no licence; `pull.sh images` downloads it to the box, and nothing here redistributes it.

Tested 2026-12-12 on an anthropomorphic red panda in a hoodie, jeans and sneakers: a fighting stance and
sitting back on one hand came out right, with the outfit kept. Kneeling upright seen from the front
came out as standing with bent knees, with both V1.1 and V3, on the full model at 25 steps and on
Turbo at 8; the grey and the skin-coloured body made no difference. Turbo gave the same poses as the
full model in about 100 s against 170.
