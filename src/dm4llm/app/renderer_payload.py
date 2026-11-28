import struct
from dataclasses import dataclass

from dm4llm.app.shm import SHMSerializable
from dm4llm.models.world import Map

MAX_ROOMS = 16
MAX_ITEMS_PER_ROOM = 16
SHM_STRING_BYTES = 32

_ACTOR_STRUCT = struct.Struct("=32s4i32si")
_ROOM_STRUCT = struct.Struct(
    "=32s9i" + "32s2i" * MAX_ITEMS_PER_ROOM
)
_ROOM_COUNT_STRUCT = struct.Struct("=i")
_MAP_PAYLOAD_SIZE = _ROOM_COUNT_STRUCT.size + _ROOM_STRUCT.size * MAX_ROOMS

ItemSignature = tuple[str, tuple[int, int] | None]
MapItemSignature = tuple[
    tuple[tuple[int, int], tuple[ItemSignature, ...]], ...
]


def _fixed_string(value: str) -> bytes:
    return value.encode("utf-8")[:SHM_STRING_BYTES]


@dataclass(frozen=True)
class ActorState(SHMSerializable):
    name: str
    room_loc: tuple[int, int]
    grid_loc: tuple[int, int]
    is_active: bool = False
    animation_id: str = "idle"

    def as_shm_payload(self) -> bytes:
        return _ACTOR_STRUCT.pack(
            _fixed_string(self.name),
            *self.room_loc,
            *self.grid_loc,
            _fixed_string(self.animation_id),
            int(self.is_active),
        )


@dataclass(frozen=True)
class MapState(SHMSerializable):
    map: Map

    def item_signature(self) -> MapItemSignature:
        return tuple(
            (
                coord,
                tuple((item.id, item.location) for item in room.includes),
            )
            for coord, room in self.map.rooms.items()
        )

    def as_shm_payload(self) -> bytes:
        rooms = list(self.map.rooms.items())
        if len(rooms) > MAX_ROOMS:
            raise ValueError(
                f"Renderer supports at most {MAX_ROOMS} rooms; "
                f"map has {len(rooms)}."
            )

        layout = self.map.layout
        payload = bytearray(_MAP_PAYLOAD_SIZE)
        _ROOM_COUNT_STRUCT.pack_into(payload, 0, len(rooms))
        for index, (coord, room) in enumerate(rooms):
            if len(room.includes) > MAX_ITEMS_PER_ROOM:
                raise ValueError(
                    f"Renderer supports at most {MAX_ITEMS_PER_ROOM} items "
                    f"in {room.id}; room has {len(room.includes)}."
                )

            x, y, width, height = layout[coord]
            values = [
                _fixed_string(room.id),
                x,
                y,
                width,
                height,
                *room.doors,
                len(room.includes),
            ]
            for item in room.includes:
                item_x, item_y = (
                    item.location
                    if item.location is not None
                    else (width // 2, height // 2)
                )
                values.extend((_fixed_string(item.id), item_x, item_y))
            for _ in range(MAX_ITEMS_PER_ROOM - len(room.includes)):
                values.extend((b"", 0, 0))

            _ROOM_STRUCT.pack_into(
                payload,
                _ROOM_COUNT_STRUCT.size + index * _ROOM_STRUCT.size,
                *values,
            )

        return bytes(payload)
