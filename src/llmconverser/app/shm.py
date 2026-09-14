import struct
import time
from enum import Enum
from multiprocessing import shared_memory

from loguru import logger
from pydantic import BaseModel

from llmconverser.app.utils import (
    _extract_fmt_and_values,
    calculate_model_bytes,
)


class _SequenceType(Enum):
    IDLE = 0  # nothing happens on the memory
    WRITING = 1  # we are currently writing
    FINISHED = 2  # we finished writing
    READ = 3  # by the other side


class SHMWrapper:
    def __init__(
        self,
        name: str,
        model: BaseModel,
        max_elements: int = 16,
        default_str_bytes: int = 32,
        static: bool = True,
    ):
        self.name = name
        self.model = model
        # sequence: int = 4 bytes, shutdown: int = 4 bytes,
        self.shm = shared_memory.SharedMemory(
            name=name,
            create=True,
            size=2 * 4
            + calculate_model_bytes(
                model,
                max_elements=max_elements,
                default_str_bytes=default_str_bytes,
                static=static,
            ),
        )
        self.max_elements = max_elements
        self.default_str_bytes = default_str_bytes
        logger.debug(f"Initialized SHM: {name}")

        self._sequence = _SequenceType.IDLE

    def write(self, model: BaseModel):
        """Write information inside model to SHM.

        Automatically calculates the field types to low level fmt based on the
        given model.
        """
        offset = 8
        fmt_body, values = _extract_fmt_and_values(
            model, model.__class__, self.max_elements, self.default_str_bytes
        )
        fmt = f"={fmt_body}"

        required_size = struct.calcsize(fmt)
        if len(self.shm.buf) < offset + required_size:
            raise ValueError(
                f"SharedMemory buffer ({len(self.shm.buf)} bytes) is too small "
                f"for model layout ({offset + required_size} bytes required)."
            )

        # Make _sequence WRITING to indicate write in progress
        self._sequence = _SequenceType.WRITING
        struct.pack_into("=I", self.shm.buf, 0, self._sequence.value)

        # Send the payload
        struct.pack_into(fmt, self.shm.buf, offset, *values)

        # Make _sequence FINISHED to indicate write is finalized
        self._sequence = _SequenceType.FINISHED
        struct.pack_into("=I", self.shm.buf, 0, self._sequence.value)

    def is_read(self) -> bool:
        """Return True if the send message is read correctly, else False.
        If the message is read correctly, also update the status to IDLE."""
        condition = struct.unpack_from("=I", self.shm.buf, 0)[0]
        if condition == _SequenceType.READ.value:
            self._sequence = _SequenceType.IDLE
            struct.pack_into("=I", self.shm.buf, 0, self._sequence.value)
            return True
        return False

    def wait_till_read(self, delay: float = 0.1):
        read = False
        while not read:
            time.sleep(delay)
            read = self.is_read()

    def cleanup(self):
        """We assume the first 4 bytes are `int sequence`, second 4 bytes are the
        `int shutdown` variable for every struct/model.
        """
        logger.debug(f"Cleaning up SHM: {self.name}")
        struct.pack_into("=I", self.shm.buf, 4, 1)
        time.sleep(0.05)
        self.shm.close()
        self.shm.unlink()
