"""Migrate only the unlocks granted by the four Esencia dragons, with a recoverable journal."""
import json
import os
import re
import struct
import uuid
from pathlib import Path

CARD = Path("saves/card1/BASLUS-21678DBZT3/BASLUS-21678DBZT3")
CHARACTERS = (60, 165, 166, 167, 168, 169, 170)
CODES = (0, 6, 10, 14)
ZENI = (4, 8, 12, 17)
CATALOG_MASK = (1 << 19) - 1
UINT = 0xffffffff


def total(card):
    return sum(struct.unpack_from("<8188H", card, 8)) & 65535


def edit_card(raw, unlock):
    card = bytearray(raw)
    if len(card) != 16384 or struct.unpack_from("<II", card) != divmod(total(card), 256):
        raise ValueError("Invalid save checksum")
    for bit in CHARACTERS:
        pos = 0xc10 + bit // 8
        mask = 1 << (bit % 8)
        card[pos] = card[pos] | mask if unlock else card[pos] & ~mask
    pos = 0xc28 + 7
    card[pos] = card[pos] | 15 if unlock else card[pos] & ~15
    struct.pack_into("<II", card, 0, *divmod(total(card), 256))
    return bytes(card)


def achievement(seq, low, high, wishes, version=3):
    values = [seq, low]
    check = 0x42543341 ^ seq ^ (low * 2654435761)
    if version >= 2:
        check ^= 0x32414348 ^ (high * 2246822519)
        values.append(high)
    if version == 3:
        check ^= 0x57495348 ^ (wishes * 3266489917)
        values.append(wishes)
    return ("BT3ACH%d " % version + " ".join(map(str, values)) + " %08x\n" % (check & UINT)).encode()


def read_record(raw):
    fields = raw.split()
    version = {b"BT3ACH1": 1, b"BT3ACH2": 2, b"BT3ACH3": 3}[fields[0]]
    if len(fields) != version + 3:
        raise ValueError("Invalid achievement record")
    nums = [int(x) for x in fields[1:-1]]
    seq, low, high, wishes = (nums + [0, 0])[:4]
    if not all(0 <= n <= UINT for n in nums) or wishes > CATALOG_MASK:
        raise ValueError("Invalid achievement fields")
    check = achievement(seq, low, high, wishes, version).split()[-1]
    if int(check, 16) != int(fields[-1], 16):
        raise ValueError("Invalid achievement checksum")
    return seq, low, high, wishes


def patch_settings(raw):
    patterns = {}
    for key in (b"bulma_codes", b"bulma_rules", b"game_speed", b"content_unlock_all"):
        patterns[key] = re.compile(rb"(?m)^([ \t]*" + key + rb"[ \t]*=[ \t]*)([0-9]+)(?=[ \t]*\r?$)")
    codes = patterns[b"bulma_codes"].findall(raw)
    known = int(codes[-1][1]) if codes else 0
    for key, mask in [(b"bulma_codes", 15), (b"bulma_rules", 3), (b"content_unlock_all", 1)]:
        raw = patterns[key].sub(lambda m: m[1] + str(int(m[2]) & ~mask).encode(), raw)
    def speed(m):
        value = int(m[2])
        return m[1] + b"100" if (value == 150 and known & 2) or (value == 75 and known & 1) else m[0]
    return patterns[b"game_speed"].sub(speed, raw)


