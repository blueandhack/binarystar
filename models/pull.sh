#!/usr/bin/env bash
# Download the model files the configs expect into $MODELS_DIR/<repo>/...
#
#   ./models/pull.sh phase1      # the three starter models (~140GB)
#   ./models/pull.sh castor      # coding and agent models
#   ./models/pull.sh pollux      # general chat, embeddings, reranking, the chat page's helper and images
#   ./models/pull.sh stt         # only the chat page's speech to text, Cohere Transcribe 2 (2.4GB)
#   ./models/pull.sh images      # only the image models (~80GB)
#   ./models/pull.sh ideogram    # Ideogram 4.6 dev for the chat page (~19GB; accept its licence on Hugging Face first)
#   ./models/pull.sh music       # ACE Music V1 Flash, the chat page's songs (~7GB)
#   ./models/pull.sh rapid       # Phr00t's Qwen-Image-Edit Rapid AIO, SFW and NSFW (~57GB down, ~41GB kept)
#   ./models/pull.sh nsfw        # Qwen-Image 2.1 with an NSFW LoRA, admins only (~8GB, plus images' Qwen-Image 2.1)
#   ./models/pull.sh poses       # draw the chat page's Pose picker again (models/poses; needs make gateway)
#   ./models/pull.sh references  # the chat page's References sheet again (models/references)
#   ./models/pull.sh video       # MiniMax H3, video with sound (~37GB; see its license, README "Video")
#   ./models/pull.sh video-nsfw  # full MiniMax H3 with HMNSFW V3, admins only (~22GB extra; same H3 license)
#   ./models/pull.sh video-singularity # H3 Singularity V3 × 10ErosMax Ref2VA, admins only (~21GB extra, same license)
#   ./models/pull.sh ltx         # LTX-2.5, the second video model, also with sound (~47GB down, ~38GB kept)
#   ./models/pull.sh wan         # Wan 2.2 TI2V 5B, silent video from text or a starting picture (~13GB)
#   ./models/pull.sh wan-v2v     # Wan 2.2 VACE-Fun A14B, video to video
#   ./models/pull.sh wan-animate # Wan 2.2 Animate 14B with SDPose, character image + motion clip
#   ./models/pull.sh wan-animate-2 # Animate 2 Distilled, character image + motion clip
#   ./models/pull.sh wan-remix   # Remix 3.0, image to video
#   ./models/pull.sh wan-loras   # Wan A14B and 5B presets for admins
#   ./models/pull.sh cluster     # the two-box models for Phase 3 (~340GB)
#   ./models/pull.sh reap        # or one of them: reap (148GB) | qwen397 (190GB)
#   ./models/pull.sh deepseek    # DeepSeek V4.1 Flash for cluster mode on hyukudan's engine (421GB, on each box)
#   ./models/pull.sh fast        # Qwen3.6-35B-A3B and its DFlash2 draft (23GB), to go back to it (pollux.yaml)
#   ./models/pull.sh loom-qwen3.6  # Loom's Qwen3.6 package (22GB), only to try it (README, "Engines")
#   ./models/pull.sh loom-qwen4  # Loom's Qwen4 package (37GB), to go back to Loom (castor.yaml)
#   ./models/pull.sh halogen     # Halogen's Qwen4-35B-A3B (37GB) and Qwen3.8-Flash-Next (111GB)
#
# Needs the Hugging Face CLI: pipx install 'huggingface_hub[cli]'. Loom packages (AMD's engine,
# README "Engines") go to $MODELS_DIR/loom/<name> through loom-fetch, run with pipx.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"   # pipx puts hf here; ssh commands do not load ~/.profile
# shellcheck disable=SC1091
. "$here/host/dotenv.sh"; dotenv "$here/.env"
dir="${MODELS_DIR:?set MODELS_DIR in .env}"

# Plain HTTP downloads by default. Hugging Face's Xet downloader opens dozens of connections
# per file; two boxes doing that swamped a home router (whole-house speed fell from 363 to
# 9 Mbps and downloads stalled). Plain downloads use one connection and resume after a drop.
# HF_HUB_DISABLE_XET=0 ./models/pull.sh ... turns Xet back on.
xet_default="${HF_HUB_DISABLE_XET:-1}"

