"""Layout sanity checks for data/map.json.

Run with: uv run python test/test_layout.py
Standalone asserts only (no pytest), matching the other tests.

Pins the reconstructed drawing: exact `grid` sizes, no overlap, a 19x17
bounding box in the C (y-down) grid, every door pair aligned except the
intentional crew_bunks/radio_comms mismatch, and door-aware neighbours.
"""

from llmconverser.models.world import initialize_map


def overlaps(a, b) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def door_mismatches(world):
    """Shared edges where both sides have a door but the cells differ."""
    found = []
    for x, y in world.rooms:
        here = world.door_cells((x, y))
        for side, coord, other_side in (
            ("right", (x + 1, y), "left"),
            ("top", (x, y + 1), "bottom"),
        ):
            if coord not in world.rooms or side not in here:
                continue
            other = world.door_cells(coord)
            if other_side in other and here[side] != other[other_side]:
                found.append(((x, y), coord))
    return found


def test_every_room_placed():
    world = initialize_map()
    assert set(world.layout) == set(world.rooms)


def test_no_overlap():
    world = initialize_map()
    layout = world.layout
    coords = list(layout)
    for i in range(len(coords)):
        for j in range(i + 1, len(coords)):
            assert not overlaps(layout[coords[i]], layout[coords[j]]), (
                coords[i],
                coords[j],
            )


def test_fits_carve_grid():
    world = initialize_map()
    layout = world.layout
    width = max(x + w for x, y, w, h in layout.values())
    height = max(y + h for x, y, w, h in layout.values())
    assert (width, height) == (19, 17), (width, height)


def test_doors_align_except_the_intentional_pair():
    world = initialize_map()
    assert door_mismatches(world) == [((1, 2), (2, 2))]
    assert world.layout_warnings == ["door (1,2) right <-> (2,2) left"]


def test_flip_pins_a_known_door_cell():
    # airlock_staging is bottom-left; after the y-up -> y-down flip its top
    # door lands on row 14, col 2 of the C grid.
    world = initialize_map()
    assert world.layout[(0, 0)] == (0, 14, 4, 3)
    assert world.door_cells((0, 0))["top"] == ("h", 14, 2)
    assert world.door_cells((0, 0))["right"] == ("v", 15, 4)


def test_neighbors_follow_doors():
    world = initialize_map()
    # airlock_staging touches meteorology_lab (right) and recreation_lounge (up).
    assert world.neighbors(0, 0) == [(1, 0), (0, 1)]
    # crew_bunks and radio_comms touch, but their door cells differ: a wall.
    assert (2, 2) not in world.neighbors(1, 2)
    assert world.neighbors(1, 2) == [(0, 2), (1, 3), (1, 1)]


def main():
    tests = [
        test_every_room_placed,
        test_no_overlap,
        test_fits_carve_grid,
        test_doors_align_except_the_intentional_pair,
        test_flip_pins_a_known_door_cell,
        test_neighbors_follow_doors,
    ]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} layout tests passed")


if __name__ == "__main__":
    main()
