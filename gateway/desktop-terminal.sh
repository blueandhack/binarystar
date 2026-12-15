#!/bin/sh
# A smoother Desktop tab in the models' terminal (docs, "The models' terminal"): the XFCE desktop
# draws in software inside TigerVNC, so every repaint travels to the browser as a picture. This
# turns off xfwm4's compositor (shadows and whole-window repaints), moves and resizes windows as an
# outline, and puts a flat colour in place of the wallpaper (it compresses to almost nothing).
# The settings stay in XFCE's own files in the open-terminal volume (~/.config/xfce4/xfconf). If
# the desktop is running, they are set through its settings daemon and take effect at once;
# otherwise the files are written and it reads them at its next start. Run on pollux; make gateway
# runs it after each rebuild, so a new volume gets them too.
set -eu

docker exec -i open-terminal sh -s <<'EOF'
set -eu
# The desktop's backdrop colour: the hub's ink, #111110.
R=0.066667 B=0.062745
running=$(pgrep -x xfconfd || true)
if [ -n "$running" ]; then
    for pid in $running; do
        bus=$(tr '\0' '\n' < /proc/$pid/environ | sed -n 's/^DBUS_SESSION_BUS_ADDRESS=//p')
        q() { DBUS_SESSION_BUS_ADDRESS=$bus xfconf-query "$@"; }
        q -c xfwm4 -p /general/use_compositing -n -t bool -s false
        q -c xfwm4 -p /general/box_move -n -t bool -s true
        q -c xfwm4 -p /general/box_resize -n -t bool -s true
        # One backdrop per monitor that xfdesktop knows; TigerVNC's is VNC-0.
        for ws in $(q -c xfce4-desktop -l | sed -n 's|\(/backdrop/screen0/monitor[^/]*/workspace[0-9]*\)/.*|\1|p' | sort -u) \
                  /backdrop/screen0/monitorVNC-0/workspace0; do
            q -c xfce4-desktop -p "$ws/image-style" -n -t int -s 0
            q -c xfce4-desktop -p "$ws/color-style" -n -t int -s 0
            q -c xfce4-desktop -p "$ws/rgba1" -n -t double -s $R -t double -s $R \
              -t double -s $B -t double -s 1
        done
    done
    echo "desktop-terminal: set in the running desktop"
else
    python3 - <<'PY'
import os
import xml.etree.ElementTree as ET

DIR = os.path.expanduser("~/.config/xfce4/xfconf/xfce-perchannel-xml")
WS = "backdrop/screen0/monitorVNC-0/workspace0"
SETTINGS = {
    "xfwm4": [("general/use_compositing", "bool", "false"),
              ("general/box_move", "bool", "true"),
              ("general/box_resize", "bool", "true")],
    "xfce4-desktop": [(f"{WS}/image-style", "int", "0"),
                      (f"{WS}/color-style", "int", "0"),
                      (f"{WS}/rgba1", "array", ["0.066667", "0.066667", "0.062745", "1"])],
}

os.makedirs(DIR, exist_ok=True)
for channel, props in SETTINGS.items():
    path = os.path.join(DIR, channel + ".xml")
    root = (ET.parse(path).getroot() if os.path.exists(path)
            else ET.Element("channel", name=channel, version="1.0"))
    for prop, kind, value in props:
        node = root
        for name in prop.split("/"):
            child = next((c for c in node.findall("property") if c.get("name") == name), None)
            if child is None:
                child = ET.SubElement(node, "property", name=name, type="empty")
            node = child
        node.set("type", kind)
        for old in node.findall("value"):
            node.remove(old)
        if kind == "array":
            node.attrib.pop("value", None)
            for v in value:
                ET.SubElement(node, "value", type="double", value=v)
        else:
            node.set("value", value)
    ET.indent(root, "  ")
    with open(path, "w") as f:
        f.write('<?xml version="1.1" encoding="UTF-8"?>\n\n')
        f.write(ET.tostring(root, encoding="unicode") + "\n")
PY
    echo "desktop-terminal: written for the desktop's next start"
fi
EOF