curl_get() {  # repo file: one big file with curl (resumes after a drop), then checks its SHA-256
  local repo="$1" file="$2" out="$dir/$1/$2" url info want_sha want_size hdr auth=()
  [[ -f "$out" ]] && { echo "    already have $file"; return 0; }
  local parent; parent="$(dirname "$file")"; [[ "$parent" == . ]] && parent=""
  info="$(curl -fsSL "https://huggingface.co/api/models/$repo/tree/${3:-main}${parent:+/$parent}" | python3 -c '
import json, sys
f = {e["path"]: e for e in json.load(sys.stdin)}.get(sys.argv[1], {})
print((f.get("lfs") or {}).get("oid", ""), f.get("size", ""))' "$file")" || return 1
  read -r want_sha want_size <<< "$info"
  [[ -n "$want_sha" ]] || { echo "    no checksum published for $file" >&2; return 1; }
  # The token goes in a private header file, not on curl's command line where any process can read it.
  if [[ -f "$HOME/.cache/huggingface/token" ]]; then
    hdr="$(mktemp)"; chmod 600 "$hdr"
    printf 'Authorization: Bearer %s\n' "$(cat "$HOME/.cache/huggingface/token")" > "$hdr"
    auth=(-H "@$hdr")
  fi
  url="https://huggingface.co/$repo/resolve/${3:-main}/$file"
  mkdir -p "$(dirname "$out")"
  echo "    curl: $file ($(( want_size / 1073741824 )) GiB), resumes from $out.part"
  curl -fL "${auth[@]}" -C - --retry 20 --retry-delay 30 --retry-all-errors \
       --speed-limit 1048576 --speed-time 120 --progress-bar -o "$out.part" "$url" \
    || { rm -f "${hdr:-}"; return 1; }
  rm -f "${hdr:-}"
  echo "    checking SHA-256 (a minute or two)"
  if [[ "$(sha256sum "$out.part" | cut -d' ' -f1)" == "$want_sha" ]]; then
    mv "$out.part" "$out"; echo "    verified $file"
  else
    echo "    checksum mismatch: deleting $file.part" >&2; rm -f "$out.part"; return 1
  fi
}

note_size() {  # repo pattern: record the expected size, so Grafana can show progress
  local f="$dir/.downloads/${1//\//__}.json"
  mkdir -p "$dir/.downloads"
  curl -fsSL "https://huggingface.co/api/models/$1/tree/${3:-main}?recursive=true" | python3 -c '
import fnmatch, json, sys, time
repo, pat = sys.argv[1:3]
total = sum(e.get("size", 0) for e in json.load(sys.stdin)
            if e["type"] == "file" and fnmatch.fnmatch(e["path"], pat))
print(json.dumps({"repo": repo, "pattern": pat, "total": total, "started": int(time.time())}))' "$1" "$2" \
    > "$f.tmp" && mv "$f.tmp" "$f" || rm -f "$f.tmp"
}

# A note with no status reads as "downloading (pull.sh)" for as long as its files are missing from
# disk. So get() records how each download ended, and a run that is stopped (Ctrl-C, ssh drop)
# marks the one it was on, or a deleted file or a dead run would show as downloading for good.
mark() {  # repo pattern status [note]: set the status of that repo's note, if it is still for this pattern
  local f="$dir/.downloads/${1//\//__}.json"
  [[ -f "$f" ]] || return 0
  python3 - "$f" "$2" "$3" "${4:-}" <<'PY' || true
import json, os, sys, time
f, pat, status, note = sys.argv[1:5]
d = json.load(open(f))
if d.get("pattern") == pat:
    d.update(status=status, note=note, finished=int(time.time()))
    json.dump(d, open(f + ".tmp", "w"))
    os.replace(f + ".tmp", f)
PY
}
fetching=()
trap '[[ ${#fetching[@]} -gt 0 ]] && mark "${fetching[0]}" "${fetching[1]}" failed "pull.sh stopped before it finished"' EXIT

