from engine import launch as _launch
from cocbot.coc import GAME as _GAME

_launch.reserve_first_install(_GAME)
_launch.offer(_GAME)
