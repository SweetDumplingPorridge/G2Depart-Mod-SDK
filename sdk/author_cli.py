"""Authoring commands for declarations, packages and verified Cooked builds."""

import argparse
import hashlib
import json
import stat
import subprocess
import sys
from pathlib import Path

from .asset_namespace import asset_namespace
from .author_doctor import TARGET_GAME_VERSION, VERIFIED_BUILD_GAME_VERSION, main as author_doctor_main
from .content_lock import ContentID
from .platform_sdk import SdkError, load_descriptor
from .runtime import EXTENSION as RUNTIME_EXTENSION, component_declarations, validate_world_state_detail

MAX_BYTES = 1024 * 1024
SOURCE_NAME = "g2mod.source.json"
DRAFT_TARGET = {"gameId": "g2depart", "gameVersion": ">=1.0.52 <1.0.53",
                "engineVersion": "4.27", "pakVersion": "V11"}
SOURCE_KEYS = frozenset((
    "sourceVersion", "id", "name", "version", "target", "registrations",
    "description", "authors", "license", "dependencies",
    "incompatibilities", "loadAfter", "loadBefore", "extensions"))
FORBIDDEN_KEYS = frozenset((
    "artifact", "descriptorVersion", "executable", "entrypoint",
    "patches"))


class Failure(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Failure("usage", message)


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def emit(command, ok, **extra):
    document = {"ok": ok, "command": command,
                "status": "OFFLINE", "runtime": "NOT_RUN"}
    document.update(extra)
    sys.stdout.buffer.write((dumps(document) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def fail(command, code, message):
    error = {"code": code, "message": message}
    emit(command, False, error=error, errors=[error])
    return 2


def reject_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Failure("duplicate_json_key", "duplicate JSON key: %s" % key)
        result[key] = value
    return result


def reject_constant(name):
    raise Failure("invalid_json", "non-finite number is not allowed: %s" % name)


def parse_source(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Failure("invalid_utf8", "input is not valid UTF-8: %s" % exc.reason)
    try:
        source = json.loads(text, object_pairs_hook=reject_duplicates,
                            parse_constant=reject_constant)
    except Failure:
        raise
    except (ValueError, RecursionError) as exc:
        raise Failure("invalid_json", "invalid JSON: %s" % exc)
    if not isinstance(source, dict):
        raise Failure("invalid_source", "source must be a JSON object")
    try:
        dumps(source).encode("utf-8")
    except (ValueError, RecursionError) as exc:
        raise Failure("invalid_json", str(exc)) from exc
    return source


def read_bytes(path, limit=MAX_BYTES):
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError as exc:
        raise Failure("read_error",
                      "cannot read source: %s" % (exc.strerror or "error"))
    if len(data) > limit:
        raise Failure("input_too_large", "input exceeds %d MiB" % (limit // 1048576))
    return data


def source_path(path):
    if not path:
        raise Failure("invalid_path", "PATH is required")
    candidate = Path(path)
    if candidate.is_dir():
        return candidate / SOURCE_NAME
    if candidate.name != SOURCE_NAME:
        raise Failure("invalid_path",
                      "PATH must be a project directory or %s" % SOURCE_NAME)
    return candidate


def registration_ids(registrations, descriptor):
    ids = []
    seen = set()
    for index, entry in enumerate(registrations):
        where = "registrations[%d]" % index
        if not isinstance(entry, dict) or set(entry) != {"id", "kind", "detail"}:
            raise Failure("invalid_registration",
                          "%s must contain exactly id, kind and detail" % where)
        detail = entry["detail"]
        content_id = entry["id"]
        kind = entry["kind"]
        if not isinstance(detail, dict):
            raise Failure("registration_detail", "%s.detail must be an object" % where)
        if (not isinstance(content_id, str) or not content_id
                or not isinstance(kind, str) or not kind):
            raise Failure("invalid_registration",
                          "%s.id and .kind must be non-empty strings" % where)
        if content_id in seen:
            raise Failure("duplicate_registration",
                          "duplicate registration: %s" % content_id)
        seen.add(content_id)
        try:
            parsed = ContentID.parse(content_id, owner=descriptor.mod_id)
        except ValueError as exc:
            raise Failure("registration_owner",
                          "%s is not owned by this mod: %s" % (where, exc))
        if parsed.kind != kind:
            raise Failure("registration_kind",
                          "%s.kind does not match the typed id" % where)
        if parsed.kind == "daily-quest":
            from .daily_quest_data_adapter import validate_daily_quest_detail
            try:
                validate_daily_quest_detail(detail)
            except ValueError as exc:
                raise Failure("invalid_daily_quest", "%s: %s" % (where, exc)) from exc
        if parsed.kind == "world-state":
            try:
                validate_world_state_detail(descriptor.mod_id, detail)
            except ValueError as exc:
                raise Failure("invalid_world_state", "%s: %s" % (where, exc)) from exc
        if parsed.kind == "weapon" and "baseStats" in detail:
            from .weapon_data_adapter import weapon_stat_overrides
            try:
                weapon_stat_overrides(detail["baseStats"])
            except ValueError as exc:
                raise Failure("invalid_weapon_stats", "%s: %s" % (where, exc)) from exc
        if parsed.kind in ("talent", "talent-tree") and "unlock" in detail:
            from .talent_unlocks import validate_unlock
            try:
                validate_unlock(detail["unlock"])
            except ValueError as exc:
                raise Failure("invalid_talent_unlock", "%s: %s" % (where, exc)) from exc
        ids.append(content_id)
    return ids


def validate_source(source, data):
    for key in source:
        if key in FORBIDDEN_KEYS:
            raise Failure("forbidden_field", "field is not allowed: %s" % key)
        if key not in SOURCE_KEYS:
            raise Failure("unknown_field", "unknown field: %s" % key)
    if "extensions" in source and (not isinstance(source["extensions"], dict)
                                    or set(source["extensions"]) != {RUNTIME_EXTENSION}):
        raise Failure("forbidden_field", "author extensions only accept g2runtime")
    version = source.get("sourceVersion")
    if type(version) is not int or version != 1:
        raise Failure("invalid_source_version", "sourceVersion must be integer 1")
    registrations = source.get("registrations")
    if not isinstance(registrations, list):
        raise Failure("invalid_registrations", "registrations must be an array")
    descriptor_input = {key: value for key, value in source.items()
                        if key not in ("sourceVersion", "registrations")}
    descriptor_input["descriptorVersion"] = 1
    descriptor_input["artifact"] = {"sha256": hashlib.sha256(data).hexdigest()}
    try:
        descriptor = load_descriptor(descriptor_input)
    except SdkError as exc:
        raise Failure("invalid_source", "descriptor rejected: %s" % exc)
    try:
        component_declarations(descriptor)
    except ValueError as exc:
        raise Failure("invalid_runtime", str(exc)) from exc
    return descriptor, registration_ids(registrations, descriptor)


def ensure_parent(target):
    parent = target.parent
    if not parent.is_dir():
        raise Failure("invalid_parent", "parent directory must already exist")
    for candidate in [parent] + list(parent.parents):
        info = candidate.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise Failure("invalid_parent",
                          "parent directory must not be a symbolic link")
        flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        if getattr(info, "st_file_attributes", 0) & flag:
            raise Failure("invalid_parent",
                          "parent directory must not be a reparse point")


def new_root(path):
    if not isinstance(path, str) or not path:
        raise Failure("invalid_path", "PATH is required")
    if ".." in Path(path).parts:
        raise Failure("path_traversal", "PATH must not contain '..'")
    target = Path(path)
    if target.parent == target:
        raise Failure("invalid_path", "PATH must not be a filesystem root")
    if target.exists() or target.is_symlink():
        raise Failure("path_exists", "PATH already exists")
    ensure_parent(target)
    return target


def cmd_init(path, mod_id, name, game_version=TARGET_GAME_VERSION):
    if not isinstance(name, str) or not name.strip():
        raise Failure("invalid_name", "--name is required")
    target = dict(DRAFT_TARGET)
    if game_version == TARGET_GAME_VERSION:
        target["gameVersion"] = f"=={TARGET_GAME_VERSION}"
    draft = {"sourceVersion": 1, "id": mod_id, "name": name, "version": "0.1.0",
             "target": target, "registrations": []}
    data = (dumps(draft) + "\n").encode("utf-8")
    descriptor, ids = validate_source(parse_source(data), data)
    target = new_root(path)
    try:
        target.mkdir()
    except OSError as exc:
        raise Failure("create_error",
                      "cannot create directory: %s" % (exc.strerror or "error"))
    destination = target / SOURCE_NAME
    try:
        with destination.open("xb") as handle:
            handle.write(data)
    except OSError as exc:
        raise Failure("create_error",
                      "cannot create %s: %s" % (SOURCE_NAME, exc.strerror or "error"))
    emit("init", True, path=path, file=SOURCE_NAME, created=True, wrote=True,
         modId=descriptor.mod_id, registrations=ids, registrationCount=len(ids),
         assets=asset_namespace(descriptor.mod_id))
    return 0


def cmd_validate(path):
    data = read_bytes(source_path(path))
    source = parse_source(data)
    descriptor, ids = validate_source(source, data)
    emit("validate", True, path=path, file=SOURCE_NAME, wrote=False,
         modId=descriptor.mod_id, registrations=ids, registrationCount=len(ids),
         assets=asset_namespace(descriptor.mod_id))
    return 0


def build_parser():
    parser = Parser(prog="sdk.author_cli")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("doctor", help="check the game, engine, and authoring tools")
    materials = subparsers.add_parser("check-materials", help="check material slot bindings from a Materials readback")
    materials.add_argument("path", type=Path)
    loop = subparsers.add_parser("check-loop", help="compare joint directions at a loop seam")
    loop.add_argument("path", type=Path)
    loop.add_argument("--max-gap-degrees", type=float, default=10.0)
    bounds = subparsers.add_parser("check-import", help="compare a skeletal mesh import with its expected height")
    bounds.add_argument("path", type=Path)
    bounds.add_argument("--height-cm", type=float, required=True)
    bounds.add_argument("--tolerance", type=float, default=0.15)
    animation = subparsers.add_parser("check-animation", help="inspect a native AnimBlueprint JSON request offline")
    animation.add_argument("path", type=Path)
    animation.add_argument("--readback", nargs=2, type=Path, metavar=("ANIM", "GRAPH"),
                           help="compare native AnimBlueprint and EventGraph inspection data")
    animation.add_argument("--strict", action="store_true", help="return exit code 2 on unresolved warnings")
    init_parser = subparsers.add_parser("init")
    init_parser.add_argument("path")
    init_parser.add_argument("--id", required=True)
    init_parser.add_argument("--name", required=True)
    init_parser.add_argument("--game-version", choices=(TARGET_GAME_VERSION, VERIFIED_BUILD_GAME_VERSION),
                             default=TARGET_GAME_VERSION)
    validate_parser = subparsers.add_parser("validate")
    validate_parser.add_argument("path")
    package_parser = subparsers.add_parser("package", help="package author assets or SDK declarations")
    package_parser.add_argument("path")
    payload = package_parser.add_mutually_exclusive_group(required=True)
    payload.add_argument("--pak")
    payload.add_argument("--declarations-only", action="store_true")
    package_parser.add_argument("--output", required=True)
    package_parser.add_argument("--repak")
    build = subparsers.add_parser("build", help="compile daily declaration packages into one verified Pak")
    build.add_argument("packages", nargs="+")
    build.add_argument("--stock-pak", required=True)
    build.add_argument("--repak", required=True)
    build.add_argument("--uassetgui", required=True)
    build.add_argument("--output", required=True)
    build.add_argument("--previous-lock")
    trees = subparsers.add_parser("build-talents", help="fuse independent talent tree declaration packages")
    trees.add_argument("packages", nargs="+")
    for option in ("stock-pak", "runtime-pak", "repak", "uassetgui", "output"):
        trees.add_argument("--" + option, required=True)
    trees.add_argument("--previous-lock")
    trees.add_argument("--entry-shortcut", action="store_true",
                       help="add a shortcut to independent trees in the original skill-page header")
    equipment = subparsers.add_parser("build-equipment", help="compile stock-derived equipment declaration packages")
    equipment.add_argument("packages", nargs="+")
    for option in ("stock-pak", "repak", "uassetgui", "output"):
        equipment.add_argument("--" + option, required=True)
    equipment.add_argument("--previous-lock")
    mixed = subparsers.add_parser("build-mixed", help="compile mixed SDK declarations from the stock game")
    mixed.add_argument("packages", nargs="+")
    for option in ("stock-pak", "repak", "uassetgui", "output"):
        mixed.add_argument("--" + option, required=True)
    mixed.add_argument("--previous-lock")
    mixed.add_argument("--official-patch-pak", help="official G2Depart 1.0.54 overlay (also detected next to the stock Pak)")
    mixed.add_argument("--unrealpak", help="UE4.27.2 UnrealPak executable for the official overlay")
    mixed.add_argument("--stock-cache", help="reuse verified stock-toolchain decodes in a separate directory")
    mixed.add_argument("--save-infrastructure", action="store_true",
                       help="include the managed save menu and per-world Mod Profile")
    runtime = subparsers.add_parser("build-equipment-runtime",
                                    help="fuse equipment declarations into a managed runtime candidate")
    runtime.add_argument("packages", nargs="+", help="equipment and inherited host .g2mod archives")
    for option in ("stock-pak", "host-receipt", "repak", "uassetgui", "output"):
        runtime.add_argument("--" + option, required=True)
    runtime.add_argument("--previous-lock")
    return parser


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "doctor":
        return author_doctor_main(arguments[1:])
    commands = ("init", "validate", "check-materials", "check-loop", "check-import", "check-animation", "package", "build", "build-talents",
                "build-equipment", "build-equipment-runtime", "build-mixed")
    command = arguments[0] if arguments and arguments[0] in commands else "unknown"
    try:
        parsed = build_parser().parse_args(arguments)
        if parsed.command == "check-loop":
            from .loop_check import check_loop
            record = parse_source(read_bytes(parsed.path))
            try:
                result = check_loop(record.get("samples"), max_gap_degrees=parsed.max_gap_degrees)
            except ValueError as exc:
                return fail(command, "invalid_loop", str(exc))
            matched = result["status"] == "MATCH"
            emit(command, matched, **result)
            return 0 if matched else 2
        if parsed.command in ("check-import", "check-materials"):
            from .import_bounds import inspect_import_bounds
            from .material_check import check_materials
            material = parsed.command == "check-materials"
            record = parse_source(read_bytes(parsed.path))
            try:
                if isinstance(record, dict) and isinstance(record.get("content"), list):
                    blocks = record["content"]
                    if (record.get("isError") or len(blocks) != 1 or not isinstance(blocks[0], dict)
                            or blocks[0].get("type") != "text" or not isinstance(blocks[0].get("text"), str)):
                        raise ValueError("expected a single successful property response" if material else
                                         "expected a single successful import response")
                    record = parse_source(blocks[0]["text"].encode("utf8"))
                if isinstance(record, dict) and "success" in record:
                    if record["success"] is not True:
                        raise ValueError("property read failed" if material else "import failed")
                    record = record.get("data")
                result = (check_materials(record) if material else
                          inspect_import_bounds(record, parsed.height_cm, parsed.tolerance))
            except ValueError as exc:
                return fail(command, "invalid_materials" if material else "invalid_import", str(exc))
            matched = result["status"] == "MATCH"
            emit(command, matched, **result)
            return 0 if matched else 2
        if parsed.command == "check-animation":
            request = parse_source(read_bytes(parsed.path))
            from .animcheck import check_animation
            try:
                result = check_animation(request)
                if parsed.readback:
                    from .animation_readback import verify_animation_readback
                    inspections = [parse_source(read_bytes(path, 16 * MAX_BYTES)) for path in parsed.readback]
                    result["readback"] = verify_animation_readback(request, *inspections)
            except ValueError as exc:
                return fail(command, "invalid_animation", str(exc))
            blocked = bool(parsed.strict and result["warnings"])
            if blocked:
                error = {"code": "animation_warnings", "message": "review unresolved animation warnings"}
                result.update(error=error, errors=[error])
            emit(command, not blocked, compilation="NOT_RUN", **result)
            return 2 if blocked else 0
        if parsed.command == "init":
            return cmd_init(parsed.path, parsed.id, parsed.name, parsed.game_version)
        if parsed.command == "validate":
            return cmd_validate(parsed.path)
        if parsed.command == "package":
            if not parsed.declarations_only and not parsed.repak:
                raise Failure("usage", "--repak is required for --pak")
            try:
                if parsed.declarations_only:
                    from .daily_quest_package import package_declaration_mod
                    result = package_declaration_mod(parsed.path, parsed.output)
                else:
                    from .author_package import package_owned_mod
                    result = package_owned_mod(parsed.path, parsed.pak, parsed.output, repak_path=parsed.repak)
            except (ValueError, RuntimeError) as exc:
                raise Failure("package_error", str(exc)) from exc
            emit("package", True, **{key: value for key, value in result.items() if key != "ok"})
            return 0
        if parsed.command == "build":
            from .daily_quest_build import build_daily_quest_candidate
            try:
                result = build_daily_quest_candidate(
                    parsed.packages, stock_pak=parsed.stock_pak, output=parsed.output,
                    repak_path=parsed.repak, uassetgui_path=parsed.uassetgui,
                    previous_lock=parsed.previous_lock)
            except SdkError:
                raise
            except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                raise Failure("build_error", str(exc)) from exc
            emit("build", True, **result)
            return 0
        if parsed.command == "build-mixed":
            from .mixed_build import build_mixed_candidate
            try:
                result = build_mixed_candidate(
                    parsed.packages, stock_pak=parsed.stock_pak, output=parsed.output,
                    repak_path=parsed.repak, uassetgui_path=parsed.uassetgui,
                    previous_lock=parsed.previous_lock, save_infrastructure=parsed.save_infrastructure,
                    stock_cache=parsed.stock_cache, official_patch_pak=parsed.official_patch_pak,
                    unrealpak_path=parsed.unrealpak)
            except SdkError:
                raise
            except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                raise Failure("build_error", str(exc)) from exc
            emit("build-mixed", True, **result)
            return 0
        if parsed.command == "build-talents":
            from .talent_tree_build import build_talent_tree_candidate
            try:
                result = build_talent_tree_candidate(
                    parsed.packages, stock_pak=parsed.stock_pak, runtime_pak=parsed.runtime_pak,
                    output=parsed.output, repak_path=parsed.repak, uassetgui_path=parsed.uassetgui,
                    previous_lock=parsed.previous_lock, entry_shortcut=parsed.entry_shortcut)
            except SdkError:
                raise
            except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                raise Failure("build_error", str(exc)) from exc
            emit("build-talents", True, **result)
            return 0
        if parsed.command == "build-equipment":
            from .equipment_build import build_equipment_candidate
            try:
                result = build_equipment_candidate(
                    parsed.packages, stock_pak=parsed.stock_pak, output=parsed.output,
                    repak_path=parsed.repak, uassetgui_path=parsed.uassetgui,
                    previous_lock=parsed.previous_lock)
            except SdkError:
                raise
            except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                raise Failure("build_error", str(exc)) from exc
            emit("build-equipment", True, **result)
            return 0
        if parsed.command == "build-equipment-runtime":
            from .equipment_runtime_build import build_equipment_runtime_candidate
            try:
                report = build_equipment_runtime_candidate(
                    parsed.packages, stock_pak=parsed.stock_pak, host_receipt=parsed.host_receipt,
                    output=parsed.output, repak_path=parsed.repak, uassetgui_path=parsed.uassetgui,
                    previous_lock=parsed.previous_lock)
            except SdkError:
                raise
            except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                raise Failure("build_error", str(exc)) from exc
            output = Path(parsed.output).absolute()
            emit("build-equipment-runtime", True, status="COOKED", pak=report["pak"]["path"],
                 sha256=report["pak"]["sha256"], memberCount=len(report["members"]),
                 deployable=report["deployable"], game=report["game"],
                 receipt=str(output / "receipt.json"), contentLock=str(output / "content-lock.json"))
            return 0
        raise Failure("usage", "command required: " + ", ".join(("doctor", *commands)))
    except SdkError as exc:
        error = exc.as_dict()
        emit(command, False, error=error, errors=[error])
        return 2
    except Failure as exc:
        return fail(command, exc.code, exc.message)
    except OSError as exc:
        return fail(command, "filesystem_error", str(exc))


if __name__ == "__main__":
    sys.exit(main())
