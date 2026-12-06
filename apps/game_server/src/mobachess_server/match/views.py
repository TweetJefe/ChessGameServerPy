from dataclasses import dataclass

from mobachess_core.state.models import Side


@dataclass(frozen=True)
class ViewerContext:
    player_id: str
    side: Side
