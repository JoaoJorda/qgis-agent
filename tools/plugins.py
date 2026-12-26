"""Plugins do repositório oficial (1 tool): buscar e instalar. Instalar pede confirmação."""
from .registry import tool


def _installer():
    try:
        import pyplugin_installer
        from pyplugin_installer.installer_data import plugins, repositories
    except ImportError:
        raise RuntimeError("Gerenciador de complementos indisponível (rode dentro do QGIS Desktop).")
    inst = pyplugin_installer.instance()
    if not plugins.all():
        repositories.load()
        inst.fetchAvailablePlugins(False)
    return inst, plugins


def _confirm(action, query="", key=""):
    if action != "install":
        return ""  # busca não precisa de confirmação
    _, plugins = _installer()
    p = plugins.all().get(key)
    if p is None:
        raise ValueError(f"Plugin '{key}' não encontrado. Use action='search' antes.")
    return (f"Instalar o plugin <b>{p.get('name')}</b> ({p.get('version_available')}) do repositório oficial?<br>"
            f"{p.get('description', '')}<br><br>Plugins de terceiros rodam código no seu computador.")


@tool(
    "manage_plugins",
    "Busca plugins no repositório oficial do QGIS (action='search', por palavra-chave, de preferência em inglês: "
    "'terrace', 'contour', 'hydrology') e instala um (action='install', pelo key que a busca devolve). "
    "Mostre as opções ao usuário antes de instalar.",
    {"action": {"type": "string", "enum": ["search", "install"]},
     "query": {"type": "string", "description": "search: palavras-chave"},
     "key": {"type": "string", "description": "install: id do plugin (campo 'key' da busca)"}},
    ["action"],
    confirm=_confirm,
)
def manage_plugins(action, query="", key=""):
    inst, plugins = _installer()
    if action == "search":
        words = [w.lower() for w in query.split() if w]
        found = []
        for k, p in plugins.all().items():
            hay = " ".join(str(p.get(f, "")) for f in ("name", "description", "about", "tags")).lower()
            score = sum(1 for w in words if w in hay)
            if score:
                found.append((-score, k, p))
        found.sort(key=lambda t: (t[0], t[1]))
        return {"resultados": [{"key": k, "nome": p.get("name"), "descricao": str(p.get("description", ""))[:200],
                                "instalado": p.get("installed", False), "experimental": p.get("experimental", False),
                                "versao": p.get("version_available")} for _, k, p in found[:10]]}
    if action == "install":
        inst.installPlugin(key, quiet=True)
        p = plugins.all().get(key, {})
        return {"instalado": bool(p.get("installed")), "plugin": p.get("name", key),
                "observacao": "Se não aparecer no menu, reinicie o QGIS."}
    raise ValueError("action: 'search' ou 'install'.")
