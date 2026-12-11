"""A local research test Mod using the game's existing light-pistol assets."""
from hashlib import sha256
from pathlib import Path

from frameworks.weapon_framework import Attachment, Weapon


MOD_ID = "sdk.demo.quest_weapon"
WEAPON_ID = MOD_ID + ".pistol"
ATTACHMENT_ID = MOD_ID + ".laser"


def descriptor():
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": "Quest Research Test",
        "version": "0.1.0",
        "description": "Local research SDK integration fixture.",
        "authors": ["SDK documentation example"],
        "license": "MIT",
        "target": {"gameId": "g2depart", "gameVersion": ">=1.0.52 <1.0.53",
                   "engineVersion": "4.27", "pakVersion": "V11"},
        "artifact": {"sha256": sha256(Path(__file__).read_bytes()).hexdigest()},
        "requiredFeatures": ["offline-descriptor.v1", "registrations"],
    }


def register(registry):
    registry.register_weapon(Weapon(WEAPON_ID, MOD_ID, {
        "displayCN": "任务测试手枪",
        "displayEN": "Quest Test Pistol",
        "donorGunDataRow": "1",
        "donorGunSelectRow": "7",
    }, category="pistol"))
    registry.register_attachment(Attachment(ATTACHMENT_ID, MOD_ID, "laser", (WEAPON_ID,), properties={
        "displayCN": "任务测试手枪镭射配件",
        "displayEN": "Quest Test Pistol Laser",
        "donorAttachRow": "20",
        "donorPickerRow": "1",
        "researchPrerequisite": {"mission": "game.quest.13", "questIndex": 13,
                                 "text": "完成主线任务 13 后可研发"},
    }))
