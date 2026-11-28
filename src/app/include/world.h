#pragma once

#include "raylib.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define GRID_COLS 20
#define GRID_ROWS 20
#define CELL_SIZE 2.0f
#define WALL_HEIGHT 3.0f
#define WALL_THICK 0.25f
#define MAX_COLLIDERS 512
#define MAX_ROOMS 16
#define MAX_ITEMS_PER_ROOM 16

typedef enum {
    EDGE_NONE = 0,
    EDGE_WALL,
    EDGE_DOOR
} EdgeType;

typedef struct {
    char id[32];
    /* Cell offset from the room's bottom-left corner. */
    int x, y;
} RoomItem;

/* Field order must match SHMRoomPayload / the Python struct format. */
typedef struct {
    char id[32];
    int x, y, w, h;
    /* (left, top, right, bottom) distances from each edge's clockwise
       starting corner; -1 = no door. */
    int doors[4];
    int item_count;
    RoomItem items[MAX_ITEMS_PER_ROOM];
} Room;

/* Field order must match SHMMapPayload; sequence/shutdown are the SHM header. */
typedef struct {
    uint32_t sequence;
    uint32_t shutdown;
    int room_count;
    Room rooms[MAX_ROOMS];
} Map;

_Static_assert(sizeof(RoomItem) == 40, "RoomItem must match SHMItemPayload");
_Static_assert(sizeof(Room) == 708, "Room must match SHMRoomPayload");
_Static_assert(offsetof(Map, room_count) == 8, "room_count offset must be 8");
_Static_assert(offsetof(Map, rooms) == 12, "rooms offset must be 12");
_Static_assert(sizeof(Map) == 11340, "Map must match SHMMapPayload");

typedef struct {
    BoundingBox box;
} Collider;

void CarveRoom(Room r, int id);
void GenerateWalls(void);
void AddDoors(Room rooms[], int roomCount);
void BuildCollisionGeometry(void);
bool CheckPlayerWallCollision(Vector3 pos);
void AddCollider(BoundingBox box);

/* Attach to the `map_shm` block and copy the map out. Returns false while the
   writer is not ready. On success it publishes the READ acknowledgement. */
bool ReadMapData(Map *out);

/* Global world state: declared here, defined once in world.c */
extern int grid[GRID_ROWS][GRID_COLS];
extern EdgeType hEdges[GRID_ROWS + 1][GRID_COLS];
extern EdgeType vEdges[GRID_ROWS][GRID_COLS + 1];

extern Collider colliders[MAX_COLLIDERS];
extern int colliderCount;