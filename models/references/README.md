# References for the chat page

The chat page's **+** → **References** row (README, "Images") opens a sheet of reference pictures:
outfits, anime outfits, historical dress, portraits, hair & eyes, expressions, scenes, lighting,
props, furniture and poses. Up to three go into the message as chips, so it reads "the fox in [pose]
wearing [outfit]", and the chat shows them in its history. The image tool adds their full pictures
after the one it is given, so "dress the fox in this outfit" or "put the cat in this living room" is
one combine edit on Qwen-Image 2.1 (never on the NSFW models, whatever the Image menu says); a pose
chosen with other references follows in a second edit, the Pose picker's transfer.

| File | What it is |
|---|---|
| `references.json` | Where the catalogs come from, the collections offered, English names for their categories, what is NSFW and what is left out |
| `build.py` | Reads the catalogs, leaves those out, marks the NSFW ones, downloads the thumbnails and writes the sheet's lists |

`./models/pull.sh references` (also run by `pull.sh images`) writes `$MODELS_DIR/binarystar/references`:
`index.json`, one list per collection and the thumbnails (about 80 MB; 5,126 pictures took 2 minutes).
It replaces the folder only when it succeeds and reuses the thumbnails it already has. Full
pictures are not downloaded here: Open WebUI fetches each the first time it is used, only
from the catalogs' image hosts (`hosts`), and keeps it (`gateway/open-webui/references.py`).

## Where it comes from

The catalogs are [PoseWear](https://posewear.pages.dev/)'s (atuizz/posewear, MIT), as
Arekejoker/qwen21-nsfw-pose-skill keeps them (`reference_library/catalog`, read at a pinned commit,
since PoseWear's own repository builds them only into its site). The pictures belong to their authors and
are not in this repository:

| Collection | Pictures by | Terms |
|---|---|---|
| Outfits, anime outfits | ギア, and CharaDB for some anime outfits | personal use; reposting and commercial use need the author's permission |
| Portraits | agi_aibusi: fictional AI portraits | CC0; the author asks that they not be reposted in bulk |
| Hair & eyes | CharaDB | tags CC0, pictures from its site |
| Expressions | WaveSpeed AI's Emotion Gallery, on ICT-FaceKit's head | as published there |
| Historical dress, scenes, lighting, props, furniture | Shisei / wquguru | CC0 |
| Poses | the POSE & CHARACTER Atlas (ai-pose-gallery.pages.dev, by giaaibusi), as anhao/ai-pose-gallery-zh keeps it, read at a pinned commit | its code is MIT; the pictures and data are not: they belong to the original author, not for commercial use, and are removed if the author objects |

So the box keeps a private copy for the people who use this chat page, and nothing here
redistributes the pictures.

## NSFW, and what was left out

Outfits are the risky part: they can be put on a photo someone uploads. So the edit always runs on
the everyday model, and the revealing ones are NSFW: hidden unless an admin turns on the sheet's
NSFW switch, which is off in every new tab.

- NSFW: whole categories, lingerie, sexy, swimsuit and swimwear (816 outfits, `nsfw_categories`);
  30 anime outfits, chosen by looking at every CharaDB outfit (405 after the categories): bunny
  suits, high-cut leotards and bodysuits, latex, racing swimsuits, bikini tops and others like them
  (`nsfw_ids`); and the atlas's sexy and cleavage poses (135 of its 233).
- An NSFW reference only makes a new picture. The image tool refuses it, before it does anything,
  when it is given a picture (an upload or an earlier picture), and so does the chat's older image
  path when the message has one; so no one's photo is put in lingerie or a revealing pose. The
  server also refuses it, and its thumbnails, to anyone who is not an admin.
- Left out even with NSFW on: three anime outfits that read as school clothes for children (school
  swimsuit, gym uniform with bloomers, track uniform with bloomers: `exclude_ids`), and the
  atlas's 55 two-person poses (the edit puts one character in a pose).

The other 1,946 outfits are ghost-mannequin pictures of the clothes alone. A random 96 of the summer
and party ones were all ordinary fashion, so they were not looked at one by one. Offered without
NSFW: 1,014 outfits, 1,304 anime outfits, 57 historical dresses, 1,499 portraits, 122 hair & eyes, 95
expressions, 64 scenes, 50 lights, 32 props, 41 pieces of furniture and 98 poses, each pose in five
angles (front, 3/4, side, high and low).
