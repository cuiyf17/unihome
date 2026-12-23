from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'room_mapping' == '__init__' else _il.import_module('.room_mapping', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

PRIMARY_CONTROLLABLE_DOMAINS = frozenset({
    "alarm_control_panel",
    "climate",
    "cover",
    "fan",
    "humidifier",
    "light",
    "lock",
    "media_player",
    "remote",
    "switch",
    "vacuum",
    "valve",
    "water_heater",
})
VALID_GOOGLE_ROOM_LANGS = ("detected", "zh", "en")
VALID_HOMEKIT_ROOM_LANGS = ("zh", "en")
VALID_MATTER_ROOM_LANGS = ("ha", "google", "en")
ECOSYSTEM_ROOM_MODES: dict[str, str] = {
    "homekit": "manual_hap_sheet",
    "google_assistant": "auto_room_hint",
    "matter_bridge": "auto_area_sync",
}
BILINGUAL_ROOM_DICT: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("客厅", ("Living Room", "Lounge", "Parlor")),
    ("主卧", ("Master Bedroom", "Main Bedroom", "Primary Bedroom")),
    ("次卧", ("Secondary Bedroom", "Guest Room", "Guest Bedroom", "Second Bedroom", "Elder Room")),
    ("儿童房", ("Kids Room", "Children's Room", "Children Room", "Kid's Room", "Nursery")),
    ("餐厅", ("Dining Room", "Dining Area")),
    ("书房", ("Study", "Office", "Home Office", "Study Room", "Bookroom", "Den")),
    ("厨房", ("Kitchen",)),
    ("阳台", ("Balcony", "Terrace", "Patio")),
    ("走廊", ("Hallway", "Corridor", "Passage", "Hall")),
    ("过道", ("Hallway", "Corridor")),
    ("衣橱", ("Closet", "Walk-in Closet", "Wardrobe", "Dressing Room")),
    ("衣帽间", ("Walk-in Closet", "Dressing Room", "Closet")),
    ("主卫生间", ("Master Bathroom", "Master Bath", "Primary Bathroom")),
    ("次卫生间", ("Guest Bathroom", "Secondary Bathroom", "Guest Bath")),
    ("主卫", ("Master Bathroom", "Master Bath")),
    ("客卫", ("Guest Bathroom", "Guest Bath")),
    ("卫生间", ("Bathroom", "Restroom", "Washroom", "Toilet")),
    ("玄关", ("Entryway", "Foyer", "Entrance")),
    ("储藏室", ("Storage Room", "Pantry")),
    ("杂物间", ("Utility Room", "Storage Room")),
    ("露台", ("Terrace", "Patio")),
    ("地下室", ("Basement",)),
    ("茶室", ("Tea Room",)),
    ("影音室", ("Media Room", "Home Theater")),
    ("健身房", ("Gym",)),
    ("花园", ("Garden", "Yard")),
    ("楼梯", ("Stairs", "Stairway")),
    ("车库", ("Garage",)),
    ("卧室", ("Bedroom",)),
)
_CN_TO_EN_DEFAULT: dict[str, str] = {cn: en[0] for cn, en in BILINGUAL_ROOM_DICT}
_CN_TO_EN_ALL: dict[str, tuple[str, ...]] = {cn: en for cn, en in BILINGUAL_ROOM_DICT}
_SPECIFIC_BEDROOMS = frozenset({"主卧", "次卧", "儿童房", "客房", "老人房"})
_SPECIFIC_BATHROOMS = frozenset({"主卫生间", "次卫生间", "客卫", "主卫"})
_HOME_LIKE_AREA_RE = re.compile(r"(?:的家|home|house|apartment|residence)$", re.I)
_GOOGLE_DEVICE_RE = re.compile(r"google|nest|chromecast|cast", re.I)
_ECOSYSTEM_HINT_DOMAINS = frozenset({"cast", "nest", "google_assistant", "matter"})
_APOSTROPHE_RE = re.compile(r"[\u2018\u2019`]+")
_NON_WORD_SPACE_RE = re.compile(r"[\s_\-]+")
_DISPLAY_TAIL_RE = re.compile(r"\s+(?:display|hub|speaker|tv|nest|chromecast)\b.*$", re.I)
def _norm_room_token(text: str) -> str:
    s = _APOSTROPHE_RE.sub("'", str(text or "").strip().lower())
    return _NON_WORD_SPACE_RE.sub(" ", s).strip()
_EN_ALIAS_TO_CN: dict[str, str] = {}
_EN_ALIAS_CANONICAL: dict[str, str] = {}
