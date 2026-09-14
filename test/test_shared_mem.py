import struct
import subprocess
import time
from multiprocessing import shared_memory

from llmconverser.models.world import initialize_map

SHM_NAME = "test_game_state"
SHM_SIZE = 4096
# see https://docs.python.org/3/library/struct.html#format-characters
DYNAMIC_OFFSET = 12 + 64 * (32 + 8)


_sequence = 0


def update_actor_state(x: float, y: float):
    global _sequence

    # Step 1: Make _sequence ODD to indicate write in progress
    _sequence += 1
    struct.pack_into("=I", shm.buf, 0, _sequence)

    # Step 2: Write payload
    struct.pack_into("=ff", shm.buf, DYNAMIC_OFFSET, x, y)

    # Step 3: Make _sequence EVEN to indicate write is finalized
    _sequence += 1
    struct.pack_into("=I", shm.buf, 0, _sequence)


def cleanup():
    # Signal C renderer to close
    print("Signal C renderer to close")
    struct.pack_into("=I", shm.buf, 4, 1)
    time.sleep(0.05)
    shm.close()
    shm.unlink()


if __name__ == "__main__":
    world_map = initialize_map()

    # Allocate shared block
    shm = shared_memory.SharedMemory(name=SHM_NAME, create=True, size=SHM_SIZE)

    # Initialize sequence and shutdown
    # struct.pack_into("II", shm.buf, 0, _sequence, 0)

    # Write static room data at offset 4
    # struct layout: int room_count, followed by 64 room entries (32s 4i)
    room_count = len(world_map.rooms)
    struct.pack_into("i", shm.buf, 8, room_count)

    offset = 12
    for coord, room in world_map.rooms.items():
        name_bytes = room.id.encode("utf-8")[:31]
        struct.pack_into(
            "32s2i",
            shm.buf,
            offset,
            name_bytes,
            coord[0],
            coord[1],
        )
        offset += 32 + 8

    proc = subprocess.Popen(
        ["./bin/test_shared_mem"], stdin=subprocess.PIPE, text=True, bufsize=1
    )

    # Then, use the end of the memory array as a scratchpad
    time.sleep(0.1)
    update_actor_state(1, 2)
    time.sleep(0.1)
    update_actor_state(1, 4)
    time.sleep(0.1)
    update_actor_state(2, 4)
    time.sleep(0.1)
    update_actor_state(2, 7)
    time.sleep(0.1)

    cleanup()
