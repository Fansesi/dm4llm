import struct
import time
from abc import ABC, abstractmethod
from enum import Enum
from multiprocessing import shared_memory

from loguru import logger


class _SequenceType(Enum):
    IDLE = 0  # nothing happens on the memory
    WRITING = 1  # we are currently writing
    FINISHED = 2  # we finished writing
    READ = 3  # by the other side


class SHMSerializable(ABC):
    @abstractmethod
    def as_shm_payload(self) -> bytes:
        """Return bytes matching the corresponding C struct layout."""
        raise NotImplementedError


class SHMWrapper:
    def __init__(
        self,
        name: str,
        payload: SHMSerializable,
    ):
        self.name = name
        self.payload_type = type(payload)
        self.payload_size = len(payload.as_shm_payload())
        # sequence: int = 4 bytes, shutdown: int = 4 bytes,
        self.shm = shared_memory.SharedMemory(
            name=name,
            create=True,
            size=2 * 4 + self.payload_size,
        )
        logger.debug(f"Initialized SHM: {name}")

        self._sequence = _SequenceType.IDLE

    def write(self, payload: SHMSerializable):
        """Write a fixed-layout payload into shared memory."""
        if type(payload) is not self.payload_type:
            raise TypeError(
                f"{self.name} expects {self.payload_type.__name__}, "
                f"not {type(payload).__name__}."
            )

        data = payload.as_shm_payload()
        offset = 8
        if len(data) != self.payload_size:
            raise ValueError(
                f"{self.name} payload changed size from {self.payload_size} "
                f"to {len(data)} bytes."
            )

        # Make _sequence WRITING to indicate write in progress
        self._sequence = _SequenceType.WRITING
        struct.pack_into("=I", self.shm.buf, 0, self._sequence.value)

        # Send the payload
        self.shm.buf[offset : offset + self.payload_size] = data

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