get() {  # repo include-pattern [revision]; retries, since a long download over home internet can drop
  local try log; log="$(mktemp)"
  note_size "$1" "$2" "${3:-main}" || true
  fetching=("$1" "$2")
  export HF_HUB_DISABLE_XET="$xet_default"
  for try in 1 2 3 4 5 6; do
    echo "==> $1 ($2) attempt $try"
    if hf download "$1" --revision "${3:-main}" --include "$2" --local-dir "$dir/$1" 2>&1 | tee "$log"; then
      rm -f "$log"; mark "$1" "$2" done; fetching=(); return 0
    fi
    # hf refuses plain downloads of files over 50GB, and Xet (its alternative) opened ~70
    # connections, buffered gigabytes in memory and stalled here. A single named file goes
    # through curl instead; a pattern (several files) falls back to Xet.
    if grep -q "too large to be downloaded using the regular" "$log"; then
      if [[ "$2" != *[*?[]* ]]; then
        curl_get "$1" "$2" "${3:-main}" && { rm -f "$log"; mark "$1" "$2" done; fetching=(); return 0; }
      else
        echo "    file over 50GB in a pattern: switching to Xet"
        export HF_HUB_DISABLE_XET=0
        continue
      fi
    fi
    echo "    download failed; retrying in 60s" >&2
    sleep 60
  done
  rm -f "$log"
  echo "    giving up on $1 after 6 attempts" >&2
  mark "$1" "$2" failed "gave up after 6 attempts"; fetching=()
  return 1
}

loom_get() {  # repo:preset name: a Loom package (program, tokenizer and GGUF weights) into loom/<name>
  echo "==> loom-fun/$1"
  mkdir -p "$dir/loom"
  (cd "$dir/loom" && pipx run --spec "hrx-loom[hf]==${LOOM_VERSION:-0.3.0}" loom-fetch \
     "huggingface:loom-fun/$1" --materialize=copy --no-input --output="$2")
}

gpt_oss()   { get ggml-org/gpt-oss-120b-GGUF        'gpt-oss-120b-MXFP4.gguf'; }
coder()     { get unsloth/Qwen3-Coder-Next-GGUF     'Qwen3-Coder-Next-UD-Q4_K_XL.gguf'; }
# Qwen3.6, pollux's quick chat model until 2026-12-11 (now Halogen's Qwen4; pollux.yaml has the lines to
# go back). The MTP repo: same weights plus the layer that guesses the next tokens (see ${fast-mtp}),
# and the DFlash2 draft model pollux.yaml guessed with instead (README, "Speed").
fast()      { get unsloth/Qwen3.6-35B-A3B-MTP-GGUF  'Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf'
              get aminya/Qwen3.6-35B-A3B-DFlash2-GGUF 'Qwen3.6-35B-A3B-DFlash2-Q8_0.gguf'; }
# Uncensored models (README, "Uncensored models"): Qwen4 with its guessing layer in a separate file,
# and Flash-Next at IQ3_S (weights, a 27 GiB lookup table, and a separate draft head).
qwen4()     { get SC117/Qwen4-35B-A3B-abliterated-UD-GGUF 'UD-Q4_K_XL/*'; }   # run by Gufo (ctl.py)
flash_unc() { get SC117/Qwen3.8-Flash-Next-GSQ-RCO-abliterated-GGUF 'IQ3_S/*'
              get SC117/Qwen3.8-Flash-Next-GSQ-RCO-abliterated-GGUF 'mtp-Qwen3.8-Flash-Next-Q4_0.gguf'; }
minimax()   { get unsloth/MiniMax-M2.5-GGUF         'Q3_K_M/*'; }
embedder()  { get Qwen/Qwen3-Embedding-0.6B-GGUF    'Qwen3-Embedding-0.6B-Q8_0.gguf'; }
reranker()  { get ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF 'qwen3-reranker-0.6b-q8_0.gguf'; }
stt()       { get handy-computer/cohere-transcribe-2.0-gguf 'cohere-transcribe-2.0-Q8_0.gguf'; }  # the chat page's speech to text
helper()    { get ggml-org/Qwen3.5-4B-GGUF 'Qwen3.5-4B-Q8_0.gguf'
              get ggml-org/Qwen3.5-4B-GGUF 'mtp-Qwen3.5-4B-Q8_0.gguf'; }   # its MTP layer (pollux.yaml)
# Image models for the chat page, run by stable-diffusion.cpp (README, "Images"). Qwen-Image-Edit
# 2511 edits and combines pictures. lightx2v publishes it with its 4-step Lightning LoRA merged in, as
# an FP8 file; the llm image's sd-cli converts that to Q8_0 GGUF (20 s; needs make up first) and the
# FP8 file is deleted. Its text encoder is Qwen2.5-VL 7B, which also reads the pictures it is given
# (mmproj). Z-Image Turbo makes pictures from text.
img_edit()  {
  local repo=lightx2v/Qwen-Image-Edit-2511-Lightning
  local fp8=qwen_image_edit_2511_fp8_e4m3fn_scaled_lightning_comfyui_4steps_v1.0.safetensors
  local gguf=qwen-image-edit-2511-lightning-4step-Q8_0.gguf
  if [[ -f "$dir/$repo/$gguf" ]]; then echo "    already have $gguf"; else
    get "$repo" "$fp8"
    echo "==> converting to $gguf"
    docker run --rm --user "$(id -u):$(id -g)" -e LD_LIBRARY_PATH=/opt/sd -v "$dir/$repo:/w" \
      --entrypoint /opt/sd/sd-cli "binarystar/llm:${NODE:?set NODE in .env}" \
      -M convert -m "/w/$fp8" -o "/w/$gguf.part" --type q8_0 >/dev/null
    mv "$dir/$repo/$gguf.part" "$dir/$repo/$gguf" && rm -f "$dir/$repo/$fp8"
  fi
  qwen_image_parts
}
qwen_image_parts() {   # Qwen-Image's text encoder (with its picture reader) and decoder
  get mradermacher/Qwen2.5-VL-7B-Instruct-GGUF 'Qwen2.5-VL-7B-Instruct.Q8_0.gguf'
  get mradermacher/Qwen2.5-VL-7B-Instruct-GGUF 'Qwen2.5-VL-7B-Instruct.mmproj-Q8_0.gguf'
  get Comfy-Org/Qwen-Image_ComfyUI 'split_files/vae/qwen_image_vae.safetensors'
}
# Phr00t's Qwen-Image-Edit Rapid AIO v23: Qwen-Image-Edit 2511 with both Lightning LoRAs and others
# merged in, as ComfyUI all-in-one FP8 checkpoints, one SFW and one NSFW (28 GB each). Their text
# encoder is stock Qwen2.5-VL 7B rounded to FP8 (the same in both), so only the diffusion model is
# taken out of each and converted to Q8_0 (keeping ComfyUI's zero_cond_t marker, which sd-cli reads);
# the encoder and decoder are Qwen-Image-Edit's own, at Q8_0 rather than FP8.
img_rapid() {
  local repo=Phr00t/Qwen-Image-Edit-Rapid-AIO v src gguf
  for v in sfw nsfw; do
    src="v23/Qwen-Rapid-AIO-${v^^}-v23.safetensors"
    gguf="v23/qwen-rapid-aio-$v-v23-Q8_0.gguf"
    if [[ -f "$dir/$repo/$gguf" ]]; then echo "    already have $gguf"; continue; fi
    get "$repo" "$src"
    echo "==> taking the diffusion model out of $src"
    python3 -I - "$dir/$repo/$src" "$dir/$repo/v23/unet-$v.safetensors" <<'PY'
import json, struct, sys
src, out = sys.argv[1:3]
with open(src, "rb") as f:
    n = struct.unpack("<Q", f.read(8))[0]
    head = json.loads(f.read(n))
    names = sorted((k for k in head if k.startswith("model.diffusion_model.")),
                   key=lambda k: head[k]["data_offsets"][0])
    index, pos = {}, 0
    for k in names:
        a, b = head[k]["data_offsets"]
        index[k] = dict(head[k], data_offsets=[pos, pos + b - a])
        pos += b - a
    new = json.dumps(index).encode()
    new += b" " * (-len(new) % 8)
    with open(out, "wb") as o:
        o.write(struct.pack("<Q", len(new)) + new)
        for k in names:
            a, b = head[k]["data_offsets"]
            f.seek(8 + n + a)
            while b > a:
                buf = f.read(min(b - a, 1 << 26)); o.write(buf); a += len(buf)
PY
    echo "==> converting to $gguf"
    docker run --rm --user "$(id -u):$(id -g)" -e LD_LIBRARY_PATH=/opt/sd -v "$dir/$repo/v23:/w" \
      --entrypoint /opt/sd/sd-cli "binarystar/llm:${NODE:?set NODE in .env}" \
      -M convert -m "/w/unet-$v.safetensors" -o "/w/$(basename "$gguf").part" --type q8_0 >/dev/null
    mv "$dir/$repo/$gguf.part" "$dir/$repo/$gguf" && rm -f "$dir/$repo/$src" "$dir/$repo/v23/unet-$v.safetensors"
  done
  qwen_image_parts
}
img_fast()  { get leejet/Z-Image-Turbo-GGUF 'z_image_turbo-Q8_0.gguf'
              get unsloth/Qwen3-4B-Instruct-2507-GGUF 'Qwen3-4B-Instruct-2507-Q8_0.gguf'
              get Comfy-Org/z_image_turbo 'split_files/vae/ae.safetensors'; }
# UnCanny Chroma Flash (dawncreates' photorealism fine-tune of Chroma1-HD), with T5-XXL as its text
# encoder and Flux's decoder (the same file as Z-Image's).
# Qwen-Image 2.1 Turbo for ComfyUI: Comfy-Org's int8 model and the decoder, and AtomicChat's uncensored
# Qwen3-VL 8B as its text encoder. That one is published only as GGUF, so models/qwen3vl_uncensored.py
# turns it into a bf16 file for ComfyUI, with the stock vision tower from Comfy's int8 encoder (a few
# minutes, in binarystar/comfyui: needs make up first); the GGUF and Comfy's encoder are deleted after.
img_q21() {
  local repo=Comfy-Org/Qwen-Image-2.1 unc=AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF
  local enc=text_encoders/qwen3vl_8b_atomicchat_uncensored_bf16.safetensors
  local stock=text_encoders/qwen3vl_8b_int8_convrot.safetensors src=Qwen-Image-2.1-Turbo-Uncensored-Q8_0.gguf
  get "$repo" 'diffusion_models/qwen_image_2.1_turbo_int8_convrot.safetensors'
  get "$repo" 'vae/qwen_image_2.1_vae_bf16.safetensors'
  # MIUProject's VNCCS Pose Studio LoRA, for the chat page's Pose picker (img_poses below)
  get MIUProject/VNCCS_PoseStudio_QI2.1 VNCCS_QI2_PoseStudioV1.1.safetensors
  if [[ -f "$dir/$repo/$enc" ]]; then echo "    already have $enc"; return; fi
  get "$repo" "$stock"
  get "$unc" "$src"
  echo "==> building $enc"
  docker run --rm --user "$(id -u):$(id -g)" -v "$dir:/m" -v "$here/models/qwen3vl_uncensored.py:/c.py:ro" \
    --entrypoint python3 binarystar/comfyui /c.py "/m/$unc/$src" "/m/$repo/$stock" "/m/$repo/$enc.part"
  mv "$dir/$repo/$enc.part" "$dir/$repo/$enc" && rm -f "$dir/$repo/$stock" "$dir/$unc/$src"
}
# Qwen-Image 2.1 for explicit pictures from text (pollux's qwen-image-2.1-nsfw): the full model, not
# Turbo, and tawsLoRa's FemaledVaginus-NSFW v1.3b LoRA. Its author publishes it on Civitai (model
# 2986844), which asks for an account to download it; the copy on Hugging Face is checked against the
# SHA-256 Civitai lists for it.
# Ideogram 4.6 dev for the chat page (pollux.yaml's ideogram-4.6), on ComfyUI: its int8 model, the stock
# Qwen3-VL 8B text encoder and FLUX.2's decoder, all from Ideogram's repository (~19 GB). It is gated:
# accept Ideogram's non-commercial licence on its Hugging Face page once, with the account of the token.
img_ideogram() {
  local repo=ideogram-ai/Ideogram-4.6-dev-Comfy
  get "$repo" 'diffusion_models/ideogram_4.6_int8_convrot.safetensors'
  get "$repo" 'text_encoders/qwen3vl_8b_int8_convrot.safetensors'
  get "$repo" 'vae/flux2-vae.safetensors'
}
# ACE Music V1 Flash for the chat page's songs (pollux.yaml's ace-music), on ComfyUI: Comfy-Org's int8
# checkpoint, one file with the language model, diffusion model and decoder (~6.9 GB). ACE Music's
# community licence: an "ACE Music" link where people make or play the music (the chat page's player
# has it), no use of the songs to train other models (docs/pages/guides/music.md).
music() {
  get Comfy-Org/ACE-Music-V1-Flash 'checkpoints/ace_music_v1_flash_int8_convrot.safetensors'
}
img_nsfw() {
  local lora=qwen2_1-femaledVaginus-nsfw-v1_3-fine_L22-31.safetensors
  get Comfy-Org/Qwen-Image-2.1 'diffusion_models/qwen_image_2.1_int8_convrot.safetensors'
  get IMOON007/qwen2_1-femaledVaginus-nsfw "$lora"
  echo "4e1b8db3ef339aae3b5d2ef6d9b5c0261329559b6da790481535ebba9de77685  $dir/IMOON007/qwen2_1-femaledVaginus-nsfw/$lora" \
    | sha256sum -c - || { echo "    $lora is not Civitai's file: deleted" >&2; rm -f "$dir/IMOON007/qwen2_1-femaledVaginus-nsfw/$lora"; exit 1; }
}
# The chat page's Pose picker (models/poses/README.md): the poses in models/poses/poses.json, each
# drawn as a grey mannequin by VNCCS Pose Studio's renderer in headless Chromium (the gateway's
# Playwright image, so run make gateway first), into $dir/binarystar/poses. Drawn again every time.
# Those marked nsfw show only to admins who turn NSFW on. It keeps each pose's file (json/) and, for
# the chat page's pose editor, the renderer's viewer and three.js with the body as solved for the
# pictures (studio/, ~13 MB; the editor loads ~1 MB of it, not Pose Studio's 37 MB body pack).
img_poses() {
  local vnccs=decc6bc24953840fe2e9f6074d20a60741b9fd8a out="$dir/binarystar/poses" tmp repo rev
  docker image inspect binarystar/playwright >/dev/null 2>&1 \
    || { echo "    poses: needs the binarystar/playwright image: run make gateway first" >&2; return 1; }
  # Each step checks itself: set -e does not hold in a function run as "img_poses || true".
  tmp="$(mktemp -d)" || return 1
  echo "==> VNCCS Pose Studio's renderer (ComfyUI_VNCCS_Utils ${vnccs:0:7})"
  curl -fsSL "https://codeload.github.com/AHEKOT/ComfyUI_VNCCS_Utils/tar.gz/$vnccs" \
    | tar -xz -C "$tmp" --strip-components=1 --wildcards '*/web/*' || { rm -rf "$tmp"; return 1; }
  while read -r repo rev; do
    echo "==> $repo poses (${rev:0:7})"
    hf download "$repo" --revision "$rev" --include 'poses/*' --local-dir "$tmp/lib/$repo" >/dev/null \
      || { rm -rf "$tmp"; return 1; }
  done < <(python3 -c 'import json,sys; [print(r, v) for r, v in json.load(open(sys.argv[1]))["sources"].items()]' \
             "$here/models/poses/poses.json")
  # PoseWear's own poses, on GitHub: only its pose files
  while read -r repo rev; do
    echo "==> $repo poses (${rev:0:7})"
    mkdir -p "$tmp/lib/$repo" && curl -fsSL "https://codeload.github.com/$repo/tar.gz/$rev" \
      | tar -xz -C "$tmp/lib/$repo" --strip-components=1 --wildcards '*/pose_library/local_user_poses/*.json' \
      || { rm -rf "$tmp"; return 1; }
  done < <(python3 -c 'import json,sys; [print(r, v) for r, v in json.load(open(sys.argv[1])).get("github_sources", {}).items()]' \
             "$here/models/poses/poses.json")
  rm -rf "$out.part" && mkdir -p "$out.part" || { rm -rf "$tmp"; return 1; }
  if docker run --rm --network none --user "$(id -u):$(id -g)" -v "$tmp:/w:ro" -v "$here/models/poses:/r:ro" \
       -v "$out.part:/out" binarystar/playwright node /r/render.cjs /w/web /w/lib /r/poses.json /out \
     && mkdir -p "$out.part/studio/vendor" && cp -r "$tmp/web/pose_studio" "$tmp/web/shared" "$out.part/studio/" \
     && cp -r "$tmp/web/vendor/three" "$out.part/studio/vendor/" && rm -rf "$out.part/studio/pose_studio/assets"; then
    rm -rf "$out" && mv "$out.part" "$out"
  else
    echo "    poses: drawing failed; kept the poses there were" >&2; rm -rf "$out.part"; false
  fi
  local ok=$?; rm -rf "$tmp"; return $ok
}

# The chat page's References sheet (models/references/README.md): PoseWear's catalogs at a pinned
# commit and the POSE & CHARACTER Atlas's poses, less what references.json leaves out, and their
# thumbnails (~100 MB, a few minutes), into $dir/binarystar/references; what it calls NSFW shows only
# to admins who turn NSFW on. Full pictures are fetched by Open WebUI when someone uses one.
img_references() {
  echo "==> References (PoseWear's catalogs and thumbnails)"
  python3 -I "$here/models/references/build.py" "$here/models/references/references.json" "$dir/binarystar/references"
}

img_photo() { get dawncreates/UnCanny-Photorealism-Chroma-GGUF 'UnCanny_v1.3-flash-Q8_0.gguf'
              get comfyanonymous/flux_text_encoders 't5xxl_fp16.safetensors'
              get Comfy-Org/z_image_turbo 'split_files/vae/ae.safetensors'; }
# Video with sound for the chat page: MiniMax H3, run by stable-diffusion.cpp (README, "Video"). Its
# license does not cover the US, the EU, the UK or South Korea. HyperFlow H3 Flash is H3 pruned to 14B
# and distilled to 4 steps; with it H3's 32B Qwen3-VL text encoder, the Sol video decoder and the
# audio decoder.
h3_shared() { get leejet/MiniMax-H3-GGUF 'qwen3vl_32b_minimax_h3-Q4_K_M.gguf'
              get Comfy-Org/MiniMax-H3 'vae/minimax_h3_sol_vae_fp16.safetensors'
              get Comfy-Org/MiniMax-H3 'vae/minimax_h3_audio_vae_fp32.safetensors'; }
video()     { get VideoRebirthAI/hyperflow-h3-flash 'fl2va_gguf/minimax_h3_fl2va_hyperflow_flash_14b-Q8_0.gguf'
              h3_shared; }

# The eight-step TurboFusion adapter is already part of these Ref2VA weights.
video_singularity() {
  local repo=OliviaRossi/Minimax-H3-SingularityV3-x-10ErosMax-Ref2VA
  local file=Minimax-h3_SingularityV3_x_10ErosMaxRaw_ref2va_TurboFusion8s_pruned_int8_convrot.safetensors
  get "$repo" "$file" b1ffe8934a645a78b09271f6082681fd0544c2c7
  echo "2299f7312f8e639581881c02a4579d3a1270f1540dacb264a4a39dd2e33f7d0e  $dir/$repo/$file" | sha256sum -c -
  h3_shared
}

# HMNSFW V3 targets full H3's fused attention weights. Flash has split, low-rank projections.
# sd-server looks in a single LoRA directory and rejects symlinks outside it. Hard-link just these two.
video_nsfw() {
  local turbo=loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors
  local lora=2834417/3446189/HMNSFW-Extreme-Realism.safetensors
  local dest="$dir/binarystar/minimax-h3-nsfw" file
  get Sentinel7/h3 "$lora"
  echo "55aa39239ea4b408dee601cb0fa49157ec13fe2a54eccbb2fb725b124e43c1b5  $dir/Sentinel7/h3/$lora" | sha256sum -c -
  get Comfy-Org/MiniMax-H3 "$turbo"
  get leejet/MiniMax-H3-GGUF 'minimax_h3_fl2va-Q4_K_M.gguf'
  h3_shared
  mkdir -p "$dest"
  for file in "$dir/Sentinel7/h3/$lora" "$dir/Comfy-Org/MiniMax-H3/$turbo"; do
    [[ "$file" -ef "$dest/${file##*/}" ]] || ln -f "$file" "$dest/"
  done
}
# Wan 2.2 TI2V uses its own VAE and the same UMT5 encoder as the larger video models.
wan() {
  get QuantStack/Wan2.2-TI2V-5B-GGUF 'Wan2.2-TI2V-5B-Q8_0.gguf'
  get QuantStack/Wan2.2-TI2V-5B-GGUF 'VAE/Wan2.2_VAE.safetensors'
  get city96/umt5-xxl-encoder-gguf 'umt5-xxl-encoder-Q8_0.gguf'
}
# VACE and the two A14B models use Wan 2.1's decoder. VACE takes the text model's
# Lightning pair. Each expert needs its own LoRA (gateway/videos.py).
wan_v2v() {
  local dest="$dir/binarystar/wan-2.2" file
  get city96/umt5-xxl-encoder-gguf 'umt5-xxl-encoder-Q8_0.gguf'
  get QuantStack/Wan2.2-T2V-A14B-GGUF 'VAE/Wan2.1_VAE.safetensors' 73eafba53a1a8f29254e4c77f92e74ea27d7cd6f
  get QuantStack/Wan2.2-VACE-Fun-A14B-GGUF '*-Q4_K_M.gguf' 93b339260b1d819e2c171dd7ca9e66a761d4a84d
  get Kijai/WanVideo_comfy 'LoRAs/Wan22-Lightning/old/Wan2.2-Lightning_T2V-v1.1-A14B-4steps-lora_*_fp16.safetensors' 8260d429d19fd7a72304cad059160b95d843913f
  mkdir -p "$dest"
  for file in "$dir"/Kijai/WanVideo_comfy/LoRAs/Wan22-Lightning/old/Wan2.2-Lightning_T2V-v1.1-A14B-4steps-lora_*_fp16.safetensors; do
    [[ "$file" -ef "$dest/${file##*/}" ]] || ln -f "$file" "$dest/"
  done
}
# Character animation with ComfyUI's native Wan Animate and SDPose nodes.
animate_weight() {
  local dest="$dir/binarystar/wan-animate/$4" path="$dir/$1/$2"
  get "$1" "$2" "$3"
  # Share the decoder with VACE and expose just the files in this workflow.
  mkdir -p "$dest"
  [[ "$path" -ef "$dest/${path##*/}" ]] || ln -f "$path" "$dest/"
}
animate_shared() {
  animate_weight Comfy-Org/Wan_2.2_ComfyUI_Repackaged 'split_files/text_encoders/umt5_xxl_int8_convrot.safetensors' 5df3a4a3ed0628002308022198249dbbbd045d09 text_encoders
  animate_weight Comfy-Org/Wan_2.1_ComfyUI_repackaged 'split_files/clip_vision/clip_vision_h.safetensors' d6258323e18f14c60d37899da97ca555f3118259 clip_vision
  animate_weight QuantStack/Wan2.2-T2V-A14B-GGUF 'VAE/Wan2.1_VAE.safetensors' 73eafba53a1a8f29254e4c77f92e74ea27d7cd6f vae
}
wan_animate_2() {
  animate_shared
  animate_weight Comfy-Org/Wan-Animate-2 'diffusion_models/wan_animate_2_distill_int8_convrot.safetensors' e7181fe1896b7f2ce34120d1a3663413548240d7 diffusion_models
}
wan_remix() {
  local stage
  get city96/umt5-xxl-encoder-gguf 'umt5-xxl-encoder-Q8_0.gguf'
  get QuantStack/Wan2.2-T2V-A14B-GGUF 'VAE/Wan2.1_VAE.safetensors' 73eafba53a1a8f29254e4c77f92e74ea27d7cd6f
  for stage in High Low; do
    curl_get BigDannyPt/Wan-2.2-Remix-GGUF "I2V/v3.0/$stage/wan22RemixT2VI2V_i2v${stage}V30-Q4_K_M.gguf" 9ca395473c002e5f3aac04a3e8dff4122cd33021
  done
}
wan_animate() {
  animate_weight Comfy-Org/Wan_2.2_ComfyUI_Repackaged 'split_files/diffusion_models/wan2.2_animate_14B_int8_convrot.safetensors' 5df3a4a3ed0628002308022198249dbbbd045d09 diffusion_models
  animate_shared
  animate_weight Comfy-Org/SDPose 'checkpoints/sdpose_wholebody_fp16.safetensors' acb43fbe8142b54d9ebd52b720b81dd4e14c8d81 checkpoints
  animate_weight Kijai/WanVideo_comfy 'Lightx2v/lightx2v_T2V_14B_cfg_step_distill_v2_lora_rank64_bf16.safetensors' 8260d429d19fd7a72304cad059160b95d843913f loras
}
wan_loras() {
  local dest="$dir/binarystar/wan-2.2" file
  wan
  wan_v2v
  get QuantStack/Wan2.2-T2V-A14B-GGUF '*-Q4_K_M.gguf' 73eafba53a1a8f29254e4c77f92e74ea27d7cd6f
  get QuantStack/Wan2.2-I2V-A14B-GGUF '*-Q4_K_M.gguf' 6c6717459277b9cd1f72579d78a0fd62a79e57dc
  get rahul7star/wan2.2Lora 'wan2.2/*.safetensors' b8fcf2bd8e190dc2e369b108e1dbd4836f1da7d4
  for file in "$dir"/rahul7star/wan2.2Lora/wan2.2/*.safetensors; do
    [[ "$file" -ef "$dest/${file##*/}" ]] || ln -f "$file" "$dest/"
  done
}
# The second video model: LTX-2.5 Distilled (Lightricks), 8 steps, with sound, from unsloth's copy (not
# gated; Lightricks' own repo is). Its text encoder is LTX's Gemma 4 12B with the text projection built in,
# converted here to Q8_0 (as sd-server's docs do), and its decoders are the "conv" video one and audio.
ltx()       {
  local repo=unsloth/LTX-2.5-GGUF enc=text_encoders/gemma4-12b-with-proj-ltx-2.5
  get "$repo" 'distilled/ltx-2.5-22b-distilled-Q8_0.gguf'
  get "$repo" 'vae/ltx-2.5-video-vae-conv-bf16.safetensors'
  get "$repo" 'vae/ltx-2.5-audio-vae-bf16.safetensors'
  if [[ -f "$dir/$repo/$enc-Q8_0.gguf" ]]; then echo "    already have $enc-Q8_0.gguf"; else
    get "$repo" "$enc-bf16.safetensors"
    echo "==> converting to $enc-Q8_0.gguf"
    docker run --rm --user "$(id -u):$(id -g)" -e LD_LIBRARY_PATH=/opt/sd -v "$dir/$repo:/w" \
      --entrypoint /opt/sd/sd-cli "binarystar/llm:${NODE:?set NODE in .env}" \
      -M convert -m "/w/$enc-bf16.safetensors" -o "/w/$enc-Q8_0.gguf.part" --type q8_0 >/dev/null
    mv "$dir/$repo/$enc-Q8_0.gguf.part" "$dir/$repo/$enc-Q8_0.gguf" && rm -f "$dir/$repo/$enc-bf16.safetensors"
  fi
}
reap()      { get mradermacher/MiniMax-M2.5-REAP-139B-A10B-GGUF 'MiniMax-M2.5-REAP-139B-A10B.Q8_0.gguf'; }
# The official Qwen4 (qwen4 above is an uncensored remake) as a Loom package, with its MTP layer.
qwen4_loom() { loom_get Qwen4-35B-A3B-UD-Q4_K_XL-loom:vision-mtp Qwen4-35B-A3B-UD-Q4_K_XL-loom; }
# Its reply limit defaults to 4,096 tokens; raise it to 65,536 like Qwen4's.
qwen36_loom() {
  loom_get ggml-org-Qwen3.6-35B-A3B-loom:chat Qwen3.6-35B-A3B
  python3 - "$dir/loom/Qwen3.6-35B-A3B/model.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["presets"]["chat"]["execution"]["max_tokens"] = 65536
json.dump(d, open(p, "w"), indent=2)
PY
}
# Halogen (README "Engines") reads its own .hgn files. Qwen4: checkpoint, lookup table, draft head,
# vision tower and tokenizer. Flash-Next: only what its default checkpoint (v2) uses; the repo also
# holds older and optional checkpoints (289 GiB in all).
halogen_qwen4() { get peonist-ai/halogen-qwen4-35b-a3b-ht4 '*'; }
halogen_flash() {
  local r=peonist-ai/halogen-qwen3.8-flash-next f
  for f in qwen38-flash-next-v2.hgn qwen38-flash-next-ngram.hgn qwen38-flash-next-drafter-r2-ht4.hgn 'tokenizer/*'; do
    get "$r" "$f"
  done
}
# UD-IQ4_XS (177 GiB): UD-Q4_K_XL (228 GiB) is too big for both boxes; it froze pollux.
qwen397()   { get unsloth/Qwen3.5-397B-A17B-GGUF    'UD-IQ4_XS/*'; }
# DeepSeek V4.1 Flash 1214 for cluster mode (cluster/deepseek.sh): the slim base, its rot-lut S2 pack and the
# DSpark drafter, for hyukudan's engine (make strix), not llama.cpp. Both halves read their own copy, so each box
# needs one. To download it once, copy it to the other box over the link afterwards:
#   rsync -a /srv/models/hyukudan/ pollux-link:/srv/models/hyukudan/
deepseek() {
  local r=hyukudan/DeepSeek-V4.1-Flash-1214-strix-rotlut-S2 f
  for f in DeepSeek-V4.1-Flash-1214-DSpark-MXFP4.gguf DeepSeek-V4.1-Flash-1214-slim-base.gguf \
           DeepSeek-V4.1-Flash-1214.s2-275-325.rotlut-pack README.md; do
    get "$r" "$f"
  done
}

