from dataclasses import field
from enum import Enum, IntFlag, auto
from typing import Any

from pydantic import BaseModel, ConfigDict

from llmconverser.actor import Actor


class Action(IntFlag):
    # Lifecycle / State
    TURN_ON = auto()
    TURN_OFF = auto()
    USE = auto()
    FIX = auto()
    SABOTAGE = auto()

    # Inventory Management
    TAKE = auto()
    DROP = auto()

    # Inspection & Information
    INSPECT = auto()
    READ = auto()

    # Container / Access
    OPEN = auto()
    CLOSE = auto()
    UNLOCK = auto()


class Event(BaseModel):
    desc: str


class TodoStatus(str, Enum):
    """Lifecycle of an actor-assigned task.

    Transitions are made only by the DungeonMaster after it verifies a task's
    ending condition; the LLM controlling the assigned actor can never set it.
    """

    OPEN = "open"
    DONE = "done"


class Todo(BaseModel):
    """A task assigned to a single actor, verified by the DungeonMaster.

    The actor may inspect the task but can never mark it complete. Completion
    is decided by the DungeonMaster once the ending condition holds.

    condition may be a declarative dict (see llmconverser.conditions) or a
    callable accepting the DungeonMaster and returning a bool.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str
    title: str
    description: str = ""
    assigned_to: str
    required: bool = True
    condition: Any
    status: TodoStatus = TodoStatus.OPEN
    completed_at_round: int | None = None


class Item(BaseModel):
    id: str
    desc: str
    weight: float  # in kilograms
    allowed: set[Action] = field(default_factory=set)

    @property
    def name(self):
        """Construct name from given id."""
        if self.id.startswith("room_"):
            name = self.id[5:]
        else:
            name = self.id

        name = " ".join(n.capitalize() for n in name.split("_"))
        return name

    def can_perform(self, action: Action | list[Action]) -> bool:
        if isinstance(action, Action):
            action = [action]

        return all(bool(self.allowed & a) for a in action)


class Inventory(BaseModel):
    items: dict[str, Item] = field(default_factory=dict)

    @property
    def weight(self) -> float:
        return sum(i.weight for i in self.items.values())

    def add(self, item: Item):
        self.items[item.id] = item

    def remove(self, item: Item | str):
        if isinstance(item, Item):
            item = item.id
        self.items.pop(item)

    def get(self, item: Item | str):
        if isinstance(item, Item):
            item = item.id
        return self.items.get(item)


class ItemState(BaseModel):
    """Mutable, persistent state of a single item in the world.

    Kept separately from Item (keyed by item id on the DungeonMaster) because
    Item objects are copied around as they change hands between rooms and
    inventories, so storing mutable state on the Item itself would be fragile.
    """

    powered_on: bool = False
    open: bool = False
    locked: bool = False
    functional: bool = True
    used: bool = False


class Room(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str
    includes: list[Item]
    grid: tuple[int, ...] = field(default_factory=tuple)
    people: list[Actor] = field(default_factory=list)

    @property
    def name(self):
        """Construct name from given id."""
        if self.id.startswith("room_"):
            name = self.id[5:]
        else:
            name = self.id

        name = " ".join(n.capitalize() for n in name.split("_"))
        return name + " Room"


class Map(BaseModel):
    # Sparse representation mapping (x, y) coordinates to Room instances
    rooms: dict[tuple[int, int], Room] = field(default_factory=dict)

    def add_room(self, x: int, y: int, room: Room) -> None:
        """Assigns a room to the specified (x, y) coordinate."""
        self.rooms[(x, y)] = room

    def get_room(self, x: int, y: int) -> Room | None:
        """Retrieves a room at the specified coordinate. Returns None if the cell is empty."""
        return self.rooms.get((x, y))

    def remove_room(self, x: int, y: int) -> None:
        """Removes a room from the grid if it exists."""
        self.rooms.pop((x, y), None)

    def coord_of(self, room_id: str) -> tuple[int, int] | None:
        """Returns the (x, y) coordinate of a room by its id, or None."""
        for (x, y), room in self.rooms.items():
            if room.id == room_id:
                return (x, y)
        return None

    def neighbors(self, x: int, y: int) -> list[tuple[int, int]]:
        """Coordinates of existing rooms orthogonally adjacent to (x, y)."""
        candidates = ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
        return [coord for coord in candidates if coord in self.rooms]


def initialize_map():
    # fmt: off
    return Map(
        rooms={
            # Utilities & Engineering
            (0, 0): Room(
                id="room_heat_engine",
                includes=[
                    Item(id="item_heat_engine", desc="Primary heating engine that circulates hot water throughout Station Delta.", weight=850.0),
                    Item(id="item_wrench", desc="Heavy steel adjustable wrench suitable for pipe fittings and engine maintenance.", weight=1.8),
                    Item(id="item_engine_oil", desc="Low-viscosity synthetic lubricant resistant to extreme freezing temperatures.", weight=4.5),
                    Item(id="item_replacement_valves", desc="Set of brass pressure valves matching the central boiler manifold.", weight=3.2),
                    Item(id="item_steel_workbench", desc="Heavy bolted workbench with a cast-iron mechanic's vise mounted to the corner.", weight=75.0),
                    Item(id="item_grease_rag", desc="Oily cotton rag used for wiping down fuel linkages and engine casings.", weight=0.1),
                    Item(id="item_pressure_gauge", desc="Analog dial pressure gauge with threaded brass coupling.", weight=0.6),
                    Item(id="item_metal_toolbox", desc="Dented steel carrying box containing hex keys, pliers, and screwdrivers.", weight=12.0),
                ],
            ),
            (0, 1): Room(
                id="room_electrical_workshop",
                includes=[
                    Item(id="item_multimeter", desc="Digital multimeter calibrated for continuity, voltage, and resistance diagnostics.", weight=0.4),
                    Item(id="item_soldering_station", desc="Variable-temperature soldering iron with spool of lead-free rosin core solder.", weight=2.1),
                    Item(id="item_spare_fuses", desc="Assorted ceramic cartridge fuses for the primary power distribution panel.", weight=0.3),
                    Item(id="item_schematic_blueprints", desc="Laminated electrical blueprints mapping the station's backup generator wiring.", weight=0.2),
                    Item(id="item_wire_strippers", desc="Hand tool designed for cutting and stripping high-gauge insulated copper wiring.", weight=0.3),
                    Item(id="item_oscilloscope", desc="Dual-channel benchtop digital storage oscilloscope for signal analysis.", weight=4.8),
                    Item(id="item_anti_static_mat", desc="Grounded conductive rubber mat lining the primary electronics work surface.", weight=1.5),
                    Item(id="item_component_organizer", desc="Plastic modular drawer cabinet filled with resistors, capacitors, and diodes.", weight=3.0),
                ],
            ),

            # Atmospheric & Earth Sciences
            (1, 0): Room(
                id="room_meteorology_lab",
                includes=[
                    Item(id="item_barograph", desc="Mechanical drum barograph actively logging atmospheric pressure drops.", weight=5.5),
                    Item(id="item_anemometer_spares", desc="Replacement three-cup assembly for the external wind-speed sensor.", weight=1.2),
                    Item(id="item_radiosonde", desc="Unlaunched weather balloon transmitter package with humidity and temperature sensors.", weight=0.5),
                    Item(id="item_satellite_feed_terminal", desc="Dedicated monitor displaying polar low-earth orbit infrared cloud imagery.", weight=7.0),
                    Item(id="item_weather_log_binder", desc="Heavy vinyl binder holding handwritten 3-hour synoptic observation forms.", weight=1.1),
                    Item(id="item_desk_lamp", desc="Adjustable gooseneck lamp illuminating the chart analysis desk.", weight=2.0),
                    Item(id="item_drafting_ruler", desc="Clear acrylic parallel ruler used for plotting isobar lines on synoptic charts.", weight=0.2),
                    Item(id="item_spare_chart_paper", desc="Roll of waxed graph paper intended for mechanical recorder drums.", weight=0.8),
                ],
            ),
            (2, 0): Room(
                id="room_ice_core_archive",
                includes=[
                    Item(id="item_core_drill_assembly", desc="Pneumatic coring drill bit designed for compact glacial firn extraction.", weight=18.5),
                    Item(id="item_ice_sample_tubes", desc="Cylindrical polycarbonate storage sleeves preserving stratospheric ash layers.", weight=4.0),
                    Item(id="item_polarizing_microscope", desc="Laboratory microscope equipped with cross-polarizing filters for crystal analysis.", weight=8.2),
                    Item(id="item_aluminum_shelving", desc="Reinforced cold-room shelving unit holding rows of indexed ice core trays.", weight=32.0),
                    Item(id="item_core_saw", desc="Low-temperature diamond wire saw used for sectioning ice samples cleanly.", weight=9.5),
                    Item(id="item_sample_labels", desc="Roll of waterproof cryogenic adhesive tags resistant to extreme frost.", weight=0.1),
                    Item(id="item_lab_stool", desc="Stainless steel height-adjustable stool with anti-slip rubber feet.", weight=5.0),
                    Item(id="item_digital_calipers", desc="Precision measuring calipers calibrated for sub-millimeter ice grain sizing.", weight=0.3),
                ],
            ),

            # Biology & Environmental Sciences
            (2, 1): Room(
                id="room_biology_lab",
                includes=[
                    Item(id="item_centrifuge", desc="Benchtop refrigerated centrifuge used for lichen and extremophile protein separation.", weight=16.0),
                    Item(id="item_petri_dishes", desc="Sealed agar plates culturing psychrophilic bacteria collected from subglacial brine.", weight=0.6),
                    Item(id="item_specimen_freezer", desc="Ultra-low temperature cryogenic chest maintained at -80 degrees Celsius.", weight=115.0),
                    Item(id="item_pipette_set", desc="Rack of adjustable micropipettes spanning 10 to 1000 microliters.", weight=0.9),
                    Item(id="item_beaker_stand", desc="Metal drying rack holding borosilicate flasks, test tubes, and graduated cylinders.", weight=3.4),
                    Item(id="item_autoclave", desc="Compact pressure vessel used for sterilizing surgical and biological tools.", weight=22.0),
                    Item(id="item_hazmat_bin", desc="Bright yellow biological waste receptacle with a foot-pedal lid.", weight=2.5),
                    Item(id="item_laboratory_notebook", desc="Hardbound acid-free notebook with grid pages and waterproof pen entries.", weight=0.7),
                ],
            ),

            # Operations & Communications
            (1, 1): Room(
                id="room_central_hub",
                includes=[
                    Item(id="item_station_logbook", desc="Hardbound daily operational log detailing maintenance cycles and crew duty rosters.", weight=1.4),
                    Item(id="item_emergency_klaxon", desc="Wall-mounted manual pull lever tied to the station-wide evacuation siren.", weight=2.2),
                    Item(id="item_status_board", desc="Dry-erase board displaying active power draws, fuel reserves, and sector temperatures.", weight=6.0),
                    Item(id="item_wall_clock", desc="Quartz-regulated analog clock synchronized to Coordinated Universal Time (UTC).", weight=0.8),
                    Item(id="item_pa_microphone", desc="Desk-mounted gooseneck microphone connected to the facility public address system.", weight=1.0),
                    Item(id="item_first_aid_station", desc="Wall-mounted metal first aid cabinet stocked for minor lacerations and burns.", weight=3.5),
                    Item(id="item_fire_extinguisher", desc="Dry chemical class ABC fire extinguisher rated for sub-zero operation.", weight=8.0),
                    Item(id="item_briefing_table", desc="Laminated oval conference table surrounded by four bolted swivel chairs.", weight=48.0),
                ],
            ),
            (1, 2): Room(
                id="room_radio_comms",
                includes=[
                    Item(id="item_hf_transceiver", desc="High-frequency radio rig tuned to the international Antarctic emergency frequency.", weight=14.0),
                    Item(id="item_epirb_beacon", desc="Emergency Position Indicating Radiobeacon transmitting on 406 MHz.", weight=1.3),
                    Item(id="item_signal_log", desc="Notepad containing encoded transmission frequencies and call signs for supply vessels.", weight=0.2),
                    Item(id="item_headset", desc="Acoustic-isolating communication headset with an integrated boom microphone.", weight=0.4),
                    Item(id="item_morse_key", desc="Heavy brass straight key unit connected as a backup telegraph interface.", weight=1.1),
                    Item(id="item_swivel_chair", desc="Padded rolling desk chair with height adjustment lever.", weight=11.0),
                    Item(id="item_antenna_tuner", desc="Manual impedance-matching antenna tuning unit for variable radio bands.", weight=4.2),
                    Item(id="item_desk_pen", desc="Ballpoint pen tethered to the communication console by a metal bead chain.", weight=0.05),
                ],
            ),

            # Medical
            (0, 2): Room(
                id="room_infirmary",
                includes=[
                    Item(id="item_defibrillator", desc="Automated external defibrillator mounted in an insulated charging bracket.", weight=3.1),
                    Item(id="item_hypothermia_kit", desc="Thermal rescue kit containing insulated wrap, heat pads, and warmed IV fluids.", weight=4.5),
                    Item(id="item_surgical_kit", desc="Sterilized minor surgical set containing scalpels, hemostats, and suture thread.", weight=1.6),
                    Item(id="item_analgesics", desc="Locked cabinet containing prescription painkillers, anti-inflammatories, and antibiotics.", weight=6.0),
                    Item(id="item_examination_table", desc="Adjustable vinyl medical gurney fitted with restraint straps.", weight=42.0),
                    Item(id="item_iv_pole", desc="Wheeled stainless steel stand with dual overhead suspension hooks.", weight=4.0),
                    Item(id="item_stethoscope", desc="Acoustic medical stethoscope with a dual-sided stainless steel chestpiece.", weight=0.25),
                    Item(id="item_oxygen_tank", desc="Pressurized steel cylinder of medical oxygen with regulator and mask.", weight=13.5),
                ],
            ),

            # Living Quarters, Recreation & Provisioning
            (-1, 0): Room(
                id="room_crew_bunks",
                includes=[
                    Item(id="item_thermal_parkas", desc="Heavy down-insulated expedition coats hanging in drying lockers.", weight=5.0),
                    Item(id="item_sleep_masks", desc="Contoured eye masks used by staff to manage 24-hour polar daylight.", weight=0.1),
                    Item(id="item_alarm_clock", desc="Mechanical wind-up alarm clock bolted to the nightstand.", weight=0.5),
                    Item(id="item_bunk_bed", desc="Two-tier steel bed frame fitted with thick foam mattresses and wool blankets.", weight=65.0),
                    Item(id="item_personal_footlocker", desc="Padlocked steel storage trunk placed at the foot of the bed frame.", weight=14.0),
                    Item(id="item_fleece_slippers", desc="Insulated sheepskin slippers meant for indoor quarters use.", weight=0.4),
                    Item(id="item_nightstand", desc="Small utilitarian wooden nightstand with two pull-out drawers.", weight=8.5),
                    Item(id="item_wall_mirror", desc="Fog-resistant acrylic mirror mounted above the small washbasin.", weight=1.8),
                ],
            ),
            (-1, 1): Room(
                id="room_mess_hall_galley",
                includes=[
                    Item(id="item_freeze_dried_rations", desc="Stack of vacuum-packed military and expedition-grade food rations.", weight=12.0),
                    Item(id="item_industrial_percolator", desc="Cast aluminum commercial coffee maker permanently keeping coffee hot.", weight=6.5),
                    Item(id="item_water_desalinator", desc="Reverse-osmosis filtration unit converting melted glacial ice to potable water.", weight=38.0),
                    Item(id="item_dining_bench", desc="Long composite dining table with two attached bench seats.", weight=34.0),
                    Item(id="item_tray_stack", desc="Stack of molded melamine cafeteria trays.", weight=2.8),
                    Item(id="item_microwave_oven", desc="Heavy commercial microwave with rotating mechanical timer knobs.", weight=17.0),
                    Item(id="item_can_opener", desc="Heavy-duty table-mounted crank can opener for large catering tins.", weight=1.9),
                    Item(id="item_cutlery_bin", desc="Stainless steel compartment holding forks, spoons, and butter knives.", weight=3.1),
                ],
            ),
            (-1, 2): Room(
                id="room_recreation_lounge",
                includes=[
                    Item(id="item_board_games", desc="Worn cardboard boxes containing classic strategy games and card decks.", weight=2.2),
                    Item(id="item_film_projector", desc="16mm film reel projector next to a metal rack of archived documentary reels.", weight=11.5),
                    Item(id="item_acoustic_guitar", desc="Steel-string guitar with two replacement strings stored in the body cavity.", weight=2.1),
                    Item(id="item_paperback_library", desc="Bookshelf stacked with historical non-fiction, paperbacks, and polar survey texts.", weight=45.0),
                    Item(id="item_worn_leather_sofa", desc="Deep two-seater leather sofa with cracked armrests and heavy stuffing.", weight=52.0),
                    Item(id="item_dartboard", desc="Bristle dartboard mounted over a cork backer with six brass darts.", weight=5.0),
                    Item(id="item_coffee_table", desc="Low pine coffee table stained with water rings and coffee stains.", weight=10.5),
                    Item(id="item_deck_of_cards", desc="Plastic-coated playing card deck in a tattered cardboard box.", weight=0.1),
                ],
            ),

            # Safety & Surface Access
            (0, -1): Room(
                id="room_airlock_staging",
                includes=[
                    Item(id="item_snowshoes", desc="Pair of lightweight aluminum snowshoes fitted with steel crampon cleats.", weight=2.2),
                    Item(id="item_safety_tether", desc="Fifty-meter braided static rope with dual carabiners for whiteout navigation.", weight=4.8),
                    Item(id="item_flare_gun", desc="Single-shot 25mm signaling pistol alongside three high-intensity red flares.", weight=1.4),
                    Item(id="item_boot_rack", desc="Heated metal boot drying rack running against the interior wall.", weight=15.0),
                    Item(id="item_ice_axes", desc="Pair of straight-shaft mountaineering ice axes with forged steel picks.", weight=1.3),
                    Item(id="item_snow_goggles", desc="Polarized snow goggles with dark lenses to prevent whiteout eye damage.", weight=0.2),
                    Item(id="item_avalanche_shovel", desc="Collapsible aluminum snow shovel with an ergonomic T-grip handle.", weight=0.8),
                    Item(id="item_bulkhead_door", desc="Reinforced airtight steel hatch fitted with a rotating wheel locking mechanism.", weight=180.0),
                ],
            ),
        }
    )
    # fmt: on
