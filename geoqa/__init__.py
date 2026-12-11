def classFactory(iface):
    from .plugin import GeoQAPlugin
    return GeoQAPlugin(iface)
