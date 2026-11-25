"""BrewScribe's local data core and optional CraftBeerPi registration."""

__version__ = "0.1.0.dev60"


def setup(cbpi):
    from .cbpi_extension import BrewScribeExtension

    cbpi.plugin.register("BrewScribe", BrewScribeExtension)
