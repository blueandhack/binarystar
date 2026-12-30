"""Binary Star hub: one page on port 80 listing every service in the lab, with live status.

    http://pollux.local   or   http://castor.local   (over Tailscale: http://pollux)

Shows whether anything needs attention, a live diagram of how a request flows through the lab, both boxes
(GPU memory, power, disk, downloads, updates), every model with its id and speed, every web page and API
with who can reach it and its login, and the commands worth remembering. Live numbers (tokens per second,
requests, power, versions, backups) come from Prometheus on pollux. The same facts are tools for the chat
page at /mcp (an MCP server). Its only controls are the Load and Unload buttons for the image, video and
music models, the switch for the chat tools' VPN (host/vpn.py) and the private exit's list, the switch for
DeepSeek cluster mode (host/cluster.py), the Upgrade, Deploy and Approve buttons of the Upgrades list
(host/upgrades), and the Assistant page's Disconnect and Check now. It also serves the Models page
(models/fetcher/) at /models/, and asks one password for both (make password; signin.py).

Runs on both boxes ("hub" in hub/compose.yaml: python3 -m hub); each checks its own services and asks the
other box's hub over the cable. Standard library only.

Its modules, each importing only from those listed before it:

    base        this box and the other, SNAP (what the collectors last read), JSON files, to_peer()
    signin      the password, sessions, and which names and addresses may ask
    live        the open requests and the tokens each model is writing this second, cluster mode's too
    models      the Load and Unload buttons
    vpn         the chat tools' VPN, and the private exit with its tools for the chat page
    assistant   pollux's Assistant: counts and states per account, and its page's buttons
    cluster     DeepSeek cluster mode's switch
    upgrades    the Upgrades list and its buttons
    prom        what Prometheus knows
    cost        what each box's electricity costs a month, at the prices in .env
    box         this box's facts (local), the collectors, and the status the page draws
    mcp         the lab tools at /mcp
    pages       the page and the sign-in page, from page/ (hub.html, hub.css, hub.js, login.html)
    server      the HTTP server: routes, sign-in, the buttons (BUTTONS)

A button that changes something reads the box again with base.refresh(), which reaches box at run time.
To add a button: its function in its module (pass it on with to_peer() when the other box has the thing),
a line in server.BUTTONS, and a test in test_hub.py (make test).
"""
