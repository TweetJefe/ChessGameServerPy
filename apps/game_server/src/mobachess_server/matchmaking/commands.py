from typing import Literal

from ..connection.protocol import StrictModel


class QueueJoin(StrictModel):
    mode: Literal["MOBA"] = "MOBA"
