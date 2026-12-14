# Design decisions

## Keep most requests on one box

A model that fits on one machine avoids the cost of sending data across the link. The second machine can handle another request at the same time. Reserve [cluster mode](../start/cluster.md#measured-performance) for models that need more memory than one box provides.

## Budget memory by model

GPU allocations and locked weight files compete with the OS for the same physical memory. Halogen’s locked weights can appear available in the file cache. The [memory budget](../architecture/memory.md) uses measurements from a working model. Recheck it when the engine, checkpoint or context changes.

## Separate NAS monitoring

A stalled NFS mount once stopped local metrics for an hour. A [dedicated exporter](../operations/monitoring.md#exporters) now collects NAS data so local GPU and download readings can continue during an outage.

## Test the workload before changing engines

Writing new code, copying an existing file and reading a long prompt stress different parts of the engine. The [engine comparison](engines.md) records throughput and correctness. In the [edit tests](edits.md), returning just the changed text saved more time than tuning a full rewrite.

## Move the VPN tools to a spare tunnel

Until 2026-12-14 each tool ran inside its own Gluetun container, and a move reconnected that tunnel: the tool reached nothing until the new server answered. The rotate log of the three days before put that at 5.4 s for most moves, 10–35 s when the first server was in a city already taken, and once 60 s. Waiting for 10 idle seconds first didn't help a busy agent, and a tool that never went idle was moved anyway after an hour, cutting what was in flight.

Now four tunnels serve three tools, and a move first connects the spare, then changes the tool's route (see the [VPN guide](../guides/vpn.md#the-tools-move)). Tested on pollux on 2026-12-14 in a separate compose project, with one request every 0.25 s through the tool, each with its own DNS lookup and TLS connection:

| | Requests | Failed |
|---|---|---|
| Reconnect the tunnel in use (the old move) | 10 | 5, over 17 s |
| Switch to the spare | 97 | 0 |
| Reconnect the old tunnel, now the spare | 62 | 0 |

A 6 MB download (60 s at 100 KB/s) that started before the switch finished whole on the old tunnel, and so did a longer one under `host/vpn.py rotate` itself. Stopping the tunnel in use failed requests rather than sending them home: the home address never appeared. Gluetun keeps its forwarding rules (`gateway/gluetun-router-rules.txt`) across its own reconnects.

NordVPN took at most five connections at once from the one key: with seven, two never connected until two others stopped. A tunnel that reconnects while all five are in use is refused by server after server for about five minutes (290 s in one test, against 11 s with one free), so the lab uses four and leaves one free.

## Record the next decision

Keep the choice and its reason here. Link to a dated test with the box, model, engine version, settings, task, result and known limitations. Put current instructions in the relevant guide and keep proposed tests in [experiments](experiments.md).
