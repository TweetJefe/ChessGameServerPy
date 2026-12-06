"""Default implemented hero registry."""

from mobachess_core.hero.ares.definition import DEFINITION as ARES
from mobachess_core.hero.bolotnik.definition import DEFINITION as BOLOTNIK
from mobachess_core.hero.bountycrow.definition import DEFINITION as CROW
from mobachess_core.hero.chronomlin.definition import DEFINITION as CHRONOMLIN
from mobachess_core.hero.clownganger.definition import DEFINITION as CLOWN
from mobachess_core.hero.clownganger.definition import ILLUSION_DEFINITION
from mobachess_core.hero.ebisu.definition import DEFINITION
from mobachess_core.hero.faun.definition import DEFINITION as FAUN
from mobachess_core.hero.ginseng.definition import DEFINITION as GINSENG
from mobachess_core.hero.izba.definition import BABA_YAGA
from mobachess_core.hero.izba.definition import DEFINITION as IZBA
from mobachess_core.hero.kikimora.definition import DEFINITION as KIKIMORA
from mobachess_core.hero.leshy.definition import DEFINITION as LESHY
from mobachess_core.hero.lumeshard.definition import DEFINITION as LUMESHARD
from mobachess_core.hero.moleminer.definition import DEFINITION as MOLEMINER
from mobachess_core.hero.phoenix.definition import DEFINITION as PHOENIX
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.shiva.definition import DEFINITION as SHIVA
from mobachess_core.hero.strix.definition import DEFINITION as STRIX
from mobachess_core.hero.sunwukong.definition import DEFINITION as WUKONG
from mobachess_core.hero.supernova.definition import DEFINITION as SUPERNOVA
from mobachess_core.hero.zeus.definition import DEFINITION as ZEUS


def default_registry() -> HeroRegistry:
    return HeroRegistry(
        (
            DEFINITION,
            LUMESHARD,
            CROW,
            ARES,
            ZEUS,
            CHRONOMLIN,
            KIKIMORA,
            FAUN,
            BOLOTNIK,
            MOLEMINER,
            IZBA,
            BABA_YAGA,
            LESHY,
            PHOENIX,
            SUPERNOVA,
            GINSENG,
            STRIX,
            SHIVA,
            WUKONG,
            CLOWN,
            ILLUSION_DEFINITION,
        )
    )
