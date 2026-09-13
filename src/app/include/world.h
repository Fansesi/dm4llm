#pragma once

#include "raylib.h"
#include <stdint.h>

#define GRID_COLS 20
#define GRID_ROWS 20
#define CELL_SIZE 2.5f
#define WALL_HEIGHT 3.0f
#define WALL_THICK 0.25f
#define MAX_COLLIDERS 512

typedef enum {
    EDGE_NONE = 0,
    EDGE_WALL,
    EDGE_DOOR
} EdgeType;

typedef struct {
    int x, y, w, h;
    char id[32];
} Room;

typedef struct {
    uint32_t sequence;
    uint32_t shutdown;

    Room rooms[16];
} Map;

typedef struct {
    BoundingBox box;
} Collider;

void CarveRoom(Room r, int id);
void GenerateEdgesAndDoors(Room rooms[], int roomCount);
void BuildCollisionGeometry(void);
bool CheckPlayerWallCollision(Vector3 pos);
void AddCollider(BoundingBox box);

/* Global world state: declared here, defined once in world.c */
extern int grid[GRID_ROWS][GRID_COLS];
extern EdgeType hEdges[GRID_ROWS + 1][GRID_COLS];
extern EdgeType vEdges[GRID_ROWS][GRID_COLS + 1];

extern Collider colliders[MAX_COLLIDERS];
extern int colliderCount;