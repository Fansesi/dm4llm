#include "raylib.h"

#include "world.h"
#include "actor.h"

/* Single definitions of the world state declared in world.h */
int grid[GRID_ROWS][GRID_COLS] = { 0 };
EdgeType hEdges[GRID_ROWS + 1][GRID_COLS] = { EDGE_NONE };
EdgeType vEdges[GRID_ROWS][GRID_COLS + 1] = { EDGE_NONE };

Collider colliders[MAX_COLLIDERS];
int colliderCount = 0;

void AddCollider(BoundingBox box) {
    if (colliderCount < MAX_COLLIDERS) {
        colliders[colliderCount++].box = box;
    }
}

void CarveRoom(Room r, int id) {
    for (int y = r.y; y < r.y + r.h; y++) {
        for (int x = r.x; x < r.x + r.w; x++) {
            if (x >= 0 && x < GRID_COLS && y >= 0 && y < GRID_ROWS) {
                grid[y][x] = id;
            }
        }
    }
}

void GenerateEdgesAndDoors(Room rooms[], int roomCount) {
    for (int y = 0; y <= GRID_ROWS; y++) {
        for (int x = 0; x < GRID_COLS; x++) {
            int top = (y > 0) ? grid[y - 1][x] : 0;
            int bot = (y < GRID_ROWS) ? grid[y][x] : 0;
            if (top != bot) hEdges[y][x] = EDGE_WALL;
        }
    }

    for (int y = 0; y < GRID_ROWS; y++) {
        for (int x = 0; x <= GRID_COLS; x++) {
            int left = (x > 0) ? grid[y][x - 1] : 0;
            int right = (x < GRID_COLS) ? grid[y][x] : 0;
            if (left != right) vEdges[y][x] = EDGE_WALL;
        }
    }

    for (int a = 0; a < roomCount; a++) {
        for (int b = a + 1; b < roomCount; b++) {
            int idA = a + 1;
            int idB = b + 1;
            bool doorCreated = false;

            for (int y = 0; y <= GRID_ROWS && !doorCreated; y++) {
                for (int x = 0; x < GRID_COLS && !doorCreated; x++) {
                    int top = (y > 0) ? grid[y - 1][x] : 0;
                    int bot = (y < GRID_ROWS) ? grid[y][x] : 0;
                    if ((top == idA && bot == idB) || (top == idB && bot == idA)) {
                        hEdges[y][x] = EDGE_DOOR;
                        doorCreated = true;
                    }
                }
            }

            for (int y = 0; y < GRID_ROWS && !doorCreated; y++) {
                for (int x = 0; x <= GRID_COLS && !doorCreated; x++) {
                    int left = (x > 0) ? grid[y][x - 1] : 0;
                    int right = (x < GRID_COLS) ? grid[y][x] : 0;
                    if ((left == idA && right == idB) || (left == idB && right == idA)) {
                        vEdges[y][x] = EDGE_DOOR;
                        doorCreated = true;
                    }
                }
            }
        }
    }
}

void BuildCollisionGeometry(void) {
    colliderCount = 0;
    for (int y = 0; y <= GRID_ROWS; y++) {
        for (int x = 0; x < GRID_COLS; x++) {
            if (hEdges[y][x] == EDGE_WALL) {
                Vector3 min = { x * CELL_SIZE, 0.0f, y * CELL_SIZE - WALL_THICK / 2.0f };
                Vector3 max = { (x + 1) * CELL_SIZE, WALL_HEIGHT, y * CELL_SIZE + WALL_THICK / 2.0f };
                AddCollider((BoundingBox){ min, max });
            }
        }
    }

    for (int y = 0; y < GRID_ROWS; y++) {
        for (int x = 0; x <= GRID_COLS; x++) {
            if (vEdges[y][x] == EDGE_WALL) {
                Vector3 min = { x * CELL_SIZE - WALL_THICK / 2.0f, 0.0f, y * CELL_SIZE };
                Vector3 max = { x * CELL_SIZE + WALL_THICK / 2.0f, WALL_HEIGHT, (y + 1) * CELL_SIZE };
                AddCollider((BoundingBox){ min, max });
            }
        }
    }
}

bool CheckPlayerWallCollision(Vector3 pos) {
    BoundingBox playerBox = {
        (Vector3){ pos.x - PLAYER_RADIUS, 0.0f, pos.z - PLAYER_RADIUS },
        (Vector3){ pos.x + PLAYER_RADIUS, 1.8f, pos.z + PLAYER_RADIUS }
    };

    for (int i = 0; i < colliderCount; i++) {
        if (CheckCollisionBoxes(playerBox, colliders[i].box)) {
            return true;
        }
    }
    return false;
}