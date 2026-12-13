DEFAULT_MATERIAL = "/Engine/EngineMaterials/DefaultMaterial.DefaultMaterial"
EMPTY_INTERFACES = ("", "None")


def _is_unbound(interface):
    if interface is None:
        return True
    text = interface.strip()
    if "'" in text:
        kind, _, path = text.partition("'")
        if kind not in {"Material", "MaterialInstanceConstant", "MaterialInterface"} or not path.endswith("'"):
            raise ValueError("expected a material reference")
        text = path[:-1]
    if text in EMPTY_INTERFACES or text == DEFAULT_MATERIAL:
        return True
    if not text.startswith("/") or "." not in text.rsplit("/", 1)[-1]:
        raise ValueError("expected a material object path")
    return False


def check_materials(record):
    if not isinstance(record, dict) or record.get("property") != "Materials":
        raise ValueError("malformed record: property must be 'Materials'")
    target = record.get("target")
    if not isinstance(target, dict) or not isinstance(target.get("path"), str) or not target["path"].startswith("/"):
        raise ValueError("malformed record: target.path must be a string")
    value = record.get("value")
    if not isinstance(value, list) or not value:
        raise ValueError("malformed record: value must be a nonempty list")
    unbound, seen, duplicates = [], {}, set()
    for index, slot in enumerate(value):
        if not isinstance(slot, dict):
            raise ValueError("malformed slot at index %d" % index)
        name = slot.get("materialSlotName")
        interface = slot.get("materialInterface")
        if not isinstance(name, str):
            raise ValueError("malformed materialSlotName at index %d" % index)
        if interface is not None and not isinstance(interface, str):
            raise ValueError("malformed materialInterface at index %d" % index)
        key = name.casefold()
        if key in seen:
            duplicates.add(seen[key])
        else:
            seen[key] = name
        if _is_unbound(interface):
            unbound.append(index)
    return {
        "status": "MISMATCH" if unbound else "MATCH",
        "slots": len(value),
        "unbound": unbound,
        "duplicateNames": sorted(duplicates, key=str.casefold),
    }
