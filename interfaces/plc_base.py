from abc import ABC, abstractmethod


class PLCBase(ABC):
    """Interface abstrata para comunicação com CLP.

    Permite trocar o mock por uma implementação Modbus real sem
    alterar o AbortController.
    """

    @abstractmethod
    def connect(self) -> bool: ...

    @abstractmethod
    def disconnect(self) -> None: ...

    @abstractmethod
    def is_connected(self) -> bool: ...

    @abstractmethod
    def read_coil(self, address: int) -> bool: ...

    @abstractmethod
    def write_coil(self, address: int, value: bool) -> bool: ...

    @abstractmethod
    def read_register(self, address: int) -> int: ...

    @abstractmethod
    def write_register(self, address: int, value: int) -> bool: ...
