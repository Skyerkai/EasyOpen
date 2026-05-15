HIDDEN_EXACT_NAMES = {
    "__pycache__",
    ".open_localmanager",
    ".openlocalmanager",
    "desktop.ini",
    "thumbs.db",
    "project_meta.json",
    "project meta.json",
    "resource_metadata.json",
    "config.json",
}

HIDDEN_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".tmp",
    ".temp",
    ".bak",
    ".swp",
}


def is_hidden_resource_name(name: str) -> bool:
    if not name:
        return False
    lowered = name.lower()
    return (
        lowered.startswith('.')
        or lowered.startswith('_')
        or lowered in HIDDEN_EXACT_NAMES
        or any(lowered.endswith(suffix) for suffix in HIDDEN_SUFFIXES)
    )
