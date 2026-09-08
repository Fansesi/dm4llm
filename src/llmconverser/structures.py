from dataclasses import field

from pydantic import BaseModel


class Event(BaseModel):
    desc: str


class Item(BaseModel):
    id: str
    desc: str


class Room(BaseModel):
    id: str
    includes: list[Item]
    grid: tuple[int]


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


def initialize_map():
    # fmt: off
    return Map(
        rooms={
            # Utilities & Engineering
            (0, 0): Room(
                id="room_heat_engine",
                includes=[
                    Item(id="item_heat_engine", desc="Primary heating engine that circulates hot water throughout Station Delta."),
                    Item(id="item_wrench", desc="Heavy steel adjustable wrench suitable for pipe fittings and engine maintenance."),
                    Item(id="item_engine_oil", desc="Low-viscosity synthetic lubricant resistant to extreme freezing temperatures."),
                    Item(id="item_replacement_valves", desc="Set of brass pressure valves matching the central boiler manifold."),
                ],
            ),
            (0, 1): Room(
                id="room_electrical_workshop",
                includes=[
                    Item(id="item_multimeter", desc="Digital multimeter calibrated for continuity, voltage, and resistance diagnostics."),
                    Item(id="item_soldering_station", desc="Variable-temperature soldering iron with spool of lead-free rosin core solder."),
                    Item(id="item_spare_fuses", desc="Assorted ceramic cartridge fuses for the primary power distribution panel."),
                    Item(id="item_schematic_blueprints", desc="Laminated electrical blueprints mapping the station's backup generator wiring."),
                ],
            ),

            # Atmospheric & Earth Sciences
            (1, 0): Room(
                id="room_meteorology_lab",
                includes=[
                    Item(id="item_barograph", desc="Mechanical drum barograph actively logging atmospheric pressure drops."),
                    Item(id="item_anemometer_spares", desc="Replacement three-cup assembly for the external wind-speed sensor."),
                    Item(id="item_radiosonde", desc="Unlaunched weather balloon transmitter package with humidity and temperature sensors."),
                    Item(id="item_satellite_feed_terminal", desc="Dedicated monitor displaying polar low-earth orbit infrared cloud imagery."),
                ],
            ),
            (2, 0): Room(
                id="room_ice_core_archive",
                includes=[
                    Item(id="item_core_drill_assembly", desc="Pneumatic coring drill bit designed for compact glacial firn extraction."),
                    Item(id="item_ice_sample_tubes", desc="Cylindrical polycarbonate storage sleeves preserving stratospheric ash layers."),
                    Item(id="item_polarizing_microscope", desc="Laboratory microscope equipped with cross-polarizing filters for crystal analysis."),
                ],
            ),

            # Biology & Environmental Sciences
            (2, 1): Room(
                id="room_biology_lab",
                includes=[
                    Item(id="item_centrifuge", desc="Benchtop refrigerated centrifuge used for lichen and extremophile protein separation."),
                    Item(id="item_petri_dishes", desc="Sealed agar plates culturing psychrophilic bacteria collected from subglacial brine."),
                    Item(id="item_specimen_freezer", desc="Ultra-low temperature cryogenic chest maintained at -80 degrees Celsius."),
                ],
            ),

            # Operations & Communications
            (1, 1): Room(
                id="room_central_hub",
                includes=[
                    Item(id="item_station_logbook", desc="Hardbound daily operational log detailing maintenance cycles and crew duty rosters."),
                    Item(id="item_emergency_klaxon", desc="Wall-mounted manual pull lever tied to the station-wide evacuation siren."),
                    Item(id="item_status_board", desc="Dry-erase board displaying active power draws, fuel reserves, and sector temperatures."),
                ],
            ),
            (1, 2): Room(
                id="room_radio_comms",
                includes=[
                    Item(id="item_hf_transceiver", desc="High-frequency radio rig tuned to the international Antarctic emergency frequency."),
                    Item(id="item_epirb_beacon", desc="Emergency Position Indicating Radiobeacon transmitting on 406 MHz."),
                    Item(id="item_signal_log", desc="Notepad containing encoded transmission frequencies and call signs for supply vessels."),
                ],
            ),

            # Medical
            (0, 2): Room(
                id="room_infirmary",
                includes=[
                    Item(id="item_defibrillator", desc="Automated external defibrillator mounted in an insulated charging bracket."),
                    Item(id="item_hypothermia_kit", desc="Thermal rescue kit containing insulated wrap, heat pads, and warmed IV fluids."),
                    Item(id="item_surgical_kit", desc="Sterilized minor surgical set containing scalpels, hemostats, and suture thread."),
                    Item(id="item_analgesics", desc="Locked cabinet containing prescription painkillers, anti-inflammatories, and antibiotics."),
                ],
            ),

            # Living Quarters, Recreation & Provisioning
            (-1, 0): Room(
                id="room_crew_bunks",
                includes=[
                    Item(id="item_thermal_parkas", desc="Heavy down-insulated expedition coats hanging in drying lockers."),
                    Item(id="item_sleep_masks", desc="Contoured eye masks used by staff to manage 24-hour polar daylight."),
                    Item(id="item_alarm_clock", desc="Mechanical wind-up alarm clock bolted to the nightstand."),
                ],
            ),
            (-1, 1): Room(
                id="room_mess_hall_galley",
                includes=[
                    Item(id="item_freeze_dried_rations", desc="Stack of vacuum-packed military and expedition-grade food rations."),
                    Item(id="item_industrial_percolator", desc="Cast aluminum commercial coffee maker permanently keeping coffee hot."),
                    Item(id="item_water_desalinator", desc="Reverse-osmosis filtration unit converting melted glacial ice to potable water."),
                ],
            ),
            (-1, 2): Room(
                id="room_recreation_lounge",
                includes=[
                    Item(id="item_board_games", desc="Worn cardboard boxes containing classic strategy games and card decks."),
                    Item(id="item_film_projector", desc="16mm film reel projector next to a metal rack of archived documentary reels."),
                    Item(id="item_acoustic_guitar", desc="Steel-string guitar with two replacement strings stored in the body cavity."),
                    Item(id="item_paperback_library", desc="Bookshelf stacked with historical non-fiction, paperbacks, and polar survey texts."),
                ],
            ),

            # Safety & Surface Access
            (0, -1): Room(
                id="room_airlock_staging",
                includes=[
                    Item(id="item_snowshoes", desc="Pair of lightweight aluminum snowshoes fitted with steel crampon cleats."),
                    Item(id="item_safety_tether", desc="Fifty-meter braided static rope with dual carabiners for whiteout navigation."),
                    Item(id="item_flare_gun", desc="Single-shot 25mm signaling pistol alongside three high-intensity red flares."),
                ],
            ),
        }
    )
    # fmt: on