def atomic(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + "-" + uuid.uuid4().hex)
    try:
        with tmp.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def apply(data, mode, seed=None):
    import msvcrt
    data = Path(data)
    state = data / ".dragon-rewards-v1"
    state.mkdir(exist_ok=True)
    with (state / "lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            return _apply(data, state, mode, seed)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _apply(data, state, mode, seed):
    journal = state / "pending.json"
    if journal.exists():
        for name, raw in json.loads(journal.read_text()).items():
            path = data / name
            if raw is None:
                path.unlink(missing_ok=True)
            else:
                atomic(path, bytes.fromhex(raw))
        journal.unlink()
    marker = state / "wish-locks-v2.json"
    migrating = mode == "migrate"
    if migrating:
        if marker.exists() or not (data / CARD).is_file():
            return
        mode = "earn"
    if mode == "keep":
        return
    if mode not in ("all", "earn"):
        raise ValueError("Unknown dragon profile choice")
    card = data / CARD
    if seed is not None and card.exists():
        return
    before = card.read_bytes() if card.exists() else None
    if before is None and seed is None:
        raise ValueError("Existing save missing")
    plan = {card: edit_card(before if before is not None else Path(seed).read_bytes(), mode == "all")}
    if migrating or seed is not None:
        plan[marker] = json.dumps({"version": 2, "policy": "wish-only-locks-once", "initial_choice": mode}).encode()
    records = list((data / "saves").glob("achievements-[01].dat"))
    if not records and mode == "all":
        records = [data / "saves/achievements-1.dat"]
    for path in records:
        seq, low, high, wishes = read_record(path.read_bytes()) if path.exists() else (1, 0, 0, 0)
        updated = wishes | sum(1 << i for i in CODES) if mode == "all" else wishes & sum(1 << i for i in ZENI)
        if updated != wishes:
            plan[path] = achievement(seq, low, high, updated)
    settings = data / "bt3_settings.txt"
    if mode == "earn" and settings.exists():
        plan[settings] = patch_settings(settings.read_bytes())
    changes = {path: raw for path, raw in plan.items() if not path.exists() or path.read_bytes() != raw}
    if not changes:
        return
    backups = {p.relative_to(data).as_posix(): p.read_bytes().hex() if p.exists() else None for p in changes}
    backup = json.dumps(backups).encode()
    atomic(state / ("backup-" + uuid.uuid4().hex + ".json"), backup)
    atomic(journal, backup)
    try:
        for path, raw in changes.items():
            atomic(path, raw)
    except BaseException:
        for name, raw in backups.items():
            if raw is None:
                (data / name).unlink(missing_ok=True)
            else:
                atomic(data / name, bytes.fromhex(raw))
        journal.unlink()
        raise
    journal.unlink()

def installer_choice(data, mode, seed=None, app=None, explicit=False):
    import subprocess
    data = Path(data)
    receipt = data / ".dragon-rewards-v1/choice.txt"
    pending = receipt.with_name("pending.json")
    if mode == "migrate" and receipt.with_name("wish-locks-v2.json").exists() and not pending.exists():
        return
    if mode != "migrate" and receipt.exists() and not pending.exists() and (data / CARD).exists() and not explicit:
        return
    if seed is None and not (data / CARD).is_file() and not pending.exists():
        return
    if app is not None and mode != "keep" and (data / CARD).exists():
        # Another private installation may be active on the same machine.
        environment = dict(os.environ, BT3_MIGRATION_EXE=str((Path(app) / "Tenkaichi3Decomp.exe").resolve()))
        check = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "$ErrorActionPreference='Stop'; foreach($p in [Diagnostics.Process]::GetProcessesByName('Tenkaichi3Decomp'))"
            "{ if($p.MainModule.FileName -ieq $env:BT3_MIGRATION_EXE){exit 2} }"], env=environment,
            creationflags=subprocess.CREATE_NO_WINDOW)
        if check.returncode:
            raise RuntimeError("Close the game before changing dragon rewards / Cierra el juego primero.")
    apply(data, mode, seed)
    atomic(receipt, mode.encode())


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("mode", choices=("keep", "earn", "all", "migrate"))
    args = parser.parse_args()
    pointer = args.app / "data-root.txt"
    data = Path(pointer.read_text(encoding="utf-8-sig").strip()).expanduser().resolve() if pointer.exists() else args.app / "data"
    installer_choice(data, args.mode, app=args.app, explicit=True)
