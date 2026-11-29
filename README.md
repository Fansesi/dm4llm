<div align="center">

# dm4llm

<h3>Dungeon master for local LLM actors to play in specialized worlds via custom tools</h3>

<p>
    <a href="https://img.shields.io/badge/python-3.12+-blue.svg"><img alt="Python" src="https://img.shields.io/badge/python-3.12+-blue.svg"></a>
    <a href="https://img.shields.io/badge/code%20style-ruff-000000.svg"><img alt="Ruff" src="https://img.shields.io/badge/code%20style-ruff-000000.svg"></a>
    <a href="https://img.shields.io/github/license/Fansesi/dm4llm"><img alt="License" src="https://img.shields.io/github/license/Fansesi/dm4llm.svg?color=red"></a>
</p>

</div>

LLMs have great tool usage capability. I like putting them inside experiment 
environments, test and observe their behaviors. This repo provides the core 
structure for handling such experiments alongside an example map, scenarios and
characters.

Also, in short term, we will be seeing small language models (SLMs) used in 
video games as NPCs. Using this core, I plan to create a game where the player 
can control/order SLMs to do *stuff* (e.g. see Black&White (2001) for a online-RL
based approach on controlling AI). Game design requires careful thinking and 
knowing what the tools can and can not accomplish.

## Features
- `openai` compatible LLM inference server for actor inference.
- Custom tool manager for easy tool registration.
- `Condition`, `Todo`, D&D-based `Skills` systems. Optionally survival elements 
like health, food or sleep.
- Raylib (direct C library not python bindings) based visualizer for the actors 
and map that communicates with the Python runtime over shared memory.

## Installation
I'm using llama-cpp for the local inference. You can install it by following 
[here](https://github.com/ggml-org/llama.cpp/blob/master/docs/install.md). If 
you use `pacman` as your package manager you can just run:

```bash
pacman -S llama.cpp-vulkan  # see the corresponding aur packages for cuda, hip etc. versions
```

Until I put `dm4llm` to pip registry, install the repo:
```bash
uv add git+https://www.github.com/Fansesi/dm4llm
```

You can build the visualizer with:
```bash
make debug  # will create a binary at ./bin/app
```

Compilation requires Raylib. I'll have a proper `cmake` setup for the 
installation of the visualizer, until then, please link Raylib while building 
(e.g. I have a system-wide Raylib installation governed by `pacman`.)

## Usage
To start the server, I am using the following:
```bash
llama-server -hf ggml-org/gemma-4-E4B-it-GGUF:Q4_0 -np 2 --no-mmproj -lv 3
```

Gemma 4 with 4-bit quantization works wonderful for rather short scenarios. It 
can call tools effectively, has good instruction following.`-np 2` allows two 
actors to be present in the game/simulation. `--no-mmproj` because we don't 
support multimodality. `-lv 3` is logging level.

You can view and edit the scenario (the map it runs on via `map_path`, the
actors, their system prompts, starting rooms and the todos they are given) in
`data/scenario/scenario.json`. Regenerate the example file from the demo
definitions with:
```bash
uv run python test/gen_scenario.py
```

Map items may define an optional `location: [x, y]` in their room's `includes`
list. These are fine-grid cell offsets from the room's bottom-left corner; items
without a location share a marker at the room center.

Actors start inside a room's fine grid (the room center unless the scenario sets
`cell: [x, y]`). Movement is cell-based by default:

- `move_to(x, y, room_id=None)` moves up to the actor's `max_steps` (default 3)
  per turn. `x`/`y` use the same bottom-left-relative coordinates as item
  locations.
- To leave a room, call `move_to(room_id="<neighbour>")` without `x`/`y`: the
  destination becomes that room's door entry cell, so an actor never has to know
  the neighbour's grid. Moving into a different room always routes through the
  door joining the two rooms; walls are impassable. Only directly connected
  neighbouring rooms can be targeted.
- An actor can interact with an item from the item's own cell or any of its
  eight neighbouring cells (orthogonal or diagonal). Items two cells away are
  out of reach.
- `give_item`, `pickpocket` and `steal` likewise require both actors to be in
  the same or immediately adjacent cells.
- Players may set `max_steps` per actor in the scenario.

Then, just run:
```bash
uv run dm4llm -s data/scenario/scenario.json
```

Use the legacy room-only movement with:
```bash
uv run dm4llm -s data/scenario/scenario.json --no-grid-movement
```

C renderer is a subprocess called from the python interpreter. You can also test
if it with:
```bash
uv run test/render_map.py
```

## Statistics

Ultimately, I would like to create a fully featured gameplay. I plan to use 
Raylib's new CPU renderer `rlsw`, so that GPUs handle inference. I hope it will
make the game playable locally.

With my system, I get the following statistics in inference:
```
Slots and KV Cache: n_slots = 2, n_ctx_slot = 115968, kv_unified = 'false
TOK/s: 60 tok/s
FPS: 60 fps on simple 3D rendering.
```

<details>
<summary>My system information</summary>
CPU: 13th Gen Intel i7-13650HX (20) @ 4.700GHz
GPU: NVIDIA GeForce RTX 4070 Max-Q / Mobile (8GB VRAM)
Memory: 15600MiB
</details>

Once I get a full working game, I'll update the statistics properly.

## TODOs
- [ ] Make the actors play hide and seek.
- [ ] Transform 3D look into 2D (potentially pixel art) look.
- [ ] Work on survival system.
- [ ] Find gameplay ideas to integrate the current structural generation 
pipeline (via json schemas).
