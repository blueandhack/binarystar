#!/usr/bin/env python3
"""halogen-run MODEL_ID PORT FOLDER [VARIANT]: llama-swap's command for a Halogen, Gufo or ComfyUI model
(see ctl.py; comfyui-run is this program under another name).

Asks halogen-ctl to start the model in FOLDER (/models/<org>/<repo>, one ctl.py knows) with its
API on PORT, answering to MODEL_ID, with VARIANT's settings if given (one of
that model's "variants" in ctl.py, such as 1m). Prints the container's log and stays running while the model runs. On SIGTERM
(llama-swap unloading or swapping the model) it tells halogen-ctl to stop the container and waits
until it has, so the next model does not load while the engine still holds its memory. The entry's unloadTimeout must cover that wait."""
import json, signal, socket, sys

SOCK = "/run/halogen/ctl.sock"


def main():
    model_id, port, folder = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    variant = sys.argv[4] if len(sys.argv) > 4 else None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(SOCK)
    s.sendall(json.dumps({"folder": folder, "port": port, "id": model_id, "variant": variant}).encode() + b"\n")
    asked = []

    def stop(*_):
        if not asked:
            asked.append(1)
            s.shutdown(socket.SHUT_WR)   # halogen-ctl sees the end of input and stops the container
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    out = sys.stdout.buffer
    while True:
        try:
            data = s.recv(65536)
        except InterruptedError:
            continue
        if not data:
            break
        out.write(data)
        out.flush()
    return 0 if asked else 1             # the container ended without being asked to


if __name__ == "__main__":
    sys.exit(main())
