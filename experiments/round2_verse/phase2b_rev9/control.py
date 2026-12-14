"""Bind the established CPU launcher and scoped key handoff to Rev9."""
from ..phase2b_rev8_relaunch import control
from .admission import authorize_provider
from .common import NAME, PUBLIC, WORK


def bind():
    control.NAME = NAME
    control.PUBLIC = PUBLIC
    control.WORK = WORK
    control.authorize_provider = authorize_provider
    return control


if __name__ == '__main__':
    bind().main()