case "${1:-}" in
  phase1)  gpt_oss; coder; fast ;;
  fast)    fast ;;
  castor)  coder; qwen4; halogen_qwen4; minimax ;;
  pollux)  gpt_oss; halogen_qwen4; flash_unc; embedder; reranker; helper; stt; img_edit; img_fast; img_q21; img_ideogram; img_photo; music ;;
  stt)     stt ;;
  images)  img_edit; img_fast; img_q21; img_ideogram; img_photo; img_poses || true; img_references || true ;;
  ideogram) img_ideogram ;;
  music)   music ;;
  rapid)   img_rapid ;;
  nsfw)    img_q21; img_nsfw ;;
  poses)   img_poses ;;
  references) img_references ;;
  video)   video ;;
  video-nsfw) video_nsfw ;;
  video-singularity) video_singularity ;;
  ltx)     ltx ;;
  wan)     wan ;;
  wan-v2v) wan_v2v ;;
  wan-animate) wan_animate ;;
  wan-animate-2) wan_animate_2 ;;
  wan-remix) wan_remix ;;
  wan-loras) wan_loras ;;
  cluster) reap; qwen397 ;;
  reap)    reap ;;
  qwen397) qwen397 ;;
  deepseek) deepseek ;;
  loom-qwen3.6) qwen36_loom ;;
  loom-qwen4) qwen4_loom ;;
  halogen) halogen_qwen4; halogen_flash ;;
  note)    note_size "$2" "$3"; exit ;;   # record a download's size without fetching it
  *) sed -n '4,/^#$/p' "$0"; exit 1 ;;
esac
df -h "$dir"
